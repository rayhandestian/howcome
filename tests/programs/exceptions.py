import os, tempfile
name = os.path.join(tempfile.mkdtemp(), "numbers.txt")
try:
    n = int("12x")
except ValueError as e:
    n = -1
    print("bad:", e)
else:
    print("ok")
finally:
    print("done", n)
class E2(Exception):
    pass
def check(v, limit=10):
    if v > limit:
        raise E2(f"{v} is over {limit}")
    return v
for v in (5, 15):
    try:
        print(check(v))
    except E2 as e:
        print("no:", e, e.args[0][:2])
assert n == -1, "never"
with open(name, "w") as f:
    f.write("one\ntwo\nthree\n")
with open(name) as f:
    lines = [l.rstrip() for l in f]
print(len(lines), lines[1], sum(map(len, lines)))
