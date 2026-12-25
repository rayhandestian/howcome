import itertools as it
print(list(it.chain([1, 2], (3,), "ab")))
print([(k, len(list(g))) for k, g in it.groupby("aaabcc")])
print(list(it.islice(it.count(5, 3), 4)))
print(list(it.takewhile(lambda x: x < 6, [1, 3, 5, 7, 2])))
print(list(it.accumulate([1, 2, 3, 4], lambda a, b: a * b)))
print(sum(1 for _ in it.combinations(range(5), 2)))
print(list(it.product([0, 1], repeat=2))[2])
print(["".join(p) for p in it.permutations("abc", 2)][3])
