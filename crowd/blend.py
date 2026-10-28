"""Dynamic entropy algorithm (F6): blends the machine score with reputation-weighted votes."""

import math


def entropy(p):
    """Return the binary entropy of a Real share p, from 0 (all agree) to 1 (an even split).

    p is the reputation-weighted share of Real votes, between 0 and 1.
    """
    if p == 0 or p == 1:
        return 0.0
    return -p * math.log2(p) - (1 - p) * math.log2(1 - p)


def effective_votes(votes):
    """Return n_eff, the reputation-weighted number of votes.

    votes is a list of (reputation, choice) pairs, where choice is "real" or "fake".
    """
    total = 0.0
    for reputation, _choice in votes:
        total += reputation
    return total


def real_share(votes):
    """Return the reputation-weighted share of Real votes, between 0 and 1.

    With no votes there is no evidence either way, so the share is 0.5.
    """
    n_eff = effective_votes(votes)
    if n_eff == 0:
        return 0.5
    real = 0.0
    for reputation, choice in votes:
        if choice == "real":
            real += reputation
    return real / n_eff
