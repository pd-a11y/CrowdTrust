"""After a database restore (system design 4.2.5, the third layer of backups and restore; table
4.14 R16 and the runbook's restore): the entries the restore lost, read back from the contract the
service recorded on before it.

    CHAIN_RPC_URL=https://... python tools/lost_entries.py --env config/prod.env \\
        --contract 0xOld --from-block 7000000 --since 2026-12-01

`--contract` is the contract the service used before the restore; `--from-block` the block it was
deployed in (docs/chain/README.md records it); `--since` the day of the backup the database was
restored from. The contract's events are read from `--from-block` to the latest block, `--span`
blocks a query (default 2000): a node caps the blocks of one query by a number that depends on its
provider and plan, and a smaller `--span` is the answer to a refused read. A later `--from-block`
than the deployment hides the events before it, and the list of lost entries is then short.

A lost entry is a ScoreRecorded event of that contract, timed on `--since` or later (by the
Malaysian day of its `at`), whose hash the restored database holds neither as a closed entry nor
as a tombstone of that day (`history_closed_on`): an erased post's entries are tombstones, not
losses. Each lost entry is one line, oldest first: the day, the time, the post's pseudonym, the
Trust Index, the machine score, the Real and Fake counts, the cause and the transaction; then the
total. The scores and the vote totals are read back from the events. The voters' identities cannot
be: an event carries no account (NFR-PR-6), so who voted is lost with the entry.

Then the days from `--since` on for which the contract holds a DayRecorded root that the restored
anchor of the day does not equal (count or root), or for which the database has no anchor: the
new contract will hold those days' roots instead. Last, the first day of the new segment: the day
after the last day whose anchor in the database equals the root the old contract holds for it.
It is the day that docs/chain/README.md's table of contracts gives the new contract, and that
tools/verify_audit.py takes as `--contract 0xNew@DAY`. Every answer is the same whether the
jobs have run again since the restore or not.

It writes nothing and sends nothing. The store comes from production's settings under the
administrator's own credentials (tools/admin.py); the chain is read with no key, through the RPC
node the service uses (CHAIN_RPC_URL, from the environment as the service reads it). The exit
status is 0, also when entries were lost (this is a report); 1 when the contract could not be
read, with nothing reported; and 2 when the environment is not production's, names no RPC node,
`--contract` is not an address, or `--from-block` or `--span` is not a whole number in range.
"""

import argparse
import pathlib
import sys
from datetime import UTC, date, datetime

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from backend.adapters.chain import ChainError  # noqa: E402
from backend.pipeline.audit import CAUSES  # noqa: E402
from backend.pipeline.chain_recorder import next_day  # noqa: E402
from backend.pipeline.verify import day_label, malaysian_day  # noqa: E402
from backend.times import iso  # noqa: E402
from tools import admin  # noqa: E402
from tools.chain_reads import add_read_options, span_hint  # noqa: E402

# The cause of an entry by the number its event carries (table 4.7).
CAUSE_NAMES = {number: name for name, number in CAUSES.items()}


def a_day(text: str) -> str:
    return date.fromisoformat(text).isoformat()


def recorded_since(events: list[dict], since: str) -> list[dict]:
    """The ScoreRecorded events whose Malaysian day is `since` or later, oldest first (block
    order among events of the same second)."""
    found = [e for e in events if malaysian_day(e["at"]) >= since]
    return sorted(found, key=lambda e: int(e["at"]))


def hashes_held(store, days: set[str]) -> set[str]:
    """The hashes of the closed entries and tombstones the store holds for these days."""
    held = set()
    for day in days:
        for entry in store.history_closed_on(day):
            held.add(entry.entry_hash)
    return held


def lost_entries(store, events: list[dict], since: str) -> list[dict]:
    """The events from `since` on whose hash the store holds for none of their days."""
    recent = recorded_since(events, since)
    held = hashes_held(store, {malaysian_day(e["at"]) for e in recent})
    return [e for e in recent if e["entryHash"] not in held]


def lost_line(event: dict) -> str:
    """One lost entry, from its event alone."""
    at = int(event["at"])
    return (
        f"{malaysian_day(at)}  {iso(datetime.fromtimestamp(at, UTC))}  {event['postKey']}  "
        f"trust {event['trustIndex']}  machine {event['machineScore']}  "
        f"real {event['realVotes']}  fake {event['fakeVotes']}  "
        f"{CAUSE_NAMES.get(int(event['cause']), event['cause'])}  {event['tx_hash']}"
    )


