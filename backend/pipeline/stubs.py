"""The stubs of the pipeline's steps: what runs until a module replaces one with its own class."""

from collections.abc import Callable

from .interfaces import (
    AuthorRecord,
    FactCheckResult,
    GateResult,
    MachineResult,
    ReadPost,
    ReasonItem,
    Unreadable,
    WordExplanation,
    text_hash,
)


class StubReader:
    """The stub has no oEmbed, so X never answers it: a link is `unavailable`, and the extension's
    page_text, when sent, is checked under its own id (table 4.9)."""

    def read(self, url: str) -> ReadPost:
        raise Unreadable("unavailable")


class StubGate:
    def check(self, text: str) -> GateResult:
        return GateResult("pass", None)


class StubFactChecks:
    def lookup(self, post: ReadPost) -> FactCheckResult | None:
        return None


class StubMachine:
    """M = 50 with one content reason of 0; no words, after one call of `before_batch`."""

    def score(self, post: ReadPost, author: AuthorRecord | None) -> MachineResult:
        return MachineResult(
            m=50,
            c=50,
            s=None,
            website_rating=None,
            author=author,
            items=[ReasonItem("content", 0, "The content model is not connected yet.")],
            text_sha256=text_hash(post.text),
        )

    def explain_words(
        self, text: str, before_batch: Callable[[], None] | None = None
    ) -> WordExplanation:
        if before_batch is not None:
            before_batch()
        # stub-0 is the skeleton's model version, the default of Settings.model_version.
        return WordExplanation(words=[], model_version="stub-0", text_sha256=text_hash(text))
