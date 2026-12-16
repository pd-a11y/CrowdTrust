import json
import pytest

from ml.org_ratings import (
    OrgRatingEntry,
    load_org_ratings_file,
    lookup_org_rating,
    normalize_handle,
    validate_and_build_entries,
)


def test_normalize_handle():
    assert normalize_handle("@Reuters") == "reuters"
    assert normalize_handle("  @Sample_Org  ") == "sample_org"
    assert normalize_handle("") is None
    assert normalize_handle(None) is None


def test_lookup_org_rating_defaults_and_unknown_version(tmp_path):
    assert lookup_org_rating("unknown_handle", {}) == (None, None)
    assert lookup_org_rating(None, {}) == (None, None)

    table_file = tmp_path / "org_ratings.json"
    table_file.write_text(
        json.dumps(
            {
                "params_version": "params-1",
                "entries": {"reuters": {"domain": "reuters.com", "rating": 80}},
            }
        ),
        encoding="utf-8",
    )
    loaded = load_org_ratings_file(table_file, expected_params_version="params-1")
    assert lookup_org_rating("@Reuters", loaded.entries) == ("reuters.com", 80.0)

    with pytest.raises(ValueError, match="does not match PARAMS_VERSION"):
        load_org_ratings_file(table_file, expected_params_version="params-0")


def test_validate_and_build_entries():
    entries = validate_and_build_entries(
        {" @Reuters ": {"domain": "Reuters.com", "rating": 80}}
    )
    assert entries == {"reuters": OrgRatingEntry(domain="reuters.com", rating=80.0)}

    with pytest.raises(ValueError, match="invalid domain"):
        validate_and_build_entries({"org": {"domain": "invalid", "rating": 50}})

    with pytest.raises(ValueError, match="out of range"):
        validate_and_build_entries({"org": {"domain": "org.example", "rating": 150}})

def test_org_ratings_params_version_matches_prod_env():
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[2]
    prod_env_path = repo_root / "config" / "prod.env"
    prod_version = None
    for line in prod_env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("PARAMS_VERSION="):
            prod_version = stripped.split("=", 1)[1].strip().strip('"').strip("'")
            break

    assert prod_version, "PARAMS_VERSION not found in config/prod.env"
    table = load_org_ratings_file(
        repo_root / "ml" / "org_ratings.json",
        expected_params_version=prod_version,
    )
    assert table.params_version == prod_version