"""Runs CPython's own tests with every line of the test file recorded, and compares with a normal run.

    python tests/corpus/cpython.py FOLDER_WITH_test_PACKAGE [names...]

FOLDER must hold the `test` package of the same Python version (Lib/ of a CPython checkout).
"""

import concurrent.futures as cf
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = """
test_grammar test_generators test_genexps test_listcomps test_setcomps test_dictcomps test_scope test_closure test_class
test_dict test_list test_tuple test_set test_deque test_defaultdict test_ordered_dict test_enumerate test_range test_slice
test_fstring test_str test_format test_unpack test_unpack_ex test_named_expressions test_patma test_with test_contextlib
test_exceptions test_raise test_exception_group test_except_star test_exception_variations test_decorators test_descr
test_property test_super test_metaclass test_dataclasses test_enum test_abc test_funcattrs test_call test_extcall
test_keywordonlyarg test_positional_only_arg test_lambda test_int test_float test_bool test_complex test_binop test_augassign
test_compare test_contains test_richcmp test_operator test_iter test_itertools test_functools test_heapq test_bisect
test_collections test_counter test_copy test_json test_csv test_re test_textwrap test_string test_string_literals test_pprint
test_reprlib test_random test_statistics test_fractions test_decimal test_coroutines test_asyncgen test_yield_from
test_global test_nonlocal test_builtin test_isinstance test_types test_typing test_weakref test_weakset test_userdict
test_userlist test_userstring test_opcodes test_pow test_sort test_long test_math test_datetime test_calendar test_io
test_stringprep test_tokenize test_ast test_keyword test_struct test_array test_bytes test_memoryview test_hash test_index
test_int_literal test_eof test_syntax test_print test_sys test_traceback test_warnings test_logging test_argparse test_shlex
test_configparser test_html test_htmlparser test_difflib test_graphlib test_queue test_threading test_sched test_dis
""".split()


BOOT = """
import sys, unittest, importlib, os
mode, name, root = sys.argv[1:4]
sys.path.insert(0, root)
sys.argv = [name]
if mode == "recorded":
    sys.path.insert(0, {repo!r})
    import types
    from howcome import run, rewrite, runtime
    from howcome.run import Finder, Lines, LINES, hide_from_callers, hide_recorder
    lose = os.environ.get("LOSE")  # recording runs out of memory after this many events
    runtime.EVERY = int(lose or runtime.EVERY)
    run.reset()
    LINES[0] = Lines()
    runtime.ST.budget = 0 if lose else 12_000_000
    f = Finder([os.path.join(os.path.realpath(os.path.join(root, "test")))])
    only = "test." + name
    def mine(path, real=os.path.realpath(os.path.join(root, "test", name))):
        p = os.path.realpath(path)
        return p == real + ".py" or p.startswith(real + os.sep)
    f.mine = mine
    sys.meta_path.insert(0, f)
    hide_recorder()
    hide_from_callers()
    sys.setrecursionlimit(3000)
s = unittest.defaultTestLoader.loadTestsFromName("test." + name)
r = unittest.TextTestRunner(verbosity=0).run(s)
def ids(xs): return sorted({{str(x[0]) if not hasattr(x[0], "test_case") else str(x[0].test_case) for x in xs}})
import json
print("RESULT" + json.dumps([r.testsRun, ids(r.failures), ids(r.errors)]))
"""


def once(mode, name, root, timeout):
    env = dict(os.environ, PYTHONHASHSEED="0", PYTHONDONTWRITEBYTECODE="1")
    try:
        p = subprocess.run(
            [sys.executable, "-c", BOOT.format(repo=os.path.join(HERE, "..", "..")), mode, name, root],
            capture_output=True, text=True, timeout=timeout, env=env, errors="replace", stdin=subprocess.DEVNULL, cwd="/tmp",
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return None, "timed out"
    m = re.search(r"^RESULT(.*)$", p.stdout, re.M)
    return (json.loads(m.group(1)) if m else None), p.stderr


def check(name, root):
    a, _ = once("native", name, root, 200)
    if a is None or a[0] == 0:
        return name, None, None, [], ""
    b, err = once("recorded", name, root, 500)
    if b is None:
        return name, a, None, [], err[-600:]
    bad = sorted(set(b[1] + b[2]) - set(a[1] + a[2]))
    return name, a, b, bad, err


def main():
    root = os.path.abspath(sys.argv[1])
    names = sys.argv[2:] or [n for n in NAMES if os.path.exists(os.path.join(root, "test", n + ".py")) or os.path.isdir(os.path.join(root, "test", n))]
    total = failed = files = 0
    rows = []
    with cf.ThreadPoolExecutor(int(os.environ.get("JOBS", "2"))) as ex:
        for name, a, b, bad, err in ex.map(lambda n: check(n, root), names):
            if a is None:
                print(f"{name}: does not run here natively")
                continue
            files += 1
            if b is None:
                print(f"{name}: NO RESULT when recorded ({a[0]} tests)", err.strip()[-300:].replace("\n", " | "), flush=True)
                rows.append([name, a[0], None, []])
                continue
            total += a[0]
            failed += len(bad)
            rows.append([name, a[0], b[0], bad])
            print(f"{name}: {a[0]} tests, {len(bad)} differ", flush=True)
            for x in bad:
                print("     ", x)
            if len(names) < 4:
                print(err[-6000:])
    print(f"{files} files, {total} tests, {failed} behave differently when recorded")
    json.dump(rows, open(os.environ.get("OUT", "/tmp/cpython.json"), "w"))


if __name__ == "__main__":
    main()
