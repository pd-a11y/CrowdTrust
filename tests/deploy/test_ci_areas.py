"""Which of CI's jobs a change needs (.github/scripts/changed_areas.py and the jobs of ci.yml that
depend on its answer): a change of the backend's side alone skips the two front-end jobs, a change
of the front end's sources alone skips the backend's tests and the image, and anything else runs
everything. The tests also hold the two lists to the repository, so that the rule cannot skip a
job that reads what changed, and they run the workflow's step against git repositories made for
the purpose, as the runner would."""

import importlib.util
import os
import pathlib
import re
import shutil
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
    # The rule's script runs inside a pipe; only a named shell fails the step when it breaks.
    assert answer["shell"] == "bash"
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


# ---------------------------------------------------------------- the step, run against git


BASH, GIT = shutil.which("bash"), shutil.which("git")
# On Windows the first bash on PATH may be the launcher of the Linux subsystem, which does not see
# these paths: skipped there.
runs_the_step = pytest.mark.skipif(
    GIT is None or BASH is None or "system32" in BASH.lower(),
    reason="needs git and a POSIX bash on PATH",
)
ANSWER = {
    BOTH: "backend=true\nfrontend=true\n",
    BACKEND: "backend=true\nfrontend=false\n",
    FRONTEND: "backend=false\nfrontend=true\n",
}
# How the runner starts the script of a `run` step, by the shell the step names (None: no shell
# named).
SHELL_FLAGS = {None: ["-e"], "bash": ["--noprofile", "--norc", "-eo", "pipefail"]}


