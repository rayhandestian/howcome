"""The page (JavaScript) and the terminal (Python) must tell the same story.

Asks both about words all over the output of the examples and compares the steps.
"""

import json
import os
import shutil
import subprocess
import sys

import pytest
from helpers import record
from test_told import CASES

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
const { Trace, real } = require(process.argv[2]);
const t = new Trace(JSON.parse(fs.readFileSync(process.argv[3], "utf8")));
const { asks, text } = JSON.parse(fs.readFileSync(0, "utf8"));
const at = text && t.find(text);
const found = at && t.token(at.out, at.pos);
console.log(real(JSON.stringify({ found: found && [found.a, found.b, found.e], answers: asks.map(([o, p]) => {
  const k = t.token(o, p);
  if (!k) return null;
  const path = t.path(k.e, k.ea, k.eb);
  const steps = t.steps(path);
  return {
    token: [k.a, k.b, k.e],
    steps: steps.map((s, j) => [
      s.kind, s.root, s.because ? (s.left ? 2 : s.path[0].out ? 3 : 1) : 0, s.because ? s.of : -1, (s.kept ?? []).length,
      s.kind === "input" ? "" : t.pieces(s.root).map((q) => q.text).join(""),
      t.brief(t.nodes[t.node(s.root).stmt]), (t.excerpt(s) ?? []).join(""), t.inner(s), t.times(s.path[0].e), t.fills(s.root).n, t.filter(s), t.sieved(s), s.held.length, s.came, s.path.map((p) => t.written(p.e, p.made)), t.broke(steps, s), s.because && s.left ? t.often(steps.slice(0, j + 1), s) : 0, t.origins(s).map((o) => [o.how, o.q, o.who]),
    ]),
    runs: t.runs(steps),
  };
}) })));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
@pytest.mark.parametrize("name", EXAMPLES)
def test_examples(name, tmp_path):
    trace = tmp_path / "trace.json"
    subprocess.run(
        [sys.executable, "-m", "howcome", "-q", "--json", str(trace), EXAMPLES[name]],
        cwd=os.path.join(ROOT, "examples", name), env={**os.environ, "PYTHONPATH": ROOT}, capture_output=True,
    )  # fmt: skip
    assert compare(json.loads(trace.read_text("utf-8")), tmp_path) > 5


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
@pytest.mark.parametrize("name", CASES)
def test_small_programs(name, tmp_path):
    source, text, _ = CASES[name]
    assert compare(json.loads(json.dumps(record(source)[0].packed)), tmp_path, text) > 0


def compare(trace, tmp_path, text=None):
    """Asks page and terminal the same questions; gives how many had an answer."""
    tale = Tale(trace)
    asks = []
    for i, (_, out, _, _) in enumerate(tale.outs):
        step = max(1, len(out) // 150)
        asks += [[i, p] for p in range(0, len(out), step)]
    (tmp_path / "trace.json").write_text(json.dumps(trace), "utf-8")
    (tmp_path / "ask.js").write_text(JS)
    p = subprocess.run(
        ["node", str(tmp_path / "ask.js"), os.path.join(os.path.abspath(ROOT), "howcome", "viewer", "model.js"), str(tmp_path / "trace.json")],
        input=json.dumps({"asks": asks, "text": text}), capture_output=True, text=True,
    )  # fmt: skip
    assert p.returncode == 0, p.stderr
    told = 0
    said = json.loads(p.stdout)
    if text:
        assert said["found"] == list(tale.find(text)[1][:3])
    for (o, pos), js in zip(asks, said["answers"]):
        t = tale.token(o, pos)
        if t is None:
            assert js is None
            continue
        a, b, e, ea, eb = t
        assert js["token"] == [a, b, e]
        steps = tale.steps(tale.path(e, ea, eb))
        mine = [
            [s["kind"], s["root"], s["because"], s["of"] if s["because"] else -1, len(s["kept"]),
             "" if s["kind"] == "input" else "".join(q if q.__class__ is str else q[1] for q in tale.pieces(s["root"])),
             tale.brief(tale.nodes[tale.node(s["root"]).stmt]), "".join(tale.excerpt(s) or ()), tale.inner(s),
             tale.times(s["path"][0][0]), tale.fills(s["root"])[0], tale.filter(s), (z := tale.sieved(s)) and list(z),
             len(s["held"]), s["came"], [tale.written(p[0], p[3]) for p in s["path"]], tale.broke(steps, s),
             tale.often(steps[:j + 1], s) if s["because"] == 2 else 0, [list(o) for o in tale.origins(s, set())]]
            for j, s in enumerate(steps)
        ]  # fmt: skip
        assert js["steps"] == mine
        assert js["runs"] == [list(r) for r in tale.runs(steps)]
        told += 1
    return told
