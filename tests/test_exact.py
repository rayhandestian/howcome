"""Each program reads data.txt and prints something. The answer has to end at exactly the marked characters.

The mark is written into the data as «...» and taken out before the program sees it.
"""

import textwrap

import pytest

from helpers import ends, native, record

T = "t = open('data.txt').read()\n"
L = "ls = open('data.txt').read().splitlines()\n"

CASES = {
    # text
    "whole": (T + "print(t)", "«hello»", "hello"),
    "strip": (T + "print(t.strip())", "  «hi» ", "hi"),
    "lstrip": (T + "print(t.lstrip('x'))", "xx«abc»", "abc"),
    "upper": (T + "print(t.upper())", "«shout»", "SHOUT"),
    "split": (T + "print(t.split()[1])", "one  «two» three", "two"),
    "split sep": (T + "a, b, c = t.split(',')\nprint(b)", "x,«yy»,z", "yy"),
    "split most": (T + "print(t.split('-', 1)[1])", "a-«b-c»", "b-c"),
    "rsplit": (T + "print(t.rsplit('.', 1)[1])", "a.b.«txt»", "txt"),
    "splitlines": (L + "print(ls[1])", "a\n«bc»\nd", "bc"),
    "crlf": ("print(open('data.txt', newline='').read().splitlines()[1])", "a\r\n«bc»\r\nd", "bc"),
    "partition": (T + "print(t.partition('=')[2])", "k=«v»", "v"),
    "slice": (T + "print(t[2:4])", "ab«cd»ef", "cd"),
    "slice back": (T + "print(t[-2:])", "abcd«ef»", "ef"),
    "slice step": (T + "print(t[::-1][0])", "abc«d»", "d"),
    "index": (T + "print(t[-1])", "abc«d»", "d"),
    "concat": (T + "a = t[:2]\nprint('<' + a + '>')", "«ab»cd", "ab"),
    "join": (T + "print('-'.join(t.split()))", "a «bb» c", "bb"),
    "join gen": (T + "print('-'.join(w.title() for w in t.split()))", "a «bb» c", "Bb"),
    "replace": (T + "print(t.replace('x', '--'))", "axx«bc»", "bc"),
    "replace new": (T + "a, b = t.split()\nprint('say NAME'.replace('NAME', b))", "a «Bo»", "Bo"),
    "center": (T + "print(t.center(9, '*'))", "«mid»", "mid"),
    "zfill": (T + "print(t.zfill(5))", "«42»", "42"),
    "repeat": (T + "print(t * 3)", "«ab»", "ababab"[:2]),
    "char loop": (T + "for c in t:\n    if c == 'z':\n        print(c)", "ab«z»d", "z"),
    "repr": (T + "print(repr(t.split()[1]))", "a «b»", "b"),
    "removeprefix": (T + "print(t.removeprefix('v'))", "v«1.2»", "1.2"),
    "partition fail": (T + "print(t.partition('?')[0])", "«abc»", "abc"),
    # formatting
    "fstring": (T + "print(f'<{t}>')", "«abc»", "abc"),
    "fstring pad": (T + "print(f'<{t:>8}>')", "«abc»", "abc"),
    "fstring cut": (T + "print(f'<{t:.2}>')", "«ab»c", "ab"),
    "fstring number": (T + "print(f'<{int(t):05d}>')", "«42»", "00042"),
    "fstring nested": (T + "a, b = t.split()\nprint(f'<{a:>{int(b)}}>')", "«ab» 6", "ab"),
    "fstring repr": (T + "print(f'{t!r}')", "«ab»", "ab"),
    "fstring =": (T + "x = int(t)\nprint(f'{x=}')", "«7»", "7"),
    "percent": (T + "a, b = t.split()\nprint('%s and %5.1f' % (a, float(b)))", "x «2.5»", "2.5"),
    "percent dict": (T + "print('%(k)s' % {'k': t})", "«abc»", "abc"),
    "format": (T + "print('{} {x}'.format(1, x=t))", "«abc»", "abc"),
    "format item": (T + "print('{0[1]}'.format(t.split()))", "a «b»", "b"),
    "format()": (T + "print(format(int(t), ','))", "«12345»", "12,345"),
    "str()": (T + "print(str(int(t)) + '!')", "«12»", "12"),
    "print sep": (T + "print(*t.split(), sep=', ')", "a «b» c", "b"),
    "print list": (T + "print([int(x) for x in t.split()])", "1 «22» 3", "22"),
    "print dict": (T + "print({'a': 1, 'b': t})", "«xyz»", "xyz"),
    "print nested": (T + "print([(1, t), 2])", "«xyz»", "xyz"),
    # numbers
    "int": (T + "print(int(t) + 1)", "«41»", "42"),
    "float": (T + "a, b = t.split()\nx = float(b)\nprint(x)", "1 «2.5»", "2.5"),
    "abs": (T + "print(abs(int(t)))", "«-5»", "5"),
    "round": (T + "print(round(float(t), 1))", "«2.345»", "2.3"),
    "max": (T + "print(max(int(x) for x in t.split()))", "3 «9» 4", "9"),
    "max key": (T + "print(max(t.split(), key=len))", "a «ccc» bb", "ccc"),
    "min args": (T + "a, b = t.split()\nprint(min(int(a), int(b)))", "7 «3»", "3"),
    "max default": (T + "print(max([], default=t))", "«none»", "none"),
    # reading
    "readline": ("f = open('data.txt')\nf.readline()\nprint(f.readline().strip())", "a\n«bb»\n", "bb"),
    "for line": ("for line in open('data.txt'):\n    if 'b' in line:\n        print(line.rstrip())", "a\n«bb»\n", "bb"),
    "readlines": ("print(open('data.txt').readlines()[1])", "a\n«bb»\n", "bb"),
    "next": ("f = open('data.txt')\nnext(f)\nprint(next(f).strip())", "a\n«bb»\n", "bb"),
    "with": ("with open('data.txt') as f:\n    x = f.read()\nprint(x)", "«abc»", "abc"),
    "Path": ("from pathlib import Path\nprint(Path('data.txt').read_text().split()[1])", "a «b»", "b"),
    "Path open": ("from pathlib import Path\nwith Path('data.txt').open() as f:\n    print(f.read())", "«ab»", "ab"),
    "unicode": (T + "print(t.split()[1])", "żółć «ñandú» x", "ñandú"),
    "seek": ("f = open('data.txt')\nf.read()\nf.seek(0)\nprint(f.read(2))", "«ab»cd", "ab"),
    "StringIO": (T + "import io\nfor l in io.StringIO(t):\n    print(l.strip())", "a\n«b»", "b"),
    "StringIO write": (T + "import io\nb = io.StringIO()\nb.write('x ')\nb.write(t)\nprint(b.getvalue())", "«abc»", "abc"),
    "print to buffer": (T + "import io\nb = io.StringIO()\nprint('x', t, file=b)\nprint(b.getvalue())", "«abc»", "abc"),
    "csv": ("import csv\nfor r in csv.reader(open('data.txt')):\n    print(r[1])", "a,b\nc,«d»", "d"),
    "csv quoted": ("import csv\nfor r in csv.reader(open('data.txt')):\n    print(r[1])", 'a,"«x», y",b', "x"),
    "csv dict": ("import csv\nfor r in csv.DictReader(open('data.txt')):\n    print(r['n'])", "k,n\nc,«17»", "17"),
    "csv lines": ("import csv\nfor r in csv.reader(open('data.txt').read().splitlines()):\n    print(r[1])", "a,b\nc,«d»", "d"),
    "csv write": ("import csv, sys\nt = open('data.txt').read()\ncsv.writer(sys.stdout).writerow([1, t])", "«abc»", "abc"),
    "json": ("import json\nprint(json.load(open('data.txt'))['b'][1])", '{"a": 1, "b": [2, «33»]}', "33"),
    "json str": ("import json\nprint(json.loads(open('data.txt').read())['b'])", '{"a": 1, "b": "«xyz»"}', "xyz"),
    "json key": ("import json\nfor k in json.load(open('data.txt')):\n    print(k)", '{"a": 1, "«bee»": 2}', "bee"),
    "json out": (T + "import json\nprint(json.dumps({'a': [1, t]}))", "«xyz»", "xyz"),
    "json out indent": (T + "import json\nprint(json.dumps({'a': [1, int(t)]}, indent=2))", "«345»", "345"),
    "input": ("a = input()\nb = input()\nprint(b)", None, None),
    # regular expressions
    "re group": (T + "import re\nm = re.search(r'(\\d+)-(\\d+)', t)\nprint(m.group(2))", "x 12-«34»", "34"),
    "re item": (T + "import re\nprint(re.match(r'(\\w)(\\w)', t)[2])", "a«b»", "b"),
    "re groups": (T + "import re\na, b = re.match(r'(\\w+) (\\w+)', t).groups()\nprint(b)", "aa «bb»", "bb"),
    "re named": (T + "import re\nprint(re.match(r'(?P<k>\\w+)=(?P<v>\\w+)', t).groupdict()['v'])", "k=«vv»", "vv"),
    "re findall": (T + "import re\nprint(re.findall(r'\\d+', t)[1])", "a1b«22»", "22"),
    "re finditer": (T + "import re\nfor m in re.compile(r'\\d+').finditer(t):\n    print(m.group())", "a1b«22»", "22"),
    "re split": (T + "import re\nprint(re.split(r'\\s*;\\s*', t)[1])", "a ; «b» ;c", "b"),
    "re sub": (T + "import re\nprint(re.sub(r'\\d', '#', t))", "a1«bcd»2", "bcd"),
    "re sub fn": (T + "import re\nprint(re.sub(r'\\d+', lambda m: str(int(m.group()) * 2), t))", "a«21»b", "42"),
    "re sub ref": (T + "import re\nprint(re.sub(r'(\\w+) (\\w+)', r'\\2 \\1', t))", "aa «bb»", "bb"),
    # containers
    "append": (L + "o = []\nfor l in ls:\n    o.append(l)\nprint(o[1])", "a\n«b»", "b"),
    "extend": (L + "o = [0]\no.extend(ls)\nprint(o[2])", "a\n«b»", "b"),
    "insert": (L + "o = [1, 2]\no.insert(1, ls[1])\nprint(o[1])", "a\n«b»", "b"),
    "pop": (L + "print(ls.pop())", "a\n«b»", "b"),
    "pop 0": (L + "ls.pop(0)\nprint(ls[0])", "a\n«b»\nc", "b"),
    "reverse": (L + "ls.reverse()\nprint(ls[0])", "a\n«b»", "b"),
    "sort": (L + "ls.sort()\nprint(ls[0])", "b\n«a»\nc", "a"),
    "sorted key": (L + "print(sorted(ls, key=lambda s: -int(s))[0])", "3\n«9»\n5", "9"),
    "sorted equal": (L + "xs = sorted(int(x) for x in ls)\nprint(xs[2])", "5\n3\n«9»", "9"),
    "swap": (L + "ls[0], ls[1] = ls[1], ls[0]\nprint(ls[0])", "a\n«b»", "b"),
    "set item": (L + "o = [0] * 3\no[1] = ls[1]\nprint(o[1])", "a\n«b»", "b"),
    "slice list": (L + "print(ls[1:][0])", "a\n«b»\nc", "b"),
    "slice assign": (L + "o = [1, 2, 3]\no[1:2] = ls\nprint(o[2])", "a\n«b»", "b"),
    "list +": (L + "o = [1] + ls\nprint(o[2])", "a\n«b»", "b"),
    "list +=": (L + "o = [1]\no += ls\nprint(o[2])", "a\n«b»", "b"),
    "del": (L + "del ls[0]\nprint(ls[0])", "a\n«b»", "b"),
    "remove": (L + "ls.remove('a')\nprint(ls[0])", "a\n«b»", "b"),
    "list()": (L + "print(list(ls)[1])", "a\n«b»", "b"),
    "tuple": (L + "t = tuple(ls)\nprint(t[1])", "a\n«b»", "b"),
    "star unpack": (L + "a, *b = ls\nprint(b[1])", "a\nb\n«c»", "c"),
    "nested unpack": (L + "(a, b), c = ls, 1\nprint(b)", "a\n«b»", "b"),
    "dict get": (L + "d = {'x': ls[1]}\nprint(d.get('x'))", "a\n«b»", "b"),
    "dict default": (L + "d = {}\nprint(d.get('x', ls[1]))", "a\n«b»", "b"),
    "dict set": (L + "d = {}\nfor i, l in enumerate(ls):\n    d[i] = l\nprint(d[1])", "a\n«b»", "b"),
    "dict items": (L + "d = {l: l * 2 for l in ls}\nfor k, v in d.items():\n    if k == 'b':\n        print(k)", "a\n«b»", "b"),
    "dict values": (L + "d = dict(zip(ls, ls))\nprint(list(d.values())[1])", "a\n«b»", "b"),
    "dict update": (L + "d = {}\nd.update(k=ls[1])\nprint(d['k'])", "a\n«b»", "b"),
    "dict |": (L + "d = {'a': 1} | {'k': ls[1]}\nprint(d['k'])", "a\n«b»", "b"),
    "setdefault": (L + "d = {}\nd.setdefault('k', []).append(ls[1])\nprint(d['k'][0])", "a\n«b»", "b"),
    "defaultdict": (L + "from collections import defaultdict\nd = defaultdict(list)\nd[1].append(ls[1])\nprint(d[1][0])", "a\n«b»", "b"),
    "Counter key": (L + "from collections import Counter\nprint(Counter(ls).most_common(1)[0][0])", "«b»\na\nb", "b"),
    "deque": (L + "from collections import deque\nq = deque(ls)\nq.popleft()\nprint(q.popleft())", "a\n«b»\nc", "b"),
    "heapq": (L + "import heapq\nh = []\nfor l in ls:\n    heapq.heappush(h, (int(l), l))\nheapq.heappop(h)\nprint(heapq.heappop(h)[1])", "5\n1\n«3»\n9", "3"),
    "set": (L + "s = set(ls)\ns.discard('a')\nprint(s.pop())", "a\n«b»", "b"),
    "set order": (L + "print(sorted(set(ls) - {'a'})[0])", "a\n«b»", "b"),
    "enumerate": (L + "for i, l in enumerate(ls, 1):\n    if i == 2:\n        print(l)", "a\n«b»", "b"),
    "zip": (L + "for a, b in zip([1, 2], ls):\n    print(b)", "a\n«b»", "b"),
    "map": (T + "a, b = map(int, t.split())\nprint(b)", "1 «22»", "22"),
    "filter": (L + "print(list(filter(lambda s: s > 'a', ls))[0])", "a\n«b»", "b"),
    "reversed": (L + "for l in reversed(ls):\n    print(l)\n    break", "a\n«b»", "b"),
    "any order": (L + "print([l for l in ls if l != 'a'][0])", "a\n«b»", "b"),
    "nested comp": (L + "print([w for l in ls for w in l.split()][2])", "a b\n«c» d", "c"),
    "dict comp": (L + "print({l.split()[0]: l.split()[1] for l in ls}['b'])", "a 1\nb «2»", "2"),
    "chain": (L + "from itertools import chain\nprint(list(chain([1], ls))[2])", "a\n«b»", "b"),
    "deepcopy": (L + "import copy\no = copy.deepcopy([[1], ls])\nprint(o[1][1])", "a\n«b»", "b"),
    "grid": (L + "g = [list(l) for l in ls]\nprint(g[1][0])", "ab\n«c»d", "c"),
    "choice": (L + "import random\nrandom.seed(1)\nx = random.choice([ls[1]])\nprint(x)", "a\n«b»", "b"),
    "random shuffle": (L + "import random\nrandom.shuffle(ls)\nprint(ls[ls.index('bb')])", "aa\n«bb»\ncc", "bb"),
    # functions and objects
    "argument": (L + "def f(x):\n    return x\nprint(f(ls[1]))", "a\n«b»", "b"),
    "keyword": (L + "def f(*, x):\n    return x\nprint(f(x=ls[1]))", "a\n«b»", "b"),
    "star args": (L + "def f(*xs):\n    return xs[1]\nprint(f(*ls))", "a\n«b»", "b"),
    "star kwargs": (L + "def f(**k):\n    return k['z']\nprint(f(**{'z': ls[1]}))", "a\n«b»", "b"),
    "default arg": (L + "def f(x=ls[1]):\n    return x\nprint(f())", "a\n«b»", "b"),
    "closure": (L + "def f(x):\n    def g():\n        return x\n    return g\nprint(f(ls[1])())", "a\n«b»", "b"),
    "nonlocal": (L + "def f():\n    x = 0\n    def g():\n        nonlocal x\n        x = ls[1]\n    g()\n    return x\nprint(f())", "a\n«b»", "b"),
    "global": (L + "x = 0\ndef g():\n    global x\n    x = ls[1]\ng()\nprint(x)", "a\n«b»", "b"),
    "recursion": (L + "def f(xs):\n    return xs[0] if len(xs) == 1 else f(xs[1:])\nprint(f(ls))", "a\nb\n«c»", "c"),
    "lambda": (L + "f = lambda s: s + '!'\nprint(f(ls[1]))", "a\n«b»", "b"),
    "generator": (L + "def g():\n    for l in ls:\n        yield l\nfor x in g():\n    pass\nprint(x)", "a\n«b»", "b"),
    "generator param": (L + "def g(xs):\n    yield from xs\nprint(list(g(ls))[1])", "a\n«b»", "b"),
    "attribute": (L + "class A:\n    def __init__(self, x):\n        self.x = x\nprint(A(ls[1]).x)", "a\n«b»", "b"),
    "attribute +=": (T + "class A:\n    n = 0\na = A()\na.n += int(t)\nprint(a.n)", "«5»", "5"),
    "method": (L + "class A:\n    def f(self, x):\n        return x\nprint(A().f(ls[1]))", "a\n«b»", "b"),
    "property": (L + "class A:\n    @property\n    def p(self):\n        return self.x\na = A()\na.x = ls[1]\nprint(a.p)", "a\n«b»", "b"),
    "__str__": (L + "class A:\n    def __init__(self, x):\n        self.x = x\n    def __str__(self):\n        return f'<{self.x}>'\nprint(A(ls[1]))", "a\n«b»", "b"),
    "__repr__ in list": (L + "class A:\n    def __init__(self, x):\n        self.x = x\n    def __repr__(self):\n        return f'<{self.x}>'\nprint([A(l) for l in ls])", "a\n«b»", "b"),
    "__add__": (T + "class V:\n    def __init__(self, x):\n        self.x = x\n    def __add__(self, o):\n        return V(o.x)\nprint((V(1) + V(int(t))).x)", "«7»", "7"),
    "__getitem__": (L + "class A:\n    def __getitem__(self, i):\n        return ls[i]\nprint(A()[1])", "a\n«b»", "b"),
    "__iter__": (L + "class A:\n    def __iter__(self):\n        return iter(ls)\nfor x in A():\n    pass\nprint(x)", "a\n«b»", "b"),
    "dataclass": (L + "from dataclasses import dataclass\n@dataclass\nclass P:\n    n: int\n    s: str\nprint(P(1, ls[1]).s)", "a\n«b»", "b"),
    "namedtuple": (L + "from collections import namedtuple\nP = namedtuple('P', 'n s')\nprint(P(1, s=ls[1]).s)", "a\n«b»", "b"),
    "NamedTuple unpack": (L + "from typing import NamedTuple\nclass P(NamedTuple):\n    n: int\n    s: str\na, b = P(1, ls[1])\nprint(b)", "a\n«b»", "b"),
    "enum": (L + "from enum import Enum\nclass E(Enum):\n    A = 1\nd = {E.A: ls[1]}\nprint(d[E.A])", "a\n«b»", "b"),
    "enum value": ("from enum import Enum\nt = open('data.txt').read()\nclass E(Enum):\n    A = t\nprint(E.A.value)", "«abc»", "abc"),
    "decorator": (L + "import functools\ndef d(f):\n    @functools.wraps(f)\n    def g(*a, **k):\n        return f(*a, **k)\n    return g\n@d\ndef f(x):\n    return x\nprint(f(ls[1]))", "a\n«b»", "b"),
    "lru_cache": (L + "import functools\n@functools.lru_cache\ndef f(x):\n    return int(x) + 0\nf(ls[1])\nprint(f(ls[1]))", "1\n«2»", "2"),
    "reduce": (L + "from functools import reduce\nprint(reduce(lambda a, b: b, ls))", "a\n«b»", "b"),
    "partial": (L + "from functools import partial\nf = partial(lambda a, b: b, 1)\nprint(f(ls[1]))", "a\n«b»", "b"),
    "async": (L + "import asyncio\nasync def f(x):\n    await asyncio.sleep(0)\n    return x\nprint(asyncio.run(f(ls[1])))", "a\n«b»", "b"),
    "async gather": (L + "import asyncio\nasync def f(x):\n    await asyncio.sleep(0)\n    return x\nasync def m():\n    r = await asyncio.gather(*[f(l) for l in ls])\n    return r[1]\nprint(asyncio.run(m()))", "a\n«b»", "b"),
    # control
    "walrus": (L + "if (x := ls[1]):\n    print(x)", "a\n«b»", "b"),
    "ternary": (L + "print(ls[1] if ls else 0)", "a\n«b»", "b"),
    "or": (L + "print('' or ls[1])", "a\n«b»", "b"),
    "match": (L + "match ls:\n    case [a, b]:\n        print(b)", "a\n«b»", "b"),
    "match dict": (L + "match {'k': ls[1]}:\n    case {'k': v}:\n        print(v)", "a\n«b»", "b"),
    "while": (L + "i = 0\nwhile i < 1:\n    i += 1\nprint(ls[i])", "a\n«b»", "b"),
    "try": (L + "try:\n    x = int(ls[0])\nexcept ValueError:\n    x = ls[1]\nprint(x)", "a\n«b»", "b"),
    "exception text": (L + "try:\n    raise KeyError(ls[1])\nexcept KeyError as e:\n    print(e.args[0])", "a\n«b»", "b"),
    "exec": (L + "x = ls[1]\nexec('y = 1')\nprint(x)", "a\n«b»", "b"),
    # a trail that comes to a literal goes on to what chose it
    "chosen by if": (T + "if int(t) > 3:\n    s = 'big'\nelse:\n    s = 'small'\nprint(s)", "«7»", "big"),
    "chosen by ternary": (T + "print('big' if int(t) > 3 else 'small')", "«7»", "big"),
    "never set": (T + "found = False\nfor w in t.split():\n    if w == 'x':\n        found = True\nprint(found)", "a b «c»", "False"),
    "caught": (T + "def f(s):\n    try:\n        return int(s)\n    except ValueError:\n        return -1\nprint(f(t))", "«l2»", "-1"),
    "picked by index": (T + "print('abcdef'[int(t)])", "«3»", "d"),
    "counted": (L + "n = 0\nfor l in ls:\n    if l == 'x':\n        n += 1\nprint(n)", "x\ny\n«x»", "2"),
}  # fmt: skip


