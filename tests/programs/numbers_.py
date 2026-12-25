import enum, math, fractions, decimal
class Color(enum.Enum):
    RED = 1
    BLUE = 2
print(Color(2), Color["RED"].value, [c.name for c in Color])
print(math.floor(2.7), math.ceil(2.1), math.hypot(3, 4), math.comb(5, 2))
print(fractions.Fraction(3, 6) + fractions.Fraction(1, 3))
D = decimal.Decimal
print(D("1.10") + D("2.2"), (D("10") / 3).quantize(D("0.01")))
print(divmod(17, 5), pow(2, 10, 7), int("ff", 16), bin(10), round(2.675, 2))
