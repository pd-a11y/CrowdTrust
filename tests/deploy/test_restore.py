"""infra/restore.sh against a stand-in for gcloud (system design 4.2.5, C.8): it refuses outside
maintenance mode, refuses the database in use and an id Firestore would not take; each of its two
restores runs its one command into a new database, then asks for the operation until it is done,
and gives up after its wait; it never deletes and never changes a service; and it prints the steps
that remain."""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = (ROOT / "infra" / "restore.sh").read_text(encoding="utf-8")

BASH = shutil.which("bash")
# On Windows the first bash on PATH may be the launcher of the Linux subsystem, which does not see
# these paths: skipped there.
needs_bash = pytest.mark.skipif(
    BASH is None or "system32" in BASH.lower(), reason="needs a POSIX bash on PATH"
)

OPERATION = "projects/crowdtrust-test/databases/restored-1/operations/op-1"
SERVICES = ("crowdtrust-api", "crowdtrust-jobs")


def described(maintenance: bool, ready: bool = True, status: bool = True) -> dict:
    """What `gcloud run services describe --format json` gives for a service whose traffic follows
    its latest revision, with MAINTENANCE_MODE as given in its template. `ready` is whether the
    revision last made from the template is the one that is ready, and so the one that serves;
    when it is not, the revision before it still serves. Without `status` the description says
    nothing about its revisions."""
    env = [{"name": "MAINTENANCE_MODE", "value": "true" if maintenance else "false"}]
    service = {
        "spec": {
            "traffic": [{"latestRevision": True, "percent": 100}],
            "template": {"spec": {"containers": [{"image": "api", "env": env}]}},
        }
    }
    if status:
        service["status"] = {
            "latestCreatedRevisionName": "api-00002",
            "latestReadyRevisionName": "api-00002" if ready else "api-00001",
        }
    return service


def run_restore(
    tmp_path,
    *args,
    off=(),
    not_ready=(),
    no_status=(),
    answers=("False", "False", "True"),
    error="",
    printed=OPERATION,
    wait=None,
):
    """infra/restore.sh in a copy of infra/ and config/ (project crowdtrust-test, database
    (default)), against a `gcloud` that logs every call; describes each service as in maintenance
    unless it is in `off`, its maintenance revision as ready unless it is in `not_ready`, and
    with nothing about its revisions if it is in `no_status`;
    prints `printed` as the restore's or the clone's output; answers each `operations describe ...
    value(done)` with the next of `answers` (FAIL: the call fails; after the last: nothing, not
    done) and `value(error.message)` with `error`. RESTORE_POLL_S is 0, RESTORE_WAIT_S `wait` when
    given. Returns the process and the calls."""
    root = tmp_path / "repo"
    shutil.copytree(ROOT / "infra", root / "infra")
    (root / "config").mkdir()
    env = (ROOT / "config" / "prod.env").read_text(encoding="utf-8")
    env = re.sub(r"(?m)^GCP_PROJECT_ID=.*$", "GCP_PROJECT_ID=crowdtrust-test", env)
    env = re.sub(r"(?m)^GCP_PROJECT_NUMBER=.*$", "GCP_PROJECT_NUMBER=123456", env)
    env = re.sub(r"(?m)^CHAIN_CONTRACT_ADDRESS=.*$", "CHAIN_CONTRACT_ADDRESS=0xOld", env)
    (root / "config" / "prod.env").write_text(env, encoding="utf-8", newline="\n")
    state = tmp_path / "state"
    state.mkdir()
    for service in SERVICES:
        description = described(
            service not in off, service not in not_ready, service not in no_status
        )
        (state / f"{service}.json").write_text(json.dumps(description), encoding="utf-8")
    (state / "answers").write_text("".join(f"{a}\n" for a in answers), encoding="utf-8")
    (state / "count").write_text("0\n", encoding="utf-8")
    (state / "printed").write_text(printed, encoding="utf-8")
    (state / "error").write_text(error, encoding="utf-8")
    log = tmp_path / "gcloud.log"
    s = state.as_posix()
    gcloud = (
        f'echo "$*" >> "{log.as_posix()}"\n'
        'case "$1 $2 $3" in\n'
        f'  "run services describe") cat "{s}/$4.json" ;;\n'
        f'  "firestore databases restore"|"firestore databases clone") cat "{s}/printed" ;;\n'
        f'  "firestore operations list") echo "{OPERATION}" ;;\n'
        '  "firestore operations describe")\n'
        '    case "$*" in\n'
        f'      *"value(done)"*) n=$(( $(cat "{s}/count") + 1 )); echo "$n" > "{s}/count"\n'
        f'        answer="$(sed -n "${{n}}p" "{s}/answers")"\n'
        '        if [ "$answer" = FAIL ]; then echo "the call failed" >&2; exit 1; fi\n'
        '        echo "$answer" ;;\n'
        f'      *"value(error.message)"*) cat "{s}/error" ;;\n'
        "    esac ;;\n"
        "esac\n"
    )
    tools = tmp_path / "bin"
    tools.mkdir()
    scripts = {
        "gcloud": gcloud,
        "python3": f'exec "{pathlib.Path(sys.executable).as_posix()}" "$@"\n',
    }
    for name, body in scripts.items():
        (tools / name).write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8", newline="\n")
        (tools / name).chmod(0o755)
    environment = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"}
    environment.pop("CROWDTRUST_ENV_FILE", None)
    environment["RESTORE_POLL_S"] = "0"
    if wait is not None:
        environment["RESTORE_WAIT_S"] = str(wait)
    done = subprocess.run(
        [BASH, (root / "infra" / "restore.sh").as_posix(), *args],
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
    )
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return done, calls


