"""The machine score's interface (system design 4.1.5, B.9 to B.12): what the service hands it, how
its reasons are rounded, the hash of the text it scored, and the stub's word-level explanation."""

import hashlib
import inspect
from dataclasses import asdict

import pytest
from fastapi.testclient import TestClient

from backend.adapters.store import AuthorRecord as StoredAuthor
from backend.main import create_app
from backend.pipeline.interfaces import (
    AuthorRecord,
    MachineResult,
    MachineScorer,
    ReadPost,
    ReasonItem,
    text_hash,
)
from backend.pipeline.pipeline import Pipeline
from backend.pipeline.stubs import StubMachine
from backend.service.posts import holds_result
from backend.service.scoring import Scoring, half_up, machine_points
from backend.settings import Settings

from .conftest import (
    FakeScheduler,
    FakeVerifier,
    ReadingStub,
    agree,
    auth,
    make_store,
    schema_errors,
    settled,
)
from .test_robustness import FOUND_FALSE, FakeFactChecks

BUSES = "https://x.com/sample_city_news/status/1845000000000000000"
BUSES_ID = "x:1845000000000000000"
BUSES_TEXT = "From next month all city buses will be free on weekends."  # what ReadingStub reads
UNREADABLE = "https://x.com/sample_city_news/status/998"  # X does not answer ReadingStub
PASTED = ReadPost("text", "pasted", None, None, None, "Buses are free.")
# Stored records: two posts rated true and one false; a removal whose tombstone kept its counts.
STORED = StoredAuthor("sample_city_news", r=2, s=1, true_count=2, false_count=1)
TOMBSTONE = StoredAuthor("sample_city_news", 3, 1, true_count=3, false_count=1, removed=True)


class Scorer:
    """A machine score with set numbers that offers no word details; it keeps the author each
    call was given and hands it back, or `echo` instead."""

    def __init__(
        self,
        m=50.0,
        items=(("content", 0.0),),
        c=None,
        s=None,
        sha256=None,
        echo=None,
        website_rating=None,
    ):
        self.m, self.items, self.c, self.s, self.sha256 = m, items, c, s, sha256
        self.echo, self.website_rating = echo, website_rating
        self.authors = []

    def score(self, post, author):
        self.authors.append(author)
        return MachineResult(
            m=self.m,
            c=self.m if self.c is None else self.c,
            s=self.s,
            website_rating=self.website_rating,
            author=author if self.echo is None else self.echo,
            items=[ReasonItem(factor, effect, f"The {factor}.") for factor, effect in self.items],
            text_sha256=self.sha256 or text_hash(post.text),
        )

    def explain_words(self, text, before_batch=None):
        raise NotImplementedError


def make(machine, facts=None):
    app = create_app(
        Settings(firebase_project_id="test"),
        FakeVerifier(),
        store=make_store(),
        pipeline=Pipeline(
            reader=ReadingStub(), fact_checks=facts or FakeFactChecks(), machine=machine
        ),
        scheduler=FakeScheduler(),
    )
    # Votes weigh 0.5, not the new-account cap, as the expected blends assume.
    return settled(agree(TestClient(app)))


def effects(result):
    return [(i["factor"], i["effect"]) for i in result["reasons"]["items"]]


def points(m, *items):
    return [i["effect"] for i in machine_points(m, [ReasonItem(f, e, "") for f, e in items])]


def parameters(function):
    return [(p.name, p.kind, p.default) for p in inspect.signature(function).parameters.values()]


# ------------------------------------------------------------------ the interface and the stub


def test_the_stub_scores_50_with_one_content_reason_and_the_hash_of_the_text():
    result = StubMachine().score(PASTED, None)
    assert (result.m, result.c, result.s, result.author) == (50, 50, None, None)
    assert [(i.factor, i.effect) for i in result.items] == [("content", 0)]
    assert result.text_sha256 == hashlib.sha256(b"Buses are free.").hexdigest()
    author = AuthorRecord("sample_city_news", 0.5, 0, 0)
    assert StubMachine().score(PASTED, author).author == author  # handed back as given


def test_the_stubs_explain_words_calls_before_batch_and_finds_no_words():
    calls = []
    explanation = StubMachine().explain_words("Buses are free.", lambda: calls.append("batch"))
    assert calls == ["batch"]
    assert (explanation.words, explanation.model_version) == ([], "stub-0")
    assert explanation.text_sha256 == StubMachine().score(PASTED, None).text_sha256
    assert StubMachine().explain_words("Buses are free.").words == []


def test_an_exception_from_before_batch_stops_the_explanation():
    class OverTime(Exception):
        pass

    def over_time():
        raise OverTime

    with pytest.raises(OverTime):
        StubMachine().explain_words("Buses are free.", over_time)


