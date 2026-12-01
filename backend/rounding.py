"""The rounding of B.9: a published number is rounded half up, an exact half to the higher
neighbour, where Python's round() sends 2.5 to 2 and 1.035 to 1.03. Shared by every layer.

No number rounded here is negative, so half up and half away from zero are the same here.
"""

import math
from fractions import Fraction


def half_up(x: float) -> int:
    """`x` to the nearest whole number, an exact half going up (B.9); Python's round() sends 2.5
    to 2. Exact, so a float just under a half, such as 0.49999999999999994, goes down."""
    return math.floor(Fraction(float(x)) + Fraction(1, 2))


def fraction_half_up(value: Fraction, places: int) -> float:
    """The exact `value` to `places` decimal places, an exact half going up (B.9)."""
    unit = 10**places
    return math.floor(value * unit + Fraction(1, 2)) / unit


def as_written(x: float) -> Fraction:
    """`x` as the decimal it is written as, its repr: 1.035 is 1.035, and not the binary value
    under it, 1.03499999999999992..., which would lose the exact half."""
    return Fraction(repr(float(x)))


def half_up_places(x: float, places: int) -> float:
    """`x`, read as the decimal it is written as, to `places` decimal places, an exact half going
    up (B.9). For a number that comes as a float; what can be computed from integers goes to
    `fraction_half_up` instead, since a float of a quotient may miss its half already."""
    return fraction_half_up(as_written(x), places)
