"""The checks that the Machine Score Lead runs a scorer through (machine_contract.py): a scorer
that keeps the interface passes, and each rule catches a scorer that breaks it."""

from dataclasses import replace

import pytest

from backend.pipeline.interfaces import (
    MachineResult,
    ReasonItem,
    WordExplanation,
    WordWeight,
    text_hash,
)
from backend.pipeline.stubs import StubMachine

from .machine_contract import (
    CASES,
    DOUBTED,
    KNOWN,
    NEW,
    PUNCTUATION,
    STOP_WORDS,
    check_machine_scorer,
)

VERSION = "test-0"
C0 = 50.0
# A table of organisation accounts (B.1): an account's handle, the domain of the organisation
# behind it and that website's rating. It lists the known and the doubted author, not the new
# one, and at one rating, so that the better record is still compared with the worse (FR-MS-2).
LISTED = {
    KNOWN.handle: ("samplecity.example", 80.0),
    DOUBTED.handle: ("samplerumours.example", 80.0),
}


class Reference:
    """A scorer that keeps every rule: S is 100 times the reputation, C comes from the text's
    characters, an account its table lists has its organisation's website rating, and M blends
    them linearly around the reference (S 50, a rating of 50, C0), so each factor's exact
    Shapley value is its own term. Without a table, no post has a website rating."""

    website_weight = 0.2

    def __init__(self, websites=None):
        self.websites = websites or {}

    def content(self, text: str) -> float:
        return 20.0 + 60.0 * (sum(map(ord, text)) % 101) / 100

    def score(self, post, author):
        c = self.content(post.text)
        removed = author is not None and author.reputation is None
        s = None if author is None or removed else 100.0 * author.reputation
        listed = None if s is None else self.websites.get(author.handle)
        source = 0.0 if s is None else 0.4 * (s - 50)
        website = 0.0 if listed is None else self.website_weight * (listed[1] - 50)
        content = 0.6 * (c - C0)
        items = [ReasonItem("content", content, "The words of the post moved the score.")]
        if listed is not None:
            domain, rating = listed
            label = (
                f"The account belongs to the organisation behind {domain}, a website rated "
                f"{rating:g} out of 100."
            )
            items.insert(0, ReasonItem("website", website, label))
        if author is not None:
            label = (
                "The author's record was removed at their request."
                if removed
                else "The author's record moved the score."
            )
            items.insert(0, ReasonItem("source", source, label))
        return MachineResult(
            m=50 + source + website + content,
            c=c,
            s=s,
            website_rating=None if listed is None else listed[1],
            author=author,
            items=items,
            text_sha256=text_hash(post.text),
        )

    def explain_words(self, text, before_batch=None):
        """Two batches for a text with words to weigh; none, and no words, for one without."""
        weighed = [WordWeight("buses", "real", 1.0), WordWeight("free", "fake", 0.4)]
        words = [word for word in weighed if word.word in text.lower()]
        for _ in range(2 if words else 0):
            if before_batch is not None:
                before_batch()
        return WordExplanation(words, VERSION, text_hash(text))


class Broken(Reference):
    """The reference with one twist to every result, or to every explanation."""

    def __init__(self, result=None, words=None, websites=None):
        super().__init__(websites)
        self.twist_result, self.twist_words = result, words

    def score(self, post, author):
        found = super().score(post, author)
        return found if self.twist_result is None else self.twist_result(post, author, found)

    def explain_words(self, text, before_batch=None):
        if self.twist_words is None:
            return super().explain_words(text, before_batch)
        return self.twist_words(self, text, before_batch)


def problems_of(scorer) -> list[str]:
    return check_machine_scorer(scorer, VERSION)


def test_a_scorer_that_keeps_the_interface_has_no_problem():
    assert problems_of(Reference()) == []


def test_a_scorer_without_word_details_has_no_problem():
    class NoWords(Reference):
        def explain_words(self, text, before_batch=None):
            raise NotImplementedError

    assert problems_of(NoWords()) == []


def test_the_stand_in_keeps_every_rule_but_those_of_an_author():
    """stub-0 gives every post M 50 and a content item of 0, without a source score: the rules
    it breaks are the author's, and a real model cannot ship like that."""
    problems = check_machine_scorer(StubMachine(), "stub-0")
    authored = tuple(f"{case.name}: " for case in CASES if case.author is not None)
    assert problems and all(problem.startswith(authored) for problem in problems), problems


def without_an_author(change):
    """A twist applied to the results of posts without an author only."""
    return lambda post, author, found: found if author is not None else change(found)


def with_an_author(change, who=None):
    def twist(post, author, found):
        if author is None or (who is not None and author != who):
            return found
        return change(found)

    return twist


