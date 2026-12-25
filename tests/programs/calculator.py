def tokenize(s):
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c.isspace(): i += 1; continue
        if c.isdigit() or c == ".":
            j = i
            while j < len(s) and (s[j].isdigit() or s[j] == "."): j += 1
            out.append(float(s[i:j]) if "." in s[i:j] else int(s[i:j])); i = j
        elif s.startswith("**", i): out.append("**"); i += 2
        else: out.append(c); i += 1
    return out
PREC = {"+": 1, "-": 1, "*": 2, "/": 2, "**": 3}
def to_rpn(toks):
    out, ops = [], []
    for t in toks:
        if isinstance(t, (int, float)): out.append(t)
        elif t == "(": ops.append(t)
        elif t == ")":
            while ops[-1] != "(": out.append(ops.pop())
            ops.pop()
        else:
            while ops and ops[-1] != "(" and PREC[ops[-1]] >= PREC[t]: out.append(ops.pop())
            ops.append(t)
    return out + ops[::-1]
def run(rpn):
    st = []
    for t in rpn:
        if isinstance(t, str):
            b, a = st.pop(), st.pop()
            st.append(a + b if t == "+" else a - b if t == "-" else a * b if t == "*" else a / b if t == "/" else a ** b)
        else: st.append(t)
    return st[0]
for e in ["1 + 2 * 3", "(1 + 2) * 3 - 4 / 2", "2 ** 3 + 1.5"]:
    print(e, "=", run(to_rpn(tokenize(e))))
def caesar(s, k): return "".join(chr((ord(c) - 97 + k) % 26 + 97) if c.islower() else c for c in s)
print(caesar("hello, world", 3), caesar(caesar("abc", 5), -5))
def rle(s):
    out = ""; n = 1
    for a, b in zip(s, s[1:] + "\0"):
        if a == b: n += 1
        else: out += (str(n) if n > 1 else "") + a; n = 1
    return out
print(rle("aaabccdddd"))
print(" ".join(w[::-1] for w in "abc def".split()), "racecar" == "racecar"[::-1])
