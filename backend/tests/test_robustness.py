"""4.3.4 of the system design: the failure matrix (table 4.9), concurrency, leases, replays, the 503
handlers.

The dependencies are fakes with a mode each. A test runs on the design's step limits (STEADY: N
2 s, the gate 1 s, T 15 s, with short leases), or on a longer N where a held call must stay in its
step, so a busy machine that stalls a step for a moment cannot fail it. A dependency that does not
answer is held: it waits until the test lets it go, HOLD at most, so a test can tell that an answer
came while it was still held, however slow the store, up to the hold. A test cuts a limit to FAST's
only to wait out such a dependency sooner, and only where no step that answers at once waits under
that limit too.
"""

import logging
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from backend import logs
from backend.adapters.memory_store import MemoryStore
from backend.adapters.store import StoreUnavailable
from backend.main import create_app
from backend.pipeline.interfaces import (
    FactCheckResult,
    GateResult,
    MachineResult,
    ReadPost,
    ReasonItem,
    Unreadable,
    text_hash,
)
from backend.pipeline.pipeline import Pipeline
from backend.service.identity import Identity
from backend.settings import Settings

from .conftest import (
    FakeScheduler,
    FakeVerifier,
    agree,
    auth,
    count_documents,
    make_store,
    schema_errors,
)
from .invariants import check_invariants

BUSES = "https://x.com/sample_city_news/status/1845000000000000000"
# The design's limits, N = 2 s for the reader, the lookup and the model and 1 s for the gate (table
# 4.9), with short leases.
STEADY = Settings(
    firebase_project_id="test",
    external_timeout_s=2.0,
    gate_timeout_s=1.0,
    check_lease_s=0.2,
    task_lease_s=0.5,
)
# Shorter limits, used where one dependency does not answer and nothing else waits under them (or
# where nothing waits at all), so the wait for it ends sooner: HANG and HOLD are far over each.
FAST = replace(STEADY, external_timeout_s=0.25, gate_timeout_s=0.15)
HANG = 1.0  # far over every limit of FAST; a test waits for none of it
SLOW = 0.15  # under a budget of 2 s, long enough for other requests to find the check running
# The most a held call waits for its test to let it go: far over a short limit and the store work
# after it, so an answer that came while the call was still held did not wait for it. The test lets
# it go as soon as it has what it waits for, so a passing test never waits this long.
HOLD = 10.0


class Clock:
    """The service's clock, moved by the test. 12:00 in Kuala Lumpur, so a day later is another
    Malaysian day."""

    def __init__(self):
        self.now = datetime(2026, 10, 12, 4, 0, tzinfo=UTC)

    def __call__(self):
        return self.now

    def advance(self, **delta):
        self.now += timedelta(**delta)


class Mode:
    """A dependency's behaviour: ok, slow, hang, held, error, or an HTTP failure from upstream. A
    held call waits until the test sets `release` (HOLD at most), then sets `came_back`."""

    def __init__(self, mode="ok"):
        self.mode = mode
        self.calls = 0
        self._lock = threading.Lock()
        self.entered = threading.Event()
        self.release = threading.Event()
        self.came_back = threading.Event()

    def act(self, value):
        with self._lock:
            self.calls += 1
        if self.mode == "slow":
            time.sleep(SLOW)
        elif self.mode == "hang":
            time.sleep(HANG)
        elif self.mode == "held":
            self.entered.set()
            self.release.wait(HOLD)
            self.came_back.set()
        elif self.mode == "error":
            raise RuntimeError("boom")
        elif self.mode in ("http_5xx", "http_429"):
            raise RuntimeError(f"upstream answered {self.mode[5:]}")
        return value


class FakeReader(Mode):
    def read(self, url):
        if self.mode == "private":
            raise Unreadable("private")
        return self.act(
            ReadPost(
                "x", "oembed", url, "sample_city_news", "2026-10-12T08:30:00Z", "Buses are free."
            )
        )


class FakeGate(Mode):
    def check(self, text):
        return self.act(GateResult("pass", None))


class FakeFactChecks(Mode):
    def __init__(self, mode="ok", found=None):
        super().__init__(mode)
        self.found = found

    def lookup(self, post):
        return self.act(self.found)


class FakeMachine(Mode):
    def score(self, post, author):
        return self.act(
            MachineResult(
                m=54,
                c=54,
                s=None,
                website_rating=None,
                author=author,
                items=[ReasonItem("content", 4, "Reads like news.")],
                text_sha256=text_hash(post.text),
            )
        )

    def explain_words(self, text, before_batch=None):
        raise NotImplementedError  # no word details


