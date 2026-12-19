"""The life of one check (4.2.2, C.6): the registration on the post, the run that writes nothing,
the closing transaction that writes only while the post still points to its check, the stage a
poller sees from the clock (4.1.3, B.3), and the reads and writes each path costs (4.1.4 and C.1
of the design)."""

import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.adapters.chain import Chain, FakeChain
from backend.adapters.memory_store import MemoryStore
from backend.main import create_app
from backend.pipeline.interfaces import GateResult, Unreadable
from backend.pipeline.pipeline import Pipeline
from backend.service import check as check_module
from backend.service.post_id import text_post_id
from backend.service.posts import holds_result
from backend.settings import Settings

from .conftest import (
    FakeScheduler,
    FakeVerifier,
    agree,
    auth,
    count_documents,
    make_store,
    schema_errors,
    settled,
)
from .invariants import check_invariants
from .test_inference import drained
from .test_robustness import (
    BUSES,
    FOUND_FALSE,
    SCHED,
    FakeFactChecks,
    FakeGate,
    FakeMachine,
    FakeReader,
)

BUSES_ID = "x:1845000000000000000"


class Clock:
    """The service's clock, moved by the test."""

    def __init__(self):
        self.moment = datetime(2026, 11, 7, 10, 0, 0, tzinfo=UTC)

    def __call__(self):
        return self.moment

    def advance(self, seconds: float) -> None:
        self.moment += timedelta(seconds=seconds)


def make(settings=None, store=None, clock=None, machine=None, gate=None, reader=None, facts=None):
    pipeline = Pipeline(
        reader=reader or FakeReader(),
        gate=gate or FakeGate(),
        fact_checks=facts or FakeFactChecks(),
        machine=machine or FakeMachine(),
    )
    app = create_app(
        settings or Settings(firebase_project_id="test", external_timeout_s=3.0),
        FakeVerifier(),
        store=store or make_store(),
        pipeline=pipeline,
        scheduler=FakeScheduler(),
        clock=clock,
    )
    return agree(TestClient(app, raise_server_exceptions=False))


def first_checks(store, post_id=BUSES_ID):
    return [e for e in store.entries_of(post_id) if e.cause == "first_check"]


# ------------------------------------------------------------------ the registration


def test_a_stored_result_writes_nothing_and_its_check_id_cannot_be_polled():
    client = make()
    first = client.post("/checks", json={"url": BUSES}).json()
    store = client.app.state.service.store
    stored, checks = store.get_post(BUSES_ID), count_documents(store, "checks")
    again = client.post("/checks", json={"url": BUSES})
    assert again.status_code == 200 and again.json()["from_cache"] is True
    assert again.json()["check_id"] != first["check_id"]
    assert schema_errors("Check", again.json()) == []
    assert store.get_post(BUSES_ID) == stored and count_documents(store, "checks") == checks
    assert client.get(f"/checks/{again.json()['check_id']}").status_code == 404
    # The check that computed the result can be polled, and shows it.
    polled = client.get(f"/checks/{first['check_id']}").json()
    assert polled["status"] == "done" and polled["result"]["post"]["post_id"] == BUSES_ID


# A held fake below waits at most this long for the test to let it go. While it waits the test
# makes other requests, reads and polls: store work and fakes that answer at once, which on a slow
# store take seconds, and they must all end inside the hold. A passing test lets it go as soon as
# it has what it waits for, so it never waits this out.
HOLD_S = 60.0
# The held tests give the held step a limit N, and the check a T, longer than the hold, so only the
# test ends the wait; a test that cuts T on purpose (a check cut by T) ends it there.
HELD = Settings(
    firebase_project_id="test", external_timeout_s=2 * HOLD_S, public_timeout_s=2 * HOLD_S
)


class HeldLookup(FakeFactChecks):
    """The first lookup waits until the test lets it go, at most HOLD_S; later ones answer at
    once. A check held here holds no place of inference (4.2.4), so another check can score
    meanwhile."""

    def __init__(self):
        super().__init__("ok")
        self.entered = threading.Event()
        self.release = threading.Event()

    def lookup(self, post):
        first = not self.entered.is_set()
        self.entered.set()
        if first:
            self.release.wait(HOLD_S)
        return super().lookup(post)


class HeldPrediction(FakeMachine):
    """The first prediction waits until the test lets it go, at most HOLD_S; later ones answer at
    once."""

    def __init__(self):
        super().__init__("ok")
        self.entered = threading.Event()
        self.release = threading.Event()

    def score(self, post, author):
        first = not self.entered.is_set()
        self.entered.set()
        if first:
            self.release.wait(HOLD_S)
        return super().score(post, author)


