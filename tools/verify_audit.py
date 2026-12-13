"""The outsider's check of CrowdTrust's audit trail (system design 4.1.8, figure 4.14), in four
steps, from public data only: the API and any Sepolia JSON-RPC node. No key is needed.

    python tools/verify_audit.py --api https://api.example.org --rpc https://rpc.sepolia.org \\
        --contract 0xYourContract --from-block 7000000 \\
        https://x.com/someone/status/1845000000000000000 --day 2026-11-07

`--from-block` is the block the contract was deployed in (docs/chain/README.md records it): the
events are read from there to the latest block, `--span` blocks a query (default 2000). A node
caps the blocks of one query by a number that depends on its provider and plan; when a read is
refused, a smaller `--span` is the answer, at the cost of more queries. One read of the blocks
serves both events, its queries `--interval` seconds apart at least (default 1); a query the node
refuses for its rate (HTTP 429) or fails (HTTP 5xx) is asked again, twenty times in all at most,
after pauses that double up to 15 seconds and are never shorter than the node's Retry-After.

Step 1 reads GET /posts/{id}/history and checks the chain of prev_hash; step 2 reads the post's
ScoreRecorded events by its pseudonym, compares their fields, and reports how long after each entry
the block recorded it (and how long a pending entry has waited); step 3 recomputes every closed
entry's hash from the history and the event's vote counts; step 4 rebuilds the Merkle log day by day
from GET /audit/{day}, back to the first anchor, and compares each day's root and count with its
DayRecorded event. The leaves of a removed post's entries are marked erased: they are checked by
their place in the log only, and step 4 prints how many there are on each day and in all, so a
lawful erasure is not taken for tampering. A removed post's own history is 404, so its steps 1 to 3
cannot run: the script then stops with "no history". Entries recorded or waiting more than two hours
after their time are listed as late, which fails no step. The exit status is 0 when every step
passes and 1 otherwise.

After a database restore the service records on a new contract (system design 4.2.5, table 4.14
R16), and the record spans both. Name each contract with its own --contract, in the order they
were used: the first as its address, every later one as its address, `@`, and the first day whose
root it holds (YYYY-MM-DD, Malaysian; docs/chain/README.md lists them):

    python tools/verify_audit.py ... --contract 0xOld --contract 0xNew@2026-12-02 \\
        --from-block 7000000 <post>

One `--from-block` serves every contract: the first contract's deployment block. A later contract
has no events before its own deployment, so reading it from there only costs empty queries.
Steps 2 and 3 then find each entry's event on whichever contract holds it, and step 4 takes each
day's root from the contract in use on that day. What an earlier contract holds from the next one's
first day on is printed after the steps: the entries recorded before the restore and no longer in
the history, and the roots the restore superseded. Neither fails a step.

A read of the chain that fails (the node refused a query or did not answer) is one message on
stderr and the exit status 1, with no step printed: the chain is read before anything is.
"""

import argparse
import json
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, date, datetime, timedelta, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from backend.adapters.chain import ChainError  # noqa: E402
from backend.pipeline.verify import (  # noqa: E402
    Finding,
    Segment,
    check_days,
    check_history,
    collect_days,
    late,
    lost_after_restore,
    passed,
    roots_by_segment,
    superseded_roots,
)
from backend.service.post_id import x_post_id  # noqa: E402
from tools.chain_reads import add_read_options, span_hint  # noqa: E402

MALAYSIA = timezone(timedelta(hours=8))


def post_id_of(post: str) -> str:
    if post.startswith(("x:", "text:")):
        return post
    found = x_post_id(post)
    if found is None:
        raise SystemExit(f"not an X link or a post id: {post}")
    return found


def api_fetcher(base: str):
    def fetch(path: str) -> dict | None:
        url = base.rstrip("/") + path
        try:
            with urllib.request.urlopen(url, timeout=20) as response:  # noqa: S310
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise SystemExit(f"{url}: HTTP {error.code}") from error

    return fetch


def yesterday() -> str:
    return (datetime.now(UTC).astimezone(MALAYSIA).date() - timedelta(days=1)).isoformat()


def contract_argument(text: str) -> Segment:
    """One --contract: an address, or an address, `@` and the first day whose root that contract
    holds (YYYY-MM-DD). A malformed day is a usage error."""
    address, at, first_day = text.partition("@")
    if not address:
        raise argparse.ArgumentTypeError(f"no address in {text!r}")
    if not at:
        return Segment(address)
    try:
        well_formed = date.fromisoformat(first_day).isoformat() == first_day
    except ValueError:
        well_formed = False
    if not well_formed:
        raise argparse.ArgumentTypeError(f"not a day (YYYY-MM-DD) after @: {first_day!r}")
    return Segment(address, first_day)


