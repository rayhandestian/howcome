from typing import NamedTuple, TypedDict
import collections, operator
class Pt(NamedTuple):
    x: int
    y: int = 0
    def norm(self): return abs(self.x) + abs(self.y)
a = Pt(3, -4)
print(a.norm(), a[0], a._asdict(), Pt(1))
x, y = a
print(x * y)
inv = {"nut": 5, "bolt": 7}
def take(item, n):
    if item not in inv: raise KeyError(item)
    if inv[item] < n:
        return False
    inv[item] -= n
    if not inv[item]: del inv[item]
    return True
print(take("nut", 5), take("bolt", 9), inv)
try: take("cog", 1)
except KeyError as e: print("missing", e)
stack = [1]
for tok in "2 3 + 4 *".split():
    if tok.isdigit(): stack.append(int(tok))
    else:
        b, a = stack.pop(), stack.pop()
        stack.append({"+": operator.add, "*": operator.mul}[tok](a, b))
print(stack)
g = {"a": ["b", "c"], "b": ["d"], "c": ["d"], "d": []}
seen, todo = [], collections.deque(["a"])
while todo:
    n = todo.popleft()
    if n in seen: continue
    seen.append(n); todo.extend(g[n])
print("->".join(seen))
