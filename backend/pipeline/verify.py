"""The outsider's check of the audit trail (system design 4.1.8, figure 4.14), steps one to four,
as functions of public data: the tests run them against the fake chain, and tools/verify_audit.py
runs them against the API and Sepolia.

Step 1 reads the history; step 2 finds each closed entry's ScoreRecorded event and reports how long
after the entry the block recorded it; step 3 recomputes the entry's hash from the entry's fields
and the event's vote counts; step 4 rebuilds the Merkle log day by day and compares each day's root
and count with its DayRecorded event. A removed post's entries are tombstones: their leaves, marked
erased, are checked by their place in the log only, and step 4 reports how many there are, so a
lawful erasure is told apart from tampering (4.1.8).
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .audit import CAUSES, ZERO, MerkleLog, audit_fields, entry_hash, leaf_hash, unix_seconds

# Table 4.10: an entry waiting for the chain longer than this is late. The script reports it
# (4.1.8: the lag between the block's time and the entry's); it fails no step.
LATE_S = 2 * 3600


@dataclass(frozen=True)
class Finding:
    step: int
    ok: bool
    detail: str
    # Recorded, or still waiting, more than LATE_S after the entry: reported, never a failure.
    late: bool = False


def _hex(value) -> str:
    """Bytes or 0x-prefixed strings as plain lowercase hex."""
    if isinstance(value, bytes):
        return value.hex()
    return str(value).lower().removeprefix("0x")


def _lag(seq: int, entry: dict) -> Finding:
    """How long after the entry's time the block that holds its event was mined."""
    lag = unix_seconds(entry["recorded_at"]) - unix_seconds(entry["at"])
    late = lag > LATE_S
    detail = f"seq {seq}: recorded {lag} s after the entry" + (", late" if late else "")
    return Finding(2, True, detail, late)


def _waiting(seq: int, entry: dict, now: datetime) -> Finding:
    """How long a pending entry has waited for the chain."""
    waited = int(now.timestamp()) - unix_seconds(entry["at"])
    late = waited > LATE_S
    detail = f"seq {seq}: pending for {waited} s" + (", late" if late else "")
    return Finding(2, True, detail, late)


def check_history(history: dict, events: list[dict], now: datetime | None = None) -> list[Finding]:
    """Steps 1 to 3 for one post.

    `history` is the GET /posts/{id}/history body; `events` are decoded ScoreRecorded events (field
    names as the contract emits them). Step 2 compares the event's fields with the entry (the vote
    counts are the event's alone, and step 3 checks them through the hash) and reports the seconds
    between the entry's time and the block's, marked late beyond two hours. A pending entry (no
    event yet, or an event under two confirmations) is reported, not failed, with how long it has
    waited when `now` is given; an entry marked on_chain without its event fails step 2.
    """
    findings: list[Finding] = []
    key = history["post_key"]
    scores = [e for e in events if "postKey" in e]
    by_hash = {_hex(e["entryHash"]): e for e in scores}
    prev = ZERO
    for entry in sorted(history["entries"], key=lambda e: e["seq"]):
        seq = entry["seq"]
        if entry["prev_hash"] != prev:
            findings.append(Finding(1, False, f"seq {seq}: prev_hash does not continue the chain"))
        if entry["entry_hash"] is None:
            findings.append(Finding(1, True, f"seq {seq}: open (today's votes), not closed yet"))
            continue
        event = by_hash.get(entry["entry_hash"])
        if event is None:
            if entry["chain_status"] == "on_chain":
                findings.append(
                    Finding(2, False, f"seq {seq}: no ScoreRecorded event on the chain")
                )
            else:
                findings.append(Finding(2, True, f"seq {seq}: pending, not on the chain yet"))
                if now is not None:
                    findings.append(_waiting(seq, entry, now))
            prev = entry["entry_hash"]
            continue
        same = (
            _hex(event["postKey"]) == key
            and _hex(event["entryHash"]) == entry["entry_hash"]
            and int(event["trustIndex"]) == entry["after"]
            and int(event["machineScore"]) == entry["machine"]
            and int(event["cause"]) == CAUSES[entry["cause"]]
            and int(event["at"]) == unix_seconds(entry["at"])
        )
        findings.append(
            Finding(2, same, f"seq {seq}: the event's fields {'match' if same else 'differ'}")
        )
        if entry.get("recorded_at"):
            findings.append(_lag(seq, entry))
        elif now is not None:
            # Its event is on the chain, under two confirmations: the entry is still pending.
            findings.append(_waiting(seq, entry, now))
        fields = audit_fields(
            {**entry, "real_votes": int(event["realVotes"]), "fake_votes": int(event["fakeVotes"])},
            key,
        )
        recomputed = entry_hash(fields)
        ok = recomputed == entry["entry_hash"] == _hex(event["entryHash"])
        findings.append(
            Finding(3, ok, f"seq {seq}: the hash {'recomputes' if ok else 'does not recompute'}")
        )
        prev = entry["entry_hash"]
    return findings


