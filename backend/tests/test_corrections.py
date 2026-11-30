"""Correcting a fact-check matched to the wrong post (4.2.5, item six of the runbook; C.8): one
transaction writes a `correction` entry, puts the score back to the blended index, takes back the
settled reputations, excludes the fact-check from the post and keeps voting closed until the next
Malaysian day (I5). An administrator runs it with tools/correct_fact_check.py; no route calls it.
"""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
import yaml

from backend import main
from backend.adapters.chain import FakeChain
from backend.adapters.keys import Keys
from backend.adapters.store import UserRecord
from backend.pipeline.audit import CAUSES
from backend.pipeline.chain_recorder import ChainRecorder
from backend.pipeline.interfaces import text_hash
from backend.pipeline.verify import check_days, check_history, passed
from backend.service.errors import ServiceError
from backend.service.settlement import fact_check_snapshot
from backend.settings import Settings
from backend.times import iso
from tools import admin, correct_fact_check

from . import test_chain
from .conftest import SPEC, agree, auth, make_store, schema_errors
from .invariants import check_invariants
from .test_check_life import CountingStore
from .test_robustness import (
    BUSES,
    FOUND_FALSE,
    SCHED,
    STEADY,
    Clock,
    FakeFactChecks,
    ManyUsers,
    make,
)
from .test_roles import app_for, paths

AUTHOR = "sample_city_news"  # FakeReader's author
OTHER_CLAIM = replace(
    FOUND_FALSE,
    claim_hash=text_hash("Buses are free on weekends"),
    claim_text="Buses are free on weekends",
    rating_text="True",
    mapped_score=90,
)


# ------------------------------------------------------------------ helpers


def vote(client, post_id, choice, n):
    return client.post(
        f"/posts/{post_id}/vote", json={"vote": choice}, headers=auth(f"tok-user-{n}")
    )


def recheck(client):
    response = client.post("/internal/recheck", headers=SCHED)
    assert response.status_code == 200, response.text
    return response.json()


def counts(store, uid):
    user = store.get_user(uid)
    return (user.r, user.s) if isinstance(user, UserRecord) else user


def author_counts(store):
    a = store.get_author(AUTHOR)
    return None if a is None else (a.true_count, a.false_count, a.r, a.s)


def results(store, post_id):
    return sorted((v.uid or "", v.settled or "") for v in store.votes_of_post(post_id))


def settled_post(store=None, users=(1, 2)):
    """A post whose first lookup failed, with a vote from each of `users` (1 real, 2 fake, ...) on
    its first day; the next day's recheck finds FOUND_FALSE, which settles every voter (user1
    wrong, user2 right) and the author. Returns the client, the post, the clock, the fact-checks
    and what the post was before the verdict."""
    clock = Clock()  # 2026-10-12 12:00 in Kuala Lumpur
    facts = FakeFactChecks("error")
    client, _ = make(store=store, verifier=ManyUsers(), fact_checks=facts, clock=clock)
    agree(client, [f"tok-user-{n}" for n in users])
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    for n in users:
        assert vote(client, post_id, "real" if n % 2 else "fake", n).status_code == 200
    service = client.app.state.service
    before = service.store.get_post(post_id)
    clock.advance(days=1)
    facts.mode, facts.found = "ok", FOUND_FALSE
    assert recheck(client)["processed"] == 1
    assert service.store.get_post(post_id).settled_fact_check == FOUND_FALSE.claim_hash
    return client, post_id, clock, facts, before


def votes_entries_by_day(store, post_id):
    days = [e.day for e in store.entries_of(post_id) if e.cause == "votes"]
    return {day: days.count(day) for day in days}


# ------------------------------------------------------------------ the design's test (4.3)