class ManyUsers:
    """tok-user-N is a verified account N; the three conftest users work too."""

    def verify(self, token):
        if token.startswith("tok-user-"):
            n = token.removeprefix("tok-user-")
            return Identity(f"user{n}", f"user{n}@example.com", True, False)
        return FakeVerifier().verify(token)

    def delete_user(self, uid):
        pass


FOUND_FALSE = FactCheckResult(
    found=True,
    applies=True,
    stance="supports",
    claim_hash=text_hash("Buses are free"),
    claim_text="Buses are free",
    rating_text="False",
    mapped_score=10,
    publisher="Sample Fact Desk",
    review_url="https://factdesk.example/checks/buses",
    review_date="2026-10-14",
)


def make(settings=STEADY, store=None, verifier=None, **deps):
    pipeline = Pipeline(
        reader=deps.get("reader") or FakeReader(),
        gate=deps.get("gate") or FakeGate(),
        fact_checks=deps.get("fact_checks") or FakeFactChecks(),
        machine=deps.get("machine") or FakeMachine(),
    )
    app = create_app(
        settings,
        verifier or FakeVerifier(),
        store=store or make_store(),
        pipeline=pipeline,
        scheduler=FakeScheduler(),
        clock=deps.get("clock"),
    )
    client = TestClient(app, raise_server_exceptions=False)
    # In maintenance every public route answers 503, the consent too.
    return (client if settings.maintenance_mode else agree(client)), pipeline


def step_waits(pipeline):
    """The seconds each wait for a step of `pipeline` took, by step (reader, gate, machine,
    fact_checks). A wait for a step holds no store work, so a slow store cannot stretch it."""
    inner, waits = pipeline.budgets.wait, {}

    def wait(step, future, seconds):
        began = time.monotonic()
        try:
            return inner(step, future, seconds)
        finally:
            waits.setdefault(step, []).append(time.monotonic() - began)

    pipeline.budgets.wait = wait
    return waits


SCHED = {"Authorization": "Bearer sched-ok"}


# ------------------------------------------------------------------ table 4.9, the failure matrix


@pytest.mark.parametrize(
    "dependency, mode, page_text, status, expect",
    [
        ("reader", "hang", None, 422, {"reason": "unavailable"}),
        ("reader", "error", None, 422, {"reason": "unavailable"}),
        ("reader", "http_5xx", None, 422, {"reason": "unavailable"}),
        ("reader", "private", None, 422, {"reason": "private"}),
        ("reader", "private", "Text the page shows.", 422, {"reason": "private"}),
        ("reader", "hang", "Text the page shows.", 200, {"read_via": "page_text"}),
        ("reader", "http_429", "Text the page shows.", 200, {"read_via": "page_text"}),
        # A gate that fails or runs over gives no result: never a pass (table 4.9).
        ("gate", "hang", None, 503, {"code": "service_unavailable", "retry_after": 5}),
        ("gate", "error", None, 503, {"code": "service_unavailable", "retry_after": 5}),
        ("fact_checks", "hang", None, 200, {"searched": False}),
        ("fact_checks", "http_429", None, 200, {"searched": False}),
        ("fact_checks", "error", None, 200, {"searched": False}),
        ("machine", "hang", None, 503, {"code": "service_unavailable"}),
        ("machine", "error", None, 503, {"code": "service_unavailable"}),
    ],
)
def test_a_failing_dependency_degrades_as_table_4_9_says(
    dependency, mode, page_text, status, expect
):
    fakes = {
        "reader": FakeReader(),
        "gate": FakeGate(),
        "fact_checks": FakeFactChecks(),
        "machine": FakeMachine(),
    }
    # A hung dependency is held until the answer has come, so no store's speed can make the
    # answer look as if it had waited for it.
    hung = fakes[dependency]
    hung.mode = "held" if mode == "hang" else mode
    # A row cuts a limit only to wait out a held call sooner, and only where no step that answers
    # at once waits under it too. The reader, the lookup and the model share N, so a held lookup
    # or model, or a held reader whose page text is then checked, waits out the design's N.
    limits = STEADY
    if mode == "hang" and dependency == "gate":
        limits = replace(STEADY, gate_timeout_s=FAST.gate_timeout_s)
    elif mode == "hang" and dependency == "reader" and not page_text:
        limits = replace(STEADY, external_timeout_s=FAST.external_timeout_s)
    client, pipeline = make(limits, **fakes)
    waits = step_waits(pipeline)
    body = {"url": BUSES}
    if page_text:
        body["page_text"] = page_text
    try:
        response = client.post("/checks", json=body)
        held = not hung.came_back.is_set()
    finally:
        hung.release.set()
    assert response.status_code == status, response.text
    # The failing dependency was waited for once: it is not tried again.
    assert len(waits[dependency]) == 1, waits
    if mode == "hang":
        assert held, "the answer waited for the dependency"
        # The wait itself holds no store work, so it is held to the dependency's own limit.
        own = limits.gate_timeout_s if dependency == "gate" else limits.external_timeout_s
        assert waits[dependency][0] < own + 0.5, "the wait was not cut at the dependency's limit"
    data = response.json()
    if status != 200:
        assert schema_errors("Error", data) == []
        for key, value in expect.items():
            assert data[key] == value
        assert data["code"] != "invalid_request" and status != 500
        return
    result = data["result"]
    assert schema_errors("Result", result) == []
    # Reasons have no degradation of their own (4.1.5): a scored post always has them.
    assert "reasons_status" not in result
    reasons = result["reasons"]
    total = reasons["baseline"] + sum(i["effect"] for i in reasons["items"])
    assert total == result["score"]["blended_index"]
    if "read_via" in expect:
        assert result["post"]["read_via"] == expect["read_via"]
        assert result["machine"]["s"] is None
    if "searched" in expect:
        fc = result["fact_check"]
        assert fc["searched"] is False and fc["last_searched_at"] is None
        assert fc["next_recheck_at"] is not None and result["score"]["basis"] == "blended"


