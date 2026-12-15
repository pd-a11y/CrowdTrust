import pytest

from ml.org_ratings import lookup_org_rating, normalize_handle


def test_normalize_handle():
    assert normalize_handle("@Reuters") == "reuters"
    assert normalize_handle("  @Sample_Org  ") == "sample_org"
    assert normalize_handle("") is None
    assert normalize_handle(None) is None


def test_lookup_org_rating_defaults_and_unknown_version():
    assert lookup_org_rating("unknown_handle", params_version="params-0") == (None, 0.0)
    assert lookup_org_rating(None, params_version="params-0") == (None, 0.0)
    with pytest.raises(ValueError, match="unknown params_version"):
        lookup_org_rating("reuters", params_version="params-unknown")


def test_validate_and_build_entries():
    import pytest

    from ml.org_ratings import OrgRatingEntry, validate_and_build_entries

    entries = validate_and_build_entries(
        {" @Reuters ": {"domain": "Reuters.com", "rating": 80}}
    )
    assert entries == {"reuters": OrgRatingEntry(domain="reuters.com", rating=80.0)}

    with pytest.raises(ValueError, match="invalid domain"):
        validate_and_build_entries({"org": {"domain": "invalid", "rating": 50}})

    with pytest.raises(ValueError, match="out of range"):
        validate_and_build_entries({"org": {"domain": "org.example", "rating": 150}})