def test_after_a_correction_the_score_is_the_blended_index_and_the_settlement_is_reversed():
    client, post_id, _, _, before = settled_post()
    service = client.app.state.service
    store = service.store
    assert (counts(store, "user1"), counts(store, "user2")) == ((0, 1), (1, 0))
    assert author_counts(store) == (0, 1, 0, 1)
    verdict = store.entries_of(post_id)[-1]
    assert verdict.cause == "fact_check"

    summary = service.correct_fact_check(post_id)

    record = store.get_post(post_id)
    assert record.score["basis"] == "blended"
    assert record.score["trust_index"] == record.score["blended_index"]
    assert record.score["trust_index"] == before.score["trust_index"]
    assert (counts(store, "user1"), counts(store, "user2")) == ((0, 0), (0, 0))
    assert author_counts(store) == (0, 0, 0, 0)
    assert results(store, post_id) == [("user1", ""), ("user2", "")]
    entries = store.entries_of(post_id)
    # The two new accounts' votes cancel out, so they moved no index and left no entry.
    assert [e.cause for e in entries] == ["first_check", "fact_check", "correction"]
    correction = entries[-1]
    assert correction.prev_hash == verdict.entry_hash
    assert correction.entry_hash is not None and correction.chain_status == "pending"
    assert (correction.before, correction.after) == (10, record.score["trust_index"])
    assert correction.post_key == verdict.post_key
    assert record.settled_fact_check is None
    assert record.excluded_claims == [FOUND_FALSE.claim_hash]
    fc = record.fact_check
    assert (fc["found"], fc["applies"], fc["searched"]) == (False, False, True)
    assert fc["recheck_until"] == before.fact_check["recheck_until"]
    assert record.recheck_active and record.recheck_due == "2026-10-14"
    assert summary == {
        "post_id": post_id,
        "verdict": {
            "claim_text": FOUND_FALSE.claim_text,
            "rating_text": FOUND_FALSE.rating_text,
            "publisher": FOUND_FALSE.publisher,
            "review_url": FOUND_FALSE.review_url,
        },
        "before": 10,
        "after": record.score["trust_index"],
        "votes_reversed": 2,
        "votes_voided": 0,
        "author_reversed": True,
        "voting_reopens_on": "2026-10-14",
    }
    # The answers still validate, and the history shows the new entry.
    assert schema_errors("Result", client.get(f"/posts/{post_id}").json()) == []
    history = client.get(f"/posts/{post_id}/history").json()
    assert schema_errors("History", history) == []
    assert history["entries"][0]["cause"] == "correction"
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


def test_a_votes_entry_still_open_is_closed_by_the_correction_first():
    """4.1.8: the correction's transaction closes the post's open tail entry before it appends
    its own. The service leaves none open after a verdict, so the test opens one by hand."""
    client, post_id, clock, _, _ = settled_post()
    service = client.app.state.service
    store = service.store
    record = store.get_post(post_id)
    tail = store.get_entry(post_id, record.history_seq)
    opened = replace(
        tail,
        seq=tail.seq + 1,
        cause="votes",
        at=iso(clock()),
        prev_hash=tail.entry_hash,
        entry_hash=None,
        chain_status="open",
    )
    store.append_history(opened)
    record.history_seq += 1
    store.put_post(record)

    service.correct_fact_check(post_id)

    *_, closed, correction = store.entries_of(post_id)
    assert (closed.seq, closed.cause) == (opened.seq, "votes")
    assert closed.prev_hash == tail.entry_hash and closed.entry_hash is not None
    assert correction.cause == "correction" and correction.prev_hash == closed.entry_hash
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


# ------------------------------------------------------------------ voting reopens (I5)


