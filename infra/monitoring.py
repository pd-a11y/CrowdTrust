"""The metrics and alerts of system design 4.2.5, table 4.10, in one place: each row of the table,
the log-based metric it counts (if any) and the alert policy that watches it (if any), with the
budget and the uptime check the table names for two of its rows.

    python infra/monitoring.py metrics        # the log-based metrics' names
    python infra/monitoring.py metric NAME    # one LogMetric, as JSON
    python infra/monitoring.py policies       # KEY DISPLAY NAME, one policy a line
    python infra/monitoring.py policy KEY [--channels C,C] [--enabled true|false] [--check-id ID]
    python infra/monitoring.py user-test      # KEY DISPLAY NAME of the two user-test policies
    python infra/monitoring.py uptime-name    # the uptime check's display name
    python infra/monitoring.py uptime-args    # its `gcloud monitoring uptime create` flags
    python infra/monitoring.py budget-name    # the budget's display name
    python infra/monitoring.py budget-args    # its threshold rules, as flags
    python infra/monitoring.py project-budgets  # of the account's budgets (JSON on stdin), this
                                                # project's: their names

infra/06-monitoring.sh runs it and hands the JSON to `gcloud logging metrics create|update
--config-from-file` and `gcloud monitoring policies create|update --policy-from-file`. `policies`
lists what `apply` makes; the availability policy is made with the uptime check (`uptime`), since
it needs the check's id (`--check-id`).

The numbers that are settings come from config/prod.env (or the file CROWDTRUST_ENV_FILE names):
K (RECHECK_BATCH), the public service's maximum instances (CLOUD_RUN_MAX_INSTANCES) and the two
services' names. The others are the table's, named below with their reference.

Every filter on the service's own lines is a conjunction of simple comparisons on fields, so that
a test can check it against the lines the service really writes. The two on a platform's entries
(Cloud Scheduler's attempts, Cloud Run's refusals) follow what the documentation shows, and are
marked to be confirmed on the real project. Each filter starts with the resource type of the
entries it counts (a metric should name one), and the alert's filter names it again.
Nothing here is a secret; no address, project or billing account is in this file.
"""

import json
import os
import pathlib
import sys
from dataclasses import dataclass

# infra/config.py reads the env file; it sits beside this file.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import config  # noqa: E402

PREFIX = "CrowdTrust: "
CLOUD_RUN = "cloud_run_revision"
# Unverified resource type of Cloud Scheduler's attempt entries (to confirm in Logs Explorer).
SCHEDULER = "cloud_scheduler_job"
# The resource type Google recommends for Firestore's metrics: it tells the databases apart by
# database_id, "(default)" or a named one's id, where the older firestore_instance has no label
# for the database. A database restored from a backup is always a new, named one.
FIRESTORE_DATABASE = "firestore.googleapis.com/Database"
TO_CONFIRM = "to confirm in Logs Explorer on the real project"

# Table 4.10's numbers that are not settings.
SERVER_ERROR_SHARE = 0.01  # 5xx share: above 1% within 5 minutes
CHECK_P95_MS = 10_000  # p95 of POST /checks: above 10 seconds within 15 minutes (NFR-PF-1)
EXTERNAL_FAILURES = 10  # external timeouts and errors: above 10 within 15 minutes, per dependency
DEGRADED_SHARE = 0.2  # degraded checks: above 20% of the checks within an hour (principle five)
OLDEST_PENDING_S = 7200  # the oldest pending entry: older than 2 hours
# infra/04-scheduler.sh gives each job three retries (4.2.3): a run that is lost failed four times.
SCHEDULER_RETRIES = 3
# Firestore's free allowance a day (table 3.16, C-5): reads, writes, deletes; the alert at 80%.
FREE_READS, FREE_WRITES, FREE_DELETES = 50_000, 20_000, 20_000
FREE_SHARE = 0.8
INSTANCES_AT_MAX_S = 600  # instances at the maximum for 10 minutes
NEW_CHECKS_A_DAY = 80  # the recheck's capacity (4.2.1)
RECOGNITION_FAILURES = 5  # more than 5 client recognition failures within an hour

MINUTE = 60
FIVE_MINUTES = 300
FIFTEEN_MINUTES = 900
HOUR = 3600
DAY = 86_400
# "Above 0" with no window in the table: counted over five minutes, the window of the platform's
# refusals.
ANY_WINDOW = FIVE_MINUTES
# What a scheduled job finds it says once a run. Its window is longer than the time between two
# runs, so that the incident stays open until a run finds the matter over; with a shorter one it
# closes after each run and opens, with a mail, at the next.
CHAIN_RUNS = 20 * MINUTE  # the batch runs every 15 minutes (SCHEDULE_CHAIN_BATCH)
RECHECK_RUNS = 150 * MINUTE  # the recheck runs every 2 hours (SCHEDULE_RECHECK)

