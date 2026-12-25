import functools, operator
@functools.lru_cache(maxsize=None)
def f(n):
    return n if n < 2 else f(n - 1) + f(n - 2)
print(f(12))
print(functools.reduce(operator.mul, [1, 2, 3, 4], 2))
add5 = functools.partial(operator.add, 5)
print(add5(3), list(map(add5, [1, 2])))
@functools.total_ordering
class V:
    def __init__(s, n): s.n = n
    def __eq__(s, o): return s.n == o.n
    def __lt__(s, o): return s.n < o.n
vs = sorted([V(3), V(1), V(2)])
print([v.n for v in vs], V(1) >= V(2), max(vs).n)
