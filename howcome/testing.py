"""Failing tests: what a test runner prints on behalf of the program.

unittest and pytest catch an exception, turn it into text and print that text much later, from code of
their own that is not recorded. So the text of every exception that goes through the traceback module is
remembered here, with the event it came from, and recognised when it is written.

pytest also rewrites the asserts of test files, to be able to say what was compared. Its version is the
one that is recorded then.
"""

import importlib
import os
import traceback

from . import rewrite
from . import runtime as rt
from .runtime import C, E, K, N, P, S, TM, V, X, tick
from .text import repr_of

SAID = {}  # a line of a message -> (its event, where the line begins in it, name of the error if it is the first line)



def remember(e):
    """Notes the text of an exception that is about to be printed."""
    try:
        ev = rt.exception_event(e)
        text = str(e)
    except Exception:
        return
    if not ev[N] or not text or len(text) > 20_000:
        return
    heard(text, message(e, ev, text), type(e).__name__)


def heard(text, m, name=None):
    """Notes a text with its event, to recognise its lines when somebody writes them later."""
    at = 0
    for line in text.split("\n"):
        core = line.strip()
        if len(core) == 1 and name and not at and m[P]:  # KeyError: 7
            SAID[f"{name}: {core}"] = (m[P][0], -1, None)
        if len(core) > 1:
            SAID.pop(core, None)
            SAID[core] = (m, at + line.index(core), None if at else name)
        at += len(line) + 1
    while len(SAID) > 500:
        del SAID[next(iter(SAID))]


def message(e, ev, text):
    """An event for the text of an exception, with the values of the failed operation found in it."""
    m = [ev[N], "str", (ev,), None, text, ev[C], None, tick(), None, None]
    x = rt.attr_event(e, "args", e.args)
    if x is not None and x[E] and x[E][0] is not None and x[E][0][V] == text:
        m[S] = x[E][0]
        return m
    args = getattr(e, "__hca__", ())
    known = list(zip(args, ev[P][len(ev[P]) - len(args) :]))
    m[X] = filled(find_all(text, written(known, ev[N])), len(text), ev)
    return m


def written(known, nid):
    """How some values look when they are written out: [(text, event)]. For [(value, event)].

    Where the first two are containers, the elements in which they differ are added, because that is what
    the message of a failed comparison dwells on.
    """
    out = []

    def add(v, q):
        if q is None or v is None or type(v) is bool or type(v) in (list, dict, tuple, set) and len(v) > 2000:
            return
        try:
            r, ps = repr_of(v, q, rt.MAIN, nid)
        except Exception:
            return
        out.append((r, [nid, "str", (q,), None, r, None, ps, tick(), None, None]))
        if type(v) is str and v:
            out.append((v, q))

    known = [x for x in known if x[1] is not None]
    for v, q in known:
        add(v, q)
    if len(known) > 1:
        (a, ea), (b, eb) = known[:2]
        if type(a) is type(b) is dict:
            for k in [k for k in a if k in b and a[k] != b[k]][:5]:
                for d in (a, b):
                    one = {k: d[k]}  # pytest shows {'nut': 7} != {'nut': 8}
                    rt.new_dict(one, {rt.hk(k): (d[k], rt.dict_get(d, k, d[k]), rt.key_event(d, k))}, None)
                    add(one, ea if d is a else eb)
        elif type(a) is type(b) and type(a) in (list, tuple):
            for i in [i for i, (x, y) in enumerate(zip(a, b)) if x != y][:1]:
                add(a[i], rt.all_elems(a, ea)[i])
                add(b[i], rt.all_elems(b, eb)[i])
    return out


