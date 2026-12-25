import sqlite3
db = sqlite3.connect(":memory:")
db.execute("create table t(name text, n int)")
db.executemany("insert into t values(?, ?)", [("a", 3), ("b", 5), ("c", 1)])
for row in db.execute("select name, n * 2 from t where n > ? order by n", (2,)):
    print(row[0], row[1] + 1)
print(db.execute("select sum(n) from t").fetchone()[0])
cur = db.cursor(); cur.execute("select n from t where name=?", ("b",))
print(cur.fetchall())
