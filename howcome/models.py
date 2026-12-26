"""What the builtins and parts of the standard library do with the values they are given.

A model does the real thing, usually by calling the real function, and notes on
the call's event which operand the result came from. Functions without a model
still work: their result then simply depends on everything that went in.
"""

import builtins
import collections
import copy
import csv
import dataclasses
import functools
import heapq
import io
import itertools
import json
import operator
import os
import pathlib
import queue
import re
import sys
import types
import typing
import warnings
import weakref
from collections import Counter, OrderedDict, defaultdict, deque

from . import runtime as rt
from . import testing, text
from .runtime import (
    ATOM,
    C,
    E,
    FILES_IN,
    K,
    MODELS,
    N,
    NOKW,
    NUM,
    P,
    PLAIN,
    S,
    SH,
    ST,
    TM,
    V,
    W,
    X,
    Call,
    FileIn,
    It,
    Shadow,
    Source,
    Steps,
    all_elems,
    call,
    current,
    dict_get,
    file_in,
    hk,
    invoke,
    is_a,
    key_event,
    new_dict,
    new_list,
    pairs,
    snap,
    sync,
    tick,
    whole,
)

def model(*fs):
    def deco(m):
        for f in fs:
            MODELS[f] = m
        return m

    return deco


def gather(o, e, F, ev):
    """Everything an iterable gives: values and events."""
    if type(o) is list or type(o) is tuple:
        es = all_elems(o, e)
        if None in es:
            nid, ctl = ev[N], F.ctl
            es = [
                x if x is not None else [nid, "item", (e,), None, snap(v), ctl, i, tick(), None, None]
                for i, (x, v) in enumerate(zip(es, o))
            ]
        return o, es
    vals, es = [], []
    for v, x in pairs(o, e, F, ev[N]):
        vals.append(v)
        es.append(x)
    return vals, es


def fill(add, o, e, F, ev):
    """The same for something that is filled step by step, by add(v). An error on the way is the third result:
    what came before the error has been added all the same."""
    vals, es = [], []
    try:
        for v, x in pairs(o, e, F, ev[N]):
            add(v)
            vals.append(v)
            es.append(x)
    except BaseException as error:
        return vals, es, error
    return vals, es, None


def call_key(F, ev, key, vals, es):
    """key(x) for every x: the results and their events."""
    keys, kes = [], []
    for v, e in zip(vals, es):
        x = [ev[N], "callback", (None, e), None, None, F.ctl, None, tick(), None, None]
        r = call(F, x, key, (v,), NOKW, (e,), NOKW)
        x[V] = snap(r)
        keys.append(r)
        kes.append(x)
    return keys, kes


# -- plain functions ---------------------------------------------------------


@model(
    int, float, bool, complex, abs, round, ord, chr, hex, bin, oct, divmod, pow, hash, id, callable, isinstance, issubclass,
    hasattr, type, ascii, memoryview, object, sys.exit, sys.getsizeof, sys.getrecursionlimit,
)  # fmt: skip
def m_plain(F, ev, func, a, k, aevs, kevs):
    for x in a:
        if type(x) not in ATOM:
            if func is type and type(x) is It:
                return x._cls
            if func in (type, isinstance, id, callable, hasattr, issubclass, object):
                r = func(*a, **k)
                ST.lr = None
                return r
            return invoke(ev, func, a, k, aevs, kevs, a[0], aevs[0])
    return func(*a, **k)


@model(*[getattr(typing, n) for n in ("TypeVar", "ParamSpec", "TypeVarTuple") if hasattr(typing, n)])
def m_typevar(F, ev, func, a, k, aevs, kevs):
    r = func(*a, **k)
    r.__module__ = sys._getframe().f_globals.get("__name__")  # set in C, from the calling frame
    return r


@model(len)
def m_len(F, ev, func, a, k, aevs, kevs):
    if len(a) != 1 or k:
        return len(*a, **k)
    o = a[0] if len(a) == 1 else None
    if type(o) in rt.PLAIN:
        ev[W] = (current(o),)
        return len(o)
    r = invoke(ev, len, a, k, aevs, kevs, o, aevs[0] if aevs else None)
    return r


@model(bool)
def m_bool(F, ev, func, a, k, aevs, kevs):
    if len(a) == 1 and not k:
        if type(a[0]) in rt.PLAIN:
            ev[W] = (current(a[0]),)
        else:
            return invoke(ev, bool, a, k, aevs, kevs, a[0], aevs[0])
    return bool(*a, **k)


@model(str)
def m_str(F, ev, func, a, k, aevs, kevs):
    if len(a) != 1 or k:
        return rt.opaque(F, ev, func, a, k, aevs, kevs)
    r, e = text.text_of(a[0], aevs[0], F, ev[N])
    if e is not None:
        if type(a[0]) is str:
            ev[X] = [(0, len(r), e, 0)] if r else []
        else:
            ev[X], ev[S], ev[W] = e[X], e[S], e[W]
    return r


@model(vars)
def m_vars(F, ev, func, a, k, aevs, kevs):
    r = func(*a, **k)
    if a and type(r) is dict:
        rt.as_dict(a[0], r, ev)
    return r


@model(dir)
def m_dir(F, ev, func, a, k, aevs, kevs):
    r = func(*a, **k)
    return [n for n in r if type(n) is not str or n[:3] != "@hc" and n != "__hc0__"] if type(r) is list else r


@model(repr)
def m_repr(F, ev, func, a, k, aevs, kevs):
    if len(a) != 1 or k:
        return repr(*a, **k)
    r, ev[X] = text.repr_of(a[0], aevs[0], F, ev[N])
    return r


@model(format)
def m_fmt(F, ev, func, a, k, aevs, kevs):
    if not 0 < len(a) <= 2 or k:
        return format(*a, **k)
    return text.formatted(ev, a[0], -1, a[1] if len(a) > 1 else "", aevs[0], F)


@model(getattr)
def m_getattr(F, ev, func, a, k, aevs, kevs):
    if len(a) < 2 or type(a[1]) is not str:
        return getattr(*a)
    o, name = a[0], a[1]
    ST.lr = None
    r = getattr(*a)
    lr = ST.lr
    ST.lr = None
    if lr is not None and lr[0] is r:
        ev[S] = lr[1]
    elif type(o) is rt.MODULE and id(o) in rt.MODF:
        ev[S] = rt.MODF[id(o)].v.get(name)
    else:
        ev[S] = rt.attr_event(o, name, r)
        if ev[S] is None and len(a) > 2 and r is a[2]:
            ev[S] = aevs[2]
            if type(o) is not rt.MODULE and name not in getattr(o, "__dict__", ()):
                ev[X] = ("absent", rt.like(getattr(o, "__dict__", ()), name), False)
    return r


@model(setattr)
def m_setattr(F, ev, func, a, k, aevs, kevs):
    if len(a) != 3 or type(a[1]) is not str:
        return setattr(*a)
    F.set_attr(ev[N], a[2], a[0], a[1], (aevs[2], aevs[0]))


@model(sum)
def m_sum(F, ev, func, a, k, aevs, kevs):
    if not a:
        return sum(*a, **k)
    vals, es = gather(a[0], aevs[0], F, ev)
    start = a[1:] or ((k["start"],) if "start" in k else ())
    ev[X] = ("el", es)
    ev[W] = (current(a[0]),)
    if all([type(v) in NUM for v in vals]):
        return sum(vals, *start)
    r = invoke(ev, sum, (vals,) + tuple(start), NOKW, aevs)
    if type(r) is list:
        flat = []
        for v, e in zip(vals, es):
            flat += all_elems(v, e) if type(v) is list else []
        new_list(r, flat if len(flat) == len(r) else [None] * len(r), ev)
    elif type(r) is tuple:
        flat = []
        for v, e in zip(vals, es):
            flat += all_elems(v, e) if is_a(v, tuple) else []
        ev[E] = tuple(flat) if len(flat) == len(r) else None
    return r


@model(min, max)
def m_extreme(F, ev, func, a, k, aevs, kevs):
    if not a or not set(k) <= {"key", "default"}:
        return func(*a, **k)
    if len(a) == 1:
        vals, es = gather(a[0], aevs[0], F, ev)
        if not vals:
            if "default" in k:
                ev[S] = kevs.get("default")
                ev[W] = (current(a[0]),)
            return func([], **k)
    else:
        vals, es = a, aevs
    key = k.get("key")
    if key is not None:
        keys, kes = call_key(F, ev, key, vals, es)
    else:
        keys, kes = vals, es
    i = func(range(len(vals)), key=keys.__getitem__)
    ST.lr = None
    ev[S] = es[i]
    ev[W] = tuple(kes)
    return vals[i]


@model(any, all)
def m_any(F, ev, func, a, k, aevs, kevs):
    if len(a) != 1 or k:
        return func(*a, **k)
    stop = func is any
    seen = []
    for v, e in pairs(a[0], aevs[0], F, ev[N]):
        seen.append(e)
        if (True if v else False) is stop:
            break
    else:
        stop = not stop
    ST.lr = None
    ev[X] = ("el", seen)
    return stop


def sort(F, ev, vals, es, k):
    """The order that sorting gives, as (values, events)."""
    key, reverse = k.get("key"), k.get("reverse", False)
    if key is not None:
        keys, kes = call_key(F, ev, key, vals, es)
    else:
        keys, kes = vals, es
    n = len(vals)
    outer = ST.opq
    ST.opq = Call(ev, (vals,), NOKW, (None,), NOKW)
    try:
        order = sorted(range(n), key=keys.__getitem__, reverse=reverse)
    finally:
        ST.opq = outer
        ST.lr = None
    nid, ctl = ev[N], F.ctl
    order_ev = [nid, "order", (), None, None, ctl, None, tick(), None, tuple(kes)]
    out = [
        [nid, "sorted", (es[i],), es[i], es[i][V] if es[i] is not None else snap(vals[i]), ctl, j, tick(), None, (order_ev,)]
        for j, i in enumerate(order)
    ]
    ev[W] = (ev[W] or ()) + (order_ev,)
    return [vals[i] for i in order], out


@model(sorted)
def m_sorted(F, ev, func, a, k, aevs, kevs):
    if len(a) != 1 or not set(k) <= {"key", "reverse"}:
        return sorted(*a, **k)
    vals, es = gather(a[0], aevs[0], F, ev)
    ev[W] = (current(a[0]),)
    r, es = sort(F, ev, vals, es, k)
    new_list(r, es, ev)
    return r


@model(list)
def m_list(F, ev, func, a, k, aevs, kevs):
    if len(a) != 1 or k:
        r = list(*a, **k)
        new_list(r, [], ev)
        return r
    vals, es = gather(a[0], aevs[0], F, ev)
    r = list(vals)
    ev[W] = (current(a[0]),)
    new_list(r, es, ev)
    if type(a[0]) is list:
        rt.twins(a[0], r, ev)
    return r


@model(tuple)
def m_tuple(F, ev, func, a, k, aevs, kevs):
    if len(a) != 1 or k:
        return tuple(*a, **k)
    vals, es = gather(a[0], aevs[0], F, ev)
    ev[W] = (current(a[0]),)
    if type(a[0]) is tuple:
        ev[S] = aevs[0]
        return a[0]
    ev[E] = tuple(es)
    return tuple(vals)


@model(set, frozenset)
def m_set(F, ev, func, a, k, aevs, kevs):
    if len(a) != 1 or k:
        r = func(*a, **k)
        new_dict(r, {}, ev)
        return r
    if func is frozenset and type(a[0]) is frozenset:
        ev[S] = aevs[0]
        return a[0]
    vals, es = gather(a[0], aevs[0], F, ev)
    r = func(a[0] if type(a[0]) in rt.DICTS or type(a[0]) is set else vals)
    ev[W] = (current(a[0]),)
    d = {}
    for v, e in zip(vals, es):
        d.setdefault(hk(v), e)
    new_dict(r, d, ev)
    return r


