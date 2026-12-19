"""The lookup over the Fact Check Tools API (F4; system design 4.2.3.6, B.10, table 4.9): what it
sends, what it makes of the answer, what it keeps in the cache (FR-FC-4), and how it fails. No
network: the HTTP session is a stand-in, or a real requests.Session whose transport answers
itself."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl, urlsplit

import pytest
import requests
from requests.adapters import BaseAdapter
from requests.structures import CaseInsensitiveDict

from backend.adapters.memory_store import MemoryStore
from backend.adapters.store import CacheEntry, StoreUnavailable
from backend.metrics import Metrics
from backend.pipeline.interfaces import ReadPost
from backend.pipeline.pipeline import Pipeline, check_fact_check, not_searched
from backend.settings import Settings
from backend.times import iso
from factcheck import fact_check
from factcheck.fact_check import (
    API_URL,
    KEEP_AT_MOST,
    MAX_QUERY,
    FactCheckUnavailable,
    GoogleFactChecks,
    claim_hash,
    claim_query,
    keep_for,
    main,
)

NOW = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)
# A stand-in key: nothing here reaches the API. Built in two parts, so that the secret scanner of
# the commit hook does not take it for a real one.
KEY = "test-key-" + "0123456789"
CLAIM = "COVID-19 vaccines cause infertility"
URL = "https://factdesk.example/checks/vaccines-infertility"


def post(text):
    return ReadPost("text", "pasted", None, None, None, text)


def claim(text=CLAIM, rating="False", url=URL, day="2026-03-05T00:00:00Z", **review):
    found = {
        "publisher": {"name": "Sample Fact Desk", "site": "factdesk.example"},
        "url": url,
        "title": "Do the vaccines cause infertility?",
        "reviewDate": day,
        "textualRating": rating,
        "languageCode": "en",
    }
    found.update(review)
    return {"text": text, "claimant": "Social media posts", "claimReview": [found]}


class Answer:
    def __init__(self, body=None, status=200, headers=None, not_json=False):
        self.status_code = status
        self.headers = CaseInsensitiveDict(headers or {})
        self._body = {"claims": []} if body is None else body
        self._not_json = not_json

    def json(self):
        if self._not_json:
            raise requests.exceptions.JSONDecodeError("Expecting value", "<html>", 0)
        return self._body


class Session:
    """Answers each request with the next answer, and keeps what was asked."""

    def __init__(self, *answers, error=None):
        self.answers = list(answers)
        self.error = error
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.error is not None:
            raise self.error
        return self.answers.pop(0)


def answering(*claims, headers=None):
    return Session(Answer({"claims": list(claims)}, headers=headers))


def lookups(session, cache=None, **options):
    return GoogleFactChecks(
        KEY, cache, session_factory=lambda: session, clock=lambda: NOW, **options
    )


class Transport(BaseAdapter):
    """requests' own path to the network, ending here: it keeps each prepared request and answers
    with a status, headers and a body, or raises."""

    def __init__(self, status=200, body=b'{"claims": []}', headers=None, error=None):
        super().__init__()
        self.status, self.body, self.headers, self.error = status, body, headers or {}, error
        self.sent = []

    def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
        self.sent.append((request, timeout))
        if self.error is not None:
            raise self.error(request)
        response = requests.Response()
        response.status_code = self.status
        response._content = self.body
        response.headers = CaseInsensitiveDict(self.headers)
        response.url = request.url
        response.request = request
        return response

    def close(self):
        pass


def over(transport):
    def session():
        made = requests.Session()
        made.mount("https://", transport)
        made.mount("http://", transport)
        return made

    return session


# What is sent.


def test_the_key_travels_in_a_header_and_never_in_the_address():
    transport = Transport()
    found = GoogleFactChecks(KEY, session_factory=over(transport), timeout_s=1.5)
    assert found.lookup(post("Bill Gates put microchips in vaccines #truth @someone")) is None
    [(request, timeout)] = transport.sent
    assert request.method == "GET"
    assert request.url.startswith(API_URL + "?")
    assert KEY not in request.url and "key=" not in request.url.lower()
    assert request.headers["X-Goog-Api-Key"] == KEY
    assert dict(parse_qsl(urlsplit(request.url).query)) == {
        "query": "Bill Gates put microchips in vaccines truth someone",
        "languageCode": "en",
        "pageSize": "10",
    }
    # The module's own limit, connecting and reading together, stays within what it was given.
    assert sum(timeout) == pytest.approx(1.5)


def test_a_redirect_is_not_followed_so_the_key_reaches_no_other_host():
    transport = Transport(status=302, headers={"Location": "https://elsewhere.example/claims"})
    found = GoogleFactChecks(KEY, session_factory=over(transport))
    with pytest.raises(FactCheckUnavailable, match="answered 302"):
        found.lookup(post(CLAIM))
    assert [request.url.split("?")[0] for request, _ in transport.sent] == [API_URL]


def failing_with_the_address(request):
    return requests.exceptions.ConnectionError(
        f"HTTPSConnectionPool(host='factchecktools.googleapis.com', port=443): Max retries "
        f"exceeded with url: {request.path_url} key={KEY}"
    )


@pytest.mark.parametrize("error", [failing_with_the_address, requests.exceptions.ReadTimeout])
def test_an_error_names_no_address_no_text_and_no_key(error):
    transport = Transport(error=error)
    found = GoogleFactChecks(KEY, session_factory=over(transport))
    with pytest.raises(FactCheckUnavailable) as raised:
        found.lookup(post("Secret plans: COVID-19 vaccines cause infertility"))
    shown = f"{raised.value!s} {raised.value!r}"
    for part in (KEY, "Secret plans", "claims:search", "googleapis"):
        assert part not in shown
    assert raised.value.__cause__ is None and raised.value.__suppress_context__ is True


def test_a_key_the_http_library_refuses_is_not_quoted_either():
    """requests quotes a header value it refuses (a line end in it) in its error."""
    found = GoogleFactChecks(KEY + "\n", session_factory=over(Transport()))
    with pytest.raises(FactCheckUnavailable, match="InvalidHeader") as raised:
        found.lookup(post(CLAIM))
    assert KEY not in f"{raised.value!s} {raised.value!r}"


# What the HTTP library logs. The services write its WARNINGs to their log as they are
# (backend/logs.py), and their log keeps no post text.

ASKED = "/v1alpha1/claims:search?query=Zqxv+ferries+are+free+from+Monday&languageCode=en"


@pytest.mark.parametrize(
    "after",
    [
        "",
        # The error the record carries quotes the header lines from the one that does not parse,
        # and an answer can name the address asked in one of them.
        f"Content-Location: {ASKED}\r\n",
        # As a repr, so a line end is \r\n there, and the line after it is no part of the address.
        f"Content-Location: {ASKED}\r\nX-Request-Id: r-42\r\n",
    ],
    ids=["no_other_line", "the_address", "the_address_then_another_line"],
)
def test_the_http_librarys_warning_leaves_out_the_query_which_is_the_posts_text(
    monkeypatch, caplog, after
):
    """urllib3 logs, at WARNING, the address it asked, query and all, when an answer's header
    lines do not parse, with the error. Here the API answers with a header line that has no colon,
    through a socket in memory."""
    import io
    import logging
    import socket

    import urllib3.connection

    from backend.logs import JsonLines

    class Answering:
        """A connection's socket: it answers what it is sent with an empty search."""

        def __init__(self):
            self.sent = b""

        def sendall(self, data):
            self.sent += bytes(data)

        def makefile(self, *args, **kwargs):
            body = b'{"claims": []}'
            head = (
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\nConnection: close\r\n"
                f"X-Broken header line without colon\r\n{after}\r\n"
            )
            return io.BytesIO(head.encode("latin-1") + body)

        def settimeout(self, timeout):
            pass

        def gettimeout(self):
            return None

        def setsockopt(self, *args):
            pass

        def shutdown(self, how):
            pass

        def close(self):
            pass

    def connect(self):
        self.sock = Answering()
        self.is_verified = True

    def unreachable(*args, **kwargs):
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    def session():
        made = requests.Session()
        made.trust_env = False
        return made

    monkeypatch.setattr(socket, "getaddrinfo", unreachable)
    monkeypatch.setattr(socket, "create_connection", unreachable)
    for connection in (urllib3.connection.HTTPConnection, urllib3.connection.HTTPSConnection):
        monkeypatch.setattr(connection, "connect", connect)
    found = GoogleFactChecks(KEY, session_factory=session)
    with caplog.at_level(logging.WARNING):
        assert found.lookup(post("Zqxv ferries are free from Monday")) is None
    records = [record for record in caplog.records if record.name.startswith("urllib3")]
    warned = [record.getMessage() for record in records]
    assert len(warned) == 1 and warned[0].startswith("Failed to parse headers (url="), warned
    assert "factchecktools.googleapis.com:443/v1alpha1/claims:search?<query>)" in warned[0]
    # The error's text stays, without the query, in the message, the line after the address too.
    stays = ["HeaderParsingError", "X-Broken header line"]
    if "X-Request-Id" in after:
        stays.append(r"\r\nX-Request-Id: r-42")
    assert [part for part in stays if part not in warned[0]] == [], warned[0]
    logged = json.dumps(JsonLines().payload(records[0]))
    assert [part for part in ("Zqxv", "ferries", KEY) if part in caplog.text + logged] == []