# The uptime check (table 4.10, availability): GET /health every 5 minutes, 10 seconds to answer.
UPTIME_PATH = "/health"
UPTIME_PERIOD_MIN = 5
UPTIME_TIMEOUT_S = 10
# Its alert looks at each checker location's latest result within 20 minutes: the alignment period
# of Google's sample policy for an uptime check, whose check also runs every 5 minutes.
UPTIME_ALIGNMENT_S = 1200

# The budget (table 4.10, monthly cost): 50%, 90% and 100% of actual spend, 100% of forecast.
BUDGET_THRESHOLDS = (
    (0.5, "current-spend"),
    (0.9, "current-spend"),
    (1.0, "current-spend"),
    (1.0, "forecasted-spend"),
)

# The buckets of the duration of POST /checks, in ms: 10 ms growing by 30% a bucket, 40 buckets,
# so the last finite one ends near 6 minutes, far past T = 15 s.
CHECK_MS_BUCKETS = {
    "exponentialBuckets": {"numFiniteBuckets": 40, "growthFactor": 1.3, "scale": 10}
}


@dataclass(frozen=True)
class LogMetric:
    """A log-based metric: its name, what it counts, its filter's clauses, its labels (label ->
    extractor), the field a distribution takes its value from, and the backend's event it counts
    (None for the request line or a platform's entries). `to_confirm` says what the documentation
    does not settle about the entries it counts."""

    name: str
    description: str
    clauses: tuple[str, ...]
    labels: tuple[tuple[str, str], ...] = ()
    value_field: str | None = None
    event: str | None = None
    to_confirm: str | None = None

    @property
    def filter(self) -> str:
        return " AND ".join(self.clauses)

    @property
    def type(self) -> str:
        """The metric's type in an alert's filter."""
        return f"logging.googleapis.com/user/{self.name}"


@dataclass(frozen=True)
class Condition:
    """One threshold condition: the series a filter selects, aligned over `window_s`, combined by
    the reducer, compared with the threshold. With a denominator, the value is the ratio of the
    two, both aggregated the same way."""

    name: str
    metric_type: str
    resource_type: str
    window_s: int
    threshold: float
    extra: tuple[str, ...] = ()
    aligner: str = "ALIGN_DELTA"
    reducer: str = "REDUCE_SUM"
    group_by: tuple[str, ...] = ()
    comparison: str = "COMPARISON_GT"
    duration_s: int = 0
    denominator_type: str | None = None
    denominator_extra: tuple[str, ...] = ()


@dataclass(frozen=True)
class Policy:
    """An alert policy: its key, the few words of its display name, its conditions (any of them
    alerts), what the alert means and where the runbook has the response, and whether it is on
    when created."""

    key: str
    title: str
    conditions: tuple[Condition, ...]
    documentation: str
    enabled: bool = True

    @property
    def display_name(self) -> str:
        return PREFIX + self.title


@dataclass(frozen=True)
class Row:
    """A row of table 4.10 (or one of the extra alerts): its name, the table's condition, its
    log-based metrics, and what watches it: a policy, the budget or the uptime check."""

    name: str
    condition: str
    metrics: tuple[LogMetric, ...]
    policy: Policy | None
    watched_by: str = "policy"


# ------------------------------------------------------------------ building blocks


def where(field: str, value) -> str:
    """One comparison of a log filter: a string in quotes, a boolean or a number as it is."""
    if isinstance(value, bool):
        return f"{field}={str(value).lower()}"
    if isinstance(value, str):
        return f'{field}="{value}"'
    return f"{field}={value}"


def above(field: str, value: int) -> str:
    return f"{field}>{value}"


def labels_from(*fields: str) -> tuple[tuple[str, str], ...]:
    """Labels taken as they are from fields of the service's JSON line."""
    return tuple((name, f"EXTRACT(jsonPayload.{name})") for name in fields)


def on_cloud_run(*clauses: str) -> tuple[str, ...]:
    return (where("resource.type", CLOUD_RUN), *clauses)


def event_metric(name: str, event: str, description: str, *clauses: str, labels=()) -> LogMetric:
    """A counter of one event of the service (backend/metrics.py), with more clauses if needed."""
    return LogMetric(
        name=name,
        description=description,
        clauses=on_cloud_run(where("jsonPayload.event", event), *clauses),
        labels=labels,
        event=event,
    )


