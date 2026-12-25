"""The page (JavaScript) and the terminal (Python) must tell the same story.

Asks both about words all over the output of the examples and compares the steps.
"""

import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

from howcome.tell import Tale  # noqa: E402

EXAMPLES = {
    "bill": "bill.py",
    "crash": "standings.py",
    "log": "summary.py",
    "interpreter": "bf.py",
    "sphere": "sphere.py",
}
JS = """
const fs = require("fs");
const { Trace } = require(process.argv[2]);
const t = new Trace(JSON.parse(fs.readFileSync(process.argv[3], "utf8")));
const asks = JSON.parse(fs.readFileSync(0, "utf8"));
console.log(JSON.stringify(asks.map(([o, p]) => {
  const k = t.token(o, p);
  if (!k) return null;
  const path = t.path(k.e, k.ea, k.eb);
  const steps = t.steps(path);
  return {
    token: [k.a, k.b, k.e],
    steps: steps.map((s) => [s.kind, s.root, s.because, (s.kept ?? []).length, s.kind === "input" ? "" : t.pieces(s.root).map((q) => q.text).join("")]),
    runs: t.runs(steps),
  };
})));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
@pytest.mark.parametrize("name", EXAMPLES)
def test_agree(name, tmp_path):
    trace = tmp_path / "trace.json"
    subprocess.run(
        [sys.executable, "-m", "howcome", "-q", "--json", str(trace), EXAMPLES[name]],
        cwd=os.path.join(ROOT, "examples", name), env={**os.environ, "PYTHONPATH": ROOT}, capture_output=True,
    )  # fmt: skip
    tale = Tale(json.loads(trace.read_text("utf-8")))
    asks = []
    for i, (_, text, _, _) in enumerate(tale.outs):
        step = max(1, len(text) // 150)
        asks += [[i, p] for p in range(0, len(text), step)]
    (tmp_path / "ask.js").write_text(JS)
    p = subprocess.run(
        ["node", str(tmp_path / "ask.js"), os.path.join(os.path.abspath(ROOT), "howcome", "viewer", "model.js"), str(trace)],
        input=json.dumps(asks), capture_output=True, text=True,
    )  # fmt: skip
    assert p.returncode == 0, p.stderr
    told = 0
    for (o, pos), js in zip(asks, json.loads(p.stdout)):
        t = tale.token(o, pos)
        if t is None:
            assert js is None
            continue
        a, b, e, ea, eb = t
        assert js["token"] == [a, b, e]
        steps = tale.steps(tale.path(e, ea, eb))
        mine = [
            [s["kind"], s["root"], bool(s["because"]), len(s["kept"]),
             "" if s["kind"] == "input" else "".join(q if q.__class__ is str else q[1] for q in tale.pieces(s["root"]))]
            for s in steps
        ]  # fmt: skip
        assert js["steps"] == mine
        assert js["runs"] == [list(r) for r in tale.runs(steps)]
        told += 1
    assert told > 5
