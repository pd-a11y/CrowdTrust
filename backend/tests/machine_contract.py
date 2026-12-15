"""The machine score's interface as checks that a scorer is run through (system design 4.1.5,
B.9 to B.12; the rules are those of backend/pipeline/interfaces.py). The Machine Score Lead's
tests run their scorer through `check_machine_scorer` and expect no problem; this repository's
own tests show that each rule is caught (test_machine_contract.py).

    from backend.tests.machine_contract import check_machine_scorer

    def test_the_scorer_keeps_the_interface(tmp_path):
        folder, c0 = write_small_release(tmp_path)  # random weights, and their C0
        scorer = QTrustScorer(folder, model_version="test-0", reference_content_score=c0)
        assert check_machine_scorer(scorer, "test-0") == []

The checks need a scorer that runs, not weights that score well: how well a model scores is for
the golden samples (tests/golden/README.md), which check pasted texts only, so the source factor
is checked here. The C0 a scorer is given is the one of its own files, computed as for a release
(B.10): with another, its reasons do not add up to M - 50. Every text and handle is invented
(4.3.5).

The website factor is checked here too (B.1). A scorer is built with its own table of
organisation accounts (4.1.5.7), so the rules hold whichever accounts it lists: a rating from 0 to
100 comes with a website item and the item with a rating, and neither comes with a post without
an author or by a removed author. A rating moves S and M too (FR-MS-2), so the better record,
KNOWN's, is compared with the worse, DOUBTED's, only when the two have the same rating. A test's
table therefore lists both handles, sample_city_news and sample_rumours, at one rating, which has
their website items checked as well, or neither of them: with one alone, or the two at different
ratings, the comparison by record is skipped.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import partial

from fastapi.testclient import TestClient

from backend.adapters.keys import Keys
from backend.adapters.memory_store import MemoryStore
from backend.api.verifier import InvalidToken
from backend.main import create_app
from backend.pipeline.interfaces import (
    FACTORS,
    AuthorRecord,
    MachineResult,
    MachineScorer,
    ReadPost,
    ReasonItem,
    WordExplanation,
    WordWeight,
    text_hash,
)
from backend.pipeline.pipeline import MAX_WORDS, MAX_WORDS_A_SIDE, Pipeline
from backend.rounding import half_up
from backend.service.scoring import machine_points
from backend.settings import Settings
from crowd.reputation import reputation

TEXT = "From next month all city buses will be free on weekends."
URL = "https://x.com/sample_city_news/status/1845000000000000000"
# The longest text the service stores and scores, 5,000 characters, longer than the content
# model reads: the model cuts what it does not read, and the hash is still of the whole text.
LONG = ((TEXT + " ") * 88)[:5000]
UNICODE = "Café prices near the old market rose 10% — two new reports say so 📈 (unconfirmed)."
# Texts that QTrust's cleaning (lower case, no punctuation, no stop words) leaves empty. The gate
# would refuse them, but "Check anyway" sends any text to the model (FR-RG-5).
STOP_WORDS = "It is what it is."
PUNCTUATION = "?!"

# 1e-4 of a point: far below what rounding to whole points can show (B.9), and room for float32
# arithmetic, whose step near 50 is 3.8e-6.
TOLERANCE = 1e-4
# At most 500 model evaluations, in batches of at most 100 (B.11, B.12). How many batches is the
# explainer's (SHAP's Partition explainer fills them level by level), but each holds at least one
# evaluation.
MAX_EVALUATIONS = 500


def _author(handle: str, right: int, wrong: int) -> AuthorRecord:
    """The record as the service builds it (B.10): the counts and their Beta reputation."""
    return AuthorRecord(handle, reputation(right, wrong), right, wrong)


KNOWN = _author("sample_city_news", 3, 1)  # reputation 4/6
DOUBTED = _author("sample_rumours", 0, 4)  # reputation 1/6
NEW = _author("sample_new_account", 0, 0)  # 0.5, the prior: the source factor's reference
REMOVED = AuthorRecord("sample_removed", None, 0, 0)  # UC-12: nothing of the record is scored


def _x_post(text: str, author: AuthorRecord) -> ReadPost:
    return ReadPost("x", "oembed", URL, author.handle, "2026-11-30T08:00:00Z", text)


def _pasted(text: str) -> ReadPost:
    return ReadPost("text", "pasted", None, None, None, text)


def _page(text: str) -> ReadPost:
    """An X post that oEmbed could not read, checked by the text the extension read from the page:
    it has no author, and is scored as pasted text (FR-CL-5)."""
    return ReadPost("text", "page_text", None, None, None, text)


@dataclass(frozen=True)
class Case:
    name: str
    post: ReadPost
    author: AuthorRecord | None


CASES = (
    Case("pasted text", _pasted(TEXT), None),
    Case("page text", _page(TEXT), None),
    Case("known author", _x_post(TEXT, KNOWN), KNOWN),
    Case("doubted author", _x_post(TEXT, DOUBTED), DOUBTED),
    Case("new author", _x_post(TEXT, NEW), NEW),
    Case("removed author", _x_post(TEXT, REMOVED), REMOVED),
    Case("5,000 characters", _pasted(LONG), None),
    Case("5,000 characters, known author", _x_post(LONG, KNOWN), KNOWN),
    Case("accents and an emoji", _pasted(UNICODE), None),
    Case("stop words only", _pasted(STOP_WORDS), None),
    Case("punctuation only", _pasted(PUNCTUATION), None),
)


def check_machine_scorer(scorer: MachineScorer, model_version: str) -> list[str]:
    """Every rule of the interface that `scorer` breaks, one sentence each; [] when it keeps them
    all. `model_version` is the version the scorer was built with, the one its word-level
    explanation must name."""
    return (
        score_problems(scorer)
        + explanation_problems(scorer, model_version)
        + service_problems(scorer, model_version)
    )


# ---------------------------------------------------------------- score


def score_problems(scorer: MachineScorer) -> list[str]:
    problems: list[str] = []
    results: dict[str, MachineResult] = {}
    for case in CASES:
        try:
            result = scorer.score(case.post, case.author)
        except Exception as error:  # the service would fail the check with 503 (table 4.9)
            problems.append(f"{case.name}: score raised {type(error).__name__}: {error}")
            continue
        found = result_problems(case, result)
        problems += [f"{case.name}: {problem}" for problem in found]
        if not found:
            results[case.name] = result
    return problems + cross_problems(results)


def _number(value: object) -> bool:
    """A real number of Python's own (NumPy's float64 is one; its float32 is not)."""
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _score_problem(name: str, value: object) -> str | None:
    if not _number(value):
        return f"{name} is {value!r}, not a number (a Python float: convert NumPy's with float())"
    if not 0 <= value <= 100:
        return f"{name} is {value}, outside 0 to 100"
    return None


def result_problems(case: Case, result: object) -> list[str]:
    """What breaks the interface in one result."""
    if not isinstance(result, MachineResult):
        return [f"score returned {type(result).__name__}, not a MachineResult"]
    problems = [
        problem
        for problem in (_score_problem("m", result.m), _score_problem("c", result.c))
        if problem is not None
    ]
    if result.s is not None and (problem := _score_problem("s", result.s)) is not None:
        problems.append(problem)
    rating = result.website_rating
    if rating is not None and (problem := _score_problem("website_rating", rating)) is not None:
        problems.append(problem)
    if result.text_sha256 != text_hash(case.post.text):
        problems.append(
            "text_sha256 is not the SHA-256 of the text as it was passed in, before any cleaning "
            "or cutting (objective O3, 4.1.5)"
        )
    if result.author != case.author:
        problems.append("the author record does not come back as it was given")
    problems += item_problems(case, result)
    return problems


def item_problems(case: Case, result: MachineResult) -> list[str]:
    if not isinstance(result.items, list) or not all(
        isinstance(item, ReasonItem) for item in result.items
    ):
        return [f"items is {result.items!r}, not a list of ReasonItem"]
    problems: list[str] = []
    factors = [item.factor for item in result.items]
    if len(set(factors)) < len(factors):
        problems.append(f"the reasons name a factor twice: {factors}")
    unknown = [factor for factor in factors if factor not in FACTORS]
    if unknown:
        problems.append(f"the reasons name {unknown}, which the contract cannot carry: {FACTORS}")
    for item in result.items:
        if not _number(item.effect):
            problems.append(f"the {item.factor} item's effect is {item.effect!r}, not a number")
        if not isinstance(item.label, str) or not item.label.strip() or "\n" in item.label:
            problems.append(f"the {item.factor} item's label is {item.label!r}: one sentence")
    if problems:
        return problems
    effects = {item.factor: item.effect for item in result.items}
    if _number(result.m):
        total = sum(effects.values())
        if abs(total - (result.m - 50)) > TOLERANCE:
            problems.append(
                f"the reasons add up to {total:.6f}, not m - 50 = {result.m - 50:.6f}: with the "
                "reference input giving exactly 50, the effects are the factors' exact Shapley "
                "values (4.1.5)"
            )
        else:
            try:
                machine_points(half_up(result.m), result.items)
            except ValueError as error:
                problems.append(f"the service cannot round the reasons (B.9): {error}")
    problems += _factor_problems(case, result, effects)
    return problems


def _factor_problems(case: Case, result: MachineResult, effects: dict) -> list[str]:
    """Which factors a post has, by its author (4.1.5, B.1, interfaces.py: MachineScorer.score).
    The website item has rules of its own (_website_problems), so the others are read without
    it."""
    author = case.author
    problems = _website_problems(case, result, effects)
    others = [factor for factor in effects if factor != "website"]
    if author is None:
        if result.s is not None:
            problems.append(f"s is {result.s}: a post without an author has no source score")
        if others != ["content"]:
            problems.append(f"a post without an author has the content item alone, not {effects}")
        return problems
    if sorted(others) != ["content", "source"]:
        problems.append(f"a post with an author has a source and a content item, not {effects}")
    if author.reputation is None:
        if result.s is not None:
            problems.append(f"s is {result.s}: a removed author's record is not scored (NFR-PR-4)")
        if "source" in effects and effects["source"] != 0:
            problems.append(
                f"the source item is {effects['source']}: a removed author's is 0, its label "
                "saying the record was removed at the author's request (state 09e)"
            )
    elif result.s is None:
        problems.append("s is None for an author with a record: S comes from the reputation")
    if author == NEW and abs(effects.get("source", 0.0)) > TOLERANCE:
        problems.append(
            f"the source item is {effects['source']}: an author without a record is at the "
            "source factor's reference, the prior 0.5, so its effect is 0"
        )
    return problems


def _website_problems(case: Case, result: MachineResult, effects: dict) -> list[str]:
    """The website factor (B.1): a website item exactly when the result has a website rating,
    and neither for a post without an author or by a removed author. Whether an author is in the
    table is the scorer's own to know, so an author with a record may have both or neither."""
    rating, item = result.website_rating, "website" in effects
    problems = []
    if rating is not None and not item:
        problems.append(
            f"website_rating is {rating!r}, but the reasons have no website item: a result has a "
            "website item exactly when it has a website rating"
        )
    if item and rating is None:
        problems.append(
            "the reasons have a website item, but website_rating is None: a result has a website "
            "item exactly when it has a website rating"
        )
    if rating is None and not item:
        return problems
    found = f"website_rating is {rating!r} and the reasons are {list(effects)}"
    if case.author is None:
        problems.append(
            f"{found}: a post without an author has no website rating and no website item (B.1)"
        )
    elif case.author.reputation is None:
        problems.append(
            f"{found}: a removed author is not scored (NFR-PR-4), so the post has no website "
            "rating and no website item"
        )
    return problems


