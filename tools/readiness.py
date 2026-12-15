"""The items of the readiness list a machine can read (system design 4.3.5, table 4.12;
docs/readiness.md has the whole list, and the two people who confirm each item).

    python tools/readiness.py --billing-account 0X0X0X-0X0X0X-0X0X0X [--env config/prod.env]

Each item is printed as `ok` or `NOT READY` with the reason, and the exit status is 0 only when
every item is ok. The script asks GitHub through `gh` and Google Cloud through `gcloud`, so it runs
on the machine of a person signed in to both: an administrator of the repository (reading the
branch protection needs one) and an owner of the project with access to the billing account. It
needs the developer's packages (PyYAML) and nothing else.

It changes nothing, anywhere: every command it runs is one of READS, each of which only gets,
lists, describes or views, and `ask` refuses anything else before running it. The command forms
come from Google's reference pages; what they leave unsaid (the fields of an output, the GitHub
side) is marked in the code and listed in docs/readiness.md, to be confirmed on the first real run.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta, timezone

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
# infra/config.py reads the env file; infra/monitoring.py names the alert policies and the budget.
sys.path.insert(0, str(ROOT / "infra"))
import monitoring  # noqa: E402

import config  # noqa: E402

MALAYSIA = timezone(timedelta(hours=8))
NIGHTLY_WORKFLOW = "audit-nightly.yml"
NIGHTS = 7  # item 10: seven nights in a row
# The only commands the script may run, each by the words it starts with; the last word of each
# is what it does. `gh api` sends GET unless a method or a field is given, and ask refuses both.
READS = (
    ("gcloud", "firestore", "databases", "describe"),
    ("gcloud", "firestore", "backups", "schedules", "list"),
    ("gcloud", "firestore", "fields", "ttls", "list"),
    ("gcloud", "monitoring", "policies", "list"),
    ("gcloud", "billing", "budgets", "list"),
    ("gcloud", "run", "services", "describe"),
    ("gcloud", "projects", "describe"),
    ("gh", "run", "list"),
    ("gh", "run", "view"),
    ("gh", "api"),
)
# The flags that turn `gh api` into a request that writes: a method, or a field or a body, which
# make it a POST. A short flag may carry its value (-XPUT), a long one after `=`.
WRITING_SHORT_FLAGS = ("-X", "-f", "-F")
WRITING_LONG_FLAGS = ("--method", "--field", "--raw-field", "--input")

Ask = Callable[[list[str]], str]


class NotReady(Exception):
    """An item is not ready; the message says why."""


# ------------------------------------------------------------------ running a command


def is_read_only(command: list[str]) -> bool:
    """Whether the command is one of READS, and, for `gh api`, a plain GET."""
    if not any(tuple(command[: len(read)]) == read for read in READS):
        return False
    if command[:2] == ["gh", "api"]:
        return not any(writes(word) for word in command)
    return True


def writes(word: str) -> bool:
    """Whether a word of a `gh api` command is one of the flags that make it write."""
    return word.startswith(WRITING_SHORT_FLAGS) or word.split("=", 1)[0] in WRITING_LONG_FLAGS


def run_command(command: list[str]) -> str:
    """Runs a command and returns what it printed; one that fails or cannot be found makes the
    item not ready. Context.read has refused it already unless it is read-only."""
    program = shutil.which(command[0])  # gcloud is gcloud.cmd on Windows
    if program is None:
        raise NotReady(f"{command[0]} is not installed or not on PATH")
    done = subprocess.run(
        [program, *command[1:]], capture_output=True, text=True, timeout=120, check=False
    )
    if done.returncode != 0:
        raise NotReady(f"`{' '.join(command[:4])} ...` failed: {done.stderr.strip()[:300]}")
    return done.stdout


def ask_json(context: Context, command: list[str]):
    """A command's JSON output."""
    text = context.read(command)
    try:
        return json.loads(text or "null")
    except json.JSONDecodeError as error:
        raise NotReady(f"`{' '.join(command[:4])} ...` did not print JSON") from error


# ------------------------------------------------------------------ what the items read