def count_above(metric: LogMetric, window_s: int, threshold: float, group_by=()) -> Condition:
    """The count of a log-based metric over a window, above a threshold."""
    return Condition(
        name=f"{metric.name} above {threshold:g} in {window_s} s",
        metric_type=metric.type,
        resource_type=resource_of(metric),
        window_s=window_s,
        threshold=threshold,
        group_by=group_by,
    )


def resource_of(metric: LogMetric) -> str:
    """The resource type the metric's first clause names."""
    return metric.clauses[0].split('"')[1]


def runbook(meaning: str, section: str) -> str:
    """A policy's documentation: what the alert means, where the runbook has the response, and
    the incident record every alert handled leaves."""
    return (
        f"{meaning} Response: docs/runbook.md, {section}. "
        "Record the alert as docs/runbook.md, section 5 says."
    )


# ------------------------------------------------------------------ the rows


def table_rows(values: dict[str, str]) -> list[Row]:
    """The eighteen rows of table 4.10, from the settings of the env file."""
    public = values.get("CLOUD_RUN_SERVICE", "crowdtrust-api")
    jobs = values.get("CLOUD_RUN_JOBS_SERVICE", "crowdtrust-jobs")
    batch = int(values.get("RECHECK_BATCH", "200"))
    max_instances = int(values.get("CLOUD_RUN_MAX_INSTANCES", "3"))
    on_public = (f'resource.label.service_name="{public}"',)

    check_ms = LogMetric(
        name="crowdtrust_check_ms",
        description=(
            "Duration of POST /checks in ms, from the request line, since Cloud Run's own "
            "latency metric has no path (table 4.10)"
        ),
        clauses=on_cloud_run(
            where("resource.labels.service_name", public),
            where("jsonPayload.path", "/checks"),
            where("jsonPayload.method", "POST"),
        ),
        value_field="jsonPayload.ms",
    )
    checks = LogMetric(
        name="crowdtrust_checks",
        description="Requests of POST /checks, every status, from the request line (table 4.10)",
        clauses=check_ms.clauses,
    )
    external = event_metric(
        "crowdtrust_external_failures",
        "external_failure",
        "Timeouts and errors of the external calls, by dependency (table 4.10)",
        labels=labels_from("dependency"),
    )
    degraded = event_metric(
        "crowdtrust_degraded_checks",
        "degraded_check",
        "Checks degraded: searched false or unavailable (table 4.10, principle five)",
        labels=labels_from("kind"),
    )
    backlog_old = event_metric(
        "crowdtrust_chain_backlog_old",
        "run_summary",
        "Chain runs whose oldest pending entry waits more than 2 hours (table 4.10)",
        where("resource.labels.service_name", jobs),
        above("jsonPayload.oldest_pending_seconds", OLDEST_PENDING_S),
    )
    balance_low = event_metric(
        "crowdtrust_chain_balance_low",
        "chain_balance_low",
        "The wallet below its threshold or its runway (table 4.10, R7)",
        labels=labels_from("reason"),
    )
    scheduler_failed = LogMetric(
        name="crowdtrust_scheduler_failed_attempts",
        description="Cloud Scheduler attempts that finished with a status, by job (table 4.10)",
        clauses=(
            where("resource.type", SCHEDULER),
            where(
                'jsonPayload."@type"',
                "type.googleapis.com/google.cloud.scheduler.logging.AttemptFinished",
            ),
            "jsonPayload.status:*",
        ),
        labels=(("job", 'REGEXP_EXTRACT(jsonPayload.jobName, "jobs/([^/]+)$")'),),
        to_confirm=(
            "the log name and resource type of Cloud Scheduler's attempt entries, and that "
            f"`status` is absent on success: {TO_CONFIRM}"
        ),
    )
    recheck_backlog = event_metric(
        "crowdtrust_recheck_backlog",
        "run_summary",
        f"Recheck runs that ended with more than K = {batch} posts still due (table 4.10)",
        where("resource.labels.service_name", jobs),
        where("jsonPayload.job", "recheck"),
        above("jsonPayload.due_left", batch),
    )
    refusals = LogMetric(
        name="crowdtrust_platform_refusals",
        description="Requests Cloud Run refused for lack of an instance (table 4.10)",
        clauses=on_cloud_run(
            "httpRequest.status=429",
            '"The request was aborted because there was no available instance"',
        ),
        to_confirm=f"the log and the field that carry Cloud Run's refusal: {TO_CONFIRM}",
    )
    rate_limited = event_metric(
        "crowdtrust_rate_limited",
        "rate_limited",
        "Requests answered rate_limited, by limit and window (table 4.10)",
        labels=labels_from("limit", "window"),
    )
    check_failed = event_metric(
        "crowdtrust_check_failed",
        "check_failed",
        "Posts that became check_failed (table 4.10)",
    )
    new_checks = event_metric(
        "crowdtrust_new_checks",
        "check_done",
        "Checks answered 200 that were not from the store: new checks (table 4.10)",
        where("jsonPayload.from_cache", False),
    )
    recognition_reports = event_metric(
        "crowdtrust_recognition_reports",
        "client_recognition_failures",
        "Clients' reports of posts they failed to recognise (table 4.10, B.13)",
    )
    recognition_bursts = event_metric(
        "crowdtrust_recognition_bursts",
        "client_recognition_failures",
        f"Clients' reports of more than {RECOGNITION_FAILURES} posts at once (table 4.10)",
        above("jsonPayload.count", RECOGNITION_FAILURES),
    )
    suspicious = event_metric(
        "crowdtrust_suspicious_votes",
        "suspicious_votes",
        "Posts the daily report of suspicious votes listed (table 4.10, R5)",
    )

    def run_metric(name: str) -> str:
        return f"run.googleapis.com/{name}"

    def firestore(name: str, free: int) -> Condition:
        """One database's operations of a kind over 24 hours, against the free allowance."""
        return Condition(
            name=f"Firestore {name} of one database above {FREE_SHARE:.0%} of {free:,} a day",
            metric_type=f"firestore.googleapis.com/document/{name}",
            resource_type=FIRESTORE_DATABASE,
            window_s=DAY,
            threshold=FREE_SHARE * free,
            group_by=("resource.label.database_id",),
        )

    return [
        Row(
            "5xx share",
            "above 1% within 5 minutes",
            (),
            Policy(
                "server_errors",
                "5xx share above 1%",
                (
                    Condition(
                        name="5xx share of the public service above 1% in 5 minutes",
                        metric_type=run_metric("request_count"),
                        resource_type=CLOUD_RUN,
                        window_s=FIVE_MINUTES,
                        threshold=SERVER_ERROR_SHARE,
                        extra=(*on_public, 'metric.label.response_code_class="5xx"'),
                        group_by=("resource.label.service_name",),
                        denominator_type=run_metric("request_count"),
                        denominator_extra=on_public,
                    ),
                ),
                runbook(
                    "More than 1% of the public service's answers were 5xx in 5 minutes; the "
                    "service answers 503 when a dependency or the store fails.",
                    "section 1 (the request lines with status 500 and up), and section 3 if it "
                    "began with a deployment",
                ),
            ),
        ),
        Row(
            "p95 of POST /checks",
            "above 10 seconds within 15 minutes",
            (check_ms,),
            Policy(
                "check_latency",
                "p95 of POST /checks above 10 s",
                (
                    Condition(
                        name="p95 of POST /checks above 10,000 ms in 15 minutes",
                        metric_type=check_ms.type,
                        resource_type=CLOUD_RUN,
                        window_s=FIFTEEN_MINUTES,
                        threshold=CHECK_P95_MS,
                        aligner="ALIGN_PERCENTILE_95",
                        reducer="REDUCE_MAX",
                    ),
                ),
                runbook(
                    "The 95th percentile of POST /checks took more than 10 seconds over 15 "
                    "minutes (NFR-PF-1); usually a slow external call.",
                    "section 1 (the request lines' `calls`, by dependency)",
                ),
            ),
        ),
        Row(
            "external timeouts and errors, by dependency",
            "above 10 within 15 minutes",
            (external,),
            Policy(
                "external_failures",
                "external calls failing",
                (
                    count_above(
                        external,
                        FIFTEEN_MINUTES,
                        EXTERNAL_FAILURES,
                        group_by=("metric.label.dependency",),
                    ),
                ),
                runbook(
                    "More than 10 calls to one external dependency timed out or failed in 15 "
                    "minutes; the checks degrade as table 4.9 says.",
                    "section 1 (the events external_failure, by dependency)",
                ),
            ),
        ),
        Row(
            "degraded checks",
            "above 20% of the checks within an hour",
            (degraded, checks),
            Policy(
                "degraded_checks",
                "degraded checks above 20%",
                (
                    Condition(
                        name="degraded checks above 20% of POST /checks in an hour",
                        metric_type=degraded.type,
                        resource_type=CLOUD_RUN,
                        window_s=HOUR,
                        threshold=DEGRADED_SHARE,
                        denominator_type=checks.type,
                    ),
                ),
                runbook(
                    "More than a fifth of the checks in an hour were degraded: no fact-check "
                    "search, or X did not answer.",
                    "section 1 (the events degraded_check and external_failure)",
                ),
            ),
        ),
        Row(
            "pending entries and the oldest one's age",
            "the oldest older than 2 hours",
            (backlog_old,),
            Policy(
                "chain_backlog",
                "chain entry pending over 2 hours",
                (count_above(backlog_old, CHAIN_RUNS, 0),),
                runbook(
                    "A chain run ended with an entry pending for more than 2 hours (NFR-PF-6): "
                    "the batches are failing or the wallet is empty.",
                    "section 1 (the run_summary lines of the chain jobs)",
                ),
            ),
        ),
        Row(
            "wallet balance",
            "below 0.05 ETH, or under 14 days at the last 7 days' spending",
            (balance_low,),
            Policy(
                "chain_balance",
                "wallet balance low",
                (count_above(balance_low, CHAIN_RUNS, 0),),
                runbook(
                    "The signing wallet is below its threshold or lasts fewer than 14 days "
                    "(R7); top it up with Sepolia ETH.",
                    "section 1 (the events chain_balance_low)",
                ),
            ),
        ),
        Row(
            "failed attempts of the scheduled jobs",
            "still failing once the retries are used",
            (scheduler_failed,),
            Policy(
                "scheduler_failures",
                "scheduled job failing after its retries",
                (
                    count_above(
                        scheduler_failed,
                        HOUR,
                        SCHEDULER_RETRIES,
                        group_by=("metric.label.job",),
                    ),
                ),
                runbook(
                    "One scheduled job had more than three failed attempts in an hour: a run "
                    "used up its three retries and was lost, or, for the job that runs every "
                    "15 minutes, several runs each needed a retry.",
                    "section 1 (Cloud Scheduler's last runs and the internal service's lines)",
                ),
            ),
        ),
        Row(
            "recheck backlog",
            "above K",
            (recheck_backlog,),
            Policy(
                "recheck_backlog",
                "recheck backlog above K",
                (count_above(recheck_backlog, RECHECK_RUNS, 0),),
                runbook(
                    f"A recheck run ended with more than K = {batch} posts still due (FR-FC-5): "
                    "more new posts than the recheck can search again.",
                    "section 1 (the run_summary lines of the recheck)",
                ),
            ),
        ),
        Row(
            "Firestore's daily reads and writes",
            "above 80% of the free allowance",
            (),
            Policy(
                "firestore_usage",
                "Firestore use above 80% of the free allowance",
                (
                    firestore("read_ops_count", FREE_READS),
                    firestore("write_ops_count", FREE_WRITES),
                    firestore("delete_ops_count", FREE_DELETES),
                ),
                runbook(
                    "One database's reads, writes or deletes over the last 24 hours passed 80% "
                    "of the free allowance (C-5, table 3.16); beyond it they are billed. The "
                    "allowance is counted by the day and the alert over the last 24 hours, so "
                    "it can come before the day's own use reaches 80%, never after. The "
                    "allowance is one database's, the first one made in the project: a database "
                    "made later, such as a restored one, is billed from its first read.",
                    "section 1",
                ),
            ),
        ),
        Row(
            "instances and start-up time",
            f"at the maximum of {max_instances} for 10 minutes",
            (),
            Policy(
                "instances_at_max",
                f"public service at {max_instances} instances",
                (
                    Condition(
                        name=f"instances of the public service at {max_instances} for 10 minutes",
                        metric_type=run_metric("container/instance_count"),
                        resource_type=CLOUD_RUN,
                        window_s=MINUTE,
                        # Only "greater than" and "less than" exist: above max - 1 is the maximum.
                        threshold=max_instances - 1,
                        extra=on_public,
                        aligner="ALIGN_MAX",
                        group_by=("resource.label.service_name",),
                        duration_s=INSTANCES_AT_MAX_S,
                    ),
                ),
                runbook(
                    f"The public service ran at its maximum of {max_instances} instances for 10 "
                    "minutes (4.1.9); requests beyond it are refused.",
                    "section 1 (Cloud Run, Metrics)",
                ),
            ),
        ),
        Row(
            "requests the platform refused",
            "above 0 within 5 minutes",
            (refusals,),
            Policy(
                "platform_refusals",
                "requests refused for lack of an instance",
                (count_above(refusals, FIVE_MINUTES, 0),),
                runbook(
                    "Cloud Run answered 429 because no instance was available (NFR-PF-1, C-5).",
                    "section 1 (Cloud Run, Metrics, and the request log)",
                ),
            ),
        ),
        Row("monthly cost", "50%, 90%, 100% of actual spend, 100% of forecast", (), None, "budget"),
        Row("availability", "2 failures in a row, during the user test", (), None, "uptime check"),
        Row(
            "rate_limited answers",
            "above 0, during the user test",
            (rate_limited,),
            Policy(
                "rate_limited",
                "rate_limited answers",
                (count_above(rate_limited, ANY_WINDOW, 0),),
                runbook(
                    "A request was answered rate_limited during the user test, where every "
                    "participant shares one address (FR-VT-4).",
                    "section 1 (the events rate_limited), and the limits in config/prod.env",
                ),
                enabled=False,
            ),
        ),
        Row(
            "posts that became check_failed",
            "above 0 within an hour",
            (check_failed,),
            Policy(
                "check_failed",
                "a post became check_failed",
                (count_above(check_failed, HOUR, 0),),
                runbook(
                    "A post failed the model three times under one version (FR-HS-9); the "
                    "event names the post and the version.",
                    "section 1 (the events check_failed)",
                ),
            ),
        ),
        Row(
            "new checks a day",
            "above 80",
            (new_checks,),
            Policy(
                "new_checks",
                "more than 80 new checks a day",
                (count_above(new_checks, DAY, NEW_CHECKS_A_DAY),),
                runbook(
                    "More than 80 new posts were checked over the last 24 hours, the recheck's "
                    "capacity (4.2.1, FR-FC-5); the recheck backlog follows.",
                    "section 1 (the events check_done)",
                ),
            ),
        ),
        Row(
            "client recognition failures",
            "above 5 within an hour",
            (recognition_reports, recognition_bursts),
            Policy(
                "recognition_failures",
                "clients failing to recognise posts",
                (
                    count_above(recognition_reports, HOUR, RECOGNITION_FAILURES),
                    count_above(recognition_bursts, HOUR, 0),
                ),
                runbook(
                    "The clients reported posts they could not recognise (FR-CL-1, table 4.9): "
                    "more than 5 reports in an hour, or one report of more than 5 posts; "
                    "X may have changed its pages.",
                    "section 1 (the events client_recognition_failures, by client_version)",
                ),
            ),
        ),
        Row(
            "suspicious votes",
            "above 0",
            (suspicious,),
            Policy(
                "suspicious_votes",
                "suspicious votes reported",
                (count_above(suspicious, ANY_WINDOW, 0),),
                runbook(
                    "The daily report listed a post with suspicious votes (R5, FR-VT-3).",
                    "section 8",
                ),
            ),
        ),
    ]


