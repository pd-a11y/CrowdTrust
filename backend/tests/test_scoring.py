"""Scoring (figure 4.4, «stateless»): the score composed from the blend and the fact-check, the
reasons, and the crowd as a viewer sees it (FR-VT-5, B.9). Plain data in and out: no store."""

import re

import pytest

from backend.adapters.store import VoteRecord
from backend.service.identity import Identity
from backend.service.scoring import Scoring

from .conftest import SPEC

VERIFIED = Identity("alice", "alice@example.com", True, True)
UNVERIFIED = Identity("carol", "carol@example.com", False, False)
OWN = VoteRecord("x:1", "alice", "real", 500, "2026-11-07T10:00:00Z")
APPLIES = {"applies": True, "mapped_score": 10}
CROWD = {
    "weight_level": "low",
    "low_weight_reason": "few_votes",
    "weight": 0.0123,
    "real_share": 100.0,
    "n_eff": 0.5,
    "real_votes": 1,
    "fake_votes": 0,
    "effect": 1,
    "label": "Most weighted votes say Real.",
}
HIDDEN = ("weight", "real_share", "n_eff", "real_votes", "fake_votes")
REOPENS = "2026-11-08"
# The contract's order of `cannot_vote_reason`, without rate_limited, which a read never gives.
ORDER = ["verdict_published", "voting_paused", "signed_out", "already_voted", "email_not_verified"]


def blend(trust_index):
    return {"trust_index": trust_index}


# ------------------------------------------------------------------ the crowd's numbers


def crowd(real_weight, fake_weight, **floats):
    """`Scoring.crowd` of a post with these totals in thousandths; `floats` are the blend's."""
    mix = {"weight": 0.0, "real_share": 50.0, "n_eff": 0.0, **floats}
    mix.update(weight_level="low", low_weight_reason="few_votes")
    n = int(real_weight > 0), int(fake_weight > 0)
    return Scoring.crowd(mix, 50, 50, *n, real_weight, fake_weight)


def test_n_eff_and_the_real_share_are_rounded_from_the_totals_not_from_the_blends_floats():
    """B.9 at exact halves: the blend's floats of 0.805, 1.035 and 43.75 lie just under them."""
    assert crowd(472, 333, n_eff=0.8049999999999999)["n_eff"] == 0.81
    assert crowd(1035, 0, n_eff=1.035)["n_eff"] == 1.04
    assert crowd(63, 81, real_share=43.74999999999999)["real_share"] == 43.8
    assert crowd(9, 135, real_share=6.249999999999998)["real_share"] == 6.3


def test_the_crowds_weight_is_rounded_half_up_in_decimal():
    """0.00015 is kept as 0.000149999...: the decimal goes up, as it is written."""
    assert crowd(500, 0, weight=0.00015)["weight"] == 0.0002
    assert crowd(500, 0, weight=0.00014999)["weight"] == 0.0001


def test_without_a_vote_the_crowd_weighs_nothing_and_its_share_is_50():
    kept = crowd(0, 0)
    assert (kept["weight"], kept["real_share"], kept["n_eff"]) == (0, 50, 0)


def test_the_label_follows_the_share_before_it_is_rounded():
    assert crowd(5996, 4004, real_share=59.96)["label"] == "Weighted votes are split."
    assert crowd(5996, 4004, real_share=59.96)["real_share"] == 60.0


# ------------------------------------------------------------------ compose


def test_a_fact_check_that_applies_sets_the_trust_index():
    score = Scoring.compose(APPLIES, blend(68.4))
    assert score == {
        "trust_index": 10,
        "band": "fake",
        "basis": "fact_check",
        "blended_index": 68,
        "blended_band": "uncertain",
    }


@pytest.mark.parametrize(
    "fact_check",
    [None, {}, {"applies": False, "mapped_score": 10}, {"applies": True, "mapped_score": None}],
    ids=["none", "empty", "does_not_apply", "no_mapped_score"],
)
def test_without_a_fact_check_that_applies_the_blended_index_counts(fact_check):
    score = Scoring.compose(fact_check, blend(51.2))
    assert score == {
        "trust_index": 51,
        "band": "uncertain",
        "basis": "blended",
        "blended_index": 51,
        "blended_band": "uncertain",
    }


