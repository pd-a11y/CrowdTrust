"""How a post's claim is matched to a fact-checked claim (system design 4.2.3.6): the words that
carry the two claims, their numbers in any order, and their polarity; and the rating table
(FR-FC-3), the claim's hash and the review's day."""

import hashlib

import pytest

from factcheck.fact_check import (
    RATINGS,
    check_numbers,
    claim_hash,
    extract_numbers,
    mapped_score,
    match_claim,
    review_day,
)


def test_identical_claims_match():
    result = match_claim(
        "COVID-19 vaccines cause male infertility.", "COVID-19 vaccines cause male infertility."
    )

    assert result["Similarity"] == 1.0
    assert result["Numbers Match"] is True
    assert result["Match"] is True


def test_different_numbers_do_not_match():
    result = match_claim("Malaysia has 34 million people.", "Malaysia has 35 million people.")

    assert result["Numbers Match"] is False
    assert result["Match"] is False


def test_empty_claim_does_not_match():
    result = match_claim("", "Malaysia has 34 million people.")

    assert result["Similarity"] == 0
    assert result["Numbers Match"] is False
    assert result["Match"] is False


def test_unrelated_claims_do_not_match():
    result = match_claim("The weather is sunny today.", "Malaysia has 34 million people.")

    assert result["Match"] is False


@pytest.mark.parametrize(
    ("post", "claim"),
    [
        ("The vaccine is not safe.", "The vaccine is safe."),
        ("Vaccines don't cause autism.", "Vaccines cause autism."),
        ("The bridge never collapsed.", "The bridge collapsed."),
        ("No one was hurt in the fire.", "Someone was hurt in the fire."),
    ],
)
def test_a_claim_turned_round_by_a_negation_does_not_match(post, claim):
    result = match_claim(post, claim)
    assert result["Similarity"] >= 0.5
    assert result["Same Polarity"] is False
    assert result["Match"] is False


def test_the_same_negation_on_both_sides_still_matches():
    result = match_claim("Masks do not stop the virus.", "Masks don't stop the virus")
    assert result["Same Polarity"] is True
    assert result["Match"] is True


def test_numbers_match_in_any_order():
    post, claim = "In 2020, 5 million jobs were lost.", "5 million jobs were lost in 2020."
    assert check_numbers(post, claim) is True
    assert match_claim(post, claim)["Match"] is True


def test_numbers_match_as_many_times_as_they_appear():
    assert check_numbers("10 and 10 and 20", "20 and 10 and 10") is True
    assert check_numbers("10 and 20", "10 and 10 and 20") is False


@pytest.mark.parametrize(
    ("text", "numbers"),
    [
        ("1,000 people", ["1000"]),
        ("2.50 dollars", ["2.5"]),
        ("10.0 percent", ["10"]),
        ("COVID-19 in 2021,", ["19", "2021"]),
        ("no numbers", []),
    ],
)
def test_numbers_are_written_alike(text, numbers):
    assert extract_numbers(text) == numbers


def test_common_words_alone_do_not_make_two_claims_alike():
    """Articles and auxiliaries carry no claim: two unrelated sentences that share only "the" and
    "is" were a match at half their words."""
    result = match_claim("The vaccine is dangerous.", "The election is rigged.")
    assert result["Similarity"] == 0
    assert result["Match"] is False


def test_plurals_and_a_verb_s_do_not_change_the_words():
    result = match_claim(
        "COVID-19 vaccines cause infertility", "COVID-19 vaccine causes infertility"
    )
    assert result["Similarity"] == 1.0


def test_case_punctuation_and_curly_apostrophes_do_not_matter():
    result = match_claim("VACCINES DON\u2019T CAUSE AUTISM!!!", "vaccines don't cause autism")
    assert result == {
        "Similarity": 1.0,
        "Numbers Match": True,
        "Same Polarity": True,
        "Match": True,
    }


@pytest.mark.parametrize(
    ("rating", "score"),
    [
        ("False", 10),
        ("FALSE.", 10),
        ("Pants on Fire!", 10),
        ("Fake", 10),
        ("Four Pinocchios", 10),
        ("Mostly False", 25),
        ("Misleading", 25),
        ("Partly false", 25),
        ("Half-True", 50),
        ("Mixture", 50),
        ("Mostly true", 75),
        ("True", 90),
        ("Correct", 90),
    ],
)
def test_the_rating_table_maps_a_rating_to_its_score(rating, score):
    assert mapped_score(rating) == score


@pytest.mark.parametrize(
    "rating", ["Missing context", "Satire", "Unproven", "Altered", "Not the whole story", "", None]
)
def test_a_rating_outside_the_table_maps_to_nothing(rating):
    assert mapped_score(rating) is None


def test_the_rating_table_has_only_the_five_scores():
    assert set(RATINGS.values()) == {10, 25, 50, 75, 90}


def test_the_claim_s_hash_is_the_sha256_of_its_words_in_lower_case():
    expected = hashlib.sha256(b"covid 19 vaccines cause infertility").hexdigest()
    assert claim_hash("COVID-19 vaccines cause infertility.") == expected
    assert claim_hash("  covid 19\tVaccines, cause infertility ") == expected
    assert claim_hash("COVID-19 vaccines cause sterility") != expected


def test_the_claim_s_hash_keeps_the_words_of_any_script():
    assert claim_hash("\u75ab\u82d7\u5bfc\u81f4\u4e0d\u5b55") != claim_hash("")


@pytest.mark.parametrize(
    ("value", "day"),
    [
        ("2026-03-05T00:00:00Z", "2026-03-05"),
        ("2026-03-05T20:15:00+08:00", "2026-03-05"),
        ("2026-03-05", "2026-03-05"),
        ("2026-3-5", None),
        ("5 March 2026", None),
        ("", None),
        (None, None),
        (20260305, None),
    ],
)
def test_the_review_s_day_is_the_date_of_its_review_date(value, day):
    assert review_day(value) == day
