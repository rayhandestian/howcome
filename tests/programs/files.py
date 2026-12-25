import tempfile, os, shutil, gzip, json, pickle, csv, zipfile
d = tempfile.mkdtemp()
fn = os.path.join(d, "x.json")
with open(fn, "w") as f: json.dump({"a": [1, 2, {"b": 3}]}, f)
with open(fn) as f: d2 = json.load(f)
d2["a"][2]["b"] += 1
print(d2, len(open(fn).read()))
with gzip.open(fn + ".gz", "wt") as f: f.write("zip me\n" * 2)
with gzip.open(fn + ".gz", "rt") as f: print(f.readline().strip(), sum(1 for _ in f))
o = pickle.loads(pickle.dumps({"k": (1, 2)})); print(o["k"][1])
with open(fn, "w", newline="") as f:
    w = csv.DictWriter(f, ["a", "b"]); w.writeheader(); w.writerows([{"a": 1, "b": 2}, {"a": 3}])
with open(fn) as f:
    next(f)
    for i, line in enumerate(f, 1): print(i, line.strip())
print(sorted(os.listdir(d)))
with open(fn, "a+") as f:
    f.write("tail"); f.seek(0); s = f.read(); print(s[-4:], f.tell(), s.count("\n"))
shutil.rmtree(d)
