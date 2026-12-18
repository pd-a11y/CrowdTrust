import random

import pytest

from crowd.blend import blend
from crowd.simulator import (
    Settings,
    Vote,
    attacker_votes,
    band,
    full_index,
    qtrust_index,
    run_attack,
    run_honest,
    smooth_index,
    votes_to_correct_band,
)


def test_band_edges():
    assert band(29.9) == "fake"
    assert band(30) == "uncertain"
    assert band(69.9) == "uncertain"
    assert band(70) == "real"


def test_qtrust_ignores_fewer_than_50_votes():
    votes = [Vote("real", 0.5, 5)] * 49
    assert qtrust_index(20, votes) == 20


def test_qtrust_with_50_votes_that_agree():
    votes = [Vote("real", 0.5, 5)] * 50
    assert qtrust_index(20, votes) == pytest.approx(100)


def test_qtrust_with_an_even_split_keeps_the_machine_score():
    votes = [Vote("real", 0.5, 5)] * 25 + [Vote("fake", 0.5, 5)] * 25
    assert qtrust_index(20, votes) == pytest.approx(20)


def test_smooth_ignores_reputation():
    low = [Vote("real", 0.1, 5), Vote("fake", 0.1, 5), Vote("real", 0.1, 5)]
    high = [Vote("real", 0.9, 5), Vote("fake", 0.9, 5), Vote("real", 0.9, 5)]
    settings = Settings()
    assert smooth_index(40, low, settings) == smooth_index(40, high, settings)


def test_full_caps_new_accounts():
    settings = Settings(new_account_cap=0.2)
    votes = [Vote("real", 0.5, 0), Vote("fake", 0.8, 3)]
    expected = blend(40, [(0.2, "real"), (0.8, "fake")], k=settings.k)["trust_index"]
    assert full_index(40, votes, settings) == pytest.approx(expected)


def test_full_raises_the_cap_with_each_right_vote():
    settings = Settings(new_account_cap=0.2)
    # One right vote: reputation 2/3, limit 0.4. One wrong vote: reputation 1/3, limit 0.2.
    votes = [Vote("real", 2 / 3, 1), Vote("fake", 1 / 3, 0)]
    expected = blend(40, [(0.4, "real"), (0.2, "fake")], k=settings.k)["trust_index"]
    assert full_index(40, votes, settings) == pytest.approx(expected)


def test_attackers():
    settings = Settings(attackers=7, build_votes=20)
    rng = random.Random(0)
    built = attacker_votes("build_then_attack", "real", rng, settings)
    assert len(built) == 7
    assert built[0].reputation == pytest.approx(21 / 22)
    assert built[0].right == 20
    new = attacker_votes("new_accounts", "real", rng, settings)
    assert all(v.right == 0 and v.reputation == 0.5 and v.choice == "real" for v in new)
    with pytest.raises(ValueError):
        attacker_votes("unknown", "real", rng, settings)


def test_no_votes_needed_when_the_machine_is_already_right():
    assert votes_to_correct_band("full", "real", 80, [], Settings()) == 0


def test_no_attackers_means_no_shift():
    result = run_attack("full", "new_accounts", Settings(attackers=0), posts=50)
    assert result["shift"] == 0
    assert result["success"] == 0


def test_same_seed_same_result():
    settings = Settings()
    first = run_honest("full", settings, posts=30, max_votes=40, seed=5)
    second = run_honest("full", settings, posts=30, max_votes=40, seed=5)
    assert first == second