def dict_items(F, ev, a, k, aevs, kevs):
    """The entries that dict(...) or .update(...) add: (key, value, value event, key event)."""
    if a:
        o, e = a[0], aevs[0]
        if is_a(o, dict):
            for x, v in o.items():
                yield x, v, dict_get(o, x, v), key_event(o, x)
        elif hasattr(o, "keys"):
            for x in o.keys():
                yield x, o[x], None, None
        else:
            for i, (pair, pe) in enumerate(pairs(o, e, F, ev[N])):
                if type(pair) is not tuple and type(pair) is not list:
                    es = [pe, pe]
                    pair = tuple(pair)
                else:
                    es = all_elems(pair, pe)
                if len(pair) != 2:
                    raise ValueError(
                        f"dictionary update sequence element #{i} has length {len(pair)}; 2 is required"
                    )
                yield pair[0], pair[1], es[1] or pe, es[0] or pe
    for x, v in k.items():
        yield x, v, kevs.get(x), None


@model(dict, OrderedDict)
def m_dict(F, ev, func, a, k, aevs, kevs):
    if len(a) > 1:
        return func(*a, **k)
    if a and is_a(a[0], dict) and type(a[0]) not in rt.DICTS:
        # A subclass may have its own idea of its keys.
        r = invoke(ev, func, a, k, aevs, kevs)
        old = rt.known(a[0])
        new_dict(r, {hk(x): old[hk(x)] for x in r if hk(x) in old}, ev)
        ev[W] = (current(a[0]),)
        return r
    items = list(dict_items(F, ev, a, k, aevs, kevs))
    r = func([(x, v) for x, v, _, _ in items])
    if a:
        ev[W] = (current(a[0]),)
    d = {}
    for x, v, e, ke in items:
        h = hk(x)
        d[h] = (v, e, d[h][2] if h in d else ke)
    new_dict(r, d, ev)
    if a and type(a[0]) in rt.DICTS:
        rt.twins(a[0], r, ev)
    return r


@model(defaultdict)
def m_defaultdict(F, ev, func, a, k, aevs, kevs):
    items = list(dict_items(F, ev, a[1:], k, aevs[1:], kevs))
    r = func(a[0] if a else None, [(x, v) for x, v, _, _ in items])
    new_dict(r, {hk(x): (v, e, ke) for x, v, e, ke in items}, ev)
    return r


@model(deque)
def m_deque(F, ev, func, a, k, aevs, kevs):
    if not a or not set(k) <= {"maxlen"} or len(a) > 2:
        r = func(*a, **k)
        new_list(r, [], ev)
        return r
    vals, es = gather(a[0], aevs[0], F, ev)
    r = func(vals, *a[1:], **k)
    new_list(r, es[len(es) - len(r) :] if len(r) else [], ev)
    return r


def counts(F, ev, r, vals, es, old=None):
    """Events for the values of a Counter: each count goes back to everything that was counted."""
    d = dict(old or {})
    seen = {}
    for v, e in zip(vals, es):
        seen.setdefault(hk(v), (v, []))[1].append(e)
    nid, ctl = ev[N], F.ctl
    for h, (v, xs) in seen.items():
        n = r[v]
        was = d.get(h)
        c = [nid, "counted", tuple(xs), None, n, ctl, None, tick(), None, (was[1],) if was else None]
        d[h] = (n, c, was[2] if was else xs[0])
    return d


@model(Counter)
def m_counter(F, ev, func, a, k, aevs, kevs):
    if not a or is_a(a[0], dict) or k:
        r = func(*a, **k)
        if a and is_a(a[0], dict):
            new_dict(r, dict(rt.known(a[0])), ev)
        else:
            new_dict(r, {} if a else {hk(n): (v, kevs.get(n), None) for n, v in k.items()}, ev)
        return r
    vals, es = gather(a[0], aevs[0], F, ev)
    r = func(vals)
    ev[W] = (current(a[0]),)
    new_dict(r, counts(F, ev, r, vals, es), ev)
    return r


# -- iterators ---------------------------------------------------------------


def ours(F, ev, cls, gen, native=None, size=None):
    r = It(gen, cls, ev)
    r._size = size
    r._native = native
    ev[V] = rt.Snap((cls.__name__, -1, ()))
    return r


@model(enumerate)
def m_enumerate(F, ev, func, a, k, aevs, kevs):
    if not 0 < len(a) + len(k) <= 2 or not set(k) <= {"iterable", "start"} or (a and "iterable" in k):
        return enumerate(*a, **k)
    o = a[0] if a else k["iterable"]
    oe = aevs[0] if a else kevs.get("iterable")
    start = operator.index(a[1] if len(a) > 1 else k.get("start", 0))
    inner = pairs(o, oe, F, ev[N])
    se = aevs[1] if len(a) > 1 else kevs.get("start")

    i = start - 1
    nid = ev[N]

    def step():
        nonlocal i
        v, e = next(inner)
        i += 1
        c = [nid, "count", (se,), None, i, F.ctl, None, tick(), None, None]
        t = (i, v)
        return t, [nid, "tuple", (c, e), None, snap(t), F.ctl, None, tick(), (c, e), None]

    return ours(F, ev, enumerate, Steps(step))


@model(zip)
def m_zip(F, ev, func, a, k, aevs, kevs):
    if not set(k) <= {"strict"}:
        return zip(*a, **k)
    its = [pairs(o, e, F, ev[N]) for o, e in zip(a, aevs)]
    strict = k.get("strict", False)

    nid = ev[N]

    def step():
        got = []
        for i, it in enumerate(its):
            x = next(it, None)
            if x is None:
                if strict:
                    if i:
                        s = " " if i == 1 else "s 1-"
                        raise ValueError(f"zip() argument {i + 1} is shorter than argument{s}{i}")
                    for j, other in enumerate(its[1:], 1):
                        if next(other, None) is not None:
                            s = " " if j == 1 else "s 1-"
                            raise ValueError(f"zip() argument {j + 1} is longer than argument{s}{j}")
                raise StopIteration
            got.append(x)
        if not got:
            raise StopIteration
        t = tuple([x[0] for x in got])
        es = tuple([x[1] for x in got])
        return t, [nid, "tuple", es, None, snap(t), F.ctl, None, tick(), es, None]

    return ours(F, ev, zip, Steps(step))


@model(map)
def m_map(F, ev, func, a, k, aevs, kevs):
    if len(a) < 2 or k:
        return map(*a, **k)
    f = a[0]
    its = [pairs(o, e, F, ev[N]) for o, e in zip(a[1:], aevs[1:])]

    nid = ev[N]

    def step():
        got = [next(it) for it in its]
        es = tuple([x[1] for x in got])
        e = [nid, "callback", (None,) + es, None, None, F.ctl, None, tick(), None, None]
        r = call(F, e, f, tuple([x[0] for x in got]), NOKW, es, NOKW)
        e[V] = snap(r)
        return r, e

    return ours(F, ev, map, Steps(step))


@model(filter)
def m_filter(F, ev, func, a, k, aevs, kevs):
    if len(a) != 2 or k:
        return filter(*a, **k)
    f, o = a
    inner = pairs(o, aevs[1], F, ev[N])

    nid = ev[N]

    def step():
        while True:
            v, e = next(inner)
            if f is None:
                r, c = v, e
            else:
                c = [nid, "callback", (None, e), None, None, F.ctl, None, tick(), None, None]
                r = call(F, c, f, (v,), NOKW, (e,), NOKW)
                c[V] = snap(r)
            t = [nid, "test", (c,), None, bool(r), F.ctl, None, tick(), None, None]
            ST.lr = None
            if t[V]:
                if left_out:
                    left_out.append(None)
                return v, [nid, "put", (e,), e, e[V] if e is not None else snap(v), t, None, tick(), None, None]
            left_out.append(t)

    left_out = []
    ev[W] = (*(ev[W] or ()), [nid, "drop", left_out, None, None, None, None, tick(), None, None])
    return ours(F, ev, filter, Steps(step))


@model(reversed)
def m_reversed(F, ev, func, a, k, aevs, kevs):
    if len(a) != 1 or k:
        return reversed(*a, **k)
    o, oe = a[0], aevs[0]
    t = type(o)
    if t in (list, tuple, str, range, deque):
        back = reversed(o)

        def gen():
            nid = ev[N]
            i = -1 if t is range else len(o) - 1
            for v in back:
                if t is range:
                    e = [nid, "count", (oe,), None, v, F.ctl, None, tick(), None, None]
                elif t is str:
                    e = [nid, "str", (oe,), None, v, F.ctl, [(0, 1, oe, i)], tick(), None, None]
                else:
                    e = rt.elem(o, i, v, oe) or rt.item(nid, oe, v, F, i)
                yield v, e
                i -= 1

        return ours(F, ev, type(back), gen(), size=None if t is range else len(o))
    if type(o) in rt.DICTS:
        back = reversed(o)

        def gen():
            for x in back:
                yield x, key_event(o, x)

        return ours(F, ev, type(reversed(o)), gen())
    return rt.opaque(F, ev, func, a, k, aevs, kevs)


@model(iter)
def m_iter(F, ev, func, a, k, aevs, kevs):
    if len(a) != 1 or k:
        return iter(*a, **k)
    o = a[0]
    if type(o) in rt.PAIRS:
        native = iter(o)
        size = len(o) if hasattr(type(o), "__len__") and type(o) is not range else None
        return ours(F, ev, type(native), pairs(o, aevs[0], F, ev[N]), size=size)
    if hasattr(type(o), "__next__"):
        ev[S] = aevs[0]
        return iter(o)
    return invoke(ev, iter, a, k, aevs, kevs, o, aevs[0])


@model(next)
def m_next(F, ev, func, a, k, aevs, kevs):
    if not 0 < len(a) <= 2 or k:
        return next(*a, **k)
    o = a[0]
    f = file_in(o)
    if ST.ly is not None:
        rt.fed()
    ST.lr = None
    try:
        r = next(o)
    except StopIteration:
        if len(a) > 1:
            ev[S] = aevs[1]
            return a[1]
        raise
    ly, lr = ST.ly, ST.lr
    ST.ly = ST.lr = None
    if f is not None:
        ev[S] = f.take(r, ev[N], aevs[0], F.ctl)
    elif ly is not None and ly[0] is r:
        ev[S] = ly[1]
    elif lr is not None and lr[0] is r:
        ev[S] = lr[1]
    elif is_a(o, csv.DictReader) and ly is not None:
        ev[S] = dict_row(o, r, ly, ev, F)
    return r


# -- list, dict, set and deque methods ---------------------------------------


def lst(o):
    """The shadow of a list if it is in step with it as far as one glance can tell; otherwise brought up to date."""
    s = SH.get(id(o))
    if s is None or s.obj is not o or len(s.vals) != len(o):
        return rt.shadow_list(o)
    return s


def put(ev, F, v, e, one=True):
    """An event for an element that a call puts into a container. `one` if it is what the call was given, and not one of many."""
    at = ev[P][0] if ev[P] else None
    shared = rt.shared_by(at)
    at = at[P][1:] if at is not None and at[K] == "sub" else ()  # in groups[k].append(v), it is k that decided where v went
    if shared is not None:
        at = (*at, shared)
    return [ev[N], "put", (None, e) if one else (e,), e, snap(v), F.ctl, None, tick(), None, at or None]


def grew(s, ev, F, es):
    s.cur = [ev[N], "mut", tuple(es), None, None, F.ctl, None, tick(), None, (s.cur,)]


def l_append(F, ev, o, a, k, aevs, kevs, oe):
    if len(a) != 1:
        return o.append(*a, **k)
    s = lst(o)
    o.append(a[0])
    if len(o) == len(s.vals):  # a deque that was full
        s = rt.shadow_list(o)
        if o:
            s.evs[-1] = put(ev, F, a[0], aevs[0])
        return
    e = put(ev, F, a[0], aevs[0])
    s.vals.append(a[0])
    s.evs.append(e)
    grew(s, ev, F, (e,))


