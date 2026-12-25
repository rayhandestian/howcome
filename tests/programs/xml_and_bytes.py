import xml.etree.ElementTree as ET, configparser, io, pprint, string
root = ET.fromstring("<r><i n='1'>one</i><i n='2'>two</i></r>")
for i in root.iter("i"):
    print(i.get("n"), i.text.upper())
print(ET.tostring(root[1]).decode())
c = configparser.ConfigParser(); c.read_string("[a]\nx = 5\ny = no\n")
print(c["a"]["x"], c.getint("a", "x") + 1, c.getboolean("a", "y"), c.get("a", "z", fallback="fb"))
pprint.pprint({"b": [1, 2], "a": {"z": 1}}, width=20)
print(string.ascii_lowercase[2:5], string.capwords("ab cd"))
b = bytearray(b"abc"); b[0] = 122; b += b"!"
print(b.decode(), b.hex(), bytes([65, 66]), "é".encode("utf-8"), b"a,b".split(b","))
