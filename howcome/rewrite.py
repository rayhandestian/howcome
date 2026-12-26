"""Rewrites a module so that every value it computes leaves an event behind.

The program's own expressions stay in place and in order. What changes is that
each operation goes through a method of the current *frame* (runtime.Frame),
which does the operation, notes what it was made from, and hands the value back:

    total += price * qty      becomes      total = F.ax(9, total, F.bo(8, price, qty))

8 and 9 are node numbers (nodes.py). The frame keeps a stack of events beside
Python's own stack of values: every rewritten expression leaves exactly one
event on it, and the operation around it takes its operands' events off again.
Names and constants usually need no call at all. Their events are found through
the node's *plan*, which the rewriter works out here.
"""

import ast
import contextlib
import importlib.util
import operator
import sys
import warnings

from .nodes import FILES, FUNCS, NODES, Func, fetcher, new_node
from .scopes import FUNCTIONS, Builder

OPS = {
    ast.Add: ("+", operator.add, operator.iadd),
    ast.Sub: ("-", operator.sub, operator.isub),
    ast.Mult: ("*", operator.mul, operator.imul),
    ast.MatMult: ("@", operator.matmul, operator.imatmul),
    ast.Div: ("/", operator.truediv, operator.itruediv),
    ast.Mod: ("%", operator.mod, operator.imod),
    ast.Pow: ("**", operator.pow, operator.ipow),
    ast.LShift: ("<<", operator.lshift, operator.ilshift),
    ast.RShift: (">>", operator.rshift, operator.irshift),
    ast.BitOr: ("|", operator.or_, operator.ior),
    ast.BitXor: ("^", operator.xor, operator.ixor),
    ast.BitAnd: ("&", operator.and_, operator.iand),
    ast.FloorDiv: ("//", operator.floordiv, operator.ifloordiv),
    ast.Invert: ("~", operator.invert, None),
    ast.Not: ("not ", operator.not_, None),
    ast.UAdd: ("+", operator.pos, None),
    ast.USub: ("-", operator.neg, None),
    ast.Eq: ("==", operator.eq, None),
    ast.NotEq: ("!=", operator.ne, None),
    ast.Lt: ("<", operator.lt, None),
    ast.LtE: ("<=", operator.le, None),
    ast.Gt: (">", operator.gt, None),
    ast.GtE: (">=", operator.ge, None),
    ast.Is: ("is", operator.is_, None),
    ast.IsNot: ("is not", operator.is_not, None),
    ast.In: ("in", lambda a, b: a in b, None),
    ast.NotIn: ("not in", lambda a, b: a not in b, None),
}

# Methods that change the object they are called on.
MUTATORS = frozenset(
    "append extend insert remove pop clear sort reverse add discard update setdefault popitem "
    "appendleft extendleft popleft rotate difference_update intersection_update "
    "symmetric_difference_update write writelines writerow writerows".split()
)

# These look at the calling frame, so they have to stay where they are.
FRAME_READERS = frozenset(("super", "locals", "globals", "vars", "dir", "eval", "exec", "breakpoint"))

GUARDS = {}  # file -> [(first line, last line, node id, what has to happen for these lines to run)]

LOOPS = (ast.For, ast.AsyncFor, ast.While)
TRIES = (ast.Try, ast.TryStar) if sys.version_info >= (3, 11) else (ast.Try,)
HAS_TEMPLATES = hasattr(ast, "TemplateStr")


def is_const(e):
    """Whether e is a literal; -1 counts as one."""
    if isinstance(e, ast.Constant):
        return True
    return (
        isinstance(e, ast.UnaryOp)
        and isinstance(e.op, ast.USub)
        and isinstance(e.operand, ast.Constant)
        and type(e.operand.value) in (int, float, complex)
    )


def const_value(e):
    return e.value if isinstance(e, ast.Constant) else -e.operand.value


def const_event(nid, value):
    return [nid, "const", (), None, value, None, None, 0, None, None]


def is_simple(e):
    return isinstance(e, ast.Name) or is_const(e)


def contains(e, kinds):
    return any(isinstance(n, kinds) for n in ast.walk(e))


def body_walk(stmts, into_loops=True):
    """The statements under stmts that belong to the same scope."""
    todo = list(stmts)
    while todo:
        s = todo.pop()
        yield s
        if isinstance(s, FUNCTIONS + (ast.ClassDef,)):
            continue
        for f in ("body", "orelse", "finalbody"):
            b = getattr(s, f, None)
            if isinstance(b, list) and (into_loops or not isinstance(s, LOOPS)):
                todo.extend(b)
        for h in getattr(s, "handlers", ()):
            todo.extend(h.body)
        for c in getattr(s, "cases", ()):
            todo.extend(c.body)


def escapes(stmts, loop_only=False, raising=True):
    """Whether control can leave these statements early (break, continue, return, raise).

    With loop_only, only what ends the surrounding loop for good counts. Without raising, raise does not:
    what comes after a try statement goes on whether something was raised in it or not.
    """
    if any(isinstance(s, ast.Return) for s in body_walk(stmts)) or raising and raises(stmts):
        return True
    for s in body_walk(stmts, into_loops=False):
        if isinstance(s, ast.Break) or (isinstance(s, ast.Continue) and not loop_only):
            return True
    return False


def raises(stmts):
    """Whether there is a raise in these statements that no except in them is there for."""
    for s in stmts:
        if isinstance(s, ast.Raise):
            return True
        if isinstance(s, FUNCTIONS + (ast.ClassDef,)):
            continue
        inside = [] if isinstance(s, TRIES) and s.handlers else getattr(s, "body", [])
        parts = [inside, getattr(s, "orelse", []), getattr(s, "finalbody", []), *(x.body for x in (*getattr(s, "handlers", ()), *getattr(s, "cases", ())))]
        if any(raises(p) for p in parts):
            return True
    return False


