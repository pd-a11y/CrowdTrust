"""A voter's private record (system design 4.1.6.8): what an account reads of its own votes.
GET /me/votes says of each vote how it stands with a published fact-check, and GET /me how many of
the account's votes matched one and how many did not. Both come from what the verdict's transaction
has stored (C.6), so reading them writes nothing and adds no read.

The last test is of the post such a row opens: once its daily rechecks have ended, its fact-check
gives no next recheck (FR-FC-5)."""

from dataclasses import replace
from datetime import timedelta

import pytest

from backend.service.settlement import SETTLEMENT_OF
from backend.times import iso

from .conftest import SPEC, agree, auth, schema_errors
from .invariants import documents
from .test_check_life import CountingStore
from .test_robustness import BUSES, FOUND_FALSE, Clock, FakeFactChecks, ManyUsers, make
from .test_settlement import PUBLISHED, counts, recheck, three_votes, vote

NEW = {"new_account": True, "matched": 0, "missed": 0}
# The first checks here are on 12 October 2026, so the thirty days of rechecks end with this one.
LAST_DAY = "2026-11-11"


# ------------------------------------------------------------------ helpers


def started(lookup="error", accounts=1, store=None):
    """A post first checked on 12 October 2026, whose lookups find nothing (`ok`) or fail
    (`error`) until a test says otherwise, and the accounts user1 to user<accounts>."""
    clock, facts = Clock(), FakeFactChecks(lookup)
    client, _ = make(store=store, verifier=ManyUsers(), fact_checks=facts, clock=clock)
    agree(client, [f"tok-user-{n}" for n in range(1, accounts + 1)])
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    return client, post_id, clock, facts


def verdict(client, clock, facts, **changed):
    """Two days later the recheck finds a fact-check: FOUND_FALSE, with `changed`."""
    clock.advance(days=2)
    facts.mode, facts.found = "ok", replace(FOUND_FALSE, **changed)
    assert recheck(client)["processed"] == 1


def settlements(client, n):
    """GET /me/votes of user `n`: the settlement of each of its votes, by post."""
    answer = client.get("/me/votes", headers=auth(f"tok-user-{n}"))
    assert answer.status_code == 200 and schema_errors("VoteList", answer.json()) == []
    return {row["post_id"]: row["settlement"] for row in answer.json()["votes"]}


def record(client, n):
    """GET /me of user `n`: its record, whose `new_account` is always `is_new_account`."""
    answer = client.get("/me", headers=auth(f"tok-user-{n}"))
    assert answer.status_code == 200 and schema_errors("User", answer.json()) == []
    me = answer.json()
    assert me["record"]["new_account"] is me["is_new_account"]
    return me["record"]


# ------------------------------------------------------------------ how each vote stands


@pytest.mark.parametrize("lookup", ["ok", "error"], ids=["finds_nothing", "fails"])
def test_a_vote_waits_while_the_rechecks_run_and_then_no_fact_check_was_found(lookup):
    """FR-FC-5: the daily rechecks run to the end of the period, whether a search finds nothing or
    fails. Until then the vote waits; from then on there is no fact-check to wait for."""
    client, post_id, clock, _ = started(lookup, accounts=2)
    vote(client, post_id, "real", 1)
    assert settlements(client, 1) == {post_id: "waiting"}
    clock.advance(days=30)
    recheck(client)
    assert settlements(client, 1) == {post_id: "waiting"}, "the period's last day"
    clock.advance(days=1)
    recheck(client)
    assert settlements(client, 1) == {post_id: "no_fact_check"}
    # Voting stays open (FR-CR-3), and a vote cast now is told the same.
    vote(client, post_id, "fake", 2)
    assert settlements(client, 2) == {post_id: "no_fact_check"}
    assert record(client, 1) == record(client, 2) == NEW


@pytest.mark.parametrize("choice", ["real", "fake"])
@pytest.mark.parametrize(
    "mapped_score, side", [(10, "fake"), (25, "fake"), (75, "real"), (90, "real")]
)
def test_a_vote_cast_before_the_fact_check_matched_it_or_missed_it(mapped_score, side, choice):
    """C.6: the verdict's side is its mapped score's, and the vote is settled against it."""
    client, post_id, clock, facts = started()
    vote(client, post_id, choice, 1)
    verdict(client, clock, facts, mapped_score=mapped_score)
    matched = choice == side
    assert settlements(client, 1) == {post_id: "matched" if matched else "missed"}
    assert record(client, 1) == {
        "new_account": False,
        "matched": int(matched),
        "missed": int(not matched),
    }


