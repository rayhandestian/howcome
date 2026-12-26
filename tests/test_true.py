"""Are the answers true? See corpus/truth.py: a literal is changed, and the answers for the words that
come out different have to name it."""

import glob
import os
import shutil
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "corpus"))
import truth  # noqa: E402

PROGRAMS = {os.path.basename(p)[:-3].strip("_"): p for p in sorted(glob.glob(os.path.join(HERE, "programs", "*.py")))}
# What howcome is known not to see: an element of a list stays as it is because another one was changed
# instead; names of files that come back from the file system; what went through a compressed file.
KNOWN = {"containers": 1, "files": 5}


@pytest.mark.parametrize("name", PROGRAMS)
def test_causes(name, monkeypatch, tmp_path):
    monkeypatch.setenv("TRIES", os.environ.get("TRIES", "6"))
    # A changed literal can be the name of a file, so this is done on a copy.
    copy = shutil.copytree(os.path.join(HERE, "programs"), tmp_path / "programs")
    r = truth.child(os.path.join(copy, os.path.basename(PROGRAMS[name])))
    assert "skip" not in r, r
    assert r["literals"] and r["hit"]
    assert r["miss"] <= KNOWN.get(name, 0), r["misses"]