def test_voting_stays_closed_until_the_next_malaysian_day_and_one_votes_entry_a_day():
    client, post_id, clock, _, _ = settled_post(users=(1, 2))
    service = client.app.state.service
    store = service.store
    agree(client, ["tok-user-3", "tok-user-4"])
    for uid in ("user3", "user4"):
        # Long-standing accounts, so that their votes move the index and open a votes entry.
        user = store.get_user(uid)
        user.r = 20
        store.put_user(user)
    service.correct_fact_check(post_id)
    entries = store.entries_of(post_id)

    refused = vote(client, post_id, "real", 3)
    assert refused.status_code == 409 and refused.json()["code"] == "voting_closed"
    assert schema_errors("Error", refused.json()) == []
    assert store.entries_of(post_id) == entries
    assert store.get_vote(post_id, "user3") is None
    read = client.get(f"/posts/{post_id}", headers=auth("tok-user-3"))
    assert schema_errors("Result", read.json()) == []
    crowd = read.json()["crowd"]
    assert (crowd["can_vote"], crowd["cannot_vote_reason"]) == (False, "voting_paused")
    assert crowd["voting_reopens_on"] == "2026-10-14"
    assert crowd["real_votes"] is None, "the numbers stay hidden, as on any open post"
    own = client.get(f"/posts/{post_id}", headers=auth("tok-user-1")).json()["crowd"]
    # A voter sees the numbers; the post's state is given before the viewer's own vote.
    assert own["real_votes"] == 1 and own["cannot_vote_reason"] == "voting_paused"
    # A reader who is not signed in is told the same, and is not asked to sign in to vote.
    anyone = client.get(f"/posts/{post_id}").json()["crowd"]
    assert (anyone["cannot_vote_reason"], anyone["voting_reopens_on"]) == (
        "voting_paused",
        "2026-10-14",
    )

    # 23:59 the same Malaysian day: still closed.
    clock.now = datetime(2026, 10, 13, 15, 59, tzinfo=UTC)
    assert vote(client, post_id, "real", 3).status_code == 409
    # The next Malaysian day: the pause and its day are gone, and votes count again, on a votes
    # entry of that day.
    clock.now = datetime(2026, 10, 13, 16, 0, tzinfo=UTC)
    crowd = client.get(f"/posts/{post_id}", headers=auth("tok-user-3")).json()["crowd"]
    assert (crowd["can_vote"], crowd["cannot_vote_reason"]) == (True, None)
    assert crowd["voting_reopens_on"] is None
    assert client.get(f"/posts/{post_id}").json()["crowd"]["cannot_vote_reason"] == "signed_out"
    assert vote(client, post_id, "real", 3).status_code == 200
    clock.advance(minutes=5)
    assert vote(client, post_id, "real", 4).status_code == 200
    assert votes_entries_by_day(store, post_id) == {"2026-10-14": 1}
    crowd = client.get(f"/posts/{post_id}", headers=auth("tok-user-2")).json()["crowd"]
    assert crowd["real_votes"] == 3 and crowd["fake_votes"] == 1
    record = store.get_post(post_id)
    assert record.voting_open is True and record.real_votes == 3
    # The two long-standing accounts were given r = 20 by hand.
    by_hand = {"user3": (20, 0), "user4": (20, 0)}
    assert check_invariants(store, by_hand, check_lease_s=STEADY.check_lease_s) == []


@pytest.mark.parametrize("days_after_the_verdict", [0, 40], ids=["rechecked", "period over"])
def test_the_list_leaves_the_post_out_on_the_corrections_day_and_has_it_from_the_next(
    days_after_the_verdict,
):
    """4.2.5: voting reopens on the next Malaysian day. The needs-votes list leaves the post
    out while it is held and has it again from that day on, with no recheck and no vote in
    between: also when the post's 30 days of rechecks are over and nothing visits it again."""
    client, post_id, clock, _, _ = settled_post()
    service = client.app.state.service
    clock.advance(days=days_after_the_verdict)
    service.correct_fact_check(post_id)

    def listed():
        body = client.get("/needs-votes", headers=auth("tok-user-1")).json()
        return [p["post_id"] for p in body["posts"]]

    assert listed() == []
    clock.advance(days=1)
    assert listed() == [post_id]
    record = service.store.get_post(post_id)
    assert record.score["basis"] == "blended" and record.voting_open is True
    assert record.recheck_active is (days_after_the_verdict == 0)


def test_an_account_deleted_on_the_day_of_a_correction_is_anonymised_and_moves_nothing():
    client, post_id, _, _, _ = settled_post()
    service = client.app.state.service
    store = service.store
    service.correct_fact_check(post_id)
    record, entries = store.get_post(post_id), store.entries_of(post_id)
    assert client.delete("/me", headers=auth("tok-user-1")).status_code == 204
    after = store.get_post(post_id)
    assert (after.real_votes, after.real_weight, after.score) == (
        record.real_votes,
        record.real_weight,
        record.score,
    )
    assert store.entries_of(post_id) == entries
    assert results(store, post_id) == [("", ""), ("user2", "")]
    assert [v.anonymised for v in store.votes_of_post(post_id) if v.uid is None] == [True]
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


# ------------------------------------------------------------------ the recheck after it


