import statistics as st
rows = [("ann", 31, 5.5), ("bob", 45, 7.25), ("cy", 28, 3.0)]
ages = [r[1] for r in rows]
print("mean", st.mean(ages), "median", st.median(ages))
print("spread", round(st.pstdev(r[2] for r in rows), 3))
print("fmean", st.fmean(map(lambda r: r[2] * 2, rows)))
q = st.quantiles([x + 1 for x in ages], n=4)
print(q[0], q[-1])
