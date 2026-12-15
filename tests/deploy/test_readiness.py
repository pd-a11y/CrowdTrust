"""The readiness script (system design 4.3.5, table 4.12; tools/readiness.py): each item a machine
can read is ok on the answers of a project that is ready, and NOT READY, with its reason, when one
answer says otherwise. `gh` and `gcloud` are answered here from recorded answers, so nothing
reaches GitHub or Google Cloud, and every command the script asks for is checked to be one that
only reads."""

import copy
import importlib.util
import json
import pathlib
import re
from datetime import UTC, date, datetime

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def load(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


readiness = load("readiness", ROOT / "tools" / "readiness.py")
monitoring = readiness.monitoring
config = readiness.config

# 11:00 in Malaysia on 10 December: the night's check (01:30) has run.
NOW = datetime(2026, 12, 10, 3, 0, tzinfo=UTC)
ACCOUNT = "0X0X0X-0X0X0X-0X0X0X"
NUMBER = "123456789012"


def ready_values() -> dict[str, str]:
    values = config.read()
    values.update(
        {
            "GCP_PROJECT_ID": "crowdtrust-test",
            "GCP_PROJECT_NUMBER": NUMBER,
            "FREEZE": "true",
            "CLOUD_RUN_MIN_INSTANCES": "1",
        }
    )
    return values


def service(secrets: tuple[str, ...], min_scale: str = "1") -> dict:
    """A Cloud Run service as `run services describe --format=json` prints it."""
    env = [{"name": "LOG_LEVEL", "value": "INFO"}]
    env += [
        {
            "name": config.SECRETS[name],
            "valueFrom": {"secretKeyRef": {"name": name, "key": "latest"}},
        }
        for name in secrets
    ]
    return {
        "spec": {
            "template": {
                "metadata": {"annotations": {"autoscaling.knative.dev/minScale": min_scale}},
                "spec": {"containers": [{"image": "api", "env": env}]},
            }
        }
    }


def nightly_run(day: int, conclusion: str = "success") -> dict:
    """A scheduled run of the nightly check, started at 01:30 in Malaysia on `day` December;
    its number is the day's."""
    return {
        "conclusion": conclusion,
        "createdAt": f"2026-12-{day - 1:02d}T17:30:05Z",
        "databaseId": day,
    }


def viewed(check: str = "success") -> dict:
    """What `gh run view --json=jobs` gives for a run of the nightly workflow whose check step
    ended as `check`: skipped when a value the check needs was empty."""
    steps = [
        {
            "name": "The configuration; nothing to check while a value is empty",
            "conclusion": "success",
        },
        {"name": readiness.check_step_name(), "conclusion": check},
    ]
    return {"jobs": [{"name": "the outsider's check of yesterday", "steps": steps}]}


def ready_answers() -> dict:
    """What a project that is ready answers, by what is asked."""
    named = list(monitoring.policies(ready_values()).values()) + [monitoring.uptime_policy("")]
    return {
        "protection": {
            "required_pull_request_reviews": {"required_approving_review_count": 1},
            "required_status_checks": {"contexts": sorted(readiness.ci_check_names())},
        },
        "runs": [nightly_run(day) for day in range(10, 3, -1)],
        "views": {day: viewed() for day in range(1, 32)},
        "project": {"projectId": "crowdtrust-test", "projectNumber": NUMBER},
        "database": {"pointInTimeRecoveryEnablement": "POINT_IN_TIME_RECOVERY_ENABLED"},
        "schedules": [{"retention": "1209600s", "dailyRecurrence": {}}],
        "ttls": {
            group: [
                {
                    "name": f"projects/p/databases/(default)/collectionGroups/{group}"
                    "/fields/expires_at",
                    "ttlConfig": {"state": "ACTIVE"},
                }
            ]
            for group in readiness.ttl_groups()
        },
        "policies": [{"displayName": policy.display_name, "enabled": True} for policy in named],
        "budgets": [
            {
                "name": "billingAccounts/an-account/budgets/a-budget",
                "displayName": monitoring.budget_name(),
                "budgetFilter": {"projects": [f"projects/{NUMBER}"]},
            }
        ],
        "services": {
            "crowdtrust-api": service(config.PUBLIC_SECRETS),
            "crowdtrust-jobs": service(config.JOBS_SECRETS, min_scale="0"),
        },
    }


def flags(command: list[str]) -> dict[str, str]:
    return dict(word[2:].split("=", 1) for word in command if word.startswith("--") and "=" in word)


class Answers:
    """`ask` for the script: answers each command from `held`, records it, and fails a command
    that is not read-only, so a test sees it even if the script stopped checking."""

    def __init__(self, held: dict, failing: str | None = None):
        self.held, self.failing, self.calls = held, failing, []

    def __call__(self, command: list[str]) -> str:
        assert readiness.is_read_only(command), command
        self.calls.append(command)
        words = " ".join(command[:5])
        if self.failing and self.failing in words:
            raise readiness.NotReady(f"`{words}` failed: PERMISSION_DENIED")
        given = flags(command)
        if words.startswith("gh api"):
            assert command[2] == "repos/pd-a11y/CrowdTrust/branches/main/protection"
            return json.dumps(self.held["protection"])
        if words.startswith("gh run list"):
            assert given["workflow"] == "audit-nightly.yml" and given["event"] == "schedule"
            assert given["json"] == "conclusion,createdAt,databaseId"
            return json.dumps(self.held["runs"])
        if words.startswith("gh run view"):
            assert given["repo"] == "pd-a11y/CrowdTrust" and given["json"] == "jobs"
            return json.dumps(self.held["views"][int(command[3])])
        if words.startswith("gcloud projects describe"):
            assert command[3] == "crowdtrust-test" and given["format"] == "json"
            return json.dumps(self.held["project"])
        assert given["format"] == "json", command
        if words.startswith("gcloud firestore databases describe"):
            assert given["database"] == "(default)" and given["project"] == "crowdtrust-test"
            return json.dumps(self.held["database"])
        if words.startswith("gcloud firestore backups schedules list"):
            assert given["database"] == "(default)"
            return json.dumps(self.held["schedules"])
        if words.startswith("gcloud firestore fields ttls list"):
            return json.dumps(self.held["ttls"].get(given["collection-group"], []))
        if words.startswith("gcloud monitoring policies list"):
            return json.dumps(self.held["policies"])
        if words.startswith("gcloud billing budgets list"):
            assert given["billing-account"] == ACCOUNT
            return json.dumps(self.held["budgets"])
        if words.startswith("gcloud run services describe"):
            assert given["region"] == "asia-southeast1"
            return json.dumps(self.held["services"][command[4]])
        raise AssertionError(f"not answered: {command}")


def run(tmp_path, capsys, held=None, values=None, failing=None, account=ACCOUNT):
    """The script on the env file `values` and the answers `held`: its exit status, its lines
    by item, and the commands it asked for."""
    env = tmp_path / "prod.env"
    chosen = ready_values() if values is None else values
    env.write_text("".join(f"{key}={value}\n" for key, value in chosen.items()), encoding="utf-8")
    answers = Answers(ready_answers() if held is None else held, failing)
    code = readiness.main(["--env", str(env), "--billing-account", account], answers, NOW)
    lines = capsys.readouterr().out.splitlines()
    by_item = {}
    for line in lines[:-1]:
        for title, _ in readiness.ITEMS:
            if title in line:
                by_item[title.split(":")[0]] = line
    return code, by_item, answers.calls


def changed(change) -> dict:
    held = copy.deepcopy(ready_answers())
    change(held)
    return held


# ---------------------------------------------------------------- every item ok


def test_a_project_that_is_ready_passes_every_item(tmp_path, capsys):
    code, lines, calls = run(tmp_path, capsys)
    assert code == 0
    assert set(lines) == {title.split(":")[0] for title, _ in readiness.ITEMS}
    assert all(line.startswith("ok ") for line in lines.values()), lines
    assert all(readiness.is_read_only(command) for command in calls)


# ---------------------------------------------------------------- each item failing


def no_review(held):
    held["protection"]["required_pull_request_reviews"] = None


def one_check_less(held):
    held["protection"]["required_status_checks"]["contexts"].remove("node (Windows)")


def checks_by_app(held):
    """The newer form of the same rule: `checks`, each with its `context`, and no `contexts`."""
    names = held["protection"]["required_status_checks"].pop("contexts")
    held["protection"]["required_status_checks"]["checks"] = [{"context": n} for n in names]


def a_failed_night(held):
    held["runs"][3] = nightly_run(7, "failure")


def a_missing_night(held):
    del held["runs"][2]


def a_night_that_checked_nothing(held):
    """A value the check needs was empty on the night of the 6th: the run ended as a success
    with its check step skipped."""
    held["views"][6] = viewed("skipped")


def a_night_whose_run_is_another_workflows(held):
    """The run's jobs hold no step of the check's name."""
    held["views"][5] = {
        "jobs": [{"name": "another", "steps": [{"name": "x", "conclusion": "success"}]}]
    }


def a_night_from_before_the_check_step_had_its_name(held):
    """The check step is found by the name the workflow gives it now: a run from before the step
    was named so does not count, and the seven nights start again at a rename."""
    view = viewed()
    view["jobs"][0]["steps"][1]["name"] = "Steps 1 to 4, for yesterday in Malaysia"
    held["views"][4] = view


def a_time_that_is_not_one(held):
    held["runs"][1]["createdAt"] = "yesterday"


def pitr_off(held):
    held["database"]["pointInTimeRecoveryEnablement"] = "POINT_IN_TIME_RECOVERY_DISABLED"


def weekly_backups_only(held):
    held["schedules"] = [{"retention": "1209600s", "weeklyRecurrence": {"day": "SUNDAY"}}]


def ttl_creating(held):
    held["ttls"]["rate_limits"][0]["ttlConfig"]["state"] = "CREATING"


def ttl_on_another_field(held):
    held["ttls"]["users"][0]["name"] = held["ttls"]["users"][0]["name"].replace(
        "expires_at", "deleted_at"
    )


def a_policy_missing(held):
    held["policies"].pop(0)


def a_policy_twice(held):
    held["policies"].append(dict(held["policies"][0]))


def user_test_alert_off(held):
    for policy in held["policies"]:
        if policy["displayName"] == monitoring.uptime_policy("").display_name:
            policy["enabled"] = False


def another_alert_off(held):
    """An alert that is always on, switched off for a drill and left so."""
    always_on = next(iter(monitoring.policies(ready_values()).values()))
    assert always_on.enabled
    for policy in held["policies"]:
        if policy["displayName"] == always_on.display_name:
            policy["enabled"] = False


def another_budget(held):
    held["budgets"] = [{"displayName": "someone else's budget"}]


def a_budget_of_another_project(held):
    """The same name, made for a throwaway project on the same billing account."""
    held["budgets"][0]["budgetFilter"] = {"projects": ["projects/999999999999"]}


def a_budget_of_every_project(held):
    """No project named: the budget is the whole billing account's, not this project's."""
    del held["budgets"][0]["budgetFilter"]


def policies_in_another_form(held):
    """An answer that is no list of policies."""
    held["policies"] = {"error": "unexpected"}


def runs_without_their_time(held):
    del held["runs"][0]["createdAt"]


def scaled_to_zero(held):
    held["services"]["crowdtrust-api"] = service(config.PUBLIC_SECRETS, min_scale="0")


def a_plain_secret(held):
    env = held["services"]["crowdtrust-api"]["spec"]["template"]["spec"]["containers"][0]["env"]
    env[1] = {"name": env[1]["name"], "value": "not a secret's reference"}


def a_secret_missing(held):
    held["services"]["crowdtrust-jobs"] = service(config.JOBS_SECRETS[:-1], min_scale="0")


def a_secret_too_many(held):
    """4.1.7: the signing key never reaches the public service."""
    held["services"]["crowdtrust-api"] = service(config.JOBS_SECRETS)


def from_another_secret(held):
    env = held["services"]["crowdtrust-api"]["spec"]["template"]["spec"]["containers"][0]["env"]
    env[1]["valueFrom"]["secretKeyRef"]["name"] = "some-other-secret"


def a_retired_secret_still_given(held):
    """4.1.8.5: no service reads the key the posts' pseudonyms were once derived from; a revision
    deployed before still gives it to the service."""
    env = held["services"]["crowdtrust-api"]["spec"]["template"]["spec"]["containers"][0]["env"]
    reference = {"secretKeyRef": {"name": "audit-hmac-key", "key": "latest"}}
    env.append({"name": "AUDIT_HMAC_KEY", "valueFrom": reference})


@pytest.mark.parametrize(
    "change, item, reason",
    [
        (no_review, "NFR-MT-2", "no review is required"),
        (one_check_less, "NFR-MT-2", "CI's jobs not required: node (Windows)"),
        (a_failed_night, "item 10", "no nightly audit check that ran and passed on 2026-12-07"),
        (a_missing_night, "item 10", "2026-12-08"),
        (a_night_that_checked_nothing, "item 10", "ran and passed on 2026-12-06"),
        (a_night_whose_run_is_another_workflows, "item 10", "ran and passed on 2026-12-05"),
        (a_night_from_before_the_check_step_had_its_name, "item 10", "passed on 2026-12-04"),
        (a_time_that_is_not_one, "item 10", "a run's time is not one: 'yesterday'"),
        (runs_without_their_time, "item 10", "an answer was not in the expected form"),
        (policies_in_another_form, "item 3", "an answer was not in the expected form"),
        (pitr_off, "item 4", "point-in-time recovery is off on (default)"),
        (weekly_backups_only, "item 4", "no daily backup schedule on (default)"),
        (ttl_creating, "NFR-PR-2", "no active TTL policy on expires_at in rate_limits"),
        (ttl_on_another_field, "NFR-PR-2", "in users"),
        (a_policy_missing, "item 3", "0 policies of that name"),
        (a_policy_twice, "item 3", "2 policies of that name"),
        (user_test_alert_off, "item 3", "is off (infra/06-monitoring.sh user-test on)"),
        (another_alert_off, "item 3", "is off (infra/06-monitoring.sh apply)"),
        (another_budget, "item 9", 'no budget named "CrowdTrust: monthly cost"'),
        (a_budget_of_another_project, "item 9", "is not for the project crowdtrust-test"),
        (a_budget_of_every_project, "item 9", "is not for the project crowdtrust-test"),
        (scaled_to_zero, "NFR-PF-5", "the running public service's minimum of instances is not 1"),
        (a_plain_secret, "NFR-SC-2", "crowdtrust-api: FACTCHECK_API_KEY is a plain variable"),
        (a_secret_missing, "NFR-SC-2", "crowdtrust-jobs: FACTCHECK_API_KEY is not given"),
        (a_secret_too_many, "NFR-SC-2", "CHAIN_PRIVATE_KEY must not be given to this service"),
        (from_another_secret, "NFR-SC-2", "does not come from the secret factcheck-api-key"),
        (
            a_retired_secret_still_given,
            "NFR-SC-2",
            "crowdtrust-api: AUDIT_HMAC_KEY is still given, though no service reads it",
        ),
    ],
)
def test_an_answer_that_is_not_ready_fails_its_item_with_the_reason(
    tmp_path, capsys, change, item, reason
):
    code, lines, _ = run(tmp_path, capsys, held=changed(change))
    assert code == 1
    assert lines[item].startswith("NOT READY ") and reason in lines[item], lines[item]
    others = [line for name, line in lines.items() if name != item]
    assert all(line.startswith("ok ") for line in others), others


def test_the_newer_form_of_the_required_checks_is_read_too(tmp_path, capsys):
    code, lines, _ = run(tmp_path, capsys, held=changed(checks_by_app))
    assert code == 0 and lines["NFR-MT-2"].startswith("ok ")


@pytest.mark.parametrize(
    "key, value, item, reason",
    [
        ("FREEZE", "false", "item 13", "FREEZE is not true"),
        ("CLOUD_RUN_MIN_INSTANCES", "0", "NFR-PF-5", "CLOUD_RUN_MIN_INSTANCES is not 1"),
    ],
)
def test_a_value_of_the_env_file_that_is_not_ready_fails_its_item(
    tmp_path, capsys, key, value, item, reason
):
    code, lines, _ = run(tmp_path, capsys, values={**ready_values(), key: value})
    assert code == 1
    assert lines[item].startswith("NOT READY ") and reason in lines[item]


def test_without_a_project_every_item_in_the_cloud_is_not_ready(tmp_path, capsys):
    code, lines, calls = run(tmp_path, capsys, values={**ready_values(), "GCP_PROJECT_ID": ""})
    assert code == 1
    for item in ("item 3", "item 4", "NFR-PF-5", "NFR-PR-2", "NFR-SC-2"):
        assert "GCP_PROJECT_ID is empty in config/prod.env" in lines[item], item
    assert not any(command[0] == "gcloud" and "--project=" in command for command in calls)


def test_a_budget_that_names_the_project_by_its_id_counts(tmp_path, capsys):
    def by_id(held):
        held["budgets"][0]["budgetFilter"] = {"projects": ["projects/crowdtrust-test"]}

    code, lines, _ = run(tmp_path, capsys, held=changed(by_id))
    assert code == 0 and lines["item 9"].startswith("ok ")


def test_the_projects_number_is_asked_for_when_the_env_file_has_none(tmp_path, capsys):
    values = {**ready_values(), "GCP_PROJECT_NUMBER": ""}
    code, lines, calls = run(tmp_path, capsys, values=values)
    assert code == 0 and lines["item 9"].startswith("ok ")
    assert ["gcloud", "projects", "describe", "crowdtrust-test", "--format=json"] in calls
    # With the number in the file, the project is not asked.
    _, _, calls = run(tmp_path, capsys)
    assert not any(command[:3] == ["gcloud", "projects", "describe"] for command in calls)


def test_a_number_that_cannot_be_read_is_the_reason_given(tmp_path, capsys):
    """The budget names the project by its number: without the number, "not for the project"
    would be the wrong reason."""

    def no_number(held):
        del held["project"]["projectNumber"]

    values = {**ready_values(), "GCP_PROJECT_NUMBER": ""}
    code, lines, _ = run(tmp_path, capsys, held=changed(no_number), values=values)
    assert code == 1
    assert "the number of the project crowdtrust-test could not be read" in lines["item 9"]


def test_without_a_billing_account_the_budget_is_not_ready(tmp_path, capsys):
    code, lines, _ = run(tmp_path, capsys, account="")
    assert code == 1 and "no --billing-account given" in lines["item 9"]


def test_a_command_that_fails_makes_its_item_not_ready_and_the_others_go_on(tmp_path, capsys):
    code, lines, _ = run(tmp_path, capsys, failing="gcloud billing budgets")
    assert code == 1
    assert "PERMISSION_DENIED" in lines["item 9"]
    assert lines["item 10"].startswith("ok ")


def test_the_last_line_says_whether_everything_is_ready(tmp_path, capsys):
    assert run(tmp_path, capsys)[0] == 0
    env = tmp_path / "prod.env"
    readiness.main(["--env", str(env), "--billing-account", ACCOUNT], Answers(ready_answers()), NOW)
    assert capsys.readouterr().out.splitlines()[-1] == "ready"


# ---------------------------------------------------------------- the nights


def nights(runs, today=date(2026, 12, 10), checked=lambda run: True):
    return readiness.nights_missing(runs, today, checked)


def test_seven_successful_nights_in_a_row_are_enough():
    assert nights([nightly_run(day) for day in range(4, 11)]) == []


def test_tonight_counts_only_once_its_run_has_started():
    """Before 01:30 the last seven nights end yesterday; after it, tonight."""
    assert nights([nightly_run(day) for day in range(3, 10)]) == []
    started = [nightly_run(10, "")] + [nightly_run(day) for day in range(3, 10)]
    assert nights(started) == [date(2026, 12, 10)]
    failed = [nightly_run(10, "failure")] + [nightly_run(day) for day in range(3, 10)]
    assert nights(failed) == [date(2026, 12, 10)]


def test_a_night_is_the_malaysian_day_its_run_started_on():
    assert readiness.malaysian_day("2026-12-09T17:30:05Z") == date(2026, 12, 10)
    assert readiness.malaysian_day("2026-12-09T15:59:59Z") == date(2026, 12, 9)


def test_a_rerun_that_succeeded_makes_its_night_pass():
    runs = [nightly_run(day) for day in range(4, 11)] + [nightly_run(6, "failure")]
    assert nights(runs) == []


def test_a_successful_run_that_did_not_check_does_not_make_its_night_pass():
    """While a value the check needs is empty, the workflow ends as a success having checked
    nothing: such nights do not count toward the seven."""
    runs = [nightly_run(day) for day in range(4, 11)]
    assert nights(runs, checked=lambda run: run["databaseId"] != 6) == [date(2026, 12, 6)]
    # A second run of that night, which did check, makes it pass.
    again = {**nightly_run(6), "databaseId": 60}
    assert nights([*runs, again], checked=lambda run: run["databaseId"] != 6) == []


def test_only_a_successful_run_of_a_night_that_counts_is_looked_into_and_once_a_night():
    asked = []

    def checked(run):
        asked.append(run["databaseId"])
        return True

    # A failed first run of the 9th, nine nights of which seven count, and a second run of the 8th.
    runs = [nightly_run(9, "failure")] + [nightly_run(day) for day in range(2, 11)]
    runs += [{**nightly_run(8), "databaseId": 80}]
    assert nights(runs, checked=checked) == []
    assert sorted(asked) == [4, 5, 6, 7, 8, 9, 10]


def test_the_checks_step_is_named_by_the_workflow_itself():
    """Item 10 looks for the step by the name the workflow gives it now, which cites the figure of
    the four steps, figure 4.9 (the audit trail)."""
    workflow = (ROOT / ".github" / "workflows" / "audit-nightly.yml").read_text(encoding="utf-8")
    name = readiness.check_step_name()
    assert name == "Steps 1 to 4 of figure 4.9, for yesterday in Malaysia"
    assert f"- name: {name}\n" in workflow
    assert "tools/verify_audit.py" in workflow.split(f"- name: {name}\n", 1)[1]


def test_fewer_than_seven_nights_are_not_enough():
    assert nights([nightly_run(day) for day in range(8, 11)]) == [
        date(2026, 12, 7),
        date(2026, 12, 6),
        date(2026, 12, 5),
        date(2026, 12, 4),
    ]


# ---------------------------------------------------------------- it changes nothing


def test_every_command_the_script_may_run_only_reads():
    allowed = {"get", "list", "describe", "view"}
    for read in readiness.READS:
        assert read[0] in ("gh", "gcloud"), read
        assert read[-1] in allowed or read == ("gh", "api"), read


@pytest.mark.parametrize(
    "command",
    [
        ["gcloud", "run", "services", "update", "crowdtrust-api", "--min-instances=1"],
        ["gcloud", "firestore", "databases", "update", "--enable-pitr"],
        ["gcloud", "monitoring", "policies", "delete", "x"],
        ["gh", "api", "-X", "PUT", "repos/a/b/branches/main/protection"],
        ["gh", "api", "--method=DELETE", "repos/a/b/branches/main/protection"],
        ["gh", "api", "-XPATCH", "repos/a/b"],
        # A field turns gh api into a POST.
        ["gh", "api", "repos/a/b/issues", "-f", "title=x"],
        ["gh", "api", "repos/a/b/issues", "--input", "body.json"],
        ["gh", "run", "rerun", "1"],
        ["bash", "-c", "gcloud run services list"],
    ],
)
def test_a_command_that_could_change_something_is_refused_before_it_runs(command):
    assert not readiness.is_read_only(command)
    calls = []
    context = readiness.Context({}, calls.append, NOW, "")
    with pytest.raises(ValueError, match="not a read-only command"):
        context.read(command)
    assert calls == []


def test_the_script_runs_nothing_that_is_not_in_its_list_of_reads():
    """Every command in the script's text starts with one of READS."""
    text = (ROOT / "tools" / "readiness.py").read_text(encoding="utf-8")
    started = re.findall(r'\["(gh|gcloud)", ((?:"[a-z]+", )*"[a-z]+")', text)
    assert started
    for program, words in started:
        command = (program, *re.findall(r'"([a-z]+)"', words))
        assert any(command[: len(read)] == read for read in readiness.READS), command


# ---------------------------------------------------------------- where the names come from


def test_the_required_checks_are_the_names_of_cis_jobs():
    names = readiness.ci_check_names()
    assert {"secrets", "hygiene", "python", "node (Windows)", "website preview"} <= names


def test_the_ttl_groups_are_the_ones_cd_sets_a_policy_on():
    assert readiness.ttl_groups() == [
        "checks",
        "reports",
        "factcheck_cache",
        "rate_limits",
        "users",
    ]


def test_the_policies_are_named_by_infra_monitoring_py_itself(tmp_path, capsys, monkeypatch):
    """A policy added to monitoring.py is required at once, with no list here to update."""
    held = ready_answers()
    extra = monitoring.Policy("extra", "a new alert", (), "doc")
    original = monitoring.policies
    monkeypatch.setattr(monitoring, "policies", lambda values: {**original(values), "x": extra})
    code, lines, _ = run(tmp_path, capsys, held=held)
    assert code == 1 and '"CrowdTrust: a new alert": 0 policies' in lines["item 3"]


# ---------------------------------------------------------------- the list it belongs to


def table_rows(text: str, heading: str) -> list[list[str]]:
    """The cells of each row of the table under a heading of docs/readiness.md."""
    section = text.split(f"## {heading}", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("| ")]
    return [[cell.strip() for cell in row.strip("|").split("|")] for row in rows[1:]]


def test_the_list_has_the_fourteen_items_and_names_what_the_script_checks():
    text = (ROOT / "docs" / "readiness.md").read_text(encoding="utf-8")
    items = table_rows(text, "The fourteen items (4.3.5)")
    assert [row[0] for row in items] == [str(number) for number in range(1, 15)]
    checked = {f"item {row[0]}" for row in items if row[3].startswith(("yes", "partly"))}
    requirements = table_rows(text, "The readiness checks of table 4.12")
    checked |= {row[0] for row in requirements if row[2].startswith("yes")}
    assert checked == {title.split(":")[0] for title, _ in readiness.ITEMS}
    # Every row leaves its last cell for the two people who confirm it.
    assert all(row[-1] == "" for row in items + requirements)


def test_the_list_names_every_command_the_script_may_run():
    text = (ROOT / "docs" / "readiness.md").read_text(encoding="utf-8")
    commands = [row[0].strip("`") for row in table_rows(text, "What the script reads")]
    for read in readiness.READS:
        assert any(command.startswith(" ".join(read)) for command in commands), read
