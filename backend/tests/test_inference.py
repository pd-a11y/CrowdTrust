"""One inference at a time (4.2.4, B.12): the prediction and the word-level explanation share one
place on the instance; a prediction keeps it until the module returns, and an explanation gives it
up before each batch so that every waiting prediction goes first. A prediction its check gave up
on leaves the queue, and time spent in the queue is not the model's failure. Threads and events, no
store."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.metrics import Metrics
from backend.pipeline.budget import Budgets, Deadline, StepTimeout
from backend.pipeline.inference import Inference, PredictionAbandoned
from backend.pipeline.interfaces import WordExplanation, text_hash
from backend.pipeline.pipeline import DeadlinePassed, ModelBusy, Pipeline, ScoreUnavailable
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
    machine, budgets = Entering(), CutByHand()
    pipeline = pipeline_of(machine, budgets)
    check, failed = in_thread(lambda: failure_of(pipeline))
    assert machine.entered.wait(5)
    budgets.run_out.set()
    check.join(5)
    # It started at once and ran over N: the model's own timeout, not the queue's.
    assert isinstance(failed[0], ScoreUnavailable) and failed[0].kind == "timeout"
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


# ------------------------------------------------------------------ the queue and the limit N


class CutByHand(Budgets):
    """The prediction's wait runs out when the test says so, so that no clock decides what the
    prediction was doing then. `waiting` is set once the check waits for it."""

    def __init__(self):
        super().__init__()
        self.waiting, self.run_out = threading.Event(), threading.Event()

    def wait(self, step, future, seconds):
        if step != "machine":
            return super().wait(step, future, seconds)
        self.waiting.set()
        assert self.run_out.wait(5)
        raise StepTimeout(step, seconds)


class Entering(Blocking):
    """A Blocking prediction that says when it has started."""

    def __init__(self):
        super().__init__()
        self.entered = threading.Event()

    def score(self, post, author):
        self.entered.set()
        return super().score(post, author)


def pipeline_of(machine, budgets=None, **limits) -> Pipeline:
    return Pipeline(
        gate=Gate(),
        fact_checks=FactChecks(),
        machine=machine,
        settings=Settings(
            firebase_project_id="test",
            **{"external_timeout_s": 10.0, "gate_timeout_s": 5.0} | limits,
        ),
        metrics=Metrics(),
        budgets=budgets or Budgets(),
    )


def failure_of(pipeline: Pipeline, deadline: Deadline | None = None) -> Exception:
    with pytest.raises(Exception) as failed:
        pipeline.run(POST, None, False, deadline)
    return failed.value


def in_thread(work):
    """Runs `work` in a thread; returns the thread and the list its result is put into."""
    found = []
    thread = threading.Thread(target=lambda: found.append(work()), daemon=True)
    thread.start()
    return thread, found


def drained(pipeline: Pipeline) -> bool:
    """Whether every step submitted so far ends, within five seconds; nothing runs after it."""
    end = threading.Thread(target=pipeline.budgets._pool.shutdown, daemon=True)
    end.start()
    end.join(5)
    return not end.is_alive()


def free(inference: Inference) -> bool:
    with inference._changed:
        return not inference._taken and inference._predictions_waiting == 0


def test_an_abandoned_prediction_leaves_the_queue_and_never_has_the_place():
    inference = Inference()
    ticket = inference.ticket()
    refused, ran = threading.Event(), []

    def predict():
        try:
            with inference.prediction(ticket):
                ran.append(True)
        except PredictionAbandoned:
            refused.set()

    with inference.prediction():
        thread = threading.Thread(target=predict, daemon=True)
        thread.start()
        assert waiting_predictions(inference, 1)
        assert inference.abandon(ticket) is True
        # It leaves while the place is still taken, not when its turn comes.
        assert refused.wait(5)
        assert waiting_predictions(inference, 0)
    thread.join(5)
    assert ran == [] and free(inference)


def test_a_prediction_abandoned_before_its_worker_came_is_refused_a_free_place():
    inference = Inference()
    ticket = inference.ticket()
    assert inference.abandon(ticket) is True
    with pytest.raises(PredictionAbandoned):
        with inference.prediction(ticket):
            raise AssertionError("an abandoned prediction had the place")
    assert free(inference)


def test_an_explanation_and_another_prediction_go_on_after_one_is_abandoned_in_the_queue():
    """The explanation waits until no prediction does (B.12), so it is told that one fewer waits:
    without that it would sleep until something else moved."""
    inference = Inference()
    ticket = inference.ticket()
    order = []

    def abandoned():
        try:
            with inference.prediction(ticket):
                order.append("abandoned")
        except PredictionAbandoned:
            pass

    def predict():
        with inference.prediction():
            order.append("prediction")

    def explain():
        with inference.explanation():
            order.append("explanation")

    holder_goes = threading.Event()

    def hold():
        with inference.prediction():
            assert holder_goes.wait(5)

    threads = [threading.Thread(target=hold, daemon=True)]
    threads[0].start()
    assert taken(inference)
    for target, waiting in ((abandoned, 1), (predict, 2), (explain, 2)):
        threads.append(threading.Thread(target=target, daemon=True))
        threads[-1].start()
        assert waiting_predictions(inference, waiting)
    inference.abandon(ticket)
    assert waiting_predictions(inference, 1)
    holder_goes.set()
    for thread in threads:
        thread.join(5)
        assert not thread.is_alive(), "a thread is left waiting"
    assert order == ["prediction", "explanation"] and free(inference)


def test_an_explanation_blocked_only_by_an_abandoned_prediction_is_told():
    """The place is free and the one prediction before the explanation is abandoned: nothing else
    will move, so the prediction that leaves wakes the explanation itself."""
    inference = Inference()
    ticket, explained = inference.ticket(), threading.Event()

    def abandoned():
        with pytest.raises(PredictionAbandoned):
            with inference.prediction(ticket):
                pass

    def explain():
        with inference.explanation():
            explained.set()

    inference._taken = True
    asleep = inference._changed._waiters
    threads = []
    for count, target in enumerate((abandoned, explain), start=1):
        threads.append(threading.Thread(target=target, daemon=True))
        threads[-1].start()
        for _ in range(500):
            with inference._changed:
                if len(asleep) == count:
                    break
            time.sleep(0.01)
    # Only the prediction, the first that went to sleep, is woken: the explanation finds out from
    # its leaving or not at all.
    with inference._changed:
        assert len(asleep) == 2
        ticket.abandoned = True
        inference._taken = False
        inference._changed.notify(1)
    assert explained.wait(5), "the explanation is left waiting"
    for thread in threads:
        thread.join(5)
    assert free(inference)


def test_abandoning_says_whether_the_prediction_had_to_wait():
    inference = Inference()
    at_once = inference.ticket()
    with inference.prediction(at_once):
        assert inference.abandon(at_once) is False
    # Asked for while the place was taken, though its worker came when it was free again: the
    # worker came late because others kept the place.
    with inference.prediction():
        late = inference.ticket()
    with inference.prediction(late):
        assert inference.abandon(late) is True
    # Asked for while the place was free and taken by another before its worker came.
    overtaken, started, go_on = inference.ticket(), threading.Event(), threading.Event()

    def predict():
        with inference.prediction(overtaken):
            started.set()
            assert go_on.wait(5)

    with inference.prediction():
        thread = threading.Thread(target=predict, daemon=True)
        thread.start()
        assert waiting_predictions(inference, 1)
    assert started.wait(5)
    assert inference.abandon(overtaken) is True
    go_on.set()
    thread.join(5)
    # Abandoning one that has started stops nothing: it frees the place when it ends.
    assert free(inference)


def test_a_prediction_that_never_started_when_n_ended_is_busy_and_never_runs():
    machine, budgets = Entering(), CutByHand()
    pipeline = pipeline_of(machine, budgets)
    with pipeline.inference.prediction():
        check, failed = in_thread(lambda: failure_of(pipeline))
        assert budgets.waiting.wait(5) and waiting_predictions(pipeline.inference, 1)
        budgets.run_out.set()
        check.join(5)
        assert isinstance(failed[0], ModelBusy) and failed[0].kind == "busy"
        # It left the queue at once, while the place is still taken.
        assert waiting_predictions(pipeline.inference, 0)
    assert drained(pipeline)
    assert machine.calls == 0 and not machine.entered.is_set(), "it ran later, for nobody"
    assert free(pipeline.inference)


def test_a_prediction_that_waited_started_and_was_cut_while_running_is_busy():
    machine, budgets = Entering(), CutByHand()
    pipeline = pipeline_of(machine, budgets)
    with pipeline.inference.prediction():
        check, failed = in_thread(lambda: failure_of(pipeline))
        assert budgets.waiting.wait(5) and waiting_predictions(pipeline.inference, 1)
    assert machine.entered.wait(5)
    budgets.run_out.set()
    check.join(5)
    assert isinstance(failed[0], ModelBusy) and failed[0].kind == "busy"
    # It runs to its end and keeps the place until then (4.2.4).
    assert not free(pipeline.inference)
    machine.release.set()
    assert drained(pipeline)
    assert machine.calls == 1 and free(pipeline.inference)


def test_a_prediction_that_started_at_once_and_was_cut_while_running_is_the_models_timeout():
    machine, budgets = Entering(), CutByHand()
    pipeline = pipeline_of(machine, budgets)
    check, failed = in_thread(lambda: failure_of(pipeline))
    assert machine.entered.wait(5)
    budgets.run_out.set()
    check.join(5)
    assert isinstance(failed[0], ScoreUnavailable) and failed[0].kind == "timeout"
    machine.release.set()
    assert drained(pipeline)
    assert free(pipeline.inference)


@pytest.mark.parametrize("error", [RuntimeError("the model broke"), TimeoutError("its own")])
def test_a_prediction_that_waited_and_raised_is_the_models_failure(error):
    class Raising(Machine):
        def score(self, post, author):
            raise error

    pipeline = pipeline_of(Raising())
    with pipeline.inference.prediction():
        check, failed = in_thread(lambda: failure_of(pipeline))
        assert waiting_predictions(pipeline.inference, 1)
    check.join(5)
    assert isinstance(failed[0], ScoreUnavailable) and failed[0].kind == "error"
    assert free(pipeline.inference)


def test_a_check_cut_by_t_while_its_prediction_waits_leaves_the_queue_and_is_cut_by_t():
    machine, budgets = Entering(), CutByHand()
    pipeline = pipeline_of(machine, budgets)
    with pipeline.inference.prediction():
        # T ends before N, so the wait that runs out is T's (4.2.1).
        check, failed = in_thread(lambda: failure_of(pipeline, Deadline(8.0)))
        assert budgets.waiting.wait(5) and waiting_predictions(pipeline.inference, 1)
        budgets.run_out.set()
        check.join(5)
        assert isinstance(failed[0], DeadlinePassed)
        assert waiting_predictions(pipeline.inference, 0)
    assert drained(pipeline)
    assert machine.calls == 0 and free(pipeline.inference)


def test_many_checks_at_once_behind_a_taken_place_are_all_answered_and_leave_it_free():
    """More checks than the pool has workers, so some predictions wait for a worker and some for
    the place, with an explanation waiting behind them. Every caller is answered as busy."""
    machine = Machine()
    pipeline = pipeline_of(machine, external_timeout_s=0.1, gate_timeout_s=30.0)
    explained = threading.Event()

    def explain():
        with pipeline.inference.explanation():
            explained.set()

    with ThreadPoolExecutor(max_workers=24) as callers:
        with pipeline.inference.prediction():
            explanation = threading.Thread(target=explain, daemon=True)
            explanation.start()
            answers = list(callers.map(lambda _: failure_of(pipeline), range(24), timeout=30))
            assert [type(answer) for answer in answers] == [ModelBusy] * 24
    assert explained.wait(5)
    explanation.join(5)
    assert drained(pipeline)
    assert machine.calls == 0 and free(pipeline.inference)


def test_checks_that_come_and_give_up_while_predictions_run_all_end_and_leave_the_place_free():
    """Predictions start, end and are abandoned side by side, and an explanation goes on between
    them. Which check gets its score depends on the machine; that everyone is answered does not."""

    class Short(Machine):
        def score(self, post, author):
            time.sleep(0.01)
            return super().score(post, author)

    pipeline = pipeline_of(Short(), external_timeout_s=0.04, gate_timeout_s=30.0)

    def check(_):
        try:
            return pipeline.run(POST, None, False)
        except (ModelBusy, ScoreUnavailable) as error:
            return error

    def explain():
        with pipeline.inference.explanation():
            for _ in range(5):
                pipeline.inference.let_predictions_go()
        return True

    explanation, explained = in_thread(explain)
    with ThreadPoolExecutor(max_workers=24) as callers:
        answers = list(callers.map(check, range(96), timeout=60))
    assert len(answers) == 96
    explanation.join(5)
    assert explained == [True], "the explanation is left waiting"
    assert drained(pipeline) and free(pipeline.inference)
