"""The seven invariants of system design 4.2.2 over a whole store (backend/tests/invariants.py):
the checker finds nothing on a store the service wrote, and reports each invariant broken by hand,
one at a time; and the closing property of 4.3.6: for any interleaving of votes and verdicts on
one post, across two or three Malaysian days, the closed entries form a prefix by seq and the
chain of hashes is whole, with every other invariant holding too."""

from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from backend.adapters.memory_store import MemoryStore
from backend.pipeline.audit import ZERO, audit_fields, entry_hash
from backend.service.errors import ServiceError

from . import test_chain, test_corrections
from .conftest import auth
from .invariants import SETTLED_BY_HAND, check_invariants
from .test_robustness import FOUND_FALSE, SCHED, STEADY, FakeFactChecks

# A verdict published after the test's days, so every vote cast in them is counted (C.6).
FALSE_LATER = replace(FOUND_FALSE, review_date="2026-11-20")
# Another fact-check, about another claim: one a correction has not excluded (4.2.5).
TRUE_LATER = replace(
    FALSE_LATER,
    claim_hash="b" * 64,
    claim_text="Buses run on Sundays",
    rating_text="True",
    mapped_score=90,
)
VOTERS = ("tok-alice", "tok-bob", "tok-participant")
AUTHOR = "sample_city_news"  # ReadingStub's author of the post read from X


def settled_post():
    """A post read from X on day 1 with two votes, then a recheck on day 2 that finds a false
    verdict and settles both voters and the author; and a pasted text checked after it, with a
    vote in its open votes entry. That vote is Bob's: he was right about the buses, so his vote
    weighs enough to move the score, and only a vote that moves it opens an entry.
    Returns the store and the two post ids."""
    facts, clock, store = FakeFactChecks("error"), test_chain.Clock(), MemoryStore()
    client = test_chain.make(clock=clock, store=store, facts=facts)
    buses = test_chain.checked(client)
    for token, choice in (("tok-alice", "real"), ("tok-bob", "fake")):
        client.post(f"/posts/{buses}/vote", json={"vote": choice}, headers=auth(token))
    facts.mode, facts.found = "ok", FALSE_LATER
    clock.advance(days=1)
    assert client.post("/internal/recheck", headers=SCHED).json()["processed"] == 1
    facts.found = None
    pasted = test_chain.checked(client, "Buses are free from Monday.")
    client.post(f"/posts/{pasted}/vote", json={"vote": "real"}, headers=auth("tok-bob"))
    return store, buses, pasted


def broken(change) -> list[str]:
    """What the checker finds once `change` has been made to a fresh settled store."""
    store, buses, pasted = settled_post()
    change(store, buses, pasted)
    return check_invariants(store, SETTLED_BY_HAND)


def names(found: list[str]) -> set[str]:
    """The invariants the findings name."""
    return {finding.rsplit("(", 1)[1].rstrip(")") for finding in found}


def test_a_store_the_service_wrote_meets_every_invariant():
    store, buses, pasted = settled_post()
    assert check_invariants(store, SETTLED_BY_HAND) == []
    assert [e.cause for e in store.entries_of(buses)] == ["first_check", "votes", "fact_check"]
    # The store holds an open entry too, which the checker counts as the post's last (I1).
    first, votes = store.entries_of(pasted)
    assert (first.cause, votes.cause, votes.entry_hash) == ("first_check", "votes", None)
    # The counts a settlement raised are what the checker counts: without the hand-given ones the
    # accounts are one count over each.
    assert names(check_invariants(store)) == {"I7"}


def test_the_checker_reports_a_score_that_is_not_the_last_entrys():
    def change(store, buses, pasted):
        store.posts[buses]["score"]["trust_index"] += 1

    assert names(broken(change)) == {"I1"}


def test_the_checker_reports_a_second_vote_of_one_account_and_totals_that_differ():
    def change(store, buses, pasted):
        store.votes[f"{buses}__again"] = dict(store.votes[f"{buses}__alice"])

    found = broken(change)
    assert "I2" in names(found) and any("alice has 2 votes" in f for f in found)

    def miscount(store, buses, pasted):
        store.posts[pasted]["real_weight"] += 1

    assert names(broken(miscount)) == {"I2"}


def test_the_checker_reports_a_check_beside_the_one_the_post_names():
    def change(store, buses, pasted):
        store.posts[pasted]["running_check_id"] = "chk_gone"

    assert names(broken(change)) == {"I3"}

    def second(store, buses, pasted):
        [check] = [c for c in store.checks.values() if c["post_id"] == pasted]
        first = {**check, "check_id": "chk_first", "status": "running"}
        # Thirty seconds after the first: within the lease of 60 s.
        later = {**first, "check_id": "chk_later", "started_at": "2026-11-08T10:00:30.000000Z"}
        store.checks.update({"chk_first": first, "chk_later": later})
        store.posts[pasted]["running_check_id"] = "chk_later"

    found = broken(second)
    assert names(found) == {"I3"} and any("within its lease" in f for f in found)


