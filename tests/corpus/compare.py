"""Compares every .py file under a folder: native run against recorded run.

    python tests/corpus/compare.py FOLDER [substring of the path] [-j N]

EVERY=5 in the environment takes every fifth program.
"""

import concurrent.futures as cf
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ONE = os.path.join(HERE, "one.py")
SKIP = ("web_programming", "/scripts/", "__init__", "/docs/")


def once(mode, path, timeout, root):
    env = dict(os.environ, PYTHONHASHSEED="0", MPLBACKEND="Agg", SDL_VIDEODRIVER="dummy", ROOT=root, PYTHONDONTWRITEBYTECODE="1")
    t = time.time()
    with tempfile.TemporaryDirectory() as d:
        try:
            p = subprocess.run(
                [sys.executable, ONE, mode, path], capture_output=True, text=True, timeout=timeout, env=env, cwd=os.path.dirname(path), stdin=subprocess.DEVNULL, errors="replace",
            )
        except subprocess.TimeoutExpired:
            return None, time.time() - t
    out = re.sub(r"0x[0-9a-f]{6,}", "0x…", p.stdout)
    # doctest prints tracebacks after the run, when the recorder no longer hides its own frames in them.
    out = re.sub(r' +File "[^"]*/howcome/\w+\.py", line .*\n(?: +.*\n)?(?: +[~^]+\n)?', "", out)
    if p.returncode:
        out += "\nRC %d %s" % (p.returncode, p.stderr[-1500:])
    return out, time.time() - t


def check(path, root):
    a, ta = once("native", path, 3, root)
    if a is None:
        return path, "native too slow", ta, 0, ""
    if "ERROR ModuleNotFoundError" in a or "ERROR ImportError" in a:
        return path, "needs a package", ta, 0, ""
    b, tb = once("native", path, 16, root)
    if a != b:
        return path, "not repeatable", ta, 0, ""
    c, tc = once("recorded", path, 150, root)
    if c is None:
        return path, "recorded too slow", ta, tc, ""
    if c == a:
        return path, "same", ta, tc, ""
    import difflib

    d = "\n".join(list(difflib.unified_diff(a.split("\n"), c.split("\n"), "native", "recorded", lineterm="", n=0))[:40])
    return path, "different", ta, tc, d


def main():
    root = os.path.abspath(sys.argv[1])
    only = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] != "-j" else ""
    jobs = int(sys.argv[sys.argv.index("-j") + 1]) if "-j" in sys.argv else 2
    paths = []
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            if f.endswith(".py") and only in p and not any(s in p for s in SKIP):
                paths.append(p)
    paths.sort()
    paths = paths[int(os.environ.get("FROM", "0")) :: int(os.environ.get("EVERY", "1"))]
    tally, rows = {}, []
    with cf.ThreadPoolExecutor(jobs) as ex:
        for path, verdict, ta, tc, d in ex.map(lambda p: check(p, root), paths):
            tally[verdict] = tally.get(verdict, 0) + 1
            rows.append((os.path.relpath(path, root), verdict, round(ta, 2), round(tc, 2)))
            if verdict in ("different", "recorded too slow"):
                print("==", rows[-1], flush=True)
                print(d[:1800], flush=True)
    print(tally)
    json.dump(rows, open(os.environ.get("OUT", "/tmp/compare.json"), "w"))


if __name__ == "__main__":
    main()
