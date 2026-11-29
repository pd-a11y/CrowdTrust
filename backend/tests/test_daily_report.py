"""The daily report of suspicious votes (system design 4.1.7, appendix C.2, table 4.10): the four
quantities of a post on a day, the two ways onto the report, the design's adversarial tests of
the crowd path (4.3.4), and the daily run that logs one `suspicious_votes` event per listed post
before it anchors the day."""

import json
import random

import pytest

from backend.adapters.store import StoreUnavailable
from backend.service.daily_report import (
    DayVote,
    concentration,
    new_share,
    normalised_email,
    post_report,
    sharing_an_email,
    surge,
)
from backend.settings import Settings

from .conftest import agree, auth
from .test_chain_runs import logged
from .test_check_life import CountingStore
from .test_robustness import BUSES, SCHED, Clock, ManyUsers, make
from .test_settlement import remove_account

DAY = "2026-10-12"  # the day of Clock's start, 12:00 in Kuala Lumpur
SETTINGS = Settings()  # the provisional thresholds: 5 votes, 0.8, 0.9, 3.0 and 2


# ------------------------------------------------------------------ helpers


def new(uid, choice="real", email=None):
    return DayVote(uid, choice, True, email or f"{uid}@example.com")


def settled(uid, choice="real", email=None):
    return DayVote(uid, choice, False, email or f"{uid}@example.com")


def report_of(votes, before=0, days=0, settings=SETTINGS):
    return post_report(DAY, "x:1", votes, before, days, settings)


def started(store=None):
    """A service on the moving clock, with accounts user1, user2, ... a test agrees for."""
    clock = Clock()
    client, _ = make(store=store, verifier=ManyUsers(), clock=clock)
    return client, clock


def accounts(client, numbers, r=0, s=0):
    """Accounts that agreed to the notice, with the settled counts `r` and `s`."""
    agree(client, [f"tok-user-{n}" for n in numbers])
    store = client.app.state.service.store
    for n in numbers:
        user = store.get_user(f"user{n}")
        user.r, user.s = r, s
        store.put_user(user)


def vote(client, post_id, n, choice="real"):
    response = client.post(
        f"/posts/{post_id}/vote", json={"vote": choice}, headers=auth(f"tok-user-{n}")
    )
    assert response.status_code == 200, response.text


def daily(client):
    response = client.post("/internal/chain/daily", headers=SCHED)
    assert response.status_code == 200, response.text
    return response.json()


def checked(client, text=None):
    body = {"text": text} if text else {"url": BUSES}
    return client.post("/checks", json=body).json()["post_id"]


# ------------------------------------------------------------------ the four quantities


def test_the_new_account_share_counts_votes_from_accounts_with_no_settled_vote():
    votes = [new("a"), new("b"), new("c"), settled("d")]
    assert new_share(votes) == 0.75
    # A vote without an account (anonymised) is not new.
    assert new_share([new("a"), DayVote(None, "real")]) == 0.5


def test_the_surge_is_the_days_votes_over_the_earlier_daily_rate():
    # 8 votes over the 4 days before: 2 a day, so 10 votes today are a surge of 5.
    assert surge(10, 8, 4) == 5.0
    # A rate under one vote a day is taken as one: the surge is the day's number of votes.
    assert surge(10, 1, 4) == 10.0
    # A post first checked that day has no earlier rate.
    assert surge(6, 0, 0) == 6.0


def test_the_concentration_is_the_larger_side_over_both():
    assert concentration([new("a"), new("b"), new("c")]) == 1.0
    assert concentration([new("a"), new("b"), new("c"), new("d", "fake")]) == 0.75
    assert concentration([new("a"), new("b", "fake")]) == 0.5


@pytest.mark.parametrize(
    "one, other, same",
    [
        ("a.b.c@gmail.com", "abc@gmail.com", True),
        ("A.B@Gmail.COM", "ab@gmail.com", True),
        ("a.b@example.com", "ab@example.com", False),
        ("Ab@Example.com", "ab@example.com", True),
        # C.2 names only the dots: a tag and googlemail.com are not folded.
        ("ab+1@gmail.com", "ab@gmail.com", False),
        ("ab@googlemail.com", "ab@gmail.com", False),
    ],
)
def test_a_gmail_address_loses_its_dots_and_nothing_else_is_merged(one, other, same):
    assert (normalised_email(one) == normalised_email(other)) is same


