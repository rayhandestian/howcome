import string, textwrap
s = "the quick brown fox jumps over the lazy dog"
print(textwrap.fill(s, width=20))
print(s.title().swapcase()[4:9])
print(string.Template("$a-$b").substitute(a=1, b="z"))
print("{:>6}|{:<5}|{:^7}|{:06.2f}".format("ab", 3, "mid", 3.14159))
print("%05d %s %.1f%%" % (42, "k", 99.55))
print(s.count("o"), s.find("fox"), s.replace("the", "a", 1)[:12])
print(s.translate(str.maketrans("aeiou", "43105"))[:16])
print("a-b_c".partition("-")[2].rpartition("_"))
print("x".center(7, "*"), "7".zfill(3), "Tab\tbed".expandtabs(4))
