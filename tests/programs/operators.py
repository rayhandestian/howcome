class Node:
    def __init__(self, v, next=None):
        self.v, self.next = v, next
    def __iter__(self):
        n = self
        while n is not None:
            yield n.v
            n = n.next
    def __len__(self): return sum(1 for _ in self)
    def __getitem__(self, i):
        for j, v in enumerate(self):
            if j == i: return v
        raise IndexError(i)
    def __contains__(self, x): return any(v == x for v in self)
l = Node(4, Node(7, Node(9)))
print(list(l), len(l), l[1], 9 in l, 5 in l)
print(max(l), sorted(l, reverse=True), [*l, 0], dict.fromkeys(l, 1))
class Money:
    def __init__(self, c): self.c = c
    def __add__(self, o): return Money(self.c + o.c)
    __radd__ = lambda self, o: self if o == 0 else self + o
    def __repr__(self): return f"${self.c / 100:.2f}"
    def __bool__(self): return self.c > 0
print(sum([Money(150), Money(275)]), bool(Money(0)), Money(1) + Money(2))