def test_the_post_points_to_its_running_check_and_the_close_clears_the_pointer():
    machine = HeldPrediction()
    # The check must still be waiting in its prediction after the reads and the vote below: the
    # hold bounds that wait, not the time the store takes to answer them.
    client = make(HELD, machine=machine)
    store = client.app.state.service.store
    done = {}
    thread = threading.Thread(
        target=lambda: done.setdefault("r", client.post("/checks", json={"url": BUSES}))
    )
    thread.start()
    try:
        assert machine.entered.wait(HOLD_S)
        registered = store.get_post(BUSES_ID)
        assert registered.post == {"post_id": BUSES_ID} and not holds_result(registered)
        check = store.get_check(registered.running_check_id)
        assert (check.status, check.post_id, check.error) == ("running", BUSES_ID, None)
        # Until the check closes with a result the post does not exist for any reader.
        assert client.get(f"/posts/{BUSES_ID}").status_code == 404
        assert client.get(f"/posts/{BUSES_ID}/history").status_code == 404
        vote = client.post(
            f"/posts/{BUSES_ID}/vote", json={"vote": "real"}, headers=auth("tok-alice")
        )
        assert vote.status_code == 404
    finally:
        machine.release.set()
    thread.join()
    assert done["r"].status_code == 200
    closed = store.get_post(BUSES_ID)
    assert closed.running_check_id is None and closed.check_failures == 0
    assert store.get_check(check.check_id).status == "done"
    assert done["r"].json()["check_id"] == check.check_id


def test_two_requests_for_a_new_post_run_it_once_and_the_second_polls_the_result():
    machine = HeldPrediction()
    # The first must still be waiting in its prediction when the second has registered.
    client = make(HELD, machine=machine)
    first = {}
    thread = threading.Thread(
        target=lambda: first.setdefault("r", client.post("/checks", json={"url": BUSES}))
    )
    thread.start()
    try:
        assert machine.entered.wait(HOLD_S)
        second = client.post("/checks", json={"url": BUSES})
        assert second.status_code == 202 and second.json()["status"] == "running"
        assert second.headers["Location"] == f"/checks/{second.json()['check_id']}"
        assert schema_errors("Check", second.json()) == []
    finally:
        machine.release.set()
    thread.join()
    assert first["r"].status_code == 200 and first["r"].json()["from_cache"] is False
    polled = client.get(second.headers["Location"]).json()
    assert polled["status"] == "done" and polled["result"] == first["r"].json()["result"]
    assert machine.calls == 1
    assert len(first_checks(client.app.state.service.store)) == 1


def test_a_check_taken_over_after_its_lease_writes_nothing_when_it_ends_late():
    """4.2.2: the late close finds the post pointing to another check and gives up every write;
    there is one first_check entry, and the late request answers with the stored result."""
    facts, clock = HeldLookup(), Clock()
    # The late check must still be waiting in its lookup when the other request has taken it over
    # and closed: the hold bounds that wait, not the time the store takes. The lease runs on the
    # clock the test moves, and is not the default, so a lease that ignores the setting fails.
    settings = replace(HELD, check_lease_s=30.0)
    client = make(settings, clock=clock, facts=facts)
    store = client.app.state.service.store
    late = {}
    thread = threading.Thread(
        target=lambda: late.setdefault("r", client.post("/checks", json={"url": BUSES}))
    )
    thread.start()
    try:
        assert facts.entered.wait(HOLD_S)
        late_id = store.get_post(BUSES_ID).running_check_id
        clock.advance(settings.check_lease_s)
        winner = client.post("/checks", json={"url": BUSES})
        assert winner.status_code == 200 and winner.json()["from_cache"] is False
        stored, history = store.get_post(BUSES_ID), store.entries_of(BUSES_ID)
        late_check = store.get_check(late_id)
    finally:
        facts.release.set()
    thread.join()
    assert late["r"].status_code == 200
    assert late["r"].json()["from_cache"] is True
    assert late["r"].json()["result"] == winner.json()["result"]
    # Nothing of the late check was written: the post, the history and its own check document.
    assert store.get_post(BUSES_ID) == stored and store.entries_of(BUSES_ID) == history
    assert store.get_check(late_id) == late_check and late_check.status == "running"
    assert len(first_checks(store)) == 1
    # Its registration reads failed: the lease is over.
    assert client.get(f"/checks/{late_id}").json()["status"] == "failed"
    assert client.app.state.service.metrics.snapshot()["lease_taken_over:check"] == 1
    assert check_invariants(store, check_lease_s=settings.check_lease_s) == []


class StoppingGate(FakeGate):
    """The gate stops the post: by default it finds no checkable claim; `status` not_english is
    its other refusal (FR-RG-5)."""

    def __init__(self, status="no_claim", reason="This post makes no factual claim."):
        super().__init__()
        self.status, self.reason = status, reason

    def check(self, text):
        return self.act(GateResult(self.status, self.reason))