def starting(calls: list[str], start: str) -> list[str]:
    return [call for call in calls if call.startswith(start)]


def asked(calls: list[str]) -> list[str]:
    """The questions whether the operation is done."""
    return [
        call for call in starting(calls, "firestore operations describe") if "value(done)" in call
    ]


def changes_nothing_else(calls: list[str]) -> bool:
    """No call deletes anything, and none changes a service, a revision's traffic or a job."""
    forbidden = ("delete", "run services update", "run deploy", "update-traffic", "scheduler")
    return not any(word in call for call in calls for word in forbidden)


RESTORES = [
    ("from-backup", "b-1", "firestore databases restore"),
    ("to-minute", "2026-12-01T03:14", "firestore databases clone"),
]


@needs_bash
@pytest.mark.parametrize("command, source, restore", RESTORES)
@pytest.mark.parametrize("off", [SERVICES, ("crowdtrust-jobs",)])
def test_outside_maintenance_mode_nothing_is_restored(tmp_path, command, source, restore, off):
    done, calls = run_restore(tmp_path, command, source, "restored-1", off=off)
    assert done.returncode == 1
    assert not starting(calls, restore) and not asked(calls)
    for service in off:
        assert f"{service}: not in maintenance mode" in done.stderr
    assert "infra/maintenance.sh on" in done.stderr


@needs_bash
@pytest.mark.parametrize("command, source, restore", RESTORES)
def test_a_maintenance_revision_that_is_not_ready_does_not_count(
    tmp_path, command, source, restore
):
    """The template says MAINTENANCE_MODE=true, but the revision made from it never became ready:
    the revision before it still serves, with the routes open."""
    done, calls = run_restore(tmp_path, command, source, "restored-1", not_ready=SERVICES[:1])
    assert done.returncode == 1
    assert f"{SERVICES[0]}: not in maintenance mode" in done.stderr
    assert f"{SERVICES[1]}: not in maintenance mode" not in done.stderr
    assert not starting(calls, restore) and not asked(calls)


@needs_bash
def test_a_description_that_does_not_name_the_ready_revision_does_not_count(tmp_path):
    """What cannot be read is not taken for maintenance mode."""
    done, calls = run_restore(tmp_path, "from-backup", "b-1", "restored-1", no_status=SERVICES[1:])
    assert done.returncode == 1
    assert f"{SERVICES[1]}: not in maintenance mode" in done.stderr
    assert not starting(calls, "firestore databases restore")


@needs_bash
@pytest.mark.parametrize("command, source, restore", RESTORES)
def test_the_database_in_use_is_never_the_destination(tmp_path, command, source, restore):
    done, calls = run_restore(tmp_path, command, source, "(default)")
    assert done.returncode == 1
    assert "the database in use" in done.stderr
    assert calls == []


NOT_AN_ID = [
    "abc",  # shorter than 4
    "a" * 64,  # longer than 63
    "Restored-1",  # a capital letter
    "resTored-1",
    "restored_1",  # an underscore
    "1-restored",  # starts with a digit
    "-restored",  # starts with a hyphen
    "restored-",  # ends with a hyphen
    "abcdef12-3456-7890-abcd-ef1234567890",  # shaped like a UUID
]


