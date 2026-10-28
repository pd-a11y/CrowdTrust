import pytest

from crowd.blend import blend, effective_votes, entropy, real_share, volume_factor, weight_level


# entropy:The larger the value from 0 to 1, the greater the divergence.
def test_entropy_is_zero_when_everyone_votes_real():
    assert entropy(1) == 0


def test_entropy_is_zero_when_everyone_votes_fake():
    assert entropy(0) == 0


def test_entropy_is_one_for_an_even_split():
    assert entropy(0.5) == 1


def test_entropy_for_eight_to_two():
    assert entropy(0.8) == pytest.approx(0.722, abs=0.001)


def test_entropy_ignores_which_side():
    assert entropy(0.3) == pytest.approx(entropy(0.7))


# n_eff: Effective votes
def test_no_votes_count_as_zero():
    assert effective_votes([]) == 0


def test_new_voters_count_as_half_a_vote():
    votes = [(0.5, "real")] * 10
    assert effective_votes(votes) == 5


def test_trusted_voters_count_for_more():
    votes = [(0.9, "real")] * 4 + [(0.5, "fake")] * 6
    assert effective_votes(votes) == pytest.approx(6.6)


# real_share :Weighted real ratio 加权后的 Real 比例
def test_real_share_is_even_with_no_votes():
    assert real_share([]) == 0.5


def test_real_share_is_zero_when_everyone_votes_fake():
    votes = [(0.9, "fake"), (0.5, "fake")]
    assert real_share(votes) == 0


def test_real_share_weights_by_reputation():
    votes = [(0.9, "real"), (0.5, "fake")]
    assert real_share(votes) == pytest.approx(0.643, abs=0.001)


def test_fifty_new_accounts_weigh_less_than_fifty_votes():
    votes = [(0.5, "real")] * 50 + [(0.95, "fake")] * 10
    assert real_share(votes) == pytest.approx(0.725, abs=0.001)


# volume_factor: g(n_eff) = n_eff / (n_eff + k)
def test_volume_factor_is_zero_with_no_votes():
    assert volume_factor(0) == 0


def test_volume_factor_is_half_when_n_eff_equals_k():
    assert volume_factor(20, k=20) == 0.5


def test_volume_factor_grows_with_more_votes():
    assert volume_factor(10) < volume_factor(100) < 1


# weight_level
def test_weight_level_thresholds():
    assert weight_level(0.19) == "low"
    assert weight_level(0.2) == "medium"
    assert weight_level(0.49) == "medium"
    assert weight_level(0.5) == "high"


# blend
def test_no_votes_leave_the_machine_score_alone():
    result = blend(70, [])
    assert result["trust_index"] == 70
    assert result["weight"] == 0
    assert result["weight_level"] == "low"
    assert result["low_weight_reason"] == "few_votes"


def test_many_agreeing_votes_pull_the_score():
    votes = [(0.9, "real")] * 100
    result = blend(40, votes, k=20)
    assert result["weight"] == pytest.approx(90 / 110)
    assert result["trust_index"] == pytest.approx(89.09, abs=0.01)
    assert result["weight_level"] == "high"
    assert result["low_weight_reason"] is None


def test_split_votes_are_ignored():
    votes = [(0.9, "real")] * 50 + [(0.9, "fake")] * 50
    result = blend(30, votes)
    assert result["weight"] == 0
    assert result["trust_index"] == 30
    assert result["low_weight_reason"] == "split_votes"


def test_two_new_voters_barely_count():
    votes = [(0.5, "real")] * 2
    result = blend(30, votes, k=20)
    assert result["weight"] == pytest.approx(1 / 21)
    assert result["low_weight_reason"] == "few_votes"


def test_real_share_is_reported_from_0_to_100():
    votes = [(0.9, "real"), (0.5, "fake")]
    assert blend(50, votes)["real_share"] == pytest.approx(64.29, abs=0.01)