@pytest.mark.parametrize(
    "cast_at, changed",
    [
        pytest.param(PUBLISHED, {}, id="cast_as_the_publication_day_begins"),
        pytest.param(PUBLISHED + timedelta(hours=12), {}, id="cast_later_on_that_day"),
        pytest.param(None, {"review_date": None}, id="a_fact_check_without_a_date"),
        pytest.param(None, {"mapped_score": 50}, id="a_rating_that_takes_neither_side"),
    ],
)
def test_a_vote_the_verdict_cannot_settle_is_not_counted(cast_at, changed):
    """C.6, FR-CR-5: the score is the fact-check's, but this vote moves no count, though it agrees
    with the rating. Cast two days before the publication, with a date and a side, the same vote
    matched (the test above)."""
    client, post_id, clock, facts = started()
    if cast_at is not None:
        clock.now = cast_at
    vote(client, post_id, "fake", 1)
    verdict(client, clock, facts, **changed)
    assert client.get(f"/posts/{post_id}").json()["score"]["basis"] == "fact_check"
    assert settlements(client, 1) == {post_id: "not_counted"}
    assert record(client, 1) == NEW


@pytest.mark.parametrize(
    "changed",
    [{"applies": False, "stance": "unclear"}, {"applies": False, "mapped_score": None}],
    ids=["only_related", "a_rating_outside_the_table"],
)
def test_a_fact_check_that_does_not_apply_is_no_verdict(changed):
    """FR-FC-2, FR-FC-3: the post keeps its own score and is searched again, so its votes wait."""
    client, post_id, clock, facts = started()
    vote(client, post_id, "fake", 1)
    verdict(client, clock, facts, **changed)
    assert client.get(f"/posts/{post_id}").json()["fact_check"]["found"] is True
    assert settlements(client, 1) == {post_id: "waiting"}
    clock.advance(days=31)
    recheck(client)
    assert settlements(client, 1) == {post_id: "no_fact_check"}
    assert record(client, 1) == NEW


@pytest.mark.parametrize(
    "days, settlement",
    [(0, "waiting"), (40, "no_fact_check")],
    ids=["during_the_recheck_period", "after_it"],
)
def test_a_correction_takes_the_settlement_and_the_counts_back(days, settlement):
    """4.2.5, C.8: the fact-check was matched to the wrong post. Each vote is again what the post
    makes it, and an account whose only settled vote it was is new again."""
    client, post_id, clock, facts = started(accounts=2)
    vote(client, post_id, "fake", 1)
    vote(client, post_id, "real", 2)
    verdict(client, clock, facts)
    assert [settlements(client, n)[post_id] for n in (1, 2)] == ["matched", "missed"]
    clock.advance(days=days)
    client.app.state.service.correct_fact_check(post_id)
    for n in (1, 2):
        assert settlements(client, n) == {post_id: settlement}
        assert record(client, n) == NEW
    planned = client.get(f"/posts/{post_id}").json()["fact_check"]["next_recheck_at"]
    assert (planned is None) == (settlement == "no_fact_check")


def test_the_contract_names_every_settlement_the_service_answers():
    named = SPEC["components"]["schemas"]["VoteRecord"]["properties"]["settlement"]["enum"]
    assert sorted(named) == sorted(["waiting", "no_fact_check", *SETTLEMENT_OF.values()])


# ------------------------------------------------------------------ the account's record


@pytest.mark.parametrize("r, s", [(0, 0), (1, 0), (0, 1), (2, 1), (0, 7)])
def test_the_record_is_the_accounts_r_and_s_and_new_only_while_both_are_0(client, r, s):
    store = client.app.state.service.store
    alice = store.get_user("alice")
    alice.r, alice.s = r, s
    store.put_user(alice)
    me = client.get("/me", headers=auth("tok-alice")).json()
    assert schema_errors("User", me) == []
    assert me["record"] == {"new_account": (r, s) == (0, 0), "matched": r, "missed": s}
    assert me["is_new_account"] is me["record"]["new_account"]
    assert client.get("/me", headers=auth("tok-bob")).json()["record"] == NEW


