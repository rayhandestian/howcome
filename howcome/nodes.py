"""The static side: one entry per piece of source code that can cause something.

Every expression and statement the rewriter touches gets a number. Events at
run time only carry that number; where it is in the source, what its operands
are and how to find their events is looked up here.
"""


class Node:
    __slots__ = (
        "id",
        "file",  # index into FILES
        "kind",
        "pos",  # (line, col, end line, end col), columns in characters
        "ch",  # ids of the operand nodes, in evaluation order
        "plan",  # how to find each operand's event; see fetcher
        "kids",  # the plan, compiled: kids(frame) gives the operands' events
        "label",  # variable, attribute or operator name
        "fn",  # the operator, where there is one
        "stmt",  # id of the statement this is part of
        "info",  # whatever else this kind of node needs
    )

    def __init__(self, id, file, kind, pos, label=None):
        self.id = id
        self.file = file
        self.kind = kind
        self.pos = pos
        self.ch = ()
        self.plan = 0
        self.kids = None
        self.label = label
        self.fn = None
        self.stmt = id
        self.info = None


class Func:
    """What `enter` needs to know about a function."""

    __slots__ = ("id", "node", "name", "pos", "var", "kwonly", "kw", "keys", "defaults", "gen", "params")

    def __init__(self, id, node, name):
        self.id = id
        self.node = node
        self.name = name
        self.defaults = {}
        self.gen = False


def fetcher(plan):
    """Compiles a plan into a function from a frame to the events of the operands.

    A plan is either a number (that many events are on the stack), or a tuple with an entry for
    each operand: None for one on the stack, a name for a variable of this frame, ('g', name) for a
    global, or the event itself for a constant.
    """
    if plan.__class__ is int:
        if plan == 0:
            return nothing
        if plan == 1:
            return one
        return lambda F: many(F, plan)
    if sum(d is None for d in plan) > 1:
        return lambda F: mixed(F, plan)
    code, values = [], []
    for i, d in enumerate(plan):
        if d is None:
            code.append("F.s.pop()")
        elif d.__class__ is str:
            code.append(f"F.v.get(c{i})")
        elif d.__class__ is list:
            code.append(f"c{i}")
        else:
            code.append(f"F.m.v.get(c{i})")
            d = d[1]
        values.append(d)
    names = ", ".join(f"c{i}" for i in range(len(plan)))
    text = f"lambda {names}: lambda F: ({', '.join(code)},)"
    make = MAKERS.get(text)
    if make is None:
        make = MAKERS[text] = eval(text)
    return make(*values)


MAKERS = {}


def nothing(F):
    return ()


def one(F):
    return (F.s.pop(),)


def many(F, n):
    s = F.s
    r = tuple(s[-n:])
    del s[-n:]
    return r


def mixed(F, plan):
    out = []
    for d in reversed(plan):
        if d is None:
            out.append(F.s.pop())
        elif d.__class__ is list:
            out.append(d)
        elif d.__class__ is str:
            out.append(F.v.get(d))
        else:
            out.append(F.m.v.get(d[1]))
    out.reverse()
    return tuple(out)


def lost_fetcher(plan):
    """Stands in once the memory for recording is used up: keeps the stack straight, remembers nothing."""
    if plan.__class__ is int:
        pops = size = plan
    else:
        pops, size = sum(d is None for d in plan), len(plan)
    r = (LOST,) * size

    def lost(F):
        if pops:
            del F.s[-pops:]
        return r

    return lost


LOST = [0, "lost", (), None, None, None, None, 0, None, None]
NODES = []
FUNCS = []
FILES = []  # (path, source text)


def reset():
    NODES.clear()
    FUNCS.clear()
    FILES.clear()
    new_node(0, "none", (0, 0, 0, 0))


def new_node(file, kind, pos, label=None):
    n = Node(len(NODES), file, kind, pos, label)
    NODES.append(n)
    return n


reset()
