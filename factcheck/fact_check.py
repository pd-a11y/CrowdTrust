"""F4, the fact-check lookup (system design 4.1.3, 4.2.3.6, B.10; FR-FC-1 to FR-FC-4): a search of
the Google Fact Check Tools API (claims:search) for a post's claim, the best match among the claims
it returns, how the post stands to that claim, and its rating through the rating table.

The backend builds the lookup in its composition root (backend/main.py) with the key it is given
as FACTCHECK_API_KEY, the secret factcheck-api-key of both services (4.1.7), and with the store as
its cache (figure 4.3, factcheck_cache). The pipeline calls `lookup` through the interface
FactChecks (backend/pipeline/interfaces.py).

- The key is sent in the X-Goog-Api-Key header, never in the address: the HTTP library quotes an
  address whole in its errors and log lines. A redirect is not followed, so the header never
  reaches another host, and an error of the lookup names no address. The search's query is the
  post's text, which the services' log never keeps, so the HTTP library's own log records leave
  it out.
- One result a post, its best match (B.10). A related fact-check is found from RELATED up and
  changes nothing (state 08). A verdict applies only when the match clears a threshold chosen for
  precision (4.2.3.6): the post and the claim share most of the words that carry a claim, the same
  numbers and the same polarity, and the post neither asks, quotes nor disputes the claim (stance
  `supports`, FR-FC-2); and only with a rating in the table (FR-FC-3). The thresholds are
  provisional until the module's evaluation sample sets them, and until then no verdict applies
  (VERDICTS): every match is returned with its stance and shown as a related fact-check that
  changes no score.
- An answer is kept in the cache only as long as its Cache-Control header lets a shared cache keep
  it (FR-FC-4; the Google APIs Terms of Service allow no cached copy longer than the cache header
  permits), and a day at most. A recheck asks the API without reading the cache (UC-09, table
  4.9).

Run by hand, it searches for one text with the key in FACTCHECK_API_KEY and prints the best match:

    python -m factcheck.fact_check "COVID-19 vaccines cause infertility"
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import os
import re
import sys
import threading
import unicodedata
import urllib.parse
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import requests

from backend.adapters.store import CacheEntry, StoreUnavailable
from backend.pipeline.interfaces import FactCheckCache, FactCheckResult, ReadPost, text_hash
from backend.times import iso

API_URL = "https://factchecktools.googleapis.com/v1alpha1/claims:search"
# The relevance gate lets only English posts through (FR-RG-4).
LANGUAGE = "en"
PAGE_SIZE = 10
# A query is cut between words at this many characters.
MAX_QUERY = 500
# 4.2.3.6: the provisional thresholds of how much of a claim a post repeats (the Dice coefficient
# of the words that carry their claims): a fact-check is related from RELATED up, and a verdict
# may apply from APPLIES up.
RELATED = 0.5
APPLIES = 0.8
# Whether a verdict applies at all. 4.2.3.6 sets the threshold for it on the module's annotated
# evaluation sample, for precision, and that sample has not set it yet. Until it has, no verdict
# applies, whatever the stance: a match is shown as a related fact-check and changes nothing
# (the panel's related fact-check, state 08, which stays beside the status line after the
# rechecks end). A verdict applied to a post that mocks or warns against the claim it repeats
# would give the post the claim's rating, settle its votes and its author's record on it, and be
# recorded on the chain (FR-FC-2). Turning it on changes the score the same post and votes get,
# so it comes with a new PARAMS_VERSION (B.1), and not while FREEZE is on for the user test
# (4.1.9.9).
VERDICTS = False
# FR-FC-4: an answer is kept at most this long, so a fact-check published since is found the
# next day.
KEEP_AT_MOST = timedelta(days=1)

# FR-FC-3 (decision D4 of docs/decisions/0002): the rating table, by the rating's words in lower
# case without punctuation. A rating outside it is shown word for word and changes no score.
RATINGS = {
    "false": 10,
    "fake": 10,
    "pants on fire": 10,
    "fabricated": 10,
    "incorrect": 10,
    "not true": 10,
    "untrue": 10,
    "hoax": 10,
    "four pinocchios": 10,
    "mostly false": 25,
    "largely false": 25,
    "partly false": 25,
    "misleading": 25,
    "three pinocchios": 25,
    "half true": 50,
    "mixture": 50,
    "mixed": 50,
    "two pinocchios": 50,
    "mostly true": 75,
    "largely true": 75,
    "one pinocchio": 75,
    "true": 90,
    "correct": 90,
    "accurate": 90,
}

# Words that carry no claim of their own: they would make unrelated sentences look alike.
STOPWORDS = frozenset(
    """a an the and or but if so of in on at to for from by with about as into over under than
    then that this these those it its they them their there here he she his her him we us our you
    your i me my is are was were be been being am do does did done has have had having will would
    shall should can could may might must just also only very too say says said""".split()
)
# Words that turn a statement round. A post and a claim with a different count of them do not say
# the same thing ("No, vaccines don't cause autism" has two), and when only one of the two has any,
# they say opposite things.
NEGATIONS = frozenset("not no never nor neither none nobody nothing nowhere cannot".split())
# Words with which a post disputes or mocks a claim it repeats (4.2.3.6).
DISPUTES = frozenset(
    """false fake hoax hoaxes myth myths debunk debunked misleading misinformation
    disinformation rumour rumours rumor rumors lie lies untrue satire""".split()
)

WORD = re.compile(r"\w+(?:'\w+)*")
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
LINK = re.compile(r"(?:\bhttps?://|\bwww\.|\bpic\.twitter\.com/|\bt\.co/)\S*", re.IGNORECASE)
# A span of a dozen characters or more in quotation marks: a claim repeated to discuss it.
QUOTED = re.compile('["\u201c\u201d][^"\u201c\u201d]{12,}["\u201c\u201d]')


class FactCheckUnavailable(Exception):
    """The API did not answer, or not with claims: the lookup failed (table 4.9), and the post is
    not searched. The message names no address and no part of the request."""


def fold(text: str) -> str:
    """The text in lower case, with compatibility characters and curly apostrophes made plain."""
    text = unicodedata.normalize("NFKC", text).casefold()
    return text.replace("\u2019", "'").replace("\u2018", "'")


def claim_query(text: str) -> str:
    """A post's text as a search: without its links, with @ and # dropped from handles and tags,
    the white space merged, and cut between words at MAX_QUERY characters."""
    text = LINK.sub(" ", text).replace("@", " ").replace("#", " ")
    query = " ".join(text.split())
    if len(query) <= MAX_QUERY:
        return query
    cut = query.rfind(" ", 0, MAX_QUERY + 1)
    return query[: cut if cut > 0 else MAX_QUERY]


def claim_hash(text: str) -> str:
    """The module's hash of a claim's text (B.10, figure 4.3): the SHA-256 of its words in lower
    case, one space apart, so that case, spacing and punctuation do not change it. Posts keep it,
    for a settled verdict and for a match corrected as wrong (4.2.5), so the rule must not
    change."""
    return text_hash(" ".join(re.findall(r"\w+", fold(text))))


def mapped_score(rating_text: str | None) -> int | None:
    """The rating through the rating table (FR-FC-3), or None for a rating outside it."""
    if not rating_text:
        return None
    return RATINGS.get(" ".join(re.findall(r"\w+", fold(rating_text))))


def extract_numbers(text: str) -> list[str]:
    """The numbers of a text, written alike: 1,000 as 1000, and 2.50 as 2.5."""
    numbers = []
    for found in NUMBER.findall(text):
        number = found.replace(",", "")
        if "." in number:
            number = number.rstrip("0").rstrip(".")
        numbers.append(number)
    return numbers


def check_numbers(post_claim: str, fact_check_claim: str) -> bool:
    """Whether both texts have the same numbers, in any order."""
    return Counter(extract_numbers(post_claim)) == Counter(extract_numbers(fact_check_claim))


def stem(word: str) -> str:
    """A plural or a verb's -s dropped, so that "vaccines cause" and "vaccine causes" agree."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