def test_the_recheck_finds_the_excluded_claim_again_and_nothing_applies():
    client, post_id, clock, _, _ = settled_post()
    service = client.app.state.service
    store = service.store
    service.correct_fact_check(post_id)
    corrected = store.get_post(post_id)
    clock.advance(days=1)
    assert recheck(client)["processed"] == 1  # the module finds FOUND_FALSE again
    record = store.get_post(post_id)
    assert record.score["basis"] == "blended"
    assert record.score["trust_index"] == corrected.score["trust_index"]
    assert record.fact_check["applies"] is False and record.settled_fact_check is None
    assert (counts(store, "user1"), counts(store, "user2")) == ((0, 0), (0, 0))
    assert author_counts(store) == (0, 0, 0, 0)
    assert [e.cause for e in store.entries_of(post_id)][-1] == "correction"
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


def test_a_different_claim_found_later_applies_and_settles_as_any_verdict():
    client, post_id, clock, facts, _ = settled_post()
    service = client.app.state.service
    store = service.store
    service.correct_fact_check(post_id)
    clock.advance(days=1)
    facts.found = OTHER_CLAIM  # rated true: user1 (real) right, user2 (fake) wrong
    assert recheck(client)["processed"] == 1
    record = store.get_post(post_id)
    assert record.score["basis"] == "fact_check" and record.score["trust_index"] == 90
    assert record.settled_fact_check == OTHER_CLAIM.claim_hash
    assert (counts(store, "user1"), counts(store, "user2")) == ((1, 0), (0, 1))
    assert author_counts(store) == (1, 0, 1, 0)
    assert record.excluded_claims == [FOUND_FALSE.claim_hash]
    assert [e.cause for e in store.entries_of(post_id)][-2:] == ["correction", "fact_check"]
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


def test_a_snapshot_of_an_excluded_claim_is_nothing_found():
    now = datetime(2026, 10, 13, 4, 0, tzinfo=UTC)
    found = replace(FOUND_FALSE, last_searched_at=iso(now))
    snapshot = fact_check_snapshot(found, "2026-11-11", now, [FOUND_FALSE.claim_hash])
    assert (snapshot["found"], snapshot["applies"], snapshot["searched"]) == (False, False, True)
    assert snapshot["claim_hash"] is None and snapshot["mapped_score"] is None
    assert snapshot["last_searched_at"] == iso(now)
    assert snapshot["next_recheck_at"] == iso(now + timedelta(days=1))
    assert fact_check_snapshot(found, "2026-11-11", now, [])["applies"] is True


# ------------------------------------------------------------------ refusals and odd cases


def test_a_post_without_a_settled_verdict_is_refused_and_nothing_is_written():
    client, post_id, _, _, _ = settled_post()
    service = client.app.state.service
    store = service.store
    # A verdict this version did not settle: no marker on the post, whatever its claim's hash.
    record = store.get_post(post_id)
    record.settled_fact_check = None
    store.put_post(record)
    unhashed = replace(record, fact_check={**record.fact_check, "claim_hash": None})
    store.put_post(unhashed)
    with pytest.raises(ServiceError) as refused:
        service.correct_fact_check(post_id)
    assert refused.value.code == "not_found" and store.get_post(post_id) == unhashed
    # Or a marker that names another claim than the verdict the post holds.
    other = replace(record, settled_fact_check=OTHER_CLAIM.claim_hash)
    store.put_post(other)
    with pytest.raises(ServiceError) as refused:
        service.correct_fact_check(post_id)
    assert refused.value.code == "not_found" and store.get_post(post_id) == other
    store.put_post(record)
    for target in (post_id, "x:404"):
        before = (store.get_post(post_id), store.entries_of(post_id), results(store, post_id))
        with pytest.raises(ServiceError) as refused:
            service.correct_fact_check(target)
        assert refused.value.code == "not_found"
        assert (store.get_post(post_id), store.entries_of(post_id), results(store, post_id)) == (
            before
        )
    # A post scored by its blend: nothing to correct.
    service.store.put_post(replace(record, settled_fact_check=FOUND_FALSE.claim_hash))
    service.correct_fact_check(post_id)
    corrected = store.get_post(post_id)
    with pytest.raises(ServiceError):
        service.correct_fact_check(post_id)
    assert store.get_post(post_id) == corrected


def test_a_voter_deleted_between_the_verdict_and_the_correction_keeps_the_vote_result():
    client, post_id, _, _, _ = settled_post()
    service = client.app.state.service
    store = service.store
    # Voting is closed, so the release anonymises the vote and keeps its result.
    assert client.delete("/me", headers=auth("tok-user-1")).status_code == 204
    summary = service.correct_fact_check(post_id)
    assert summary["votes_reversed"] == 1
    assert results(store, post_id) == [("", "wrong"), ("user2", "")]
    assert counts(store, "user2") == (0, 0)


