"""Single bytes: a buffer that is filled, changed and read again."""

data = bytearray(b"abc")
data[1] = 90
print(data[1], data[0])
out = bytearray()
for n in [5, 300 % 256, 7]:
    out.append(n + 1)
print(out[1], list(out), sum(out), len(out))
flags = bytearray(6)
for i in range(6):
    flags[i] = i % 3 == 0
print(sum(1 for f in flags if f), flags[3], [i for i in range(6) if flags[i]])
out.extend(b"\x06\x08")
print(out[3], out[0], out.hex(), bytes(out))
out[-1] = 77
del out[0]
print(out[-1], out[0], out[1:3])
out[0:2] = b"xyz"
print(out[0], out[-1], out)
sieve = bytearray([1]) * 30
sieve[0] = sieve[1] = 0
for i in range(2, 6):
    if sieve[i]:
        for j in range(i * i, 30, i):
            sieve[j] = 0
print([i for i, p in enumerate(sieve) if p])
try:
    out[2] = 300
except ValueError as e:
    print(e)
try:
    out[99] = 3
except IndexError as e:
    print(e)
try:
    out.append("x")
except TypeError as e:
    print(e)
