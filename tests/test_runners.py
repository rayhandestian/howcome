"""Failing tests under pytest and unittest: the same report as without howcome, and answers about it."""

import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SHOP = """def price(n, each):
    total = n * each
    if n > 10:
        total *= 0.9
    return total
"""
PYTEST = """import pytest
from shop import price

@pytest.fixture
def items():
    return [("nut", 3), ("bolt", 5), ("nut", 4)]

def stock(items):
    have = {}
    for name, n in items:
        have[name] = have.get(name, 0) + n
    return have

def test_stock(items):
    assert stock(items) == {"nut": 8, "bolt": 5}

@pytest.mark.parametrize("n, want", [(1, 3), (11, 33)])
def test_price(n, want):
    print("asked for", n * 100)
    assert price(n, 3) == want, "wrong price"

def test_error():
    int("4x")

def test_lines():
    word = "nut"
    assert (
        word.upper() ==
        word.title()
    ), (
        "no " +
        word.lower()
    )

def test_more_lines():
    word = "nut"
    assert(word
        .upper()
        .isupper() and price(
            1, 2
        ) == 3)
"""
MORE = """import unittest

class Test(unittest.TestCase):
    def test_parts(self):
        for n in (1, 2):
            with self.subTest(n=n):
                self.assertEqual(n, 1)

def test_captured():
    n = 5
    get = lambda: n
    assert get() == 11 or any(n > i for i in range(5, 7))

def test_missing():
    d = {}
    d["b"] += 1

def test_cause():
    try:
        1 / 0
    except ZeroDivisionError as e:
        raise KeyError("k") from e
"""
UNITTEST = """import unittest
from shop import price

class Test(unittest.TestCase):
    def test_price(self):
        self.assertEqual(price(20, 3), 60)

    def test_list(self):
        self.assertEqual([i * i for i in range(4)], [0, 1, 4, 10])

if __name__ == "__main__":
    unittest.main()
"""


def run(folder, *command):
    env = {**os.environ, "PYTHONPATH": os.path.join(HERE, ".."), "PYTHONDONTWRITEBYTECODE": "1"}
    p = subprocess.run([sys.executable, "-m", *command], cwd=folder, env=env, capture_output=True, text=True)
    return p.returncode, re.sub(r"in \d+\.\d+s|0x[0-9a-f]+", "", p.stdout + p.stderr).replace("howcome: r.html\n", "")


def folder(tmp_path):
    for name, text in {"shop.py": SHOP, "test_shop.py": PYTEST, "ut.py": UNITTEST}.items():
        (tmp_path / name).write_text(text, "utf-8")
    return tmp_path


def why(tmp_path, text, *command):
    return run(tmp_path, "howcome", "-q", "--why", text, *command)[1]


def test_pytest(tmp_path):
    d = folder(tmp_path)
    command = ["pytest", "-q", "-p", "no:cacheprovider", "test_shop.py"]
    plain = run(d, *command)
    assert plain[0] == 1
    assert run(d, "howcome", "--no-open", "-o", "r.html", "-m", *command) == plain
    said = why(d, "29.7", "-m", *command)
    assert "shop.py:4: total *= 0.9" in said and "33 *= 0.9" in said and "only because `n > 10` was True" in said
    said = why(d, "'nut': 7", "-m", *command)
    assert "How come 7?" in said and "3 + 4" in said
    assert 'print("asked for", n * 100)' in why(d, "1100", "-m", *command)
    assert "int(\"4x\")" in why(d, "4x", "-m", *command)


def test_pytest_styles(tmp_path):
    (tmp_path / "test_more.py").write_text(MORE, "utf-8")
    for style in ("-l", "--tb=long", "--tb=short", "--tb=native"):
        command = ["pytest", "-q", "-p", "no:cacheprovider", style, "test_more.py"]
        assert run(tmp_path, "howcome", "--no-open", "-o", "r.html", "-m", *command) == run(tmp_path, *command)
    assert "n = 5" in why(tmp_path, "5 == 11", "-m", "pytest", "-p", "no:cacheprovider", "test_more.py")


def test_unittest(tmp_path):
    d = folder(tmp_path)
    plain = run(d, "unittest", "ut")
    assert run(d, "howcome", "--no-open", "-o", "r.html", "-m", "unittest", "ut") == plain
    assert "shop.py:4: total *= 0.9" in why(d, "54.0", "-m", "unittest", "ut")
    assert "3 * 3" in why(d, "9]", "ut.py")


def test_the_example():
    said = why(os.path.join(HERE, "..", "examples", "test"), "20.2", "-m", "pytest", "-p", "no:cacheprovider", "test_cart.py")
    assert "self.items is the default on cart.py:5, which was made once and is shared by all calls" in said


def test_exit_functions(tmp_path):
    (tmp_path / "p.py").write_text("import atexit\natexit.register(lambda: print('bye', 3 + 4))\nprint('end')\n", "utf-8")
    assert "line 2: print('bye', 3 + 4)" in why(tmp_path, "7", "p.py")


def test_nowhere_to_write(tmp_path):
    (tmp_path / "p.py").write_text("print(1)\n", "utf-8")
    assert run(tmp_path, "howcome", "-o", "no/r.html", "p.py") == (2, "howcome: cannot write to no/r.html\n")
