"""Which variable does a name mean? The rules of Python's scopes, statically."""

import ast

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


class Scope:
    def __init__(self, kind, parent, node, id):
        self.kind = kind  # module, function, class or comp
        self.parent = parent
        self.node = node
        self.id = id
        self.bound = set()
        self.globals = set()
        self.nonlocals = set()
        self.shaky = set()  # names of this scope that inner scopes can rebind
        self.params = set()
        # A class body runs inside the frame around it.
        self.frame = parent.frame if kind == "class" else self

    @property
    def var(self):
        """The name of the variable that holds this scope's recorder frame.

        In functions it is one that no program can have, and that pytest leaves out when it lists variables.
        """
        return f"@hc{self.frame.id}" if self.frame.id else "__hc0__"

    def resolve(self, name):
        """('g', None), ('l', scope) or ('c', class scope)."""
        s = self
        if name in s.globals:
            return "g", None
        if s.kind == "class":
            if name in s.bound:
                return "c", s
        elif s.kind == "module":
            return "g", None
        elif name in s.bound and name not in s.nonlocals:
            return "l", s
        s = s.parent
        while s is not None and s.kind != "module":
            if s.kind != "class":
                if name in s.globals:
                    return "g", None
                if name in s.bound and name not in s.nonlocals:
                    return "l", s
            s = s.parent
        return "g", None


class Builder(ast.NodeVisitor):
    """Collects the scopes of a module and the names each one binds."""

    def __init__(self):
        self.scopes = {}
        self.count = 0
        self.cur = None
        self.global_writes = set()

    def build(self, tree):
        self.cur = self.open("module", tree)
        for s in tree.body:
            self.visit(s)
        for s in self.scopes.values():
            for name in s.nonlocals:
                kind, owner = s.parent.resolve(name)
                if kind == "l":
                    owner.shaky.add(name)
            for name in s.globals:
                self.global_writes.add(name)
        return self.scopes

    def open(self, kind, node):
        s = Scope(kind, self.cur, node, self.count)
        self.count += 1
        self.scopes[node] = s
        return s

    def bind(self, name):
        self.cur.bound.add(name)

    def visit_Name(self, n):
        if not isinstance(n.ctx, ast.Load):
            self.bind(n.id)

    def visit_NamedExpr(self, n):
        s = self.cur
        while s.kind == "comp":
            s = s.parent
        if s is not self.cur:
            s.shaky.add(n.target.id)
        s.bound.add(n.target.id)
        self.visit(n.value)

    def visit_Global(self, n):
        self.cur.globals.update(n.names)

    def visit_Nonlocal(self, n):
        self.cur.nonlocals.update(n.names)

    def visit_Import(self, n):
        for a in n.names:
            self.bind(a.asname or a.name.split(".")[0])

    def visit_ImportFrom(self, n):
        for a in n.names:
            if a.name != "*":
                self.bind(a.asname or a.name)

    def visit_ExceptHandler(self, n):
        if n.name:
            self.bind(n.name)
        self.generic_visit(n)

    def visit_MatchAs(self, n):
        if n.name:
            self.bind(n.name)
        self.generic_visit(n)

    visit_MatchStar = visit_MatchAs

    def visit_MatchMapping(self, n):
        if n.rest:
            self.bind(n.rest)
        self.generic_visit(n)

    def function(self, n):
        if not isinstance(n, ast.Lambda):
            self.bind(n.name)
            for d in n.decorator_list:
                self.visit(d)
        a = n.args
        for d in a.defaults + [d for d in a.kw_defaults if d is not None]:
            self.visit(d)
        outer = self.cur
        self.cur = self.open("function", n)
        for p in a.posonlyargs + a.args + a.kwonlyargs + [p for p in (a.vararg, a.kwarg) if p]:
            self.bind(p.arg)
            self.cur.params.add(p.arg)
        for s in n.body if isinstance(n.body, list) else [n.body]:
            self.visit(s)
        self.cur = outer

    visit_FunctionDef = visit_AsyncFunctionDef = visit_Lambda = function

    def visit_ClassDef(self, n):
        self.bind(n.name)
        for d in n.decorator_list + n.bases + [k.value for k in n.keywords]:
            self.visit(d)
        outer = self.cur
        self.cur = self.open("class", n)
        for s in n.body:
            self.visit(s)
        self.cur = outer

    def comprehension(self, n):
        self.visit(n.generators[0].iter)
        outer = self.cur
        self.cur = self.open("comp", n)
        for i, g in enumerate(n.generators):
            self.visit(g.target)
            if i:
                self.visit(g.iter)
            for c in g.ifs:
                self.visit(c)
        if isinstance(n, ast.DictComp):
            self.visit(n.key)
            self.visit(n.value)
        else:
            self.visit(n.elt)
        self.cur = outer

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = comprehension