def order_problem(segments: list[Segment]) -> str | None:
    """Why the contracts cannot be the record's segments, or None: the first has no day, every
    later one has one, each day is later than the one before, and no contract is named twice."""
    if segments[0].first_day is not None:
        return "the first --contract is the one in use from the beginning: give it no day"
    previous = None
    for segment in segments[1:]:
        if segment.first_day is None:
            return f"--contract {segment.address} needs @ and the first day whose root it holds"
        if previous is not None and segment.first_day <= previous:
            return f"--contract {segment.address}: its day must be later than {previous}"
        previous = segment.first_day
    addresses = [segment.address.lower() for segment in segments]
    if len(set(addresses)) != len(addresses):
        return "--contract names one contract twice: each contract of the record is given once"
    return None


def reader_of(segment: Segment, args, reader=None, readers=None):
    """The chain reader of one contract: the tests' own (`readers` by address, or one `reader`
    for a single contract), or a keyless EthereumChain on the node --rpc names, reading from
    --from-block, --span blocks a query, --interval seconds apart, and asking a refused query
    again itself rather than through web3."""
    if readers is not None:
        return readers[segment.address]
    if reader is not None:
        return reader
    from backend.adapters.ethereum import EthereumChain

    return EthereumChain(
        args.rpc,
        0,
        segment.address,
        None,
        args.timeout,
        first_block=args.from_block,
        log_span=args.span,
        read_interval_s=args.interval,
        web3_retries=False,
    )


def run(args, fetch=None, reader=None, now=None, readers=None) -> int:
    """The four steps. `fetch(path)`, the chain readers (score_events, day_events) and `now` can
    be injected, so the tests run this against the test client and an in-process chain.
    """
    fetch = fetch or api_fetcher(args.api)
    segments = args.contract or [Segment("")]
    chains = [reader_of(segment, args, reader, readers) for segment in segments]
    post_id = post_id_of(args.post)
    history = fetch("/posts/" + urllib.parse.quote(post_id, safe="") + "/history")
    if history is None:
        raise SystemExit(f"no history for {post_id}")
    now = now or datetime.now(UTC)
    score_events = [chain.score_events(history["post_key"]) for chain in chains]
    every_score = [event for events in score_events for event in events]
    findings = check_history(history, every_score, now)
    day_events = [chain.day_events() for chain in chains]
    day = args.day or yesterday()
    days = collect_days(lambda d: fetch(f"/audit/{d}"), day)
    if days:
        findings += check_days(days, roots_by_segment(segments, day_events))
    else:
        findings.append(Finding(4, False, f"{day}: no anchor; the day is not closed yet"))
    for finding in findings:
        mark = "ok  " if finding.ok else "FAIL"
        sys.stdout.write(f"step {finding.step} {mark} {finding.detail}\n")
    for finding in late(findings):
        sys.stdout.write(f"late: {finding.detail}\n")
    restore = lost_after_restore(segments, score_events, history)
    restore += superseded_roots(segments, day_events)
    for note in restore:
        sys.stdout.write(f"restore: {note}\n")
    ok = passed(findings)
    sys.stdout.write("PASS: every step checks out\n" if ok else "FAIL: see the steps above\n")
    return 0 if ok else 1


def main(argv=None, fetch=None, reader=None, now=None, readers=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    injected = reader is not None or readers is not None
    parser.add_argument("post", help="an X link, or a post id such as x:1845000000000000000")
    parser.add_argument("--api", required=fetch is None, help="the API's base URL")
    parser.add_argument("--rpc", required=not injected, help="a Sepolia JSON-RPC URL")
    parser.add_argument(
        "--contract",
        action="append",
        type=contract_argument,
        required=reader is None,
        help="a CrowdTrustAudit address; after a restore, once per contract, every later one as "
        "ADDRESS@YYYY-MM-DD with the first day whose root it holds",
    )
    parser.add_argument(
        "--day", help="the last day to check, YYYY-MM-DD in Asia/Kuala_Lumpur; default yesterday"
    )
    add_read_options(
        parser,
        required=not injected,
        from_block_help="the block the (first) contract was deployed in, from which its events "
        "are read; it serves every --contract, since a later one has no events before its own",
    )
    parser.add_argument("--timeout", type=float, default=20.0, help="seconds per RPC call")
    args = parser.parse_args(argv)
    if args.contract:
        problem = order_problem(args.contract)
        if problem:
            parser.error(problem)
    try:
        return run(args, fetch, reader, now, readers)
    except ChainError as problem:
        sys.stderr.write(f"the chain could not be read: {problem}. {span_hint(args.span)}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
