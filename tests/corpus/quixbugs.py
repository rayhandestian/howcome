"""QuixBugs: 40 small programs with a bug on one known line. Is that line in the answer about the wrong output?

    python tests/corpus/quixbugs.py FOLDER      (a clone of https://github.com/jkoppel/QuixBugs)
"""

import contextlib
import difflib
import io
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
WORD = re.compile(r"\S+")


def cases(root, name):
    path = os.path.join(root, "json_testcases", name + ".json")
    if not os.path.exists(path):
        return
    for line in open(path):
        if line.strip():
            args, want = json.loads(line)
            yield args if isinstance(args, list) else [args], want


def program(root, folder, name, args):
    src = open(os.path.join(root, folder, name + ".py")).read()
    call = f"\nout = {name}(*{args!r})\nout = list(out) if hasattr(out, '__next__') else out\nprint(out)\n"
    return src.rstrip() + "\n" + call


def native(src, timeout=5):
    try:
        p = subprocess.run([sys.executable, "-c", src], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "TIMEOUT"
    return p.stdout + "".join(p.stderr.strip().split("\n")[-1:])


def code_lines(path):
    """[(line number, text)] without blank lines, comments and the notes at the end."""
    out = []
    for i, l in enumerate(open(path).read().split("\n"), 1):
        if l.startswith('"""'):
            break
        l = l.split("#")[0].rstrip()
        if l.strip():
            out.append((i, l))
    return out


def faulty(root, name):
    a = code_lines(os.path.join(root, "python_programs", name + ".py"))
    b = code_lines(os.path.join(root, "correct_python_programs", name + ".py"))
    out = set()
    for op, i, j, _, _ in difflib.SequenceMatcher(None, [l for _, l in a], [l for _, l in b], autojunk=False).get_opcodes():
        if op == "equal":
            continue
        # Where a line is missing altogether, the lines on either side of the gap count.
        out |= {a[x][0] for x in (range(i, j) if j > i else (i - 1, i)) if 0 <= x < len(a)}
    return out


def one(root, name):
    from howcome.nodes import NODES
    from howcome.run import run
    from howcome.runtime import K, N
    from howcome.tell import Tale
    from howcome.trace import pack
    from truth import causes, word_events

    bad = faulty(root, name)
    for args, _ in cases(root, name):
        src = program(root, "python_programs", name, args)
        got, want = native(src), native(program(root, "correct_python_programs", name, args))
        if got == want or got == "TIMEOUT" or "RecursionError" in got:
            continue
        with contextlib.redirect_stdout(io.StringIO()):
            r = run(src, name + ".py")
        trace = pack(r)
        tale = Tale(trace)
        if r.error:
            evs = [(r.error[1], 0, 10**9)]
            found = tale.find(type(r.error[0]).__name__)
        else:
            text, words = word_events(r.outs["stdout"])
            a, b = [w[0] for w in words], WORD.findall(want)
            i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)) - 1)
            i = max(0, min(i, len(a) - 1))
            evs = words[i][2]
            found = tale.find(line=1, col=words[i][1] + 1)

        def lines(strong):
            seen = causes(evs, strong)
            # a statement may span several lines
            return {l for e in seen.values() if e[K] != "def" for l in range(NODES[e[N]].pos[0], NODES[e[N]].pos[2] + 1)}

        main, every = lines(True), lines(False)
        steps = tale.steps(tale.path(found[1][2], *found[1][3:])) if found else []
        trail = [tale.node(s["root"]).l0 for s in steps if s["kind"] != "input"]
        code = {l for l, _ in code_lines(os.path.join(root, "python_programs", name + ".py"))}
        every &= code
        rank = next((i for i, l in enumerate(trail, 1) if l in bad), None)
        return dict(name=name, bad=sorted(bad), main=bool(main & bad), any=bool(every & bad), step=rank, steps=len(trail), lines=len(code), lit=len(every), got=got.strip()[:60], want=want.strip()[:60])
    return None


def main():
    root = os.path.abspath(sys.argv[1])
    if len(sys.argv) > 2:
        print(json.dumps(one(root, sys.argv[2])))
        return
    names = sorted(f[:-3] for f in os.listdir(os.path.join(root, "python_programs")) if f.endswith(".py") and "test" not in f and f != "node.py")
    rows = []
    for n in names:
        p = subprocess.run([sys.executable, __file__, root, n], capture_output=True, text=True, timeout=300)
        r = json.loads(p.stdout.strip().split("\n")[-1]) if p.returncode == 0 and p.stdout.strip() else None
        if r is None:
            print(f"{n}: no wrong output to ask about", p.stderr.strip()[-200:] if p.returncode else "")
            continue
        rows.append(r)
        print(f"{n}: line {r['bad']}, {'main' if r['main'] else 'listed' if r['any'] else 'NOT LISTED'}, step {r['step']} of {r['steps']}, {r['lit']}/{r['lines']} lines | {r['got']!r} should be {r['want']!r}")
    n = len(rows)
    share = sum(r["lit"] / r["lines"] for r in rows) / max(1, n)
    print(f"on average {share:.0%} of a program's lines were listed")
    print(f"{n} programs: faulty line listed in {sum(r['any'] for r in rows)}, as a main cause in {sum(r['main'] for r in rows)}, on the default trail in {sum(r['step'] is not None for r in rows)}")


if __name__ == "__main__":
    main()