def test_the_connection_pools_warning_leaves_out_the_query_too(caplog):
    """urllib3's pool logs, at WARNING, a retry after a broken connection with the path and query
    it asked, on a logger of its own."""
    import logging

    GoogleFactChecks(KEY, session_factory=over(Transport()))
    with caplog.at_level(logging.WARNING):
        logging.getLogger("urllib3.connectionpool").warning(
            "Retrying (%r) after connection broken by '%r': %s",
            "Retry(total=1, connect=None, read=False, redirect=None, status=None)",
            "ProtocolError('Connection aborted.')",
            ASKED,
        )
    assert "after connection broken by" in caplog.text
    assert "/v1alpha1/claims:search?<query>" in caplog.text and "Zqxv" not in caplog.text


def test_an_error_already_written_out_on_a_record_keeps_no_query():
    """A record whose error was written out already (`exc_text`, which a formatter adds to the
    message) keeps none of the query."""
    import logging

    record = logging.LogRecord(
        "urllib3.connection", logging.WARNING, __file__, 1, "warned", (), None
    )
    record.exc_text = f"Traceback (most recent call last):\nHeaderParsingError: {ASKED}"
    assert fact_check.LEFT_OUT.filter(record)
    assert "Zqxv" not in logging.Formatter().format(record)
    assert record.getMessage().endswith("HeaderParsingError: /v1alpha1/claims:search?<query>")


