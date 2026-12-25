"""A lit ball in characters. Ask about any of them to see how bright it is there, and why."""

from math import sqrt

SHADES = " .:-=+*#%@"
RADIUS = 11
LIGHT = (-0.5, 0.6, 0.62)


def surface(x, y):
    """The direction the ball faces at (x, y), or None beside it."""
    d = RADIUS**2 - x * x - y * y
    if d < 0:
        return None
    return x / RADIUS, y / RADIUS, sqrt(d) / RADIUS


def brightness(normal):
    facing = sum(n * l for n, l in zip(normal, LIGHT))
    return 0.12 + 0.88 * max(0.0, facing)


for row in range(RADIUS, -RADIUS - 1, -1):
    line = ""
    for col in range(-2 * RADIUS, 2 * RADIUS + 1):
        normal = surface(col / 2, row)
        if normal is None:
            line += " "
        else:
            line += SHADES[round(brightness(normal) * (len(SHADES) - 1))]
    print(line.rstrip())
