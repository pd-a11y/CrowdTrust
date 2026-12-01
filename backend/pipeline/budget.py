"""Time budgets (system design, rule six and table 4.9): every call to a module or an external
service has a cap.

A step runs in a worker thread. When its budget runs out the caller moves on and the step's result
is dropped. A thread cannot be stopped, so a step that hangs keeps a worker busy until it returns;
the pool is sized for that, and a module that honours its own deadline never gets this far.
"""

import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import TypeVar

T = TypeVar("T")


class StepTimeout(Exception):
    def __init__(self, step: str, seconds: float):
        super().__init__(f"{step} did not answer within {seconds:g} s")
        self.step = step
        self.seconds = seconds


class StepFailed(Exception):
    def __init__(self, step: str, cause: BaseException):
        super().__init__(f"{step} failed: {cause}")
        self.step = step
        self.cause = cause


class Deadline:
    """A moment on the monotonic clock, taken once: a wait that must end by it waits at most what
    is left (4.2.1: the limit T of a public route; 4.2.4: the one limit of the lookup and the model,
    which run side by side)."""

    def __init__(self, seconds: float, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self.seconds = seconds
        self.at = clock() + seconds

    def left(self) -> float:
        return max(0.0, self.at - self._clock())

    def passed(self) -> bool:
        return self._clock() >= self.at

    def cap(self, seconds: float) -> float:
        """A step's own limit, cut to what is left."""
        return min(seconds, self.left())


class Budgets:
    """Runs steps with a cap each. `size` is the most steps in flight or hanging at once."""

    def __init__(self, size: int = 16):
        self._pool = ThreadPoolExecutor(max_workers=size, thread_name_prefix="step")

    def submit(self, fn: Callable[[], T]) -> Future[T]:
        return self._pool.submit(fn)

    def wait(self, step: str, future: Future[T], seconds: float) -> T:
        """The step's result within `seconds`, else StepTimeout; its own exception as StepFailed."""
        try:
            return future.result(timeout=seconds)
        except FutureTimeout as error:
            # A TimeoutError the step itself raised is of the same class: it is the step's answer.
            if future.done() and future.exception() is error:
                raise StepFailed(step, error) from error
            raise StepTimeout(step, seconds) from error
        except Exception as error:
            raise StepFailed(step, error) from error

    def run(self, step: str, fn: Callable[[], T], seconds: float) -> T:
        return self.wait(step, self.submit(fn), seconds)