def test_a_marker_another_filter_put_in_the_query_does_not_end_it():
    """Another filter on the same logger, one that leaves a chain node's address out, may run
    first and put its marker where a word of the post was: the rest of the query is left out
    all the same, and a second pass leaves the record as it is."""
    import logging

    asked = ASKED.replace("Zqxv", "She+<CHAIN_RPC_URL>+said+Zqxv")
    record = logging.LogRecord(
        "urllib3.connection",
        logging.WARNING,
        __file__,
        1,
        "Failed to parse headers (url=%s): %s",
        (f"https://factchecktools.googleapis.com:443{asked}", "broken"),
        None,
    )
    assert fact_check.LEFT_OUT.filter(record)
    once = record.getMessage()
    assert [word for word in ("She", "said", "Zqxv", "Monday") if word in once] == []
    assert "claims:search?<query>): broken" in once
    assert fact_check.LEFT_OUT.filter(record) and record.getMessage() == once


def test_a_record_that_names_no_search_is_left_as_it_is(caplog, monkeypatch):
    import logging

    GoogleFactChecks(KEY, session_factory=over(Transport()))
    # This filter alone: another module's filter on the same logger, such as one that leaves a
    # chain node's address out, may rewrite every record, whatever it names.
    monkeypatch.setattr(logging.getLogger("urllib3.connection"), "filters", [fact_check.LEFT_OUT])
    with caplog.at_level(logging.WARNING):
        try:
            raise ValueError("an error of another request")
        except ValueError:
            logging.getLogger("urllib3.connection").warning(
                "Failed to parse headers (url=%s): %s",
                "https://other.invalid/v1/items?page=2",
                "an error of another request",
                exc_info=True,
            )
    [record] = [record for record in caplog.records if record.name == "urllib3.connection"]
    assert record.args and record.exc_info is not None
    assert record.getMessage().endswith(
        "(url=https://other.invalid/v1/items?page=2): an error of another request"
    )


@pytest.mark.parametrize(
    "answer",
    [
        Answer(status=400),
        Answer(status=403),
        Answer(status=429),
        Answer(status=500),
        Answer(status=503),
        Answer(not_json=True),
        Answer(body=["not", "an", "object"]),
    ],
)
def test_an_answer_that_is_not_claims_fails_the_lookup(answer):
    with pytest.raises(FactCheckUnavailable):
        lookups(Session(answer)).lookup(post(CLAIM))


