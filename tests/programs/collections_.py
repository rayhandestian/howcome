from collections import defaultdict, OrderedDict, deque, ChainMap, namedtuple
groups = defaultdict(list)
for w in "pear apple fig plum kiwi".split():
    groups[len(w)].append(w)
for k in sorted(groups):
    print(k, groups[k])
q = deque([1, 2, 3], maxlen=3)
q.append(4); q.rotate(1)
print(list(q))
cm = ChainMap({"a": 1}, {"a": 2, "b": 3})
print(cm["a"], cm["b"], sorted(cm))
P = namedtuple("P", "x y")
p = P(1, 2)._replace(y=5)
print(p, p.x + p.y)
