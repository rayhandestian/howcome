"""An interpreter for a tiny language. The letters it prints lead back to the characters of the other program."""

import sys


def pairs(code):
    """Matches every [ with its ]."""
    jump, open_ = {}, []
    for i, c in enumerate(code):
        if c == "[":
            open_.append(i)
        elif c == "]":
            j = open_.pop()
            jump[i], jump[j] = j, i
    return jump


def run(code):
    jump = pairs(code)
    tape = [0] * 30
    at = i = 0
    while i < len(code):
        c = code[i]
        if c == ">":
            at += 1
        elif c == "<":
            at -= 1
        elif c == "+":
            tape[at] = (tape[at] + 1) % 256
        elif c == "-":
            tape[at] = (tape[at] - 1) % 256
        elif c == ".":
            print(chr(tape[at]), end="")
        elif c == "[" and tape[at] == 0:
            i = jump[i]
        elif c == "]" and tape[at] != 0:
            i = jump[i]
        i += 1


with open(sys.argv[1] if len(sys.argv) > 1 else "hello.bf") as f:
    run(f.read())
print()
