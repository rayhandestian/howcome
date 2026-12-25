"""Changes the input one character at a time and looks at which words of the output change.

The page's answer for each of those words must have marked that character, as a main cause or a weaker one.
"""

import json
import os
import re
import shutil
import subprocess

import pytest

from helpers import native, record
from test_exact import CASES

MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "howcome", "viewer", "model.js")
JS = """
const fs = require("fs");
const { Trace } = require(process.argv[2]);
const jobs = JSON.parse(fs.readFileSync(0, "utf8"));
console.log(JSON.stringify(jobs.map(({ trace, asks }) => {
  const t = new Trace(trace);
  const out = t.outs.findIndex((o) => o.name === "stdout");
  const src = t.sources.findIndex((s) => s.name === "data.txt");
  return asks.map(([pos, end, at]) => {
    // Every character of the word, since a word can come from several places.
    for (let p = pos; p < end; p++) {
      const k = t.token(out, p);
      if (!k) continue;
      for (const [a, b] of t.closure(k.e, k.ea, k.eb).inputs.get(src) ?? []) if (a <= at && at < b) return true;
    }
    return false;
  });
})));
"""
# In these the change makes the program choose at random, or not end where it did, for reasons outside it.
UNFAIR = {"choice", "random shuffle"}


def other(c):
    return "x" if c.isalpha() and c != "x" else "y" if c == "x" else str((int(c) + 1) % 10) if c.isdigit() else None


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_every_character_that_matters_is_marked(tmp_path):
    jobs, names = [], []
    for name, (source, data, _) in CASES.items():
        if data is None or name in UNFAIR:
            continue
        text = data.replace("«", "").replace("»", "")
        r, out = record(source, {"data.txt": text})
        words = [(m.start(), m.end(), m.group()) for m in re.finditer(r"\S+", out)]
        asks = []
        for i, c in enumerate(text):
            new = other(c)
            if new is None:
                continue
            try:
                got = native(source, {"data.txt": text[:i] + new + text[i + 1 :]})
            except Exception:  # the changed input is no longer valid for this program
                continue
            after = re.findall(r"\S+", got)
            if len(after) != len(words):
                continue
            asks += [[a, b, i] for (a, b, w), x in zip(words, after) if w != x]
        jobs.append({"trace": r.packed, "asks": asks})
        names.append((name, text, out))
    (tmp_path / "ask.js").write_text(JS)
    p = subprocess.run(
        ["node", str(tmp_path / "ask.js"), MODEL], input=json.dumps(jobs), capture_output=True, text=True, check=True
    )
    missed, total = [], 0
    for (name, text, out), job, answers in zip(names, jobs, json.loads(p.stdout)):
        for (a, b, i), ok in zip(job["asks"], answers):
            total += 1
            if not ok:
                missed.append(f"{name}: {text[:i]!r}[{text[i]!r}] changes {out[a:b]!r}")
    assert total > 300
    assert not missed, f"{len(missed)} of {total}: " + "; ".join(missed[:20])