class Context:
    """What the items read: the env file's values, the command runner, the time and the billing
    account."""

    def __init__(self, values: dict[str, str], ask: Ask, now: datetime, billing_account: str):
        self.values, self.ask, self.now, self.billing_account = values, ask, now, billing_account

    def read(self, command: list[str]) -> str:
        """Runs a command through `ask`, after refusing one that is not read-only, so that the
        script changes nothing whoever answers for the commands."""
        if not is_read_only(command):
            raise ValueError(f"not a read-only command: {' '.join(command)}")
        return self.ask(command)

    def value(self, key: str) -> str:
        """A value of the env file that must be set."""
        found = self.values.get(key, "")
        if not found:
            raise NotReady(f"{key} is empty in config/prod.env")
        return found

    def project(self) -> str:
        return self.value("GCP_PROJECT_ID")

    def service(self, name: str) -> dict:
        """A Cloud Run service's description. The output's fields (spec.template...) are those of
        the Knative-style service gcloud prints; not stated on the reference page."""
        command = ["gcloud", "run", "services", "describe", name]
        command += [f"--region={self.value('GCP_REGION')}", f"--project={self.project()}"]
        return ask_json(self, [*command, "--format=json"]) or {}


def ci_check_names() -> set[str]:
    """The names CI's jobs report as checks: each job's `name`, or its id without one."""
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    return {job.get("name", job_id) for job_id, job in workflow["jobs"].items()}


def ttl_groups() -> list[str]:
    """The collection groups CD's database step sets a TTL policy on (`for group in ...`)."""
    text = (ROOT / ".github" / "workflows" / "cd.yml").read_text(encoding="utf-8")
    found = re.search(r"for group in ([a-z_ ]+); do", text)
    if found is None:
        raise ValueError("cd.yml has no `for group in ...` loop of TTL policies")
    return found.group(1).split()


# ------------------------------------------------------------------ the items


def freeze_is_on(context: Context) -> None:
    """Item 13 (4.1.9): the backend, the model manifest and the scoring parameters are frozen."""
    if context.values.get("FREEZE") != "true":
        raise NotReady("FREEZE is not true in config/prod.env")


def branch_is_protected(context: Context) -> None:
    """Table 4.12, NFR-MT-2: a merge into main needs a review and CI. The fields are those of
    GitHub's REST API for a branch's protection (not in the files of checked command forms)."""
    repository = context.value("GITHUB_REPOSITORY")
    command = ["gh", "api", f"repos/{repository}/branches/main/protection"]
    protection = ask_json(context, command) or {}
    reviews = protection.get("required_pull_request_reviews") or {}
    problems = []
    if reviews.get("required_approving_review_count", 0) < 1:
        problems.append("no review is required")
    status = protection.get("required_status_checks") or {}
    required = set(status.get("contexts", []))
    required |= {check.get("context") for check in status.get("checks", [])}
    missing = sorted(ci_check_names() - required)
    if missing:
        problems.append("CI's jobs not required: " + ", ".join(missing))
    if problems:
        raise NotReady("; ".join(problems))


def malaysian_day(timestamp: str) -> date:
    """The Malaysian day of a time GitHub gives, such as 2026-11-30T17:30:12Z."""
    try:
        moment = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError as error:
        raise NotReady(f"a run's time is not one: {timestamp!r}") from error
    return moment.astimezone(MALAYSIA).date()


def nights_that_count(runs: list[dict], today: date) -> list[date]:
    """The last seven nights, newest first. A night is the Malaysian day a run started on;
    tonight counts once a run has started, so a failure tonight breaks the streak and a run
    not started yet does not."""
    started = {malaysian_day(run["createdAt"]) for run in runs}
    latest = today if today in started else today - timedelta(days=1)
    return [latest - timedelta(days=back) for back in range(NIGHTS)]


