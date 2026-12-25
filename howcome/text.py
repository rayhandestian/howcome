"""Text: which character of a result came from which character of what went in.

The X field of a text event is a list of parts (start, end, event, offset):
characters start..end came from `event`. If offset is 0 or more they are the
characters of that event's own text from there on; with -1 they are the value
as a whole, written out (a number, say).
"""

import re
import string
import sys
import types
from collections import Counter, OrderedDict, defaultdict, deque, namedtuple
from threading import get_ident

from . import runtime as rt
from .runtime import (
    ATOM,
    DICTS,
    NOKW,
    NUM,
    S,
    SH,
    X,
    all_elems,
    dict_get,
    invoke,
    key_event,
    pairs,
    tick,
)

LIMIT = 200_000  # longer texts keep their origin as a whole only


def strip_span(t):
    """Where the non-blank part of a formatted value is."""
    a = len(t) - len(t.lstrip(" "))
    return (0, len(t)) if a == len(t) else (a, len(t.rstrip(" ")))


def shift(parts, by):
    return [(a + by, b + by, e, o) for a, b, e, o in parts]


def repr_of(v, ev, F, nid, depth=0):
    """repr(v), and its parts."""
    t = type(v)
    if t is str:
        r = repr(v)
        if len(r) == len(v) + 2:
            return r, [(0, 1, ev, -1), (1, len(r) - 1, ev, 0), (len(r) - 1, len(r), ev, -1)]
        return r, [(0, len(r), ev, -1)]
    if t in ATOM:
        r = repr(v)
        return r, [(0, len(r), ev, -1)]
    parts = spelled(v, ev) if t not in (list, tuple, set, frozenset, dict) else None
    if parts:
        ps, n, out = [], 0, []
        for p in parts:
            if type(p) is not str:
                p, inner = repr_of(p[0], p[1] if p[1] is not None else ev, F, nid, depth + 1)
                ps += shift(inner, n)
            elif p:
                ps.append((n, n + len(p), ev, -1))
            out.append(p)
            n += len(p)
        r = repr(v)
        return r, ps if "".join(out) == r else [(0, len(r), ev, -1)]
    if depth < 20 and t in DOTS and len(v) < 20_000:
        me = get_ident(), id(v)
        if me in BUSY:  # it contains itself
            return DOTS[t], [(0, len(DOTS[t]), ev, -1)]
        BUSY.add(me)
        try:
            return container(v, ev, F, nid, depth)
        finally:
            BUSY.discard(me)
    e = [nid, "str", (ev,), None, None, F.ctl, None, tick(), None, None]
    r = invoke(e, repr, (v,), NOKW, (ev,), NOKW, v, ev)
    e[rt.V] = r
    if e[S] is None:
        e[X] = None
        w = rt.whole(v, ev, nid, F.ctl)
        e[rt.W] = (w,) if w is not ev else None
        return r, [(0, len(r), e, -1)]
    return r, [(0, len(r), e, 0)]


DOTS = {list: "[...]", tuple: "(...)", dict: "{...}", set: "set(...)", frozenset: "frozenset(...)"}
BUSY = set()  # (thread, id) of the containers that are being written out


def by_way_of(put, ps):
    """What is in a tuple or list has its own events. This adds the line that put the whole of it where it is."""
    made = {}
    for _, _, e, _ in ps:
        if e is not None and id(e) not in made:
            made[id(e)] = [put[rt.N], "inside", (e,), e, e[rt.V], put[rt.C], None, tick(), e[rt.E], None]
    return [(a, b, e and made[id(e)], o) for a, b, e, o in ps]


