def outer(n):
    count = 0
    def inc(by=1):
        nonlocal count
        count += by * n
        return count
    return inc
c = outer(2)
c(); c(3)
print(c())
def gen(n):
    got = yield n
    while got:
        got = yield got * 2
    return 9
g = gen(1)
print(next(g), g.send(4))
def deleg():
    r = yield from gen(5)
    print("returned", r)
print(list(deleg()))
def va(*a, k=3, **kw):
    return len(a) + k + sum(kw.values())
print(va(1, 2, z=5), va(*[1, 2, 3], **{"k": 1, "q": 2}))
