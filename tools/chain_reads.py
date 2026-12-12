"""The options of the tools that read the audit contract's event logs (tools/verify_audit.py and
tools/lost_entries.py; system design 4.1.8, appendix C.3, 4.2.5).

The logs are read from `--from-block`, the block the contract was deployed in
(docs/chain/README.md records it), to the latest block, `--span` blocks a query, the queries
`--interval` seconds apart at least (backend/adapters/ethereum.py). From block 0 a read of Sepolia
would be thousands of queries, so there is no default first block; the span's default is
LOG_SPAN and the interval's READ_INTERVAL_S. A value that is not such a number is a usage error,
before anything is read.
"""

import argparse
import math
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from backend.adapters.ethereum import LOG_SPAN, READ_ATTEMPTS, READ_INTERVAL_S  # noqa: E402


def a_whole_number(text: str, least: int) -> int:
    """`text` as a whole number of at least `least`, or a usage error."""
    try:
        number = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text!r}") from None
    if number < least:
        raise argparse.ArgumentTypeError(f"{number} is less than {least}")
    return number


def a_block(text: str) -> int:
    """A block number: 0 or more."""
    return a_whole_number(text, 0)


def a_span(text: str) -> int:
    """The blocks of one query: 1 or more."""
    return a_whole_number(text, 1)


def an_interval(text: str) -> float:
    """The least seconds between two queries: a number, 0 or more."""
    try:
        seconds = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number of seconds: {text!r}") from None
    if not math.isfinite(seconds) or seconds < 0:
        raise argparse.ArgumentTypeError(f"{text} is not 0 or more seconds")
    return seconds


def add_read_options(parser: argparse.ArgumentParser, required: bool, from_block_help: str) -> None:
    """`--from-block` (required when the tool builds its own reader), `--span` and `--interval`."""
    parser.add_argument("--from-block", type=a_block, required=required, help=from_block_help)
    parser.add_argument(
        "--span",
        type=a_span,
        default=LOG_SPAN,
        help=f"the blocks of one query for event logs (default {LOG_SPAN}); a node caps it at "
        "a number that depends on the provider and the plan",
    )
    parser.add_argument(
        "--interval",
        type=an_interval,
        default=READ_INTERVAL_S,
        help=f"the least seconds from the start of one query to the next (default "
        f"{READ_INTERVAL_S:g}); a node limits how many queries it takes a second",
    )


def span_hint(span: int) -> str:
    """The sentences that end a failed read's message: the likeliest causes, and what to do."""
    return (
        f"A node may refuse a query that covers too many blocks: this read asked for {span} "
        f"at a time, and --span sets a smaller number. A query the node refuses for its rate "
        f"(HTTP 429) is asked {READ_ATTEMPTS} times in all, and --interval spaces the queries "
        "further. A node that refuses at any interval may be refusing the network this machine "
        "is on: run the read later, from another network, or with another node."
    )