def cross_problems(results: dict[str, MachineResult]) -> list[str]:
    """Rules between the results of one text: C does not depend on the author; the author at the
    reference, a removed author and no author give the same M; a better record gives a higher S,
    and with it a higher M. A website rating moves S and M as well (FR-MS-2), so M is compared at
    the reference between results without one, and two authors only when their ratings are the
    same."""
    problems: list[str] = []
    same_text = [name for name in CASES_OF_TEXT if name in results]
    if same_text:
        first = results[same_text[0]].c
        moved = [name for name in same_text if abs(results[name].c - first) > TOLERANCE]
        if moved:
            problems.append(
                f"the content score of one text changes with the author ({', '.join(moved)}): "
                "C is the content model's alone"
            )
    at_reference = [
        name for name in REFERENCE_CASES if name in results and results[name].website_rating is None
    ]
    if len(at_reference) > 1:
        first = results[at_reference[0]].m
        apart = [name for name in at_reference if abs(results[name].m - first) > TOLERANCE]
        if apart:
            problems.append(
                f"M differs between {', '.join(at_reference)} ({', '.join(apart)} apart): no "
                "author, an author without a record and a removed author all score the source "
                "at its reference"
            )
    known, doubted = results.get("known author"), results.get("doubted author")
    if known is not None and doubted is not None and known.website_rating == doubted.website_rating:
        if not known.s > doubted.s:
            problems.append(
                f"S is {known.s} for the better record and {doubted.s} for the worse: S comes "
                "from the author's reputation (FR-MS-2), so a better record scores higher"
            )
        if not known.m > doubted.m:
            problems.append(
                f"M is {known.m} for the better record and {doubted.m} for the worse, on one "
                "text: the source score is combined into M (FR-MS-2), so a better record "
                "raises it"
            )
    return problems


