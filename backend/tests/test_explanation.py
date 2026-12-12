"""GET /posts/{post_id}/explanation, which words mattered (B.6, B.11, B.12, table 4.9): the saved
one at once, `unavailable` without computing, one at a time per instance, within T, and nothing
written on a failure."""

import threading
import time
from dataclasses import replace

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.pipeline.interfaces import (
    MachineResult,
    ReasonItem,
    WordExplanation,
    WordWeight,
    text_hash,
)
from backend.pipeline.pipeline import Pipeline
from backend.settings import Settings

from .conftest import (
    FakeScheduler,
    FakeVerifier,
    ReadingStub,
    agree,
    auth,
    make_store,
    schema_errors,
    still_clock,
)

BUSES = "https://x.com/sample_city_news/status/1845000000000000000"
WORDS = [
    WordWeight("council", "real", 1.0),
    WordWeight("confirmed", "real", 0.76),
    WordWeight("free", "fake", 0.32),
]
# How long a held module waits for `release` before it returns on its own.
HELD_S = 10.0
# The most the instance's explain may take when it must end at a cut T (0.2 s here) or refuse at
# once; a wait that ran to N (2 s), to a held module's end or for another explanation takes longer.
# Only explain is timed: the rate limit's count and the read of the post come before it and are
# store work, which a slow store can stretch.
ENDS_WITHIN = 1.0


class Explainer:
    """Scores 54 and explains with `words`, or does what `mode` says: none (no word details),
    error, slow (batches of `batch_s` seconds until `before_batch` stops it), hold (waits for
    `release`, at most HELD_S), or a result with another `sha256` or `model_version`."""

    def __init__(self, mode="ok", words=WORDS, sha256=None, model_version="stub-0", batch_s=0.05):
        self.mode, self.words, self.sha256, self.model_version = mode, words, sha256, model_version
        self.batch_s = batch_s
        self.calls = 0
        self.started = threading.Event()
        self.release = threading.Event()

    def score(self, post, author):
        return MachineResult(
            m=54,
            c=54,
            s=None,
            website_rating=None,
            author=author,
            items=[ReasonItem("content", 4, "Reads like news.")],
            text_sha256=text_hash(post.text),
        )

    def explain_words(self, text, before_batch=None):
        self.calls += 1
        if self.mode == "none":
            raise NotImplementedError
        if self.mode == "error":
            raise RuntimeError("boom")
        if self.mode == "hold":
            self.started.set()
            self.release.wait(HELD_S)
        if self.mode == "slow":
            while True:
                before_batch()
                time.sleep(self.batch_s)
        before_batch()
        return WordExplanation(
            words=list(self.words),
            model_version=self.model_version,
            text_sha256=self.sha256 or text_hash(text),
        )


def make(machine, **settings):
    app = create_app(
        Settings(firebase_project_id="test", **settings),
        FakeVerifier(),
        store=make_store(),
        pipeline=Pipeline(reader=ReadingStub(), machine=machine),
        scheduler=FakeScheduler(),
        clock=still_clock(),
    )
    return TestClient(app, raise_server_exceptions=False)


def scored(client):
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    return post_id, f"/posts/{post_id}/explanation"


def explanations_limited_to(client, seconds):
    """T for the explanations from here on (B.11). The check that scored the post hangs nothing,
    so it ran under the design's T: under a short one its store work alone can pass T on the
    emulator."""
    pipeline = client.app.state.service.explanations.pipeline
    pipeline.settings = replace(pipeline.settings, public_timeout_s=seconds)


def explain_times(client):
    """The seconds each call to the instance's explain took, kept as each call ends. explain does
    no store work: the post is read before it and saved after it."""
    pipeline = client.app.state.service.explanations.pipeline
    inner, times = pipeline.explain, []

    def explain(text):
        began = time.monotonic()
        try:
            return inner(text)
        finally:
            times.append(time.monotonic() - began)

    pipeline.explain = explain
    return times


def route_times(client):
    """The seconds each explanation took, less the time its post reads took, kept as each one
    ends: its own time, without store work. On the busy path nothing is saved, so the reads are
    all the store work in it."""
    explanations = client.app.state.service.explanations
    read, answer, times, reading = explanations.posts.existing, explanations.explanation, [], {}

    def existing(post_id):
        began = time.monotonic()
        try:
            return read(post_id)
        finally:
            ident = threading.get_ident()
            reading[ident] = reading.get(ident, 0.0) + time.monotonic() - began

    def explanation(post_id):
        began = time.monotonic()
        try:
            return answer(post_id)
        finally:
            store = reading.pop(threading.get_ident(), 0.0)
            times.append(time.monotonic() - began - store)

    explanations.posts.existing = existing
    explanations.explanation = explanation
    return times


def stored(client, post_id):
    return client.app.state.service.store.get_post(post_id)


