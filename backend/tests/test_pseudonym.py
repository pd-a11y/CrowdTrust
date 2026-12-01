"""4.1.8: a post's pseudonym does not change in the post's life. A new HMAC key is for the posts
first checked after it; the earlier ones keep theirs, and the outsider's check passes on both. The
two keys are two apps on one store and one chain, as two revisions of the service are."""

from fastapi.testclient import TestClient

from backend.adapters.chain import FakeChain
from backend.adapters.keys import Keys
from backend.main import create_app
from backend.pipeline.audit import post_key
from backend.pipeline.pipeline import Pipeline
from backend.pipeline.verify import check_days, check_history, passed
from backend.settings import Settings

from .conftest import FakeScheduler, FakeVerifier, ReadingStub, agree, auth, make_store, settled
from .test_chain import BUSES, Clock, by_day, checked, confirm, history, in_flight, run
from .test_check_life import BUSES_ID, StoppingGate
from .test_robustness import FakeFactChecks, FakeGate

CLAIM = "Buses are free from Monday."


class Service:
    """One store, one chain and one clock; `under(key)` is the service started with that key. With
    k = 1 a single vote moves the Trust Index, so it has its history entry."""

    def __init__(self, gate=None):
        self.store, self.chain, self.clock = make_store(), FakeChain(), Clock()
        self.gate = gate or FakeGate()

    def under(self, key: str) -> TestClient:
        app = create_app(
            Settings(firebase_project_id="test", chain_receipt_wait_s=0, crowd_k=1),
            FakeVerifier(),
            store=self.store,
            pipeline=Pipeline(
                reader=ReadingStub(), gate=self.gate, fact_checks=FakeFactChecks("error")
            ),
            scheduler=FakeScheduler(),
            clock=self.clock,
            keys=Keys(hmac_key=key),
            chain=self.chain,
            sleep=lambda seconds: None,
        )
        return settled(agree(TestClient(app)))

    def pseudonym(self, key: str, post_id: str) -> str:
        return post_key(key, post_id, self.store.get_post(post_id).k_post)

    def events(self, name: str) -> list[dict]:
        return [e for e in self.chain.events if e["event"] == name]


def vote(client, post_id, token):
    sent = client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth(token))
    assert sent.status_code == 200, sent.text


def send(service, client, job):
    """One chain run, and every transaction that follows from it confirmed and written back."""
    run(client, job)
    while in_flight(client) is not None:
        confirm(service.chain, int(service.clock().timestamp()))
        run(client, "batch")


def test_after_a_rotation_an_earlier_post_keeps_its_pseudonym_and_a_later_one_has_the_new_keys():
    service = Service()
    before = service.under("old")
    earlier = checked(before)
    vote(before, earlier, "tok-alice")  # an open entry, which closes after the rotation
    send(service, before, "batch")
    old = service.pseudonym("old", earlier)
    assert history(before, earlier)[0]["post_key"] == old

    after = service.under("new")
    assert history(after, earlier)[0]["post_key"] == old
    later = checked(after, CLAIM)
    new = service.pseudonym("new", later)
    assert history(after, later)[0]["post_key"] == new

    # The earlier post goes on after the rotation: its open entry closes, and a vote of the next
    # day adds one.
    service.clock.advance(days=1)
    send(service, after, "daily")
    vote(after, earlier, "tok-bob")
    vote(after, later, "tok-bob")
    service.clock.advance(days=1)
    send(service, after, "daily")
    for post_id, key, entries in ((earlier, old, 3), (later, new, 2)):
        stored = service.store.entries_of(post_id)
        assert [e.post_key for e in stored] == [key] * entries
        body, shown = history(after, post_id)
        assert body["post_key"] == key
        assert [e["seq"] for e in body["entries"]] == list(range(entries, 0, -1))  # newest first
        assert [e["chain_status"] for e in shown] == ["on_chain"] * entries
        # The outsider's steps on the post, with the pseudonym the route returns.
        found = [e for e in service.events("ScoreRecorded") if e["postKey"] in (key, "0x" + key)]
        assert len(found) == entries
        findings = check_history(body, found)
        assert passed(findings), findings
        assert {f.step for f in findings} == {2, 3}

    days = [after.get(f"/audit/{day}").json() for day in ("2026-11-07", "2026-11-08")]
    assert {leaf["post_key"] for day in days for leaf in day["leaves"]} == {old, new}
    assert passed(check_days(days, by_day(service.events("DayRecorded"))))


def test_a_gated_post_is_shown_the_pseudonym_its_first_entry_would_take():
    """The gate stopped it, so it has no entry and nothing on the chain: the key in force is the
    one its first entry takes ("Check anyway"), and from then on the post keeps it."""
    service = Service(StoppingGate())
    assert checked(service.under("old")) == BUSES_ID
    after = service.under("new")
    body, entries = history(after, BUSES_ID)
    assert entries == [] and body["post_key"] == service.pseudonym("new", BUSES_ID)
    anyway = after.post("/checks", json={"url": BUSES, "override_gate": True})
    assert anyway.json()["result"]["score"] is not None
    for client in (after, service.under("newer")):
        body, [entry] = history(client, BUSES_ID)
        assert body["post_key"] == service.pseudonym("new", BUSES_ID)
        assert service.store.entries_of(BUSES_ID)[0].post_key == body["post_key"]


def test_the_history_reads_the_posts_entries_once(monkeypatch):
    service = Service()
    client = service.under("old")
    post_id = checked(client)
    reads, entries_of = [], service.store.entries_of
    monkeypatch.setattr(service.store, "entries_of", lambda p: reads.append(p) or entries_of(p))
    assert len(history(client, post_id)[1]) == 1
    assert reads == [post_id]