def b_append(F, ev, o, a, k, aevs, kevs, oe):
    if len(a) != 1:
        return o.append(*a, **k)
    s = lst(o)
    o.append(a[0])
    e = put(ev, F, a[0], aevs[0])
    s.vals.append(o[-1])
    s.evs.append(e)
    grew(s, ev, F, (e,))
    s.cur[X] = ("bytes",)


def l_extend(F, ev, o, a, k, aevs, kevs, oe):
    if len(a) != 1:
        return o.extend(*a, **k)
    error = None
    if type(a[0]) is list or type(a[0]) is tuple or a[0] is o:
        vals, es = gather(a[0], aevs[0], F, ev)
        vals = list(vals)
        s = lst(o)
        o.extend(vals)
    else:
        n = len(o)
        vals, es, error = fill(o.append, a[0], aevs[0], F, ev)
        s = lst(o)
        if len(s.vals) != n:  # it was looked at in the meantime, and brought up to date
            del s.vals[n:], s.evs[n:]
    es = [put(ev, F, v, e, False) for v, e in zip(vals, es)]
    s.vals += vals
    s.evs += es
    if len(s.vals) != len(o):
        n = len(s.vals) - len(o)
        s.vals, s.evs = s.vals[n:], s.evs[n:]
    if es:
        grew(s, ev, F, [*es, aevs[0], current(a[0])])
    else:
        rt.idle(s, ev, aevs[0])
    if error is not None:
        raise error


def l_insert(F, ev, o, a, k, aevs, kevs, oe):
    s = lst(o)
    o.insert(*a, **k)
    e = put(ev, F, a[1], aevs[1])
    s.vals.insert(a[0], a[1])
    s.evs.insert(a[0], e)
    grew(s, ev, F, (e, aevs[0]))
    n = len(o) - 1
    s.shift(max(0, a[0] + n) + 1 if a[0] < 0 else a[0] + 1, n)


def l_pop(F, ev, o, a, k, aevs, kevs, oe):
    s = lst(o)
    r = o.pop(*a, **k)
    i = a[0] if a else -1
    x = s.vals.pop(i)
    e = s.evs.pop(i)
    ev[S] = e if x is r else None
    if x is not r:
        s.vals, s.evs = list(o), [None] * len(o)
    at = i + len(o) + 1 if i < 0 else i
    if e is not None and e[K] == "sorted" and (e[X] != at or s.who_moved(at, e) is not None):
        ev[X] = ("elsewhere",)
    ev[W] = (s.cur,)
    grew(s, ev, F, (aevs[0],) if aevs else ())
    s.shift(i, len(o) + 1)
    return r


def l_popleft(F, ev, o, a, k, aevs, kevs, oe):
    s = lst(o)
    r = o.popleft(*a, **k)
    if s.vals and s.vals[0] is r:
        ev[S] = e = s.evs[0]
        if e is not None and e[K] == "sorted" and (e[X] != 0 or s.who_moved(0, e) is not None):
            ev[X] = ("elsewhere",)
    del s.vals[0], s.evs[0]
    ev[W] = (s.cur,)
    grew(s, ev, F, ())
    s.shift(0, len(o) + 1)
    return r


def l_appendleft(F, ev, o, a, k, aevs, kevs, oe):
    s = lst(o)
    o.appendleft(*a)
    e = put(ev, F, a[0], aevs[0])
    s.vals.insert(0, a[0])
    s.evs.insert(0, e)
    if len(s.vals) != len(o):
        s.vals.pop()
        s.evs.pop()
    grew(s, ev, F, (e,))
    s.shift(1, len(o))


def l_change(name):
    """remove, reverse, clear, rotate: does it, then matches the elements up again."""

    def m(F, ev, o, a, k, aevs, kevs, oe):
        s = lst(o)
        n = len(o)
        w = whole(o, oe, ev[N], F.ctl, 1) if name == "remove" else None
        if name == "reverse":
            o.reverse(*a, **k)
            s.vals.reverse()
            s.evs.reverse()
            rt.reordered(s, ev, F)
            return
        if name == "rotate":
            by = a[0] if a else 1
            o.rotate(*a, **k)
            if n:
                by %= n
                s.vals = s.vals[n - by :] + s.vals[: n - by]
                s.evs = s.evs[n - by :] + s.evs[: n - by]
            rt.reordered(s, ev, F, aevs)
            return
        if name == "remove":
            old = list(o)
            o.remove(*a, **k)
            i = next((i for i, x in enumerate(o) if x is not old[i]), len(o))
            if len(o) != n - 1:
                return
            del s.vals[i], s.evs[i]
        else:
            o.clear(*a, **k)
            s.vals, s.evs = [], []
            if not n:
                return
        ST.lr = None
        s.cur = [ev[N], "mut", aevs, None, None, F.ctl, None, tick(), None, (s.cur, w)]
        if name == "remove":
            s.shift(i, n)
            if type(old[i]) in ATOM:
                s.took(old[i])

    return m


def l_sort(F, ev, o, a, k, aevs, kevs, oe):
    if a or not set(k) <= {"key", "reverse"}:
        return o.sort(*a, **k)
    s = lst(o)
    sync(s, o)
    es = [
        e if e is not None else [ev[N], "item", (oe,), None, snap(v), F.ctl, i, tick(), None, None]
        for i, (v, e) in enumerate(zip(o, s.evs))
    ]
    vals, es = sort(F, ev, list(o), es, k)
    o[:] = vals
    s.vals, s.evs = list(vals), es


def l_copy(F, ev, o, a, k, aevs, kevs, oe):
    r = o.copy()
    new_list(r, all_elems(o, oe), ev)
    ev[W] = (current(o),)
    rt.twins(o, r, ev)
    return r


def l_ask(name):
    def m(F, ev, o, a, k, aevs, kevs, oe):
        w = whole(o, oe, ev[N], F.ctl)
        r = invoke(ev, getattr(o, name), a, k, aevs, kevs)
        ev[S] = None
        ev[W] = (w,)
        if r and name == "count" and type(a[0]) in ATOM and len(o) <= 2000:
            same = [e for v, e in zip(o, all_elems(o, oe)) if type(v) in ATOM and v == a[0]]
            if len(same) == r:
                ev[X] = ("el", same)
        elif name == "index":
            e = rt.found(a[0], o, oe)
            if e is not None:
                ev[X] = ("el", [e])
        return r

    return m


TM[list] = {
    "append": l_append,
    "extend": l_extend,
    "insert": l_insert,
    "pop": l_pop,
    "sort": l_sort,
    "copy": l_copy,
    "remove": l_change("remove"),
    "reverse": l_change("reverse"),
    "clear": l_change("clear"),
    "index": l_ask("index"),
    "count": l_ask("count"),
}
TM[bytearray] = {"append": b_append}
TM[deque] = {
    "append": l_append,
    "extend": l_extend,
    "pop": l_pop,
    "popleft": l_popleft,
    "appendleft": l_appendleft,
    "remove": l_change("remove"),
    "reverse": l_change("reverse"),
    "clear": l_change("clear"),
    "rotate": l_change("rotate"),
    "index": l_ask("index"),
    "count": l_ask("count"),
}
TM[tuple] = {"index": l_ask("index"), "count": l_ask("count")}


@model(dict.fromkeys)
def m_fromkeys(F, ev, func, a, k, aevs, kevs):
    if not a or k:
        return func(*a, **k)
    keys, es = gather(a[0], aevs[0], F, ev)
    r = func(keys, *a[1:])
    ST.lr = None
    v, e = (a[1], aevs[1]) if len(a) > 1 else (None, None)
    if len(r) > 1:
        e = rt.aliased(ev, v, e)
    rt.new_dict(r, {hk(x): (v, e, xe) for x, xe in zip(keys, es)}, ev)
    return r


def like(o, k):
    """A key that o does have, and that somebody looking for k may have meant."""
    t = type(k)
    if t is str:
        s = k.strip()
        others = [s, s.lower(), s.upper(), s.capitalize(), s.title(), s.casefold()]
        if s.removeprefix("-").isdecimal() and len(s) < 1000:
            others.append(int(s))
    elif t is int or t is float:
        others = [rt.digits(k)]
    else:
        return None
    return next((repr(x) for x in others if x != k and x in o), None)


rt.like = like


def d_get(F, ev, o, a, k, aevs, kevs, oe):
    r = o.get(*a, **k)
    if a and a[0] in o:
        ev[S] = dict_get(o, a[0], r)
        ev[W] = (key_event(o, a[0]),)
    else:
        if len(a) > 1:
            ev[S] = aevs[1]
        if a:
            rt.absent(ev, o, a[0])
    ST.lr = None
    return r


def d_pop(F, ev, o, a, k, aevs, kevs, oe):
    n = len(o)
    r = o.pop(*a, **k)
    here = len(o) != n
    ev[S] = dict_get(o, a[0], r) if here else aevs[1] if len(a) > 1 else None
    ev[W] = (current(o),)
    if here:
        s = rt.shadow_dict(o)
        s.evs.pop(hk(a[0]), None)
        grew(s, ev, F, aevs[:1])
        s.took(hk(a[0]))
    else:
        rt.absent(ev, o, a[0])
    return r


def d_popitem(F, ev, o, a, k, aevs, kevs, oe):
    r = o.popitem(*a, **k)
    s = rt.shadow_dict(o)
    x = s.evs.pop(hk(r[0]), None)
    if x is not None:
        ev[E] = (x[2], x[1])
    grew(s, ev, F, ())
    s.took(hk(r[0]))
    return r


def d_setdefault(F, ev, o, a, k, aevs, kevs, oe):
    n = len(o)
    r = o.setdefault(*a, **k)
    if len(o) != n:
        e = put(ev, F, r, aevs[1] if len(a) > 1 else None)
        rt.put_dict(o, a[0], r, e, aevs[0], True, ev[N], F.ctl)
        ev[S] = e
    else:
        ev[S] = dict_get(o, a[0], r)
        ev[W] = (key_event(o, a[0]),)
    return r


def d_update(F, ev, o, a, k, aevs, kevs, oe):
    if len(a) > 1:
        return o.update(*a, **k)
    if a and type(a[0]) not in PLAIN and not is_a(a[0], It) and type(a[0]) is not It:
        return rt.opaque(F, ev, o.update, a, k, aevs, kevs)
    some = False
    for x, v, e, ke in dict_items(F, ev, a, k, aevs, kevs):
        some = True
        n = len(o)
        o[x] = v
        rt.put_dict(o, x, v, put(ev, F, v, e, False), ke, len(o) != n, ev[N], F.ctl)
    if a and not some:
        rt.idle(rt.shadow_dict(o), ev, aevs[0])


def d_view(name):
    def m(F, ev, o, a, k, aevs, kevs, oe):
        r = getattr(o, name)(*a, **k)
        SH[id(r)] = Shadow(r, o, None, current(o))
        ev[W] = (current(o),)
        return r

    return m


def d_copy(F, ev, o, a, k, aevs, kevs, oe):
    r = o.copy()
    new_dict(r, dict(rt.known(o)), ev)
    ev[W] = (current(o),)
    rt.twins(o, r, ev)
    return r


def d_clear(F, ev, o, a, k, aevs, kevs, oe):
    s = rt.shadow_dict(o)
    old = [hk(x) for x in itertools.islice(o, 1000)]
    o.clear()
    s.evs = {}
    if old:
        grew(s, ev, F, ())
        s.took(*old)


TM[dict] = {
    "get": d_get,
    "pop": d_pop,
    "popitem": d_popitem,
    "setdefault": d_setdefault,
    "update": d_update,
    "items": d_view("items"),
    "keys": d_view("keys"),
    "values": d_view("values"),
    "copy": d_copy,
    "clear": d_clear,
}


