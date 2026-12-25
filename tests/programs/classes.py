class Animal:
    legs = 4
    def __init__(self, name): self.name = name
    def speak(self): return "..."
    def __str__(self): return f"{self.name} says {self.speak()} on {self.legs} legs"
class Dog(Animal):
    def speak(self): return "woof" * 2
class Bird(Animal):
    legs = 2
    def __init__(self, name, wing):
        super().__init__(name.title())
        self.wing = wing
    @property
    def span(self): return self.wing * 2 + 1
    @classmethod
    def make(cls, s): n, w = s.split(":"); return cls(n, int(w))
    @staticmethod
    def unit(x): return x + "cm"
for a in (Dog("rex"), Bird.make("tweety:4")):
    print(a)
print(Bird.unit(str(Bird("x", 6).span)))
d = Dog("a"); d.legs -= 1; Animal.legs = 5
print(d.legs, Dog("b").legs, Bird("c", 1).legs)
print(getattr(d, "tail", "none"), hasattr(d, "name")); setattr(d, "tail", 9); print(d.tail)