def container(v, ev, F, nid, depth):
    t = type(v)
    ev = rt.grown(ev, v)
    if t is dict:
        left, right = "{", "}"
        items = [(k, key_event(v, k), x, dict_get(v, k, x)) for k, x in v.items()]
    elif t in (list, tuple):
        left, right = ("[", "]") if t is list else ("(", ",)" if len(v) == 1 else ")")
        items = [(x, e) for x, e in zip(v, all_elems(v, ev))]
    else:
        if not v:
            return repr(v), [(0, len(repr(v)), ev, -1)]
        left, right = ("{", "}") if t is set else ("frozenset({", "})")
        s = SH.get(id(v))
        known = s.evs if s is not None and s.obj is v else {}
        items = [(x, known.get(rt.hk(x))) for x in v]
    # Brackets and commas come from the container, and say how much is in it.
    es = [e for it in items for e in it[1::2]] if len(items) <= 2000 else ()
    cur = rt.current(v)
    shape = [nid, "shape", (ev,), ev, None, F.ctl, None, tick(), None, (*es, cur)]
    out, parts, n = [left], [(0, len(left), shape, -1)], len(left)
    for i, it in enumerate(items):
        for j in range(0, len(it), 2):
            mark = ": " if j else ", " if i else ""
            if mark:
                out.append(mark)
                parts.append((n, n + 2, shape, -1))
                n += 2
            e = it[j + 1]
            r, ps = repr_of(it[j], e if e is not None else ev, F, nid, depth + 1)
            if e is not None and e[rt.K] in ("put", "set") and type(it[j]) in DOTS:
                ps = by_way_of(e, ps)
            out.append(r)
            parts += shift(ps, n)
            n += len(r)
    out.append(right)
    parts.append((n, n + len(right), shape, -1))
    return "".join(out), parts


def spelled(v, ev, depth=0):
    """How the standard library writes out its own kinds of objects and dataclasses:
    a list of texts and (value, event), or None if it cannot be told without running code of the program."""
    t = type(v)
    if depth > 6 or not isinstance(t, type):
        return None
    pairs_, name = None, t.__name__
    if t is OrderedDict or t is Counter or t is defaultdict:
        items = list(v.items())
        if t is Counter:
            try:
                items = v.most_common()
            except TypeError:  # counts that cannot be compared
                pass
        if not v and t is not defaultdict:
            return [name + "()"]
        out = [f"defaultdict({v.default_factory!r}, {{" if t is defaultdict else name + ("([" if t is OrderedDict and OLD else "({")]
        for i, (k, x) in enumerate(items):
            old = t is OrderedDict and OLD
            out += [", " * (i > 0) + "(" * old, (k, key_event(v, k)), ", " if old else ": ", (x, dict_get(v, k, x)), ")" * old]
        out.append("])" if t is OrderedDict and OLD else "})")
    elif t is deque:
        out = ["deque(["]
        for i, (x, e) in enumerate(zip(v, all_elems(v, ev))):
            out += [", " * (i > 0), (x, e)]
        out.append("])" if v.maxlen is None else f"], maxlen={v.maxlen})")
    elif t is types.SimpleNamespace:
        pairs_, name = [(k, x, rt.attr_event(v, k, x)) for k, x in vars(v).items()], "namespace"
    elif "__dataclass_fields__" in t.__dict__ and getattr(unwrapped(t.__repr__), "co_filename", "") == "<string>":
        name = t.__qualname__
        pairs_ = [(f.name, getattr(v, f.name), None) for f in t.__dataclass_fields__.values() if f.repr and f._field_type.name == "_FIELD"]
        pairs_ = [(n, x, rt.attr_event(v, n, x)) for n, x, _ in pairs_]
    elif issubclass(t, tuple) and "_fields" in t.__dict__ and getattr(unwrapped(t.__repr__), "co_filename", "") == NAMEDTUPLE:
        pairs_ = list(zip(t._fields, v, all_elems(v, ev)))
    else:
        return None
    if pairs_ is not None:
        out = [name + "("]
        for i, (n, x, e) in enumerate(pairs_):
            out += [", " * (i > 0) + n + "=", (x, e)]
        out.append(")")
    if all(type(p) is str or plain(p[0], depth) for p in out):
        return out
    return None


OLD = sys.version_info < (3, 12)  # OrderedDict([('a', 1)])
NAMEDTUPLE = getattr(namedtuple, "__code__").co_filename


def unwrapped(f):
    return getattr(getattr(f, "__wrapped__", f), "__code__", None)


def plain(v, depth=0):
    """Whether repr(v) runs no code of the program."""
    t = type(v)
    if t in ATOM or t.__name__ in rt.SPOKEN and t.__module__.partition(".")[0] in rt.STANDARD:
        return True
    if depth > 6:
        return False
    if t in (list, tuple, set, frozenset, dict):
        return len(v) <= 2000 and all(plain(x, depth + 1) for x in v) and (t is not dict or all(plain(x, depth + 1) for x in v.values()))
    return spelled(v, None, depth + 1) is not None


SAY_ARGS = {c.__str__ for c in (BaseException, OSError, SyntaxError, ImportError)}  # with one argument, all of them just show it


