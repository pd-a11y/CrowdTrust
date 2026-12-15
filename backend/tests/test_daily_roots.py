"""Test 8 of system design 4.3.4.2 and property group 5 of 4.3.6.1: one Merkle tree a day
(figure 4.13).

Hypothesis generates from 1 to 2,000 history entries split into days at random, the tombstones of
erased posts and the open vote entries the daily job closes among them, and puts them straight
into the memory store. Each day's root from the daily job (`ChainRecorder.anchor_days`) equals the
root of an independent implementation of RFC 6962 written here, which builds the tree bottom up,
level by level, where audit.py splits it top down at the largest power of two; and changing,
removing or reordering any entry changes the root of its day. The root step 4 of the outsider's
check rebuilds from the hashes GET /audit/{day} gives equals the day's anchor, and a day without
entries has 0 and SHA-256 of the empty string (4.1.8.7).
"""

import copy
import hashlib
import random
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, timedelta

from hypothesis import given, settings
from hypothesis import strategies as st

from backend.adapters.memory_store import MemoryStore
from backend.adapters.store import (
    DayAnchor,
    ErasedEntry,
    HistoryEntry,
    JobRegistration,
    erased_key,
    history_key,
)
from backend.pipeline.chain_recorder import CHAIN_JOB, ChainRecorder
from backend.pipeline.verify import check_day, passed
from backend.settings import Settings
from backend.times import stamp

from .conftest import schema_errors
from .test_audit import INPUTS, ROOTS
from .test_chain import make

# A drawn history starts on FIRST_DAY; the daily job runs at NOW, after its last day, as RUN.
FIRST_DAY = date(2026, 10, 1)
NOW = datetime(2026, 12, 1, 2, 0, tzinfo=UTC)
RUN = "run_daily_roots"
# The prev_hash of a post's first entry.
ZERO = "0" * 64
# SHA-256 of the empty string, as hex: the root of a day without entries.
EMPTY = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


# ---- RFC 6962, built bottom up


def rfc6962_root(hashes: list[str]) -> bytes:
    """RFC 6962's Merkle Tree Hash of entry hashes (hex), built bottom up: a leaf is
    SHA-256(0x00 ‖ entry hash), each level pairs its nodes from the left into
    SHA-256(0x01 ‖ left ‖ right), and a last node without a partner goes up a level as it is,
    never paired with itself. That is the tree RFC 6962 defines top down, split at the largest
    power of two below the number of leaves. No hashes: SHA-256 of the empty string."""
    if not hashes:
        return hashlib.sha256(b"").digest()
    level = [hashlib.sha256(b"\x00" + bytes.fromhex(h)).digest() for h in hashes]
    while len(level) > 1:
        paired = [
            hashlib.sha256(b"\x01" + level[i] + level[i + 1]).digest()
            for i in range(0, len(level) - 1, 2)
        ]
        if len(level) % 2:
            paired.append(level[-1])
        level = paired
    return level[0]


def test_the_independent_root_gives_rfc_6962s_test_vectors():
    assert rfc6962_root([]).hex() == EMPTY
    for n, root in enumerate(ROOTS, start=1):
        assert rfc6962_root([data.hex() for data in INPUTS[:n]]).hex() == root


# ---- a drawn history, put straight into the memory store


@dataclass(frozen=True)
class Drawn:
    """What Hypothesis draws for a history: how many entries, where each day's entries end (day k
    holds those from the end of day k - 1 up to its own end, none when the two are equal), how
    many posts, and the seed of the rest. The rest comes from the seed because a draw for each of
    2,000 entries would take more than Hypothesis draws for one example."""

    entries: int
    ends: tuple[int, ...]
    posts: int
    seed: int


@st.composite
def histories(draw, most_entries: int, most_days: int) -> Drawn:
    entries = draw(st.integers(1, most_entries))
    cuts = draw(st.lists(st.integers(0, entries), max_size=most_days - 1))
    posts = draw(st.integers(1, 40))
    return Drawn(entries, (*sorted(cuts), entries), posts, draw(st.integers(0, 2**32 - 1)))