def merge(F, ev, o, name, a, k, aevs, kevs):
    """Adds the counts of another mapping to those of a Counter, or takes them away."""
    more = a[0] if a else {}
    parts = [(x, dict_get(more, x, n) or aevs[0], key_event(more, x)) for x, n in more.items()]
    parts += [(x, kevs.get(x), None) for x in k]
    getattr(o, name)(*a, **k)
    s = rt.shadow_dict(o)
    for x, e, ke in parts:
        was = s.evs.get(hk(x))
        c = [ev[N], "counted", (e,), None, o[x], F.ctl, None, tick(), None, (was[1], ke) if was else (ke,)]
        s.evs[hk(x)] = (o[x], c, was[2] if was else ke)
    grew(s, ev, F, ())


def c_subtract(F, ev, o, a, k, aevs, kevs, oe):
    if len(a) > 1:
        return o.subtract(*a, **k)
    if a and not is_a(a[0], dict):
        vals, es = gather(a[0], aevs[0], F, ev)
        a = (vals := list(vals),)
        o.subtract(vals, **k)
        s = rt.shadow_dict(o)
        s.evs = counts(F, ev, o, vals, es, s.evs)
        return grew(s, ev, F, ())
    merge(F, ev, o, "subtract", a, k, aevs, kevs)


def c_update(F, ev, o, a, k, aevs, kevs, oe):
    if len(a) > 1:
        return o.update(*a, **k)
    if not a or k or is_a(a[0], dict):
        if a and not is_a(a[0], dict):
            return rt.opaque(F, ev, o.update, a, k, aevs, kevs)
        return merge(F, ev, o, "update", a, k, aevs, kevs)
    vals, es, error = fill(lambda v: o.update((v,)), a[0], aevs[0], F, ev)
    s = rt.shadow_dict(o)
    s.evs = counts(F, ev, o, vals, es, s.evs)
    grew(s, ev, F, ())
    if error is not None:
        raise error


def c_most_common(F, ev, o, a, k, aevs, kevs, oe):
    r = o.most_common(*a, **k)
    s = rt.known(o)
    order = [ev[N], "order", (), None, None, F.ctl, None, tick(), None, tuple([x[1] for x in s.values()])]
    es = []
    for x in r:
        d = s.get(hk(x[0]))
        t = (d[2], d[1]) if d is not None and d[0] == x[1] else (None, None)
        es.append([ev[N], "tuple", t, None, snap(x), F.ctl, None, tick(), t, (order,)])
    new_list(r, es, ev)
    ev[W] = (order,)
    return r


TM[Counter] = {n: m for n, m in TM[dict].items() if n not in ("update", "copy")}
TM[Counter].update(update=c_update, subtract=c_subtract, most_common=c_most_common, copy=d_copy)
TM[OrderedDict] = dict(TM[dict])
TM[defaultdict] = dict(TM[dict])


def s_add(F, ev, o, a, k, aevs, kevs, oe):
    n = len(o)
    o.add(*a)
    if len(o) != n:
        s = rt.shadow_dict(o)
        e = put(ev, F, a[0], aevs[0])
        s.evs[hk(a[0])] = e
        grew(s, ev, F, (e,))


def s_update(F, ev, o, a, k, aevs, kevs, oe):
    s = rt.shadow_dict(o)
    new = []
    for x, xe in zip(a, aevs):
        vals, es, error = fill(o.add, x, xe, F, ev)
        for v, e in zip(vals, es):
            if hk(v) not in s.evs:
                s.evs[hk(v)] = p = put(ev, F, v, e, False)
                new.append(p)
        if error is not None:
            raise error
    if new:
        grew(s, ev, F, [*new, *aevs, *map(current, a)])
    elif a:
        rt.idle(s, ev, aevs[0])


def s_drop(name):
    def m(F, ev, o, a, k, aevs, kevs, oe):
        old = [hk(x) for x in itertools.islice(o, 1000)] if name == "clear" else ()
        n = len(o)
        r = getattr(o, name)(*a, **k)
        s = rt.shadow_dict(o)
        if name == "pop":
            old = (hk(r),)
            ev[S] = s.evs.pop(old[0], None)
        elif name == "clear":
            s.evs = {}
        elif name in ("remove", "discard"):
            if len(o) == n:  # it was not there
                return r
            old = (hk(a[0]),)
            s.evs.pop(old[0], None)
        if old:
            grew(s, ev, F, aevs)
            s.took(*old)
        return r

    return m


def s_combine(name):
    def m(F, ev, o, a, k, aevs, kevs, oe):
        merged = dict(rt.known(o))
        args = []
        for x, xe in zip(a, aevs):
            vals, es = gather(x, xe, F, ev)
            args.append(vals)
            for v, e in zip(vals, es):
                merged.setdefault(hk(v), e)
        r = getattr(o, name)(*args)
        if type(r) in (set, frozenset):
            keep = {hk(x) for x in r}
            new_dict(r, {h: e for h, e in merged.items() if h in keep}, ev)
        ev[W] = tuple([whole(x, xe, ev[N], F.ctl, 1) for x, xe in zip((o,) + a, (oe,) + tuple(aevs))])
        return r

    return m


TM[set] = {
    "add": s_add,
    "update": s_update,
    "remove": s_drop("remove"),
    "discard": s_drop("discard"),
    "pop": s_drop("pop"),
    "clear": s_drop("clear"),
}
TM[frozenset] = {}
for _n in ("union", "intersection", "difference", "symmetric_difference", "issubset", "issuperset", "isdisjoint"):
    TM[set][_n] = TM[frozenset][_n] = s_combine(_n)


# -- copying -----------------------------------------------------------------


def copy_shadow(o, r, ev, deep, seen=None):
    seen = {} if seen is None else seen
    if id(o) in seen or type(o) in ATOM or o is r:
        return
    seen[id(o)] = o
    s = SH.get(id(o))
    own = lambda e: e[S] if deep and e is not None and e[K] == "twin" else e  # that there is a shallow copy is not about this one
    if s is not None and s.obj is o and s.obj.__class__ is type(r):
        if s.evs.__class__ is list and len(o) == len(r):
            sync(s, o)
            new_list(r, [own(e) for e in s.evs], ev)
            if deep:
                for x, y in zip(o, r):
                    copy_shadow(x, y, ev, True, seen)
        elif is_a(o, dict) and len(o) == len(r):
            d = {}
            for (kx, x), (ky, y) in zip(o.items(), r.items()):
                t = s.evs.get(hk(kx))
                if t is not None:
                    d[hk(ky)] = (y, own(t[1]), t[2])
                if deep:
                    copy_shadow(x, y, ev, True, seen)
            new_dict(r, d, ev)
        elif is_a(o, (set, frozenset)):
            new_dict(r, dict(s.evs), ev)
    elif type(o) is tuple and deep:
        for x, y in zip(o, r):
            copy_shadow(x, y, ev, True, seen)
    a = rt.attrs_of(o)
    if a:
        d = rt.attrs_of(r, True)
        for n, (v, e) in a.items():
            try:
                y = object.__getattribute__(r, n)
            except AttributeError:
                continue
            d[n] = (y, own(e))
            if deep:
                copy_shadow(v, y, ev, True, seen)


@model(copy.copy, copy.deepcopy)
def m_copy(F, ev, func, a, k, aevs, kevs):
    r = func(*a, **k)
    ST.lr = None
    if type(r) in ATOM or r is a[0]:
        ev[S] = aevs[0]
    else:
        copy_shadow(a[0], r, ev, func is copy.deepcopy)
        if func is copy.copy:
            rt.twins(a[0], r, ev)
        if type(r) is tuple:
            ev[S] = aevs[0]
    ev[W] = (current(a[0]),)
    return r


# -- dataclasses -------------------------------------------------------------


@model(dataclasses.replace)
def m_replace(F, ev, func, a, k, aevs, kevs):
    r = invoke(ev, func, a, k, aevs, kevs)
    if a and not ev[S]:
        d = rt.attrs_of(r, True)
        for f in dataclasses.fields(r):
            n = f.name
            v = getattr(r, n, None)
            e = kevs.get(n) if n in k else rt.attr_event(a[0], n, v)
            if n not in d and e is not None:
                d[n] = (v, [ev[N], "field", (e,), e, snap(v), ev[C], None, tick(), None, None])
    return r


def plain_of(o, r, ev):
    """Links what asdict() or astuple() made of o: r is a dictionary or a tuple with the same values."""
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        names = [f.name for f in dataclasses.fields(o)]
        items = list(zip(names, r.values())) if type(r) is dict else list(zip(names, r))
        evs = []
        for n, y in items:
            v = getattr(o, n, None)
            e = rt.attr_event(o, n, v)
            sub = plain_of(v, y, ev) if type(y) not in ATOM else None
            evs.append(sub or e)
        if type(r) is dict:
            rt.new_dict(r, {n: (y, e, None) for (n, y), e in zip(items, evs)}, ev)
            return None
        return [ev[N], "tuple", tuple(e for e in evs if e is not None), None, snap(r), ev[C], None, tick(), tuple(evs), None]
    if type(o) is type(r) and type(o) in (list, dict) and len(o) == len(r):
        copy_shadow(o, r, ev, False)
        for x, y in zip(o.values(), r.values()) if type(o) is dict else zip(o, r):
            if type(y) not in ATOM:
                plain_of(x, y, ev)
    return None


@model(dataclasses.asdict, dataclasses.astuple)
def m_asdict(F, ev, func, a, k, aevs, kevs):
    r = func(*a, **k)
    ST.lr = None
    if a and not k:
        e = plain_of(a[0], r, ev)
        if e is not None:
            ev[E] = e[E]
        ev[W] = (whole(a[0], aevs[0], ev[N], ev[C]),)
    return r


# -- heaps -------------------------------------------------------------------


@model(heapq.heapify)
def m_heapify(F, ev, func, a, k, aevs, kevs):
    s = lst(a[0]) if len(a) == 1 and type(a[0]) is list else None
    r = invoke(ev, func, a, k, aevs, kevs)
    if s is not None:
        sync(s, a[0])
    return r


@model(heapq.heappush)
def m_heappush(F, ev, func, a, k, aevs, kevs):
    h, x = a
    s = lst(h)
    e = put(ev, F, x, aevs[1])
    outer = ST.opq
    ST.opq = Call(ev, a, k, aevs, kevs)
    try:
        heapq.heappush(h, x)
    finally:
        ST.opq = outer
    ST.lr = None
    # Only the places on the way from the end to the root can have changed.
    vals, evs = s.vals, s.evs
    vals.append(x)
    evs.append(e)
    path = []
    i = len(h) - 1
    while True:
        path.append(i)
        if i == 0:
            break
        i = (i - 1) >> 1
    old = [(vals[i], evs[i]) for i in path]
    settle_path(s, h, path, old)
    grew(s, ev, F, (e,))


def settle_path(s, h, path, old):
    for i in path:
        for j, (v, e) in enumerate(old):
            if v is h[i]:
                s.vals[i], s.evs[i] = v, e
                del old[j]
                break
        else:
            sync(s, h)
            return


@model(heapq.heappop)
def m_heappop(F, ev, func, a, k, aevs, kevs):
    h = a[0]
    s = lst(h)
    if h and s.vals[0] is not h[0]:
        sync(s, h)
    outer = ST.opq
    ST.opq = Call(ev, a, k, aevs, kevs)
    try:
        r = heapq.heappop(h)
    finally:
        ST.opq = outer
    ST.lr = None
    if s.vals and s.vals[0] is r:
        ev[S] = s.evs[0]
        last = (s.vals.pop(), s.evs.pop())
        if s.vals:
            # The last element went to the root and sank: follow the places that differ.
            i, n = 0, len(h)
            old = [last]
            path = []
            while i < n:
                path.append(i)
                old.append((s.vals[i], s.evs[i]))
                nxt = n
                for c in (2 * i + 1, 2 * i + 2):
                    if c < n and h[c] is not s.vals[c]:
                        nxt = c
                i = nxt
            del old[1]
            settle_path(s, h, path, old)
    else:
        sync(s, h)
    # Which item is smallest was decided by comparing: the others matter too, through the last change.
    ev[W] = (s.cur,)
    grew(s, ev, F, ())
    return r


