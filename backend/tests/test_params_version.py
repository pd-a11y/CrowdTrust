"""4.1.4.7: params_version is updated at every re-blend to the version then in force and saved
with the history entry, so the history still matches the blend made at the time. Each path that
blends a post's score again writes the version on the entry it adds; the day's open votes entry
takes the version of each vote merged into it, and keeps the last one when it closes; a blend that
leaves the rounded index where it was adds no entry, while the post's score takes the version.
The version is no part of an entry's canonical form, so the hash ignores it. The history route
gives each entry the version it was stored with."""

from dataclasses import asdict, replace

from backend.adapters.chain import FakeChain
from backend.pipeline.audit import audit_fields, entry_hash

from .conftest import auth, make_store, schema_errors
from .invariants import SETTLED_BY_HAND, check_invariants
from .test_chain import DAY_1, Clock, checked, make, run
from .test_robustness import FOUND_FALSE, SCHED, FakeFactChecks


def test_each_entry_keeps_the_parameters_version_its_score_was_blended_with():
    facts, clock, chain, store = FakeFactChecks("error"), Clock(), FakeChain(), make_store()
    # One service per version, all on one store: between two steps the parameters in force
    # change, as a revision deployed with a new PARAMS_VERSION changes them.
    under = {n: make(chain, clock, store, facts, params_version=f"params-{n}") for n in range(1, 9)}
    post_id = checked(under[1])

    def vote(n, choice, token):
        sent = under[n].post(f"/posts/{post_id}/vote", json={"vote": choice}, headers=auth(token))
        assert sent.status_code == 200, sent.text

    def kept():
        """The entries' causes and versions in seq order, and the score's version."""
        stored = store.entries_of(post_id)
        score = store.get_post(post_id).score["params_version"]
        return [(e.cause, e.params_version) for e in stored], score

    assert kept() == ([("first_check", "params-1")], "params-1")
    vote(2, "real", "tok-alice")  # opens the day's votes entry
    vote(3, "real", "tok-bob")  # merged into it, with the index where it was
    assert kept() == ([("first_check", "params-1"), ("votes", "params-3")], "params-3")
    clock.advance(days=1)
    run(under[4], "daily", day=DAY_1)  # closing it blends nothing
    vote(4, "fake", "tok-participant")  # the next day's votes entry
    clock.advance(days=1)
    # The account goes: its vote leaves the totals, and the change is the day's votes entry,
    # which closes the day before's.
    assert under[5].delete("/me", headers=auth("tok-participant")).status_code == 204
    facts.mode, facts.found = "ok", FOUND_FALSE
    assert under[6].post("/internal/recheck", headers=SCHED).json()["processed"] == 1
    under[7].app.state.service.correct_fact_check(post_id)
    entries = [
        ("first_check", "params-1"),
        ("votes", "params-3"),
        ("votes", "params-4"),
        ("votes", "params-5"),
        ("fact_check", "params-6"),
        ("correction", "params-7"),
    ]
    assert kept() == (entries, "params-7")

    # A recheck that finds no verdict blends again and leaves the index where it was: no entry,
    # and the score is under the version in force.
    clock.advance(days=1)
    facts.found = None
    assert under[8].post("/internal/recheck", headers=SCHED).json()["processed"] == 1
    assert kept() == (entries, "params-8")

    for stored in store.entries_of(post_id):
        assert stored.entry_hash is not None
        other = asdict(replace(stored, params_version="params-0"))
        assert entry_hash(audit_fields(other, stored.post_key)) == stored.entry_hash
    assert check_invariants(store, SETTLED_BY_HAND) == []


def test_the_history_route_gives_each_entry_the_version_it_was_stored_with():
    """GET /posts/{post_id}/history gives each entry the params_version it was stored with, not
    the one in force when it is read, and null for an entry stored without one; the body is the
    contract's History either way."""
    clock, store = Clock(), make_store()
    under = {n: make(clock=clock, store=store, params_version=f"params-{n}") for n in (1, 2, 3)}
    post_id = checked(under[1])
    sent = under[2].post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    assert sent.status_code == 200, sent.text

    def shown():
        body = under[3].get(f"/posts/{post_id}/history").json()
        assert schema_errors("History", body) == []
        return [(e["cause"], e["params_version"]) for e in body["entries"]]

    assert shown() == [("votes", "params-2"), ("first_check", "params-1")]
    store.put_entry(replace(store.get_entry(post_id, 1), params_version=None))
    assert shown() == [("votes", "params-2"), ("first_check", None)]