@dataclass(frozen=True)
class Leaf:
    """One drawn entry as a leaf: the key of its document in `history`, its day, what orders it
    among the day's leaves, and its hash."""

    key: str
    day: str
    post_key: str
    seq: int
    entry_hash: str


def day_label(number: int) -> str:
    return (FIRST_DAY + timedelta(days=number)).isoformat()


def put_history(store: MemoryStore, drawn: Drawn, recorder: ChainRecorder) -> list[Leaf]:
    """Writes the drawn entries straight into the store's `history` and returns them as leaves.
    Each entry is of a post the seed picks and continues that post's chain of hashes. The entries
    of about one post in five are tombstones (an erased post, C.3), and the last entry of about
    half the other posts is still open: a day's votes, which the daily job closes before it reads
    the day's leaves. An entry is closed here as the service closes it; an open one keeps the hash
    it will be closed with, since the hash covers nothing that closing writes."""
    rnd = random.Random(drawn.seed)
    keys = [f"{rnd.getrandbits(256):064x}" for _ in range(drawn.posts)]
    erased = {post for post in range(drawn.posts) if rnd.random() < 0.2}
    chains: dict[int, list[HistoryEntry]] = {post: [] for post in range(drawn.posts)}
    start = 0
    for number, end in enumerate(drawn.ends):
        day = day_label(number)
        for _ in range(start, end):
            post = rnd.randrange(drawn.posts)
            chain = chains[post]
            seq = len(chain) + 1
            entry = HistoryEntry(
                post_id=f"x:{1845000000000000000 + post}",
                seq=seq,
                at=f"{day}T04:00:00Z",
                day=day,
                before=chain[-1].after if chain else None,
                after=rnd.randint(0, 100),
                cause="votes" if chain else "first_check",
                machine=48,
                real_votes=rnd.randint(0, 3),
                fake_votes=rnd.randint(0, 3),
                post_key=keys[post],
                prev_hash=chain[-1].entry_hash if chain else ZERO,
            )
            chain.append(recorder.close(entry))
        start = end
    leaves = []
    for post, chain in chains.items():
        for entry in chain:
            if post in erased:
                key = erased_key()
                tombstone = ErasedEntry(entry.day, entry.post_key, entry.seq, entry.entry_hash)
                store.history[key] = tombstone.document()
            else:
                key = history_key(entry.post_id, entry.seq)
                still_open = entry is chain[-1] and entry.seq > 1 and rnd.random() < 0.5
                if still_open:
                    stored = replace(entry, entry_hash=None, chain_status="open", closed_at=None)
                else:
                    stored = entry
                store.history[key] = asdict(stored)
            leaves.append(Leaf(key, entry.day, entry.post_key, entry.seq, entry.entry_hash))
    return leaves


def by_day(leaves: list[Leaf]) -> dict[str, list[Leaf]]:
    """Each day's leaves in (post_key, seq) order, worked out from what was drawn."""
    days: dict[str, list[Leaf]] = {}
    for leaf in sorted(leaves, key=lambda leaf: (leaf.post_key, leaf.seq)):
        days.setdefault(leaf.day, []).append(leaf)
    return days


def job_store() -> tuple[MemoryStore, ChainRecorder]:
    """A memory store whose chain jobs' lease the run RUN holds, and a recorder on it without a
    chain: anchoring a day needs none."""
    store = MemoryStore()
    until = stamp(NOW + timedelta(hours=1))
    store.put_job(JobRegistration(CHAIN_JOB, run_id=RUN, lease_until=until))
    return store, ChainRecorder(
        None, store, Settings(firebase_project_id="test"), clock=lambda: NOW
    )


def flipped(entry_hash: str) -> str:
    """The hash with its last hex digit changed."""
    return entry_hash[:-1] + ("1" if entry_hash[-1] == "0" else "0")


# ---- test 8


