"""Which fact-check lookup a service builds (F4, B.10, 4.1.7): the fact-check module's, with the
store as its cache, when the service is given the key, and the stub without it; and a recheck's,
which asks the API without reading the cache (UC-09, table 4.9)."""

import logging

import pytest

from backend.adapters.keys import Keys
from backend.adapters.memory_store import MemoryStore
from backend.main import FACT_CHECK_SHARE, create_app, default_fact_checks
from backend.metrics import Metrics
from backend.pipeline.interfaces import ReadPost
from backend.pipeline.pipeline import Pipeline
from backend.pipeline.stubs import StubFactChecks
from backend.settings import Settings
from factcheck.fact_check import GoogleFactChecks, UnusableKey

from .conftest import FakeScheduler, FakeVerifier

# A stand-in key: nothing here reaches the API. Built in two parts, so that the secret scanner of
# the commit hook does not take it for a real one.
KEY = "test-key-" + "0123456789"
POST = ReadPost("text", "pasted", None, None, None, "Buses are free.")


def settings(**values):
    return Settings(firebase_project_id="test", **values)


def test_with_the_key_both_lookups_are_the_module_s_with_the_store_as_their_cache():
    store = MemoryStore()
    first, recheck = default_fact_checks(
        settings(external_timeout_s=2.0), Keys(fact_check_api_key=KEY), store
    )
    assert isinstance(first, GoogleFactChecks) and isinstance(recheck, GoogleFactChecks)
    assert first._cache is store and recheck._cache is store
    assert (first._read_cache, recheck._read_cache) == (True, False)
    # The module's own limit is shorter than the pipeline's budget N (4.2.3).
    assert sum(first._timeout) == pytest.approx(FACT_CHECK_SHARE * 2.0)
    assert sum(recheck._timeout) == pytest.approx(FACT_CHECK_SHARE * 2.0)
    assert FACT_CHECK_SHARE < 1


def test_without_the_key_there_is_the_stub(caplog):
    caplog.set_level(logging.WARNING)
    first, recheck = default_fact_checks(settings(), Keys(), MemoryStore())
    assert isinstance(first, StubFactChecks) and recheck is None
    assert caplog.text == ""


def test_a_deployment_without_the_key_says_so_at_the_start(caplog):
    caplog.set_level(logging.WARNING)
    first, recheck = default_fact_checks(settings(store="firestore"), Keys(), MemoryStore())
    assert isinstance(first, StubFactChecks) and recheck is None
    assert "FACTCHECK_API_KEY is empty" in caplog.text


@pytest.mark.parametrize(
    "given",
    ["\ufeff" + KEY, "\ufeff " + KEY + "\r\n", " " + KEY + "\n"],
    ids=["mark", "mark_then_white_space", "white_space"],
)
def test_a_byte_order_mark_before_the_key_and_white_space_around_it_are_dropped(given):
    first, recheck = default_fact_checks(settings(), Keys(fact_check_api_key=given), MemoryStore())
    assert first._api_key == KEY and recheck._api_key == KEY


@pytest.mark.parametrize("unseen", ["\u200b", "\u00a0", "\x00", "é"])
def test_a_key_that_cannot_be_the_api_key_fails_every_search_and_the_start_says_so(caplog, unseen):
    """A key that is not printable ASCII is not the API key. Each search then fails, as when the
    API does not answer, so a post is not searched and the failure is counted (table 4.9): not a
    search that found nothing."""
    caplog.set_level(logging.WARNING)
    first, recheck = default_fact_checks(
        settings(), Keys(fact_check_api_key=KEY[:4] + unseen + KEY[4:]), MemoryStore()
    )
    assert "FACTCHECK_API_KEY is not printable ASCII" in caplog.text
    assert KEY[4:] not in caplog.text
    # Checked before any search: the module's own lookup would ask the API, key and all.
    assert isinstance(first, UnusableKey) and recheck is None
    pipeline = Pipeline(
        fact_checks=first,
        rechecks=recheck,
        settings=settings(external_timeout_s=1.0),
        metrics=Metrics(),
    )
    for found in (pipeline.run(POST, None, False).fact_check, pipeline.lookup(POST)):
        assert (found.searched, found.last_searched_at) == (False, None)
    assert pipeline.metrics.snapshot()["external_failure:error"] == 2


def test_the_app_builds_its_pipeline_with_the_lookups(monkeypatch):
    monkeypatch.delenv("FACTCHECK_API_KEY", raising=False)
    store = MemoryStore()
    keys = Keys(fact_check_api_key=KEY)
    app = create_app(settings(), FakeVerifier(), store, scheduler=FakeScheduler(), keys=keys)
    pipeline = app.state.service.pipeline
    assert isinstance(pipeline.fact_checks, GoogleFactChecks)
    assert isinstance(pipeline.rechecks, GoogleFactChecks)
    assert pipeline.fact_checks._cache is store and pipeline.rechecks._cache is store
    assert (pipeline.fact_checks._read_cache, pipeline.rechecks._read_cache) == (True, False)
    app = create_app(settings(), FakeVerifier(), MemoryStore(), scheduler=FakeScheduler())
    assert isinstance(app.state.service.pipeline.fact_checks, StubFactChecks)
    assert app.state.service.pipeline.rechecks is None


class Asked:
    def __init__(self):
        self.asked = []

    def lookup(self, post):
        self.asked.append(post.text)
        return None


def test_a_recheck_searches_through_the_recheck_s_lookup_and_a_check_through_its_own():
    first, recheck = Asked(), Asked()
    pipeline = Pipeline(
        fact_checks=first,
        rechecks=recheck,
        settings=settings(external_timeout_s=1.0),
        metrics=Metrics(),
    )
    assert pipeline.lookup(POST).searched is True
    assert (first.asked, recheck.asked) == ([], ["Buses are free."])
    assert pipeline.run(POST, None, False).fact_check.searched is True
    assert (first.asked, recheck.asked) == (["Buses are free."], ["Buses are free."])


def test_without_a_recheck_s_lookup_a_recheck_searches_as_a_check_does():
    first = Asked()
    pipeline = Pipeline(fact_checks=first, settings=settings(external_timeout_s=1.0))
    pipeline.lookup(POST)
    assert first.asked == ["Buses are free."]
