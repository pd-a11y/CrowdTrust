"""The monitoring of system design 4.2.5, table 4.10, and table 4.11's UC-14 ("every policy of table
4.10 exists; a synthetic log line is counted by its metric"): infra/monitoring.py holds every row
of the table with the table's numbers; each log-based metric counts exactly the lines the service
really writes for its event; every policy is one the Monitoring API accepts by its documented
rules; and infra/06-monitoring.sh, run against a stand-in for gcloud, creates each resource once
and only updates it afterwards. Nothing here reaches a real project."""

import copy
import importlib.util
import io
import json
import logging
import os
import pathlib
import re
import shutil
import subprocess
import sys
from dataclasses import replace
from datetime import timedelta

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import logs  # noqa: E402
from backend.tests.test_chain import make as make_chain  # noqa: E402
from backend.tests.test_chain import run as run_chain  # noqa: E402
from backend.tests.test_chain_runs import ETH, Wallet  # noqa: E402
from backend.tests.test_daily_report import accounts, checked, daily, started, vote  # noqa: E402
from backend.tests.test_rate_limits import make as make_limited  # noqa: E402
from backend.tests.test_robustness import (  # noqa: E402
    BUSES,
    SCHED,
    STEADY,
    Clock,
    FakeFactChecks,
    FakeMachine,
    make,
)

spec = importlib.util.spec_from_file_location("infra_monitoring", ROOT / "infra" / "monitoring.py")
monitoring = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitoring)

PROD = monitoring.config.read(ROOT / "config" / "prod.env")
PUBLIC = PROD["CLOUD_RUN_SERVICE"]
JOBS = PROD["CLOUD_RUN_JOBS_SERVICE"]
# The settings of the made-up project the script is run in below (project_env).
SANDBOX_ENV = {**PROD, "GCP_PROJECT_ID": "crowdtrust-test", "GCP_PROJECT_NUMBER": "123456"}


# ------------------------------------------------------------------ the rows of table 4.10

# Each row of table 4.10, by its name, and what watches it: a policy (by its key), the budget or
# the uptime check. Named here, so a row dropped from the data fails the test.
TABLE_4_10 = {
    "5xx share": "server_errors",
    "p95 of POST /checks": "check_latency",
    "external timeouts and errors, by dependency": "external_failures",
    "degraded checks": "degraded_checks",
    "pending entries and the oldest one's age": "chain_backlog",
    "wallet balance": "chain_balance",
    "failed attempts of the scheduled jobs": "scheduler_failures",
    "recheck backlog": "recheck_backlog",
    "Firestore's daily reads and writes": "firestore_usage",
    "instances and start-up time": "instances_at_max",
    "requests the platform refused": "platform_refusals",
    "monthly cost": "budget",
    "availability": "uptime check",
    "rate_limited answers": "rate_limited",
    "posts that became check_failed": "check_failed",
    "new checks a day": "new_checks",
    "client recognition failures": "recognition_failures",
    "suspicious votes": "suspicious_votes",
}
EXTRA = {"daily_report_failed", "expired_rate_limits", "unhandled_errors"}


def watcher(row) -> str:
    return row.policy.key if row.policy is not None else row.watched_by


def test_every_row_of_table_4_10_is_watched_by_a_policy_the_budget_or_the_uptime_check():
    rows = monitoring.table_rows(PROD)
    assert {row.name: watcher(row) for row in rows} == TABLE_4_10
    assert {row.policy.key for row in monitoring.extra_rows()} == EXTRA


USER = "logging.googleapis.com/user/"
RUN = "run.googleapis.com/"
FIRESTORE = "firestore.googleapis.com/document/"
GT = "COMPARISON_GT"
# Each policy's conditions, from table 4.10: the metric, the window (s), the comparison, the
# threshold, the duration (s), and the denominator's metric for a ratio.
CONDITIONS = {
    "server_errors": [(RUN + "request_count", 300, GT, 0.01, 0, RUN + "request_count")],
    "check_latency": [(USER + "crowdtrust_check_ms", 900, GT, 10_000, 0, None)],
    "external_failures": [(USER + "crowdtrust_external_failures", 900, GT, 10, 0, None)],
    "degraded_checks": [
        (USER + "crowdtrust_degraded_checks", 3600, GT, 0.2, 0, USER + "crowdtrust_checks")
    ],
    "chain_backlog": [(USER + "crowdtrust_chain_backlog_old", 1200, GT, 0, 0, None)],
    "chain_balance": [(USER + "crowdtrust_chain_balance_low", 1200, GT, 0, 0, None)],
    "scheduler_failures": [(USER + "crowdtrust_scheduler_failed_attempts", 3600, GT, 3, 0, None)],
    "recheck_backlog": [(USER + "crowdtrust_recheck_backlog", 9000, GT, 0, 0, None)],
    "firestore_usage": [
        (FIRESTORE + "read_ops_count", 86_400, GT, 40_000, 0, None),
        (FIRESTORE + "write_ops_count", 86_400, GT, 16_000, 0, None),
        (FIRESTORE + "delete_ops_count", 86_400, GT, 16_000, 0, None),
    ],
    # At the maximum of 3 for 10 minutes: above 2, held 600 s.
    "instances_at_max": [(RUN + "container/instance_count", 60, GT, 2, 600, None)],
    "platform_refusals": [(USER + "crowdtrust_platform_refusals", 300, GT, 0, 0, None)],
    "rate_limited": [(USER + "crowdtrust_rate_limited", 300, GT, 0, 0, None)],
    "check_failed": [(USER + "crowdtrust_check_failed", 3600, GT, 0, 0, None)],
    "new_checks": [(USER + "crowdtrust_new_checks", 86_400, GT, 80, 0, None)],
    "recognition_failures": [
        (USER + "crowdtrust_recognition_reports", 3600, GT, 5, 0, None),
        (USER + "crowdtrust_recognition_bursts", 3600, GT, 0, 0, None),
    ],
    "suspicious_votes": [(USER + "crowdtrust_suspicious_votes", 300, GT, 0, 0, None)],
    "daily_report_failed": [(USER + "crowdtrust_daily_report_failed", 300, GT, 0, 0, None)],
    "expired_rate_limits": [(USER + "crowdtrust_expired_rate_limits", 300, GT, 0, 0, None)],
    "unhandled_errors": [(USER + "crowdtrust_unhandled_errors", 300, GT, 0, 0, None)],
    # Two failures in a row of a check every 5 minutes: two periods, 600 s. The window of 1200 s
    # is the one of Google's sample policy for an uptime check.
    "availability": [
        ("monitoring.googleapis.com/uptime_check/check_passed", 1200, GT, 1, 600, None)
    ],
}
CLOUD_RUN, SUM = "cloud_run_revision", "REDUCE_SUM"
BY_SERVICE = ["resource.label.service_name"]
# A count of log lines: the sum, over the window, of every series of the metric.
COUNT = (CLOUD_RUN, "ALIGN_DELTA", SUM, [])
# How each condition makes one number of its series: the resource type its filter names, the
# aligner over the window, the reducer across the series, and the labels it keeps apart.
AGGREGATIONS = {
    "server_errors": [(CLOUD_RUN, "ALIGN_DELTA", SUM, BY_SERVICE)],
    "check_latency": [(CLOUD_RUN, "ALIGN_PERCENTILE_95", "REDUCE_MAX", [])],
    # A count for each dependency.
    "external_failures": [(CLOUD_RUN, "ALIGN_DELTA", SUM, ["metric.label.dependency"])],
    "degraded_checks": [COUNT],
    "chain_backlog": [COUNT],
    "chain_balance": [COUNT],
    # A count for each scheduled job.
    "scheduler_failures": [("cloud_scheduler_job", "ALIGN_DELTA", SUM, ["metric.label.job"])],
    "recheck_backlog": [COUNT],
    # A count for each database, on the resource type that tells the databases apart: the service
    # is on a named one once a database was restored, and the allowance is one database's.
    "firestore_usage": [
        ("firestore.googleapis.com/Database", "ALIGN_DELTA", SUM, ["resource.label.database_id"])
    ]
    * 3,
    # The instances of every revision and state of the service, at their highest in the minute.
    "instances_at_max": [(CLOUD_RUN, "ALIGN_MAX", SUM, BY_SERVICE)],
    "platform_refusals": [COUNT],
    "rate_limited": [COUNT],
    "check_failed": [COUNT],
    "new_checks": [COUNT],
    "recognition_failures": [COUNT, COUNT],
    "suspicious_votes": [COUNT],
    "daily_report_failed": [COUNT],
    "expired_rate_limits": [COUNT],
    "unhandled_errors": [COUNT],
    # Google's sample policy: each checker location's latest result, the failures counted.
    "availability": [
        ("uptime_url", "ALIGN_NEXT_OLDER", "REDUCE_COUNT_FALSE", ["resource.label.*"])
    ],
}


