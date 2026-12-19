"""The seven invariants of system design 4.2.2, checked over a whole store.

I1  a post's score is the after of its last history entry (the open votes entry counted);
I2  at most one vote per account on a post, and the post's counts and weights are its votes';
I3  at most one check of a post in progress;
I4  a closed entry does not change: its hash still recomputes from what it holds;
I5  one votes entry per post and Malaysian day;
I6  a post's closed entries are a prefix by seq, each holding the hash of the one before;
I7  a vote is settled at most once, and an author's record moves once per verdict.

The checker reads a store as it stands, through the store's own operations and, to list the
documents, the tests' way of reading a collection in either store (`count_documents` in
conftest does the same). A snapshot cannot see a change, so I4 is checked through the hash, and
I7 through the counts: each settled vote raised its account's count once, and each settled
verdict raised its author's once, so the counts equal what the settlements left on the votes and
the posts. Counts a test gave by hand are passed in as `counts_before`.

It returns what it found wrong, one sentence each; a test asserts the list is empty.
"""

from dataclasses import asdict
from datetime import datetime

from backend.adapters.memory_store import MemoryStore
from backend.adapters.store import REGISTRATION, CheckRecord, UserRecord, record_from
from backend.pipeline.audit import ZERO, audit_fields, entry_hash
from backend.pipeline.crowd_module import CrowdModule
from backend.settings import Settings

from .conftest import USERS

# The result a settlement keeps on a vote, and the count of the account it raised (table 4.3).
COUNT_OF = {"right": "r", "wrong": "s"}
# conftest's `settled` gives every test account two right and two wrong votes by hand.
SETTLED_BY_HAND = {identity.uid: (2, 2) for identity in USERS.values()}


def check_invariants(
    store, counts_before: dict | None = None, check_lease_s: float | None = None
) -> list[str]:
    """Every post of `store` against I1 to I7, and every account and author against I7.

    `counts_before` maps a uid to the (r, s) a test gave the account by hand before any verdict
    (conftest's `settled`), and a handle to the (true_count, false_count) given to an author;
    anything not named started at zero. `check_lease_s` is the lease after which a check may be
    taken over (I3); left out, it is the service's default, so a test whose service was built with
    another lease passes that one."""
    counts_before = counts_before or {}
    if check_lease_s is None:
        check_lease_s = Settings().check_lease_s
    found: list[str] = []
    votes_by_uid: dict[str, list] = {}
    verdicts_by_author: dict[str, list[str]] = {}
    for post_id in post_ids(store):
        record = store.get_post(post_id)
        votes = store.votes_of_post(post_id)
        found += check_post(store, record, votes)
        found += check_registration(record, checks_of(store, post_id), check_lease_s)
        for vote in votes:
            if vote.uid:
                votes_by_uid.setdefault(vote.uid, []).append(vote)
        handle = record.post.get("author_handle")
        verdict = settled_verdict(record)
        if handle and verdict is not None:
            verdicts_by_author.setdefault(handle, []).append(verdict)
    # Every account, with or without a vote left: a count no settlement stands behind is a vote
    # settled twice, or one whose settlement a correction did not take back (4.2.5).
    for uid in sorted(set(votes_by_uid) | set(documents(store, "users"))):
        before = counts_before.get(uid, (0, 0))
        found += check_account(store.get_user(uid), uid, votes_by_uid.get(uid, []), before)
    for handle in sorted(set(verdicts_by_author) | author_handles(store)):
        before = counts_before.get(handle, (0, 0))
        found += check_author(store, handle, verdicts_by_author.get(handle, []), before)
    return found


# ------------------------------------------------------------------ listing the documents


def documents(store, collection: str) -> dict[str, dict]:
    """Every document of a collection by its key, in either store."""
    if isinstance(store, MemoryStore):
        return dict(getattr(store, collection))
    return {d.id: d.to_dict() for d in store._col(collection).stream()}


def post_ids(store) -> list[str]:
    return sorted(documents(store, "posts"))


def checks_of(store, post_id: str) -> list[CheckRecord]:
    """The checks registered on a post. Firestore keeps the jobs' leases in the same collection
    under REGISTRATION (C.6); they are no check."""
    found = []
    for key, data in documents(store, "checks").items():
        if not key.startswith(REGISTRATION) and data.get("post_id") == post_id:
            found.append(record_from(CheckRecord, data))
    return found


def author_handles(store) -> set[str]:
    """The authors that have a record of their own, removed ones aside."""
    return {key for key, data in documents(store, "authors").items() if not data.get("removed")}


# ------------------------------------------------------------------ one post: I1, I2, I4 to I6


def check_post(store, record, votes) -> list[str]:
    """The post's score, its votes and its history."""
    post_id = record.post["post_id"]
    entries = store.entries_of(post_id)
    found = check_votes(record, votes)
    if record.score is None:
        if entries:
            found.append(f"{post_id}: has history but no score (I1)")
        return found
    if not entries:
        return found + [f"{post_id}: has a score but no history entry (I1)"]
    last = entries[-1]
    if record.score["trust_index"] != last.after:
        found.append(
            f"{post_id}: the score is {record.score['trust_index']} but the last entry's after "
            f"is {last.after} (I1)"
        )
    if record.history_seq != last.seq:
        found.append(
            f"{post_id}: history_seq is {record.history_seq} but the last entry is seq "
            f"{last.seq} (I1)"
        )
    return found + check_history(post_id, entries, record.post_key)


