"""UC-12 and the removal of a pasted text (table 4.4, C.2, C.3), with the fake chain: an author's
record becomes a tombstone, each of the author's posts is erased (its document with its
pseudonym, its votes, and its history rewritten as tombstones that keep their leaves), and
afterwards the post answers 404 everywhere while the audit trail still rebuilds (4.1.8, 4.3)."""

import contextlib
import io

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from backend.adapters.chain import FakeChain
from backend.adapters.memory_store import MemoryStore
from backend.pipeline.audit import audit_fields, entry_hash, leaf_hash, merkle_root
from backend.pipeline.verify import check_history, passed
from backend.times import day_of

from .conftest import auth, schema_errors
from .invariants import SETTLED_BY_HAND, check_invariants
from .test_chain import (
    DAY_1,
    DAY_2,
    Clock,
    by_day,
    confirm,
    history,
    in_flight,
    make,
    run,
    step_four,
)

AUTHOR = "sample_city_news"
FIRST = "https://x.com/sample_city_news/status/1845000000000000000"
SECOND = "https://x.com/sample_city_news/status/1845000000000000001"
PASTED = "Buses are free from Monday."


def documents(store, collection: str) -> dict[str, dict]:
    """Every document of a collection by its key, as stored, in either store."""
    if isinstance(store, MemoryStore):
        return dict(getattr(store, collection))
    return {d.id: d.to_dict() for d in store._col(collection).stream()}


def check(client, url=None, text=None):
    body = {"url": url} if url else {"text": text}
    response = client.post("/checks", json=body)
    assert response.status_code == 200, response.text
    return response.json()["post_id"]


def vote(client, post_id, choice, token):
    response = client.post(f"/posts/{post_id}/vote", json={"vote": choice}, headers=auth(token))
    assert response.status_code == 200, response.text


def of_posts(store, collection: str, post_ids) -> list[str]:
    """The keys of the documents of a collection that name one of the posts, by field or key."""
    return [
        key
        for key, document in documents(store, collection).items()
        if document.get("post_id") in post_ids
        or (document.get("post") or {}).get("post_id") in post_ids
        or any(key.startswith(post_id) for post_id in post_ids)
    ]


def two_days_of_an_author(chain, clock):
    """Day 1: the author's two posts and a pasted text, a vote on each; their first entries go
    on the chain, the day is anchored and its votes entries closed (pending, never sent). Day 2:
    a vote on the author's first post, its entry still open. Returns the client and the three
    post ids."""
    client = make(chain, clock)
    first, second = check(client, FIRST), check(client, SECOND)
    clock.advance(seconds=1)
    pasted = check(client, text=PASTED)
    vote(client, first, "real", "tok-alice")
    vote(client, second, "fake", "tok-bob")
    vote(client, pasted, "real", "tok-alice")
    run(client, "batch")  # the first two first entries
    confirm(chain, int(clock.now.timestamp()) + 60)
    run(client, "batch")  # written back; the pasted text's goes out
    confirm(chain, int(clock.now.timestamp()) + 60)
    run(client, "batch")  # written back
    clock.advance(days=1)
    run(client, "daily", day=DAY_1)  # day 1 closed, anchored, its root sent
    confirm(chain, int(clock.now.timestamp()) + 60)
    run(client, "daily", day=DAY_1)  # the root written back
    vote(client, first, "fake", "tok-bob")
    return client, first, second, pasted