def extra_rows() -> list[Row]:
    """Three alerts outside the table, for events the service logs when something that should
    not happen did."""
    report_failed = event_metric(
        "crowdtrust_daily_report_failed",
        "daily_report_failed",
        "Daily runs whose report of suspicious votes broke (the day was anchored all the same)",
    )
    expired = event_metric(
        "crowdtrust_expired_rate_limits",
        "expired_rate_limits_deleted",
        "Recheck runs that deleted rate-limit records the TTL missed (UC-15)",
    )
    unhandled = event_metric(
        "crowdtrust_unhandled_errors",
        "unhandled_error",
        "Errors no handler expected, answered 503",
    )
    return [
        Row(
            "the daily report failed",
            "above 0",
            (report_failed,),
            Policy(
                "daily_report_failed",
                "the daily report failed",
                (count_above(report_failed, ANY_WINDOW, 0),),
                runbook(
                    "The daily report of suspicious votes broke and the day was anchored "
                    "without it; compute it by hand and report the defect.",
                    "section 8",
                ),
            ),
        ),
        Row(
            "rate-limit records the TTL missed",
            "above 0",
            (expired,),
            Policy(
                "expired_rate_limits",
                "the TTL missed rate-limit records",
                (count_above(expired, ANY_WINDOW, 0),),
                runbook(
                    "The recheck deleted rate-limit records more than 31 days past their "
                    "expiry: the TTL policy on rate_limits is not doing its work (UC-15).",
                    "section 1 (the events expired_rate_limits_deleted)",
                ),
            ),
        ),
        Row(
            "unhandled errors",
            "above 0",
            (unhandled,),
            Policy(
                "unhandled_errors",
                "an unhandled error",
                (count_above(unhandled, ANY_WINDOW, 0),),
                runbook(
                    "A request raised an error no handler expected and was answered 503; the "
                    "event names its class.",
                    "section 1 (the events unhandled_error and the request lines at 503)",
                ),
            ),
        ),
    ]


