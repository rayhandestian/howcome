"""Asks the page (JavaScript) and the terminal (Python) the same questions about many programs, and compares the steps.

    python tests/corpus/agree.py FOLDER_OR_FILE...

Up to 150 questions are asked about each stream of a program's output. EVERY=10 takes every tenth program.
"""

import json
import os
import pathlib
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [ROOT, os.path.dirname(HERE)]

from test_agree import compare  # noqa: E402


def programs(places):
    for p in map(pathlib.Path, places):
        yield from sorted(p.rglob("*.py")) if p.is_dir() else [p]


def main():
    asked = answers = differ = 0
    env = {**os.environ, "PYTHONPATH": ROOT}
    for path in list(programs(sys.argv[1:]))[:: int(os.environ.get("EVERY", 1))]:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            trace = tmp / "recorded.json"
            try:
                subprocess.run(
                    [sys.executable, "-m", "howcome", "-q", "--json", str(trace), path.name], cwd=path.parent or ".",
                    env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=60,
                )  # fmt: skip
            except subprocess.TimeoutExpired:
                continue
            if not trace.exists():
                continue
            asked += 1
            try:
                answers += compare(json.loads(trace.read_text("utf-8")), tmp)
            except AssertionError as e:
                differ += 1
                print(f"{path}: {str(e).splitlines()[0] if str(e) else 'they differ'}", flush=True)
    print(f"{asked} programs, {answers} answers, {differ} programs with a difference")
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
