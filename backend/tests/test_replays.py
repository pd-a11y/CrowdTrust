"""4.3.4, the third difficulty (idempotence): a client that sends a request again, or a scheduler
that runs a job again, leaves the database with as many documents as the first request left.
Each kind of request is sent twice; after the second, every collection holds as many documents as
after the first. A check is keyed by its post and a vote by post and account (4.1.3, 4.2.2); a
helpful answer by post and participant, and a repeated report raises the count of its one
document (4.1.7, C.5); a deleted account's second DELETE /me finds the tombstone; and a job run
again finds nothing left to do."""

import pytest

from backend.adapters.chain import FakeChain

from .conftest import auth, count_documents
from .test_chain import SCHED, Clock, checked, make
from .test_robustness import FOUND_FALSE, FakeFactChecks

# Every collection of the store (table 4.3); in Firestore the jobs' registrations are documents of
# `checks`, in the memory store a collection of their own.
COLLECTIONS = (
    "posts",
    "votes",
    "users",
    "authors",
    "history",
    "checks",
    "jobs",
    "day_anchors",
    "feedback",
    "reports",
    "rate_limits",
    "factcheck_cache",
)
REPORT = {"option": "broken_link", "note": "The fact-check link gives a 404."}


def sizes(store):
    """How many documents each collection holds."""
    return {name: count_documents(store, name) for name in COLLECTIONS}


def prepared():
    """A post checked today whose fact-check lookup failed, so it is due for a recheck tomorrow,
    with alice's vote on it: something for each request and each job to act on. The study is on,
    so that a participant's helpful answer is stored (4.1.6)."""
    chain, clock, facts = FakeChain(), Clock(), FakeFactChecks("error")
    client = make(chain, clock, facts=facts, study=True)
    post_id = checked(client)
    vote = client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    assert vote.status_code == 200, vote.text
    return client, post_id, clock, facts


def the_next_day_with_a_verdict(clock, facts):
    """The day after: the lookup now finds a verdict, and the first day has ended."""
    clock.advance(days=1)
    facts.mode, facts.found = "ok", FOUND_FALSE


# Each kind: what to do before, the request, and the statuses of the first and the second send.
KINDS = {
    "check": (None, ("POST", "/checks", {"text": "A claim sent twice."}, None), (200, 200)),
    "vote": (None, ("POST", "{post}/vote", {"vote": "fake"}, "tok-bob"), (200, 409)),
    "helpful answer": (
        None,
        ("POST", "{post}/feedback", {"helpful": True}, "tok-participant"),
        (204, 204),
    ),
    "report": (None, ("POST", "{post}/reports", REPORT, None), (204, 204)),
    # A DELETE /me sent again with the token it was sent with runs from the start and ends in
    # 204, as the retry after a failed step must (4.1.7); it finds the tombstone and no vote.
    "account deletion": (None, ("DELETE", "/me", None, "tok-alice"), (204, 204)),
    "recheck": (
        the_next_day_with_a_verdict,
        ("POST", "/internal/recheck", None, SCHED),
        (200, 200),
    ),
    "chain batch": (None, ("POST", "/internal/chain/batch", None, SCHED), (200, 200)),
    "chain daily": (
        the_next_day_with_a_verdict,
        ("POST", "/internal/chain/daily", None, SCHED),
        (200, 200),
    ),
}


def send(client, post_id, request):
    method, path, body, caller = request
    path = path.replace("{post}", f"/posts/{post_id}")
    headers = caller if isinstance(caller, dict) else auth(caller) if caller else {}
    return client.request(method, path, json=body, headers=headers)


@pytest.mark.parametrize("kind", list(KINDS))
def test_a_request_sent_twice_leaves_as_many_documents_as_sent_once(kind):
    before, request, statuses = KINDS[kind]
    client, post_id, clock, facts = prepared()
    if before:
        before(clock, facts)
    store = client.app.state.service.store
    first = send(client, post_id, request)
    assert first.status_code == statuses[0], first.text
    once = sizes(store)
    second = send(client, post_id, request)
    assert second.status_code == statuses[1], second.text
    assert sizes(store) == once


@pytest.mark.parametrize("kind", ["recheck", "chain batch", "chain daily"])
def test_the_first_run_of_a_job_replayed_above_does_its_work(kind):
    """The jobs' replays above compare something: on the same preparation, the first run of each
    processes the post, its entry or its day."""
    before, request, _ = KINDS[kind]
    client, post_id, clock, facts = prepared()
    if before:
        before(clock, facts)
    summary = send(client, post_id, request).json()
    assert (summary["processed"], summary["failed"]) == (1, 0), summary


def test_a_helpful_answer_sent_again_replaces_its_one_document():
    """4.1.7: one answer per post and participant; the same answer again replaces it."""
    client, post_id, _, _ = prepared()
    store = client.app.state.service.store
    for _ in range(2):
        assert send(client, post_id, KINDS["helpful answer"][1]).status_code == 204
        assert store.get_feedback(post_id, "P07").helpful is True
    assert count_documents(store, "feedback") == 1


def test_a_repeated_report_is_counted_on_its_one_document():
    """C.5: the same report again raises its count by one and makes no new document."""
    client, post_id, _, _ = prepared()
    store = client.app.state.service.store
    for count in (1, 2):
        assert send(client, post_id, KINDS["report"][1]).status_code == 204
        assert store.get_report(post_id, REPORT["option"], REPORT["note"]).count == count
    assert count_documents(store, "reports") == 1
