"""Programs that fail, or that look at their own stack, must say the same as under plain Python.

errors.txt holds small programs with --- between them. Output, exit code and traceback are compared,
down to the carets.
"""

import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "errors.txt"), encoding="utf-8") as f:
    PROGRAMS = f.read().split("\n---\n")


def run(folder, *command):
    env = {**os.environ, "PYTHONPATH": os.path.join(HERE, "..")}
    p = subprocess.run([sys.executable, *command, "p.py"], cwd=folder, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return p.returncode, p.stdout, re.sub(r"howcome: r\.html\n", "", p.stderr)


@pytest.mark.parametrize("i", range(len(PROGRAMS)))
def test_same_error(i, tmp_path):
    if PROGRAMS[i].startswith("# not on 3.10") and sys.version_info < (3, 11):
        pytest.skip("Python 3.10 blames another line of an assert")
    (tmp_path / "p.py").write_text(PROGRAMS[i], "utf-8")
    assert run(tmp_path, "-m", "howcome", "--no-open", "-o", "r.html") == run(tmp_path)
