"""The same answers as the page gives, as text.

This follows viewer/model.js step for step and works on the same packed trace;
tests/test_agree.py checks that the two agree.
"""

import math
import re

COPIES = {"alias", "twin", "inside", "shape", "now", "set", "param", "ret", "iter", "put", "sorted", "kept", "field", "yield", "caught", "default", "await"}
INLINE = {"op", "bool", "format", "fstring", "ifexp", "tuple", "list", "set", "dict", "str"}
WHOLE = {"aug", "set", "ret", "iter", "test"}
ALIGNED = {
    "set": "set", "aug": "aug", "ret": "return", "iter": "for", "call": "call", "print": "call", "put": "call",
    "attr": "attr", "sub": "sub", "slice": "slice", "tuple": "tuple", "list": "list", "dict": "dict", "ifexp": "ifexp",
    "raise": "raise", "assert": "assert", "exc": "call", "mut": "del",
}  # fmt: skip
NUMBER = re.compile(r"[-\d.]+$")
NUMBER2 = re.compile(r"-?[\d.]+(e[-+]?\d+)?$")
ASSERT = re.compile(r"assert\b")
EDGE = set(" \t\n\r\f\v,;|\"'()[]{}<>")
INF = float("inf")


STILL = {"set", "now", "kept", "default"}  # a constant that was only given a name is still one
COMPUTED = {"op", "call", "bool", "ifexp", "sub"}
PARTS = {"sum", "count", "index", "prod", "fsum"}  # calls that are about certain elements
CHOOSERS = {"max", "min", "heappop", "heapreplace", "heappushpop", "popitem", "choice", "nlargest", "nsmallest", "popleft"}
PLAIN_CALLS = set("len strip lstrip rstrip upper lower title split join replace str int float bool repr abs round sum min max sorted set list dict tuple frozenset deque defaultdict OrderedDict Counter".split())
EMPTY = set("set list dict tuple frozenset deque defaultdict OrderedDict Counter str int float bool bytes".split())
COMPS = {"listcomp", "setcomp", "dictcomp"}
COMPARED = {"==", "!=", "<", "<=", ">", ">=", "in", "not in", "is", "is not"}
MADE = {"op", "call", "attr", "tuple", "format", "fstring", "slice"}


def plain(text):
    """Decimal('1.50') as 1.50"""
    return text[9:-2] if text.startswith("Decimal('") else text


def number(text):
    if text in ("True", "False"):  # True counts as 1 in a sum
        return float(text == "True")
    try:
        x = float(plain(text))
        return x if math.isfinite(x) else 0.0
    except ValueError:
        return 0.0


def zero(text):
    if text == "False":
        return True
    try:
        return float(plain(text)) == 0
    except ValueError:
        return False


def flat(src, held=None):
    """Source on one line, without the comments. For one in pieces, `held` keeps the quotes that are still open."""
    if "\n" not in src and held is None:
        return src
    if held or "#" in src or "\"\"\"" in src or "'''" in src:
        out, quote, i = [], held[0] if held else "", 0
        while i < len(src):
            c = src[i]
            if quote:
                if c == "\\":
                    c = src[i : i + 2]
                elif src.startswith(quote, i):
                    c, quote = quote, ""
                elif c == "\n":
                    out.append("\\n")
                    i += 1
                    continue
            elif c in "\"'":
                c = quote = c * 3 if src.startswith(c * 3, i) else c
            elif c == "#":
                end = src.find("\n", i)
                i = len(src) if end < 0 else end
                continue
            out.append(c)
            i += len(c)
        src = "".join(out)
        if held:
            held[0] = quote
    return re.sub(r"\s*\n\s*", " ", src)


class Node:
    __slots__ = ("id", "file", "kind", "l0", "c0", "l1", "c1", "label", "ch", "stmt", "op")

    def __init__(self, id, a):
        self.id = id
        self.file, self.kind, self.l0, self.c0, self.l1, self.c1, label, self.ch, self.stmt, op = a
        self.label = label or ""
        self.op = op or ""