@pytest.mark.threat("impersonated_removal")
def test_removing_an_author_erases_their_posts_and_leaves_only_tombstones():
    """Table 4.4, C.3: the author's document is exactly {handle, removed}; no post, vote or
    history document of either post remains; each entry is a five-field tombstone under a random
    key; the post, its history, its vote, its explanation, feedback and reports answer 404; the
    pasted text is untouched."""
    chain, clock = FakeChain(), Clock()
    client, first, second, pasted = two_days_of_an_author(chain, clock)
    service = client.app.state.service
    store = service.store
    body, before = history(client, first)
    first_key = body["post_key"]
    assert [e["chain_status"] for e in before] == ["on_chain", "pending", "pending"]
    assert before[2]["entry_hash"] is None  # day 2's votes, still open
    pasted_before = (store.get_post(pasted), store.entries_of(pasted), store.votes_of_post(pasted))

    summary = service.remove_author(AUTHOR)
    assert summary == {
        "handle": AUTHOR,
        "posts_erased": 2,
        "entries_erased": 5,
        "posts_too_large": [],
    }
    assert documents(store, "authors")[AUTHOR] == {"handle": AUTHOR, "removed": True}
    for collection in ("posts", "votes", "history"):
        assert of_posts(store, collection, (first, second)) == [], collection
    tombstones = {k: d for k, d in documents(store, "history").items() if d.get("erased")}
    assert len(tombstones) == 5
    for key, document in tombstones.items():
        assert len(key) == 32 and int(key, 16) >= 0
        assert set(document) == {"day", "post_key", "seq", "entry_hash", "erased"}
    # The open entry was closed before it was erased, so its tombstone has a hash: the one its
    # fields give, with the day's vote counts (4.1.8).
    assert all(d["entry_hash"] for d in tombstones.values())
    fields = audit_fields({**before[2], "real_votes": 1, "fake_votes": 1}, first_key)
    [closed] = [d for d in tombstones.values() if d["day"] == DAY_2]
    assert closed["entry_hash"] == entry_hash(fields) and closed["post_key"] == first_key
    assert sorted((d["day"], d["seq"]) for d in tombstones.values()) == [
        (DAY_1, 1),
        (DAY_1, 1),
        (DAY_1, 2),
        (DAY_1, 2),
        (DAY_2, 3),
    ]

    for post_id in (first, second):
        assert client.get(f"/posts/{post_id}").status_code == 404
        assert client.get(f"/posts/{post_id}/history").status_code == 404
        assert client.get(f"/posts/{post_id}/explanation").status_code == 404
        voted = client.post(
            f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice")
        )
        assert voted.status_code == 404
        rated = client.post(f"/posts/{post_id}/feedback", json={"helpful": True})
        assert rated.status_code == 404
        reported = client.post(f"/posts/{post_id}/reports", json={"option": "other"})
        assert reported.status_code == 404
    assert (store.get_post(pasted), store.entries_of(pasted), store.votes_of_post(pasted)) == (
        pasted_before
    )
    # The voters keep their reputations (earned before the removal).
    assert (store.get_user("alice").r, store.get_user("bob").r) == (2, 2)
    assert check_invariants(store, SETTLED_BY_HAND) == []


def test_a_later_check_of_the_same_link_starts_again_with_a_new_pseudonym():
    """C.2: a new check of a removed author's post makes a new post document with a new
    post_key, and a history from seq 1 with a first_check entry; the author is scored as
    removed."""
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    first = check(client, FIRST)
    store = client.app.state.service.store
    old_key = store.get_post(first).post_key
    assert history(client, first)[0]["post_key"] == old_key
    client.app.state.service.remove_author(AUTHOR)

    response = client.post("/checks", json={"url": FIRST})
    assert response.status_code == 200 and response.json()["from_cache"] is False
    author = response.json()["result"]["machine"]["author"]
    assert author == {"handle": AUTHOR, "reputation": None, "true_count": 0, "false_count": 0}
    body, [entry] = history(client, first)
    assert body["post_key"] == store.get_post(first).post_key != old_key
    assert (entry["seq"], entry["cause"], entry["before"]) == (1, "first_check", None)
    assert documents(store, "authors")[AUTHOR] == {"handle": AUTHOR, "removed": True}


