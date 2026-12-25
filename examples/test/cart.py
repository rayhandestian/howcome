PRICES = {"tea": 3.20, "mug": 8.50, "tin": 5.00}


class Cart:
    def __init__(self, items={}):
        self.items = items

    def add(self, name, n=1):
        self.items[name] = self.items.get(name, 0) + n

    def total(self):
        return round(sum(PRICES[name] * n for name, n in self.items.items()), 2)
