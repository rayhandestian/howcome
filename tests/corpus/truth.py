"""Are the answers true? Change one literal, run the program normally, and look at what changed.

For every word of output that came out different, howcome's answer for that word (recorded on the
unchanged program) has to name the literal. A miss is a cause that was not listed.

    python tests/corpus/truth.py FILE            one program, with details
    python tests/corpus/truth.py --all FOLDER    many programs, a summary as JSON lines

TRIES=40 in the environment changes up to 40 literals of each program instead of 12. EVERY=5 takes every fifth program, JOBS=4 runs four at a time.
"""

import ast
import concurrent.futures as cf
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import contextlib
import difflib
import doctest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
STDIN = "3\n1 2 3\n4\n5\n"
WORD = re.compile(r"\S+")


def native(source, path, timeout=10):
    env = dict(os.environ, PYTHONHASHSEED="0", MPLBACKEND="Agg", PYTHONDONTWRITEBYTECODE="1")
    boot = (
        "import sys,random,os;random.seed(1);p=sys.argv[1];s=open(sys.argv[2],encoding='utf-8').read();"
        "sys.argv=[p];sys.path[0]=os.path.dirname(p);"
        "import doctest;doctest.testmod=lambda *a,**k:doctest.TestResults(0,0);"  # its reports are not the program's
        "import types;m=types.ModuleType('__main__');m.__file__=p;sys.modules['__main__']=m;"
        "exec(compile(s,p,'exec',dont_inherit=True),m.__dict__)"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".py", encoding="utf-8") as f:
        f.write(source)
        f.flush()
        try:
            p = subprocess.run(
                [sys.executable, "-c", boot, path, f.name], input=STDIN.encode(), capture_output=True,
                timeout=timeout, env=env, cwd=os.path.dirname(path),
            )  # fmt: skip
        except subprocess.TimeoutExpired:
            return None
    return p.stdout.decode("utf-8", "replace"), p.returncode


def literals(source):
    """Literals worth changing: (node, replacement source)."""
    tree = ast.parse(source)
    skip = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            b = n.body
            if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant):
                skip.add(b[0].value)
        for f in ("annotation", "returns", "format_spec"):
            a = getattr(n, f, None)
            if a is not None:
                skip.update(ast.walk(a))
        if isinstance(n, ast.If) and "__name__" in ast.dump(n.test):
            skip.update(ast.walk(n.test))
        if isinstance(n, ast.JoinedStr):
            skip.update(v for v in n.values if isinstance(v, ast.Constant))
        if hasattr(ast, "Match") and isinstance(n, ast.match_case):
            skip.update(ast.walk(n.pattern))
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
            skip.add(n.value)
    out = []
    # In -1 the literal that howcome names begins at the minus sign.
    minus = {n.operand: n.col_offset for n in ast.walk(tree) if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub)}
    for n in ast.walk(tree):
        if not isinstance(n, ast.Constant) or n in skip or n.lineno != n.end_lineno:
            continue
        v = n.value
        if v is True or v is False:
            new = repr(not v)
        elif type(v) is int:
            new = repr(v + random.choice((1, 1, 2)))
        elif type(v) is float:
            new = repr(v * 1.5 + 0.25)
        elif type(v) is str and v and len(v) < 200:
            i = random.randrange(len(v))
            if v[i] in "{}%\\" or v[i].isspace():  # words are told apart by their spaces
                continue
            new = repr(v[:i] + random.choice("xqz7") + v[i + 1 :])
        else:
            continue
        n.start = minus.get(n, n.col_offset)
        out.append((n, new))
    return out


def replace(source, n, new):
    lines = source.split("\n")
    b = lines[n.lineno - 1].encode()
    lines[n.lineno - 1] = (b[: n.col_offset] + new.encode() + b[n.end_col_offset :]).decode()
    return "\n".join(lines)


def record(source, path):
    from howcome.run import run

    random.seed(1)
    doctest.testmod = lambda *a, **k: doctest.TestResults(0, 0)
    out = io.StringIO()
    sys.stdin = io.StringIO(STDIN)
    os.chdir(os.path.dirname(path))
    with contextlib.redirect_stdout(out):
        r = run(source, path)
    return r, out.getvalue()


