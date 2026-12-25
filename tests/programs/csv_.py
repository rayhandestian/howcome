import csv, io
text = "name,price,qty\nnut,1.5,4\nbolt,0.25,10\n"
rows = list(csv.DictReader(io.StringIO(text)))
total = sum(float(r["price"]) * int(r["qty"]) for r in rows)
print(f"{total:.2f}")
out = io.StringIO()
w = csv.writer(out, delimiter=";")
for r in rows:
    w.writerow([r["name"].upper(), float(r["price"]) + 1])
print(out.getvalue())
print(max(rows, key=lambda r: int(r["qty"]))["name"])