def certain(stmts):
    """Whether control is sure to leave these statements early, so that nothing after them runs."""
    for s in stmts:
        if isinstance(s, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
            return True
        if isinstance(s, ast.If) and certain(s.body) and certain(s.orelse):
            return True
        if isinstance(s, (ast.With, ast.AsyncWith)) and certain(s.body):
            return True
        if isinstance(s, TRIES) and (certain(s.finalbody) or certain(s.body + s.orelse) and all(certain(h.body) for h in s.handlers)):
            return True
        if isinstance(s, ast.While) and isinstance(s.test, ast.Constant) and s.test.value and not escapes(s.body, loop_only=True):
            return True
        if isinstance(s, ast.Match) and takes_all(s.cases[-1].pattern) and all(certain(c.body) for c in s.cases):
            return True
    return False


def inner_ways_out(stmts):
    """Whether one of these statements has others in it, and control can leave early from there."""
    return any(hasattr(s, "body") or isinstance(s, ast.Match) for s in stmts if not isinstance(s, FUNCTIONS + (ast.ClassDef,)) and escapes([s]))


ITERABLE = sys.version_info >= (3, 13)  # what Python blames when iterating fails in a comprehension: this, or all of it
MAY_RAISE = {"ta", "tl", "ts", "sa", "ss", "ss3", "az", "dl", "dk", "da"}  # the others only take notes


def head(at):
    """The first line of a statement. Python counts a call that spans lines as being on the last of them too."""
    if at.end_lineno == at.lineno:
        return at
    return ast.Pass(lineno=at.lineno, col_offset=at.col_offset, end_lineno=at.lineno, end_col_offset=at.col_offset + 1)


def from_name(e, attr):
    """Where Python sees e, a method call or attr itself: from the line on which the attribute's name is."""
    col = attr.end_col_offset - len(attr.attr)
    if attr.end_lineno == e.lineno or col < 0:  # pytest gives all of an assert the position of its start
        return e
    return ast.Pass(lineno=attr.end_lineno, col_offset=col, end_lineno=e.end_lineno, end_col_offset=e.end_col_offset)


def item_key(e):
    """The key in d["key"] or d[0], written so that it can be compared with a value of the trace. For d[name], (name,).
    "?" if it is something else."""
    if isinstance(e, ast.Name):
        return (e.id,)
    v = e.value if isinstance(e, ast.Constant) else None
    return f"s:{v}" if type(v) is str else f"i:{v}" if type(v) is int else "?"


class Rewriter:
    def __init__(self, path, source, tree):
        self.file = len(FILES)
        self.first = len(NODES)
        FILES.append((path, source))
        self.source = source
        self.text_lines = source.split("\n")
        self.lines = None if source.isascii() else [l.encode() for l in self.text_lines]
        self.tree = tree
        self.builder = Builder()
        self.scopes = self.builder.build(tree)
        self.scope = self.scopes[tree]
        self.stmt = 0
        self.depth = 0
        self.later = []
        self.func = None  # innermost function definition node
        self.classes = []
        self.changes_memo = {}
        self.bound = frozenset()  # names that surely have a value at this point
        self.lost = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Del)}
        self.lost |= {n.name for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler)}
        self.truths = {}  # expressions of which only the truth matters: what they decide
        self.guards = GUARDS[self.file] = []
        self.in_iterable = 0  # := may not appear anywhere inside a comprehension's iterable

    # -- helpers ---------------------------------------------------------------

    def col(self, line, col):
        if self.lines is None or line > len(self.lines):
            return col
        return len(self.lines[line - 1][:col].decode("utf-8", "replace"))

    def pos(self, n):
        try:
            return (n.lineno, self.col(n.lineno, n.col_offset), n.end_lineno, self.col(n.end_lineno, n.end_col_offset))
        except (AttributeError, TypeError):
            return (0, 0, 0, 0)

    def node(self, n, kind, label=None, pos=None):
        nd = new_node(self.file, kind, pos or self.pos(n), label)
        if self.stmt:
            nd.stmt = self.stmt
        return nd

    def F(self, method, *args, at):
        """F.method(args...), F being the current frame."""
        f = ast.Attribute(self.name(self.scope.var, at), method, ast.Load())
        c = ast.Call(f, list(args), [])
        if at.end_lineno != at.lineno:
            # For Python, a method call begins on the line of the method's name, and that must stay the first line.
            ast.copy_location(f, at)
            f.end_lineno, f.end_col_offset = at.lineno, at.col_offset + 1
        return self.place(c, at)

    def place(self, new, at):
        for n in ast.walk(new):
            if isinstance(n, (ast.expr, ast.stmt, ast.arg)) and not hasattr(n, "lineno"):
                ast.copy_location(n, at)
        return new

    def name(self, id, at, ctx=None):
        return ast.copy_location(ast.Name(id, ctx or ast.Load()), at)

    def num(self, v, at):
        return ast.copy_location(ast.Constant(v), at)

    def mangle(self, name):
        if name.startswith("__") and not name.endswith("__") and self.classes:
            c = self.classes[-1].lstrip("_")
            if c:
                return f"_{c}{name}"
        return name

    def key(self, name, scope=None):
        """The key of a variable that belongs to the current frame, or None."""
        kind, owner = (scope or self.scope).resolve(name)
        if kind == "c":
            return f"{name}#{owner.id}"
        if kind == "l":
            return name if owner is self.scope.frame else None
        return name if self.scope.frame.kind == "module" else None

    def owner_var(self, name):
        """The frame variable that a name's events live in."""
        kind, owner = self.scope.resolve(name)
        return owner.var if kind == "l" else "__hc0__"

    # -- operands --------------------------------------------------------------

    def static(self, e, later):
        """A plan entry for e if its event can be found without a call, else None."""
        if is_const(e):
            return const_event(self.node(e, "const").id, const_value(e))
        if not isinstance(e, ast.Name) or not isinstance(e.ctx, ast.Load):
            return None
        kind, owner = self.scope.resolve(e.id)
        busy = [x for x in later if not is_simple(x)]
        if any(contains(x, ast.NamedExpr) for x in busy):
            return None
        if kind == "l" and owner is self.scope.frame:
            return None if busy and e.id in owner.shaky else e.id
        if kind == "g":
            return None if busy and e.id in self.builder.global_writes else ("g", e.id)
        return None

    def operands(self, nd, exprs):
        """Rewrites the operands of nd and notes how to find their events."""
        out, plan, ch = [], [], []
        for i, e in enumerate(exprs):
            entry = self.static(e, exprs[i + 1 :])
            if entry is None:
                sub = self.push(e)
                ch.append(self.last)
                out.append(sub)
            else:
                ch.append(entry[0] if type(entry) is list else self.node(e, "name", e.id).id)
                out.append(e)
            plan.append(entry)
        nd.ch = tuple(ch)
        nd.plan = len(plan) if all(p is None for p in plan) else tuple(plan)
        return out

    def push(self, e):
        """Rewrites e so that it leaves one event on the frame's stack."""
        m = getattr(self, "x_" + type(e).__name__, None)
        if m is None:
            nd, r = self.as_it_is(e)
        else:
            nd, r = m(e)
        self.last = nd.id
        return r

    def as_it_is(self, e):
        """An expression that is not rewritten. All that can be told is what variables and constants are in it."""
        nd = self.node(e, "opaque")
        plan = [self.static(x, ()) for x in ast.walk(e) if isinstance(x, (ast.Name, ast.Constant))]
        plan = [p for p in plan if p is not None]
        nd.plan = tuple(plan) or 0
        return nd, self.F("r", self.num(nd.id, e), e, at=e)

    def x_Constant(self, e):
        nd = self.node(e, "const")
        nd.info = const_event(nd.id, const_value(e))
        return nd, self.F("k", self.num(nd.id, e), e, at=e)

    def x_Name(self, e):
        nd = self.node(e, "name", e.id)
        kind, owner = self.scope.resolve(e.id)
        n = self.num(nd.id, e)
        if kind == "g":
            nd.info = e.id
            return nd, self.F("ng", n, e, at=e)
        if kind == "c":
            nd.info = f"{e.id}#{owner.id}"
            return nd, self.F("nc", n, e, at=e)
        nd.info = e.id
        if owner is self.scope.frame:
            return nd, self.F("n", n, e, at=e)
        return nd, self.F("nf", n, e, self.name(owner.var, e), at=e)

    def simple(self, e, kind, label, method, exprs, *extra):
        nd = self.node(e, kind, label)
        args = self.operands(nd, exprs)
        return nd, self.F(method, self.num(nd.id, e), *args, *extra, at=e)

    def x_BinOp(self, e):
        sym, fn, _ = OPS[type(e.op)]
        nd, r = self.simple(e, "op", sym, "bo", [e.left, e.right])
        nd.fn = fn
        return nd, r

    def x_UnaryOp(self, e):
        if is_const(e):
            return self.x_Constant(e)
        sym, fn, _ = OPS[type(e.op)]
        nd = self.node(e, "op", sym)
        nd.fn = fn
        at = e
        if isinstance(e.op, ast.Not):
            self.only_truth(e.operand, self.truths.get(e, e))
            if e in self.truths:
                at = self.blamed(e.operand)
        return nd, self.F("uo", self.num(nd.id, e), *self.operands(nd, [e.operand]), at=at)

    def only_truth(self, e, whose):
        """Notes that of e only the truth is wanted. Python then asks each part of it for its truth once, and nothing more."""
        self.truths[e] = whose
        if isinstance(e, ast.BoolOp):
            for v in e.values:
                self.only_truth(v, whose)
        elif isinstance(e, ast.IfExp):
            self.only_truth(e.body, whose)
            self.only_truth(e.orelse, whose)

    def blamed(self, e):
        """Where Python says that an error happened if e has no truth."""
        return e if sys.version_info >= (3, 12) else self.truths[e]

    def x_Compare(self, e):
        if len(e.ops) == 1:
            sym, fn, _ = OPS[type(e.ops[0])]
            nd, r = self.simple(e, "op", sym, "bo", [e.left, e.comparators[0]])
            nd.fn = fn
            return nd, r
        # a < b < c: every link keeps its right side for the next one.
        nd = self.node(e, "chain")
        nd.info = [OPS[type(o)][1] for o in e.ops]
        nd.label = tuple(OPS[type(o)][0] for o in e.ops)
        ch = []
        links = []
        left = self.push(e.left)
        ch.append(self.last)
        for i, c in enumerate(e.comparators):
            right = self.push(c)
            ch.append(self.last)
            args = [self.num(nd.id, e), self.num(i, e)] + ([left] if i == 0 else []) + [right]
            links.append(self.F("c1" if i == 0 else "c2", *args, at=e))
        nd.ch = tuple(ch)
        both = self.marked(ast.BoolOp(ast.And(), links), e)
        return nd, self.F("cet" if e in self.truths else "ce", self.num(nd.id, e), both, at=e)

    def marked(self, expr, at):
        """`F.mk() or expr`: a mark on the stack, for operations with a varying number of operands."""
        return self.place(ast.BoolOp(ast.Or(), [self.F("mk", at=at), expr]), at)

    def x_BoolOp(self, e):
        nd = self.node(e, "bool", "and" if isinstance(e.op, ast.And) else "or")
        parts, ch = [], []
        for v in e.values:
            part = self.push(v)
            parts.append(self.F("fr", part, at=v) if isinstance(v, ast.Name) else part)
            ch.append(self.last)
        nd.ch = tuple(ch)
        if e not in self.truths:
            return nd, self.F("bl", self.num(nd.id, e), self.marked(ast.BoolOp(e.op, parts), e), at=e)
        new = parts.pop()  # nested, so that each part has its own position in case it has no truth
        for v, part in zip(e.values[-2::-1], parts[::-1]):
            new = ast.copy_location(ast.BoolOp(e.op, [part, new]), self.blamed(v))
        return nd, self.F("blt", self.num(nd.id, e), self.marked(new, e), at=self.blamed(e.values[-1]))

    def x_IfExp(self, e):
        nd = self.node(e, "ifexp")
        self.only_truth(e.test, e)
        test = self.F("tv", self.push(e.test), at=self.blamed(e.test))
        ch = [self.last]
        body = self.push(e.body)
        ch.append(self.last)
        orelse = self.push(e.orelse)
        ch.append(self.last)
        nd.ch = tuple(ch)
        choice = ast.copy_location(ast.IfExp(test, body, orelse), e)
        return nd, self.F("ie", self.num(nd.id, e), choice, at=e)

    def x_Attribute(self, e):
        name = self.mangle(e.attr)
        nd = self.node(e, "attr", name)
        args = self.operands(nd, [e.value])
        return nd, self.F("at", self.num(nd.id, e), *args, self.num(name, e), at=from_name(e, e))

    def x_Subscript(self, e):
        k = e.slice
        if isinstance(k, ast.Slice):
            return self.simple(e, "slice", None, "sl", [e.value] + self.slice_parts(k))
        return self.simple(e, "sub", None, "su", [e.value, k])

    def slice_parts(self, k):
        none = lambda: ast.copy_location(ast.Constant(None), k)
        return [k.lower or none(), k.upper or none(), k.step or none()]

    def x_Slice(self, k):
        return self.simple(k, "slicekey", None, "sc", self.slice_parts(k))

    def x_Tuple(self, e):
        return self.display(e, "tuple")

    def x_List(self, e):
        return self.display(e, "list")

    def x_Set(self, e):
        return self.display(e, "set")

    def display(self, e, kind):
        nd = self.node(e, kind)
        for x in e.elts:
            x.within = e
        elts = self.operands(nd, e.elts)
        if isinstance(e, ast.Set):
            new = ast.Set(elts)
        else:
            new = type(e)(elts, ast.Load())
        return nd, self.F("ds", self.num(nd.id, e), ast.copy_location(new, e), at=e)

    def x_Starred(self, e):
        nd = self.node(e, "star")
        v = self.operands(nd, [e.value])[0]
        at = getattr(e, "within", e)  # what Python blames if the value cannot be iterated over
        method = "sv" if isinstance(at, ast.Call) else "st"
        return nd, ast.copy_location(ast.Starred(self.F(method, self.num(nd.id, e), v, at=at), ast.Load()), e)

    def x_Dict(self, e):
        nd = self.node(e, "dict")
        nd.info = tuple(k is not None for k in e.keys)
        if None in e.keys:
            return self.starred_dict(nd, e)
        out = self.operands(nd, [x for pair in zip(e.keys, e.values) for x in pair])
        new = ast.copy_location(ast.Dict(out[::2], out[1::2]), e)
        return nd, self.F("dd", self.num(nd.id, e), new, at=e)

    def starred_dict(self, nd, e):
        keys, values, ch = [], [], []
        for k, v in zip(e.keys, e.values):
            if k is None:
                keys.append(None)
                star = self.node(v, "star")
                values.append(self.F("sd", self.num(star.id, e), self.push(v), at=e))
                star.ch = (self.last,)
                ch.append(star.id)
            else:
                keys.append(self.push(k))
                ch.append(self.last)
                values.append(self.push(v))
                ch.append(self.last)
        nd.ch = tuple(ch)
        nd.plan = len(ch)
        return nd, self.F("dd", self.num(nd.id, e), ast.copy_location(ast.Dict(keys, values), e), at=e)

    def x_JoinedStr(self, e):
        nd = self.node(e, "fstring")
        parts, ch, consts = [], [], []
        for v in e.values:
            if isinstance(v, ast.Constant):
                c = self.node(v, "const")
                consts.append(const_event(c.id, v.value))
                parts.append(v)
                ch.append(c.id)
            else:
                parts.append(self.push(v))
                consts.append(None)
                ch.append(self.last)
        nd.info = tuple(consts)
        nd.ch = tuple(ch)
        nd.plan = sum(c is None for c in consts)
        t = ast.copy_location(ast.Tuple(parts, ast.Load()), e)
        return nd, self.F("fs", self.num(nd.id, e), t, at=e)

    def x_FormattedValue(self, e):
        exprs = [e.value]
        spec = None
        s = e.format_spec
        if s is not None:
            if all(isinstance(v, ast.Constant) for v in s.values):
                spec = "".join(v.value for v in s.values)
            else:
                exprs.append(s)
        nd = self.node(e, "format", None)
        nd.info = (e.conversion, spec)
        args = self.operands(nd, exprs)
        if sys.version_info < (3, 12):
            self.check_fstring_pos(nd, e)
        return nd, self.F("fv", self.num(nd.id, e), *args, at=e)

    def check_fstring_pos(self, nd, e):
        """Before 3.12 the positions inside f-strings can be off; then point at the string instead."""
        def text(p):
            if p[0] != p[2]:
                return None
            ls = self.text_lines
            return ls[p[0] - 1][p[1] : p[3]] if 0 < p[0] <= len(ls) else None

        t = text(self.pos(e.value))
        try:
            ok = t is not None and ast.dump(ast.parse(t.strip(), mode="eval").body) == self.plain[id(e.value)]
        except (SyntaxError, KeyError, ValueError):
            ok = False
        if not ok:
            todo = list(nd.ch)
            while todo:
                c = NODES[todo.pop()]
                c.pos = nd.pos
                todo += c.ch

    def x_NamedExpr(self, e):
        nd = self.node(e, "walrus", e.target.id)
        value = self.operands(nd, [e.value])[0]
        s = self.scope
        while s.kind == "comp":
            s = s.parent
        kind, owner = s.resolve(e.target.id)
        nd.info = f"{e.target.id}#{owner.id}" if kind == "c" else e.target.id
        frame = owner.var if kind in "lc" else "__hc0__"
        new = self.F("we", self.num(nd.id, e), value, self.name(frame, e), at=e)
        return nd, ast.copy_location(ast.NamedExpr(e.target, new), e)

    def x_Yield(self, e):
        nd = self.node(e, "yield")
        nd.info = isinstance(self.func, ast.AsyncFunctionDef)
        v = self.operands(nd, [e.value or ast.copy_location(ast.Constant(None), e)])[0]
        y = ast.copy_location(ast.Yield(self.F("yv", self.num(nd.id, e), v, at=e)), e)
        return nd, self.F("yr", self.num(nd.id, e), y, at=e)

    def x_YieldFrom(self, e):
        nd = self.node(e, "yield")
        v = self.operands(nd, [e.value])[0]
        y = ast.copy_location(ast.YieldFrom(self.F("yi", self.num(nd.id, e), v, at=e)), e)
        return nd, self.F("aw", self.num(nd.id, e), y, at=e)

    def x_Await(self, e):
        nd = self.node(e, "await")
        v = self.operands(nd, [e.value])[0]
        y = ast.copy_location(ast.Await(self.F("wa", self.num(nd.id, e), v, at=e)), e)
        return nd, self.F("aw", self.num(nd.id, e), y, at=e)

    def x_Call(self, e):
        f = e.func
        asks = isinstance(f, ast.Name) and f.id in FRAME_READERS and not (f.id in ("vars", "dir") and e.args)
        if asks and self.scope.resolve(f.id)[0] == "g":
            if f.id not in self.scopes[self.tree].bound:
                return self.frame_reader(e, f.id)
        if isinstance(f, ast.Attribute) and f.attr in FRAME_READERS and isinstance(f.value, ast.Name) and f.value.id in ("builtins", "@py_builtins"):
            return self.frame_reader(e, f.attr)  # the latter is how pytest's asserts look for variables
        nd = self.node(e, "call")
        args = list(e.args) + [k.value if k.arg is not None else self.double_star(k) for k in e.keywords]
        star = any(isinstance(a, ast.Starred) for a in e.args) or any(k.arg is None for k in e.keywords)
        nd.info = (len(e.args), tuple(self.mangle(k.arg) if k.arg else None for k in e.keywords), star)
        for a in args:
            a.within = e
        if isinstance(f, ast.Attribute):
            nd.label = self.mangle(f.attr)
            at, name_at = from_name(e, f), from_name(f, f)
            exprs = [f.value] + args
            out = self.operands(nd, exprs)
            obj, method = out[0], "cm"
            if star:
                obj = self.F("sf", self.num(nd.id, e), obj, self.num(nd.label, e), at=name_at)
            if not all(is_simple(a) for a in args):
                obj = self.F("hm", obj, self.num(nd.label, e), at=name_at)
            head = [obj, self.num(nd.label, name_at)]  # clean_traceback() looks for this one
        else:
            at = e
            nd.label = f.id if isinstance(f, ast.Name) else None
            out = self.operands(nd, [f] + args)
            head, method = [self.F("sf", self.num(nd.id, e), out[0], at=e) if star else out[0]], "c"
        rest = out[1:]
        n = len(e.args)
        c = self.F(method, self.num(nd.id, e), *head, *rest[:n], at=at)
        c.keywords = [ast.copy_location(ast.keyword(k.arg, v), k) for k, v in zip(e.keywords, rest[n:])]
        return nd, c

    def double_star(self, k):
        d = DoubleStar(k.value)
        ast.copy_location(d, k.value)
        d.end_lineno, d.end_col_offset = k.value.end_lineno, k.value.end_col_offset
        return d

    def x_DoubleStar(self, e):
        nd = self.node(e, "star")
        v = self.operands(nd, [e.value])[0]
        return nd, self.F("sd1", self.num(nd.id, e), v, at=getattr(e, "within", e))

    def frame_reader(self, e, name):
        nd = self.node(e, "call", name)
        exprs = list(e.args) + [k.value for k in e.keywords]
        if any(isinstance(a, ast.Starred) for a in e.args) or any(k.arg is None for k in e.keywords):
            nd.plan = 0
            return nd, self.F("r", self.num(nd.id, e), e, at=e)
        out = self.operands(nd, exprs)
        nd.ch = (self.node(e.func, "name", name).id,) + nd.ch
        nd.plan = (("g", name),) + (nd.plan if type(nd.plan) is tuple else (None,) * nd.plan)
        n = len(e.args)
        c = ast.Call(e.func, out[:n], [ast.copy_location(ast.keyword(k.arg, v), k) for k, v in zip(e.keywords, out[n:])])
        ast.copy_location(c, e)
        method = "lc" if name in ("locals", "vars", "dir") and not exprs else "r"
        return nd, self.F(method, self.num(nd.id, e), c, at=e)

    # -- functions -------------------------------------------------------------

    def enter_function(self, n, nd, name):
        fn = Func(len(FUNCS), nd.id, name)
        FUNCS.append(fn)
        a = n.args
        pos = a.posonlyargs + a.args
        fn.pos = tuple(p.arg for p in pos)
        fn.kwonly = tuple(p.arg for p in a.kwonlyargs)
        fn.var = a.vararg and a.vararg.arg
        fn.kw = a.kwarg and a.kwarg.arg
        every = pos + ([a.vararg] if a.vararg else []) + a.kwonlyargs + ([a.kwarg] if a.kwarg else [])
        fn.params = tuple(self.node(p, "param", p.arg).id for p in every)
        fn.keys = tuple(p.arg for p in every)
        return fn, every

    def defaults(self, n, fn):
        """Default values run in the scope around the function."""
        a = n.args
        pos = a.posonlyargs + a.args
        named = list(zip([p.arg for p in pos[len(pos) - len(a.defaults) :]], a.defaults))
        named += [(p.arg, d) for p, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None]
        new = {}
        for name, d in named:
            if is_const(d):
                fn.defaults[name] = const_event(self.node(d, "const").id, const_value(d))
                new[name] = d
            else:
                new[name] = self.F("dv", self.num(fn.id, d), self.num(name, d), self.push(d), at=d)
        a.defaults = [new[p.arg] for p in pos[len(pos) - len(a.defaults) :]]
        a.kw_defaults = [None if d is None else new[p.arg] for p, d in zip(a.kwonlyargs, a.kw_defaults)]

    def enter_call(self, fn, every, at):
        params = ast.Tuple([ast.Name(p.arg, ast.Load()) for p in every], ast.Load())
        c = ast.Call(
            ast.Attribute(ast.Name("__hc0__", ast.Load()), "enter", ast.Load()), [ast.Constant(fn.id), params], []
        )
        return self.place(c, at)

    def inner(self, n, name):
        """Switches to the scope of n; returns what is needed to switch back."""
        saved = (self.scope, self.depth, self.later, self.func, self.stmt, self.bound)
        self.scope = self.scopes[n]
        self.depth = 0
        self.later = []
        self.func = n
        self.bound = frozenset(self.scope.params) - self.lost if self.scope.kind == "function" else frozenset()
        return saved

    def back(self, saved):
        self.scope, self.depth, self.later, self.func, self.stmt, self.bound = saved

    def x_Lambda(self, e):
        nd = self.node(e, "def", "lambda")
        fn, every = self.enter_function(e, nd, "lambda")
        self.defaults(e, fn)
        nested = self.in_iterable > 0
        fn.gen = not nested and any(True for _ in self.own_expressions([e.body], (ast.Yield, ast.YieldFrom)))
        saved = self.inner(e, "lambda")
        ret = self.node(e.body, "return")
        ret.stmt = ret.id
        self.stmt = ret.id
        value = self.operands(ret, [e.body])[0]
        enter = self.enter_call(fn, every, e)
        var = self.scope.var
        if nested:
            frame = ast.Name(var, ast.Load())
        else:
            frame = ast.NamedExpr(ast.Name(var, ast.Store()), enter)
        body = ast.Call(ast.Attribute(frame, "re", ast.Load()), [self.num(ret.id, e), value], [])
        if nested:
            args = ast.arguments([], [ast.arg(var)], None, [], [], None, [])
            body = ast.Call(ast.Lambda(args, body), [enter], [])
        body = self.place(body, e.body)
        self.back(saved)
        new = ast.copy_location(ast.Lambda(e.args, body), e)
        return nd, self.F("la", self.num(nd.id, e), new, at=e)

    def s_FunctionDef(self, s):
        pos = self.pos(s)
        header = (pos[0], pos[1], pos[0], pos[1])
        lines = self.text_lines
        if 0 < pos[0] <= len(lines):
            header = (pos[0], pos[1], pos[0], len(lines[pos[0] - 1].rstrip()))
        nd = self.node(s, "def", s.name, header)
        nd.info = self.key(s.name)
        s.decorator_list = [self.F("x", self.push(d), at=d) for d in s.decorator_list]
        fn, every = self.enter_function(s, nd, s.name)
        self.defaults(s, fn)
        fn.gen = any(True for x in self.own_expressions(s.body, (ast.Yield, ast.YieldFrom)))
        is_async = isinstance(s, ast.AsyncFunctionDef)
        self.gen_kind = None
        self.guard(s.body, nd, "call")
        saved = self.inner(s, s.name)
        s.hc_async_gen = is_async and fn.gen
        s.hc_gen = fn.gen
        fn.gen = fn.gen or is_async
        body = s.body
        doc = []
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            if isinstance(body[0].value.value, str):
                doc, body = body[:1], body[1:]
        at = body[0] if body else s
        start = self.place(
            ast.Assign([ast.Name(self.scope.var, ast.Store())], self.enter_call(fn, every, at)), at
        )
        s.body = doc + [start] + self.block(body)
        self.back(saved)
        out = [s]
        if nd.info is not None:
            out.append(self.stmt_call("df", self.num(nd.id, s), at=s))
        return out

    s_AsyncFunctionDef = s_FunctionDef

    def own_expressions(self, stmts, kinds):
        todo = list(stmts)
        while todo:
            n = todo.pop()
            if isinstance(n, kinds):
                yield n
            if not isinstance(n, FUNCTIONS + (ast.ClassDef,)):
                todo.extend(ast.iter_child_nodes(n))

    def s_ClassDef(self, s):
        p = self.pos(s)
        nd = self.node(s, "def", s.name, (p[0], p[1], p[0], p[1] + 6 + len(s.name)))
        nd.info = [self.key(s.name), None]
        s.decorator_list = [self.F("x", self.push(d), at=d) for d in s.decorator_list]
        s.bases = [b if isinstance(b, ast.Starred) else self.F("x", self.push(b), at=b) for b in s.bases]
        for k in s.keywords:
            if k.arg is not None:
                k.value = self.F("x", self.push(k.value), at=k.value)
        outer, self.scope = self.scope, self.scopes[s]
        nd.info[1] = {n: f"{n}#{self.scope.id}" for n in self.scope.bound}
        self.classes.append(s.name)
        s.body = self.block(s.body)
        self.classes.pop()
        self.scope = outer
        out = [s]
        if nd.info[0] is not None:
            out.append(self.stmt_call("cd", self.num(nd.id, s), self.name(s.name, s), at=s))
        return out

    # -- comprehensions --------------------------------------------------------

    def comprehension(self, e, kind):
        if kind == "genexp" and (any(g.is_async for g in e.generators) or contains(e, ast.Await)):
            return self.as_it_is(e)
        nd = self.node(e, kind)
        first = self.node(e.generators[0].iter, "loop")
        self.in_iterable += 1
        outer_push = self.push(e.generators[0].iter)
        self.in_iterable -= 1
        first_ch = self.last
        sub = self.F("sua" if e.generators[0].is_async else "sub", self.num(nd.id, e), outer_push, at=e.generators[0].iter if ITERABLE else e)
        saved = (self.scope, self.depth)
        self.scope = self.scopes[e]
        self.depth = 0
        gens = [
            ast.comprehension(
                self.place(ast.Name(self.scope.var, ast.Store()), e),
                self.place(ast.Tuple([sub], ast.Load()), e),
                [],
                0,
            )
        ]
        for i, g in enumerate(e.generators):
            self.depth += 1
            loop = first if i == 0 else self.node(g.iter, "loop")
            loop.pos = self.pos(g.target)
            loop.info = (self.target_shape(g.target, True), False)
            loop.label = self.target_name(g.target)
            if i == 0:
                loop.ch = (first_ch,)
                it = self.F("ia0" if g.is_async else "i0", self.num(loop.id, e), at=g.iter if ITERABLE else e)
            else:
                self.in_iterable += 1
                it = self.F("ia1" if g.is_async else "i1", self.num(loop.id, e), self.num(self.depth, e), self.push(g.iter), at=g.iter if ITERABLE else e)
                self.in_iterable -= 1
                loop.ch = (self.last,)
            target = g.target
            bind = self.F("lb", self.num(loop.id, e), self.num(self.depth, e), at=e)
            ifs = [bind]
            if loop.info[0] is None:
                # Rare: a comprehension that assigns to an attribute or an item.
                loop.info = ("?", False)
            for c in g.ifs:
                t = self.node(c, "test")
                self.depth += 1
                self.only_truth(c, e)
                v = self.operands(t, [c])[0]
                ifs.append(self.F("ct", self.num(t.id, c), self.num(self.depth, c), v, at=self.blamed(c)))
            gens.append(ast.comprehension(target, it, ifs, g.is_async))
        if isinstance(e, ast.DictComp):
            key = self.F("ek", self.push(e.key), at=e.key)
            ch = [self.last]
            value = self.F("el", self.push(e.value), at=e.value)
            nd.ch = (ch[0], self.last)
            new = ast.DictComp(key, value, gens)
        elif isinstance(e, ast.GeneratorExp):
            elt = self.F("ge", self.num(nd.id, e), self.push(e.elt), at=e.elt)
            nd.ch = (self.last,)
            new = ast.GeneratorExp(elt, gens)
        else:
            elt = self.F("es" if isinstance(e, ast.SetComp) else "el", self.push(e.elt), at=e.elt)
            nd.ch = (self.last,)
            new = type(e)(elt, gens)
        self.scope, self.depth = saved
        ast.copy_location(new, e)
        return nd, self.F("cg" if isinstance(e, ast.GeneratorExp) else "cl", self.num(nd.id, e), new, at=e)

    def x_ListComp(self, e):
        return self.comprehension(e, "listcomp")

    def x_SetComp(self, e):
        return self.comprehension(e, "setcomp")

    def x_DictComp(self, e):
        return self.comprehension(e, "dictcomp")

    def x_GeneratorExp(self, e):
        return self.comprehension(e, "genexp")

    # -- targets ---------------------------------------------------------------

    def target_shape(self, t, star=False):
        """The names of a target as nested tuples of (key, node id); None if it is not made of names alone.

        With star, *names are allowed too. The list they get is made by Python itself, so its elements
        can then not be followed one by one; assignments and for loops take the longer way instead.
        """
        if isinstance(t, ast.Name):
            k = self.key(t.id)
            return None if k is None else (k, self.node(t, "target", t.id).id)
        if isinstance(t, (ast.Tuple, ast.List)):
            sub = [self.target_shape(x, star) for x in t.elts]
            return None if None in sub else sub
        if isinstance(t, ast.Starred) and star:
            sub = self.target_shape(t.value)
            return None if sub is None or type(sub) is list else ("*",) + sub
        return None

    def target_name(self, t):
        if isinstance(t, ast.Name):
            return t.id
        if isinstance(t, (ast.Tuple, ast.List)):
            return ", ".join(self.target_name(x) or "?" for x in t.elts)
        if isinstance(t, ast.Starred):
            return "*" + (self.target_name(t.value) or "?")
        return None

    def stmt_call(self, method, *args, at):
        if method not in MAY_RAISE:
            at = head(at)
        return ast.copy_location(ast.Expr(self.F(method, *args, at=at)), at)

    def store(self, t):
        """Statements that take the value on top of the assignment stack and put it into t."""
        if isinstance(t, ast.Name):
            nd = self.node(t, "target", t.id)
            kind, owner = self.scope.resolve(t.id)
            nd.info = f"{t.id}#{owner.id}" if kind == "c" else t.id
            v = self.F("tg", self.num(nd.id, t), self.name(self.owner_var_of(kind, owner), t), at=t)
            return [ast.copy_location(ast.Assign([t], v), t)]
        if isinstance(t, ast.Attribute):
            nd = self.node(t, "target", self.mangle(t.attr))
            obj = self.operands(nd, [t.value])[0]
            return [self.stmt_call("ta", self.num(nd.id, t), obj, at=t)]
        if isinstance(t, ast.Subscript):
            nd = self.node(t, "target")
            k = t.slice
            if isinstance(k, ast.Slice):
                args = self.operands(nd, [t.value] + self.slice_parts(k))
                return [self.stmt_call("tl", self.num(nd.id, t), *args, at=t)]
            args = self.operands(nd, [t.value, k])
            return [self.stmt_call("ts", self.num(nd.id, t), *args, at=t)]
        if isinstance(t, ast.Starred):
            return self.store(t.value)
        stars = [i for i, x in enumerate(t.elts) if isinstance(x, ast.Starred)]
        nd = self.node(t, "unpack")
        star = stars[0] if stars else -1
        out = [self.stmt_call("sp", self.num(nd.id, t), self.num(len(t.elts), t), self.num(star, t), at=t)]
        for x in t.elts:
            out += self.store(x)
        return out

    def owner_var_of(self, kind, owner):
        return owner.var if kind in "lc" else "__hc0__"

    def s_Assign(self, s):
        nd = self.node(s, "set")
        self.begin(nd)
        t = s.targets[0]
        n = self.num(nd.id, s)
        if len(s.targets) == 1:
            nd.label = self.target_name(t)
            if isinstance(t, ast.Name):
                value = self.operands(nd, [s.value])[0]
                kind, owner = self.scope.resolve(t.id)
                nd.info = f"{t.id}#{owner.id}" if kind == "c" else t.id
                if self.key(t.id) is not None:
                    s.value = self.F("a", n, value, at=s)
                else:
                    s.value = self.F("ao", n, value, self.name(self.owner_var_of(kind, owner), s), at=s)
                return [s]
            if isinstance(t, (ast.Tuple, ast.List)):
                shape = self.target_shape(t)
                if shape is not None:
                    nd.info = shape
                    s.value = self.F("un", n, self.operands(nd, [s.value])[0], at=t)
                    return [s]
            if isinstance(t, ast.Attribute):
                nd.label = self.mangle(t.attr)
                v, o = self.operands(nd, [s.value, t.value])
                return [self.stmt_call("sa", n, v, o, at=t)]
            if isinstance(t, ast.Subscript):
                k = t.slice
                if isinstance(k, ast.Slice):
                    args = self.operands(nd, [s.value, t.value] + self.slice_parts(k))
                    return [self.stmt_call("ss3", n, *args, at=t)]
                args = self.operands(nd, [s.value, t.value, k])
                return [self.stmt_call("ss", n, *args, at=t)]
        out = [self.stmt_call("tp", n, self.operands(nd, [s.value])[0], at=s)]
        for i, t in enumerate(s.targets):
            if i < len(s.targets) - 1:
                out.append(self.stmt_call("du", at=s))
            out += self.store(t)
        return out

    def s_AnnAssign(self, s):
        if s.value is None:
            return [s]
        t = s.target
        nd = self.node(s, "set")
        self.begin(nd)
        nd.label = self.target_name(t)
        n = self.num(nd.id, s)
        if isinstance(t, ast.Name):
            value = self.operands(nd, [s.value])[0]
            kind, owner = self.scope.resolve(t.id)
            nd.info = f"{t.id}#{owner.id}" if kind == "c" else t.id
            s.value = self.F("ao", n, value, self.name(self.owner_var_of(kind, owner), s), at=s)
            return [s]
        plain = ast.copy_location(ast.Assign([t], s.value), s)
        return self.s_Assign(plain)

    def s_AugAssign(self, s):
        sym, _, fn = OPS[type(s.op)]
        nd = self.node(s, "aug", None)
        self.begin(nd)
        nd.fn = fn
        n = self.num(nd.id, s)
        t = s.target
        if isinstance(t, ast.Name):
            nd.info = (sym, None)
            nd.label = t.id
            load = ast.copy_location(ast.Name(t.id, ast.Load()), t)
            x, v = self.operands(nd, [load, s.value])
            kind, owner = self.scope.resolve(t.id)
            nd.info = (sym, f"{t.id}#{owner.id}" if kind == "c" else t.id)
            new = self.F("ax", n, x, v, self.name(self.owner_var_of(kind, owner), s), at=s)
            return [ast.copy_location(ast.Assign([t], new), s)]
        nd.info = (sym, None)
        # The old value is read before the right side runs, so this takes two calls.
        old = self.node(t, "attr" if isinstance(t, ast.Attribute) else "sub")
        if isinstance(t, ast.Attribute):
            old.label = nd.label = self.mangle(t.attr)
            o = self.operands(old, [t.value])
            first = self.F("a1", self.num(old.id, s), *o, at=t)
        elif isinstance(t.slice, ast.Slice):
            old.kind = "slice"
            o = self.operands(old, [t.value] + self.slice_parts(t.slice))
            first = self.F("a3", self.num(old.id, s), *o, at=t)
        else:
            o = self.operands(old, [t.value, t.slice])
            first = self.F("a2", self.num(old.id, s), *o, at=t)
        v = self.push(s.value)
        nd.ch = (old.id, self.last)
        nd.plan = 2
        return [self.stmt_call("az", n, first, v, at=s)]

    # -- statements ------------------------------------------------------------

    def block(self, stmts):
        out = []
        bound = self.bound
        for i, s in enumerate(stmts):
            compound = hasattr(s, "body") and not isinstance(s, FUNCTIONS + (ast.ClassDef,))
            if compound:
                self.later.append(stmts[i + 1 :])
            outer = self.stmt
            self.stmt = 0
            m = getattr(self, "s_" + type(s).__name__, None)
            names = [t.id for t in s.targets if isinstance(t, ast.Name)] if isinstance(s, ast.Assign) else ()
            out += [s] if m is None else m(s)
            self.bound = self.bound.union(names) - self.lost
            self.stmt = outer
            if compound:
                self.later.pop()
        self.bound = bound
        return out

    def begin(self, nd):
        """Makes nd the statement that the expressions rewritten next belong to."""
        nd.stmt = nd.id
        self.stmt = nd.id

    def s_Expr(self, s):
        if isinstance(s.value, ast.Constant):
            return [s]
        nd = self.node(s, "expr")
        self.begin(nd)
        s.value = self.F("x", self.push(s.value), at=s)
        nd.ch = (self.last,)
        return [s]

    def s_Return(self, s):
        f = self.func
        if s.value is None and (getattr(f, "hc_async_gen", False) or getattr(f, "hc_gen", False)):
            return self.skip(({"yield": [s]}, {}), None, s) + [s]  # nothing more will come
        nd = self.node(s, "return")
        nd.info = isinstance(f, ast.AsyncFunctionDef)
        self.begin(nd)
        v = s.value or ast.copy_location(ast.Constant(None), s)
        s.value = self.F("re", self.num(nd.id, s), self.operands(nd, [v])[0], at=s)
        return [s]

    def s_Delete(self, s):
        out = []

        def one(t):
            nd = self.node(t, "del", None, self.pos(s) if len(s.targets) == 1 and t is s.targets[0] else None)
            self.begin(nd)
            if isinstance(t, (ast.Tuple, ast.List)):
                for x in t.elts:
                    one(x)
            elif isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Slice):
                out.append(self.stmt_call("dl", self.num(nd.id, t), *self.operands(nd, [t.value] + self.slice_parts(t.slice)), at=t))
            elif isinstance(t, ast.Subscript):
                out.append(self.stmt_call("dk", self.num(nd.id, t), *self.operands(nd, [t.value, t.slice]), at=t))
            elif isinstance(t, ast.Attribute):
                nd.label = self.mangle(t.attr)
                out.append(self.stmt_call("da", self.num(nd.id, t), *self.operands(nd, [t.value]), at=t))
            else:
                out.append(ast.copy_location(ast.Delete([t]), s))
                kind, owner = self.scope.resolve(t.id)
                nd.info = f"{t.id}#{owner.id}" if kind == "c" else t.id
                out.append(self.stmt_call("dn", self.num(nd.id, t), self.name(self.owner_var_of(kind, owner), t), at=t))

        for t in s.targets:
            one(t)
        return out

    def s_Import(self, s):
        nd = self.node(s, "import")
        info = []
        for a in s.names:
            name = a.asname or a.name.split(".")[0]
            if name != "*" and self.key(name) is not None:
                info.append((self.key(name), name, a.name if isinstance(s, ast.ImportFrom) else None))
        nd.info = info
        if not info:
            return [s]
        names = [self.name(i[1], s) for i in info]
        source = self.num(s.module if isinstance(s, ast.ImportFrom) and not s.level else None, s)
        return [s, self.stmt_call("im", self.num(nd.id, s), source, *names, at=s)]

    def s_ImportFrom(self, s):
        if s.module == "__future__":
            return [s]
        return self.s_Import(s)

    def s_Assert(self, s):
        nd = self.node(s, "assert")
        self.begin(nd)
        self.only_truth(s.test, s)
        s.test = self.F("as_", self.num(nd.id, s), self.num(self.depth, s), self.operands(nd, [s.test])[0], at=s.test)
        if s.msg is not None:
            s.msg = self.F("x", self.push(s.msg), at=s.msg)
        return [s]

    def s_Raise(self, s):
        if s.exc is None:
            return [s]
        nd = self.node(s, "raise")
        self.begin(nd)
        s.exc = self.F("rs", self.num(nd.id, s), self.operands(nd, [s.exc])[0], at=s)
        if s.cause is not None:
            s.cause = self.F("x", self.push(s.cause), at=s.cause)
        return [s]

    def changes(self, stmts):
        """What these statements may assign: {name: [statement]}, {(object, attribute, item): [statement]}."""
        memo = self.changes_memo.get(id(stmts[0]) if stmts else 0)
        if not stmts:
            return {}, {}
        if memo and memo[0] == len(stmts):
            return memo[1]
        names, attrs = {}, {}
        note = lambda d, key, s: d.setdefault(key, []).append(s)

        def root(t):
            while isinstance(t, (ast.Subscript, ast.Attribute)):
                t = t.value
            return t

        def inside(t, s):
            """d["name"], self.d["name"] and d[name] are told apart from other items."""
            r, item = t.value, item_key(t.slice)
            if isinstance(r, ast.Attribute) and isinstance(r.value, ast.Name):
                note(attrs, (r.value.id, r.attr, item), s)
            elif isinstance(r, ast.Name):
                note(names, (r.id, item), s)
            elif isinstance(root(t), ast.Name):
                note(names, (root(t).id, "?"), s)

        def target(t, s):
            if isinstance(t, ast.Name):
                note(names, t.id, s)
            elif isinstance(t, (ast.Tuple, ast.List)):
                for x in t.elts:
                    target(x, s)
            elif isinstance(t, ast.Starred):
                target(t.value, s)
            elif isinstance(t, ast.Subscript):
                inside(t, s)
            elif isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name):
                note(attrs, (t.value.id, t.attr, None), s)

        for s in sorted(body_walk(stmts), key=lambda s: s.lineno):
            if isinstance(s, ast.Assign):
                for t in s.targets:
                    target(t, s)
            elif isinstance(s, (ast.AugAssign, ast.For, ast.AsyncFor)):
                target(s.target, s)
            elif isinstance(s, ast.AnnAssign) and s.value is not None:
                target(s.target, s)
            elif isinstance(s, ast.Delete):
                for t in s.targets:
                    if isinstance(t, ast.Subscript):
                        target(t, s)
            elif isinstance(s, (ast.With, ast.AsyncWith)):
                for i in s.items:
                    if i.optional_vars is not None:
                        target(i.optional_vars, s)
            for e in ast.iter_child_nodes(s):
                if not isinstance(e, ast.expr):
                    continue
                for c in ast.walk(e):
                    if isinstance(c, ast.NamedExpr):
                        note(names, c.target.id, s)
                    elif isinstance(c, (ast.Yield, ast.YieldFrom)):
                        note(names, "yield", s)  # what a generator gives is noted like a variable
                    elif isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr in MUTATORS:
                        v = c.func.value
                        if isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name):
                            note(attrs, (v.value.id, v.attr, None), s)
                        elif isinstance(v, ast.Subscript):
                            inside(v, s)
                        elif isinstance(root(v), ast.Name):
                            note(names, root(v).id, s)
        self.changes_memo[id(stmts[0])] = (len(stmts), (names, attrs))
        return names, attrs

    def skip(self, taken, instead, at, kind="kept"):
        """A call that notes: these variables could have been changed here, but were not."""
        names, attrs = taken
        if instead is not None:
            names = {k: s for k, s in names.items() if k not in instead[0]}
            attrs = {k: s for k, s in attrs.items() if k not in instead[1]}

        def note(stmts, name, item):
            """The place, and the variable that has the key. After an error, the place depends on where that happened."""
            places = []
            for s in stmts if isinstance(at, ast.ExceptHandler) else stmts[:1]:
                nd = self.node(s, kind, name)
                if type(item) is str:
                    nd.info = (item,)
                places.append((s.end_lineno, nd.id))
            place = tuple(places) if isinstance(at, ast.ExceptHandler) else places[0][1]
            return place, self.key(item[0]) if type(item) is tuple else None

        own, objs, of_objs, frames, elsewhere = [], [], [], [], []
        for name, stmts in names.items():
            name, item = name if type(name) is tuple else (name, None)
            k = name if name == "yield" else self.key(name)
            if k is not None:
                own.append((k, *note(stmts, name, item)))
                continue
            how, owner = self.scope.resolve(name)
            if how != "c":  # a variable of the module, or of a function around this one
                elsewhere.append((name, *note(stmts, name, item)))
                frames.append(self.name(owner.var if how == "l" else "__hc0__", at))
        for (obj, attr, item), stmts in attrs.items():
            if obj in self.bound and self.key(obj) is not None:
                of_objs.append((self.mangle(attr), *note(stmts, attr, item)))
                objs.append(self.name(obj, at))
        if not own and not of_objs and not elsewhere:
            return []
        nd = self.node(at, "skip")
        nd.info = (tuple(own), tuple(of_objs), tuple(elsewhere))
        return [self.stmt_call("sk", self.num(nd.id, at), *objs, *frames, at=at)]

    def settle(self, d, jumps, at):
        """After a statement with others in it: what comes next no longer depends on it, unless it could have jumped away."""
        F = lambda: self.name(self.scope.var, at)
        ctl = lambda ctx: ast.Attribute(F(), "ctl", ctx)
        cs = lambda ctx: ast.Subscript(ast.Attribute(F(), "cs", ast.Load()), ast.Constant(d - 1), ctx)
        if jumps:
            new = ast.Assign([cs(ast.Store())], ctl(ast.Load()))
        else:
            new = ast.Assign([ctl(ast.Store())], cs(ast.Load()))
        return [self.place(new, head(at))]

    def base(self, d, at):
        """Before statements that do not depend on a test of their own, as those in a try."""
        F = lambda: self.name(self.scope.var, at)
        to = ast.Subscript(ast.Attribute(F(), "cs", ast.Load()), ast.Constant(d), ast.Store())
        return [self.place(ast.Assign([to], ast.Attribute(F(), "ctl", ast.Load())), head(at))]

    def after(self, d, jumps, at, parts):
        """After a statement of which one part of several has run. What comes next depends on which one only if the
        others were sure to jump away; and if there was a way out in the part that ran, on that."""
        falls = [p for p in parts if not certain(p)]
        if not jumps or len(falls) < 2 and not any(map(inner_ways_out, falls)):
            return self.settle(d, jumps, at)
        sure = sum(1 << i for i, p in enumerate(parts) if len(falls) - (p in falls) == 0)
        return [self.stmt_call("af", self.num(d, at), self.num(sure, at), at=head(at))]

    def after_loop(self, d, s):
        """After a loop. If it can be left by break as well as by return, neither its end nor the break is the reason."""
        jumps = raises(s.body) or any(isinstance(x, ast.Return) for x in body_walk(s.body))
        if jumps and any(isinstance(x, ast.Break) for x in body_walk(s.body, into_loops=False)):
            return [self.stmt_call("al", self.num(d, s), at=head(s))]
        return self.settle(d, jumps, s)

    def guard(self, stmts, nd, how):
        """Notes which node decides whether these statements run."""
        if stmts:
            self.guards.append((stmts[0].lineno, stmts[-1].end_lineno, nd.id, how))

    def s_If(self, s):
        nd = self.node(s, "if", None, self.pos(s.test))
        self.only_truth(s.test, s)
        self.begin(nd)
        self.depth += 1
        d = self.depth
        taken, other = self.changes(s.body), self.changes(s.orelse)
        after = self.after(d, escapes(s.body) or escapes(s.orelse), s, [s.body, s.orelse])
        self.guard(s.body, nd, "true")
        self.guard(s.orelse, nd, "false")
        s.test = self.F("t", self.num(nd.id, s), self.num(d, s), self.operands(nd, [s.test])[0], at=self.blamed(s.test))
        self.stmt = 0
        before = self.skip(taken, other, s)
        first = self.skip(other, taken, s)
        s.body = first + self.block(s.body)
        s.orelse = before + self.block(s.orelse)
        self.depth -= 1
        return [s] + after

    def s_While(self, s):
        nd = self.node(s, "while", None, self.pos(s.test))
        self.only_truth(s.test, s)
        self.begin(nd)
        self.depth += 1
        d = self.depth
        nd.info = escapes(s.body, loop_only=True)
        after = self.after_loop(d, s)
        changed = self.changes(s.body)
        other = self.changes(s.orelse)
        later, self.later = self.later, []
        self.guard(s.body, nd, "true")
        start = self.F("tw", self.num(d, s), at=self.blamed(s.test))  # how the last round went does not matter for this
        s.test = self.F("t", self.num(nd.id, s), start, self.operands(nd, [s.test])[0], at=self.blamed(s.test))
        self.stmt = 0
        s.body = self.block(s.body)
        s.orelse = self.block(s.orelse)
        if s.orelse and not (nd.info if nd.kind == "while" else nd.info[1]):  # it always gets there
            s.orelse = self.settle(d, False, s.orelse[0]) + s.orelse
        self.later = later
        self.depth -= 1
        return [s] + self.skip(changed, other, s, "after") + after

    def s_For(self, s):
        nd = self.node(s, "for", self.target_name(s.target))
        p, q = self.pos(s), self.pos(s.iter)
        nd.pos = (p[0], p[1], q[2], q[3])
        self.begin(nd)
        self.depth += 1
        d = self.depth
        after = self.after_loop(d, s)
        self.guard(s.body, nd, "round")
        shape = self.target_shape(s.target)
        nd.info = (shape or "?", escapes(s.body, loop_only=True))
        changed = self.changes([s])
        other = self.changes(s.orelse)
        later, self.later = self.later, []
        n, dd = self.num(nd.id, s), self.num(d, s)
        it = self.operands(nd, [s.iter])[0]
        if isinstance(s, ast.AsyncFor):
            s.iter = self.F("ia", n, it, at=s.iter)
        else:
            s.iter = self.F("it", n, it, at=s.iter)
        start = [self.stmt_call("lb", n, dd, at=s)]
        if shape is None:
            start += [self.stmt_call("lp", n, at=s)] + self.store(s.target)
            s.target = self.place(ast.Attribute(ast.Name(self.scope.var, ast.Load()), "lx", ast.Store()), s.target)
        self.stmt = 0
        bound, target = self.bound, s.target
        if isinstance(target, ast.Name):
            self.bound = bound.union([target.id]) - self.lost
        s.body = start + self.block(s.body)
        self.bound = bound
        s.orelse = self.block(s.orelse)
        if s.orelse and not (nd.info if nd.kind == "while" else nd.info[1]):  # it always gets there
            s.orelse = self.settle(d, False, s.orelse[0]) + s.orelse
        self.later = later
        self.depth -= 1
        return [s] + self.skip(changed, other, s, "after") + after

    s_AsyncFor = s_For

    def s_Continue(self, s):
        skipped = [x for block in self.later for x in block]
        return self.skip(self.changes(skipped), None, s) + [s] if skipped else [s]

    def s_With(self, s):
        start = []
        way = 2 if escapes(s.body, raising=False) else 1 if escapes(s.body) else 0
        d = self.depth + 1
        for n, i in enumerate(s.items):
            nd = self.node(i.context_expr, "with")
            self.begin(nd)
            v = self.operands(nd, [i.context_expr])[0]
            i.context_expr = self.F("wi", self.num(nd.id, s), v, at=i.context_expr)
            t = i.optional_vars
            if t is None:
                start.append(self.stmt_call("wp", at=s))
            elif isinstance(t, ast.Name):
                k, owner = self.scope.resolve(t.id)
                b = self.node(t, "target", t.id)
                b.info = f"{t.id}#{owner.id}" if k == "c" else t.id
                start.append(
                    self.stmt_call("wb", self.num(b.id, s), self.name(t.id, s), self.name(self.owner_var_of(k, owner), s), at=s)
                )
            else:
                slots = ast.Attribute(ast.Name(self.scope.var, ast.Load()), "wv", ast.Load())
                i.optional_vars = self.place(ast.Subscript(slots, ast.Constant(n), ast.Store()), t)
                start += [self.stmt_call("wt", self.num(n, s), at=s)] + self.store(t)
        self.stmt = 0
        if len(s.items) > 1:
            # The names are bound inside the block; an item that uses a name bound by an earlier one sees it as
            # unknown. Keep evaluation order native.
            start.insert(0, self.stmt_call("wr", self.num(len(s.items), s), at=s))
        end = self.place(ast.Assign([ast.Attribute(ast.Name(self.scope.var, ast.Load()), "wok", ast.Store())], ast.Constant(1)), head(s))
        start.append(self.stmt_call("wy", self.num(d, s), at=head(s)))
        self.depth += 1
        s.body = start + self.block(s.body) + [end]
        self.depth -= 1
        return [s, self.stmt_call("wx", self.num(d, s), self.num(way, s), at=head(s))]

    s_AsyncWith = s_With

    def s_Try(self, s):
        self.depth += 1
        d = self.depth
        changed = self.changes(s.body)
        jumps = escapes(s.body, raising=not s.handlers) or any(escapes(h.body) for h in s.handlers) or escapes(s.orelse)
        after = self.after(d, jumps, s, [s.body + s.orelse, *(h.body for h in s.handlers)]) if s.handlers else self.settle(d, jumps, s)
        s.body = self.base(d, s) + self.block(s.body)
        for h in s.handlers:
            if h.type is not None:
                nd = self.node(h, "except")
                self.begin(nd)
                h.type = self.F("x", self.push(h.type), at=h.type)
            p = self.pos(h)
            nd = self.node(h, "except", h.name, (p[0], p[1], p[0], p[1] + 6))
            if h.type is not None:
                q = self.pos(h.type)
                nd.pos = (p[0], p[1], q[2], q[3])
            nd.info = self.key(h.name) if h.name else None
            self.guard(h.body, nd, "raise")
            self.begin(nd)
            self.stmt = 0
            start = [self.stmt_call("ex", self.num(nd.id, h), self.num(d, h), at=h)]
            h.body = start + self.skip(changed, self.changes(h.body), h) + self.block(h.body)
        s.orelse = self.block(s.orelse)
        if s.finalbody:  # it runs in any case
            self.depth += 1
            at = head(s.finalbody[0])
            s.finalbody = [self.stmt_call("fb", self.num(d, at), at=at), *self.block(s.finalbody), self.stmt_call("fe", self.num(d, at), at=at)]
            self.depth -= 1
        self.depth -= 1
        return [s] + after

    s_TryStar = s_Try

    def s_Match(self, s):
        nd = whole = self.node(s, "match", None, self.pos(s.subject))
        self.begin(nd)
        self.depth += 1
        d = self.depth
        s.subject = self.F("ms", self.num(nd.id, s), self.operands(nd, [s.subject])[0], at=s.subject)
        self.stmt = 0
        jumps = any(escapes(c.body) for c in s.cases)
        whole_way = s.cases[-1].guard is None and takes_all(s.cases[-1].pattern)
        after = self.after(d, jumps, s, [c.body for c in s.cases] + ([] if whole_way else [[]]))
        changed = [self.changes(c.body) for c in s.cases]
        for i, c in enumerate(s.cases):
            others = {}, {}
            for j, them in enumerate(changed):
                if j != i:
                    for all_of_them, some in zip(others, them):
                        for k, stmts in some.items():
                            all_of_them.setdefault(k, []).extend(stmts)
            names = []
            for p in ast.walk(c.pattern):
                n = getattr(p, "name", None) or getattr(p, "rest", None)
                if isinstance(p, (ast.MatchAs, ast.MatchStar, ast.MatchMapping)) and n and self.key(n) is not None:
                    names.append(n)
            q = self.pos(c.pattern)
            nd = self.node(c.pattern, "case", None, q)
            self.guard(c.body, nd, "match")
            nd.info = tuple(self.key(n) for n in names)
            vals = self.place(ast.Tuple([ast.Name(n, ast.Load()) for n in names], ast.Load()), c.pattern)
            hook = self.F("mc", self.num(nd.id, c.pattern), self.num(d, c.pattern), vals, at=c.pattern)
            if c.guard is not None:
                g = self.node(c.guard, "if")
                self.begin(g)
                self.only_truth(c.guard, c.guard)
                v = self.operands(g, [c.guard])[0]
                self.stmt = 0
                test = self.F("tg_", self.num(g.id, c.guard), self.num(d, c.guard), v, at=c.guard)
                c.guard = self.place(ast.BoolOp(ast.And(), [hook, test]), c.guard)
                c.body = self.skip(others, changed[i], c.body[0]) + self.block(c.body)
            else:
                c.body = [ast.copy_location(ast.Expr(hook), c.pattern)] + self.skip(others, changed[i], c.body[0]) + self.block(c.body)
        if not whole_way:
            every = {}, {}
            for them in changed:
                for all_of_them, some in zip(every, them):
                    for k, stmts in some.items():
                        all_of_them.setdefault(k, []).extend(stmts)
            if jumps or any(every):
                last = self.stmt_call("mz", self.num(whole.id, s), self.num(d, s), at=s)
                s.cases.append(ast.match_case(ast.copy_location(ast.MatchAs(None, None), s.cases[-1].pattern), None, [last] + self.skip(every, None, s)))
        self.depth -= 1
        return [s] + after

    # -- module ----------------------------------------------------------------

    def module(self):
        if sys.version_info < (3, 12):
            self.plain = {
                id(v.value): ast.dump(v.value) for v in ast.walk(self.tree) if isinstance(v, ast.FormattedValue)
            }
        body = self.tree.body
        head = []
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            head.append(body[0])
            body = body[1:]
        while body and isinstance(body[0], ast.ImportFrom) and body[0].module == "__future__":
            head.append(body[0])
            body = body[1:]
        self.tree.body = head + self.block(body)
        for nd in NODES[self.first :]:
            nd.kids = fetcher(nd.plan)
        return self.tree


