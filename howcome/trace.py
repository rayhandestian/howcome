"""Turns what a run left behind into one plain dictionary, ready for JSON.

Only events that some output (or the final error) can be traced back to are
kept. The format is described in docs/FORMAT.md.
"""

import io
import os
import re
import sys
import traceback
import warnings

from . import runtime as rt
from .nodes import FILES, NODES
from .rewrite import GUARDS
from .runtime import C, E, K, N, P, S, T, V, W, X, Snap

LIMIT = 600_000
TEXT = 4000  # longest piece of a value that is kept


def parents(ev):
    """All events that ev points at: (event, how), how being 1 for the value itself and 0 for the rest."""
    x = ev[X]
    if x.__class__ is list:
        for _, _, e, _ in x:
            if e is not None:
                yield e
    elif x.__class__ is tuple and x[0] in ("el",):
        for e in x[1]:
            if e is not None:
                yield e
    for e in ev[P]:
        if e is not None:
            yield e
    if ev[S] is not None:
        yield ev[S]
    if ev[C] is not None:
        yield ev[C]
    if ev[E] is not None:
        for e in ev[E]:
            if e is not None:
                yield e
    if ev[W] is not None:
        for e in ev[W]:
            if e is not None:
                yield e


def main_parents(ev):
    """The events that ev's value was made from, and the condition or call it happened under."""
    x = ev[X]
    if ev[C] is not None:
        yield ev[C]
    if x.__class__ is list:
        for _, _, e, _ in x:
            if e is not None:
                yield e
        return
    if ev[S] is not None:
        yield ev[S]
        return
    for e in ev[P]:
        if e is not None:
            yield e
    if x.__class__ is tuple and x[0] == "el":
        for e in x[1]:
            if e is not None:
                yield e


def reachable(roots, limit=LIMIT):
    """The events behind some outputs: {id: event}, and whether that is all of them.

    When there are too many, the main causes come first, and the others in order of distance.
    """
    seen = {}
    whole = True
    layer = [e for e in roots if e is not None]
    for e in layer:
        seen[id(e)] = e
    for follow in (main_parents, parents):
        while layer:
            nxt = []
            for ev in layer:
                for e in follow(ev):
                    if id(e) not in seen:
                        if len(seen) >= limit:
                            whole = False
                            continue
                        seen[id(e)] = e
                        nxt.append(e)
            layer = nxt
        layer = list(seen.values())
    return seen, whole


def show(v, depth=0):
    """How a value is written out for the reader."""
    if v.__class__ is Snap:
        t, n, items = v
        if t == "=":
            return items
        if n == -1:
            if not items:
                return f"<{t}>"
            return f"{t}(" + ", ".join(f"{k}={show(x, 1)}" for k, x in items) + ")"
        if t == "dict":
            inner = [f"{show(k, 1)}: {show(x, 1)}" for k, x in items]
            left, right = "{", "}"
        else:
            inner = [show(x, 1) for x in items]
            left, right = {"list": "[]", "tuple": "()"}.get(t, "{}")
            if t in ("deque", "frozenset"):
                left, right = f"{t}([", "])"
        if not items and n:
            return f"{left}…{n} items…{right}" if n != 1 else f"{left}…1 item…{right}"
        if n > len(items):
            inner.append(f"… {n} in all")
        s = ", ".join(inner)
        if t == "tuple" and n == 1:
            s += ","
        return left + s + right if n or t != "set" else "set()"
    if v.__class__ is float:
        return repr(v)
    try:
        r = repr(v)
    except ValueError:  # an int with more digits than Python likes to print
        r = "an int of %d bits" % v.bit_length()
    if depth and len(r) > 60:
        r = r[:50] + "…" + r[-5:]
    return r


def lines_of(tb_exc):
    return "".join(tb_exc.format())


def error_chunks(e):
    """The traceback cut up so that every error in a chain of them can be asked about."""
    text = error_text(e).replace(os.getcwd() + os.sep, "")
    chain, x = [], e
    while x is not None and len(chain) < 20:
        chain.append(x)
        x = x.__cause__ if x.__cause__ is not None else None if x.__suppress_context__ else x.__context__
    chunks, at = [], 0
    for x in reversed(chain):
        line = rt.describe_exception(x).split("\n")[0]
        i = text.find("\n" + line, at) + 1
        ev = getattr(x, "__hc__", None)
        if i <= 0 or ev is None:
            continue
        end = text.find("\nDuring handling of", i)
        end2 = text.find("\nThe above exception", i)
        end = min([j for j in (end, end2) if j > 0], default=len(text))
        chunks += [(text[at:i], None), (text[i:end], ev)]
        at = end
    return chunks + [(text[at:], None)]


def error_text(e):
    """The traceback as Python prints it."""
    if sys.version_info < (3, 12):  # there the module traceback does not say "Did you mean", and only Python itself does
        old, sys.stderr = sys.stderr, io.StringIO()
        try:
            sys.__excepthook__(type(e), e, e.__traceback__)
            text = sys.stderr.getvalue()
        finally:
            sys.stderr = old
        if text.startswith(("Traceback", "  ")):
            return text
    t = traceback.TracebackException(type(e), e, e.__traceback__)
    return "".join(t.format())


def code_lines(source, path):
    """The lines that hold something that can run."""
    out = set()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        todo = [compile(source, path, "exec", dont_inherit=True)]
    while todo:
        code = todo.pop()
        first = code.co_firstlineno
        out |= {line for _, _, line in code.co_lines() if line and (line != first or code.co_name == "<module>")}
        todo += [c for c in code.co_consts if hasattr(c, "co_lines")]
    return out


