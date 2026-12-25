"""When the memory for recording runs out, the program must not notice."""

import json
import shutil

import pytest
import test_exact
import test_told
from helpers import record
from test_agree import compare

from howcome import runtime

STARS = """
import itertools
def f(*a, **k):
    return a, k
t = (1, 2, 3)
d = {"b": 2}
print(f(*t), f(0, *t, 4, a=1, **d), f(**d, **{"c": 3}))
print(list(zip(*[[1, 2], [3, 4], [5, 6]])), max(*t), "{} {}".format(*t), "{b}".format(**d))
print([*t, 5], (*t, *t), {*t, 9}, {**d, "x": 1}, "%s %s" % (1, 2))
a, *b = t
print(a, b, list(itertools.zip_longest(*itertools.tee(t), [7], fillvalue=0)))
for i, (x, *y) in enumerate([(1, 2, 3), "abc"]):
    print(i, x, *y, sep="-")
print(sorted({**d, "a": 0}.items(), key=lambda p: p[1]), [*map(str, t)], dict(zip("ab", t)))
"""
PROGRAMS = {f"told: {k}": (s, {}, "") for k, (s, _, _) in test_told.CASES.items()}
for k, (s, data, _) in test_exact.CASES.items():
    PROGRAMS[f"exact: {k}"] = (s, {}, "one\ntwo\n") if data is None else (s, {"data.txt": data.replace("«", "").replace("»", "")}, "")
PROGRAMS["stars"] = (STARS, {}, "")


@pytest.mark.parametrize("name", PROGRAMS)
def test_lost(name, monkeypatch, tmp_path):
    usual, out = record(*PROGRAMS[name])
    for n in (1, 9, 50):
        monkeypatch.setattr(runtime, "EVERY", n)
        monkeypatch.setattr(runtime.ST, "budget", 0)
        r, same = record(*PROGRAMS[name])
        assert same == out
        assert repr(r.error and r.error[0]) == repr(usual.error and usual.error[0])
        if shutil.which("node"):
            compare(json.loads(json.dumps(r.packed)), tmp_path)
    if name == "stars":
        assert r.lost_at is not None