def word_events(chunks):
    """[(word, start, [(event, offset) of its characters])] over the whole output."""
    text = "".join(t for t, _ in chunks)
    starts, n = [], 0
    for t, e in chunks:
        starts.append((n, n + len(t), e))
        n += len(t)
    out = []
    j = 0
    for m in WORD.finditer(text):
        a, b = m.span()
        while j < len(starts) and starts[j][1] <= a:
            j += 1
        evs = []
        k = j
        while k < len(starts) and starts[k][0] < b:
            s, _, e = starts[k]
            if e is not None:
                evs.append((e, max(a, s) - s, min(b, starts[k][1]) - s))
            k += 1
        out.append((m.group(), a, evs))
    return text, out


def causes(evs, strong=False):
    """Every event behind these characters."""
    from howcome.runtime import C, E, K, P, S, W, X
    from howcome.trace import parents

    seen = {}
    todo = []

    def add(e):
        if e is not None and id(e) not in seen:
            seen[id(e)] = e
            todo.append(e)

    def chars(e, a, b, depth=0):
        """Only the parts of a text that the characters a..b came from."""
        while e is not None:
            x = e[X]
            if x.__class__ is list:
                add_ctl(e)
                for s, t, q, o in x:
                    if q is not None and s < b and a < t:
                        if o >= 0:
                            lo, hi = max(a, s), min(b, t)
                            chars(q, o + lo - s, o + hi - s, depth + 1)
                        else:
                            add(q)
                return
            if e[S] is not None and e[K] != "input":
                add_ctl(e)
                e = e[S]
                continue
            add(e)
            return

    def add_ctl(e):
        if not strong:
            add(e[C])
            for q in e[W] or ():
                add(q)
            for q in e[P]:
                add(q)

    for e, a, b in evs:
        chars(e, a, b)
        add(e[C]) if not strong else None
    while todo:
        e = todo.pop()
        if strong:
            if e[S] is not None:
                add(e[S])
                continue
            for q in e[P]:
                add(q)
            if e[X].__class__ is list:
                for _, _, q, _ in e[X]:
                    add(q)
            elif e[X].__class__ is tuple and e[X][0] == "el":
                for q in e[X][1]:
                    add(q)
            for q in e[W] or ():
                if q is not None and q[K] in ("whole", "fed"):
                    add(q)
        else:
            for q in parents(e):
                add(q)
    return seen


