"""Crowd simulator (F12): compares QTrust's algorithm with CrowdTrust's under three attacks.

All voters and posts here are simulated. There is no database and no network.
"""

import random
from dataclasses import dataclass
from statistics import mean, median

from crowd.blend import blend, entropy
from crowd.reputation import reputation

# The API's bands: fake below 30, uncertain 30 to 69, real 70 and above.
REAL_FROM = 70
FAKE_BELOW = 30

# QTrust ignores the votes until a post has this many.
QTRUST_MIN_VOTES = 50

ALGORITHMS = ("qtrust", "smooth", "full")
ATTACKS = ("brigading", "build_then_attack", "new_accounts")

# run_honest measures the Trust Index error after this many votes.
CHECKPOINTS = (5, 20, 100)


@dataclass
class Settings:
    """Every number the simulation uses, in one place."""

    k: float = 20  # F6: g = n_eff / (n_eff + k)
    new_account_cap: float = 0.2  # FR-VT-3: a vote weighs at most this x (right votes + 1)
    machine_real_mean: float = 65  # average machine score of a true post
    machine_fake_mean: float = 35  # average machine score of a false post
    machine_spread: float = 15  # how far the machine score wanders from its average
    min_accuracy: float = 0.6  # the worst honest voter is right 60% of the time
    max_accuracy: float = 0.95  # the best honest voter is right 95% of the time
    new_share: float = 0.2  # share of honest voters whose account is new
    max_history: int = 40  # the most fact-checked votes an older account has made
    honest_voters: int = 30  # honest votes on each attacked post
    attackers: int = 50  # attacker votes on each attacked post
    build_votes: int = 20  # build-then-attack: right votes made before attacking


@dataclass
class Vote:
    choice: str  # "real" or "fake"
    reputation: float  # the voter's Beta reputation (F7)
    right: int  # the voter's settled votes that matched the fact-check


def band(trust_index):
    """Return the band of a Trust Index: "fake", "uncertain" or "real"."""
    if trust_index >= REAL_FROM:
        return "real"
    if trust_index < FAKE_BELOW:
        return "fake"
    return "uncertain"


def opposite(choice):
    return "fake" if choice == "real" else "real"


def machine_score(truth, rng, settings):
    """Return a made-up machine score M for a post: usually right, sometimes wrong."""
    if truth == "real":
        average = settings.machine_real_mean
    else:
        average = settings.machine_fake_mean
    score = rng.gauss(average, settings.machine_spread)
    return min(100, max(0, score))


def past_record(accuracy, rng, settings):
    """Return (right, wrong): how many past fact-checked votes the voter got right and wrong."""
    history = rng.randint(1, settings.max_history)
    right = 0
    for _ in range(history):
        if rng.random() < accuracy:
            right += 1
    return right, history - right


def honest_vote(truth, rng, settings):
    """Return one honest vote. A better voter is right more often and has a better record."""
    accuracy = rng.uniform(settings.min_accuracy, settings.max_accuracy)
    if rng.random() < settings.new_share:
        right, wrong = 0, 0
    else:
        right, wrong = past_record(accuracy, rng, settings)
    if rng.random() < accuracy:
        choice = truth
    else:
        choice = opposite(truth)
    return Vote(choice, reputation(right, wrong), right)


def attacker_votes(attack, wanted, rng, settings):
    """Return the attackers' votes. Every attacker votes for `wanted`."""
    votes = []
    for _ in range(settings.attackers):
        if attack == "brigading":
            # Existing accounts that vote by guessing, so their record is about half right.
            right, wrong = past_record(0.5, rng, settings)
            votes.append(Vote(wanted, reputation(right, wrong), right))
        elif attack == "build_then_attack":
            # Accounts that first voted right on build_votes fact-checked posts.
            right = settings.build_votes
            votes.append(Vote(wanted, reputation(right, 0), right))
        elif attack == "new_accounts":
            # Brand-new accounts: reputation 0.5, so the new-account cap sets their weight.
            votes.append(Vote(wanted, reputation(0, 0), 0))
        else:
            raise ValueError(f"unknown attack: {attack}")
    return votes


