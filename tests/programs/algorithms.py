def matmul(a, b):
    return [[sum(x * y for x, y in zip(r, c)) for c in zip(*b)] for r in a]
m = matmul([[1, 2], [3, 4]], [[5, 6], [7, 8]])
for r in m: print(*r, sep="\t")
print(list(map(list, zip(*m))))
def det(m):
    if len(m) == 1: return m[0][0]
    return sum((-1) ** i * m[0][i] * det([r[:i] + r[i + 1:] for r in m[1:]]) for i in range(len(m)))
print(det([[2, 0, 1], [1, 3, 2], [1, 1, 1]]))
def primes(n):
    s = [True] * (n + 1)
    s[0] = s[1] = False
    for i in range(2, int(n ** 0.5) + 1):
        if s[i]:
            s[i * i :: i] = [False] * len(s[i * i :: i])
    return [i for i, p in enumerate(s) if p]
print(primes(30))
def binsearch(xs, t):
    lo, hi = 0, len(xs) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if xs[mid] == t: return mid
        if xs[mid] < t: lo = mid + 1
        else: hi = mid - 1
    return -1
print(binsearch([1, 4, 6, 9, 11], 9), binsearch([1, 4], 5))