@pytest.mark.parametrize(
    "status, reason",
    [
        ("no_claim", "This post makes no factual claim."),
        ("not_english", "This post is not written in English."),
    ],
)
def test_check_anyway_scores_a_post_the_gate_stopped_once_and_marks_it(status, reason):
    """FR-RG-5, FR-RG-6: a post the gate stopped, for either of its two refusals, is stored with
    its gate and no score. "Check anyway" registers a new check on it, which scores it and marks
    the result overridden; after that the stored result is the answer, with the override or
    without."""
    machine = FakeMachine()
    client = make(machine=machine, gate=StoppingGate(status, reason))
    store = client.app.state.service.store
    stopped = client.post("/checks", json={"url": BUSES})
    assert stopped.status_code == 200 and schema_errors("Check", stopped.json()) == []
    result = stopped.json()["result"]
    assert result["gate"] == {"status": status, "reason": reason, "overridden": False}
    assert result["score"] is None and result["reasons"] is None and machine.calls == 0
    assert store.entries_of(BUSES_ID) == []
    # Without the override the stored gate result is the answer, and nothing is scored.
    again = client.post("/checks", json={"url": BUSES}).json()
    assert again["from_cache"] is True and again["result"] == result and machine.calls == 0

    anyway = client.post("/checks", json={"url": BUSES, "override_gate": True})
    assert anyway.status_code == 200 and schema_errors("Check", anyway.json()) == []
    scored = anyway.json()
    assert scored["from_cache"] is False and machine.calls == 1
    gate = scored["result"]["gate"]
    assert (gate["status"], gate["overridden"]) == (status, True)
    assert scored["result"]["score"] is not None
    assert scored["result"]["post"]["first_checked_at"] == result["post"]["first_checked_at"]
    assert [e.cause for e in store.entries_of(BUSES_ID)] == ["first_check"]
    assert store.get_post(BUSES_ID).running_check_id is None
    # Scored once: the stored result answers every later request, the override included.
    for body in ({"url": BUSES}, {"url": BUSES, "override_gate": True}):
        later = client.post("/checks", json=body).json()
        assert later["from_cache"] is True and later["result"] == scored["result"]
    assert machine.calls == 1


# ------------------------------------------------------------------ the poll (4.1.3, B.3)


def test_the_typical_seconds_are_the_median_to_one_place_half_up():
    """B.9: 0.25 and 1.15 go up, where Python's round() gives 0.2 and 1.1; no number under five
    checks."""
    checks = make().app.state.service.checks
    for durations, expected in (
        ([0.25] * 4, None),
        ([0.25] * 5, 0.3),
        ([0.2, 1.0, 1.15, 2.0, 9.0], 1.2),
        ([1.0, 1.1, 1.2, 1.3, 1.4, 1.5], 1.3),  # 1.25
    ):
        checks._durations.clear()
        checks._durations.extend(durations)
        assert checks.typical_seconds() == expected, durations


