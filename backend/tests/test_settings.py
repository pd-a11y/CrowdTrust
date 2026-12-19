"""Settings come from the environment in production (config/prod.env, system design 4.1.9): an
unset value keeps the design's default, a set one is read, a wrong one stops the start."""

from datetime import UTC, datetime, timedelta

import pytest

from backend.adapters.store import CheckRecord
from backend.main import admin_service, default_store
from backend.settings import Settings
from backend.times import stamp

from .test_robustness import BUSES, FAST, FakeReader, make

PROD_KEYS = (
    "MODEL_VERSION",
    "LOG_LEVEL",
    "NEW_ACCOUNT_CAP",
    "RECHECK_DAYS",
    "CROWD_K",
    "EXTERNAL_TIMEOUT_S",
    "CHECK_LEASE_S",
    "RECHECK_BATCH",
    "CHAIN_ID",
    "CHAIN_BATCH_SIZE",
    "CHAIN_CONFIRMATIONS",
    "CHAIN_RECEIPT_WAIT_S",
    "CHAIN_LOW_BALANCE_DAYS",
    "CHECKS_PER_MINUTE",
    "CHECKS_PER_DAY",
    "VOTES_PER_MINUTE",
    "VOTES_PER_DAY",
    "REPORTS_PER_MINUTE",
    "REPORTS_PER_DAY",
    "FEEDBACK_PER_MINUTE",
    "REPORT_MIN_VOTES",
    "REPORT_NEW_SHARE",
    "REPORT_CONCENTRATION",
    "REPORT_SURGE",
    "REPORT_SAME_EMAIL",
)


# The other variables Settings reads, so that a developer's environment cannot leak into the
# defaults below.
OTHER_KEYS = (
    "PARAMS_VERSION",
    "STUDY",
    "PRIVACY_NOTICE_VERSION",
    "RECHECK_MAX_SECONDS",
    "MAINTENANCE_MODE",
    "SERVICE_ROLE",
    "CROWDTRUST_STORE",
    "GOOGLE_CLOUD_PROJECT",
    "PUBLIC_TIMEOUT_S",
    "STAGE_READING_S",
    "STAGE_CHECKING_CLAIM_S",
    "STAGE_FINDING_FACT_CHECKS_S",
    "FIRESTORE_DATABASE",
)


@pytest.fixture
def clean(monkeypatch):
    for key in PROD_KEYS + OTHER_KEYS:
        monkeypatch.delenv(key, raising=False)
    return monkeypatch


def test_the_defaults_are_chapter_fours(clean):
    s = Settings()
    assert (s.model_version, s.log_level) == ("stub-0", "INFO")
    assert (s.new_account_cap, s.recheck_days, s.crowd_k) == (0.2, 30, 40)
    assert (s.external_timeout_s, s.check_lease_s, s.recheck_batch) == (2.0, 60.0, 200)
    assert (s.chain_id, s.chain_batch_size) == (11155111, 100)
    # C.3: two confirmations; 4.2.3: a chain run waits three minutes for them, asking every 5 s.
    assert (s.chain_confirmations, s.chain_receipt_wait_s, s.chain_receipt_poll_s) == (2, 180, 5)
    # Table 4.10: the wallet warns below 0.05 ETH or under 14 days at the last 7 days' spending.
    assert (s.chain_low_balance_wei, s.chain_low_balance_days) == (5 * 10**16, 14)


def test_the_rate_limits_are_settings_with_the_designs_defaults(clean):
    """4.1.7, C.2: the seven limits, each from its own variable."""
    s = Settings()
    assert (s.checks_per_minute, s.checks_per_day) == (30, 1000)
    assert (s.votes_per_minute, s.votes_per_day) == (10, 100)
    assert (s.reports_per_minute, s.reports_per_day, s.feedback_per_minute) == (10, 100, 10)
    for key, value in zip(PROD_KEYS[-12:-5], range(1, 8), strict=True):
        clean.setenv(key, str(value))
    s = Settings()
    limits = (s.checks_per_minute, s.checks_per_day, s.votes_per_minute, s.votes_per_day)
    assert limits + (s.reports_per_minute, s.reports_per_day, s.feedback_per_minute) == tuple(
        range(1, 8)
    )


def test_the_daily_reports_thresholds_are_settings_with_provisional_defaults(clean):
    """4.1.7, C.2: the design gives no numbers for the report of suspicious votes."""
    s = Settings()
    assert (s.report_min_votes, s.report_new_share, s.report_concentration) == (5, 0.8, 0.9)
    assert (s.report_surge, s.report_same_email) == (3.0, 2)
    for key, value in zip(PROD_KEYS[-5:], ("8", "0.7", "0.95", "4", "3"), strict=True):
        clean.setenv(key, value)
    s = Settings()
    assert (s.report_min_votes, s.report_new_share, s.report_concentration) == (8, 0.7, 0.95)
    assert (s.report_surge, s.report_same_email) == (4.0, 3)


def test_the_environment_overrides_them(clean):
    clean.setenv("MODEL_VERSION", "qtrust-2026.11")
    clean.setenv("LOG_LEVEL", "debug")
    clean.setenv("NEW_ACCOUNT_CAP", "0.5")
    clean.setenv("RECHECK_DAYS", "45")
    clean.setenv("CROWD_K", "10")
    clean.setenv("EXTERNAL_TIMEOUT_S", "3.5")
    clean.setenv("CHAIN_ID", "1")
    clean.setenv("CHAIN_CONFIRMATIONS", "3")
    clean.setenv("CHAIN_RECEIPT_WAIT_S", "60")
    clean.setenv("CHAIN_LOW_BALANCE_DAYS", "21")
    s = Settings()
    assert (s.model_version, s.log_level) == ("qtrust-2026.11", "DEBUG")
    assert (s.new_account_cap, s.recheck_days, s.crowd_k) == (0.5, 45, 10)
    assert (s.external_timeout_s, s.chain_id) == (3.5, 1)
    assert (s.chain_confirmations, s.chain_receipt_wait_s) == (3, 60.0)
    assert s.chain_low_balance_days == 21