# -- files and output --------------------------------------------------------

OUTF = {}  # id of a file open for writing -> (weak reference, name)


def out_name(f):
    """What to file output under; None for a file object we know nothing about."""
    if type(f) is Tee:
        return f._name
    r = OUTF.get(id(f))
    return r[1] if r is not None and r[0]() is f else None


def emit(name, t, e):
    ST.outs.setdefault(name, []).append((t, e))


LOGGERS = frozenset("debug info warning warn error critical exception log".split())


def logged(args, aevs, c):
    """logging.info("%s of %d", a, b): works out the message, so that its parts can be found in the output."""
    i = 1 if type(args[0]) is int else 0
    if type(args[i]) is not str:
        return
    rest = tuple(args[i + 1 :])
    vals = rest[0] if len(rest) == 1 and is_a(rest[0], dict) and rest[0] else rest
    try:
        r = args[i] % vals
    except (TypeError, ValueError, KeyError):
        return
    es = tuple(aevs[i + 1 :])
    t = [c.ev[N], "tuple", es, None, None, None, None, tick(), es, None] if vals is rest else es[0]
    e = [c.ev[N], "str", (aevs[i], *es), None, r, c.ev[C], None, tick(), None, None]
    text.percent(e, args[i], vals, (aevs[i], t), r, rt.MAIN)
    args.append(r)
    aevs.append(e)


class Tee(io.TextIOBase):
    """Stands in for sys.stdout and sys.stderr, for writes the recorder does not see coming."""

    def __init__(self, real, name):
        self._real = real
        self._name = name

    def write(self, s):
        if type(s) is str and not ST_MUTE:
            c = ST.opq
            e = None
            if c is not None:
                w = tuple([x for x in c.aevs if x is not None])
                e = [c.ev[N], "written", w, None, s, c.ev[C], None, tick(), None, None]
                args, aevs = list(c.args), list(c.aevs)
                if len(args) > 1 and rt.NODES[c.ev[N]].label in LOGGERS:
                    logged(args, aevs, c)
                parts = rt.text_parts(s.strip("\n"), args, aevs) or rt.text_made_of(s, args, aevs)
                if parts:
                    e[X] = parts
            if testing.SAID and (e is None or not e[X]):
                parts = testing.said(s)
                if parts:
                    e = [0, "written", (), None, s, None, parts, tick(), None, None]
            emit(self._name, s, e)
        return self._real.write(s)

    def writelines(self, lines):
        for x in lines:
            self.write(x)

    def __del__(self):
        pass  # the real one closes itself

    def flush(self):
        self._real.flush()

    def __getattr__(self, n):
        return getattr(self._real, n)

    @property
    def encoding(self):
        return self._real.encoding

    @property
    def errors(self):
        return self._real.errors

    @property
    def buffer(self):
        return self._real.buffer

    def fileno(self):
        return self._real.fileno()

    def isatty(self):
        return self._real.isatty()

    def writable(self):
        return True

    def reconfigure(self, **k):
        return self._real.reconfigure(**k)


rt.SNAPS[Tee] = lambda v, depth: rt.Snap(("=", 0, "sys." + v._name))
ST_MUTE = []


def real_write(f, t):
    """Writes without noting it a second time."""
    ST_MUTE.append(1)
    try:
        return f.write(t)
    finally:
        ST_MUTE.pop()


@model(print)
def m_print(F, ev, func, a, k, aevs, kevs):
    if ST.finals:
        rt.tidy()
    f = k.get("file")
    if f is None:
        f = sys.stdout
        if f is None:
            return
    name = out_name(f)
    buf = BUFS.get(id(f))
    captured = type(f).__module__ == "_pytest.capture"  # pytest shows it later, if the test fails, or capsys has it
    if (name is None and buf is None and not captured) or not set(k) <= {"sep", "end", "file", "flush"}:
        return rt.opaque(F, ev, func, a, k, aevs, kevs)
    sep, end = k.get("sep"), k.get("end")
    if (sep is not None and type(sep) is not str) or (end is not None and type(end) is not str):
        return print(*a, **k)
    sep = " " if sep is None else sep
    end = "\n" if end is None else end
    out, parts, n = [], [], 0
    given = (None, *aevs, *kevs.values())
    if any([rt.NODES[c].kind == "star" for c in rt.NODES[ev[N]].ch]) and len(ev[P]) == len(rt.NODES[ev[N]].ch):
        given = (None, *ev[P][1:])  # print(*xs) is about xs as a whole

    def write():
        t = "".join(out)
        p = [ev[N], "print", given, None, t, F.ctl, parts, tick(), None, None]
        if name is not None:
            emit(name, t, p)
        elif buf is not None:
            buf[1].append((t, p))
        else:
            testing.printed(f, t, p)
        real_write(f, t)

    for i, (v, e) in enumerate(zip(a, aevs)):
        if i and sep:
            out.append(sep)
            parts.append((n, n + len(sep), kevs.get("sep"), 0 if "sep" in kevs else -1))
            n += len(sep)
        if out and type(v) not in ATOM and not text.plain(v):
            write()  # a __str__ of the program's own may print, or fail, and Python has written this much by then
            out, parts, n = [], [], 0
        t, e = text.text_of(v, e, F, ev[N])
        out.append(t)
        if t:
            parts.append((n, n + len(t), e, 0))
            n += len(t)
    if end:
        out.append(end)
        parts.append((n, n + len(end), kevs.get("end"), 0 if "end" in kevs else -1))
    write()
    if k.get("flush"):
        f.flush()


def f_write(F, ev, o, a, k, aevs, kevs, oe):
    name = out_name(o)
    captured = type(o).__module__ == "_pytest.capture"
    if name is None and not captured or len(a) != 1 or type(a[0]) is not str:
        return o.write(*a, **k)
    r = real_write(o, a[0])
    p = [ev[N], "print", (None,) + tuple(aevs), None, a[0], F.ctl, [(0, len(a[0]), aevs[0], 0)], tick(), None, None]
    if captured:
        testing.printed(o, a[0], p)
    else:
        emit(name, a[0], p)
    return r


def f_writelines(F, ev, o, a, k, aevs, kevs, oe):
    name = out_name(o)
    vals, es = gather(a[0], aevs[0], F, ev)
    for v, e in zip(vals, es):
        if name is not None and type(v) is str:
            emit(name, v, [ev[N], "print", (e,), None, v, F.ctl, [(0, len(v), e, 0)], tick(), None, None])
        real_write(o, v)


def f_read(name):
    def m(F, ev, o, a, k, aevs, kevs, oe):
        r = getattr(o, name)(*a, **k)
        f = file_in(o)
        if f is not None and type(r) is str:
            ev[S] = f.take(r, ev[N], oe, F.ctl)
        return r

    return m


def f_readlines(F, ev, o, a, k, aevs, kevs, oe):
    r = o.readlines(*a, **k)
    f = file_in(o)
    if f is not None:
        new_list(r, [f.take(x, ev[N], oe, F.ctl) for x in r], ev)
    return r


def f_seek(F, ev, o, a, k, aevs, kevs, oe):
    r = o.seek(*a, **k)
    f = file_in(o)
    if f is not None:
        f.pos = 0 if r == 0 else -1
    return r


FILE = {
    "write": f_write,
    "writelines": f_writelines,
    "read": f_read("read"),
    "readline": f_read("readline"),
    "readlines": f_readlines,
    "seek": f_seek,
}
TM[io.TextIOWrapper] = FILE
TM[Tee] = FILE

SOURCES = {}  # path -> Source, so that a file read twice is shown once


def opened(f, path, F, ev, newline=None):
    """Notes a file that was just opened: its text if it is read, its name if it is written."""
    try:
        name = os.fspath(path) if not isinstance(path, int) else None
    except TypeError:
        return
    if name is None or type(f) is not io.TextIOWrapper:
        return
    if isinstance(name, bytes):
        name = os.fsdecode(name)
    if f.readable() and os.path.isfile(name) and os.path.getsize(name) < 8_000_000 and f.mode[:1] == "r":
        try:
            with io.open(name, encoding=f.encoding, errors=f.errors, newline=newline) as g:
                t = g.read()
        except (OSError, UnicodeError):
            return
        key = os.path.abspath(name)
        parts = wrote(key, t)
        if parts:
            FILES_IN[id(f)] = TextIn(f, t, [ev[N], "str", (ev,), None, t, F.ctl, parts, tick(), None, None])
            return
        src = SOURCES.get(key)
        if src is None or src.text != t:
            src = SOURCES[key] = Source(name, t)
        FILES_IN[id(f)] = FileIn(f, src)
        ev[X] = ("file", src.id)
    elif f.writable():
        OUTF[id(f)] = (weakref.ref(f, lambda _, i=id(f), pop=OUTF.pop: pop(i, None)), name)
        if f.mode[:1] in "wx":
            ST.outs[name] = []


def wrote(path, t):
    """The parts of a file that this program wrote itself, if that is all there is in it."""
    if not t:
        return None
    for name, chunks in list(ST.outs.items()):
        if os.path.abspath(name) == path:
            whole_ = "".join([c for c, _ in chunks])
            if whole_ == t:
                return joined(chunks)
            if whole_.replace("\r\n", "\n") == t:
                return joined(chunks, "\r\n")
    return None


def joined(chunks, ending=None):
    """The parts of a text put together from others. The first character of each `ending` was dropped."""
    parts, n = [], 0
    for t, e in chunks:
        at = 0
        while at < len(t):
            end = t.find(ending, at) if ending else -1
            end = len(t) if end < 0 else end
            if end > at:
                parts.append((n, n + end - at, e, at))
                n += end - at
            at = end + 1
    return parts


@model(open)
def m_open(F, ev, func, a, k, aevs, kevs):
    r = invoke(ev, func, a, k, aevs, kevs)
    path = a[0] if a else k.get("file")
    opened(r, path, F, ev, a[5] if len(a) > 5 else k.get("newline"))
    return r


def p_open(F, ev, o, a, k, aevs, kevs, oe):
    r = o.open(*a, **k)
    opened(r, o, F, ev, k.get("newline"))
    return r


def p_read_text(F, ev, o, a, k, aevs, kevs, oe):
    r = o.read_text(*a, **k)
    key = os.path.abspath(o)
    parts = wrote(key, r)
    if parts:
        ev[X] = parts
        return r
    src = SOURCES.get(key)
    if src is None or src.text != r:
        src = SOURCES[key] = Source(os.fspath(o), r)
    ev[S] = [ev[N], "input", (oe,), None, r, F.ctl, ("in", src.id, 0, len(r)), tick(), None, None]
    return r


def p_write_text(F, ev, o, a, k, aevs, kevs, oe):
    r = o.write_text(*a, **k)
    if a and type(a[0]) is str:
        name = os.fspath(o)
        ST.outs[name] = []
        emit(name, a[0], [ev[N], "print", (None,) + tuple(aevs), None, a[0], F.ctl, [(0, len(a[0]), aevs[0], 0)], tick(), None, None])
    return r


TM[pathlib.PosixPath] = TM[pathlib.WindowsPath] = {
    "open": p_open,
    "read_text": p_read_text,
    "write_text": p_write_text,
}


class Stdin:
    """What was read from standard input so far; the text grows as the program reads."""

    src = None


def stdin_source():
    if Stdin.src is None:
        Stdin.src = Source("standard input")
    return Stdin.src


class StdinFile(FileIn):
    __slots__ = ()

    def take(self, t, nid, ev, ctl):
        self.src.text += t
        return super().take(t, nid, ev, ctl)


