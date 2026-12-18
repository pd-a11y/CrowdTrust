"""The freeze of the user test (system design 4.1.9, 4.3.5 item 13): while a pull request's own
config/prod.env says FREEZE=true, CI fails it when it changes the scoring parameters or the model
manifest (.github/scripts/freeze_guard.py, the `hygiene` job of ci.yml). The guard is run on pairs
of files made for each case, and the workflow's step against a git repository made for the
purpose, as the runner would run it on a pull request's merge commit."""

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
SCRIPT = ROOT / ".github" / "scripts" / "freeze_guard.py"


def load(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = load("freeze_guard", SCRIPT)
config = load("freeze_config", ROOT / "infra" / "config.py")
PROD_ENV = (ROOT / "config" / "prod.env").read_text(encoding="utf-8")
MANIFEST = '{"version": "qtrust-1", "bucket": "gs://crowdtrust-models", "files": []}\n'
# A params_version that config/prod.env does not hold. PARAMS_VERSION moves on with every new set of
# scoring parameters (system design B.1), so a fixed one would sooner or later be the file's own.
OTHER_PARAMS_VERSION = config.read(config.PROD_ENV)["PARAMS_VERSION"] + "-other"


def with_values(**changes: str) -> str:
    """config/prod.env's text with some values changed."""
    text = PROD_ENV
    for key, value in changes.items():
        text, count = re.subn(rf"(?m)^{key}=.*$", f"{key}={value}", text)
        assert count == 1, key
    return text


class PullRequest:
    """The two versions of config/prod.env and of the manifest, as files (None: no manifest)."""

    def __init__(self, tmp: pathlib.Path, base_env: str, head_env: str, base=None, head=None):
        self.paths = {
            name: tmp / name for name in ("base.env", "head.env", "base.json", "head.json")
        }
        self.paths["base.env"].write_text(base_env, encoding="utf-8")
        self.paths["head.env"].write_text(head_env, encoding="utf-8")
        for name, text in (("base.json", base), ("head.json", head)):
            if text is not None:
                self.paths[name].write_text(text, encoding="utf-8")

    def args(self) -> list[str]:
        names = ("base-env", "head-env", "base-manifest", "head-manifest")
        files = ("base.env", "head.env", "base.json", "head.json")
        return [
            part
            for name, file in zip(names, files, strict=True)
            for part in (f"--{name}", str(self.paths[file]))
        ]

    def problems(self) -> list[str]:
        return guard.freeze_problems(
            self.paths["base.env"],
            self.paths["head.env"],
            self.paths["base.json"],
            self.paths["head.json"],
        )


FROZEN = with_values(FREEZE="true")


def test_frozen_and_nothing_changed_passes(tmp_path, capsys):
    request = PullRequest(tmp_path, FROZEN, FROZEN, MANIFEST, MANIFEST)
    assert request.problems() == []
    assert guard.main(request.args()) == 0
    assert "nothing the freeze covers changed" in capsys.readouterr().out
    # No manifest on either side is no change either.
    assert PullRequest(tmp_path, FROZEN, FROZEN).problems() == []


@pytest.mark.parametrize(
    "key, value",
    [("PARAMS_VERSION", OTHER_PARAMS_VERSION), ("CROWD_K", "50"), ("NEW_ACCOUNT_CAP", "0.3")],
    ids=["PARAMS_VERSION", "CROWD_K", "NEW_ACCOUNT_CAP"],
)
def test_frozen_and_a_scoring_parameter_changed_fails_and_names_it(tmp_path, capsys, key, value):
    head = with_values(FREEZE="true", **{key: value})
    request = PullRequest(tmp_path, FROZEN, head)
    (problem,) = request.problems()
    assert problem.startswith(f"{key} changed from") and repr(value) in problem
    assert guard.main(request.args()) == 1
    out = capsys.readouterr().out
    assert f"::error::the user test's freeze is on (FREEZE=true): {key} changed" in out
    assert "set FREEZE=false in the same pull request" in out


@pytest.mark.parametrize(
    "base, head, expected",
    [
        (None, MANIFEST, "ml/MODEL_MANIFEST.json added"),
        (MANIFEST, None, "ml/MODEL_MANIFEST.json removed"),
        (MANIFEST, MANIFEST.replace("qtrust-1", "qtrust-2"), "ml/MODEL_MANIFEST.json changed"),
    ],
)
def test_frozen_and_the_manifest_added_removed_or_changed_fails(tmp_path, base, head, expected):
    request = PullRequest(tmp_path, FROZEN, FROZEN, base, head)
    assert request.problems() == [expected]
    assert guard.main(request.args()) == 1


def test_every_change_is_named_at_once(tmp_path):
    head = with_values(FREEZE="true", CROWD_K="50", PARAMS_VERSION=OTHER_PARAMS_VERSION)
    found = PullRequest(tmp_path, FROZEN, head, None, MANIFEST).problems()
    assert [problem.split()[0] for problem in found] == [
        "PARAMS_VERSION",
        "CROWD_K",
        "ml/MODEL_MANIFEST.json",
    ]


def test_not_frozen_passes_whatever_changed(tmp_path, capsys):
    head = with_values(FREEZE="false", CROWD_K="50", PARAMS_VERSION=OTHER_PARAMS_VERSION)
    request = PullRequest(tmp_path, PROD_ENV, head, None, MANIFEST)
    assert request.problems() == []
    assert guard.main(request.args()) == 0
    assert "the freeze of the user test is off" in capsys.readouterr().out


def test_a_pull_request_that_lifts_the_freeze_passes_with_its_change(tmp_path):
    """Lifting the freeze is then a line of the diff, where the new period of data starts."""
    head = with_values(FREEZE="false", PARAMS_VERSION=OTHER_PARAMS_VERSION)
    request = PullRequest(tmp_path, FROZEN, head, MANIFEST, None)
    assert request.problems() == []
    assert guard.main(request.args()) == 0


def test_a_pull_request_that_sets_the_freeze_is_held_by_it(tmp_path):
    head = with_values(FREEZE="true", CROWD_K="50")
    assert PullRequest(tmp_path, PROD_ENV, head).problems() == ["CROWD_K changed from '40' to '50'"]


def test_freeze_is_a_known_key_off_by_default_and_never_reaches_a_revision(tmp_path, capsys):
    assert config.read(config.PROD_ENV)["FREEZE"] == "false"
    assert "FREEZE" in config.KNOWN and "FREEZE" not in config.RUNTIME
    bad = tmp_path / "prod.env"
    bad.write_text(with_values(FREEZE="yes"), encoding="utf-8")
    assert config.main(["check"], path=bad) == 1
    assert "FREEZE: true or false" in capsys.readouterr().err


# ---------------------------------------------------------------- the workflow


def freeze_step() -> dict:
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    (found,) = [
        step
        for step in workflow["jobs"]["hygiene"]["steps"]
        if "freeze_guard.py" in str(step.get("run", ""))
    ]
    return found


def test_ci_runs_the_guard_on_pull_requests_only():
    step = freeze_step()
    assert step["if"] == "github.event_name == 'pull_request'"
    run = step["run"]
    assert "git show HEAD^1:config/prod.env" in run
    assert "git show HEAD^1:ml/MODEL_MANIFEST.json" in run
    assert "--head-env config/prod.env" in run and "--head-manifest ml/MODEL_MANIFEST.json" in run


BASH, GIT = shutil.which("bash"), shutil.which("git")
# On Windows the first bash on PATH may be the launcher of the Linux subsystem, which does not see
# these paths: skipped there.
runs_the_step = pytest.mark.skipif(
    GIT is None or BASH is None or "system32" in BASH.lower(),
    reason="needs git and a POSIX bash on PATH",
)


class Repository:
    """A git repository holding the guard, infra/config.py and config/prod.env, in which a pull
    request is merged into its base as GitHub merges it, and the step runs on the merge (bash -e,
    as the runner starts a step that names no shell)."""

    def __init__(self, tmp: pathlib.Path):
        self.tmp, self.repo = tmp, tmp / "repo"
        tools = tmp / "bin"
        tools.mkdir()
        python = f'#!/usr/bin/env bash\nexec "{pathlib.Path(sys.executable).as_posix()}" "$@"\n'
        (tools / "python").write_text(python, encoding="utf-8", newline="\n")
        (tools / "python").chmod(0o755)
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
            "RUNNER_TEMP": tmp.as_posix(),
        }
        self.env.pop("CROWDTRUST_ENV_FILE", None)
        self.git("init", "--quiet", str(self.repo), where=tmp)
        for source in (SCRIPT, ROOT / "infra" / "config.py"):
            target = self.repo / source.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, target)

    def git(self, *args: str, where: pathlib.Path | None = None) -> str:
        done = subprocess.run(
            [GIT, *args],
            cwd=where or self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def commit(self, env: str, manifest: str | None) -> str:
        """A commit with this config/prod.env and this manifest (None: none)."""
        (self.repo / "config").mkdir(exist_ok=True)
        (self.repo / "config" / "prod.env").write_text(env, encoding="utf-8", newline="\n")
        path = self.repo / "ml" / "MODEL_MANIFEST.json"
        if manifest is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(exist_ok=True)
            path.write_text(manifest, encoding="utf-8", newline="\n")
        self.git("add", "--all")
        self.git("commit", "--quiet", "--allow-empty", "--message", "a change")
        return self.git("rev-parse", "HEAD")

    def pull_request(self, base: tuple[str, str | None], head: tuple[str, str | None]):
        """The step's exit code and output on the merge of `head` into `base`."""
        base_commit = self.commit(*base)
        head_commit = self.commit(*head)
        self.git("checkout", "--quiet", "--detach", base_commit)
        self.git("merge", "--quiet", "--no-ff", "--message", "merge", head_commit)
        script = self.tmp / "step.sh"
        script.write_text(freeze_step()["run"], encoding="utf-8", newline="\n")
        done = subprocess.run(
            [BASH, "-e", script.as_posix()],
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        return done.returncode, done.stdout + done.stderr


@runs_the_step
@pytest.mark.parametrize(
    "base, head, code",
    [
        # Frozen, a change of the code only: the step passes.
        ((FROZEN, None), (FROZEN, None), 0),
        ((FROZEN, MANIFEST), (FROZEN, MANIFEST), 0),
        # Frozen: a manifest added, removed or changed, or a parameter changed, fails.
        ((FROZEN, None), (FROZEN, MANIFEST), 1),
        ((FROZEN, MANIFEST), (FROZEN, None), 1),
        ((FROZEN, MANIFEST), (FROZEN, MANIFEST.replace("1", "2")), 1),
        ((FROZEN, None), (with_values(FREEZE="true", CROWD_K="50"), None), 1),
        # The freeze lifted in the same pull request: it passes.
        ((FROZEN, None), (with_values(CROWD_K="50"), MANIFEST), 0),
    ],
)
def test_the_step_reads_the_base_from_the_merges_first_parent(tmp_path, base, head, code):
    found, output = Repository(tmp_path).pull_request(base, head)
    assert found == code, output