def test(path, tries=12, verbose=False, seed=0):
    from howcome.nodes import NODES
    from howcome.runtime import K, N

    source = open(path, encoding="utf-8").read()
    try:
        ast.parse(source)
    except SyntaxError:
        return {"path": path, "skip": "needs a newer Python"}
    random.seed(seed)
    lits = literals(source)
    random.shuffle(lits)
    base = native(source, path)
    if base is None or not base[0].strip() or base[1] or len(base[0]) > 200_000:
        return {"path": path, "skip": "no usable output"}
    if native(source, path) != base:
        return {"path": path, "skip": "not repeatable"}
    r, out = record(source, path)
    if out != base[0]:
        return {"path": path, "skip": "recorded output differs"}
    if r.thin or r.lost_at is not None:
        return {"path": path, "skip": "too long to record all causes"}
    chunks = r.outs.get("stdout", [])
    text, words = word_events(chunks)
    if text != out:
        return {"path": path, "skip": "output was not all captured", "got": len(text), "of": len(out)}
    memo = {}

    def lines_and_consts(i, strong):
        if (i, strong) not in memo:
            seen = causes(words[i][2], strong)
            c = {NODES[e[N]].pos[:2] for e in seen.values() if e[K] == "const"}
            l = {NODES[e[N]].pos[0] for e in seen.values() if e[N]}
            memo[i, strong] = (c, l)
        return memo[i, strong]

    hit = miss = strong_hit = tested = outside = stopped = 0
    misses = []
    for n, new in lits:
        if tested >= tries:
            break
        m = native(replace(source, n, new), path)
        if m is None or m[0] == out:
            continue
        a, b = [w[0] for w in words], WORD.findall(m[0])
        if len(a) == len(b):
            changed = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        elif len(a) > 6000 or len(b) > 6000:
            continue
        else:
            # Words were added or lost. Added ones are no part of the output that was asked about, so
            # only the first word that was replaced or lost is counted.
            same = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
            ops = difflib.SequenceMatcher(None, a[same:], b[same:], autojunk=False).get_opcodes()
            op = next(o for o in ops if o[0] != "equal")
            changed = [same + op[1]] if op[0] != "insert" else []
            if m[1] and same + op[2] == len(a):  # the program stopped with an error before it came to print the rest
                stopped += 1
                continue
        changed = [i for i in changed if i is not None]
        if not changed:
            continue
        tested += 1
        # Words that library code printed by itself, such as the reports of doctest, are counted apart.
        inside = [i for i in changed if words[i][2] and any(e[K] != "written" for e, _, _ in words[i][2])]
        outside += len(changed) > len(inside)
        tested -= not inside
        changed = inside
        random.shuffle(changed)
        place = (n.lineno, len(source.split("\n")[n.lineno - 1].encode()[: n.start].decode()))
        for i in changed[:6]:
            if place in lines_and_consts(i, False)[0]:
                hit += 1
                strong_hit += place in lines_and_consts(i, True)[0]
            else:
                miss += 1
                misses.append(
                    f"{os.path.basename(path)}:{n.lineno}:{n.col_offset} {n.value!r} -> {new}: word {i} {a[i]!r} became "
                    f"{b[i] if i < len(b) else '(nothing)'!r}"
                )
    ran = {NODES[x].pos[0] for x in range(len(NODES)) if NODES[x].pos[0]}
    sample = random.sample(range(len(words)), min(8, len(words)))
    return {
        "path": path, "literals": tested, "hit": hit, "miss": miss, "strong_hit": strong_hit, "outside": outside, "stopped": stopped, "misses": misses[:6],
        "events": r.events, "code_lines": len(ran),
        "all_lines": [len(lines_and_consts(i, False)[1]) for i in sample],
        "main_lines": [len(lines_and_consts(i, True)[1]) for i in sample],
    }  # fmt: skip


def child(path):
    env = dict(os.environ, PYTHONHASHSEED="0", MPLBACKEND="Agg")
    try:
        p = subprocess.run([sys.executable, __file__, "--json", path], capture_output=True, text=True, timeout=240, env=env)
        return json.loads(p.stdout.strip().split("\n")[-1])
    except subprocess.TimeoutExpired:
        return {"path": path, "skip": "too slow"}
    except (ValueError, IndexError):
        return {"path": path, "skip": "crash", "err": p.stderr[-1500:]}


def main():
    if sys.argv[1] == "--json":
        print(json.dumps(test(sys.argv[2], int(os.environ.get("TRIES", "12")))))
        return
    if sys.argv[1] != "--all":
        print(json.dumps(test(os.path.abspath(sys.argv[1]), 40, True), indent=1))
        return
    root = os.path.abspath(sys.argv[2])
    paths = []
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            if f.endswith(".py") and "web_programming" not in p and (len(sys.argv) < 4 or sys.argv[3] in p):
                paths.append(p)
    paths.sort()
    paths = paths[int(os.environ.get("FROM", "0")) :: int(os.environ.get("EVERY", "1"))]
    tot = {"programs": 0, "literals": 0, "hit": 0, "miss": 0, "strong_hit": 0, "outside": 0, "stopped": 0}
    skips = {}
    with cf.ThreadPoolExecutor(int(os.environ.get("JOBS", "2"))) as ex, open(os.environ.get("OUT", "/tmp/truth.jsonl"), "w") as log:
        for r in ex.map(child, paths):
            log.write(json.dumps(r) + "\n")
            log.flush()
            if "skip" in r:
                skips[r["skip"]] = skips.get(r["skip"], 0) + 1
                if r["skip"] in ("crash", "recorded output differs", "output was not all captured"):
                    print("--", r, flush=True)
                continue
            tot["programs"] += 1
            for k in ("literals", "hit", "miss", "strong_hit", "outside", "stopped"):
                tot[k] += r[k]
            for m in r["misses"]:
                print("MISS", m, flush=True)
    print(tot, skips)


if __name__ == "__main__":
    main()