def test_a_rerun_after_a_removal_stopped_half_way_erases_the_rest_and_nothing_else():
    """Each post is erased in its own transaction: a removal that stopped after the tombstone
    and one post is finished by running it again, which changes nothing else."""
    chain, clock = FakeChain(), Clock()
    client, first, second, pasted = two_days_of_an_author(chain, clock)
    service = client.app.state.service
    store = service.store
    store.put_author_tombstone(AUTHOR)
    assert service.erase_post(first) == {"post_id": first, "entries_erased": 3}
    kept = {c: documents(store, c) for c in ("users", "day_anchors", "authors")}
    others = {c: documents(store, c) for c in ("posts", "votes")}

    summary = service.remove_author(AUTHOR)
    assert (summary["posts_erased"], summary["entries_erased"]) == (1, 2)
    assert {c: documents(store, c) for c in kept} == kept
    for collection, before in others.items():
        # Only the second post's documents went.
        left = {k: d for k, d in before.items() if not k.startswith(second)}
        assert len(left) < len(before) and documents(store, collection) == left, collection
    again = service.remove_author(AUTHOR)
    assert (again["posts_erased"], again["entries_erased"]) == (0, 0)
    assert store.get_post(pasted) is not None
    assert check_invariants(store, SETTLED_BY_HAND) == []


def test_a_pending_entry_is_never_sent_and_one_in_flight_is_skipped_at_the_write_back():
    """4.1.8: an erased entry still pending has nothing to send; one in the transaction in flight
    is skipped when the transaction is written back, and the slot empties. The event already
    sent stays on the chain."""
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    first = check(client, FIRST)
    run(client, "batch")  # the first post's entry is in flight
    assert in_flight(client).entries == [{"post_id": first, "seq": 1}]
    clock.advance(seconds=1)
    second = check(client, SECOND)  # pending
    service = client.app.state.service
    service.remove_author(AUTHOR)

    confirm(chain, int(clock.now.timestamp()) + 60)
    summary = run(client, "batch")
    assert (summary["processed"], summary["tx_hashes"]) == (0, [])
    assert in_flight(client) is None
    assert service.store.pending_entries(10) == [] and service.store.get_entry(second, 1) is None
    assert len([e for e in chain.events if e["event"] == "ScoreRecorded"]) == 1


def test_a_link_checked_again_after_its_removal_is_not_written_back_as_the_old_entry():
    """C.2, 4.1.8: a link checked again after its removal is a new post, and its first entry has
    the key the erased one had. The write-back of the transaction that carried the old entry
    leaves the new one alone, since it is not the entry that was sent; the next batch sends it,
    with its own hash."""
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    service = client.app.state.service
    first = check(client, FIRST)
    old_hash = history(client, first)[1][0]["entry_hash"]
    run(client, "batch")  # the old entry is in flight
    service.remove_author(AUTHOR)
    assert check(client, FIRST) == first  # a new post under the same id
    _, [entry] = history(client, first)
    assert entry["seq"] == 1 and entry["entry_hash"] != old_hash
    confirm(chain, int(clock.now.timestamp()) + 60)
    summary = run(client, "batch")  # the old transaction is written back, then the new entry goes
    _, [entry] = history(client, first)
    assert (entry["chain_status"], entry["tx_hash"]) == ("pending", None)
    assert summary["processed"] == 1
    assert in_flight(client).entries == [{"post_id": first, "seq": 1}]
    confirm(chain, int(clock.now.timestamp()) + 120)
    run(client, "batch")
    _, [entry] = history(client, first)
    assert entry["chain_status"] == "on_chain"
    sent = [e["entryHash"] for e in chain.events if e["event"] == "ScoreRecorded"]
    assert sent == [old_hash, entry["entry_hash"]]


