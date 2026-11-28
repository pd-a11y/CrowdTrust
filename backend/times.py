"""Times as the store and the API write them, and the Malaysian day (4.1.4). Shared by every
layer."""

from datetime import UTC, datetime, timedelta, timezone

# The "day" of a history entry and of a recheck: Asia/Kuala_Lumpur, UTC+8, no daylight saving
# (4.1.4).
MALAYSIA = timezone(timedelta(hours=8))


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def stamp(moment: datetime) -> str:
    """ISO with a fixed six-digit fraction, so that two stamps compare as strings."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def day_of(moment: datetime) -> str:
    return moment.astimezone(MALAYSIA).date().isoformat()
