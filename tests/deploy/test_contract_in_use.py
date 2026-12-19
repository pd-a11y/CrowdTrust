"""One contract at a time (system design 4.2.5.4): the service records on the contract that
CHAIN_CONTRACT_ADDRESS names, and the nightly audit check reads it from CHAIN_FIRST_BLOCK
(config/prod.env). The documents that tell a reader how to check the record name the same contract
and block: the row of docs/chain/README.md's table that is in use, the only one, and the root
README.md's link to the contract and its check command. A new contract changes the three together,
and the row of the contract it replaces says "replaced on" until its last day is known
(docs/chain/README.md, "Deploying a contract"). The comparisons give a verdict only, so a failure
does not print the configuration's values."""

import importlib.util
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
ADDRESS = re.compile(r"\b0x[0-9a-fA-F]{40}\b")
EXPLORER_LINK = re.compile(r"https://([a-z-]+\.)?etherscan\.io/address/(0x[0-9a-fA-F]{40})\b")


def load(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


config = load("contract_config", ROOT / "infra" / "config.py")


def configured() -> tuple[str, str]:
    values = config.read(config.PROD_ENV)
    return values["CHAIN_CONTRACT_ADDRESS"].lower(), values["CHAIN_FIRST_BLOCK"]


def contracts_table() -> list[dict[str, str]]:
    """The rows of docs/chain/README.md's table of contracts, each a dict by column name."""
    lines = (ROOT / "docs" / "chain" / "README.md").read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("| Environment | Contract |"))
    header = [cell.strip() for cell in lines[start].strip().strip("|").split("|")]
    rows = []
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        rows.append(dict(zip(header, cells, strict=True)))
    return rows


def test_the_tables_contract_in_use_is_the_one_the_service_records_on():
    address, block = configured()
    in_use = [row for row in contracts_table() if row["Last day it served"] == "in use"]
    assert len(in_use) == 1
    named = ADDRESS.findall(in_use[0]["Contract"])
    same_contract = bool(named) and all(found.lower() == address for found in named)
    assert same_contract, "the table's contract in use is not CHAIN_CONTRACT_ADDRESS"
    deployed = re.match(r"\[?(\d+)\]?", in_use[0]["Deployment block"])
    same_block = deployed is not None and deployed.group(1) == block
    assert same_block, "the table's deployment block is not CHAIN_FIRST_BLOCK"


def test_the_readmes_check_command_reads_the_contract_in_use_from_its_block():
    address, block = configured()
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    commands = [
        line
        for line in text.splitlines()
        if "tools/verify_audit.py" in line and "--contract" in line
    ]
    assert commands
    for line in commands:
        contract = re.search(r"--contract\s+(0x[0-9a-fA-F]{40})\b", line)
        start = re.search(r"--from-block\s+(\d+)\b", line)
        same = (
            contract is not None
            and start is not None
            and contract.group(1).lower() == address
            and start.group(1) == block
        )
        assert same, "README.md's check command does not name the contract in use and its block"


def test_the_readmes_link_to_the_contract_is_the_contract_in_use():
    """README.md links to one address on an explorer, the contract in use, on Sepolia's."""
    address, _ = configured()
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    links = EXPLORER_LINK.findall(text)
    lines = [line for line in text.splitlines() if "etherscan.io/address/" in line]
    named = [found.lower() for line in lines for found in ADDRESS.findall(line)]
    same = (
        bool(links)
        and all(host == "sepolia." and found.lower() == address for host, found in links)
        and all(found == address for found in named)
    )
    assert same, "README.md's link to the contract is not the contract in use on Sepolia"