def all_rows(values: dict[str, str]) -> list[Row]:
    return table_rows(values) + extra_rows()


def log_metrics(values: dict[str, str]) -> dict[str, LogMetric]:
    """Every log-based metric by name, in the order of the rows; one shared by two rows once."""
    found: dict[str, LogMetric] = {}
    for row in all_rows(values):
        for metric in row.metrics:
            found.setdefault(metric.name, metric)
    return found


def policies(values: dict[str, str]) -> dict[str, Policy]:
    """The policies `apply` makes, by key (the availability policy comes with the uptime check)."""
    return {row.policy.key: row.policy for row in all_rows(values) if row.policy is not None}


# ------------------------------------------------------------------ the uptime check and budget


def uptime_name() -> str:
    return PREFIX + "GET " + UPTIME_PATH


def uptime_policy(check_id: str) -> Policy:
    """Table 4.10, availability, as Google's sample policy for an uptime check has it: of each
    checker location's latest result, more than one is a failure, and that stays so for two
    periods of the check (10 minutes). That is how "two failures in a row" is approximated: the
    documentation has no direct form for it. Off until the user test."""
    period = UPTIME_PERIOD_MIN * MINUTE
    return Policy(
        "availability",
        "GET /health failing",
        (
            Condition(
                name="GET /health failing from more than one location for two periods",
                metric_type="monitoring.googleapis.com/uptime_check/check_passed",
                resource_type="uptime_url",
                window_s=UPTIME_ALIGNMENT_S,
                threshold=1,
                extra=(f'metric.label.check_id="{check_id}"',),
                aligner="ALIGN_NEXT_OLDER",
                reducer="REDUCE_COUNT_FALSE",
                group_by=("resource.label.*",),
                duration_s=2 * period,
            ),
        ),
        runbook(
            "The uptime check of the public service's GET /health failed from more than one "
            "location for two periods in a row, 10 minutes (NFR-PF-5).",
            "section 1 (Cloud Run, Revisions and Metrics), and section 3 if it began with a "
            "deployment",
        ),
        enabled=False,
    )