def find_all(text, vals):
    """Every place where one of the values is written: [(start, end, event, offset)]."""
    out = []
    for v, q in sorted(vals, key=lambda x: -len(x[0] if type(x[0]) is str else rt.digits(x[0]))):
        t, how = (v, 0) if type(v) is str else (rt.digits(v), -1)
        i = text.find(t) if t else -1
        while i >= 0:
            j = i + len(t)
            alone = not (text[i - 1 : i].isalnum() and t[0].isalnum()) and not (text[j : j + 1].isalnum() and t[-1].isalnum())
            if alone and all(i >= b or j <= a for a, b, _, _ in out):
                out.append((i, j, q, how))
            i = text.find(t, j)
    return sorted(out, key=lambda p: p[0])


def filled(parts, n, ev):
    """Parts that cover all of a text; what lies between them belongs to ev."""
    out, at = [], 0
    for p in parts:
        if p[0] > at:
            out.append((at, p[0], ev, -1))
        out.append(p)
        at = p[1]
    if at < n:
        out.append((at, n, ev, -1))
    return out


def said(s):
    """The parts of a written text that are messages of exceptions."""
    out = []
    for line, (m, at, name) in SAID.items():
        head = line[:16]  # pytest cuts long lines short
        i = s.find(head)
        while i >= 0:
            j = i + len(head)
            while j < len(s) and j - i < len(line) and s[j] == line[j - i]:
                j += 1
            old = next((p for p in out if i < p[1] and p[0] < j), None)
            if old is None or j - i > old[1] - old[0]:
                if old is not None:
                    out = [p for p in out if p is not old and p[1] != old[0]]
                out.append((i, j, m, at))
                if name and s[:i].endswith(name + ": "):
                    out.append((i - len(name) - 2, i, m[P][0], -1))
            i = s.find(head, j)
    return sorted(out, key=lambda p: p[0])


def listen():
    """Has the traceback module tell of every exception it writes out."""
    cls = traceback.TracebackException
    old = cls.__init__

    def __init__(self, exc_type, exc_value, *a, **k):
        old(self, exc_type, exc_value, *a, **k)
        if isinstance(exc_value, BaseException):
            remember(exc_value)

    cls.__init__ = __init__

    def undo():
        cls.__init__ = old
        SAID.clear()
        PRINTED.clear()

    return undo


# -- pytest ------------------------------------------------------------------


def join_pytest(m, finder, install, ran):
    """m is _pytest.assertion.rewrite, just imported: has it record the files that finder says are the program's."""
    asserts, read, write, load = m.rewrite_asserts, m._read_pyc, m._write_pyc, m.AssertionRewritingHook.exec_module
    mine = lambda p: p is not None and finder.mine(os.fspath(p))

    def rewrite_asserts(mod, source, module_path=None, config=None):
        asserts(mod, source, module_path, config)
        if mine(module_path):
            rewrite.rewrite_tree(mod, rewrite.decoded(source), module_path)

    def _read_pyc(source, pyc, *a, **k):
        return None if mine(source) else read(source, pyc, *a, **k)

    def _write_pyc(state, co, source_stat, pyc):
        if not mine(co.co_filename):
            write(state, co, source_stat, pyc)

    def exec_module(self, module):
        path = module.__spec__.origin
        if mine(path):
            ran.setdefault(path, set())
            install(module)
        load(self, module)

    m.rewrite_asserts, m._read_pyc, m._write_pyc = rewrite_asserts, _read_pyc, _write_pyc
    m.AssertionRewritingHook.exec_module = exec_module
    rt.MODELS.update({m._format_explanation: explained, m._saferepr: m_repr, m._call_reprcompare: m_compare, m._format_boolop: m_boolop})
    join_excinfo(importlib.import_module("_pytest._code.code").ExceptionInfo)
    TM[importlib.import_module("_pytest.capture").CaptureFixture] = {"readouterr": m_readouterr}


