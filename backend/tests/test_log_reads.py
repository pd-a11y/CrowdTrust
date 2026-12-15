"""The two tools that read the audit contract's event logs (tools/verify_audit.py and
tools/lost_entries.py; system design 4.1.8, appendix C.3, 4.2.5) take the block the contract was
deployed in and the span of one query, hand both to the reader they build, refuse a value that is
not such a number before reading anything, and name --span when a read fails. The chain's
documents show the first block in every command that runs them."""

import pathlib
import re

import pytest

import backend.adapters.ethereum as ethereum
from backend.adapters.chain import ChainError
from tools import lost_entries
from tools import verify_audit as script

from .test_chain import make

ADDRESS = "0x" + "12" * 20
POST = "x:1845000000000000000"
DOCUMENT = pathlib.Path(__file__).resolve().parents[2] / "docs" / "chain" / "README.md"


class Built:
    """A stand-in for EthereumChain where the tools look it up: it keeps the arguments each
    reader was built with and reads no event."""

    readers: list[dict] = []

    def __init__(self, *args, **options):
        Built.readers.append({"args": args, **options})

    def score_events(self, post_key):
        return []

    def all_score_events(self):
        return []

    def day_events(self):
        return []


@pytest.fixture
def built(monkeypatch):
    Built.readers = []
    monkeypatch.setattr(ethereum, "EthereumChain", Built)
    monkeypatch.setenv("CHAIN_RPC_URL", "http://127.0.0.1:9")
    return Built.readers


def no_history(path):
    """The API's answer to every path: none, so verify_audit stops once its reader is built."""
    return None


def verify(argv):
    """verify_audit's main with the reader it builds itself, stopped at the post's missing
    history."""
    with pytest.raises(SystemExit) as stopped:
        script.main([POST, "--rpc", "http://127.0.0.1:9", "--contract", ADDRESS, *argv], no_history)
    return stopped.value.code


def lost(argv):
    """lost_entries' main on the memory store, with the reader it builds itself."""
    service = make().app.state.service
    return lost_entries.main(["--contract", ADDRESS, "--since", "2026-11-07", *argv], service)


def test_the_first_block_span_and_interval_reach_the_readers_the_tools_build(built):
    argv = ["--from-block", "7000000", "--span", "500", "--interval", "1.5"]
    assert verify(argv) == f"no history for {POST}"
    assert lost(["--from-block", "7000001", "--span", "10", "--interval", "0"]) == 0
    read = [(r["first_block"], r["log_span"], r["read_interval_s"]) for r in built]
    assert read == [(7000000, 500, 1.5), (7000001, 10, 0.0)]
    # The tools' readers ask a refused query again themselves, not through web3 as well.
    assert [r["web3_retries"] for r in built] == [False, False]


def test_without_span_or_interval_the_reader_gets_the_defaults(built):
    verify(["--from-block", "0"])
    lost(["--from-block", "0"])
    assert [r["log_span"] for r in built] == [ethereum.LOG_SPAN] * 2
    assert [r["read_interval_s"] for r in built] == [ethereum.READ_INTERVAL_S] * 2


def test_the_first_block_is_required_exactly_when_the_tool_builds_its_reader(built, capsys):
    assert verify([]) == 2
    with pytest.raises(SystemExit) as stopped:
        lost([])
    assert stopped.value.code == 2
    assert capsys.readouterr().err.count("arguments are required: --from-block") == 2
    assert built == []
    # A reader the test hands in needs none.
    with pytest.raises(SystemExit) as stopped:
        script.main([POST, "--contract", ADDRESS], no_history, reader=Built())
    assert stopped.value.code == f"no history for {POST}"
    service = make().app.state.service
    argv = ["--contract", ADDRESS, "--since", "2026-11-07"]
    assert lost_entries.main(argv, service, reader=Built()) == 0


