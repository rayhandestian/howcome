import re
from collections import Counter, defaultdict
log = """2024-01-05 ERROR db timeout after 30s
2024-01-05 INFO started
2024-01-06 ERROR db refused
2024-01-06 WARN disk 91% full
2024-01-07 ERROR net timeout after 5s"""
by_day = defaultdict(Counter)
waits = []
for line in log.splitlines():
    day, level, rest = line.split(" ", 2)
    by_day[day][level] += 1
    if m := re.search(r"after (\d+)s", rest):
        waits.append(int(m.group(1)))
for day, c in sorted(by_day.items()):
    print(day, dict(c), c.most_common(1)[0][0])
print("longest", max(waits), "mean", sum(waits) / len(waits))
words = Counter(w for line in log.splitlines() for w in line.split()[2:])
print(words.most_common(3))
print(re.findall(r"\d+(?=%|s)", log), re.sub(r"(\w+)-(\w+)-(\w+)", r"\3/\2/\1", log[:10]))
errs = [l for l in log.splitlines() if "ERROR" in l]
print(len(errs), errs[-1][11:16].lower(), any("disk" in e for e in errs))
