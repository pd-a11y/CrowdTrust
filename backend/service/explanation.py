"""Which words mattered (B.6): the word-level explanation of a post's text, an optional feature
beyond the requirements (4.1.5). It is not part of the result: worked out the first time someone
asks, saved on the post once, and it never changes the score, the reasons or the history (4.1.4).
"""

from dataclasses import asdict

from ..adapters.store import Transaction
from ..pipeline.interfaces import text_hash
from ..pipeline.pipeline import ExplanationBusy, ExplanationFailed
from ..times import iso
from .base import Deps, UseCase
from .errors import ServiceError
from .posts import Posts, holds_result


class Explanations(UseCase):
    def __init__(self, deps: Deps, posts: Posts):
        super().__init__(deps)
        self.posts = posts

    def explanation(self, post_id: str) -> dict:
        """GET /posts/{post_id}/explanation (B.6, table 4.9).

        The saved explanation, if the post has one. Otherwise `unavailable`, with nothing computed,
        when the post was scored by another model version than the running one, or when the model
        offers no word details. Otherwise the pipeline works it out, and one transaction saves it
        on the post unless another request saved one first. A failure, the time limit, or another
        explanation on this instance is service_unavailable with retry_after, and nothing is
        written. A post without a result or without a score is not_found.
        """
        record = self.posts.existing(post_id)
        if record.score is None:
            raise ServiceError("not_found", "This post has no score.")
        text = record.post["text"]
        sha256 = record.text_sha256 or text_hash(text)
        if record.word_explanation:
            return self._ready(record.word_explanation)
        unavailable = {
            "status": "unavailable",
            "words": [],
            "model_version": record.score["model_version"],
            "text_sha256": sha256,
        }
        if record.score["model_version"] != self.settings.model_version:
            self.metrics.event("degraded_explanation", kind="model_version")
            return unavailable
        try:
            found = self.pipeline.explain(text)
        except (ExplanationBusy, ExplanationFailed) as error:
            raise self._busy() from error
        if found is None:
            self.metrics.event("degraded_explanation", kind="no_word_details")
            return unavailable
        if found.text_sha256 != sha256:
            # The text the model explained is not the one it scored (4.3.2).
            self.metrics.event("explanation_failed", kind="invalid")
            raise self._busy()
        saved = {
            "words": [asdict(word) for word in found.words],
            "model_version": found.model_version,
            "text_sha256": found.text_sha256,
            # C.1: the explanation is kept with the time it was computed.
            "computed_at": iso(self.now()),
        }

        def save(tx: Transaction) -> dict:
            current = tx.get_post(post_id)
            if not holds_result(current):
                raise ServiceError("not_found", "No such post.")
            if current.word_explanation:
                return current.word_explanation
            current.word_explanation = saved
            tx.put_post(current)
            return saved

        return self._ready(self.store.transaction(save))

    @staticmethod
    def _ready(stored: dict) -> dict:
        return {
            "status": "ready",
            "words": stored["words"],
            "model_version": stored["model_version"],
            "text_sha256": stored["text_sha256"],
        }

    def _busy(self) -> ServiceError:
        return ServiceError(
            "service_unavailable",
            "The word-level explanation is not available right now.",
            retry_after=self.settings.service_retry_after_s,
        )