def test_the_pipeline_marks_a_failed_lookup_not_searched():
    session = Session(Answer(status=403))
    pipeline = Pipeline(
        fact_checks=lookups(session),
        settings=Settings(firebase_project_id="test", external_timeout_s=1.0),
        metrics=Metrics(),
    )
    assert pipeline.lookup(post(CLAIM), NOW) == not_searched()
    assert pipeline.metrics.snapshot()["external_failure:error"] == 1


def test_the_repr_never_shows_the_key():
    found = GoogleFactChecks(KEY, MemoryStore())
    assert KEY not in repr(found)
    assert KEY not in repr(Pipeline(fact_checks=found))


def test_a_lookup_needs_a_key():
    with pytest.raises(ValueError, match="FACTCHECK_API_KEY"):
        GoogleFactChecks("")


# What the post's text becomes.


def test_the_query_leaves_out_links_handles_and_tags():
    text = (
        "BREAKING https://t.co/AbC123 #Vaccines cause @someone infertility "
        "www.example.com/a pic.twitter.com/xyz t.co/q (HTTP://EXAMPLE.COM/b)"
    )
    assert claim_query(text) == "BREAKING Vaccines cause someone infertility ("


def test_a_word_that_ends_like_a_short_link_stays():
    assert claim_query("The robot.co/op said so") == "The robot.co/op said so"


def test_a_long_text_is_cut_between_words():
    text = " ".join(["infertility"] * 100)
    query = claim_query(text)
    assert len(query) <= MAX_QUERY
    assert text.startswith(query) and not query.endswith(" ")
    assert set(query.split()) == {"infertility"}


def test_a_post_with_nothing_to_search_finds_nothing_without_asking():
    session = Session()
    assert lookups(session).lookup(post("https://t.co/AbC123 #  @")) is None
    assert session.calls == []


# What the answer becomes.


@pytest.fixture
def verdicts(monkeypatch):
    """Verdicts on, as once the evaluation sample has set their threshold (4.2.3.6)."""
    monkeypatch.setattr(fact_check, "VERDICTS", True)


def test_no_verdict_applies_until_the_evaluation_sample_sets_the_threshold():
    """A post that repeats a false claim supports it, and the fact-check is shown as related only:
    its rating, mapped, changes no score (state 08)."""
    assert fact_check.VERDICTS is False
    found = lookups(answering(claim())).lookup(post("COVID-19 vaccines cause infertility."))
    assert (found.found, found.applies, found.stance, found.mapped_score) == (
        True,
        False,
        "supports",
        10,
    )
    check_fact_check(found)


def test_through_the_pipeline_a_supported_claim_is_a_related_fact_check():
    pipeline = Pipeline(
        fact_checks=lookups(answering(claim())),
        settings=Settings(firebase_project_id="test", external_timeout_s=1.0),
        metrics=Metrics(),
    )
    found = pipeline.lookup(post(CLAIM), NOW)
    assert (found.found, found.applies, found.searched) == (True, False, True)
    assert (found.stance, found.rating_text, found.mapped_score) == ("supports", "False", 10)
    assert found.last_searched_at == iso(NOW)


def test_a_post_that_repeats_a_false_claim_takes_its_verdict(verdicts):
    found = lookups(answering(claim())).lookup(post("COVID-19 vaccines cause infertility."))
    assert found is not None
    assert (found.found, found.applies, found.stance) == (True, True, "supports")
    assert (found.rating_text, found.mapped_score) == ("False", 10)
    assert found.claim_text == CLAIM
    assert found.claim_hash == claim_hash(CLAIM)
    assert (found.publisher, found.review_url, found.review_date) == (
        "Sample Fact Desk",
        URL,
        "2026-03-05",
    )
    # The pipeline sets these two; the module leaves them at their defaults (B.10).
    assert (found.searched, found.last_searched_at) == (True, None)
    check_fact_check(found)


@pytest.mark.parametrize(
    "text",
    [
        "COVID-19 vaccines do not cause infertility",
        # Two negations against none: an even count is still a denial, not a repeat.
        "No, COVID-19 vaccines don't cause infertility",
    ],
)
def test_a_post_that_denies_the_claim_refutes_it_and_takes_no_verdict(verdicts, text):
    found = lookups(answering(claim())).lookup(post(text))
    assert (found.found, found.applies, found.stance) == (True, False, "refutes")
    check_fact_check(found)


