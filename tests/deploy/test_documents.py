"""The documents of the operation beside the runbook (system design 4.2.5, appendices C.4 and C.8,
4.3.4, 4.3.5): the incident records' folder, the decommissioning list and the drills. They are
held to the design's order and to the names the configuration and the alert policies give, and
no document under docs/ holds an address or a project of a real person or project."""

import importlib.util
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"

spec = importlib.util.spec_from_file_location("infra_monitoring", ROOT / "infra" / "monitoring.py")
monitoring = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitoring)
PROD = monitoring.config.read(ROOT / "config" / "prod.env")


def read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


# ---------------------------------------------------------------- docs/incidents/


def test_the_incident_records_folder_says_how_a_record_is_named_and_what_it_holds():
    """C.8: incident records are kept in docs/incidents/."""
    readme = read("docs/incidents/README.md")
    assert "`YYYY-MM-DD-<a few words>.md`" in readme
    for part in ("**What happened**", "Malaysian time", "**The cause**", "**What was done**"):
        assert part in readme, part
    assert "**What follows**" in readme
    never = readme.split("## What a record never holds", 1)[1]
    for item in ("no email address and no IP address", "accounts by their id only", "handle"):
        assert item in never, item


# Something shaped like an email address: a name, @, and a domain with a dot.
EMAIL = re.compile(r"[\w.+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}", re.IGNORECASE)
# A project's own addresses with its id in them, rather than a placeholder such as <project id>.
PROJECT_ADDRESS = re.compile(
    r"\b[a-z][a-z0-9-]{4,28}[a-z0-9]\.(?:web\.app|firebaseapp\.com)\b"
    r"|projects/[a-z][a-z0-9-]{4,28}[a-z0-9]/"
    r"|\b[a-z0-9-]+-\d{6,}\.[a-z0-9-]+\.run\.app\b"
)
# Addresses the documents give as examples, which belong to no one.
EXAMPLES = ("example.com", "example.org", "noreply@github.com")


def documents() -> list[pathlib.Path]:
    return sorted(DOCS.rglob("*.md"))


def test_no_document_holds_an_email_address_or_a_projects_own_address():
    project = PROD.get("GCP_PROJECT_ID", "")
    for path in documents():
        text = path.read_text(encoding="utf-8")
        emails = [e for e in EMAIL.findall(text) if not e.lower().endswith(EXAMPLES)]
        assert not emails, f"{path}: {emails}"
        assert not PROJECT_ADDRESS.findall(text), f"{path}: {PROJECT_ADDRESS.findall(text)}"
        if project:
            assert project not in text, f"{path} names the project {project}"


def test_the_check_for_addresses_finds_one():
    # A made-up address on a reserved name: nobody's real one.
    assert EMAIL.findall("write to someone.else@mail.invalid today") == [
        "someone.else@mail.invalid"
    ]
    assert PROJECT_ADDRESS.findall("open https://crowdtrust-4f2a1.web.app now")
    assert not PROJECT_ADDRESS.findall("open https://<project id>.web.app now")
    assert not EMAIL.findall("<account>@<project id>.iam.gserviceaccount.com")


# ---------------------------------------------------------------- docs/decommissioning.md

DECOMMISSIONING = read("docs/decommissioning.md")


def steps() -> dict[int, str]:
    """The checklist's rows by their number."""
    rows = re.findall(r"^\| (\d+) \| (.+?) \| \| \|$", DECOMMISSIONING, flags=re.MULTILINE)
    return {int(n): text for n, text in rows}


def test_decommissioning_has_the_four_steps_of_c4_in_order():
    found = steps()
    assert list(found) == [1, 2, 3, 4]
    assert "notice page" in found[1] and "Chrome Web Store" in found[1]
    assert "the last daily root" in found[2]
    assert "Firebase Authentication" in found[3] and "databases delete" in found[3]
    assert "backups delete" in found[3]
    for secret in monitoring.config.SECRETS:
        assert secret in found[4], secret
    assert "workload identity pool" in found[4] and "Close billing" in found[4]
    assert "Each step is confirmed by two people (C.4)" in DECOMMISSIONING
    assert "to be confirmed" not in DECOMMISSIONING


