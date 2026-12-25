"""Conway's Game of Life. Ask about a cell in a late generation to see everything that could have reached it."""

SIZE = 18
START = """
.#.
..#
###
"""


def neighbours(cells, x, y):
    return sum(
        cells[(y + dy) % SIZE][(x + dx) % SIZE]
        for dy in (-1, 0, 1)
        for dx in (-1, 0, 1)
        if dx or dy
    )


def step(cells):
    new = []
    for y in range(SIZE):
        row = []
        for x in range(SIZE):
            n = neighbours(cells, x, y)
            alive = n == 3 or (cells[y][x] and n == 2)
            row.append(1 if alive else 0)
        new.append(row)
    return new


def show(cells, title):
    print(title)
    for row in cells:
        print(" ".join("#" if c else "." for c in row))
    print()


cells = [[0] * SIZE for _ in range(SIZE)]
for y, line in enumerate(START.split()):
    for x, mark in enumerate(line):
        cells[y + 2][x + 2] = 1 if mark == "#" else 0

for generation in range(7):
    if generation % 3 == 0:
        show(cells, f"generation {generation}")
    cells = step(cells)