def takes_all(p):
    """Whether a pattern matches everything."""
    if isinstance(p, ast.MatchOr):
        return any(takes_all(q) for q in p.patterns)
    return isinstance(p, ast.MatchAs) and (p.pattern is None or takes_all(p.pattern))


class DoubleStar(ast.expr):
    """A ** argument, wrapped so that it can go through the same path as the other operands."""

    _fields = ("value",)

    def __init__(self, value):
        super().__init__()
        self.value = value


def decoded(source):
    return importlib.util.decode_source(source) if isinstance(source, bytes) else source


def rewrite_tree(tree, source, path):
    """Rewrites a tree in place that somebody else has worked on already: pytest."""
    for nd in ast.walk(tree):
        if getattr(nd, "lineno", None) is not None and getattr(nd, "end_lineno", None) is None:
            nd.end_lineno, nd.end_col_offset = nd.lineno, nd.col_offset
    r = Rewriter(path, source, tree)
    r.module()
    # One assert has become many statements that all stand in the same place. They count as one.
    first = {}
    for nd in NODES[r.first :]:
        if nd.stmt == nd.id:
            nd.stmt = first.setdefault(nd.pos, nd.id)
    for nd in NODES[r.first :]:
        nd.stmt = NODES[nd.stmt].stmt


def rewrite(source, path, known=False):
    """Returns the code object. Unless `known`, Python gives its warnings about the source, as it would for any other."""
    if not known:
        compile(source, path, "exec", dont_inherit=True)
    with hushed():
        tree = ast.parse(source, path)
        return compile(Rewriter(path, source, tree).module(), path, "exec", dont_inherit=True)


@contextlib.contextmanager
def hushed():
    """Nobody wants to be warned twice, or about code that the rewriter made."""
    show = warnings._showwarnmsg
    warnings._showwarnmsg = lambda msg: None
    try:
        yield
    finally:
        warnings._showwarnmsg = show