def check_votes(record, votes) -> list[str]:
    """I2: one vote per account, and the post's totals are its votes' (anonymised ones too)."""
    post_id = record.post["post_id"]
    found = []
    uids = [vote.uid for vote in votes if vote.uid]
    for uid in sorted({uid for uid in uids if uids.count(uid) > 1}):
        found.append(f"{post_id}: {uid} has {uids.count(uid)} votes (I2)")
    for choice in ("real", "fake"):
        mine = [vote for vote in votes if vote.choice == choice]
        count, weight = getattr(record, f"{choice}_votes"), getattr(record, f"{choice}_weight")
        if count != len(mine):
            found.append(f"{post_id}: {choice}_votes is {count} for {len(mine)} votes (I2)")
        if weight != sum(vote.weight for vote in mine):
            total = sum(vote.weight for vote in mine)
            found.append(f"{post_id}: {choice}_weight is {weight} for votes weighing {total} (I2)")
    return found


def check_history(post_id: str, entries, post_key: str) -> list[str]:
    """I4 to I6 over a post's entries, which the store returns by seq. Each entry is written with
    the pseudonym stored in the post document (4.1.8.5), so one under another is no link of the
    post's chain."""
    found = []
    seqs = [entry.seq for entry in entries]
    if seqs != list(range(1, len(entries) + 1)):
        found.append(f"{post_id}: the entries are numbered {seqs}, not 1 to {len(entries)} (I6)")
    open_entries = [entry for entry in entries if entry.entry_hash is None]
    if open_entries and open_entries != entries[-1:]:
        found.append(
            f"{post_id}: an open entry is not the last one, so the closed ones are no prefix (I6)"
        )
    for entry in open_entries:
        if entry.cause != "votes" or entry.chain_status != "open":
            found.append(f"{post_id}: seq {entry.seq} is open but is a {entry.cause} entry (I6)")
    for entry in entries:
        if entry.post_key != post_key:
            found.append(f"{post_id}: seq {entry.seq} carries another pseudonym than its post (I6)")
    previous = ZERO
    for entry in entries:
        if entry.prev_hash != previous:
            found.append(
                f"{post_id}: seq {entry.seq} does not hold the hash of the one before (I6)"
            )
        if entry.entry_hash is not None:
            recomputed = entry_hash(audit_fields(asdict(entry), entry.post_key))
            if recomputed != entry.entry_hash:
                found.append(f"{post_id}: seq {entry.seq} changed after it was closed (I4)")
        previous = entry.entry_hash
    days = [entry.day for entry in entries if entry.cause == "votes"]
    for day in sorted({day for day in days if days.count(day) > 1}):
        found.append(f"{post_id}: {days.count(day)} votes entries on {day} (I5)")
    return found


# ------------------------------------------------------------------ the registration: I3


def check_registration(record, checks, check_lease_s: float) -> list[str]:
    """I3: the post names at most one check, a running one of its own; any other check of the
    post still marked running was taken over by a later registration, after its lease. A check
    that stopped half-way is never marked ended (4.2.2), so its document still says running."""
    post_id = record.post["post_id"]
    found = []
    by_id = {check.check_id: check for check in checks}
    named = by_id.get(record.running_check_id) if record.running_check_id else None
    if record.running_check_id and (named is None or named.status != "running"):
        found.append(f"{post_id}: names check {record.running_check_id}, which is not running (I3)")
    for check in checks:
        if check.status != "running" or check is named:
            continue
        started = instant(check.started_at)
        later = [instant(c.started_at) for c in checks if instant(c.started_at) > started]
        if not later:
            found.append(f"{post_id}: check {check.check_id} runs beside the one it names (I3)")
        elif (min(later) - started).total_seconds() < check_lease_s:
            found.append(f"{post_id}: check {check.check_id} was taken over within its lease (I3)")
    return found


def instant(value: str) -> datetime:
    """The moment a stored time names, so that two are compared as times, whatever their form."""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# ------------------------------------------------------------------ the settlements: I7


def settled_verdict(record) -> str | None:
    """The verdict ("real" or "fake") the post's settlement gave its author, or None when no
    verdict is settled on it or the rating was mixed (B.10)."""
    fc = record.fact_check or {}
    if record.settled_fact_check is None or record.settled_fact_check != fc.get("claim_hash"):
        return None
    return CrowdModule().verdict(fc.get("mapped_score"))


def check_account(user, uid: str, votes, before: tuple[int, int]) -> list[str]:
    """I7 for one account: each of its votes with a result raised its r or s once."""
    if not isinstance(user, UserRecord):
        return []  # deleted: the tombstone keeps no count
    found = []
    given = {"r": before[0], "s": before[1]}
    for result, count in COUNT_OF.items():
        expected = given[count] + sum(vote.settled == result for vote in votes)
        held = getattr(user, count)
        if held != expected:
            found.append(f"account {uid}: {count} is {held} for {expected} settled (I7)")
    return found


def check_author(store, handle: str, verdicts: list[str], before: tuple[int, int]) -> list[str]:
    """I7 for one author: each settled verdict on the author's posts moved the record once."""
    author = store.get_author(handle)
    if author is not None and author.removed:
        return []
    true_count, false_count = before
    for verdict in verdicts:
        true_count, false_count = CrowdModule().author_after(true_count, false_count, verdict)
    held = (
        (0, 0, 0, 0)
        if author is None
        else (author.true_count, author.false_count, author.r, author.s)
    )
    expected = (true_count, false_count, true_count, false_count)
    if held != expected:
        return [f"author {handle}: counts (true, false, r, s) are {held}, not {expected} (I7)"]
    return []