def test_an_empty_value_is_the_default_and_a_wrong_one_stops_the_start(clean):
    clean.setenv("RECHECK_DAYS", "")
    assert Settings().recheck_days == 30
    clean.setenv("RECHECK_DAYS", "soon")
    with pytest.raises(ValueError):
        Settings()


def test_keyword_overrides_still_win(clean):
    clean.setenv("RECHECK_DAYS", "45")
    assert Settings(recheck_days=3).recheck_days == 3


# ------------------------------------------------------------------ the settings of C.4


def test_t_the_step_times_and_the_database_have_the_designs_defaults(clean):
    """4.2.1: T = 15 s; 4.1.3: the typical step times of figure 4.11; C.4: the default database."""
    s = Settings()
    assert s.public_timeout_s == 15.0
    assert (s.stage_reading_s, s.stage_checking_claim_s, s.stage_finding_fact_checks_s) == (
        0.74,
        0.3,
        0.4,
    )
    assert s.firestore_database == "(default)"


def test_the_environment_sets_t_the_step_times_and_the_database(clean):
    clean.setenv("PUBLIC_TIMEOUT_S", "20")
    clean.setenv("STAGE_READING_S", "1.5")
    clean.setenv("STAGE_CHECKING_CLAIM_S", "0.5")
    clean.setenv("STAGE_FINDING_FACT_CHECKS_S", "2")
    clean.setenv("FIRESTORE_DATABASE", "load-test")
    s = Settings()
    assert s.public_timeout_s == 20.0
    assert (s.stage_reading_s, s.stage_checking_claim_s, s.stage_finding_fact_checks_s) == (
        1.5,
        0.5,
        2.0,
    )
    assert s.firestore_database == "load-test"
    clean.setenv("PUBLIC_TIMEOUT_S", "fifteen")
    with pytest.raises(ValueError):
        Settings()


def limits_of_fast() -> dict:
    """FAST's limits as keywords, so the rest of a Settings comes from the environment."""
    return {
        "firebase_project_id": FAST.firebase_project_id,
        "external_timeout_s": FAST.external_timeout_s,
        "gate_timeout_s": FAST.gate_timeout_s,
        "check_lease_s": FAST.check_lease_s,
        "task_lease_s": FAST.task_lease_s,
    }


def test_a_check_ends_at_the_configured_t(clean):
    """4.2.1: with T set to 0.2 s, under the reader's own limit N, the check of a link whose reader
    hangs ends with T's 503; with the default T it would end at N with 422 unavailable."""
    clean.setenv("PUBLIC_TIMEOUT_S", "0.2")
    client, _ = make(Settings(**limits_of_fast()), reader=FakeReader("hang"))
    late = client.post("/checks", json={"url": BUSES})
    # The answer names the limit that ended the check, so the request is not timed: the store's
    # work before the read counts against T too, and a slow store would stretch any window.
    assert late.status_code == 503 and late.json()["code"] == "service_unavailable"
    assert late.json()["message"] == "The check ran out of time."


def test_the_progress_follows_the_configured_step_times(clean):
    """4.1.3, B.3: the stage of a running check comes from the time since it started and the
    step times the environment gives: 2 s reading, 1 s checking the claim, 1 s finding
    fact-checks, then scoring."""
    clean.setenv("STAGE_READING_S", "2")
    clean.setenv("STAGE_CHECKING_CLAIM_S", "1")
    clean.setenv("STAGE_FINDING_FACT_CHECKS_S", "1")
    client, _ = make(Settings(**limits_of_fast()))
    checks = client.app.state.service.checks
    started = datetime(2026, 11, 7, 10, 0, 0, tzinfo=UTC)
    check = CheckRecord("c1", "x:1", "running", stamp(started), stamp(started))
    stages = [checks.stage(check, started + timedelta(seconds=s)) for s in (1.5, 2.5, 3.5, 4.5)]
    # With the default times (0.74, 0.3, 0.4) 1.5 s would already be scoring.
    assert stages == ["reading", "checking_claim", "finding_fact_checks", "scoring"]


class RecordingClient:
    """Stands in for google.cloud.firestore.Client: it keeps the arguments it was built with."""

    built: list[dict] = []

    def __init__(self, **arguments):
        RecordingClient.built.append(arguments)


@pytest.fixture
def recorded(clean):
    from google.cloud import firestore

    RecordingClient.built = []
    clean.setattr(firestore, "Client", RecordingClient)
    clean.setenv("CROWDTRUST_STORE", "firestore")
    clean.setenv("GOOGLE_CLOUD_PROJECT", "demo-crowdtrust")
    return RecordingClient.built


def test_the_store_is_built_on_the_default_database_unless_one_is_named(recorded, clean):
    """C.4, 4.3.4: the service's store and an administrator's script both use the database the
    environment names; unset, the project's default database."""
    default_store(Settings())
    assert recorded[-1] == {"project": "demo-crowdtrust", "database": "(default)"}
    clean.setenv("FIRESTORE_DATABASE", "load-test")
    default_store(Settings())
    assert recorded[-1] == {"project": "demo-crowdtrust", "database": "load-test"}
    admin_service(Settings())
    assert recorded[-1] == {"project": "demo-crowdtrust", "database": "load-test"}