@model(input)
def m_input(F, ev, func, a, k, aevs, kevs):
    if a:
        t, e = text.text_of(a[0], aevs[0], F, ev[N])
        emit("stdout", t, [ev[N], "print", (e,), None, t, F.ctl, [(0, len(t), e, 0)] if t else [], tick(), None, None])
    f = sys.stdin
    ST_MUTE.append(1)
    try:
        r = input(*a)
    finally:
        ST_MUTE.pop()
    s = stdin_source()
    i = len(s.text)
    s.text += r + "\n"
    ev[S] = [ev[N], "input", (), None, r, F.ctl, ("in", s.id, i, i + len(r)), tick(), None, None]
    if not f.isatty():
        emit("stdout", "", None)
    g = file_in(f)
    if g is not None:
        g.pos = len(s.text)
    return r


# io.StringIO: what is written to it can be read back with its origins.

BUFS = {}  # id -> (weak reference, [(text, event)])


@model(io.StringIO)
def m_stringio(F, ev, func, a, k, aevs, kevs):
    r = func(*a, **k)
    if a and type(a[0]) is str and a[0]:
        FILES_IN[id(r)] = TextIn(r, a[0], aevs[0])
    else:
        BUFS[id(r)] = (weakref.ref(r, lambda _, i=id(r): BUFS.pop(i, None)), [])
    return r


class TextIn(FileIn):
    """A StringIO made from a text that already has origins."""

    __slots__ = ("text", "ev")

    def __init__(self, f, t, ev):
        super().__init__(f, None)
        self.text = t
        self.ev = ev

    def take(self, t, nid, ev, ctl):
        a, n = self.pos, len(t)
        if a >= 0 and self.text[a : a + n] != t:
            a = self.text.find(t, a) if n > 1 else -1
        if a >= 0:
            self.pos = a + n
        return [nid, "str", (self.ev,), None, t, ctl, [(0, n, self.ev, a)] if n else [], tick(), None, None]


def b_write(F, ev, o, a, k, aevs, kevs, oe):
    b = BUFS.get(id(o))
    if b is not None and a and type(a[0]) is str:
        b[1].append((a[0], aevs[0]))
    return o.write(*a, **k)


def b_getvalue(F, ev, o, a, k, aevs, kevs, oe):
    r = o.getvalue()
    b = BUFS.get(id(o))
    if b is not None and "".join([t for t, _ in b[1]]) == r:
        ev[X] = joined(b[1])
    return r


TM[io.StringIO] = {
    "write": b_write,
    "getvalue": b_getvalue,
    "read": f_read("read"),
    "readline": f_read("readline"),
    "readlines": f_readlines,
    "seek": f_seek,
}


# -- csv ---------------------------------------------------------------------

READER = type(csv.reader([]))
WRITER = type(csv.writer(io.StringIO()))


def fields(row, line, le, d, ev, F):
    """Finds each field of a row in the line it was read from."""
    nid, ctl = ev[N], F.ctl
    q, sep = d.quotechar or "", d.delimiter
    out, p = [], 0
    for x in row:
        e = None
        if type(x) is str:
            if d.skipinitialspace:
                while line[p : p + 1] == " ":
                    p += 1
            if q and line[p : p + 1] == q:
                i = p + 1
                while True:
                    i = line.find(q, i)
                    if i < 0:
                        break
                    if line[i + 1 : i + 2] == q:
                        i += 2
                        continue
                    break
                if i >= 0:
                    if line[p + 1 : i] == x:
                        e = [(0, len(x), le, p + 1)] if x else []
                    else:
                        raw = [nid, "str", (le,), None, line[p:i + 1], ctl, [(0, i + 1 - p, le, p)], tick(), None, None]
                        e = [(0, len(x), raw, -1)]
                    j = line.find(sep, i)
                    p = j + 1 if j >= 0 else len(line)
            elif line.startswith(x, p):
                e = [(0, len(x), le, p)] if x else []
                p += len(x) + 1
        if e is None:
            out.append([nid, "item", (le,), None, snap(x), ctl, None, tick(), None, None])
        else:
            out.append([nid, "str", (le,), None, x, ctl, e, tick(), None, None])
    return out


def csv_rows(F, ev, f, fe, a, k):
    """(native reader, generator of (row, event))."""
    lines = []

    def feed():
        for t, e in inner:
            lines.append((t, e))
            yield t

    inner = pairs(f, fe, F, ev[N])
    native = csv.reader(feed(), *a, **k)

    def gen():
        nid = ev[N]
        for row in native:
            if len(lines) == 1:
                line, le = lines[0]
            else:
                line = "".join([t for t, _ in lines])
                parts, n = [], 0
                for t, e in lines:
                    parts.append((n, n + len(t), e, 0))
                    n += len(t)
                le = [nid, "str", tuple([e for _, e in lines]), None, line, F.ctl, parts, tick(), None, None]
            lines.clear()
            es = fields(row, line, le, native.dialect, ev, F)
            r = [nid, "row", (le,), None, snap(row), F.ctl, None, tick(), None, None]
            new_list(row, es, r)
            yield row, r

    return native, gen()


@model(csv.reader)
def m_csv_reader(F, ev, func, a, k, aevs, kevs):
    native, gen = csv_rows(F, ev, a[0], aevs[0], a[1:], k)
    return ours(F, ev, READER, gen, native)


@model(csv.DictReader)
def m_dict_reader(F, ev, func, a, k, aevs, kevs):
    k = dict(k)
    f = a[0] if a else k.pop("f")
    fe = aevs[0] if a else kevs.get("f")
    r = csv.DictReader([], *a[1:], **k)
    k = {n: v for n, v in k.items() if n not in ("fieldnames", "restkey", "restval")}
    rest = a[4:]
    if len(a) > 4:
        native, gen = csv_rows(F, ev, f, fe, rest, k)
    else:
        native, gen = csv_rows(F, ev, f, fe, (), k)
    it = It(gen, READER, ev)
    it._native = native
    r.reader = it
    return r


def dict_row(o, r, ly, ev, F):
    """The event of a row of a DictReader, which has just been made from the list in ly."""
    row, re_, _ = ly
    if type(row) is not list:
        return None
    names = o.fieldnames or []
    es = all_elems(row, re_)
    ks = all_elems(names, None) if type(names) is list else [None] * len(names)
    d = {}
    for i, n in enumerate(names):
        if i < len(row) and n in r and r[n] is row[i]:
            d[hk(n)] = (r[n], es[i], ks[i])
    e = [ev[N] if ev else 0, "row", (re_,), None, snap(r), F.ctl, None, tick(), None, None]
    new_dict(r, d, e)
    return e


def it_dictreader(o, ev, F, nid, it):
    x = [nid, "", (), None, None, F.ctl, None, 0, None, None]
    while True:
        if ST.ly is not None:
            rt.fed()
        try:
            r = next(o)
        except StopIteration:
            return
        ly, ST.ly = ST.ly, None
        e = dict_row(o, r, ly, x, F) if ly is not None else None
        yield r, e if e is not None else [nid, "item", (ev,), None, snap(r), F.ctl, None, tick(), None, None]


rt.PAIRS[csv.DictReader] = it_dictreader

WR = {}  # id of a csv writer -> (writer, file)


@model(csv.writer)
def m_csv_writer(F, ev, func, a, k, aevs, kevs):
    r = func(*a, **k)
    WR[id(r)] = (r, a[0], ev)
    return r


def write_row(F, ev, w, f, row, e, made):
    """made is the event of the writer: what stands between the fields was decided when it was made."""
    b = io.StringIO()
    csv.writer(b, w.dialect).writerow(row)
    t = b.getvalue()
    vals, es = gather(row, e, F, ev)
    parts, p = [], 0
    for v, x in zip(vals, es):
        s = v if type(v) is str else "" if v is None else str(v)
        i = t.find(s, p) if s else -1
        if i >= 0:
            if i > p:
                parts.append((p, i, made, -1))
            parts.append((i, i + len(s), x, 0 if type(v) is str else -1))
            p = i + len(s)
    if p < len(t):
        parts.append((p, len(t), made, -1))
    o = [ev[N], "print", tuple(es), None, t, F.ctl, parts, tick(), None, None]
    name = out_name(f)
    if name is not None:
        emit(name, t, o)
    b = BUFS.get(id(f))
    if b is not None:
        b[1].append((t, o))


def w_writerow(F, ev, o, a, k, aevs, kevs, oe):
    f = WR.get(id(o))
    if len(a) == 1 and type(a[0]) not in (list, tuple) and hasattr(type(a[0]), "__iter__"):
        vals, es = gather(a[0], aevs[0], F, ev)
        a = (list(vals),)
        new_list(a[0], es, None)
    ST_MUTE.append(1)
    try:
        r = o.writerow(*a, **k)
    finally:
        ST_MUTE.pop()
    if f is not None:
        write_row(F, ev, o, f[1], a[0], aevs[0], f[2])
    return r


def w_writerows(F, ev, o, a, k, aevs, kevs, oe):
    vals, es = gather(a[0], aevs[0], F, ev)
    for v, e in zip(vals, es):
        w_writerow(F, ev, o, (v,), NOKW, (e,), NOKW, oe)


TM[WRITER] = {"writerow": w_writerow, "writerows": w_writerows}


def dw(name):
    def m(F, ev, o, a, k, aevs, kevs, oe):
        r = WR.get(id(o.writer))
        if r is None:
            return getattr(o, name)(*a, **k)
        if name == "writeheader":
            rows = [(list(o.fieldnames), all_elems(o.fieldnames, None) if o.fieldnames.__class__ in (list, tuple) else [])]
        else:
            ds = [(a[0], aevs[0])] if name == "writerow" else list(zip(*gather(a[0], aevs[0], F, ev)))
            rows = []
            for d, _ in ds:
                row = o._dict_to_list(d)
                rows.append((list(row), [dict_get(d, n, d.get(n)) for n in o.fieldnames]))
        for row, es in rows:
            new_list(row, es if len(es) == len(row) else [None] * len(row), None)
            r = w_writerow(F, ev, o.writer, (row,), NOKW, (None,), NOKW, oe)
        return r if name != "writerows" else None

    return m


@model(csv.DictWriter)
def m_dict_writer(F, ev, func, a, k, aevs, kevs):
    r = func(*a, **k)
    WR[id(r.writer)] = (r.writer, a[0] if a else k.get("f"), ev)
    return r


TM[csv.DictWriter] = {n: dw(n) for n in ("writerow", "writerows", "writeheader")}


# -- json --------------------------------------------------------------------

JSON_TOKEN = re.compile(
    r'\s*(?:(")|([{\[])|([}\]])|([,:])|(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?|true|false|null|NaN|-?Infinity))'
)


def json_tree(t):
    """Where every value of a JSON text is: (start, end, [(key span, tree)] or [tree] or None)."""
    from json.decoder import scanstring

    i = 0

    def value(m):
        nonlocal i
        if m.group(1):
            a = m.start(1)
            _, i = scanstring(t, a + 1, False)
            return (a, i, None)
        if m.group(2):
            a = m.start(2)
            i = m.end()
            out = []
            brace = m.group(2) == "{"
            while True:
                m = JSON_TOKEN.match(t, i)
                if m.group(3):
                    i = m.end()
                    return (a, i, out)
                if m.group(4):
                    i = m.end()
                    continue
                if brace:
                    k = value(m)
                    i = JSON_TOKEN.match(t, i).end()
                    out.append((k, value(JSON_TOKEN.match(t, i))))
                else:
                    out.append(value(m))
        i = m.end()
        return (m.start(5), i, None)

    return value(JSON_TOKEN.match(t, 0))


