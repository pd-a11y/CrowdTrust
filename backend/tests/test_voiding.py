"""Voiding a group of accounts (system design 4.1.7, appendix C.2, table 4.3): each account is
disabled first, then its votes are released one transaction each, out of the totals of an open
post and left as they are on a closed or a paused post; the design's test of the crowd path
(4.3.4) and the property of voiding (4.3.6). An administrator runs it; no route reaches it."""

import copy
import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from backend.adapters.memory_store import MemoryStore
from backend.adapters.store import StoreUnavailable, Tombstone, UserRecord
from backend.service.errors import ServiceError
from backend.times import iso
from tools import admin, void_accounts

from .conftest import SPEC, agree, auth
from .invariants import check_invariants
from .test_chain_runs import logged
from .test_corrections import counts, results, settled_post
from .test_robustness import BUSES, SCHED, STEADY, Clock, ManyUsers, make
from .test_roles import app_for, paths
from .test_settlement import recheck, three_votes

# ------------------------------------------------------------------ helpers


def started():
    clock = Clock()  # 2026-10-12 12:00 in Kuala Lumpur
    client, _ = make(verifier=ManyUsers(), clock=clock)
    return client, clock


def accounts(client, numbers, r=0, s=0):
    agree(client, [f"tok-user-{n}" for n in numbers])
    store = client.app.state.service.store
    for n in numbers:
        user = store.get_user(f"user{n}")
        user.r, user.s = r, s
        store.put_user(user)


def vote(client, post_id, n, choice="real"):
    return client.post(
        f"/posts/{post_id}/vote", json={"vote": choice}, headers=auth(f"tok-user-{n}")
    )


def cast(client, post_id, n, choice="real"):
    response = vote(client, post_id, n, choice)
    assert response.status_code == 200, response.text


def checked(client, text=None):
    body = {"text": text} if text else {"url": BUSES}
    return client.post("/checks", json=body).json()["post_id"]


def counted(record):
    """What the crowd leaves on a post: the totals, the score and the crowd's numbers."""
    return (
        record.real_weight,
        record.fake_weight,
        record.real_votes,
        record.fake_votes,
        record.score["trust_index"],
        record.score["blended_index"],
        record.crowd,
    )


COLLECTIONS = ("posts", "votes", "users", "history")


def documents(store):
    """Every document of the collections voiding could write, in either store, for comparing the
    whole store before and after."""
    if isinstance(store, MemoryStore):
        return copy.deepcopy({name: getattr(store, name) for name in COLLECTIONS})
    return {name: {d.id: d.to_dict() for d in store._col(name).stream()} for name in COLLECTIONS}


def service_of(client):
    return client.app.state.service


# ------------------------------------------------------------------ the design's test (4.3.4)


def test_after_voiding_each_posts_score_is_the_score_without_the_groups_votes():
    """Day 1: a group of new accounts and three settled ones vote on two posts. Day 2: the daily
    run closes day 1's entries, and the group is voided. Each post then counts what a twin
    service counts where only the settled accounts voted, and the change is one votes entry of
    day 2 per post: day 1's entries do not change."""
    group, others = range(1, 7), range(7, 10)
    voided, voided_clock = started()
    twin, twin_clock = started()
    for client in (voided, twin):
        accounts(client, group)
        accounts(client, others, r=3, s=1)
    posts = {}
    for client in (voided, twin):
        posts[client] = [checked(client), checked(client, "Buses are free on Sundays.")]
    for first, second in zip(posts[voided], posts[twin], strict=True):
        for n in group:
            cast(voided, first, n)
        for n in others:
            cast(voided, first, n, "fake")
            cast(twin, second, n, "fake")
    for client, clock in ((voided, voided_clock), (twin, twin_clock)):
        clock.advance(days=1)
        assert client.post("/internal/chain/daily", headers=SCHED).status_code == 200
    store = service_of(voided).store
    day_one = {post_id: store.entries_of(post_id) for post_id in posts[voided]}

    summary = service_of(voided).void_accounts([f"user{n}" for n in group])

    assert summary["votes_released"] == 12 and summary["accounts_voided"] == 6
    for mine, theirs in zip(posts[voided], posts[twin], strict=True):
        after = store.get_post(mine)
        assert counted(after) == counted(service_of(twin).store.get_post(theirs))
        entries = store.entries_of(mine)
        before = day_one[mine]
        assert entries[: len(before)] == before
        added = entries[len(before) :]
        assert [(e.cause, e.day) for e in added] in ([], [("votes", "2026-10-13")])
    assert store.votes_of("user1") == []
    assert [len(store.votes_of_post(p)) for p in posts[voided]] == [3, 3]
    by_hand = {f"user{n}": (3, 1) for n in others}
    assert check_invariants(store, by_hand, check_lease_s=STEADY.check_lease_s) == []