def test_a_pasted_text_is_erased_the_same_way_with_no_author():
    """Table 4.4: a pasted text removed through Report a problem takes the same steps, without
    a proof post and without an author."""
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    pasted = check(client, text=PASTED)
    first = check(client, FIRST)
    vote(client, pasted, "real", "tok-alice")
    service = client.app.state.service
    store = service.store
    authors = documents(store, "authors")

    assert service.erasure(pasted) == {
        "post_id": pasted,
        "entries": 2,
        "votes": 1,
        "writes": 6,
        "too_large": False,
    }
    assert service.erase_post(pasted) == {"post_id": pasted, "entries_erased": 2}
    assert client.get(f"/posts/{pasted}").status_code == 404
    assert client.get(f"/posts/{pasted}/history").status_code == 404
    assert of_posts(store, "votes", [pasted]) == [] and of_posts(store, "history", [pasted]) == []
    assert len([d for d in documents(store, "history").values() if d.get("erased")]) == 2
    assert documents(store, "authors") == authors
    assert client.get(f"/posts/{first}").status_code == 200
    with pytest.raises(Exception, match="No such post"):
        service.erase_post(pasted)
    assert service.erasure(pasted) is None


def test_a_post_too_large_for_one_transaction_is_left_and_listed(monkeypatch):
    """Firestore's limit on one transaction's writes: such a post is not erased, and the
    removal says so; the author's tombstone and the other posts go ahead."""
    import backend.adapters.store as module
    import backend.service.removal as removal

    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    first, second = check(client, FIRST), check(client, SECOND)
    vote(client, first, "real", "tok-alice")
    service = client.app.state.service
    monkeypatch.setattr(module, "TRANSACTION_WRITES", 5)
    monkeypatch.setattr(removal, "TRANSACTION_WRITES", 5)
    assert [e["too_large"] for e in service.erasures_of_author(AUTHOR)] == [True, False]
    summary = service.remove_author(AUTHOR)
    assert summary["posts_too_large"] == [first] and summary["posts_erased"] == 1
    assert service.store.get_post(first) is not None and service.store.get_post(second) is None
    assert service.store.get_author(AUTHOR).removed is True


# ---- the audit trail after a removal (4.1.8, C.3, 4.3)


class Reader:
    """The chain's events as tools/verify_audit.py reads them, from the fake chain."""

    def __init__(self, chain):
        self.chain = chain

    def score_events(self, post_key):
        return [e for e in self.chain.events if e.get("postKey") == post_key]

    def all_score_events(self):
        return [e for e in self.chain.events if e["event"] == "ScoreRecorded"]

    def day_events(self):
        return [e for e in self.chain.events if e["event"] == "DayRecorded"]

    def sent_to(self, tx_hash):
        return self.chain.sent_to(tx_hash)


def audit(client, day):
    response = client.get(f"/audit/{day}")
    assert response.status_code == 200, response.text
    assert schema_errors("AuditDay", response.json()) == []
    return response.json()


def removed_and_anchored(chain, clock):
    """two_days_of_an_author, the author removed on day 2, and day 2 anchored after it."""
    client, first, second, pasted = two_days_of_an_author(chain, clock)
    keys = {history(client, p)[0]["post_key"] for p in (first, second)}
    before = audit(client, DAY_1)
    client.app.state.service.remove_author(AUTHOR)
    clock.advance(days=1)
    run(client, "daily", day=DAY_2)
    confirm(chain, int(clock.now.timestamp()) + 60)
    run(client, "daily", day=DAY_2)  # the root written back
    return client, pasted, keys, before