def test_a_scorer_without_word_details_is_still_a_machine_scorer():
    # What a type checker checks of a MachineScorer, at run time: its two methods, with the same
    # parameters. Scorer offers no word details, so its explain_words raises NotImplementedError.
    methods = [n for n, v in vars(MachineScorer).items() if callable(v) and not n.startswith("_")]
    assert methods == ["score", "explain_words"]
    for scorer in (StubMachine, Scorer):
        for name in methods:
            assert parameters(getattr(scorer, name)) == parameters(getattr(MachineScorer, name))
    machine: MachineScorer = Scorer()
    with pytest.raises(NotImplementedError):
        machine.explain_words("Buses are free.")
    assert make(machine).post("/checks", json={"url": BUSES}).status_code == 200


# ------------------------------------------------------------------ the author's record (B.10)


@pytest.mark.parametrize(
    "stored, body, expected",
    [
        # reputation(2, 1) = (2 + 1) / (2 + 1 + 2)
        (STORED, {"url": BUSES}, AuthorRecord("sample_city_news", 0.6, 2, 1)),
        # No record yet: the prior, reputation(0, 0).
        (None, {"url": BUSES}, AuthorRecord("sample_city_news", 0.5, 0, 0)),
        # UC-12: the score and the API learn that the record was removed, and nothing else.
        (TOMBSTONE, {"url": BUSES}, AuthorRecord("sample_city_news", None, 0, 0)),
        (STORED, {"text": "Buses are free from Monday."}, None),
        (STORED, {"url": UNREADABLE, "page_text": "Text the page shows."}, None),
    ],
    ids=["stored", "new", "removed", "pasted", "page_text"],
)
def test_the_score_and_the_api_get_the_contracts_author_record(stored, body, expected):
    scorer = Scorer()
    client = make(scorer)
    if stored is not None:
        client.app.state.service.store.put_author(stored)
    result = client.post("/checks", json=body).json()["result"]
    assert scorer.authors == [expected]
    assert result["machine"]["author"] == (None if expected is None else asdict(expected))
    assert schema_errors("Result", result) == []


def test_the_post_keeps_the_record_the_service_built_not_the_modules_copy():
    # A module that hands back a reputation on a 0 to 100 scale changes nothing the API returns.
    client = make(Scorer(echo=AuthorRecord("sample_city_news", 60.0, 2, 1)))
    client.app.state.service.store.put_author(STORED)
    client.post("/checks", json={"url": BUSES})
    shown = client.get(f"/posts/{BUSES_ID}")
    assert shown.status_code == 200 and schema_errors("Result", shown.json()) == []
    assert shown.json()["machine"]["author"]["reputation"] == 0.6


# ------------------------------------------------------------------ rounding (B.9)


def test_rounding_is_half_up():
    # Python's round() would give 2, 48, 62 and 0: it rounds a half to the even neighbour.
    assert [half_up(x) for x in (2.5, 48.5, 62.5, 0.5)] == [3, 49, 63, 1]
    assert [half_up(x) for x in (48.3, 51.2, 0.49999999999999994, 0, 100)] == [48, 51, 0, 0, 100]


def test_the_worked_example_of_b9():
    # M 48.3 and the blended index 51.2, from the author's record -6.3, the post text +4.6 and
    # the voters +2.9: rounded once each, 48 and 51; the voters get 51 - 48 = +3, and the other
    # two share 48 - 50 = -2, the missing point going to the larger fractional part (0.7 > 0.6).
    m, blended = half_up(48.3), half_up(51.2)
    machine = points(m, ("source", -6.3), ("content", 4.6))
    assert (m, blended, machine, blended - m) == (48, 51, [-6, 4], 3)
    assert 50 + sum(machine) + (blended - m) == 51


def test_equal_fractional_parts_give_the_point_in_a_fixed_order():
    # 2.5 and -0.5 share 52 - 50; rounded down, 2 and -1; the missing point goes to the source,
    # wherever it is in the list.
    assert points(52, ("source", 2.5), ("content", -0.5)) == [3, -1]
    assert points(52, ("content", -0.5), ("source", 2.5)) == [-1, 3]


