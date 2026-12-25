from datetime import date, datetime, timedelta
start = date(2024, 2, 27)
for i in range(3):
    d = start + timedelta(days=i * 2)
    print(d.isoformat(), d.strftime("%a %d %b"), d.weekday())
t = datetime.strptime("2024-05-06 07:08", "%Y-%m-%d %H:%M")
print(t.hour * 60 + t.minute, t.replace(hour=9), (t - datetime(2024, 1, 1)).days)