def metric_of(filter_text: str) -> str:
    return re.match(r'metric\.type="([^"]+)"', filter_text).group(1)


def summary(condition: dict) -> tuple:
    threshold = condition["conditionThreshold"]
    denominator = threshold.get("denominatorFilter")
    return (
        metric_of(threshold["filter"]),
        int(threshold["aggregations"][0]["alignmentPeriod"].removesuffix("s")),
        threshold["comparison"],
        threshold["thresholdValue"],
        int(threshold["duration"].removesuffix("s")),
        None if denominator is None else metric_of(denominator),
    )


def every_policy(values=PROD) -> dict:
    """Every policy's JSON by key, the availability policy with a stand-in check id."""
    found = {
        key: monitoring.policy_json(policy, [])
        for key, policy in monitoring.policies(values).items()
    }
    found["availability"] = monitoring.policy_json(monitoring.uptime_policy("check-1"), [])
    return found


@pytest.mark.parametrize("key", sorted(CONDITIONS))
def test_each_policys_window_threshold_and_comparison_are_the_tables(key):
    policy = every_policy()[key]
    assert [summary(condition) for condition in policy["conditions"]] == CONDITIONS[key]
    assert policy["combiner"] == "OR"


@pytest.mark.parametrize(
    "key, schedule, form, unit",
    [
        ("chain_backlog", "SCHEDULE_CHAIN_BATCH", r"\*/(\d+) \* \* \* \*", 60),
        ("chain_balance", "SCHEDULE_CHAIN_BATCH", r"\*/(\d+) \* \* \* \*", 60),
        ("recheck_backlog", "SCHEDULE_RECHECK", r"0 \*/(\d+) \* \* \*", 3600),
    ],
)
def test_an_alert_on_a_jobs_line_lasts_from_one_run_to_the_next(key, schedule, form, unit):
    """With a window shorter than the time between two runs the incident closes after each run
    and opens again, with a mail, at the next; with one of two runs or more it stays open for a
    run that found nothing."""
    every = int(re.fullmatch(form, PROD[schedule]).group(1)) * unit
    (condition,) = every_policy()[key]["conditions"]
    (aggregated,) = condition["conditionThreshold"]["aggregations"]
    assert every < int(aggregated["alignmentPeriod"].removesuffix("s")) < 2 * every


def aggregation(condition: dict) -> tuple:
    """The resource type of a condition's filter and the one aggregation of its series."""
    threshold = condition["conditionThreshold"]
    (only,) = threshold["aggregations"]
    resource = re.search(r'resource\.type="([^"]+)"', threshold["filter"]).group(1)
    return (
        resource,
        only["perSeriesAligner"],
        only["crossSeriesReducer"],
        only.get("groupByFields", []),
    )


@pytest.mark.parametrize("key", sorted(AGGREGATIONS))
def test_each_condition_aggregates_its_series_as_the_row_means(key):
    """The same threshold over another aligner, reducer or grouping is another alert: a mean in
    place of a sum, or the dependencies added together, would pass every other test."""
    policy = every_policy()[key]
    assert [aggregation(condition) for condition in policy["conditions"]] == AGGREGATIONS[key]


def test_there_is_no_policy_the_test_does_not_know():
    assert set(every_policy()) == set(CONDITIONS) == set(AGGREGATIONS)


@pytest.mark.parametrize("given", [{}, {"check-id": ""}])
def test_the_availability_policy_is_not_made_without_the_checks_id(given):
    """Its filter names the uptime check by its id: with none it would watch nothing."""
    with pytest.raises(ValueError, match="check-id"):
        monitoring.policy_command(PROD, "availability", given)


def test_only_the_two_user_test_rows_are_created_off():
    """Table 4.10 limits availability and rate_limited to the user test."""
    off = {key for key, policy in every_policy().items() if policy["enabled"] is False}
    assert off == {"availability", "rate_limited"}
    shown = io.StringIO()
    monitoring.run(["user-test"], PROD, shown)
    assert [line.split()[0] for line in shown.getvalue().splitlines()] == [
        "rate_limited",
        "availability",
    ]


def test_the_5xx_share_and_the_instances_are_the_public_services():
    policies = every_policy()
    errors = policies["server_errors"]["conditions"][0]["conditionThreshold"]
    service = f'resource.label.service_name="{PUBLIC}"'
    assert service in errors["filter"] and 'response_code_class="5xx"' in errors["filter"]
    assert service in errors["denominatorFilter"] and "5xx" not in errors["denominatorFilter"]
    instances = policies["instances_at_max"]["conditions"][0]["conditionThreshold"]
    assert service in instances["filter"]


def test_a_policys_documentation_names_a_section_of_the_runbook_that_exists():
    runbook = (ROOT / "docs" / "runbook.md").read_text(encoding="utf-8")
    sections = set(re.findall(r"^## (\d+)\. ", runbook, re.MULTILINE))
    for key, policy in every_policy().items():
        named = re.findall(r"docs/runbook\.md, section (\d+)", policy["documentation"]["content"])
        assert named and set(named) <= sections, key


def test_the_budget_has_the_tables_four_thresholds():
    assert monitoring.budget_args() == [
        "--threshold-rule=percent=0.5,basis=current-spend",
        "--threshold-rule=percent=0.9,basis=current-spend",
        "--threshold-rule=percent=1.0,basis=current-spend",
        "--threshold-rule=percent=1.0,basis=forecasted-spend",
    ]


def listed_budget(*projects: str, display_name: str = "CrowdTrust: monthly cost") -> dict:
    """A budget as the list of an account's budgets shows it, with the projects its filter names;
    with none, a budget of the whole account."""
    budget = {"name": "billingAccounts/an-account/budgets/a-budget", "displayName": display_name}
    if projects:
        budget["budgetFilter"] = {"projects": [f"projects/{project}" for project in projects]}
    return budget


# The project is SANDBOX_ENV's: its id, its number, and both among other projects.
@pytest.mark.parametrize(
    "projects", [["crowdtrust-test"], ["123456"], ["another-project", "123456"]]
)
def test_a_budget_of_the_name_that_names_this_project_is_its_budget(projects):
    """By the project's id or by its number: the API may give back either."""
    budget = listed_budget(*projects)
    assert monitoring.project_budgets([budget], SANDBOX_ENV) == [budget["name"]]


@pytest.mark.parametrize(
    "budget",
    [
        listed_budget("a-throwaway-project"),
        # An id that only begins as this project's does.
        listed_budget("crowdtrust-test-rehearsal"),
        listed_budget("1234567"),
        listed_budget(),
        listed_budget("crowdtrust-test", display_name="Another budget"),
    ],
)
def test_a_budget_of_another_project_or_another_name_is_not_this_projects(budget):
    """The display name is the same in every project, and one billing account can pay for a
    throwaway project too: its budget must not pass for this project's."""
    assert monitoring.project_budgets([budget], SANDBOX_ENV) == []


def test_budgets_that_are_no_list_are_refused():
    with pytest.raises(ValueError, match="not a JSON list"):
        monitoring.project_budgets({"budgets": []}, SANDBOX_ENV)


def test_the_uptime_check_gets_health_on_the_public_service_every_five_minutes():
    """Every flag, since a flag left out takes gcloud's default: HTTP, the path /, every minute,
    60 seconds to answer, no check of the certificate."""
    host = f"{PUBLIC}-123456.{PROD['GCP_REGION']}.run.app"
    assert monitoring.uptime_args(SANDBOX_ENV) == [
        "--resource-type=uptime-url",
        f"--resource-labels=host={host},project_id=crowdtrust-test",
        "--protocol=https",
        "--path=/health",
        "--request-method=get",
        "--period=5",
        "--timeout=10",
        "--status-classes=2xx",
        "--validate-ssl=true",
    ]


FAKE_GCLOUD = ROOT / "tests" / "deploy" / "fake_gcloud.py"