def test_degraded_and_failed_checks_are_counted_for_the_logs():
    # The lookup is held past the design's N, the only limit it misses.
    facts = FakeFactChecks("held")
    client, _ = make(fact_checks=facts)
    try:
        client.post("/checks", json={"url": BUSES})
    finally:
        facts.release.set()
    counts = client.app.state.service.metrics.snapshot()
    assert counts["degraded_check:searched_false"] == 1
    assert counts["external_failure:timeout"] == 1
    client, _ = make(gate=FakeGate("error"))
    client.post("/checks", json={"url": BUSES})
    assert client.app.state.service.metrics.snapshot()["check_attempt_failed:error"] == 1


def test_the_store_never_degrades_it_answers_503_and_retry_after_1():
    class FlakyStore(MemoryStore):
        failures = 1

        def get_post(self, post_id):
            if self.failures:
                self.failures -= 1
                raise StoreUnavailable("unavailable")
            return super().get_post(post_id)

    client, _ = make(store=FlakyStore())
    first = client.post("/checks", json={"url": BUSES})
    assert first.status_code == 503 and first.headers["Retry-After"] == "1"
    assert first.json() == {
        "code": "service_unavailable",
        "message": "The store did not answer.",
        "reason": None,
        "retry_after": 1,
    }
    assert client.post("/checks", json={"url": BUSES}).status_code == 200


def test_anything_a_route_throws_is_503_never_500():
    client, _ = make()
    service = client.app.state.service
    # Nothing is written while a check runs (4.1.3), so the fault is put in a step of the run.
    service.checks._author = lambda handle: 1 / 0
    response = client.post("/checks", json={"url": BUSES})
    assert response.status_code == 503
    assert schema_errors("Error", response.json()) == []
    assert response.json()["retry_after"] == STEADY.service_retry_after_s
    assert client.app.state.service.metrics.snapshot()["unhandled_error"] == 1


def test_the_503_of_an_unhandled_exception_can_be_read_by_a_browser_client(caplog):
    """It carries the CORS headers of every other answer, for a listed origin alone, and the
    exception is logged and counted once."""
    origin = "https://crowdtrust.web.app"
    client, _ = make(Settings(firebase_project_id="test", allowed_origins=[origin]))
    client.app.state.service.checks._author = lambda handle: 1 / 0
    caplog.set_level(logging.INFO, logger=logs.LOGGER)
    response = client.post("/checks", json={"url": BUSES}, headers={"Origin": origin})
    assert response.status_code == 503 and schema_errors("Error", response.json()) == []
    assert response.json()["message"] == "Something went wrong."
    assert response.headers["Retry-After"] == str(response.json()["retry_after"])
    assert response.headers["access-control-allow-origin"] == origin
    exposed = response.headers["access-control-expose-headers"]
    assert {h.strip() for h in exposed.split(",")} == {"Location", "Retry-After"}
    raised = [r for r in caplog.records if r.exc_info]
    assert [(r.getMessage(), r.exc_info[0]) for r in raised] == [
        ("unhandled error", ZeroDivisionError)
    ]
    events = [r.getMessage() for r in caplog.records if '"unhandled_error"' in r.getMessage()]
    assert len(events) == 1 and '"ZeroDivisionError"' in events[0]
    assert client.app.state.service.metrics.snapshot()["unhandled_error"] == 1
    elsewhere = client.post(
        "/checks",
        json={"url": BUSES.replace("1845", "1846")},
        headers={"Origin": "https://elsewhere.example"},
    )
    assert elsewhere.status_code == 503
    assert "access-control-allow-origin" not in elsewhere.headers