def shifted(found: MachineResult, by: float) -> MachineResult:
    """M moved by `by`, the content item with it, so that the reasons still add up."""
    items = [
        replace(item, effect=item.effect + by) if item.factor == "content" else item
        for item in found.items
    ]
    return replace(found, m=found.m + by, items=items)


SCORE_BREAKS = {
    "the hash of the cleaned text": (
        lambda post, author, found: replace(found, text_sha256=text_hash(post.text.lower())),
        "text_sha256",
    ),
    "a factor the contract cannot carry": (
        lambda post, author, found: replace(
            found, items=[*found.items, ReasonItem("difference", 0.0, "The rest.")]
        ),
        "cannot carry",
    ),
    "a factor twice": (
        lambda post, author, found: replace(
            found, items=[*found.items, ReasonItem("content", 0.0, "Again.")]
        ),
        "twice",
    ),
    "reasons that do not add up to m - 50": (
        lambda post, author, found: replace(found, m=found.m + 0.25),
        "add up",
    ),
    "m above 100": (lambda post, author, found: replace(found, m=101.0), "outside 0 to 100"),
    "m not a number": (lambda post, author, found: replace(found, m=float("nan")), "not a number"),
    "m as text": (lambda post, author, found: replace(found, m="50"), "not a number"),
    "an empty label": (
        lambda post, author, found: replace(
            found, items=[replace(item, label=" ") for item in found.items]
        ),
        "label",
    ),
    "items that are not ReasonItems": (
        lambda post, author, found: replace(
            found, items=[{"factor": "content", "effect": found.m - 50, "label": "x"}]
        ),
        "not a list of ReasonItem",
    ),
    "another author record back": (
        lambda post, author, found: replace(found, author=None),
        "does not come back",
    ),
    "a source score for pasted text": (
        without_an_author(lambda found: replace(found, s=50.0)),
        "no source score",
    ),
    "a source item for pasted text": (
        without_an_author(
            lambda found: replace(found, items=[ReasonItem("source", 0.0, "None."), *found.items])
        ),
        "content item alone",
    ),
    "no source score for an author": (
        with_an_author(lambda found: replace(found, s=None), who=KNOWN),
        "S comes from the reputation",
    ),
    "no source item for an author": (
        with_an_author(
            lambda found: replace(
                found,
                m=found.m - found.items[0].effect,
                items=[item for item in found.items if item.factor == "content"],
            ),
            who=KNOWN,
        ),
        "a source and a content item",
    ),
    "a removed author's record scored": (
        lambda post, author, found: (
            replace(found, s=40.0) if author is not None and author.reputation is None else found
        ),
        "not scored",
    ),
    "a removed author's source item not 0": (
        lambda post, author, found: (
            replace(
                found,
                m=found.m - 3,
                items=[replace(found.items[0], effect=-3.0), found.items[1]],
            )
            if author is not None and author.reputation is None
            else found
        ),
        "a removed author's is 0",
    ),
    "a source effect for an author without a record": (
        with_an_author(
            lambda found: replace(
                found,
                m=found.m + 2,
                items=[replace(found.items[0], effect=2.0), found.items[1]],
            ),
            who=NEW,
        ),
        "the prior 0.5",
    ),
    "a content score that depends on the author": (
        with_an_author(lambda found: replace(found, c=found.c + 1), who=KNOWN),
        "changes with the author",
    ),
    "pasted text scored away from the reference": (
        without_an_author(lambda found: shifted(found, 2.0)),
        "M differs",
    ),
    "a better record with a lower S": (
        with_an_author(lambda found: replace(found, s=10.0), who=KNOWN),
        "a better record scores higher",
    ),
    "a source score that never moves M": (
        with_an_author(
            lambda found: replace(
                found,
                m=found.m - found.items[0].effect,
                items=[replace(found.items[0], effect=0.0), found.items[1]],
            )
        ),
        "a better record raises it",
    ),
    "an exception on a long text": (
        lambda post, author, found: too_long(found) if len(post.text) > 1000 else found,
        "score raised RuntimeError: too long",
    ),
}


def too_long(found):
    raise RuntimeError("too long")


@pytest.mark.parametrize("twist,expected", SCORE_BREAKS.values(), ids=SCORE_BREAKS.keys())
def test_each_rule_of_score_catches_a_scorer_that_breaks_it(twist, expected):
    problems = problems_of(Broken(result=twist))
    assert any(expected in problem for problem in problems), problems


def scored(scorer, who) -> MachineResult:
    """The scorer's result for the post of TEXT by `who`, the first case with that author."""
    case = next(case for case in CASES if case.author == who)
    return scorer.score(case.post, case.author)