def nights_missing(runs: list[dict], today: date, checked: Callable[[dict], bool]) -> list[date]:
    """The nights of the last seven without a scheduled run that succeeded and really checked.
    `checked` says whether a run's check step itself ran; it is asked only for a successful run
    of a night that counts and has not passed yet."""
    nights = nights_that_count(runs, today)
    passed: set[date] = set()
    for run in runs:
        night = malaysian_day(run["createdAt"])
        if night not in nights or night in passed:
            continue
        if run.get("conclusion") == "success" and checked(run):
            passed.add(night)
    return [night for night in nights if night not in passed]


def check_step_name() -> str:
    """The name of the step of the nightly workflow that runs the check, read from the workflow
    itself."""
    path = ROOT / ".github" / "workflows" / NIGHTLY_WORKFLOW
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    for job in workflow["jobs"].values():
        for step in job["steps"]:
            if "tools/verify_audit.py" in str(step.get("run", "")):
                return step["name"]
    raise ValueError(f"{NIGHTLY_WORKFLOW} has no step that runs tools/verify_audit.py")


def check_ran(context: Context, repository: str, run: dict) -> bool:
    """Whether the check step of a run itself succeeded. While a value the check needs is empty
    the workflow skips the step and still ends as a success (it does nothing then); such a night
    is not a check that passed. The fields of `gh run view --json=jobs` (jobs, steps, name,
    conclusion) are not in the files of checked command forms."""
    command = ["gh", "run", "view", str(run["databaseId"]), f"--repo={repository}", "--json=jobs"]
    viewed = ask_json(context, command) or {}
    wanted = check_step_name()
    steps = [step for job in viewed.get("jobs") or [] for step in job.get("steps") or []]
    return any(step.get("name") == wanted and step.get("conclusion") == "success" for step in steps)


def audit_passed_seven_nights(context: Context) -> None:
    """Item 10: the nightly audit check passed seven nights in a row. Only scheduled runs count,
    and only those whose check step ran (check_ran). The fields of `gh run list --json` are not
    in the files of checked command forms."""
    repository = context.value("GITHUB_REPOSITORY")
    command = ["gh", "run", "list", f"--repo={repository}", f"--workflow={NIGHTLY_WORKFLOW}"]
    command += ["--event=schedule", "--limit=30", "--json=conclusion,createdAt,databaseId"]
    runs = ask_json(context, command) or []
    today = context.now.astimezone(MALAYSIA).date()
    missing = nights_missing(runs, today, lambda run: check_ran(context, repository, run))
    if missing:
        days = ", ".join(night.isoformat() for night in missing)
        raise NotReady(f"no nightly audit check that ran and passed on {days}")


def backups_are_on(context: Context) -> None:
    """Item 4 (4.2.5), the half a machine can read: point-in-time recovery is on and a daily
    backup schedule exists, on the database the service uses. The output's fields
    (pointInTimeRecoveryEnablement, dailyRecurrence) are the REST resources'; the describe form
    is the one infra/01-project.sh uses, not in the files of checked command forms."""
    database, project = context.value("FIRESTORE_DATABASE"), context.project()
    where = [f"--database={database}", f"--project={project}", "--format=json"]
    described = ask_json(context, ["gcloud", "firestore", "databases", "describe", *where])
    schedules = ask_json(context, ["gcloud", "firestore", "backups", "schedules", "list", *where])
    problems = []
    if (described or {}).get("pointInTimeRecoveryEnablement") != "POINT_IN_TIME_RECOVERY_ENABLED":
        problems.append(f"point-in-time recovery is off on {database}")
    if not any("dailyRecurrence" in schedule for schedule in schedules or []):
        problems.append(f"no daily backup schedule on {database}")
    if problems:
        raise NotReady("; ".join(problems))


def ttl_is_active(context: Context) -> None:
    """Table 4.12, NFR-PR-2: the TTL policy on expires_at is active on every collection group CD
    sets one on. The output's fields (name, ttlConfig.state) are the REST Field's; CD reads the
    same state."""
    database, project = context.value("FIRESTORE_DATABASE"), context.project()
    inactive = []
    for group in ttl_groups():
        command = ["gcloud", "firestore", "fields", "ttls", "list", f"--collection-group={group}"]
        command += [f"--database={database}", f"--project={project}", "--format=json"]
        fields = ask_json(context, command) or []
        if not any(
            field.get("name", "").endswith("/fields/expires_at")
            and (field.get("ttlConfig") or {}).get("state") == "ACTIVE"
            for field in fields
        ):
            inactive.append(group)
    if inactive:
        raise NotReady("no active TTL policy on expires_at in " + ", ".join(inactive))


