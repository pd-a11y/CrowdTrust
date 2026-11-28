"""What every use case of the service layer works with (figure 4.4: Service uses Store, Pipeline,
Scoring, ChainRecorder, Settings), and the base class of the use cases."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from ..adapters.store import Store
from ..metrics import Metrics
from ..pipeline.chain_recorder import ChainRecorder
from ..pipeline.pipeline import Pipeline
from ..settings import Settings


@dataclass
class Deps:
    """What every use case works with (figure 4.4: Service uses Store, Pipeline, Scoring,
    ChainRecorder, Settings). `delete_identity` removes an account from the identity provider."""

    settings: Settings
    store: Store
    pipeline: Pipeline
    recorder: ChainRecorder
    now: Callable[[], datetime]
    metrics: Metrics
    delete_identity: Callable[[str], None]


class UseCase:
    """A box of the service layer: its methods read records by key, call Pipeline or Scoring, and
    write back in a transaction."""

    def __init__(self, deps: Deps):
        self.settings = deps.settings
        self.store = deps.store
        self.pipeline = deps.pipeline
        self.recorder = deps.recorder
        self.now = deps.now
        self.metrics = deps.metrics
        self.delete_identity = deps.delete_identity
