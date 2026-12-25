import locale, time, calendar, textwrap, difflib, fnmatch, glob, numbers, cmath, secrets, itertools, statistics
print(time.strftime("%Y-%m-%d", time.gmtime(86400 * 3)))
print(difflib.get_close_matches("appel", ["ape", "apple", "peach"], n=1), round(difflib.SequenceMatcher(None, "abcd", "bcde").ratio(), 2))
print(fnmatch.filter(["a.py", "b.txt"], "*.py"), textwrap.dedent("  x\n   y"))
print(abs(cmath.sqrt(-4)), complex(1, 2) * 2, (3 + 4j).real)
print("\n".join(difflib.unified_diff("a b c".split(), "a x c".split(), lineterm="", n=0)))
print(sum(x * w for x, w in zip([1, 2, 3], itertools.cycle([1, 10]))))
rows = [["id", "v"], ["1", "20"], ["2", "3"]]
w = [max(len(r[i]) for r in rows) for i in range(2)]
for r in rows: print(" | ".join(c.rjust(n) for c, n in zip(r, w)))
print(sorted(["b10", "b9", "a2"], key=lambda s: (s[0], int(s[1:]))))
print(any(int(r[1]) > 10 for r in rows[1:]), all([]), min(3, 1, 2), max([], default="d"))
print(next((r[0] for r in rows[1:] if int(r[1]) < 5), None))
