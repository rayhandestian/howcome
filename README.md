<img src="docs/img/howcome.gif" alt="The output of a small billing program, next to its code and the file it reads. A click on the total opens a numbered trail through the code. It ends in the file, at a letter l that was typed instead of the digit 1.">

# howcome

**Click anything your Python program printed. See where it came from.**

The bill says 42.20 and that looks low. Click it, and howcome walks back: the discount, the sum, the round that added nothing, the `float()` that failed quietly, and the one character in `orders.csv` that caused it. Someone typed `l` for `1`.

```
pip install git+https://github.com/rayhandestian/howcome
howcome bill.py
```

The program runs as it always does. Then its output opens in the browser, and you can ask about any piece of it: a number, a word, one character, an error message, a cell on a drawn board. There is nothing to add to the code, and nothing to install but Python 3.10 or later. The bill is in [`examples/bill`](examples/bill).

**[Try it in the browser](https://rayhandestian.github.io/howcome/)**, on the examples or on a program of your own.

## In a terminal

`--why` prints the same answer as text. That also suits a coding agent, which can ask instead of adding print statements and running again.

```
$ howcome -q --why 42.20 bill.py

How come 42.20? (line 5 of the output)

  1  line 34: print(f"{'total':<27}{total:>8.2f}")
     print(f"{'total':<27}{42.201:>8.2f}")
  2  line 33: total = bill(load("orders.csv"), member=True)
     total = 42.201
  3  line 30: return total
     return 42.201
  4  line 29: total -= total * DISCOUNT
     46.89 -= 46.89 * 0.1
     only because `member` was True
  5  line 27, round 4 of the loop on line 24: total += cost
     46.89 += 0.0
     4 times: += 29.0  += 12.899999999999999  += 4.99  += 0.0
  6  line 25, round 4 of the loop on line 24: cost = qty * price
     cost = 0.0 * 9.0
  7  line 24, round 4: for item, qty, price in orders
     qty = 0.0
  8  line 18, round 4 of the loop on line 17: orders.append((row["item"], number(row["qty"]), number(row["price"])))
     number(row["qty"]) gave 0.0
  9  line 11: return 0.0
 10  line 11 ran because ValueError: could not convert string to float: 'l' was caught on line 10
 11  line 9: return float(text)
     float('l')
 12  line 6: given as text = 'l' by the call on line 18
 13  line 18, round 4 of the loop on line 17: orders.append((row["item"], number(row["qty"]), number(row["price"])))
     row["qty"] gave 'l'
 14  line 17: for row in csv.DictReader(f)
 15  orders.csv:5:5
     mug,«l»,9.00
```

More ways to use it:

| | |
|---|---|
| `howcome shop.py march.csv` | arguments go to the program, and so does what you type |
| `howcome -m pytest tests/test_shop.py` | a module, as with `python -m` |
| `howcome --why "total" shop.py` | the last place where the output says that |
| `howcome --at 3:17 shop.py` | what is at line 3, column 17 of the output |
| `howcome -o report.html shop.py` | one file with everything in it, to send to somebody |
| `howcome --json trace.json shop.py` | the raw recording ([format](docs/FORMAT.md)) |

## Ask a failing test

`howcome -m pytest` runs your tests as usual, and then you can ask about what pytest printed. Here a cart with two mugs costs too much, but only when another test ran before it ([`examples/test`](examples/test)):

```
$ howcome -q --why 20.2 -m pytest test_cart.py

How come 20.2? (line 23 of the output)

  1  test_cart.py:13: assert cart.total() == 17.00
     assert cart.total() == 17.00 raised AssertionError: assert 20.2 == 17.0 …
  2  cart.py:12: return round(sum(PRICES[name] * n for name, n in self.items.items()), 2)
     return 20.2
     self.items is the default on cart.py:5, which was made once and is shared by all calls
     8.5 * 2 gave 17.0
     8.5 is written on cart.py:1: PRICES = {"tea": 3.20, "mug": 8.50, "tin": 5.00}
  3  cart.py:9: self.items[name] = self.items.get(name, 0) + n
  4  cart.py:8: given as name = 'mug' by the call on test_cart.py:12
  5  test_cart.py:12: cart.add("mug", 2)
```

The line that matters is not in the traceback at all. `unittest` works too.

## It knows why nothing changed

The hard questions about a program are about what did *not* happen. Why is it still `False`? Why is this list empty? Why did that line never run?

When a branch is not taken, howcome notes which variables it would have changed. When a loop or a comprehension finds nothing, the answer names the condition that kept everything out, and how many times:

```
  2  line 13: found = [x for x in xs if x > 5]
     found = []
     nothing got through, because `x > 5` was False, 2 times
```

In the same way, you hear of a function that came to its end without a `return`, and of the line that took a key out of a dictionary before you looked for it. Lines that never ran are grey. Click one, and it says why not.

This is Conway's Game of Life. The marked cell of the last board is dead, and a plain trace of its dot would end at the `"."` in the code. The lit cells are the ones that decided it, three and six generations earlier.

<img src="docs/img/life.png" alt="Three boards of Conway's Game of Life drawn in text. One dead cell of the last board is marked. A diamond of cells on the second board is lit, and a square of nine on the first.">

It works in the other direction as well: click a word in an input file to see which output it ended up in.

## Is it right?

An explanation that is sometimes wrong is worse than none, so a large part of the work went into checking. Everything here can be repeated with the scripts in [`tests/`](tests).

**Does the program still do the same thing?** All of [TheAlgorithms/Python](https://github.com/TheAlgorithms/Python) was run with and without howcome: 1,215 programs that print the same thing twice. 1,182 of them printed exactly the same when recorded. 32 were not done after two and a half minutes, and one prints a set of objects, whose order depends on where they are in memory.

Then the test suites of 19 libraries, among them Jinja, click, attrs, marshmallow and boltons, with the library and its tests both recorded. Of 12,372 tests, 11 come out differently: 7 measure time or memory, and 4 look at who refers to an object.

CPython's own tests of the language are harsher, because they look at Python from the inside. Of 17,535 tests in 116 files, 170 (1%) come out differently. Most of those are about reference counts, stack frames, bytecode, sizes in memory, or copies of half-used iterators. Six more files gave no result, four of them because they took too long.

237 small programs in [`tests/errors.txt`](tests/errors.txt), most of them with a mistake in them, have to give the same output and the same traceback as without howcome, down to the carets, on Python 3.10 to 3.14 (two of them on all but one of these). (Where an error passes through the standard library on its way, as from `re.sub` into your function and back, the lines about the library itself can be missing.)

**Are the answers true?** There is a way to find out without trusting howcome. Change one literal in a program, run it with plain Python, and see which words of the output changed. For each of those, howcome's answer, recorded before the change, has to name that literal. This was done with the 459 programs of the same collection where it can be. 3,154 literals were changed, 5,743 words came out different, and the answers named the literal for all but 19 of them. 7 are in one program, where the literal kept a function from being called. 3 are in runs of millions of steps, where not all causes are kept, 2 passed through another process, and 2 are about an element that stayed where it was because others moved. In the last 5, this test had put the wrong words side by side.

Mistakes that were found this way have been fixed, so on programs that it has never seen, howcome will do a little worse. And a cause can be named with a false sentence around it. Five other instances of Claude, one after the other, wrote programs of their own and compared what the answers said with what had happened. The last one read about 2,000 answers and found eight kinds of false statement. Those are fixed too, but surely not the last.

37 more programs in [`tests/programs`](tests/programs) go through the common parts of the standard library, and are checked the same way with every run of the tests. They have six known misses, such as a file name that comes back from `os.listdir`.

**Do the numbers fit?** An answer shows each expression with its values filled in, like `46.89 -= 46.89 * 0.1`. So one can simply evaluate them all. For the whole collection, that is 3.4 million expressions in 1,503 files, and every one of them gives what the answer says it gave. (Left out is what cannot be evaluated by itself: values that are shown cut short, objects, and the order of a set.)

**Do they help?** [QuixBugs](https://github.com/jkoppel/QuixBugs) has 40 small programs with one bug in each, and for 26 of them there is a wrong output to ask about. The faulty line is always among the causes that light up, but in programs this small that is most lines. What counts is the numbered trail: without a single click, it goes through the faulty line in 16 of the 26. From there on, you have to click.

**Do the page and the terminal agree?** They are separate programs, one in JavaScript and one in Python. The tests ask both the same questions about 200 small programs and compare every step. The same comparison for every tenth program of the collection, 3,841 answers about 146 programs, found no difference.

## What it cannot do

- **It is slow.** A recorded program takes 25 to 350 times as long, simple loops being at the lower end and small recursive functions at the upper. Some hundred thousand rounds of a loop are fine, training a network is not.
- **It needs memory:** about 250 MB for every million operations that some output depends on. At 2 GB (`--memory`) it lets go of the weaker causes, and when that is not enough, of everything that comes after. A report holds up to 600,000 of them, and of a longer run the main causes come first.
- **It sees only your code.** Files beside the program are recorded. Installed packages and C code are not, so a result of `numpy` is said to come from all that went in. About 250 builtins, methods and library functions are modelled exactly.
- **Text that a library prints by itself** is linked to the call that printed it, and no further.
- **Of a branch that did not run** it knows what the assignments in it would have changed, and not what a function called there would have done.
- **The numbered trail is one path among many.** Where a value has several causes, howcome guesses which one you want ([how](docs/HOW-IT-WORKS.md#which-way-the-trail-goes)). All the others are underlined, one click away.
- **Programs that look at themselves** can tell that they are recorded: by their own bytecode or frames, by how much memory they use, or by when exactly an object is freed.

## How it works

The program is parsed, and every operation is wrapped in a call that performs it and notes which earlier results went into it. The values stay ordinary Python values, so `type(x)`, `x is y` and C code see nothing unusual. For text, howcome keeps track of single characters through slicing, joining, formatting, regular expressions, `csv` and `json`. That is how a click on a digit can end at a digit in a file.

[How it works](docs/HOW-IT-WORKS.md) has the details, in plain words.

## Who had the idea

Amy Ko and Brad Myers, in 2004. Their Whyline, first for the teaching language Alice and later [for Java](https://doi.org/10.1145/1368088.1368130), let people ask "why did" and "why didn't" questions about what a program showed. In a [study](https://doi.org/10.1145/1518701.1518942), those who had it solved debugging tasks three times as often and twice as fast.

Others have gone parts of the way. [Pernosco](https://pernos.co) follows a value back through a recorded native program and is wonderful at it. [noWorkflow](https://github.com/gems-uff/noworkflow) records the provenance of Python scripts for scientists, statement by statement. Andreas Zeller's [Fuzzing Book](https://www.fuzzingbook.org/html/InformationFlow.html) tracks characters with a special string class. [Cyberbrain](https://github.com/laike9m/Cyberbrain) showed how variables change inside one function. As far as I could find, howcome is the first to answer for any character that an ordinary Python script printed.

## Working on it

```
python3 -m pytest                          # needs pytest, and Node for the tests that compare page and terminal
python3 tools/build_site.py                # makes the built files in docs/
python3 tools/film.py                      # films the animation above; needs Playwright, Chrome and ffmpeg
python3 tests/corpus/truth.py --all DIR    # changes literals in all programs under DIR and checks the answers
python3 tests/corpus/filled.py DIR         # evaluates every expression that an answer could show
python3 tests/corpus/suites.py DIR NAME    # runs the tests of the library DIR/NAME with and without howcome
```

| | |
|---|---|
| [`howcome/rewrite.py`](howcome/rewrite.py) | turns a program into one that records itself |
| [`howcome/runtime.py`](howcome/runtime.py) | what the rewritten program calls |
| [`howcome/models.py`](howcome/models.py), [`text.py`](howcome/text.py) | what library functions do with their arguments |
| [`howcome/testing.py`](howcome/testing.py) | links tracebacks and the reports of pytest and unittest |
| [`howcome/trace.py`](howcome/trace.py) | packs what the output depends on |
| [`howcome/viewer/model.js`](howcome/viewer/model.js), [`tell.py`](howcome/tell.py) | find the trail, for the page and for the terminal |

## Made by

Claude, an AI model by Anthropic (Opus 5.6), in one long session in December 2026. It chose the project, wrote the code, the tests, the site and this page, and other instances of Claude tried to break it. No person has reviewed it. If an answer is wrong, please [open an issue](https://github.com/rayhandestian/howcome/issues) with the smallest program that shows it.

[MIT](LICENSE). The typefaces in the page are IBM Plex, under the [SIL Open Font License](howcome/viewer/fonts/OFL.txt).