def source_of(source, pos):
    a, b, c, d = pos
    lines = source.split("\n")[a - 1 : c]
    if not lines:
        return ""
    if len(lines) == 1:
        return lines[0][b:d]
    return lines[0][b:] + " …"


CODES = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


def plain(text, ev):
    """A piece of output without the codes that colour it on a terminal."""
    parts, n, at = [], 0, 0
    for m in [*CODES.finditer(text), None]:
        a = m.start() if m else len(text)
        if a > at:
            parts.append((n, n + a - at, ev, at))
            n += a - at
        at = m.end() if m else 0
    text = CODES.sub("", text)
    return text, ev and [ev[N], "written", (), None, text, None, parts, rt.tick(), None, None]


def pack(result, title=None):
    """The whole trace as a dictionary."""
    outs = {}
    for name, chunks in result.outs.items():
        if chunks or name not in ("stdout", "stderr"):
            outs[name] = [plain(t, e) if "\x1b" in t else (t, e) for t, e in chunks]
    if result.error is not None:
        outs["error"] = error_chunks(result.error[0])
    roots = [ev for chunks in outs.values() for _, ev in chunks]
    seen, whole = reachable(roots)
    events = sorted(seen.values(), key=lambda e: e[T])
    index = {id(e): i for i, e in enumerate(events)}

    used = {}
    order = []

    def node(n):
        if n not in used:
            used[n] = len(order)
            order.append(n)
            nd = NODES[n]
            for c in nd.ch:
                node(c)
            node(nd.stmt)
        return used[n]

    pool, texts = {}, []

    def intern(s):
        i = pool.get(s)
        if i is None:
            i = pool[s] = len(texts)
            texts.append(s)
        return i

    kinds = {}
    klist = []

    def ref(e):
        return -1 if e is None else index.get(id(e), -1)

    cols = {k: [] for k in "nkpsvtcxew"}
    for ev in events:
        k = ev[K]
        if k not in kinds:
            kinds[k] = len(klist)
            klist.append(k)
        cols["n"].append(node(ev[N]))
        cols["k"].append(kinds[k])
        cols["p"].append([ref(e) for e in ev[P]])
        cols["s"].append(ref(ev[S]))
        cols["c"].append(ref(ev[C]))
        v = ev[V]
        if v.__class__ is str:
            cols["t"].append(1)
            cols["v"].append(intern(v if len(v) <= TEXT else v[:TEXT]))
        else:
            cols["t"].append(0)
            cols["v"].append(intern(show(v)))
        x = ev[X]
        if x.__class__ is list:
            cols["x"].append([[a, b, ref(e), o] for a, b, e, o in x if e is not None])
        elif x.__class__ is tuple:
            if x[0] == "in":
                cols["x"].append({"in": list(x[1:])})
            elif x[0] == "el":
                cols["x"].append({"el": [ref(e) for e in x[1]]})
            elif x[0] == "absent":
                cols["x"].append({"absent": x[1] or 1, "gone": 1} if x[2] else {"absent": x[1] or 1})
            elif x[0] in ("default", "rest", "class", "stale", "bytes", "inner", "past", "lent", "elsewhere"):
                cols["x"].append(dict.fromkeys(x, 1))
            elif x[0] == "foreign":
                cols["x"].append({"foreign": 1})
            elif x[0] == "file":
                cols["x"].append({"file": x[1]})
            else:
                cols["x"].append(0)
        elif x.__class__ is int:
            cols["x"].append({"i": x})
        else:
            cols["x"].append(0)
        cols["e"].append([ref(e) for e in ev[E]] if ev[E] is not None else 0)
        cols["w"].append([ref(e) for e in ev[W] if e is not None] if ev[W] else 0)

    nodes = []
    i = 0
    while i < len(order):  # node() may add more while we go
        nd = NODES[order[i]]
        label = nd.label
        if label.__class__ is tuple:
            label = " ".join(label)
        extra = 0
        if nd.kind in ("aug", "kept", "after") and nd.info:
            extra = nd.info[0]
        nodes.append([nd.file, nd.kind, *nd.pos, label or 0, [node(c) for c in nd.ch], node(nd.stmt), extra])
        i += 1

    used_files = sorted({n[0] for n in nodes})
    root = os.getcwd()

    def short(p):
        try:
            r = os.path.relpath(p, root)
        except ValueError:
            return p
        return p if r.startswith("..") else r

    files = []
    for i, (p, s) in enumerate(FILES):
        f = {"name": short(p), "text": s if i in used_files or i == 0 else ""}
        ran = result.ran and result.ran.get(p)
        if f["text"] and ran is not None:
            f["cold"] = sorted(code_lines(s, p) - ran)
            f["guards"] = [[a, b, NODES[n].pos[0], how, source_of(s, NODES[n].pos), NODES[n].kind] for a, b, n, how in GUARDS.get(i, ())]
        files.append(f)

    return {
        "howcome": 1,
        "title": title or (short(os.path.abspath(result.title)) if (result.title or "").endswith(".py") else result.title or ""),
        "files": files,
        "sources": [{"name": s.name if not os.path.isabs(s.name) else short(s.name), "text": s.text} for s in result.srcs],
        "outs": [
            {"name": name, "chunks": [[t, ref(e)] for t, e in chunks if t]} for name, chunks in outs.items()
        ],
        "code": result.code,
        "count": result.events,
        "lost": result.lost_at is not None,
        "thin": result.thin or not whole,
        "kinds": klist,
        "nodes": nodes,
        "texts": texts,
        "events": cols,
    }
