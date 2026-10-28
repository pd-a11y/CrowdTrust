import pytest

from crowd.blend import effective_votes, entropy, real_share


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


# effective_votes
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
