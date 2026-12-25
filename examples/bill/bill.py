import csv

DISCOUNT = 0.10


def number(text):
    """Turns a cell into a number; anything odd counts as nothing."""
    try:
        return float(text)
    except ValueError:
        return 0.0


def load(path):
    orders = []
    with open(path) as f:
        for row in csv.DictReader(f):
            orders.append((row["item"], number(row["qty"]), number(row["price"])))
    return orders


def bill(orders, member):
    total = 0.0
    for item, qty, price in orders:
        cost = qty * price
        print(f"{item:<14}{qty:>4.0f} x {price:>6.2f}{cost:>9.2f}")
        total += cost
    if member:
        total -= total * DISCOUNT
    return total


total = bill(load("orders.csv"), member=True)
print(f"{'total':<27}{total:>8.2f}")