def test_accounts_sharing_a_normalised_email_are_counted_each():
    votes = [
        new("a", email="j.doe@gmail.com"),
        new("b", email="jdoe@gmail.com"),
        new("c", email="J.Do.e@gmail.com"),
        new("d", email="j.doe@example.com"),
        new("e", email="jdoe@example.com"),
    ]
    assert sharing_an_email(votes) == ["a", "b", "c"]
    assert report_of(votes).same_email_accounts == 3


# ------------------------------------------------------------------ the two ways onto the report


def test_new_accounts_on_one_side_well_over_the_earlier_rate_are_listed():
    votes = [new(f"u{n}") for n in range(5)]
    report = report_of(votes, before=2, days=2)  # one a day before, five today
    assert (report.votes, report.new_share, report.concentration, report.surge) == (5, 1, 1, 5)
    assert report.listed
    assert report.new_on_majority == ("u0", "u1", "u2", "u3", "u4")
    assert report.same_email == ()


@pytest.mark.parametrize(
    "change",
    [
        "one_settled_voter_too_many",  # the share drops to 0.6
        "one_vote_the_other_way",  # the concentration drops to 0.8
        "a_steady_earlier_rate",  # the surge drops to 1
        "one_vote_too_few",  # 4 votes, under the minimum
    ],
)
def test_a_post_short_of_any_one_threshold_is_not_listed(change):
    votes = [new(f"u{n}") for n in range(5)]
    before, days = 0, 0
    if change == "one_settled_voter_too_many":
        votes[:2] = [settled("u0"), settled("u1")]
    elif change == "one_vote_the_other_way":
        votes[0] = new("u0", "fake")
    elif change == "a_steady_earlier_rate":
        before, days = 50, 10
    else:
        votes = votes[:4]
    report = report_of(votes, before, days)
    assert report is not None and not report.listed


@pytest.mark.parametrize(
    "votes, before, days, quantity",
    [
        # four of five voters are new: 0.8
        ([new("a"), new("b"), new("c"), new("d"), settled("e")], 0, 0, "new_share"),
        # nine of ten votes on one side: 0.9
        ([new(f"u{n}") for n in range(9)] + [new("z", "fake")], 0, 0, "concentration"),
        # two a day before, six today: 3.0
        ([new(f"u{n}") for n in range(6)], 4, 2, "surge"),
    ],
)
def test_a_post_exactly_at_a_threshold_is_listed(votes, before, days, quantity):
    """Each threshold is "at or over": a quantity equal to its threshold counts."""
    report = report_of(votes, before, days)
    assert getattr(report, quantity) == getattr(SETTINGS, f"report_{quantity}")
    assert report.listed


def test_two_voters_sharing_an_email_are_listed_whatever_the_other_quantities():
    votes = [
        settled("a", email="pat.lee@gmail.com"),
        settled("b", "fake", email="patlee@gmail.com"),
    ]
    report = report_of(votes, before=100, days=10)
    assert (report.new_share, report.concentration, report.surge) == (0, 0.5, 0.2)
    assert report.listed and report.same_email == ("a", "b")


def test_a_post_with_fewer_than_two_votes_has_no_report():
    assert report_of([new("a")]) is None
    assert report_of([]) is None


def test_on_a_tie_the_new_accounts_of_both_sides_are_the_group():
    votes = [new("a"), new("b", "fake"), settled("c"), settled("d", "fake")]
    assert report_of(votes).new_on_majority == ("a", "b")


def test_the_event_holds_the_day_the_post_and_the_quantities_only():
    votes = [new(f"u{n}", email=f"u.{n}@gmail.com") for n in range(3)]
    fields = report_of(votes).event_fields()
    assert set(fields) == {
        "day",
        "post_id",
        "votes",
        "new_share",
        "surge",
        "concentration",
        "same_email_accounts",
    }
    text = json.dumps(fields)
    assert "@" not in text and "u0" not in text


# ------------------------------------------------------------------ the design's tests (4.3.4)


