import copy
grid = [[0] * 3 for _ in range(2)]
grid[1][2] = 5
g2 = copy.deepcopy(grid)
g2[0][0] = 7
grid[0], grid[1] = grid[1], grid[0]
print(grid, g2)
xs = [5, 3, 8, 1]
xs.sort(reverse=True); xs.insert(1, 4); xs.remove(3); y = xs.pop(0)
print(xs, y, xs.index(1), xs[::-1], xs[-2:])
d = {"a": 1, "b": 2}
d.update(c=3); d.setdefault("e", 6); x = d.pop("a")
print(d, x, d.get("zz", 0), {v: k for k, v in d.items()})
s = {1, 2} | {3}
print(sorted(s - {2}), 3 in s, s.isdisjoint({9}))
