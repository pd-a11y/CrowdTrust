"""Settings from environment variables (names in .env.example), and the system design's constants.

Every number marked "待确认" in chapter 4 lives here with the value chosen for now, so the team can
confirm or change it in one place. In production the values come from `config/prod.env`, which the
deployment turns into the Cloud Run revision's environment (4.1.9); a variable that is unset or
empty keeps the default below, so a laptop needs none of them.
"""

import os
from dataclasses import dataclass, field


def _list(name: str) -> list[str]:
    return [v.strip() for v in os.environ.get(name, "").split(",") if v.strip()]


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _text(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default


def _int(name: str, default: int) -> int:
    """A whole number from the environment; a value that is not one stops the start, so a wrong
    config/prod.env never becomes a revision that takes traffic."""
    value = os.environ.get(name, "").strip()
    return int(value) if value else default


def _float(name: str, default: float) -> float:
    value = os.environ.get(name, "").strip()
    return float(value) if value else default


@dataclass(frozen=True)
class Settings:
    firebase_project_id: str = field(
        default_factory=lambda: os.environ.get("FIREBASE_PROJECT_ID", "")
    )
    allowed_origins: list[str] = field(default_factory=lambda: _list("CROWDTRUST_ALLOWED_ORIGINS"))
    # memory (development, tests) or firestore (4.1.4); Firestore takes the project from the
    # environment.
    store: str = field(default_factory=lambda: os.environ.get("CROWDTRUST_STORE", "memory"))
    google_cloud_project: str = field(
        default_factory=lambda: os.environ.get("GOOGLE_CLOUD_PROJECT", "")
    )
    # 4.1.9: set at build time from ml/MODEL_MANIFEST.json, so every score names the weights
    # behind it; stub-0 is the skeleton's scorer.
    model_version: str = field(default_factory=lambda: _text("MODEL_VERSION", "stub-0"))
    # 4.2.5: the level of the service's own log lines (libraries log from WARNING).
    log_level: str = field(default_factory=lambda: _text("LOG_LEVEL", "INFO").upper())
    # FR-VT-3: a new account's vote weighs at most this much, for this many days.
    new_account_cap: float = field(default_factory=lambda: _float("NEW_ACCOUNT_CAP", 0.2))
    new_account_days: int = field(default_factory=lambda: _int("NEW_ACCOUNT_DAYS", 7))
    recheck_days: int = field(default_factory=lambda: _int("RECHECK_DAYS", 30))
    # 3.6: the pseudo-count k of the crowd's weight g(n) = n / (n + k), set to 40 by the crowd
    # simulator (F12, crowd/README.md).
    crowd_k: int = field(default_factory=lambda: _int("CROWD_K", 40))

    # 4.2.3, rule six: every call to a module or an external service has a cap. N for the external
    # ones
    # (oEmbed, Fact Check Tools, the model's prediction); the gate and the explanation have their
    # own.
    external_timeout_s: float = field(default_factory=lambda: _float("EXTERNAL_TIMEOUT_S", 2.0))
    gate_timeout_s: float = 0.3
    # The explanation (SHAP) within the request; past it the score goes out first and the reasons
    # fill in
    # in the background, for this long in all, before they are marked unavailable.
    explain_timeout_s: float = 1.5
    explain_fill_timeout_s: float = 10.0

    # 4.2.2: a running check's lease; after it the registration counts as expired and is taken over.
    check_lease_s: float = field(default_factory=lambda: _float("CHECK_LEASE_S", 60.0))
    # A scheduled job's lease equals the scheduler's attempt deadline (15 minutes).
    task_lease_s: float = 900.0
    # UC-09: posts rechecked per run, oldest due first; the rest wait for the next run.
    recheck_batch: int = field(default_factory=lambda: _int("RECHECK_BATCH", 200))

    # 4.2.3, table 4.9: what a 503 asks the client to wait, in seconds.
    store_retry_after_s: int = 1
    service_retry_after_s: int = 5
    # 4.2.5: maintenance mode answers every public route with 503; internal routes and /healthz go
    # on.
    maintenance_mode: bool = field(default_factory=lambda: _flag("MAINTENANCE_MODE"))
    maintenance_retry_after_s: int = 300

    # NFR-SC-5: Cloud Scheduler's OIDC token, with this service's URL as the audience, from this
    # account.
    scheduler_audience: str = field(
        default_factory=lambda: os.environ.get("SCHEDULER_AUDIENCE", "")
    )
    scheduler_service_account: str = field(
        default_factory=lambda: os.environ.get("SCHEDULER_SERVICE_ACCOUNT", "")
    )

    # 4.1.8: the key behind every post's pseudonym, post_key = HMAC-SHA256(key, post_id ‖ k_post);
    # in Secret Manager in production. Empty: a development key, so a laptop still gets stable
    # pseudonyms.
    audit_hmac_key: str = field(default_factory=lambda: os.environ.get("AUDIT_HMAC_KEY", ""))
    # UC-10: Sepolia. No RPC URL means no chain: the jobs run, nothing is sent, entries stay
    # pending.
    chain_rpc_url: str = field(default_factory=lambda: os.environ.get("CHAIN_RPC_URL", ""))
    chain_id: int = field(default_factory=lambda: _int("CHAIN_ID", 11155111))
    chain_contract_address: str = field(
        default_factory=lambda: os.environ.get("CHAIN_CONTRACT_ADDRESS", "")
    )
    chain_private_key: str = field(default_factory=lambda: os.environ.get("CHAIN_PRIVATE_KEY", ""))
    chain_explorer: str = "https://sepolia.etherscan.io/tx/"
    # Records per recordBatch transaction (table 4.7), and after how long an unmined transaction
    # is replaced by one with the same nonce and a higher fee (table 4.9).
    chain_batch_size: int = field(default_factory=lambda: _int("CHAIN_BATCH_SIZE", 100))
    chain_stuck_minutes: int = 30
    # The cap on one RPC call; the chain jobs are off the waiting path (NFR-PF-6).
    chain_timeout_s: float = 10.0
    # Table 4.10: a warning in the log when the recorder's wallet holds less than this (0.05 ETH).
    chain_low_balance_wei: int = 50_000_000_000_000_000