def uptime_args(values: dict[str, str]) -> list[str]:
    """The flags of `gcloud monitoring uptime create`: HTTPS GET of /health on the public
    service's host, every 5 minutes, 10 seconds to answer, a 2xx expected, the certificate
    checked. --validate-ssl takes its value: given bare, gcloud stops at it."""
    host = config.names(values)["SERVICE_URL"].removeprefix("https://")
    project = values.get("GCP_PROJECT_ID", "")
    return [
        "--resource-type=uptime-url",
        f"--resource-labels=host={host},project_id={project}",
        "--protocol=https",
        f"--path={UPTIME_PATH}",
        "--request-method=get",
        f"--period={UPTIME_PERIOD_MIN}",
        f"--timeout={UPTIME_TIMEOUT_S}",
        "--status-classes=2xx",
        "--validate-ssl=true",
    ]


def budget_name() -> str:
    return PREFIX + "monthly cost"


def budget_args() -> list[str]:
    """The budget's threshold rules, as `gcloud billing budgets create` takes them."""
    return [
        f"--threshold-rule=percent={percent},basis={basis}" for percent, basis in BUDGET_THRESHOLDS
    ]


def project_budgets(budgets: list, values: dict[str, str]) -> list[str]:
    """Of a billing account's budgets, as `gcloud billing budgets list --format=json` prints
    them, the names of this project's: the ones of the budget's display name whose filter names
    the project, by its id or by its number. The display name alone would not tell: it is the
    same in every project, and one account can pay for a throwaway project too
    (docs/decommissioning.md). `displayName` and `budgetFilter.projects` are the Budget API's
    fields; gcloud's reference page does not list them (to confirm on the real project)."""
    if not isinstance(budgets, list):
        raise ValueError("the budgets are not a JSON list")
    keys = ("GCP_PROJECT_ID", "GCP_PROJECT_NUMBER")
    this_project = {f"projects/{values[key]}" for key in keys if values.get(key)}
    return [
        budget["name"]
        for budget in budgets
        if budget.get("displayName") == budget_name()
        and this_project & set(budget.get("budgetFilter", {}).get("projects", []))
    ]