@dataclass(frozen=True)
class Words:
    """What the matching reads in a text."""

    claim: Counter  # the words that carry a claim, stemmed, without the numbers
    negations: int
    disputes: frozenset
    numbers: Counter


def words_of(text: str) -> Words:
    claim: Counter = Counter()
    negations = 0
    disputes = set()
    for token in WORD.findall(fold(text)):
        if token in NEGATIONS or token.endswith("n't"):
            negations += 1
            continue
        word = token.split("'")[0]
        if word in DISPUTES:
            disputes.add(word)
        if word and word not in STOPWORDS and not word.isdigit():
            claim[stem(word)] += 1
    return Words(claim, negations, frozenset(disputes), Counter(extract_numbers(text)))


@dataclass(frozen=True)
class Match:
    similarity: float
    numbers_match: bool
    # The same count of negations; opposite when only one of the two texts has any.
    same_polarity: bool
    opposite_polarity: bool


def compare(post: Words, claim: Words) -> Match:
    total = sum(post.claim.values()) + sum(claim.claim.values())
    common = sum((post.claim & claim.claim).values())
    return Match(
        similarity=2 * common / total if total else 0.0,
        numbers_match=post.numbers == claim.numbers,
        same_polarity=post.negations == claim.negations,
        opposite_polarity=(post.negations == 0) != (claim.negations == 0),
    )


