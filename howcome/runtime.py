"""What the rewritten program calls while it runs: events, frames and shadows.

An *event* is one thing that happened: an addition, an assignment, a test, a
character read from a file. It is a plain list, because millions are made:

    N  node number (where in the source; see nodes.py)
    K  kind: 'op', 'set', 'call', 'test', 'input', ...
    P  events of the operands, in the order of the node's children
    S  the event this value was copied from unchanged, if it was
    V  the value (atoms as they are, everything else as a small snapshot)
    C  the control event: the test, loop round or call this happened under
    X  for text, its parts; for other kinds, whatever they need
    T  a serial number
    E  for tuples, the events of the elements
    W  events that mattered in a weaker sense (what else was compared, how long the list was)

Events point at their causes and nothing points the other way, so the history
of a value that nobody can reach any more is freed by Python itself.

Lists, dicts, sets and objects change over time, so they do not carry events.
They have a *shadow* that holds an event for each element, along with the
element itself. An element's event is only used if the element is still the same
object. Code this module cannot see may change a list; then the shadow notices
and never answers with a stale origin.
"""

import contextlib
import dis
import functools
import gc
import itertools
import operator
import os
import random
import re
import sys
import time
import types
import weakref
from threading import active_count, get_ident
from collections import Counter, OrderedDict, defaultdict, deque
from enum import Enum

from .nodes import FILES, FUNCS, LOST, NODES, lost_fetcher

N, K, P, S, V, C, X, T, E, W = range(10)

tick = itertools.count(1).__next__
getframe = sys._getframe  # run.py puts another one in its place

NUM = frozenset((int, float, bool, complex))
ATOM = frozenset((int, float, bool, complex, str, bytes, type(None)))
PLAIN = ATOM | {list, tuple, dict, set, frozenset, range, deque, defaultdict, OrderedDict, Counter, bytearray, slice}
DICTS = frozenset((dict, defaultdict, OrderedDict, Counter))
FIXED = frozenset((tuple, frozenset, range, slice, type))
FUNCTION = types.FunctionType
METHOD = types.MethodType
MODULE = types.ModuleType
FRAME = types.FrameType
GENERATOR = types.GeneratorType
BUILTIN = types.BuiltinFunctionType
HERE = __file__.rpartition("/")[0] if "/" in __file__ else __file__.rpartition("\\")[0]


def iterable(t):
    return hasattr(t, "__iter__") and t.__iter__ is not None or hasattr(t, "__getitem__")


def user_frames(f):
    """The frames of the program from f outwards, without the recorder's and what runs the recorder."""
    while f is not None:
        if not f.f_code.co_filename.startswith(HERE):
            yield f
            if f.f_code.co_name == "<module>" and f.f_globals.get("__hc0__") is MAIN:
                return
        f = f.f_back


EVERY = 50_000  # events between two looks at the memory


class State:
    def __init__(self):
        self.pend = None  # the call that is about to enter a function
        self.opq = None  # the innermost call in progress
        self.lr = None  # (value, event) of the last return
        self.ly = None  # (value, event, event of the iterator) of the last value an iterator produced
        self.full = False
        self.check = EVERY  # when to call housekeep() next
        self.next = 0  # and when to look at the memory then
        self.sweep = 20_000
        self.bulk = 0  # how many elements the containers have that were noted
        self.bulky = 3_000_000
        self.collect = 25_000_000
        self.budget = 40_000_000  # blocks of memory; 20,000 of them are about a megabyte
        self.srcs = []  # what was read: Source objects
        self.outs = {}  # what was written: name -> list of (text, event)
        self.lost_at = None
        self.thin = False
        self.thread = get_ident()
        self.sent = None  # what was just given to generator.send
        self.fed = None  # the last "fed" event of the call that is in progress
        self.last = None  # (value, event) of what a generator returned last
        self.later = deque(maxlen=1000)  # calls that gave a function of the program to something that may run it later
        self.gave = {}  # id of a value -> (value, event of the coroutine's return)
        self.finals = False  # whether a class of the program has a __del__
        self.seeded = None  # the last call of random.seed
        self.callees = []  # of calls with * or ** that are being put together
        self.depth = 0  # how many calls are in progress, as the program would count them
        self.deepest = 1000


ST = State()
SH = {}  # id of a container -> Shadow
ATTR = {}  # id of an object -> [reference, {attribute: (value, event)}]
MODF = {}  # id of a module -> its Frame
DONE = {}  # id of a generator that has run out -> (reference, event of the loop that used it up)
STARTS = {}  # id of a generator's Python frame -> the call that made it
CACHES = {}  # (id of an lru_cache function, arguments) -> event
NOKW = {}


class Source:
    """A text the program read: a file, standard input, an argument."""

    def __init__(self, name, text=""):
        self.name = name
        self.text = text
        self.id = len(ST.srcs)
        ST.srcs.append(self)


class Shadow:
    __slots__ = ("obj", "vals", "evs", "cur", "hint", "gone", "moved")

    def __init__(self, obj, vals, evs, cur):
        self.obj = obj
        self.vals = vals
        self.evs = evs
        self.cur = cur  # the event of the last change in length
        self.hint = None
        self.gone = None  # what is no longer in it, and the event that took it out
        self.moved = ()  # the last times that elements were moved: (event, index of the first)

    def shift(self, i, n):
        """The elements from index i on have been moved by what `cur` did. The list had n of them before."""
        if i < 0:
            i = max(0, i + n)
        self.moved = (*self.moved[-15:], (self.cur, i))

    def who_moved(self, i, e):
        """What moved an element with event e to index i, if anything did."""
        return next((m for m, k in reversed(self.moved) if k <= i and m[T] > e[T]), None)

    def took(self, *keys):
        """The last change took these out. They are given as hk() has them."""
        if self.gone is None:
            self.gone = {}
        for k in keys[-1000:]:
            self.gone.pop(k, None)
            self.gone[k] = self.cur
        if len(self.gone) > 3000:
            for k in list(self.gone)[:1000]:
                del self.gone[k]


def is_a(o, cls):
    """isinstance, except that it never asks the object: an object may run code when asked for its __class__."""
    return issubclass(type(o), cls)


def _baseline():
    s = Shadow(object(), None, None, None)
    return sys.getrefcount(s.obj)


ALONE = _baseline()


def sweep():
    """Forgets containers that only their shadow still refers to."""
    count = sys.getrefcount
    dead = [i for i, s in list(SH.items()) if count(s.obj) <= ALONE]
    for i in dead:
        SH.pop(i, None)
    if len(ATTR) > 1000:
        for i in [i for i, a in list(ATTR.items()) if type(a[0]) is not weakref.ref and count(a[0]) <= ALONE]:
            ATTR.pop(i, None)
    ST.sweep = max(20_000, 2 * len(SH))
    return len(dead)


def big(n):
    """A container with many elements was made. A few of them that nobody needs any more can fill the memory
    long before there are enough of them for housekeep() to take notice."""
    ST.bulk += n
    if ST.bulk > ST.bulky:
        sweep()
        ST.bulk = sum([len(s.evs or ()) for s in list(SH.values())])
        ST.bulky = max(3_000_000, 2 * ST.bulk)


def tidy():
    """Before something is printed, if a class of the program has a __del__ that may want to print something first."""
    ST.finals = False
    try:
        for _ in range(20):
            if len(SH) > 5000 or not sweep():
                break
    finally:
        ST.finals = True


def housekeep(n):
    """Now and then: collects garbage, forgets dead containers, watches the budget.

    Events do not form cycles (see Call.called), so Python's collector would only waste time walking
    through them; it took most of the running time. It is off while recording, and this stands in for it. Looking
    at everything is put off until the heap has doubled, which keeps the total cost in proportion.

    This is also the only place where one thread makes room for another, unless it waits for something. Python
    itself would switch in the middle of the recorder's work (run.py turns that off), and what is one step for
    the program, such as xs.append(x), would no longer be one.
    """
    if active_count() > 1:
        ST.check = n + min(EVERY, 500)
        time.sleep(0.00005)
        if n < ST.next:
            return
    else:
        ST.check = n + EVERY
    ST.next = n + EVERY
    if sys.getallocatedblocks() > ST.collect:
        gc.collect()
        ST.collect = max(25_000_000, 2 * sys.getallocatedblocks())
    if len(SH) > ST.sweep:
        sweep()
    if not ST.full and (sys.getallocatedblocks() > ST.budget or resident() > 2 * ST.budget / 20_000):
        before = sys.getallocatedblocks()
        thin_out()
        if sys.getallocatedblocks() > 0.75 * before:
            ST.full = True
            ST.lost_at = n
            for nd in NODES:
                nd.kids = lost_fetcher(nd.plan)


def resident():
    """How much memory the process has, in megabytes; 0 where that is hard to find out.

    Python's count of blocks leaves out big ones, such as very long lists.
    """
    try:
        with real_open("/proc/self/statm", "rb") as f:
            return int(f.read().split()[1]) * PAGE
    except (OSError, ValueError):
        return 0


real_open = open
PAGE = os.sysconf("SC_PAGESIZE") / 2**20 if hasattr(os, "sysconf") else 0


def thin_out():
    """Memory is running out: lets go of the weaker causes of everything so far.

    They are what else was compared by max(), the tests that came out false, and the like. They keep
    whole histories alive that the values themselves no longer need, so this can free a great deal.
    """
    ST.thin = True
    sweep()
    for o in gc.get_objects():
        if type(o) is not list or len(o) != 10 or type(o[K]) is not str:
            continue
        if o[K] == "drop" and type(o[P]) is list:
            o[P].clear()
        elif type(o[P]) is tuple:
            if type(o[T]) is int and type(o[N]) is int:
                o[W] = None
                if o[S] is not None and o[K] == "call":
                    o[P] = (None,) * len(o[P])  # what was passed along or passed over; the result has its own trail


# -- values ------------------------------------------------------------------


class Snap(tuple):
    """A small picture of a value: (type name, length, first items). Length -1 means an object."""

    __slots__ = ()


SPOKEN = {"Decimal", "Fraction", "date", "datetime", "time", "timedelta", "PosixPath", "WindowsPath", "UUID", "range"}


STANDARD = {"builtins", "decimal", "_decimal", "fractions", "datetime", "pathlib", "uuid"}


def snap(v, depth=1):
    t = type(v)
    if t in ATOM:
        return v if t is not bytes or len(v) < 400 else v[:400]
    f = SNAPS.get(t)
    if f is None:
        f = SNAPS[t] = snapper(t)
    return f(v, depth)


def glance(x, depth=1):
    """An even smaller picture, for things inside other things."""
    t = type(x)
    if t in ATOM:
        return x
    if t is list or t is tuple or t is set or t in DICTS:
        n = len(x)
        if n > 3 or n and depth <= 0:
            return Snap(("dict" if t in DICTS else t.__name__, n, ()))
        if t in DICTS:
            return Snap(("dict", n, [(glance(k, 0), glance(v, 0)) for k, v in list(x.items())]))
        return Snap((t.__name__, n, [v if type(v) in ATOM else glance(v, 0) for v in list(x)]))
    f = SNAPS.get(t)
    if f is None:
        f = SNAPS[t] = snapper(t)
    return f(x, 0)


def snap_list(v, depth):
    if not depth:
        return Snap(("list", len(v), ()))
    return Snap(("list", len(v), [x if type(x) in ATOM else glance(x) for x in v[:8]]))


def snap_tuple(v, depth):
    if not depth:
        return Snap(("tuple", len(v), ()))
    return Snap(("tuple", len(v), [x if type(x) in ATOM else glance(x) for x in v[:8]]))


def snap_dict(v, depth):
    if not depth:
        return Snap(("dict", len(v), ()))
    try:
        return Snap(("dict", len(v), [(glance(k), glance(x)) for k, x in itertools.islice(v.items(), 8)]))
    except (RuntimeError, KeyError):  # another thread is changing it, or it is in pieces
        return Snap(("dict", len(v), ()))


def snap_set(v, depth):
    return Snap((type(v).__name__, len(v), [glance(x) for x in itertools.islice(v, 8)] if depth else ()))


def snap_repr(v, depth):
    try:
        return Snap(("=", 0, repr(v)))
    except ValueError:  # it has a number in it that is too long to be written out
        return Snap((type(v).__name__, -1, ()))


def snap_bytes(v, depth):
    return Snap(("=", 0, f"bytearray({bytes(v)!r})" if len(v) <= 24 else f"bytearray({bytes(v[:20])!r}…)"))


def snap_class(v, depth):
    return Snap(("=", 0, f"<class {v.__name__}>"))


def snap_function(v, depth):
    return Snap(("=", 0, f"<function {getattr(v, '__name__', '?')}>"))


def snap_module(v, depth):
    return Snap(("=", 0, f"<module {getattr(v, '__name__', '?')}>"))


def snap_exception(v, depth):
    return Snap(("=", 0, describe_exception(v)))


def snapper(t):
    """Picks the function that takes pictures of objects of type t."""
    name = getattr(t, "__name__", "object")
    if name in SPOKEN and getattr(t, "__module__", "").partition(".")[0] in STANDARD:
        return snap_repr
    if t is It:
        return lambda v, depth: Snap((v._cls.__name__, -1, ()))
    if isinstance(t, type) and issubclass(t, Enum):
        return lambda v, depth: Snap(("=", 0, f"{name}.{getattr(v, '_name_', '?')}"))
    if isinstance(t, type):
        if issubclass(t, type):
            return snap_class
        if issubclass(t, BaseException):
            return snap_exception
        if issubclass(t, tuple) and t.__iter__ is tuple.__iter__ and hasattr(t, "_fields"):
            return lambda v, depth: Snap((name, -1, list(zip(t._fields, map(glance, v))) if depth else ()))
    small = Snap((name, -1, ()))
    if "__hc0__" not in getattr(sys.modules.get(getattr(t, "__module__", None)), "__dict__", ()) and not hasattr(t, "__dataclass_fields__"):
        return lambda v, depth: small  # the insides of a library's objects say little
    get = object.__getattribute__
    for c in getattr(t, "__mro__", None) or ():
        if "__dict__" in c.__dict__ and type(c.__dict__["__dict__"]) is property:
            return lambda v, depth: small  # reading it would run the program's code

    def snap_object(v, depth):
        if not depth:
            return small
        try:
            d = get(v, "__dict__")
        except AttributeError:
            return small
        if type(d) is not dict or not d:
            return small
        return Snap((name, -1, [(k, x if type(x) in ATOM else glance(x)) for k, x in itertools.islice(d.items(), 6)]))

    return snap_object


SNAPS = {
    list: snap_list,
    tuple: snap_tuple,
    set: snap_set,
    frozenset: snap_set,
    deque: snap_set,
    bytearray: snap_bytes,
    FUNCTION: snap_function,
    METHOD: snap_function,
    BUILTIN: snap_function,
    MODULE: snap_module,
    **dict.fromkeys(DICTS, snap_dict),
}


def describe_exception(e):
    if type(type(e).__str__) is FUNCTION:  # the program's own; calling it is not ours to do
        text = ", ".join([digits(a) for a in e.args if type(a) in ATOM])
    else:
        try:
            text = str(e)
        except Exception:
            text = "?"
    name = type(e).__name__
    return f"{name}: {text}" if text else name


def hk(k):
    """Something to file a dict key under without running the program's own __hash__."""
    t = type(k)
    if t in ATOM:
        return k
    if t is tuple:
        return tuple([hk(x) for x in k])
    how = HASHED.get(t)
    if how is None:
        how = HASHED[t] = hashed(t)
    if how == "id":
        return id(k)
    if how == "tuple":
        return tuple([hk(x) for x in tuple.__iter__(k)])
    if how == "frozenset":
        return frozenset([hk(x) for x in k])
    if how == "itself":
        return k
    return t, *[hk(getattr(k, n)) for n in how]


HASHED = weakref.WeakKeyDictionary()  # type -> what hk() makes of its objects


def hashed(t):
    f = t.__hash__
    if f is object.__hash__ or getattr(t, "__module__", "").partition(".")[0] in ("datetime", "decimal", "fractions", "uuid", "pathlib"):
        return "itself"
    if t is frozenset:
        return "frozenset"
    if f is tuple.__hash__ and t.__eq__ is tuple.__eq__ and t.__iter__ is tuple.__iter__:
        return "tuple"
    fields = getattr(t, "__dataclass_fields__", None)
    made = lambda f: type(f) is FUNCTION and f.__code__.co_filename == "<string>"
    if fields and made(f) and made(t.__eq__):
        return [n for n, x in fields.items() if x._field_type.name == "_FIELD" and (x.compare if x.hash is None else x.hash)]
    return "id"


def elems(ev, n):
    """The events of a tuple's elements, if the tuple's own event knows them."""
    for _ in range(80):
        if ev is None:
            return None
        es = ev[E]
        if es is not None:
            return es if len(es) == n else None
        ev = ev[S]
    return None


