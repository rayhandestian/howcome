"""The same answers as the page gives, as text.

This follows viewer/model.js step for step and works on the same packed trace;
tests/test_agree.py checks that the two agree.
"""

import re

COPIES = {"shape", "set", "param", "ret", "iter", "put", "sorted", "kept", "field", "yield", "caught", "default", "await"}
INLINE = {"op", "bool", "format", "fstring", "ifexp", "tuple", "list", "set", "dict", "str"}
WHOLE = {"aug", "set", "ret", "iter", "test"}
ALIGNED = {
    "set": "set", "aug": "aug", "ret": "return", "iter": "for", "call": "call", "print": "call", "put": "call",
    "attr": "attr", "sub": "sub", "slice": "slice", "tuple": "tuple", "list": "list", "dict": "dict", "ifexp": "ifexp",
    "raise": "raise", "assert": "assert", "exc": "call",
}  # fmt: skip
NUMBER = re.compile(r"[-\d.]+$")
NUMBER2 = re.compile(r"-?[\d.]+(e[-+]?\d+)?$")
EDGE = set(" \t\n\r\f\v,;|\"'()[]{}<>")
INF = float("inf")


def zero(text):
    try:
        return float(text) == 0
    except ValueError:
        return False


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
        self.x, self.t, self.v, self.w = c["x"], c["t"], c["v"], c["w"]
        self.k = [d["kinds"][i] for i in c["k"]]
        self.nodes = [Node(i, a) for i, a in enumerate(d["nodes"])]
        self.lines = [f["text"].split("\n") for f in d["files"]]
        self.outs = []
        for o in d["outs"]:
            at, n = [], 0
            for t, _ in o["chunks"]:
                at.append(n)
                n += len(t)
            self.outs.append((o["name"], "".join(t for t, _ in o["chunks"]), at, [e for _, e in o["chunks"]]))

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
            best, most = None, 0
            for s, t, q, o in ps:
                n = min(b, t) - max(a, s)
                if q >= 0 and n > most:
                    most = n
                    best = (q, 0, INF) if o < 0 else (q, o + max(a, s) - s, o + min(b, t) - s)
            return best
        if self.k[e] in ("input", "const"):
            return None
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

    def choice(self, e):
        ops = [(q, i) for i, q in enumerate(self.p[e]) if q >= 0]
        x = self.x[e]
        if x.__class__ is dict and "el" in x:
            ops += [(q, 99) for q in x["el"] if q >= 0]
        if not ops:
            return None

        error = self.text(e) if self.k[e] == "exc" else ""
        blame = error.startswith(("ZeroDivisionError", "KeyError", "IndexError"))

        def score(o):
            q, i = o
            k = self.k[q]
            s = {"const": -8, "def": -20, "import": -20, "argv": -5}.get(k, 0)
            if self.node(e).kind == "aug":
                if i == 0:
                    s -= 4
                elif self.node(e).op == "+" and zero(self.text(q)):
                    s -= 6
            if self.same_loop(e, q):
                s -= 3
            if NUMBER.match(self.text(e)) and NUMBER2.match(self.text(q)):
                s += 2
            if self.k[e] == "call" and i == 0:
                s -= 1
            if i == 1 and blame:
                s += 6
            return s - i * 0.01

        q = max(ops, key=score)[0]
        return None if self.k[q] == "def" else q

    def picker(self, e):
        k, p = self.k[e], self.p[e]
        q = -1
        if k == "sub" and self.parts(e) is not None:
            q = p[1]
        elif k == "ifexp" or k == "bool" and len(p) > 1:
            q = p[0]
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
        if self.k[e] != "aug":
            return None
        for q in self.p[e]:
            if not (q < 0 or self.k[q] in ("const", "default") or self.same_loop(e, q)):
                return None
        key = next((q for q in self.w[e] or () if q >= 0 and self.k[q] not in ("whole", "mut")), None)
        if key is not None and self.k[key] != "const":
            return key, 0, INF, False
        c = self.c[e]
        if self.condition(c):
            return c, 0, INF, 1
        if c >= 0 and self.k[c] == "iter":
            return c, 0, INF, False
        return None

    def condition(self, e):
        return e >= 0 and self.k[e] in ("test", "caught")

    def path(self, e, a=0, b=INF, most=400):
        """[(event, a, b, made here, reached as a condition, only carried along)]"""
        out, been = [], set()
        cur = (e, a, b, False)
        guard, left = -1, False
        while cur and len(out) < most:
            e, a, b, because = cur
            if (e, a) in been:
                break
            been.add((e, a))
            k = self.k[e]
            if k == "kept":
                if not left and self.k[self.c[e]] == "test":
                    guard, left = self.c[e], True
            elif k not in ("const", "iter") and not (left and k in COPIES):
                guard = self.c[e] if self.condition(self.c[e]) else -1
                left = False
            n = self.back(e, a, b)
            by = self.picker(e) if n and self.literal(n[0]) else -1
            if by >= 0:
                out.append((e, a, b, True, because, False))
                cur = (by, 0, INF, False)
                continue
            if n:
                carried = self.parts(e) is not None and (
                    k == "aug" and n[0] == self.p[e][0] or k == "op" and self.same_loop(e, n[0])
                )
                out.append((e, a, b, False, because, carried))
                cur = (*n, False)
                continue
            out.append((e, a, b, True, because, False))
            if k == "input":
                break
            count = self.counted(e)
            q = None if count else self.choice(e)
            if count:
                cur = count
            elif q is not None:
                cur = (q, 0, INF, False)
            elif guard >= 0:
                cur, guard, left = (guard, 0, INF, 2 if left else 1), -1, False
            else:
                cur = None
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
            kinds = len({s["stmt"] for s in steps[i:j]})
            if j - i >= 8 and j - i >= 4 * kinds:
                out.append((i, j - 1))
                i = j
            else:
                i += 1
        return out

    def main(self, e):
        c = self.c[e]
        if self.k[e] == "set" and c >= 0 and self.k[c] == "iter" and self.node(c).id == self.node(e).stmt:
            return c
        if self.k[e] == "put" and self.s[e] >= 0 and self.n[self.s[e]] == self.n[e]:
            return self.s[e]
        return e

    def steps(self, path):
        out, kept = [], []
        for p in path:
            e, because = p[0], p[4]
            k, nd = self.k[e], self.node(e)
            last = out[-1] if out else None
            if p[5]:
                continue
            if k == "kept":
                if self.k[self.c[e]] != "end":
                    kept.append(e)
                continue
            if k != "input" and not nd.l0:
                if last:
                    last["path"].append(p)
                continue
            if k != "input" and not because and last and last["kind"] == "code" and last["stmt"] == nd.stmt:
                if k != "param" and self.inside(last, e):
                    last["path"].append(p)
                    continue
            kind = "input" if k == "input" else "param" if k in ("param", "given") else "code"
            out.append({"kind": kind, "stmt": nd.stmt, "root": self.main(e), "path": [p], "because": because, "kept": kept})
            kept = []
        return out

    def inside(self, step, q):
        prev = step["path"][-1][0]
        nq, np = self.node(q), self.node(prev)
        if self.k[q] in WHOLE and nq.stmt == nq.id:
            return False
        return nq.id != np.id or self.k[q] != self.k[prev] or self.k[q] == "str"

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
        if len(self.p[e]) != len(nd.ch):
            return False
        if k in ("op", "bool", "fstring", "format", "exc"):
            return True
        return ALIGNED.get(k) == nd.kind or (k == "test" and nd.kind != "case")

    def pieces(self, e):
        """The source of e's node with its operands' values filled in: [text or (event, text)]."""
        out = []
        lines = self.lines[self.node(e).file]

        def put(t):
            if t:
                if out and out[-1].__class__ is str:
                    out[-1] += t
                else:
                    out.append(t)

        def walk(q, depth):
            nd = self.node(q)
            kids = []
            if self.aligned(q):
                for c, r in zip(nd.ch, self.p[q]):
                    if self.nodes[c].l0:
                        kids.append((self.nodes[c], r))
            if self.k[q] == "set" and len(kids) > 1:
                kids[1] = (kids[1][0], -1)
            kids.sort(key=lambda x: (x[0].l0, x[0].c0))
            at = (nd.l0, nd.c0)
            for cn, r in kids:
                if (cn.l0, cn.c0) < at:
                    continue
                put(self.between(lines, at, (cn.l0, cn.c0)))
                if r < 0 or self.k[r] in ("const", "def", "import") and not (self.n[r] == cn.id and self.k[r] in INLINE):
                    put(self.source(cn))
                elif self.n[r] == cn.id and depth < 6 and self.k[r] in INLINE:
                    walk(r, depth + 1)
                else:
                    out.append((r, self.show(r, 48)))
                at = (cn.l1, cn.c1)
            put(self.between(lines, at, (nd.l1, nd.c1)))

        walk(e, 0)
        return [re.sub(r"\s*\n\s*", " ", p) if p.__class__ is str else p for p in out]

    def test_words(self, c):
        nd = self.node(c)
        if self.k[c] == "caught":
            return f"{self.show(c, 90)} was caught on line {nd.l0}"
        src = re.sub(r"\s+", " ", self.source(nd))
        if nd.kind == "case":
            return f"`case {src}` matched"
        return f"`{src}` was {self.text(c)}"

    def rounds(self, e):
        """[(event, [what was added])] of an accumulation, oldest first."""
        nd, out, cur = self.node(e), [], e
        while cur >= 0:
            k = self.k[cur]
            if k == "kept" or (k == "iter" and self.s[cur] >= 0):
                cur = self.s[cur]
                continue
            if self.node(cur).id != nd.id or k != "aug":
                break
            out.append((cur, [self.p[cur][1]]))
            cur = self.p[cur][0]
        return out[::-1]

    def find(self, text=None, line=None, col=None):
        """The token where the output says `text` (the last place), or at a line and column of the screen."""
        for oi, (name, out, _, _) in enumerate(self.outs):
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
            else:
                i = out.rfind(text)
                if i < 0:
                    continue
                where = range(i, i + len(text))
            for p in where:
                t = self.token(oi, p) if p < len(out) else None
                if t:
                    return oi, t
        return None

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
        shown = upto = 0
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
            place = f"{self.d['files'][nd.file]['name']}:{nd.l0}" if many else f"line {nd.l0}"
            rnd = ""
            for c in self.under(s["root"]):
                if self.k[c] == "called":
                    break
                if self.k[c] == "iter" and self.x[c].__class__ is dict:
                    if self.node(c).l0 != nd.l0:
                        rnd = f", round {self.x[c]['i'] + 1} of the loop on line {self.node(c).l0}"
                    break
            if self.k[s["root"]] == "iter" and self.x[s["root"]].__class__ is dict:
                rnd = f", round {self.x[s['root']]['i'] + 1}"
            if s["because"]:
                why = "it was left at that because " if s["because"] == 2 else "that ran because "
                res.append(f"{head}{paint(why + self.test_words(e0), '35')}")
                filled = self.filled(s["root"], paint) if self.k[e0] == "test" else None
                if filled:
                    res.append(f"{pad}{filled}")
                continue
            code = re.sub(r"\s*\n\s*", " ", self.source(st))
            code = code if len(code) <= 160 else code[:158] + " …"
            if s["kind"] == "param":
                call = self.c[e0]
                by = f" from the call on line {self.node(call).l0}" if call >= 0 and self.node(call).l0 else ""
                res.append(f"{head}{place}: given as {nd.label} = {paint(self.show(e0), '33')}{by}")
                continue
            res.append(f"{head}{place}{rnd}: {paint(code, '1')}")
            if self.k[s["root"]] == "iter" or self.k[e0] == "iter":
                res.append(f"{pad}{self.node(e0).label or nd.label} = {paint(self.show(e0), '33')}")
            elif self.k[e0] == "exc":
                what = self.filled(e0, paint) or self.source(nd)
                again = i > 1 and steps[i - 2]["because"]  # it was just said what was caught
                res.append(f"{pad}{what}" + ("" if again else f" raised {paint(self.show(e0, 200), '35')}"))
            else:
                filled = self.filled(s["root"], paint)
                gave = nd.kind in ("sub", "attr") or nd.id != nd.stmt and self.k[s["root"]] == "call"
                if gave:
                    res.append(f"{pad}{re.sub(chr(10) + ' *', ' ', self.source(nd))} gave {paint(self.show(e0), '33')}")
                elif filled and filled != code:
                    res.append(f"{pad}{filled}")
            seen = set()
            for q in s["kept"]:
                g = self.c[q]
                w = f"line {self.node(q).l0} could have changed it after this, but {self.test_words(g)}"
                if w not in seen and len(seen) < 3:
                    seen.add(w)
                    n = sum(1 for z in s["kept"] if self.n[z] == self.n[q] and self.n[self.c[z]] == self.n[g])
                    res.append(f"{pad}{paint(w + (f' ({n} times)' if n > 1 else ''), '35')}")
            aug = next((p[0] for p in s["path"] if self.k[p[0]] == "aug"), None)
            if aug is not None:
                rs = self.rounds(aug)
                if len(rs) > 1:
                    vals = [", ".join(self.show(q, 24) for q in own) for _, own in rs]
                    if len(vals) > 12:
                        vals = vals[:6] + [f"… {len(vals) - 11} more …"] + vals[-5:]
                    res.append(f"{pad}{len(rs)} rounds, each {self.node(aug).op}=: {'  '.join(vals)}")
            for c in self.under(s["root"]):
                if self.k[c] == "called":
                    break
                if self.condition(c) and not any(z["because"] and z["path"][0][0] == c for z in steps):
                    res.append(f"{pad}{paint('only because ' + self.test_words(c), '35')}")
                    break
        else:
            i += 1
        if i <= len(steps):
            res.append(f"     … and {len(steps) - i + 1} more steps")
        return "\n".join(res)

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