def json_events(o, tree, t, te, ev, F, made=NOKW):
    """Events for a value that was read from JSON text: every leaf points at its own characters.

    `made` has what an object_hook has already made of some objects: {where one begins: (value, event)}.
    """
    nid, ctl = ev[N], F.ctl

    def piece(a, b):
        return [nid, "str", (te,), None, t[a:b], ctl, [(0, b - a, te, a)], tick(), None, None]

    def leaf(v, a, b):
        if type(v) is str and t[a + 1 : b - 1] == v:
            return [nid, "str", (te,), None, v, ctl, [(0, len(v), te, a + 1)] if v else [], tick(), None, None]
        return [nid, "parsed", (piece(a, b),), None, snap(v), ctl, None, tick(), None, None]

    def walk(v, tr):
        a, b, sub = tr
        if sub is None:
            return leaf(v, a, b)
        if a in made and made[a][0] is v:
            return made[a][1]
        e = [nid, "parsed", (te,), None, snap(v), ctl, None, tick(), None, None]
        if type(v) is list and len(v) == len(sub):
            new_list(v, [walk(x, s) for x, s in zip(v, sub)], e)
        elif type(v) is dict:
            d = {}
            for (ka, kb, _), s in sub:
                k = t[ka + 1 : kb - 1]
                if "\\" in k:
                    k = json.loads(t[ka:kb])
                if k in v:
                    d[k] = (v[k], walk(v[k], s), leaf(k, ka, kb))
            new_dict(v, d, e)
        return e

    return walk(o, tree)


def json_objects(tree):
    """The objects in a JSON text, in the order in which they end."""
    for x in tree[2] or ():
        yield from json_objects(x[1] if len(x) == 2 else x)
    if tree[2] is not None:
        yield tree


JSON_OPTIONS = {"object_hook", "parse_float", "parse_int", "parse_constant", "strict"}


class Said:
    """A file that has been read already."""

    def __init__(self, text):
        self.read = lambda: text


def read_json(F, ev, func, x, t, te, k, kevs):
    """func(x, **k), which is json.loads() or json.load(), t being the text."""
    try:
        tree = json_tree(t)
    except (AttributeError, ValueError, RecursionError):
        tree = None
    if tree is None:  # it is not JSON
        return invoke(ev, func, (x,), k, (te,), kevs)
    made, hook = {}, k.get("object_hook")
    if hook is not None:
        objects = [x for x in json_objects(tree) if t[x[0]] == "{"][::-1]

        def hooked(d):
            here = objects.pop()
            e = json_events(d, here, t, te, ev, F, made)
            he = [ev[N], "call", (e,), None, None, F.ctl, None, tick(), None, None]
            r = invoke(he, hook, (d,), NOKW, (e,))
            he[V] = snap(r)
            made[here[0]] = r, he[S] or (e if r is d else he)
            return r

        k = {**k, "object_hook": hooked}
    r = invoke(ev, func, (x,), k, (te,), kevs)
    ev[S] = json_events(r, tree, t, te, ev, F, made)
    return r


@model(json.loads)
def m_json_loads(F, ev, func, a, k, aevs, kevs):
    if len(a) == 1 and type(a[0]) is str and k.keys() <= JSON_OPTIONS:
        return read_json(F, ev, func, a[0], a[0], aevs[0], k, kevs)
    return invoke(ev, func, a, k, aevs, kevs)


@model(json.load)
def m_json_load(F, ev, func, a, k, aevs, kevs):
    f = a[0]
    fi = file_in(f)
    if fi is None or not k.keys() <= JSON_OPTIONS or len(a) > 1:
        return invoke(ev, func, a, k, aevs, kevs)
    t = f.read()
    return read_json(F, ev, func, Said(t), t, fi.take(t, ev[N], aevs[0], F.ctl), k, kevs)


def json_parts(o, e, tree, F, nid, sort=False):
    """Parts of a JSON text that was made from o."""
    a, b, sub = tree
    if sub is None:
        if type(o) is str and b - a == len(o) + 2:
            return [(a + 1, b - 1, e, 0)]
        return [(a, b, e, -1)]
    out = [(a, a + 1, e, -1)]
    if is_a(o, dict) and len(o) == len(sub):
        for (k, v), ((ka, kb, _), s) in zip(sorted(o.items(), key=lambda x: x[0]) if sort else o.items(), sub):
            ke = key_event(o, k)
            out.append((ka + 1, kb - 1, ke if ke is not None else e, 0 if type(k) is str and ke is not None else -1))
            out += json_parts(v, dict_get(o, k, v) or e, s, F, nid, sort)
    elif is_a(o, (list, tuple)) and len(o) == len(sub):
        for v, ve, s in zip(o, all_elems(o, e), sub):
            out += json_parts(v, ve or e, s, F, nid, sort)
    out.append((b - 1, b, e, -1))
    return out


@model(json.dumps)
def m_json_dumps(F, ev, func, a, k, aevs, kevs):
    r = invoke(ev, func, a, k, aevs, kevs)
    ev[S] = None
    if a:
        try:
            ev[X] = json_parts(a[0], aevs[0], json_tree(r), F, ev[N], bool(k.get("sort_keys")))
            return r
        except (AttributeError, ValueError, RecursionError, TypeError):
            pass
    w = whole(a[0], aevs[0], ev[N], F.ctl) if a else None
    ev[X] = [(0, len(r), w, -1)] if w is not None else None
    return r


@model(json.dump)
def m_json_dump(F, ev, func, a, k, aevs, kevs):
    if len(a) != 2 or (out_name(a[1]) is None and id(a[1]) not in BUFS):
        return rt.opaque(F, ev, func, a, k, aevs, kevs)
    t = m_json_dumps(F, ev, json.dumps, a[:1], k, aevs[:1], kevs)
    e = [ev[N], "print", aevs[:1], None, t, F.ctl, ev[X], tick(), None, None]
    name = out_name(a[1])
    if name is not None:
        emit(name, t, e)
    else:
        BUFS[id(a[1])][1].append((t, e))
    ev[X] = None
    real_write(a[1], t)


# -- regular expressions -----------------------------------------------------

PATTERN, MATCH = re.Pattern, re.Match


def match_text(e):
    """The event of the text that a match object was found in."""
    for _ in range(40):
        if e is None:
            return None
        x = e[X]
        if type(x) is tuple and x[0] == "match":
            return x[1]
        e = e[S]
    return None


def span_event(ev, F, v, te, a):
    if v is None:
        return [ev[N], "item", (te,), None, None, F.ctl, None, tick(), None, None]
    return [ev[N], "str", (te,), None, v, F.ctl, [(0, len(v), te, a)] if v else [], tick(), None, None]


def r_match(name):
    def m(F, ev, o, a, k, aevs, kevs, oe):
        r = getattr(o, name)(*a, **k)
        if r is not None and aevs:
            ev[X] = ("match", aevs[0])
        return r

    return m


def find_events(F, ev, o, t, te, args=()):
    es = []
    n = o.groups
    for x in o.finditer(t, *args):
        if n == 0:
            es.append(span_event(ev, F, x.group(), te, x.start()))
        elif n == 1:
            es.append(span_event(ev, F, x.group(1) or "", te, x.start(1)))
        else:
            g = tuple([span_event(ev, F, x.group(i) or "", te, x.start(i)) for i in range(1, n + 1)])
            es.append([ev[N], "tuple", g, None, snap(x.groups("")), F.ctl, None, tick(), g, None])
    return es


def r_findall(F, ev, o, a, k, aevs, kevs, oe):
    r = o.findall(*a, **k)
    if a and type(a[0]) is str and not k:
        es = find_events(F, ev, o, a[0], aevs[0], a[1:])
        if len(es) == len(r):
            new_list(r, es, ev)
    return r


def r_finditer(F, ev, o, a, k, aevs, kevs, oe):
    native = o.finditer(*a, **k)

    def gen():
        for x in native:
            yield x, [ev[N], "call", (ev,), None, snap(x), F.ctl, ("match", aevs[0]), tick(), None, None]

    return ours(F, ev, type(native), gen(), native)


def r_split(F, ev, o, a, k, aevs, kevs, oe):
    r = o.split(*a, **k)
    if a and type(a[0]) is str:
        t, te = a[0], aevs[0]
        most = a[1] if len(a) > 1 else k.get("maxsplit", 0)
        es, at = [], 0
        for i, x in enumerate(o.finditer(t)):
            if most and i >= most:
                break
            es.append(span_event(ev, F, t[at : x.start()], te, at))
            for g in range(1, o.groups + 1):
                es.append(span_event(ev, F, x.group(g), te, x.start(g)))
            at = x.end()
        es.append(span_event(ev, F, t[at:], te, at))
        if len(es) == len(r):
            new_list(r, es, ev)
    return r


TEMPLATE = re.compile(r"\\(?:g<([^>]+)>|(\d{1,2})|(.))", re.S)


def expanded(x, repl, re_, te, ev, F):
    """x.expand(repl), and where its parts came from: the template, and the groups of the match."""
    s = x.expand(repl)
    out, parts, n, at = [], [], 0, 0

    def add(t, e, i):
        nonlocal n
        if t:
            out.append(t)
            parts.append((n, n + len(t), e, i))
            n += len(t)

    for m in TEMPLATE.finditer(repl):
        add(repl[at : m.start()], re_, at)
        at = m.end()
        if m.group(3):
            add({"n": "\n", "t": "\t", "r": "\r", "\\": "\\"}.get(m.group(3), m.group()), re_, -1)
        else:
            g = m.group(1) or m.group(2)
            g = int(g) if g.isdigit() else g
            if g.__class__ is int and g > x.re.groups:  # an octal escape after all
                break
            add(x.group(g) or "", te, x.start(g))
    add(repl[at:], re_, at)
    if "".join(out) != s:
        parts = [(0, len(s), te, -1)]
    return s, [ev[N], "str", (re_, te), None, s, F.ctl, parts, tick(), None, None]


def r_sub(name):
    def m(F, ev, o, a, k, aevs, kevs, oe):
        if len(a) < 2 or type(a[1]) is not str:
            return invoke(ev, getattr(o, name), a, k, aevs, kevs)
        repl, t = a[0], a[1]
        count = a[2] if len(a) > 2 else k.get("count", 0)
        te = aevs[1]
        out, parts, n, at, done = [], [], 0, 0, 0
        fn = callable(repl)
        for x in o.finditer(t):
            if count and done >= count:
                break
            done += 1
            if x.start() > at:
                out.append(t[at : x.start()])
                parts.append((n, n + x.start() - at, te, at))
                n += x.start() - at
            if fn:
                me = [ev[N], "call", (te,), None, snap(x), F.ctl, ("match", te), tick(), None, None]
                e = [ev[N], "callback", (None, me), None, None, F.ctl, None, tick(), None, None]
                s = call(F, e, repl, (x,), NOKW, (me,), NOKW)
                e[V] = s
            else:
                s, e = expanded(x, repl, aevs[0], te, ev, F) if "\\" in repl else (repl, aevs[0])
            if s:
                out.append(s)
                parts.append((n, n + len(s), e, 0))
                n += len(s)
            at = x.end()
        if at < len(t):
            out.append(t[at:])
            parts.append((n, n + len(t) - at, te, at))
        r = "".join(out)
        if not fn:
            native = getattr(o, name)(*a, **k)
            if (native if name == "sub" else native[0]) != r:
                return native
            r = native if name == "sub" else native[0]
        ev[X] = parts
        return r if name == "sub" else (r, done)

    return m


TM[PATTERN] = {
    "match": r_match("match"),
    "search": r_match("search"),
    "fullmatch": r_match("fullmatch"),
    "findall": r_findall,
    "finditer": r_finditer,
    "split": r_split,
    "sub": r_sub("sub"),
}


def module_re(name):
    @model(getattr(re, name))
    def m(F, ev, func, a, k, aevs, kevs):
        names = {"sub": ("repl", "string", "count", "flags"), "split": ("string", "maxsplit", "flags")}.get(name, ("string", "flags"))
        if len(a) < 2 or len(a) > len(names) + 1 or not k.keys().isdisjoint(("pattern", *names[: len(a) - 1])):
            return func(*a, **k)
        k = dict(k)
        flags = k.pop("flags", 0)
        most = {"sub": 4, "split": 3}.get(name, 2)
        if len(a) >= most > 2 and sys.version_info >= (3, 13):
            for n in ({"sub": "count", "split": "maxsplit"}[name], "flags")[: len(a) - most + 1]:
                warnings.warn(f"'{n}' is passed as positional argument", DeprecationWarning)
        if len(a) > most:
            flags = a[most]
            a, aevs = a[:most], aevs[:most]
        p = a[0] if isinstance(a[0], PATTERN) else re.compile(a[0], flags)
        return TM[PATTERN][name](F, ev, p, a[1:], k, aevs[1:], kevs, aevs[0])


