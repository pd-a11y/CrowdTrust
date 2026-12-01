"""The accounts of the tests (system design 4.3.5, appendix D): infra/accounts.py creates what is
missing, leaves what exists, prints a new account's password once, and gives a participant the
claim the backend reads. Firebase Authentication is a stand-in here."""

import importlib.util
import io
import os
import pathlib
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api.verifier import participant_of  # noqa: E402

spec = importlib.util.spec_from_file_location("infra_accounts", ROOT / "infra" / "accounts.py")
accounts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(accounts)


@dataclass
class User:
    uid: str
    email: str
    email_verified: bool
    password: str
    custom_claims: dict | None = None


@dataclass
class FakeAuth:
    """The part of firebase_admin.auth the module uses, over a dict of accounts."""

    users: dict[str, User] = field(default_factory=dict)

    class UserNotFoundError(Exception):
        pass

    def get_user_by_email(self, email):
        if email not in self.users:
            raise self.UserNotFoundError(email)
        return self.users[email]

    def create_user(self, email, email_verified, password):
        user = User(f"uid-{len(self.users)}", email, email_verified, password)
        self.users[email] = user
        return user

    def set_custom_user_claims(self, uid, claims):
        (user,) = [u for u in self.users.values() if u.uid == uid]
        user.custom_claims = claims


# The scripts written for a test end their lines as a shell script does.
LF = "\n"
VERIFIED = "tester-verified@example.com"
UNVERIFIED = "tester-unverified@example.com"


def run(auth, *args):
    out = io.StringIO()
    code = accounts.run(auth, list(args), out)
    return code, out.getvalue()


def test_the_two_accounts_are_created_one_verified_one_not():
    auth = FakeAuth()
    code, out = run(auth, "accounts", VERIFIED, UNVERIFIED)
    assert code == 0
    assert auth.users[VERIFIED].email_verified is True
    assert auth.users[UNVERIFIED].email_verified is False


def test_each_new_account_gets_its_own_password_printed_once():
    auth = FakeAuth()
    _, out = run(auth, "accounts", VERIFIED, UNVERIFIED)
    first, second = auth.users[VERIFIED].password, auth.users[UNVERIFIED].password
    assert first != second and len(first) >= 20
    assert out.count(first) == 1 and out.count(second) == 1


def test_an_existing_account_is_left_as_it_is():
    auth = FakeAuth()
    run(auth, "accounts", VERIFIED, UNVERIFIED)
    before = {email: (u.uid, u.password, u.email_verified) for email, u in auth.users.items()}
    _, out = run(auth, "accounts", VERIFIED, UNVERIFIED)
    after = {email: (u.uid, u.password, u.email_verified) for email, u in auth.users.items()}
    assert after == before
    assert "password" not in out and out.count("left as it is") == 2


def test_a_participant_gets_the_claim_the_backend_reads():
    auth = FakeAuth()
    code, out = run(auth, "participant", "p7@example.com", "P-07")
    assert code == 0
    user = auth.users["p7@example.com"]
    assert user.custom_claims == {"participant": "P-07"}
    assert participant_of(user.custom_claims) == "P-07"
    assert "password" in out  # a new account


def test_a_participants_other_claims_stay():
    auth = FakeAuth()
    auth.users["p8@example.com"] = User("u8", "p8@example.com", True, "", {"role": "pilot"})
    _, out = run(auth, "participant", "p8@example.com", "P-08")
    user = auth.users["p8@example.com"]
    assert user.custom_claims == {"role": "pilot", "participant": "P-08"}
    assert user.email_verified is True and "password" not in out


@pytest.mark.parametrize("number", ["", "P 1", "x" * 33, "P/1"])
def test_a_participant_number_the_backend_would_ignore_is_refused(number):
    auth = FakeAuth()
    with pytest.raises(ValueError):
        run(auth, "participant", "p9@example.com", number)
    assert auth.users == {}


def test_the_rule_for_a_number_is_the_backends():
    for number in ("P-07", "a_b", "x" * 32, "x" * 33, "P 1", "P/1"):
        expected = participant_of({"participant": number}) is not None
        assert bool(accounts.PARTICIPANT.fullmatch(number)) is expected, number


def test_a_malformed_command_changes_nothing():
    auth = FakeAuth()
    assert run(auth, "accounts", VERIFIED)[0] == 2
    assert run(auth, "delete", VERIFIED, UNVERIFIED)[0] == 2
    assert accounts.main(["accounts"]) == 2
    assert auth.users == {}


def test_the_script_hands_its_arguments_to_the_module():
    script = (ROOT / "infra" / "05-test-accounts.sh").read_text(encoding="utf-8")
    assert 'source "$(dirname "$0")/lib.sh"' in script
    assert '"$PYTHON" "$INFRA_DIR/accounts.py" "$@"' in script
    assert "Safe to run again" in script


BASH = shutil.which("bash")
# On Windows the first bash on PATH may be the launcher of the Linux subsystem, which does not see
# these paths: skipped there.
needs_bash = pytest.mark.skipif(
    BASH is None or "system32" in BASH.lower(), reason="needs a POSIX bash on PATH"
)


def project_env(project: str) -> str:
    """config/prod.env with a project named."""
    env = (ROOT / "config" / "prod.env").read_text(encoding="utf-8")
    env = re.sub(r"(?m)^GCP_PROJECT_ID=.*$", f"GCP_PROJECT_ID={project}", env)
    return re.sub(r"(?m)^GCP_PROJECT_NUMBER=.*$", "GCP_PROJECT_NUMBER=123456", env)


