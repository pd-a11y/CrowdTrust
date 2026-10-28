import pytest

from crowd.reputation import reputation


def test_newcomer_starts_at_half():
    assert reputation(0, 0) == 0.5


def test_one_right_answer_raises_reputation():
    assert reputation(1, 0) == pytest.approx(2 / 3)


def test_one_wrong_answer_lowers_reputation():
    assert reputation(0, 1) == pytest.approx(1 / 3)


def test_mostly_right_record():
    assert reputation(9, 1) == pytest.approx(10 / 12)


def test_reputation_never_reaches_one():
    assert reputation(1000, 0) < 1


def test_long_record_counts_for_more_than_a_lucky_start():
    assert reputation(1, 0) < reputation(100, 0)
