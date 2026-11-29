"""Settings come from the environment in production (config/prod.env, system design 4.1.9): an
unset value keeps the design's default, a set one is read, a wrong one stops the start."""

import pytest

from backend.settings import Settings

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


@pytest.fixture
def clean(monkeypatch):
    for key in PROD_KEYS:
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