def test_the_counts_are_the_rows_and_stay_when_a_post_is_removed():
    """The two counts are the account's matched and missed rows. A removed post (UC-12) takes its
    row with it; the account's r and s stay, so the counts can then be the higher."""
    client, first, clock, facts = started()
    posts = [first]
    for text in ("The harbour ferry will run every 15 minutes.", "The library stays open."):
        posts.append(client.post("/checks", json={"text": text}).json()["post_id"])
    for post_id, choice in zip(posts, ("fake", "fake", "real"), strict=True):
        vote(client, post_id, choice, 1)
    clock.advance(days=2)
    facts.mode, facts.found = "ok", FOUND_FALSE
    assert recheck(client)["processed"] == 3
    expected = {"new_account": False, "matched": 2, "missed": 1}
    assert record(client, 1) == expected
    assert settlements(client, 1) == dict(zip(posts, ("matched", "matched", "missed"), strict=True))
    assert counts(client.app.state.service.store, ["user1"]) == {"user1": (2, 1)}

    client.app.state.service.erase_post(first)
    assert settlements(client, 1) == {posts[1]: "matched", posts[2]: "missed"}
    assert record(client, 1) == expected


# ------------------------------------------------------------------ its owner's alone


def test_each_account_reads_its_own_and_no_token_reads_nothing():
    """NFR-SC-1, FR-VT-5: the token alone says whose record and votes are answered, and neither
    says anything of the other voters."""
    client, post_id, _ = three_votes()
    agree(client, ["tok-user-4"])  # has not voted
    assert recheck(client)["processed"] == 1
    assert {n: (settlements(client, n), record(client, n)) for n in (1, 2, 3, 4)} == {
        1: ({post_id: "missed"}, {"new_account": False, "matched": 0, "missed": 1}),
        2: ({post_id: "not_counted"}, NEW),
        3: ({post_id: "matched"}, {"new_account": False, "matched": 1, "missed": 0}),
        4: ({}, NEW),
    }
    for path in ("/me", "/me/votes"):
        own = client.get(path, headers=auth("tok-user-4")).json()
        # Naming another account changes nothing.
        for query in ("uid=user1", "email=user1@example.com"):
            answer = client.get(f"{path}?{query}", headers=auth("tok-user-4"))
            assert answer.status_code == 200 and answer.json() == own
        for headers in ({}, auth("tok-of-nobody")):
            refused = client.get(path, headers=headers)
            assert refused.status_code == 401 and schema_errors("Error", refused.json()) == []
            assert refused.json()["code"] == "unauthorized"


def test_reading_the_record_adds_no_read_and_writes_nothing():
    """GET /me is one read of the account. GET /me/votes is the query of the account's votes and
    one read of each vote's post, as before the settlement was answered."""
    store = CountingStore()
    client, post_id, clock, facts = started(store=store)
    text = client.post("/checks", json={"text": "The library stays open."}).json()["post_id"]
    vote(client, post_id, "real", 1)
    vote(client, text, "fake", 1)
    clock.advance(days=2)
    facts.mode, facts.found = "ok", FOUND_FALSE
    recheck(client)
    store.reset()
    assert settlements(client, 1) == {post_id: "missed", text: "matched"}
    assert (store.reads, store.writes) == (["get_post", "get_post"], [])
    store.reset()
    assert record(client, 1) == {"new_account": False, "matched": 1, "missed": 1}
    assert (store.reads, store.writes) == (["get_user"], [])


# ------------------------------------------------------------------ the end of the rechecks


@pytest.mark.parametrize("lookup", ["ok", "error"], ids=["finds_nothing", "fails"])
def test_a_post_whose_rechecks_have_ended_gives_no_next_recheck(lookup):
    """FR-FC-5: the next recheck is given while one is planned, the period's last day included, and
    is null once none is; the period's last day stays, so a client can say when the rechecks
    ended. Only the answer says so: what the last search stored is left as it is."""
    client, post_id, clock, _ = started(lookup)
    store = client.app.state.service.store

    def answered():
        """The post's fact-check from each route that answers a result."""
        before = documents(store, "posts")
        results = [
            client.get(f"/posts/{post_id}").json(),
            client.get(f"/posts/{post_id}", headers=auth("tok-user-1")).json(),
            client.post("/checks", json={"url": BUSES}).json()["result"],
        ]
        assert documents(store, "posts") == before
        assert all(schema_errors("Result", result) == [] for result in results)
        found = {
            (fc["next_recheck_at"], fc["recheck_until"], fc["applies"])
            for fc in (result["fact_check"] for result in results)
        }
        assert len(found) == 1
        return found.pop()

    clock.advance(days=30)
    recheck(client)
    assert answered() == (iso(clock() + timedelta(days=1)), LAST_DAY, False)
    clock.advance(days=1)
    # The last search is still planned until it has run.
    assert answered() == (iso(clock()), LAST_DAY, False)
    recheck(client)
    assert answered() == (None, LAST_DAY, False)
    clock.advance(days=1)
    summary = recheck(client)
    assert (summary["processed"], summary["failed"]) == (0, 0), "searched no more"
    assert answered() == (None, LAST_DAY, False)
