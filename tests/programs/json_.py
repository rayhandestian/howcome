import json
data = json.loads('{"items": [{"id": 1, "tags": ["a", "b"]}, {"id": 2, "tags": []}], "next": null}')
for it in data["items"]:
    it["n"] = len(it["tags"]) + 1
    print(it["id"], ",".join(it["tags"]) or "none", it["n"])
print(json.dumps(data, indent=1, sort_keys=True))
