"""Deploys CrowdTrustAudit, once per environment (system design 4.1.9), from the artifact in
docs/chain/CrowdTrustAudit.json, and prints its address and deployment block, for
CHAIN_CONTRACT_ADDRESS and CHAIN_FIRST_BLOCK. The RPC URL and the key are pasted, neither shown
nor kept in the shell's history (docs/chain/README.md, "Deploying a contract"):

    read -rs CHAIN_RPC_URL && export CHAIN_RPC_URL
    read -rs CHAIN_PRIVATE_KEY && export CHAIN_PRIVATE_KEY
    python chain/deploy.py [--recorder 0x...]
    unset CHAIN_PRIVATE_KEY CHAIN_RPC_URL

The deploying account pays the gas; the recorder, the only address the contract accepts writes
from, is the service's signing address: the deployer's by default. The key comes from the
environment, never from the command line or a file in the repository (NFR-SC-2). An error on
the way, or an interrupt, ends the run with one line that leaves out the RPC URL: a provider's
key can sit in it, and the HTTP library's errors quote it (backend/adapters/rpc_url.py).
"""

import argparse
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.adapters.rpc_url import without_url  # noqa: E402

ARTIFACT = ROOT / "docs" / "chain" / "CrowdTrustAudit.json"

NEXT = """\
For the contract the service is to use, in one change (docs/chain/README.md, "Deploying a
contract", steps 3 and 5): the address as CHAIN_CONTRACT_ADDRESS and the deployment block as
CHAIN_FIRST_BLOCK in config/prod.env, the contract's row in the table of docs/chain/README.md, and
the root README.md's link and check command. Then verify its source on the explorer (step 4).
"""

INTERRUPTED = (
    "the deployment was interrupted: if its transaction was sent, the deploying account's page on "
    "the explorer shows it"
)


def deploy(w3, private_key: str, recorder: str | None = None, chain_id: int | None = None):
    """Deploys from `private_key`'s account through `w3`; returns (address, tx hash, block, gas
    used), the block being the one the transaction is in: the contract's deployment block."""
    from eth_account import Account
    from web3 import Web3

    account = Account.from_key(private_key)
    artifact = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    factory = w3.eth.contract(abi=artifact["abi"], bytecode=artifact["bytecode"])
    recorder = Web3.to_checksum_address(recorder or account.address)
    base = w3.eth.get_block("latest").get("baseFeePerGas", 0)
    try:
        priority = w3.eth.max_priority_fee
    except Exception:  # noqa: BLE001 - a node without eth_maxPriorityFeePerGas
        priority = 10**9
    tx = factory.constructor(recorder).build_transaction(
        {
            "from": account.address,
            "nonce": w3.eth.get_transaction_count(account.address, "pending"),
            "chainId": chain_id or w3.eth.chain_id,
            "maxPriorityFeePerGas": priority,
            "maxFeePerGas": 2 * base + priority,
        }
    )
    signed = account.sign_transaction(tx)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=300)
    if receipt["status"] != 1:
        raise SystemExit("the deployment reverted")
    return (
        receipt["contractAddress"],
        "0x" + bytes(tx_hash).hex(),
        int(receipt["blockNumber"]),
        int(receipt["gasUsed"]),
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--rpc",
        default=os.environ.get("CHAIN_RPC_URL"),
        help="JSON-RPC URL; by default CHAIN_RPC_URL, which keeps its key out of the history",
    )
    parser.add_argument("--recorder", help="the service's signing address; default the deployer")
    parser.add_argument("--chain-id", type=int, default=int(os.environ.get("CHAIN_ID", "11155111")))
    args = parser.parse_args(argv)
    key = os.environ.get("CHAIN_PRIVATE_KEY")
    if not args.rpc or not key:
        sys.exit("CHAIN_RPC_URL and CHAIN_PRIVATE_KEY are needed in the environment")
    try:
        from web3 import HTTPProvider, Web3  # its two seconds of import are covered too

        w3 = Web3(HTTPProvider(args.rpc, request_kwargs={"timeout": 60}))
        address, tx_hash, block, gas = deploy(w3, key, args.recorder, args.chain_id)
    except KeyboardInterrupt:
        # Not its traceback: web3 pauses between its tries inside the handling of the last
        # failure, whose text quotes the URL.
        sys.exit(INTERRUPTED)
    except Exception as error:  # noqa: BLE001 - one line without the URL, not a traceback
        said = without_url(str(error), args.rpc)
        sys.exit(f"the deployment stopped: {type(error).__name__}: {said}")
    sys.stdout.write(
        f"CrowdTrustAudit at {address}\n  transaction {tx_hash}\n"
        f"  deployment block {block}\n  gas used {gas}\n"
    )
    sys.stdout.write(NEXT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