class Tale:
    def __init__(self, d):
        self.d = d
        c = d["events"]
        self.n, self.p, self.s, self.c = c["n"], c["p"], c["s"], c["c"]
        self.x, self.t, self.v, self.w, self.e = c["x"], c["t"], c["v"], c["w"], c["e"]
        self.k = [d["kinds"][i] for i in c["k"]]
        self.base = {}  # what a note is about that something was not changed, where that is an element
        self.nodes = [Node(i, a) for i, a in enumerate(d["nodes"])]
        self.lines = [f["text"].split("\n") for f in d["files"]]
        self.outs = []
        for o in d["outs"]:
            at, n = [], 0
            for t, _ in o["chunks"]:
                at.append(n)
                n += len(t)
            self.outs.append((o["name"], "".join(t for t, _ in o["chunks"]), at, [e for _, e in o["chunks"]]))
        # What was shown is looked through before the files that were written.
        self.order = sorted(range(len(self.outs)), key=lambda i: self.outs[i][0] not in ("stdout", "stderr", "error"))

    def node(self, e):
        return self.nodes[self.n[e]]

    def text(self, e):
        return self.d["texts"][self.v[e]]

    def show(self, e, most=60):
        s = self.text(e)
        if self.t[e] == 1:
            if len(s) > most:
                s = s[: most - 8] + "…" + s[-6:]
            return repr(s)
        return s if len(s) <= most else s[: most - 1] + "…"

    def parts(self, e):
        x = self.x[e]
        return x if x.__class__ is list else None

    # -- where in the output

    def token(self, oi, pos):
        """(first, last, event, first and last within the event) of the piece of output around pos."""
        _, text, at, evs = self.outs[oi]
        if pos >= len(text) or not evs or text[pos].isspace():
            return None
        c = max(i for i, a in enumerate(at) if a <= pos)
        e = e0 = evs[c]
        if e < 0:
            return None
        base = at[c]
        a, b = base, at[c + 1] if c + 1 < len(at) else len(text)
        off = pos - base
        whole = False
        for _ in range(500):
            ps = self.parts(e)
            if ps is not None:
                q = next((q for q in ps if q[0] <= off < q[1]), None)
                if q is None:
                    if self.k[e] == "print":
                        return None
                    break
                a = max(a, pos - (off - q[0]))
                b = min(b, pos + (q[1] - off))
                if q[2] < 0:
                    break
                if q[3] < 0:
                    whole = True
                    i = j = ps.index(q)
                    while i > 0 and ps[i - 1][2] == q[2] and ps[i - 1][1] == ps[i][0]:
                        i -= 1
                        a -= ps[i][1] - ps[i][0]
                    while j + 1 < len(ps) and ps[j + 1][2] == q[2] and ps[j + 1][0] == ps[j][1]:
                        j += 1
                        b += ps[j][1] - ps[j][0]
                    break
                off = q[3] + off - q[0]
                e = q[2]
                continue
            if self.s[e] >= 0 and self.k[e] != "input":
                e = self.s[e]
                continue
            break
        if not whole and self.k[e] != "exc" and (self.k[e] != "const" or b - a > 60):
            i, j = pos, pos + 1
            if text[pos] not in EDGE:
                while i > a and text[i - 1] not in EDGE:
                    i -= 1
                while j < b and text[j] not in EDGE:
                    j += 1
            a, b = i, j
        while a < pos and text[a].isspace():
            a += 1
        while b > pos + 1 and text[b - 1].isspace():
            b -= 1
        a = max(a, text.rfind("\n", 0, pos) + 1)
        n = text.find("\n", pos)
        if n >= 0:
            b = min(b, n)
        return a, b, e0, a - base, b - base

    # -- the trail; see model.js for what each of these is for

    def back(self, e, a, b):
        ps = self.parts(e)
        if ps is not None:
            if self.k[e] in ("aug", "op") and (b == INF or self.k[e] == "aug" and a <= 0 and b >= len(self.text(e))):  # of a text as a whole, what was added last
                last = [p for p in ps if p[2] >= 0 and not (p[2] == self.p[e][0] if self.k[e] == "aug" else self.same_loop(e, p[2]))]
                ps = last or ps
            best, most = None, 0
            for s, t, q, o in ps:
                n = (min(b, t) - max(a, s)) * (0.001 if q >= 0 and self.literal(q) else 1)
                if q >= 0 and n > most:
                    most = n
                    best = (q, 0, INF) if o < 0 else (q, o + max(a, s) - s, o + min(b, t) - s)
            return best
        if self.k[e] in ("input", "const"):
            return None
        if self.k[e] == "now" and self.w[e] and self.w[e][0] >= 0:
            return self.w[e][0], 0, INF
        if self.s[e] >= 0:
            return self.s[e], a, b
        return None

    def same_loop(self, e, q):
        st = self.node(e).stmt
        for _ in range(40):
            if q < 0:
                return False
            if self.node(q).id == st and q != e:
                return True
            if self.k[q] not in COPIES:
                return False
            q = self.s[q]
        return False

    def onward(self, e, by=-1):
        """Where to go from a value that was made here. `by` is what the trail came from."""
        k = self.k[e]
        count = self.counted(e)
        if count:
            return count
        w = [q for q in self.w[e] or () if q >= 0]
        if self.used(e, by) >= 0:
            return None
        left = self.sieve(e)[0]
        if left:  # what is not there has no trail, but the test that kept it out has
            return self.onward(left[-1])
        if k in COMPS and self.empty(e):  # there was nothing to go through; why?
            q = next((q for q in w if self.k[q] == "mut"), next((q for q in w if self.none_in(q)), None))
            return None if q is None else (q, 0, INF, 0, -1)
        if k == "idle":  # what was to be added; why was it empty?
            q = self.p[e][0]
            return (q, 0, INF, 0, -1) if q >= 0 and not self.constant(q) else None
        if k == "mut":
            if self.condition(self.c[e]):
                return self.c[e], 0, INF, 1, e
            q = next((q for q in self.p[e] if q >= 0 and not self.constant(q)), None)
            return None if q is None else (q, 0, INF, 0, -1)
        if k == "end":
            t = next((q for q in w if self.k[q] in ("test", "end", "caught") and self.condition(q)), None)
            if t is not None:
                return t, 0, INF, 1, e
            m = next((q for q in w if self.k[q] == "mut"), None)
            if m is not None:
                return m, 0, INF, 0, -1
        nd = self.node(e)
        x = self.x[e] if self.x[e].__class__ is dict else {}
        if "gone" in x:
            return w[0], 0, INF, 0, -1
        if "absent" in x and len(self.p[e]) > 1:
            q, key = self.asked(e)
            if key >= 0 and self.k[key] != "const":
                return key, 0, INF, 0, -1
            while q >= 0 and self.k[q] in ("now", "kept"):  # where did it get what it has?
                q = self.s[q]
            return (q, 0, INF, 0, -1) if q >= 0 and self.k[q] not in ("const", "def", "import") else None
        if k == "exc":
            q = next((q for q in w if self.k[q] in ("callback", "exc")), None)
            if q is not None:
                return q, 0, INF, 0, -1
        if (
            k == "call" and nd.label in ("len", "bool") or k == "op" and nd.label in ("in", "not in", "not ") or k == "test"
        ):  # fmt: skip
            if k == "op" and (nd.label, self.text(e)) in (("in", "True"), ("not in", "False")):
                key = next((q for q in w if self.k[q] not in ("mut", "whole", "fed")), next((q for q in w if self.k[q] == "fed"), None))
                if key is not None:
                    return key, 0, INF, 0, -1
            m = next((q for q in w if self.k[q] == "mut"), None)
            if m is None and k == "op" and nd.label in ("in", "not in") and self.p[e][1] >= 0:  # it is not in there
                out = self.left_out(*self.p[e][:2])
                return (*out, 3, self.p[e][1]) if out else (self.p[e][1], 0, INF, 0, -1)
            if m is not None:
                return m, 0, INF, 0, -1
        if k == "op" and nd.label in ("is", "is not"):  # where the object came from, not what happened to it
            q = next((q for q in self.p[e] if q >= 0 and self.k[q] not in ("const", "def", "import")), -1)
            while q >= 0 and (self.k[q] == "now" or self.k[q] in COPIES or self.k[q] in ("sub", "attr")) and self.s[q] >= 0:
                q = self.s[q]
            return (q, 0, INF, 0, -1) if q >= 0 else None
        if k == "op":  # a comparison that a method of the program answered
            r = next((q for q in w if self.k[q] == "ret"), None)
            if r is not None:
                return r, 0, INF, 0, -1
        if k == "op" and nd.label in ("==", "!=") and len(w) == 2 and self.k[w[0]] == self.k[w[1]] == "whole":
            a, b = self.p[w[0]], self.p[w[1]]
            if len(a) == len(b):  # two containers: where do they differ?
                for x, y in zip(a, b):
                    if x >= 0 and y >= 0 and self.text(x) != self.text(y):
                        return y if self.literal(x) and not self.literal(y) else x, 0, INF, 0, -1
        if k == "fed":
            return self.p[e][0], 0, INF, 0, -1
        if k == "whole" and w and not any(self.k[q] == "mut" for q in (*self.p[e], *w)):
            o = w[0]
            for _ in range(60):
                if o < 0 or self.k[o] not in COPIES and self.s[o] < 0:
                    break
                o = self.s[o]
            put = [q for q in self.p[e] if q > o >= 0 and self.k[q] == "set" and len(self.p[q]) > 2]
            return max(put) if put else w[0], 0, INF, 0, -1  # what was put into it last, if it was made with other things in it
        if k in ("list", "tuple", "set", "dict", "shape") and sum(q >= 0 for q in self.p[e]) > 1:
            return None  # any one of its elements would be a guess
        q = self.choice(e, w)
        return None if q is None else (q, 0, INF, 0, -1)

    def used(self, e, by):
        """The event of what went through all of e before `by` did, or -1."""
        return next((q for q in self.w[e] or () if q >= 0 and self.k[q] == "used" and (by < 0 or q < by)), -1)

    def asked(self, e):
        """Of d[key], d.get(key) and getattr(o, name): what was asked, and for what."""
        return self.p[e][1:3] if self.k[e] == "call" and self.node(e).label == "getattr" and len(self.p[e]) > 2 else self.p[e][:2]

    def none_in(self, q):
        """Whether nothing is in it, as far as one can see."""
        t = self.text(q)
        return self.k[q] not in ("used", "drop") and (self.empty(q) or self.t[q] == 0 and t.startswith(("<", "dict_", "odict_", "range(")))

    def left_out(self, key, q):
        """The test in a comprehension that kept something out that was looked for: (event, 0, INF)."""
        for _ in range(60):
            if q < 0 or self.k[q] in ("listcomp", "setcomp", "dictcomp"):
                break
            q = self.s[q]
        if q < 0 or key < 0:
            return None
        same = lambda r: r >= 0 and self.v[r] == self.v[key] and self.t[r] == self.t[key]
        for t in self.w[q] or ():
            if t < 0 or self.k[t] != "test":
                continue
            c = t
            while c >= 0 and self.k[c] == "test":
                c = self.c[c]
            r = c if c >= 0 and self.k[c] == "iter" else -1
            for _ in range(20):
                if r < 0:
                    break
                if same(r) or any(same(x) for x in self.e[r] or ()):
                    return t, 0, INF
                r = self.s[r]
        return None

    def choice(self, e, w=()):
        ops = [(q, i) for i, q in enumerate(self.p[e]) if q >= 0]
        x, k = self.x[e], self.k[e]
        if x.__class__ is dict and "el" in x:
            ops += [(q, 99) for q in x["el"] if q >= 0]
        if k != "whole":  # what a generator gave is told by the call that took it
            ops += [(q, 98) for q in w if self.k[q] == "whole" or self.k[q] == "fed" and self.n[q] != self.n[e]]
        if not ops:
            return None
        if k == "call" and self.node(e).label in ("any", "all") and x.__class__ is dict and x.get("el"):
            return x["el"][-1]  # the one that decided it
        if k == "call" and self.node(e).label == "sum" and x.__class__ is dict and len(x.get("el") or ()) > 1 and len(self.p[e]) > 1:
            if all(q >= 0 and self.literal(q) and self.v[q] == self.v[x["el"][0]] for q in x["el"]):
                return self.p[e][1]  # sum(1 for ...) counts
        if k == "whole":
            m = next((q for q, _ in reversed(ops) if self.k[q] == "mut"), None)
            if m is None:
                m = next((q for q in w if self.k[q] == "mut"), None)
            if m is not None:
                return m
        if k == "exc" and self.node(e).label.startswith("assert"):  # self.assertTrue(x) is about x
            ops = [o for o in ops if 0 < o[1] < 90] or ops
        error = self.text(e) if k == "exc" else ""
        sign = self.node(e).op if k == "aug" else self.node(e).label
        blame = error.startswith(("KeyError", "IndexError") if self.node(e).kind == "call" else ("ZeroDivisionError", "KeyError", "IndexError"))
        blame = blame and sign not in ("eval", "exec")
        nothing = zero(self.text(e)) and (k in ("aug", "op") and sign in ("*", "/") or k == "call" and sign == "prod")

        def score(o):
            q, i = o
            t = self.text(q)
            s = {"const": -8, "def": -20, "import": -20, "argv": -5}.get(self.k[q], 0)
            if s == 0 and self.constant(q):
                s = -7
            if self.node(e).kind == "aug":
                if i == 0:
                    s -= 4
                elif self.node(e).op == "+" and zero(t) and not zero(self.text(self.p[e][0])):
                    s -= 6
            if k == "op" and sign == "+" and zero(t) and any(r != q and r >= 0 and not zero(self.text(r)) for r in self.p[e]):
                s -= 6
            if self.same_loop(e, q):
                s -= 3 if s > -7 else 0.5
            elif self.k[q] == "call" and self.x[q].__class__ is dict and "absent" in self.x[q] and k == "op":
                s += 3 if sign in COMPARED else -3 - (i == 0)  # the 0 in d.get(name, 0) + x
            if self.k[q] == "param" and self.node(q).label == "self":
                s -= 6
            if NUMBER.match(plain(self.text(e))) and NUMBER2.match(plain(t)) :
                s += 2
            if i == 99 and sign in PARTS:
                s += 12
            if nothing and zero(t):
                s += 20  # times zero is zero, whatever the rest was
            elif i == 99:
                s += -6 if zero(t) else min(1, math.log10(1 + abs(number(t))) / 20)
            if self.k[q] in ("whole", "fed"):
                s += 1
            if i == 1 and blame:
                s += 9
            return s - min(i, 90) * 0.01

        q = max(ops, key=score)[0]
        return None if self.k[q] in ("def", "import") else q

    def constant(self, q, depth=0):
        for _ in range(40):
            if q < 0:
                return False
            k = self.k[q]
            if k in ("const", "import", "def", "python"):
                return True
            if self.s[q] >= 0:
                if k not in STILL:
                    return False
                q = self.s[q]
                continue
            x = self.x[q]
            if k not in MADE or x.__class__ is dict and ("el" in x or "file" in x):
                return False
            ps = [r for r in self.p[q] if r >= 0]
            return bool(ps) and depth < 6 and all(self.constant(r, depth + 1) for r in ps)
        return False

    def fills(self, e):
        lines, n, last = {}, 0, None
        while e is not None and n < 100_000 and self.k[e] == "mut":
            if (self.n[e], self.c[e]) != last:  # d.update() is one change, however much it adds
                last = self.n[e], self.c[e]
                n += 1
                l = self.node(e).l0
                lines[l] = lines.get(l, 0) + 1
            e = next((q for q in self.w[e] or () if q >= 0 and self.k[q] == "mut"), None)
        return n, lines

    def times(self, c):
        """How often a test came out like this in a loop. 1 as well if that cannot be said."""
        n, q, far = 0, c, 0
        while q is not None:
            far += 1
            if far > 50 or self.n[q] == self.n[c] and not self.alike(q, c):
                return 1
            if self.n[q] == self.n[c]:
                n += 1
                far = 0
            up = self.c[q] if self.c[q] >= 0 and self.k[self.c[q]] == "iter" else None
            q = next((r for r in self.w[q] or () if r >= 0 and self.k[r] in ("test", "iter")), up)
        return n

    def alike(self, c, d):
        """Whether the same can be said of two conditions."""
        return self.n[c] == self.n[d] and self.k[c] == self.k[d] and self.v[c] == self.v[d] and self.was_bool(c) == self.was_bool(d)

    def was_bool(self, c):
        """Whether a test was of True or False itself, and not of something that counts as one of them."""
        q = self.p[c][0] if self.k[c] == "test" and self.p[c] else -1
        return q < 0 or self.text(q) in ("True", "False")

    def picker(self, e):
        k, p = self.k[e], self.p[e]
        q = -1
        if k == "sub" and self.parts(e) is not None:
            q = p[1]
        elif (k == "sub" or k == "call" and self.node(e).label == "get") and self.s[e] >= 0 and self.k[self.s[e]] == "const" and len(p) > 1:
            q = o = p[1]  # {1: "gold", 2: "silver"}[place]
            while o >= 0 and self.k[o] in COPIES:
                if self.k[o] == "iter":  # all of them, one after another
                    return -1
                o = self.s[o]
        elif k == "call" and self.node(e).label in ("min", "max") and self.s[e] >= 0 and self.s[e] in p[1:]:
            q = next((q for q in p[1:] if q >= 0 and q != self.s[e] and not self.constant(q)), -1)  # min(x, 60)
        elif k == "ifexp" or k == "bool" and len(p) > 1:
            q = p[0]
        elif k == "op" and self.node(e).label == "*" and self.parts(e):  # "-" * n
            q = p[1] if self.parts(e)[0][2] == p[0] else p[0]
        return q if q >= 0 and self.k[q] != "const" else -1

    def literal(self, q):
        for _ in range(40):
            if q < 0:
                return False
            if self.k[q] == "const":
                return True
            if self.k[q] not in COPIES:
                return False
            q = self.s[q]
        return False

    def counted(self, e):
        if self.k[e] != "aug" or any(q >= 0 and i and not self.constant(q) for i, q in enumerate(self.p[e])):
            return None
        own, q = self.node(e).id, self.p[e][0]
        while q >= 0:
            if self.k[q] in ("kept", "now", "sub", "attr") and self.s[q] >= 0:
                q = self.s[q]
            elif self.node(q).id == own and self.k[q] == "aug":
                q = self.p[q][0]
            else:
                break
        if q >= 0 and self.k[q] != "default" and not self.literal(q) and not self.constant(q):
            return q, 0, INF, 0, -1
        key = next((q for q in self.w[e] or () if q >= 0 and self.k[q] not in ("whole", "mut", "fed")), None)
        if key is not None and not self.constant(key):
            return key, 0, INF, 0, -1
        c = self.c[e]
        if self.condition(c):
            return c, 0, INF, 1, e
        if c >= 0 and self.k[c] == "iter":
            return c, 0, INF, 0, -1
        return None

    def condition(self, e):
        if e < 0 or self.x[e].__class__ is dict and "inner" in self.x[e]:  # what is inside it matters, and not this
            return False
        if self.k[e] in ("caught", "end"):
            return True
        if self.k[e] != "test":
            return False
        nd, q = self.node(e), self.p[e][0]
        if nd.kind == "if" and self.asserts(e):  # of what pytest makes, only the last test says anything, and only if it held
            return self.text(e) == "False" and nd.ch and self.nodes[nd.ch[0]].label == "not "
        return not (q >= 0 and self.k[q] == "const")

    def past(self, c):
        """Whether a test led past a place where the program may have jumped away, and not for certain."""
        return self.x[c].__class__ is dict and "past" in self.x[c]

    def asserts(self, c):
        """Whether a test is that of an assert, or of the `if not ...: raise` that pytest makes of one."""
        nd = self.node(c)
        return nd.kind == "assert" or nd.kind == "if" and ASSERT.match(self.source(nd)) is not None

    def stops(self, c):
        """Whether c kept something from being changed: a test, or a loop that had nothing to go through."""
        return self.k[c] == "test" and self.condition(c) or self.k[c] == "end" and self.text(c) == "0"

    def blank(self, e):
        """Whether an event is a literal, or something empty and new, which says as little."""
        k, p = self.k[e], self.p[e]
        if k == "const" or k in ("list", "dict", "set", "tuple") and self.s[e] < 0 and not any(q >= 0 for q in p):
            return True
        return k == "call" and self.node(e).label in EMPTY and self.s[e] < 0 and all(q < 0 or self.k[q] in ("def", "import") for q in p[1:])

    def over(self, e, q):
        """The condition over a literal q that got into e by way of a call or a container, and what it decided about."""
        d = via = -1
        if self.k[e] == "param":
            d = self.c[e]
        elif q not in self.p[e] or self.k[e] == "set":
            for o in [*(self.w[e] or [])[:1], *self.p[e]]:
                via = -1
                for _ in range(60):
                    if o < 0:
                        break
                    if self.k[o] in ("ifexp", "bool"):
                        via = self.picker(o)
                    if self.k[o] in ("tuple", "list", "dict") and (q in self.p[o] or q in (self.e[o] or ())):
                        d = o
                        break
                    o = self.s[o]
                if d >= 0:
                    break
        if d < 0:
            return -1, -1
        if via >= 0:  # return a, b if c else (None, None)
            return via, -1
        if self.k[d] != "called" and self.c[d] >= 0 and self.k[self.c[d]] == "called" and self.n[self.c[d]] == self.n[d]:
            d = self.c[d]  # the *args of a call
        c = self.c[d]
        return (c, d) if self.condition(c) and not self.asserts(c) else (-1, -1)

    def again(self, z):
        """Whether the statement that did not change something here had changed it before."""
        at = lambda nd: (nd.file, nd.l0, nd.c0)
        q = self.base.get(z, self.s[z])
        for _ in range(1000):
            if q < 0:
                break
            if self.k[q] == "now" and self.w[q] and self.w[q][0] >= 0:
                q = self.w[q][0]
            if self.k[q] not in ("kept", "now"):
                return at(self.nodes[self.node(q).stmt]) == at(self.node(z))
            q = self.s[q]
        return False

    def path(self, e, a=0, b=INF, most=400):
        """[(event, a, b, made here, how it was reached, only carried along, what the condition is of)]

        How: 0 as a cause, 1 as a condition, 2 as a condition that left things as they were.
        """
        out, been = [], set()
        cur = (e, a, b, 0, -1)
        guard, left, of, weak = -1, False, -1, False
        by = -1
        while cur and len(out) < most:
            e, a, b, because, whose = cur
            if self.k[e] == "kept" and (self.node(e).op or self.p[e]):  # about something in it, and not about itself
                cur = (self.s[e], a, b, because, whose)
                continue
            came = out[-1][0] if out else -1
            if (e, a) in been:
                break
            been.add((e, a))
            k = self.k[e]
            if k == "kept":
                again = self.node(e).kind == "after"  # that a loop was over, or left, is the least of reasons
                if (not left or weak) and self.stops(self.c[e]):
                    guard, left, of, weak = self.c[e], True, e, again
            elif k != "iter" and not self.blank(e) and not (left and k in COPIES) and not (k == "param" and self.by_default(e)):
                guard = self.c[e] if self.condition(self.c[e]) and not self.asserts(self.c[e]) else -1
                left, of = False, e
            n = self.back(e, a, b)
            literal = n and self.literal(n[0])
            asked = self.x[e].__class__ is dict and "absent" in self.x[e]
            if literal and (asked or self.sieve(e)[0]) or n and asked and self.blank(n[0]):  # it was the default
                to = self.onward(e, came)
                if to is not None:
                    out.append((e, a, b, True, because, False, whose))
                    cur = to
                    continue
            by = self.picker(e) if literal else -1
            if by >= 0:
                out.append((e, a, b, True, because, False, whose))
                cur = (by, 0, INF, 0, -1)
                continue
            if n:
                carried = self.parts(e) is not None and (
                    k == "aug" and n[0] == self.p[e][0] or k == "op" and self.same_loop(e, n[0])
                )
                out.append((e, a, b, False, because, carried, whose))
                for z in self.passed(e, n[0]):
                    out.append((z, 0, INF, False, 0, False, -1))
                    c, self.base[z] = self.c[z], n[0]
                    if (not left or weak) and self.stops(c):
                        guard, left, of = c, True, z
                        weak = self.node(z).kind == "after"
                if guard < 0 and self.blank(n[0]):
                    guard, of = self.over(e, n[0])
                    left = False
                cur = (*n, 0, -1)
                continue
            out.append((e, a, b, True, because, False, whose))
            if k == "input":
                break
            cur = self.onward(e, came)
            if cur is not None and self.k[cur[0]] == "mut":  # what could have changed it since
                for z in [z for q in self.p[e] for z in self.since(q, cur[0])]:
                    self.base[z] = cur[0]
                    out.append((z, 0, INF, False, 0, False, -1))
            if cur is None and not left and self.blank(e):
                q = self.idle(out, e)
                if q >= 0:
                    cur, guard = (q, 0, INF, 0, -1), -1
            if cur is None and guard >= 0:
                cur = (guard, 0, INF, 0 if of < 0 else 2 if left else 1, of)
                guard, left = -1, False
        return out

    def idle(self, path, e):
        """The last time that something was to be added to e, an empty container, and there was nothing to add. Or -1."""
        for p in path:
            for q in self.w[p[0]] or ():
                r = q
                while r >= 0 and self.k[r] == "idle":
                    r = self.w[r][0] if self.w[r] else -1
                if r == e and q != e:
                    return q
        return -1

    def idles(self, q):
        """How often that line had nothing to add."""
        n, at = 0, self.n[q]
        while q >= 0 and self.k[q] == "idle":
            n += self.n[q] == at
            q = self.w[q][0] if self.w[q] else -1
        return n

    def since(self, q, m):
        """The notes that a container could have been changed after m, latest first."""
        out = []
        while q > m and (self.k[q] in COPIES or self.k[q] == "attr"):
            if self.k[q] == "kept" and not self.node(q).op and not self.p[q]:
                out.append(q)
            q = self.s[q]
        return out

    def passed(self, e, since):
        """For d["key"]: the notes that this item could have been set after `since`, latest first."""
        p = self.p[e]
        if self.k[e] != "sub" and not (self.k[e] == "call" and self.node(e).label == "get") or len(p) < 2 or p[1] < 0:
            return []
        key, q, out = f"{'s' if self.t[p[1]] == 1 else 'i'}:{self.text(p[1])}", p[0], []
        while q > since and (self.k[q] in COPIES or self.k[q] == "attr"):
            if self.k[q] == "kept" and (self.node(q).op == key or self.p[q] and self.p[q][0] >= 0 and self.v[self.p[q][0]] == self.v[p[1]]):
                out.append(q)
            q = self.s[q]
        return out

    def runs(self, steps):
        out, i = [], 0
        while i < len(steps):
            seen, j = set(), i
            while j < len(steps) and steps[j]["kind"] != "input" and (steps[j]["stmt"] in seen or len(seen) < 5):
                seen.add(steps[j]["stmt"])
                j += 1
            while j > i and sum(s["stmt"] == steps[j - 1]["stmt"] for s in steps[i:j]) < 2:
                j -= 1
            a = i
            while a < j and sum(s["stmt"] == steps[a]["stmt"] for s in steps[a:j]) < 2:
                a += 1
            kinds = len({s["stmt"] for s in steps[a:j]})
            if j - a >= 8 and j - a >= 4 * kinds:
                out.append((a, j - 1))
                i = j
            else:
                i += 1
        return out

    def main(self, e):
        c = self.c[e]
        if self.k[e] == "set" and c >= 0 and self.k[c] == "iter" and self.node(c).id == self.node(e).stmt:
            return c
        if self.k[e] == "mut" and self.p[e] and self.p[e][0] >= 0 and self.k[self.p[e][0]] == "set" and self.n[self.p[e][0]] == self.n[e]:
            return self.p[e][0]
        if self.k[e] == "exc" and self.node(e).kind in ("raise", "assert") and self.s[e] >= 0:
            return self.s[e]
        if self.k[e] == "put" and self.s[e] >= 0 and self.n[self.s[e]] == self.n[e]:
            return self.s[e]
        return e

    def turn(self, e):
        """What the statement of e hung on when it ran, such as the round of a loop. It tells one run from another."""
        st, c = self.node(e).stmt, self.c[e]
        for _ in range(50):
            if c < 0 or self.node(c).stmt != st:
                break
            c = self.c[c]
        return c

    def steps(self, path):
        out, kept, held, later, came = [], [], [], False, -1
        for i, p in enumerate(path):
            e, because = p[0], p[4]
            k, nd = self.k[e], self.node(e)
            last = out[-1] if out else None
            if p[5]:
                kept, held, later = [], [], True  # it was changed again after what comes next
                continue
            if last and (k == "now" or k == "shape" and nd.stmt != last["stmt"]):
                continue
            if k == "twin" and self.x[e].__class__ is dict and "lent" in self.x[e]:  # somebody made a copy of this one
                continue
            if k == "param" and nd.label == "self":
                continue
            if k == "kept":
                c = self.c[e]
                if not later and (self.text(c) == "0" if self.k[c] == "end" else nd.kind != "after" or self.k[c] == "test" and self.node(c).kind != "while"):
                    kept.append(e)
                if not later:
                    held.append(e)
                continue
            if k != "input" and not nd.l0:
                if last:
                    last["path"].append(p)
                continue
            if k != "input" and not because and last and last["kind"] == "code" and last["stmt"] == nd.stmt:
                if k != "param" and self.inside(last, e):
                    last["path"].append(p)
                    continue
                if k == "set" and nd.id == nd.stmt and self.node(last["root"]).kind == "target" and e in self.p[last["root"]]:  # all of a, b = x
                    last["root"] = e
                    last["path"].append(p)
                    continue
            if last and last["kind"] == "param" and self.by_default(last["path"][0][0]) and self.plain_default(e):
                last["path"].append(p)  # which has been said
                continue
            kind = "input" if k == "input" else "param" if k in ("param", "given") else "code"
            came = path[i - 1][0] if i else -1
            out.append({"kind": kind, "stmt": nd.stmt, "root": self.main(e), "path": [p], "because": because, "of": p[6], "kept": kept, "held": held, "came": came})
            kept, held, later = [], [], False
        return out

    def by_default(self, e):
        return self.x[e].__class__ is dict and ("default" in self.x[e] or "rest" in self.x[e])

    def plain_default(self, e):
        return self.k[e] in ("const", "alias") or self.constant(e) or self.k[e] in ("list", "dict", "set", "tuple") and not self.p[e]

    def inside(self, step, q):
        nq = self.node(q)
        if step["root"] == q or nq.label.startswith("@py"):  # pytest makes several statements of an assert
            return True
        if self.k[q] in WHOLE and nq.stmt == nq.id:
            return False
        a, b = self.turn(step["root"]), self.turn(q)
        if a >= 0 and b >= 0 and a != b and self.k[q] != "iter":  # a, b = b, a + b in the round before
            return False
        return self.k[q] == "str" or not any(self.n[p[0]] == nq.id and self.k[p[0]] == self.k[q] for p in step["path"])

    # -- words

    def between(self, lines, a, b):
        (l0, c0), (l1, c1) = a, b
        if l0 == l1:
            return lines[l0 - 1][c0:c1]
        return "\n".join([lines[l0 - 1][c0:], *lines[l0 : l1 - 1], lines[l1 - 1][:c1]])

    def source(self, nd):
        return self.between(self.lines[nd.file], (nd.l0, nd.c0), (nd.l1, nd.c1)) if nd.l0 else ""

    def aligned(self, e):
        nd, k = self.node(e), self.k[e]
        if k == "bool":
            return True
        if len(self.p[e]) != len(nd.ch) or k == "print" and self.p[e] and self.p[e][0] >= 0:  # the latter by a csv.writer
            return False
        if k in ("op", "bool", "fstring", "format", "exc"):
            return True
        return ALIGNED.get(k) == nd.kind or (k == "test" and nd.kind != "case")

    def pieces(self, e, walked=None):
        """The source of e's node with its operands' values filled in: [text or (event, text)].

        What was written out in full on the way is added to `walked`.
        """
        out = []
        walked = set() if walked is None else walked
        lines = self.lines[self.node(e).file]

        def put(t):
            if t:
                if out and out[-1].__class__ is str:
                    out[-1] += t
                else:
                    out.append(t)

        def walk(q, depth, name=False):
            """With `name`, what is changed is shown by its name and not by its value, but its index is filled in."""
            nd = self.node(q)
            walked.add(q)
            kids = []
            if self.aligned(q):
                for c, r in zip(nd.ch, self.p[q]):
                    if self.nodes[c].l0:
                        kids.append((self.nodes[c], r, c))
            old = self.x[q].__class__ is dict and "stale" in self.x[q]  # it had changed since it got its name
            named = kids[0][2] if (name or old) and kids else kids[1][2] if self.k[q] == "set" and len(kids) > 1 else -1
            kids.sort(key=lambda x: (x[0].l0, x[0].c0))
            at = (nd.l0, nd.c0)
            for cn, r, c in kids:
                if (cn.l0, cn.c0) < at:
                    continue
                before = self.between(lines, at, (cn.l0, cn.c0))
                put(before)
                star = None
                if cn.kind == "star" and cn.ch:
                    star, cn = cn, self.nodes[cn.ch[0]]
                    put(self.between(lines, (star.l0, star.c0), (cn.l0, cn.c0)))
                first = nd.kind == "op" and (nd.label == "**" and c == nd.ch[0] or nd.label == "-" and len(nd.ch) == 1)
                minus = first and r >= 0 and self.text(r).startswith("-") and not before.endswith("(")
                if minus:
                    put("(")
                if c == named:
                    if r >= 0 and self.k[r] == "sub" and self.n[r] == cn.id and self.aligned(r) and depth < 6:
                        walk(r, depth + 1, True)
                    else:
                        put(self.source(cn))
                elif r < 0 or self.k[r] in ("const", "def", "import", "gen") and not (self.n[r] == cn.id and self.k[r] in INLINE):
                    put(self.source(cn))
                elif self.n[r] == cn.id and depth < 6 and (self.k[r] in INLINE or nd.kind == "raise"):
                    walk(r, depth + 1)
                elif cn.kind == "genexp" and self.text(r) == "<generator>":
                    put(self.source(cn))
                else:
                    out.append((r, self.show(r, 48)))
                if minus:
                    put(")")
                if star:
                    put(self.between(lines, (cn.l1, cn.c1), (star.l1, star.c1)))
                    cn = star
                at = (cn.l1, cn.c1)
            put(self.between(lines, at, (nd.l1, nd.c1)))

        walk(e, 0)
        if not any(p.__class__ is str and "\n" in p for p in out):
            return out
        held = [""]
        return [flat(p, held) if p.__class__ is str else p for p in out]

    def inner(self, step):
        """What was computed on the way inside a statement, where the statement's own line does not show it."""
        root, out = step["root"], []
        if self.k[root] in ("iter", "exc", "raise"):
            return out
        walked = {root} if self.node(root).kind in ("sub", "attr") else set()
        if not walked:
            self.pieces(root, walked)
        sieved = self.sieved(step)
        if sieved:
            walked.update(self.p[t][0] for t, _, _ in sieved[0])  # that these were False is said already
        for p in step["path"]:
            e = p[0]
            if p[3] and e not in walked and self.k[e] in COMPUTED and self.node(e).l0:
                vals = [q for q in self.pieces(e, walked) if q.__class__ is tuple]
                t = self.text(e)
                if vals and t[:6] != "range(" and not (self.k[e] == "call" and len(vals) == 1 and self.text(vals[0][0]) == t):
                    out.append(e)
        return out[:3]

    def test_words(self, c, where="", mixed=False):
        """How a condition is put. `where` is a place, if it needs to be told. `mixed`: it was not always the same."""
        nd = self.node(c)
        if self.k[c] == "caught":
            return f"{self.show(c, 90)} was caught on line {nd.l0}"
        src = re.sub(r"\s+", " ", self.source(nd))
        if self.k[c] == "end":
            n = self.text(c)
            return f"`{src}`{where} " + ("had nothing to go through" if n == "0" else f"came to its end after {n} round{'s' * (n != '1')}")
        if nd.kind == "assert":
            src = re.sub(r"\s+", " ", self.source(self.nodes[nd.ch[0]]))
            return f"`assert {src}` held{where}"
        if nd.kind == "call":  # filter(), takewhile()
            return f"`{src}` let it through{where}"
        if self.asserts(c):  # pytest's version of one
            return f"`{src}` held{where}"
        if nd.kind == "case":
            return f"`case {src}` matched{where}"
        if nd.kind == "match":
            return f"`match {src}` found no case for it{where}"
        if mixed:
            return f"`{src}` was not true{where}"
        return f"`{src}` {'was' if self.was_bool(c) else 'counted as'} {self.text(c)}{where}"

    def within(self, st, c):
        """Whether a statement is in the loop that c is a round of. What comes after a loop can depend on its last round."""
        loop = self.node(c)
        return loop.kind != "for" or st.l0 == loop.l0 or st.c0 > loop.c0

    def rounds(self, e):
        """[(event, [what was added])] of an accumulation, oldest first, and whether that is all of them."""
        nd, out, cur = self.node(e), [], e
        whole = not (self.d["thin"] or self.d["lost"])
        while cur >= 0:
            k = self.k[cur]
            if k in ("kept", "now") or (k in ("iter", "sub", "attr") and self.s[cur] >= 0 and out):
                cur = self.s[cur]
                continue
            if self.node(cur).id != nd.id or k != "aug":
                return out[::-1], k != "aug" or self.node(cur).label != nd.label  # or another line changed it before
            if self.p[cur][1] < 0:  # not kept
                return out[::-1], whole
            out.append((cur, [self.p[cur][1]]))
            cur = self.p[cur][0]
        return out[::-1], whole

    def find(self, text=None, line=None, col=None):
        """The token where the output says `text`, or at a line and column of the screen.

        Takes the last place whose origin is known. None if the text is not there, False if its origin is not known.
        """
        seen = False
        for oi in self.order:
            name, out = self.outs[oi][:2]
            if line is not None:
                if name != "stdout":
                    continue
                starts = [0] + [m.end() for m in re.finditer("\n", out)]
                if not 0 < line <= len(starts):
                    return None
                a = starts[line - 1]
                b = out.find("\n", a)
                b = len(out) if b < 0 else b
                where = [a + col - 1] if col else range(b - 1, a - 1, -1)
                if a >= b or col and (a + col > b or out[a + col - 1].isspace()):
                    return None
            else:
                i = out.rfind(text)
                if i < 0:
                    continue
                where = range(i, i + len(text))
            def rank(p, t):
                """Prefers what was worked out over what is written in the program, and numbers over words."""
                far = self.fixed(t)
                return 1 if not (out[p].isalnum() or out[p] in "-.") else far + 1 if far else 1000 if NUMBER.match(out[t[0] : t[1]]) else 999

            best, found = 0, None
            seen = True
            while found is None and where:
                for p in where:
                    t = self.token(oi, p) if p < len(out) else None
                    n = rank(p, t) if t else 0
                    if n > best:
                        best, found = n, t
                    if n == 1000 or n and line is not None:
                        break
                i = out.rfind(text, 0, where[0]) if line is None else -1
                where = range(i, i + len(text)) if i >= 0 else ()
            if found:
                return oi, found
        return False if seen else None

    def beside(self, found):
        """What to tell about instead when nothing can be told about what was found: the next piece of that line,
        such as the error after the name of a test. None if there is none."""
        oi, (a, b, *_) = found
        out = self.outs[oi][1]
        end = out.find("\n", a)
        while True:
            t = self.token(oi, a) if a < len(out) else None
            if t and self.steps(self.path(*t[2:])) and (out[t[0] : t[1]] != "assert" or a == found[1][0]):
                return oi, t
            a = max(a + 1, t[1] if t else 0)
            if a >= (end if end >= 0 else len(out)):
                return None

    def fixed(self, t):
        """For a piece of output that is written out in the statement that put the text together: how far away that is."""
        e, a, b = t[2:]
        put, hops = False, 0
        for _ in range(500):
            n = self.back(e, a, b)
            hops += 1
            if n is None:
                own = self.parts(e) and self.k[e] != "print"  # what a function wrote round its arguments
                return hops if self.k[e] == "const" and put or own else 0
            put = self.parts(e) is not None
            e, a, b = n
        return 0

    def tell(self, found, color=False, most=30):
        """The whole answer as text."""
        oi, (a, b, e, ea, eb) = found
        paint = (lambda s, c: f"\x1b[{c}m{s}\x1b[0m") if color else (lambda s, c: s)
        name, out = self.outs[oi][:2]
        n = out.count("\n", 0, a) + 1
        screen = {"stdout": "the output", "error": "the traceback", "stderr": "the errors"}.get(name, name)
        said = paint(out[a:b], "30;43")
        res = [f"How come {said}? (line {n} of {screen})", ""]
        many = sum(1 for f in self.d["files"] if f["text"]) > 1
        steps = self.steps(self.path(e, ea, eb))
        fold = {}
        for x, y in self.runs(steps):
            lines = sorted({self.node(s["root"]).l0 for s in steps[x + 2 : y]})
            what = "line" if len(lines) == 1 else "lines"
            fold[x + 2] = (y, f"… {y - x - 2} more steps round {what} {', '.join(map(str, lines))} …")
        at = lambda nd: f"{self.d['files'][nd.file]['name']}:{nd.l0}" if many else f"line {nd.l0}"
        shown = upto = i = 0
        told = set()
        for i, s in enumerate(steps, 1):
            if i <= upto:
                continue
            if shown >= most:
                break
            if i - 1 in fold:
                upto, text = fold[i - 1]
                res.append(f"     {text}")
                continue
            shown += 1
            head = f"{i:>3}  "
            pad = "     "
            e0, x, y = s["path"][0][:3]
            if s["kind"] == "input":
                src, p, q = self.x[e0]["in"]
                sname, text = self.d["sources"][src]["name"], self.d["sources"][src]["text"]
                if p < 0:
                    res += [f"{head}read from {sname}: {self.show(e0)}"]
                    continue
                p, q = p + x, min(q, p + y)
                p, q = int(p), int(q)
                l = text.count("\n", 0, p)
                la = text.rfind("\n", 0, p) + 1
                lb = text.find("\n", p)
                lb = len(text) if lb < 0 else lb
                q = min(q, lb)
                lo, hi = max(la, p - 40), min(lb, q + 40)
                res += [
                    f"{head}{sname}:{l + 1}:{p - la + 1}",
                    f"{pad}{'…' if lo > la else ''}{text[lo:p]}{paint(text[p:q], '30;46') if color else '«' + text[p:q] + '»'}{text[q:hi]}{'…' if hi < lb else ''}",
                ]
                continue
            nd = self.node(s["root"])
            st = self.nodes[nd.stmt]
            place = at(nd)
            rnd = ""
            for c in self.under(s["root"]):
                if self.k[c] == "called":
                    break
                if self.k[c] == "iter" and self.x[c].__class__ is dict and self.within(st, c):
                    if self.node(c).l0 != nd.l0:
                        rnd = f", round {self.x[c]['i'] + 1} of the loop on line {self.node(c).l0}"
                    break
            if self.k[s["root"]] == "iter" and self.x[s["root"]].__class__ is dict:
                rnd = f", round {self.x[s['root']]['i'] + 1}"
            if s["because"]:
                of = self.node(self.main(s["of"])) if s["of"] >= 0 else None
                n = 1
                if s["because"] == 2:
                    n = self.often(steps[:i], s)
                    kept = self.node(s["of"])
                    if kept.kind != "after" or nd.kind == "while" or self.k[e0] == "end":
                        why = f"{at(kept)} did not change it{' again' if self.again(s['of']) else ''}, because "
                    else:
                        why = "the loop was left there, because "
                elif s["because"] == 3:
                    why = "it was left out there, because "
                elif s["of"] >= 0 and self.k[s["of"]] == "end":
                    n = self.times(e0)
                    why = "nothing ended it early, because "
                elif s["of"] >= 0 and self.k[s["of"]] == "fell":
                    n = self.times(e0)
                    why = "it came that far because "
                elif self.past(e0):
                    why = f"{at(of)} could have been skipped, but " if of else "that could have been skipped, but "
                elif nd.kind in ("test", "call"):
                    why = "it came that far because " if i > 1 and self.sieved(steps[i - 2]) else "it was picked because "
                else:
                    why = f"{at(of)} ran because " if of else "that ran because "
                where = f" on {at(nd)}" if of and ((nd.l0, nd.file) != (of.l0, of.file) or s["because"] == 3) and self.k[e0] != "caught" else ""
                res.append(f"{head}{paint(why + self.test_words(e0, where) + (f', {n} times' if n > 1 else ''), '35')}")
                filled = self.filled(s["root"], paint) if self.k[e0] == "test" else None
                if filled and not (self.text(self.p[e0][0]) == filled if self.p[e0][0] >= 0 and self.was_bool(e0) else False):
                    res.append(f"{pad}{filled}")
                res += [pad + said for x in s["path"] for said in self.missing(x[0], paint)]
                z = self.broke(steps[: i - 1], s)
                if z >= 0:
                    res.append(f"{pad}{paint('after that the loop was left, because ' + self.test_words(z, ' on ' + at(self.node(z))), '35')}")
                continue
            code = self.brief(st)
            if s["kind"] == "param":
                call = self.c[e0]
                call = at(self.node(call)) if call >= 0 and self.node(call).l0 else ""
                value = f"{nd.label} = {paint(self.show(e0), '33')}"
                if self.by_default(e0) and "rest" in self.x[e0]:
                    res.append(f"{head}{place}: {value}, because " + (f"the call on {call} gives nothing more" if call else "nothing more was given"))
                elif self.by_default(e0):
                    res.append(f"{head}{place}: {value} by default" + (f", because the call on {call} does not give it" if call else ""))
                else:
                    res.append(f"{head}{place}: given as {value}" + (f" by the call on {call}" if call else ""))
                continue
            res.append(f"{head}{place}{rnd}: {paint(code, '1')}")
            if self.k[e0] == "fell":
                res.append(f"{pad}{nd.label}() came to its end without returning anything")
            elif self.k[e0] == "idle":
                n = self.idles(e0)
                res.append(f"{pad}there was nothing to add" + (f", {n} times" if n > 1 else ""))
            elif self.k[s["root"]] == "iter" or self.k[e0] == "iter":
                res.append(f"{pad}{self.node(e0).label or nd.label} = {paint(self.show(e0), '33')}")
            elif self.k[s["root"]] == "raise":
                filled = self.filled(s["root"], paint)
                if filled and filled != code:
                    res.append(f"{pad}{filled}")
            elif self.k[e0] == "str" and self.p[e0] and self.p[e0][0] >= 0 and self.k[self.p[e0][0]] == "exc" and nd.kind in ("sub", "attr", "call", "op"):
                x = self.p[e0][0]  # its message, as a test runner shows it
                res.append(f"{pad}{self.filled(x, paint) or self.source(nd)} raised {paint(self.said(x), '35')}")
            elif self.k[e0] == "exc":
                what = self.filled(s["root"] if nd.kind == "assert" else e0, paint) or self.source(nd)
                again = i > 1 and steps[i - 2]["because"]  # it was just said what was caught
                if not (again and what == code):
                    res.append(f"{pad}{what}" + ("" if again else f" raised {paint(self.said(e0), '35')}"))
            else:
                filled = self.filled(s["root"], paint)
                gave = nd.kind in ("sub", "attr") and self.k[e0] not in ("mut", "put") or nd.id != nd.stmt and self.k[s["root"]] == "call"
                if gave and self.source(nd) != self.show(e0):
                    res.append(f"{pad}{flat(self.source(nd))} gave {paint(self.show(e0), '33')}")
                elif filled and filled != code:
                    res.append(f"{pad}{filled}")
            sieved = self.sieved(s)
            if sieved:
                these, more = sieved
                said = "nothing more" if more else "nothing"
                on = lambda t: "" if self.node(t).l0 == nd.l0 else f" on {at(self.node(t))}"
                t, n, _ = these[0]
                if self.node(t).kind == "call":  # filter() and the like
                    said += f" got through: `{flat(self.source(self.node(t)))}`{on(t)} kept {f'all {n}' if n > 1 else 'it'} out"
                else:
                    said += " got through, because " + " and ".join(
                        self.test_words(t, on(t), mixed) + (f", {n} times" if n > 1 else "") for t, n, mixed in these
                    )
                res.append(f"{pad}{paint(said, '35')}")
            nothing = False
            for j, x in enumerate(s["path"]):
                res += [pad + said for said in self.missing(x[0], paint)]
                new = self.s[x[0]] if self.k[x[0]] == "sub" else -1
                if new >= 0 and self.k[new] == "default" and self.n[new] == self.n[x[0]] and self.p[x[0]][1] >= 0:  # defaultdict
                    res.append(f"{pad}there was no {paint(self.show(self.p[x[0]][1]), '33')} in it, so that was made")
                used = self.used(x[0], s["path"][j - 1][0] if j else s["came"])
                comp = self.k[x[0]] in COMPS and self.empty(x[0]) and used < 0
                if not sieved and not nothing and (comp or self.x[x[0]].__class__ is dict and self.x[x[0]].get("el") == []):
                    res.append(f"{pad}there was nothing to go through")
                    nothing = True
                if used >= 0:
                    res.append(f"{pad}{paint(f'it was used up by then: {at(self.node(used))} had gone through all of it', '35')}")
            for how, q, who in self.origins(s, told):
                if i < len(steps) and not steps[i]["because"] and steps[i]["stmt"] == self.node(q).stmt:  # that comes next
                    continue
                res.append(f"{pad}{paint(self.origin_words(how, q, who, at), '35')}")
            mut = next((x[0] for x in s["path"] if self.k[x[0]] == "mut"), None)
            if mut is not None:
                n, lines = self.fills(mut)
                if n > 1 and not (self.x[mut].__class__ is dict and "bytes" in self.x[mut]):
                    where = ", ".join(map(str, sorted(lines)))
                    what = "changes to it" if self.x[mut].__class__ is dict else "changes of its size"
                    res.append(f"{pad}the last of {n} {what} by then, on line{'s' * (len(lines) > 1)} {where}")
            written = {x[0]: q for x in s["path"] if (q := self.written(x[0], x[3])) >= 0}
            for q in [*(inner := self.inner(s)), *(q for q in written if q not in inner)]:
                if q in written:
                    there = self.node(written[q])
                    res.append(f"{pad}{paint(self.show(written[q]), '33')} is written on {at(there)}: {self.brief(self.nodes[there.stmt])}")
                else:
                    res.append(f"{pad}{self.filled(q, paint)} gave {paint(self.show(q), '33')}")
            part = self.excerpt(s)
            if part:
                res.append(f"{pad}{part[0]}{paint(part[1], '30;46') if color else '«' + part[1] + '»'}{part[2]}")
            seen, tests = set(), set()
            for q in s["kept"] if not any(z["because"] == 2 and z["of"] in s["kept"] for z in steps[i:]) else ():
                g = self.c[q]
                if self.node(q).kind == "after" and self.k[g] == "test":
                    w = "the loop was left after this, because " + self.test_words(g, " on " + at(self.node(g)))
                else:
                    w = f"{at(self.node(q))} could have changed it after this, but {self.test_words(g)}"
                if w not in seen and g not in tests and len(seen) < 3:
                    seen.add(w)
                    tests.add(g)
                    n = sum(1 for z in s["kept"] if self.n[z] == self.n[q] and self.alike(self.c[z], g))
                    res.append(f"{pad}{paint(w + (f', {n} times' if n > 1 else ''), '35')}")
            aug = next((p[0] for p in s["path"] if self.k[p[0]] == "aug"), None)
            if aug is not None and self.n[aug] not in told:
                told.add(self.n[aug])
                rs, complete = self.rounds(aug)
                if len(rs) > 1:
                    vals = [", ".join(self.show(q, 24) for q in own) for _, own in rs]
                    if len(vals) > 12:
                        vals = vals[:6] + [f"… {len(vals) - 11} more …"] + vals[-5:]
                    vals = [v if v[0] == "…" else f"{self.node(aug).op}= {v}" for v in vals]
                    res.append(f"{pad}{'' if complete else 'the last '}{len(rs)} times: {'  '.join(vals)}")
            picked = self.filter(s)
            for c in self.under(s["root"]):
                if self.k[c] == "called":
                    break
                own = self.node(c).l0 == st.l0 and self.node(c).c0 == st.c0  # an assert that pytest took apart
                if self.condition(c) and not own and (picked < 0 or self.n[c] != self.n[picked]) and not any(z["because"] and z["path"][0][0] == c for z in steps):
                    how = "could have been skipped, but " if self.past(c) else "only because "
                    res.append(f"{pad}{paint(how + self.test_words(c), '35')}")
                    break
            c = picked
            if c >= 0 and not any(z["because"] and z["path"][0][0] == c for z in steps):
                res.append(f"{pad}{paint('picked because ' + self.test_words(c), '35')}")
        else:
            i += 1
        if i <= len(steps):
            res.append(f"     … and {len(steps) - i + 1} more steps")
        else:
            end = self.ending(steps)
            if end:
                res += ["", f"     {end}"]
        return "\n".join(r.replace("\n", "\n     ") for r in res)

    def missing(self, e, paint):
        """That something was not found where it was looked for, if e is about that."""
        if self.x[e].__class__ is not dict or "absent" not in self.x[e] or self.asked(e)[1] < 0:
            return []
        near = self.x[e]["absent"]
        key = paint(self.show(self.asked(e)[1]), "33")
        said = f"it has no {key}" if self.node(e).label == "getattr" else f"there is no {key} in it"
        return [said + (" any more" if "gone" in self.x[e] else "") + (f", but there is {near}" if near != 1 else "")]

    def said(self, e):
        """An error and its message. Of a long one, as pytest makes them, the first line."""
        text = self.show(e, 200)
        return text if "\n" not in text else text[: text.index("\n")] + " …"

    def written(self, e, made):
        """The literal that was picked by a key, where that is written in another statement than e."""
        q = self.s[e]
        if not made or self.picker(e) < 0 or not self.literal(q):
            return -1
        while self.k[q] != "const":
            q = self.s[q]
        return q if self.node(q).l0 and self.node(q).stmt != self.node(e).stmt else -1

    def often(self, before, step):
        """How often a test kept something from being changed, for a step that says so."""
        held = next((t["held"] for t in reversed(before) if step["of"] in t["held"]), [])
        return len({z for z in held if self.n[z] == self.n[step["of"]] and self.alike(self.c[z], step["path"][0][0])})

    def broke(self, before, step):
        """The test that ended a loop early, after the last chance to change something had been passed over. Or -1."""
        if step["because"] != 2:
            return -1
        of = self.node(step["of"])
        for z in [z for t in before for z in t["held"]]:
            if z == step["of"]:
                break
            nd, c = self.node(z), self.c[z]
            if nd.kind == "after" and nd.l0 == of.l0 and nd.file == of.file and c >= 0 and self.k[c] == "test" and self.node(c).kind != "while" and c != step["path"][0][0]:
                return c
        return -1

    def brief(self, st):
        """The source of a statement on one line."""
        src = self.lines[st.file][st.l0 - 1].strip() if st.kind in ("const", "name") else self.source(st)  # as in a decorator
        code = src.split("\n")[0] + " …" if src.count("\n") > 4 else flat(src)
        return code if len(code) <= 160 else code[:158] + " …"

    def ours(self, e):
        """Whether a call is of a function or class of the program itself."""
        q = self.p[e][0] if self.p[e] else -1
        for _ in range(20):
            if q < 0 or self.k[q] == "def":
                return q >= 0
            q = self.s[q]
        return False

    def opaque(self, e):
        """Whether there is more to a call than the constants it was given."""
        if any(q >= 0 and self.k[q] == "drop" for q in self.w[e] or ()):
            return False  # a generator of the program itself
        if self.node(e).label in PLAIN_CALLS or self.node(e).label[:1] == "_" or self.ours(e):
            return False
        given = [q for q in self.p[e][1:] if q >= 0]
        return not given or not all(self.constant(q) and self.k[q] not in ("def", "import") for q in given)

    def excerpt(self, s):
        """(before, piece, after) where a step ends in something that its statement, cut short, does not show."""
        e, a, b = s["path"][-1][:3]
        if self.k[e] != "const":
            return None
        nd = self.node(e)
        text = self.text(e)
        if self.t[e] != 1 or b == INF or "\n" not in text and len(text) <= 60:
            st = self.nodes[nd.stmt]
            if st.l1 - st.l0 <= 4 or nd.l0 == st.l0 or nd.l0 != nd.l1:
                return None
            text, a, b = self.lines[nd.file][nd.l0 - 1], nd.c0, nd.c1
        a, b = int(a), int(b)
        lo = text.rfind("\n", 0, a) + 1
        hi = text.find("\n", a)
        hi = len(text) if hi < 0 else hi
        b = min(b, hi)
        lo, hi = max(lo, a - 40), min(hi, b + 40)
        if not text[a:b].strip():
            return None
        line, end = text.rfind("\n", 0, a) + 1, text.find("\n", a)
        before = "…" + text[lo:a] if text[line:lo].strip() else text[lo:a].lstrip()
        return before, text[a:b], text[b:hi].rstrip() + ("…" if text[hi : end if end >= 0 else len(text)].strip() else "")

    def filter(self, step):
        """The condition in a comprehension, or the filter(), that a value of this step went through."""
        for p in step["path"]:
            c = self.c[p[0]]
            if self.k[p[0]] in ("put", "yield") and c >= 0 and self.k[c] == "test" and self.node(c).kind in ("test", "call") and self.condition(c):
                return c
        return -1

    def sieved(self, step):
        """The tests that let nothing through, if that is why something in this step came out empty.

        [[test, how often, whether it was also something else that counts as False]], and whether something had
        got through before.
        """
        for p in step["path"]:
            left, more = self.sieve(p[0])
            if left:
                out = []
                for t in reversed(left):
                    if len(out) < 3 and all(self.n[t] != self.n[o[0]] for o in out):
                        same = [r for r in left if self.n[r] == self.n[t]]
                        out.append([t, len(same), not all(self.alike(r, t) for r in same)])
                return out, more
        return None

    def sieve(self, e):
        """The tests that let nothing through, if that is why e is empty, and whether something had got through before."""
        empty = self.empty(e)
        for i, q in enumerate((e, *self.p[e])):
            if q < 0:
                continue
            if self.k[q] in COMPS:
                left = [r for r in self.w[q] or () if r >= 0 and self.k[r] == "test"] if self.empty(q) else []
                if left:
                    return left, False
                continue
            for _ in range(20 if empty else 0):
                d = next((r for r in self.w[q] or () if r >= 0 and self.k[r] == "drop"), -1)
                if d >= 0:
                    left = self.p[d]
                    more = -1 in left
                    if more:
                        left = left[len(left) - left[::-1].index(-1) :]
                    left = [r for r in left if self.k[r] == "test"]
                    if left:
                        return left, more
                if d >= 0 or not i or self.k[q] not in COPIES or self.s[q] < 0:
                    break
                q = self.s[q]
        return [], False

    def empty(self, e):
        """Whether nothing is in it, or it is what was asked for in case there is nothing."""
        x, t = self.x[e], self.text(e)
        if self.k[e] == "idle" or x.__class__ is dict and x.get("el") == []:
            return True
        if self.k[e] == "call" and self.node(e).label in ("next", "max", "min") and self.s[e] >= 0:
            return self.s[e] in self.p[e][2:]
        return t == "" if self.t[e] == 1 else t in ("[]", "()", "{}", "set()", "frozenset()", "deque([])")

    def origins(self, step, told):
        """Where the object came from that a value was read from: who sorted, picked or shared it. [(how, event, source)]"""
        out = []
        on = [p[0] for p in step["path"]]
        whole = lambda q: self.w[q][0] if self.k[q] == "set" and self.w[q] and self.w[q][0] >= 0 else q  # for a, b in x
        beside = [whole(q) for e in on for q in self.p[e] if q >= 0 and q not in on]  # of these only what is shared
        for e in on:  # what was changed there, and is in several places
            nd = self.node(e)
            k = self.k[e]
            if k == "put" and nd.ch:
                them, ch = self.w[e] or (), nd.ch[0]
            elif k in ("set", "aug") and len(self.p[e]) > 1 and len(nd.ch) > 1:
                them, ch = [self.twin(self.p[e][1])] if k == "set" else [], nd.ch[1]
            elif k == "op" and nd.label in ("is", "is not"):
                them, ch = [self.twin(q) for q in self.p[e]], nd.ch[0]
            else:
                continue
            t = next((q for q in them if q >= 0 and self.shares(q)), -1)
            if t >= 0 and ("origin", t) not in told and self.source(self.nodes[ch]) not in ("self", "cls"):
                told.add(("origin", t))
                how = "alias" if self.k[t] == "alias" else "twin" if self.k[t] == "twin" else "class"
                out.append((how, t, re.sub(r"\s+", " ", self.source(self.nodes[ch]))))
        for e in on + beside:
            k = self.k[e]
            if k not in ("sub", "attr", "call", "iter") or (k == "call" and e in beside):
                continue
            moved = next((q for q in self.w[e] or () if q >= 0 and self.k[q] == "mut"), None) if k == "sub" and self.s[e] >= 0 else None
            if moved is not None and e not in beside and ("origin", moved) not in told:
                told.add(("origin", moved))
                out.append(("moved", moved, re.sub(r"\s+", " ", self.source(self.node(e)))))
            for i, q in enumerate(self.p[e]):
                if i and k != "call" or not i and k == "call" or i >= len(self.node(e).ch):
                    continue
                who = self.nodes[self.node(e).ch[i]]
                for _ in range(4):  # a.b.c: b may always have been there, and a have been picked
                    if q < 0:
                        break
                    how, o = self.origin(q)
                    if how:
                        if self.node(o).stmt == self.node(e).stmt:  # the step shows it
                            break
                        if ("origin", o) not in told and (how == "alias" or k != "call" and e not in beside) and self.source(who) not in ("self", "cls"):
                            told.add(("origin", o))
                            out.append((how, o, re.sub(r"\s+", " ", re.sub(r"\.(items|values|keys)\(\)$", "", self.source(who)))))
                        break
                    if self.k[q] not in ("sub", "attr") or not self.p[q] or not self.node(q).ch:
                        break
                    who = self.nodes[self.node(q).ch[0]]
                    q = self.p[q][0]
        return out[:2]

    def shares(self, q):
        return self.k[q] in ("twin", "alias") or self.x[q].__class__ is dict and "class" in self.x[q]

    def twin(self, q):
        """The event that put this object in several places, if there is one."""
        for _ in range(8):
            if q < 0 or self.shares(q):
                break
            q = self.s[q]
        return q

    def origin(self, q, deep=True):
        there, at = True, None  # whether it is still where sorting put it
        for _ in range(40):
            if q < 0:
                break
            k, nd = self.k[q], self.node(q)
            x = self.x[q] if self.x[q].__class__ is dict else {}
            if k == "alias" or k == "sorted" and there and at in (None, x.get("i")):
                return k, q
            if "elsewhere" in x or k == "put" or k == "set" and len(self.p[q]) > 2:
                there = False
            if k == "iter":
                at = x.get("i")
            if k == "call" and nd.label in CHOOSERS and self.s[q] >= 0:
                return "chosen", q
            if k == "set":
                t = self.s[q]
                if t >= 0 and self.k[t] == "call" and self.node(t).label in CHOOSERS:
                    return "chosen", t
                c = self.c[q]
                if t >= 0 and self.condition(c) and not self.asserts(c) and self.node(c).l0 != self.node(q).l0:
                    return "set", q
                if deep and self.w[q] and self.w[q][0] >= 0:  # a, b = something: how was the something chosen?
                    how, o = self.origin(self.w[q][0], False)
                    if how:
                        return how, o
            if k == "call" and nd.label in ("items", "values", "keys") and self.p[q]:
                q = self.p[q][0]
                if q >= 0 and self.k[q] == "attr" and self.s[q] < 0:
                    break
                continue
            q = self.s[q]
        return "", -1

    def origin_words(self, how, q, who, at):
        nd = self.node(q)
        code = self.brief(self.nodes[nd.stmt])
        if how == "sorted":
            return f"{at(nd)} put {who} there: {code}"
        if how == "twin":
            return f"{who} is in both: {at(nd)} made a copy, but not of what is in it: {code}"
        if how == "class":
            made = self.s[q]
            while made >= 0 and self.k[made] in ("now", "kept", "twin"):
                made = self.s[made]
            place = self.node(made) if made >= 0 else nd
            return f"{who} belongs to the class, and all its objects share it: {at(place)}: {self.brief(self.nodes[place.stmt])}"
        if how == "moved":
            return f"{at(nd)} moved it to {who}: {code}"
        if how == "chosen":
            return f"{at(nd)} chose {who}: {code}"
        if how == "set":
            return f"{at(nd)} set {who}: {code}, because {self.test_words(self.c[q])}"
        if nd.kind == "param":
            return f"{who} is the default on {at(nd)}, which was made once and is shared by all calls"
        return f"{who} is shared: {at(nd)} put the same one in several places: {code}"

    def ending(self, steps):
        """What to say where the trail ends for want of anything recorded."""
        e = steps[-1]["path"][-1][0] if steps and steps[-1]["kind"] != "input" else -1
        if e >= 0 and self.k[e] == "call" and self.opaque(e):
            return f"The trail ends here: howcome does not see inside {self.node(e).label or 'the call'}()."
        return None

    def filled(self, e, paint):
        ps = self.pieces(e)
        if not any(p.__class__ is tuple for p in ps):
            return None
        return "".join(p if p.__class__ is str else paint(p[1], "33") for p in ps)

    def under(self, e, most=12):
        out, c = [], self.c[e]
        while c >= 0 and len(out) < most:
            if not (out and self.n[out[-1]] == self.n[c] and self.k[c] != "called"):
                out.append(c)
            c = self.c[c]
        return out
