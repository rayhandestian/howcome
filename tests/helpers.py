"""Runs small programs under howcome and asks them questions."""

import contextlib
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from howcome.run import run  # noqa: E402
from howcome.tell import Tale  # noqa: E402
from howcome.trace import pack  # noqa: E402


@contextlib.contextmanager
def folder(files):
    old = os.getcwd()
    with tempfile.TemporaryDirectory() as d:
        os.chdir(d)
        sys.path.insert(0, d)
        try:
            for name, text in files.items():
                with open(name, "w", encoding="utf-8", newline="") as f:
                    f.write(text)
            yield d
        finally:
            os.chdir(old)
            sys.path.remove(d)
            for n, m in list(sys.modules.items()):
                if (getattr(m, "__file__", None) or "").startswith(d):
                    del sys.modules[n]


def record(source, files=(), typed="", argv=()):
    """(result, what it printed)"""
    out = io.StringIO()
    stdin = sys.stdin
    with folder(dict(files)):
        sys.stdin = io.StringIO(typed)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                r = run(source, "main.py", argv)
                r.packed = pack(r)
        finally:
            sys.stdin = stdin
    return r, out.getvalue()


def native(source, files=(), typed=""):
    out = io.StringIO()
    stdin = sys.stdin
    with folder(dict(files)):
        sys.stdin = io.StringIO(typed)
        try:
            with contextlib.redirect_stdout(out):
                exec(compile(source, "main.py", "exec", dont_inherit=True), {"__name__": "__main__"})
        finally:
            sys.stdin = stdin
    return out.getvalue()


def ends(source, files, word, typed=""):
    """Where the trail of the last `word` in the output ends: (source, position, text) or ('code', line, text)."""
    r, out = record(source, files, typed)
    if r.error:
        raise r.error[0]
    tale = Tale(r.packed)
    found = tale.find(word)
    assert found, f"{word!r} is not in {out!r}"
    return end_of(tale, found)


def end_of(tale, found):
    _, (a, b, e, ea, eb) = found
    path = tale.path(e, ea, eb)
    e, a, b = path[-1][:3]
    if tale.k[e] == "input":
        src, p, q = tale.x[e]["in"]
        s = tale.d["sources"][src]
        if p < 0:
            return s["name"], None, None
        p, q = int(p + a), int(min(q, p + b))
        return s["name"], p, s["text"][p:q]
    return "code", tale.node(e).l0, tale.source(tale.node(e))
