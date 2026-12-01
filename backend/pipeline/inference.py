"""One inference at a time (4.2.4, B.12): the model's prediction and the word-level explanation
share one place on the instance.

Inference takes CPU, so the instance runs one at a time; that keeps the memory within its limit and
the time of a prediction predictable (4.2.4). A prediction takes the place inside its worker thread
and keeps it until the module returns, also after the wait for it gave up: a timeout limits the
wait, not the work (4.2.4). A prediction abandoned before it has the place leaves the queue and
never runs. The explanation takes the place too, but gives it up before each batch: every
prediction that is waiting runs first, so a check waits at most one batch, never the whole
explanation (B.12).

A plain semaphore cannot promise that order, since a released semaphore may go back to the thread
that released it. So the place is a flag under a condition, with a count of the predictions
waiting for it: the explanation takes the place again only when none is waiting.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass


class PredictionAbandoned(Exception):
    """The prediction was abandoned before it had the place: it does not run."""


@dataclass
class Ticket:
    """One prediction's request for the place. Read and changed under the place's lock only."""

    # Whether the place was taken when the prediction asked for it or came for it.
    waited: bool = False
    started: bool = False
    abandoned: bool = False


class Inference:
    def __init__(self):
        self._changed = threading.Condition()
        self._taken = False
        self._predictions_waiting = 0

    def ticket(self) -> Ticket:
        """Asks for the place, before a worker thread is free to come for it: under load the worker
        comes late because the predictions ahead keep the workers waiting."""
        with self._changed:
            return Ticket(waited=self._taken)

    def abandon(self, ticket: Ticket) -> bool:
        """The caller waits for this prediction no more. One that has not started leaves the queue;
        one that has runs to its end and frees the place. Returns whether the time it was given
        went to the queue, wholly or in part: it never started, or it had to wait first."""
        with self._changed:
            if ticket.started:
                return ticket.waited
            ticket.abandoned = True
            self._changed.notify_all()
            return True

    @contextmanager
    def prediction(self, ticket: Ticket | None = None) -> Iterator[None]:
        """Holds the place for one prediction; predictions go before an explanation's next batch.
        Raises PredictionAbandoned once the ticket is abandoned, without taking the place."""
        ticket = ticket or self.ticket()
        with self._changed:
            self._predictions_waiting += 1
            try:
                while self._taken and not ticket.abandoned:
                    ticket.waited = True
                    self._changed.wait()
            finally:
                self._predictions_waiting -= 1
            if ticket.abandoned:
                # An explanation waits until no prediction does, so it is told of one fewer.
                self._changed.notify_all()
                raise PredictionAbandoned()
            ticket.started = True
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
