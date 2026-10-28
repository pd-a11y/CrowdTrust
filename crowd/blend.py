"""Dynamic entropy algorithm (F6): blends the machine score with reputation-weighted votes."""

import math


def entropy(p):
    """Return the binary entropy of a Real share p, from 0 (all agree) to 1 (an even split).

    p is the reputation-weighted share of Real votes, between 0 and 1.
    """
    if p == 0 or p == 1:
        return 0.0
    return -p * math.log2(p) - (1 - p) * math.log2(1 - p)