@needs_bash
@pytest.mark.parametrize("command, source, restore", RESTORES)
@pytest.mark.parametrize("database", NOT_AN_ID)
def test_an_id_firestore_would_not_take_stops_before_any_call(
    tmp_path, command, source, restore, database
):
    done, calls = run_restore(tmp_path, command, source, database)
    assert done.returncode == 2
    assert "not a database id" in done.stderr and "Nothing was restored" in done.stderr
    assert calls == []


@needs_bash
@pytest.mark.parametrize("database", ["abcd", "a" + "b" * 61 + "9", "r2-d2"])
def test_the_shortest_and_the_longest_id_are_taken(tmp_path, database):
    done, calls = run_restore(tmp_path, "from-backup", "b-1", database, answers=("True",))
    assert done.returncode == 0, done.stderr
    [restore] = starting(calls, "firestore databases restore")
    assert f"--destination-database {database} " in restore


@needs_bash
def test_a_backup_is_restored_into_the_new_database_and_waited_for(tmp_path):
    done, calls = run_restore(tmp_path, "from-backup", "b-1", "restored-1")
    assert done.returncode == 0, done.stderr
    [restore] = starting(calls, "firestore databases restore")
    assert restore == (
        "firestore databases restore --source-backup "
        "projects/crowdtrust-test/locations/asia-southeast1/backups/b-1 "
        "--destination-database restored-1 --format value(name)"
    )
    assert (
        asked(calls)
        == [f"firestore operations describe {OPERATION} --database restored-1 --format value(done)"]
        * 3
    )
    assert calls.index(restore) < calls.index(asked(calls)[0])
    assert changes_nothing_else(calls)


@needs_bash
def test_a_backups_full_name_is_taken_as_it_is(tmp_path):
    name = "projects/crowdtrust-test/locations/asia-southeast1/backups/b-2"
    done, calls = run_restore(tmp_path, "from-backup", name, "restored-1", answers=("True",))
    assert done.returncode == 0, done.stderr
    [restore] = starting(calls, "firestore databases restore")
    assert f"--source-backup {name} --destination-database restored-1" in restore


@needs_bash
def test_the_database_is_cloned_as_it_was_at_the_minute_and_waited_for(tmp_path):
    done, calls = run_restore(tmp_path, "to-minute", "2026-12-01T03:14", "restored-1")
    assert done.returncode == 0, done.stderr
    [clone] = starting(calls, "firestore databases clone")
    assert clone == (
        "firestore databases clone --source-database projects/crowdtrust-test/databases/(default) "
        "--snapshot-time 2026-12-01T03:14:00Z --destination-database restored-1 "
        "--format value(name)"
    )
    assert len(asked(calls)) == 3
    assert changes_nothing_else(calls)


@needs_bash
@pytest.mark.parametrize("minute", ["2026-12-01T03:14:30", "2026-12-01 03:14", "yesterday"])
def test_a_minute_that_is_not_one_is_refused(tmp_path, minute):
    done, calls = run_restore(tmp_path, "to-minute", minute, "restored-1")
    assert done.returncode == 2
    assert not starting(calls, "firestore databases clone")


@needs_bash
def test_a_command_that_prints_no_operation_has_it_found_by_its_database(tmp_path):
    """Whether the command prints its operation is not documented: then it is listed."""
    done, calls = run_restore(tmp_path, "from-backup", "b-1", "restored-1", printed="")
    assert done.returncode == 0, done.stderr
    assert starting(calls, "firestore operations list --database restored-1")
    assert all(OPERATION in call for call in asked(calls))


@needs_bash
def test_a_question_that_fails_counts_as_not_done_and_the_wait_goes_on(tmp_path):
    """An hour of asking must survive one answer lost to the network."""
    done, calls = run_restore(
        tmp_path, "from-backup", "b-1", "restored-1", answers=("False", "FAIL", "True")
    )
    assert done.returncode == 0, done.stderr
    assert len(asked(calls)) == 3
    assert "restored-1 is written." in done.stdout


@needs_bash
@pytest.mark.parametrize("command, source, restore", RESTORES)
def test_it_gives_up_after_its_wait(tmp_path, command, source, restore):
    done, calls = run_restore(tmp_path, command, source, "restored-1", answers=(), wait=0)
    assert done.returncode == 1
    assert len(asked(calls)) == 1
    assert f"gcloud firestore operations describe {OPERATION} --database restored-1" in done.stderr
    assert "is restored" not in done.stdout
    assert changes_nothing_else(calls)