# ------------------------------------------------------------------ the property (4.3.6)


@given(
    ballots=st.lists(
        st.tuples(st.sampled_from(["real", "fake"]), st.integers(0, 4), st.integers(0, 4)),
        min_size=1,
        max_size=7,
    ),
    data=st.data(),
)
@settings(max_examples=15, deadline=None, derandomize=True)
def test_voiding_any_group_leaves_the_post_as_if_it_had_never_voted(ballots, data):
    """For any votes (a choice and the voter's r and s each) and any group of their voters,
    voided in any order and in one call or two, the post's totals and score equal those of the
    same post on which the group never voted."""
    voters = list(range(1, len(ballots) + 1))
    group = data.draw(st.lists(st.sampled_from(voters), unique=True), label="group")
    order = data.draw(st.permutations(group), label="order")
    split = data.draw(st.integers(0, len(order)), label="split")
    voided, _ = started()
    twin, _ = started()
    post_ids = {}
    for client in (voided, twin):
        for n, (_, r, s) in zip(voters, ballots, strict=True):
            accounts(client, [n], r=r, s=s)
        post_ids[client] = checked(client)
    for n, (choice, _, _) in zip(voters, ballots, strict=True):
        cast(voided, post_ids[voided], n, choice)
        if n not in group:
            cast(twin, post_ids[twin], n, choice)
    uids = [f"user{n}" for n in order]
    for part in (uids[:split], uids[split:]):
        if part:
            service_of(voided).void_accounts(part)
    after = service_of(voided).store.get_post(post_ids[voided])
    assert counted(after) == counted(service_of(twin).store.get_post(post_ids[twin]))


# ------------------------------------------------------------------ disabling


def test_the_account_is_disabled_keeps_its_record_and_its_next_vote_is_refused():
    client, clock = started()
    accounts(client, [1], r=2, s=1)
    first, second = checked(client), checked(client, "Buses are free on Sundays.")
    cast(client, first, 1)
    store = service_of(client).store
    summary = service_of(client).void_accounts(["user1"])
    user = store.get_user("user1")
    assert isinstance(user, UserRecord) and user.disabled_at == iso(clock.now)
    assert (user.email, user.r, user.s) == ("user1@example.com", 2, 1)
    assert summary["accounts"] == [
        {
            "uid": "user1",
            "status": "voided",
            "disabled_at": iso(clock.now),
            "released": 1,
            "left_closed": 0,
            "left_paused": 0,
        }
    ]
    # C.2: the same token is refused, on a post it never voted on and on the one it did.
    for post_id in (second, first):
        refused = vote(client, post_id, 1)
        assert (refused.status_code, refused.json()["code"]) == (401, "unauthorized")
    assert store.votes_of("user1") == []


def test_an_account_already_disabled_keeps_its_time_and_has_its_remaining_votes_released():
    client, clock = started()
    accounts(client, [1, 2])
    post_id = checked(client)
    cast(client, post_id, 1)
    store = service_of(client).store
    user = store.get_user("user1")
    user.disabled_at = "2026-10-01T00:00:00Z"
    store.put_user(user)
    clock.advance(hours=1)
    summary = service_of(client).void_accounts(["user1"])
    assert summary["accounts"][0]["disabled_at"] == "2026-10-01T00:00:00Z"
    assert summary["votes_released"] == 1
    assert store.get_user("user1").disabled_at == "2026-10-01T00:00:00Z"


