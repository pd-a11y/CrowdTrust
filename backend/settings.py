"""Settings from environment variables (names in .env.example)."""

import os
from dataclasses import dataclass, field


def _list(name: str) -> list[str]:
    return [v.strip() for v in os.environ.get(name, "").split(",") if v.strip()]


@dataclass(frozen=True)
class Settings:
    firebase_project_id: str = field(
        default_factory=lambda: os.environ.get("FIREBASE_PROJECT_ID", "")
    )
    allowed_origins: list[str] = field(default_factory=lambda: _list("CROWDTRUST_ALLOWED_ORIGINS"))
    model_version: str = "stub-0"
    # FR-VT-3: a new account's vote weighs at most this much, for this many days. To be tuned (F12).
    new_account_cap: float = 0.2
    new_account_days: int = 7
    recheck_days: int = 30