@pytest.mark.parametrize("name", CASES)
def test_ends_at(name):
    source, data, word = CASES[name]
    if data is None:
        assert ends(source, {}, "two", typed="one\ntwo\n") == ("standard input", 4, "two")
        return
    a = data.index("«")
    b = data.index("»") - 1
    text = data.replace("«", "").replace("»", "")
    assert native(source, {"data.txt": text}) == record(source, {"data.txt": text})[1]
    where, at, said = ends(source, {"data.txt": text}, word)
    assert (where, at, said) == ("data.txt", a, text[a:b])


def crash(source, data=""):
    from helpers import end_of
    from howcome.tell import Tale

    r, _ = record(textwrap.dedent(source), {"data.txt": data})
    assert r.error
    tale = Tale(r.packed)
    return end_of(tale, tale.find(type(r.error[0]).__name__))


def test_crash_division():
    s = "a, b = open('data.txt').read().split()\nprint(int(a) / int(b))"
    assert crash(s, "7 0") == ("data.txt", 2, "0")


def test_crash_key():
    s = "k = open('data.txt').read()\nd = {'bob': 1}\nprint(d[k])"
    assert crash(s, "bob ") == ("data.txt", 0, "bob ")


def test_crash_value():
    s = "for l in open('data.txt'):\n    x = float(l)"
    assert crash(s, "1\n2\nx3\n") == ("data.txt", 4, "x3\n")


def test_crash_none():
    s = """
    def find(name):
        for n in ["a", "b"]:
            if n == name:
                return n
    x = find(open("data.txt").read())
    x.upper()
    """
    r, _ = record(textwrap.dedent(s), {"data.txt": "c"})
    assert isinstance(r.error[0], AttributeError)


def test_argument():
    from helpers import end_of
    from howcome.tell import Tale

    r, _ = record("import sys\nprint(int(sys.argv[1]) * 2)", argv=["21"])
    tale = Tale(r.packed)
    assert end_of(tale, tale.find("42")) == ("argument 1", 0, "21")


def test_other_modules_are_recorded():
    files = {"helper.py": "RATE = 3\ndef twice(x):\n    return x * 2\n", "data.txt": "21"}
    s = "import helper\nfrom helper import twice\nprint(twice(int(open('data.txt').read())))\nprint(helper.RATE + 4)"
    assert ends(s, files, "42") == ("data.txt", 0, "21")
    r, _ = record(s, files)
    assert len(r.packed["files"]) == 2
