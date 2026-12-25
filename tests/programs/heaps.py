import heapq, bisect
h = []
for p, n in [(3, "c"), (1, "a"), (2, "b")]:
    heapq.heappush(h, (p, n))
print(heapq.heappop(h), heapq.heappop(h)[1])
xs = [10, 20, 30, 40]
i = bisect.bisect_left(xs, 25)
print(i, xs[i])
bisect.insort(xs, 33)
print(xs)
print(heapq.nlargest(2, [5, 1, 9, 3], key=lambda v: -v))
print(list(heapq.merge([1, 4], [2, 3])))
print("ABCDF"[bisect.bisect([60, 70, 80, 90], 75)])