@pytest.mark.parametrize(
    "trust_index, blended",
    [(48.5, 49), (69.5, 70), (29.5, 30), (-3.2, 0), (100.4, 100), (100.5, 100)],
)
def test_the_blended_index_is_rounded_half_up_and_kept_within_0_and_100(trust_index, blended):
    assert Scoring.compose(None, blend(trust_index))["blended_index"] == blended


@pytest.mark.parametrize(
    "trust_index, band",
    [(29.4, "fake"), (29.5, "uncertain"), (69.4, "uncertain"), (69.5, "real")],
)
def test_the_band_is_the_whole_numbers(trust_index, band):
    # 29.5 rounds to 30, which is uncertain; 69.5 to 70, which is real.
    assert Scoring.compose(None, blend(trust_index))["band"] == band


# ------------------------------------------------------------------ reasons


def test_the_crowds_item_is_added_only_when_shown():
    items = [{"factor": "content", "effect": 18, "label": "Reads like news."}]
    hidden = Scoring.reasons(items, CROWD, shown=False)
    shown = Scoring.reasons(items, CROWD, shown=True)
    assert hidden == {"baseline": 50, "items": items}
    assert shown == {
        "baseline": 50,
        "items": [*items, {"factor": "crowd", "effect": 1, "label": CROWD["label"]}],
    }
    assert items == [{"factor": "content", "effect": 18, "label": "Reads like news."}]


# ------------------------------------------------------------------ crowd_view


@pytest.mark.parametrize(
    "closed, reopens_on, own, viewer, reason",
    [
        # The post's state first, the same for a reader who is signed out.
        (True, None, None, None, "verdict_published"),
        (True, None, None, VERIFIED, "verdict_published"),
        (True, None, OWN, VERIFIED, "verdict_published"),
        (True, REOPENS, None, VERIFIED, "verdict_published"),
        (False, REOPENS, None, None, "voting_paused"),
        (False, REOPENS, None, UNVERIFIED, "voting_paused"),
        (False, REOPENS, OWN, VERIFIED, "voting_paused"),
        # Then the viewer's own.
        (False, None, None, None, "signed_out"),
        (False, None, OWN, VERIFIED, "already_voted"),
        (False, None, None, UNVERIFIED, "email_not_verified"),
        (False, None, None, VERIFIED, None),
    ],
)
def test_the_reason_a_viewer_cannot_vote_is_the_first_in_the_contracts_order(
    closed, reopens_on, own, viewer, reason
):
    view = Scoring.crowd_view(CROWD, closed, own, viewer, reopens_on)
    assert view["cannot_vote_reason"] == reason
    assert view["can_vote"] is (reason is None)
    assert view["user_vote"] == (own.choice if own else None)
    # The day voting reopens is given with the pause and with nothing else.
    assert view["voting_reopens_on"] == (REOPENS if reason == "voting_paused" else None)


def test_the_order_of_the_reasons_is_the_contracts():
    """`crowd_view` gives the first reason that holds, in the order the contract's description
    lists them."""
    described = SPEC["components"]["schemas"]["Crowd"]["properties"]["cannot_vote_reason"]
    reasons = [reason for reason in described["enum"] if reason is not None]
    listed = [w for w in re.findall(r"`(\w+)`", described["description"]) if w in reasons]
    assert listed == [*ORDER, "rate_limited"], "every reason once, in the order of crowd_view"
    for i, reason in enumerate(ORDER):
        # Every later reason holds as well: the earlier one is given.
        closed = i <= 0
        reopens_on = REOPENS if i <= 1 else None
        viewer = None if i <= 2 else UNVERIFIED
        own = OWN if i <= 3 else None
        view = Scoring.crowd_view(CROWD, closed, own, viewer, reopens_on)
        assert view["cannot_vote_reason"] == reason


def test_the_numbers_stay_hidden_before_a_vote_and_show_after_one_or_a_verdict():
    before = Scoring.crowd_view(CROWD, False, None, VERIFIED)
    assert all(before[key] is None for key in HIDDEN)
    paused = Scoring.crowd_view(CROWD, False, None, VERIFIED, REOPENS)
    assert all(paused[key] is None for key in HIDDEN), "a pause shows no more than an open post"
    assert (before["weight_level"], before["low_weight_reason"]) == ("low", "few_votes")
    for view in (
        Scoring.crowd_view(CROWD, False, OWN, VERIFIED),
        Scoring.crowd_view(CROWD, True, None, None),
    ):
        assert {key: view[key] for key in HIDDEN} == {key: CROWD[key] for key in HIDDEN}