def index_of(o):
    """{id of an element: its event} over what a container holds; None where two elements share an id."""
    out = {}
    t = type(o)
    if t in (list, deque):
        s = SH.get(id(o))
        if s is not None:
            sync(s, o)
            for x, e in zip(s.vals, s.evs):
                out[id(x)] = None if id(x) in out and type(x) in ATOM else e
    elif t in DICTS:
        s = SH.get(id(o))
        if s is not None:
            for x, e, ke in s.evs.values():
                out[id(x)] = None if id(x) in out and type(x) in ATOM else e
            for k in o:
                r = s.evs.get(hk(k))
                if r is not None and r[2] is not None:
                    out[id(k)] = None if id(k) in out else r[2]
    elif t in (set, frozenset):
        s = SH.get(id(o))
        if s is not None:
            for x in o:
                out[id(x)] = s.evs.get(hk(x))
    return out


def sync(s, o):
    """Brings the shadow of a list up to date after code we cannot see may have changed it."""
    vals = s.vals
    if len(vals) == len(o):
        for a, b in zip(vals, o):
            if a is not b:
                break
        else:
            return
    if type(o) is bytearray:  # these are numbers, and which of them went where cannot be told
        n = next((i for i, (a, b) in enumerate(zip(vals, o)) if a is not b), min(len(vals), len(o)))
        s.vals, s.evs = list(o), s.evs[:n] + [None] * (len(o) - n)
        return
    known = {}
    for x, e in zip(vals, s.evs):
        i = id(x)
        known[i] = (x, None if i in known and type(x) in ATOM and known[i][1] is not e else e)
    if s.hint:
        for i, r in s.hint.items():
            known.setdefault(i, r)
        s.hint = None
    new = list(o)
    evs = []
    for i, x in enumerate(new):
        if i < len(vals) and vals[i] is x:
            evs.append(s.evs[i])
        else:
            r = known.get(id(x))
            evs.append(r[1] if r is not None and r[0] is x else None)
    s.vals, s.evs = new, evs


def elem(o, i, v, ev):
    """The event of o[i], which is v. None if it is not known."""
    t = type(o)
    if t is tuple:
        es = elems(ev, len(o))
        return es[i] if es is not None else None
    s = SH.get(id(o))
    if s is None or s.obj is not o:
        if is_a(o, tuple):
            es = elems(ev, len(o))
            return es[i] if es is not None else None
        return None
    if s.vals is None:
        return None
    if i < len(s.vals) and s.vals[i] is v and len(s.vals) == len(o):
        return s.evs[i]
    sync(s, o)
    return s.evs[i] if 0 <= i < len(s.evs) else None


def all_elems(o, ev):
    """Events for every element of a list or tuple, None where unknown."""
    if is_a(o, tuple):
        es = elems(ev, len(o))
        return list(es) if es is not None else [None] * len(o)
    s = SH.get(id(o))
    if s is None or s.obj is not o or s.vals is None:
        return [None] * len(o)
    sync(s, o)
    return list(s.evs)


def new_list(o, evs, cur):
    SH[id(o)] = Shadow(o, list(o), evs, cur)
    if len(o) > 500:
        big(len(o))


def new_dict(o, evs, cur):
    SH[id(o)] = Shadow(o, None, evs, cur)
    if len(o) > 500:
        big(len(o))


def shadow_list(o):
    """The shadow of a list, up to date; made if there was none."""
    s = SH.get(id(o))
    if s is None or s.obj is not o:
        s = SH[id(o)] = Shadow(o, list(o), [None] * len(o), None)
    else:
        sync(s, o)
    return s


def shadow_dict(o):
    s = SH.get(id(o))
    if s is None or s.obj is not o:
        s = SH[id(o)] = Shadow(o, None, {}, None)
    return s


def dict_get(o, k, v):
    """The event of the value under key k, which is v."""
    s = SH.get(id(o))
    if s is None or s.obj is not o:
        return None
    r = s.evs.get(hk(k))
    if r is not None and r[0] is v:
        return r[1]
    if r is None and type(k) not in ATOM and len(s.evs) == len(o) <= 1000:  # a key like it, but not the same object
        same = [t[1] for t in s.evs.values() if t[0] is v]
        if len(same) == 1:
            return same[0]
    if s.hint:
        h = s.hint.get(id(v))
        if h is not None and h[0] is v:
            return h[1]
    return None


def key_event(o, k):
    s = SH.get(id(o))
    if s is None or s.obj is not o:
        return None
    if s.evs is None:
        return None
    r = s.evs.get(hk(k))
    if type(r) is tuple:
        return r[2]
    return r


def gone_event(o, k):
    """The event that took k out of o, if it is not there any more."""
    s = SH.get(id(o))
    return s.gone.get(hk(k)) if s is not None and s.gone is not None and s.obj is o else None


def current(o):
    s = SH.get(id(o))
    return s.cur if s is not None and s.obj is o else None


def attrs_of(obj, make=False):
    a = ATTR.get(id(obj))
    if a is not None:
        r = a[0]
        if (r() if type(r) is weakref.ref else r) is obj:
            return a[1]
    if not make:
        return None
    i = id(obj)
    try:
        r = weakref.ref(obj, lambda _, i=i, pop=ATTR.pop: pop(i, None))
    except TypeError:
        r = obj
    d = {}
    ATTR[i] = [r, d]
    return d


def attr_event(obj, name, v):
    a = ATTR.get(id(obj))
    if a is not None:
        r = a[0]
        if (r() if type(r) is weakref.ref else r) is obj:
            t = a[1].get(name)
            if t is not None and t[0] is v:
                return t[1]
    t = obj if isinstance(obj, type) else type(obj)
    if t.__module__ != "builtins":
        for c in t.__mro__ or ():
            a = ATTR.get(id(c))
            if a is not None:
                t = a[1].get(name)
                if t is not None and t[0] is v:
                    return t[1]
    return None


def as_dict(o, d, ev):
    """d is o.__dict__. Its shadow must not keep anything alive that o itself has let go of."""
    if type(o) is MODULE:
        return
    i = id(o)
    try:
        r = weakref.ref(o, lambda _: changed_dict(i))
    except TypeError:  # some kinds of objects, such as SimpleNamespace, cannot tell when they go
        r = None
    new_dict(d, {k: (v, attr_event(o, k, v), None) for k, v in d.items()}, ev)
    DICTS_OF[i] = r, id(d)


DICTS_OF = {}  # id of an object -> (weak reference, id of its __dict__), if that has a shadow


def changed_dict(i):
    r = DICTS_OF.pop(i, None)
    if r is not None:
        SH.pop(r[1], None)


def whole(o, ev, nid, ctl, depth=3):
    """An event for a container as it is now: it depends on every element."""
    t = type(o)
    if t in ATOM or depth == 0:
        return ev
    if t is bytearray:
        s = SH.get(id(o))
        if s is None or s.obj is not o:
            return ev
        sync(s, o)
        es = s.evs if any(s.evs) else [s.cur]
    elif t in (list, tuple, deque):
        if t is tuple:
            es = all_elems(o, ev)
        else:
            s = SH.get(id(o))
            if s is None or s.obj is not o:
                return ev
            sync(s, o)
            es = s.evs
        if len(o) <= 5000:
            es = [whole(x, e, nid, ctl, depth - 1) for x, e in zip(o, es)]
    elif t in DICTS:
        s = SH.get(id(o))
        if s is None or s.obj is not o:
            return ev
        es = []
        for k, v in o.items():
            r = s.evs.get(hk(k))
            if r is not None:
                es.append(r[2])
                es.append(whole(v, r[1] if r[0] is v else None, nid, ctl, depth - 1))
    elif t in (set, frozenset):
        s = SH.get(id(o))
        if s is None or s.obj is not o:
            return ev
        es = list(s.evs.values())
    else:
        a = attrs_of(o)
        if not a:
            return ev
        es = [e for _, e in a.values()]
    es = [e for e in es if e is not None]
    if not es:
        return ev
    cur = current(o)
    return [nid, "whole", tuple(es), None, snap(o), ctl, None, tick(), None, (ev, cur) if cur is not None else (ev,)]


def idle(s, ev, e):
    """Something was to be added to a container, and it was empty: a note of that, unless the container has got something
    in another way."""
    if s.cur is None or s.cur[K] != "mut":
        s.cur = [ev[N], "idle", (e,), None, None, ev[C], None, tick(), None, (s.cur,)]


def fresh(e, o):
    """e, or if the object it stands for has changed since, a note of what it looks like now."""
    if e is None or type(o) in ATOM or type(e[V]) is not Snap:
        return e
    if type(o) not in PLAIN:
        d = attrs_of(o)
        if d and "*" in d:
            return whole(o, e, e[N], None)
    v = snap(o)
    n = grown(e, o, v)
    if n is not e:
        return n
    if v == e[V] or v[0] == "=" and type(o) is not bytearray:
        return e
    return [e[N], "now", (), e, v, None, None, tick(), e[E], None]


def grown(e, o, v=None):
    """The part of fresh() that costs next to nothing: whether something was added to or taken from a container."""
    cur = current(o)
    if cur is None or cur[K] != "mut" or e is None:
        return e
    t = e
    while t[K] == "kept":  # that it was not replaced does not mean it stayed the same
        t = t[S]
    if cur[T] <= t[T]:
        return e
    return [e[N], "now", (), e, v or snap(o), None, None, tick(), None, (cur,)]


def outdated(picture, k, r):
    """Whether an old picture of a container shows something else at k than r, which is there now."""
    t, n, items = picture
    if t == "=" or not items or n < 0:
        return n == 0 and t != "="
    if type(r) not in ATOM:
        r = glance(r)
    if t == "dict":
        if type(k) not in ATOM:
            k = glance(k)  # comparing it could run code of the program
        for a, b in items:
            if a == k:
                return b != r
        return n <= len(items)
    if type(k) is not int:
        return False
    if k < 0:
        k += n
    return k >= n or 0 <= k < len(items) and items[k] != r


def fresh_all(evs, vals, first=0):
    """evs, with every operand from `first` on as it is now."""
    out = None
    for i, o in enumerate(vals, first):
        if type(o) not in ATOM and i < len(evs):
            e = evs[i]
            if e is not None and type(e) is list:
                f = fresh(e, o)
                if f is not e:
                    if out is None:
                        out = list(evs)
                    out[i] = f
    return evs if out is None else tuple(out)


class Star:
    """The events that *xs or **d put into a call or a display."""

    __slots__ = ("ev", "evs")

    def __init__(self, ev, evs):
        self.ev = ev
        self.evs = evs


# -- calls -------------------------------------------------------------------


class Call:
    """A call in progress, for the function that is entered or called back from it."""

    __slots__ = ("ev", "args", "kw", "aevs", "kevs", "self", "sev", "ctor", "index", "base", "frame", "node")

    def __init__(self, ev, args, kw, aevs, kevs, self_=None, sev=None, ctor=False):
        self.ev = ev
        self.args = args
        self.kw = kw
        self.aevs = aevs
        self.kevs = kevs
        self.self = self_
        self.sev = sev
        self.ctor = ctor
        self.index = None
        self.base = None
        self.frame = None  # of the function, once it is entered

    def called(self):
        """The control event of the function that is entered.

        It is not the call's own event. That one will point at the return statement, which points back
        here through its control events, and events that go in circles are never freed.
        """
        b = self.base
        if b is None:
            ev = self.ev
            b = self.base = [ev[N], "called", (), None, None, ev[C], None, tick(), None, None]
        return b

    def find(self, v):
        """The event of a value that is one of the arguments, or inside one."""
        for x, e in zip(self.args, self.aevs):
            if x is v:
                return e
        for k, x in self.kw.items():
            if x is v:
                return self.kevs.get(k)
        if v is self.self:
            return self.sev
        if self.index is None:
            self.index = {}
            for o, oe in list(zip(self.args, self.aevs)) + [(self.self, self.sev)]:
                if type(o) in (list, dict, set, deque, defaultdict, OrderedDict, Counter, frozenset) and len(o) < 100_000:
                    for i, e in index_of(o).items():
                        self.index[i] = None if i in self.index else e
                elif type(o) is tuple:
                    for x, e in zip(o, all_elems(o, oe)):
                        self.index[id(x)] = None if id(x) in self.index and type(x) in ATOM else e
        return self.index.get(id(v))


def invoke(ev, fn, args, kw, aevs, kevs=NOKW, self_=None, sev=None, ctor=False):
    """Calls code that may or may not be ours, and links the result to its return statement if it is."""
    outer, given = ST.opq, ST.fed
    ST.fed = None
    ST.opq = ST.pend = c = Call(ev, args, kw, aevs, kevs, self_, sev, ctor)
    ST.lr = None
    d = ST.depth = ST.depth + 1
    try:
        if d >= ST.deepest and d - 1 < ST.deepest:
            d = too_deep(d)
        r = fn(*args, **kw)
    finally:
        ST.depth = d - 1
        ST.opq = outer
        ST.pend = None
    if ST.ly is not None and ST.ly[0] is not r:
        fed()
    if ST.fed is not None:  # it went through a generator of the program, up to here
        ev[W] = (*(ev[W] or ()), ST.fed)
        for x in args:
            if type(x) is GENERATOR and x.gi_frame is None:
                run_out(x, 1, ev[N], None)
    ST.fed = given
    lr = ST.lr
    if (lr is None or lr[0] is not r) and c.frame is not None and c.frame.ret is not None and c.frame.ret[0] is r:
        lr = c.frame.ret
    if lr is not None:
        ST.lr = None
        if lr[0] is r and not ctor:
            ev[S] = lr[1]
            return r
        if type(r) is bool:  # such as a != b, answered by an __eq__ of the program
            ev[W] = (ev[W] or ()) + (lr[1],)
    if ev[S] is None and not ctor:
        if r is None and c.frame is not None and lr is None:
            ev[S] = [c.node, "fell", (), None, None, c.frame.ctl, None, tick(), None, None]
        else:
            enrich(ev, r, c)
    return r


def too_deep(d):
    """Python's limit counts frames, and there are several of the recorder's to each of the program's.

    So the real limit is set higher, and the one that the program knows is kept here. With several threads
    the count is a mixture of all of theirs, so then the frames of this one are counted.
    """
    if active_count() > 1:
        n = sum(1 for _ in user_frames(getframe()))
        if n < min(d, ST.deepest - 50):
            return n
    raise RecursionError("maximum recursion depth exceeded")


def text_parts(r, args, aevs):
    """Finds a result's text inside a text argument. Used for functions we have no model of."""
    for a, e in zip(args, aevs):
        if type(a) is str and e is not None and r and len(a) >= len(r):
            i = a.find(r)
            if i >= 0 and (len(r) > 1 or a.count(r) == 1):
                return [(0, len(r), e, i)]
    return None


def woven(r, args, aevs, at=0):
    """The parts of a text that has the words of an argument in the same order, but other space between them:
    wrapped, indented, or filled."""
    for a, e in zip(args, aevs):
        if type(a) is not str or e is None or len(a) < 8:
            continue
        parts, i, n, total = [], at, 0, 0
        for m in WORDS.finditer(r):
            total += 1
            w = m.group()
            j = a.find(w, i, i + 200 + len(w))
            if j >= 0:
                parts.append((m.start(), m.end(), e, j))
                i = j + len(w)
                n += 1
        if n > 1 and n >= 0.8 * total:
            return parts
    return None


def digits(n):
    """A number as text, or nothing if it is longer than Python writes out."""
    try:
        return str(n)
    except ValueError:
        return ""


def text_made_of(r, args, aevs):
    """The other way round: finds text arguments, and numbers written out, inside a result."""
    known = []
    for a, e in zip(args, aevs):
        if e is None:
            continue
        if type(a) is str:
            if len(a) > 1 or r.count(a) == 1:
                known.append((a, e, 0))
        elif type(a) in NUM and type(a) is not bool:
            t = digits(a)
            if len(t) > 1 or r.count(t) == 1:
                known.append((t, e, -1))
    parts = []
    for t, e, how in sorted(known, key=lambda x: -len(x[0])):
        i = r.find(t) if t else -1
        if i >= 0 and all(i >= b or i + len(t) <= a for a, b, _, _ in parts):
            parts.append((i, i + len(t), e, how))
    return sorted(parts, key=lambda p: p[0]) or None


WORDS = re.compile(r"\S+")
HANDED = frozenset("result get get_nowait gather wait_for run map as_completed".split())


def gave(ev, r):
    """The event of a value that came by way of another thread, a coroutine or a queue."""
    if not ST.gave or NODES[ev[N]].label not in HANDED:
        return None
    g = ST.gave.get(id(r))
    return g[1] if g is not None and g[0] is r else None


def hand_over(v, e):
    if len(ST.gave) > 1000:
        ST.gave.clear()
    ST.gave[id(v)] = (v, e)