def test_the_worked_example_of_b9_with_the_website_rating():
    # B.9's example with the website rating counted: M 48.3, from the author's record -6.3, the
    # website +1.2 and the post text +3.4, and the blended index 51.2. Rounded once each, 48 and
    # 51; the voters get 51 - 48 = +3, and the three machine items share 48 - 50 = -2: rounded
    # down, -7, +1 and +3, one short, and the missing point goes to the largest fractional part,
    # the author's record's 0.7 (the website's is 0.2, the post text's 0.4).
    m, blended = half_up(48.3), half_up(51.2)
    machine = [
        ReasonItem("source", -6.3, ""),
        ReasonItem("website", 1.2, ""),
        ReasonItem("content", 3.4, ""),
    ]
    crowd = {"effect": blended - m, "label": "Most weighted votes say Real."}
    shown = Scoring.reasons(machine_points(m, machine), crowd, shown=True)
    assert [(i["factor"], i["effect"]) for i in shown["items"]] == [
        ("source", -6),
        ("website", 1),
        ("content", 3),
        ("crowd", 3),
    ]
    assert shown["baseline"] + sum(i["effect"] for i in shown["items"]) == blended == 51


@pytest.mark.parametrize(
    "m, items, expected",
    [
        # The source's and the website's 0.5 are equal: the point goes to the source.
        (52, (("source", 0.5), ("website", 0.5), ("content", 1.0)), [1, 0, 1]),
        (52, (("content", 1.0), ("website", 0.5), ("source", 0.5)), [1, 0, 1]),
        # The website's and the post text's 0.5 are equal: the point goes to the website.
        (52, (("source", 1.0), ("website", 0.5), ("content", 0.5)), [1, 1, 0]),
        (52, (("content", 0.5), ("source", 1.0), ("website", 0.5)), [0, 1, 1]),
        # All three are equal and two points are missing: the source and the website get them.
        (52, (("content", 0.5), ("website", 0.5), ("source", 0.5)), [0, 1, 1]),
        (49, (("content", -0.5), ("website", -0.5), ("source", -0.5)), [-1, 0, 0]),
    ],
)
def test_equal_fractional_parts_of_three_items_are_served_source_website_content(
    m, items, expected
):
    # Wherever the items are in the list.
    assert points(m, *items) == expected


def test_negative_effects_are_rounded_down_too():
    # -5.6 and -3.7 share 41 - 50: rounded down, -6 and -4, and the missing point goes to the
    # larger fractional part (0.4); rounded one by one they would add up to -10.
    assert points(half_up(40.7), ("source", -5.6), ("content", -3.7)) == [-5, -4]


def test_effects_that_cannot_share_m_minus_50_are_refused():
    with pytest.raises(ValueError):
        points(54)
    with pytest.raises(ValueError):
        points(50, ("content", 4.0))


def test_a_check_shows_m_c_and_s_rounded_and_reasons_that_add_up():
    client = make(Scorer(m=48.3, c=61.7, s=32.5, items=(("source", -6.3), ("content", 4.6))))
    result = client.post("/checks", json={"url": BUSES}).json()["result"]
    assert schema_errors("Result", result) == []
    assert (result["machine"]["m"], result["machine"]["c"], result["machine"]["s"]) == (48, 62, 33)
    assert effects(result) == [("source", -6), ("content", 4)]
    assert result["score"]["trust_index"] == result["score"]["blended_index"] == 48


def test_votes_blend_with_m_unrounded():
    # M 68.4 shows as 68. One Real vote of weight 0.5 at k = 40 takes the blend from 68.4 to
    # 68.79, shown as 69, so the voters' item is +1; from 68 the blend would be 68.40, shown as 68.
    client = make(Scorer(m=68.4, items=(("content", 18.4),)))
    post_id = client.post("/checks", json={"text": "Buses are free from Monday."}).json()["post_id"]
    url = f"/posts/{post_id}/vote"
    vote = client.post(url, json={"vote": "real"}, headers=auth("tok-alice")).json()
    assert vote["score"]["blended_index"] == 69
    assert effects(vote) == [("content", 18), ("crowd", 1)]


def test_with_a_fact_check_the_blended_index_is_still_rounded_by_the_rule():
    # M 62.5 is 63 half up; 4.25 and 8.25 share 13 with a tie, which goes to the source; voting
    # is closed, so the crowd's item (0) is shown, and the reasons add up to the blended index.
    scorer = Scorer(m=62.5, items=(("source", 4.25), ("content", 8.25)))
    client = make(scorer, facts=FakeFactChecks(found=FOUND_FALSE))
    result = client.post("/checks", json={"url": BUSES}).json()["result"]
    assert schema_errors("Result", result) == []
    score = result["score"]
    assert (score["trust_index"], score["basis"], score["blended_index"]) == (10, "fact_check", 63)
    assert effects(result) == [("source", 5), ("content", 8), ("crowd", 0)]


# ------------------------------------------------------------------ the text scored (4.1.5)


def test_the_hash_of_the_text_scored_is_kept_with_the_post_and_never_returned():
    client = make(Scorer())
    response = client.post("/checks", json={"url": BUSES})
    post_id = response.json()["post_id"]
    record = client.app.state.service.store.get_post(post_id)
    assert record.text_sha256 == hashlib.sha256(BUSES_TEXT.encode("utf-8")).hexdigest()
    assert "text_sha256" not in response.text
    assert "text_sha256" not in client.get(f"/posts/{post_id}").text