def test_the_first_ask_computes_saves_and_returns_the_words_and_the_next_reads_them():
    machine = Explainer()
    client = make(machine)
    post_id, url = scored(client)
    first = client.get(url)
    assert first.status_code == 200 and schema_errors("Explanation", first.json()) == []
    record = stored(client, post_id)
    assert first.json() == {
        "status": "ready",
        "words": [
            {"word": "council", "direction": "real", "weight": 1.0},
            {"word": "confirmed", "direction": "real", "weight": 0.76},
            {"word": "free", "direction": "fake", "weight": 0.32},
        ],
        "model_version": "stub-0",
        "text_sha256": record.text_sha256,
    }
    # C.1: saved with the words, the model version, the text's hash and the time it was computed.
    saved = record.word_explanation
    assert set(saved) == {"words", "model_version", "text_sha256", "computed_at"}
    assert saved["words"] == first.json()["words"]
    assert client.get(url).json() == first.json()
    assert machine.calls == 1
    # The explanation is not part of the result and changes nothing in it (4.1.4).
    result = client.get(f"/posts/{post_id}").json()
    assert "word_explanation" not in result and result["score"]["trust_index"] == 54
    assert len(client.get(f"/posts/{post_id}/history").json()["entries"]) == 1


def test_a_saved_explanation_is_returned_without_calling_the_model_even_after_a_new_model():
    machine = Explainer()
    client = make(machine)
    post_id, url = scored(client)
    saved = client.get(url).json()
    explanations = client.app.state.service.explanations
    explanations.settings = replace(explanations.settings, model_version="other-1")
    assert client.get(url).json() == saved and machine.calls == 1


def test_a_post_scored_by_another_model_version_is_unavailable_and_nothing_is_computed():
    machine = Explainer()
    client = make(machine, model_version="model-2")
    post_id, url = scored(client)
    store = client.app.state.service.store
    record = store.get_post(post_id)
    record.score = {**record.score, "model_version": "model-1"}
    store.put_post(record)
    answer = client.get(url)
    assert answer.status_code == 200 and schema_errors("Explanation", answer.json()) == []
    assert answer.json() == {
        "status": "unavailable",
        "words": [],
        "model_version": "model-1",
        "text_sha256": record.text_sha256,
    }
    assert machine.calls == 0 and stored(client, post_id).word_explanation is None
    assert client.app.state.service.metrics.counts["degraded_explanation:model_version"] == 1


def test_a_model_without_word_details_is_unavailable_and_nothing_is_written():
    client = make(Explainer("none"))
    post_id, url = scored(client)
    answer = client.get(url)
    assert answer.status_code == 200 and answer.json()["status"] == "unavailable"
    assert answer.json()["words"] == []
    assert stored(client, post_id).word_explanation is None
    assert client.app.state.service.metrics.counts["degraded_explanation:no_word_details"] == 1


def busy(response):
    body = response.json()
    return (
        response.status_code == 503
        and body["code"] == "service_unavailable"
        and body["retry_after"] >= 1
        and response.headers["Retry-After"] == str(body["retry_after"])
        and schema_errors("Error", body) == []
    )


def test_a_failing_model_is_503_with_retry_after_and_nothing_is_written():
    client = make(Explainer("error"))
    post_id, url = scored(client)
    assert busy(client.get(url))
    assert stored(client, post_id).word_explanation is None
    assert client.app.state.service.metrics.counts["explanation_failed:error"] == 1


def test_an_explanation_over_the_time_limit_stops_and_is_503_with_nothing_written():
    machine = Explainer("slow")
    client = make(machine)
    post_id, url = scored(client)
    explanations_limited_to(client, 0.2)
    took = explain_times(client)
    response = client.get(url)
    # explain ends at T: before_batch stops the module once T has passed.
    assert len(took) == 1 and took[0] < ENDS_WITHIN, took
    assert busy(response)
    assert stored(client, post_id).word_explanation is None
    assert client.app.state.service.metrics.counts["explanation_failed:timeout"] == 1


def test_a_module_that_ignores_before_batch_is_still_cut_off_at_the_time_limit():
    machine = Explainer("hold")
    client = make(machine)
    post_id, url = scored(client)
    explanations_limited_to(client, 0.2)
    took = explain_times(client)
    try:
        assert busy(client.get(url))
        # Only the wait's own cap at T ends explain: the held module returns after HELD_S.
        assert len(took) == 1 and took[0] < ENDS_WITHIN, took
        assert stored(client, post_id).word_explanation is None
    finally:
        machine.release.set()