def enrich(ev, r, c):
    """What can still be said about the result of a function we cannot see into."""
    t = type(r)
    if t in NUM or r is None:
        if r is not None and ST.gave:
            ev[S] = gave(ev, r)
        return
    args, aevs = c.args, c.aevs
    if c.kw:
        args = (*args, *c.kw.values())
        aevs = (*aevs, *[c.kevs.get(k) for k in c.kw])
    if t is str:
        for a, e in zip(args, aevs):
            if a is r and e is not None:
                ev[X] = [(0, len(r), e, 0)]
                return
        ev[X] = text_parts(r, args, aevs)
        if ev[X] is None:
            e = c.find(r) or gave(ev, r)
            if e is not None:
                ev[S] = e
            elif len(r) < 10_000:
                parts = woven(r, args, aevs) or text_made_of(r, args, aevs)
                if parts:
                    at = 0
                    ev[X] = []
                    for p in parts:
                        if p[0] > at:
                            ev[X].append((at, p[0], None, -1))
                        ev[X].append(p)
                        at = p[1]
                    if at < len(r):
                        ev[X].append((at, len(r), None, -1))
        return
    e = c.find(r) or gave(ev, r)
    if e is not None:
        ev[S] = e
        return
    if t is list or t is tuple:
        if 0 < len(r) < 100_000:
            evs = []
            text = next(((a, e) for a, e in zip(args, aevs) if type(a) is str and e is not None), None)
            at = 0
            for i, x in enumerate(r):
                e = None
                if type(x) is str:
                    if text is not None and x:
                        j = text[0].find(x, at)
                        ps = [(0, len(x), text[1], j)] if j >= 0 else woven(x, text[:1], text[1:], at)
                        if ps:
                            e = [ev[N], "str", (ev,), None, x, ev[C], ps, tick(), None, None]
                            at = ps[-1][3] + ps[-1][1] - ps[-1][0]
                elif type(x) not in NUM and x is not None:
                    e = c.find(x)
                if e is None and type(x) is not list:
                    e = c.find(x)
                evs.append(e if e is not None else [ev[N], "item", (ev,), None, snap(x), ev[C], i, tick(), None, None])
            if t is list:
                new_list(r, evs, ev)
            else:
                ev[E] = tuple(evs)
        return
    if is_a(r, BaseException):
        message(r, args, aevs, ev)
        return
    f = getattr(t, "__dataclass_fields__", None)
    if f is None:
        f = getattr(t, "_fields", None)
    if f is not None and t.__module__ != "ast":
        fields_from_args(ev, r, t, tuple(f), c)


def fields_from_args(ev, r, t, names, c):
    """Dataclasses and named tuples: generated constructors that store their arguments."""
    evs = {}
    if hasattr(t, "__dataclass_fields__"):
        names = tuple(n for n, f in t.__dataclass_fields__.items() if f.init and f._field_type.name != "_FIELD_CLASSVAR")
    for n, e in zip(names, c.aevs):
        evs[n] = e
    evs.update(c.kevs)
    if is_a(r, tuple):
        made = attrs_of(t) or {}  # what the class body gave as defaults
        ev[E] = tuple([evs[n] if n in evs else made[n][1] if n in made else None for n in names])
        return
    d = attrs_of(r, True)
    for n, e in evs.items():
        if n not in d and e is not None:
            v = getattr(r, n, None)
            d[n] = (v, [ev[N], "field", (e,), e, snap(v), ev[C], None, tick(), None, None])
    if hasattr(t, "__dataclass_fields__"):
        for n in names:
            e = None if n in d or n in evs else default_of(t, n)
            if e is not None:
                v = getattr(r, n, None)
                d[n] = (v, [e[N], "field", (), None, snap(v), None, None, tick(), None, None])


def default_of(t, name):
    """The event of the default_factory of a field."""
    for c in t.__mro__:
        a = attrs_of(c)
        if a and ("default", name) in a:
            return a["default", name][1]
    return None


# -- iteration ---------------------------------------------------------------


def offer(v, e, own):
    """An iterator of the program has a value for whoever runs it. Our own code takes it away at once."""
    if ST.ly is not None:
        fed()
    n = tick()
    if n > ST.check:
        housekeep(n)
    ST.ly = (v, e, own)


def fed():
    """Nobody took the last value, so it went into code that we cannot see into, such as statistics.mean.

    Then all that is known of what comes out there is that it was made from this iterator, whose event `own`
    is. So the iterator gets a list of what it gave: the last value, and what came before.
    """
    ly, ST.ly = ST.ly, None
    if ly is None:  # another thread was quicker
        return
    _, e, own = ly
    if e is None or own is None or ST.full:
        return
    w = own[W] or ()
    old = None
    if w and w[-1] is not None and w[-1][K] == "fed":
        w, old = w[:-1], w[-1]
    ST.fed = [own[N], "fed", (e, old), None, None, None, None, tick(), None, None]
    own[W] = (*w, ST.fed)


class It:
    """An iterator that also says where each value came from.

    enumerate(), zip(), map(), filter() and friends return one of these in
    recorded code. It passes for the type it stands in for.
    """

    _native = None
    _size = None

    def __init__(self, pairs, cls, own=None):
        self._pairs = pairs
        self._cls = cls
        self._own = own

    def __getattr__(self, name):
        if self._native is None or name[:2] == "__":
            raise AttributeError(f"'{self._cls.__name__}' object has no attribute '{name}'")
        return getattr(self._native, name)

    def __iter__(self):
        return self

    def __next__(self):
        v, e = next(self._pairs)
        offer(v, e, self._own)
        if self._size:
            self._size -= 1
        return v

    def __length_hint__(self):
        return self._size or 0

    @property
    def __class__(self):
        return self._cls

    def __reduce__(self):
        rest = list(self._pairs)
        self._pairs = iter(rest)
        return iter, ([v for v, _ in rest],)

    def __repr__(self):
        return f"<{self._cls.__name__} object at {id(self):#x}>"


FILES_IN = {}  # id of an open file -> FileIn


class FileIn:
    __slots__ = ("ref", "src", "pos")

    def __init__(self, f, src):
        self.ref = weakref.ref(f, lambda _, i=id(f): FILES_IN.pop(i, None))
        self.src = src
        self.pos = 0

    def take(self, text, nid, ev, ctl):
        """The event for text that was just read from this file."""
        n = len(text)
        a = self.pos
        t = self.src.text
        if a >= 0 and t[a : a + n] != text:
            a = t.find(text, a) if n > 1 else -1
        if a >= 0:
            self.pos = a + n
        return [nid, "input", (ev,), None, text, ctl, ("in", self.src.id, a, a + n), tick(), None, None]


def file_in(f):
    r = FILES_IN.get(id(f))
    return r if r is not None and r.ref() is f else None


def pairs(o, ev, F, nid):
    """Iterates over o, giving each value together with its event.

    Python's own iterator is made right away, as a for loop would, and the generators below only run it.
    """
    f = PAIRS.get(type(o))
    if f is not None:
        return f(o, ev, F, nid, iter(o))
    if type(o) is It:
        return it_ours(o, ev, F, nid)
    t = type(o)
    if is_a(o, (list, tuple)) and t.__iter__ in (list.__iter__, tuple.__iter__):
        return it_list(o, ev, F, nid, iter(o))
    if is_a(o, dict) and t.__iter__ is dict.__iter__:
        return it_dict(o, ev, F, nid, iter(o))
    if file_in(o) is not None:
        return it_file(o, ev, F, nid)
    return it_other(iter(o), ev, F, nid)


class Steps:
    """An iterator made of a function that gives the next value, or raises StopIteration.

    A generator would be simpler, but is dead after an error. next() on a map() goes on after one.
    """

    __slots__ = ("step",)

    def __init__(self, step):
        self.step = step

    def __iter__(self):
        return self

    def __next__(self):
        return self.step()


class Later:
    """What `async for` runs over: passes every value on, and tells the frame about it."""

    def __init__(self, F, nid, it, e):
        self.F = F
        self.nid = nid
        self.it = it
        F.lq = e
        F.li = -1

    def __aiter__(self):
        return self

    async def __anext__(self):
        F = self.F
        if ST.ly is not None:
            fed()
        ST.lr = None
        a = self.it.__anext__()
        if not hasattr(type(a), "__await__") and type(a) is not GENERATOR:
            raise TypeError(f"'async for' received an invalid object from __anext__: {type(a).__name__}")
        v = await a
        F.li = i = F.li + 1
        F.lx = v
        ly, lr, gave = ST.ly, ST.lr, ST.gave.get(id(v))
        ST.ly = ST.lr = None
        e = next((q[1] for q in (ly, lr, gave) if q is not None and q[0] is v), None)
        F.le = e if e is not None else item(self.nid, F.lq, v, F, i)
        return v


def rounds_later(F, nid, o, e):
    if not hasattr(type(o), "__aiter__"):
        return o  # Python has something to say about that
    it = o.__aiter__()
    return Later(F, nid, it, e) if hasattr(type(it), "__anext__") else o


def run_out(it, i, nid, ev):
    """An iterator gave nothing more. If it gave nothing at all, somebody may have gone through it before."""
    if i:
        try:
            r = weakref.ref(it)
        except TypeError:  # such as a map or a zip; it holds little when it is at its end
            r = lambda: it
        while len(DONE) > 1000:
            del DONE[next(iter(DONE))]
        DONE[id(it)] = r, [nid, "used", (), None, None, None, None, tick(), None, None]
    elif ev is not None:
        d = DONE.get(id(it))
        if d is not None and d[0]() is it:
            ev[W] = (ev[W] or ()) + (d[1],)


def it_ours(o, ev, F, nid):
    i = 0

    def step():
        nonlocal i
        try:
            v = next(o)
        except StopIteration:
            run_out(o, i, nid, ev)
            raise
        i += 1
        ly, ST.ly = ST.ly, None
        return v, ly[1] if ly is not None and ly[0] is v else None

    return Steps(step)


def item(nid, ev, v, F, i):
    """An element whose own origin is not known: it came out of ev."""
    return [nid, "item", (ev,), None, snap(v), F.ctl, i, tick(), None, None]


def it_list(o, ev, F, nid, it):
    i = 0
    for v in it:
        e = elem(o, i, v, ev)
        yield v, e if e is not None else item(nid, ev, v, F, i)
        i += 1


def it_range(o, ev, F, nid, it):
    i = 0
    c = F.ctl
    for v in it:
        yield v, [nid, "count", (ev,), None, v, c, i, tick(), None, None]
        i += 1


def it_str(o, ev, F, nid, it):
    c = F.ctl
    i = 0
    for v in it:
        yield v, [nid, "str", (ev,), None, v, c, [(0, 1, ev, i)], tick(), None, None]
        i += 1


def it_dict(o, ev, F, nid, it):
    i = 0
    for k in it:
        e = key_event(o, k)
        yield k, e if e is not None else item(nid, ev, k, F, i)
        i += 1


def it_set(o, ev, F, nid, it):
    s = SH.get(id(o))
    known = s.evs if s is not None and s.obj is o else {}
    i = 0
    for k in it:
        e = known.get(hk(k))
        yield k, e if e is not None else item(nid, ev, k, F, i)
        i += 1


def it_view(o, ev, F, nid, it):
    s = SH.get(id(o))
    d = s.vals if s is not None and s.obj is o else None
    kind = type(o).__name__
    i = 0
    for x in it:
        e = None
        if d is not None:
            if kind[-5:] == "items":  # those of an OrderedDict are called odict_items
                k, v = x
                e = [nid, "tuple", (), None, snap(x), F.ctl, None, tick(), (key_event(d, k), dict_get(d, k, v)), (ev,)]
            elif kind[-4:] == "keys":
                e = key_event(d, x)
            else:
                e = dict_value_event(s, d, i, x)
        yield x, e if e is not None else item(nid, ev, x, F, i)
        i += 1


def dict_value_event(s, d, i, x):
    if s.hint is None:
        s.hint = list(d)
    if i < len(s.hint):
        return dict_get(d, s.hint[i], x)
    return None


def it_file(o, ev, F, nid):
    f = file_in(o)
    for line in o:
        yield line, f.take(line, nid, ev, F.ctl)


def it_other(it, ev, F, nid):
    """Generators and iterators of any other kind."""
    i = 0

    def step():
        nonlocal i
        if ST.ly is not None:
            fed()
        ST.lr = None
        try:
            v = next(it)
        except StopIteration:
            run_out(it, i, nid, ev)
            raise
        ly, lr = ST.ly, ST.lr
        ST.ly = ST.lr = None
        if ly is not None and ly[0] is v:
            e = ly[1]
        elif lr is not None and lr[0] is v:
            e = lr[1]
        else:
            e = None
        i += 1
        return v, e if e is not None else item(nid, ev, v, F, i - 1)

    return Steps(step)


PAIRS = {
    list: it_list,
    tuple: it_list,
    deque: it_list,
    bytearray: it_list,
    range: it_range,
    str: it_str,
    dict: it_dict,
    defaultdict: it_dict,
    OrderedDict: it_dict,
    Counter: it_dict,
    set: it_set,
    frozenset: it_set,
    **{type(getattr(d, name)()): it_view for d in ({}, OrderedDict()) for name in ("keys", "values", "items")},
}


# -- exceptions --------------------------------------------------------------


HELD = {}  # id of an exception -> (weak reference or its args, its type, its event, the arguments of the call that raised it)
ARGS = BaseException.args.__get__


class Held:
    """What is noted about an exception where it has to be kept in the exception itself."""

    __slots__ = ("note",)

    def __init__(self, note):
        self.note = note

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        return type(None), ()


def hold(e, ev, given):
    """Notes the event of an exception. The program can look at what is in an exception, so it is kept beside it."""
    i, args = id(e), ARGS(e)
    try:
        r = weakref.ref(e, lambda _, pop=HELD.pop: pop(i, None))
    except TypeError:  # those that come with Python
        r = args
        while len(HELD) > 300:
            HELD.pop(next(iter(HELD)), None)
        if not args:  # it could not be told from another one in the same place
            try:
                e.__hc__ = Held((None, None, ev, given))
            except AttributeError:
                pass
            return
    HELD[i] = r, type(e), ev, given


def held(e):
    """(event, arguments of the call) of an exception, if they are known."""
    r = HELD.get(id(e))
    if r is None or r[1] is not type(e) or (r[0]() is not e if type(r[0]) is weakref.ref else r[0] is not ARGS(e)):
        h = getattr(e, "__dict__", {}).get("__hc__")
        if type(h) is not Held:
            return None, ()
        r = h.note
    return r[2:]


def exception_event(e):
    """The event of an exception: which operation raised it, and with which operands."""
    old = held(e)[0]
    if old is not None:
        return old
    user = rec = None
    keys = ()
    tb = e.__traceback__
    while tb is not None:
        f = tb.tb_frame
        if f.f_code.co_filename.startswith(HERE):
            if rec is None and "nid" in f.f_locals:
                rec = f.f_locals
            if f.f_locals.get("key") is not None and type(f.f_locals.get("kes")) is list:
                keys = [k for k in f.f_locals["kes"] if k[V] is None][:1]  # sorted(xs, key=...) cannot compare None
        elif frame_of(f) is not None:
            user, rec, keys = tb, None, ()
        tb = tb.tb_next
    F = frame_of(user.tb_frame) if user is not None else None
    evs, nid, ctl = (), 0, None
    if F is not None:
        ctl = F.ctl
        if rec is not None:
            nid = rec["nid"]
            nd = NODES[nid]
            evs = rec.get("evs")
            if evs is None:
                try:
                    evs = nd.kids(F)
                except IndexError:
                    evs = ()
        elif nid := native_at(user):
            try:
                evs = NODES[nid].kids(F)
            except IndexError:  # they have been used already
                evs = ()
        elif F.s:
            evs = tuple(x for x in F.s if type(x) is list)[-1:]
            nid = evs[0][N] if evs else 0
        if not nid:
            nid = node_at(user)
    evs = tuple(x.ev if type(x) is Star else x for x in evs)
    if rec is not None and NODES[nid].kind == "set" and len(evs) > 1 and type(rec.get("o")) in PLAIN:  # xs[5] = 1
        evs = (evs[0], fresh(evs[1], rec["o"]), *evs[2:])
    ev = [nid, "exc", evs, None, Snap(("=", 0, describe_exception(e))), ctl, None, tick(), None, None]
    if type(e) is KeyError and rec is not None and type(rec.get("o")) in DICTS and "k" in rec:
        absent(ev, rec["o"], rec["k"])
    if len(evs) == 1 and evs[0] is not None and evs[0][K] in ("raise", "assert"):
        ev[S] = evs[0]
    if keys and type(e) is TypeError:
        ev[W] = tuple(keys)
    c = e.__context__
    if c is not None and ev[S] is None:  # pytest.raises() did not like that one
        if (said := describe_exception(c).partition(": ")[2]) and len(said) > 3 and said in ev[V][2]:
            ev[W] = (*(ev[W] or ()), exception_event(c))
    hold(e, ev, rec["a"] if rec is not None and type(rec.get("a")) is tuple else ())
    return ev


def absent(ev, o, k):
    """Notes on an event that k was not in o, and what took it out if it ever was."""
    was = gone_event(o, k)
    ev[X] = ("absent", like(o, k), was is not None)
    ev[W] = (was or current(o),)


def frame_of(f):
    """The recorder's frame for a frame of the program."""
    code = f.f_code
    for n in reversed(code.co_varnames + code.co_cellvars):  # the latter if a function in it uses its variables
        if n[:3] == "@hc" and n in f.f_locals:
            return f.f_locals[n]
    if code.co_name == "<module>" or not code.co_flags & 1:
        r = f.f_globals.get("__hc0__")
        return r if type(r) is Frame else None
    return None