# What Windows puts on PATH as `python3` while no Python came from the Microsoft Store: a
# placeholder that says where to get one and starts no interpreter.
PLACEHOLDER = LF.join(
    ['echo "Python was not found; run without arguments to install it" >&2', "exit 49", ""]
)


def run_script(tmp_path, env_file, *args, placeholders=(), admin_sdk=True):
    """infra/05-test-accounts.sh in a copy of infra/ and config/ (project crowdtrust-test), with a
    `python3` that hands infra/config.py to the real interpreter and, for infra/accounts.py, only
    notes the project it was given and its arguments. Returns the process and those notes.

    `placeholders` names the interpreters that are the placeholder instead; the stand-in is then
    the first of `python3` and `python` that is not one. Without `admin_sdk`, the stand-in cannot
    import firebase_admin, as an interpreter without the backend's packages cannot."""
    root = tmp_path / "repo"
    shutil.copytree(ROOT / "infra", root / "infra")
    (root / "config").mkdir()
    (root / "config" / "prod.env").write_text(
        project_env("crowdtrust-test"), encoding="utf-8", newline=LF
    )
    tools = tmp_path / "bin"
    tools.mkdir()
    seen = tmp_path / "accounts.log"
    if admin_sdk:
        importing = "exit 0"
    else:
        importing = "echo \"ModuleNotFoundError: No module named 'firebase_admin'\" >&2; exit 1"
    python = LF.join(
        [
            'case "$1 $2" in',
            f'  "-c import firebase_admin") {importing} ;;',
            f'  */accounts.py*) shift; echo "$GCP_PROJECT_ID $*" >> "{seen.as_posix()}" ;;',
            f'  *) exec "{pathlib.Path(sys.executable).as_posix()}" "$@" ;;',
            "esac",
            "",
        ]
    )
    stand_ins = {name: PLACEHOLDER for name in placeholders}
    working = [name for name in ("python3", "python") if name not in placeholders]
    if working:
        stand_ins[working[0]] = python
    stand_ins["gcloud"] = "exit 0" + LF
    for name, body in stand_ins.items():
        script = "#!/usr/bin/env bash" + LF + body
        (tools / name).write_text(script, encoding="utf-8", newline=LF)
        (tools / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"}
    env.pop("CROWDTRUST_ENV_FILE", None)
    if env_file is not None:
        env["CROWDTRUST_ENV_FILE"] = str(env_file)
    done = subprocess.run(
        [BASH, (root / "infra" / "05-test-accounts.sh").as_posix(), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return done, seen.read_text(encoding="utf-8").splitlines() if seen.exists() else []


@needs_bash
def test_the_script_run_gives_the_module_its_arguments_and_the_project(tmp_path):
    done, seen = run_script(tmp_path, None, "accounts", VERIFIED, UNVERIFIED)
    assert done.returncode == 0, done.stderr
    assert seen == [f"crowdtrust-test accounts {VERIFIED} {UNVERIFIED}"]


@needs_bash
def test_the_script_run_reads_the_env_file_that_is_named(tmp_path):
    """C.8: the rehearsal makes its test accounts in the throwaway project."""
    other = tmp_path / "rehearsal.env"
    other.write_text(project_env("crowdtrust-rehearsal"), encoding="utf-8", newline=LF)
    done, seen = run_script(tmp_path, other, "participant", VERIFIED, "7")
    assert done.returncode == 0, done.stderr
    assert seen == [f"crowdtrust-rehearsal participant {VERIFIED} 7"]


@needs_bash
def test_a_python3_that_starts_no_interpreter_is_passed_over(tmp_path):
    """The scripts are run from Git Bash on Windows (docs/setup/deployment.md), where `python3`
    can be on PATH and run nothing: they then use `python`."""
    done, seen = run_script(
        tmp_path, None, "accounts", VERIFIED, UNVERIFIED, placeholders=("python3",)
    )
    assert done.returncode == 0, done.stderr
    assert seen == [f"crowdtrust-test accounts {VERIFIED} {UNVERIFIED}"]


@needs_bash
def test_without_an_interpreter_the_script_stops_and_says_so(tmp_path):
    done, seen = run_script(
        tmp_path, None, "accounts", VERIFIED, UNVERIFIED, placeholders=("python3", "python")
    )
    assert done.returncode == 1
    assert "neither python3 nor python on PATH starts an interpreter" in done.stderr
    assert seen == []


def test_no_real_address_is_in_the_repository():
    """The addresses are arguments: nothing under infra/ or in the env file names a mailbox."""
    address = re.compile(r"[A-Za-z0-9._%+-]+@(?!example\.com)[A-Za-z0-9-]+\.[A-Za-z.]+")
    # Files only: running the tests leaves a folder of compiled files beside the scripts.
    paths = [*(ROOT / "infra").iterdir(), *(ROOT / "config").iterdir()]
    for path in (p for p in paths if p.is_file()):
        text = path.read_text(encoding="utf-8")
        found = [m for m in address.findall(text) if not m.endswith(".gserviceaccount.com")]
        assert found == [], path


@needs_bash
def test_a_python_without_the_admin_sdk_stops_the_script_before_accounts_py(tmp_path):
    """The first Python on PATH can be one without the backend's packages (Anaconda's, say):
    the script names it and says what to do, rather than end in an ImportError."""
    done, seen = run_script(tmp_path, None, "accounts", VERIFIED, UNVERIFIED, admin_sdk=False)
    assert done.returncode == 1
    assert seen == []
    assert "python3 (" in done.stderr and "cannot import firebase_admin" in done.stderr
    assert "-m pip install -r backend/requirements.txt" in done.stderr
    assert "first on PATH" in done.stderr