def test_a_poll_shows_the_stage_the_clock_gives_then_failed_past_the_lease_then_done():
    clock = Clock()
    machine = HeldPrediction()
    # The check must still be waiting in its prediction after the polls and the lease: the hold
    # bounds that wait, not the time the store takes to answer the polls.
    settings = HELD
    client = make(settings, clock=clock, machine=machine)
    thread = threading.Thread(target=lambda: client.post("/checks", json={"url": BUSES}))
    thread.start()
    try:
        assert machine.entered.wait(HOLD_S)
        running = client.post("/checks", json={"url": BUSES}).json()
        url = f"/checks/{running['check_id']}"
        stages = []
        # The boundaries: 0.74, 1.04, 1.44 (figure 4.11's typical times, Settings).
        for at in (0.0, 0.5, 0.8, 1.2, 1.5, 30.0):
            clock.moment = datetime(2026, 11, 7, 10, 0, 0, tzinfo=UTC) + timedelta(seconds=at)
            polled = client.get(url).json()
            assert schema_errors("Check", polled) == []
            stages.append(polled["progress"]["stage"])
        assert stages == [
            "reading",
            "reading",
            "checking_claim",
            "finding_fact_checks",
            "scoring",
            "scoring",
        ]
        clock.advance(settings.check_lease_s)
        interrupted = client.get(url).json()
        assert interrupted["status"] == "failed" and schema_errors("Check", interrupted) == []
        assert interrupted["error"]["code"] == "service_unavailable"
        assert interrupted["error"]["retry_after"] == settings.service_retry_after_s
        # Nobody writes that it expired: the document still says running.
        assert client.app.state.service.store.get_check(running["check_id"]).status == "running"
    finally:
        machine.release.set()
    thread.join()
    # The close checks only the pointer: no other request took the check over, so it closed.
    done = client.get(url).json()
    assert done["status"] == "done" and schema_errors("Check", done) == []
    # The result is built from the post for the caller: after a vote, the caller's own.
    vote = client.post(f"/posts/{BUSES_ID}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    assert vote.status_code == 200
    mine = client.get(url, headers=auth("tok-alice")).json()["result"]["crowd"]
    anyone = client.get(url).json()["result"]["crowd"]
    assert mine["real_votes"] == 1 and anyone["real_votes"] is None


# ------------------------------------------------------------------ reads and writes (4.1.4, C.1)


class CountingStore(MemoryStore):
    """Counts the reads and writes of documents, in and outside transactions (figure 4.5). The
    rate limits are counted apart, as the design does. A post's votes, read by one query, count
    as one read named `votes_of_post` (it returns as many documents as the post has votes)."""

    def __init__(self):
        super().__init__()
        self.reads: list[str] = []
        self.writes: list[str] = []

    def reset(self):
        self.reads, self.writes = [], []

    def __getattribute__(self, name):
        attribute = super().__getattribute__(name)
        reads = name.startswith("get_") or name == "votes_of_post"
        counts = reads or name.startswith(("put_", "append_", "delete_"))
        # The rate limits apart: `hit`, and the recheck's deletion of expired records.
        if counts and "rate_limits" not in name and callable(attribute):
            kind = "reads" if reads else "writes"

            def counted(*args, **kwargs):
                super(CountingStore, self).__getattribute__(kind).append(name)
                return attribute(*args, **kwargs)

            return counted
        return attribute


class HoldOnce(FakeFactChecks):
    """While `hold` is set, the next lookup waits until the test lets it go."""

    def __init__(self):
        super().__init__("ok")
        self.hold = threading.Event()
        self.entered = threading.Event()
        self.release = threading.Event()

    def lookup(self, post):
        if self.hold.is_set():
            self.hold.clear()
            self.entered.set()
            self.release.wait(5)
        return super().lookup(post)


def test_the_reads_and_writes_of_a_check_can_be_counted():
    store = CountingStore()
    machine = HoldOnce()
    lease = 0.5
    client = make(
        Settings(firebase_project_id="test", external_timeout_s=3.0, check_lease_s=lease),
        store=store,
        facts=machine,
    )
    # A new post: the registration reads the post and writes the check and the pointer; the run
    # reads the author; the close reads the post again and writes the history, the post and the
    # check.
    store.reset()
    assert client.post("/checks", json={"text": "Buses are free from Monday."}).status_code == 200
    assert store.reads == ["get_post", "get_post"]  # pasted text has no author to read
    assert store.writes == ["put_check", "put_post", "append_history", "put_post", "put_check"]
    store.reset()
    machine.hold.set()
    late = {}
    thread = threading.Thread(
        target=lambda: late.setdefault("r", client.post("/checks", json={"url": BUSES}))
    )
    thread.start()
    assert machine.entered.wait(5)
    assert store.reads == ["get_post", "get_author"]
    assert store.writes == ["put_check", "put_post"]
    # A check taken over: the post and the expired check it points to are read, then the two
    # registration writes; the run and the close as for a new post.
    time.sleep(lease + 0.1)
    store.reset()
    assert client.post("/checks", json={"url": BUSES}).status_code == 200
    assert store.reads == ["get_post", "get_check", "get_author", "get_post"]
    assert store.writes == ["put_check", "put_post", "append_history", "put_post", "put_check"]
    # The late close reads the post and writes nothing.
    store.reset()
    machine.release.set()
    thread.join()
    assert late["r"].json()["from_cache"] is True
    assert store.reads == ["get_post"] and store.writes == []
    # A stored result: one read, no write.
    store.reset()
    assert client.post("/checks", json={"url": BUSES}).json()["from_cache"] is True
    assert store.reads == ["get_post"] and store.writes == []


def test_a_first_check_that_finds_a_verdict_closes_with_four_writes():
    """Line 1684: the close writes at most four documents, the check, the post, the history entry
    and, when a new verdict is found, the author's record (its settlement, I7). It reads the
    author once more than a close without a verdict, inside the transaction, since the counts it
    raises must be the ones it read."""
    store = CountingStore()
    client = make(store=store, facts=FakeFactChecks(found=FOUND_FALSE))
    store.reset()
    assert client.post("/checks", json={"url": BUSES}).status_code == 200
    # The registration, the author for the score, then the close.
    assert store.reads == ["get_post", "get_author", "get_post", "get_author"]
    registration, close = store.writes[:2], store.writes[2:]
    assert registration == ["put_check", "put_post"]
    assert close == ["append_history", "put_author", "put_post", "put_check"]
    store.reset()
    assert client.post("/checks", json={"url": BUSES}).json()["from_cache"] is True
    assert store.reads == ["get_post"] and store.writes == []


class CallingChain(FakeChain):
    """A fake chain that records the name of every call the service makes to it: the nonce, the
    two signatures, the broadcast, the receipt, the head and the balance."""

    def __init__(self):
        super().__init__()
        self.calls: list[str] = []

    def nonce(self):
        self.calls.append("nonce")
        return super().nonce()

    def sign_batch(self, records, nonce, bump=0):
        self.calls.append("sign_batch")
        return super().sign_batch(records, nonce, bump)

    def sign_day(self, day, count, root, nonce, bump=0):
        self.calls.append("sign_day")
        return super().sign_day(day, count, root, nonce, bump)

    def broadcast(self, raw):
        self.calls.append("broadcast")
        return super().broadcast(raw)

    def receipt(self, tx_hash):
        self.calls.append("receipt")
        return super().receipt(tx_hash)

    def head(self):
        self.calls.append("head")
        return super().head()

    def balance_wei(self):
        self.calls.append("balance_wei")
        return super().balance_wei()


def test_a_check_and_a_vote_never_call_the_chain_and_a_link_is_read_once():
    """4.1.4 and C.1: a check and a vote write the history entry pending and leave the chain to
    the scheduled job, so the request makes no call to Sepolia; oEmbed is called once for a link,
    never for pasted text, and not again when the link's stored result answers."""
    # Every call the chain's interface has is recorded: one added later fails here until it is.
    interface = {name for name, call in vars(Chain).items() if callable(call) and name[0] != "_"}
    assert interface and interface <= set(vars(CallingChain)), interface - set(vars(CallingChain))
    chain, reader = CallingChain(), FakeReader()
    pipeline = Pipeline(
        reader=reader, gate=FakeGate(), fact_checks=FakeFactChecks(), machine=FakeMachine()
    )
    app = create_app(
        Settings(firebase_project_id="test", external_timeout_s=3.0),
        FakeVerifier(),
        store=make_store(),
        pipeline=pipeline,
        scheduler=FakeScheduler(),
        chain=chain,
    )
    client = agree(TestClient(app, raise_server_exceptions=False))
    link = client.post("/checks", json={"url": BUSES})
    assert link.status_code == 200 and link.json()["from_cache"] is False
    assert reader.calls == 1
    pasted = client.post("/checks", json={"text": "Buses are free from Monday."})
    assert pasted.status_code == 200 and reader.calls == 1
    vote = client.post(f"/posts/{BUSES_ID}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    assert vote.status_code == 200
    assert client.get(f"/posts/{BUSES_ID}").status_code == 200
    again = client.post("/checks", json={"url": BUSES})
    assert again.status_code == 200 and again.json()["from_cache"] is True
    assert reader.calls == 1
    assert chain.calls == [] and chain.broadcasts == 0


def test_a_recheck_that_finds_a_verdict_settles_n_voters_in_its_transaction():
    """A verdict found by a recheck on a post with N counted voters reads the post, the tail
    entry, the votes (one query) and N accounts and the author; it writes at most two entries
    (the open votes entry closed, the verdict's added), N votes, N accounts, the author and the
    post (4.2.2, C.6). The job's lease is counted apart."""
    store, clock = CountingStore(), Clock()
    client = settled(make(store=store, clock=clock, facts=FakeFactChecks("error")))
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    url = f"/posts/{post_id}/vote"
    assert client.post(url, json={"vote": "real"}, headers=auth("tok-alice")).status_code == 200
    clock.advance(60)
    assert client.post(url, json={"vote": "fake"}, headers=auth("tok-bob")).status_code == 200
    assert store.get_entry(post_id, 2).entry_hash is None  # the day's open votes entry
    service = client.app.state.service
    service.pipeline.fact_checks.mode = "ok"
    service.pipeline.fact_checks.found = replace(FOUND_FALSE, review_date="2026-11-08")
    clock.advance(24 * 3600)
    store.reset()
    assert client.post("/internal/recheck", headers=SCHED).json()["processed"] == 1
    # The job's registration (its lease, read first in the post's transaction) is counted apart.
    reads = [name for name in store.reads if name != "get_job"]
    writes = [name for name in store.writes if name != "put_job"]
    assert reads == ["get_post", "get_entry", "votes_of_post", "get_user", "get_user", "get_author"]
    assert writes == [
        "put_entry",
        "append_history",
        "put_vote",
        "put_user",
        "put_vote",
        "put_user",
        "put_author",
        "put_post",
    ]
    assert {v.uid: v.settled for v in store.votes_of_post(post_id)} == {
        "alice": "wrong",
        "bob": "right",
    }


# ------------------------------------------------------------------ table 4.9 and the limit T


def documents(store, collection):
    """Every document of a collection, in either store."""
    if isinstance(store, MemoryStore):
        return list(getattr(store, collection).values())
    return [d.to_dict() for d in store._col(collection).stream()]


PAGE_TEXT = "A sample page text that only the page shows."


def test_a_private_or_deleted_link_drops_the_page_text_and_stores_no_result():
    for reason in ("private", "deleted"):

        class Gone(FakeReader):
            def read(self, url, reason=reason):
                raise Unreadable(reason)

        client = make(reader=Gone())
        store = client.app.state.service.store
        response = client.post("/checks", json={"url": BUSES, "page_text": PAGE_TEXT})
        assert response.status_code == 422 and schema_errors("Error", response.json()) == []
        assert (response.json()["code"], response.json()["reason"]) == ("post_unreadable", reason)
        assert not any(
            holds_result(store.get_post(d["post"]["post_id"])) for d in store_posts(store)
        )
        assert documents(store, "history") == []
        for collection in ("posts", "checks", "history"):
            assert PAGE_TEXT not in repr(documents(store, collection)), collection
        assert store.get_post(text_post_id(PAGE_TEXT)) is None
        # The link's check closed failed, so the next request starts at once.
        check = store.get_check(next(iter_checks(store)))
        assert check.status == "failed" and check.error["reason"] == reason


def store_posts(store):
    return documents(store, "posts")


def iter_checks(store):
    return (d["check_id"] for d in documents(store, "checks"))


def test_a_link_x_did_not_answer_is_checked_from_its_page_text_under_the_texts_id():
    client = make(reader=FakeReader("http_5xx"))
    store = client.app.state.service.store
    response = client.post("/checks", json={"url": BUSES, "page_text": f"  {PAGE_TEXT} "})
    assert response.status_code == 200 and schema_errors("Check", response.json()) == []
    answer = response.json()
    text_id = text_post_id(PAGE_TEXT)
    assert answer["post_id"] == answer["result"]["post"]["post_id"] == text_id
    post = answer["result"]["post"]
    assert (post["source"], post["read_via"], post["url"], post["author_handle"]) == (
        "text",
        "page_text",
        None,
        None,
    )
    assert answer["result"]["machine"]["s"] is None
    # The link's post was not read: it has no result, and its check failed as unreadable.
    assert client.get(f"/posts/{BUSES_ID}").status_code == 404
    assert not holds_result(store.get_post(BUSES_ID))
    assert store.get_post(BUSES_ID).running_check_id is None
    # Pasting the same text afterwards returns that stored result.
    pasted = client.post("/checks", json={"text": PAGE_TEXT}).json()
    assert pasted["from_cache"] is True and pasted["post_id"] == text_id
    assert pasted["result"]["post"]["read_via"] == "page_text"
    # So does the link with its page text, while X still does not answer.
    again = client.post("/checks", json={"url": BUSES, "page_text": PAGE_TEXT}).json()
    assert again["from_cache"] is True and again["post_id"] == text_id


def test_a_gate_that_fails_or_is_slow_is_503_stores_no_result_and_the_next_check_runs():
    for mode in ("error", "hang"):
        gate, store = FakeGate(mode), make_store()
        # Only the gate's limit is cut, so the wait for its hang ends after 0.15 s, long before
        # the hang would.
        short = make(
            Settings(firebase_project_id="test", gate_timeout_s=0.15), store=store, gate=gate
        )
        failed = short.post("/checks", json={"url": BUSES})
        assert failed.status_code == 503, mode
        assert failed.json()["code"] == "service_unavailable"
        assert failed.headers["Retry-After"] == str(failed.json()["retry_after"])
        record = store.get_post(BUSES_ID)
        assert not holds_result(record) and record.running_check_id is None
        assert record.check_failures == 0  # only the model's failures count (table 4.9)
        gate.mode = "ok"
        # The next check runs on the same instance, so whatever the gate's failure left there
        # counts, with the design's gate limit back: a gate that answers at once is never judged
        # under the cut one.
        pipeline = short.app.state.service.checks.pipeline
        pipeline.settings = replace(
            pipeline.settings, gate_timeout_s=Settings(firebase_project_id="test").gate_timeout_s
        )
        ran = short.post("/checks", json={"url": BUSES})
        assert ran.status_code == 200 and ran.json()["from_cache"] is False
        assert ran.json()["result"]["gate"] == {
            "status": "pass",
            "reason": None,
            "overridden": False,
        }


class HeldReader(FakeReader):
    """The first read waits until the test lets it go, at most HOLD_S; later ones answer at
    once."""

    def __init__(self):
        super().__init__("ok")
        self.entered = threading.Event()
        self.release = threading.Event()

    def read(self, url):
        first = not self.entered.is_set()
        self.entered.set()
        if first:
            self.release.wait(HOLD_S)
        return super().read(url)


def test_when_t_passes_the_check_is_503_stays_running_and_is_taken_over_after_its_lease():
    reader, clock, store = HeldReader(), Clock(), make_store()
    design = Settings(firebase_project_id="test", external_timeout_s=2 * HOLD_S)
    # The first request waits out T on the held read. Its T is shorter than the design's, but the
    # rate limit's count and the registration before the read hang nothing and must fit inside
    # it, so it leaves them room on the emulator too, where a transaction can stall, or be aborted
    # and run again after a pause.
    short = make(replace(design, public_timeout_s=3.0), store=store, clock=clock, reader=reader)
    # The requests after it hang nothing, so they go to another instance on the same store, as any
    # instance may take a check over (4.2.2), with the design's T. The lease runs on the clock the
    # test moves, so a slow store cannot make it end early.
    client = make(design, store=store, clock=clock, reader=reader)
    try:
        started = time.monotonic()
        late = short.post("/checks", json={"url": BUSES})
        # T is 3 s; a wait that T did not cut would last until the held read returns on its own,
        # HOLD_S later.
        assert time.monotonic() - started < 5.0, "the wait was not cut to what was left of T"
        assert late.status_code == 503 and late.json()["code"] == "service_unavailable"
        assert late.json()["retry_after"] == 5
        check_id = store.get_post(BUSES_ID).running_check_id
        # Not closed (4.2.1): the registration stands until its lease ends.
        assert store.get_check(check_id).status == "running"
        assert client.post("/checks", json={"url": BUSES}).status_code == 202
        clock.advance(design.check_lease_s)
        assert client.get(f"/checks/{check_id}").json()["status"] == "failed"
        again = client.post("/checks", json={"url": BUSES})
        assert again.status_code == 200 and again.json()["check_id"] != check_id
        assert client.app.state.service.metrics.snapshot()["lease_taken_over:check"] == 1
        assert check_invariants(store, check_lease_s=design.check_lease_s) == []
    finally:
        reader.release.set()


class SlowLimits(MemoryStore):
    """A store whose count of the rate limit takes 0.3 s."""

    def hit(self, *args, **kwargs):
        time.sleep(0.3)
        return super().hit(*args, **kwargs)


def test_t_covers_the_rate_limit_and_nothing_is_registered_once_it_has_passed():
    """4.2.1: T bounds the route end to end, so the time the rate limit's count takes is inside
    it; a request that is already past T registers no check and calls no module."""
    reader, store = FakeReader(), SlowLimits()
    client = make(
        Settings(firebase_project_id="test", external_timeout_s=2.0, public_timeout_s=0.2),
        store=store,
        reader=reader,
    )
    late = client.post("/checks", json={"url": BUSES})
    assert late.status_code == 503 and schema_errors("Error", late.json()) == []
    assert late.json()["code"] == "service_unavailable" and late.json()["retry_after"] == 5
    assert store.get_post(BUSES_ID) is None and count_documents(store, "checks") == 0
    assert reader.calls == 0
    assert client.app.state.service.metrics.snapshot()["check_attempt_failed:timeout"] == 1


# ------------------------------------------------------------------ check_failed (B.2)


def test_three_model_failures_in_a_row_make_the_post_check_failed_until_a_new_model():
    store = make_store()
    machine, reader, gate = FakeMachine("error"), FakeReader(), FakeGate()
    client = make(store=store, machine=machine, reader=reader, gate=gate)
    for _ in range(3):
        assert client.post("/checks", json={"url": BUSES}).status_code == 503
    record = store.get_post(BUSES_ID)
    assert (record.check_failures, record.failed_model_version) == (3, "stub-0")
    calls = (reader.calls, gate.calls, machine.calls)
    refused = client.post("/checks", json={"url": BUSES})
    assert refused.status_code == 422 and schema_errors("Error", refused.json()) == []
    assert refused.json()["code"] == "check_failed" and refused.json()["retry_after"] is None
    assert (reader.calls, gate.calls, machine.calls) == calls, "a module was called"
    assert store.get_post(BUSES_ID) == record, "something was written"
    # A new model version checks the post again, and its failures count from 1.
    newer = make(
        Settings(firebase_project_id="test", external_timeout_s=3.0, model_version="model-2"),
        store=store,
        machine=machine,
    )
    assert newer.post("/checks", json={"url": BUSES}).status_code == 503
    record = store.get_post(BUSES_ID)
    assert (record.check_failures, record.failed_model_version) == (1, "model-2")
    # A check that ends with a result sets the count back to 0.
    machine.mode = "ok"
    assert newer.post("/checks", json={"url": BUSES}).status_code == 200
    assert store.get_post(BUSES_ID).check_failures == 0


def test_two_model_failures_then_a_result_never_reach_check_failed():
    machine = FakeMachine("error")
    client = make(machine=machine)
    store = client.app.state.service.store
    for _ in range(2):
        assert (
            client.post("/checks", json={"text": "Buses are free from Monday."}).status_code == 503
        )
    machine.mode = "ok"
    done = client.post("/checks", json={"text": "Buses are free from Monday."})
    assert done.status_code == 200
    record = store.get_post(done.json()["post_id"])
    assert (record.check_failures, record.failed_model_version) == (0, None)


# ------------------------------------------------------------------ a busy model (4.2.4, table 4.9)


# A pasted text has no reader, whose limit is N too.
PASTED = {"text": "Buses are free from Monday."}
PASTED_ID = text_post_id(PASTED["text"])


@contextmanager
def busy(client):
    """The place of inference is taken by another inference, and N is short enough to wait out."""
    pipeline = client.app.state.service.checks.pipeline
    limits = pipeline.settings
    with pipeline.inference.prediction():
        pipeline.settings = replace(limits, external_timeout_s=0.05)
        try:
            yield
        finally:
            pipeline.settings = limits


def test_busy_answers_never_make_a_post_check_failed_and_the_next_request_runs_at_once():
    machine = FakeMachine()
    client = make(machine=machine)
    store = client.app.state.service.store
    with busy(client):
        for _ in range(4):
            refused = client.post("/checks", json=PASTED)
            assert refused.status_code == 503 and schema_errors("Error", refused.json()) == []
            assert refused.json()["code"] == "service_unavailable"
            assert refused.json()["message"] == "The model is busy with other checks."
            assert refused.headers["Retry-After"] == str(refused.json()["retry_after"]) == "5"
            record = store.get_post(PASTED_ID)
            assert (record.check_failures, record.failed_model_version) == (0, None)
            # Closed like any failure of the service: no lease to wait for, nothing of a result.
            assert record.running_check_id is None and not holds_result(record)
    assert machine.calls == 0
    assert client.app.state.service.metrics.snapshot()["check_attempt_failed:busy"] == 4
    done = client.post("/checks", json=PASTED)
    assert done.status_code == 200 and done.json()["from_cache"] is False
    assert check_invariants(store) == []


def test_the_check_of_a_busy_answer_is_read_as_failed_with_its_error(monkeypatch):
    monkeypatch.setattr(check_module, "new_check_id", lambda: "chk_0123456789ab")
    client = make()
    with busy(client):
        refused = client.post("/checks", json=PASTED)
    polled = client.get("/checks/chk_0123456789ab").json()
    assert schema_errors("Check", polled) == []
    assert polled["status"] == "failed" and polled["error"] == refused.json()


def test_a_busy_answer_between_the_models_failures_neither_counts_nor_resets():
    machine = FakeMachine("error")
    client = make(machine=machine)
    store = client.app.state.service.store

    def attempt():
        assert client.post("/checks", json=PASTED).status_code == 503
        return store.get_post(PASTED_ID).check_failures

    assert [attempt(), attempt()] == [1, 2]
    with busy(client):
        assert attempt() == 2
    assert store.get_post(PASTED_ID).failed_model_version == "stub-0"
    # The fourth attempt is the model's third failure: from here on the post is check_failed.
    assert attempt() == 3
    refused = client.post("/checks", json=PASTED)
    assert refused.status_code == 422 and refused.json()["code"] == "check_failed"
    assert machine.calls == 3


def test_a_check_cut_by_t_behind_other_inferences_is_answered_as_cut_by_t():
    machine = FakeMachine()
    client = make(
        # The request waits out T behind the held inference, and the rate limit's count and the
        # registration before that hang nothing: T leaves them room on the emulator too.
        Settings(firebase_project_id="test", external_timeout_s=10.0, public_timeout_s=3.0),
        machine=machine,
    )
    service = client.app.state.service
    with service.checks.pipeline.inference.prediction():
        late = client.post("/checks", json={"url": BUSES})
    assert late.status_code == 503 and late.json()["message"] == "The check ran out of time."
    # Not closed (4.2.1), and counted as T's.
    check_id = service.store.get_post(BUSES_ID).running_check_id
    assert service.store.get_check(check_id).status == "running"
    counts = service.metrics.snapshot()
    assert counts["check_attempt_failed:timeout"] == 1
    assert "check_attempt_failed:busy" not in counts
    assert drained(service.checks.pipeline)
    assert machine.calls == 0, "the prediction ran later, for nobody"