def test_a_store_failure_halfway_leaves_the_account_disabled_and_a_rerun_releases_the_rest(
    monkeypatch,
):
    """The disabling is the first transaction, so a failure on the second vote leaves the
    account disabled and one vote released; the rerun keeps the time and releases the rest."""
    client, clock = started()
    accounts(client, [1, 2])
    posts = [checked(client)] + [checked(client, f"Claim number {n}.") for n in range(2)]
    for post_id in posts:
        cast(client, post_id, 2)
    store = service_of(client).store
    without = {post_id: counted(store.get_post(post_id)) for post_id in posts}
    for post_id in posts:
        cast(client, post_id, 1, "fake")
    inner, calls = store.transaction, []

    def failing(fn):
        calls.append(fn)
        if len(calls) == 3:  # the disabling, the first vote, then this one
            raise StoreUnavailable("the store did not answer")
        return inner(fn)

    monkeypatch.setattr(store, "transaction", failing)
    with pytest.raises(StoreUnavailable):
        service_of(client).void_accounts(["user1"])
    disabled_at = store.get_user("user1").disabled_at
    assert disabled_at == iso(clock.now) and len(store.votes_of("user1")) == 2
    monkeypatch.setattr(store, "transaction", inner)

    clock.advance(minutes=5)
    summary = service_of(client).void_accounts(["user1"])
    assert summary["votes_released"] == 2
    assert store.get_user("user1").disabled_at == disabled_at
    for post_id in posts:
        assert counted(store.get_post(post_id)) == without[post_id], post_id
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


def test_a_vote_that_is_gone_when_its_turn_comes_is_not_counted(monkeypatch):
    """Another run released it between this run's list of the account's votes and the vote's own
    transaction: nothing is left to release, and nothing is counted."""
    client, _ = started()
    accounts(client, [1])
    cast(client, checked(client), 1)
    service = service_of(client)
    listed_before = service.store.votes_of("user1")
    assert service.void_accounts(["user1"])["votes_released"] == 1
    monkeypatch.setattr(service.store, "votes_of", lambda uid: listed_before)
    assert service.void_accounts(["user1"])["votes_released"] == 0


# ------------------------------------------------------------------ closed and paused posts


def test_a_vote_on_a_closed_post_is_left_as_it_is():
    """4.1.7: a post whose verdict is published takes its score from the fact-check; the vote
    keeps its account (nothing is anonymised), and the post and its history do not move."""
    client, post_id, _, _, _ = settled_post()
    store = service_of(client).store
    before = (store.get_post(post_id), store.entries_of(post_id), store.votes_of_post(post_id))
    summary = service_of(client).void_accounts(["user1"])
    assert summary["accounts"][0]["left_closed"] == 1 and summary["votes_released"] == 0
    assert (store.get_post(post_id), store.entries_of(post_id)) == before[:2]
    assert store.votes_of_post(post_id) == before[2]
    assert store.get_user("user1").disabled_at is not None


def test_a_vote_on_a_paused_post_is_left_until_the_voiding_runs_again_the_next_day():
    """I5: a correction closed the day's votes entry, so releasing the vote that day would open a
    second one. The vote waits; the next day the same command releases it into that day's entry."""
    client, post_id, clock, _, _ = settled_post()
    service = service_of(client)
    service.correct_fact_check(post_id)
    store = service.store
    before = (store.get_post(post_id), store.entries_of(post_id))
    summary = service.void_accounts(["user1"])
    assert summary["accounts"][0]["left_paused"] == 1 and summary["votes_left_paused"] == 1
    assert (store.get_post(post_id), store.entries_of(post_id)) == before
    assert store.get_vote(post_id, "user1") is not None

    clock.advance(days=1)
    summary = service.void_accounts(["user1"])
    assert summary["votes_released"] == 1
    record = store.get_post(post_id)
    assert (record.real_votes, record.fake_votes) == (0, 1)
    added = store.entries_of(post_id)[len(before[1]) :]
    assert [(e.cause, e.day) for e in added] in ([], [("votes", "2026-10-14")])
    assert store.get_vote(post_id, "user1") is None
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