@pytest.mark.parametrize(
    "text",
    [
        "Do COVID-19 vaccines cause infertility?",
        'They said "COVID-19 vaccines cause infertility"',
        "They said \u201cCOVID-19 vaccines cause infertility\u201d",
        "The hoax that COVID-19 vaccines cause infertility",
        "COVID-19 vaccines cause infertility in 2021",
        "COVID-19 vaccines cause infertility, rashes and headaches in older patients",
    ],
)
def test_a_post_that_asks_quotes_disputes_or_differs_is_unclear_and_takes_no_verdict(
    verdicts, text
):
    found = lookups(answering(claim())).lookup(post(text))
    assert (found.found, found.applies, found.stance) == (True, False, "unclear")
    check_fact_check(found)


def test_a_double_negation_is_not_taken_for_support(verdicts):
    session = answering(claim(text="Vaccines are not safe"))
    found = lookups(session).lookup(post("It is not true that vaccines are not safe"))
    assert (found.found, found.applies, found.stance) == (True, False, "unclear")


def test_a_verdict_applies_from_the_threshold_up(verdicts):
    """Six words of the post against the claim's four: 2 * 4 / 10 is 0.8, the threshold."""
    found = lookups(answering(claim())).lookup(
        post("COVID-19 vaccines cause infertility among women")
    )
    assert (found.stance, found.applies) == ("supports", True)
    check_fact_check(found)


def test_a_rating_outside_the_table_is_shown_and_changes_nothing(verdicts):
    found = lookups(answering(claim(rating="Missing context"))).lookup(post(CLAIM))
    assert (found.stance, found.applies) == ("supports", False)
    assert (found.rating_text, found.mapped_score) == ("Missing context", None)
    check_fact_check(found)


def test_a_review_without_a_rating_is_shown_and_changes_nothing(verdicts):
    found = lookups(answering(claim(rating=None))).lookup(post(CLAIM))
    assert (found.rating_text, found.mapped_score, found.applies) == (None, None, False)


@pytest.mark.parametrize(
    "text",
    [
        "The election was rigged in 2020",
        # Two of its five words are the post's: 2 * 2 / 9 is under a half.
        "Flu vaccines cause headaches in adults",
    ],
)
def test_a_claim_that_shares_less_than_half_is_not_found(text):
    assert lookups(answering(claim(text=text))).lookup(post(CLAIM)) is None


def test_the_most_similar_claim_is_the_one_returned():
    session = answering(
        claim(text="Vaccines cause infertility in cattle", url="https://a.example/1"),
        claim(text=CLAIM, url="https://a.example/2"),
    )
    assert lookups(session).lookup(post(CLAIM)).review_url == "https://a.example/2"


def test_between_equal_matches_a_rating_in_the_table_then_the_latest_review_wins():
    session = answering(
        claim(rating="Needs context", day="2026-06-01T00:00:00Z", url="https://a.example/1"),
        claim(rating="False", day="2026-01-01T00:00:00Z", url="https://a.example/2"),
        claim(rating="Mostly false", day="2026-03-01T00:00:00Z", url="https://a.example/3"),
        claim(rating="False", day="2026-02-01T00:00:00Z", url="https://a.example/4"),
    )
    assert lookups(session).lookup(post(CLAIM)).review_url == "https://a.example/3"


def test_reviews_without_a_claim_a_web_link_or_in_another_language_are_left_out():
    session = answering(
        claim(text=""),
        claim(url=None),
        claim(url="javascript:alert(1)"),
        claim(languageCode="ms"),
        "not a claim",
        {"text": CLAIM, "claimReview": ["not a review"]},
        claim(url="https://a.example/kept", languageCode="en-GB"),
    )
    found = lookups(session).lookup(post(CLAIM))
    assert found.review_url == "https://a.example/kept"


def test_a_review_without_a_usable_day_has_none():
    found = lookups(answering(claim(day="soon"))).lookup(post(CLAIM))
    assert found.review_date is None
    check_fact_check(found)


def test_the_publisher_s_site_stands_in_for_a_missing_name():
    found = lookups(answering(claim(publisher={"site": "factdesk.example"}))).lookup(post(CLAIM))
    assert found.publisher == "factdesk.example"


# What is kept (FR-FC-4).