def check_days(days: list[dict], day_events: dict[str, dict]) -> list[Finding]:
    """Step 4: the log rebuilt from the first day on.

    `days` are GET /audit/{day} bodies, any order; `day_events` maps YYYY-MM-DD to the decoded
    DayRecorded event. Every day has its anchor (one per day, back-filled in date order), so the
    days must follow one another with none missing; each must continue the previous one's count,
    and its root and count must equal what its leaves give and what the chain holds.

    An erased leaf (a removed post's entry, 4.1.8) has no post_key: it joins the log by its hash
    at its place in the day's list, like any other leaf, and no event is looked up for it. Each
    day with erased leaves gives one finding with their number, and the findings end with the
    total, so a lawful erasure is reported and never taken for tampering.
    """
    findings: list[Finding] = []
    log = MerkleLog()
    previous = None
    total_erased = 0
    for day in sorted(days, key=lambda d: d["day"]):
        label = day["day"]
        if previous is not None and label != _next_day(previous):
            findings.append(Finding(4, False, f"{label}: the day before it has no anchor"))
        previous = label
        if day["leaves_before"] != log.count:
            findings.append(Finding(4, False, f"{label}: leaves_before does not continue the log"))
        for leaf in day["leaves"]:
            log.append(leaf_hash(leaf["entry_hash"]))
        erased = erased_leaves(day)
        total_erased += erased
        if erased:
            findings.append(Finding(4, True, f"{label}: {erased} entries erased"))
        rebuilt = log.count == day["entry_count"] and log.root().hex() == day["merkle_root"]
        findings.append(
            Finding(
                4, rebuilt, f"{label}: the root {'rebuilds' if rebuilt else 'does not rebuild'}"
            )
        )
        event = day_events.get(label)
        if event is None:
            if day["chain_status"] == "on_chain":
                findings.append(Finding(4, False, f"{label}: no DayRecorded event on the chain"))
            else:
                findings.append(Finding(4, True, f"{label}: pending, not on the chain yet"))
            continue
        recorded = (
            int(event["entryCount"]) == log.count and _hex(event["merkleRoot"]) == log.root().hex()
        )
        findings.append(
            Finding(
                4, recorded, f"{label}: the chain's root {'matches' if recorded else 'differs'}"
            )
        )
    findings.append(Finding(4, True, f"{total_erased} entries erased in all"))
    return findings


def erased_leaves(day: dict) -> int:
    """How many of a GET /audit/{day} body's leaves are erased."""
    return sum(1 for leaf in day["leaves"] if leaf.get("erased"))


def _next_day(day: str) -> str:
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


def passed(findings: list[Finding]) -> bool:
    return all(f.ok for f in findings)


def late(findings: list[Finding]) -> list[Finding]:
    """The entries recorded, or still waiting, more than two hours after their time."""
    return [f for f in findings if f.late]


def collect_days(fetch, day: str, limit: int = 3660) -> list[dict]:
    """The GET /audit/{day} bodies from the first anchor up to `day`, oldest first, walking back
    one day at a time; the walk ends at the anchor with no leaves before it. Every day has an
    anchor, so the walk also stops at a day without one (None), and the day after it then fails
    step 4, as it does not start the log. Empty when `day` itself has none.
    """
    current = date.fromisoformat(day)
    found = []
    for _ in range(limit):
        body = fetch(current.isoformat())
        if body is None:
            break
        found.append(body)
        if body["leaves_before"] == 0:
            break
        current -= timedelta(days=1)
    return list(reversed(found))