for _n in ("match", "search", "fullmatch", "findall", "finditer", "split", "sub"):
    module_re(_n)


def g_group(F, ev, o, a, k, aevs, kevs, oe):
    r = o.group(*a)
    te = match_text(oe)
    if te is None or type(r) is bytes:
        return r
    if len(a) < 2:
        if r is not None:
            ev[X] = [(0, len(r), te, o.start(*a))] if r else []
    else:
        ev[E] = tuple([span_event(ev, F, x, te, o.start(g)) for x, g in zip(r, a)])
    return r


def g_groups(F, ev, o, a, k, aevs, kevs, oe):
    r = o.groups(*a, **k)
    te = match_text(oe)
    if te is not None:
        ev[E] = tuple([span_event(ev, F, x, te, o.start(i)) for i, x in enumerate(r, 1)])
    return r


def g_groupdict(F, ev, o, a, k, aevs, kevs, oe):
    r = o.groupdict(*a, **k)
    te = match_text(oe)
    if te is not None:
        new_dict(r, {n: (x, span_event(ev, F, x, te, o.start(n)), None) for n, x in r.items()}, ev)
    return r


TM[MATCH] = {"group": g_group, "groups": g_groups, "groupdict": g_groupdict}

_getitem = rt.getitem


def getitem(ev, o, k, evs):
    """match["name"] is match.group("name")."""
    if type(o) is MATCH:
        r = o[k]
        te = match_text(evs[0])
        if te is not None and type(r) is str:
            ev[X] = [(0, len(r), te, o.start(k))] if r else []
        return r
    return _getitem(ev, o, k, evs)


rt.getitem = getitem


# -- queues and generators ---------------------------------------------------


def q_put(name):
    def m(F, ev, o, a, k, aevs, kevs, oe):
        if a:
            rt.hand_over(a[0], put(ev, F, a[0], aevs[0]))
        r = getattr(o, name)(*a, **k)
        ST.lr = None
        return r

    return m


for _t in (queue.Queue, queue.LifoQueue, queue.PriorityQueue, queue.SimpleQueue):
    TM[_t] = {"put": q_put("put"), "put_nowait": q_put("put_nowait")}


def g_send(F, ev, o, a, k, aevs, kevs, oe):
    ST.sent = (a[0], aevs[0]) if a else None
    if ST.ly is not None:
        rt.fed()
    r = o.send(*a, **k)
    ly = ST.ly
    if ly is not None and ly[0] is r:
        ev[S] = ly[1]
    ST.ly = ST.lr = None
    return r


TM[types.GeneratorType] = {"send": g_send}


# -- itertools ---------------------------------------------------------------


@model(itertools.chain)
def m_chain(F, ev, func, a, k, aevs, kevs):
    return ours(F, ev, itertools.chain, itertools.chain.from_iterable(pairs(o, e, F, ev[N]) for o, e in zip(a, aevs)))


def m_combos(func):
    @model(func)
    def m(F, ev, f, a, k, aevs, kevs):
        vals, es = (), ()
        if func is itertools.product:
            got = [gather(o, e, F, ev) for o, e in zip(a, aevs)]
            native = func(*[list(range(len(v))) for v, _ in got], **k)
            pools = got * k.get("repeat", 1)
        else:
            vals, es = gather(a[0], aevs[0], F, ev)
            native = func(range(len(vals)), *a[1:], **k)
            pools = None

        def gen():
            nid = ev[N]
            for t in native:
                ps = pools if pools is not None else [(vals, es)] * len(t)
                v = tuple([p[0][i] for p, i in zip(ps, t)])
                x = tuple([p[1][i] for p, i in zip(ps, t)])
                yield v, [nid, "tuple", x, None, snap(v), F.ctl, None, tick(), x, (ev,)]

        return ours(F, ev, func, gen())


for _f in (itertools.product, itertools.permutations, itertools.combinations, itertools.combinations_with_replacement):
    m_combos(_f)

def tested(F, ev, f, v, e):
    """bool(f(v)) for a predicate: a test that things can depend on."""
    c = e
    r = v
    if f is not None:
        c = [ev[N], "callback", (None, e), None, None, F.ctl, None, tick(), None, None]
        r = call(F, c, f, (v,), NOKW, (e,), NOKW)
        c[V] = snap(r)
        ST.lr = None
    return [ev[N], "test", (c,), None, bool(r), F.ctl, None, tick(), None, None]


def picked(ev, v, e, t):
    return [ev[N], "put", (e,), e, e[V] if e is not None else snap(v), t, None, tick(), None, None]


def m_picking(func, gen):
    """takewhile and the like: elements of an iterable, picked by a function."""

    @model(func)
    def m(F, ev, f, a, k, aevs, kevs):
        if len(a) != 2 or k:
            return rt.opaque(F, ev, func, a, k, aevs, kevs)
        return ours(F, ev, func, gen(F, ev, a[0], pairs(a[1], aevs[1], F, ev[N])))


def takewhile(F, ev, f, inner):
    over = False

    def step():
        nonlocal over
        if over:
            raise StopIteration
        v, e = next(inner)
        t = tested(F, ev, f, v, e)
        if not t[V]:
            over = True
            raise StopIteration
        return v, picked(ev, v, e, t)

    return Steps(step)


def dropwhile(F, ev, f, inner):
    t = None

    def step():
        nonlocal t
        while True:
            v, e = next(inner)
            if t is None or t[V]:
                t = tested(F, ev, f, v, e)
            if not t[V]:
                return v, picked(ev, v, e, t)

    return Steps(step)


def filterfalse(F, ev, f, inner):
    def step():
        while True:
            v, e = next(inner)
            t = tested(F, ev, f, v, e)
            if not t[V]:
                return v, picked(ev, v, e, t)

    return Steps(step)


m_picking(itertools.takewhile, takewhile)
m_picking(itertools.dropwhile, dropwhile)
m_picking(itertools.filterfalse, filterfalse)


@model(itertools.compress)
def m_compress(F, ev, func, a, k, aevs, kevs):
    if len(a) != 2 or k:
        return rt.opaque(F, ev, func, a, k, aevs, kevs)
    data, wanted = [pairs(o, e, F, ev[N]) for o, e in zip(a, aevs)]

    def step():
        while True:
            v, e = next(data)
            w, we = next(wanted)
            t = tested(F, ev, None, w, we)
            if t[V]:
                return v, picked(ev, v, e, t)

    return ours(F, ev, func, Steps(step))


@model(itertools.islice)
def m_islice(F, ev, func, a, k, aevs, kevs):
    if len(a) < 2 or k:
        return rt.opaque(F, ev, func, a, k, aevs, kevs)
    # Python's own islice decides which pairs of value and event to take.
    return ours(F, ev, func, itertools.islice(pairs(a[0], aevs[0], F, ev[N]), *a[1:]))


def tuples(ev, F, native):
    """Turns tuples of (value, event) into (tuple of values, its event)."""
    nid = ev[N]

    def step():
        t = next(native)
        es = tuple([x[1] for x in t])
        v = tuple([x[0] for x in t])
        return v, [nid, "tuple", es, None, snap(v), F.ctl, None, tick(), es, None]

    return Steps(step)


@model(itertools.zip_longest)
def m_zip_longest(F, ev, func, a, k, aevs, kevs):
    if not set(k) <= {"fillvalue"}:
        return rt.opaque(F, ev, func, a, k, aevs, kevs)
    fill = (k.get("fillvalue"), kevs.get("fillvalue"))
    return ours(F, ev, func, tuples(ev, F, itertools.zip_longest(*[pairs(o, e, F, ev[N]) for o, e in zip(a, aevs)], fillvalue=fill)))


for _n in ("pairwise", "batched"):
    if hasattr(itertools, _n):

        @model(getattr(itertools, _n))
        def m_groups(F, ev, func, a, k, aevs, kevs):
            size = a[1] if len(a) > 1 else k.get("n", 1)
            if not a or type(size) is not int or size < 1:
                return rt.opaque(F, ev, func, a, k, aevs, kevs)
            return ours(F, ev, func, tuples(ev, F, func(pairs(a[0], aevs[0], F, ev[N]), *a[1:], **k)))


@model(itertools.groupby)
def m_groupby(F, ev, func, a, k, aevs, kevs):
    if not a or len(a) > 2 or not set(k) <= {"key"}:
        return rt.opaque(F, ev, func, a, k, aevs, kevs)
    key = a[1] if len(a) > 1 else k.get("key")
    last = [None]

    def of(x):
        v, e = x
        if key is None:
            last[0] = e
            return v
        c = last[0] = [ev[N], "callback", (None, e), None, None, F.ctl, None, tick(), None, None]
        r = call(F, c, key, (v,), NOKW, (e,), NOKW)
        c[V] = snap(r)
        ST.lr = None
        return r

    native = itertools.groupby(pairs(a[0], aevs[0], F, ev[N]), of)

    def step():
        v, group = next(native)
        g = [ev[N], "item", (ev,), None, rt.Snap(("_grouper", -1, ())), F.ctl, None, tick(), None, None]
        t = (v, It(group, type(group), g))
        return t, [ev[N], "tuple", (last[0], g), None, snap(t), F.ctl, None, tick(), (last[0], g), None]

    return ours(F, ev, func, Steps(step))


@model(itertools.accumulate)
def m_accumulate(F, ev, func, a, k, aevs, kevs):
    if not a or len(a) > 2 or not set(k) <= {"func", "initial"}:
        return rt.opaque(F, ev, func, a, k, aevs, kevs)
    f = (a[1] if len(a) > 1 else k.get("func")) or operator.add
    start = k.get("initial")
    return ours(F, ev, func, folded(F, ev, f, pairs(a[0], aevs[0], F, ev[N]), (start, kevs.get("initial")) if start is not None else None))


def folded(F, ev, f, inner, start=None):
    """The results of putting elements together one after the other: accumulate() and reduce()."""
    acc = None

    def step():
        nonlocal acc
        if acc is None:
            acc = start or next(inner)
            return acc
        v, e = next(inner)
        x = [ev[N], "folded", (acc[1], e), None, None, F.ctl, None, tick(), None, None]
        r = call(F, x, f, (acc[0], v), NOKW, (acc[1], e), NOKW)
        x[V] = snap(r)
        ST.lr = None
        acc = r, x
        return acc

    return Steps(step)


@model(functools.reduce)
def m_reduce(F, ev, func, a, k, aevs, kevs):
    if not 1 < len(a) <= 3 or k:
        return rt.opaque(F, ev, func, a, k, aevs, kevs)
    acc = None
    for acc in folded(F, ev, a[0], pairs(a[1], aevs[1], F, ev[N]), (a[2], aevs[2]) if len(a) > 2 else None):
        pass
    if acc is None:
        raise TypeError("reduce() of empty iterable with no initial value")
    ev[S] = acc[1]
    ST.lr = None
    return acc[0]


@model(heapq.merge)
def m_merge(F, ev, func, a, k, aevs, kevs):
    if not set(k) <= {"key", "reverse"}:
        return rt.opaque(F, ev, func, a, k, aevs, kevs)
    key = k.get("key")
    of = operator.itemgetter(0) if key is None else lambda x: key(x[0])
    return ours(F, ev, types.GeneratorType, heapq.merge(*[pairs(o, e, F, ev[N]) for o, e in zip(a, aevs)], key=of, reverse=k.get("reverse", False)))


_ = (P, Shadow, builtins, collections)