def test_a_score_of_another_text_fails_the_check_and_stores_no_result():
    # Objective O3: the text the model scored is the post's.
    client = make(Scorer(sha256=text_hash("Another text.")))
    response = client.post("/checks", json={"url": BUSES})
    assert response.status_code == 503 and response.json()["code"] == "service_unavailable"
    service = client.app.state.service
    # 4.2.2: only the registration is left, which holds no result.
    assert not holds_result(service.store.get_post(BUSES_ID))
    assert service.store.entries_of(BUSES_ID) == []
    assert client.get(f"/posts/{BUSES_ID}").status_code == 404
    assert service.metrics.snapshot()["check_attempt_failed:error"] == 1


def test_reasons_that_cannot_add_up_fail_the_check():
    response = make(Scorer(m=54, items=())).post("/checks", json={"url": BUSES})
    assert response.status_code == 503 and response.json()["code"] == "service_unavailable"


@pytest.mark.parametrize(
    "items",
    [
        (("source", 2.0), ("difference", 2.0)),  # B.10's item of its own, which has no factor
        (("content", 2.0), ("content", 2.0)),  # one factor twice
        (("content", 4.0), ("crowd", 0.0)),  # the crowd's item is the service's
    ],
    ids=["unnamed", "repeated", "crowd"],
)
def test_reasons_the_contract_cannot_carry_fail_the_check_and_store_no_result(items):
    # Each set adds up to 54 - 50, so only its factors fail it.
    client = make(Scorer(m=54, items=items))
    response = client.post("/checks", json={"url": BUSES})
    assert response.status_code == 503 and response.json()["code"] == "service_unavailable"
    assert not holds_result(client.app.state.service.store.get_post(BUSES_ID))
    assert client.app.state.service.store.entries_of(BUSES_ID) == []


WITH_THE_WEBSITE = (("source", 1.0), ("website", 2.0), ("content", 1.0))


@pytest.mark.parametrize(
    "rating, items",
    [
        (None, WITH_THE_WEBSITE),
        (70.0, (("source", 2.0), ("content", 2.0))),
        (120.0, WITH_THE_WEBSITE),
        (float("nan"), WITH_THE_WEBSITE),
        (True, WITH_THE_WEBSITE),
    ],
    ids=["item_without_rating", "rating_without_item", "above_100", "nan", "bool"],
)
def test_a_website_item_and_its_rating_come_together_or_the_check_fails(rating, items):
    # B.1: a result has a website item exactly when it has a website rating, from 0 to 100. Each
    # set adds up to 54 - 50, so only the website fails it, and nothing is stored (step 5b).
    client = make(Scorer(m=54, items=items, website_rating=rating))
    response = client.post("/checks", json={"url": BUSES})
    assert response.status_code == 503 and response.json()["code"] == "service_unavailable"
    assert not holds_result(client.app.state.service.store.get_post(BUSES_ID))
    assert client.app.state.service.store.entries_of(BUSES_ID) == []


def test_a_check_with_a_website_rating_keeps_it_and_shows_the_website_item():
    # M 55.5 is 56 half up. The source, the website and the post text share 56 - 50 = 6: rounded
    # down 1, 1 and 3, and the missing point goes to the source, whose fractional part, 0.25,
    # the website's equals (B.9).
    items = (("source", 1.25), ("website", 1.25), ("content", 3.0))
    client = make(Scorer(m=55.5, c=60.0, s=58.0, items=items, website_rating=80.0))
    result = client.post("/checks", json={"url": BUSES}).json()["result"]
    assert schema_errors("Result", result) == []
    assert effects(result) == [("source", 2), ("website", 1), ("content", 3)]
    assert result["score"]["trust_index"] == result["score"]["blended_index"] == 56
    shown = client.get(f"/posts/{BUSES_ID}").json()
    assert schema_errors("Result", shown) == []
    assert shown["machine"]["website_rating"] == result["machine"]["website_rating"] == 80.0
    assert effects(shown) == effects(result)


def test_a_scored_post_always_has_its_reasons():
    client = make(Scorer(m=54, items=(("content", 4.0),)))
    first = client.post("/checks", json={"url": BUSES}).json()
    again = client.post("/checks", json={"url": BUSES}).json()
    shown = client.get(f"/posts/{first['post_id']}").json()
    for result in (first["result"], again["result"], shown):
        # The reasons come with the score, so the result has no state for them (4.1.3).
        assert "reasons_status" not in result and effects(result) == [("content", 4)]