def test_a_correction_drops_the_vote_a_voided_account_left_on_the_closed_post():
    """Voiding leaves a vote on a post whose verdict is published. A correction of that verdict
    puts the score back to the blend of the votes, so it drops the voided account's vote first:
    the post then counts what a twin counts on which that account never voted, the change is the
    one correction entry, and the count the wrong verdict gave the account is taken back."""
    voided, post_id, _, _, _ = settled_post(users=(1, 2, 3))
    twin, twin_post, _, _, _ = settled_post(users=(2, 3))
    service, store = service_of(voided), service_of(voided).store
    assert counts(store, "user1") == (0, 1)
    service.void_accounts(["user1"])
    before = store.entries_of(post_id)

    preview = service.preview_correction(post_id)
    assert store.get_vote(post_id, "user1") is not None
    summary = service.correct_fact_check(post_id)
    service_of(twin).correct_fact_check(twin_post)

    assert preview["votes_voided"] == summary["votes_voided"] == 1
    assert summary["votes_reversed"] == 3
    assert counted(store.get_post(post_id)) == counted(service_of(twin).store.get_post(twin_post))
    assert results(store, post_id) == [("user2", ""), ("user3", "")]
    assert counts(store, "user1") == (0, 0)
    assert store.get_user("user1").disabled_at is not None
    assert [e.cause for e in store.entries_of(post_id)[len(before) :]] == ["correction"]
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


def test_a_correction_drops_a_voided_vote_that_no_verdict_settled():
    """A vote cast on the fact-check's publication day holds no result (C.6) and is on the post
    all the same: voided, it is dropped by the correction like any other."""
    client, post_id, _ = three_votes()
    assert recheck(client)["processed"] == 1
    service, store = service_of(client), service_of(client).store
    assert store.get_vote(post_id, "user2").settled is None
    service.void_accounts(["user2"])

    summary = service.correct_fact_check(post_id)

    assert (summary["votes_voided"], summary["votes_reversed"]) == (1, 2)
    assert store.get_vote(post_id, "user2") is None
    record = store.get_post(post_id)
    assert (record.real_votes, record.fake_votes) == (1, 1)
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


def test_a_correction_keeps_the_votes_of_accounts_that_were_not_voided():
    client, post_id, _, _, _ = settled_post(users=(1, 2, 3))
    summary = service_of(client).correct_fact_check(post_id)
    assert summary["votes_voided"] == 0
    record = service_of(client).store.get_post(post_id)
    assert (record.real_votes, record.fake_votes) == (2, 1)
    assert len(service_of(client).store.votes_of_post(post_id)) == 3


# ------------------------------------------------------------------ refusals and the preview


def test_an_unknown_account_refuses_the_whole_call_before_any_write():
    client, _ = started()
    accounts(client, [1])
    post_id = checked(client)
    cast(client, post_id, 1)
    store = service_of(client).store
    before = documents(store)
    with pytest.raises(ServiceError) as refused:
        service_of(client).void_accounts(["user1", "nobody"])
    assert refused.value.code == "not_found" and "nobody" in str(refused.value)
    assert documents(store) == before
    with pytest.raises(ServiceError) as refused:
        service_of(client).void_accounts([])
    assert refused.value.code == "invalid_request"


def test_a_deleted_account_is_reported_and_skipped():
    client, _ = started()
    accounts(client, [1, 2])
    post_id = checked(client)
    cast(client, post_id, 2)
    store = service_of(client).store
    store.put_tombstone(Tombstone("user1", "2026-10-12T03:00:00Z", "2026-10-13T03:00:00Z"))
    summary = service_of(client).void_accounts(["user1", "user2", "user2"])
    assert [(a["uid"], a["status"]) for a in summary["accounts"]] == [
        ("user1", "deleted"),
        ("user2", "voided"),
    ]
    assert (summary["accounts_voided"], summary["accounts_deleted"]) == (1, 1)
    assert isinstance(store.get_user("user1"), Tombstone)


def test_the_preview_writes_nothing_and_says_what_the_voiding_will_do(monkeypatch):
    client, _, _, facts, _ = settled_post(users=(1, 2))
    service = service_of(client)
    facts.found = None  # the next post finds no fact-check, so its voting stays open
    open_post = checked(client, "Buses are free on Sundays.")
    cast(client, open_post, 1)
    store = service.store
    before = documents(store)
    found = logged(monkeypatch, client, "accounts_voided")
    preview = service.preview_void(["user1"])
    assert documents(store) == before and found == []
    summary = service.void_accounts(["user1"])
    assert preview == summary
    assert (summary["votes_released"], summary["votes_left_closed"]) == (1, 1)
    assert found == [{"accounts": 1, "votes_released": 1}]


