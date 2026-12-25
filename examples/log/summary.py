import re
from collections import Counter, defaultdict

LINE = re.compile(r"(\d\d):\d\d:\d\d (GET|POST) (\S+) (\d{3}) (\d+)")

status = Counter()
traffic = defaultdict(int)
missing = set()
skipped = 0

with open("access.log") as f:
    for line in f:
        m = LINE.match(line)
        if not m:
            skipped += 1
            continue
        hour, method, path, code, size = m.groups()
        status[code] += 1
        traffic[path] += int(size)
        if code == "404":
            missing.add(path)

print("requests  ", sum(status.values()), f"({skipped} lines skipped)")
print("by status ", ", ".join(f"{c}: {n}" for c, n in status.most_common()))
path, size = max(traffic.items(), key=lambda item: item[1])
print("heaviest  ", path, f"{size / 1024:.1f} kB")
print("missing   ", ", ".join(sorted(missing)))