def test_after_a_removal_every_days_leaves_stay_in_place_marked_erased():
    """C.3: GET /audit/{day} returns the same leaves in the same order, the removed posts' marked
    erased and without their post_key; the open entry the removal closed is day 2's one leaf,
    and each day's root equals the rebuild of that day's own leaves, tombstones included."""
    chain, clock = FakeChain(), Clock()
    client, pasted, keys, before = removed_and_anchored(chain, clock)
    after = audit(client, DAY_1)
    assert [(leaf["seq"], leaf["entry_hash"]) for leaf in after["leaves"]] == [
        (leaf["seq"], leaf["entry_hash"]) for leaf in before["leaves"]
    ]
    for old, new in zip(before["leaves"], after["leaves"], strict=True):
        erased = old["post_key"] in keys
        assert new["erased"] is erased and old["erased"] is False
        assert new["post_key"] == (None if erased else old["post_key"])
    assert [leaf["erased"] for leaf in after["leaves"]].count(True) == 4
    assert {k: v for k, v in after.items() if k != "leaves"} == {
        k: v for k, v in before.items() if k != "leaves"
    }

    day_2 = audit(client, DAY_2)
    [leaf] = day_2["leaves"]
    assert (leaf["seq"], leaf["erased"], leaf["post_key"]) == (3, True, None)
    assert (day_2["leaves_before"], day_2["entry_count"]) == (0, 1)
    assert day_2["merkle_root"] == merkle_root([leaf_hash(leaf["entry_hash"])]).hex()
    day_1_leaves = [leaf_hash(x["entry_hash"]) for x in after["leaves"]]
    assert (after["entry_count"], after["merkle_root"]) == (6, merkle_root(day_1_leaves).hex())
    # No route returns a removed post's pseudonym any more (UC-12).
    for day in (DAY_1, DAY_2):
        assert not any(key in client.get(f"/audit/{day}").text for key in keys)


def test_after_a_removal_the_outsiders_four_steps_pass_and_count_the_erasures():
    """4.3: the other post's four steps pass; step 4 reports the erased leaves of the day it
    checks; the script exits 0 for the other post on either day and stops with "no history" for
    a removed one."""
    chain, clock = FakeChain(), Clock()
    client, pasted, keys, _ = removed_and_anchored(chain, clock)
    reader = Reader(chain)
    body = client.get(f"/posts/{pasted}/history").json()
    assert passed(check_history(body, reader.score_events(body["post_key"])))
    days = [audit(client, d) for d in (DAY_1, DAY_2)]
    findings = step_four(days, by_day(reader.day_events()))
    assert passed(findings), findings
    erased = [f.detail for f in findings if "erased" in f.detail]
    assert erased == [f"{DAY_1}: 4 entries erased", f"{DAY_2}: 1 entries erased"]

    import tools.verify_audit as script

    def fetch(path):
        response = client.get(path)
        return response.json() if response.status_code == 200 else None

    for day, count in ((DAY_1, 4), (DAY_2, 1)):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            argv = [pasted, "--day", day, "--contract", chain.address]
            code = script.main(argv, fetch=fetch, reader=reader, now=clock.now)
        assert code == 0, output.getvalue()
        assert f"step 4 ok   {day}: {count} entries erased" in output.getvalue()
    with pytest.raises(SystemExit, match="no history"):
        script.main(
            [FIRST, "--day", DAY_2, "--contract", chain.address], fetch=fetch, reader=reader
        )


def delete_document(store, collection, key):
    if isinstance(store, MemoryStore):
        del getattr(store, collection)[key]
    else:
        store._col(collection).document(key).delete()


def test_an_erasure_without_tombstones_fails_step_four():
    """4.3: entries deleted outright, with no tombstone left, no longer rebuild the roots."""
    chain, clock = FakeChain(), Clock()
    client, pasted, keys, _ = removed_and_anchored(chain, clock)
    store = client.app.state.service.store
    for key, document in documents(store, "history").items():
        if document.get("erased"):
            delete_document(store, "history", key)
    days = [client.get(f"/audit/{d}").json() for d in (DAY_1, DAY_2)]
    findings = step_four(days, by_day(Reader(chain).day_events()))
    assert not passed(findings)
    assert {f.step for f in findings if not f.ok} == {4}


# ---- the administrator's script, and no route (C.2)


def scripted(argv, service):
    """tools/erase.py's main on `service`, with what it printed."""
    import tools.erase as script

    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        code = script.main(argv, service=service)
    return code, output.getvalue()


def everything(store) -> dict:
    return {c: documents(store, c) for c in ("posts", "votes", "history", "authors")}


