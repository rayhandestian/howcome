# a guessing game log, a bank, an inventory: the sort of thing people write first
import random
class Account:
    count = 0
    def __init__(self, owner, balance=0):
        self.owner = owner
        self.balance = balance
        self.history = []
        Account.count += 1
    def deposit(self, amount):
        if amount <= 0:
            raise ValueError("amount must be positive")
        self.balance += amount
        self.history.append(("deposit", amount))
    def withdraw(self, amount):
        if amount > self.balance:
            print("Insufficient funds")
            return False
        self.balance -= amount
        self.history.append(("withdraw", amount))
        return True
a = Account("Ann", 50)
b = Account("Bob")
a.deposit(25); a.withdraw(100); a.withdraw(30)
b.deposit(10)
for acc in [a, b]:
    print(f"{acc.owner}: {acc.balance}")
    for kind, amt in acc.history:
        print("  -", kind, amt)
print("accounts:", Account.count)
try:
    b.deposit(-5)
except ValueError as e:
    print("error:", e)
total = 0
for acc in (a, b):
    total += acc.balance
print("total", total, "average", total / 2)