def alerts_exist(context: Context) -> None:
    """Item 3, the half a machine can read: every alert policy infra/monitoring.py names exists,
    once, and is on: the two of the user test, which are made switched off, and every other,
    which a drill may have left switched off. The names come from monitoring.py itself."""
    command = ["gcloud", "monitoring", "policies", "list", f"--project={context.project()}"]
    held = ask_json(context, [*command, "--format=json"]) or []
    by_name: dict[str, list[dict]] = {}
    for policy in held:
        by_name.setdefault(policy.get("displayName", ""), []).append(policy)
    named = list(monitoring.policies(context.values).values()) + [monitoring.uptime_policy("")]
    problems = []
    for policy in named:
        count = len(by_name.get(policy.display_name, []))
        if count != 1:
            problems.append(f'"{policy.display_name}": {count} policies of that name')
    for policy in named:
        found = by_name.get(policy.display_name, [])
        if found and not all(each.get("enabled") is True for each in found):
            # monitoring.py makes the user test's two switched off; `apply` switches the rest on.
            command = "apply" if policy.enabled else "user-test on"
            problems.append(f'"{policy.display_name}" is off (infra/06-monitoring.sh {command})')
    if problems:
        raise NotReady("; ".join(problems))


def project_number(context: Context) -> str:
    """The project's number, the second form a budget may name the project by: from the env
    file, or from the project when the file has none (the form infra/lib.sh uses)."""
    project = context.project()
    number = context.values.get("GCP_PROJECT_NUMBER", "")
    if not number:
        command = ["gcloud", "projects", "describe", project, "--format=json"]
        number = (ask_json(context, command) or {}).get("projectNumber", "")
    if not number:
        raise NotReady(f"the number of the project {project} could not be read")
    return number


def budget_exists(context: Context) -> None:
    """Item 9 (R6): the monthly budget infra/06-monitoring.sh makes exists, for this project: the
    billing account may hold a budget of the same name for another project. Which budget is this
    project's is infra/monitoring.py's word (project_budgets), as it is the script's: the fields
    it reads are the API's, since the list page does not document its output."""
    if not context.billing_account:
        raise NotReady("no --billing-account given")
    command = ["gcloud", "billing", "budgets", "list"]
    command += [f"--billing-account={context.billing_account}", "--format=json"]
    budgets = ask_json(context, command) or []
    name = monitoring.budget_name()
    if not any(budget.get("displayName") == name for budget in budgets):
        raise NotReady(f'no budget named "{name}"')
    project = {"GCP_PROJECT_ID": context.project(), "GCP_PROJECT_NUMBER": project_number(context)}
    if not monitoring.project_budgets(budgets, project):
        raise NotReady(f'the budget named "{name}" is not for the project {context.project()}')


def one_instance_stays_up(context: Context) -> None:
    """Table 4.12, NFR-PF-5: the public service keeps one instance during the user test, in the
    running service and in config/prod.env (or the next deployment would set it back). The
    annotation autoscaling.knative.dev/minScale is not stated on the reference page."""
    problems = []
    if context.values.get("CLOUD_RUN_MIN_INSTANCES") != "1":
        problems.append("CLOUD_RUN_MIN_INSTANCES is not 1 in config/prod.env")
    service = context.service(context.value("CLOUD_RUN_SERVICE"))
    template = (service.get("spec") or {}).get("template") or {}
    annotations = (template.get("metadata") or {}).get("annotations") or {}
    if annotations.get("autoscaling.knative.dev/minScale") != "1":
        problems.append("the running public service's minimum of instances is not 1")
    if problems:
        raise NotReady("; ".join(problems))


