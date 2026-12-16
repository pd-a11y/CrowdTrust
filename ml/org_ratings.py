from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class OrgRatingEntry:
    domain: str
    rating: float


@dataclass(frozen=True)
class OrgRatingTable:
    params_version: str
    entries: dict[str, OrgRatingEntry]


def normalize_handle(handle: str | None) -> str | None:
    if not handle:
        return None
    cleaned = handle.strip().lstrip("@").lower()
    return cleaned or None


def validate_and_build_entries(
    raw_entries: Mapping[str, Mapping[str, object]],
    *,
    min_rating: float = 0.0,
    max_rating: float = 100.0,
) -> dict[str, OrgRatingEntry]:
    """Validate handle -> {domain, rating} mappings for institutional accounts only."""
    built: dict[str, OrgRatingEntry] = {}
    for raw_handle, payload in raw_entries.items():
        handle = normalize_handle(raw_handle)
        if handle is None:
            raise ValueError(f"invalid institutional handle: {raw_handle!r}")
        if handle in built:
            raise ValueError(f"duplicate normalized handle: {handle!r}")
        domain = str(payload.get("domain") or "").strip().lower()
        if not domain or "." not in domain:
            raise ValueError(f"invalid domain for handle {handle!r}: {domain!r}")
        raw_rating = payload.get("rating")
        if isinstance(raw_rating, bool) or not isinstance(raw_rating, int | float):
            raise ValueError(f"invalid rating for handle {handle!r}: {raw_rating!r}")
        rating = float(raw_rating)
        if not (min_rating <= rating <= max_rating):
            raise ValueError(
                f"rating {rating} out of range [{min_rating}, {max_rating}] for {handle!r}"
            )
        built[handle] = OrgRatingEntry(domain=domain, rating=rating)
    return built


def load_org_ratings_file(
    path: str | Path,
    *,
    expected_params_version: str | None = None,
) -> OrgRatingTable:
    """Load institutional rating table from JSON and enforce params_version match."""
    file_path = Path(path)
    data = json.loads(file_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"invalid rating table format in {file_path}")
    version = str(data.get("params_version") or "").strip()
    if not version:
        raise ValueError(f"missing params_version in {file_path}")
    target_version = (
        expected_params_version
        if expected_params_version is not None
        else os.environ.get("PARAMS_VERSION", "").strip()
    )
    if target_version and version != target_version:
        raise ValueError(
            f"rating table params_version {version!r} "
            f"does not match PARAMS_VERSION {target_version!r}"
        )
    raw_entries = data.get("entries")
    if not isinstance(raw_entries, dict):
        raise ValueError(f"missing or invalid 'entries' object in {file_path}")
    entries = validate_and_build_entries(raw_entries)
    return OrgRatingTable(params_version=version, entries=entries)


def lookup_org_rating(
    handle: str | None,
    entries: Mapping[str, OrgRatingEntry] | None = None,
) -> tuple[str | None, float | None]:
    """Return (domain, rating) for matched institutional handles, or (None, None) when absent."""
    if not entries:
        return None, None
    normalized = normalize_handle(handle)
    if normalized is None:
        return None, None
    entry = entries.get(normalized)
    if entry is None:
        return None, None
    return entry.domain, float(entry.rating)
