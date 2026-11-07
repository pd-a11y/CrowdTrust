"""The outsider's check of the audit trail (system design 4.1.8, figure 4.14), steps one to four,
as functions of public data: the tests run them against the fake chain, and tools/verify_audit.py
runs them against the API and Sepolia.

Step 1 reads the history; step 2 finds each closed entry's ScoreRecorded event; step 3 recomputes
the entry's hash from the entry's fields and the event's vote counts; step 4 rebuilds the Merkle log
day by day and compares each day's root and count with its DayRecorded event.
"""

from dataclasses import dataclass

from .audit import CAUSES, ZERO, MerkleLog, audit_fields, entry_hash, leaf_hash, unix_seconds


@dataclass(frozen=True)
class Finding:
    step: int
    ok: bool
    detail: str


def _hex(value) -> str:
    """Bytes or 0x-prefixed strings as plain lowercase hex."""
    if isinstance(value, bytes):
        return value.hex()
    return str(value).lower().removeprefix("0x")


def check_history(history: dict, events: list[dict]) -> list[Finding]:
    """Steps 1 to 3 for one post.

    `history` is the GET /posts/{id}/history body; `events` are decoded ScoreRecorded events (field
    names as the contract emits them). A pending entry has no event yet and is reported, not failed;
    an entry marked on_chain without its event fails step 2.
    """
    findings: list[Finding] = []
    key = history["post_key"]
    scores = [e for e in events if "postKey" in e]
    by_hash = {_hex(e["entryHash"]): e for e in scores if _hex(e["postKey"]) == key}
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
            prev = entry["entry_hash"]
            continue
        same = (
            int(event["trustIndex"]) == entry["after"]
            and int(event["machineScore"]) == entry["machine"]
            and int(event["cause"]) == CAUSES[entry["cause"]]
            and int(event["at"]) == unix_seconds(entry["at"])
        )
        findings.append(
            Finding(2, same, f"seq {seq}: the event's fields {'match' if same else 'differ'}")
        )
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
    DayRecorded event. Each day must continue the previous one's count, and its root and count must
    equal what its leaves give and what the chain holds.
    """
    findings: list[Finding] = []
    log = MerkleLog()
    for day in sorted(days, key=lambda d: d["day"]):
        label = day["day"]
        if day["leaves_before"] != log.count:
            findings.append(Finding(4, False, f"{label}: leaves_before does not continue the log"))
        for leaf in day["leaves"]:
            log.append(leaf_hash(leaf["entry_hash"]))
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
    return findings


def passed(findings: list[Finding]) -> bool:
    return all(f.ok for f in findings)


def collect_days(fetch, day: str, limit: int = 3660) -> list[dict]:
    """The GET /audit/{day} bodies from the first anchor up to `day`, oldest first, walking back
    one day at a time: a day without an anchor (None) is one the task caught up on later; the
    walk ends at the anchor with no leaves before it. Empty when `day` itself has none.
    """
    from datetime import date, timedelta

    current = date.fromisoformat(day)
    found = []
    for _ in range(limit):
        body = fetch(current.isoformat())
        if body is None:
            if not found:
                return []
        else:
            found.append(body)
            if body["leaves_before"] == 0:
                break
        current -= timedelta(days=1)
    return list(reversed(found))
