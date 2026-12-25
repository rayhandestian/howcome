import re
log = "GET /a 200 12ms\nPOST /b 500 340ms\nGET /c 404 7ms\n"
pat = re.compile(r"(?P<verb>\w+) (?P<path>\S+) (?P<code>\d+) (?P<ms>\d+)ms")
slow = 10
for m in pat.finditer(log):
    if int(m["ms"]) > slow:
        print(m["verb"], m["path"], int(m["code"]) // 100, int(m["ms"]) / 1000)
print(re.sub(r"\d+", lambda m: str(int(m.group()) + 1), log).strip())
print(re.split(r"[,;]\s*", "x, y;z")[2 - 1])