def test_the_script_without_yes_writes_nothing_and_says_what_it_would_erase():
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    first, second = check(client, FIRST), check(client, SECOND)
    vote(client, first, "real", "tok-alice")
    service = client.app.state.service
    before = everything(service.store)

    code, output = scripted(["author", AUTHOR], service)
    assert code == 0 and everything(service.store) == before
    assert f"post {first}: 2 history entries, 1 votes, 6 writes" in output
    assert f"post {second}: 1 history entries, 0 votes, 3 writes" in output
    assert "nothing written" in output
    code, output = scripted(["post", first], service)
    assert code == 0 and everything(service.store) == before and "nothing written" in output
    code, output = scripted(["post", "x:9"], service)
    assert code == 1 and "no such post" in output


def test_the_script_with_yes_erases_and_prints_what_it_did():
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    first = check(client, FIRST)
    pasted = check(client, text=PASTED)
    service = client.app.state.service
    code, output = scripted(["post", pasted, "--yes"], service)
    assert code == 0 and f"erased {pasted}: 1 history entries" in output
    code, output = scripted(["author", AUTHOR, "--yes"], service)
    assert code == 0 and "tombstone written, 1 posts and 1 history entries erased" in output
    assert service.store.get_post(first) is None and service.store.get_post(pasted) is None