def test_a_scorer_whose_table_lists_two_authors_has_no_problem_with_their_website_items():
    """The known and the doubted author's accounts are in the table: their posts have the
    website's rating and a website item, and the scorer keeps every rule."""
    scorer = Reference(websites=LISTED)
    for who in (KNOWN, DOUBTED):
        result = scored(scorer, who)
        assert result.website_rating == 80.0
        assert [item.factor for item in result.items] == ["source", "website", "content"]
    assert problems_of(scorer) == []


class IgnoringTheRecord(Reference):
    """Scores every author with a record as one without a record yet, at the prior 0.5: S and
    the source item do not move with the record."""

    def score(self, post, author):
        if author is None or author.reputation is None:
            return super().score(post, author)
        found = super().score(post, replace(author, reputation=0.5))
        return replace(found, author=author)


def test_the_records_are_still_compared_when_the_table_lists_both_authors_at_one_rating():
    """The better and the worse record have the same website rating in LISTED, so a lower S for
    the better record, or a scorer that ignores the record, is still caught (FR-MS-2)."""
    lower = problems_of(
        Broken(result=SCORE_BREAKS["a better record with a lower S"][0], websites=LISTED)
    )
    assert any("a better record scores higher" in problem for problem in lower), lower
    ignoring = problems_of(IgnoringTheRecord(websites=LISTED))
    assert ignoring and all("(FR-MS-2)" in problem for problem in ignoring), ignoring
    for expected in ("a better record scores higher", "a better record raises it"):
        assert any(expected in problem for problem in ignoring), ignoring


def test_an_author_without_a_record_listed_in_the_table_has_no_problem():
    """The new author's account is in the table: its website's points move its M away from that
    of the posts at the reference, which are compared without it."""
    scorer = Reference(websites={NEW.handle: ("newsite.example", 90.0)})
    assert scored(scorer, NEW).website_rating == 90.0
    assert problems_of(scorer) == []


class HeavierWebsite(Reference):
    """The website weighs twice as much as in the reference: its effect doubled, and M with it."""

    website_weight = 0.4


def test_two_authors_with_different_website_ratings_are_not_compared_by_record():
    """The better record's website is rated 0 and the worse record's 100, which outweighs the
    records: the better record has the lower M, and a scorer may score them so."""
    table = {KNOWN.handle: ("lowrated.example", 0.0), DOUBTED.handle: ("highrated.example", 100.0)}
    scorer = HeavierWebsite(websites=table)
    assert scored(scorer, KNOWN).m < scored(scorer, DOUBTED).m
    assert problems_of(scorer) == []


def with_a_website(rating):
    """A website rating with a website item of 0, so that the reasons still add up to M - 50."""

    def change(found):
        item = ReasonItem("website", 0.0, "The organisation's website moved the score.")
        return replace(found, website_rating=rating, items=[*found.items, item])

    return change


# Each result breaks one rule of the website factor (B.1, interfaces.py: MachineScorer.score) and
# keeps the others; the scorer's table lists the known and the doubted author, not the new one
# (LISTED).
WEBSITE_BREAKS = {
    "a website rating above 100": (
        with_an_author(lambda found: replace(found, website_rating=120.0), who=KNOWN),
        "website_rating is 120.0, outside 0 to 100",
    ),
    "a website rating that is not a number": (
        with_an_author(lambda found: replace(found, website_rating=float("nan")), who=KNOWN),
        "website_rating is nan, not a number",
    ),
    "a website item without a website rating": (
        with_an_author(lambda found: replace(found, website_rating=None), who=KNOWN),
        "the reasons have a website item, but website_rating is None",
    ),
    "a website rating without a website item": (
        with_an_author(lambda found: replace(found, website_rating=70.0), who=NEW),
        "website_rating is 70.0, but the reasons have no website item",
    ),
    "a website rating and item for a post without an author": (
        without_an_author(with_a_website(70.0)),
        "a post without an author has no website rating and no website item (B.1)",
    ),
    "a website rating and item for a removed author": (
        lambda post, author, found: (
            with_a_website(70.0)(found)
            if author is not None and author.reputation is None
            else found
        ),
        "a removed author is not scored (NFR-PR-4), so the post has no website rating",
    ),
}


@pytest.mark.parametrize("twist,expected", WEBSITE_BREAKS.values(), ids=WEBSITE_BREAKS.keys())
def test_each_rule_of_the_website_factor_catches_a_result_that_breaks_it_alone(twist, expected):
    """Every problem found is that rule's: the results break no other."""
    problems = problems_of(Broken(result=twist, websites=LISTED))
    assert problems and all(expected in problem for problem in problems), problems


def words(*found, version=VERSION, batches=1, text=None):
    """An explanation with these (word, direction, weight), after `batches` calls of
    before_batch."""

    def explain(scorer, explained, before_batch):
        for _ in range(batches):
            if before_batch is not None:
                before_batch()
        listed = [WordWeight(*word) for word in found]
        return WordExplanation(listed, version, text_hash(text or explained))

    return explain


