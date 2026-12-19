"""chain/deploy.py deploys the artifact (system design 4.1.9), here on an in-process chain
(eth-tester) behind the script's own HTTP provider: the contract it prints holds the recorder it
was given, the block it prints is the one its transaction is in, a deployment that reverted says
so and prints nothing else, and what it prints next names every place of the contract's address
and block, by the steps of docs/chain/README.md, "Deploying a contract", that say so. The RPC URL
and the key come from the environment, as its usage shows (NFR-SC-2), and neither is printed: an
error on the way, the HTTP library's own with only the network replaced, and an interrupt, while
web3 is imported or pauses between its tries, each end it in one line without them."""

import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys

import pytest

pytest.importorskip("eth_tester")

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEPLOYER_KEY = "0x" + "33" * 32
RPC_URL = "https://rpc.invalid/v2/not-a-real-provider-key"
QUERY_URL = "https://user:not-a-real-password@rpc.invalid/?apikey=not-a-real-query-key"
SECRETS = ("not-a-real-provider-key", "not-a-real-password", "not-a-real-query-key", "rpc.invalid")


def load():
    spec = importlib.util.spec_from_file_location("chain_deploy", ROOT / "chain" / "deploy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def one_line(text: str) -> str:
    return " ".join(text.split())


@pytest.fixture
def tester(monkeypatch):
    """An in-process chain with the deployer funded, which the script reaches through the URL in
    CHAIN_RPC_URL; returns the chain, the deployer's address and the URLs the script asked for."""
    import web3
    from eth_account import Account

    provider = web3.EthereumTesterProvider()
    w3 = web3.Web3(provider)
    deployer = Account.from_key(DEPLOYER_KEY).address
    funding = {"from": w3.eth.accounts[0], "to": deployer, "value": w3.to_wei(5, "ether")}
    w3.eth.send_transaction(funding)
    asked = []

    def http_provider(url, **kwargs):
        asked.append(url)
        return provider

    monkeypatch.setattr(web3, "HTTPProvider", http_provider)
    monkeypatch.setenv("CHAIN_RPC_URL", RPC_URL)
    monkeypatch.setenv("CHAIN_PRIVATE_KEY", DEPLOYER_KEY)
    monkeypatch.delenv("CHAIN_ID", raising=False)
    return w3, deployer, asked


def deployed(w3, out: str):
    """The address, transaction and block the script printed, and the contract at that address."""
    address = re.search(r"^CrowdTrustAudit at (0x[0-9a-fA-F]{40})$", out, re.M).group(1)
    tx_hash = re.search(r"^  transaction (0x[0-9a-f]{64})$", out, re.M).group(1)
    block = int(re.search(r"^  deployment block (\d+)$", out, re.M).group(1))
    artifact = json.loads((ROOT / "docs" / "chain" / "CrowdTrustAudit.json").read_text("utf-8"))
    return address, tx_hash, block, w3.eth.contract(address=address, abi=artifact["abi"])


def test_the_contract_it_prints_is_deployed_in_the_block_it_prints(tester, monkeypatch, capsys):
    """Two blocks are mined before the transaction is sent, two right after it is sent (the test
    chain mines it at once) and two after its receipt, so the block it prints can only be the
    receipt's: not the head at any of those times, nor the one after the latest it read."""
    from web3 import Web3
    from web3.eth import Eth

    w3, deployer, asked = tester
    mine = w3.provider.ethereum_tester.mine_blocks
    send, wait = Eth.send_raw_transaction, Eth.wait_for_transaction_receipt

    def sent_later(self, *args, **kwargs):
        mine(2)
        sent = send(self, *args, **kwargs)
        mine(2)
        return sent

    def mined_after(self, *args, **kwargs):
        receipt = wait(self, *args, **kwargs)
        mine(2)
        return receipt

    monkeypatch.setattr(Eth, "send_raw_transaction", sent_later)
    monkeypatch.setattr(Eth, "wait_for_transaction_receipt", mined_after)
    before = w3.eth.block_number
    recorder = Web3.to_checksum_address("0x" + "ab" * 20)
    assert load().main(["--recorder", recorder, "--chain-id", str(w3.eth.chain_id)]) == 0
    printed = capsys.readouterr()
    address, tx_hash, block, contract = deployed(w3, printed.out)
    receipt = w3.eth.get_transaction_receipt(tx_hash)
    assert receipt["status"] == 1 and receipt["from"] == deployer
    assert receipt["contractAddress"] == address and receipt["blockNumber"] == block
    assert (block, w3.eth.block_number) == (before + 3, before + 7)
    assert w3.eth.get_code(address) and contract.functions.recorder().call() == recorder
    assert asked == [RPC_URL]
    for secret in (DEPLOYER_KEY[2:], RPC_URL, "not-a-real-provider-key"):
        assert secret not in printed.out + printed.err


def test_the_recorder_is_the_deployer_unless_another_is_given(tester, capsys):
    w3, deployer, _ = tester
    assert load().main(["--chain-id", str(w3.eth.chain_id)]) == 0
    *_, contract = deployed(w3, capsys.readouterr().out)
    assert contract.functions.recorder().call() == deployer


def test_a_deployment_that_reverted_says_so_and_prints_nothing_else(tester, monkeypatch, capsys):
    """The receipt's status is 0: no address, block or next steps, for none of them holds."""
    from web3.datastructures import AttributeDict
    from web3.eth import Eth

    w3, _, _ = tester
    wait = Eth.wait_for_transaction_receipt

    def reverted(self, *args, **kwargs):
        return AttributeDict({**wait(self, *args, **kwargs), "status": 0})

    monkeypatch.setattr(Eth, "wait_for_transaction_receipt", reverted)
    with pytest.raises(SystemExit) as stopped:
        load().main(["--chain-id", str(w3.eth.chain_id)])
    assert stopped.value.code == "the deployment reverted"
    assert capsys.readouterr().out == ""


def deploying_steps() -> dict[int, str]:
    """The numbered steps of docs/chain/README.md's "Deploying a contract", by number."""
    text = (ROOT / "docs" / "chain" / "README.md").read_text(encoding="utf-8")
    section = text.split("\n## Deploying a contract\n", 1)[1].split("\n## ", 1)[0]
    parts = re.split(r"^(\d+)\. ", section, flags=re.M)
    pairs = zip(parts[1::2], parts[2::2], strict=True)
    return {int(number): one_line(body) for number, body in pairs}


def test_what_it_prints_next_names_every_place_of_the_address_and_block(tester, capsys):
    """The places are those of steps 3 to 5, and the steps it cites are the ones that say so."""
    w3, _, _ = tester
    load().main(["--chain-id", str(w3.eth.chain_id)])
    after = one_line(capsys.readouterr().out.split("\n  gas used ", 1)[1])
    for place in (
        "the address as CHAIN_CONTRACT_ADDRESS",
        "the deployment block as CHAIN_FIRST_BLOCK in config/prod.env",
        "the table of docs/chain/README.md",
        "the root README.md's link and check command",
        "in one change",
        "verify its source on the explorer (step 4)",
    ):
        assert place in after, place
    assert '(docs/chain/README.md, "Deploying a contract", steps 3 and 5)' in after
    steps = deploying_steps()
    assert "`CHAIN_CONTRACT_ADDRESS` takes the address" in steps[3]
    assert steps[4].startswith("Verify the source on the explorer")
    assert "`CHAIN_FIRST_BLOCK`" in steps[5] and "the table below" in steps[5]
    assert "The root `README.md` links to the same contract" in steps[5]


def test_its_usage_pastes_the_url_and_the_key_as_the_documents_do(capsys):
    """--help shows the usage as written: each value pasted with read -rs and unset afterwards,
    the commands of docs/chain/README.md's step 2, and none written on the command line."""
    commands = [
        "read -rs CHAIN_RPC_URL && export CHAIN_RPC_URL",
        "read -rs CHAIN_PRIVATE_KEY && export CHAIN_PRIVATE_KEY",
        "python chain/deploy.py",
        "unset CHAIN_PRIVATE_KEY CHAIN_RPC_URL",
    ]
    with pytest.raises(SystemExit) as stopped:
        load().main(["--help"])
    assert stopped.value.code == 0
    shown = capsys.readouterr().out
    lines = [line.strip() for line in shown.splitlines()]
    at = [next(i for i, line in enumerate(lines) if line.startswith(c)) for c in commands]
    assert at == sorted(at) and at[-1] - at[0] == 3, at
    assert not re.search(r"\bCHAIN_(?:PRIVATE_KEY|RPC_URL)=", shown)
    step_2 = deploying_steps()[2]
    assert one_line("\n".join(commands)) in step_2


def test_without_the_url_or_the_key_in_the_environment_it_stops_before_connecting(
    monkeypatch, capsys
):
    import web3

    monkeypatch.setattr(web3, "HTTPProvider", lambda *a, **k: pytest.fail("connected"))
    monkeypatch.setenv("CHAIN_RPC_URL", RPC_URL)
    monkeypatch.delenv("CHAIN_PRIVATE_KEY", raising=False)
    with pytest.raises(SystemExit) as stopped:
        load().main([])
    assert stopped.value.code == "CHAIN_RPC_URL and CHAIN_PRIVATE_KEY are needed in the environment"
    monkeypatch.setenv("CHAIN_PRIVATE_KEY", DEPLOYER_KEY)
    monkeypatch.delenv("CHAIN_RPC_URL")
    with pytest.raises(SystemExit):
        load().main([])


# ---------------------------------------------------------------- the network replaced

# The network under the HTTP library, in a script run before the deploy script: the node's name
# does not resolve, or every request is answered with HTTP 401, as a provider answers a wrong key.
# web3 asks again after a 401, pausing in between inside the handling of the last one. A person
# can press Ctrl-C during that pause ("pause"), or while web3 is still being imported, the first
# two seconds or so ("import"); with neither, the pause passes at once.
NETWORK = """
import io, socket, sys, time, urllib3

def unresolved(*args, **kwargs):
    raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

def answered(self, method, url, *args, **kwargs):
    body = io.BytesIO(b"")
    return urllib3.response.HTTPResponse(
        body=body, status=401, reason="Unauthorized", preload_content=False, headers={}
    )

def interrupted(*args, **kwargs):
    raise KeyboardInterrupt

class Importing:
    def find_spec(self, name, path=None, target=None):
        if name == "web3":
            interrupted()

if HOW == "unresolved":
    socket.getaddrinfo = unresolved
else:
    urllib3.connectionpool.HTTPConnectionPool.urlopen = answered
time.sleep = interrupted if INTERRUPT == "pause" else (lambda seconds: None)
if INTERRUPT == "import":
    sys.meta_path.insert(0, Importing())
"""


def run_deploy(url: str, how: str, interrupt: str | None = None) -> subprocess.CompletedProcess:
    """chain/deploy.py run as a person runs it, in its own interpreter, with the network replaced
    as `how` says: what it prints, its status and its exit code, as the terminal shows them."""
    script = (
        f"HOW, INTERRUPT = {how!r}, {interrupt!r}\n{NETWORK}\n"
        "import runpy, sys\n"
        "sys.argv = ['chain/deploy.py']\n"
        "runpy.run_path('chain/deploy.py', run_name='__main__')\n"
    )
    env = {**os.environ, "CHAIN_RPC_URL": url, "CHAIN_PRIVATE_KEY": DEPLOYER_KEY}
    env.pop("CHAIN_ID", None)
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.parametrize("how", ["unresolved", "answered-401"])
@pytest.mark.parametrize("url", [RPC_URL, QUERY_URL], ids=["path-key", "password-and-query-key"])
def test_an_error_on_the_way_ends_it_in_one_line_without_the_url(url, how):
    done = run_deploy(url, how)
    error = {"unresolved": "ConnectionError", "answered-401": "HTTPError"}[how]
    assert (done.returncode, done.stdout) == (1, "")
    said = done.stderr.removesuffix("\n")
    assert said.startswith(f"the deployment stopped: {error}: "), said
    assert "<CHAIN_RPC_URL>" in said and "\n" not in said, said
    assert [secret for secret in SECRETS if secret in done.stderr] == []


@pytest.mark.parametrize("url", [RPC_URL, QUERY_URL], ids=["path-key", "password-and-query-key"])
def test_an_interrupt_while_web3_pauses_between_its_tries_ends_it_in_one_line(url):
    """The pause comes inside the handling of the last 401, whose text quotes the URL whole: the
    run ends with the one line, not the traceback that would show both."""
    done = run_deploy(url, "answered-401", interrupt="pause")
    assert (done.returncode, done.stdout) == (1, "")
    assert done.stderr == load().INTERRUPTED + "\n"
    assert "explorer" in done.stderr and [s for s in SECRETS if s in done.stderr] == []


def test_an_interrupt_while_web3_is_still_being_imported_ends_it_in_one_line_too():
    """Nothing has been sent yet, and the line says what to look at before running it again."""
    done = run_deploy(RPC_URL, "answered-401", interrupt="import")
    assert (done.returncode, done.stdout) == (1, "")
    assert done.stderr == load().INTERRUPTED + "\n"


def test_without_the_scripts_handling_the_same_failures_show_the_url():
    """The stand-ins reach the libraries' own error texts: the call the script makes first, made
    through web3 alone, prints the URL on each failure, an interrupt in web3's pause included, so
    the tests above do not pass on errors that never held it."""
    call = (
        "from web3 import HTTPProvider, Web3\n"
        f"Web3(HTTPProvider({QUERY_URL!r})).eth.get_block('latest')\n"
    )
    for how, interrupt in (
        ("unresolved", None),
        ("answered-401", None),
        ("answered-401", "pause"),
    ):
        script = f"HOW, INTERRUPT = {how!r}, {interrupt!r}\n{NETWORK}\n{call}"
        done = subprocess.run(
            [sys.executable, "-c", script], capture_output=True, text=True, timeout=120
        )
        assert done.returncode != 0 and "not-a-real-query-key" in done.stderr, (how, interrupt)
        assert ("KeyboardInterrupt" in done.stderr) == (interrupt == "pause"), (how, interrupt)
