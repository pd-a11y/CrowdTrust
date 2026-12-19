"""chain/deploy.py deploys the artifact (system design 4.1.9), here on an in-process chain
(eth-tester) behind the script's own HTTP provider: the contract it prints holds the recorder it
was given, the block it prints is the one its transaction is in, and what it prints next names
every place of the contract's address and block, by the steps of docs/chain/README.md,
"Deploying a contract", that say so. The RPC URL and the key come from the environment, as its
usage shows (NFR-SC-2), and neither is printed, an error on the way included."""

import importlib.util
import json
import pathlib
import re
import urllib.parse

import pytest

pytest.importorskip("eth_tester")

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEPLOYER_KEY = "0x" + "33" * 32
RPC_URL = "https://rpc.invalid/v2/not-a-real-provider-key"
QUERY_URL = "https://user:not-a-real-password@rpc.invalid/?apikey=not-a-real-query-key"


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


def test_the_contract_it_prints_is_deployed_in_the_block_it_prints(tester, capsys):
    from web3 import Web3

    w3, deployer, asked = tester
    recorder = Web3.to_checksum_address("0x" + "ab" * 20)
    assert load().main(["--recorder", recorder, "--chain-id", str(w3.eth.chain_id)]) == 0
    printed = capsys.readouterr()
    address, tx_hash, block, contract = deployed(w3, printed.out)
    receipt = w3.eth.get_transaction_receipt(tx_hash)
    assert receipt["status"] == 1 and receipt["from"] == deployer
    assert receipt["contractAddress"] == address and receipt["blockNumber"] == block
    assert w3.eth.get_code(address) and contract.functions.recorder().call() == recorder
    assert asked == [RPC_URL]
    for secret in (DEPLOYER_KEY[2:], RPC_URL, "not-a-real-provider-key"):
        assert secret not in printed.out + printed.err


def test_the_recorder_is_the_deployer_unless_another_is_given(tester, capsys):
    w3, deployer, _ = tester
    assert load().main(["--chain-id", str(w3.eth.chain_id)]) == 0
    *_, contract = deployed(w3, capsys.readouterr().out)
    assert contract.functions.recorder().call() == deployer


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


def failing_with(error):
    def deploy(*args):
        raise error

    return deploy


def status_error(url: str):
    """The HTTP library's error on a provider's 401, which quotes the URL whole."""
    import requests

    response = requests.Response()
    response.status_code, response.reason, response.url = 401, "Unauthorized", url
    with pytest.raises(requests.HTTPError) as raised:
        response.raise_for_status()
    return raised.value


def failed_connection_error(url: str):
    """The HTTP library's error when the provider cannot be reached, which quotes the host and the
    request's path and query apart."""
    import requests
    import urllib3

    parts = urllib.parse.urlsplit(url)
    pool = urllib3.HTTPSConnectionPool(parts.hostname, 443)
    target = parts.path + (f"?{parts.query}" if parts.query else "")
    reason = OSError("[Errno 11001] getaddrinfo failed")
    return requests.exceptions.ConnectionError(
        urllib3.exceptions.MaxRetryError(pool, target, reason)
    )


@pytest.mark.parametrize(
    ("url", "error"),
    [
        (RPC_URL, status_error),
        (RPC_URL, failed_connection_error),
        (QUERY_URL, status_error),
        (QUERY_URL, failed_connection_error),
    ],
    ids=["status-path-key", "connection-path-key", "status-user-and-query", "connection-query"],
)
def test_an_error_on_the_way_ends_it_in_one_line_without_the_url(
    tester, monkeypatch, capsys, url, error
):
    w3, _, _ = tester
    monkeypatch.setenv("CHAIN_RPC_URL", url)
    script = load()
    raised = error(url)
    assert "rpc.invalid" in str(raised)
    monkeypatch.setattr(script, "deploy", failing_with(raised))
    with pytest.raises(SystemExit) as stopped:
        script.main(["--chain-id", str(w3.eth.chain_id)])
    said, printed = stopped.value.code, capsys.readouterr()
    assert said.startswith(f"the deployment stopped: {type(raised).__name__}: "), said
    assert "<CHAIN_RPC_URL>" in said and "\n" not in said, said
    shown = said + printed.out + printed.err
    for secret in ("not-a-real-provider-key", "not-a-real-password", "not-a-real-query-key"):
        assert secret not in shown, secret
    assert "rpc.invalid" not in shown


def test_a_deployment_that_reverted_still_says_so(tester, monkeypatch):
    w3, _, _ = tester
    script = load()
    monkeypatch.setattr(script, "deploy", failing_with(SystemExit("the deployment reverted")))
    with pytest.raises(SystemExit) as stopped:
        script.main(["--chain-id", str(w3.eth.chain_id)])
    assert stopped.value.code == "the deployment reverted"