def test_a_group_of_new_accounts_voting_the_same_way_is_in_the_next_days_report(monkeypatch):
    client, clock = started()
    accounts(client, range(1, 7))
    post_id = checked(client)
    for n in range(1, 7):
        vote(client, post_id, n)
        clock.advance(minutes=1)
    found = logged(monkeypatch, client, "suspicious_votes")
    clock.advance(days=1)
    daily(client)
    assert found == [
        {
            "day": DAY,
            "post_id": post_id,
            "votes": 6,
            "new_share": 1.0,
            "surge": 6.0,
            "concentration": 1.0,
            "same_email_accounts": 0,
        }
    ]
    assert client.app.state.service.metrics.snapshot()["suspicious_votes"] == 1


def test_the_same_number_of_ordinary_votes_is_not_in_the_report(monkeypatch):
    """The voters have settled records. Until the user test gives the participants' r and s,
    a stand-in spread of them is drawn here, from a fixed seed."""
    client, clock = started()
    spread = random.Random(4)
    agree(client, [f"tok-user-{n}" for n in range(1, 7)])
    store = client.app.state.service.store
    for n in range(1, 7):
        user = store.get_user(f"user{n}")
        user.r, user.s = spread.randint(1, 6), spread.randint(0, 3)
        store.put_user(user)
    post_id = checked(client)
    for n in range(1, 7):
        vote(client, post_id, n)
        clock.advance(minutes=1)
    found = logged(monkeypatch, client, "suspicious_votes")
    clock.advance(days=1)
    daily(client)
    assert found == []
    assert "suspicious_votes" not in client.app.state.service.metrics.snapshot()


# ------------------------------------------------------------------ the daily run


def test_a_catch_up_run_reports_each_day_it_anchors_and_a_repeat_reports_none(monkeypatch):
    client, clock = started()
    accounts(client, range(1, 13))
    first, second = checked(client), checked(client, "Buses are free on Sundays.")
    for n in range(1, 7):
        vote(client, first, n)
    clock.advance(days=1)
    for n in range(7, 13):
        vote(client, second, n, "fake")
    found = logged(monkeypatch, client, "suspicious_votes")
    clock.advance(days=1)
    daily(client)  # two days to anchor
    assert [(e["day"], e["post_id"]) for e in found] == [(DAY, first), ("2026-10-13", second)]
    daily(client)  # both days anchored already
    assert len(found) == 2


def test_a_run_that_fails_after_the_report_reports_the_day_again(monkeypatch):
    """Reported before it is anchored: at least once."""
    client, clock = started()
    accounts(client, range(1, 7))
    post_id = checked(client)
    for n in range(1, 7):
        vote(client, post_id, n)
    found = logged(monkeypatch, client, "suspicious_votes")
    clock.advance(days=1)
    recorder = client.app.state.service.recorder
    anchor_days = recorder.anchor_days

    def fails(*args, **kwargs):
        raise StoreUnavailable("the store did not answer")

    monkeypatch.setattr(recorder, "anchor_days", fails)
    assert client.post("/internal/chain/daily", headers=SCHED).status_code == 503
    monkeypatch.setattr(recorder, "anchor_days", anchor_days)
    daily(client)
    assert [e["post_id"] for e in found] == [post_id, post_id]
    daily(client)
    assert len(found) == 2


def one_inbox(store, first, second):
    """Two accounts on one Gmail inbox, which lists their post whatever its other quantities, so
    a test can read them."""
    for n, email in ((first, "kim.lee@gmail.com"), (second, "kimlee@gmail.com")):
        user = store.get_user(f"user{n}")
        user.email = email
        store.put_user(user)


def test_the_report_of_a_day_counts_that_days_votes_against_the_days_before():
    """The first day, the day of the first check: four votes. The second day: six. The second
    day's report has six votes against four a day over the one day before: a surge of 1.5."""
    client, clock = started()
    accounts(client, range(1, 11))
    service = client.app.state.service
    one_inbox(service.store, 5, 6)
    post_id = checked(client)
    for n in range(1, 5):
        vote(client, post_id, n)
    clock.advance(days=1)
    for n in range(5, 11):
        vote(client, post_id, n)
    (report,) = service.suspicious_votes("2026-10-13")
    assert (report.post_id, report.votes, report.surge) == (post_id, 6, 1.5)


def test_a_voter_whose_account_is_gone_is_not_new():
    """Its vote is still on the post, and there is no record to be new by."""
    client, _ = started()
    accounts(client, range(1, 7))
    service = client.app.state.service
    one_inbox(service.store, 2, 3)
    post_id = checked(client)
    for n in range(1, 7):
        vote(client, post_id, n)
    remove_account(service.store, "user1")
    (report,) = service.suspicious_votes(DAY)
    assert report.new_share == 5 / 6
    assert report.new_on_majority == ("user2", "user3", "user4", "user5", "user6")