def test_a_count_that_would_go_below_zero_stays_at_zero_and_is_counted():
    client, post_id, _, _, _ = settled_post()
    service = client.app.state.service
    store = service.store
    user = store.get_user("user2")
    user.r = 0
    store.put_user(user)
    service.correct_fact_check(post_id)
    assert counts(store, "user2") == (0, 0)
    assert service.metrics.snapshot()["correction_count_below_zero"] == 1


def test_the_reads_and_writes_of_one_correction_with_n_counted_voters():
    """Reads: the post, its tail entry, its votes (one query), the N voters' accounts and the
    author's record. Writes: the correction's entry (and the open entry it closes, when there is
    one), the N votes, the N accounts, the author and the post."""
    store = CountingStore()
    client, post_id, _, _, _ = settled_post(store=store, users=(1, 2, 3))
    store.reset()
    client.app.state.service.correct_fact_check(post_id)
    n = 3
    assert sorted(store.reads) == sorted(
        ["get_post", "get_entry", "votes_of_post", *["get_user"] * n, "get_author"]
    )
    assert sorted(store.writes) == sorted(
        ["append_history", *["put_vote"] * n, *["put_user"] * n, "put_author", "put_post"]
    )


def test_the_preview_runs_the_same_code_and_writes_nothing():
    store = CountingStore()
    client, post_id, _, _, _ = settled_post(store=store)
    service = client.app.state.service
    before = (store.get_post(post_id), store.entries_of(post_id), results(store, post_id))
    store.reset()
    preview = service.preview_correction(post_id)
    assert store.writes == []
    assert (store.get_post(post_id), store.entries_of(post_id), results(store, post_id)) == before
    assert service.correct_fact_check(post_id) == preview


# ------------------------------------------------------------------ the audit trail


def test_the_batch_job_sends_the_correction_with_cause_4_and_the_four_steps_pass():
    chain, clock = FakeChain(), test_chain.Clock()
    facts = FakeFactChecks("error")
    client = test_chain.make(chain, clock, facts=facts)
    service = client.app.state.service
    post_id = test_chain.checked(client)
    client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    clock.advance(days=1)  # day 2: the verdict, then the correction
    facts.mode, facts.found = "ok", FOUND_FALSE
    assert recheck(client)["processed"] == 1
    service.correct_fact_check(post_id)
    test_chain.run(client, "batch")
    test_chain.confirm(chain, int(clock.now.timestamp()) + 60)
    test_chain.run(client, "batch")
    test_chain.confirm(chain, int(clock.now.timestamp()) + 60)
    test_chain.run(client, "batch")  # written back
    clock.advance(days=1)
    test_chain.run(client, "daily", day=test_chain.DAY_2)
    test_chain.confirm(chain, int(clock.now.timestamp()) + 60)
    test_chain.run(client, "daily", day=test_chain.DAY_2)

    scores = [e for e in chain.events if e["event"] == "ScoreRecorded"]
    correction = service.store.entries_of(post_id)[-1]
    assert correction.cause == "correction" and correction.chain_status == "on_chain"
    [event] = [e for e in scores if e["entryHash"] == correction.entry_hash]
    assert int(event["cause"]) == CAUSES["correction"] == 4
    history = client.get(f"/posts/{post_id}/history").json()
    findings = check_history(history, scores)
    assert passed(findings), findings
    days = [client.get(f"/audit/{day}").json() for day in (test_chain.DAY_1, test_chain.DAY_2)]
    day_events = test_chain.by_day(e for e in chain.events if e["event"] == "DayRecorded")
    assert passed(check_days(days, day_events))


# ------------------------------------------------------------------ the administrator's script


def test_the_correction_runs_without_the_hmac_key(monkeypatch):
    """C.2, 4.2.5: the administrator's service has no HMAC key; the correction takes the
    pseudonym from the tail entry, and the recorder refuses to compute one."""
    client, post_id, _, _, _ = settled_post()
    store = client.app.state.service.store
    monkeypatch.setattr(main, "default_store", lambda settings: store)
    admin = main.admin_service(Settings(firebase_project_id="test"))
    assert admin.recorder.hmac_key == ""
    with pytest.raises(ValueError, match="HMAC"):
        admin.recorder.post_key(post_id, store.get_post(post_id).k_post)
    verdict = store.entries_of(post_id)[-1]
    admin.correct_fact_check(post_id)
    assert store.entries_of(post_id)[-1].post_key == verdict.post_key