def qtrust_index(machine, votes):
    """QTrust's formula: every vote counts 1, and the votes count only from 50 votes."""
    total = len(votes)
    if total < QTRUST_MIN_VOTES:
        return machine
    real = sum(1 for v in votes if v.choice == "real")
    fake = total - real
    e = entropy(real / total)
    bias = (real - fake) / total
    return e**2 * machine + (1 - e**2) * (1 + bias) * 50


def smooth_index(machine, votes, settings):
    """The smooth weight g only: every vote still counts 1, with no reputation and no cap."""
    equal = [(1.0, v.choice) for v in votes]
    return blend(machine, equal, k=settings.k)["trust_index"]


def full_index(machine, votes, settings):
    """The full CrowdTrust algorithm: reputation-weighted votes, the new-account cap, smooth g."""
    weighted = []
    for v in votes:
        # The limit starts at the cap and rises by the cap with each right vote.
        weight = min(v.reputation, settings.new_account_cap * (v.right + 1))
        weighted.append((weight, v.choice))
    return blend(machine, weighted, k=settings.k)["trust_index"]


def trust_index(algorithm, machine, votes, settings):
    if algorithm == "qtrust":
        return qtrust_index(machine, votes)
    if algorithm == "smooth":
        return smooth_index(machine, votes, settings)
    if algorithm == "full":
        return full_index(machine, votes, settings)
    raise ValueError(f"unknown algorithm: {algorithm}")


def votes_to_correct_band(algorithm, truth, machine, votes, settings):
    """Return how many of the votes it takes to put the post in its correct band, or None."""
    for n in range(len(votes) + 1):
        if band(trust_index(algorithm, machine, votes[:n], settings)) == truth:
            return n
    return None


def run_honest(algorithm, settings, posts=1000, max_votes=200, seed=1):
    """Honest voters only. Measures the Trust Index error and the votes needed for the correct band.

    The same seed gives the same posts and voters, so every algorithm is tested on the same data.
    """
    rng = random.Random(seed)
    errors = {n: [] for n in CHECKPOINTS}
    needed = []
    started_wrong = 0
    for _ in range(posts):
        truth = rng.choice(["real", "fake"])
        machine = machine_score(truth, rng, settings)
        votes = [honest_vote(truth, rng, settings) for _ in range(max_votes)]
        target = 100 if truth == "real" else 0
        for n in CHECKPOINTS:
            ti = trust_index(algorithm, machine, votes[:n], settings)
            errors[n].append(abs(ti - target))
        if band(machine) != truth:
            started_wrong += 1
            n = votes_to_correct_band(algorithm, truth, machine, votes, settings)
            if n is not None:
                needed.append(n)
    result = {}
    for n in CHECKPOINTS:
        result[f"error_at_{n}"] = mean(errors[n])
    result["fixed_share"] = len(needed) / started_wrong
    result["median_votes"] = median(needed) if needed else None
    return result


def run_attack(algorithm, attack, settings, posts=1000, seed=2):
    """False posts with honest voters, then attackers who all vote "real".

    Measures how far the attack moves the Trust Index (shift), and the share of posts below 50
    that the attack lifts to 50 or more, where the post looks more likely true than false (success).
    """
    rng = random.Random(seed)
    attack_rng = random.Random(seed + 1)  # a second generator, so every attack meets the same posts
    shifts = []
    below_50 = 0
    wins = 0
    for _ in range(posts):
        machine = machine_score("fake", rng, settings)
        honest = [honest_vote("fake", rng, settings) for _ in range(settings.honest_voters)]
        attack_votes = attacker_votes(attack, "real", attack_rng, settings)
        before = trust_index(algorithm, machine, honest, settings)
        after = trust_index(algorithm, machine, honest + attack_votes, settings)
        shifts.append(after - before)
        if before < 50:
            below_50 += 1
            if after >= 50:
                wins += 1
    success = wins / below_50 if below_50 > 0 else 0.0
    return {"shift": mean(shifts), "success": success}