def native_at(tb):
    """The call that Python makes by itself in this place, such as eval(), if there is one."""
    code, at = tb.tb_frame.f_code, tb.tb_lasti
    key = code, at, "native"
    if key not in NAMES_AT:
        found, here = 0, (0, 0, 0, 0)
        if hasattr(code, "co_positions"):
            a, c, b, d = next(itertools.islice(code.co_positions(), at // 2, None), here)
            here = a, b, c, d
        for n in NODES:
            if n.kind not in ("call", "opaque") or FILES[n.file][0] != code.co_filename:
                continue
            if n.pos == here or not here[0] and n.label in ("eval", "exec") and n.pos[0] == tb.tb_lineno:
                found = n.id
        NAMES_AT[key] = found
    return NAMES_AT[key]


def node_at(tb):
    """The statement on the line where the traceback points."""
    return statement_at(tb.tb_frame.f_code.co_filename, tb.tb_lineno)


def statement_at(path, line):
    best = 0
    if line is None:
        return best
    for n in NODES:
        if n.stmt == n.id and n.pos[0] <= line <= n.pos[2] and FILES[n.file][0] == path:
            if not best or n.pos[0] >= NODES[best].pos[0]:
                best = n.id
    return best


def clean_traceback(e):
    """Takes the recorder's own frames out of a traceback."""
    tb = e.__traceback__
    while tb is not None and tb.tb_frame.f_code.co_filename.startswith(HERE):
        tb = tb.tb_next
    e.__traceback__ = tb
    before = None
    while tb is not None:
        n = tb.tb_next
        ours = []
        while n is not None and n.tb_frame.f_code.co_filename.startswith(HERE):
            ours.append(n.tb_frame)
            n = n.tb_next
        if ours:
            tb.tb_next = n
            at = relocated(tb, ours) if hasattr(CARRY, "co_positions") else None
            if at is not None:
                tb = types.TracebackType(n, tb.tb_frame, *at)
                if before is None:
                    e.__traceback__ = tb
                else:
                    before.tb_next = tb
        before, tb = tb, n


def relocated(tb, ours):
    """Where Python says an error happened, if one call of the recorder does what takes Python several steps.

    x.foo() has become one call that also looks foo up. If there is no foo, Python blames x.foo and not the call.
    In x.foo += 1, it blames x.foo if the result cannot be stored.
    """
    codes = [f.f_code for f in ours[:2]]
    if ours[-1].f_code is find_method.__code__:
        return name_before(tb.tb_frame.f_code, tb.tb_lasti, "LOAD_CONST", ours[-1].f_locals["name"])
    if codes[0] is Frame.az.__code__ and codes[-1] in [f.__code__ for f in (Frame.set_attr, Frame.set_item, Frame.set_slice)]:
        return name_before(tb.tb_frame.f_code, tb.tb_lasti, "LOAD_", ("a1", "a2", "a3"))


NAMES_AT = {}


def name_before(code, at, how, name):
    """The place of the last use of a name before `at`. rewrite.py has given it the position that is to be blamed."""
    key = code, at, name
    if key not in NAMES_AT:
        found = None
        ops = [op for op in dis.get_instructions(code) if op.offset <= at]
        for op in reversed(ops[:-1]):
            if type(name) is str and op.opname.startswith("CALL"):
                break
            if op.opname.startswith(how) and (op.argval == name or type(name) is tuple and op.argval in name):
                found = op.offset, op.positions.lineno
                if type(name) is tuple:
                    break  # and of a method, the first: the others are arguments
        NAMES_AT[key] = found
    return NAMES_AT[key]


# -- frames ------------------------------------------------------------------


def is_function(f):
    return type(f) is FUNCTION or type(f) is METHOD


class Frame:
    __slots__ = (
        "v",  # events of the variables
        "s",  # events of the operands waiting for their operation
        "ctl",  # the current control event
        "cs",  # control events by nesting depth
        "m",  # the module's frame
        "q",  # values waiting to be assigned: (value, event)
        "w",  # events of the context managers just entered
        "wv",  # and what they gave, if that goes to more than a name
        "at_line",  # where the error happened that was caught last
        "wok",  # whether the body of the last with ran to its end
        "soft",  # whether it may hold back an exception
        "gs",  # frames of comprehensions being evaluated
        "cvs",  # middle values of chained comparisons
        "lx",
        "le",
        "li",
        "lq",  # loop: value, its event, round, event of the iterable
        "how",  # how its last round ended
        "acc",
        "keys",
        "hks",  # what the elements of a set or the keys of a dict are filed under
        "drop",
        "ret",  # what was returned, in case a finally or the end of a with runs after that
        "own",  # the event of the generator that this is the frame of
        "it0",  # comprehensions: events of the elements, of the keys, of failed tests, first iterable
        "__weakref__",
    )

    def __init__(self, module=None, ctl=None):
        self.v = {}
        self.s = []
        self.ctl = ctl
        self.cs = {0: ctl}
        self.m = module or self
        self.ret = self.own = None

    def __getattr__(self, name):
        """Most frames never need these, so they are made on first use."""
        if name in ("q", "w", "gs", "cvs"):
            r = []
            setattr(self, name, r)
            return r
        if name == "wv":
            self.wv = {}
            return self.wv
        if name == "wok":
            return 0
        raise AttributeError(name)

    # Operands. A node's kids(frame) gives their events; see nodes.fetcher.

    def k(self, nid, v):
        self.s.append(NODES[nid].info)
        return v

    def n(self, nid, v):
        self.s.append(self.v.get(NODES[nid].info))
        return v

    def nf(self, nid, v, owner):
        self.s.append(owner.v.get(NODES[nid].info))
        return v

    def ng(self, nid, v):
        self.s.append(self.m.v.get(NODES[nid].info))
        return v

    def nc(self, nid, v):
        nd = NODES[nid]
        e = self.v.get(nd.info)
        self.s.append(e if e is not None else self.m.v.get(nd.label))
        return v

    def x(self, v):
        """The end of an expression whose value goes nowhere we follow."""
        self.s.pop()
        ST.lr = None
        return v

    def r(self, nid, v):
        """An expression that ran natively."""
        evs = NODES[nid].kids(self)
        ev = [nid, "call", evs, None, snap(v), self.ctl, None, tick(), None, None]
        if type(v) is list and ST.gave:
            new_list(v, [r[1] if (r := ST.gave.get(id(x))) is not None and r[0] is x else None for x in v], ev)
        lr = ST.lr
        if lr is not None:
            ST.lr = None
            if lr[0] is v:
                ev[S] = lr[1]
        self.s.append(ev)
        return v

    def lc(self, nid, v):
        """locals(), vars() and dir(), without the recorder's own variables."""
        if type(v) is list:
            v = [k for k in v if k[:3] != "@hc" and k != "__hc0__"]
        elif type(v) is dict and any(type(k) is str and k[:3] == "@hc" for k in v):
            v = {k: x for k, x in v.items() if k[:3] != "@hc"}
        if type(v) is dict:
            evs = {k: (x, self.v.get(k), None) for k, x in v.items() if self.v.get(k) is not None}
            if self.m is not self:
                new_dict(v, evs, None)
        return self.r(nid, v)

    # -- operators

    def bo(self, nid, a, b):
        if type(a) in NUM and type(b) in NUM:
            nd = NODES[nid]
            r = nd.fn(a, b)
            e = nd.kids(self)
            self.s.append([nid, "op", e, None, r, self.ctl, None, tick(), None, None])
            return r
        nd = NODES[nid]
        evs = fresh_all(nd.kids(self), (a, b))
        ev = [nid, "op", evs, None, None, self.ctl, None, tick(), None, None]
        r = binary(ev, nd.fn, nd.label, a, b, evs, self)
        ev[V] = snap(r)
        self.s.append(ev)
        return r

    def uo(self, nid, a):
        nd = NODES[nid]
        evs = nd.kids(self)
        if type(a) in PLAIN and type(a) not in ATOM and nd.label != "not ":
            evs = (fresh(evs[0], a),)
        ev = [nid, "op", evs, None, None, self.ctl, None, tick(), None, None]
        if type(a) in PLAIN:
            r = nd.fn(a)
            if nd.label == "not ":
                ev[W] = (current(a),)
                ev[P] = (grown(evs[0], a),)
        else:
            r = invoke(ev, nd.fn, (a,), NOKW, evs, NOKW, a, evs[0])
            if nd.label == "not ":
                ev[S] = None
        ev[V] = snap(r)
        self.s.append(ev)
        return r

    def mk(self):
        self.s.append(None)
        self.s.append(MARK)
        return None

    def since_mark(self):
        s = self.s
        i = len(s) - 1
        while s[i] is not MARK:
            i -= 1
        r = tuple(s[i + 1 :])
        del s[i - 1 :]
        return r

    def link(self, nid, i, a, b):
        self.cvs.append(b)
        fn = NODES[nid].info[i]
        if type(a) in PLAIN and type(b) in PLAIN:
            return fn(a, b)
        ev = [nid, "op", (), None, None, self.ctl, None, tick(), None, None]
        return invoke(ev, fn, (a, b), NOKW, (self.s[-2], self.s[-1]), NOKW, a, self.s[-2])

    def c1(self, nid, i, a, b):
        return self.link(nid, i, a, b)

    def c2(self, nid, i, b):
        return self.link(nid, i, self.cvs.pop(), b)

    def ce(self, nid, r):
        self.cvs.pop()
        evs = self.since_mark()
        ST.lr = None
        self.s.append([nid, "op", evs, None, snap(r), self.ctl, None, tick(), None, None])
        return r

    def bl(self, nid, r):
        evs = self.since_mark()
        last = evs[-1]
        ST.lr = None
        self.s.append([nid, "bool", evs, last, snap(r), self.ctl, None, tick(), None, None])
        return r

    def fr(self, v):
        """An operand of `and` and `or` that is a variable: as it is now."""
        if type(v) not in ATOM:
            self.s[-1] = fresh(self.s[-1], v)
        return v

    def blt(self, nid, r):
        """The same where only the truth of the result matters."""
        evs = self.since_mark()
        ST.lr = None
        if type(r) is bool:
            self.s.append([nid, "bool", evs, evs[-1], r, self.ctl, None, tick(), None, None])
            return r
        nd = NODES[nid]
        last = grown(evs[-1], r)
        v = snap(r)
        if len(evs) < len(nd.ch):  # the last one settled it, so it has been asked already
            t = nd.label == "or"
        else:
            t = True if r else False
            ST.lr = None
        w = (current(r),) if type(r) in PLAIN and type(r) not in ATOM else None
        self.s.append([nid, "bool", (*evs[:-1], last), last, v, self.ctl, None, tick(), None, w])
        return t

    def cet(self, nid, r):
        """Like ce() where only the truth of the result matters."""
        t = r
        if type(r) is not bool:
            i = len(self.s) - 1
            while self.s[i] is not MARK:
                i -= 1
            t = len(self.s) - 1 - i == len(NODES[nid].ch) and bool(r)
        self.ce(nid, r)
        return t

    def tv(self, v):
        r = True if v else False
        ST.lr = None
        if type(v) not in ATOM:
            self.s[-1] = grown(self.s[-1], v)
        self.s.append(r)
        return r

    def ie(self, nid, r):
        s = self.s
        e = s.pop()
        yes = s.pop()
        t = s.pop()
        if type(r) not in ATOM:
            e = fresh(e, r)
        s.append([nid, "ifexp", (t, e, None) if yes else (t, None, e), e, snap(r), self.ctl, None, tick(), None, None])
        return r

    # -- attributes and items

    def at(self, nid, o, name):
        evs = NODES[nid].kids(self)
        t = type(o)
        src = None
        props = PROPS.get(t)
        if props is None:
            props = PROPS[t] = properties(t)
        if name in props:
            ev = [nid, "attr", evs, None, None, self.ctl, None, tick(), None, None]
            r = invoke(ev, getattr, (o, name), NOKW, (), NOKW, o, evs[0])
            if ev[S] is None and is_a(o, Enum) and name == "value":
                # The value is what the class body gave the member.
                a = attrs_of(t)
                member = a and a.get(getattr(o, "_name_", None))
                if member:
                    ev[S] = member[1]
            if name in getattr(o, "__dict__", ()):  # a cached_property
                if ev[S] is not None:
                    attrs_of(o, True)[name] = r, ev[S]
                else:
                    ev[S] = attr_event(o, name, r)
            ev[V] = snap(r)
            self.s.append(ev)
            return r
        r = getattr(o, name)
        if name == "f_back" and t is FRAME:
            fs = user_frames(o)
            next(fs, None)
            r = next(fs, None)
        lr = ST.lr
        if lr is not None:  # a __getattr__ of the program's own
            if lr[0] is r:
                src = lr[1]
            ST.lr = None
        if src is None:
            if t is MODULE:
                f = MODF.get(id(o))
                if f is not None:
                    src = f.v.get(name)
                elif o is sys and name == "argv":
                    src = ST.argv
            elif t is StopIteration and name == "value" and ST.last is not None and ST.last[0] is r:
                src = ST.last[1]
            elif type(r) is not METHOD:
                src = attr_event(o, name, r)
                if src is None and is_a(o, tuple) and name in getattr(t, "_fields", ()):
                    es = elems(evs[0], len(o))
                    if es is not None:
                        src = es[t._fields.index(name)]
        rt = type(r)
        if rt in ATOM:
            v = r
        elif rt in PLAIN:
            v = snap(r)
            src = grown(src, r, v)
        else:
            v = glance(r)
        ev = [nid, "attr", evs, src, v, self.ctl, None, tick(), None, None]
        if rt in PLAIN and rt not in ATOM and rt not in FIXED and src is not None and not isinstance(o, type) and t is not MODULE:
            a = attrs_of(o)
            if a is None or name not in a:
                ev[X] = ("class",)  # all objects share it
        if rt is dict and name == "__dict__":
            as_dict(o, r, ev)
        self.s.append(ev)
        return r

    def su(self, nid, o, k):
        nd = NODES[nid]
        evs = nd.kids(self)
        if type(o) not in ATOM:
            e = grown(evs[0], o)
            if e is not evs[0]:
                evs = (e, *evs[1:])
        ev = [nid, "sub", evs, None, None, self.ctl, None, tick(), None, None]
        r = getitem(ev, o, k, evs)
        ev[V] = v = snap(r)
        if type(r) in PLAIN and type(r) not in ATOM:
            ev[S] = grown(ev[S], r, v)
        if evs[0] is not None and type(evs[0][V]) is Snap and outdated(evs[0][V], k, r) and (ev[X] is None or ev[X] == ("elsewhere",)):
            ev[X] = (*(ev[X] or ()), "stale")  # it does not look any more as when it got its name
        self.s.append(ev)
        return r

    def sl(self, nid, o, lo, hi, st):
        evs = NODES[nid].kids(self)
        if type(o) not in ATOM:
            evs = (fresh(evs[0], o), *evs[1:])
        ev = [nid, "slice", evs, None, None, self.ctl, None, tick(), None, None]
        r = getslice(ev, o, slice(lo, hi, st), evs)
        ev[V] = snap(r)
        self.s.append(ev)
        return r

    def sc(self, nid, lo, hi, st):
        evs = NODES[nid].kids(self)
        self.s.append([nid, "call", evs, None, None, self.ctl, None, tick(), None, None])
        return slice(lo, hi, st)

    # -- displays

    def ds(self, nid, r):
        nd = NODES[nid]
        evs = nd.kids(self)
        ev = [nid, nd.kind, evs, None, None, self.ctl, None, tick(), None, None]
        star = False
        for e in evs:
            if type(e) is Star:
                star = True
                ev[P] = tuple([e.ev if type(e) is Star else e for e in evs])
                flat = []
                for e in evs:
                    if type(e) is Star:
                        flat += e.evs
                    else:
                        flat.append(e)
                evs = flat
                break
        t = type(r)
        if t is tuple or t is list:
            evs = (LOST,) * len(r) if ST.full else fresh_all(evs, r)
            if not star and len(ev[P]) == len(evs):
                ev[P] = tuple(evs)
        if t is tuple:
            ev[E] = tuple(evs)
        elif t is list:
            SH[id(r)] = Shadow(r, r[:], list(evs), ev)
        else:
            d = {}
            if len(evs) == len(r):
                # Same length: no duplicates, so the elements are the operands (in some order).
                pass
            for e in evs:
                if e is not None and type(e[V]) in ATOM:
                    d.setdefault(e[V], e)
            SH[id(r)] = Shadow(r, None, d, ev)
        ev[V] = snap(r)
        self.s.append(ev)
        return r

    def st(self, nid, v):
        e = NODES[nid].kids(self)[0]
        if type(v) in PLAIN:
            e = fresh(e, v)
        if type(v) in (list, tuple):
            self.s.append(Star(e, [x if x is not None else e for x in all_elems(v, e)]))
            return v
        if not iterable(type(v)):
            raise TypeError(f"Value after * must be an iterable, not {type(v).__name__}")
        got = list(pairs(v, e, self, nid))
        self.s.append(Star(e, [x[1] for x in got]))
        return [x[0] for x in got]

    def sf(self, nid, f, name=None):
        """The function of a call with * or ** in it, for the messages about those."""
        ST.callees.append((self, f, name, {n for n in NODES[nid].info[1] if n}))
        return f

    def callee(self):
        """How Python names the function of the call that is being put together."""
        f, name, _ = self.call_so_far()
        if name is not None:
            f = f.fn if type(f) is Bound else getattr(f, name, f)
        q = getattr(f, "__qualname__", None)
        m = getattr(f, "__module__", None)
        return (str(f) if q is None else q if m in (None, "builtins") else f"{m}.{q}") + "()"

    def made(self):
        """The call that was being put together is made now."""
        for i in range(len(ST.callees) - 1, -1, -1):
            if ST.callees[i][0] is self:
                del ST.callees[i]
                break

    def call_so_far(self):
        """(function or object, method, keywords given up to now)"""
        return next((c[1:] for c in reversed(ST.callees) if c[0] is self), (None, None, set()))

    def sv(self, nid, v):
        """A * argument of a call."""
        t = type(v)
        if t is not list and t is not tuple and not iterable(t):
            raise TypeError(f"{self.callee()} argument after * must be an iterable, not {t.__name__}")
        return self.st(nid, v)

    def sd(self, nid, v):
        return self.sd1(nid, v)

    def sd1(self, nid, v):
        """A ** argument of a call."""
        if ST.callees:
            names = self.call_so_far()[2]
            if not is_a(v, dict) and not hasattr(v, "keys"):
                raise TypeError(f"{self.callee()} argument after ** must be a mapping, not {type(v).__name__}")
            if is_a(v, dict):
                for k in v:
                    if k in names:
                        raise TypeError(f"{self.callee()} got multiple values for keyword argument '{k}'")
                    names.add(k)
        e = NODES[nid].kids(self)[0] if NODES[nid].plan else self.s.pop()
        if type(v) in DICTS:
            e = fresh(e, v)
        if is_a(v, dict):
            self.s.append(Star(e, {k: dict_get(v, k, v[k]) or e for k in list(v)}))
        else:
            self.s.append(Star(e, {}))
        return v

    def dd(self, nid, r):
        nd = NODES[nid]
        evs = nd.kids(self)
        ev = [nid, "dict", evs, None, None, self.ctl, None, tick(), None, None]
        d = {}
        i = 0
        flat = []
        for pair in nd.info:
            if pair:
                flat.append((evs[i], evs[i + 1]))
                i += 2
            else:
                flat.append(evs[i])
                i += 1
        if None not in nd.info and False not in nd.info and len(flat) == len(r):
            now = list(evs)
            for i, ((k, v), (ke, ve)) in enumerate(zip(r.items(), flat)):
                if type(v) not in ATOM:
                    now[2 * i + 1] = ve = fresh(ve, v)
                d[hk(k)] = (v, ve, ke)
            ev[P] = tuple(now)
        else:
            byid = {}
            for f in flat:
                if type(f) is Star:
                    byid.update(f.evs)
                elif type(f) is tuple and f[0] is not None and type(f[0][V]) in ATOM:
                    byid[f[0][V]] = f
            for k, v in r.items():
                f = byid.get(k) if type(k) in ATOM else None
                if type(f) is tuple:
                    d[hk(k)] = (v, f[1], f[0])
                elif f is not None:
                    d[hk(k)] = (v, f, None)
            ev[P] = tuple([e.ev if type(e) is Star else e for e in evs])
        SH[id(r)] = Shadow(r, None, d, ev)
        ev[V] = snap(r)
        self.s.append(ev)
        return r

    # -- text

    def fv(self, nid, v, spec=None):
        nd = NODES[nid]
        evs = nd.kids(self)
        if type(v) not in ATOM:
            evs = (fresh(evs[0], v),) + evs[1:]
        conv, fixed = nd.info
        ev = [nid, "format", evs, None, None, self.ctl, None, tick(), None, None]
        r = formatted(ev, v, conv, fixed if fixed is not None else (spec if spec is not None else ""), evs[0], self)
        ev[V] = r
        self.s.append(ev)
        return r

    def fs(self, nid, texts):
        nd = NODES[nid]
        evs = nd.kids(self)
        parts = []
        a = 0
        i = 0
        ps = []
        for t, c in zip(texts, nd.info):
            if c is None:
                c = evs[i]
                i += 1
            ps.append(c)
            b = a + len(t)
            if b > a:
                parts.append((a, b, c, 0))
            a = b
        r = "".join(texts)
        self.s.append([nid, "fstring", tuple(ps), None, r, self.ctl, parts, tick(), None, None])
        return r

    # -- assignment

    def we(self, nid, v, owner):
        nd = NODES[nid]
        evs = nd.kids(self)
        ev = [nid, "set", evs, evs[0], snap(v), self.ctl, None, tick(), None, None]
        owner.v[nd.info] = ev
        self.s.append(ev)
        return v

    def a(self, nid, v):
        nd = NODES[nid]
        evs = nd.kids(self)
        if type(v) not in ATOM:
            evs = (fresh(evs[0], v),)
        self.v[nd.info] = [nid, "set", evs, evs[0], snap(v), self.ctl, None, tick(), None, None]
        return v

    def ao(self, nid, v, owner):
        nd = NODES[nid]
        evs = nd.kids(self)
        if type(v) not in ATOM:
            evs = (fresh(evs[0], v),)
        owner.v[nd.info] = [nid, "set", evs, evs[0], snap(v), self.ctl, None, tick(), None, None]
        return v

    def un(self, nid, v):
        nd = NODES[nid]
        e = nd.kids(self)[0]
        ev = [nid, "set", (e,), e, snap(v), self.ctl, None, tick(), None, None]
        shape = nd.info
        star = any(type(x) is tuple and x[0] == "*" for x in shape)
        if type(v) is not tuple and type(v) is not list:
            if not iterable(type(v)):
                raise TypeError(f"cannot unpack non-iterable {type(v).__name__} object")
            it = pairs(v, e, self, nid)
            if not star:
                it = itertools.islice(it, len(shape) + 1)
            got = list(it)
            v = tuple([x[0] for x in got])
            e = ev[S] = [nid, "tuple", (e,), None, ev[V], self.ctl, None, tick(), tuple([x[1] for x in got]), None]
        if len(v) == len(shape) or (star and len(v) >= len(shape) - 1):
            self.bind(shape, v, e, ev, self.ctl)
        return v

    def bind(self, shape, v, e, whole_ev, ctl):
        """Gives each name of a tuple target the event of its part."""
        if type(v) is not tuple and type(v) is not list:
            if is_a(v, (tuple, list)):
                pass
            elif type(v) is str:
                e = [e[N] if e else 0, "tuple", (e,), None, v, ctl, None, tick(), tuple([x[1] for x in it_str(v, e, self, e[N] if e else 0, iter(v))]), None]
                v = tuple(v)
            else:
                for x in flat_names(shape):
                    self.v[x[-2]] = [x[-1], "set", (whole_ev,), None, None, ctl, None, tick(), None, None]
                return
        evs = all_elems(v, e)
        n = len(shape)
        extra = len(v) - n
        i = 0
        for x in shape:
            if type(x) is tuple and x[0] == "*":
                vals = list(v[i : i + extra + 1])
                part = [x[2], "set", (whole_ev,), None, snap(vals), ctl, None, tick(), tuple(evs[i : i + extra + 1]), None]
                self.v[x[1]] = part
                i += extra + 1
                continue
            if i >= len(v):
                return
            y, ye = v[i], evs[i]
            if type(y) in PLAIN and type(y) not in ATOM:
                ye = grown(ye, y)
            if type(x) is tuple:
                if ye is None:
                    self.v[x[0]] = [x[1], "set", (whole_ev,), None, snap(y), ctl, None, tick(), None, None]
                else:
                    self.v[x[0]] = [x[1], "set", (ye,), ye, snap(y), ctl, None, tick(), None, (whole_ev,)]
            else:
                self.bind(x, y, ye, whole_ev, ctl)
            i += 1

    # The assignment stack, for targets that are not just names.

    def tp(self, nid, v):
        e = NODES[nid].kids(self)[0]
        self.q.append((v, e))

    def du(self):
        self.q.append(self.q[-1])

    def tg(self, nid, owner):
        nd = NODES[nid]
        v, e = self.q.pop()
        owner.v[nd.info] = [nid, "set", (e,), e, snap(v), self.ctl, None, tick(), None, None]
        return v

    def sp(self, nid, n, star):
        v, e = self.q.pop()
        if type(v) in (list, tuple):
            vals, evs = list(v), all_elems(v, e)
        else:
            if not iterable(type(v)):
                raise TypeError(f"cannot unpack non-iterable {type(v).__name__} object")
            it = pairs(v, e, self, nid)
            got = list(it if star >= 0 else itertools.islice(it, n + 1))
            vals, evs = [x[0] for x in got], [x[1] for x in got]
        if star < 0:
            if len(vals) < n:
                raise ValueError(f"not enough values to unpack (expected {n}, got {len(vals)})")
            if len(vals) > n:
                got = f", got {len(v)}" if sys.version_info >= (3, 14) and type(v) in (list, tuple, dict) else ""
                raise ValueError(f"too many values to unpack (expected {n}{got})")
        else:
            if len(vals) < n - 1:
                raise ValueError(f"not enough values to unpack (expected at least {n - 1}, got {len(vals)})")
            k = len(vals) - n + 1
            part = vals[star : star + k]
            new_list(part, evs[star : star + k], e)
            vals[star : star + k] = [part]
            evs[star : star + k] = [[nid, "list", (e,), None, snap(part), self.ctl, None, tick(), None, None]]
        for x, xe in zip(reversed(vals), reversed(evs)):
            if xe is None:
                xe = [nid, "item", (e,), None, snap(x), self.ctl, None, tick(), None, None]
            self.q.append((x, xe))

    def ta(self, nid, o):
        v, e = self.q.pop()
        nd = NODES[nid]
        oe = nd.kids(self)[0]
        self.set_attr(nid, v, o, nd.label, (e, oe))

    def ts(self, nid, o, k):
        v, e = self.q.pop()
        oe, ke = NODES[nid].kids(self)
        self.set_item(nid, v, o, k, (e, oe, ke))

    def tl(self, nid, o, lo, hi, st):
        v, e = self.q.pop()
        evs = NODES[nid].kids(self)
        self.set_slice(nid, v, o, slice(lo, hi, st), (e,) + evs)

    def sa(self, nid, v, o):
        nd = NODES[nid]
        evs = nd.kids(self)
        self.set_attr(nid, v, o, nd.label, evs)

    def set_attr(self, nid, v, o, name, evs):
        if DICTS_OF:
            changed_dict(id(o))
        if type(v) not in ATOM:
            evs = (fresh(evs[0], v), *evs[1:])
        ev = [nid, "set", evs, evs[0], snap(v), self.ctl, None, tick(), None, None]
        if type(o) is MODULE:
            setattr(o, name, v)
            f = MODF.get(id(o))
            if f is not None:
                f.v[name] = ev
            return
        outer = ST.opq
        ST.opq = ST.pend = Call(ev, (v,), NOKW, evs[:1], NOKW, o, evs[1])
        try:
            setattr(o, name, v)
        finally:
            ST.opq = outer
            ST.pend = None
        ST.lr = None
        attrs_of(o, True)[name] = (v, ev)

    def ss(self, nid, v, o, k):
        self.set_item(nid, v, o, k, NODES[nid].kids(self))

    def set_item(self, nid, v, o, k, evs):
        if type(v) not in ATOM:
            evs = (fresh(evs[0], v), *evs[1:])
        ev = [nid, "set", evs, evs[0], snap(v), self.ctl, None, tick(), None, None]
        t = type(o)
        if t is list or t is deque or t is bytearray and type(k) is not slice:
            i = k if type(k) is int else operator.index(k) if hasattr(type(k), "__index__") else None
            if i is None:
                o[k] = v
                return
            s = SH.get(id(o))
            if s is None or s.obj is not o or len(s.vals) != len(o):
                s = shadow_list(o)
            o[k] = v
            if i < 0:
                i += len(o)
            s.vals[i] = v if t is not bytearray else o[i]
            s.evs[i] = ev
        elif t in DICTS:
            n = len(o)
            o[k] = v
            put_dict(o, k, v, ev, evs[2], len(o) != n, nid, self.ctl)
        else:
            invoke(ev, operator.setitem, (o, k, v), NOKW, (evs[1], evs[2], evs[0]), NOKW, o, evs[1])
            ev[S] = evs[0]
            if "__hc0__" not in getattr(getattr(t, "__setitem__", None), "__globals__", ()):  # what that one does is recorded
                changed(o, ev, evs)
            if is_a(o, dict):
                put_dict(o, k, v, ev, evs[2], False, nid, self.ctl)
            elif is_a(o, list) and type(k) is int:
                s = shadow_list(o)
                s.evs[k] = ev

    def ss3(self, nid, v, o, lo, hi, st):
        self.set_slice(nid, v, o, slice(lo, hi, st), NODES[nid].kids(self))

    def set_slice(self, nid, v, o, k, evs):
        ev = [nid, "mut", evs, None, None, self.ctl, None, tick(), None, (current(o),)]
        if type(o) is list:
            s = shadow_list(o)
            if type(v) in (list, tuple):
                new = all_elems(v, evs[0])
            else:
                got = list(pairs(v, evs[0], self, nid))
                v = [x[0] for x in got]
                new = [x[1] for x in got]
            new = [[nid, "set", (e,), e, snap(x), self.ctl, None, tick(), None, (evs[0],)] for x, e in zip(v, new)]
            n = len(o)
            o[k] = v
            s.evs[k] = new
            s.vals = list(o)
            if len(o) != n:
                s.cur = ev
                s.shift(k.indices(n)[0] + len(v), n)
        else:
            s = shadow_list(o) if type(o) is bytearray else None
            o[k] = v
            if s is not None:
                s.evs[k] = [ev] * (len(s.vals[k]) + len(o) - len(s.vals))
                s.vals = list(o)
                changed(o, ev, evs[:1])
                ev[X] = ("bytes",)

    def ax(self, nid, old, v, owner):
        nd = NODES[nid]
        if type(old) in NUM and type(v) in NUM:
            r = nd.fn(old, v)
            owner.v[nd.info[1]] = [nid, "aug", nd.kids(self), None, r, self.ctl, None, tick(), None, None]
            return r
        evs = fresh_all(nd.kids(self), (old, v))
        ev = [nid, "aug", evs, None, None, self.ctl, None, tick(), None, None]
        r = binary(ev, nd.fn, nd.info[0], old, v, evs, self, True)
        ev[V] = snap(r)
        owner.v[nd.info[1]] = ev
        return r

    def a1(self, nid, o):
        """The first half of o.name += v: reads the old value."""
        name = NODES[nid].label
        e = self.s[-1] if NODES[nid].plan.__class__ is int else NODES[nid].kids(self)[0]
        if NODES[nid].plan.__class__ is not int:
            self.s.append(e)
        s = self.s
        r = self.at(nid, o, name)
        return (r, s.pop(), o, name, None, (e,))

    def a2(self, nid, o, k):
        nd = NODES[nid]
        evs = fresh_all(nd.kids(self), (o,))
        ev = [nid, "sub", evs, None, None, self.ctl, None, tick(), None, None]
        r = getitem(ev, o, k, evs)
        ev[V] = snap(r)
        return (r, ev, o, k, 1, evs)

    def a3(self, nid, o, lo, hi, st):
        evs = NODES[nid].kids(self)
        ev = [nid, "slice", evs, None, None, self.ctl, None, tick(), None, None]
        k = slice(lo, hi, st)
        r = getslice(ev, o, k, evs)
        ev[V] = snap(r)
        return (r, ev, o, k, 2, evs)

    def az(self, nid, first, v):
        """The second half: does the operation and stores the result."""
        nd = NODES[nid]
        old, olde, o, k, how, evs = first
        ve = self.s.pop()
        ev = [nid, "aug", (olde, ve), None, None, self.ctl, None, tick(), None, None]
        r = binary(ev, nd.fn, nd.info[0], old, v, (olde, ve), self, True)
        ev[V] = snap(r)
        if how is None:
            self.set_attr(nid, r, o, k, (ev, evs[0]))
            a = ATTR.get(id(o))
            if a is not None and k in a[1]:
                a[1][k] = (r, ev)
        elif how == 1:
            ev[W] = (evs[1],) + (ev[W] or ())
            self.set_item(nid, r, o, k, (ev, evs[0], evs[1]))
            s = SH.get(id(o))
            if s is not None:
                if s.vals is not None and type(k) is int:
                    s.evs[k] = ev
                elif s.vals is None and type(o) in DICTS:
                    h = hk(k)
                    if h in s.evs:
                        s.evs[h] = (r, ev, s.evs[h][2])
        else:
            self.set_slice(nid, r, o, k, (ev,) + evs)

    def dk(self, nid, o, k):
        evs = fresh_all(NODES[nid].kids(self), (o, k))
        ev = [nid, "mut", evs, None, None, self.ctl, None, tick(), None, (current(o),)]
        delete(o, k, ev, evs)

    def dl(self, nid, o, lo, hi, st):
        evs = NODES[nid].kids(self)
        ev = [nid, "mut", evs, None, None, self.ctl, None, tick(), None, (current(o),)]
        delete(o, slice(lo, hi, st), ev, evs)

    def da(self, nid, o):
        nd = NODES[nid]
        nd.kids(self)
        delattr(o, nd.label)
        changed_dict(id(o))
        a = ATTR.get(id(o))
        if a is not None:
            a[1].pop(nd.label, None)

    def sk(self, nid, *objs):
        """These could have changed here and did not."""
        if ST.full:
            return
        own, of_objs, elsewhere = NODES[nid].info
        g = self.ctl
        v = self.v
        for f, (k, place, key) in zip([self] * len(own) + list(objs[len(of_objs) :]), own + elsewhere):
            old = f.v.get(k)
            if k == "yield":
                if old is not None and g is not None:
                    old.append(g)
            elif old is not None and (place := self.place(place)):
                f.v[k] = [place, "kept", (v.get(key),) if key else (), old, old[V], g, None, tick(), old[E], None]
        for o, (name, place, key) in zip(objs, of_objs):
            place = self.place(place)
            if place is None:
                continue
            a = attrs_of(o)
            if a is None or name not in a:  # it may have a value from the class
                t = next((c[name] for c in map(attrs_of, type(o).__mro__) if c and name in c), None)
                a = attrs_of(o, True) if t is not None else None
            else:
                t = a[name]
            if t is not None and t[1] is not None:
                old = t[1]
                a[name] = (t[0], [place, "kept", (v.get(key),) if key else (), old, old[V], g, None, tick(), old[E], None])

    def place(self, place):
        """After an error, the first of these statements that did not get to its end."""
        return place if type(place) is int else next((n for end, n in place if end >= self.at_line), None)

    def im(self, nid, module, *vals):
        for (key, name, member), v in zip(NODES[nid].info, vals):
            src = None
            if member is not None and module:
                m = sys.modules.get(module)
                f = MODF.get(id(m))
                if f is not None:
                    src = f.v.get(member)
                elif module == "sys" and member == "argv":
                    src = ST.argv
            self.v[key] = src or [nid, "import", (), None, snap(v), self.ctl, None, tick(), None, None]

    # -- control

    def t(self, nid, d, v):
        nd = NODES[nid]
        evs = nd.kids(self)
        if type(v) is not bool:
            o = v
            v = True if v else False
            ST.lr = None
            w = None
            if type(o) in PLAIN and type(o) not in ATOM:
                w = (current(o),)
                evs = (grown(evs[0], o),)
        else:
            w = None
        n = tick()
        c = self.cs[d - 1]
        if nd.info and self.how is not None:  # a loop that can end early: earlier rounds did not end it
            w = (w or ()) + (self.how,)
        if n > ST.check:
            housekeep(n)
        if ST.full:
            c = w = None
        self.cs[d] = self.ctl = [nid, "test", evs, None, v, c, None, n, None, w]
        return v

    def tw(self, d):
        """Before the test of a while."""
        c = self.cs[d - 1]
        self.how = self.ctl if self.ctl is not c else None
        self.ctl = c
        return d

    def af(self, d, sure):
        """After an if, a try or a match of which more than one part leads here. See `after` in rewrite.py."""
        base = self.cs[d - 1]
        chain = []
        c = x = self.ctl
        while x is not None and x is not base and len(chain) < 50:
            chain.append(x)
            x = x[C]
        if x is base and chain:
            own = chain.pop()
            part = 1 if own[K] == "test" and not own[V] else 0
            if chain or own[K] == "caught" and not sure:
                flag = "inner"  # another part would have led here as well
            else:
                flag = None if own[K] == "caught" or sure >> part & 1 else "past"  # another part may have jumped away
            if flag:
                c = [*own[:X], (flag,), tick(), own[E], own[W]]
                for y in reversed(chain):
                    c = [*y[:C], c, y[X], tick(), y[E], y[W]]
        self.cs[d - 1] = self.ctl = c

    def al(self, d):
        """After a loop that can be left in more than one way."""
        c = self.ctl
        if c is not None and c[K] in ("test", "end", "caught") and c[X] is None:
            c = [*c[:X], ("past",), tick(), c[E], c[W]]
        self.cs[d - 1] = self.ctl = c

    def fb(self, d):
        """At the start of a finally."""
        self.cs[-d] = self.ctl
        self.ctl = self.cs[d + 1] = self.cs[d - 1]

    def fe(self, d):
        """At its end."""
        self.ctl = self.cs[-d]

    def it(self, nid, o):
        nd = NODES[nid]
        e = grown(nd.kids(self)[0], o)
        i = 0
        c = self.how = self.ctl
        for self.lx, self.le in pairs(o, e, self, nid):
            self.li = i
            self.lq = e
            yield self.lx
            i += 1
            self.how = self.ctl  # how the round ended
            self.ctl = c  # the next element is not found because of that
        w = (current(o),) if self.how is c else (current(o), self.how)
        self.ctl = [nid, "end", (e,), None, i, c, None, tick(), None, w]

    def ia(self, nid, o):
        self.how = self.ctl
        return rounds_later(self, nid, o, NODES[nid].kids(self)[0])

    def lb(self, nid, d):
        nd = NODES[nid]
        shape, brk = nd.info
        x, e = self.lx, self.le
        n = tick()
        c = self.cs[d - 1]
        w = (self.how,) if brk and self.how is not c else None
        if n > ST.check:
            housekeep(n)
        if ST.full:
            c = e = w = None
        if type(x) in PLAIN and type(x) not in ATOM:
            e = grown(e, x)
        ev = [nid, "iter", (self.lq,), e, snap(x), c, self.li, n, None, w]
        if type(shape) is tuple:
            self.v[shape[0]] = ev
        elif type(shape) is list:
            self.bind(shape, x, e, ev, ev)
        self.cs[d] = self.ctl = ev
        return True

    def lp(self, nid):
        self.q.append((self.lx, self.ctl))

    def wi(self, nid, v):
        self.wok = 0
        evs = NODES[nid].kids(self)
        self.w.append((v, evs[0]))
        self.soft = holds_back(v)
        return v

    def wr(self, n):
        self.w[-n:] = self.w[-n:][::-1]

    def wp(self):
        self.w.pop()
        ST.lr = None

    def wb(self, nid, v, owner):
        o, e = self.w.pop()
        lr = ST.lr or ST.ly
        ST.lr = ST.ly = None
        src = e if o is v else lr[1] if lr is not None and lr[0] is v else None
        owner.v[NODES[nid].info] = [nid, "set", (e,), src, snap(v), self.ctl, None, tick(), None, None]

    def wy(self, d):
        """At the start of what is in a with."""
        self.cs[d] = self.ctl
        self.cs[-d] = self.soft

    def wx(self, d, way):
        """After a with. `way`: 0 if there is no way out of it, 1 if it is by an exception, 2 if there is another.

        If its body was left by an exception, that was held back. Then what comes now runs in any case.
        """
        if self.wok and (way == 2 or way and not self.cs[-d]):
            self.cs[d - 1] = self.ctl
        else:
            self.ctl = self.cs[d - 1]
        self.wok = 0

    def wt(self, i):
        o, e = self.w.pop()
        self.q.append((self.wv.pop(i), e))

    def ex(self, nid, d):
        e = sys.exc_info()[1]
        ev = exception_event(e)
        clean_traceback(e)
        self.s.clear()
        self.q.clear()
        self.gs.clear()
        self.cvs.clear()
        ST.lr = ST.pend = None
        self.at_line = e.__traceback__.tb_lineno if e.__traceback__ is not None else 0
        nd = NODES[nid]
        h = [nid, "caught", (ev,), ev, ev[V], self.cs[d - 1], None, tick(), None, None]
        if nd.info is not None:
            self.v[nd.info] = h
        self.cs[d] = self.ctl = h

    def ms(self, nid, v):
        evs = NODES[nid].kids(self)
        self.lx, self.lq = v, evs[0]
        return v

    def mc(self, nid, d, vals):
        nd = NODES[nid]
        e = self.lq
        ev = [nid, "test", (e,), None, True, self.cs[d - 1], None, tick(), None, None]
        self.cs[d] = self.ctl = ev
        if vals:
            c = Call(ev, (self.lx,), NOKW, (e,), NOKW)
            for k, v in zip(nd.info, vals):
                src = c.find(v)
                if src is None and attrs_of(self.lx):
                    src = next((r[1] for r in attrs_of(self.lx).values() if r[0] is v), None)
                self.v[k] = [nid, "set", (src or e,), src, snap(v), ev, None, tick(), None, None]
        return True

    def mz(self, nid, d):
        """None of the cases matched."""
        self.cs[d] = self.ctl = [nid, "test", (self.lq,), None, False, self.cs[d - 1], None, tick(), None, None]

    def tg_(self, nid, d, v):
        return self.t(nid, d + 1, v)

    def as_(self, nid, d, v):
        """assert: like `if not v: raise`, so what comes after it depends on it."""
        evs = NODES[nid].kids(self)
        r = True if v else False
        ST.lr = None
        if type(v) not in ATOM:
            evs = (grown(evs[0], v),)
        if r:
            w = (current(v),) if type(v) in PLAIN and type(v) not in ATOM else None
            self.cs[d] = self.ctl = [nid, "test", evs, None, True, None if ST.full else self.ctl, None, tick(), None, w]
        else:
            self.s.append([nid, "assert", evs, None, False, self.ctl, None, tick(), None, None])
        return r

    def rs(self, nid, v):
        evs = NODES[nid].kids(self)
        self.s.append([nid, "raise", evs, evs[0], snap(v), self.ctl, None, tick(), None, None])
        return v

    # -- functions

    def la(self, nid, f):
        self.s.append([nid, "def", (), None, None, self.ctl, None, tick(), None, None])
        return f

    def df(self, nid):
        self.v[NODES[nid].info] = [nid, "def", (), None, None, self.ctl, None, tick(), None, None]

    def cd(self, nid, cls):
        nd = NODES[nid]
        key, names = nd.info
        ev = [nid, "def", (), None, snap(cls), self.ctl, None, tick(), None, None]
        self.v[key] = ev
        ST.finals = ST.finals or "__del__" in names
        d = {}
        for n, k in names.items():
            e = self.v.pop(k, None)
            if e is not None and e[K] != "def":
                try:
                    d[n] = (cls.__dict__[n], e)
                except (KeyError, AttributeError):
                    if hasattr(cls, "__dataclass_fields__"):  # field(default_factory=...) does not stay there
                        d["default", n] = (None, e)
        if d and isinstance(cls, type):
            attrs_of(cls, True).update(d)

    def dn(self, nid, owner):
        """After `del name`. The name may stand for something else now, such as a builtin."""
        owner.v.pop(NODES[nid].info, None)

    def dv(self, fid, name, v):
        e = self.s.pop()
        fn = FUNCS[fid]
        fn.defaults[name] = e and aliased([fn.params[fn.keys.index(name)], "", (), None, None, self.ctl], v, e)
        return v

    def enter(self, fid, params):
        """Called first thing in every function. self is the module's frame."""
        fn = FUNCS[fid]
        f = new_frame(Frame)
        f.v = {}
        f.s = []
        f.m = self
        f.ret = f.own = None
        if fn.gen:
            c = STARTS.pop(id(getframe(1)), None)
            f.own = c.ev if c is not None else None
            if c is not None and not ST.full:
                left_out = f.v["yield"] = []
                c.ev[W] = (*(c.ev[W] or ()), [c.ev[N], "drop", left_out, None, None, None, None, tick(), None, None])
        else:
            c = ST.pend
            ST.pend = None
        n = tick()
        if n > ST.check:
            housekeep(n)
        if ST.full:
            f.ctl = None
            f.cs = {0: None}
            return f
        if c is not None:
            evs = match(fn, params, c)
            if evs is not None and not fn.gen:
                c.frame, c.node = f, fn.node
        else:
            evs = None
        if evs is None:
            c = c or ST.opq
            if c is not None and c.frame is not None:  # that one has got to its function: Python itself called this one
                c = by_python()
            if ST.later and get_ident() != ST.thread:
                c = handed(fn, params) or c
            evs = []
            if c is not None and fn.name == "__post_init__" and params:
                fields_from_args(c.ev, params[0], type(params[0]), (), c)
            for p in params:
                e = c.find(p) if c is not None else None
                evs.append(held(p)[0] if e is None and is_a(p, BaseException) else e)
            if c is not None:
                if None in evs:
                    w = [e for e in (*c.aevs, *c.kevs.values(), c.sev) if e is not None]
                    f0 = c.ev[P][0] if c.ev[P] else None
                    if f0 is not None and f0 is not c.sev:
                        w.append(f0)  # it may be a functools.partial, which holds arguments
                    w = tuple(w)
                    evs = [
                        e if e is not None else [pn, "given", w, None, snap(p), c.called(), None, n, None, None]
                        for e, p, pn in zip(evs, params, fn.params)
                    ]
            skip = 0
        else:
            skip = evs.pop()
        ctl = f.ctl = c.called() if c is not None else None
        f.cs = {0: ctl}
        v = f.v
        i = 0
        for key, p, e, pn in zip(fn.keys, params, evs, fn.params):
            if i < skip or e is not None and e[K] == "given":
                v[key] = e
            else:
                x = None
                if e is not None:
                    if e is fn.defaults.get(key):
                        x = ("default",)
                    elif (key == fn.var or key == fn.kw) and not p:
                        x = ("rest",)
                v[key] = [pn, "param", (e,), e, snap(p), ctl, x, n, None, None]
            i += 1
        return f

    def re(self, nid, v):
        evs = NODES[nid].kids(self)
        if type(v) not in ATOM:
            evs = (fresh(evs[0], v),)
        r = [nid, "ret", evs, evs[0], snap(v), self.ctl, None, tick(), None, None]
        ST.lr = self.ret = (v, r)
        if self.own is not None:
            ST.last = (v, r)  # it will be the value of a StopIteration
        if NODES[nid].info or get_ident() != ST.thread:
            # A coroutine or another thread: the result may arrive by way of asyncio.gather or a future.
            hand_over(v, r)
        return v

    def yv(self, nid, v):
        evs = NODES[nid].kids(self)
        ev = [nid, "yield", evs, evs[0], snap(v), self.ctl, None, tick(), None, None]
        offer(v, ev, self.own)
        if NODES[nid].info:
            hand_over(v, ev)
        if self.v.get("yield"):
            self.v["yield"].append(None)
        return v

    def yr(self, nid, v):
        src = None
        sent = ST.sent
        if sent is not None:
            if sent[0] is v:
                src = sent[1]
            ST.sent = None
        self.s.append([nid, "sent", (), src, snap(v), self.ctl, None, tick(), None, None])
        return v

    def yi(self, nid, v):
        evs = NODES[nid].kids(self)
        self.s.append(evs[0])
        if type(v) in PLAIN:
            return It(pairs(v, evs[0], self, nid), type(v), self.own)
        return v

    def wa(self, nid, v):
        self.s.append(NODES[nid].kids(self)[0])
        return v

    def aw(self, nid, v):
        e = self.s.pop()
        lr = ST.lr
        ST.lr = None
        src = lr[1] if lr is not None and lr[0] is v else None
        ev = [nid, "await", (e,), src, snap(v), self.ctl, None, tick(), None, None]
        if src is None and ST.gave:
            gave = ST.gave
            if type(v) is list or type(v) is tuple:
                evs = [r[1] if (r := gave.get(id(x))) is not None and r[0] is x else None for x in v]
                if type(v) is list:
                    new_list(v, evs, ev)
                else:
                    ev[E] = tuple(evs)
            elif (r := gave.get(id(v))) is not None and r[0] is v:
                ev[S] = r[1]
        self.s.append(ev)
        return v

    def hm(self, o, name):
        """Looks a method up before its arguments are evaluated, as Python does."""
        if type(o) in PLAIN:
            getattr(o, name)
            return o
        return Bound(o, getattr(o, name))

    def c(self, nid, func, /, *a, **k):
        nd = NODES[nid]
        evs = nd.kids(self)
        n, names, star = nd.info
        if not star:
            evs = fresh_all(evs, a, 1)
            if names:
                evs = fresh_all(evs, k.values(), 1 + n)
                aevs = evs[1 : 1 + n]
                kevs = dict(zip(names, evs[1 + n :]))
            else:
                aevs = evs[1:]
                kevs = NOKW
            ev = [nid, "call", evs, None, None, self.ctl, None, tick(), None, None]
        else:
            ev = [nid, "call", evs, None, None, self.ctl, None, tick(), None, None]
            aevs, kevs = spread(ev, evs, n, names)
            if ST.full:
                aevs, kevs = (LOST,) * len(a), dict.fromkeys(k, LOST)
            if ST.callees:
                self.made()
        r = call(self, ev, func, a, k, aevs, kevs)
        if ev[V] is None:
            ev[V] = snap(r)
        self.s.append(ev)
        return r

    def cm(self, nid, o, name, /, *a, **k):
        nd = NODES[nid]
        evs = nd.kids(self)
        n, names, star = nd.info
        if not star:
            evs = fresh_all(evs, (o.obj if type(o) is Bound else o, *a))
            if names:
                evs = fresh_all(evs, k.values(), 1 + n)
                aevs = evs[1 : 1 + n]
                kevs = dict(zip(names, evs[1 + n :]))
            else:
                aevs = evs[1:]
                kevs = NOKW
            ev = [nid, "call", evs, None, None, self.ctl, None, tick(), None, None]
        else:
            ev = [nid, "call", evs, None, None, self.ctl, None, tick(), None, None]
            aevs, kevs = spread(ev, evs, n, names)
            if ST.full:
                aevs, kevs = (LOST,) * len(a), dict.fromkeys(k, LOST)
            if ST.callees:
                self.made()
        fn = None
        if type(o) is Bound:
            o, fn = o.obj, o.fn
        r = call_method(self, ev, o, name, a, k, aevs, kevs, evs[0], fn)
        if ev[V] is None:
            ev[V] = snap(r)
        self.s.append(ev)
        return r

    # -- comprehensions

    def sub(self, nid, o):
        """The frame of a comprehension. Its first iterable was evaluated outside, as in Python."""
        e = grown(self.s.pop(), o)
        g = Frame(self.m, self.ctl)
        g.acc = []
        g.keys = []
        g.hks = []
        g.drop = []
        g.lq = e
        g.li = -1
        g.it0 = (o, e, pairs(o, e, g, nid))
        self.gs.append(g)
        return g

    def sua(self, nid, o):
        """The same for one that begins with `async for`."""
        g = Frame(self.m, self.ctl)
        g.acc = []
        g.keys = []
        g.hks = []
        g.drop = []
        g.it0 = (o, self.s.pop(), None)
        self.gs.append(g)
        return g

    def ia0(self, nid):
        return rounds_later(self, nid, *self.it0[:2])

    def ia1(self, nid, d, o):
        return rounds_later(self, nid, o, self.s.pop())

    def i0(self, nid):
        return self.rounds(self.it0[2], self.it0[1])

    def i1(self, nid, d, o):
        e = grown(self.s.pop(), o)
        return self.rounds(pairs(o, e, self, nid), e)

    def rounds(self, them, e):
        i, c = 0, self.ctl
        for x, xe in them:
            self.lx, self.le, self.li, self.lq = x, xe, i, e
            yield x
            i += 1
            self.ctl = c  # the next element does not depend on the tests of this one

    def ct(self, nid, d, v):
        evs = NODES[nid].kids(self)
        r = True if v else False
        ST.lr = None
        if type(v) not in ATOM:
            evs = (grown(evs[0], v),)
        ev = [nid, "test", evs, None, r, self.cs[d - 1], None, tick(), None, None]
        self.cs[d] = self.ctl = ev
        if not r and not ST.full:
            self.drop.append(ev)
        return r

    def es(self, v):
        self.hks.append(hk(v))
        return self.el(v)

    def ek(self, v):
        self.hks.append(hk(v))
        self.keys.append(self.s.pop())
        return v

    def el(self, v):
        e = self.s.pop()
        self.acc.append([e[N], "put", (e,), e, e[V], self.ctl, None, tick(), None, None] if e is not None else None)
        return v

    def ge(self, nid, v):
        e = self.s.pop()
        offer(v, [nid, "yield", (e,), e, snap(v), self.ctl, None, tick(), None, None], self.own)
        if self.drop:
            self.drop.append(None)  # what was left out before this did not make it end empty
        return v

    def cg(self, nid, v):
        g = self.gs.pop()
        o, e, _ = g.it0
        left_out = [nid, "drop", g.drop, None, None, None, None, tick(), None, None]  # g.drop will still grow
        g.own = [nid, "gen", (e,), None, Snap(("generator", -1, ())), self.ctl, None, tick(), None, (current(o), left_out)]
        self.s.append(g.own)
        GENS[id(v)] = weakref.ref(v, lambda _, i=id(v): GENS.pop(i, None)), g
        return v

    def cl(self, nid, r):
        g = self.gs.pop()
        nd = NODES[nid]
        ST.lr = None
        ev = [nid, nd.kind, (), None, snap(r), self.ctl, None, tick(), None, None]
        ev[W] = tuple([e for e in g.drop if e is not None]) + (g.it0[1], current(g.it0[0]))
        if not g.acc and g.it0[1] is not None and g.it0[1][W]:  # was it used up?
            ev[W] += tuple([e for e in g.it0[1][W] if e is not None and e[K] == "used"])
        acc = g.acc
        t = type(r)
        if t is list:
            if len(r) > 1 and r[0] is r[1] and type(r[0]) in PLAIN:  # [row for _ in range(3)]
                acc = [aliased(ev, x, e) for x, e in zip(r, acc)]
            SH[id(r)] = Shadow(r, r[:], acc, ev)
            if len(r) > 500:
                big(len(r))
            ev[P] = tuple(acc)
        elif t is dict:
            d = {}
            if len(acc) == len(r):
                for (k, v), e, ke in zip(r.items(), acc, g.keys):
                    d[hk(k)] = (v, e, ke)
            else:
                last = {h: (e, ke) for h, e, ke in zip(g.hks, acc, g.keys)}
                for k, v in r.items():
                    p = last.get(hk(k))
                    if p is not None:
                        d[hk(k)] = (v, p[0], p[1])
            ev[P] = tuple(acc) + tuple(g.keys)
            SH[id(r)] = Shadow(r, None, d, ev)
        else:
            d = {}
            for h, e in zip(g.hks, acc):
                if e is not None:
                    d.setdefault(h, e)
            ev[P] = tuple(acc)
            SH[id(r)] = Shadow(r, None, d, ev)
        self.s.append(ev)
        return r


MARK = ["mark"]
new_frame = object.__new__
GENS = {}
MAIN = Frame()  # the frame of the program's main module; run.py puts it here
GENERATOR = types.GeneratorType


def flat_names(shape):
    for x in shape:
        if type(x) is tuple:
            yield x
        else:
            yield from flat_names(x)


def spread(ev, evs, n, names):
    """Argument events for a call with * or ** in it."""
    aevs = []
    kevs = {}
    ps = [evs[0]]
    ws = []
    for i, e in enumerate(evs[1:]):
        star = type(e) is Star
        ps.append(e.ev if star else e)
        if star:
            inside = tuple([q for q in (e.evs if i < n else e.evs.values()) if q is not None and q is not e.ev])
            if inside:
                ws.append([ev[N], "whole", inside, None, None, ev[C], None, tick(), None, (e.ev,)])
        if i < n:
            if star:
                aevs += e.evs
            else:
                aevs.append(e)
        elif star:
            kevs.update(e.evs)
        else:
            kevs[names[i - n]] = e
    ev[P] = tuple(ps)
    if ws:
        ev[W] = (*(ev[W] or ()), *ws)
    return tuple(aevs), kevs


def is_default(fn, name, v):
    """Whether a parameter has its default. A functools.partial can have given it something else."""
    e = fn.defaults[name]
    return e is None or type(v) not in ATOM or type(e[V]) not in ATOM or type(e[V]) is type(v) and (e[V] == v or v != v)


def by_python():
    """For functions that are not called by the program's own hand, such as __getattr__ and __exit__: the line that did it."""
    for f in user_frames(getframe(2).f_back):
        F = frame_of(f)
        if F is not None:
            key = f.f_code, f.f_lineno, "line"
            if key not in NAMES_AT:
                NAMES_AT[key] = statement_at(f.f_code.co_filename, f.f_lineno)
            return Call([NAMES_AT[key], "call", (), None, None, F.ctl, None, tick(), None, None], (), NOKW, (), NOKW)
    return None


def handed(fn, params):
    """The call that gave a function to a pool of threads together with its arguments."""
    code = getframe(2).f_code
    for i, c in enumerate(ST.later):
        for j, x in enumerate(c.args):
            if type(x) is FUNCTION and x.__code__ is code and len(c.args) - j - 1 == len(params) and all(map(operator.is_, c.args[j + 1 :], params)):
                del ST.later[i]
                return c
    return None


def match(fn, params, c):
    """Events for a function's parameters, if this is the call that c describes. Ends with how many are `self`."""
    args = c.args
    pos = fn.pos
    n = len(pos)
    na = len(args)
    off = 0
    if n:
        first = params[0]
        if c.ctor or (first is c.self and c.self is not None and (not na or args[0] is not first or n > na)):
            off = 1
        elif na and first is not args[0]:
            off = 1
        elif not na and fn.name in ("__init__", "__new__"):
            off = 1
    m = min(n - off, na)
    for i in range(m):
        if params[i + off] is not args[i]:
            return None
    if na > m and fn.var is None:
        return None
    evs = []
    if off:
        evs.append(c.sev if c.sev is not None else (c.ev if c.ctor else None))
    kevs = c.kevs
    for i in range(off, n):
        if i - off < na:
            evs.append(c.aevs[i - off])
        elif pos[i] in kevs:
            evs.append(kevs[pos[i]])
        elif pos[i] in c.kw:
            evs.append(None)
        elif pos[i] not in fn.defaults or not is_default(fn, pos[i], params[i]):
            return None  # the function was called by something else, with an argument that is not in this call
        else:
            evs.append(fn.defaults[pos[i]])
    j = n
    if fn.var is not None:
        rest = c.aevs[m:]
        evs.append([c.ev[N], "tuple", rest, None, snap(params[j]), c.called(), None, tick(), rest, None])
        j += 1
    for name in fn.kwonly:
        if name not in c.kw and name in fn.defaults and not is_default(fn, name, params[j]):
            return None
        evs.append(kevs.get(name) if name in c.kw else fn.defaults.get(name))
        j += 1
    if fn.kw is not None:
        d = params[j]
        e = [c.ev[N], "dict", tuple(kevs.values()), None, snap(d), c.called(), None, tick(), None, None]
        new_dict(d, {k: (v, kevs.get(k), None) for k, v in d.items()}, e)
        evs.append(e)
    evs.append(off)
    return evs


def call(F, ev, func, a, k, aevs, kevs):
    t = type(func)
    if t is FUNCTION or t is BUILTIN or t is type or t is METHOD:
        if t is type and len(a) == 3 and issubclass(func, type):
            return invoke(ev, at_home(func), a, k, aevs, kevs, None, None, True)
        m = MODELS.get(func) if t is not METHOD else None
        if m is not None:
            return m(F, ev, func, a, k, aevs, kevs)
        if t is FUNCTION:
            if "__hc0__" in func.__globals__:
                r = invoke(ev, func, a, k, aevs, kevs)
            else:  # of a library, such as statistics.mean
                r = opaque(F, ev, func, a, k, aevs, kevs)
            if type(r) in STARTED:
                started(r, ev, a, k, aevs, kevs)
            return r
        if t is METHOD:
            o = func.__self__
            r = invoke(ev, func, a, k, aevs, kevs, o, None)
            if type(r) in STARTED:
                started(r, ev, a, k, aevs, kevs, o)
            if getattr(func, "__name__", "") == "shuffle" and isinstance(o, random.Random):
                shuffled(ev, a, F)
            if o is RANDOM:
                if func.__name__ == "seed":
                    ST.seeded = ev
                elif ST.seeded is not None and r is not None:
                    ev[W] = (*(ev[W] or ()), ST.seeded)
            return r
        if t is BUILTIN:
            o = func.__self__
            if o is not None and type(o) is not MODULE:
                m = method_model(type(o), func.__name__)
                if m is not None:
                    return m(F, ev, o, a, k, aevs, kevs, None)
            return opaque(F, ev, func, a, k, aevs, kevs)
        if t is type:
            return invoke(ev, func, a, k, aevs, kevs, None, None, True) if ours(func) else construct(
                ev, func, a, k, aevs, kevs
            )
    if t is LRU:
        return cached(ev, func, a, k, aevs, kevs)
    if isinstance(func, type):
        return construct(ev, func, a, k, aevs, kevs)
    if t is functools.partial and func in PARTIALS:
        es, ks = PARTIALS[func]
        if len(es) == len(func.args) and not any(x is HOLE for x in func.args):  # as if it had been called with all of them
            return call(F, ev, func.func, (*func.args, *a), {**func.keywords, **k}, (*es, *aevs), {**ks, **kevs})
    return opaque(F, ev, func, a, k, aevs, kevs, func)


def at_home(func):
    """func, to be called from the module of the program that calls it now: a new class asks for its name."""
    f = next(user_frames(getframe()), None)
    carry = types.FunctionType(CARRY, f.f_globals if f is not None else globals())
    return lambda *a, **k: carry(func, a, k)


PARTIALS = weakref.WeakKeyDictionary()  # functools.partial object -> events of the arguments that it holds
HOLE = getattr(functools, "Placeholder", object())
CARRY = (lambda func, a, k: func(*a, **k)).__code__
RANDOM = random.seed.__self__  # what the functions of the module random belong to


def holds_back(m):
    """Whether a context manager may keep an exception to itself, so that the program goes on after the with."""
    t = type(m)
    if t in MANAGERS:
        return "ex" in getattr(getattr(m, "gen", None), "gi_code", getframe().f_code).co_names  # it has an except
    f = getattr(t, "__exit__", None)
    return t is contextlib.suppress or type(f) is FUNCTION and "__hc0__" in f.__globals__ and "re" in f.__code__.co_names


MANAGERS = (contextlib._GeneratorContextManager, contextlib._AsyncGeneratorContextManager)
STARTED = frozenset((types.GeneratorType, types.CoroutineType, types.AsyncGeneratorType, *MANAGERS))


def started(r, ev, a, k, aevs, kevs, o=None, oe=None):
    """A generator or coroutine was made; its body runs later, maybe after other calls."""
    if type(r) in MANAGERS:
        r = r.gen
    f = getattr(r, "gi_frame", None) or getattr(r, "cr_frame", None) or getattr(r, "ag_frame", None)
    if f is not None:
        STARTS[id(f)] = Call(ev, a, k, aevs, kevs, o, oe)


def ours(cls):
    """Whether calling this class runs an __init__ or __new__ of the program itself."""
    r = OURS.get(cls)
    if r is None:
        f = getattr(cls, "__init__", None)
        r = OURS[cls] = (
            type(f) is FUNCTION
            and "__hc0__" in f.__globals__
            and not hasattr(cls, "__dataclass_fields__")
        )
    return r


OURS = weakref.WeakKeyDictionary()
PROPS = {}  # type -> names of its attributes that run code when read


def properties(t):
    out = set()
    if isinstance(t, type) and t.__module__ != "builtins":
        for c in t.__mro__ or ():
            for n, v in c.__dict__.items():
                if isinstance(v, PROPERTY):
                    out.add(n)
    return frozenset(out)


def construct(ev, cls, a, k, aevs, kevs):
    r = invoke(ev, cls, a, k, aevs, kevs, None, None, True)
    if type(r) not in PLAIN:
        enrich(ev, r, Call(ev, a, k, aevs, kevs))
        if type(r) is functools.partial and a:
            es, ks = PARTIALS.get(a[0], ((), {})) if type(a[0]) is functools.partial else ((), {})
            PARTIALS[r] = (*es, *aevs[1:]), {**ks, **kevs}
    return r


def cached(ev, func, a, k, aevs, kevs):
    """functools.lru_cache: a hit returns what an earlier call computed."""
    r = invoke(ev, func, a, k, aevs, kevs)
    try:
        key = (id(func), tuple([hk(x) for x in a]), tuple([(n, hk(x)) for n, x in k.items()]))
        if ev[S] is not None and ev[S][K] == "ret":
            CACHES[key] = (r, ev[S])
        else:
            old = CACHES.get(key)
            if old is not None and old[0] is r:
                ev[S] = old[1]
    except TypeError:
        pass
    return r


def opaque(F, ev, func, a, k, aevs, kevs, self_=None, sev=None):
    """A function we have no model of: what goes in may matter to what comes out."""
    nid = ev[N]
    sizes = None
    for i, x in enumerate(a):
        t = type(x)
        if t in ATOM:
            continue
        if t is FUNCTION and i < len(a) - 1 and "__hc0__" in x.__globals__:
            ST.later.append(Call(ev, a, k, aevs, kevs))
        if t in PLAIN or id(x) in ATTR:
            if sizes is None:
                sizes = []
                aevs = list(aevs)
                full = list(aevs)
            if t in (list, set, deque) or t in DICTS:
                sizes.append((x, len(x)))
            elif t is bytearray:
                sizes.append((x, bytes(x)))
            full[i] = whole(x, aevs[i], nid, F.ctl)
    r = invoke(ev, func, a, k, aevs, kevs, self_, sev)
    if sizes is not None:
        ev[W] = tuple([e for e in full if e is not None and e[K] == "whole"]) + (ev[W] or ())
        for x, n in sizes:
            if type(x) is bytearray:
                if x != n:
                    changed(x, ev, aevs)
                continue
            s = SH.get(id(x))
            if s is not None and s.obj is x:
                if len(x) != n:
                    s.cur = [nid, "mut", tuple(aevs), None, None, F.ctl, None, tick(), None, (s.cur,)]
                if s.hint is None or type(s.hint) is list:
                    s.hint = {}
                if len(s.hint) < 1000:
                    for y, e in zip(a, aevs):
                        if y is not x and e is not None:
                            s.hint[id(y)] = (y, e)
    return r


CHANGES = tuple("set add put push insert update append extend execute read_ load write register feed remove delete fill sort".split())


def changed(o, ev, evs):
    """Notes a change to an object whose insides we do not know, such as an array or a database connection."""
    if type(o) is bytearray:
        s = shadow_list(o)
        s.cur = [ev[N], "mut", tuple(evs), None, None, ev[C], ("bytes",), tick(), None, (s.cur,)]
        return
    if type(o) in PLAIN or is_a(o, (list, dict, set)):
        return
    d = attrs_of(o, True)
    old = d.get("*")
    e = [ev[N], "mut", tuple(evs), None, None, ev[C], ("foreign",), tick(), None, (old[1],) if old else None]
    d["*"] = (None, e)


class Bound:
    """An object, and the method of it that is about to be called."""

    __slots__ = ("obj", "fn")

    def __init__(self, obj, fn):
        self.obj = obj
        self.fn = fn


def find_method(o, name):
    """In a function of its own, so that clean_traceback() can tell that it was not the call that failed."""
    return getattr(o, name)


def call_method(F, ev, o, name, a, k, aevs, kevs, oe, fn=None):
    t = type(o)
    m = method_model(t, name)
    if m is not None:
        return m(F, ev, o, a, k, aevs, kevs, oe)
    if t is MODULE:
        return call(F, ev, fn or find_method(o, name), a, k, aevs, kevs)
    f = find_method(o, name) if fn is None else fn
    ft = type(f)
    if ft is METHOD:
        if "__hc0__" in getattr(f.__func__, "__globals__", ()):
            r = invoke(ev, f, a, k, aevs, kevs, f.__self__, oe)
            if type(r) in STARTED:
                started(r, ev, a, k, aevs, kevs, f.__self__, oe)
            return r
    if ft is BUILTIN and is_a(o, type):
        m = MODELS.get(f)
        if m is not None:
            return m(F, ev, f, a, k, aevs, kevs)
    if ft is BUILTIN or ft is METHOD:
        w = whole(o, oe, ev[N], F.ctl)
        r = opaque(F, ev, f, a, k, aevs, kevs, o, oe)
        if type(r) in STARTED:
            started(r, ev, a, k, aevs, kevs, f.__self__, oe)
        if w is not oe and w is not None:
            ev[W] = (ev[W] or ()) + (w,)
        if name == "shuffle" and isinstance(o, random.Random):
            shuffled(ev, a, F)
        if (t not in PLAIN or t is bytearray) and (r is None or name.startswith(CHANGES) or name == "pop"):
            changed(o, ev, (None, *aevs, *kevs.values()))
        return r
    r = call(F, ev, f, a, k, aevs, kevs)
    if name == "__init__" and is_a(getattr(f, "__self__", None), BaseException):
        message(f.__self__, a, aevs, ev)  # super().__init__("what went wrong")
    return r


def message(o, args, aevs, ev):
    """Notes where the arguments of an exception came from."""
    if args and len(o.args) == len(args) and all(x is y for x, y in zip(o.args, args)):
        es = tuple(aevs)
        attrs_of(o, True).setdefault("args", (o.args, [ev[N], "tuple", es, None, snap(o.args), ev[C], None, tick(), es, None]))


TM = {}  # type -> {method name: model}, for the types themselves; models.py fills it
TM_ALL = {}  # the same, with subclasses worked out


def method_model(t, name):
    d = TM_ALL.get(t)
    if d is None:
        d = {}
        if t in TM:
            d = TM[t]
        elif t.__module__ == "asyncio.queues":  # not imported unless the program does
            d = next((m for x, m in TM.items() if x.__module__ == "queue"), d)
        else:
            for base in (t.__mro__ or ()) if isinstance(t, type) else ():
                if base in TM:
                    for n, m in TM[base].items():
                        if getattr(t, n, None) is getattr(base, n, None):
                            d.setdefault(n, m)
        TM_ALL[t] = d
    return d.get(name)


MODELS = {}  # function or class -> model; models.py fills it

PROPERTY = (property, functools.cached_property, types.DynamicClassAttribute)
LRU = type(functools.lru_cache(lambda: 0))


def reordered(s, ev, F, why=()):
    """All that is in a list has been moved about: notes it with each element, as for sorting."""
    why = tuple([e for e in why if e is not None]) or None
    if len(s.evs) <= 2000:
        s.evs = [
            [ev[N], "sorted", (e,), e, e[V], F.ctl, i, tick(), None, why] if e is not None else None for i, e in enumerate(s.evs)
        ]


def shuffled(ev, a, F):
    if a and type(a[0]) is list:
        s = shadow_list(a[0])
        sync(s, a[0])
        reordered(s, ev, F)


def put_dict(o, k, v, ev, ke, new, nid, ctl):
    s = SH.get(id(o))
    if s is None or s.obj is not o:
        s = SH[id(o)] = Shadow(o, None, {}, None)
    h = hk(k)
    if new:
        if ke is not None:  # the key has got here by way of this line
            ke = [nid, "put", (ke,), ke, ke[V], ctl, None, tick(), None, None]
        s.evs[h] = (v, ev, ke)
        s.cur = [nid, "mut", (ev,), None, None, ctl, None, tick(), None, (s.cur,)]
    else:
        old = s.evs.get(h)
        s.evs[h] = (v, ev, old[2] if old is not None and old[2] is not None else ke)


def delete(o, k, ev, evs):
    t = type(o)
    if t is list or t is deque or t is bytearray:
        s = shadow_list(o)
        n = len(o)
        del o[k]
        if len(o) == n:  # a slice with nothing in it
            return
        if t is not deque:
            del s.evs[k]
        s.vals = list(o)
        if len(s.evs) != len(s.vals):
            s.evs = [None] * len(s.vals)
        s.cur = ev
        s.shift(k if type(k) is int else k.indices(n)[0] if type(k) is slice else 0, n)
    elif t in DICTS:
        del o[k]
        s = SH.get(id(o))
        if s is not None and s.obj is o:
            s.evs.pop(hk(k), None)
            s.cur = ev
            s.took(hk(k))
    else:
        invoke(ev, operator.delitem, (o, k), NOKW, evs[:2], NOKW, o, evs[0])


def getitem(ev, o, k, evs):
    t = type(o)
    if type(k) is slice and (t is list or t is tuple or t is str):
        return getslice(ev, o, k, evs)
    if t is list or t is tuple or t is deque or t is bytearray:
        r = o[k]
        if type(k) is not int:
            if not hasattr(type(k), "__index__"):
                return r
            k = operator.index(k)
        ev[S] = e = elem(o, k + len(o) if k < 0 else k, r, evs[0])
        if t is not tuple:
            s = SH.get(id(o))
            if e is None:
                ev[W] = (current(o),)
            else:
                k = k + len(o) if k < 0 else k
                m = s.who_moved(k, e) if s is not None else None
                if m is not None:
                    ev[W] = (m,)
                if e[K] == "sorted" and (m is not None or e[X] != k):
                    ev[X] = ("elsewhere",)  # it is not there any more where sorting put it
        return r
    if t is str:
        r = o[k]
        k = operator.index(k)
        ev[X] = [(0, 1, evs[0], k + len(o) if k < 0 else k)]
        return r
    if t in DICTS:
        n = len(o)
        if t is defaultdict and k not in o:
            r = invoke(ev, operator.getitem, (o, k), NOKW, evs, NOKW)
            if len(o) != n:
                v = [ev[N], "default", (ev[S],) if ev[S] else (), ev[S], snap(r), ev[C], None, tick(), None, None]
                ev[S] = v
                put_dict(o, k, r, v, evs[1], True, ev[N], ev[C])
            return r
        r = o[k]
        ev[S] = dict_get(o, k, r)
        if t is Counter and k not in o:
            absent(ev, o, k)
        return r
    if t in PLAIN:
        return o[k]
    r = invoke(ev, operator.getitem, (o, k), NOKW, evs, NOKW, o, evs[0])
    if ev[S] is None:
        if is_a(o, dict):
            ev[S] = dict_get(o, k, r)
        elif is_a(o, tuple) and type(k) is int:
            ev[S] = elem(o, k + len(o) if k < 0 else k, r, evs[0])
        elif is_a(o, list) and type(k) is int:
            ev[S] = elem(o, k + len(o) if k < 0 else k, r, evs[0])
        else:
            unknown(ev, o, evs[0])
    return r


def unknown(ev, o, e):
    """What was read out of an object we know nothing about depends on what was done to it."""
    d = attrs_of(o)
    if d and "*" in d:
        ev[W] = (ev[W] or ()) + (whole(o, e, ev[N], ev[C]),)


def aliased(ev, x, e):
    """The event of an object that is now in several places at once, if that could make a difference."""
    t = type(x)
    if e is None or t in ATOM or t in FIXED or t.__module__ in STANDARD and t not in PLAIN or is_a(x, Enum):
        return e
    return [ev[N], "alias", (e,), e, e[V], ev[C], None, tick(), e[E], None]


def twins(o, r, ev):
    """r is a copy of o, but not of what is in it: notes that with each list, dict and so on that is now in both."""
    a, b = SH.get(id(o)), SH.get(id(r))
    if a is None or b is None or a.obj is not o or type(a.evs) is not type(b.evs) or len(r) > 2000:
        return
    inner = lambda x, e: e is not None and type(x) in PLAIN and type(x) not in ATOM and type(x) not in FIXED
    twin = lambda e: [ev[N], "twin", (e,), e, e[V], ev[C], None, tick(), e[E], None]
    lent = lambda e: [ev[N], "twin", (e,), e, e[V], ev[C], ("lent",), tick(), e[E], None]  # it was there before
    if type(b.evs) is list:
        if len(a.evs) == len(r):
            for i, (x, e) in enumerate(zip(r, b.evs)):
                if inner(x, e):
                    a.evs[i], b.evs[i] = lent(e), twin(e)
    else:
        for h, t in list(b.evs.items()):
            if type(t) is tuple and h in a.evs and inner(t[0], t[1]):
                a.evs[h], b.evs[h] = (t[0], lent(t[1]), t[2]), (t[0], twin(t[1]), t[2])


def shared_by(e):
    """The event that put this object in several places, if there is one."""
    for _ in range(6):
        if e is None:
            break
        if e[K] in ("twin", "alias") or e[X] == ("class",):
            return e
        e = e[S]
    return None


def getslice(ev, o, k, evs):
    t = type(o)
    if t is str:
        r = o[k]
        a, b, st = k.indices(len(o))
        if r:
            if st == 1:
                ev[X] = [(0, len(r), evs[0], a)]
            else:
                ev[X] = [(i, i + 1, evs[0], j) for i, j in enumerate(range(a, b, st))]
        else:
            ev[X] = []
        return r
    if t is list or t is tuple:
        r = o[k]
        es = all_elems(o, evs[0])[k]
        if t is list:
            new_list(r, es, ev)
        else:
            ev[E] = tuple(es)
        ev[W] = (current(o),)
        if t is list and k == slice(None):
            twins(o, r, ev)
        return r
    if t in PLAIN:
        return o[k]
    r = invoke(ev, operator.getitem, (o, k), NOKW, (evs[0], None), NOKW, o, evs[0])
    if ev[S] is None and ev[X] is None:
        unknown(ev, o, evs[0])
    return r


def binary(ev, fn, sym, a, b, evs, F, inplace=False):
    """An operator on anything but two numbers."""
    ta, tb = type(a), type(b)
    if (ta in VIEWS or tb in VIEWS) and sym in "&|-^" and ta in SETS and tb in SETS:
        return join_sets(ev, fn, a, b, evs)
    if ta not in PLAIN or tb not in PLAIN:
        r = invoke(ev, fn, (a, b), NOKW, evs, NOKW, a, evs[0])
        if sym in ("in", "not in") and ev[S] is not None:
            ev[S], ev[W] = None, (ev[W] or ()) + (ev[S],)
        elif ev[S] is None and ta not in PLAIN and sym in ("==", "!="):
            wa, wb = whole(a, evs[0], ev[N], ev[C]), whole(b, evs[1], ev[N], ev[C])
            ev[W] = (wa, wb)
        return r
    if ta is bytearray and inplace:
        r = fn(a, b)
        changed(r, ev, evs[1:])
        return r
    if ta is str and (tb is str or sym not in TESTS):
        r = fn(a, b)
        if sym == "+":
            n = len(a)
            ev[X] = [(0, n, evs[0], 0), (n, len(r), evs[1], 0)]
        elif sym == "%":
            percent(ev, a, b, evs, r, F)
        elif sym == "*":
            n = len(a)
            if n and len(r) < 100_000:
                ev[X] = [(i, i + n, evs[0], 0) for i in range(0, len(r), n)]
        return r
    if ta in ATOM and tb in ATOM:
        r = fn(a, b)
        if tb is str and sym == "*":
            n = len(b)
            if n and len(r) < 100_000:
                ev[X] = [(i, i + n, evs[1], 0) for i in range(0, len(r), n)]
        return r
    if sym == "+":
        if ta is list:
            ea = all_elems(a, evs[0])
            if inplace and tb is not list and tb is not tuple:
                got = list(pairs(b, evs[1], F, ev[N]))
                b = [x[0] for x in got]
                eb = [x[1] for x in got]
            else:
                eb = all_elems(b, evs[1]) if tb in (list, tuple) else []
            r = fn(a, b)
            s = SH.get(id(r)) if inplace else None
            if s is not None and s.obj is r:
                s.vals, s.evs = list(r), ea + eb
                if b:
                    s.cur = [ev[N], "mut", (evs[1],), None, None, ev[C], None, tick(), None, (s.cur,)]
                else:
                    idle(s, ev, evs[1])
            else:
                new_list(r, ea + eb, ev)
            return r
        if ta is tuple and tb is tuple:
            r = fn(a, b)
            ev[E] = tuple(all_elems(a, evs[0]) + all_elems(b, evs[1]))
            return r
        if ta is deque and inplace:
            ea, eb = all_elems(a, evs[0]), all_elems(b, evs[1]) if tb in (list, tuple, deque) else []
            r = fn(a, b)
            if len(ea) + len(eb) == len(r):
                new_list(r, ea + eb, ev)
            return r
    elif sym == "*":
        if ta in (list, tuple) or tb in (list, tuple):
            seq, se, times = (a, evs[0], b) if ta in (list, tuple) else (b, evs[1], a)
            es = all_elems(seq, se)
            if times.__class__ is int and times > 1:
                es = [aliased(ev, x, e) for x, e in zip(seq, es)]
            r = fn(a, b)
            if type(times) in (int, bool):
                if type(r) is list:
                    new_list(r, es * max(times, 0), ev)
                else:
                    ev[E] = tuple(es * max(times, 0))
            return r
    elif sym in ("in", "not in"):
        r = fn(a, b)
        if tb in (list, tuple, set, frozenset, deque) and len(b) <= 2000:
            ev[W] = (whole(b, evs[1], ev[N], ev[C], 2),)
        else:
            ev[W] = (current(b),)
        e = found(a, b, evs[1]) if r is (sym == "in") else gone_event(b, a)
        if e is not None:
            ev[W] = (e, *ev[W])
        return r
    elif sym in TESTS:
        r = fn(a, b)
        if sym not in ("is", "is not"):
            ev[W] = (whole(a, evs[0], ev[N], ev[C]), whole(b, evs[1], ev[N], ev[C]))
        return r
    elif ta in (set, frozenset) or ta in DICTS or tb in (set, frozenset):
        return join_sets(ev, fn, a, b, evs, sym == "|" and ta in DICTS)
    return fn(a, b)


def simple(x):
    return type(x) in ATOM or type(x) is tuple and all([type(y) in ATOM for y in x])


def found(a, b, e):
    """The event of the element of b, a list or the like, that is or equals a."""
    if type(b) in (set, frozenset) or type(b) in DICTS:
        return key_event(b, a)
    if type(b) in (list, tuple, deque) and len(b) <= 2000:
        for i, x in enumerate(b):
            if x is a or simple(x) and simple(a) and x == a:
                return all_elems(b, e)[i]
            if not simple(x) or not simple(a):
                return None  # comparing them could run code of the program
    return None


VIEWS = {type({}.keys()), type({}.items()), type(OrderedDict().keys()), type(OrderedDict().items())}
SETS = VIEWS | {set, frozenset}


def join_sets(ev, fn, a, b, evs, later=False):
    """a | b, a & b and so on: every element of the result comes from one of the two. With `later`, from b if it can."""
    ea, eb = known(a), known(b)
    r = fn(a, b)
    if type(r) in PLAIN and is_a(r, (set, frozenset, dict)):
        merged = {**ea, **eb} if later else {**eb, **ea}
        keep = {hk(x) for x in r}
        SH[id(r)] = Shadow(r, None, {h: e for h, e in merged.items() if h in keep}, ev)
        ev[W] = (whole(a, evs[0], ev[N], ev[C], 1), whole(b, evs[1], ev[N], ev[C], 1))
    return r


TESTS = frozenset(("==", "!=", "<", "<=", ">", ">=", "in", "not in", "is", "is not"))


def known(o):
    s = SH.get(id(o))
    return s.evs if s is not None and s.obj is o and type(s.evs) is dict else {}


# Filled in by text.py, which needs this module first.
percent = formatted = like = None