def secret_problems(service: dict, secrets: tuple[str, ...]) -> list[str]:
    """What is wrong with one service's secrets (4.1.7): a secret held as a plain variable, one of
    its secrets not taken from Secret Manager, a secret it must not have, or one no service reads
    any more, which a revision deployed before still gives it."""
    template = (service.get("spec") or {}).get("template") or {}
    containers = (template.get("spec") or {}).get("containers") or [{}]
    variables = {entry.get("name"): entry for entry in containers[0].get("env", [])}
    wanted = {config.SECRETS[name]: name for name in secrets}
    problems = []
    for variable in config.SECRETS.values():
        entry = variables.get(variable)
        if entry is None:
            if variable in wanted:
                problems.append(f"{variable} is not given")
            continue
        if "value" in entry:
            problems.append(f"{variable} is a plain variable")
            continue
        reference = (entry.get("valueFrom") or {}).get("secretKeyRef") or {}
        if variable not in wanted:
            problems.append(f"{variable} must not be given to this service")
        elif reference.get("name") != wanted[variable]:
            problems.append(f"{variable} does not come from the secret {wanted[variable]}")
    problems += [
        f"{variable} is still given, though no service reads it (the next deployment drops it)"
        for variable in config.RETIRED_SECRETS.values()
        if variable in variables
    ]
    return problems


def secrets_come_from_secret_manager(context: Context) -> None:
    """Table 4.12, NFR-SC-2: each service takes its secrets from Secret Manager and holds none as
    a plain variable. The fields (env, valueFrom.secretKeyRef) are not stated on the reference
    page."""
    services = (
        (context.value("CLOUD_RUN_SERVICE"), config.PUBLIC_SECRETS),
        (context.value("CLOUD_RUN_JOBS_SERVICE"), config.JOBS_SECRETS),
    )
    problems = []
    for name, secrets in services:
        problems += [
            f"{name}: {problem}" for problem in secret_problems(context.service(name), secrets)
        ]
    if problems:
        raise NotReady("; ".join(problems))


# In the order of docs/readiness.md: the list's items, then the readiness checks of table 4.12.
ITEMS = (
    ("item 3: the alert policies exist and the user test's two are on", alerts_exist),
    ("item 4: point-in-time recovery and the daily backups are on", backups_are_on),
    ("item 9: the budget is set", budget_exists),
    ("item 10: the nightly audit check passed seven nights in a row", audit_passed_seven_nights),
    (
        "item 13: the backend, the model manifest and the scoring parameters are frozen",
        freeze_is_on,
    ),
    ("NFR-MT-2: main needs a review and CI's jobs to merge", branch_is_protected),
    ("NFR-PF-5: the public service keeps one instance", one_instance_stays_up),
    ("NFR-PR-2: the TTL policies are active", ttl_is_active),
    ("NFR-SC-2: the services' secrets come from Secret Manager", secrets_come_from_secret_manager),
)


def check(context: Context, out) -> int:
    """Every item, one line each; 0 when every one is ok, 1 otherwise."""
    ready = True
    for title, item in ITEMS:
        try:
            item(context)
        except NotReady as reason:
            ready = False
            out.write(f"NOT READY  {title}: {reason}\n")
        except (AttributeError, IndexError, KeyError, TypeError) as error:
            # An answer that is not in the form the item reads: never taken for ready.
            ready = False
            out.write(f"NOT READY  {title}: an answer was not in the expected form ({error!r})\n")
        else:
            out.write(f"ok         {title}\n")
    out.write("ready\n" if ready else "not ready: see the items above\n")
    return 0 if ready else 1


def main(argv: list[str] | None = None, ask: Ask = run_command, now: datetime | None = None) -> int:
    """`ask` and `now` are for the tests, which answer for gh and gcloud."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--env", type=pathlib.Path, default=config.PROD_ENV, help="the env file")
    parser.add_argument("--billing-account", default="", help="the billing account's id")
    args = parser.parse_args(argv)
    context = Context(config.read(args.env), ask, now or datetime.now(UTC), args.billing_account)
    return check(context, sys.stdout)


if __name__ == "__main__":
    sys.exit(main())
