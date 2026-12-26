# How it works

## Every value leaves an event

`howcome shop.py` parses the program, rewrites it, and runs the result. The program's own operations stay in place and in order. Each one now goes through a small object that performs it, notes what it was made from, and hands the value back.

```python
total += price * qty
```

becomes, roughly,

```python
total = F.ax(9, total, F.bo(8, price, qty), F)
```

`F` is the recorder's side of the current function call, and 8 and 9 are the numbers of two places in the source. `F.bo` multiplies and notes an *event*: the place, the events of `price` and `qty`, the result, and the condition or loop round it happened under.

The values themselves are untouched. They are ordinary ints, strings and lists, never wrapped, so `type(x)`, `x is y` and C code see what they always see. The events travel beside them: on a stack that mirrors Python's own while an expression is evaluated, and in a table of the function's variables after that.

An event points at its causes and nothing points the other way. When a value is dropped, its history is freed by Python's reference counting like anything else. That is why a long loop does not fill the memory unless its result really does depend on every round.

## Text is followed character by character

A piece of text knows its parts: *characters 0 to 7 are characters 3 to 10 of that other text, the rest is this number written out*. Slicing, splitting, stripping, joining, replacing, f-strings, `%` and `str.format`, regular expressions, `csv` and `json` all pass this on. So a click on one character of the output can go through all of that and come out at one character of a file.

A file is read a second time when it is opened, to have its text at hand, and each `read` or `readline` is matched to its position in it.

## Lists change, so they get shadows

A list can be changed from anywhere, including C code that the recorder cannot see. Next to each list, dict, set and object there is a *shadow*: for every element, the element itself and its event. Before an element's event is used, the shadow checks that the element is still the very same object. If `random.shuffle` moved things around, the shadow notices, and matches elements up again by identity. If it cannot tell, the answer falls back to "somewhere from this list" rather than to a wrong place.

Two names for one list are the source of many bugs, so howcome also remembers how an object came to be in several places: a default argument, a list that belongs to the class, `[row] * 3`, a shallow copy. When something is changed through one of the names, the answer says so.

## Functions it cannot see into

About 250 builtins, methods and library functions have a *model* that says which operand the result came from: `max` returns one of its arguments, `sorted` returns all of them in another order. For everything else, such as `math.hypot` or a compiled extension, the result is taken to depend on all that went in. When such a function returns one of the objects it was given, or a string that is part of a string it was given, that is recognised too. When it runs through a generator of the program, everything that the generator gives it counts as well.

Files beside the program are recorded, and installed packages are not.

## Threads

`xs.append(x)` is a single step in Python: no other thread ever sees it half done. Recorded, it is a few dozen steps. So while a program is recorded, Python is told not to switch threads by itself. They take turns between two recorded operations, or when one of them waits for something.

## Conditions, and things that did not happen

Every event knows the test, loop round or call it happened under. That is the pink "only because" in an answer. After an `if` with a `return` in it, that also holds for all that follows. Where the other branch could have ended the function, but might not have, the answer says no more than that: *line 9 could have been skipped, but `n > 5` was True*.

Some values are what they are because something did *not* happen:

```python
found = False
for name in names:
    if name == wanted:
        found = True
print(found)
```

A plain trace of `False` leads to line 1 and says nothing. So whenever a branch is not taken, every variable that it would have assigned, and every item like `state["name"]`, gets a note: *kept, because this test was false*. The trail for `False` goes through the comparisons. `break`, `continue` and the end of a loop leave the same kind of note.

A comprehension or a generator remembers the tests that kept something out. If nothing at all came through, the answer names them. If there was nothing to go through to begin with, it goes on to why that was empty. The same goes for a list that was extended by something empty.

It works for output too. If a loop looks for something, and `return -1` or an `else` comes after it, the answer says that the loop came to its end, how many rounds that took, and which test did not stop it. What follows an `assert` depends on the assert. The `None` of a function that came to its end without a `return` depends on the tests that it passed on the way.

And a dictionary or a set remembers which line took something out of it, for when somebody looks for it later.

## Errors and failing tests

A traceback is printed by Python, not by your program, and what it says is only text by then. So howcome remembers where the message of every exception came from, and looks for that message in what gets printed.

The recorder's own frames are taken out of every traceback. The generated code carries the positions of the original, so the lines and the little carets under them are the ones that plain Python shows.

pytest needs one more step, because it rewrites `assert` statements itself, to be able to show both sides. howcome records what pytest made of the test. The 20.2 in `assert 20.2 == 17.0` is then the value that was compared, and not a piece of text.

## Which way the trail goes

The full set of causes of a value is a graph, often a large one. The page lights up all of it, and the numbered trail is one walk through it. At a copy there is only one way to go. At a computation the walk picks one operand:

* a value over a literal, or over something made from literals alone, like `Decimal("0.01")`,
* what was added over the total so far, unless nothing was added,
* of `sum()`, the largest part, and of `0 + x`, the `x`,
* of a product that is zero, the factor that is zero,
* the divisor in a division by zero, the key in a `KeyError`,
* for a key that is not there any more, the line that took it out,
* for a list as a whole or its length, the last thing that changed it,
* for a count, the thing that was counted.

When it arrives at a literal, it goes on through whatever chose that literal: the condition, the key or index into a table, the other argument of `min`, the exception that was caught. If the literal is written on another line, as in a table of prices, the answer says where. These are guesses about what you want to know. Every other value in a step can be clicked, and the trail goes that way instead.

## Memory

An event takes about 250 bytes. When recording reaches its limit (`--memory`, 2000 MB unless you say otherwise), it first lets go of the weaker causes of everything so far, such as the values that `max` passed over. That usually frees most of the memory. Only if it does not, recording stops, and the program runs on.