def test_without_a_lease_given_the_checker_holds_a_take_over_to_the_services_lease():
    store, _, pasted = settled_post()
    [check] = [c for c in store.checks.values() if c["post_id"] == pasted]
    first = {**check, "check_id": "chk_first", "status": "running"}
    # Five seconds after the first: within the service's default lease.
    later = {**first, "check_id": "chk_later", "started_at": "2026-11-08T10:00:05.000000Z"}
    store.checks.update({"chk_first": first, "chk_later": later})
    store.posts[pasted]["running_check_id"] = "chk_later"
    found = check_invariants(store, SETTLED_BY_HAND)
    assert found == [f"{pasted}: check chk_first was taken over within its lease (I3)"]


def test_the_checker_reports_a_closed_entry_that_changed():
    def change(store, buses, pasted):
        store.history[f"{buses}__2"]["real_votes"] += 1

    assert names(broken(change)) == {"I4"}


def test_the_checker_reports_two_votes_entries_on_one_day():
    def change(store, buses, pasted):
        entry = store.history[f"{buses}__1"]
        entry["cause"], entry["day"] = "votes", store.history[f"{buses}__2"]["day"]

    assert "I5" in names(broken(change))


def test_the_checker_reports_a_broken_chain_and_closed_entries_that_are_no_prefix():
    def change(store, buses, pasted):
        # Written with the wrong prev_hash, and hashed over it: its own hash recomputes.
        entry = store.history[f"{buses}__3"]
        entry["prev_hash"] = ZERO
        entry["entry_hash"] = entry_hash(audit_fields(entry, entry["post_key"]))

    assert names(broken(change)) == {"I6"}

    def reopened(store, buses, pasted):
        entry = store.history[f"{buses}__2"]
        entry["entry_hash"], entry["chain_status"] = None, "open"

    assert names(broken(reopened)) == {"I6"}


def test_the_checker_reports_a_vote_or_a_verdict_counted_twice():
    def account(store, buses, pasted):
        store.users["alice"]["s"] += 1

    def author(store, buses, pasted):
        store.authors[AUTHOR]["false_count"] += 1

    def unmarked(store, buses, pasted):
        store.votes[f"{buses}__bob"]["settled"] = None

    for change in (account, author, unmarked):
        assert names(broken(change)) == {"I7"}, change.__name__


def test_the_checker_reports_a_count_of_an_account_that_has_no_vote():
    def change(store, buses, pasted):
        # carol never voted: her one wrong vote given by hand is all the s she can hold.
        store.users["carol"]["s"] += 1

    found = broken(change)
    assert names(found) == {"I7"} and any("account carol" in f for f in found)


def test_the_checker_reports_a_count_a_correction_did_not_take_back():
    """A correction drops the vote a voided account left on the post, and takes back the count
    the wrong verdict gave it (4.2.5): the account has no vote left, and a count put back on it
    has no settlement behind it."""
    client, post_id, _, _, _ = test_corrections.settled_post(users=(1, 2, 3))
    service = client.app.state.service
    service.void_accounts(["user1"])
    service.correct_fact_check(post_id)
    store = service.store
    assert store.get_vote(post_id, "user1") is None
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []

    user = store.get_user("user1")
    user.s += 1
    store.put_user(user)
    found = check_invariants(store, check_lease_s=STEADY.check_lease_s)
    assert found == ["account user1: s is 1 for 0 settled (I7)"]


def test_the_checker_compares_two_times_written_in_two_forms_as_times():
    """A time with a fraction of a second and one without do not sort as text the way they do as
    times: the later registration here is the one with the fraction."""
    store, _, pasted = settled_post()
    [check] = [c for c in store.checks.values() if c["post_id"] == pasted]
    first = {**check, "check_id": "chk_first", "status": "running"}
    first["started_at"] = "2026-11-08T10:00:00Z"
    later = {**first, "check_id": "chk_later", "started_at": "2026-11-08T10:00:00.500000Z"}
    store.checks.update({"chk_first": first, "chk_later": later})
    store.posts[pasted]["running_check_id"] = "chk_later"
    found = check_invariants(store, SETTLED_BY_HAND)
    assert found == [f"{pasted}: check chk_first was taken over within its lease (I3)"]


# ------------------------------------------------------------------ each thing the checker reads


def a_sequence_number_ahead(store, buses, pasted):
    store.posts[buses]["history_seq"] += 1


def a_score_taken_away(store, buses, pasted):
    store.posts[pasted]["score"] = None


