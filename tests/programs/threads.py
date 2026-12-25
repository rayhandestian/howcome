import threading, queue, weakref, signal, time, subprocess, sys, platform, traceback, ast, inspect, types
q = queue.Queue()
def worker(k):
    while (x := q.get()) is not None:
        res.append(x * k)
res = []
t = threading.Thread(target=worker, args=(3,)); t.start()
for i in range(3): q.put(i + 1)
q.put(None); t.join()
print(sorted(res))
r = subprocess.run([sys.executable, "-c", "print(6 * 7)"], capture_output=True, text=True)
print(r.stdout.strip(), r.returncode)
def boom(n):
    return 10 // n
try: boom(0)
except ZeroDivisionError as e:
    print(type(e).__name__, traceback.format_exc().splitlines()[-1])
print(ast.literal_eval("[1, 2, {'a': 3}]")[2]["a"], eval("2 + x", {"x": 5}))
ns = {}; exec("def h(v):\n    return v + 4", ns); print(ns["h"](3))
print(list(inspect.signature(boom).parameters), callable(boom))
lock = threading.Lock()
with lock: print("locked", lock.locked())
e = threading.Event(); e.set(); print(e.is_set(), e.wait(1))
class Temp:
    def __enter__(self): self.v = 5; return self
    def __exit__(self, *a): print("exit", a[0] is None); return True
with Temp() as tt:
    print(tt.v + 1); raise RuntimeError("swallowed")
print("still here")
