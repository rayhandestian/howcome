import contextlib, io, sys, time
@contextlib.contextmanager
def tag(name):
    print(f"<{name}>")
    try: yield name * 2
    finally: print(f"</{name}>")
with tag("b") as t:
    print(t)
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    print("inner", 5 * 2)
print(buf.getvalue().upper().strip() + "!")
sys.stdout.write("raw %d\n" % 7)
def deco(k):
    def wrap(f):
        def g(*a): return f(*a) + k
        return g
    return wrap
@deco(10)
def f(x): return x * 3
print(f(2))
def rec(n, acc=()):
    return acc if n == 0 else rec(n // 2, (n % 2,) + acc)
print(rec(10), int("".join(map(str, rec(10))), 2))
match (1, [2, 3], {"k": "v"}):
    case (a, [b, *rest], {"k": v}) if a < b: print("m", a + b, rest, v)
    case _: print("no")
x = y = 3; y += 1; x, y = y, x; print(x, y)
if (n := len("abcd")) > 3: print(n)
print([i for i in range(10) if i % 3 == 0 if i > 2], 5 if x > y else 6)