def text_of(v, ev, F, nid):
    """str(v), and an event that knows where its characters came from."""
    t = type(v)
    if t is str:
        return v, ev
    e = [nid, "str", (ev,), None, None, F.ctl, None, tick(), None, None]
    if t in ATOM:
        r = str(v)
        e[X] = [(0, len(r), ev, -1)]
    elif t in (list, tuple, set, frozenset, dict) or t.__str__ is object.__str__ and spelled(v, ev) is not None:
        r, e[X] = repr_of(v, ev, F, nid)
    elif isinstance(v, BaseException) and t.__str__ in SAY_ARGS and len(v.args) == 1 and type(v.args[0]) is str:
        r = v.args[0]
        x = rt.attr_event(v, "args", v.args)
        e[X] = [(0, len(r), x[rt.E][0], 0) if x is not None and x[rt.E] and x[rt.E][0] is not None else (0, len(r), ev, -1)]
    else:
        r = invoke(e, str, (v,), NOKW, (ev,), NOKW, v, ev)
        if e[S] is None:
            w = rt.whole(v, ev, nid, F.ctl)
            e[X] = [(0, len(r), w, -1)] if w is not None else None
    e[rt.V] = r
    return r, e


ALIGN = re.compile(r"(?:(.)?([<>=^]))?", re.S)


def formatted(ev, v, conv, spec, e, F):
    """What f"{v!conv:spec}" produces; notes the parts on ev."""
    nid = ev[0]
    t = type(v)
    if conv == 115:
        v, e = text_of(v, e, F, nid)
        t = str
    elif conv in (114, 97):
        r, ps = repr_of(v, e, F, nid)
        if conv == 97:
            a = ascii(v)
            if a != r:
                r, ps = a, [(0, len(a), e, -1)]
        if not spec:
            ev[X] = ps
            return r
        e = [nid, "str", (e,), None, r, F.ctl, ps, tick(), None, None]
        v, t = r, str
    if t is str:
        r = format(v, spec)
        place(ev, r, v, spec, e)
        return r
    if t in ATOM:
        r = format(v, spec)
        a, b = strip_span(r)
        ev[X] = [(a, b, e, -1)]
        return r
    if not spec and t.__format__ is object.__format__:
        r, x = text_of(v, e, F, nid)
        ev[X] = [(0, len(r), x, 0)]
        return r
    r = invoke(ev, format, (v, spec), NOKW, (e, None), NOKW, v, e)
    if ev[S] is None and ev[X] is None:
        ev[X] = [(0, len(r), e, -1)]
    return r


def place(ev, r, v, spec, e):
    """Text v was padded or cut to r: finds it there."""
    if len(r) == len(v) or not v:
        ev[X] = [(0, len(r), e, 0)] if r else []
        return
    m = ALIGN.match(spec)
    align = m.group(2) or "<"
    core = v
    p = spec.rfind(".")
    if p > 0 or spec[:1] == ".":
        d = re.match(r"\.(\d+)", spec[p:])
        if d:
            core = v[: int(d.group(1))]
    pad = len(r) - len(core)
    a = 0 if align == "<" else pad if align == ">" else pad // 2
    if r[a : a + len(core)] != core:
        ev[X] = [(0, len(r), e, -1)]
        return
    ev[X] = [(a, a + len(core), e, 0)]


PERCENT = re.compile(
    r"%(?:\(([^)]*)\))?([#0\- +]*)(\*|\d+)?(?:\.(\*|\d+))?[hlL]?([diouxXeEfFgGcrsa%])", re.S
)