def test_an_exception_of_a_route_goes_no_further_than_its_503():
    """Nothing is raised to the server, which would log the same exception again."""
    client, _ = make()
    client.app.state.service.checks._author = lambda handle: 1 / 0
    with TestClient(client.app) as strict:  # raises what reaches the server
        assert strict.post("/checks", json={"url": BUSES}).status_code == 503


# ------------------------------------------------------------------ 4.2.2, concurrency and leases


def test_twenty_concurrent_checks_of_one_post_run_the_pipeline_once():
    machine = FakeMachine("slow")
    # T far above the design's: on the emulator a rate-limit count or a registration the twenty
    # contend for can be aborted and run again after pauses, and the request that registers must
    # not pass T before its run, or it would leave the check running and nothing would run it.
    client, pipeline = make(
        Settings(firebase_project_id="test", external_timeout_s=2.0, public_timeout_s=60.0),
        machine=machine,
    )
    with ThreadPoolExecutor(max_workers=20) as pool:
        responses = list(pool.map(lambda _: client.post("/checks", json={"url": BUSES}), range(20)))
    statuses = sorted(r.status_code for r in responses)
    # Table 4.9: a transaction the store could not commit in five attempts (4.2.2) is a 503 with
    # Retry-After 1. The memory store commits every one, so there none may come. On the emulator
    # the twenty contend for the one rate-limit count of their address and for the post, and
    # some may be refused, as votes may be in the fifty votes below.
    refusing = os.environ.get("CROWDTRUST_TEST_STORE") == "firestore"
    assert set(statuses) <= ({200, 202, 503} if refusing else {200, 202}), statuses
    assert machine.calls == 1
    for response in responses:
        if response.status_code == 202:
            body = response.json()
            assert (
                body["status"] == "running"
                and response.headers["Location"] == f"/checks/{body['check_id']}"
            )
            assert response.headers["Retry-After"] == "1"
        elif response.status_code == 503:
            assert response.json() == {
                "code": "service_unavailable",
                "message": "The store did not answer.",
                "reason": None,
                "retry_after": 1,
            }
            assert response.headers["Retry-After"] == "1"
    # A result answered from the store has no check document to poll; the one that ran has. Only a
    # store that refuses can leave none: when the run's own close was refused, it answered 503.
    ran = next((r for r in responses if r.status_code == 200 and not r.json()["from_cache"]), None)
    if ran is None:
        assert refusing and 503 in statuses, "no request was answered from the run"
    else:
        polled = client.get(f"/checks/{ran.json()['check_id']}")
        assert polled.json()["status"] == "done"
    assert count_documents(client.app.state.service.store, "posts") == 1
    assert check_invariants(client.app.state.service.store) == []


class HeldFactChecks(FakeFactChecks):
    """The first lookup waits until the test lets it go, HOLD at most; later ones answer at once.
    A check held here holds no place of inference (4.2.4), so another check can score meanwhile."""

    def __init__(self):
        super().__init__("ok")
        self.entered = threading.Event()
        self.release = threading.Event()

    def lookup(self, post):
        first = not self.entered.is_set()
        self.entered.set()
        if first:
            self.release.wait(HOLD)
        return super().lookup(post)


def test_a_check_whose_lease_expired_is_taken_over():
    """The first check is held inside its fact-check lookup until the lease has run out and
    another request has taken the check over, so no store's speed decides the order. (Held in its
    prediction, it would keep the one place of inference, 4.2.4, and the second could not score.)
    The lease runs on the clock the test moves, so a slow store cannot end it early."""
    facts, clock = HeldFactChecks(), Clock()
    machine = FakeMachine()
    # A lease other than the default, so a lease that ignores the setting fails. The lookup's
    # limit outlasts the hold (T, 15 s from the request's start, caps it, still above HOLD), so the
    # first stays in its lookup until the test lets it go.
    settings = Settings(firebase_project_id="test", external_timeout_s=2 * HOLD, check_lease_s=30.0)
    lease = settings.check_lease_s
    client, _ = make(settings, machine=machine, fact_checks=facts, clock=clock)
    first = {}

    def run_first():
        first["response"] = client.post("/checks", json={"url": BUSES})

    thread = threading.Thread(target=run_first)
    thread.start()
    try:
        assert facts.entered.wait(HOLD)
        assert client.post("/checks", json={"url": BUSES}).status_code == 202
        clock.advance(seconds=lease)
        second = client.post("/checks", json={"url": BUSES})
        store = client.app.state.service.store
        post_id = second.json()["post_id"]
        stored, history = store.get_post(post_id), store.entries_of(post_id)
    finally:
        facts.release.set()
        thread.join()
    assert second.status_code == 200 and first["response"].status_code == 200
    assert machine.calls == 2
    assert client.app.state.service.metrics.snapshot()["lease_taken_over:check"] == 1
    # 4.2.2: the late close found the post pointing to the second check and wrote nothing; it
    # answers with the stored result, and the history has one first_check entry.
    late = first["response"].json()
    assert late["from_cache"] is True and late["result"] == second.json()["result"]
    assert store.get_post(post_id) == stored and store.entries_of(post_id) == history
    assert [e.cause for e in history] == ["first_check"]
    assert check_invariants(store, check_lease_s=lease) == []


