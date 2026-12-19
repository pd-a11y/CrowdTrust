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


# C.2, figure 4.2: one image, two Cloud Run services. The deployment gives each its role; unset is
# one process with every route, which is what a laptop and the tests run.
SERVICE_ROLES = ("public", "internal", "all")


@dataclass(frozen=True)
class Settings:
    # public: the public routes (crowdtrust-api); internal: the three routes Cloud Scheduler calls
    # (crowdtrust-jobs); all: both. The other side's paths answer 404 (4.1.7).
    service_role: str = field(default_factory=lambda: _text("SERVICE_ROLE", "all"))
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
    # C.4, 4.3.4: the Firestore database's id. Production uses the project's default database; a
    # load-test revision points at a named test database, and a restore writes into a database
    # with another id (4.2.5).
    firestore_database: str = field(
        default_factory=lambda: _text("FIRESTORE_DATABASE", "(default)")
    )
    # 4.1.9: set at build time from ml/MODEL_MANIFEST.json, so every score names the weights
    # behind it; stub-0 is the skeleton's scorer.
    model_version: str = field(default_factory=lambda: _text("MODEL_VERSION", "stub-0"))
    # B.1: the set of scoring parameters in force (the pseudo-count k, the new-account cap, the
    # rating tables), stamped on every score beside model_version, and every history entry a
    # re-blend writes keeps the version then in force (4.1.4.7); changed by hand whenever one of
    # them changes.
    params_version: str = field(default_factory=lambda: _text("PARAMS_VERSION", "params-0"))
    # 4.1.6, C-8: the study switch. Only while it is on are the answers to "Was this explanation
    # helpful?" stored, and only for a participant (FR-CL-7); it is turned on after ethics approval.
    study: bool = field(default_factory=lambda: _flag("STUDY"))
    # 4.1.7: the version of the privacy notice the clients show (14b). An account agrees to it
    # through POST /me/consent, and a vote needs the agreement to this version. When the notice
    # changes, raise it together with the clients that carry the new notice in their
    # NOTICE_VERSION: a server ahead of the clients refuses every vote of their readers, and
    # their agreement too, until they update; a server behind them refuses their agreement to
    # the new notice, so they cannot vote until it is raised.
    privacy_notice_version: str = field(
        default_factory=lambda: _text("PRIVACY_NOTICE_VERSION", "1")
    )
    # 4.2.5: the level of the service's own log lines (libraries log from WARNING).
    log_level: str = field(default_factory=lambda: _text("LOG_LEVEL", "INFO").upper())
    # FR-VT-3, C.2: the new-account vote cap. A vote weighs at most this much times one more than
    # the number of the account's votes a fact-check settled as matched; the rule is the crowd
    # module's (Crowd.vote_weight), and so is who is new (no vote of the account settled yet).
    new_account_cap: float = field(default_factory=lambda: _float("NEW_ACCOUNT_CAP", 0.2))
    # 4.1.7, C.2: the daily report of suspicious votes lists a post when at least
    # `report_min_votes` votes were cast on it that day and the share of them from new accounts,
    # their concentration on one side and their surge over the post's earlier daily rate each
    # reach their threshold; or when `report_same_email` of the day's voters share a normalised
    # email. The design gives no numbers: these are provisional, to be set by the team.
    report_min_votes: int = field(default_factory=lambda: _int("REPORT_MIN_VOTES", 5))
    report_new_share: float = field(default_factory=lambda: _float("REPORT_NEW_SHARE", 0.8))
    report_concentration: float = field(default_factory=lambda: _float("REPORT_CONCENTRATION", 0.9))
    report_surge: float = field(default_factory=lambda: _float("REPORT_SURGE", 3.0))
    report_same_email: int = field(default_factory=lambda: _int("REPORT_SAME_EMAIL", 2))
    recheck_days: int = field(default_factory=lambda: _int("RECHECK_DAYS", 30))
    # 3.6: the pseudo-count k of the crowd's weight g(n) = n / (n + k), set to 40 by the crowd
    # simulator (F12, crowd/README.md).
    crowd_k: int = field(default_factory=lambda: _int("CROWD_K", 40))

    # 4.1.7, C.2: the rate limits, counted in the store per key over the clock minute and the
    # Malaysian day. Checks and the word-level explanation share a key per IP, with the daily limit
    # D, over which the answer is 503; votes per account; reports per IP; feedback per account,
    # by the minute only. The user test shares one address, so they change without a build.
    checks_per_minute: int = field(default_factory=lambda: _int("CHECKS_PER_MINUTE", 30))
    checks_per_day: int = field(default_factory=lambda: _int("CHECKS_PER_DAY", 1000))
    votes_per_minute: int = field(default_factory=lambda: _int("VOTES_PER_MINUTE", 10))
    votes_per_day: int = field(default_factory=lambda: _int("VOTES_PER_DAY", 100))
    reports_per_minute: int = field(default_factory=lambda: _int("REPORTS_PER_MINUTE", 10))
    reports_per_day: int = field(default_factory=lambda: _int("REPORTS_PER_DAY", 100))
    feedback_per_minute: int = field(default_factory=lambda: _int("FEEDBACK_PER_MINUTE", 10))

    # 4.2.3, rule six: every call to a module or an external service has a cap. N for the external
    # ones (oEmbed, Fact Check Tools, the model's prediction, which brings its reasons with it);
    # the gate has its own.
    external_timeout_s: float = field(default_factory=lambda: _float("EXTERNAL_TIMEOUT_S", 2.0))
    # Table 4.9: the gate's limit is 1.0 s; its 0.3 s is the budget of figure 4.11, not the cap.
    gate_timeout_s: float = 1.0
    # 4.2.1: the end-to-end limit T of a public route: POST /checks ends with 503 once it passes,
    # leaving the registration to its lease; the word-level explanation keeps to it too (B.6,
    # B.11). C.4 lists it among the settings.
    public_timeout_s: float = field(default_factory=lambda: _float("PUBLIC_TIMEOUT_S", 15.0))

    # 4.2.2: a running check's lease; after it the registration counts as expired and is taken over.
    check_lease_s: float = field(default_factory=lambda: _float("CHECK_LEASE_S", 60.0))
    # 4.1.3, B.3: the typical time of the steps a poller sees. Nothing is written while a check
    # runs, so its stage is worked out from its start and these. Figure 4.11 and 4.2.1: reading is
    # one oEmbed call, 0.74 s; checking the claim is the gate, which has no baseline, so its
    # budget, 0.3 s; the lookup and the model run side by side, and the model's 0.4 s is the only
    # baseline of the two. The fourth step, scoring, lasts until the check closes, so it needs no
    # time of its own. All three are to be measured, and C.4 lists them among the settings, so a
    # measured value goes into config/prod.env without a build.
    stage_reading_s: float = field(default_factory=lambda: _float("STAGE_READING_S", 0.74))
    stage_checking_claim_s: float = field(
        default_factory=lambda: _float("STAGE_CHECKING_CLAIM_S", 0.3)
    )
    stage_finding_fact_checks_s: float = field(
        default_factory=lambda: _float("STAGE_FINDING_FACT_CHECKS_S", 0.4)
    )
    # A scheduled job's lease equals the scheduler's attempt deadline (15 minutes).
    task_lease_s: float = 900.0
    # UC-09: posts rechecked per run, oldest due first; the rest wait for the next run.
    recheck_batch: int = field(default_factory=lambda: _int("RECHECK_BATCH", 200))
    # 4.2.3: a recheck run takes no new post once this long has passed since it started (10
    # minutes); the rest wait for the next run, as the posts over K do.
    recheck_max_seconds: int = field(default_factory=lambda: _int("RECHECK_MAX_SECONDS", 600))

    # Table 4.9: the limit on one Firestore operation; past it the operation is StoreUnavailable.
    store_timeout_s: float = 5.0

    # 4.2.3, table 4.9: what a 503 asks the client to wait, in seconds.
    store_retry_after_s: int = 1
    service_retry_after_s: int = 5
    # 4.2.5: maintenance mode answers every public and internal route with 503 (the three jobs are
    # paused with it, infra/maintenance.sh); only /health and CORS preflights go on.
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

    # UC-10: Sepolia; the RPC URL and the signing key are Keys (adapters/keys.py). No RPC URL
    # means no chain: the jobs run, nothing is sent, entries stay pending.
    chain_id: int = field(default_factory=lambda: _int("CHAIN_ID", 11155111))
    chain_contract_address: str = field(
        default_factory=lambda: os.environ.get("CHAIN_CONTRACT_ADDRESS", "")
    )
    chain_explorer: str = "https://sepolia.etherscan.io/tx/"
    # Records per recordBatch transaction (table 4.7), and after how long an unmined transaction
    # is replaced by one with the same nonce and a higher fee (table 4.9).
    chain_batch_size: int = field(default_factory=lambda: _int("CHAIN_BATCH_SIZE", 100))
    chain_stuck_minutes: int = 30
    # C.3: an entry is on_chain once its transaction has this many confirmations (the block that
    # holds it counts as one). C.4 lists the setting: two confirmations.
    chain_confirmations: int = field(default_factory=lambda: _int("CHAIN_CONFIRMATIONS", 2))
    # 4.2.3, C.7: a chain run waits this long for its transaction's receipt and confirmations,
    # asking every `chain_receipt_poll_s`; then it returns and the next run asks first.
    chain_receipt_wait_s: float = field(
        default_factory=lambda: _float("CHAIN_RECEIPT_WAIT_S", 180.0)
    )
    chain_receipt_poll_s: float = 5.0
    # The cap on one RPC call; the chain jobs are off the waiting path (NFR-PF-6).
    chain_timeout_s: float = 10.0
    # Table 4.10: a warning in the log when the recorder's wallet holds less than this (0.05 ETH),
    # or less than this many days at the last seven days' spending.
    chain_low_balance_wei: int = 50_000_000_000_000_000
    chain_low_balance_days: int = field(default_factory=lambda: _int("CHAIN_LOW_BALANCE_DAYS", 14))

    def __post_init__(self):
        if self.service_role not in SERVICE_ROLES:
            raise ValueError(
                f"SERVICE_ROLE is {self.service_role!r}: it must be public, internal or all"
            )

    @property
    def serves_public(self) -> bool:
        """The public routes are mounted (the public service, or one process with both)."""
        return self.service_role in ("public", "all")

    @property
    def serves_internal(self) -> bool:
        """The three internal routes are mounted (the internal service, or one process with
        both)."""
        return self.service_role in ("internal", "all")
