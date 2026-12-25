import random, hashlib, base64, struct, zlib, uuid, urllib.parse as up, html, shlex
random.seed(4)
print(random.randint(1, 100), random.choice("abcdef"), random.sample(range(50), 3))
print(hashlib.sha256(("salt" + "pw").encode()).hexdigest()[:8])
print(base64.b64encode(b"hi there").decode(), struct.pack(">H", 258), zlib.crc32(b"abc") % 1000)
print(up.urlencode({"q": "a b", "n": 2}), up.urlparse("http://x.org:80/p?q=1").port)
print(html.escape("<a&b>"), shlex.split("run 'a b' c"))