def test_fifty_concurrent_votes_count_once_each_and_score_like_a_sequential_run():
    """4.2.6 (1): after 50 simultaneous votes the vote count equals the number of successful
    responses and the score equals a sequential run over the same votes (I1, I2). A vote the
    store could not commit in five attempts (4.2.2) is a 503 with retry_after, neither lost nor
    doubled; the memory store serialises them all, the emulator may refuse a few.
    """

    def voted(choices, concurrent):
        client, _ = make(verifier=ManyUsers())
        agree(client, [f"tok-user-{n}" for _, n in choices])
        post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]

        def cast(choice_n):
            choice, n = choice_n
            return client.post(
                f"/posts/{post_id}/vote", json={"vote": choice}, headers=auth(f"tok-user-{n}")
            )

        if concurrent:
            with ThreadPoolExecutor(max_workers=50) as pool:
                responses = list(pool.map(cast, choices))
        else:
            responses = [cast(c) for c in choices]
        landed = []
        for choice_n, response in zip(choices, responses, strict=True):
            if response.status_code == 200:
                landed.append(choice_n)
                continue
            assert response.status_code == 503, response.text
            assert response.json()["code"] == "service_unavailable"
            assert float(response.headers["Retry-After"]) >= 1
        print(f"{len(landed)} of {len(choices)} votes landed")
        store = client.app.state.service.store
        assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []
        viewer = auth(f"tok-user-{landed[0][1]}")
        return landed, client.get(f"/posts/{post_id}", headers=viewer).json()

    choices = [("real" if n % 2 else "fake", n) for n in range(50)]
    landed, parallel = voted(choices, concurrent=True)
    assert landed, "no vote landed"
    _, sequential = voted(landed, concurrent=False)
    counted = (parallel["crowd"]["real_votes"], parallel["crowd"]["fake_votes"])
    assert counted == (sum(c == "real" for c, _ in landed), sum(c == "fake" for c, _ in landed))
    assert parallel["score"]["trust_index"] == sequential["score"]["trust_index"]
    assert parallel["crowd"]["n_eff"] == sequential["crowd"]["n_eff"]


def test_a_deletion_racing_other_votes_on_the_same_post_leaves_the_right_totals():
    """4.1.7, 4.2.6: while a deleted account's vote on an open post is taken out of its totals,
    twenty other accounts vote on the same post. Each transaction reads the post before it
    writes it, so neither undoes the other: the totals are the votes left, each counted once. A
    request the store could not commit is a 503, and the deletion is sent again, as the client
    does."""
    client, _ = make(verifier=ManyUsers())
    voters = [f"tok-user-{n}" for n in range(20)]
    agree(client, voters)
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    url = f"/posts/{post_id}/vote"
    assert client.post(url, json={"vote": "real"}, headers=auth("tok-alice")).status_code == 200

    def deleted():
        for _ in range(5):
            response = client.delete("/me", headers=auth("tok-alice"))
            if response.status_code != 503:
                break
        return response

    def cast(n):
        choice = "real" if n % 2 else "fake"
        return client.post(url, json={"vote": choice}, headers=auth(voters[n]))

    with ThreadPoolExecutor(max_workers=21) as pool:
        deletion = pool.submit(deleted)
        responses = list(pool.map(cast, range(len(voters))))
        assert deletion.result().status_code == 204
    assert all(r.status_code in (200, 503) for r in responses)
    store = client.app.state.service.store
    votes = store.votes_of_post(post_id)
    assert len(votes) == sum(r.status_code == 200 for r in responses)
    assert store.get_vote(post_id, "alice") is None
    record = store.get_post(post_id)
    for choice in ("real", "fake"):
        mine = [v for v in votes if v.choice == choice]
        assert getattr(record, f"{choice}_votes") == len(mine)
        assert getattr(record, f"{choice}_weight") == sum(v.weight for v in mine)
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


def test_replaying_a_request_leaves_the_store_as_it_was():
    client, pipeline = make()
    first = client.post("/checks", json={"url": BUSES}).json()
    again = client.post("/checks", json={"url": BUSES}).json()
    assert again["from_cache"] is True and again["post_id"] == first["post_id"]
    assert pipeline.machine.calls == 1
    store = client.app.state.service.store
    assert count_documents(store, "posts") == 1
    url = f"/posts/{first['post_id']}/vote"
    assert client.post(url, json={"vote": "real"}, headers=auth("tok-alice")).status_code == 200
    assert client.post(url, json={"vote": "real"}, headers=auth("tok-alice")).status_code == 409
    assert len(store.votes_of_post(first["post_id"])) == 1


