"""Do the values in the answers belong together? An answer shows an expression with its values filled in, as in
`3 * 4 gave 12`. This evaluates all of those that a program leaves behind, and compares.

    python tests/corpus/filled.py FOLDER_OR_FILE...

What is cut short ("…"), and objects that are not written as Python would read them, are left out. EVERY=10 takes
every tenth program, JOBS=4 runs four at a time.
"""

import ast
import builtins
import collections
import concurrent.futures as cf
import contextlib
import datetime
import decimal
import io
import math
import os
import pathlib
import subprocess
import sys
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

KINDS = {"op", "sub", "ifexp", "bool", "test", "call", "tuple", "list", "dict", "set", "slice"}
CALLS = "len sum min max sorted abs round int float str bool list dict tuple set frozenset range divmod any all repr ord chr hex bin"
NAMES = {n: getattr(builtins, n) for n in CALLS.split()} | {
    "math": math, "datetime": datetime, "Decimal": decimal.Decimal, "inf": math.inf, "nan": math.nan,
    "Counter": collections.Counter, "deque": collections.deque,
}  # fmt: skip


def expressions(tale):
    """(line, kind, expression with its values, what came out), each once."""
    seen = set()
    for e, k in enumerate(tale.k):
        nd = tale.node(e)
        if k not in KINDS or not nd.l0 or k == "call" and nd.label not in NAMES or k == "test" and nd.kind in ("case", "match", "call"):
            continue
        pieces = tale.pieces(e)
        if not any(p.__class__ is tuple for p in pieces):
            continue
        source = "".join(p if p.__class__ is str else tale.show(p[0], 10**9) for p in pieces)
        if nd.kind == "assert":
            source = source[6:].split(",")[0]
        gave = tale.show(e, 10**9)
        if "…" not in source + gave and (source, gave) not in seen:
            seen.add((source, gave))
            yield nd.l0, k, source, gave


def child(path):
    from howcome import run, trace, tell

    os.chdir(os.path.dirname(os.path.abspath(path)))
    sys.path.insert(0, os.getcwd())
    sys.stdin = io.StringIO("3\n1 2 3\n4\n5\n")
    sys.setrecursionlimit(3000)
    warnings.simplefilter("ignore")
    with open(path, encoding="utf-8") as f, open(os.devnull, "w") as quiet, contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
        r = run.run(f.read(), path, [])
    n = 0
    for line, kind, source, gave in expressions(tell.Tale(trace.pack(r, None))):
        try:
            tree = ast.parse(f"({source})", mode="eval")
        except SyntaxError:
            continue  # such as <function f>
        if {x.id for x in ast.walk(tree) if isinstance(x, ast.Name)} - set(NAMES):
            continue
        # Of dictionaries, only their contents are shown, and not that they are a Counter or have a default. And the
        # values of an `is` are the same object no more.
        if any(isinstance(x, (ast.Is, ast.IsNot)) for x in ast.walk(tree)):
            continue
        try:
            got = eval(compile(tree, "answer", "eval"), dict(NAMES))
        except (KeyError, TypeError) as error:
            if "{" in source:
                continue
            got = error
        except Exception:
            continue
        if isinstance(got, (list, tuple)) and any(isinstance(x, ast.Set) for x in ast.walk(tree)):
            continue  # the order of a set depends on its history
        n += 1
        if kind == "test":
            got = bool(got)
        if isinstance(got, dict):
            got = dict(got)
        try:
            same = repr(got) == gave or got != got or eval(gave, dict(NAMES)) == got
        except Exception:
            continue
        if not same:
            print(f"{path}:{line}: {source[:200]} is {got!r}, not {gave[:200]}")
    print("checked", n)


def main():
    if sys.argv[1] == "--child":
        return child(sys.argv[2])
    paths = [q.resolve() for p in map(pathlib.Path, sys.argv[1:]) for q in (sorted(p.rglob("*.py")) if p.is_dir() else [p])]
    programs = checked = wrong = 0

    def one(path):
        try:
            p = subprocess.run([sys.executable, __file__, "--child", str(path)], capture_output=True, text=True, timeout=90)
        except subprocess.TimeoutExpired:
            return ""
        return p.stdout

    with cf.ThreadPoolExecutor(int(os.environ.get("JOBS", 1))) as pool:
        for out in pool.map(one, paths[:: int(os.environ.get("EVERY", 1))]):
            *bad, last = out.splitlines() or [""]
            if last.startswith("checked"):
                programs += 1
                checked += int(last.split()[1])
                wrong += len(bad)
                print(*bad, sep="\n", end="\n" if bad else "", flush=True)
    print(f"{programs} programs, {checked} expressions, {wrong} that do not fit")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
