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


def validate_and_build_entries(
    raw_entries: dict[str, dict[str, object]],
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
