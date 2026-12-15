from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OrgRatingEntry:
    domain: str
    rating: float


ORG_RATINGS_BY_PARAMS_VERSION: dict[str, dict[str, OrgRatingEntry]] = {
    "params-0": {},
}


def normalize_handle(handle: str | None) -> str | None:
    if not handle:
        return None
    cleaned = handle.strip().lstrip("@").lower()
    return cleaned or None


def lookup_org_rating(
    handle: str | None,
    *,
    params_version: str = "params-0",
) -> tuple[str | None, float]:
    if params_version not in ORG_RATINGS_BY_PARAMS_VERSION:
        raise ValueError(f"unknown params_version: {params_version!r}")
    normalized = normalize_handle(handle)
    if normalized is None:
        return None, 0.0
    entry = ORG_RATINGS_BY_PARAMS_VERSION[params_version].get(normalized)
    if entry is None:
        return None, 0.0
    return entry.domain, float(entry.rating)