def percent(ev, fmt, args, evs, r, F):
    """fmt % args was r; finds the parts by doing it one directive at a time."""
    e = evs[1]
    if type(args) is tuple:
        vals, es = args, all_elems(args, e)
    else:
        vals, es = (args,), [e]
    parts, out, n, at, i = [], [], 0, 0, 0

    def add(text, ps):
        nonlocal n
        out.append(text)
        parts.extend(shift(ps, n))
        n += len(text)

    def lit(a, b):
        if b > a:
            add(fmt[a:b], [(0, b - a, evs[0], a)])

    try:
        for m in PERCENT.finditer(fmt):
            lit(at, m.start())
            at = m.end()
            key, flags, width, prec, kind = m.groups()
            if kind == "%":
                add("%", [(0, 1, evs[0], m.start())])
                continue
            if width == "*":
                width = str(vals[i])
                i += 1
            if prec == "*":
                prec = str(vals[i])
                i += 1
            if key is not None:
                v, ve = args[key], dict_get(args, key, args[key]) or e
            else:
                v, ve = vals[i], es[i] or e
                i += 1
            one = "%" + flags + (width or "") + ("." + prec if prec is not None else "") + kind
            if kind == "s" and type(v) is str:
                text = one % v
                x = [0, "", (), None, None, None, None, 0, None, None]
                place(x, text, v, ("<" if "-" in flags or not width else ">") + ("." + prec if prec else ""), ve)
                add(text, x[X] or [])
            elif kind == "s" and not width and prec is None:
                text, x = text_of(v, ve, F, ev[0])
                add(text, [(0, len(text), x, 0)])
            elif type(v) in ATOM or type(v) in rt.PLAIN:
                text = one % (v,)
                a, b = strip_span(text)
                add(text, [(a, b, ve, -1)])
            else:
                raise ValueError
        lit(at, len(fmt))
    except (ValueError, IndexError, KeyError, TypeError):
        out = []
    if "".join(out) == r:
        ev[X] = parts
    else:
        ev[X] = [(0, len(r), e, -1)] if e is not None else None


def m_format(F, ev, o, a, k, aevs, kevs, oe):
    """str.format"""
    nid = ev[0]
    out, parts, n, auto = [], [], 0, 0
    at = 0
    try:
        for lit, field, spec, conv in string.Formatter().parse(o):
            if lit:
                i = o.find(lit, at)
                out.append(lit)
                parts.append((n, n + len(lit), oe, max(i, 0)))
                n += len(lit)
                at = max(i, 0) + len(lit)
            if field is None:
                continue
            if spec and "{" in spec:
                raise ValueError
            name, rest = _split(field)
            if name == "":
                name = auto
                auto += 1
            if type(name) is int:
                v, e = a[name], aevs[name]
            else:
                v, e = k[name], kevs.get(name)
            for is_attr, i in rest:
                x = [nid, "sub", (e,), None, None, F.ctl, None, tick(), None, None]
                if is_attr:
                    v2 = getattr(v, i)
                    x[S] = rt.attr_event(v, i, v2)
                else:
                    v2 = rt.getitem(x, v, i, (e, None))
                x[rt.V] = rt.snap(v2)
                v, e = v2, x
            f = [nid, "format", (e,), None, None, F.ctl, None, tick(), None, None]
            t = formatted(f, v, {None: -1, "s": 115, "r": 114, "a": 97}[conv], spec or "", e, F)
            f[rt.V] = t
            out.append(t)
            if t:
                parts.append((n, n + len(t), f, 0))
            n += len(t)
    except (ValueError, IndexError, KeyError, TypeError, AttributeError):
        parts = None
    if parts is None:
        r = o.format(*a, **k)
        ev[X] = [(0, len(r), e, -1) for e in tuple(aevs) + tuple(kevs.values()) if e is not None][:1] or None
        return r
    r = "".join(out)
    ev[X] = parts
    return r


def _split(field):
    from _string import formatter_field_name_split

    name, rest = formatter_field_name_split(field)
    return name, list(rest)


# -- string methods ----------------------------------------------------------


def same_length(name):
    f = getattr(str, name)

    def model(F, ev, o, a, k, aevs, kevs, oe):
        r = f(o, *a, **k)
        ev[X] = [(0, len(r), oe, 0)] if len(r) == len(o) else [(0, len(r), oe, -1)]
        return r

    return model


def m_strip(name):
    f = getattr(str, name)

    def model(F, ev, o, a, k, aevs, kevs, oe):
        r = f(o, *a, **k)
        i = 0 if name in ("rstrip", "removesuffix") else len(o) - len(r) if name != "strip" else len(o) - len(o.lstrip(*a))
        ev[X] = [(0, len(r), oe, i)] if r else []
        return r

    return model


def m_pad(name):
    f = getattr(str, name)

    def model(F, ev, o, a, k, aevs, kevs, oe):
        r = f(o, *a, **k)
        i = 0 if name in ("ljust", "expandtabs") else r.find(o) if o else 0
        if name == "rjust":
            i = len(r) - len(o)
        ev[X] = [(i, i + len(o), oe, 0)] if o and r[i : i + len(o)] == o else [(0, len(r), oe, -1)] if r else []
        return r

    return model