def match_claim(post_claim: str, fact_check_claim: str) -> dict:
    """How a post's claim and a fact-checked claim agree: the similarity of the words that carry
    them, whether their numbers and their polarity are the same, and whether they match (related,
    from RELATED up, with the same numbers and polarity)."""
    if not post_claim or not fact_check_claim:
        return {"Similarity": 0, "Numbers Match": False, "Same Polarity": False, "Match": False}
    found = compare(words_of(post_claim), words_of(fact_check_claim))
    return {
        "Similarity": round(found.similarity, 3),
        "Numbers Match": found.numbers_match,
        "Same Polarity": found.same_polarity,
        "Match": found.similarity >= RELATED and found.numbers_match and found.same_polarity,
    }


def stance(query: str, post: Words, claim: Words, match: Match) -> str:
    """How the post stands to the claim (FR-FC-2), precision first (4.2.3.6): `supports` only for a
    match from APPLIES up with the same numbers and polarity, in a post that neither asks (a
    rhetorical question), quotes (a claim repeated to discuss it) nor disputes it (a word such as
    "hoax" that the claim does not have); `refutes` for such a match of the opposite polarity;
    `unclear` otherwise."""
    if match.similarity < APPLIES or not match.numbers_match:
        return "unclear"
    if "?" in query or QUOTED.search(query) or post.disputes - claim.disputes:
        return "unclear"
    if match.same_polarity:
        return "supports"
    return "refutes" if match.opposite_polarity else "unclear"


def review_day(value: object) -> str | None:
    """YYYY-MM-DD of a ClaimReview reviewDate (C.6), an RFC 3339 time, or None."""
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return None


def _text(value: object) -> str | None:
    """A string without white space at either end, or None for an empty one or another type."""
    if not isinstance(value, str):
        return None
    return value.strip() or None


