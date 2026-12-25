import operator, collections, calendar, array, types
rows = [{"n": "a", "v": 3}, {"n": "b", "v": 1}]
rows.sort(key=operator.itemgetter("v"))
print([r["n"] for r in rows])
print(collections.Counter("abracadabra").most_common(2))
c = collections.Counter(a=3, b=1); c.subtract({"a": 1}); c["z"] += 2
print(c, sum(c.values()), c - collections.Counter(z=1))
print(calendar.monthrange(2024, 2)[1], calendar.isleap(1900))
a = array.array("i", [1, 2, 3]); a.append(4)
print(a[3] + a[0], list(a), len(a))
ns = types.SimpleNamespace(x=1); ns.y = ns.x + 4
print(ns, vars(ns))
print(list(zip("ab", [1, 2])), list(enumerate("xy", 5)), list(filter(None, [0, 1, 2])), list(reversed([1, 2])))
m = memoryview(b"abcdef")[1:3]
print(bytes(m), m[0])
