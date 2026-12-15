"""The outsider's check of the audit trail (system design 4.1.8.2, figure 4.9), steps one to four,
as functions of public data: the tests run them against the fake chain, and tools/verify_audit.py
runs them against the API and Sepolia.

Step 1 reads the history; step 2 finds each closed entry's ScoreRecorded event and reports how long
after the entry the block recorded it; step 3 recomputes the entry's hash from the entry's fields
and the event's vote counts, and follows the chain of prev_hash; step 4 rebuilds one day's Merkle
tree from the day's own leaves and compares its root and count with the day's anchor and its
DayRecorded event (one tree a day, figure 4.13). A removed post's entries are tombstones: their
leaves, marked erased, are checked by their place in the day's list only, and step 4 reports how
many there are, so a lawful erasure is told apart from tampering (4.1.8).

The check reads one contract at a time (4.2.5.4). After a database restore, or a new signing key,
the service records on a new contract, and the events of the old one stay valid for the period
they cover. An entry, or a day's root, whose transaction went to another contract is reported as
recorded there and fails no step: the check of that contract checks it. Which transactions went
elsewhere only a node can say: `transactions_to_ask` lists the ones the check needs to know about,
and the caller passes those the node placed on another contract as `elsewhere`, each with that
contract's address. A transaction the node does not know, or one sent to this contract without its
event, is not among them, and fails.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from ..times import day_of
from .audit import CAUSES, ZERO, audit_fields, entry_hash, leaf_hash, merkle_root, unix_seconds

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


def check_history(
    history: dict,
    events: list[dict],
    now: datetime | None = None,
    elsewhere: Mapping[str, str] | None = None,
) -> list[Finding]:
    """Steps 1 to 3 for one post.

    `history` is the GET /posts/{id}/history body; `events` are the decoded ScoreRecorded events of
    the contract checked (field names as the contract emits them). Step 2 compares the event's
    fields with the entry (the vote counts are the event's alone, and step 3 checks them through the
    hash) and reports the seconds between the entry's time and the block's, marked late beyond two
    hours. A pending entry (no event yet, or an event under two confirmations) is reported, not
    failed, with how long it has waited when `now` is given. An entry marked on_chain without its
    event on this contract fails step 2, unless its transaction is in `elsewhere`, the
    transactions that went to another contract with that contract's address: it is then reported
    as recorded there, and its hash is left to the check of that contract. Step 3 also follows the
    chain (4.1.8.2): each entry's prev_hash must be the hash of the entry before it, 64 zeros for
    the first, whether or not its own event is on this contract; an entry left out of the history
    breaks the chain at the one after it.
    """
    elsewhere = elsewhere or {}
    findings: list[Finding] = []
    key = history["post_key"]
    scores = [e for e in events if "postKey" in e]
    by_hash = {_hex(e["entryHash"]): e for e in scores}
    prev = ZERO
    for entry in sorted(history["entries"], key=lambda e: e["seq"]):
        seq = entry["seq"]
        chain = (
            []
            if entry["prev_hash"] == prev
            else [Finding(3, False, f"seq {seq}: prev_hash does not continue the chain")]
        )
        if entry["entry_hash"] is None:
            findings.append(Finding(1, True, f"seq {seq}: open (today's votes), not closed yet"))
            findings += chain
            continue
        event = by_hash.get(entry["entry_hash"])
        if event is None:
            if entry["chain_status"] != "on_chain":
                findings.append(Finding(2, True, f"seq {seq}: pending, not on the chain yet"))
                if now is not None:
                    findings.append(_waiting(seq, entry, now))
            elif entry["tx_hash"] in elsewhere:
                where = elsewhere[entry["tx_hash"]]
                findings.append(
                    Finding(2, True, f"seq {seq}: recorded on another contract, {where}")
                )
            else:
                findings.append(
                    Finding(2, False, f"seq {seq}: no ScoreRecorded event on this contract")
                )
            findings += chain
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
        findings += chain
        findings.append(
            Finding(3, ok, f"seq {seq}: the hash {'recomputes' if ok else 'does not recompute'}")
        )
        prev = entry["entry_hash"]
    return findings


def check_day(
    body: dict, events: list[dict], elsewhere: Mapping[str, str] | None = None
) -> list[Finding]:
    """Step 4 for one day: the day's tree rebuilt from its own leaves (4.1.8.7, figure 4.13).

    `body` is the GET /audit/{day} body and `events` the day's DayRecorded events on the contract
    checked (events_of_day). The leaves, in the body's order, must give the body's count and root
    and the event's; a day without leaves gives 0 and the empty tree's root, SHA-256 of the empty
    string. An erased leaf (a removed post's entry, 4.1.8) has no post_key: it is a leaf by its
    hash at its place in the list like any other, and the day's first finding gives how many
    there are, so a lawful erasure is reported and never taken for tampering.

    The service records a day's root once on a contract, so a contract holding more than one root
    for the day fails, each of them compared and reported: which of them is meant, the contract
    does not say. A day on chain without its event on this contract fails, unless its transaction
    is in `elsewhere`, the transactions that went to another contract with that contract's
    address: it is then reported as recorded there. A day whose root is not on chain yet is
    reported, not failed.
    """
    elsewhere = elsewhere or {}
    label = body["day"]
    leaves = [leaf_hash(leaf["entry_hash"]) for leaf in body["leaves"]]
    count, root = len(leaves), merkle_root(leaves).hex()
    findings = [Finding(4, True, f"{label}: {erased_leaves(body)} entries erased")]
    rebuilt = count == body["entry_count"] and root == body["merkle_root"]
    findings.append(
        Finding(4, rebuilt, f"{label}: the root {'rebuilds' if rebuilt else 'does not rebuild'}")
    )
    if len(events) > 1:
        findings.append(
            Finding(
                4,
                False,
                f"{label}: this contract holds {len(events)} roots for the day, and the service "
                "records one",
            )
        )
    for event in events:
        recorded = int(event["entryCount"]) == count and _hex(event["merkleRoot"]) == root
        findings.append(
            Finding(
                4, recorded, f"{label}: the chain's root {'matches' if recorded else 'differs'}"
            )
        )
    if events:
        return findings
    if body["chain_status"] != "on_chain":
        findings.append(Finding(4, True, f"{label}: pending, not on the chain yet"))
    elif body["tx_hash"] in elsewhere:
        where = elsewhere[body["tx_hash"]]
        findings.append(Finding(4, True, f"{label}: recorded on another contract, {where}"))
    else:
        findings.append(Finding(4, False, f"{label}: no DayRecorded event on this contract"))
    return findings


def transactions_to_ask(
    history: dict, events: list[dict], body: dict | None, day_events: list[dict]
) -> list[str]:
    """The transactions whose contract the check needs to know, each once: those of the post's
    entries marked on_chain whose event `events` does not hold, and that of the day's root when
    `body` has it on chain and `day_events`, the day's DayRecorded events, are none. The rest are
    matched on this contract."""
    held = {_hex(e["entryHash"]) for e in events if "postKey" in e}
    asked = {
        entry["tx_hash"]
        for entry in history["entries"]
        if entry["chain_status"] == "on_chain" and entry["entry_hash"] not in held
    }
    if body is not None and not day_events and body["chain_status"] == "on_chain":
        asked.add(body["tx_hash"])
    return sorted(tx for tx in asked if tx)


def erased_leaves(day: dict) -> int:
    """How many of a GET /audit/{day} body's leaves are erased."""
    return sum(1 for leaf in day["leaves"] if leaf.get("erased"))


def passed(findings: list[Finding]) -> bool:
    return all(f.ok for f in findings)


def late(findings: list[Finding]) -> list[Finding]:
    """The entries recorded, or still waiting, more than two hours after their time."""
    return [f for f in findings if f.late]


def day_label(day: int) -> str:
    """A DayRecorded event's day (YYYYMMDD, an integer) as YYYY-MM-DD."""
    text = str(day)
    return f"{text[:4]}-{text[4:6]}-{text[6:]}"


def events_of_day(day_events: list[dict], day: str) -> list[dict]:
    """The DayRecorded events of `day` (YYYY-MM-DD) among a contract's, in the contract's order:
    one; none while the day's root is not on this contract; or more than one on a contract that
    holds the day twice, which check_day fails."""
    return [event for event in day_events if day_label(event["day"]) == day]


def malaysian_day(at: int) -> str:
    """The Malaysian day (4.1.4) of a ScoreRecorded event's `at`, in Unix seconds: the event
    carries no day of its own, and an entry's day is the day of its time."""
    return day_of(datetime.fromtimestamp(int(at), UTC))