class Hub:
    """The repository as GitHub holds it, a clone to commit in, and the runner's part of a run:
    its checkout of the one commit, as deep as the workflow asks, and the step's script, taken
    from the workflow and started as the runner starts it."""

    def __init__(self, tmp: pathlib.Path):
        self.tmp, self.origin, self.clone, self.count = tmp, tmp / "origin.git", tmp / "clone", 0
        job = workflow()["jobs"]["hygiene"]
        checkout, answer, *_ = job["steps"]
        # The step's own `shell` is the one that counts: nothing above it sets a default.
        assert "defaults" not in job and "defaults" not in workflow()
        self.flags = SHELL_FLAGS[answer.get("shell")]
        self.depth = checkout["with"]["fetch-depth"]
        self.script = tmp / "step.sh"
        self.script.write_text(answer["run"], encoding="utf-8", newline="\n")
        # The runner has a `python3`; here it is the interpreter of these tests.
        tools = tmp / "bin"
        tools.mkdir()
        python = f'#!/usr/bin/env bash\nexec "{pathlib.Path(sys.executable).as_posix()}" "$@"\n'
        (tools / "python3").write_text(python, encoding="utf-8", newline="\n")
        (tools / "python3").chmod(0o755)
        # No setting of this machine's git, and no repository git was started from, reaches these.
        (tmp / "gitconfig").write_text("", encoding="utf-8")
        self.env = {
            **{key: value for key, value in os.environ.items() if not key.startswith("GIT_")},
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "GIT_CONFIG_GLOBAL": str(tmp / "gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }
        self.git(tmp, "init", "--quiet", "--bare", str(self.origin))
        # GitHub hands out a commit that a ref reaches when it is asked for by its id.
        self.git(self.origin, "config", "uploadpack.allowReachableSHA1InWant", "true")
        self.git(tmp, "init", "--quiet", str(self.clone))
        self.git(self.clone, "remote", "add", "origin", str(self.origin))
        rule = self.clone / SCRIPT.relative_to(ROOT)
        rule.parent.mkdir(parents=True)
        shutil.copy(SCRIPT, rule)
        self.base = self.commit(
            {"backend/a.py": "a", "backend/moved.py": "moved", "web/src/a.ts": "a"}
        )
        # What main gained after `base`: a change of the front end.
        self.later = self.commit({"web/src/a.ts": "later"})

    def git(
        self, where: pathlib.Path, *args: str, check: bool = True
    ) -> subprocess.CompletedProcess:
        done = subprocess.run(
            [GIT, *args], cwd=where, env=self.env, capture_output=True, text=True, timeout=120
        )
        assert done.returncode == 0 or not check, done.stderr
        return done

    def commit(self, files: dict[str, str | None], on: str | None = None) -> str:
        """A commit that writes `files` (None removes one), on top of `on` or of the last one."""
        if on:
            self.git(self.clone, "checkout", "--quiet", "--detach", on)
        for name, text in files.items():
            path = self.clone / name
            if text is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
        self.git(self.clone, "add", "--all")
        self.git(self.clone, "commit", "--quiet", "--message", "a change")
        return self.tip()

    def tip(self) -> str:
        return self.git(self.clone, "rev-parse", "HEAD").stdout.strip()

    def merged(self, head: str, into: str) -> str:
        """The merge commit GitHub makes of a pull request: `head` merged into the base's tip,
        which is the merge's first parent."""
        self.git(self.clone, "checkout", "--quiet", "--detach", into)
        self.git(self.clone, "merge", "--quiet", "--no-ff", "--message", "merge", head)
        return self.tip()

    def checkout(self, commit: str) -> pathlib.Path:
        """What actions/checkout leaves: the one commit, fetched as deep as the workflow asks."""
        self.count += 1
        ref, there = f"refs/runs/{self.count}", self.tmp / f"run-{self.count}"
        self.git(self.clone, "push", "--quiet", "origin", f"{commit}:{ref}")
        self.git(self.tmp, "init", "--quiet", str(there))
        self.git(there, "remote", "add", "origin", str(self.origin))
        self.git(there, "fetch", "--quiet", "--no-tags", f"--depth={self.depth}", "origin", ref)
        self.git(there, "checkout", "--quiet", "--detach", "FETCH_HEAD")
        return there

    def holds(self, there: pathlib.Path, commit: str) -> bool:
        found = self.git(there, "cat-file", "-e", f"{commit}^{{commit}}", check=False)
        return found.returncode == 0

    def step(self, there: pathlib.Path, event: str, before: str = "") -> tuple[int, str]:
        """The step in the checkout `there`: its exit code and what it added to the job's
        output."""
        self.count += 1
        output = self.tmp / f"output-{self.count}"
        output.write_text("", encoding="utf-8")
        env = {**self.env, "EVENT": event, "BEFORE": before, "GITHUB_OUTPUT": output.as_posix()}
        done = subprocess.run(
            [BASH, *self.flags, self.script.as_posix()],
            cwd=there,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        return done.returncode, output.read_text(encoding="utf-8")

    def run(self, there: pathlib.Path, event: str, before: str = "") -> str:
        """The step's answer, from a step that succeeded."""
        code, answer = self.step(there, event, before)
        assert code == 0
        return answer


@pytest.fixture(scope="module")
def hub(tmp_path_factory) -> Hub:
    return Hub(tmp_path_factory.mktemp("hub"))


@runs_the_step
@pytest.mark.parametrize(
    "files, expected", [({"backend/a.py": "b"}, BACKEND), ({"web/src/a.ts": "b"}, FRONTEND)]
)
def test_the_step_reads_a_pull_request_against_the_base_it_is_merged_into(hub, files, expected):
    head = hub.commit(files, on=hub.base)
    there = hub.checkout(hub.merged(head, into=hub.base))
    assert hub.run(there, "pull_request") == ANSWER[expected]


@runs_the_step
def test_the_step_reads_every_commit_of_a_pull_request(hub):
    """Not the last commit alone: the backend's change is one commit before it."""
    first = hub.commit({"backend/a.py": "c"}, on=hub.base)
    head = hub.commit({"web/src/a.ts": "c"}, on=first)
    there = hub.checkout(hub.merged(head, into=hub.base))
    assert hub.run(there, "pull_request") == ANSWER[BOTH]


@runs_the_step
def test_the_step_does_not_count_what_main_gained_after_the_branch_was_cut(hub):
    """Main's own change of the front end is not the pull request's."""
    head = hub.commit({"backend/a.py": "d"}, on=hub.base)
    there = hub.checkout(hub.merged(head, into=hub.later))
    assert hub.run(there, "pull_request") == ANSWER[BACKEND]


@runs_the_step
def test_the_step_lists_a_moved_file_under_both_of_its_names(hub):
    """Read as a rename, a file moved out of the backend would show only where it went, and the
    backend's jobs would be skipped."""
    head = hub.commit({"backend/moved.py": None, "web/src/moved.ts": "moved"}, on=hub.base)
    there = hub.checkout(hub.merged(head, into=hub.base))
    assert hub.run(there, "pull_request") == ANSWER[BOTH]


@runs_the_step
@pytest.mark.parametrize(
    "changes, expected, base_in_checkout",
    [
        (["backend/a.py"], BACKEND, True),
        # Three commits pushed at once: the commit before them lies past the depth of the
        # checkout, and the step fetches it. Without it, every job would run.
        (["web/src/a.ts"] * 3, FRONTEND, False),
        # Every commit of the push counts, not the last alone.
        (["backend/a.py", "web/src/a.ts"], BOTH, False),
    ],
)
def test_the_step_reads_a_push_against_the_commit_before_it(
    hub, changes, expected, base_in_checkout
):
    head = before = hub.later
    for number, name in enumerate(changes):
        head = hub.commit({name: f"pushed {number}"}, on=head)
    there = hub.checkout(head)
    assert hub.holds(there, before) is base_in_checkout
    assert hub.run(there, "push", before) == ANSWER[expected]


@runs_the_step
@pytest.mark.parametrize(
    "event, before",
    [
        ("workflow_dispatch", ""),  # a run started by hand
        ("push", "0" * 40),  # the first push of a branch
        ("push", "1234567890" * 4),  # a commit the repository no longer has
        ("push", ""),
    ],
)
def test_the_step_runs_everything_when_there_is_no_base_to_read_against(hub, event, before):
    """The change is of the front end alone, so an answer read against anything would say so."""
    there = hub.checkout(hub.commit({"web/src/a.ts": "e"}, on=hub.later))
    assert hub.run(there, event, before) == ANSWER[BOTH]


@runs_the_step
def test_a_rule_that_breaks_fails_the_step_and_skips_no_job(hub):
    """The rule's script runs inside a pipe. Its failure fails the step, so it is seen, and
    leaves no answer, so the jobs that wait run."""
    rule = SCRIPT.relative_to(ROOT).as_posix()
    head = hub.commit({rule: "raise SystemExit(3)\n", "backend/a.py": "f"}, on=hub.base)
    code, answer = hub.step(hub.checkout(hub.merged(head, into=hub.base)), "pull_request")
    assert code != 0
    assert "false" not in answer