def reviews_of(answer: Mapping) -> list[dict]:
    """Each review of each claim in an answer of claims:search, as the cache keeps it: the claim's
    text, the rating as written, the publisher, the link to the fact-check and its day. A review
    without a claim's text or a web link is left out (FR-FC-6: the panel links to the original),
    and so is one in another language."""
    found = []
    for claim in answer.get("claims") or []:
        if not isinstance(claim, dict):
            continue
        claim_text = _text(claim.get("text"))
        for review in claim.get("claimReview") or []:
            if not claim_text or not isinstance(review, dict):
                continue
            url = _text(review.get("url"))
            language = _text(review.get("languageCode"))
            if not url or not url.lower().startswith(("https://", "http://")):
                continue
            if language and fold(language).split("-")[0] != LANGUAGE:
                continue
            publisher = review.get("publisher")
            publisher = publisher if isinstance(publisher, dict) else {}
            found.append(
                {
                    "claim_text": claim_text,
                    "rating_text": _text(review.get("textualRating")),
                    "publisher": _text(publisher.get("name")) or _text(publisher.get("site")),
                    "review_url": url,
                    "review_date": review_day(review.get("reviewDate")),
                }
            )
    return found


def _usable(review: object) -> bool:
    """A review as reviews_of writes it; the cache may hold one written otherwise."""
    return (
        isinstance(review, Mapping)
        and isinstance(review.get("claim_text"), str)
        and bool(review["claim_text"].strip())
        and isinstance(review.get("review_url"), str)
        and all(
            review.get(name) is None or isinstance(review.get(name), str)
            for name in ("rating_text", "publisher", "review_date")
        )
        and (
            review.get("review_date") is None
            or review_day(review["review_date"]) == review["review_date"]
        )
    )


def best_match(query: str, reviews: Iterable[Mapping]) -> FactCheckResult | None:
    """The result for a post: its best match among the reviews, or None when none is related.
    The best is the most similar claim; between equals, one with a rating in the table, then the
    latest review, then the API's order."""
    post = words_of(query)
    chosen = None
    for index, review in enumerate(reviews):
        if not _usable(review):
            continue
        claim = words_of(review["claim_text"])
        match = compare(post, claim)
        if match.similarity < RELATED:
            continue
        mapped = mapped_score(review.get("rating_text"))
        rank = (match.similarity, mapped is not None, review.get("review_date") or "", -index)
        if chosen is None or rank > chosen[0]:
            chosen = (rank, review, claim, match, mapped)
    if chosen is None:
        return None
    _, review, claim, match, mapped = chosen
    position = stance(query, post, claim, match)
    return FactCheckResult(
        found=True,
        applies=VERDICTS and position == "supports" and mapped is not None,
        stance=position,
        claim_hash=claim_hash(review["claim_text"]),
        claim_text=review["claim_text"],
        rating_text=review.get("rating_text"),
        mapped_score=mapped,
        publisher=review.get("publisher"),
        review_url=review["review_url"],
        review_date=review.get("review_date"),
    )


def keep_for(headers: Mapping[str, str]) -> timedelta:
    """How long the cache may keep an answer (FR-FC-4): as long as its Cache-Control header lets a
    shared cache keep it, which the store is (it serves every user), less the answer's Age, and
    KEEP_AT_MOST at most. Nothing when the header forbids storing it or names no age."""
    directives = {}
    for part in (headers.get("Cache-Control") or "").split(","):
        name, _, value = part.partition("=")
        directives[name.strip().lower()] = value.strip().strip('"')
    if directives.keys() & {"no-store", "no-cache", "private"}:
        return timedelta(0)
    age = directives.get("s-maxage", directives.get("max-age", ""))
    if not age.isdigit():
        return timedelta(0)
    already = headers.get("Age") or "0"
    seconds = int(age) - (int(already) if already.isdigit() else 0)
    return max(timedelta(0), min(timedelta(seconds=seconds), KEEP_AT_MOST))


# The HTTP library's loggers that name the address a request asked. The services write a WARNING
# of theirs as it is (backend/logs.py).
LIBRARY_LOGGERS = ("urllib3.connection", "urllib3.connectionpool")
# A search's query in an address as the HTTP library writes it, encoded: the post's text. It runs
# to the end of the address: to white space, a quote, a parenthesis or a backslash, each of which
# the library writes encoded in an address. The backslash is a line end in an error that quotes
# the answer's lines as a repr. A marker such as <...> that another filter on the same loggers put
# in for a word it hides does not end it.
QUERY = re.compile(re.escape(urllib.parse.urlsplit(API_URL).path) + r"\?[^\s'\"()\\]*")