def swallowing(scorer, text, before_batch):
    try:
        if before_batch is not None:
            before_batch()
    except Exception:
        pass
    return WordExplanation([], VERSION, text_hash(text))


def needing_before_batch(scorer, text, before_batch):
    before_batch()
    return WordExplanation([], VERSION, text_hash(text))


def failing(scorer, text, before_batch):
    raise RuntimeError("out of memory")


def hashing_the_cut_text(scorer, text, before_batch):
    """Hashes what the model reads, the text cut to its sequence length, not the stored text."""
    if before_batch is not None:
        before_batch()
    return WordExplanation([WordWeight("buses", "real", 1.0)], VERSION, text_hash(text[:600]))


def skipping_before_batch_on_long_texts(scorer, text, before_batch):
    if before_batch is not None and len(text) < 1000:
        before_batch()
    return WordExplanation([WordWeight("buses", "real", 1.0)], VERSION, text_hash(text))


def failing_without_words(scorer, text, before_batch):
    """Fails on a text that the cleaning leaves without a word to weigh."""
    if text in (STOP_WORDS, PUNCTUATION):
        raise ValueError("nothing left to explain")
    return Reference.explain_words(scorer, text, before_batch)


WORDS_BREAKS = {
    "eleven words": (
        words(*[(f"w{n}", "real" if n % 2 else "fake", 0.5) for n in range(11)]),
        "at most 10",
    ),
    "six words on one side": (
        words(*[(f"w{n}", "real", 0.5) for n in range(6)]),
        "at most 5 a side",
    ),
    "a weight above 1": (words(("buses", "real", 1.5)), "0 to 1"),
    "a direction of its own": (words(("buses", "true", 0.5)), "real or fake"),
    "an empty word": (words(("", "real", 0.5)), "a word is ''"),
    "another model version": (words(("buses", "real", 1.0), version="other-1"), "not 'test-0'"),
    "another text's hash": (words(("buses", "real", 1.0), text="Another text."), "text_sha256"),
    "before_batch never called": (words(("buses", "real", 1.0), batches=0), "never called"),
    "more batches than evaluations": (words(("buses", "real", 1.0), batches=501), "501 times"),
    "words of a long text without before_batch": (
        skipping_before_batch_on_long_texts,
        "5,000 characters: explain_words never called before_batch",
    ),
    "the hash of the text the model reads": (
        hashing_the_cut_text,
        "5,000 characters: the explanation's text_sha256",
    ),
    "an error on a text without words": (
        failing_without_words,
        "stop words only: explain_words raised ValueError",
    ),
    "before_batch's exception swallowed": (swallowing, "returned although before_batch raised"),
    "no default for before_batch": (needing_before_batch, "without before_batch raised"),
    "an error": (failing, "explain_words raised RuntimeError: out of memory"),
}


@pytest.mark.parametrize("twist,expected", WORDS_BREAKS.values(), ids=WORDS_BREAKS.keys())
def test_each_rule_of_explain_words_catches_a_scorer_that_breaks_it(twist, expected):
    problems = problems_of(Broken(words=twist))
    assert any(expected in problem for problem in problems), problems


def test_a_scorer_that_never_calls_before_batch_is_told_that_alone():
    """The rules of before_batch's exception cannot be seen where it is never called."""
    problems = problems_of(Broken(words=words(("buses", "real", 1.0), batches=0)))
    assert problems and all("never called before_batch" in p for p in problems), problems


def test_an_explainer_that_fills_its_batches_level_by_level_has_no_problem():
    """SHAP's Partition explainer evaluates the model level by level of its tree of words: more
    than five batches, few of them full, for fewer than 500 evaluations (B.11)."""
    assert problems_of(Broken(words=words(("buses", "real", 1.0), batches=12))) == []


def off_by_a_float32_step(post, author, found):
    return replace(found, m=found.m + 3.8e-6)


def test_reasons_computed_in_float32_still_add_up():
    """One float32 step near 50 is 3.8e-6 of a point, far below what whole points can show."""
    assert problems_of(Broken(result=off_by_a_float32_step)) == []


def test_the_service_check_runs_the_scorer_as_production_does():
    """The service refuses a result the pipeline cannot store (step 5b), and answers an
    explanation that fails with 503 (B.6)."""
    refused = problems_of(Broken(result=SCORE_BREAKS["the hash of the cleaned text"][0]))
    answered = "POST /checks of a pasted text answered 503"
    assert any(problem.startswith(answered) for problem in refused), refused
    failed = problems_of(Broken(words=failing))
    assert any("explanation answered 503" in problem for problem in failed), failed