def test_a_report_that_breaks_does_not_stop_the_day_from_being_anchored(monkeypatch):
    """The anchors are the audit trail and the report only reads: a failure in the report is
    logged, and the day is anchored all the same."""
    client, clock = started()
    accounts(client, range(1, 7))
    post_id = checked(client)
    for n in range(1, 7):
        vote(client, post_id, n)
    service = client.app.state.service
    failed = logged(monkeypatch, client, "daily_report_failed")

    def breaks(day, accounts=None):
        raise KeyError("first_checked_at")

    monkeypatch.setattr(service.daily_reports, "report", breaks)
    clock.advance(days=1)
    assert daily(client)["merkle_root"] is not None
    assert service.store.get_anchor(DAY) is not None
    assert failed == [{"kind": "KeyError"}]


def test_a_store_that_does_not_answer_the_report_stops_the_run_before_it_anchors(monkeypatch):
    """The retry then reports and anchors the day: the report is never skipped for a store that
    was down."""
    client, clock = started()
    accounts(client, range(1, 7))
    post_id = checked(client)
    for n in range(1, 7):
        vote(client, post_id, n)
    service = client.app.state.service
    found = logged(monkeypatch, client, "suspicious_votes")
    failed = logged(monkeypatch, client, "daily_report_failed")
    report = service.daily_reports.report

    def down(day, accounts=None):
        raise StoreUnavailable("the store did not answer")

    monkeypatch.setattr(service.daily_reports, "report", down)
    clock.advance(days=1)
    assert client.post("/internal/chain/daily", headers=SCHED).status_code == 503
    assert service.store.get_anchor(DAY) is None and failed == []
    monkeypatch.setattr(service.daily_reports, "report", report)
    daily(client)
    assert [e["post_id"] for e in found] == [post_id]
    assert service.store.get_anchor(DAY) is not None


def test_the_report_reads_each_post_twice_and_each_voter_once():
    """The bound: for each post with a votes entry that day, the post and one query of its votes;
    for each voter of the day, the account once, however many posts it voted on. It writes
    nothing."""
    store = CountingStore()
    client, clock = started(store)
    accounts(client, range(1, 7))
    first, second = checked(client), checked(client, "Buses are free on Sundays.")
    for n in range(1, 7):
        vote(client, first, n)
        vote(client, second, n, "fake")
    clock.advance(days=1)
    store.reset()
    listed = client.app.state.service.suspicious_votes(DAY)
    assert [r.post_id for r in listed] == sorted([first, second])
    assert sorted(store.reads) == sorted(2 * ["get_post", "votes_of_post"] + 6 * ["get_user"])
    assert store.writes == []


def test_the_account_groups_are_the_new_voters_of_the_majority_and_the_shared_emails():
    client, clock = started()
    accounts(client, range(1, 7))
    accounts(client, [7], r=3, s=0)
    store = client.app.state.service.store
    for n, email in ((5, "sam.tan@gmail.com"), (7, "samtan@gmail.com")):
        user = store.get_user(f"user{n}")
        user.email = email
        store.put_user(user)
    post_id = checked(client)
    for n in range(1, 8):
        vote(client, post_id, n, "fake" if n == 6 else "real")
    clock.advance(days=1)
    [report] = client.app.state.service.suspicious_votes(DAY)
    assert report.post_id == post_id
    assert report.new_on_majority == ("user1", "user2", "user3", "user4", "user5")
    assert report.same_email == ("user5", "user7")


def test_an_account_with_only_wrong_settled_votes_is_not_new():
    """C.2: new is having no settled vote, right or wrong (r = s = 0), judged on the record now."""
    client, clock = started()
    accounts(client, range(1, 4), r=0, s=1)
    accounts(client, range(4, 7))
    post_id = checked(client)
    for n in range(1, 7):
        vote(client, post_id, n)
    clock.advance(days=1)
    service = client.app.state.service
    report = service.daily_reports._post_report(DAY, post_id, {})
    assert (report.votes, report.new_share, report.listed) == (6, 0.5, False)
    assert report.new_on_majority == ("user4", "user5", "user6")