def test_the_database_and_its_backups_are_deleted_before_the_secrets():
    """4.1.9: the writes stop and the last daily root is computed on complete data; then the
    database goes with its backups, which hold the same link between posts and pseudonyms and
    outlive it (NFR-PR-7); then the three secrets and the rest. The opening gives that order."""
    found = steps()
    root = next(n for n, text in found.items() if "the last daily root" in text)
    data = next(n for n, text in found.items() if "gcloud firestore databases delete" in text)
    backups = next(n for n, text in found.items() if "gcloud firestore backups delete" in text)
    secrets = next(n for n, text in found.items() if "gcloud secrets delete" in text)
    assert root < data == backups < secrets
    for secret in monitoring.config.SECRETS:
        assert secret in found[secrets], secret
    for secret in monitoring.config.RETIRED_SECRETS:
        assert secret not in DECOMMISSIONING, secret
    opening = one_line(DECOMMISSIONING.split("\n| # |", 1)[0])
    order = ["stop writing first", "the last daily root", "the database with its backups"]
    order.append("the three secrets and the rest")
    places = [opening.index(said) for said in order]
    assert places == sorted(places)
    assert len(monitoring.config.SECRETS) == 3


def test_the_writes_stop_before_the_last_root_and_the_jobs_pause_after_it():
    """4.1.9: the last daily root is computed on complete data. The public service refuses the
    installed extensions first; the jobs are paused only after the root is sent."""
    stop = steps()[2]
    order = [
        "infra/maintenance.sh public-on",
        "gcloud scheduler jobs pause crowdtrust-recheck",
        "the Malaysian day of the last write has ended",
        "crowdtrust-chain-daily",
        "crowdtrust-chain-batch",
        "Then `infra/maintenance.sh on`",
    ]
    places = [stop.index(said) for said in order]
    assert places == sorted(places)


def test_decommissioning_names_what_it_deletes_by_the_configurations_names():
    names = monitoring.config.names(PROD)
    for key in ("CLOUD_RUN_SERVICE", "CLOUD_RUN_JOBS_SERVICE", "ARTIFACT_REPOSITORY"):
        assert f"`{PROD[key]}` (`{key}`)" in DECOMMISSIONING, key
    scheduler = read("infra/04-scheduler.sh")
    jobs = set(re.findall(r"^job (crowdtrust-[a-z-]+) ", scheduler, re.MULTILINE))
    assert len(jobs) == 3
    removal = steps()[4]
    for job in jobs:
        assert job in removal, job
    data = steps()[3]
    assert f"gcloud logging buckets delete {names['LOG_BUCKET']}" in data
    # Logging routes to a deleted bucket while it can be restored (7 days): the sink first.
    sink = data.index(
        f"which `infra/01-project.sh` pointed at the log bucket `{names['LOG_BUCKET']}`"
    )
    assert sink < data.index(f"gcloud logging buckets delete {names['LOG_BUCKET']}")
    assert "the sink is pointed away from it, or disabled, before the bucket is deleted" in data
    assert "A deleted bucket can be restored for 7 days" in data
    assert "gone for good only 7 days after the deletion" in data
    assert "write that date beside their names" in data
    assert "gcloud logging sinks update _Default" in read("infra/01-project.sh")
    assert "gcloud firestore backups schedules delete" in data
    assert "gcloud firestore backups delete" in data
    assert f"workload-identity-pools delete {names['WIF_POOL']}" in removal
    assert f"repositories delete {PROD['ARTIFACT_REPOSITORY']}" in removal


# ---------------------------------------------------------------- docs/drills.md

DRILLS = read("docs/drills.md")

# The dependencies of table 4.9, as the drills' table names them.
TABLE_4_9 = [
    "Sepolia and the RPC provider",
    "X oEmbed",
    "Fact Check Tools API",
    "Firebase Authentication",
    "Firestore",
    "Cloud Run instances",
    "The model (`ml/`), the word-level explanation, the relevance gate",
    "x.com's page structure",
]


def drill_rows() -> dict[str, list[str]]:
    """The failure drill's table: each dependency with its cells."""
    part = DRILLS.split("## The failure drill", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in part.splitlines() if line.startswith("| ") and "---" not in line]
    cells = [[cell.strip() for cell in row.strip("|").split(" | ")] for row in rows[1:]]
    return {row[0]: row[1:] for row in cells}


def display_names() -> set[str]:
    policies = [*monitoring.policies(PROD).values(), monitoring.uptime_policy("check-1")]
    return {policy.display_name for policy in policies}


def test_the_failure_drill_names_every_dependency_of_table_4_9():
    assert list(drill_rows()) == TABLE_4_9


