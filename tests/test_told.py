"""What the answers say, word for word where it matters.

Each case is a program, the output asked about, and lines of the answer that must come in this order.
A line that starts with ! must not be there. test_agree.py runs the same programs through the page.
"""

import sys

import pytest
from helpers import Tale, record

CASES = {
    'list in an and': (
        "stack = []\nstack.append(4)\nprint('top is 4' if stack and stack[-1] == 4 else 'no')\n",
        'top',
        ['if [4] and 4 == 4 else', 'line 2: stack.append(4)'],
    ),
    'line that did run in a try': (
        "val = 0\ntry:\n    val = int('9')\n    val = int('q')\nexcept ValueError:\n    pass\nprint(val)\n",
        '9',
        ["line 3: val = int('9')", 'line 4 could have changed it after this, but ValueError'],
    ),
    'tuples in a set': (
        "xs = []\nfor i in (1, 2, 3):\n    xs.append((i * 10, 't'))\ncells = {p for p in xs}\nprint(sorted(cells))\n",
        '20',
        ['line 3, round 2 of the loop on line 2', '2 * 10'],
    ),
    'tuple in a list': (
        "xs = []\nfor i in (1, 2, 3):\n    xs.append((i, 't'))\nif (1, 't') in xs:\n    print('there')\n",
        'there',
        ['line 3, round 1 of the loop on line 2'],
    ),
    'sum with a changed element': (
        'bins = [0, 0, 0]\nbins[1] = 5\nprint(sum(bins))\n',
        '5',
        ['line 2: bins[1] = 5'],
    ),
    'changed after it was stored': (
        'out = []\ncur = [1]\nout.append(cur)\ncur.pop()\nprint(out)\n',
        '[]',
        ['line 4: cur.pop()'],
    ),
    'changes without effect': (
        'xs = []\nxs.clear()\nxs.append(1)\nxs.extend([])\nxs.clear()\nprint(len(xs))\n',
        '0',
        ['the last of 2 changes of its size by then, on lines 3, 5'],
    ),
    'not changed yet': (
        "lo = 0\nfor mid in [7, 2]:\n    if mid < 5:\n        lo = mid\n    print('lo', lo)\n    break\n",
        'lo 0',
        ['line 4 did not change it, because `mid < 5` was False on line 3'],
    ),
    'left out of a set': (
        "often = {w for w, n in [('ant', 5), ('bee', 1)] if n > 2}\nprint('ja' if 'bee' in often else 'nein')\n",
        'nein',
        ['it was left out there, because `n > 2` was False on line 1', '1 > 2'],
    ),
    'nothing for *rest': (
        'def show(a, *rest):\n    return rest\nprint(show(1))\n',
        '()',
        ['rest = (), because the call on line 3 gives nothing more', '!gave ()'],
    ),
    'default that was returned': (
        "def get(d, key, default=None):\n    if key not in d:\n        return default\n    return d[key]\nages = {'ann': 31, 'bob': 40}\ndel ages['bob']\nprint(get(ages, 'bob'))\n",
        'None',
        ['default = None by default', 'line 3 ran because `key not in d` was True on line 2', "line 6: del ages['bob']"],
    ),
    'nested loops that found nothing': (
        'def g(rows, want):\n    for row in rows:\n        for cell in row:\n            if cell == want:\n                return True\n    return False\nprint(g([[1, 2], [3]], 9))\n',
        'False',
        ['`for row in rows` on line 2 came to its end after 2 rounds', '`for cell in row` on line 3 came to its end after 1 round', '`cell == want` was False on line 4'],
    ),
    'errors that ended nothing': (
        "def h(xs):\n    for x in xs:\n        try:\n            return int(x)\n        except ValueError:\n            pass\n    return None\nprint(h(['a', 'b']))\n",
        'None',
        ['nothing ended it early, because ValueError'],
    ),
    'branch before a break': (
        "status = 'idle'\nfor ev in ['x', 'go', 'stop']:\n    if ev == 'stop':\n        break\n    if ev == 'start':\n        status = 'running'\nprint(status)\n",
        'idle',
        ["line 6 did not change it, because `ev == 'start'` was False on line 5, 2 times"],
    ),
    'global not set': (
        'best = None\ndef scan(xs):\n    global best\n    for x in xs:\n        if x > 10:\n            best = x\nscan([1, 2])\nprint(best)\n',
        'None',
        ['line 6 did not change it, because `x > 10` was False on line 5, 2 times'],
    ),
    'nonlocal not set': (
        'def outer():\n    found = []\n    def inner(x):\n        if x > 5:\n            found.append(x)\n    inner(2)\n    return found\nprint(outer())\n',
        '[]',
        ['line 5 did not change it, because `x > 5` was False on line 4'],
    ),
    'nothing added to nothing': (
        "from collections import defaultdict\nrates = {'GPB': 1.15}\nowed = defaultdict(float)\nfor name, cur in [('Dee', 'GBP')]:\n    owed[name] += 75 * rates.get(cur, 0)\nprint(owed['Dee'])\n",
        '0',
        ["there is no 'GBP' in it"],
    ),
    'key into a table': (
        "def medal(place):\n    return {1: 'gold', 2: 'silver'}[place]\nprint(medal(2))\n",
        'silver',
        ["gave 'silver'", 'given as place = 2 by the call on line 3'],
    ),
    'clipped': (
        'def clip(v):\n    return max(0, min(v, 60))\nprint(clip(70))\n',
        '60',
        ['min(70, 60) gave 60', 'given as v = 70'],
    ),
    'used up in a comprehension': (
        'xs = iter([1, 2])\nmax(xs)\nprint([x for x in xs])\n',
        '[]',
        ['it was used up by then: line 2 had gone through all of it'],
    ),
    'shallow copy': (
        "src = {'a': [1]}\nc = src.copy()\nc['a'].append(2)\nprint(src)\n",
        '2',
        ["line 3: c['a'].append(2)", "c['a'] is in both: line 2 made a copy, but not of what is in it: c = src.copy()"],
    ),
    'list of the class': (
        "class Cart:\n    items = []\n    def put(self, x):\n        self.items.append(x)\na, b = Cart(), Cart()\na.put('pen')\nprint(b.items)\n",
        'pen',
        ['self.items belongs to the class, and all its objects share it: line 2: items = []'],
    ),
    'counted, not summed': (
        'xs = [1, 7]\nxs.append(3)\nprint(sum(1 for x in xs))\n',
        '3',
        ['line 2: xs.append(3)'],
    ),
    'tuple put into a list': (
        "history = []\ndef refuse(amount):\n    history.append(('refused', amount))\nrefuse(200)\nprint(history)\n",
        '200',
        ["line 3: history.append(('refused', amount))", 'given as amount = 200'],
    ),
    'two lines that add': (
        'score = 0\nfor r in [5, 3, 5, 5]:\n    if r == 5:\n        score += 10\n    else:\n        score += r\nprint(score)\n',
        '33',
        ['the last 2 times: += 10  += 10'],
    ),
    'comment inside a statement': (
        "rows = []\nrows.append({'name': 'x',    # shown first\n             'size': 5 + 1})\nprint(rows[0]['size'])\n",
        '6',
        ["rows.append({'name': 'x', 'size': 5 + 1})", '!shown first'],
    ),
    'index of an assignment': (
        'best = [[0] * 3 for _ in range(3)]\nfor i in range(2):\n    best[i + 1][i] = i * 7\nprint(best[2][1])\n',
        '7',
        ['best[1 + 1][1] = 1 * 7'],
    ),
    'end of a long while': (
        'def find(n):\n    i = 0\n    while i < n:\n        if i * i == 50:\n            return i\n        i += 1\n    return -1\nprint(find(9))\n',
        '-1',
        ['line 7 ran because `i < n` was False on line 3', '9 < 9', 'more steps round'],
    ),
    'suppressed error': (
        'from contextlib import suppress\nn = 5\nwith suppress(ValueError):\n    if n != 1:\n        raise ValueError("bad")\ntotal = 3 * 7\nprint("total", total)\n',
        'total 21',
        ['line 6: total = 3 * 7', '!line 6 ran because'],
    ),
    'list in an attribute': (
        "class Box:\n    def __init__(self):\n        self.xs = []\n    def add(self, v):\n        self.xs.append(v)\nb = Box()\nb.add(3); b.add(5)\nprint('n', len(sorted(b.xs)))\n",
        '2',
        ['line 5: self.xs.append(v)', 'the last of 2 changes of its size by then'],
    ),
    'emptied attribute': (
        'class Box:\n    def __init__(self):\n        self.xs = []\n    def add(self, v):\n        self.xs.append(v)\nb = Box()\nb.add(3); b.add(5)\nb.xs.clear()\nprint(b.xs)\n',
        '[]',
        ['line 8: b.xs.clear()'],
    ),
    'OrderedDict': (
        'from collections import OrderedDict\nout = OrderedDict()\nout["north"] = int("99")\nout["east"] = int("10")\nfor name, total in out.items():\n    print(name, total)\n',
        '99',
        ['line 3: out["north"] = int("99")'],
    ),
    'heapify': (
        'import heapq\njobs = []\nfor line in "fetch 5\\nlint 1\\nzip 3".split("\\n"):\n    name, p = line.split()\n    jobs.append((int(p), name))\nheapq.heapify(jobs)\np, job = heapq.heappop(jobs)\nprint(job, p)\n',
        'lint',
        ['line 4, round 2 of the loop on line 3', "line = 'lint 1'"],
    ),
    'sum of booleans': (
        'def paid(who):\n    return who == "bob"\nsent = [paid(w) for w in ["ann", "bob", "cy"]]\nprint(sum(sent), sent.count(True))\n',
        '1 1',
        ['return \'bob\' == "bob"'],
    ),
    'while that never ran': (
        'k = 5\nwhile k < 3:\n    k += 1\nprint(k)\n',
        '5',
        ['line 3 did not change it, because `k < 3` was False on line 2'],
    ),
    'own class': (
        'class Tree:\n    def __init__(self):\n        self.root = None\n    def walk(self):\n        if self.root is None:\n            return\n        yield self.root\nprint(list(Tree().walk()))\n',
        '[]',
        ['nothing got through, because `self.root is None` was True on line 5', 'line 3: self.root = None', '!does not see inside'],
    ),
    'extended by one word': (
        "new = ['file']\nxs = []\nxs.extend(new)\nprint(xs)\n",
        'file',
        ['line 3: xs.extend(new)', "!extend('file')"],
    ),
    'length of a text': (
        'out = ""\nfor ch in "a1b22c":\n    if ch.isalpha():\n        out += ch * 2\nprint(len(out))\n',
        '6',
        ['line 4, round 6', "3 times: += 'aa'  += 'bb'  += 'cc'", '!could have changed'],
    ),
    'the same line again': (
        'best = 0\nfor x in [9, 1]:\n    if x > 5:\n        best = x\nprint(best)\n',
        '9',
        ['best = 9', 'line 4 did not change it again, because `x > 5` was False on line 3'],
    ),
    'literal in a returned tuple': (
        'def both(age):\n    if age < 18:\n        return False, "minor"\n    return True, "fine"\nok, why = both(5)\nprint(ok, why)\n',
        'minor',
        ['line 3: return False, "minor"', 'line 3 ran because `age < 18` was True on line 2'],
    ),
    'literal as an argument': (
        'def fail(msg):\n    print("error:", msg)\nn = 3\nif n > 2:\n    fail("denied")\n',
        'denied',
        ["given as msg = 'denied'", 'line 5 ran because `n > 2` was True on line 4'],
    ),
    'literal among several arguments': (
        'def say(*words):\n    print(" ".join(words))\nn = 3\nif n > 2:\n    say("it", "is locked")\n',
        'locked',
        ['line 5 ran because `n > 2` was True on line 4'],
    ),
    'break before the rest': (
        'total = 0\nfor x in [200, 5, 50]:\n    if x < 10:\n        break\n    total += x\nprint(total)\n',
        '200',
        ['0 += 200', 'the loop was left after this, because `x < 10` was True on line 3'],
    ),
    'nothing to go through': (
        'import re\nn = 0\nfor x in re.findall(r"\\d", "abc"):\n    n += int(x)\nprint(n)\n',
        '0',
        ['line 4 did not change it, because `for x in re.findall(r"\\d", "abc")` on line 3 had nothing to go through'],
    ),
    'item by variable key': (
        "prices = {}\nfor name, p in [('tea', 3), ('oil', 9), ('tea', 4)]:\n    if name not in prices:\n        prices[name] = p\nprint(prices['tea'])\n",
        '3',
        ['line 4 did not change it again, because `name not in prices` was False on line 3'],
    ),
    'list in an item': (
        "stats = {'bad': []}\nfor x in [1, 2]:\n    if x > 5:\n        stats['bad'].append(x)\nprint(stats['bad'])\n",
        '[]',
        ['line 4 did not change it, because `x > 5` was False on line 3, 2 times'],
    ),
    'attribute of a local object': (
        'class P:\n    who = "nobody"\ndef make(rest):\n    p = P()\n    if len(rest) > 2:\n        p.who = rest[0]\n    return p\nprint(make([1]).who)\n',
        'nobody',
        ['line 2: who = "nobody"', 'line 6 did not change it, because `len(rest) > 2` was False on line 5'],
    ),
    'default_factory': (
        "from dataclasses import dataclass, field\n@dataclass\nclass B:\n    name: str\n    tags: list = field(default_factory=list)\nprint(B('a').tags)\n",
        '[]',
        ['line 5: tags: list = field(default_factory=list)'],
    ),
    'moved elements': (
        'xs = [3, 1, 2]\nxs.reverse()\nys = [4, 5, 6]\ndel ys[0]\nprint(xs[0], ys[0])\n',
        '5',
        ['line 4 moved it to ys[0]: del ys[0]'],
    ),
    'reversed list': (
        'xs = [3, 1, 2]\nxs.reverse()\nprint(xs[0])\n',
        '2',
        ['line 2: xs.reverse()'],
    ),
    'key function without return': (
        'def size(s):\n    s * 2\ntry:\n    sorted([3, 1], key=size)\nexcept TypeError as e:\n    print(e)\n',
        'NoneType',
        ['size() came to its end without returning anything'],
    ),
    'number in a PermissionError': (
        'who, n = "ann", int("7")\ntry:\n    raise PermissionError(f"{who} is at {n}")\nexcept PermissionError as e:\n    print(e)\n',
        '7',
        ['int("7")'],
    ),
    'where the dict came from': (
        "def load(t):\n    try:\n        return {'price': int(t)}\n    except ValueError:\n        return {'raw': t}\nprint(load('x')['price'])\n",
        'KeyError',
        ["return {'raw': t}", 'line 5 ran because ValueError'],
    ),
    'who put the key there': (
        "from collections import defaultdict\nh = defaultdict(list)\ndef fire(name):\n    for fn in h[name]:\n        pass\nfire('out')\nprint('out' in h)\n",
        'True',
        ['line 4: for fn in h[name]', "given as name = 'out' by the call on line 6"],
    ),
    'caught once each': (
        'ok = 0\nfor t in ["1", "x", "y"]:\n    try:\n        ok += int(t)\n    except ValueError:\n        pass\nprint(ok)\n',
        '1',
        ["'y' was caught on line 5", "'x' was caught on line 5", '!times'],
    ),
    'a list that was emptied': (
        'xs = [7]\nxs.pop()\nif xs:\n    print("full")\nelse:\n    print("empty")\n',
        'empty',
        ['because `xs` counted as False on line 3', '\n     []', 'line 2: xs.pop()'],
    ),
    'default': (
        'def f(a, b=5):\n    print("b is", b)\nf(1)\n',
        '5',
        ['line 1: b = 5 by default, because the call on line 3 does not give it', '!given as'],
    ),
    'after a loop': (
        'def find(xs, want):\n    for x in xs:\n        if x == want:\n            return "hit"\n        if x > want:\n            break\n    return "miss"\nprint(find([1, 4], 3))\n',
        'miss',
        ['line 7: return "miss"', 'line 7 could have been skipped, but `x > want` was True on line 5'],
    ),
    'captured variables': (
        'def f(a):\n    if not all(x < a for x in [1, 5]):\n        raise ValueError("too big")\nf(3)\n',
        'too big',
        ['line 3: raise ValueError("too big")', 'line 3 ran because `not all(x < a for x in [1, 5])` was True on line 2'],
    ),
    'times zero': (
        'rate = 0.0\nn = int("3")\ncost = n * rate\nprint(f"cost {cost:.2f}")\n',
        '0.00',
        ['line 3: cost = n * rate', 'line 1: rate = 0.0'],
    ),
    'found in a list': (
        'seen = []\nfor w in ["a", "b", "a"]:\n    if w in seen:\n        print("dup", w)\n    seen.append(w)\n',
        'dup',
        ['line 4 ran because `w in seen` was True on line 3', 'line 5, round 1 of the loop on line 2: seen.append(w)'],
    ),
    'key taken out': (
        'd = {"a": 1, "b": 2}\nfor k in list(d):\n    if d[k] < 2:\n        del d[k]\nprint(d.get("a"))\n',
        'None',
        ["there is no 'a' in it any more", 'line 4, round 1 of the loop on line 2: del d[k]', "del {'a': 1, 'b': 2}['a']", 'line 4 ran because `d[k] < 2` was True on line 3'],
    ),
    'no return': (
        'def find(xs, w):\n    for x in xs:\n        if x == w:\n            return x\nprint("result:", find([1, 2], 3))\n',
        'None',
        ['find() came to its end without returning anything', 'it came that far because `for x in xs` on line 2 came to its end after 2 rounds', 'nothing ended it early, because `x == w` was False on line 3, 2 times'],
    ),
    'item not set': (
        'state = {"name": "bob", "n": 1}\nnew = "al"\nif len(new) > 3:\n    state["name"] = new\nif new == "x":\n    state["n"] = 2\nprint(state["name"])\n',
        'bob',
        ['line 1: state = {"name": "bob", "n": 1}', 'line 4 did not change it, because `len(new) > 3` was False on line 3', '!line 6'],
    ),
    'sum of Decimals': (
        'from decimal import Decimal\nentries = []\nentries.append(Decimal(10))\nentries.append(Decimal(20))\nprint(sum((e for e in entries), Decimal()))\n',
        '30',
        ['line 4: entries.append(Decimal(20))'],
    ),
    'object hook': (
        'import json\nclass P:\n    def __init__(self, x):\n        self.x = x\ntext = \'[{"x": 3}, {"x": 7}]\'\nps = json.loads(text, object_hook=lambda d: P(d["x"]))\nprint(ps[1].x * 10)\n',
        '70',
        ['given as x = 7', 'line 5: text ='],
    ),
    'output before files': (
        'with open("o.txt", "w") as f:\n    f.write("total 5\\n")\nprint("total", 4)\n',
        'total',
        ['line 1 of the output'],
    ),
    'error in eval': (
        'n = 0\nprint(eval("7 / n", {"n": n}))\n',
        'ZeroDivisionError',
        ['eval("7 / n", {"n": 0}) raised ZeroDivisionError: division by zero'],
    ),
    'a thread that ends last': (
        'import threading, time\ndef late():\n    time.sleep(0.05)\n    print("late", 2 * 3)\nthreading.Thread(target=late).start()\n',
        'late',
        ['print("late", 2 * 3)'],
    ),
    "early exit": (
        "def first(xs):\n    for x in xs:\n        if x > 5:\n            return x * 2\nprint(first([1, 9]))\n",
        "18",
        ["return 9 * 2", "line 4 ran because `x > 5` was True on line 3", "9 > 5"],
    ),
    "left by break": (
        "for x in [1, 9, 3]:\n    if x > 5:\n        break\nprint('after', x)\n",
        "after 9",
        ["How come 9?", "x = 9", "the loop was left there, because `x > 5` was True on line 2"],
    ),
    "for else": (
        "limit = 3\nfor n in range(limit):\n    if n == 7:\n        break\nelse:\n    print('not found')\n",
        "not found",
        ["line 6 ran because `for n in range(limit)` on line 2 came to its end after 3 rounds",
         "nothing ended it early, because `n == 7` was False on line 3, 3 times", "limit = 3"],
    ),
    "nothing found": (
        "def find(xs):\n    for x in xs:\n        if x == 7:\n            return x\n    return -1\nprint(find([]))\n",
        "-1",
        ["line 5 ran because `for x in xs` on line 2 had nothing to go through"],
    ),
    "skipped by continue": (
        "total = 0\nfor price in [1, 2, 500]:\n    if price > 100:\n        continue\n    total += price\nprint(total)\n",
        "3",
        ["1 += 2", "line 5 could have changed it after this, but `price > 100` was True"],
    ),
    "not changed": (
        "price = 10\nsale = False\nif sale:\n    price = 8\nprint(price)\n",
        "10",
        ["line 1: price = 10", "line 4 did not change it, because `sale` was False on line 3", "sale = False"],
    ),
    "while": (
        "i = 0\nwhile i < 5:\n    i += 2\nprint(i)\n",
        "6",
        ["4 += 2", "3 times: += 2  += 2  += 2", "line 3 ran because `i < 5` was True on line 2"],
    ),
    "while True": (
        "n = 1\nwhile True:\n    n *= 3\n    if n > 20:\n        break\nprint(n)\n",
        "27",
        ["9 *= 3", "!`True` was True"],
    ),
    "picked": (
        "nums = [1, 2, 3]\nprint([n for n in nums if n > 2])\n",
        "3",
        ["nums = [1, 2, 3]", "it was picked because `n > 2` was True", "3 > 2"],
    ),
    "list grows": (
        "import statistics\nxs = []\nfor v in (3, 9, 4):\n    xs.append(v)\nprint(statistics.median(xs))\n",
        "4",
        ["xs.append(v)", "the last of 3 changes of its size by then, on line 4", "v = 4"],
    ),
    "how many": (
        "words = 'a b c'.split()\nseen = set()\nfor w in words:\n    seen.add(w)\nprint(len(seen))\n",
        "3",
        ["seen.add(w)", "the last of 3 changes of its size by then, on line 4"],
    ),
    "in a dictionary": ("d = {}\nd['a'] = 1\nprint('a' in d)\n", "True", ["'a' in {'a': 1}", "line 2: d['a'] = 1"]),
    "largest addend": (
        "nums = [1, 2, 3]\nrate = 5\nprint(sum(n * rate for n in nums if n > 1))\n",
        "25",
        ["3 * 5 gave 15"],
    ),
    "added up by key": (
        "d = {}\nfor w, n in [('a', 1), ('b', 2), ('a', 3)]:\n    d.setdefault(w, [0])\n    d[w][0] += n\nprint(d['a'][0])\n",
        "4",
        ["1 += 3", "2 times: += 1  += 3"],
    ),
    "minus": ("x = -3\nprint(x ** 2)\n", "9", ["(-3) ** 2"]),
    "starred": ("a = [1, 2]\nprint(*a, sep='-')\n", "2", ["line 1: a = [1, 2]"]),
    "raised": (
        "def f(limit):\n    raise RuntimeError(f'gave up after {limit}')\ntry:\n    f(4)\nexcept RuntimeError as e:\n    print('error:', e)\n",
        "4",
        ["f'gave up after {4}'", "given as limit = 4 by the call on line 4"],
    ),
    "raised by super": (
        "class Bad(Exception):\n    def __init__(self, state):\n        super().__init__(f'not in {state}')\n"
        "try:\n    raise Bad('PAUSED')\nexcept Bad as e:\n    print(e)\n",
        "PAUSED",
        ["f'not in {'PAUSED'}'", "given as state = 'PAUSED' by the call on line 5", "!given as self"],
    ),
    "caught": (
        "try:\n    n = int('x7')\nexcept ValueError:\n    n = -1\nprint(n)\n",
        "-1",
        ["n = -1", "line 4 ran because ValueError: invalid literal for int() with base 10: 'x7' was caught on line 3"],
    ),
    "after a try": (
        "def f(n):\n    if n > 3:\n        raise ValueError(n)\ntry:\n    f(12)\n    raise KeyError\nexcept ValueError:\n    pass\nx = 5\nprint(x)\n",
        "5",
        ["line 9: x = 5", "!caught"],
    ),
    "dataclass": (
        "from dataclasses import dataclass\n@dataclass\nclass A:\n    x: int\n    y: int\n    def __post_init__(self):\n        self.z = self.x * self.y\nprint(A(3, 4).z)\n",
        "12",
        ["self.z = 3 * 4", "print(A(3, 4).z)"],
    ),
    "replace": (
        "from dataclasses import dataclass, replace, asdict\n@dataclass\nclass T:\n    who: str\n    memo: str\n"
        "t = T('ann', 'one')\nu = replace(t, memo='two')\nprint(asdict(u))\n",
        "ann",
        ["u = replace(t, memo='two')", "t = T('ann', 'one')"],
    ),
    "library object": (
        "import configparser\nINI = '[server]\\nport = 8080\\n'\ncp = configparser.ConfigParser()\ncp.read_string(INI)\nprint(cp['server']['port'])\n",
        "8080",
        ["cp.read_string(INI)"],
    ),
    "thread": (
        "import threading\ndef work(out):\n    out.append(6 * 7)\nout = []\nt = threading.Thread(target=work, args=(out,))\nt.start(); t.join()\nprint(out[0])\n",
        "42",
        ["line 3: out.append(6 * 7)"],
    ),
    "pool": (
        "from concurrent.futures import ThreadPoolExecutor\ndef sq(n):\n    return n * n\nwith ThreadPoolExecutor() as p:\n    print(p.submit(sq, 9).result())\n",
        "81",
        ["return 9 * 9", "given as n = 9"],
    ),
    "how many copies": ("n = len('abcd')\nprint('-' * n)\n", "-", ["'-' * 4", "n = len('abcd')"]),
    "long text": (
        "DATA = '''name,units\nnorth,12\nsouth,7\n'''\nrows = [l.split(',') for l in DATA.splitlines()]\nprint(rows[2][1])\n",
        "7",
        ["DATA = '''name,units", "south,«7»"],
    ),
    "long statement": (
        "rows = [\n    ('a', 1),\n    ('b', 2),\n    ('c', 3),\n    ('d', 4),\n]\nprint(rows[2][1])\n",
        "3",
        ["rows = [ …", "('c', «3»),"],
    ),
    "not seen inside": (
        "import os\nn = os.getpid()\nprint('pid', n > 0)\n",
        "True",
        ["The trail ends here: howcome does not see inside getpid()."],
    ),
    "named constant": (
        "from decimal import Decimal\nCENT = Decimal('0.01')\nprice = Decimal('2.505')\nprint(price.quantize(CENT))\n",
        "2.50",
        ["price = Decimal('2.505')", "!CENT = Decimal"],
    ),
    "sorted as text": (
        "rows = [{'who': 'ana', 'start': '3/1'}, {'who': 'ben', 'start': '11/2'}]\nrows.sort(key=lambda r: r['start'])\nprint('oldest:', rows[0]['who'])\n",
        "ben",
        ["line 2 put rows[0] there: rows.sort(key=lambda r: r['start'])", "line 1: rows"],
    ),
    "chosen": (
        "people = [('ann', 3), ('bob', 9)]\nbest = max(people, key=lambda p: p[1])\nprint(best[0])\n",
        "bob",
        ["line 2 chose best: best = max(people, key=lambda p: p[1])"],
    ),
    "chosen by a test": (
        "best = ('none', 0)\nfor name, age in [('ann', 3), ('bob', 9), ('cid', 4)]:\n    if age > best[1]:\n        best = (name, age)\nprint(best[0])\n",
        "bob",
        ["line 4 set best: best = (name, age), because `age > best[1]` was True", "name = 'bob'"],
    ),
    "missing key": (
        "stock = {'nut': 7}\nwanted = 'Nut'\nprint(stock.get(wanted, 0))\n",
        "0",
        ["there is no 'Nut' in it, but there is 'nut'", "line 2: wanted = 'Nut'"],
    ),
    "key error": (
        "stock = {'nut': 7}\nwanted = 'nut '\nprint(stock[wanted])\n",
        "KeyError",
        ["raised KeyError: 'nut '", "there is no 'nut ' in it, but there is 'nut'", "line 2: wanted = 'nut '"],
    ),
    "used up": (
        "g = (i * i for i in range(3))\nprint(sum(g))\nprint('again', sum(g))\n",
        "again 0",
        ["there was nothing to go through", "it was used up by then: line 2 had gone through all of it"],
    ),
    "all": (
        "words = ['three', 'one', 'seven']\nprint(all(len(w) > 3 for w in words))\n",
        "False",
        ["3 > 3 gave False", "len('one') gave 3"],
    ),
    "filtered": ("print([x for x in range(10) if x % 2])\n", "7", ["picked because `x % 2` counted as True"]),
    "asked its own class": (
        "class B:\n    def __init__(self, xs): self.xs = xs\n    def __contains__(self, x): return x in self.xs\nb = B([1, 9])\nprint(9 in b)\n",
        "True",
        ["line 3: return x in self.xs", "return 9 in [1, 9]"],
    ),
    "same list twice": (
        "m = [[0] * 2] * 3\nm[0][1] = 5\nprint(m[2][1])\n",
        "5",
        ["m[2] is shared: line 1 put the same one in several places: m = [[0] * 2] * 3", "m[0][1] = 5"],
    ),
    "shared default": (
        "def add(x, cart=[]):\n    cart.append(x)\n    return cart\nadd('a')\nprint(len(add('b')))\n",
        "2",
        ["add('b') is the default on line 1, which was made once and is shared by all calls"],
    ),
    "not empty any more": (
        "def f(goal):\n    path = []\n    while goal:\n        path.append(goal)\n        goal -= 1\n    return path[::-1]\nif f(3) is None:\n    print('no')\nelse:\n    print('steps')\n",
        "steps",
        ["return [1, 2, 3]", "path.append(goal)", "!path = []"],
    ),
    "the test that mattered": (
        "error = 'none'\nleft = 3\nwhile left > 0:\n    left -= 1\n    if left == 5:\n        error = 'stuck'\nprint(error)\n",
        "none",
        ["line 6 did not change it, because `left == 5` was False on line 5, 3 times"],
    ),
    "break": (
        "found = None\nfor i, x in enumerate([4, 20, 3]):\n    if x > 10:\n        found = i\n        break\nprint(found)\n",
        "1",
        ["only because `x > 10` was True", "i = 1", "!could have changed"],
    ),
    "its own round": (
        "rows = [{'score': ''}, {'score': '7'}]\nfor row in rows:\n    if not row['score']:\n        continue\n    print(int(row['score']))\n",
        "7",
        ["because `not row['score']` was False", "!was True"],
    ),
    "number before word": ("d = {'a': 1 + 1}\nprint(d)\n", "'a': 2", ["How come 2?"]),
    "two of the same": (
        "a = {'x': 1, 'y': [1, 2]}\nb = {'x': 1, 'y': [1, 3]}\nprint(a == b)\n",
        "False",
        ["{'x': 1, 'y': [1, 2]} == {'x': 1, 'y': [1, 3]}"],
    ),
    "reduce": (
        "import functools\nprint(functools.reduce(lambda a, b: a * b, [2, 3, 7]))\n",
        "42",
        ["6 * 7", "2 * 3"],
    ),
    "changed field": (
        "from dataclasses import dataclass\n@dataclass\nclass Item:\n    name: str\n    qty: int\na = Item('nut', 22)\na.qty += 100\nprint(a)\n",
        "122",
        ["line 7: a.qty += 100", "22 += 100"],
    ),
    "which element": (
        "import itertools\nxs = [\n    101,\n    102,\n    103,\n    104,\n    105,\n    106,\n]\nprint(list(itertools.pairwise(xs))[2])\n",
        "103",
        ["«103»"],
    ),
    "from a set": (
        "ids = [\n    1,\n    2,\n    3,\n    4,\n    5,\n]\nlate = {5: 'eli', 4: 'max'}\nprint(set(ids) - {1, 2} - late.keys())\n",
        "3",
        ["«3»"],
    ),
    "beyond sixteen bits": (
        "text = '🎉 cake,12\\n🎈 balloons,30\\nplates,8'\ntotal = 0\nfor line in text.split('\\n'):\n    name, n = line.split(',')\n    total += int(n)\nprint('🎉', total)\n",
        "🎉 50",
        ["How come 50?", "42 += 8", "plates,«8»"],
    ),
    "asserts": (
        "def f(n):\n    assert n > 2, 'small'\n    return n * 2\nassert f(3) == 6\nprint('fine')\n",
        "fine",
        ["only because `assert f(3) == 6` held"],
    ),
    "generator given to a library": (
        "import statistics\ndef cut(ps):\n    for p in ps:\n        yield p * 0.5\nprint(statistics.mean(cut([4, 8])))\n",
        "3",
        ["statistics.mean(<generator>) gave 3.0", "line 4, round 2 of the loop on line 3: yield p * 0.5", "8 * 0.5 gave 4.0"],
    ),
    "context manager": (
        "import contextlib\n@contextlib.contextmanager\ndef tag(name):\n    print('<' + name)\n    yield\nwith tag('b'):\n    pass\n",
        "<b",
        ["print('<' + 'b')", "given as name = 'b' by the call on line 6"],
    ),
    "arguments of a thread": (
        "import threading\ndef f(n, k=2):\n    print(n * k)\nt = threading.Thread(target=f, args=(3,))\nt.start()\nt.join()\n",
        "6",
        ["print(3 * 2)", "given as n = 3 by the call on line 5", "line 4: t = threading.Thread(target=f, args=(3,))"],
    ),
    "async for": (
        "import asyncio\nasync def ticks():\n    for i in range(3):\n        yield i * 2\nasync def main():\n    async for t in ticks():\n"
        "        last = t\n    print('last', last, [t + 1 async for t in ticks()])\nasyncio.run(main())\n",
        "last 4",
        ["last = 4", "line 6, round 3: async for t in ticks()", "t = 4", "2 * 2 gave 4"],
    ),
    "nothing passes": (
        "xs = [1, 2]\nfound = [x for x in xs if x > 5]\nprint('found', len(found))\n",
        "found 0",
        ["found = []", "nothing got through, because `x > 5` was False, 2 times"],
    ),
    "nothing given": (
        "def big(xs):\n    for x in xs:\n        if x > 5:\n            yield x\nprint(sum(big([1, 2])))\nprint(next((x for x in [3] if x < 0), 'none'))\n",
        "none",
        ["nothing got through, because `x < 0` was False", "!nothing to go through"],
    ),
    "nothing filtered": (
        "print(sum(filter(lambda v: v > 5, [1, 2])))\n",
        "0",
        ["nothing got through: `filter(lambda v: v > 5, [1, 2])` kept all 2 out"],
    ),
    "nothing summed": (
        "def big(xs):\n    for x in xs:\n        if x > 5:\n            yield x\nprint(sum(big([1, 2])))\n",
        "0",
        ["nothing got through, because `x > 5` was False on line 3, 2 times", "!does not see"],
    ),
    "file written and read": (
        "import os\nwith open('n.txt', 'w') as f:\n    f.write(str(len('abc') + 4) + '\\n')\nwith open('n.txt') as f:\n    n = int(f.read())\n"
        "os.remove('n.txt')\nprint('n is', n)\n",
        "n is 7",
        ["int('7\\n') gave 7", "line 3: f.write(str(len('abc') + 4) + '\\n')", "3 + 4"],
    ),
    "two runs of one line": (
        'a, b = 0, 1\nfor _ in range(5):\n    a, b = b, a + b\nprint(a)\n',
        '5',
        ['line 3, round 5', 'line 3, round 4', '2 + 3 gave 5', 'line 3, round 2', '1 + 1 gave 2', 'line 1: a, b = 0, 1'],
    ),
    "a dict filled later": (
        'box = {"n": 0, "m": 0}\nfor k in [1, 5, 1]:\n    if k > 3:\n        box["n"] = k\nprint(box)\n',
        '{',
        ['line 1: box = {', '!could have changed'],
    ),
    "reduced and extended": (
        'b = [4]\nb.pop()\nb += []\nprint("left" if b else "nothing")\nd = {"a": 1}\nd["b"] = 2\nd |= {"c": 3}\nprint(len(d))\n',
        'nothing',
        ['[] += []'],
    ),
    "called by Python itself": (
        'class Plain:\n    def __getattr__(self, name):\n        return "dyn " + name\n\n\ndef show(p):\n    return p.color\n\n'
        '\ndef page(p):\n    return show(p)\n\n\nprint(page(Plain()))\n',
        'color',
        ["given as name = 'color' by the call on line 7"],
    ),
    "__exit__": (
        'class Timer:\n    def __enter__(self):\n        return self\n\n    def __exit__(self, kind, value, tb):\n'
        '        self.failed = kind is not None\n\n\ndef job(t, n):\n    with t:\n        n += 1\n\n\nt = Timer()\njob(t, 5)\n'
        'print(t.failed)\n',
        'False',
        ['given as kind = None by the call on line 10'],
    ),
    "called by sum()": (
        'class Row:\n    def __getitem__(self, i):\n        if i > 2:\n            raise IndexError(i)\n        return i * 10\n'
        '\n\ndef total(r):\n    return sum(r)\n\n\ndef report(r):\n    return total(r)\n\n\nprint(report(Row()))\n',
        '30',
        ['given as i = 2 by the call on line 9'],
    ),
    "called by eval()": (
        'def area(w, h):\n    return w * h\n\n\ndef compute(formula):\n    return eval(formula, {"area": area})\n\n\n'
        'def outer(x):\n    return compute(x)\n\n\nprint(outer("area(3, 4)"))\n',
        '12',
        ['given as w = 3 by the call on line 6'],
    ),
    "a pool of threads": (
        'from concurrent.futures import ThreadPoolExecutor\n\n\ndef neg(n):\n    return -n\n\n\n'
        'with ThreadPoolExecutor(2) as pool:\n    jobs = [pool.submit(neg, n) for n in range(1, 5)]\n'
        'print([j.result() for j in jobs])\n',
        '-2',
        ['given as n = 2 by the call on line 9', 'line 9, round 2', 'n = 2'],
    ),
    "used up later": (
        'rows = map(str, [1, 2])\nfirst = list(rows)\nsecond = list(rows)\nprint(first)\nprint(second)\n',
        "['",
        ["list(<map>) gave ['1', '2']", '!used up'],
    ),
    "used up before": (
        'rows = map(str, [1, 2])\nfirst = list(rows)\nsecond = list(rows)\nprint(first)\nprint(second)\n',
        '[]',
        ['it was used up by then: line 2 had gone through all of it'],
    ),
    "the else of a loop": (
        'def label(xs):\n    text = "small"\n    for x in xs:\n        text = "large"\n    else:\n'
        '        text = "all " + text\n    return text\n\n\nprint(label([]))\n',
        'small',
        ['line 6: text = "all " + text', '!only because', '!could have changed', 'line 2: text = "small"'],
    ),
    "functools.partial": (
        'import functools\n\n\ndef f(a, c=3):\n    return c\n\n\ng = functools.partial(f, c=9)\nprint(g(1))\n',
        '9',
        ['given as c = 9', 'line 8: g = functools.partial(f, c=9)', '!by default'],
    ),
    "no keywords": (
        'def f(**kw):\n    return kw\n\n\nprint(f())\n',
        '{}',
        ['kw = {}, because the call on line 5 gives nothing more'],
    ),
    "a method that sets nothing": (
        'class Store:\n    def __init__(self):\n        self.data = {}\n\n    def __setitem__(self, k, v):\n'
        '        if v is None:\n            return\n        self.data[k] = v\n\n    def __len__(self):\n'
        '        return len(self.data)\n\n\ns = Store()\ns["a"] = 1\ns["b"] = None\ns["c"] = None\nprint(bool(s))\n',
        'True',
        ['line 14: s = Store()', '!the last of'],
    ),
    "two tests in a comprehension": (
        'print([x for x in [1, 5, 9] if x > 1 if x < 0])\n',
        '[]',
        ['because `x < 0` was False, 2 times and `x > 1` was False', 'it came that far because `x > 1` was True', '!picked'],
    ),
    "false in different ways": (
        'xs = [5, 6, 0, None]\nprint([x for x in xs if x and x > 10])\n',
        '[]',
        ['`x and x > 10` was not true, 4 times'],
    ),
    "a loop that never ran, three times": (
        'def roman(n):\n    out = ""\n    for v in [10, 5, 1]:\n        while n >= v:\n            out += "x"\n'
        '            n -= v\n    return out\n\n\nprint(repr(roman(0)))\n',
        "''",
        ['line 5 did not change it, because `n >= v` was False on line 4, 3 times'],
    ),
    "return and finally": (
        'def job(n):\n    try:\n        return n * 2\n    finally:\n        print("bye")\n\n\nx = 5\ny = job(x)\nprint(y)\n',
        '10',
        ['line 3: return n * 2', 'return 5 * 2', 'given as n = 5'],
    ),
    "return in a with": (
        'class Conn:\n    def __init__(self):\n        self.open = 0\n\n    def __enter__(self):\n        self.open += 1\n'
        '        return self\n\n    def __exit__(self, *a):\n        self.open -= 1\n\n\nconn = Conn()\n\n\ndef load(q):\n'
        '    with conn:\n        return q * 2\n\n\nx = 4\ny = load(x)\nprint(y)\n',
        '8',
        ['line 18: return q * 2', 'return 4 * 2', 'given as q = 4'],
    ),
    "nothing in the next list": (
        'rows = [1, 5, 8]\nbig = [r for r in rows if r > 10]\nprint([r * 2 for r in big])\n',
        '[]',
        ['there was nothing to go through', 'line 2: big = [r for r in rows if r > 10]', '`r > 10` was False, 3 times'],
    ),
    "a sum with zero": (
        'class Counter:\n    def __init__(self):\n        self.n = 0\n\n    def add(self, k):\n        self.n = self.n + k\n\n'
        '\nd = Counter()\nd.add(5)\nprint(d.n)\n',
        '5',
        ['self.n = 0 + 5', 'given as k = 5', 'line 10: d.add(5)'],
    ),
    "one less every round": (
        'lives = 3\nfor hit in "ab":\n    lives = lives - 1\nprint(lives)\n',
        '1',
        ['lives = 2 - 1', 'lives = 3 - 1', 'line 1: lives = 3'],
    ),
    "where a price is written": (
        'prices = {"tea": 3}\norder = [("tea", 1)]\nfor item, n in order:\n    print(prices[item])\n',
        '3',
        ['3 is written on line 1: prices = {"tea": 3}', "item = 'tea'"],
    ),
    "no such attribute": (
        'class C:\n    pass\n\n\nc = C()\ncolor = None\nif color:\n    c.size = 5\nprint(getattr(c, "size", 7))\n',
        '7',
        ["it has no 'size'", 'line 5: c = C()'],
    ),
    "a generator with a name": (
        'evens = (x for x in [1, 3, 5] if x % 2 == 0)\nprint(next(evens, "no even"))\n',
        'no even',
        ['nothing got through, because `x % 2 == 0` was False on line 1, 3 times'],
    ),
    "no case for it": (
        'speed = 3\nmode = "auto"\nmatch mode:\n    case "manual":\n        speed = 6\nprint(speed)\n',
        '3',
        ['line 1: speed = 3', 'line 5 did not change it, because `match mode` found no case for it on line 3', "'auto'", 'line 2: mode = "auto"'],
    ),
    "what a coroutine returns": (
        'def averager():\n    total = 0\n    while (v := (yield)) is not None:\n        total += v\n    return total\n\n\n'
        'co = averager()\nnext(co)\nfor v in [10, 20]:\n    co.send(v)\ntry:\n    co.send(None)\n'
        'except StopIteration as stop:\n    result = stop.value\nprint(result)\n',
        '30',
        ['line 5: return total', '10 += 20'],
    ),
    "left before it was found": (
        'def gap(xs):\n    found = None\n    for a, b in zip(xs, xs[1:]):\n        if b < a:\n            break\n'
        '        if b - a > 3:\n            found = (a, b)\n    return found\n\n\nprint(gap([1, 2, 4, 3, 9]))\n',
        'None',
        ['because `b - a > 3` was False on line 6, 2 times', 'after that the loop was left, because `b < a` was True on line 4'],
    ),
    "one of two pairs": (
        'def look(xs, i):\n    return xs[i] if i < len(xs) else (None, None)\n\n\nkind, text = look([("a", 1)], 1)\n'
        'print(text)\n',
        'None',
        ['(None, None)', '1 < 1 gave False'],
    ),
    "a csv writer": (
        'import csv\nimport sys\n\nw = csv.writer(sys.stdout)\n'
        'w.writerows([r["id"], r["note"]] for r in [{"id": 1, "note": "x"}])\nimport io\nbuf = io.StringIO()\n'
        'csv.writer(buf).writerows([r["id"], r["note"]] for r in [{"id": 1, "note": "x"}])\nprint(buf.getvalue())\n',
        'x',
        ['writerows', '!1.writerows'],
    ),
    "a list in a dict": (
        'w = {}\nw.setdefault("k", []).append(1)\nw["k"].append(2)\nprint(w)\n',
        '[',
        ['line 4: print(w)', 'line 2:', 'line 3:', '!line 4: print(w)\n  4'],
    ),
    "a byte in a bytearray": (
        "out = bytearray()\nfor n in [5, 9]:\n    out.append(n + 1)\nout.extend(bytes([len(out)]))\nout[0] = 77\nprint('first', out[0])\nprint('second', out[1])\n",
        "second 10",
        ["line 3, round 2", "out.append(9 + 1)", "n = 9", "!line 4"],
    ),
    "a byte from extend": (
        "out = bytearray()\nfor n in [5, 9]:\n    out.append(n + 1)\nout.extend(bytes([len(out)]))\nprint('third', out[2])\n",
        "third 2",
        ["bytearray(b'\\x06\\n\\x02')[2] gave 2", "line 4: out.extend(bytes([len(out)]))"],
    ),
    "too far in a list that grew": (
        "xs = [1]\nxs.append(2)\nxs[5] = 1\n",
        "IndexError",
        ["[1, 2][5] = 1 raised IndexError"],
    ),
    "a container by its new contents": (
        'def summary(xs):\n    good = []\n    for x in xs:\n        if x > 1:\n            good.append(x)\n'
        '    return {"good": good}\nprint(summary([1, 2, 3]))\n',
        '{',
        ['return {"good": [2, 3]}'],
    ),
    "after a caught raise": (
        'def f(n):\n    try:\n        if n < 0:\n            raise ValueError\n    except ValueError:\n        pass\n'
        "    print('after', 1)\nf(3)\n",
        'after',
        ["line 7: print('after', 1)", '!because'],
    ),
    "in a finally": (
        "def f(n):\n    try:\n        if n < 0:\n            return 'neg'\n        return 'pos'\n    finally:\n"
        "        print('closed')\nf(3)\n",
        'closed',
        ["line 7: print('closed')", '!because'],
    ),
    "after a finally": (
        "def f(n):\n    try:\n        if n < 0:\n            return 'neg'\n    finally:\n        n += 1\n    print('on', 1)\n"
        'f(3)\n',
        'on',
        ['line 7 ran because `n < 0` was False on line 3'],
    ),
    "after a suppressed raise": (
        'from contextlib import suppress\ndef f(n):\n    with suppress(ValueError):\n        if n < 0:\n'
        "            raise ValueError\n    print('on', 1)\nf(3)\n",
        'on',
        ["line 6: print('on', 1)", '!because'],
    ),
    "after a with that raises": (
        "def f(n):\n    with open('x.txt', 'w') as g:\n        if n < 0:\n            raise ValueError\n    print('on', 1)\n"
        'f(3)\n',
        'on',
        ['line 5 ran because `n < 0` was False on line 3'],
    ),
    "past a nested return": (
        "def f(a, b):\n    if a:\n        if b:\n            return 'both'\n    return 'not both'\nprint(f(0, 1))\n",
        'not both',
        ['line 5 could have been skipped, but `a` counted as False on line 2'],
    ),
    "past the inner of two tests": (
        "def f(a, b):\n    if a:\n        if b:\n            return 'both'\n    return 'not both'\nprint(f(1, 0))\n",
        'not both',
        ['line 5 ran because `b` counted as False on line 3', '!`a` counted'],
    ),
    "a loop left by break or return": (
        'def f(xs):\n    for x in xs:\n        if x > 5:\n            break\n        if x == 3:\n            return x\n'
        "    return 'none'\nprint(f([1, 2]))\n",
        'none',
        ['line 7 could have been skipped, but `for x in xs` on line 2 came to its end after 2 rounds'],
    ),
    "continue and the test after it": (
        'def g(xs):\n    i = 0\n    while i < len(xs):\n        i += 1\n        if xs[i - 1] % 2:\n            continue\n'
        '        print("even")\ng([1, 2])\n',
        'even',
        ['2 % 2', '1 < 2', '!counted as True'],
    ),
    "only so many times for this one": (
        'xs = [9, 1, 7, 5]\nbest = [1] * 4\nfor i in range(4):\n    for j in range(i):\n        if xs[j] < xs[i]:\n'
        '            best[i] = best[j] + 1\nprint(best[3])\n',
        '2',
        ['best[3] = 1 + 1', 'line 6 did not change it, because `xs[j] < xs[i]` was False on line 5\n'],
    ),
    "one update of three keys": (
        "d = {}\nd.update({'a': 1, 'b': 2, 'c': 3})\nd['x'] = 1\nprint('size', len(d))\n",
        'size 4',
        ['the last of 2 changes of its size by then, on lines 2, 3'],
    ),
    "a deep copy after a shallow one": (
        'import copy\nrows = [[1], [2]]\nview = list(rows)\nsave = copy.deepcopy(rows)\nsave[0].append(9)\nprint(save)\n'
        'print(rows)\n',
        '9',
        ['line 5: save[0].append(9)', '!is in both'],
    ),
    "sorted and then moved": (
        "rows = [{'n': 3}, {'n': 1}, {'n': 2}]\nrows.sort(key=lambda r: r['n'])\nrows.pop(0)\nprint('first', rows[0]['n'])\n",
        'first 2',
        ['line 1: rows = ', '!put rows[0] there'],
    ),
    "sorted and still there": (
        "rows = [{'n': 3}, {'n': 1}, {'n': 2}]\nrows.sort(key=lambda r: r['n'])\nprint('first', rows[0]['n'])\n",
        'first 1',
        ['line 2 put rows[0] there'],
    ),
    "moved by the last of two": (
        'xs = [7, 8, 9]\nxs.insert(0, 1)\nxs.remove(7)\nprint(xs[1])\n',
        '8',
        ['line 3 moved it to xs[1]: xs.remove(7)'],
    ),
    "a copy was made of it": (
        "rows = [[1], [2]]\nback = rows[:]\nprint('second', rows[1])\n",
        ']',
        ['line 1: rows = [[1], [2]]', '!line 2: back'],
    ),
    "one starred argument": (
        "w = 'end'\nxs = []\nxs.append(2)\nprint(w, *xs)\n",
        'end',
        ["print('end', *[2])"],
    ),
    "a generator asked with in": (
        "a, b = 2, 4\nevens = (n for n in [a, 3, b] if n % 2 == 0)\nprint('has', 2 in evens, 7 in evens, list(evens))\n",
        'has True',
        ['picked because `n % 2 == 0` was True', 'line 1: a, b = 2, 4'],
    ),
    "used up by in": (
        "a, b = 2, 4\nevens = (n for n in [a, 3, b] if n % 2 == 0)\nx = 7 in evens\nprint('rest', list(evens))\n",
        '[]',
        ['it was used up by then: line 3 had gone through all of it'],
    ),
    "a date as a key": (
        'from datetime import date\nhours = {}\nhours[date(2024, 1, 1)] = 7\nhours[date(2024, 1, 2)] = 8\n'
        'print(hours[date(2024, 1, 1)])\n',
        '7',
        ['line 3: hours[date(2024, 1, 1)] = 7'],
    ),
    "a dataclass as a key": (
        'from dataclasses import dataclass\n@dataclass(frozen=True)\nclass P:\n    x: int\nd = {}\nd[P(1)] = 7\nd[P(2)] = 8\n'
        "print('one', d[P(1)])\n",
        'one 7',
        ['line 6: d[P(1)] = 7'],
    ),
    "a stale cached_property": (
        'from functools import cached_property\nclass Order:\n    def __init__(self, items):\n        self.items = items\n'
        '    @cached_property\n    def total(self):\n        return sum(self.items)\no = Order([5, 20])\nprint(o.total)\n'
        'o.items.append(3)\nprint("now", o.total)\n',
        'now 25',
        ['line 7: return sum(self.items)', 'sum([5, 20]) gave 25'],
    ),
    "added to a word": (
        'def grade(points):\n    g = "B"\n    if points % 10 < 3:\n        g += "-"\n    return g\nprint([grade(82)])\n'
        'print(grade(82))\n',
        '[',
        ['line 4: g += "-"', 'line 4 ran because `points % 10 < 3` was True'],
    ),
    "not in stock": (
        'stock = {"tea": 5}\ndef check(item, n):\n    if stock.get(item, 0) < n:\n        return "short"\n    return "fine"\n'
        'print(check("Tea", 1))\n',
        'short',
        ["there is no 'Tea' in it, but there is 'tea'", "item = 'Tea'"],
    ),
    "an item that was replaced": (
        "xs = [1, 2, 3]\nys = xs\nxs[0] = 5\nprint('sum', ys[0] + xs[1])\n",
        'sum 7',
        ['5 + 2'],
    ),
    "a name that is a builtin again": (
        "sum = 3\ndel sum\ndef f():\n    xs = [1]\n    del xs\n    xs = [4, 5]\n    return sum(xs)\nprint('sum', sum([1, 2]) + f())\n",
        "sum 12",
        ["3 + 9", "!3("],
    ),
    "nothing to add": (
        "def subsequences(a, b, k):\n    if k == 0:\n        return []\n    ret = []\n    for i in range(a, b + 1 - k):\n"
        "        ret.extend([i] + rest for rest in subsequences(i + 1, b, k - 1))\n    return ret\nprint(subsequences(1, 5, 2))\n",
        "[",
        ["line 4: ret = []", "line 6, round 3", "there was nothing to add, 3 times", "line 3: return []", "line 3 ran because `k == 0` was True"],
    ),
    "nothing passed to add": (
        "seen = {}\nseen.update({k: 1 for k in [1, 5] if k > 9})\nprint('n', len(seen))\n",
        "n 0",
        ["len({}) gave 0", "line 1: seen = {}", "line 2: seen.update", "there was nothing to add", "because `k > 9` was False, 2 times"],
    ),
    "the mean of what was put in": (
        "from statistics import mean\nxs = [0] * 3\nfor i in range(3):\n    xs[i] = i * 10 + 1\nprint('mean', mean(xs))\n",
        "mean 11",
        ["mean([1, 11, 21]) gave 11", "line 4, round 3", "xs[2] = 2 * 10 + 1"],
    ),
}  # fmt: skip


def answer(source, text):
    r, out = record(source)
    tale = Tale(r.packed)
    found = tale.find(text)
    assert found, out
    return tale.tell(found)


@pytest.mark.parametrize("name", CASES)
def test_told(name):
    source, text, want = CASES[name]
    if sys.version_info < (
        3,
        12,
    ):  # where the parts of an f-string are in the source is not known there
        want = [line for line in want if line[:2] != "f'"]
    said = answer(source, text)
    at = 0
    for line in want:
        if line[0] == "!":
            assert line[1:] not in said, said
            continue
        i = said.find(line, at)
        assert i >= 0, f"{line!r} is not in, or not in this order:\n{said}"
        at = i