def test_the_script_reads_the_env_file_and_runs_only_against_firestore(tmp_path, monkeypatch):
    """Without a service handed in, the env file's KEY=VALUE lines go into the environment and
    the administrator's service is built from them (tools/admin.py); any store but Firestore,
    and an environment that names no project, is refused with exit status 2."""
    import backend.main as composition
    import tools.erase as script

    for name in ("CROWDTRUST_STORE", "GOOGLE_CLOUD_PROJECT", "CROWD_K"):
        # Set, then deleted: monkeypatch then restores each as it was after the test, also the
        # ones the script sets.
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    client = make(FakeChain(), Clock())
    env = tmp_path / "prod.env"
    env.write_text("# a comment\n\nCROWDTRUST_STORE=memory\nCROWD_K=4\n", encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        script.main(["post", "x:1", "--env", str(env)])
    assert stopped.value.code == 2  # not the hosted store
    env.write_text("CROWDTRUST_STORE=firestore\n", encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        script.main(["post", "x:1", "--env", str(env)])
    assert stopped.value.code == 2  # no project named

    env.write_text("CROWDTRUST_STORE=firestore\nGOOGLE_CLOUD_PROJECT=demo\n", encoding="utf-8")
    built = []
    monkeypatch.setattr(
        composition,
        "admin_service",
        lambda settings: built.append(settings) or client.app.state.service,
    )
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        assert script.main(["post", "x:1", "--env", str(env)]) == 1  # no such post
    [settings] = built
    assert (settings.store, settings.google_cloud_project) == ("firestore", "demo")


def test_the_administrators_service_reaches_firestore_and_has_no_chain(monkeypatch):
    """C.2: the scripts' service reaches Firestore with the administrator's credentials and
    sends nothing."""
    import backend.adapters.firestore_store as module
    from backend.adapters.chain import NoChain
    from backend.main import admin_service
    from backend.settings import Settings

    made = {}

    class Recording(module.FirestoreStore):
        def __init__(self, **kwargs):
            made.update(kwargs)

    monkeypatch.setattr(module, "FirestoreStore", Recording)
    service = admin_service(Settings(store="firestore", google_cloud_project="demo"))
    assert made == {"project": "demo", "database": "(default)", "timeout_s": 5.0}
    assert isinstance(service.recorder.chain, NoChain)


@pytest.mark.threat("impersonated_removal")
def test_no_route_of_either_service_erases_or_removes_anything():
    """C.2: the removal is an administrator's script; no path of the app, in any role, and of
    the contract, erases a post or removes an author. The one DELETE is the account's own."""
    from fastapi.routing import APIRoute

    from backend.main import create_app
    from backend.settings import Settings

    from .conftest import SPEC, FakeScheduler, FakeVerifier

    words = ("erase", "remov", "tombstone", "admin", "author")
    for role in ("public", "internal", "all"):
        app = create_app(
            Settings(firebase_project_id="test", service_role=role),
            FakeVerifier(),
            scheduler=FakeScheduler(),
        )
        routes = [r for r in app.routes if isinstance(r, APIRoute)]
        assert not [r.path for r in routes if any(w in r.path.lower() for w in words)], role
        deletes = {r.path for r in routes if "DELETE" in r.methods}
        assert deletes <= {"/me"}, role
    assert not [p for p in SPEC["paths"] if any(w in p.lower() for w in words)]


# ---- each day's root equals the rebuild of its own leaves after any erasure (4.3, I6)

LINKS = (FIRST, SECOND, None)
TOKENS = ("tok-alice", "tok-bob", "tok-participant")
ACTION = st.tuples(st.sampled_from(("check", "vote")), st.integers(0, 2), st.integers(0, 2))


def act(client, post_ids, kind, post, token):
    """One drawn action: a check of post `post` (the first one also when a vote comes first), or
    a vote on it, which may be refused (already voted, voting closed): that is part of the run."""
    if kind == "check" or post not in post_ids:
        link = LINKS[post]
        post_ids[post] = check(client, link, None if link else PASTED)
        return
    headers = auth(TOKENS[token])
    client.post(f"/posts/{post_ids[post]}/vote", json={"vote": "real"}, headers=headers)


def anchored(client, days) -> list[dict]:
    """The GET /audit/{day} bodies of the days that have an anchor: none before the first day
    with an entry."""
    found = [client.get(f"/audit/{day}") for day in days]
    return [response.json() for response in found if response.status_code == 200]


def erase(service, post_ids, post, as_author):
    """The drawn erasure: the author's removal (both links), or the one post, if it exists."""
    if as_author and LINKS[post]:
        service.remove_author(AUTHOR)
    elif post in post_ids and service.store.get_post(post_ids[post]) is not None:
        service.erase_post(post_ids[post])


@given(
    st.lists(st.lists(ACTION, max_size=5), min_size=2, max_size=3),
    st.integers(0, 2),
    st.integers(0, 2),
    st.booleans(),
)
@settings(max_examples=12, deadline=None, derandomize=True)
def test_each_days_root_equals_the_rebuild_of_its_own_leaves_after_any_erasure(
    days, erased_on, erased_post, as_author
):
    """A few posts over a few days with votes, an erasure (one post, or its author's) after any
    day's actions and before that day's daily run: every day's anchor equals the rebuild of that
    day's own leaves from GET /audit/{day}, tombstones included, and the days anchored before
    the erasure keep their leaves and their root."""
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock, store=MemoryStore())
    service = client.app.state.service
    labels, post_ids = [], {}
    for number, actions in enumerate(days):
        for kind, post, token in actions:
            act(client, post_ids, kind, post, token)
        if number == min(erased_on, len(days) - 1):
            before = anchored(client, labels)
            erase(service, post_ids, erased_post, as_author)
            for old in before:
                new = client.get(f"/audit/{old['day']}").json()
                hashes = [x["entry_hash"] for x in new["leaves"]]
                assert hashes == [x["entry_hash"] for x in old["leaves"]]
                assert new["merkle_root"] == old["merkle_root"]
        labels.append(day_of(clock.now))
        clock.advance(days=1)
        run(client, "daily", day=labels[-1])
    audits = anchored(client, labels)
    for body in audits:
        leaves = [leaf_hash(x["entry_hash"]) for x in body["leaves"]]
        assert body["entry_count"] == len(leaves)
        assert body["merkle_root"] == merkle_root(leaves).hex()
    # No day's root is mined here: step 4 rebuilds each day and reports it pending.
    assert passed(step_four(audits, {}))
    assert check_invariants(service.store, SETTLED_BY_HAND) == []
