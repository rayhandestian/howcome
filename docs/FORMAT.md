# The trace format

`howcome --json trace.json shop.py` writes what was recorded as one JSON object. The report page holds the same object, compressed.

| key | |
|---|---|
| `howcome` | version of this format, 1 |
| `title`, `code` | name of the program, its exit code |
| `count` | how many events were made; only those that some output can be traced back to are in the file |
| `lost`, `thin` | whether recording stopped for lack of memory; whether weaker causes were left out |
| `files` | the recorded source files: `name`, `text`, and where Python can tell (3.12 and later) `cold`, the lines that never ran, and `guards`, what decides whether a range of lines runs |
| `sources` | the texts that were read: files, standard input, command line arguments |
| `outs` | what was written: `stdout`, `stderr`, `error` for a traceback, and files by name. `chunks` is a list of `[text, event]`, event being -1 where the origin is not known |
| `nodes` | places in the source: `[file, kind, line, column, end line, end column, label, operands, statement, operator]`; operands and statement are indexes of other nodes. The operator is there for `x += y`; if `d["a"]` could have been set and was not, the key is there as `s:a`, or `i:0` for `d[0]` |
| `texts` | a pool of strings that the values refer to |
| `kinds` | names of the kinds of events |
| `events` | the events, as columns of equal length |

The columns of `events`, by letter. An event is referred to by its index, -1 meaning none, and is always listed after its causes.

| column | |
|---|---|
| `n` | node: where in the source it happened |
| `k` | kind, an index into `kinds` |
| `p` | the events of the operands, in the order of the node's operands |
| `s` | the event that this value was copied from unchanged, or -1 |
| `v`, `t` | the value, an index into `texts`; `t` is 1 if it is a string, and 0 if the text is the value written out |
| `c` | the event it happened under: a test, a loop round, a call |
| `x` | for text, its parts `[start, end, event, offset]`, with offset -1 where a value was written out as a whole. For something read, `{"in": [source, start, end]}`. For a loop round, `{"i": number}`. For `sum` and the like, `{"el": events}`. For a parameter that the call did not give, `{"default": 1}`, and for an empty `*args` or `**kw`, `{"rest": 1}`. For something read from a list or a dict that had changed since the event of its name, `{"stale": 1}`; from a list where sorting had put it in another place, `{"elsewhere": 1}`. For a change to a `bytearray`, `{"bytes": 1}`. For a `twin` in the container that was copied, `{"lent": 1}`. For a test in `c` of what comes after a branch or a loop, `{"past": 1}` if that could have been left early, but not for certain, and `{"inner": 1}` if only another test inside of it decided. For an attribute that belongs to the class, `{"class": 1}`. For a key that was not found, `{"absent": a similar key or 1}`, with `"gone": 1` if the first event of `w` took it out |
| `e` | for tuples, the events of the elements |
| `w` | events that mattered in a weaker sense: what is in a container that was looked at, values that `max` passed over, earlier rounds of a loop that could have ended it |

Most kinds are named after the piece of source they come from (`op`, `call`, `sub`, `attr`, `set`, `aug`, `ret`, `iter`, `test`, `fstring`, `print`). The others:

| kind | |
|---|---|
| `const`, `input`, `argv`, `import`, `def` | where a trail can begin: a literal, something read, a command line argument, a name from another module |
| `param`, `called` | a value arriving in a function; the call that it came with |
| `kept` | a variable that could have been set here and was not, because of the test in `c` |
| `mut`, `put`, `now`, `whole` | a change to a container; the element that was put in; the container as it was by then; the container with all that is in it |
| `idle` | something was to be added to an empty container, and there was nothing to add |
| `sorted`, `inside` | an element where sorting, reversing or shuffling put it; a value in a tuple or list, by way of the line that put the whole of it into another one |
| `alias`, `twin` | an object that one line put in several places; a list, dict and so on that is in a container and in a shallow copy of it |
| `used` | the end of the loop that had gone through an iterator before |
| `callback` | a call of a function that was given to another one, such as the `key` of `sorted` |
| `yield`, `fed` | a value that a generator gave; the same when it went to a function that is not recorded, with the one before it as second operand |
| `drop` | the tests in a generator that kept something back, with -1 after those that came before something it gave |
| `fell` | the `None` of a function that came to its end without a `return` |
| `end`, `caught`, `exc` | a loop that ran out; an exception that was caught; an exception where it was raised |