@pytest.mark.parametrize(
    "argv",
    [
        ["--from-block", "-1"],
        ["--from-block", "0", "--span", "0"],
        ["--from-block", "seven"],
        ["--from-block", "0", "--span", "ten"],
        ["--from-block", "0", "--interval", "-1"],
        ["--from-block", "0", "--interval", "soon"],
        ["--from-block", "0", "--interval", "nan"],
    ],
)
def test_a_block_span_or_interval_that_is_not_such_a_number_is_a_usage_error(built, argv):
    asked = []
    with pytest.raises(SystemExit) as stopped:
        script.main(
            [POST, "--rpc", "http://127.0.0.1:9", "--contract", ADDRESS, *argv], asked.append
        )
    assert stopped.value.code == 2
    with pytest.raises(SystemExit) as stopped:
        lost(argv)
    assert stopped.value.code == 2
    assert (built, asked) == ([], [])


class Refused:
    """A reader whose node refuses every query for events."""

    def score_events(self, post_key):
        raise ChainError("Web3RPCError: block range too wide")

    def all_score_events(self):
        raise ChainError("Web3RPCError: block range too wide")

    def day_events(self):
        raise ChainError("Web3RPCError: block range too wide")


def test_a_failed_read_names_the_span_and_prints_nothing_else(capsys):
    history = {"post_key": "ab" * 32, "entries": []}
    code = script.main(
        [POST, "--contract", ADDRESS, "--span", "300"], lambda path: history, Refused()
    )
    printed = capsys.readouterr()
    assert code == 1 and printed.out == ""
    assert printed.err.startswith("the chain could not be read: Web3RPCError")
    assert "asked for 300 at a time" in printed.err and "--span" in printed.err

    service = make().app.state.service
    argv = ["--contract", ADDRESS, "--since", "2026-11-07"]
    assert lost_entries.main(argv, service, reader=Refused()) == 1
    printed = capsys.readouterr()
    assert printed.out == ""
    assert "nothing reported" in printed.err and "--span" in printed.err
    assert f"asked for {ethereum.LOG_SPAN} at a time" in printed.err


class NoLookups:
    """A reader whose node answers the reads of the events, with none, and keeps refusing to say
    where a transaction went. Each transaction asked is kept."""

    def __init__(self):
        self.asked: list[str] = []

    def score_events(self, post_key):
        return []

    def day_events(self):
        return []

    def sent_to(self, tx_hash):
        self.asked.append(tx_hash)
        raise ChainError("HTTPError: 429 Error (HTTP 429 on 20 attempts)")


def test_a_lookup_of_where_a_transaction_went_that_fails_fails_the_run_and_prints_nothing(capsys):
    """An entry on chain whose event the contract does not hold makes the script ask the node
    where its transaction went (4.2.5.4). That lookup is a read of the chain like the others: when
    the node will not answer it, the run is one message on stderr and exit 1, before any step."""
    tx_hash = "0x" + "34" * 32
    entry = {"seq": 1, "prev_hash": "0" * 64, "entry_hash": "cd" * 32}
    entry |= {"chain_status": "on_chain", "tx_hash": tx_hash}
    history = {"post_key": "ab" * 32, "entries": [entry]}
    reader = NoLookups()
    code = script.main(
        [POST, "--contract", ADDRESS, "--day", "2026-11-07"],
        lambda path: history if path.endswith("/history") else None,
        reader,
    )
    printed = capsys.readouterr()
    assert code == 1 and printed.out == ""
    assert printed.err.startswith("the chain could not be read: HTTPError: 429")
    assert reader.asked == [tx_hash]


def commands(text: str) -> list[str]:
    """The lines of the document's code blocks that run one of the two tools."""
    blocks = re.findall(r"```bash\n(.*?)```", text, flags=re.DOTALL)
    lines = [line for block in blocks for line in block.splitlines()]
    return [line for line in lines if re.search(r"tools/(verify_audit|lost_entries)\.py", line)]


def test_every_command_of_the_chains_document_gives_the_first_block():
    text = DOCUMENT.read_text(encoding="utf-8")
    found = commands(text)
    assert len(found) >= 3
    assert all("--from-block" in line for line in found), found
    header = next(line for line in text.splitlines() if line.startswith("| Environment |"))
    assert "| Deployment block |" in header