# ------------------------------------------------------------------ the JSON resources


def metric_json(metric: LogMetric) -> dict:
    """The LogMetric resource: a counter (DELTA, INT64), or a distribution of `value_field`."""
    body = {"name": metric.name, "description": metric.description, "filter": metric.filter}
    descriptor = {"metricKind": "DELTA", "valueType": "INT64", "unit": "1"}
    if metric.value_field is not None:
        descriptor.update({"valueType": "DISTRIBUTION", "unit": "ms"})
        body["valueExtractor"] = f"EXTRACT({metric.value_field})"
        body["bucketOptions"] = CHECK_MS_BUCKETS
    if metric.labels:
        body["labelExtractors"] = dict(metric.labels)
        descriptor["labels"] = [
            {"key": key, "valueType": "STRING", "description": f"{key}, from the log entry"}
            for key, _ in metric.labels
        ]
    body["metricDescriptor"] = descriptor
    return body


def series_filter(metric_type: str, resource_type: str, extra: tuple[str, ...]) -> str:
    """An alert's filter: the metric and the resource type, then any narrowing clause."""
    clauses = (f'metric.type="{metric_type}"', f'resource.type="{resource_type}"', *extra)
    return " AND ".join(clauses)


def condition_json(condition: Condition) -> dict:
    aggregation = {
        "alignmentPeriod": f"{condition.window_s}s",
        "perSeriesAligner": condition.aligner,
        "crossSeriesReducer": condition.reducer,
    }
    if condition.group_by:
        aggregation["groupByFields"] = list(condition.group_by)
    threshold = {
        "filter": series_filter(condition.metric_type, condition.resource_type, condition.extra),
        "aggregations": [aggregation],
        "comparison": condition.comparison,
        "thresholdValue": condition.threshold,
        "duration": f"{condition.duration_s}s",
        "trigger": {"count": 1},
    }
    if condition.denominator_type is not None:
        threshold["denominatorFilter"] = series_filter(
            condition.denominator_type, condition.resource_type, condition.denominator_extra
        )
        threshold["denominatorAggregations"] = [dict(aggregation)]
    return {"displayName": condition.name, "conditionThreshold": threshold}