def a_history_taken_away(store, buses, pasted):
    for key in [key for key in store.history if key.startswith(f"{pasted}__")]:
        del store.history[key]


def a_vote_counted_that_was_not_cast(store, buses, pasted):
    store.posts[pasted]["real_votes"] += 1


def a_check_beside_the_one_named(store, buses, pasted):
    [check] = [c for c in store.checks.values() if c["post_id"] == pasted]
    named = {**check, "check_id": "chk_named", "status": "running"}
    # Started after the one the post names and still running: no registration took it over.
    beside = {**named, "check_id": "chk_beside", "started_at": "2026-11-08T10:00:30.000000Z"}
    store.checks.update({"chk_named": named, "chk_beside": beside})
    store.posts[pasted]["running_check_id"] = "chk_named"


def an_entry_missing(store, buses, pasted):
    del store.history[f"{buses}__2"]


def an_open_entry_before_a_closed_one(store, buses, pasted):
    entry = store.history[f"{buses}__2"]
    entry["entry_hash"], entry["chain_status"] = None, "open"


def an_open_entry_of_a_verdict(store, buses, pasted):
    # The pasted text's second entry is its open votes entry.
    store.history[f"{pasted}__2"]["cause"] = "fact_check"


def an_entry_under_another_pseudonym(store, buses, pasted):
    store.history[f"{buses}__1"]["post_key"] = "f" * 64


def a_post_given_another_pseudonym(store, buses, pasted):
    store.posts[pasted]["post_key"] = "f" * 64


@pytest.mark.parametrize(
    "change, words",
    [
        (a_sequence_number_ahead, "history_seq is 4 but the last entry is seq 3 (I1)"),
        (a_score_taken_away, "has history but no score (I1)"),
        (a_history_taken_away, "has a score but no history entry (I1)"),
        (a_vote_counted_that_was_not_cast, "real_votes is 2 for 1 votes (I2)"),
        (a_check_beside_the_one_named, "check chk_beside runs beside the one it names (I3)"),
        (an_entry_missing, "the entries are numbered [1, 3], not 1 to 2 (I6)"),
        (an_open_entry_before_a_closed_one, "an open entry is not the last one"),
        (an_open_entry_of_a_verdict, "seq 2 is open but is a fact_check entry (I6)"),
        (an_entry_under_another_pseudonym, "seq 1 carries another pseudonym than its post (I6)"),
        (a_post_given_another_pseudonym, "seq 2 carries another pseudonym than its post (I6)"),
    ],
    ids=lambda part: getattr(part, "__name__", ""),
)
def test_the_checker_reports_each_thing_it_reads(change, words):
    """One change by hand for each comparison the tests above do not single out: the finding
    says what was changed."""
    found = broken(change)
    assert any(words in finding for finding in found), found


# ------------------------------------------------------------------ the property (4.3.6)

STEP = st.one_of(
    st.tuples(st.just("vote"), st.integers(0, 2), st.sampled_from(("real", "fake"))),
    st.tuples(st.just("wait"), st.integers(2, 12), st.just(None)),
    st.tuples(st.just("verdict"), st.sampled_from(("false", "true", "none")), st.just(None)),
    st.tuples(st.just("correct"), st.just(None), st.just(None)),
    st.tuples(st.just("daily"), st.just(None), st.just(None)),
)
VERDICTS = {"false": FALSE_LATER, "true": TRUE_LATER, "none": None}


def play(client, facts, clock, post_id, step) -> None:
    """One step of an interleaving: a vote, hours passing, a recheck that finds a verdict or
    nothing, a correction, or the daily chain run. A refused vote or correction is part of it."""
    kind, value, choice = step
    service = client.app.state.service
    if kind == "vote":
        url = f"/posts/{post_id}/vote"
        response = client.post(url, json={"vote": choice}, headers=auth(VOTERS[value]))
        assert response.status_code in (200, 409), response.text
    elif kind == "wait":
        clock.advance(hours=value)
    elif kind == "verdict":
        facts.mode, facts.found = "ok", VERDICTS[value]
        assert client.post("/internal/recheck", headers=SCHED).status_code == 200
    elif kind == "correct":
        try:
            service.correct_fact_check(post_id)
        except ServiceError as error:
            assert error.code == "not_found"
    else:
        test_chain.run(client, "daily")


@given(st.lists(STEP, min_size=4, max_size=16))
@settings(max_examples=40, deadline=None, derandomize=True)
def test_any_interleaving_of_votes_and_verdicts_keeps_the_invariants(steps):
    facts, clock = FakeFactChecks("error"), test_chain.Clock()
    client = test_chain.make(clock=clock, facts=facts)
    post_id = test_chain.checked(client)
    for step in steps:
        play(client, facts, clock, post_id, step)
        store = client.app.state.service.store
        assert check_invariants(store, SETTLED_BY_HAND) == [], step