class Cache:
    def __init__(self, entry=None, fail_get=False, fail_put=False):
        self.entry, self.fail_get, self.fail_put = entry, fail_get, fail_put
        self.gets, self.puts = [], []

    def get_cache(self, key):
        self.gets.append(key)
        if self.fail_get:
            raise StoreUnavailable("the store did not answer")
        return self.entry if self.entry is not None and self.entry.claim_hash == key else None

    def put_cache(self, entry):
        self.puts.append(entry)
        if self.fail_put:
            raise StoreUnavailable("the store did not answer")


def kept(query=CLAIM, results=None, expires=NOW + timedelta(hours=1)):
    reviews = fact_check.reviews_of({"claims": [claim()]}) if results is None else results
    return CacheEntry(claim_hash(query), query, reviews, iso(NOW), iso(expires))


def test_a_fresh_entry_answers_without_asking_the_api():
    session, cache = Session(), Cache(kept())
    found = lookups(session, cache).lookup(post(CLAIM))
    assert session.calls == []
    assert (found.claim_text, found.stance, found.rating_text, found.mapped_score) == (
        CLAIM,
        "supports",
        "False",
        10,
    )
    assert found == lookups(answering(claim())).lookup(post(CLAIM))


@pytest.mark.parametrize(
    "entry",
    [
        kept(expires=NOW),
        kept(expires=NOW - timedelta(seconds=1)),
        replace(kept(), query_text="Vaccines cause autism"),
        replace(kept(), query_text=None),
        replace(kept(), expires_at="not a time"),
        replace(kept(), expires_at="2026-12-19T09:00:00"),
        replace(kept(), results="not a list"),
        kept(results=[{"claim_text": CLAIM}]),
        kept(results=[{"claim_text": CLAIM, "review_url": URL, "review_date": 5}]),
        kept(results=[{"claim_text": CLAIM, "review_url": URL, "review_date": "2026-3-5"}]),
        kept(results=["not a review"]),
    ],
)
def test_a_stale_or_foreign_entry_is_a_miss(entry):
    session, cache = answering(claim(url="https://a.example/asked")), Cache(entry)
    found = lookups(session, cache).lookup(post(CLAIM))
    assert found.review_url == "https://a.example/asked" and len(session.calls) == 1


def test_queries_with_the_same_words_share_an_entry():
    session, cache = Session(), Cache(kept())
    found = lookups(session, cache).lookup(post("covid 19: Vaccines cause infertility?"))
    assert found.found is True and session.calls == []
    # The stance is the post's own: this one asks.
    assert (found.stance, found.applies) == ("unclear", False)


def test_a_cached_search_that_found_nothing_answers_too():
    session, cache = Session(), Cache(kept(results=[]))
    assert lookups(session, cache).lookup(post(CLAIM)) is None
    assert session.calls == []


def test_a_recheck_never_reads_the_cache_but_keeps_what_it_may():
    session = answering(claim(), headers={"Cache-Control": "max-age=600"})
    cache = Cache(kept())
    found = lookups(session, cache, read_cache=False).lookup(post(CLAIM))
    assert (found.claim_text, found.stance) == (CLAIM, "supports")
    assert cache.gets == [] and len(session.calls) == 1
    [entry] = cache.puts
    assert entry.expires_at == iso(NOW + timedelta(seconds=600))


def test_an_answer_is_kept_only_as_long_as_its_header_allows():
    session = answering(claim(), headers={"Cache-Control": "public, max-age=3600", "Age": "600"})
    cache = Cache()
    lookups(session, cache).lookup(post("COVID-19   vaccines cause infertility"))
    [entry] = cache.puts
    assert entry.claim_hash == claim_hash("COVID-19 vaccines cause infertility")
    assert entry.query_text == "COVID-19 vaccines cause infertility"
    assert entry.results == fact_check.reviews_of({"claims": [claim()]})
    assert (entry.fetched_at, entry.expires_at) == (iso(NOW), iso(NOW + timedelta(seconds=3000)))
    json.dumps(entry.results)  # plain data, as the store keeps it