def join_excinfo(cls):
    """cls is pytest's ExceptionInfo. It walks through tracebacks by itself, so they have to be clean."""
    made, fill = cls.__init__, cls.fill_unfilled

    def clean(info):
        e = x = info[1]
        for _ in range(50):
            if x is None or x.__traceback__ is None:
                break
            remember(x)
            rt.clean_traceback(x)
            x = x.__cause__ or x.__context__
        return info[0], e, e.__traceback__ or info[2]

    cls.__init__ = lambda self, exc_info, *a, **k: made(self, exc_info and clean(exc_info), *a, **k)
    cls.fill_unfilled = lambda self, exc_info: fill(self, clean(exc_info))


PRINTED = {}  # id of a file that pytest has put in the place of sys.stdout -> (the file, what was printed to it: [(text, event)])


def printed(f, t, p):
    """Notes what was printed to such a file."""
    heard(t, p)
    if id(f) not in PRINTED:
        while len(PRINTED) > 5:
            del PRINTED[next(iter(PRINTED))]
        PRINTED[id(f)] = f, []
    them = PRINTED[id(f)][1]
    them.append((t, p))
    if len(them) > 4000:
        del them[:2000]


def m_readouterr(F, ev, o, a, k, aevs, kevs, oe):
    """capsys.readouterr()"""
    files = [getattr(getattr(o._capture, x, None), "tmpfile", None) for x in ("out", "err")]
    r = o.readouterr(*a, **k)
    es = []
    for f, t in zip(files, r):
        them = PRINTED[id(f)][1] if id(f) in PRINTED and type(t) is str else []
        parts, end = [], len(t)
        for s, p in reversed(them):
            if end < len(s) or not s or not t.endswith(s, 0, end):
                break
            parts.append((end - len(s), end, p, 0))
            end -= len(s)
        es.append([ev[N], "str", (ev,), None, t, F.ctl, filled(parts[::-1], len(t), None), tick(), None, None] if type(t) is str else None)
    ev[E] = tuple(es)
    return r


def m_repr(F, ev, func, a, k, aevs, kevs):
    r = func(*a, **k)
    if len(a) == 1:
        for t, q in written([(a[0], aevs[0])], ev[N])[:1]:
            if t == r:
                ev[X] = q[X]
    return r


def m_compare(F, ev, func, a, k, aevs, kevs):
    """_call_reprcompare(operators, results, explanations, operands)"""
    r = func(*a, **k)
    es = rt.all_elems(a[3], aevs[3]) if len(a) == 4 and type(a[3]) is tuple else None
    if es and r not in a[2]:
        i = next((i for i, ok in enumerate(a[1]) if not ok), 0)
        ev[X] = filled(find_all(r, written(list(zip(a[3], es))[i : i + 2], ev[N])), len(r), None)
    elif es:
        ev[X] = [(0, len(r), None, -1)]
    return r


def m_boolop(F, ev, func, a, k, aevs, kevs):
    """_format_boolop(explanations, is_or) puts "and" or "or" between them."""
    r = func(*a, **k)
    parts, at = [], 0
    for t, e in zip(a[0], rt.all_elems(a[0], aevs[0])):
        t = t.replace("%", "%%")
        i = r.find(t, at)
        if i < 0:
            break
        at = i + len(t)
        parts.append((i, at, e, -1 if "%" in t else 0))
    ev[X] = filled(parts, len(r), None)
    return r


def explained(F, ev, func, a, k, aevs, kevs):
    """Model for pytest's _format_explanation: the same pieces of text, laid out differently."""
    r = func(*a, **k)
    vals = []

    def walk(q, depth=0):
        while q is not None and type(q[X]) is not list and q[S] is not None:
            q = q[S]
        if q is None or type(q[X]) is not list or type(q[V]) is not str or depth > 12:
            return False
        for s, t, p, _ in q[X]:
            if p is not None and not walk(p, depth + 1) and p[K] != "const":
                vals.append((q[V][s:t], p))
        return True

    walk(aevs[0])
    parts = [(i, j, q, 0 if q[V] == r[i:j] else -1) for i, j, q, _ in find_all(r, [v for v in vals if v[0].strip()])]
    ev[X] = filled(parts, len(r), None)
    return r