CASES_OF_TEXT = tuple(case.name for case in CASES if case.post.text == TEXT)
REFERENCE_CASES = ("pasted text", "page text", "new author", "removed author")


# ---------------------------------------------------------------- explain_words


class _Stop(Exception):
    """What the service's before_batch raises once the time limit T has passed (B.12)."""


# The texts whose words are asked for: the explanation of any stored post can be (B.6), and the
# route answers 503 for one whose explanation fails, every time it is asked.
EXPLAINED = (
    ("pasted text", TEXT),
    ("5,000 characters", LONG),
    ("accents and an emoji", UNICODE),
    ("stop words only", STOP_WORDS),
    ("punctuation only", PUNCTUATION),
)


def explanation_problems(scorer: MachineScorer, model_version: str) -> list[str]:
    """The word-level explanation (B.11, B.12) of each text. It is optional: NotImplementedError
    is a scorer that offers no word details, which the service answers with `unavailable`."""
    problems: list[str] = []
    first_batches = 0
    for number, (name, text) in enumerate(EXPLAINED):
        batches: list[None] = []
        try:
            explanation = scorer.explain_words(text, partial(batches.append, None))
        except NotImplementedError:
            if number == 0:
                return []
            continue
        except Exception as error:
            problems.append(f"{name}: explain_words raised {type(error).__name__}: {error}")
            continue
        found = _words_problems(explanation, text, model_version)
        words = getattr(explanation, "words", None) or []
        if not batches and (number == 0 or words):
            found.append(
                "explain_words never called before_batch: it is called before each batch of "
                "model evaluations, the first included (B.12)"
            )
        if len(batches) > MAX_EVALUATIONS:
            found.append(
                f"explain_words called before_batch {len(batches)} times: a batch holds at least "
                f"one model evaluation, and an explanation makes at most {MAX_EVALUATIONS} (B.11)"
            )
        problems += [f"{name}: {problem}" for problem in found]
        if number == 0:
            first_batches = len(batches)
    # The rules of before_batch's exception show only where it is called.
    return problems + (_stop_problems(scorer) if first_batches else [])