def test_one_explanation_at_a_time_a_second_caller_gets_503_at_once():
    machine = Explainer("hold")
    client = make(machine)
    post_id, url = scored(client)
    took, routed = explain_times(client), route_times(client)
    first = {}
    worker = threading.Thread(target=lambda: first.setdefault("response", client.get(url)))
    worker.start()
    try:
        assert machine.started.wait(HELD_S)
        second = client.get(url)
        # At once (B.12): the second explain, and the explanation around it less its post read,
        # end without waiting for the first, which is held until the test lets it go and so has
        # not ended.
        assert len(took) == 1 and took[0] < ENDS_WITHIN, took
        assert len(routed) == 1 and routed[0] < ENDS_WITHIN, routed
        assert busy(second)
        assert client.app.state.service.metrics.counts["explanation_failed:busy"] == 1
    finally:
        machine.release.set()
        worker.join(HELD_S)
    assert first["response"].status_code == 200
    assert first["response"].json()["status"] == "ready"
    # The instance is free again once the first one is done: another post's explanation, which
    # nothing has saved yet, is worked out.
    other = client.post("/checks", json={"text": "The bridge reopens on Monday."}).json()["post_id"]
    machine.mode = "ok"
    assert client.get(f"/posts/{other}/explanation").json()["status"] == "ready"
    assert machine.calls == 2


def test_after_a_time_limit_the_instance_explains_again_once_the_module_has_returned():
    machine = Explainer("hold")
    client = make(machine)
    post_id, url = scored(client)
    design_t = client.app.state.service.explanations.pipeline.settings.public_timeout_s
    explanations_limited_to(client, 0.2)
    try:
        assert busy(client.get(url))
        # The module is still running: the instance stays busy, though the caller was answered.
        assert busy(client.get(url))
    finally:
        machine.release.set()
    machine.mode = "ok"
    # The explanation asked for next hangs nothing, so it runs under the design's T.
    explanations_limited_to(client, design_t)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and busy(answer := client.get(url)):
        time.sleep(0.05)
    assert answer.status_code == 200 and answer.json()["status"] == "ready"


def test_a_vote_keeps_the_model_version_of_the_score_so_a_new_model_does_not_explain_it():
    # 4.1.4: a result keeps the model that computed its M; a vote blends again, it scores nothing.
    machine = Explainer()
    client = agree(make(machine, model_version="model-1"))
    post_id, url = scored(client)
    service = client.app.state.service
    for use_case in (service.posts, service.explanations):
        use_case.settings = replace(use_case.settings, model_version="model-2")
    voted = client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    assert voted.status_code == 200 and voted.json()["score"]["model_version"] == "model-1"
    answer = client.get(url).json()
    assert answer["status"] == "unavailable" and answer["model_version"] == "model-1"
    assert machine.calls == 0 and stored(client, post_id).word_explanation is None


def test_a_result_for_another_text_or_another_model_version_is_a_failure_and_not_written():
    for machine in (Explainer(sha256="0" * 64), Explainer(model_version="other-1")):
        client = make(machine)
        post_id, url = scored(client)
        assert busy(client.get(url))
        assert stored(client, post_id).word_explanation is None
        assert client.app.state.service.metrics.counts["explanation_failed:invalid"] == 1


def test_more_words_than_b11_allows_or_a_weight_out_of_range_is_a_failure():
    eleven = [WordWeight(f"w{i}", "real" if i % 2 else "fake", 0.5) for i in range(11)]
    six_real = [WordWeight(f"w{i}", "real", 0.5) for i in range(6)]
    heavy = [WordWeight("council", "real", 1.5)]
    sideways = [WordWeight("council", "up", 0.5)]
    for words in (eleven, six_real, heavy, sideways):
        client = make(Explainer(words=words))
        post_id, url = scored(client)
        assert busy(client.get(url)), words
        assert stored(client, post_id).word_explanation is None
    five_a_side = [WordWeight(f"w{i}", "real" if i < 5 else "fake", 0.5) for i in range(10)]
    client = make(Explainer(words=five_a_side))
    _, url = scored(client)
    assert client.get(url).json()["status"] == "ready"


def test_no_such_post_or_a_post_without_a_score_is_404():
    client = make(Explainer())
    missing = client.get("/posts/x%3A1/explanation")
    assert missing.status_code == 404 and missing.json()["code"] == "not_found"
    post_id, url = scored(client)
    store = client.app.state.service.store
    record = store.get_post(post_id)
    record.score = None
    store.put_post(record)
    unscored = client.get(url)
    assert unscored.status_code == 404 and unscored.json()["code"] == "not_found"


def test_the_explanation_shares_the_checks_limit_per_ip():
    client = make(Explainer())
    headers = {"X-Forwarded-For": "203.0.113.5"}
    post_id = client.post("/checks", json={"url": BUSES}, headers=headers).json()["post_id"]
    url = f"/posts/{post_id}/explanation"
    codes = [client.get(url, headers=headers).status_code for _ in range(30)]
    assert codes[:29] == [200] * 29 and codes[29] == 429
    assert client.post("/checks", json={"url": BUSES}, headers=headers).status_code == 429
