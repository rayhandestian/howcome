text = """the cat sat
on the mat
the end"""
counts = {}
for line in text.split("\n"):
    for w in line.split():
        counts[w] = counts.get(w, 0) + 1
for w, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]:
    print(f"{w:<5}{'#' * n} {n / sum(counts.values()):.1%}")
longest = ""
for w in counts:
    if len(w) > len(longest): longest = w
print(longest, {len(w) for w in counts}, max(counts.values()))
acc = []
while len(acc) < 4:
    acc.append((acc[-1] if acc else 1) * 2 + len(acc))
print(acc, acc[1:3], acc[-1] % 7)
s = ""
for i, ch in enumerate("howcome"):
    s += ch.upper() if i % 2 else ch
print(s, s[::-1], "".join(sorted(set(s.lower()))))
