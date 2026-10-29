from datetime import datetime

import pytest

from crowd.reputation import judge_votes, reputation, update_author, verdict_from_score


# reputation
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


VERDICT_AT = datetime(2026, 11, 1, 12, 0)
BEFORE = datetime(2026, 11, 1, 9, 0)
AFTER = datetime(2026, 11, 1, 15, 0)


# verdict_from_score
def test_high_scores_mean_real():
    assert verdict_from_score(90) == "real"
    assert verdict_from_score(75) == "real"


def test_low_scores_mean_fake():
    assert verdict_from_score(10) == "fake"
    assert verdict_from_score(25) == "fake"


def test_mixed_or_unknown_score_gives_no_verdict():
    assert verdict_from_score(50) is None
    assert verdict_from_score(None) is None


# judge_votes
def test_voters_who_matched_the_verdict_were_right():
    votes = [("amy", "fake", BEFORE), ("ben", "real", BEFORE), ("cal", "fake", BEFORE)]
    right, wrong = judge_votes(votes, "fake", VERDICT_AT)
    assert right == ["amy", "cal"]
    assert wrong == ["ben"]


def test_votes_after_the_verdict_do_not_count():
    votes = [("amy", "fake", BEFORE), ("dan", "fake", AFTER)]
    right, wrong = judge_votes(votes, "fake", VERDICT_AT)
    assert right == ["amy"]
    assert wrong == []


def test_no_verdict_judges_no_one():
    votes = [("amy", "fake", BEFORE)]
    assert judge_votes(votes, None, VERDICT_AT) == ([], [])


# update_author
def test_author_of_a_true_post_gains_a_true_count():
    assert update_author(3, 1, "real") == (4, 1)


def test_author_of_a_false_post_gains_a_false_count():
    assert update_author(3, 1, "fake") == (3, 2)


def test_mixed_verdict_leaves_the_author_alone():
    assert update_author(3, 1, None) == (3, 1)