class WithoutQueries(logging.Filter):
    """Takes the query out of each address of a search in the HTTP library's log records. urllib3
    logs, at WARNING, the address it asked when an answer's header lines do not parse, query and
    all, with the error, whose text quotes those lines. The error's text, cleaned, joins the
    message and the error is dropped from the record, as the services' handler writes a record's
    error as it is."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
            if record.exc_info:
                message += "\n" + logging.Formatter().formatException(record.exc_info)
            elif record.exc_text:
                message += "\n" + record.exc_text
        except Exception:  # noqa: BLE001 - a record that does not format is logging's to report
            return True
        if QUERY.search(message):
            record.msg = QUERY.sub(lambda found: found[0].partition("?")[0] + "?<query>", message)
            record.args = ()
            record.exc_info = record.exc_text = None
        return True


LEFT_OUT = WithoutQueries()


def leave_queries_out_of_logs() -> None:
    """From now on, in this process, the HTTP library's log records name no search's query."""
    for name in LIBRARY_LOGGERS:
        logger = logging.getLogger(name)
        if LEFT_OUT not in logger.filters:
            logger.addFilter(LEFT_OUT)


def usable_key(value: str) -> str:
    """The API key in `value`, without a byte order mark before it, as an editor on Windows
    writes one, and without white space at either end; "" when there is none. ValueError, whose
    message quotes none of it, when what is left is not printable ASCII: the API key is, so this
    cannot be it."""
    key = value.strip().removeprefix("\ufeff").strip()
    if not (key.isascii() and key.isprintable()):
        raise ValueError("is not printable ASCII, so it cannot be the API key")
    return key


class UnusableKey:
    """The lookup (FactChecks, B.10) of a service given a key that cannot be the API key
    (`usable_key`): each search fails, as when the API does not answer, so the post is not
    searched, is searched again the next day, and the failure is counted (table 4.9)."""

    def lookup(self, post: ReadPost) -> FactCheckResult | None:
        raise FactCheckUnavailable("the key given cannot be the Fact Check Tools API's key")


class GoogleFactChecks:
    """The lookup (FactChecks, B.10) over the Fact Check Tools API, with the store's
    factcheck_cache when it is given one. `read_cache` False is a recheck's lookup, which asks
    the API every time (UC-09) and still keeps what it may.

    `timeout_s` is shared between the wait to connect and the wait for each read (0.3 and 0.7
    of it), so that an answer that stalls fails before the pipeline's budget N (4.2.3). It limits
    each wait, not the whole request, and not the name lookup: the budget N bounds the whole
    lookup. One HTTP session a worker thread."""

    def __init__(
        self,
        api_key: str,
        cache: FactCheckCache | None = None,
        *,
        read_cache: bool = True,
        timeout_s: float = 1.5,
        session_factory: Callable[[], requests.Session] = requests.Session,
        clock: Callable[[], datetime] | None = None,
    ):
        if not api_key:
            raise ValueError("the Fact Check Tools API needs a key (FACTCHECK_API_KEY)")
        self._api_key = api_key
        self._cache = cache
        self._read_cache = read_cache
        self._timeout = (0.3 * timeout_s, 0.7 * timeout_s)
        self._session_factory = session_factory
        self._sessions = threading.local()
        self._clock = clock or (lambda: datetime.now(UTC))
        leave_queries_out_of_logs()

    def __repr__(self) -> str:
        # Never the key: a pipeline's repr shows the modules it holds.
        return f"GoogleFactChecks(cache={self._cache is not None}, read_cache={self._read_cache})"

    def lookup(self, post: ReadPost) -> FactCheckResult | None:
        query = claim_query(post.text)
        if not query:
            return None
        return best_match(query, self._reviews(query))

    def _reviews(self, query: str) -> list[dict]:
        key = claim_hash(query)
        now = self._clock()
        if self._cache is not None and self._read_cache:
            kept = self._kept(key, query, now)
            if kept is not None:
                return kept
        found, keep = self._ask(query)
        if self._cache is not None and keep > timedelta(0):
            entry = CacheEntry(
                claim_hash=key,
                query_text=query,
                results=found,
                fetched_at=iso(now),
                expires_at=iso(now + keep),
            )
            # The answer stands without its copy.
            with contextlib.suppress(StoreUnavailable):
                self._cache.put_cache(entry)
        return found

    def _kept(self, key: str, query: str, now: datetime) -> list[dict] | None:
        """The cached reviews of `query`, or None when there are none still fresh. Queries with
        the same words share an entry (claim_hash). A cache that fails is a miss, and so is an
        entry that is not one this module writes: of other words, or with a review of another
        shape."""
        try:
            entry = self._cache.get_cache(key)
        except StoreUnavailable:
            return None
        if entry is None or not isinstance(entry.query_text, str):
            return None
        if claim_hash(entry.query_text) != key or not isinstance(entry.results, list):
            return None
        if not all(_usable(review) for review in entry.results):
            return None
        try:
            expires = datetime.fromisoformat(entry.expires_at)
        except (TypeError, ValueError):
            return None
        if expires.tzinfo is None or expires <= now:
            return None
        return [dict(review) for review in entry.results]

    def _session(self) -> requests.Session:
        session = getattr(self._sessions, "session", None)
        if session is None:
            session = self._sessions.session = self._session_factory()
        return session

    def _ask(self, query: str) -> tuple[list[dict], timedelta]:
        """The API's reviews for `query`, and how long its answer may be kept."""
        try:
            response = self._session().get(
                API_URL,
                params={"query": query, "languageCode": LANGUAGE, "pageSize": PAGE_SIZE},
                headers={"X-Goog-Api-Key": self._api_key},
                timeout=self._timeout,
                allow_redirects=False,
            )
        except requests.RequestException as error:
            raise FactCheckUnavailable(
                f"the Fact Check Tools API did not answer ({type(error).__name__})"
            ) from None
        if response.status_code != 200:
            raise FactCheckUnavailable(f"the Fact Check Tools API answered {response.status_code}")
        try:
            answer = response.json()
        except ValueError:
            raise FactCheckUnavailable("the Fact Check Tools API answered without JSON") from None
        if not isinstance(answer, dict):
            raise FactCheckUnavailable("the Fact Check Tools API answered without claims")
        return reviews_of(answer), keep_for(response.headers)