@needs_bash
def test_a_failed_operation_stops_before_the_steps(tmp_path):
    done, calls = run_restore(
        tmp_path, "from-backup", "b-1", "restored-1", answers=("True",), error="backup not found"
    )
    assert done.returncode == 1
    assert "backup not found" in done.stderr
    assert "What remains" not in done.stdout


def test_the_wait_is_thirty_seconds_at_a_time_for_an_hour():
    """4.2.5: the documentation gives no duration; the script asks every 30 s for an hour, and
    says which variables shorten it."""
    assert 'POLL_S="${RESTORE_POLL_S:-30}"' in SCRIPT
    assert 'WAIT_S="${RESTORE_WAIT_S:-3600}"' in SCRIPT
    header = SCRIPT.split("source ", 1)[0]
    assert "RESTORE_POLL_S" in header and "RESTORE_WAIT_S" in header


@needs_bash
def test_the_steps_that_remain_are_printed_in_order(tmp_path):
    done, _ = run_restore(tmp_path, "from-backup", "b-1", "restored-1")
    assert done.returncode == 0, done.stderr
    out = done.stdout
    steps = [
        "FIRESTORE_DATABASE=restored-1",
        "infra/01-project.sh",
        "read -rs CHAIN_RPC_URL && export CHAIN_RPC_URL\n"
        "      read -rs CHAIN_PRIVATE_KEY && export CHAIN_PRIVATE_KEY\n"
        "      python chain/deploy.py\n"
        "      unset CHAIN_PRIVATE_KEY CHAIN_RPC_URL",
        "In the same config/prod.env, its address as CHAIN_CONTRACT_ADDRESS"
        " and its deployment block\n"
        "    (the block of the transaction it prints, on the explorer) as CHAIN_FIRST_BLOCK.",
        "Its source is then verified on the explorer;"
        ' docs/chain/README.md, "Deploying a contract",\n'
        "    says how (step 4) and what to do if the script ends with an error (step 2).",
        "read -rs CHAIN_RPC_URL && export CHAIN_RPC_URL\n      python tools/lost_entries.py",
        "python tools/lost_entries.py --env config/prod.env",
        "--contract 0xOld --from-block <its deployment block>",
        "--since <YYYY-MM-DD>",
        "The contracts' table in docs/chain/README.md",
        '"in use" as its last day, and the old row "replaced on" today',
        "The root README.md's link to the contract",
        "The pull request",
        "and README.md (tests/deploy/test_contract_in_use.py fails until the three agree)",
        "infra/maintenance.sh off",
        "--contract <the new contract> --from-block <its deployment block> <post>",
        "--contract <the old contract> --from-block <the old contract's deployment block>",
        "<post> --day <YYYY-MM-DD>",
        "docs/incidents/",
    ]
    places = [out.index(step) for step in steps]
    assert places == sorted(places)
    assert "both services still use (default)" in out
    # The keys are pasted with read -rs, never typed on a line the shell keeps in its history.
    assert not re.search(r"\bCHAIN_(?:PRIVATE_KEY|RPC_URL)=", out)
    # One contract a run (4.2.5.4), each read from its own deployment block.
    checks = out.split("python tools/verify_audit.py")[1:]
    assert len(checks) == 2
    assert [check.split(" 9. ")[0].count("--contract ") for check in checks] == [1, 1]
    assert "@<" not in out


@needs_bash
def test_the_steps_say_first_that_nothing_else_is_merged_meanwhile(tmp_path):
    """config/prod.env keeps MAINTENANCE_MODE=false for CD's smoke test, so any other merge to
    main would deploy it and reopen the routes on the old database."""
    done, _ = run_restore(tmp_path, "from-backup", "b-1", "restored-1")
    assert done.returncode == 0, done.stderr
    out = " ".join(done.stdout.split())
    warning = "merge nothing else to main"
    assert warning in out and out.index(warning) < out.index("1. On a branch")
    assert "reopens the routes on (default)" in out


@needs_bash
def test_the_backups_are_listed(tmp_path):
    done, calls = run_restore(tmp_path, "backups")
    assert done.returncode == 0, done.stderr
    assert starting(calls, "firestore backups list --location asia-southeast1")


@needs_bash
@pytest.mark.parametrize("args", [(), ("from-backup", "b-1"), ("restore", "b-1", "x-1")])
def test_a_wrong_call_is_a_usage_error(tmp_path, args):
    done, calls = run_restore(tmp_path, *args)
    assert done.returncode == 2
    assert "usage:" in done.stderr
    assert calls == []