@pytest.mark.parametrize(
    ("headers", "kept_for"),
    [
        ({}, timedelta(0)),
        ({"Cache-Control": "private"}, timedelta(0)),
        ({"Cache-Control": "private, max-age=600"}, timedelta(0)),
        ({"Cache-Control": "no-store"}, timedelta(0)),
        ({"Cache-Control": "no-cache, max-age=600"}, timedelta(0)),
        ({"Cache-Control": "max-age=0"}, timedelta(0)),
        ({"Cache-Control": "max-age=soon"}, timedelta(0)),
        ({"Expires": "Sat, 19 Dec 2026 09:00:00 GMT"}, timedelta(0)),
        ({"Cache-Control": "max-age=600"}, timedelta(seconds=600)),
        ({"Cache-Control": 'max-age="600"'}, timedelta(seconds=600)),
        ({"Cache-Control": "MAX-AGE=600"}, timedelta(seconds=600)),
        ({"Cache-Control": "max-age=600, s-maxage=60"}, timedelta(seconds=60)),
        ({"Cache-Control": "max-age=600", "Age": "700"}, timedelta(0)),
        ({"Cache-Control": "max-age=604800"}, KEEP_AT_MOST),
    ],
)
def test_how_long_an_answer_may_be_kept(headers, kept_for):
    assert keep_for(CaseInsensitiveDict(headers)) == kept_for


def test_an_answer_that_may_not_be_kept_is_not_written():
    cache = Cache()
    lookups(answering(claim(), headers={"Cache-Control": "private"}), cache).lookup(post(CLAIM))
    assert cache.puts == [] and len(cache.gets) == 1


def test_a_cache_that_fails_is_passed_by():
    session = answering(claim(), headers={"Cache-Control": "max-age=600"})
    cache = Cache(fail_get=True, fail_put=True)
    found = lookups(session, cache).lookup(post(CLAIM))
    assert (found.claim_text, found.stance) == (CLAIM, "supports") and len(cache.puts) == 1


def test_the_store_keeps_an_answer_for_the_next_first_check():
    store = MemoryStore()
    first = answering(claim(), headers={"Cache-Control": "max-age=600"})
    asked = lookups(first, store).lookup(post(CLAIM))
    assert asked.claim_text == CLAIM and asked.mapped_score == 10
    second = Session()
    assert lookups(second, store).lookup(post(CLAIM + ".")) == asked
    assert second.calls == []


# Run by hand.


def test_main_prints_the_best_match_and_never_the_key(capsys):
    environ = {"FACTCHECK_API_KEY": KEY}
    transport = Transport(body=json.dumps({"claims": [claim()]}).encode())
    assert main([CLAIM], environ, over(transport)) == 0
    shown = capsys.readouterr()
    assert "claim_text: COVID-19 vaccines cause infertility" in shown.out
    assert "stance: supports" in shown.out and "applies: False" in shown.out
    assert KEY not in shown.out + shown.err
    [(request, _)] = transport.sent
    assert request.headers["X-Goog-Api-Key"] == KEY


def test_main_without_a_key_asks_for_one(capsys):
    assert main([CLAIM], {}, over(Transport())) == 2
    assert "FACTCHECK_API_KEY" in capsys.readouterr().err


def test_main_takes_the_key_as_the_service_does(capsys):
    """A byte order mark before the key and white space at either end are dropped, as
    `export FACTCHECK_API_KEY=$(cat f)` gives them from a file an editor on Windows wrote."""
    transport = Transport(body=json.dumps({"claims": [claim()]}).encode())
    environ = {"FACTCHECK_API_KEY": f"\ufeff {KEY}\r\n"}
    assert main([CLAIM], environ, over(transport)) == 0
    [(request, _)] = transport.sent
    assert request.headers["X-Goog-Api-Key"] == KEY


def test_main_refuses_a_key_that_cannot_be_the_api_key(capsys):
    transport = Transport()
    environ = {"FACTCHECK_API_KEY": KEY[:4] + "\u200b" + KEY[4:]}
    assert main([CLAIM], environ, over(transport)) == 2
    shown = capsys.readouterr()
    assert "FACTCHECK_API_KEY is not printable ASCII" in shown.err
    assert KEY[4:] not in shown.out + shown.err and transport.sent == []


def test_main_says_when_the_api_did_not_answer(capsys):
    assert main([CLAIM], {"FACTCHECK_API_KEY": KEY}, over(Transport(status=503))) == 1
    shown = capsys.readouterr()
    assert "answered 503" in shown.err and KEY not in shown.out + shown.err


def test_main_says_when_nothing_is_related(capsys):
    assert main([CLAIM], {"FACTCHECK_API_KEY": KEY}, over(Transport())) == 0
    assert capsys.readouterr().out.strip() == "No related fact-check."
