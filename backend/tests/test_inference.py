"""One inference at a time (4.2.4, B.12): the prediction and the word-level explanation share one
place on the instance; a prediction keeps it until the module returns, and an explanation gives it
up before each batch so that every waiting prediction goes first. Threads and events, no store."""

import threading
import time

import pytest

from backend.metrics import Metrics
from backend.pipeline.inference import Inference
from backend.pipeline.interfaces import WordExplanation, text_hash
from backend.pipeline.pipeline import Pipeline, ScoreUnavailable
from backend.settings import Settings

from .test_pipeline import POST, FactChecks, Gate, Machine


def waiting_predictions(inference: Inference, count: int) -> bool:
    """Whether `count` predictions are waiting for the place, within a second."""
    for _ in range(100):
        with inference._changed:
            if inference._predictions_waiting == count:
                return True
        time.sleep(0.01)
    return False


def test_two_predictions_never_overlap():
    inference = Inference()
    inside, most, lock = [0], [0], threading.Lock()

    def predict():
        with inference.prediction():
            with lock:
                inside[0] += 1
                most[0] = max(most[0], inside[0])
            time.sleep(0.02)
            with lock:
                inside[0] -= 1

    threads = [threading.Thread(target=predict) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert most[0] == 1


def test_a_prediction_that_arrives_during_an_explanation_runs_before_its_next_batch():
    inference = Inference()
    order = []
    first_batch, prediction_done = threading.Event(), threading.Event()
    go_on = threading.Event()

    def explain():
        with inference.explanation():
            order.append("batch 1")
            first_batch.set()
            assert go_on.wait(5)
            # What before_batch does before the second batch.
            inference.let_predictions_go()
            order.append("batch 2")

    def predict():
        with inference.prediction():
            order.append("prediction")
        prediction_done.set()

    explanation = threading.Thread(target=explain)
    explanation.start()
    assert first_batch.wait(5)
    prediction = threading.Thread(target=predict)
    prediction.start()
    assert waiting_predictions(inference, 1)
    # The explanation holds the place during its batch: the prediction waits.
    assert not prediction_done.wait(0.05)
    go_on.set()
    explanation.join(5)
    prediction.join(5)
    assert order == ["batch 1", "prediction", "batch 2"]


def test_an_explanation_waits_for_every_prediction_already_waiting():
    inference = Inference()
    order = []
    release = threading.Event()

    def predict(name, hold=False):
        with inference.prediction():
            if hold:
                assert release.wait(5)
            order.append(name)

    holder = threading.Thread(target=predict, args=("first", True))
    holder.start()
    assert taken(inference)
    waiting = threading.Thread(target=predict, args=("second",))
    waiting.start()
    assert waiting_predictions(inference, 1)

    def explain():
        with inference.explanation():
            order.append("explanation")

    explanation = threading.Thread(target=explain)
    explanation.start()
    time.sleep(0.02)
    release.set()
    for thread in (holder, waiting, explanation):
        thread.join(5)
    assert order == ["first", "second", "explanation"]


def taken(inference: Inference) -> bool:
    for _ in range(100):
        with inference._changed:
            if inference._taken:
                return True
        time.sleep(0.01)
    return False


class Blocking(Machine):
    """A prediction that runs until the test lets it go."""

    def __init__(self):
        super().__init__()
        self.release = threading.Event()

    def score(self, post, author):
        self.release.wait(5)
        return super().score(post, author)


def test_a_prediction_that_timed_out_keeps_the_place_until_the_module_returns():
    # 4.2.4: a timeout limits the wait, not the work.
    machine = Blocking()
    pipeline = Pipeline(
        gate=Gate(),
        fact_checks=FactChecks(),
        machine=machine,
        settings=Settings(firebase_project_id="test", external_timeout_s=0.05),
        metrics=Metrics(),
    )
    with pytest.raises(ScoreUnavailable):
        pipeline.run(POST, None, False)
    entered = threading.Event()

    def predict():
        with pipeline.inference.prediction():
            entered.set()

    thread = threading.Thread(target=predict)
    thread.start()
    assert not entered.wait(0.05), "a second prediction ran beside the one that timed out"
    machine.release.set()
    assert entered.wait(5)
    thread.join(5)


class Explaining(Machine):
    """Two batches of word details; the test lets the first one end."""

    def __init__(self):
        super().__init__()
        self.order = []
        self.first_batch = threading.Event()
        self.go_on = threading.Event()

    def score(self, post, author):
        self.order.append("prediction")
        return super().score(post, author)

    def explain_words(self, text, before_batch=None):
        before_batch()
        self.order.append("batch 1")
        self.first_batch.set()
        assert self.go_on.wait(5)
        before_batch()
        self.order.append("batch 2")
        return WordExplanation(words=[], model_version="stub-0", text_sha256=text_hash(text))


def test_a_check_during_an_explanation_scores_before_the_explanations_next_batch():
    machine = Explaining()
    pipeline = Pipeline(
        gate=Gate(),
        fact_checks=FactChecks(),
        machine=machine,
        settings=Settings(firebase_project_id="test", external_timeout_s=2.0),
        metrics=Metrics(),
    )
    explained = {}
    explanation = threading.Thread(
        target=lambda: explained.setdefault("words", pipeline.explain(POST.text))
    )
    explanation.start()
    assert machine.first_batch.wait(5)
    scored = {}
    check = threading.Thread(
        target=lambda: scored.setdefault("outcome", pipeline.run(POST, None, False))
    )
    check.start()
    assert waiting_predictions(pipeline.inference, 1)
    machine.go_on.set()
    check.join(5)
    explanation.join(5)
    assert machine.order == ["batch 1", "prediction", "batch 2"]
    assert scored["outcome"].machine is not None and explained["words"].words == []