def create_uptime_check(tmp_path, args: list[str]) -> subprocess.CompletedProcess:
    """`monitoring uptime create` with these flags and --quiet, as the script gives them, against
    the stand-in for gcloud on an empty project."""
    state, calls = tmp_path / "state.json", tmp_path / "calls.log"
    state.write_text(json.dumps(EMPTY), encoding="utf-8")
    command = ["monitoring", "uptime", "create", "CrowdTrust: GET /health", *args, "--quiet"]
    return subprocess.run(
        [sys.executable, str(FAKE_GCLOUD), str(state), str(calls), *command],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_every_flag_of_the_uptime_check_carries_its_value(tmp_path):
    """gcloud stops at a flag that takes a value and is given none, as --validate-ssl is in the
    help text: --validate-ssl=VALIDATE_SSL. The stand-in refuses such a flag as gcloud does, so a
    bare one fails here and in the script's runs below, as it would on the real project."""
    made = create_uptime_check(tmp_path, monitoring.uptime_args(SANDBOX_ENV))
    assert made.returncode == 0, made.stderr
    bare = [arg.split("=", 1)[0] for arg in monitoring.uptime_args(SANDBOX_ENV)]
    for flag in bare:
        refused = create_uptime_check(tmp_path, [flag])
        assert refused.returncode == 2, flag
        assert f"argument {flag}: expected one argument" in refused.stderr


# ------------------------------------------------------------------ the settings of prod.env


def env_copy(tmp_path, **changes) -> pathlib.Path:
    """config/prod.env with some settings changed."""
    text = (ROOT / "config" / "prod.env").read_text(encoding="utf-8")
    for key, value in changes.items():
        text = re.sub(rf"(?m)^{key}=.*$", f"{key}={value}", text)
    path = tmp_path / "other.env"
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def test_k_the_maximum_and_the_service_names_follow_the_env_file(tmp_path, monkeypatch, capsys):
    path = env_copy(
        tmp_path,
        RECHECK_BATCH="7",
        CLOUD_RUN_MAX_INSTANCES="5",
        CLOUD_RUN_SERVICE="other-api",
        CLOUD_RUN_JOBS_SERVICE="other-jobs",
    )
    monkeypatch.setenv("CROWDTRUST_ENV_FILE", str(path))
    assert monitoring.main(["metric", "crowdtrust_recheck_backlog"]) == 0
    backlog = json.loads(capsys.readouterr().out)["filter"]
    assert "jsonPayload.due_left>7" in backlog
    assert 'resource.labels.service_name="other-jobs"' in backlog
    values = monitoring.settings()
    instances = every_policy(values)["instances_at_max"]["conditions"][0]["conditionThreshold"]
    assert instances["thresholdValue"] == 4
    assert 'service_name="other-api"' in instances["filter"]
    checks = monitoring.log_metrics(values)["crowdtrust_checks"].filter
    assert 'resource.labels.service_name="other-api"' in checks


def test_the_numbers_of_prod_env_are_the_ones_in_force():
    backlog = monitoring.log_metrics(PROD)["crowdtrust_recheck_backlog"].filter
    assert f"jsonPayload.due_left>{PROD['RECHECK_BATCH']}" in backlog
    instances = every_policy()["instances_at_max"]["conditions"][0]["conditionThreshold"]
    assert instances["thresholdValue"] == int(PROD["CLOUD_RUN_MAX_INSTANCES"]) - 1


# ------------------------------------------------------------------ the metrics, against real lines

# K in the runs below: one post a run, so three posts due leave two.
K = 1


class Missing:
    """A field the entry does not have."""


def field(entry: dict, path: str):
    value = entry
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return Missing
        value = value[part]
    return value


CLAUSE = re.compile(r"(?P<path>[A-Za-z_][A-Za-z0-9_.]*)(?P<op>[=>])(?P<value>.+)")


def holds(clause: str, entry: dict) -> bool:
    """One comparison of the logging query language: a field equal to a string, a boolean or a
    number, or a number field greater than a number. A missing field matches nothing."""
    parsed = CLAUSE.fullmatch(clause)
    assert parsed, f"not a simple comparison: {clause}"
    value = field(entry, parsed["path"])
    expected = json.loads(parsed["value"])
    if value is Missing:
        return False
    if parsed["op"] == "=":
        return type(value) is type(expected) and value == expected
    numeric = isinstance(value, int | float) and not isinstance(value, bool)
    return numeric and value > expected


def counted(metric, entry: dict) -> bool:
    return all(holds(clause, entry) for clause in metric.clauses)


def entry(service: str, line: dict) -> dict:
    """The log entry Cloud Logging makes of a JSON line on a Cloud Run service's stdout: the line's
    fields in jsonPayload, its severity lifted out."""
    payload = {key: value for key, value in line.items() if key != "severity"}
    return {
        "resource": {"type": "cloud_run_revision", "labels": {"service_name": service}},
        "jsonPayload": payload,
    }


class Captured:
    """The JSON lines the service writes to stdout while the block runs (backend/logs.py)."""

    def __enter__(self):
        self.stream = io.StringIO()
        self.handler = logs.JsonLines(self.stream)
        self.logger = logging.getLogger(logs.LOGGER)
        self.level = self.logger.level
        self.logger.addHandler(self.handler)
        self.logger.setLevel(logging.INFO)
        return self

    def __exit__(self, *exc):
        self.logger.removeHandler(self.handler)
        self.logger.setLevel(self.level)

    def lines(self) -> list[dict]:
        return [json.loads(line) for line in self.stream.getvalue().splitlines()]


HEADER = "X-Client-Recognition-Failures"


def public_routes() -> None:
    """The public service's events, each caused as a client would cause it."""
    # SMALL allows three checks a minute: the fourth is rate_limited.
    client = make_limited()
    for _ in range(4):
        client.post(
            "/checks", json={"text": "A claim."}, headers={"X-Forwarded-For": "203.0.113.9"}
        )
    # A lookup that fails: external_failure, degraded_check, a new check; then one from the store.
    client, _ = make(fact_checks=FakeFactChecks("error"))
    client.post("/checks", json={"url": BUSES})
    client.post("/checks", json={"url": BUSES})
    # A model that fails three times: check_failed.
    client, _ = make(machine=FakeMachine("error"))
    for _ in range(3):
        client.post("/checks", json={"url": BUSES})
    # A client's reports of five posts it failed to recognise, then of six: either side of "more
    # than 5".
    client, _ = make()
    client.get("/health", headers={HEADER: "5"})
    client.get("/health", headers={HEADER: "6"})
    # An error no handler expects: unhandled_error.
    client.app.state.service.checks._author = lambda handle: 1 / 0
    client.post("/checks", json={"url": BUSES})


def scheduled_runs() -> None:
    """The internal service's events: the recheck, the chain jobs and the daily report."""
    clock = Clock()
    client, _ = make(
        replace(STEADY, recheck_batch=K), fact_checks=FakeFactChecks("error"), clock=clock
    )
    for n in range(3):
        client.post("/checks", json={"url": BUSES[:-1] + str(n)})
    # No chain is configured, so the entries stay pending: 10 minutes short of 2 hours, then 10
    # minutes over.
    clock.advance(hours=1, minutes=50)
    client.post("/internal/chain/batch", headers=SCHED)
    clock.advance(minutes=20)
    client.post("/internal/chain/batch", headers=SCHED)
    # A rate-limit record 32 days past its expiry, which the TTL missed.
    client.app.state.service.store.hit(
        "checks__203.0.113.7", 10, None, clock.now - timedelta(days=33)
    )
    clock.advance(days=1)
    client.post("/internal/recheck", headers=SCHED)  # three due, K = 1: two left
    client.post("/internal/recheck", headers=SCHED)  # one left: not more than K
    # A wallet of 0.01 ETH, under the threshold of 0.05.
    run_chain(make_chain(Wallet(ETH // 100)), "batch")
    # Six new accounts voting the same way on one post: the next day's report lists it.
    client, clock = started()
    accounts(client, range(1, 7))
    post_id = checked(client)
    for n in range(1, 7):
        vote(client, post_id, n)
    clock.advance(days=1)
    daily(client)
    # A report that breaks: daily_report_failed, and the day anchored all the same.
    client, clock = started()
    accounts(client, range(1, 7))
    post_id = checked(client)
    for n in range(1, 7):
        vote(client, post_id, n)
    client.app.state.service.daily_reports.report = report_that_breaks
    clock.advance(days=1)
    daily(client)


def report_that_breaks(day, accounts=None):
    raise KeyError("first_checked_at")


@pytest.fixture(scope="module")
def real_lines() -> list[dict]:
    """Every log entry the two runs give, each on the service that writes it in production."""
    with Captured() as public:
        public_routes()
    with Captured() as jobs:
        scheduled_runs()
    return [entry(service_of(line), line) for line in public.lines() + jobs.lines()]


def service_of(line: dict) -> str:
    """The service that writes a line in production. Only two kinds of metric name a service:
    the request lines of POST /checks (the public one) and the run summaries (the internal one)."""
    internal = line.get("event") == "run_summary" or line.get("path", "").startswith("/internal")
    return JOBS if internal else PUBLIC


def is_event(name: str):
    return lambda line: line.get("event") == name


def is_check_request(line: dict) -> bool:
    return line.get("path") == "/checks" and line.get("method") == "POST"


# What each metric must count, said in Python and independently of the filters: a line counts
# when this is true of its jsonPayload, and no other line counts.
COUNTS = {
    "crowdtrust_check_ms": is_check_request,
    "crowdtrust_checks": is_check_request,
    "crowdtrust_external_failures": is_event("external_failure"),
    "crowdtrust_degraded_checks": is_event("degraded_check"),
    "crowdtrust_chain_backlog_old": lambda line: (
        line.get("event") == "run_summary" and (line.get("oldest_pending_seconds") or 0) > 7200
    ),
    "crowdtrust_chain_balance_low": is_event("chain_balance_low"),
    "crowdtrust_recheck_backlog": lambda line: (
        line.get("event") == "run_summary"
        and line.get("job") == "recheck"
        and line.get("due_left", 0) > K
    ),
    "crowdtrust_rate_limited": is_event("rate_limited"),
    "crowdtrust_check_failed": is_event("check_failed"),
    "crowdtrust_new_checks": lambda line: (
        line.get("event") == "check_done" and line.get("from_cache") is False
    ),
    "crowdtrust_recognition_reports": is_event("client_recognition_failures"),
    "crowdtrust_recognition_bursts": lambda line: (
        line.get("event") == "client_recognition_failures" and line.get("count", 0) > 5
    ),
    "crowdtrust_suspicious_votes": is_event("suspicious_votes"),
    "crowdtrust_daily_report_failed": is_event("daily_report_failed"),
    "crowdtrust_expired_rate_limits": is_event("expired_rate_limits_deleted"),
    "crowdtrust_unhandled_errors": is_event("unhandled_error"),
}
# The two metrics on a platform's entries: the documentation does not settle their fields.
PLATFORM = {"crowdtrust_scheduler_failed_attempts", "crowdtrust_platform_refusals"}
VALUES = {**PROD, "RECHECK_BATCH": str(K)}


def test_every_metric_is_held_to_the_service_lines_or_marked_to_confirm():
    metrics = monitoring.log_metrics(VALUES)
    assert set(metrics) == set(COUNTS) | PLATFORM
    assert {name for name, m in metrics.items() if m.to_confirm} == PLATFORM


@pytest.mark.parametrize("name", sorted(COUNTS))
def test_a_metric_counts_its_events_lines_and_no_other(real_lines, name):
    metric = monitoring.log_metrics(VALUES)[name]
    wanted = [e for e in real_lines if COUNTS[name](e["jsonPayload"])]
    assert wanted, f"no line of {name} was produced"
    assert [e for e in real_lines if counted(metric, e)] == wanted


def test_the_real_lines_hold_a_line_on_each_side_of_each_number(real_lines):
    """The runs give a line just short of each comparison too, so a wrong number would show."""
    payloads = [e["jsonPayload"] for e in real_lines]
    summaries = [p for p in payloads if p.get("event") == "run_summary"]
    assert {p.get("due_left") for p in summaries if p["job"] == "recheck"} >= {K, K + 1}
    waits = {p.get("oldest_pending_seconds") for p in summaries if p["job"] == "chain_batch"}
    assert {6600, 7800} <= waits
    counts = {p["count"] for p in payloads if p.get("event") == "client_recognition_failures"}
    assert counts == {5, 6}
    assert {p["from_cache"] for p in payloads if p.get("event") == "check_done"} == {True, False}


def test_the_duration_is_taken_from_the_request_lines_ms(real_lines):
    metric = monitoring.log_metrics(PROD)["crowdtrust_check_ms"]
    body = monitoring.metric_json(metric)
    assert body["valueExtractor"] == "EXTRACT(jsonPayload.ms)"
    lines = [e["jsonPayload"] for e in real_lines if counted(metric, e)]
    assert all(isinstance(line["ms"], int) for line in lines)
    # Table 4.10 names the platform as this row's source; the metric says why it is not.
    assert "Cloud Run's own latency metric has no path" in body["description"]


def test_every_label_is_a_field_of_the_lines_it_counts(real_lines):
    for name, metric in monitoring.log_metrics(VALUES).items():
        for label, extractor in metric.labels:
            if name in PLATFORM:
                continue
            assert extractor == f"EXTRACT(jsonPayload.{label})"
            lines = [e["jsonPayload"] for e in real_lines if counted(metric, e)]
            assert all(label in line for line in lines), (name, label)


SOURCES = [p for p in (ROOT / "backend").rglob("*.py") if "tests" not in p.parts]


def test_every_event_a_metric_counts_is_one_the_service_logs():
    """A renamed event fails here as well as above."""
    code = "\n".join(path.read_text(encoding="utf-8") for path in SOURCES)
    for metric in monitoring.log_metrics(PROD).values():
        if metric.event is not None:
            assert re.search(rf'\.event\(\s*"{metric.event}"', code), metric.event


def test_the_two_platform_metrics_use_the_documented_entries():
    """No real line holds these two filters to anything, so each is held here whole: what the
    documentation shows of the entries, and nothing else."""
    metrics = monitoring.log_metrics(PROD)
    scheduler = metrics["crowdtrust_scheduler_failed_attempts"]
    finished = "type.googleapis.com/google.cloud.scheduler.logging.AttemptFinished"
    assert scheduler.filter == (
        'resource.type="cloud_scheduler_job"'
        f' AND jsonPayload."@type"="{finished}"'
        " AND jsonPayload.status:*"
    )
    refusals = metrics["crowdtrust_platform_refusals"]
    assert refusals.filter == (
        'resource.type="cloud_run_revision" AND httpRequest.status=429'
        ' AND "The request was aborted because there was no available instance"'
    )
    assert refusals.labels == ()


def test_the_schedulers_label_is_the_jobs_name_at_the_end_of_job_name():
    """The alert counts by job (the label `job`), so the extractor must give the job's own name
    from the documented form of jobName, projects/P/locations/L/jobs/NAME."""
    scheduler = monitoring.log_metrics(PROD)["crowdtrust_scheduler_failed_attempts"]
    pattern = "jobs/([^/]+)$"
    assert scheduler.labels == (("job", f'REGEXP_EXTRACT(jsonPayload.jobName, "{pattern}")'),)
    job_name = "projects/a-project/locations/a-region/jobs/crowdtrust-chain-batch"
    assert re.search(pattern, job_name).group(1) == "crowdtrust-chain-batch"


def test_the_four_failures_of_a_lost_run_fall_within_the_alerts_hour():
    """The alert counts more than three failed attempts of a job within its window, so the four
    of a lost run must all fall inside it. Cloud Scheduler waits the minimum backoff before the
    first retry and doubles the wait for each retry after it; an attempt lasts at most its
    deadline, the internal service's request timeout. A longer deadline or longer waits fail
    here, before the alert goes blind to the very run it is there for."""
    script = (ROOT / "infra" / "04-scheduler.sh").read_text(encoding="utf-8")
    retries = int(re.search(r"--max-retry-attempts (\d+)", script).group(1))
    first_wait = int(re.search(r"--min-backoff (\d+)s", script).group(1))
    longest_wait = int(re.search(r"--max-backoff (\d+)s", script).group(1))
    # Without the flag the wait doubles five times, more than the retries there are.
    assert "--max-doublings" not in script
    assert '--attempt-deadline "${CLOUD_RUN_JOBS_TIMEOUT}s"' in script
    assert retries == monitoring.SCHEDULER_RETRIES
    waits = [min(first_wait * 2**retry, longest_wait) for retry in range(retries)]
    # From the first failure to the last: each retry's wait, then the retry at its longest.
    span = sum(waits) + retries * int(PROD["CLOUD_RUN_JOBS_TIMEOUT"])
    (condition,) = every_policy()["scheduler_failures"]["conditions"]
    threshold = condition["conditionThreshold"]
    assert threshold["thresholdValue"] == retries
    assert span < seconds(threshold["aggregations"][0]["alignmentPeriod"])
    runbook = (ROOT / "docs" / "runbook.md").read_text(encoding="utf-8")
    minutes = ", ".join(str(wait // 60) for wait in waits[:-1]) + f" and {waits[-1] // 60}"
    assert f"waits of {minutes} minutes" in runbook
    assert f"the four failures fall within {span // 60} minutes at the longest" in runbook


# ------------------------------------------------------------------ the documented rules


def seconds(text: str) -> int:
    assert text.endswith("s")
    return int(text[:-1])


def valid_aggregation(aggregation: dict) -> bool:
    period = seconds(aggregation["alignmentPeriod"])
    reduced = "crossSeriesReducer" in aggregation
    return (
        60 <= period <= 90_000
        and period % 60 == 0
        and (not reduced or aggregation["perSeriesAligner"] != "ALIGN_NONE")
    )


def valid_filter(text: str) -> bool:
    return 'metric.type="' in text and 'resource.type="' in text and len(text) <= 2048


@pytest.mark.parametrize("key", sorted(CONDITIONS))
def test_every_policy_keeps_the_documented_rules(key):
    policy = every_policy()[key]
    assert 1 <= len(policy["conditions"]) <= 6
    for condition in policy["conditions"]:
        threshold = condition["conditionThreshold"]
        assert seconds(threshold["duration"]) % 60 == 0
        assert threshold["comparison"] in ("COMPARISON_GT", "COMPARISON_LT")
        assert valid_filter(threshold["filter"])
        assert all(valid_aggregation(a) for a in threshold["aggregations"])
        if "denominatorFilter" in threshold:
            assert valid_filter(threshold["denominatorFilter"])
            assert threshold["denominatorAggregations"] == threshold["aggregations"]


def test_every_policy_watches_a_metric_that_exists():
    made = {USER + name for name in monitoring.log_metrics(PROD)}
    for key, policy in every_policy().items():
        for condition in policy["conditions"]:
            threshold = condition["conditionThreshold"]
            for text in (threshold["filter"], threshold.get("denominatorFilter")):
                if text is not None and metric_of(text).startswith(USER):
                    assert metric_of(text) in made, key


def test_every_metric_keeps_the_documented_rules():
    for name, metric in monitoring.log_metrics(PROD).items():
        body = monitoring.metric_json(metric)
        assert len(body["filter"]) <= 20_000
        assert body["filter"].startswith("resource.type="), name
        descriptor = body["metricDescriptor"]
        assert descriptor["metricKind"] == "DELTA"
        keys = [label["key"] for label in descriptor.get("labels", [])]
        assert len(keys) <= 10 and set(keys) == set(body.get("labelExtractors", {}))
        if descriptor["valueType"] == "DISTRIBUTION":
            assert body["valueExtractor"] and len(body["bucketOptions"]) == 1
            assert body["bucketOptions"]["exponentialBuckets"]["numFiniteBuckets"] <= 200
        else:
            assert descriptor["valueType"] == "INT64" and "valueExtractor" not in body


def test_a_metric_names_cloud_run_as_its_resource_but_the_schedulers():
    for name, metric in monitoring.log_metrics(PROD).items():
        expected = "cloud_scheduler_job" if "scheduler" in name else "cloud_run_revision"
        assert metric.clauses[0] == f'resource.type="{expected}"', name


# ------------------------------------------------------------------ nothing personal or private

ADDRESS = re.compile(r"[A-Za-z0-9._%+-]+@(?!example\.com)[A-Za-z0-9-]+\.[A-Za-z.]+")
BILLING_ACCOUNT = re.compile(r"\b[0-9A-F]{6}-[0-9A-F]{6}-[0-9A-F]{6}\b")
A_PROJECT = re.compile(r"projects/[a-z][a-z0-9-]{4,}")


def generated() -> str:
    metrics = [monitoring.metric_json(m) for m in monitoring.log_metrics(PROD).values()]
    return json.dumps([metrics, every_policy()])


def test_no_address_project_or_billing_account_is_in_infra_or_the_resources():
    files = [p for p in (ROOT / "infra").iterdir() if p.is_file()]
    texts = {str(p): p.read_text(encoding="utf-8") for p in files}
    texts["generated"] = generated()
    for where, text in texts.items():
        found = [m for m in ADDRESS.findall(text) if not m.endswith(".gserviceaccount.com")]
        assert found == [], where
        assert BILLING_ACCOUNT.findall(text) == [], where
    assert A_PROJECT.findall(texts["generated"]) == []


# ------------------------------------------------------------------ the script, run for real

BASH = shutil.which("bash")
# On Windows the first bash on PATH may be the launcher of the Linux subsystem, which does not see
# these paths: skipped there.
needs_bash = pytest.mark.skipif(
    BASH is None or "system32" in BASH.lower(), reason="needs a POSIX bash on PATH"
)
LF = "\n"
EMPTY = {"metrics": {}, "policies": {}, "channels": [], "uptime": [], "budgets": []}
FIRST, SECOND, THIRD = "oncall@example.com", "second@example.com", "third@example.com"
# A stand-in for the billing account's id, which is an argument and never in the repository.
ACCOUNT = "billing-account-of-the-test"
# The script's commands in the order docs/setup/deployment.md gives, with the repeats that must
# change nothing.
STEPS = [
    ("apply without a channel", ["apply"]),
    ("channels", ["channels", FIRST, SECOND]),
    ("channels again", ["channels", FIRST, THIRD]),
    ("user test before apply", ["user-test", "on"]),
    ("apply", ["apply"]),
    ("apply again", ["apply"]),
    ("uptime", ["uptime"]),
    ("uptime again", ["uptime"]),
    ("user test on", ["user-test", "on"]),
    ("apply during the user test", ["apply"]),
    ("a budget whose amount is no number", ["budget", ACCOUNT, "ten", "USD"]),
    ("budget", ["budget", ACCOUNT, "25", "USD"]),
    ("budget again", ["budget", ACCOUNT, "25", "USD"]),
    ("user test off", ["user-test", "off"]),
]
# Two of the steps, by what the project holds after them.
CHANNELS_ONLY = "channels again"
EVERYTHING = "uptime again"

# The Python the script runs. Two environment variables name a command of infra/monitoring.py
# that goes wrong: MONITORING_FAILS (it fails) and MONITORING_SILENT (it prints nothing).
PYTHON_STAND_IN = """\
case "$1" in
  */monitoring.py)
    if [ -n "${MONITORING_FAILS:-}" ] && [ "$2" = "$MONITORING_FAILS" ]; then exit 1; fi
    if [ -n "${MONITORING_SILENT:-}" ] && [ "$2" = "$MONITORING_SILENT" ]; then exit 0; fi
    ;;
esac
exec "PYTHON" "$@"
"""


def project_env() -> str:
    env = (ROOT / "config" / "prod.env").read_text(encoding="utf-8")
    env = re.sub(r"(?m)^GCP_PROJECT_ID=.*$", "GCP_PROJECT_ID=crowdtrust-test", env)
    return re.sub(r"(?m)^GCP_PROJECT_NUMBER=.*$", "GCP_PROJECT_NUMBER=123456", env)


class Sandbox:
    """A copy of infra/ and config/ in which infra/06-monitoring.sh is run for real, with
    tests/deploy/fake_gcloud.py as gcloud and a JSON file as the project."""

    def __init__(self, tmp: pathlib.Path):
        root = tmp / "repo"
        shutil.copytree(ROOT / "infra", root / "infra")
        (root / "config").mkdir()
        (root / "config" / "prod.env").write_text(project_env(), encoding="utf-8", newline=LF)
        self.script = (root / "infra" / "06-monitoring.sh").as_posix()
        self.state, self.calls = tmp / "state.json", tmp / "calls.log"
        self.calls.write_text("", encoding="utf-8")
        self.load(EMPTY)
        python = pathlib.Path(sys.executable).as_posix()
        fake = (ROOT / "tests" / "deploy" / "fake_gcloud.py").as_posix()
        project, calls = self.state.as_posix(), self.calls.as_posix()
        scripts = {
            "gcloud": f'exec "{python}" "{fake}" "{project}" "{calls}" "$@"' + LF,
            "python3": PYTHON_STAND_IN.replace("PYTHON", python),
        }
        tools = tmp / "bin"
        tools.mkdir()
        for name, body in scripts.items():
            text = "#!/usr/bin/env bash" + LF + body
            (tools / name).write_text(text, encoding="utf-8", newline=LF)
            (tools / name).chmod(0o755)
        self.env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"}
        self.env.pop("CROWDTRUST_ENV_FILE", None)

    def load(self, project: dict) -> None:
        """What the project holds from now on."""
        self.state.write_text(json.dumps(project), encoding="utf-8")

    def run(self, *args: str, **wrong: str) -> dict:
        """One run of the script: the process, its gcloud calls and the project after. `wrong`
        holds the environment variables that make gcloud or infra/monitoring.py go wrong."""
        before = len(self.calls.read_text(encoding="utf-8").splitlines())
        process = subprocess.run(
            [BASH, self.script, *args],
            env={**self.env, **wrong},
            capture_output=True,
            text=True,
            timeout=600,
        )
        made = self.calls.read_text(encoding="utf-8").splitlines()
        return {
            "process": process,
            "calls": [json.loads(line) for line in made[before:]],
            "project": json.loads(self.state.read_text(encoding="utf-8")),
        }


@pytest.fixture(scope="module")
def runs(tmp_path_factory) -> dict:
    """infra/06-monitoring.sh run through STEPS, in order, on a project that starts empty."""
    sandbox = Sandbox(tmp_path_factory.mktemp("monitoring"))
    return {name: sandbox.run(*args) for name, args in STEPS}


@pytest.fixture(scope="module")
def sandbox(tmp_path_factory) -> Sandbox:
    """A second project, for the runs in which something goes wrong: each test first loads what
    the project holds."""
    return Sandbox(tmp_path_factory.mktemp("monitoring-wrong"))


def changes(step: dict) -> list[str]:
    """The calls that create or change something, as `group command`."""
    verbs = {"create", "update"}
    found = []
    for call in step["calls"]:
        words = [arg for arg in call if not arg.startswith("--")]
        verb = next((w for w in words if w in verbs), None)
        if verb is not None:
            found.append(" ".join(words[: words.index(verb) + 1]))
    return found


def by_name(project: dict) -> dict:
    return {body["displayName"]: body for body in project["policies"].values()}


@needs_bash
def test_apply_without_a_channel_creates_nothing(runs):
    step = runs["apply without a channel"]
    assert step["process"].returncode == 1
    assert "channels <email> first" in step["process"].stderr
    assert changes(step) == [] and step["project"] == EMPTY


@needs_bash
def test_channels_creates_only_the_missing_ones(runs):
    first, again = runs["channels"], runs["channels again"]
    assert first["process"].returncode == 0, first["process"].stderr
    assert [c["address"] for c in first["project"]["channels"]] == [FIRST, SECOND]
    assert again["process"].returncode == 0, again["process"].stderr
    assert changes(again) == ["beta monitoring channels create"]
    assert [c["address"] for c in again["project"]["channels"]] == [FIRST, SECOND, THIRD]


@needs_bash
def test_apply_on_an_empty_project_creates_every_metric_and_policy_once(runs):
    step = runs["apply"]
    assert step["process"].returncode == 0, step["process"].stderr
    metrics = monitoring.log_metrics(PROD)
    policies = monitoring.policies(PROD)
    assert changes(step).count("logging metrics create") == len(metrics)
    assert changes(step).count("monitoring policies create") == len(policies)
    assert not any(change.endswith("update") for change in changes(step))
    project = step["project"]
    assert set(project["metrics"]) == set(metrics)
    assert sorted(by_name(project)) == sorted(p.display_name for p in policies.values())
    channels = [c["name"] for c in project["channels"]]
    assert all(body["notificationChannels"] == channels for body in project["policies"].values())
    held = project["metrics"]["crowdtrust_recheck_backlog"]
    assert held == monitoring.metric_json(metrics["crowdtrust_recheck_backlog"])


@needs_bash
def test_apply_again_updates_and_creates_nothing(runs):
    step = runs["apply again"]
    assert step["process"].returncode == 0, step["process"].stderr
    assert not any(change.endswith("create") for change in changes(step))
    assert changes(step).count("logging metrics update") == len(monitoring.log_metrics(PROD))
    assert changes(step).count("monitoring policies update") == len(monitoring.policies(PROD))
    assert step["project"] == runs["apply"]["project"]


@needs_bash
def test_uptime_creates_the_check_and_its_policy_once(runs):
    first, again = runs["uptime"], runs["uptime again"]
    assert first["process"].returncode == 0, first["process"].stderr
    (check,) = first["project"]["uptime"]
    assert check["displayName"] == "CrowdTrust: GET /health"
    assert "--path=/health" in check["args"] and "--period=5" in check["args"]
    policy = by_name(first["project"])["CrowdTrust: GET /health failing"]
    condition = policy["conditions"][0]["conditionThreshold"]
    assert 'metric.label.check_id="crowdtrust-get-health-1"' in condition["filter"]
    assert policy["enabled"] is False
    assert again["process"].returncode == 0, again["process"].stderr
    assert changes(again) == ["monitoring policies update"]
    assert again["project"] == first["project"]


def enabled(project: dict) -> dict:
    return {name: body["enabled"] for name, body in by_name(project).items()}


@needs_bash
def test_user_test_on_enables_the_two_and_nothing_else(runs):
    before, after = enabled(runs["uptime again"]["project"]), runs["user test on"]
    assert after["process"].returncode == 0, after["process"].stderr
    switched = {"CrowdTrust: GET /health failing", "CrowdTrust: rate_limited answers"}
    assert {name for name, on in before.items() if not on} == switched
    assert enabled(after["project"]) == {name: True for name in before}
    assert changes(after) == ["monitoring policies update"] * 2


@needs_bash
def test_apply_during_the_user_test_keeps_the_two_on(runs):
    step = runs["apply during the user test"]
    assert step["process"].returncode == 0, step["process"].stderr
    assert enabled(step["project"]) == enabled(runs["user test on"]["project"])


@needs_bash
def test_the_budget_is_created_once_with_the_tables_thresholds(runs):
    first, again = runs["budget"], runs["budget again"]
    assert first["process"].returncode == 0, first["process"].stderr
    (budget,) = first["project"]["budgets"]
    assert budget["displayName"] == "CrowdTrust: monthly cost"
    for rule in monitoring.budget_args():
        assert rule in budget["args"]
    assert "--budget-amount=25USD" in budget["args"]
    assert "--filter-projects=projects/crowdtrust-test" in budget["args"]
    assert again["process"].returncode == 0, again["process"].stderr
    assert changes(again) == [] and again["project"] == first["project"]


@needs_bash
def test_user_test_off_switches_the_two_off_again(runs):
    step = runs["user test off"]
    assert step["process"].returncode == 0, step["process"].stderr
    states = enabled(step["project"])
    off = {name for name, on in states.items() if not on}
    assert off == {"CrowdTrust: GET /health failing", "CrowdTrust: rate_limited answers"}


@needs_bash
def test_the_script_never_deletes(runs):
    for step in runs.values():
        assert not any("delete" in call for call in step["calls"])


@needs_bash
def test_user_test_on_before_apply_switches_nothing_and_says_what_is_missing(runs):
    step = runs["user test before apply"]
    assert step["process"].returncode == 1
    assert step["process"].stderr.count("not created yet") == 2
    assert changes(step) == [] and step["project"] == runs[CHANNELS_ONLY]["project"]


@needs_bash
def test_a_budget_whose_amount_is_no_number_is_refused_before_any_call(runs):
    step = runs["a budget whose amount is no number"]
    assert step["process"].returncode == 2
    assert "The amount is a number" in step["process"].stderr
    assert step["calls"] == []


# ------------------------------------------------------------------ the script, when a step fails

# Under `set -e` alone a failure inside `$(...)`, in a process substitution or in the condition of
# an `if` goes unnoticed. Each run below makes one command fail, or print nothing, and the script
# must stop there, having made nothing it could not make rightly. The runs start from a project
# written here, so each can run by itself.

PROJECT = "projects/crowdtrust-test"
HEALTH_FAILING = "CrowdTrust: GET /health failing"
USER_TEST = {HEALTH_FAILING, "CrowdTrust: rate_limited answers"}
# A channel that is not an email channel, as the console's mobile app makes for itself.
OTHER = "another-type"


def channel(number: int, address: str | None = None) -> dict:
    """A notification channel as the stand-in holds it: an email channel, or with no address one
    of another type."""
    name = f"{PROJECT}/notificationChannels/{number}"
    if address is None:
        return {"name": name, "type": OTHER}
    return {"name": name, "type": "email", "address": address}


def held(everything: bool, user_test: bool = False) -> dict:
    """What the project holds after `channels` and, with `everything`, after `apply` and `uptime`
    too: every metric and policy as infra/monitoring.py prints it. With `user_test`, the two
    policies of the user test are on."""
    project = copy.deepcopy(EMPTY)
    project["channels"] = [channel(1, FIRST), channel(2, SECOND), channel(3, THIRD)]
    if everything:
        names = [made["name"] for made in project["channels"]]
        metrics = monitoring.log_metrics(SANDBOX_ENV)
        project["metrics"] = {name: monitoring.metric_json(m) for name, m in metrics.items()}
        check = "crowdtrust-get-health-1"
        policies = [*monitoring.policies(SANDBOX_ENV).values(), monitoring.uptime_policy(check)]
        for number, policy in enumerate(policies, start=1):
            body = monitoring.policy_json(policy, names)
            body["enabled"] = body["enabled"] or (user_test and body["displayName"] in USER_TEST)
            project["policies"][f"{PROJECT}/alertPolicies/{number}"] = body
        project["uptime"] = [
            {
                "name": f"{PROJECT}/uptimeCheckConfigs/{check}",
                "displayName": monitoring.uptime_name(),
                "args": [*monitoring.uptime_args(SANDBOX_ENV), "--quiet"],
            }
        ]
    # As the stand-in reads it back from its file.
    return json.loads(json.dumps(project))


@needs_bash
def test_the_project_holds_exactly_what_monitoring_py_prints(runs):
    """After the script, each metric and each policy is the JSON of infra/monitoring.py with the
    project's channels, and nothing else is there. It also holds `held` to the script, so the
    runs below start from a project the script would have made."""
    assert runs[CHANNELS_ONLY]["project"] == held(everything=False)
    assert runs[EVERYTHING]["project"] == held(everything=True)
    assert runs["user test on"]["project"] == held(everything=True, user_test=True)


def stops_and_changes_nothing(sandbox, before: dict, *args: str, **wrong: str) -> dict:
    """The script stops and the project is as it was, without one call that creates or changes
    anything but a metric: `apply` writes the metrics again before it reaches its policies."""
    sandbox.load(before)
    step = sandbox.run(*args, **wrong)
    assert step["process"].returncode != 0, step["process"].stdout
    assert [change for change in changes(step) if "metrics" not in change] == []
    assert step["project"] == before
    return step


@needs_bash
def test_a_policies_list_that_fails_stops_before_any_policy_is_made(sandbox):
    """Read as "there is no such policy", a failed list would make the policy a second time."""
    wrong = {"FAKE_GCLOUD_FAILS": "monitoring policies list"}
    stops_and_changes_nothing(sandbox, held(everything=True), "uptime", **wrong)


@needs_bash
def test_a_describe_that_fails_stops_before_a_user_test_policy_is_rewritten(sandbox):
    """Read as "off", a failed describe would switch the alert off in the middle of the user
    test."""
    during = held(everything=True, user_test=True)
    assert enabled(during)[HEALTH_FAILING] is True
    wrong = {"FAKE_GCLOUD_FAILS": "monitoring policies describe"}
    stops_and_changes_nothing(sandbox, during, "uptime", **wrong)


@needs_bash
def test_a_channels_list_that_fails_is_not_read_as_no_channel(sandbox):
    wrong = {"FAKE_GCLOUD_FAILS": "beta monitoring channels list"}
    step = stops_and_changes_nothing(sandbox, held(everything=True), "uptime", **wrong)
    assert "channels <email> first" not in step["process"].stderr


# Each list the script reads from infra/monitoring.py: the script's command, the command of
# monitoring.py that goes wrong, and whether the project holds everything or its channels only.
LISTS = [
    (["apply"], "metrics", False),
    (["apply"], "policies", True),
    (["uptime"], "user-test", False),
    (["uptime"], "uptime-args", False),
    (["budget", ACCOUNT, "25", "USD"], "budget-args", False),
    (["user-test", "on"], "user-test", True),
]


@needs_bash
@pytest.mark.parametrize(("args", "command", "everything"), LISTS)
def test_a_list_of_monitoring_py_that_fails_stops_the_script(sandbox, args, command, everything):
    """A list that fails must not read as an empty one: `apply` would make nothing and say
    nothing, and `budget` would make a budget without its thresholds, once and for good."""
    stops_and_changes_nothing(sandbox, held(everything), *args, MONITORING_FAILS=command)


@needs_bash
@pytest.mark.parametrize(("args", "command", "everything"), [LISTS[0], LISTS[4]])
def test_an_empty_list_of_monitoring_py_stops_the_script(sandbox, args, command, everything):
    step = stops_and_changes_nothing(sandbox, held(everything), *args, MONITORING_SILENT=command)
    assert f"infra/monitoring.py {command} printed nothing" in step["process"].stderr


@needs_bash
def test_an_uptime_check_that_is_not_listed_once_made_gets_no_policy(sandbox):
    """The policy names the check by its id: made without it, it would watch nothing."""
    sandbox.load(held(everything=False))
    step = sandbox.run("uptime", FAKE_GCLOUD_SILENT="monitoring uptime list-configs")
    assert step["process"].returncode == 1
    assert "does not show it" in step["process"].stderr
    assert changes(step) == ["monitoring uptime create"]
    assert step["project"]["policies"] == {}


def twice(project: dict, kind: str) -> dict:
    """The project with its uptime check, or the check's policy, a second time under one name."""
    if kind == "uptime check":
        (check,) = project["uptime"]
        project["uptime"].append({**check, "name": check["name"] + "-again"})
    else:
        policies = project["policies"]
        (name,) = [n for n, body in policies.items() if body["displayName"] == HEALTH_FAILING]
        policies[name + "0"] = copy.deepcopy(policies[name])
    return project


@needs_bash
@pytest.mark.parametrize("kind", ["uptime check", "policy"])
def test_two_of_one_name_stop_the_script(sandbox, kind):
    """The script cannot tell which of the two is its own, so it changes neither."""
    doubled = twice(held(everything=True), kind)
    step = stops_and_changes_nothing(sandbox, doubled, "uptime")
    assert f"More than one {kind} is named" in step["process"].stderr


@needs_bash
def test_a_policy_that_cannot_be_created_stops_the_script_with_what_to_do(sandbox):
    """The first `apply` can be refused while alerting does not know a new metric yet."""
    sandbox.load(held(everything=False))
    step = sandbox.run("uptime", FAKE_GCLOUD_FAILS="monitoring policies create")
    assert step["process"].returncode == 1
    assert "wait ten minutes and run the same command again" in step["process"].stderr
    assert "failing: created" not in step["process"].stdout
    assert step["project"]["policies"] == {}


@needs_bash
def test_the_budget_notifies_the_first_five_email_channels_and_no_other_kind(sandbox):
    """A budget takes email channels only, and five at most."""
    emails = [channel(number, f"person{number}@example.com") for number in range(2, 9)]
    sandbox.load({**EMPTY, "channels": [channel(1), *emails]})
    step = sandbox.run("budget", ACCOUNT, "25", "USD")
    assert step["process"].returncode == 0, step["process"].stderr
    (budget,) = step["project"]["budgets"]
    five = ",".join(made["name"] for made in emails[:5])
    assert f"--notifications-rule-monitoring-notification-channels={five}" in budget["args"]


@needs_bash
def test_the_budget_is_not_made_while_the_project_has_no_email_channel(sandbox):
    """It is made once: made without a channel, it would never notify one."""
    sandbox.load({**EMPTY, "channels": [channel(1)]})
    step = sandbox.run("budget", ACCOUNT, "25", "USD")
    assert step["process"].returncode == 1
    assert "channels <email> first" in step["process"].stderr
    assert changes(step) == [] and step["project"]["budgets"] == []


def with_a_budget_of(project: str) -> dict:
    """The project with its channels, and on the billing account a budget of the script's display
    name for `project`, as the stand-in holds it."""
    before = held(everything=False)
    before["budgets"] = [
        {
            "name": f"billingAccounts/{ACCOUNT}/budgets/1",
            "displayName": monitoring.budget_name(),
            "projects": [f"projects/{project}"],
            "args": [],
        }
    ]
    return before


@needs_bash
def test_another_projects_budget_of_the_same_name_does_not_stand_for_this_projects(sandbox):
    """The billing account can pay for a throwaway project too, whose budget has the same display
    name: taken for this project's, it would leave this project without a budget."""
    before = with_a_budget_of("a-throwaway-project")
    sandbox.load(before)
    step = sandbox.run("budget", ACCOUNT, "25", "USD")
    assert step["process"].returncode == 0, step["process"].stderr
    assert changes(step) == ["billing budgets create"]
    other, made = step["project"]["budgets"]
    assert other == before["budgets"][0]
    assert made["projects"] == ["projects/crowdtrust-test"]


@needs_bash
@pytest.mark.parametrize("project", ["crowdtrust-test", "123456"])
def test_this_projects_budget_is_found_by_the_projects_id_or_its_number(sandbox, project):
    """The budget is made with the project's id; the API may list it by the number."""
    before = with_a_budget_of(project)
    sandbox.load(before)
    step = sandbox.run("budget", ACCOUNT, "25", "USD")
    assert step["process"].returncode == 0, step["process"].stderr
    assert "CrowdTrust: monthly cost: exists" in step["process"].stdout
    assert changes(step) == [] and step["project"] == before


@needs_bash
@pytest.mark.parametrize("wrong", ["FAKE_GCLOUD_FAILS", "FAKE_GCLOUD_SILENT"])
def test_budgets_that_cannot_be_read_stop_the_script(sandbox, wrong):
    """Read as "no budget yet", a list that failed, or that printed nothing where even no budget
    is `[]`, would make a second budget."""
    before = with_a_budget_of("crowdtrust-test")
    args = ["budget", ACCOUNT, "25", "USD"]
    stops_and_changes_nothing(sandbox, before, *args, **{wrong: "billing budgets list"})


@needs_bash
def test_a_policy_notifies_the_channels_of_every_kind(sandbox):
    """Only the budget is limited to email: an alert also goes to the console's mobile app."""
    both = [channel(1), channel(2, FIRST)]
    sandbox.load({**EMPTY, "channels": both})
    step = sandbox.run("uptime")
    assert step["process"].returncode == 0, step["process"].stderr
    (policy,) = step["project"]["policies"].values()
    assert policy["notificationChannels"] == [made["name"] for made in both]


# ------------------------------------------------------------------ the SDK's beta component

LOOK_FOR_BETA = [
    "components",
    "list",
    "--only-local-state",
    "--filter=id=beta",
    "--format=value(id)",
]
# Each command of the script that reaches the notification channels.
REACHING_CHANNELS = [
    ["channels", FIRST],
    ["apply"],
    ["uptime"],
    ["budget", ACCOUNT, "25", "USD"],
]


def beta_calls(step: dict) -> list[list[str]]:
    return [call for call in step["calls"] if call[0] == "beta"]


@needs_bash
@pytest.mark.parametrize("args", REACHING_CHANNELS)
def test_each_command_that_reaches_the_channels_looks_for_the_beta_component_first(sandbox, args):
    sandbox.load(held(everything=False))
    step = sandbox.run(*args)
    assert step["process"].returncode == 0, step["process"].stderr
    assert LOOK_FOR_BETA in step["calls"]
    first_beta = step["calls"].index(beta_calls(step)[0])
    assert step["calls"].index(LOOK_FOR_BETA) < first_beta


@needs_bash
@pytest.mark.parametrize("args", REACHING_CHANNELS)
def test_without_the_beta_component_the_script_stops_with_the_command_to_install_it(sandbox, args):
    """gcloud would otherwise ask whether to install it, in the middle of a command substitution
    that reads what it prints."""
    before = held(everything=False)
    sandbox.load(before)
    step = sandbox.run(*args, FAKE_GCLOUD_SILENT="components list")
    assert step["process"].returncode == 1
    assert "gcloud components install beta" in step["process"].stderr
    assert beta_calls(step) == [] and changes(step) == []
    assert step["project"] == before


@needs_bash
def test_an_sdk_without_a_component_manager_goes_on(sandbox):
    """An SDK installed by a package manager cannot list its components: the look fails, and the
    script does what it was asked."""
    sandbox.load(EMPTY)
    step = sandbox.run("channels", FIRST, FAKE_GCLOUD_FAILS="components list")
    assert step["process"].returncode == 0, step["process"].stderr
    assert [c["address"] for c in step["project"]["channels"]] == [FIRST]


@needs_bash
def test_channels_without_an_address_says_how_it_is_called_before_it_looks_for_anything(sandbox):
    sandbox.load(EMPTY)
    step = sandbox.run("channels", FAKE_GCLOUD_SILENT="components list")
    assert step["process"].returncode == 2
    assert "usage:" in step["process"].stderr
    assert LOOK_FOR_BETA not in step["calls"]


@needs_bash
def test_a_budget_that_exists_is_reported_without_the_beta_component(sandbox):
    """The channels are read only to make a budget: one that exists needs neither them nor the
    component."""
    sandbox.load(held(everything=False))
    assert sandbox.run("budget", ACCOUNT, "25", "USD")["process"].returncode == 0
    step = sandbox.run("budget", ACCOUNT, "25", "USD", FAKE_GCLOUD_SILENT="components list")
    assert step["process"].returncode == 0, step["process"].stderr
    assert "exists" in step["process"].stdout
    assert LOOK_FOR_BETA not in step["calls"]


# ------------------------------------------------------------------ the documents


def test_the_documents_say_what_the_alerts_approximate_and_what_the_script_needs():
    """The numbers the documents give for the availability alert are the policy's own, and the
    step of the deployment names what an administrator would otherwise meet unprepared."""
    runbook = (ROOT / "docs" / "runbook.md").read_text(encoding="utf-8")
    condition = monitoring.uptime_policy("check-1").conditions[0]
    minutes = condition.duration_s // 60
    period = monitoring.UPTIME_PERIOD_MIN
    (row,) = [line for line in runbook.splitlines() if line.startswith("| GET /health failing")]
    assert f"every {period} minutes" in row and f"for {minutes} minutes" in row
    assert f"failing, for {minutes} minutes, which is two checks in a row" in runbook
    assert "counted by job, not by run" in runbook
    assert "over the last 24 hours. Such an alert can come before" in runbook
    assert "Firestore's free allowance is one database's, the first one made" in runbook
    deployment = (ROOT / "docs" / "setup" / "deployment.md").read_text(encoding="utf-8")
    # The resource the Firestore alert reads, and the older one to fall back on: to confirm.
    (firestore,) = [line for line in deployment.splitlines() if "Firestore's metrics." in line]
    usage = every_policy()["firestore_usage"]["conditions"]
    for condition in usage:
        metric = metric_of(condition["conditionThreshold"]["filter"])
        assert f"`{metric.removeprefix(FIRESTORE)}`" in firestore.replace("document/", "")
    assert f"`{monitoring.FIRESTORE_DATABASE}`" in firestore and "`firestore_instance`" in firestore
    (step,) = [line for line in deployment.splitlines() if "`channels` makes an email" in line]
    assert f"failing for {minutes} minutes" in step
    assert "Cannot find metric(s) that match type" in step and "Wait ten minutes" in step
    assert "a budget takes no other kind of channel" in step
    assert "bash 4.4 or newer" in step
    # The SDK's beta component, which the channels need, before the first command.
    (needs,) = [line for line in deployment.splitlines() if line.startswith("9. **Monitoring**")]
    assert "`gcloud components install beta`" in needs
    # What the script reads of a budget is not on the command's reference page: to confirm.
    (budget,) = [line for line in deployment.splitlines() if "The budget's fields" in line]
    assert "`budgetFilter.projects`" in budget and 'prints "exists" confirms them' in budget