def _stop_problems(scorer: MachineScorer) -> list[str]:
    """before_batch's exception comes out at once, and before_batch may be left out."""
    problems = []
    try:
        scorer.explain_words(TEXT, _stop)
        problems.append(
            "explain_words returned although before_batch raised: once T has passed, its "
            "exception stops the explanation at once (B.12)"
        )
    except _Stop:
        pass
    except Exception as error:
        problems.append(
            f"explain_words raised {type(error).__name__} when before_batch raised: "
            "before_batch's own exception must come out"
        )
    try:
        scorer.explain_words(TEXT)
    except Exception as error:
        problems.append(f"explain_words without before_batch raised {type(error).__name__}")
    return problems


def _stop() -> None:
    raise _Stop()


def _words_problems(explanation: object, text: str, model_version: str) -> list[str]:
    if not isinstance(explanation, WordExplanation):
        return [f"explain_words returned {type(explanation).__name__}, not a WordExplanation"]
    problems = []
    if explanation.text_sha256 != text_hash(text):
        problems.append(
            "the explanation's text_sha256 is not the SHA-256 of the text as it was passed in, "
            "before any cleaning or cutting (B.6: the service matches it to the stored text)"
        )
    if explanation.model_version != model_version:
        problems.append(
            f"the explanation names the model {explanation.model_version!r}, not "
            f"{model_version!r}, the version the scorer was built with"
        )
    words = explanation.words
    if len(words) > MAX_WORDS:
        problems.append(f"{len(words)} words: at most {MAX_WORDS} (B.11)")
    for side in ("real", "fake"):
        count = sum(1 for word in words if getattr(word, "direction", None) == side)
        if count > MAX_WORDS_A_SIDE:
            problems.append(f"{count} words towards {side}: at most {MAX_WORDS_A_SIDE} a side")
    for word in words:
        if not isinstance(word, WordWeight):
            problems.append(f"a word is {type(word).__name__}, not a WordWeight")
            continue
        if not isinstance(word.word, str) or not word.word.strip():
            problems.append(f"a word is {word.word!r}")
        if word.direction not in ("real", "fake"):
            problems.append(f"{word.word!r} goes towards {word.direction!r}: real or fake")
        if not _number(word.weight) or not 0 <= word.weight <= 1:
            problems.append(f"{word.word!r} weighs {word.weight!r}: relative, 0 to 1, not points")
    return problems


