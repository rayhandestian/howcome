import copy, functools, itertools
def memo(f):
    cache = {}
    @functools.wraps(f)
    def g(*a):
        if a not in cache:
            cache[a] = f(*a)
        return cache[a]
    g.cache = cache
    return g
@memo
def paths(r, c):
    if r == 0 or c == 0: return 1
    return paths(r - 1, c) + paths(r, c - 1)
print(paths(3, 3), len(paths.cache), paths.__name__)
def knap(items, cap):
    best = [0] * (cap + 1)
    for w, v in items:
        for c in range(cap, w - 1, -1):
            best[c] = max(best[c], best[c - w] + v)
    return best[cap]
print(knap([(2, 3), (3, 4), (4, 6)], 6))
def lcs(a, b):
    t = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            t[i + 1][j + 1] = t[i][j] + 1 if x == y else max(t[i][j + 1], t[i + 1][j])
    return t[-1][-1]
print(lcs("AGCAT", "GACTA"))
def quick(xs):
    if len(xs) < 2: return xs
    p, *rest = xs
    return quick([x for x in rest if x < p]) + [p] + quick([x for x in rest if x >= p])
print(quick([3, 1, 4, 1, 5, 9, 2]))
def dijkstra(g, s):
    d = {n: float("inf") for n in g}; d[s] = 0
    todo = set(g)
    while todo:
        n = min(sorted(todo), key=d.get); todo.remove(n)
        for m, w in g[n].items():
            if d[n] + w < d[m]: d[m] = d[n] + w
    return d
print(dijkstra({"a": {"b": 7, "c": 3}, "b": {"d": 2}, "c": {"b": 1, "d": 8}, "d": {}}, "a"))
def queens(n, row=0, cols=()):
    if row == n: return 1
    return sum(queens(n, row + 1, cols + (c,)) for c in range(n)
               if all(c != d and abs(c - d) != row - r for r, d in enumerate(cols)))
print(queens(5))
