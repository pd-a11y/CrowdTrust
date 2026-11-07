"""The committed artifact is what chain/CrowdTrustAudit.sol compiles to. Slow: needs solc 0.8.26,
which py-solc-x downloads on the first run; skipped where it is not installed."""

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.slow


def test_the_artifact_matches_the_source():
    solcx = pytest.importorskip("solcx")
    sys.path.insert(0, str(ROOT / "chain"))
    import compile as compiler  # noqa: PLC0415 - chain/compile.py

    if compiler.SOLC not in [str(v) for v in solcx.get_installed_solc_versions()]:
        pytest.skip(f"solc {compiler.SOLC} is not installed")
    fresh = compiler.compile_contract()
    committed = json.loads(compiler.ARTIFACT.read_text(encoding="utf-8"))
    assert committed["source_sha256"] == fresh["source_sha256"], "run python chain/compile.py"
    assert committed["abi"] == fresh["abi"]
    assert committed["bytecode"] == fresh["bytecode"]
    assert committed["settings"] == compiler.SETTINGS
