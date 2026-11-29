"""Which of CI's jobs a change needs (.github/scripts/changed_areas.py and the jobs of ci.yml that
depend on its answer): a change of the backend's side alone skips the two front-end jobs, a change
of the front end's sources alone skips the backend's tests and the image, and anything else runs
everything. The tests also hold the two lists to the repository, so that the rule cannot skip a
job that reads what changed."""

import importlib.util
import pathlib
import re
import subprocess
import sys

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".github" / "scripts" / "changed_areas.py"
BOTH, BACKEND, FRONTEND = (True, True), (True, False), (False, True)


def load():
    spec = importlib.util.spec_from_file_location("changed_areas", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


areas_script = load()


def needed(paths: list[str]) -> tuple[bool, bool]:
    answer = areas_script.areas(paths)
    return answer["backend"], answer["frontend"]


def workflow() -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the rule


@pytest.mark.parametrize(
    "paths, expected",
    [
        # the backend's side alone: no front-end job
        (["backend/service/vote.py", "backend/tests/test_votes.py"], BACKEND),
        (["infra/01-project.sh", "docs/runbook.md", "tests/deploy/test_deployment.py"], BACKEND),
        (["Dockerfile"], BACKEND),
        (["pyproject.toml", "requirements-dev.txt", "tools/smoke.py", "chain/deploy.py"], BACKEND),
        # the front end's sources alone: no backend test, no image
        (
            ["web/src/home.ts", "shared/src/api/client.ts", "extension/src/background/index.ts"],
            FRONTEND,
        ),
        (["shared/ui/components.css", "shared/mock/server.ts", "web/tests/home.spec.ts"], FRONTEND),
        # one of each: everything
        (["backend/service/vote.py", "web/src/home.ts"], BOTH),
        # the contract is read by both sides, though it sits under docs/
        (["docs/api/openapi.yaml"], BOTH),
        (["docs/api/openapi.yaml", "backend/api/routes.py"], BOTH),
        # a file on neither list counts for both sides
        (["firebase.json"], BOTH),
        (["config/prod.env"], BOTH),
        ([".github/workflows/ci.yml"], BOTH),
        ([".github/scripts/changed_areas.py"], BOTH),
        (["web/package-lock.json"], BOTH),
        (["web/index.html"], BOTH),
        (["shared/vite/vite-base.mjs"], BOTH),
        (["README.md"], BOTH),
        (["web/src/home.ts", "README.md"], BOTH),
        (["backend/main.py", ".env.example"], BOTH),
        # a folder's name as the start of another name is not that folder
        (["backend-notes.md"], BOTH),
        (["webhooks/handler.py"], BOTH),
        (["docs-old/x.md"], BOTH),
        # nothing to go by: everything
        ([], BOTH),
    ],
)
def test_a_change_runs_the_jobs_of_the_sides_it_touches(paths, expected):
    assert needed(paths) == expected


def test_a_file_moved_from_one_side_to_the_other_counts_on_both():
    """The workflow lists a renamed file under both names (--no-renames), so the side it left
    still runs."""
    assert needed(["backend/notes.py", "web/src/notes.ts"]) == BOTH


def run_script(stdin: str, *args: str) -> str:
    done = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        input=stdin,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


def test_the_script_prints_the_two_lines_the_workflow_appends_to_its_output():
    assert run_script("backend/main.py\n\n  \n") == "backend=true\nfrontend=false\n"
    assert run_script("web/src/home.ts\r\n") == "backend=false\nfrontend=true\n"
    assert run_script("") == "backend=true\nfrontend=true\n"
    # --all never reads the list: a run started by hand, or a base that cannot be read.
    assert run_script("web/src/home.ts\n", "--all") == "backend=true\nfrontend=true\n"


# ---------------------------------------------------------------- the lists against the repository


def test_every_entry_of_the_two_lists_exists():
    """A folder renamed in the repository must not quietly leave the rule."""
    for entry in (
        *areas_script.BACKEND_ONLY,
        *areas_script.BOTH_SIDES,
        *areas_script.FRONTEND_ONLY,
    ):
        target = ROOT / entry
        assert target.is_dir() if entry.endswith("/") else target.is_file(), entry
    assert not set(areas_script.BACKEND_ONLY) & set(areas_script.FRONTEND_ONLY)


def files_under(folder: pathlib.Path, suffixes: tuple[str, ...]) -> list[pathlib.Path]:
    """The files of a folder with one of the suffixes, leaving out what is installed or built."""
    skipped = {
        "node_modules",
        "dist",
        "dist-test",
        "playwright-report",
        "test-results",
        "__pycache__",
    }
    found = []
    for path in folder.rglob("*"):
        if path.is_file() and path.suffix in suffixes and not skipped & set(path.parts):
            found.append(path)
    return found


def test_no_python_file_sits_under_a_front_end_folder():
    """The backend's jobs lint and test every Python file; none may be where they are skipped."""
    for entry in areas_script.FRONTEND_ONLY:
        assert files_under(ROOT / entry, (".py",)) == [], entry


PYTHON_SIDE = (
    "backend",
    "tests",
    "tools",
    "infra",
    "crowd",
    "ml",
    "factcheck",
    "chain",
    ".github/scripts",
)


def test_no_python_code_names_a_file_under_a_front_end_folder():
    """A Python test that opened a front-end source would not run when only that source changed."""
    names = [entry.rstrip("/") for entry in areas_script.FRONTEND_ONLY]
    this_test, script = pathlib.Path(__file__), SCRIPT
    for folder in PYTHON_SIDE:
        for path in files_under(ROOT / folder, (".py",)):
            if path in (this_test, script):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for name in names:
                assert name not in text, f"{path.relative_to(ROOT)} names {name}"


def test_no_front_end_code_reaches_into_a_backend_folder():
    """A front-end test or build step that read a backend file would not run when only that file
    changed. The contract is the one thing under docs/ the front end reads, and it is on neither
    side's list."""
    folders = "|".join(
        re.escape(entry.rstrip("/")) for entry in areas_script.BACKEND_ONLY if entry.endswith("/")
    )
    reaching = re.compile(rf"\.\./(?:\.\./)*(?:{folders})/[\w./-]*")
    for folder in ("web", "extension", "shared"):
        for path in files_under(ROOT / folder, (".ts", ".mts", ".mjs", ".js", ".json", ".html")):
            if path.name == "package-lock.json":
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for found in reaching.findall(text):
                target = found.lstrip("./")
                assert target.startswith(areas_script.BOTH_SIDES), (
                    f"{path.relative_to(ROOT)} reads {found}"
                )


# ---------------------------------------------------------------- the workflow


BACKEND_JOBS, FRONTEND_JOBS = {"python", "image"}, {"node", "node-windows", "preview"}
ALWAYS = {"secrets", "hygiene", "dependencies"}


def test_each_job_waits_for_the_answer_of_its_side_and_three_always_run():
    jobs = workflow()["jobs"]
    assert set(jobs) == BACKEND_JOBS | FRONTEND_JOBS | ALWAYS
    for name in ALWAYS:
        assert "if" not in jobs[name] and "needs" not in jobs[name], name
    for names, side in ((BACKEND_JOBS, "backend"), (FRONTEND_JOBS, "frontend")):
        for name in names:
            assert jobs[name]["needs"] == "hygiene", name
            condition = " ".join(jobs[name]["if"].split())
            # It runs unless the answer is a plain no: a missing answer is not a reason to skip.
            assert f"needs.hygiene.outputs.{side} != 'false'" in condition, name
            # A check of hygiene that fails must not skip the job with it.
            assert "!cancelled()" in condition, name
    preview = " ".join(jobs["preview"]["if"].split())
    assert "github.event_name == 'pull_request'" in preview
    assert "github.event.pull_request.head.repo.full_name == github.repository" in preview


def test_hygiene_answers_before_its_own_checks_and_from_the_changes_base():
    job = workflow()["jobs"]["hygiene"]
    assert job["outputs"] == {
        "backend": "${{ steps.areas.outputs.backend }}",
        "frontend": "${{ steps.areas.outputs.frontend }}",
    }
    checkout, answer, *checks = job["steps"]
    assert checkout["uses"].startswith("actions/checkout@") and checkout["with"]["fetch-depth"] == 2
    assert answer["id"] == "areas"
    run = answer["run"]
    # A pull request is read against the first parent of its merge commit, a push against the
    # commit before it; both names of a renamed file are listed.
    assert 'pull_request) base="HEAD^1"' in run
    assert 'git fetch --no-tags --depth=1 origin "$BEFORE"' in run
    assert 'git diff --name-only --no-renames "$base" HEAD' in run
    assert ".github/scripts/changed_areas.py --all" in run
    assert run.count("$GITHUB_OUTPUT") == 2
    # The event's values come through the environment, never pasted into the script.
    assert "${{" not in run and answer["env"] == {
        "EVENT": "${{ github.event_name }}",
        "BEFORE": "${{ github.event.before }}",
    }
    # Its own checks come after, so the answer exists also when one of them fails.
    assert any("check_repo.py" in str(step.get("run", "")) for step in checks)
    assert any("infra/config.py check" in str(step.get("run", "")) for step in checks)
