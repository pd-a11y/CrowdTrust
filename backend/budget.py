"""Time budgets (system design, rule six and table 4.9): every call to a module or an external
service
has a cap.

A step runs in a worker thread. When its budget runs out the caller moves on: the step's result is
dropped, or kept
for a background fill (the explanation). A thread cannot be stopped, so a step that hangs keeps a
worker busy until
it returns; the pool is sized for that, and a module that honours its own deadline never gets this
far.
"""

import threading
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
            raise StepTimeout(step, seconds) from error
        except Exception as error:
            raise StepFailed(step, error) from error

    def run(self, step: str, fn: Callable[[], T], seconds: float) -> T:
        return self.wait(step, self.submit(fn), seconds)

    def later(self, fn: Callable[[], None]) -> None:
        """Work after the response was sent (the explanation's fill), on a daemon thread."""
        threading.Thread(target=fn, name="fill", daemon=True).start()
