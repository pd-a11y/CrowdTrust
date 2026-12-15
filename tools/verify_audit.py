"""The outsider's check of CrowdTrust's audit trail (system design 4.1.8.2, figure 4.9), in four
steps, from public data only: the API and any Sepolia JSON-RPC node. No key is needed.

Its input is a post, as an X link or a post ID, and optionally a date: `--day`, the day whose root
step 4 checks (YYYY-MM-DD in Malaysian time; yesterday by default). Where to read from comes with
it: the API, a node, and one contract with the block it was deployed in (docs/chain/README.md
lists every contract with its block):

    python tools/verify_audit.py --api https://api.example.org --rpc https://rpc.sepolia.org \\
        --contract 0xYourContract --from-block 7000000 \\
        https://x.com/someone/status/1845000000000000000 --day 2026-11-07

The contract's events are read from `--from-block` to the latest block, `--span` blocks a query
(default 2000). A node caps the blocks of one query by a number that depends on its provider and
plan; when a read is refused, a smaller `--span` is the answer, at the cost of more queries. One
read of the blocks serves both events, its queries `--interval` seconds apart at least (default
1); a query the node refuses for its rate (HTTP 429) or fails (HTTP 5xx) is asked again, twenty
times in all at most, after pauses that double up to 15 seconds and are never shorter than the
node's Retry-After.

Step 1 reads GET /posts/{id}/history; step 2 reads the post's ScoreRecorded events by its pseudonym,
compares their fields, and reports how long after each entry the block recorded it (and how long a
pending entry has waited); step 3 recomputes every closed entry's hash from the history and the
event's vote counts, and follows the chain of prev_hash; step 4 rebuilds the day's Merkle tree from
the day's own leaves, GET /audit/{day}, and compares its root and count with the day's anchor and
its DayRecorded event (one tree a day, figure 4.13); a contract that holds more than one root for
the day fails it, as the service records a day's root once on a contract. The leaves of a removed
post's entries are marked erased: they are checked by their place in the day's list only, and step 4
prints how many there are, so a lawful erasure is not taken for tampering. A removed post's own
history is 404, so its steps 1 to 3 cannot run: the script then stops with "no history". Entries
recorded or waiting more than two hours after their time are listed as late, which fails no step.
The exit status is 0 when every step passes and 1 otherwise.

The script reads one contract at a time (system design 4.2.5.4, table 4.14 R16). After a database
restore, or a new signing key, the service records on a new contract, and the events of the old
one stay valid for the period they cover: the days before the backup are checked against the old
contract, and the days from the new contract's first day against the new one, each in a run of its
own, from its own deployment block. For an entry, or the day's root, whose event the contract does
not hold, the script asks the node where its transaction went. One that went to another contract
is printed as recorded there, with that contract's address, and fails no step, since the run
against that contract checks it; one the node does not know, or one sent to this contract, fails.

A read of the chain that fails (the node refused a query or did not answer) is one message on
stderr and the exit status 1, with no step printed: the chain is read before anything is.
"""

import argparse
import json
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from backend.adapters.chain import ChainError  # noqa: E402
from backend.pipeline.verify import (  # noqa: E402
    Finding,
    check_day,
    check_history,
    events_of_day,
    late,
    passed,
    transactions_to_ask,
)
from backend.service.post_id import x_post_id  # noqa: E402
from tools.chain_reads import add_read_options, span_hint  # noqa: E402

MALAYSIA = timezone(timedelta(hours=8))
# A contract's address: 0x and 40 hex digits.
ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")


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


def a_contract(text: str) -> str:
    """The --contract: one contract's address, given back in lowercase, the form in which the node
    says where a transaction went. Anything else is a usage error."""
    if ADDRESS.fullmatch(text) is None:
        raise argparse.ArgumentTypeError(
            f"not a contract's address (0x and 40 hex digits): {text!r}"
        )
    return text.lower()


