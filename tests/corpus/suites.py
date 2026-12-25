"""Runs the test suites of other projects with and without howcome, and compares test by test.

    python tests/corpus/suites.py FOLDER [name...]

FOLDER holds one unpacked source package per folder. Their dependencies must be installed; the projects
themselves should not be, so that their own code is recorded along with their tests.
"""

import concurrent.futures as cf
import json
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

REPO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
LIMIT = int(os.environ.get("LIMIT", "1500"))


def suite(path, recorded):
    """{test: outcome} and the time it took."""
    src = os.path.join(path, "src")
    paths = [src] if os.path.isdir(src) else [path]
    env = {**os.environ, "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": os.pathsep.join([*paths, *([REPO] if recorded else [])])}
    with tempfile.TemporaryDirectory() as d:
        xml = os.path.join(d, "r.xml")
        cmd = [sys.executable, "-m"]
        if recorded:
            cmd += ["howcome", "--no-open", "-o", os.path.join(d, "r.html"), "-m"]
        tests = next((t for t in ("tests", "test", "testing") if os.path.isdir(os.path.join(path, t))), ".")
        cmd += ["pytest", "-q", "-p", "no:cacheprovider", "--tb=short", "--junitxml", xml, tests]
        t = time.time()
        try:
            p = subprocess.run(cmd, cwd=path, env=env, capture_output=True, text=True, timeout=LIMIT, stdin=subprocess.DEVNULL, errors="replace")
        except subprocess.TimeoutExpired:
            return None, LIMIT, "too slow"
        took = time.time() - t
        if not os.path.exists(xml):
            return None, took, (p.stdout + p.stderr)[-1500:]
        out = {}
        for c in ET.parse(xml).getroot().iter("testcase"):
            bad = [x for x in c if x.tag in ("failure", "error", "skipped")]
            name = f"{c.get('classname')}::{c.get('name')}"
            out[name] = (bad[0].tag if bad else "passed", (bad[0].get("message") or "")[:300] if bad else "")
        return out, took, p.stdout[-300:]


def compare(path):
    a, ta, note = suite(path, False)
    if not a:
        return {"name": os.path.basename(path), "skip": note}
    b, tb, note = suite(path, True)
    if b is None:
        return {"name": os.path.basename(path), "tests": len(a), "native": ta, "skip": note}
    diff = {k: (a.get(k, ("missing", ""))[0], b.get(k, ("missing", ""))) for k in {**a, **b} if a.get(k, (0,))[0] != b.get(k, (0,))[0]}
    return {"name": os.path.basename(path), "tests": len(a), "passed": sum(v[0] == "passed" for v in a.values()), "native": ta, "recorded": tb, "differ": diff}


def main():
    root = os.path.abspath(sys.argv[1])
    names = sys.argv[2:] or sorted(os.listdir(root))
    total = differ = 0
    with cf.ThreadPoolExecutor(int(os.environ.get("JOBS", "2"))) as ex:
        for r in ex.map(compare, [os.path.join(root, n) for n in names]):
            if "skip" in r:
                print(f"{r['name']}: skipped, {r['skip'].strip()[-300:]!r}", flush=True)
                continue
            total += r["tests"]
            differ += len(r["differ"])
            print(f"{r['name']}: {r['tests']} tests, {r['passed']} pass, {len(r['differ'])} differ, {r['native']:.0f} s and {r['recorded']:.0f} s", flush=True)
            for k, (x, y) in list(r["differ"].items())[:8]:
                print(f"    {k}: {x}, then {y[0]}: {y[1][:200]!r}", flush=True)
    print(json.dumps({"tests": total, "differ": differ}))


if __name__ == "__main__":
    main()