def test_each_drillable_dependency_waits_for_an_alert_the_policies_define():
    """4.3.4: the alert of table 4.10 that answers the failure arrives within 15 minutes."""
    drillable = {name: cells for name, cells in drill_rows().items() if cells[0] == "yes"}
    assert drillable, "no dependency is drillable"
    for name, cells in drillable.items():
        alerts = re.findall(r"`(CrowdTrust: [^`]+)`", cells[3])
        assert alerts, name
        assert set(alerts) <= display_names(), name


def test_every_alert_the_drills_name_is_a_policy():
    named = set(re.findall(r"`(CrowdTrust: [^`]+)`", DRILLS))
    assert named and named <= display_names(), named - display_names()


def test_a_dependency_not_drilled_names_the_tests_that_stand_in_for_it():
    for name, cells in drill_rows().items():
        if cells[0] != "yes":
            tests = re.findall(
                r"`(backend/tests/[\w/]+\.py|extension/(?:src|tests)/[\w/.-]+\.ts)`", cells[4]
            )
            assert tests, name
            assert all((ROOT / test).is_file() for test in tests), name


def test_the_restore_drill_runs_the_runbooks_restore_on_a_temporary_database():
    part = DRILLS.split("## The restore drill", 1)[1].split("\n## ", 1)[0]
    order = ["infra/maintenance.sh on", "infra/restore.sh", "chain/deploy.py", "lost_entries.py"]
    order += ["infra/maintenance.sh off", "gcloud firestore databases delete"]
    places = [part.index(said) for said in order]
    assert places == sorted(places)
    assert "`docs/runbook.md`, section 10" in part


def restore_drill() -> str:
    return DRILLS.split("## The restore drill", 1)[1].split("\n## ", 1)[0]


def bash_lines(text: str) -> list[str]:
    blocks = re.findall(r"```bash\n(.*?)```", text, flags=re.DOTALL)
    return [line.strip() for block in blocks for line in block.splitlines() if line.strip()]


def test_the_restore_drill_tries_both_sources_each_into_a_database_it_deletes():
    """docs/setup/deployment.md ("Backups"): the drill tries `databases restore` (from-backup) and
    `databases clone` (to-minute), each into its own temporary database, and deletes both."""
    lines = bash_lines(restore_drill())
    restored = {}
    for line in lines:
        found = re.fullmatch(
            r"infra/restore\.sh (from-backup|to-minute) <[^>]+> ([a-z][\w-]+)", line
        )
        if found:
            restored[found.group(1)] = found.group(2)
    assert set(restored) == {"from-backup", "to-minute"}
    assert len(set(restored.values())) == 2
    deleted = [
        line.split("--database=", 1)[1]
        for line in lines
        if line.startswith("gcloud firestore databases delete --database=")
    ]
    assert sorted(deleted) == sorted(restored.values())
    part = restore_drill()
    assert f"FIRESTORE_DATABASE={restored['to-minute']}" in part


def test_the_restore_drill_reads_a_past_minute_through_the_repairs_preview_only():
    """The read at a past minute and the one from before earliestVersionTime that
    docs/setup/deployment.md ("Backups") asks for, through the repair tool without --yes."""
    part = restore_drill()
    lines = [line for line in bash_lines(part) if "tools/repair_from_pitr.py" in line]
    assert len(lines) == 2
    for line in lines:
        assert re.match(r"python tools/repair_from_pitr\.py [a-z_]+/<[^>]+> --at <", line), line
        assert line.endswith("--env <the copy>")
        assert "--yes" not in line
    assert "after earliestVersionTime" in lines[0] and "before earliestVersionTime" in lines[1]
    assert "Write down both answers" in part
    assert part.index("tools/repair_from_pitr.py") < part.index("infra/maintenance.sh off")


def test_the_restore_drill_says_why_it_leaves_the_deploy_to_a_named_database_untried():
    part = one_line(restore_drill())
    said = "Nor does it try the deployment of the rules, the indexes and the TTL policies"
    assert said in part
    assert "it comes only with the merge of step 8" in part
    deployment = one_line(read("docs/setup/deployment.md"))
    assert "are not tried by the drill" in deployment


def one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def test_the_instance_starts_are_measured_against_the_deployments_plus_one():
    """Table 4.12, NFR-PF-5."""
    part = DRILLS.split("## NFR-PF-5", 1)[1]
    assert "run.googleapis.com/container/startup_latencies" in part
    assert f"gcloud run revisions list --service {PROD['CLOUD_RUN_SERVICE']}" in part
    assert "no more than the revisions created in the period plus one" in part