@given(histories(most_entries=2000, most_days=12), st.data())
@settings(max_examples=30, deadline=None, derandomize=True)
def test_each_days_root_from_the_daily_job_is_rfc_6962s_root_of_its_own_leaves(drawn, data):
    """Every day from the first day with an entry to the last is anchored, in date order, with
    the number of its own leaves and the root of their tree alone, the day's open vote entries
    closed first; a day without entries has 0 and the empty tree's root. Changing, removing or
    reordering one entry of a day changes that day's root."""
    store, recorder = job_store()
    leaves = put_history(store, drawn, recorder)
    days = by_day(leaves)
    first, last = min(days), day_label(len(drawn.ends) - 1)
    anchors = recorder.anchor_days(RUN, last)

    expected = [day_label(n) for n in range(len(drawn.ends)) if day_label(n) >= first]
    assert [anchor.day for anchor in anchors] == expected
    for anchor in anchors:
        hashes = [leaf.entry_hash for leaf in days.get(anchor.day, [])]
        assert (anchor.entry_count, anchor.merkle_root) == (len(hashes), rfc6962_root(hashes).hex())
        assert store.get_anchor(anchor.day) == anchor
    assert all(document["entry_hash"] for document in store.history.values())

    # One entry of a drawn day changed, removed or swapped with another of the day; the job then
    # anchors that day again on a store that holds the history so changed.
    day = data.draw(st.sampled_from(sorted(days)), label="day")
    of_day = days[day]
    hashes = [leaf.entry_hash for leaf in of_day]
    j = data.draw(st.integers(0, len(of_day) - 1), label="entry")
    hows = ("change", "remove", "reorder") if len(of_day) > 1 else ("change", "remove")
    how = data.draw(st.sampled_from(hows), label="how")
    history = copy.deepcopy(store.history)
    if how == "change":
        # An entry's leaf is its hash, which a change of any of its fields changes (test_audit).
        hashes[j] = history[of_day[j].key]["entry_hash"] = flipped(hashes[j])
    elif how == "remove":
        del history[of_day[j].key]
        del hashes[j]
    else:
        k = data.draw(st.integers(0, len(of_day) - 2), label="other")
        k += k >= j
        history[of_day[j].key]["entry_hash"] = hashes[k]
        history[of_day[k].key]["entry_hash"] = hashes[j]
        hashes[j], hashes[k] = hashes[k], hashes[j]
    changed, again = job_store()
    changed.history = history
    # The day before has its anchor, so the job anchors this day alone.
    before = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    changed.put_anchor(DayAnchor(before, 0, EMPTY))
    [anchor] = again.anchor_days(RUN, day)
    assert anchor.day == day and anchor.entry_count == len(hashes)
    assert anchor.merkle_root == rfc6962_root(hashes).hex() != store.get_anchor(day).merkle_root


# ---- property group 5: step 4 rebuilds each day's root from GET /audit/{day}


@given(histories(most_entries=300, most_days=6))
@settings(max_examples=15, deadline=None, derandomize=True)
def test_the_checking_script_rebuilds_each_days_root_from_the_days_hashes(drawn):
    """4.3.6.1, group 5: each day's root equals the root step 4 of the checking script rebuilds
    from the hashes GET /audit/{day} gives for the day, in their order; a day without entries is
    0 and SHA-256 of the empty string. Each body is the contract's AuditDay."""
    store = MemoryStore()
    client = make(store=store)
    service = client.app.state.service
    leaves = put_history(store, drawn, service.recorder)
    run_id, _ = service.leases.claim(CHAIN_JOB, 900)
    anchors = service.recorder.anchor_days(run_id, day_label(len(drawn.ends) - 1))
    assert anchors
    days = by_day(leaves)
    for anchor in anchors:
        body = client.get(f"/audit/{anchor.day}").json()
        assert schema_errors("AuditDay", body) == []
        assert [leaf["entry_hash"] for leaf in body["leaves"]] == [
            leaf.entry_hash for leaf in days.get(anchor.day, [])
        ]
        findings = check_day(body, [])
        assert passed(findings), findings
        assert findings[1].detail == f"{anchor.day}: the root rebuilds"
        assert (body["entry_count"], body["merkle_root"]) == (
            anchor.entry_count,
            anchor.merkle_root,
        )
        if anchor.day not in days:
            assert (body["entry_count"], body["leaves"], body["merkle_root"]) == (0, [], EMPTY)