@pytest.mark.parametrize("role", ["public", "internal", "all"])
def test_no_route_voids_an_account(role):
    assert not [p for p in paths(app_for(role)) if "void" in p or "suspicious" in p]
    assert not [p for p in SPEC["paths"] if "void" in p or "suspicious" in p]


def test_the_summary_and_the_event_hold_no_email(monkeypatch):
    client, _ = started()
    accounts(client, [1])
    cast(client, checked(client), 1)
    found = logged(monkeypatch, client, "accounts_voided")
    summary = service_of(client).void_accounts(["user1"])
    assert "@" not in str(summary) and "@" not in str(found)
    assert "user1" not in str(found)


# ------------------------------------------------------------------ the administrator's script


def suspicious_day(client, clock):
    """Day 1: six new accounts vote Real on one post, two of them with one Gmail inbox; day 2 is
    when the person on call reads the report."""
    accounts(client, range(1, 7))
    store = service_of(client).store
    for n, email in ((1, "kim.lee@gmail.com"), (2, "kimlee@gmail.com")):
        user = store.get_user(f"user{n}")
        user.email = email
        store.put_user(user)
    post_id = checked(client)
    for n in range(1, 7):
        cast(client, post_id, n)
    clock.advance(days=1)
    return post_id


def test_the_script_reports_a_day_with_account_ids_and_no_email(capsys):
    client, clock = started()
    post_id = suspicious_day(client, clock)
    store = service_of(client).store
    before = documents(store)
    assert void_accounts.main(["report", "2026-10-12"], service=service_of(client)) == 0
    printed = capsys.readouterr().out
    assert printed.startswith("Listed for 2026-10-12 (nothing written):")
    [listed] = json.loads(printed.split("\n", 1)[1])
    assert listed["post_id"] == post_id and listed["votes"] == 6
    assert listed["new_on_majority"] == [f"user{n}" for n in range(1, 7)]
    assert listed["same_email"] == ["user1", "user2"]
    assert "@" not in printed
    assert documents(store) == before
    assert void_accounts.main(["report", "2026-10-13"], service=service_of(client)) == 0
    assert "No post is listed for 2026-10-13" in capsys.readouterr().out


def test_the_script_previews_without_yes_voids_with_it_and_exits_1_on_a_refusal(capsys):
    client, clock = started()
    post_id = suspicious_day(client, clock)
    service = service_of(client)
    store = service.store
    before = documents(store)
    group = [f"user{n}" for n in range(1, 7)]

    assert void_accounts.main(["void", *group], service=service) == 0
    shown = capsys.readouterr().out
    assert shown.startswith("Would void (nothing written; run again with --yes):")
    assert json.loads(shown.split("\n", 1)[1])["votes_released"] == 6
    assert documents(store) == before

    assert void_accounts.main(["void", *group, "--yes"], service=service) == 0
    printed = capsys.readouterr().out
    assert printed.startswith("Voided:")
    assert json.loads(printed.split("\n", 1)[1])["accounts_voided"] == 6
    assert store.votes_of_post(post_id) == []
    assert all(store.get_user(uid).disabled_at for uid in group)
    assert "@" not in printed

    assert void_accounts.main(["void", "user1", "nobody", "--yes"], service=service) == 1
    assert "refused (not_found)" in capsys.readouterr().out


def test_the_script_says_to_run_again_tomorrow_when_a_post_is_paused(capsys):
    client, post_id, _, _, _ = settled_post()
    service = service_of(client)
    service.correct_fact_check(post_id)
    assert void_accounts.main(["void", "user1", "--yes"], service=service) == 0
    assert "run the same command again tomorrow" in capsys.readouterr().out


def test_the_script_refuses_an_env_that_is_not_productions(tmp_path, monkeypatch):
    monkeypatch.setenv("CROWDTRUST_STORE", "memory")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")
    env = tmp_path / "prod.env"
    env.write_text("CROWDTRUST_STORE=firestore\n", encoding="utf-8")
    for argv in (["report", "2026-10-12"], ["void", "user1", "--yes"]):
        with pytest.raises(SystemExit) as stopped:
            void_accounts.main([*argv, "--env", str(env)])
        assert stopped.value.code == admin.NOT_PRODUCTION
