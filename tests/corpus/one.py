"""Runs one file and its doctests, natively or recorded, and prints a transcript to compare."""

import doctest
import io
import os
import random
import sys
import traceback

mode, path = sys.argv[1], sys.argv[2]
sys.path.insert(0, os.path.dirname(os.path.abspath(path)))
source = open(path, encoding="utf-8").read()
random.seed(1)
sys.argv = [path]
sys.stdin = io.StringIO("3\n1 2 3\n4\n5\n")
if mode == "native":
    import types

    m = types.ModuleType("__main__")
    m.__file__ = path
    sys.modules["__main__"] = m
    error = None
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(3000)
    try:
        exec(compile(source, path, "exec", dont_inherit=True), m.__dict__)
    except SystemExit as e:
        print("exit", e.code)
    except BaseException as e:
        error = e
else:
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
    import howcome.runtime as rt
    from howcome.run import run

    if "LOSE" in os.environ:  # recording runs out of memory after this many events
        rt.EVERY, rt.ST.budget = int(os.environ["LOSE"]), 0
    r = run(source, path, roots=[os.environ.get("ROOT", os.path.dirname(path))])
    m, error = r.module, r.error and r.error[0]
    sys.modules["__main__"] = m
    if r.exited:
        print("exit", r.code)
if error is not None:
    print("ERROR", type(error).__name__, error)
    if "-v" in sys.argv or os.environ.get("TB"):
        traceback.print_exception(error)
random.seed(2)
sys.setrecursionlimit(9000)
runner = doctest.DocTestRunner(verbose=False)
for t in doctest.DocTestFinder(exclude_empty=True).find(m, "m", module=False, globs=dict(m.__dict__)):
    if t.examples:
        out = io.StringIO()
        runner.run(t, out=out.write)
        print(t.name, runner.tries if hasattr(runner, "tries") else "", "ok" if not out.getvalue() else "FAILED")
        if out.getvalue():
            print(out.getvalue()[:3000])
print("doctests", runner.summarize(verbose=False))
