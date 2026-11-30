"""Tests for .github/scripts/check_repo.py, the repository hygiene check."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / ".github" / "scripts" / "check_repo.py"
_spec = importlib.util.spec_from_file_location("check_repo", SCRIPT)
check_repo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_repo)

# Fake secrets are assembled at run time, so this file never contains a secret-like string.
FAKE_API_KEY = "AI" + "za" + "x" * 35
FAKE_DB_URL = "https://" + "demo-default-rtdb" + ".asia-southeast1" + ".firebasedatabase" + ".app"
FAKE_KEY_BLOCK = "-----BEGIN " + "PRIVATE KEY-----"


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        "backend/.env.local",
        "demo-firebase-adminsdk-abc12-a1b2c3d4e5.json",
        "serviceAccountKey.json",
        "chain-service/signing.pem",
        "ml/artifacts/model.h5",
    ],
)
def test_forbidden_names_are_blocked(path):
    assert check_repo.name_problems(path)


@pytest.mark.parametrize("path", [".env.example", "README.md", "ml/splits/test_ids.txt"])
def test_normal_names_pass(path):
    assert check_repo.name_problems(path) == []


@pytest.mark.threat("secret_leak")
@pytest.mark.parametrize("secret", [FAKE_API_KEY, FAKE_DB_URL, FAKE_KEY_BLOCK])
def test_secret_is_reported_without_its_value(tmp_path, capsys, secret):
    file = tmp_path / "config.js"
    file.write_text(f'const value = "{secret}";\n', encoding="utf-8")
    assert check_repo.main([str(file)]) == 1
    output = capsys.readouterr().out
    assert ":1: looks like a" in output
    assert secret not in output


def test_allow_marker_skips_the_line(tmp_path):
    file = tmp_path / "notes.md"
    file.write_text(f"Example: {FAKE_API_KEY}  <!-- check-repo: allow -->\n", encoding="utf-8")
    assert check_repo.main([str(file)]) == 0


def test_file_over_5_mb_is_blocked(tmp_path):
    file = tmp_path / "big.csv"
    file.write_bytes(b"0" * (check_repo.MAX_BYTES + 1))
    assert check_repo.main([str(file)]) == 1


def test_config_from_environment_passes(tmp_path):
    file = tmp_path / "settings.py"
    file.write_text('DATABASE_URL = os.environ["FIREBASE_DATABASE_URL"]\n', encoding="utf-8")
    assert check_repo.main([str(file)]) == 0