def policy_json(policy: Policy, channels: list[str], enabled: bool | None = None) -> dict:
    """The AlertPolicy resource. `enabled` overrides the policy's own state (the script keeps the
    state a user-test policy was switched to)."""
    return {
        "displayName": policy.display_name,
        "documentation": {"content": policy.documentation, "mimeType": "text/markdown"},
        "combiner": "OR",
        "enabled": policy.enabled if enabled is None else enabled,
        "notificationChannels": list(channels),
        "conditions": [condition_json(condition) for condition in policy.conditions],
    }


# ------------------------------------------------------------------ the command line


def settings() -> dict[str, str]:
    """The env file's values; the project number from the environment when the file lacks it,
    as infra/config.py takes it."""
    values = config.read()
    values["GCP_PROJECT_NUMBER"] = values.get("GCP_PROJECT_NUMBER") or os.environ.get(
        "GCP_PROJECT_NUMBER", ""
    )
    return values


def options(args: list[str]) -> dict[str, str]:
    """--name value pairs."""
    if len(args) % 2 or not all(arg.startswith("--") for arg in args[::2]):
        raise ValueError("options are --name value pairs")
    return {name[2:]: value for name, value in zip(args[::2], args[1::2], strict=True)}


def policy_command(values: dict[str, str], key: str, given: dict[str, str]) -> dict:
    """`policy KEY`: the policy's JSON, with the channels and, if given, the state."""
    if key == "availability":
        # The policy names the uptime check by its id: with an empty one it would watch nothing.
        if not given.get("check-id"):
            raise ValueError("the availability policy needs --check-id, the uptime check's id")
        policy = uptime_policy(given["check-id"])
    else:
        policy = policies(values)[key]
    channels = [name for name in given.get("channels", "").split(",") if name]
    enabled = None if "enabled" not in given else given["enabled"].lower() == "true"
    return policy_json(policy, channels, enabled)


def run(args: list[str], values: dict[str, str], out) -> int:
    command = args[0] if args else ""
    if command == "metrics":
        out.write("".join(f"{name}\n" for name in log_metrics(values)))
    elif command == "metric" and len(args) == 2:
        out.write(json.dumps(metric_json(log_metrics(values)[args[1]]), indent=2) + "\n")
    elif command == "policies":
        out.write("".join(f"{p.key} {p.display_name}\n" for p in policies(values).values()))
    elif command == "policy" and len(args) >= 2:
        body = policy_command(values, args[1], options(args[2:]))
        out.write(json.dumps(body, indent=2) + "\n")
    elif command == "user-test":
        switched = [p for p in policies(values).values() if not p.enabled]
        switched.append(uptime_policy(""))
        out.write("".join(f"{p.key} {p.display_name}\n" for p in switched))
    elif command == "uptime-name":
        out.write(uptime_name() + "\n")
    elif command == "uptime-args":
        out.write("".join(f"{arg}\n" for arg in uptime_args(values)))
    elif command == "budget-name":
        out.write(budget_name() + "\n")
    elif command == "budget-args":
        out.write("".join(f"{arg}\n" for arg in budget_args()))
    elif command == "project-budgets":
        # Bytes, so that the JSON is read as UTF-8 whatever the terminal's encoding is.
        names = project_budgets(json.loads(sys.stdin.buffer.read()), values)
        out.write("".join(f"{name}\n" for name in names))
    else:
        sys.stderr.write(__doc__)
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    return run(args, settings(), sys.stdout)


if __name__ == "__main__":
    sys.exit(main())