def same_root(anchor, event: dict) -> bool:
    """Whether the database's anchor of a day is the root a DayRecorded event holds."""
    return (anchor.entry_count, anchor.merkle_root) == (event["entryCount"], event["merkleRoot"])


def superseded_days(store, day_events: list[dict], since: str) -> list[str]:
    """The days from `since` on whose root on the contract the store's anchor does not equal,
    or that the store has no anchor for, one line each in date order."""
    lines = []
    for event in sorted(day_events, key=lambda e: int(e["day"])):
        label = day_label(event["day"])
        if label < since:
            continue
        anchor = store.get_anchor(label)
        held = f"count {event['entryCount']}, root {event['merkleRoot']}"
        if anchor is None:
            lines.append(f"{label}  {held}  (the database has no anchor of the day)")
        elif not same_root(anchor, event):
            lines.append(f"{label}  {held}  (the database's anchor: count {anchor.entry_count})")
    return lines


def first_new_day(store, day_events: list[dict]) -> str | None:
    """The first day whose root the new contract holds: the day after the last day whose anchor
    in the database equals the root the old contract holds for it.

    The old contract's roots were sent in date order, and each counts every leaf before it, so
    the days on which the two agree are a run that ends where the restored database and the old
    contract part. Every anchor after it is the new contract's: the ones the backup held with
    their root not sent yet, and the ones made since. So the answer does not depend on
    whether the jobs have run again. None when they agree on no day: the new contract then
    stands where the old one did."""
    agreed = [
        day_label(event["day"])
        for event in day_events
        if (anchor := store.get_anchor(day_label(event["day"]))) and same_root(anchor, event)
    ]
    return next_day(max(agreed)) if agreed else None


def report(store, reader, since: str) -> None:
    """Prints the lost entries, the superseded days and the new segment's first day. The
    contract is read first, whole: a node that does not answer leaves nothing half printed."""
    score_events, day_events = reader.all_score_events(), reader.day_events()
    lost = lost_entries(store, score_events, since)
    print(f"Entries on the old contract from {since} on that the database does not hold:")
    for event in lost:
        print(lost_line(event))
    print(f"{len(lost)} entries lost.")
    days = superseded_days(store, day_events, since)
    print("Days whose root the new contract will hold instead:")
    for line in days:
        print(line)
    print(f"{len(days)} days superseded.")
    first = first_new_day(store, day_events)
    if first:
        print(f"The new contract's first day: {first}")
    else:
        print("The new contract takes the old one's place: they agree on no day's root.")
    print("(nothing written)")


def chain_reader(address: str, settings, first_block: int, span: int, interval: float):
    """A keyless reader of the old contract on the RPC node the service uses, reading from
    `first_block`, `span` blocks a query, `interval` seconds apart, asking a refused query again
    itself rather than through web3, or SystemExit(NOT_PRODUCTION) when the environment names no
    node or `address` is not one."""
    from backend.adapters.ethereum import EthereumChain
    from backend.adapters.keys import Keys

    rpc_url = Keys.from_environment().rpc_url
    if not rpc_url:
        print("refused: set CHAIN_RPC_URL to the RPC node the service uses", file=sys.stderr)
        raise SystemExit(admin.NOT_PRODUCTION)
    try:
        return EthereumChain(
            rpc_url,
            settings.chain_id,
            address,
            None,
            settings.chain_timeout_s,
            first_block=first_block,
            log_span=span,
            read_interval_s=interval,
            web3_retries=False,
        )
    except ValueError:
        print(f"refused: {address!r} is not a contract's address", file=sys.stderr)
        raise SystemExit(admin.NOT_PRODUCTION) from None


def main(argv=None, service=None, reader=None) -> int:
    """`service` and `reader` are for the tests, which run the script on the memory store and the
    in-process chain; the administrator leaves them out and the env file decides."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--env", required=service is None, type=pathlib.Path, help="production's config/prod.env"
    )
    parser.add_argument(
        "--contract", required=True, help="the contract the service used before the restore"
    )
    add_read_options(
        parser,
        required=reader is None,
        from_block_help="the block that contract was deployed in, from which its events are read",
    )
    parser.add_argument(
        "--since", required=True, type=a_day, help="the day of the backup, YYYY-MM-DD (Malaysian)"
    )
    args = parser.parse_args(argv)
    if service is None:
        service = admin.production_service(args.env)
    if reader is None:
        reader = chain_reader(
            args.contract, service.settings, args.from_block, args.span, args.interval
        )
    try:
        report(service.store, reader, args.since)
    except ChainError as problem:
        print(
            f"the contract could not be read: {problem}; nothing reported. {span_hint(args.span)}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
