"""Compiles CrowdTrustAudit.sol with solc 0.8.26 into docs/chain/CrowdTrustAudit.json.

The artifact holds the ABI, the creation bytecode, the compiler settings and the source's SHA-256,
so the backend loads the ABI from one place, the deployed code can be checked against the source,
and the block explorer's verification uses the same settings. The metadata hash is left out of the
bytecode, so compiling the same source again gives the same bytes.

    python chain/compile.py

needs py-solc-x; it downloads solc 0.8.26 on the first run.
"""

import hashlib
import json
import pathlib
import sys

SOLC = "0.8.26"
ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = ROOT / "chain" / "CrowdTrustAudit.sol"
ARTIFACT = ROOT / "docs" / "chain" / "CrowdTrustAudit.json"
SETTINGS = {
    "optimizer": {"enabled": True, "runs": 200},
    "evmVersion": "paris",
    "metadata": {"bytecodeHash": "none"},
}


def compile_contract() -> dict:
    import solcx

    if SOLC not in [str(v) for v in solcx.get_installed_solc_versions()]:
        solcx.install_solc(SOLC)
    source = SOURCE.read_text(encoding="utf-8")
    output = solcx.compile_standard(
        {
            "language": "Solidity",
            "sources": {SOURCE.name: {"content": source}},
            "settings": {
                **SETTINGS,
                "outputSelection": {
                    "*": {"*": ["abi", "evm.bytecode.object", "evm.deployedBytecode.object"]}
                },
            },
        },
        solc_version=SOLC,
    )
    contract = output["contracts"][SOURCE.name]["CrowdTrustAudit"]
    return {
        "contract": "CrowdTrustAudit",
        "source": f"chain/{SOURCE.name}",
        "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "compiler": f"solc {SOLC}",
        "settings": SETTINGS,
        "abi": contract["abi"],
        "bytecode": "0x" + contract["evm"]["bytecode"]["object"],
        "deployed_bytecode": "0x" + contract["evm"]["deployedBytecode"]["object"],
    }


if __name__ == "__main__":
    artifact = compile_contract()
    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT.write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")
    size = (len(artifact["deployed_bytecode"]) - 2) // 2
    sys.stdout.write(f"{ARTIFACT.relative_to(ROOT)}: {size} bytes of runtime code\n")