def test_a_recorder_without_the_key_computes_no_pseudonym():
    recorder = ChainRecorder(None, make_store(), Keys(), Settings())
    with pytest.raises(ValueError):
        recorder.post_key("x:1", "00")


def test_the_script_previews_without_yes_corrects_with_it_and_exits_1_on_a_refusal(capsys):
    client, post_id, _, _, _ = settled_post()
    service = client.app.state.service
    store = service.store
    before = (store.get_post(post_id), store.entries_of(post_id))

    assert correct_fact_check.main([post_id], service=service) == 0
    shown = capsys.readouterr().out
    assert "nothing written" in shown and '"votes_reversed": 2' in shown
    assert (store.get_post(post_id), store.entries_of(post_id)) == before

    assert correct_fact_check.main([post_id, "--yes"], service=service) == 0
    printed = capsys.readouterr().out
    assert printed.startswith("Corrected:")
    summary = json.loads(printed.split("\n", 1)[1])
    assert summary["after"] == store.get_post(post_id).score["trust_index"]
    assert store.entries_of(post_id)[-1].cause == "correction"

    assert correct_fact_check.main([post_id, "--yes"], service=service) == 1
    assert "refused (not_found)" in capsys.readouterr().out


def test_the_script_refuses_an_env_that_is_not_productions(tmp_path, monkeypatch):
    # The script loads the env file into the environment: each key it sets is put back after.
    monkeypatch.delenv("CROWD_K", raising=False)
    monkeypatch.setenv("CROWDTRUST_STORE", "memory")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")
    env = tmp_path / "prod.env"
    env.write_text("# a comment\n\nCROWD_K=40\nCROWDTRUST_STORE=firestore\n", encoding="utf-8")
    assert admin.env_lines(env) == {"CROWD_K": "40", "CROWDTRUST_STORE": "firestore"}
    with pytest.raises(SystemExit) as stopped:
        correct_fact_check.main(["x:1", "--env", str(env)])
    assert stopped.value.code == 2  # GOOGLE_CLOUD_PROJECT is not set
    env.write_text("CROWDTRUST_STORE=memory\n", encoding="utf-8")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "a sample project")
    with pytest.raises(SystemExit) as stopped:
        correct_fact_check.main(["x:1", "--env", str(env)])
    assert stopped.value.code == 2


@pytest.mark.parametrize("role", ["public", "internal", "all"])
def test_no_route_corrects_a_fact_check(role):
    assert not [p for p in paths(app_for(role)) if "correct" in p]
    assert not [p for p in SPEC["paths"] if "correct" in p]
    assert "correction" in yaml.safe_dump(SPEC["components"]["schemas"]["HistoryEntry"])


def test_a_correction_adds_its_entry_even_when_the_index_does_not_move():
    """4.2.5: the history has one more `correction` entry whatever the index does. A mixed rating
    (50) on a post whose blended index is 50 leaves the index where it was, both times."""
    facts = FakeFactChecks("error")
    clock = test_chain.Clock()
    client = test_chain.make(clock=clock, facts=facts)
    service = client.app.state.service
    post_id = test_chain.checked(client, "Buses are free on Sundays.")
    client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    client.post(f"/posts/{post_id}/vote", json={"vote": "fake"}, headers=auth("tok-bob"))
    mixed = replace(FOUND_FALSE, rating_text="Mixture", mapped_score=50, review_date=None)
    facts.mode, facts.found = "ok", mixed
    clock.advance(days=1)
    assert recheck(client)["processed"] == 1
    entries = service.store.entries_of(post_id)
    summary = service.correct_fact_check(post_id)
    assert (summary["before"], summary["after"]) == (50, 50)
    assert summary["author_reversed"] is False  # a mixed rating moved no count
    *_, last, correction = service.store.entries_of(post_id)
    assert last == entries[-1] and correction.cause == "correction"
    assert correction.prev_hash == last.entry_hash and correction.entry_hash is not None