# ---------------------------------------------------------------- through the service


class _NoSignIn:
    """Checked signed out: any token is refused, and nothing is deleted."""

    def verify(self, token: str):
        raise InvalidToken("signed out")

    def delete_user(self, uid: str) -> None:
        raise InvalidToken("signed out")


def service_problems(scorer: MachineScorer, model_version: str) -> list[str]:
    """The scorer in the public service on the memory store: a check of a pasted text ends with
    its score, and its word-level explanation is given or `unavailable` (B.6). This is where the
    pipeline's own checks of a result run (step 5b), as they do in production."""
    settings = Settings(store="memory", service_role="public", model_version=model_version)
    app = create_app(
        settings,
        verifier=_NoSignIn(),
        store=MemoryStore(),
        pipeline=Pipeline(machine=scorer),
        keys=Keys(),
    )
    client = TestClient(app, raise_server_exceptions=False)
    answer = client.post("/checks", json={"text": TEXT})
    if answer.status_code != 200:
        return [f"POST /checks of a pasted text answered {answer.status_code}: {answer.text}"]
    body = answer.json()
    score = (body.get("result") or {}).get("score")
    if score is None:
        return [f"POST /checks of a pasted text gave no score: {body}"]
    problems = []
    if score.get("model_version") != model_version:
        problems.append(f"the score names the model {score.get('model_version')!r}")
    words = client.get(f"/posts/{body['post_id']}/explanation")
    if words.status_code != 200 or words.json().get("status") not in ("ready", "unavailable"):
        problems.append(
            f"GET /posts/{{post_id}}/explanation answered {words.status_code}: {words.text}"
        )
    return problems