def pieces(F, ev, o, r, starts, oe):
    """Events for a list of substrings of o that begin at the given places."""
    nid, ctl = ev[0], F.ctl
    return [
        [nid, "str", (oe,), None, x, ctl, [(0, len(x), oe, i)] if x else [], tick(), None, (ev,)]
        for x, i in zip(r, starts)
    ]


def m_split(name):
    f = getattr(str, name)

    def model(F, ev, o, a, k, aevs, kevs, oe):
        r = f(o, *a, **k)
        sep = a[0] if a else k.get("sep")
        starts, at = [], 0
        if name == "splitlines":
            keep = a[0] if a else k.get("keepends", False)
            for x in r:
                starts.append(at)
                at += len(x)
                if not keep and at < len(o):
                    at += 2 if o[at : at + 2] == "\r\n" else 1
        elif sep is None:
            for x in r:
                at = o.find(x, at)
                starts.append(at)
                at += len(x)
        else:
            for x in r:
                starts.append(at)
                at += len(x) + len(sep)
        rt.new_list(r, pieces(F, ev, o, r, starts, oe), ev)
        return r

    return model


def m_partition(name):
    f = getattr(str, name)

    def model(F, ev, o, a, k, aevs, kevs, oe):
        r = f(o, *a)
        i = len(r[0])
        ev[rt.E] = tuple(pieces(F, ev, o, r, [0, i, i + len(r[1])], oe))
        return r

    return model


def m_join(F, ev, o, a, k, aevs, kevs, oe):
    xs = a[0]
    got = list(pairs(xs, aevs[0], F, ev[0]))
    r = o.join([x[0] for x in got])
    if len(r) < LIMIT * 10:
        parts, n = [], 0
        for i, (x, e) in enumerate(got):
            if i and o:
                parts.append((n, n + len(o), oe, 0))
                n += len(o)
            if x:
                parts.append((n, n + len(x), e, 0))
                n += len(x)
        ev[X] = parts
    ev[rt.W] = (rt.current(xs),)
    return r


def m_replace(F, ev, o, a, k, aevs, kevs, oe):
    r = o.replace(*a, **k)
    if len(a) < 2:
        return r
    old, new = a[0], a[1]
    count = a[2] if len(a) > 2 else k.get("count", -1)
    if r is o or not old or len(r) > LIMIT * 10:
        ev[X] = [(0, len(r), oe, 0)] if r is o or r == o else [(0, len(r), oe, -1)]
        return r
    parts, n, at, done = [], 0, 0, 0
    while count < 0 or done < count:
        i = o.find(old, at)
        if i < 0:
            break
        if i > at:
            parts.append((n, n + i - at, oe, at))
            n += i - at
        if new:
            parts.append((n, n + len(new), aevs[1], 0))
            n += len(new)
        at = i + len(old)
        done += 1
    if at < len(o):
        parts.append((n, n + len(o) - at, oe, at))
    ev[X] = parts
    return r


def plain_str(name):
    """Questions about a string: the answer depends on the operands, and that is all there is to say."""
    f = getattr(str, name)

    def model(F, ev, o, a, k, aevs, kevs, oe):
        return f(o, *a, **k)

    return model


STR = {
    "join": m_join,
    "replace": m_replace,
    "format": m_format,
    "split": m_split("split"),
    "rsplit": m_split("rsplit"),
    "splitlines": m_split("splitlines"),
    "partition": m_partition("partition"),
    "rpartition": m_partition("rpartition"),
}
for _n in ("upper", "lower", "title", "capitalize", "swapcase", "casefold", "translate"):
    STR[_n] = same_length(_n)
for _n in ("strip", "lstrip", "rstrip", "removeprefix", "removesuffix"):
    STR[_n] = m_strip(_n)
for _n in ("ljust", "rjust", "center", "zfill", "expandtabs"):
    STR[_n] = m_pad(_n)
for _n in (
    "find rfind index rindex count startswith endswith isdigit isalpha isalnum isspace isupper islower isnumeric "
    "isdecimal isidentifier istitle isprintable isascii"
).split():
    STR[_n] = plain_str(_n)

rt.TM[str] = STR
rt.formatted = formatted
rt.percent = percent

_ = (NUM, DICTS, defaultdict, deque)
