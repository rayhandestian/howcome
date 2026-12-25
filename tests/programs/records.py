from dataclasses import dataclass, field, asdict, replace
@dataclass(order=True)
class Item:
    price: float
    name: str = "thing"
    tags: list = field(default_factory=list)
    def cost(self, n=2):
        return self.price * n
a = Item(2.5, "pen")
b = replace(a, price=4.0)
a.tags.append("blue")
print(a, b, a < b)
print(asdict(a)["tags"], b.cost(), a.cost(3))
print(min([b, a]).name, sorted([b, a])[0].price)