class OneContract(argparse.Action):
    """--contract, given once: the script reads one contract a run, and a second --contract would
    otherwise take the first one's place without a word."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            parser.error("--contract is given once: the script reads one contract a run")
        setattr(namespace, self.dest, values)


def reader_of(args, reader=None):
    """The chain reader of the contract --contract names: the tests' own, or a keyless
    EthereumChain on the node --rpc names, reading from --from-block, --span blocks a query,
    --interval seconds apart, and asking a refused query again itself rather than through web3."""
    if reader is not None:
        return reader
    from backend.adapters.ethereum import EthereumChain

    return EthereumChain(
        args.rpc,
        0,
        args.contract,
        None,
        args.timeout,
        first_block=args.from_block,
        log_span=args.span,
        read_interval_s=args.interval,
        web3_retries=False,
    )


def sent_elsewhere(chain, contract: str, transactions: list[str]) -> dict[str, str]:
    """The transactions the node says went to a contract other than `contract`, each with the
    address it went to. One the node does not know, or one it says went to `contract`, is not
    among them, so its missing event fails."""
    found = {tx: chain.sent_to(tx) for tx in transactions}
    return {tx: to for tx, to in found.items() if to is not None and to != contract}


def run(args, fetch=None, reader=None, now=None) -> int:
    """The four steps for one post and one day, against one contract. `fetch(path)`, the chain
    reader (score_events, day_events, sent_to) and `now` can be injected, so the tests run this
    against the test client and an in-process chain.
    """
    fetch = fetch or api_fetcher(args.api)
    chain = reader_of(args, reader)
    post_id = post_id_of(args.post)
    history = fetch("/posts/" + urllib.parse.quote(post_id, safe="") + "/history")
    if history is None:
        raise SystemExit(f"no history for {post_id}")
    day = args.day or yesterday()
    body = fetch(f"/audit/{day}")
    events = chain.score_events(history["post_key"])
    of_day = events_of_day(chain.day_events(), day)
    asked = transactions_to_ask(history, events, body, of_day)
    elsewhere = sent_elsewhere(chain, args.contract, asked)
    findings = check_history(history, events, now or datetime.now(UTC), elsewhere)
    if body is None:
        findings.append(Finding(4, False, f"{day}: no anchor; the day is not closed yet"))
    else:
        findings += check_day(body, of_day, elsewhere)
    for finding in findings:
        mark = "ok  " if finding.ok else "FAIL"
        sys.stdout.write(f"step {finding.step} {mark} {finding.detail}\n")
    for finding in late(findings):
        sys.stdout.write(f"late: {finding.detail}\n")
    ok = passed(findings)
    sys.stdout.write("PASS: every step checks out\n" if ok else "FAIL: see the steps above\n")
    return 0 if ok else 1


def main(argv=None, fetch=None, reader=None, now=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("post", help="an X link, or a post id such as x:1845000000000000000")
    parser.add_argument("--api", required=fetch is None, help="the API's base URL")
    parser.add_argument("--rpc", required=reader is None, help="a Sepolia JSON-RPC URL")
    parser.add_argument(
        "--contract",
        required=True,
        type=a_contract,
        action=OneContract,
        help="the address of the one CrowdTrustAudit contract to read; each contract of the "
        "record is checked in a run of its own",
    )
    parser.add_argument(
        "--day",
        help="the day whose root step 4 checks, YYYY-MM-DD in Asia/Kuala_Lumpur; default yesterday",
    )
    add_read_options(
        parser,
        required=reader is None,
        from_block_help="the block the contract was deployed in, from which its events are read",
    )
    parser.add_argument("--timeout", type=float, default=20.0, help="seconds per RPC call")
    args = parser.parse_args(argv)
    try:
        return run(args, fetch, reader, now)
    except ChainError as problem:
        sys.stderr.write(f"the chain could not be read: {problem}. {span_hint(args.span)}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