# ------------------------------------------------------------------ health, maintenance, the
# internal routes


def test_health_answers_without_sign_in_and_validates():
    client, _ = make()
    response = client.get("/health")
    assert response.status_code == 200
    assert schema_errors("Health", response.json()) == []
    assert response.json()["status"] == "ok" and response.json()["model_loaded"] is True


def test_health_is_503_with_the_error_schema_until_the_model_is_loaded():
    """4.1.9: the startup probe gets 200 only once the model is loaded."""

    class Loading(FakeMachine):
        loaded = False

        def ready(self):
            return self.loaded

    machine = Loading()
    client, _ = make(machine=machine)
    response = client.get("/health")
    assert response.status_code == 503 and schema_errors("Error", response.json()) == []
    assert response.json()["code"] == "service_unavailable"
    assert response.headers["Retry-After"] == str(response.json()["retry_after"])
    machine.loaded = True
    assert client.get("/health").status_code == 200
    assert client.get("/health").json()["model_loaded"] is True


def test_maintenance_mode_holds_every_route_at_503_but_health_and_the_preflight():
    """4.2.5: the public and the internal routes alike, or "no writes" would not hold."""
    origin = "https://crowdtrust.web.app"
    settings = Settings(firebase_project_id="test", maintenance_mode=True, allowed_origins=[origin])
    client, _ = make(settings)
    held = client.post("/checks", json={"url": BUSES}, headers={"Origin": origin})
    assert held.status_code == 503 and held.headers["Retry-After"] == "300"
    assert held.json()["code"] == "service_unavailable" and held.json()["retry_after"] == 300
    assert schema_errors("Error", held.json()) == []
    # The browser can read the 503: it carries the CORS header.
    assert held.headers["access-control-allow-origin"] == origin
    for path in ("/internal/recheck", "/internal/chain/batch", "/internal/chain/daily"):
        run = client.post(path, headers=SCHED)
        assert run.status_code == 503 and run.json()["retry_after"] == 300, path
    assert client.get("/me", headers=auth("tok-alice")).status_code == 503
    health = client.get("/health")
    assert health.status_code == 200 and health.json()["status"] == "maintenance"
    preflight = client.options(
        "/checks", headers={"Origin": origin, "Access-Control-Request-Method": "POST"}
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == origin


def test_internal_routes_take_only_the_schedulers_token():
    client, _ = make()
    assert client.post("/internal/recheck").status_code == 401
    assert client.post("/internal/recheck", headers=auth("tok-alice")).status_code == 401
    for path in ("/internal/recheck", "/internal/chain/batch", "/internal/chain/daily"):
        response = client.post(path, headers=SCHED)
        assert response.status_code == 200, path
        assert schema_errors("RunSummary", response.json()) == []


def test_the_recheck_searches_again_what_was_not_searched_and_applies_a_verdict():
    # The first lookup is held past the design's N; the recheck's then answers at once under it.
    facts, clock = FakeFactChecks("held"), Clock()
    client, _ = make(fact_checks=facts, clock=clock)
    try:
        post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    finally:
        facts.release.set()
    assert client.get(f"/posts/{post_id}").json()["fact_check"]["searched"] is False
    facts.mode, facts.found = "ok", FOUND_FALSE
    # Table 4.9: a failed lookup is tried again the next day, not at the run of the same day.
    assert client.post("/internal/recheck", headers=SCHED).json()["processed"] == 0
    assert facts.calls == 1
    clock.advance(days=1)
    summary = client.post("/internal/recheck", headers=SCHED).json()
    assert (summary["processed"], summary["failed"]) == (1, 0)
    # Table 4.10: the run reached every due post, so none is left.
    assert summary["due_left"] == 0
    result = client.get(f"/posts/{post_id}").json()
    assert result["fact_check"]["searched"] is True and result["fact_check"]["applies"] is True
    assert result["score"]["trust_index"] == 10 and result["score"]["basis"] == "fact_check"
    entries = client.get(f"/posts/{post_id}/history").json()["entries"]
    assert [e["cause"] for e in entries] == ["fact_check", "first_check"]
    assert client.post("/internal/recheck", headers=SCHED).json()["processed"] == 0


def test_a_recheck_run_stops_after_five_failures_in_a_row_and_counts_the_rest():
    # Seven posts whose lookup failed at the first check: not searched, so all due the next day.
    facts, clock = FakeFactChecks("error"), Clock()
    settings = replace(STEADY, recheck_batch=200)
    client, _ = make(settings, fact_checks=facts, clock=clock)
    for n in range(7):
        client.post("/checks", json={"text": f"Claim number {n}."})
    clock.advance(days=1)
    before = facts.calls
    summary = client.post("/internal/recheck", headers=SCHED).json()
    assert summary["processed"] == 0 and summary["failed"] == 7
    assert facts.calls - before == 5
    # Table 4.10: the five whose lookup failed are due tomorrow; the two not reached are left.
    assert summary["due_left"] == 2
    # Table 4.9: the five that failed are due the next day; the two not reached are still due, and
    # the next run of the same day takes only them.
    summary = client.post("/internal/recheck", headers=SCHED).json()
    assert (summary["processed"], summary["failed"]) == (0, 2)
    assert facts.calls - before == 7
    # Nothing is due any more today: a failing API is not called again by the same day's runs.
    summary = client.post("/internal/recheck", headers=SCHED).json()
    assert (summary["processed"], summary["failed"]) == (0, 0)
    assert facts.calls - before == 7
    clock.advance(days=1)
    facts.mode = "ok"
    summary = client.post("/internal/recheck", headers=SCHED).json()
    assert (summary["processed"], summary["failed"]) == (7, 0)


def test_a_recheck_that_fails_keeps_what_the_last_lookup_found_and_is_due_the_next_day():
    """Table 4.9: a lookup that fails during a recheck leaves the post as the last lookup left it
    (searched, with the time of that lookup) and moves only its next recheck to the next day."""
    facts, clock = FakeFactChecks(), Clock()
    client, _ = make(fact_checks=facts, clock=clock)
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    searched = client.get(f"/posts/{post_id}").json()
    assert searched["fact_check"]["searched"] is True
    history = client.get(f"/posts/{post_id}/history").json()
    clock.advance(days=1)
    facts.mode = "error"
    summary = client.post("/internal/recheck", headers=SCHED).json()
    assert (summary["processed"], summary["failed"]) == (0, 1)
    after = client.get(f"/posts/{post_id}").json()
    assert after["fact_check"]["searched"] is True
    assert after["fact_check"]["last_searched_at"] == searched["fact_check"]["last_searched_at"]
    assert after["fact_check"]["next_recheck_at"] == "2026-10-14T04:00:00Z"
    assert after["score"]["trust_index"] == searched["score"]["trust_index"]
    assert client.get(f"/posts/{post_id}/history").json() == history
    calls = facts.calls
    # Two hours later, the same day: nothing is due, and the API is not called.
    clock.advance(hours=2)
    assert client.post("/internal/recheck", headers=SCHED).json()["failed"] == 0
    assert facts.calls == calls
    clock.advance(days=1)
    facts.mode = "ok"
    assert client.post("/internal/recheck", headers=SCHED).json()["processed"] == 1


def test_a_post_scored_from_the_page_text_is_not_listed_as_needing_votes():
    """4.1.3: text taken from the page, like pasted text, may hold a third party's personal data;
    only a post read from X is listed."""
    # X fails at once, so the page text is checked under the design's limits.
    client, _ = make(reader=FakeReader("http_5xx"))
    body = {"url": BUSES, "page_text": "Text the page shows."}
    result = client.post("/checks", json=body).json()["result"]
    assert result["post"]["read_via"] == "page_text" and result["score"]["band"] == "uncertain"
    assert client.get("/needs-votes", headers=auth("tok-alice")).json()["posts"] == []


class SlowLookups(FakeFactChecks):
    """Each lookup moves the service's clock by `minutes`, as a slow fact-check API would."""

    def __init__(self, clock, minutes):
        super().__init__("error")
        self.clock, self.minutes = clock, minutes

    def lookup(self, post):
        if self.mode == "ok":
            self.clock.advance(minutes=self.minutes)
        return super().lookup(post)


def test_a_recheck_run_stops_after_ten_minutes_and_the_next_run_takes_the_rest():
    """4.2.3: a run takes posts for 10 minutes at most; the rest wait for the next run, counted
    as left, as the posts over K are."""
    clock = Clock()
    facts = SlowLookups(clock, minutes=6)
    # The job's lease outlasts the run, as the scheduler's 15 minutes outlast the recheck's 10
    # (4.2.3); each post's transaction checks it (C.7).
    settings = replace(STEADY, task_lease_s=900.0)
    client, _ = make(settings, fact_checks=facts, clock=clock)
    assert client.app.state.service.settings.recheck_max_seconds == 600
    for n in range(4):
        client.post("/checks", json={"text": f"Claim number {n}."})
    clock.advance(days=1)
    facts.mode = "ok"
    before = facts.calls
    # Six minutes after the first post, twelve after the second: the run stops there.
    summary = client.post("/internal/recheck", headers=SCHED).json()
    assert (summary["processed"], summary["failed"], summary["due_left"]) == (2, 2, 2)
    assert facts.calls - before == 2
    summary = client.post("/internal/recheck", headers=SCHED).json()
    assert (summary["processed"], summary["failed"], summary["due_left"]) == (2, 0, 0)
    assert client.post("/internal/recheck", headers=SCHED).json()["processed"] == 0


def test_more_due_posts_than_a_run_takes_are_counted_up_to_k_plus_one():
    """Table 4.10's recheck backlog: "more than K" must be able to show, so with K = 2 and six
    posts due, the two the run took leave four, read as K + 1 = 3; the next run leaves two."""
    facts, clock = FakeFactChecks("error"), Clock()
    client, _ = make(replace(STEADY, recheck_batch=2), fact_checks=facts, clock=clock)
    for n in range(6):
        client.post("/checks", json={"text": f"Claim number {n}."})
    clock.advance(days=1)
    facts.mode = "ok"
    summary = client.post("/internal/recheck", headers=SCHED).json()
    assert (summary["processed"], summary["due_left"]) == (2, 3)
    summary = client.post("/internal/recheck", headers=SCHED).json()
    assert (summary["processed"], summary["due_left"]) == (2, 2)
    # Two due and K = 2: the run took both, and a read finds nothing left.
    summary = client.post("/internal/recheck", headers=SCHED).json()
    assert (summary["processed"], summary["due_left"]) == (2, 0)


class OrderedLookups(FakeFactChecks):
    """Records the text of each post it is asked to look up, in the order asked."""

    def __init__(self, mode="ok"):
        super().__init__(mode)
        self.order: list[str] = []

    def lookup(self, post):
        self.order.append(post.text)
        return super().lookup(post)


def test_a_recheck_run_takes_the_posts_in_the_order_they_fell_due():
    """UC-09: a run takes the K posts due longest first; the rest stay due for the next run.
    Post A is checked first but rechecked once, which moves it to the next day, so it falls due
    after B and C: the order of `recheck_due` is not the order the posts were made."""
    facts, clock, store = OrderedLookups("error"), Clock(), make_store()
    one, _ = make(replace(STEADY, recheck_batch=1), store=store, fact_checks=facts, clock=clock)
    for text in ("Claim A.", "Claim B.", "Claim C."):
        # Each first lookup fails, so each post is due the day after its check (table 4.9).
        assert one.post("/checks", json={"text": text}).status_code == 200
        clock.advance(days=1)
    facts.mode = "ok"
    # Day 4, a run of one: A, due since day 2, is the oldest; its recheck makes it due on day 5.
    assert one.post("/internal/recheck", headers=SCHED).json()["processed"] == 1
    assert facts.order[-1] == "Claim A."
    clock.advance(days=1)
    facts.order.clear()
    # Day 5: B is due since day 3, C since day 4, A since day 5; a run of two takes B then C.
    client, _ = make(replace(STEADY, recheck_batch=2), store=store, fact_checks=facts, clock=clock)
    summary = client.post("/internal/recheck", headers=SCHED).json()
    assert summary["processed"] == 2 and summary["due_left"] == 1
    assert facts.order == ["Claim B.", "Claim C."]
    # A is still due, and the next run of the same day takes it.
    assert client.post("/internal/recheck", headers=SCHED).json()["processed"] == 1
    assert facts.order == ["Claim B.", "Claim C.", "Claim A."]


def test_a_second_run_of_a_job_while_one_holds_the_lease_is_409():
    facts, clock = FakeFactChecks("error"), Clock()  # the lookup fails: due the next day
    # The job's lease is the design's, on the clock the test moves; the lookup's limit outlasts
    # the hold, so the run that claims the lease keeps it until the test lets its lookup go.
    client, _ = make(
        Settings(firebase_project_id="test", external_timeout_s=2 * HOLD),
        fact_checks=facts,
        clock=clock,
    )
    client.post("/checks", json={"url": BUSES})
    clock.advance(days=1)
    # Two triggers at once. The run that claims the lease is held in its lookup until the other
    # has answered, so the other's claim finds the lease held however late the store commits it
    # (on the emulator, after aborts and pauses).
    facts.mode = "held"
    with ThreadPoolExecutor(max_workers=2) as pool:
        runs = [pool.submit(client.post, "/internal/recheck", headers=SCHED) for _ in range(2)]
        try:
            answered, _ = wait(runs, timeout=HOLD, return_when=FIRST_COMPLETED)
            refused = [run.result() for run in answered]
        finally:
            facts.release.set()
        responses = [run.result() for run in runs]
    assert [r.status_code for r in refused] == [409], "no trigger was refused while a run held it"
    assert refused[0].json()["code"] == "already_running"
    assert sorted(r.status_code for r in responses) == [200, 409]
