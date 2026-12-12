"""The nightly audit check (system design 4.3.1, 4.3.5 item 10; audit-nightly.yml in
.github/workflows): it runs after the daily job has anchored the day, does nothing while the
production values it needs are empty, takes the Sepolia node's address from a secret, names
every contract of the record in order (infra/config.py, CHAIN_AUDIT_CONTRACTS) and reads their
events from the first contract's deployment block (CHAIN_FIRST_BLOCK). The workflow's
own steps are run with bash against a copy of the repository's configuration, with a stand-in
for tools/verify_audit.py, so that nothing reaches a network."""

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
WORKFLOW = ROOT / ".github" / "workflows" / "audit-nightly.yml"
OLD = "0x1111111111111111111111111111111111111111"
NEW = "0x2222222222222222222222222222222222222222"
# The five values without which the check does nothing.
NEEDED = {
    "GCP_PROJECT_ID": "crowdtrust-test",
    "VITE_API_BASE_URL": "https://api.crowdtrust.invalid",
    "CHAIN_CONTRACT_ADDRESS": NEW,
    "CHAIN_FIRST_BLOCK": "7654321",
    "VITE_EXAMPLE_POST_ID": "x:1845000000000000000",
}


def load(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


config = load("audit_nightly_config", ROOT / "infra" / "config.py")


def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def steps() -> list[dict]:
    return workflow()["jobs"]["audit"]["steps"]


def step_running(needle: str) -> dict:
    (found,) = [step for step in steps() if needle in str(step.get("run", ""))]
    return found


# ---------------------------------------------------------------- when it runs


def minutes_of_day(cron: str) -> int:
    """The minute of the day a daily cron line `M H * * *` names."""
    minute, hour, *rest = cron.split()
    assert rest == ["*", "*", "*"], cron
    return int(hour) * 60 + int(minute)


def test_the_check_runs_at_least_an_hour_after_the_daily_job_anchors_the_day():
    """GitHub's schedule is in UTC; the daily job's is in Malaysian time (UTC+8)."""
    (schedule,) = workflow()[True]["schedule"]  # YAML reads `on` as a boolean
    values = config.read()
    assert values["SCHEDULER_TIME_ZONE"] == "Asia/Kuala_Lumpur"
    check = (minutes_of_day(schedule["cron"]) + 8 * 60) % (24 * 60)
    anchor = minutes_of_day(values["SCHEDULE_CHAIN_DAILY"])
    assert 60 <= check - anchor < 12 * 60
    assert "workflow_dispatch" in workflow()[True]


def test_the_check_runs_steps_1_to_4_on_the_example_post_for_yesterday():
    run = step_running("tools/verify_audit.py")["run"]
    assert '--api "$VITE_API_BASE_URL"' in run and '"$VITE_EXAMPLE_POST_ID"' in run
    # No --day: the script's default is yesterday in Malaysia.
    assert "--day" not in run
    assert workflow()["permissions"] == {"contents": "read"}


def test_the_nodes_address_comes_from_the_secret_and_no_address_is_in_the_file():
    step = step_running("tools/verify_audit.py")
    assert step["env"] == {"SEPOLIA_RPC_URL": "${{ secrets.SEPOLIA_RPC_URL }}"}
    assert '--rpc "$SEPOLIA_RPC_URL"' in step["run"]
    assert not re.search(r"https?://", WORKFLOW.read_text(encoding="utf-8"))
    assert "SEPOLIA_RPC_URL" not in config.KNOWN
    assert "SEPOLIA_RPC_URL" not in (ROOT / "config" / "prod.env").read_text(encoding="utf-8")


def test_every_step_after_the_configuration_waits_for_it():
    config_step, *later = steps()[2:]
    assert config_step["id"] == "config"
    for step in later:
        assert step["if"] == "steps.config.outputs.configured == 'true'", step["name"]


def test_the_workflow_uses_the_actions_at_the_versions_ci_and_cd_use():
    """Dependabot updates the actions of every workflow together."""
    others = set()
    for name in ("ci.yml", "cd.yml"):
        text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
        others |= set(re.findall(r"uses: (\S+)", text))
    used = {step["uses"] for step in steps() if "uses" in step}
    assert used and used <= others


# ---------------------------------------------------------------- the contracts


def test_with_no_list_the_check_names_the_contract_in_use():
    values = {"CHAIN_CONTRACT_ADDRESS": NEW, "CHAIN_AUDIT_CONTRACTS": ""}
    assert config.audit_contracts(values) == [NEW]
    assert config.audit_contracts({"CHAIN_CONTRACT_ADDRESS": "", "CHAIN_AUDIT_CONTRACTS": ""}) == []


def test_a_list_gives_each_of_its_contracts_in_order():
    values = {"CHAIN_CONTRACT_ADDRESS": NEW, "CHAIN_AUDIT_CONTRACTS": f"{OLD}  {NEW}@2026-12-02"}
    assert config.audit_contracts(values) == [OLD, f"{NEW}@2026-12-02"]
    assert config.audit_contract_problems(values) == []


def env_file(tmp_path: pathlib.Path, **changes: str) -> pathlib.Path:
    """A copy of config/prod.env with some values changed."""
    text = (ROOT / "config" / "prod.env").read_text(encoding="utf-8")
    for key, value in changes.items():
        text, count = re.subn(rf"(?m)^{key}=.*$", f"{key}={value}", text)
        assert count == 1, key
    path = tmp_path / "prod.env"
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def test_the_configuration_check_refuses_a_list_that_does_not_end_with_the_contract_in_use(
    tmp_path, capsys
):
    wrong = env_file(
        tmp_path, CHAIN_CONTRACT_ADDRESS=NEW, CHAIN_AUDIT_CONTRACTS=f"{NEW} {OLD}@2026-12-02"
    )
    assert config.main(["check"], path=wrong) == 1
    assert "CHAIN_AUDIT_CONTRACTS: its last contract must be" in capsys.readouterr().err
    # Without a contract in use, no list can end with it.
    unset = env_file(tmp_path, CHAIN_AUDIT_CONTRACTS=OLD)
    assert config.main(["check"], path=unset) == 1
    # The same address in other letters is the same contract.
    right = env_file(
        tmp_path,
        CHAIN_CONTRACT_ADDRESS=NEW,
        CHAIN_AUDIT_CONTRACTS=f"{OLD} {NEW.upper().replace('0X', '0x')}@2026-12-02",
    )
    assert config.main(["check"], path=right) == 0


CHECKS_KEYS = ("CHAIN_AUDIT_CONTRACTS", "CHAIN_FIRST_BLOCK", "CHAIN_LOG_SPAN")


@pytest.mark.parametrize("key", CHECKS_KEYS)
def test_the_checks_keys_are_known_and_never_reach_a_revision(key):
    assert key in config.KNOWN
    assert key not in config.RUNTIME
    named = {**config.read(), "GCP_PROJECT_ID": "crowdtrust-test"}
    for role in ("public", "internal"):
        assert key not in config.runtime_env(named, role)


@pytest.mark.parametrize(
    "key, value, accepted",
    [
        ("CHAIN_FIRST_BLOCK", "", True),
        ("CHAIN_FIRST_BLOCK", "0", True),
        ("CHAIN_FIRST_BLOCK", "7654321", True),
        ("CHAIN_FIRST_BLOCK", "-1", False),
        ("CHAIN_FIRST_BLOCK", "1.5", False),
        ("CHAIN_FIRST_BLOCK", "latest", False),
        ("CHAIN_LOG_SPAN", "", True),
        ("CHAIN_LOG_SPAN", "1", True),
        ("CHAIN_LOG_SPAN", "0", False),
        ("CHAIN_LOG_SPAN", "2,000", False),
    ],
)
def test_the_first_block_and_the_span_are_empty_or_whole_numbers_in_range(
    tmp_path, capsys, key, value, accepted
):
    assert (config.main(["check"], path=env_file(tmp_path, **{key: value})) == 0) is accepted
    if not accepted:
        assert f"{key}: empty, or a whole number of at least" in capsys.readouterr().err


# ---------------------------------------------------------------- the steps, run with bash

BASH = shutil.which("bash")
# On Windows the first bash on PATH may be the launcher of the Linux subsystem, which does not see
# these paths: skipped there.
needs_bash = pytest.mark.skipif(
    BASH is None or "system32" in BASH.lower(), reason="needs a POSIX bash on PATH"
)
# The stand-in `python`: tools/verify_audit.py writes its arguments, one a line, to $CHECK_CALLS
# and answers $CHECK_OUTPUT with $CHECK_STATUS; anything else runs the interpreter of these tests.
PYTHON_SHIM = """#!/usr/bin/env bash
if [ "$1" = "tools/verify_audit.py" ]; then
  shift
  printf '%s\\n' "$@" > "$CHECK_CALLS"
  printf '%s\\n' "$CHECK_OUTPUT"
  exit "$CHECK_STATUS"
fi
exec "{python}" "$@"
"""


class Runner:
    """A copy of infra/ and config/ in which the workflow's steps run as the runner runs them
    (bash -e), with GitHub's files for the environment, the outputs and the summary."""

    def __init__(self, tmp: pathlib.Path, prod_env: pathlib.Path):
        self.tmp, self.repo = tmp, tmp / "repo"
        shutil.copytree(ROOT / "infra", self.repo / "infra")
        (self.repo / "config").mkdir()
        shutil.copy(prod_env, self.repo / "config" / "prod.env")
        tools = tmp / "bin"
        tools.mkdir()
        shim = PYTHON_SHIM.replace("{python}", pathlib.Path(sys.executable).as_posix())
        (tools / "python").write_text(shim, encoding="utf-8", newline="\n")
        (tools / "python").chmod(0o755)
        self.files = {name: tmp / name for name in ("env", "output", "summary", "calls")}
        for path in self.files.values():
            path.write_text("", encoding="utf-8")
        self.env = {
            **os.environ,
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "GITHUB_ENV": self.files["env"].as_posix(),
            "GITHUB_OUTPUT": self.files["output"].as_posix(),
            "GITHUB_STEP_SUMMARY": self.files["summary"].as_posix(),
            "RUNNER_TEMP": tmp.as_posix(),
            "CHECK_CALLS": self.files["calls"].as_posix(),
        }
        self.env.pop("CROWDTRUST_ENV_FILE", None)

    def run(self, script: str, **env: str) -> subprocess.CompletedProcess:
        path = self.tmp / "step.sh"
        path.write_text(script, encoding="utf-8", newline="\n")
        return subprocess.run(
            [BASH, "-e", path.as_posix()],
            cwd=self.repo,
            env={**self.env, **env},
            capture_output=True,
            text=True,
            timeout=120,
        )

    def read(self, name: str) -> str:
        return self.files[name].read_text(encoding="utf-8")

    def check(self, rpc="https://node.invalid/key", output="PASS: every step checks out", status=0):
        """The check's step, after the configuration's step has filled the environment."""
        configured = self.run(step_running("python infra/config.py check")["run"])
        assert configured.returncode == 0, configured.stderr
        assert "configured=true" in self.read("output")
        values = dict(line.split("=", 1) for line in self.read("env").splitlines())
        return self.run(
            step_running("tools/verify_audit.py")["run"],
            **values,
            SEPOLIA_RPC_URL=rpc,
            CHECK_OUTPUT=output,
            CHECK_STATUS=str(status),
        )


@needs_bash
@pytest.mark.parametrize("empty", sorted(NEEDED))
def test_the_check_does_nothing_while_one_of_the_five_values_is_empty(tmp_path, empty):
    runner = Runner(tmp_path, env_file(tmp_path, **{**NEEDED, empty: ""}))
    done = runner.run(step_running("python infra/config.py check")["run"])
    assert done.returncode == 0, done.stderr
    assert runner.read("output") == "configured=false\n"
    assert f"::notice::{empty} is empty in config/prod.env" in done.stdout


@needs_bash
def test_the_check_runs_once_the_five_values_are_set(tmp_path):
    runner = Runner(tmp_path, env_file(tmp_path, **NEEDED))
    done = runner.run(step_running("python infra/config.py check")["run"])
    assert done.returncode == 0, done.stderr
    assert runner.read("output") == "configured=true\n"
    assert f"VITE_API_BASE_URL={NEEDED['VITE_API_BASE_URL']}" in runner.read("env")


@needs_bash
def test_with_no_list_the_step_gives_one_contract(tmp_path):
    runner = Runner(tmp_path, env_file(tmp_path, **NEEDED, CHAIN_LOG_SPAN=""))
    done = runner.check()
    assert done.returncode == 0, done.stderr
    assert runner.read("calls").splitlines() == [
        "--api",
        NEEDED["VITE_API_BASE_URL"],
        "--rpc",
        "https://node.invalid/key",
        "--contract",
        NEW,
        "--from-block",
        "7654321",
        NEEDED["VITE_EXAMPLE_POST_ID"],
    ]


@needs_bash
def test_with_a_list_the_step_gives_each_contract_in_order(tmp_path):
    listed = f"{OLD} {NEW}@2026-12-02"
    changes = {**NEEDED, "CHAIN_AUDIT_CONTRACTS": listed, "CHAIN_LOG_SPAN": ""}
    runner = Runner(tmp_path, env_file(tmp_path, **changes))
    done = runner.check()
    assert done.returncode == 0, done.stderr
    calls = runner.read("calls").splitlines()
    assert calls[4:] == [
        "--contract",
        OLD,
        "--contract",
        f"{NEW}@2026-12-02",
        "--from-block",
        "7654321",
        NEEDED["VITE_EXAMPLE_POST_ID"],
    ]


@needs_bash
def test_a_span_in_the_env_file_reaches_the_check(tmp_path):
    runner = Runner(tmp_path, env_file(tmp_path, **NEEDED, CHAIN_LOG_SPAN="500"))
    done = runner.check()
    assert done.returncode == 0, done.stderr
    assert runner.read("calls").splitlines()[6:] == [
        "--from-block",
        "7654321",
        "--span",
        "500",
        NEEDED["VITE_EXAMPLE_POST_ID"],
    ]


@needs_bash
def test_a_failing_check_fails_the_run_and_its_lines_go_to_the_summary(tmp_path):
    runner = Runner(tmp_path, env_file(tmp_path, **NEEDED))
    output = "step 1 ok   chain of 2 entries\nstep 4 FAIL 2026-11-29: root differs\nFAIL: see"
    done = runner.check(output=output, status=1)
    assert done.returncode == 1
    summary = runner.read("summary")
    assert "## Nightly audit check" in summary
    assert "step 4 FAIL 2026-11-29: root differs" in summary and "FAIL: see" in summary


@needs_bash
def test_the_summary_never_takes_an_error_that_holds_the_nodes_address(tmp_path):
    runner = Runner(tmp_path, env_file(tmp_path, **NEEDED))
    rpc = "https://node.invalid/v3/a-providers-key"
    done = runner.check(rpc=rpc, output=f"Traceback: cannot reach {rpc}", status=1)
    assert done.returncode == 1
    summary = runner.read("summary")
    assert rpc not in summary and "stopped before its steps" in summary


@needs_bash
def test_a_missing_secret_fails_the_run_before_the_check(tmp_path):
    runner = Runner(tmp_path, env_file(tmp_path, **NEEDED))
    done = runner.check(rpc="")
    assert done.returncode == 1
    assert "::error::the secret SEPOLIA_RPC_URL is not set" in done.stdout
    assert runner.read("calls") == ""