def main(
    argv: list[str] | None = None,
    environ: Mapping[str, str] = os.environ,
    session_factory: Callable[[], requests.Session] = requests.Session,
) -> int:
    parser = argparse.ArgumentParser(
        description="Search the Google Fact Check Tools API for one text, with the key in "
        "FACTCHECK_API_KEY, and print its best match."
    )
    parser.add_argument("text", help="the post's text")
    args = parser.parse_args(argv)
    try:
        key = usable_key(environ.get("FACTCHECK_API_KEY", ""))
    except ValueError as error:
        print(f"FACTCHECK_API_KEY {error}", file=sys.stderr)
        return 2
    if not key:
        print("FACTCHECK_API_KEY is empty: set it to the Fact Check Tools API key", file=sys.stderr)
        return 2
    lookups = GoogleFactChecks(key, session_factory=session_factory)
    try:
        found = lookups.lookup(ReadPost("text", "pasted", None, None, None, args.text))
    except FactCheckUnavailable as error:
        print(error, file=sys.stderr)
        return 1
    if found is None:
        print("No related fact-check.")
        return 0
    for name in (
        "claim_text",
        "rating_text",
        "mapped_score",
        "publisher",
        "review_url",
        "review_date",
        "stance",
        "applies",
    ):
        print(f"{name}: {getattr(found, name)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
