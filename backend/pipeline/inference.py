"""One inference at a time (4.2.4, B.12): the model's prediction and the word-level explanation
share one place on the instance.

Inference takes CPU, so the instance runs one at a time; that keeps the memory within its limit and
the time of a prediction predictable (4.2.4). A prediction takes the place inside its worker thread
and keeps it until the module returns, also after the wait for it gave up: a timeout limits the
wait, not the work (line 821). The explanation takes the place too, but gives it up before each
batch: every prediction that is waiting runs first, so a check waits at most one batch, never the
whole explanation (B.12).

A plain semaphore cannot promise that order, since a released semaphore may go back to the thread
that released it. So the place is a flag under a condition, with a count of the predictions
waiting for it: the explanation takes the place again only when none is waiting.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager


class Inference:
    def __init__(self):
        self._changed = threading.Condition()
        self._taken = False
        self._predictions_waiting = 0

    @contextmanager
    def prediction(self) -> Iterator[None]:
        """Holds the place for one prediction; predictions go before an explanation's next batch."""
        with self._changed:
            self._predictions_waiting += 1
            try:
                while self._taken:
                    self._changed.wait()
            finally:
                self._predictions_waiting -= 1
            self._taken = True
        try:
            yield
        finally:
            self._give_up()

    @contextmanager
    def explanation(self) -> Iterator[None]:
        """Holds the place for an explanation, taken once no prediction holds or waits for it."""
        self._take_after_predictions()
        try:
            yield
        finally:
            self._give_up()

    def let_predictions_go(self) -> None:
        """Before an explanation's batch (B.12): gives the place up, lets every waiting prediction
        run, and takes the place again. Call only while holding it for an explanation."""
        self._give_up()
        self._take_after_predictions()

    def _take_after_predictions(self) -> None:
        with self._changed:
            while self._taken or self._predictions_waiting:
                self._changed.wait()
            self._taken = True

    def _give_up(self) -> None:
        with self._changed:
            self._taken = False
            self._changed.notify_all()
