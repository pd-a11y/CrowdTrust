"""Dynamic entropy algorithm (F6): blends the machine score with reputation-weighted votes."""

import math

# Starting value for k in g(n) = n / (n + k). The crowd simulator (F12) will tune it.
K = 20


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


def volume_factor(n_eff, k=K):
    """Return g(n_eff) = n_eff / (n_eff + k), which grows from 0 towards 1 as votes come in.

    With n_eff equal to k, g is 0.5.
    """
    return n_eff / (n_eff + k)


def weight_level(w):
    """Return "low", "medium" or "high" for a crowd weight w between 0 and 1."""
    if w < 0.2:
        return "low"
    if w < 0.5:
        return "medium"
    return "high"


def blend(machine_score, votes, k=K):
    """Blend the machine score with the votes into the Trust Index (F6).

    machine_score is M, from 0 to 100. votes is a list of (reputation, choice) pairs.
    Returns a dict with the Trust Index and the fields of the API's Crowd object.
    """
    n_eff = effective_votes(votes)
    p = real_share(votes)
    g = volume_factor(
        n_eff, k
    )  # Are there enough votes to trust the crowd? g(n_eff) = n_eff / (n_eff + k)
    agreement = 1 - entropy(p) ** 2  # Calculate the ‘degree of consensus’
    w = g * agreement
    crowd = p * 100
    trust_index = (1 - w) * machine_score + w * crowd

    level = weight_level(w)
    reason = None
    if level == "low":
        if g <= agreement:
            reason = "few_votes"
        else:
            reason = "split_votes"

    return {
        "trust_index": trust_index,
        "weight": w,
        "real_share": crowd,
        "n_eff": n_eff,
        "weight_level": level,
        "low_weight_reason": reason,
    }
