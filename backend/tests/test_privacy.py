"""NFR-PR-1 (system design 4.3.3, table 4.12): what the API tells about an account, and what the
store keeps of it. Two accounts vote on one post; then every route of the contract is called by
nobody, by each of them, and the internal ones by the scheduler too. No answer tells one account
anything of the other, an account's id, email and counts appear only in its owner's GET /me, how
its votes were settled only in its owner's GET /me/votes (4.1.6.8), and the account's stored
document holds no field outside the design's list (table 4.3, users)."""

import json
from datetime import UTC, datetime, timedelta

from backend.adapters.memory_store import MemoryStore
from backend.times import day_of

from .conftest import SPEC, USERS, auth

BUSES = "https://x.com/sample_city_news/status/1845000000000000000"
SCHED = {"Authorization": "Bearer sched-ok"}
ALICE, BOB = USERS["tok-alice"], USERS["tok-bob"]

# Table 4.3, the users collection: the fields its documents may hold (NFR-PR-1, 4.1.7), and the
# account id, which is the document's key.
USER_FIELDS = {
    "uid",
    "email",
    "email_verified",
    "display_name",
    "photo_url",
    "r",
    "s",
    "created_at",
    "privacy_notice_version",
    "consented_at",
    "disabled_at",
}
# The keys that would tell about an account. The contract gives them in one place only: the
# User object of GET /me, with the account's r and s as the two counts of its private record
# (4.1.6.8), under these names and no other.
ACCOUNT_KEYS = {"uid", "email", "display_name", "photo_url", "record", "r", "right", "wrong"}
RECORD_KEYS = {"new_account", "matched", "missed"}


def routes(post_id, check_id, day):
    """Every operation of the contract, as (method, path template, path, JSON body)."""
    return [
        ("POST", "/checks", "/checks", {"url": BUSES}),
        ("GET", "/checks/{check_id}", f"/checks/{check_id}", None),
        ("GET", "/posts/{post_id}", f"/posts/{post_id}", None),
        ("GET", "/posts/{post_id}/history", f"/posts/{post_id}/history", None),
        ("POST", "/posts/{post_id}/vote", f"/posts/{post_id}/vote", {"vote": "fake"}),
        ("POST", "/posts/{post_id}/feedback", f"/posts/{post_id}/feedback", {"helpful": True}),
        ("POST", "/posts/{post_id}/reports", f"/posts/{post_id}/reports", {"option": "other"}),
        ("GET", "/posts/{post_id}/explanation", f"/posts/{post_id}/explanation", None),
        ("GET", "/needs-votes", "/needs-votes", None),
        ("GET", "/me", "/me", None),
        ("POST", "/me/consent", "/me/consent", {"version": "1"}),
        ("GET", "/me/votes", "/me/votes", None),
        ("GET", "/audit/{day}", f"/audit/{day}", None),
        ("GET", "/health", "/health", None),
        ("POST", "/internal/recheck", "/internal/recheck", None),
        ("POST", "/internal/chain/batch", "/internal/chain/batch", None),
        ("POST", "/internal/chain/daily", "/internal/chain/daily", None),
        # Last, since it ends the account.
        ("DELETE", "/me", "/me", None),
    ]


def keys_in(value, parent=None):
    """Every (parent key, key) pair of a JSON value, at any depth."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield parent, key
            yield from keys_in(inner, key)
    elif isinstance(value, list):
        for inner in value:
            yield from keys_in(inner, parent)


def strings_in(value):
    """Every string value of a JSON value, at any depth."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for inner in value.values():
            yield from strings_in(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from strings_in(inner)


def stored_user(store, uid):
    """The users document as the store keeps it, in either store."""
    if isinstance(store, MemoryStore):
        return store.users[uid]
    return store._col("users").document(uid).get().to_dict()


def audit(response, method, template, caller):
    """One answer: the accounts' ids and emails appear only in their owner's GET /me, no key that
    tells about an account appears anywhere else, and only GET /me/votes, which answers the
    caller's own votes, says how a vote was settled."""
    where = f"{method} {template} as {caller}: {response.status_code}"
    assert response.status_code < 500, where
    if not response.content:
        return
    answer = response.json()
    text = json.dumps(answer)
    owner_me = (method, template) == ("GET", "/me") and response.status_code == 200
    for account, name in ((ALICE, "alice"), (BOB, "bob")):
        if owner_me and caller == name:
            assert answer["uid"] == account.uid and answer["email"] == account.email
            continue
        assert account.email not in text, where
        assert account.uid not in set(strings_in(answer)), where
    for parent, key in keys_in(answer):
        if key in ACCOUNT_KEYS:
            assert owner_me and parent is None, f"{where}: {key}"
        if key in RECORD_KEYS:
            assert owner_me and parent == "record", f"{where}: {key}"
        if key == "settlement":
            assert template == "/me/votes" and parent == "votes", f"{where}: {key}"
        if key == "s":
            # The machine's source score; no account's count is called s anywhere.
            assert parent == "machine", f"{where}: s under {parent}"


def test_no_answer_tells_one_account_about_another_and_the_record_keeps_only_its_fields(client):
    check = client.post("/checks", json={"url": BUSES})
    assert check.status_code == 200
    post_id, check_id = check.json()["post_id"], check.json()["check_id"]
    for token, caller in (("tok-alice", "alice"), ("tok-bob", "bob")):
        vote = client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth(token))
        assert vote.status_code == 200, vote.text
        audit(vote, "POST", "/posts/{post_id}/vote", caller)
    store = client.app.state.service.store
    for account in (ALICE, BOB):
        assert set(stored_user(store, account.uid)) <= USER_FIELDS, account.uid

    day = day_of(datetime.now(UTC) - timedelta(days=1))
    called = {(method, template) for method, template, _, _ in routes(post_id, check_id, day)}
    assert called == {(m.upper(), path) for path, item in SPEC["paths"].items() for m in item}

    callers = {"nobody": {}, "alice": auth("tok-alice"), "bob": auth("tok-bob")}
    for method, template, path, body in routes(post_id, check_id, day):
        these = dict(callers)
        if template.startswith("/internal/"):
            these["scheduler"] = SCHED  # the one caller that runs them
        for caller, headers in these.items():
            response = client.request(method, path, json=body, headers=headers)
            audit(response, method, template, caller)
