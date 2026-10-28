import pytest

from crowd.blend import entropy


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
