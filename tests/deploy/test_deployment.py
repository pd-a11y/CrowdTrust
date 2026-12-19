"""The deployment's files agree with each other (system design 4.1.9): config/prod.env holds only
known keys and no secret, the Dockerfile copies what exists, the CD workflow uses the names of
infra/config.py, the scheduler's jobs call the contract's internal routes, the manifest step stops
on a wrong hash, and the smoke test judges the responses it gets."""

import datetime
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]


def load(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


config = load("deploy_config", ROOT / "infra" / "config.py")
audit_logs = load("audit_logs", ROOT / "infra" / "audit_logs.py")
fetch_models = load("fetch_models", ROOT / ".github" / "scripts" / "fetch_models.py")
smoke = load("smoke", ROOT / "tools" / "smoke.py")

PROD = config.read()
NAMED = {**PROD, "GCP_PROJECT_ID": "crowdtrust-test", "GCP_PROJECT_NUMBER": "123456"}


# ---------------------------------------------------------------- config/prod.env


def test_prod_env_holds_only_known_keys_and_no_secret():
    assert config.problems(PROD) == []
    assert config.main(["check"]) == 0


def test_a_secret_or_an_unknown_key_is_rejected(tmp_path, capsys):
    bad = tmp_path / "prod.env"
    lines = [f"{key}=" for key in config.KNOWN] + ["FACTCHECK_API_KEY=abc", "SOMETHING_ELSE=1"]
    bad.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert config.main(["check"], path=bad) == 1
    err = capsys.readouterr().err
    assert "FACTCHECK_API_KEY: a secret" in err and "SOMETHING_ELSE" in err
    missing = tmp_path / "short.env"
    missing.write_text("GCP_PROJECT_ID=\n", encoding="utf-8")
    assert any(p.endswith("missing") for p in config.problems(config.read(missing)))


def names_given(text: str) -> set[str]:
    """The names a KEY=value text gives a value, its comments' included. A test of .env.example
    compares these names, never the file's text, so that its failure shows no line of the file."""
    return set(re.findall(r"\b([A-Z][A-Z0-9_]*)=", text))


def test_the_front_end_keys_are_the_ones_env_example_describes():
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    missing = sorted(set(config.FRONT_END) - names_given(example))
    assert missing == []


def test_the_runtime_keys_are_the_ones_the_service_reads():
    settings = (ROOT / "backend" / "settings.py").read_text(encoding="utf-8")
    for key in config.RUNTIME:
        assert f'"{key}"' in settings, key


# The calls through which backend/settings.py reads an environment variable, with its name.
READS = re.compile(r'(?:_int|_float|_text|_flag|_list|os\.environ\.get)\(\s*"([A-Z0-9_]+)"')


def variables_read(settings_text: str) -> set[str]:
    """The environment variables a copy of backend/settings.py reads."""
    return set(READS.findall(settings_text))


def keys_missing_from(example_text: str) -> list[str]:
    """The runtime keys of infra/config.py that a copy of .env.example does not carry."""
    lines = {line.split("=", 1)[0].strip() for line in example_text.splitlines() if "=" in line}
    return [key for key in config.RUNTIME if key not in lines]


def variables_no_list_knows(settings_text: str) -> list[str]:
    """The variables Settings reads that are neither a runtime key, nor forbidden in prod.env (a
    secret, or a value the build or the deployment sets), nor a name the deployment derives for
    the revision (runtime_env), so a setting added later cannot be left out of the lists (4.1.9)."""
    derived = set(config.runtime_env(NAMED, "internal")) - set(config.RUNTIME)
    known = set(config.RUNTIME) | config.FORBIDDEN | derived
    return sorted(variables_read(settings_text) - known)


def test_env_example_carries_every_runtime_key():
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    missing = keys_missing_from(example)
    assert missing == []
    # A copy without one key is caught.
    missing = keys_missing_from(example.replace("PUBLIC_TIMEOUT_S=", ""))
    assert missing == ["PUBLIC_TIMEOUT_S"]


def test_every_variable_the_settings_read_is_a_known_key():
    settings = (ROOT / "backend" / "settings.py").read_text(encoding="utf-8")
    # The pattern finds the reads at all: the settings of C.4 added last are among them.
    assert {"PUBLIC_TIMEOUT_S", "STAGE_READING_S", "FIRESTORE_DATABASE"} <= variables_read(settings)
    assert variables_no_list_knows(settings) == []
    # A copy that reads a variable no list knows is caught.
    broken = settings + '\nEXTRA = _int("SOMETHING_NEW", 1)\n'
    assert variables_no_list_knows(broken) == ["SOMETHING_NEW"]


def test_the_settings_of_c4_reach_the_revision():
    """C.4: T, the progress's step times and the database id are in prod.env with the design's
    values, and both services' revisions are given them."""
    assert PROD["PUBLIC_TIMEOUT_S"] == "15"
    stages = ("STAGE_READING_S", "STAGE_CHECKING_CLAIM_S", "STAGE_FINDING_FACT_CHECKS_S")
    assert tuple(PROD[key] for key in stages) == ("0.74", "0.3", "0.4")
    assert PROD["FIRESTORE_DATABASE"] == "(default)"
    for role in config.ROLES:
        env = config.runtime_env(NAMED, role)
        assert env["PUBLIC_TIMEOUT_S"] == "15"
        assert env["FIRESTORE_DATABASE"] == "(default)"
        assert all(key in env for key in stages)


def test_the_derived_names_follow_the_project():
    names = config.names(NAMED)
    assert names["RUN_SERVICE_ACCOUNT"] == "crowdtrust-api@crowdtrust-test.iam.gserviceaccount.com"
    assert (
        names["JOBS_SERVICE_ACCOUNT"] == "crowdtrust-jobs@crowdtrust-test.iam.gserviceaccount.com"
    )
    assert names["IMAGE"] == "asia-southeast1-docker.pkg.dev/crowdtrust-test/crowdtrust/api"
    assert names["SERVICE_URL"] == "https://crowdtrust-api-123456.asia-southeast1.run.app"
    assert names["JOBS_SERVICE_URL"] == "https://crowdtrust-jobs-123456.asia-southeast1.run.app"
    assert names["SECRET_BINDINGS"] == "FACTCHECK_API_KEY=factcheck-api-key:latest"


def test_the_two_services_have_the_values_of_c4():
    """C.4: the public service 60 s and at most 3 instances; the internal one 15 minutes, one
    instance, three requests at a time."""
    assert PROD["CLOUD_RUN_SERVICE"] == "crowdtrust-api"
    assert PROD["CLOUD_RUN_JOBS_SERVICE"] == "crowdtrust-jobs"
    assert (PROD["CLOUD_RUN_TIMEOUT"], PROD["CLOUD_RUN_MAX_INSTANCES"]) == ("60", "3")
    assert PROD["CLOUD_RUN_CONCURRENCY"] == "8"
    jobs = ("CLOUD_RUN_JOBS_TIMEOUT", "CLOUD_RUN_JOBS_MAX_INSTANCES", "CLOUD_RUN_JOBS_CONCURRENCY")
    assert tuple(PROD[key] for key in jobs) == ("900", "1", "3")


def test_the_role_is_never_in_prod_env():
    """C.2: the deployment gives each service its SERVICE_ROLE."""
    assert "SERVICE_ROLE" in config.FORBIDDEN
    assert "SERVICE_ROLE" not in PROD


@pytest.mark.threat("secret_leak")
def test_each_service_reads_only_its_secrets():
    """4.1.7: the public service the fact-check key, the internal one all three; neither the key
    the posts' pseudonyms were once derived from, which no service reads now (4.1.8.5)."""
    names = config.names(NAMED)

    def secrets(bindings):
        return {pair.split("=", 1)[1].removesuffix(":latest") for pair in bindings.split(",")}

    assert secrets(names["SECRET_BINDINGS"]) == {"factcheck-api-key"}
    assert secrets(names["JOBS_SECRET_BINDINGS"]) == set(config.SECRETS)
    assert len(config.SECRETS) == 3
    assert not set(config.RETIRED_SECRETS) & set(config.SECRETS)
    assert not set(config.RETIRED_SECRETS.values()) & set(config.SECRETS.values())


def test_the_revisions_environment_has_the_settings_and_never_a_secret():
    for role in ("public", "internal"):
        env = config.runtime_env(NAMED, role)
        assert set(config.RUNTIME) <= set(env)
        assert env["GOOGLE_CLOUD_PROJECT"] == env["FIREBASE_PROJECT_ID"] == "crowdtrust-test"
        assert env["SERVICE_ROLE"] == role
        assert not set(config.SECRETS.values()) & set(env)
        assert "MODEL_VERSION" not in env  # baked into the image


def test_only_the_internal_service_knows_the_schedulers_token():
    public = config.runtime_env(NAMED, "public")
    assert "SCHEDULER_AUDIENCE" not in public and "SCHEDULER_SERVICE_ACCOUNT" not in public
    internal = config.runtime_env(NAMED, "internal")
    assert internal["SCHEDULER_AUDIENCE"] == config.names(NAMED)["JOBS_SERVICE_URL"]
    assert internal["SCHEDULER_SERVICE_ACCOUNT"].startswith("crowdtrust-scheduler@")


def test_runtime_yaml_names_the_service(capsys):
    assert config.main(["runtime-yaml", "internal"]) == 0
    assert 'SERVICE_ROLE: "internal"' in capsys.readouterr().out
    assert config.main(["runtime-yaml", "public"]) == 0
    out = capsys.readouterr().out
    assert 'SERVICE_ROLE: "public"' in out and "SCHEDULER_AUDIENCE" not in out
    assert config.main(["runtime-yaml"]) == 2
    assert config.main(["runtime-yaml", "all"]) == 2


@pytest.mark.parametrize(("written", "used"), [("", "777"), ("888", "888")])
def test_the_project_number_can_come_from_the_environment(
    written, used, tmp_path, monkeypatch, capsys
):
    """Only while the file has none: infra/lib.sh looks it up until then."""
    text = config.PROD_ENV.read_text(encoding="utf-8")
    path = tmp_path / "prod.env"
    path.write_text(
        re.sub(r"(?m)^GCP_PROJECT_NUMBER=.*$", f"GCP_PROJECT_NUMBER={written}", text),
        encoding="utf-8",
    )
    monkeypatch.setenv("GCP_PROJECT_NUMBER", "777")
    assert config.main(["env"], path=path) == 0
    url = f"SERVICE_URL=https://crowdtrust-api-{used}.asia-southeast1.run.app\n"
    assert url in capsys.readouterr().out


# ---------------------------------------------------------------- the image


def copy_sources() -> list[str]:
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    return [line.split()[1] for line in text.splitlines() if line.startswith("COPY ")]


def test_the_dockerfile_copies_what_exists_and_the_contracts_artifact():
    sources = copy_sources()
    for source in sources:
        assert (ROOT / source).exists(), source
    assert "docs/chain/CrowdTrustAudit.json" in sources
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "USER crowdtrust" in text
    assert "backend.main:app" in text and "${PORT" in text
    # 4.1.7: the service writes its own request line; uvicorn's access log would hold the
    # client's address.
    assert "--no-access-log" in image_command(8080)


def run_instructions() -> list[str]:
    """The Dockerfile's RUN instructions, each with its continued lines joined."""
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8").replace("\\\n", " ")
    return [" ".join(line.split()) for line in text.splitlines() if line.startswith("RUN ")]


def test_the_base_images_packages_are_upgraded_before_the_dependencies():
    """4.3, appendix D: CD stops on a HIGH or CRITICAL finding of the image's scan that Debian has
    fixed, and the base image's tag can lag behind its updates, so they are taken at build time. The
    package lists are removed in the same RUN: removed in a later one, a layer would keep them."""
    runs = run_instructions()
    (upgrade,) = [i for i, run in enumerate(runs) if "apt-get -y upgrade" in run]
    (install,) = [i for i, run in enumerate(runs) if "pip install" in run]
    assert upgrade < install
    steps = [step.strip() for step in runs[upgrade].removeprefix("RUN ").split("&&")]
    assert steps[0] == "apt-get update"
    assert steps[-1] == "rm -rf /var/lib/apt/lists/*"


def test_no_debian_package_is_added_to_the_base_images():
    """The list of accepted findings is for the base image's packages, which the scan can only tell
    by their being of the operating system (4.3.3): so the image adds none of these itself."""
    runs = run_instructions()
    assert runs
    for run in runs:
        assert not re.search(r"\b(apt|apt-get|aptitude)\b[^&;|]*\binstall\b|\bdpkg\b", run), run


def image_command(port: int) -> list[str]:
    """The image's CMD as a command line for this machine: the shell's variables filled in, the
    port given, the log level at the most talkative the image allows (info), and the host bound
    to this machine only. uvicorn runs from this interpreter."""
    import shlex

    (cmd_line,) = [
        line
        for line in (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines()
        if line.startswith("CMD ")
    ]
    shell = json.loads(cmd_line.removeprefix("CMD "))[-1]
    shell = shell.removeprefix("exec ")
    shell = shell.replace("${PORT:-8080}", str(port)).replace(
        "${UVICORN_LOG_LEVEL:-warning}", "info"
    )
    words = shlex.split(shell.replace("--host 0.0.0.0", "--host localhost"))
    assert words[0] == "uvicorn", words
    return [sys.executable, "-m", *words]


def free_port() -> int:
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_the_server_started_as_the_image_starts_it_prints_no_client_address():
    """4.1.7 and 4.3.3: nothing the process prints holds an IP address, even at the info level
    and for a request that came through proxies (X-Forwarded-For). The server runs with the
    memory store as the public service, on a free port. The test skips only where no process can
    be started or the server runs and never answers; a server that ends by itself fails it."""
    import time
    import urllib.request

    port = free_port()
    env = {**os.environ, "CROWDTRUST_STORE": "memory", "SERVICE_ROLE": "public"}
    env["PYTHONUNBUFFERED"] = "1"
    try:
        server = subprocess.Popen(
            image_command(port),
            cwd=ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    except OSError as error:
        pytest.skip(f"no server process: {error}")
    forwarded = "203.0.113.9, 2001:db8::1"
    request = urllib.request.Request(
        f"http://localhost:{port}/health", headers={"X-Forwarded-For": forwarded}
    )
    status = None
    try:
        # Wait for the server to answer, not for a fixed time.
        deadline = time.monotonic() + 60
        while status is None and server.poll() is None and time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
                    status = response.status
            except OSError:
                time.sleep(0.1)
    finally:
        ended_by_itself = server.poll() is not None
        server.terminate()
        printed = server.communicate(timeout=30)[0].decode("utf-8", "replace")
    if status is None and ended_by_itself:
        # The image's own command does not run: a wrong option, or an application that does not
        # load. That is what this test is here to see, so it is no reason to skip.
        pytest.fail(f"the image's command ended with {server.returncode}: {printed[-500:]}")
    if status is None:
        pytest.skip(f"the server ran and did not answer within the minute: {printed[-500:]}")
    assert status == 200
    assert '"path": "/health"' in printed, printed  # the service's own request line is there
    assert "203.0.113.9" not in printed and "2001:db8::1" not in printed, printed
    assert re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", printed) == [], printed


def test_the_docker_context_lets_every_copied_path_through():
    allowed = {
        line[1:].rstrip("/")
        for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.startswith("!")
    }
    for source in copy_sources():
        top = source.rstrip("/")
        assert top in allowed or top.split("/")[0] in allowed, source


# ---------------------------------------------------------------- the workflows


def backend_steps() -> list[dict]:
    text = (ROOT / ".github" / "workflows" / "cd.yml").read_text(encoding="utf-8")
    return yaml.safe_load(text)["jobs"]["backend"]["steps"]


def runs() -> list[str]:
    return [str(step.get("run", "")) for step in backend_steps()]


def deploy_of(service_variable: str) -> str:
    """The run text of the one step that deploys the service named by that variable."""
    found = [r for r in runs() if f'gcloud run deploy "${service_variable}"' in r]
    assert len(found) == 1, service_variable
    return found[0]


def test_cd_deploys_both_services():
    """Figure 4.2, C.2, C.4: one image, two services, each with its account, role, secrets and
    values; the internal one closed to the internet."""
    public = deploy_of("CLOUD_RUN_SERVICE")
    internal = deploy_of("CLOUD_RUN_JOBS_SERVICE")
    for text in (public, internal):
        assert '--image "$IMAGE:$GITHUB_SHA"' in text and "httpGet.path=/health" in text
        assert "--no-traffic" in text
    assert "runtime-yaml public" in public and "runtime-yaml internal" in internal
    assert '--service-account "$RUN_SERVICE_ACCOUNT"' in public
    assert '--set-secrets "$SECRET_BINDINGS"' in public
    assert "--ingress all --allow-unauthenticated" in public
    assert '--timeout "$CLOUD_RUN_TIMEOUT"' in public
    assert '--service-account "$JOBS_SERVICE_ACCOUNT"' in internal
    assert '--set-secrets "$JOBS_SECRET_BINDINGS"' in internal
    assert "--ingress internal --no-allow-unauthenticated" in internal
    assert "--ingress all" not in internal
    assert "--allow-unauthenticated" not in internal.replace("--no-allow-unauthenticated", "")
    assert "--min-instances 0" in internal
    assert '--max-instances "$CLOUD_RUN_JOBS_MAX_INSTANCES"' in internal
    assert '--concurrency "$CLOUD_RUN_JOBS_CONCURRENCY"' in internal
    assert '--timeout "$CLOUD_RUN_JOBS_TIMEOUT"' in internal


def test_traffic_moves_only_after_both_revisions_and_the_smoke_test():
    texts = runs()

    def first(needle):
        return next(i for i, text in enumerate(texts) if needle in text)

    switch = first("--to-latest")
    assert first('run deploy "$CLOUD_RUN_SERVICE"') < switch
    assert first('run deploy "$CLOUD_RUN_JOBS_SERVICE"') < switch
    assert first("python tools/smoke.py") < switch
    for service in ("$CLOUD_RUN_SERVICE", "$CLOUD_RUN_JOBS_SERVICE"):
        assert f'update-traffic "{service}" --region "$GCP_REGION" --to-latest' in texts[switch]
        # The run's summary says how to roll each back.
        assert f"update-traffic {service} --region $GCP_REGION --to-revisions" in texts[switch]


def test_a_service_that_does_not_exist_is_created_with_the_traffic():
    """gcloud run deploy refuses --no-traffic for a new service: CD looks first."""
    step = next(text for text in runs() if "PUBLIC_EXISTS=" in text)
    assert "gcloud run services describe" in step and "JOBS_EXISTS=" in step
    assert '[ "$PUBLIC_EXISTS" = true ]' in deploy_of("CLOUD_RUN_SERVICE")
    assert '[ "$JOBS_EXISTS" = true ]' in deploy_of("CLOUD_RUN_JOBS_SERVICE")


def test_the_cd_workflow_runs_the_seven_steps_from_the_configuration():
    text = (ROOT / ".github" / "workflows" / "cd.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    assert workflow[True]["push"]["branches"] == ["main"]  # YAML reads `on` as a boolean
    assert workflow["permissions"] == {"contents": "read", "id-token": "write"}
    assert workflow["concurrency"]["cancel-in-progress"] is False
    assert set(workflow["jobs"]) == {"config", "backend", "web", "extension"}
    for job in ("backend", "web", "extension"):
        assert workflow["jobs"][job]["if"] == "needs.config.outputs.configured == 'true'"
    assert workflow["jobs"]["web"]["needs"] == ["config", "backend"]
    backend = "\n".join(str(step.get("run", "")) for step in workflow["jobs"]["backend"]["steps"])
    for needed in (
        "python infra/config.py env",
        "fetch_models.py",
        'docker build --build-arg "GIT_SHA=$GITHUB_SHA"',
        "deploy --only firestore",
        "for group in checks reports factcheck_cache rate_limits users",
        'fields ttls update expires_at --collection-group "$group"',
        "python infra/config.py runtime-yaml",
        "--startup-probe",
        '--set-secrets "$SECRET_BINDINGS"',
        "--no-traffic",
        "python tools/smoke.py",
        "--to-latest",
    ):
        assert needed in backend, needed
    assert "service_account_key" not in text and "GOOGLE_CREDENTIALS" not in text


def database_step() -> str:
    """The run text of CD's step 4, the one that deploys the database's files."""
    found = [r for r in runs() if "deploy --only firestore" in r]
    assert len(found) == 1
    return found[0]


def test_the_database_step_only_adds():
    """4.1.9, C.4: step 4 is not rolled back with the traffic, so it never deletes an index or a
    field setting; the TTL policies are still turned on after it."""
    step = database_step()
    commands = [line for line in step.splitlines() if not line.strip().startswith("#")]
    deploy = next(line for line in commands if "deploy --only firestore" in line)
    assert "--non-interactive" in deploy
    assert not any("--force" in line for line in commands)
    assert step.index("deploy --only firestore") < step.index("fields ttls update expires_at")
    assert "for group in checks reports factcheck_cache rate_limits users" in step


def test_the_database_step_comes_before_the_first_revision():
    """C.4: step 4 comes before step 5."""
    texts = runs()
    database = texts.index(database_step())
    first_deploy = next(i for i, text in enumerate(texts) if "gcloud run deploy" in text)
    assert database < first_deploy


def test_a_ttl_policy_is_asked_for_without_waiting_and_one_under_way_is_left_alone():
    """A policy takes ten minutes or more to become active, and the first deployment asks for
    five: waited for one after another, they would hold the job for most of an hour with the image
    pushed and nothing deployed. Each is asked for with --async; one already CREATING or ACTIVE is
    not asked for again."""
    commands = [line for line in database_step().splitlines() if not line.strip().startswith("#")]
    (start,) = [i for i, line in enumerate(commands) if "fields ttls update expires_at" in line]
    update = " ".join(commands[start : start + 2])
    assert "--enable-ttl" in update and "--async" in update
    assert '[ "$state" != "ACTIVE" ] && [ "$state" != "CREATING" ]' in commands[start - 1]
    # What the step prints for a policy it asked for says so, not that the policy is on.
    assert "enabled now" not in database_step()
    assert "asked for, not active yet" in database_step()


def test_ci_builds_the_image_and_checks_the_configuration():
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "docker build" in text and "tools/smoke.py" in text
    assert "python infra/config.py check" in text
    assert "hosting:channel:deploy" in text


def test_the_scheduler_calls_the_contracts_internal_routes():
    script = (ROOT / "infra" / "04-scheduler.sh").read_text(encoding="utf-8")
    called = set(re.findall(r" (/internal/[a-z/]+) ", script))
    spec = yaml.safe_load((ROOT / "docs" / "api" / "openapi.yaml").read_text(encoding="utf-8"))
    assert called == {path for path in spec["paths"] if path.startswith("/internal/")}


def test_the_scheduler_targets_the_internal_service_with_its_timeout():
    """C.2, C.4: the jobs call the internal service's URL, the token names it as audience, the
    attempt deadline is its request timeout, and the scheduler's account may invoke it."""
    script = (ROOT / "infra" / "04-scheduler.sh").read_text(encoding="utf-8")
    assert '--uri "$JOBS_SERVICE_URL$path"' in script
    assert '--oidc-token-audience "$JOBS_SERVICE_URL"' in script
    assert '--attempt-deadline "${CLOUD_RUN_JOBS_TIMEOUT}s"' in script
    assert "$SERVICE_URL" not in script and "{CLOUD_RUN_TIMEOUT}" not in script
    assert 'add-iam-policy-binding "$CLOUD_RUN_JOBS_SERVICE"' in script
    assert '--member "serviceAccount:$SCHEDULER_SERVICE_ACCOUNT" --role roles/run.invoker' in script
    # It stops before changing anything when the internal service is not deployed yet.
    assert script.index('services describe "$CLOUD_RUN_JOBS_SERVICE"') < script.index("job() {")


def test_each_service_account_has_only_its_roles():
    """Which secrets each account reads is infra/02-secrets.sh's, run below."""
    project = (ROOT / "infra" / "01-project.sh").read_text(encoding="utf-8")
    assert "ensure_service_account crowdtrust-jobs" in project
    assert '"serviceAccount:$RUN_SERVICE_ACCOUNT" roles/firebaseauth.admin' in project
    assert '"serviceAccount:$JOBS_SERVICE_ACCOUNT" roles/firebaseauth.admin' not in project
    assert '"serviceAccount:$JOBS_SERVICE_ACCOUNT" roles/datastore.user' in project


def test_maintenance_pauses_the_three_jobs_and_holds_both_services():
    """4.2.5: on pauses the jobs first, off resumes them last."""
    script = (ROOT / "infra" / "maintenance.sh").read_text(encoding="utf-8")
    scheduler = (ROOT / "infra" / "04-scheduler.sh").read_text(encoding="utf-8")
    jobs = set(re.findall(r"^job (crowdtrust-[a-z-]+) ", scheduler, re.MULTILINE))
    assert len(jobs) == 3 and all(job in script for job in jobs)
    assert 'SERVICES=("$CLOUD_RUN_SERVICE" "$CLOUD_RUN_JOBS_SERVICE")' in script
    assert '--update-env-vars "MAINTENANCE_MODE=$mode"' in script
    on = script[script.index("  on)") : script.index("  off)")]
    off = script[script.index("  off)") :]
    assert on.index("scheduler_jobs pause") < on.index("set_mode true")
    assert off.index("set_mode false") < off.index("scheduler_jobs resume")


BASH = shutil.which("bash")
# The script is run for real against a stand-in for gcloud. On Windows the first bash on PATH may
# be the launcher of the Linux subsystem, which does not see these paths: skipped there.
needs_bash = pytest.mark.skipif(
    BASH is None or "system32" in BASH.lower(), reason="needs a POSIX bash on PATH"
)
FOLLOWS_LATEST = [{"latestRevision": True, "percent": 100}]
PINNED = [{"revisionName": "crowdtrust-api-0a1b2c3-41", "percent": 100}]


def run_maintenance(tmp_path, mode, traffic, jobs="ENABLED", describe_fails=False):
    """infra/maintenance.sh in a copy of the repository's infra/ and config/, with a project named,
    and a `gcloud` that answers `run services describe` with `traffic`, `scheduler jobs describe`
    with the state `jobs` for every job (or, with `describe_fails`, with an error and exit 1), and
    logs every call. Returns the finished process and the calls that change something."""
    root = tmp_path / "repo"
    shutil.copytree(ROOT / "infra", root / "infra")
    (root / "config").mkdir()
    env = (ROOT / "config" / "prod.env").read_text(encoding="utf-8")
    env = re.sub(r"(?m)^GCP_PROJECT_ID=.*$", "GCP_PROJECT_ID=crowdtrust-test", env)
    env = re.sub(r"(?m)^GCP_PROJECT_NUMBER=.*$", "GCP_PROJECT_NUMBER=123456", env)
    (root / "config" / "prod.env").write_text(env, encoding="utf-8", newline="\n")
    tools = tmp_path / "bin"
    tools.mkdir()
    log = tmp_path / "gcloud.log"
    described = tmp_path / "service.json"
    described.write_text(json.dumps({"spec": {"traffic": traffic}}), encoding="utf-8")
    job_answer = (
        'echo "ERROR: (gcloud.scheduler.jobs.describe) PERMISSION_DENIED" >&2; exit 1'
        if describe_fails
        else f'echo "{jobs}"'
    )
    scripts = {
        "gcloud": f'echo "$*" >> "{log.as_posix()}"\n'
        f'if [ "$1 $2 $3" = "run services describe" ]; then cat "{described.as_posix()}"; fi\n'
        f'if [ "$1 $2 $3" = "scheduler jobs describe" ]; then {job_answer}; fi\n',
        # The scripts take python3 when there is one; this is the interpreter running the tests.
        "python3": f'exec "{pathlib.Path(sys.executable).as_posix()}" "$@"\n',
    }
    for name, body in scripts.items():
        (tools / name).write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8", newline="\n")
        (tools / name).chmod(0o755)
    path = f"{tools}{os.pathsep}{os.environ['PATH']}"
    done = subprocess.run(
        [BASH, (root / "infra" / "maintenance.sh").as_posix(), mode],
        env={**os.environ, "PATH": path},
        capture_output=True,
        text=True,
        timeout=120,
    )
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return done, [call for call in calls if "describe" not in call]


@needs_bash
def test_maintenance_on_pauses_the_jobs_and_then_switches_both_services(tmp_path):
    done, changes = run_maintenance(tmp_path, "on", FOLLOWS_LATEST)
    assert done.returncode == 0, done.stderr
    kinds = [" ".join(call.split()[:3]) for call in changes]
    assert kinds == ["scheduler jobs pause"] * 3 + ["run services update"] * 2
    updates = [call for call in changes if call.startswith("run services update")]
    assert all("--update-env-vars MAINTENANCE_MODE=true" in call for call in updates)
    assert [call.split()[3] for call in updates] == ["crowdtrust-api", "crowdtrust-jobs"]


@needs_bash
def test_maintenance_off_switches_both_services_and_then_resumes_the_jobs(tmp_path):
    done, changes = run_maintenance(tmp_path, "off", FOLLOWS_LATEST, jobs="PAUSED")
    assert done.returncode == 0, done.stderr
    kinds = [" ".join(call.split()[:3]) for call in changes]
    assert kinds == ["run services update"] * 2 + ["scheduler jobs resume"] * 3
    assert all("MAINTENANCE_MODE=false" in call for call in changes[:2])


@needs_bash
@pytest.mark.parametrize("mode", ["on", "off"])
def test_maintenance_changes_nothing_while_traffic_is_pinned_to_an_older_revision(tmp_path, mode):
    """After a rollback, or a deployment that stopped half-way, a new revision gets no traffic,
    so the switch would not reach the serving one: the script stops first and names the services."""
    done, changes = run_maintenance(tmp_path, mode, PINNED)
    assert done.returncode == 1
    assert changes == []
    assert "crowdtrust-api: its traffic is pinned" in done.stderr
    assert "crowdtrust-jobs: its traffic is pinned" in done.stderr
    assert "Nothing was changed" in done.stderr


@needs_bash
def test_public_maintenance_holds_the_public_service_alone_and_pauses_no_job(tmp_path):
    """The end of the project (docs/decommissioning.md, step 2): the extensions still installed are
    refused, while the internal service and its jobs close the last day."""
    done, changes = run_maintenance(tmp_path, "public-on", FOLLOWS_LATEST)
    assert done.returncode == 0, done.stderr
    assert len(changes) == 1
    (update,) = changes
    assert update.startswith("run services update crowdtrust-api ")
    assert "--update-env-vars MAINTENANCE_MODE=true" in update


@needs_bash
def test_public_maintenance_changes_nothing_while_the_public_traffic_is_pinned(tmp_path):
    done, changes = run_maintenance(tmp_path, "public-on", PINNED)
    assert done.returncode == 1
    assert changes == []
    assert "crowdtrust-api: its traffic is pinned" in done.stderr
    assert "Nothing was changed" in done.stderr


@needs_bash
def test_off_after_public_maintenance_reopens_both_services_and_resumes_no_running_job(tmp_path):
    """After public-on every job still runs (ENABLED); Cloud Scheduler resumes only a PAUSED job,
    so off leaves them as they are."""
    done, changes = run_maintenance(tmp_path, "off", FOLLOWS_LATEST, jobs="ENABLED")
    assert done.returncode == 0, done.stderr
    assert [" ".join(call.split()[:4]) for call in changes] == [
        "run services update crowdtrust-api",
        "run services update crowdtrust-jobs",
    ]
    assert all("MAINTENANCE_MODE=false" in call for call in changes)
    assert done.stdout.count("not PAUSED, left as it is") == 3


@needs_bash
def test_on_leaves_a_job_that_is_already_paused(tmp_path):
    """A job paused by hand (the recheck at the end of the project) is not paused again: Cloud
    Scheduler pauses only an ENABLED job."""
    done, changes = run_maintenance(tmp_path, "on", FOLLOWS_LATEST, jobs="PAUSED")
    assert done.returncode == 0, done.stderr
    assert [" ".join(call.split()[:3]) for call in changes] == ["run services update"] * 2


@needs_bash
def test_on_stops_before_any_service_changes_when_a_job_state_cannot_be_read(tmp_path):
    """A failed `scheduler jobs describe` (permission, network, a job that does not exist) stops
    `on` before the services go to 503: "no writes" would not hold with the jobs still running."""
    done, changes = run_maintenance(tmp_path, "on", FOLLOWS_LATEST, describe_fails=True)
    assert done.returncode != 0
    assert not any(call.startswith("run services update") for call in changes)
    assert not any(call.startswith("scheduler jobs pause") for call in changes)
    assert "left as it is" not in done.stdout
    assert "PERMISSION_DENIED" in done.stderr


@needs_bash
def test_off_fails_rather_than_leave_the_jobs_paused_in_silence(tmp_path):
    """After a restore, a failed `scheduler jobs describe` must not end `off` with success and the
    three jobs still paused: it exits non-zero, and no job is said to be resumed or left."""
    done, changes = run_maintenance(tmp_path, "off", FOLLOWS_LATEST, describe_fails=True)
    assert done.returncode != 0
    assert not any(call.startswith("scheduler jobs resume") for call in changes)
    assert not re.search(r"(?m)^crowdtrust-[a-z-]+: resumed$", done.stdout)
    assert "left as it is" not in done.stdout


# ---------------------------------------------------------------- 01-project.sh: logs, audit logs

POLICY = {
    "bindings": [{"role": "roles/owner", "members": ["user:owner@example.com"]}],
    "etag": "BwYabc=",
    "version": 1,
}


def project_env(project: str) -> str:
    """config/prod.env with a project named."""
    env = (ROOT / "config" / "prod.env").read_text(encoding="utf-8")
    env = re.sub(r"(?m)^GCP_PROJECT_ID=.*$", f"GCP_PROJECT_ID={project}", env)
    return re.sub(r"(?m)^GCP_PROJECT_NUMBER=.*$", "GCP_PROJECT_NUMBER=123456", env)


# What Google Cloud answered on the first run on a new project, the moment after the database's
# creation, and a refusal of another kind.
SETTLING = (
    "ERROR: (gcloud.firestore.databases.update) ABORTED: There are concurrent database changes, "
    "please try again."
)
DENIED = "ERROR: (gcloud.firestore.databases.update) PERMISSION_DENIED: the caller lacks it"


def run_project(
    tmp_path,
    policy,
    bucket_exists=False,
    env_file=None,
    database_exists=True,
    refusals=0,
    refusal=SETTLING,
    refuses="firestore databases update",
):
    """infra/01-project.sh in a copy of infra/ and config/ (project crowdtrust-test), against a
    `gcloud` that logs every call, fails `logging buckets describe` unless the bucket exists,
    answers `projects get-iam-policy` with `policy` and keeps the file `set-iam-policy` is given.
    With env_file, CROWDTRUST_ENV_FILE names it; without database_exists, `firestore databases
    describe` fails. The command that starts with `refuses` fails its first `refusals` calls with
    `refusal` on standard error. `sleep` waits for nothing and is logged as a call,
    `sleep <seconds>`.
    Returns the process, the calls and the policy written (None when none was)."""
    root = tmp_path / "repo"
    shutil.copytree(ROOT / "infra", root / "infra")
    (root / "config").mkdir()
    (root / "config" / "prod.env").write_text(
        project_env("crowdtrust-test"), encoding="utf-8", newline="\n"
    )
    tools = tmp_path / "bin"
    tools.mkdir()
    log, held, written = tmp_path / "gcloud.log", tmp_path / "policy.json", tmp_path / "set.json"
    refused = tmp_path / "refused"
    held.write_text(json.dumps(policy), encoding="utf-8")
    bucket = "exit 0" if bucket_exists else "exit 1"
    database = "exit 0" if database_exists else "exit 1"
    gcloud = (
        f'echo "$*" >> "{log.as_posix()}"\n'
        'case "$*" in\n'
        f'  "{refuses}"*)\n'
        f'    echo x >> "{refused.as_posix()}"\n'
        f'    if [ "$(wc -l < "{refused.as_posix()}")" -le {refusals} ]; then\n'
        f'      echo "{refusal}" >&2\n'
        "      exit 1\n"
        "    fi ;;\n"
        "esac\n"
        'case "$1 $2 $3" in\n'
        f'  "logging buckets describe") {bucket} ;;\n'
        f'  "firestore databases describe") {database} ;;\n'
        f'  "projects get-iam-policy "*) cat "{held.as_posix()}" ;;\n'
        f'  "projects set-iam-policy "*) cat "$4" > "{written.as_posix()}" ;;\n'
        "esac\n"
    )
    scripts = {
        "gcloud": gcloud,
        "python3": f'exec "{pathlib.Path(sys.executable).as_posix()}" "$@"\n',
        "sleep": f'echo "sleep $*" >> "{log.as_posix()}"\n',
    }
    for name, body in scripts.items():
        (tools / name).write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8", newline="\n")
        (tools / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"}
    env.pop("CROWDTRUST_ENV_FILE", None)
    if env_file is not None:
        env["CROWDTRUST_ENV_FILE"] = str(env_file)
    done = subprocess.run(
        [BASH, (root / "infra" / "01-project.sh").as_posix()],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    result = json.loads(written.read_text(encoding="utf-8")) if written.exists() else None
    return done, calls, result


def position(calls: list[str], start: str) -> int:
    """The index of the first call that starts with `start`."""
    return next(i for i, call in enumerate(calls) if call.startswith(start))


SINK_DESTINATION = (
    "logging.googleapis.com/projects/crowdtrust-test/locations/asia-southeast1/buckets/"
    "crowdtrust-logs"
)


def test_the_log_bucket_is_a_derived_name_in_the_region():
    assert config.names(NAMED)["LOG_BUCKET"] == "crowdtrust-logs"
    assert "LOG_BUCKET" not in config.KNOWN
    script = (ROOT / "infra" / "01-project.sh").read_text(encoding="utf-8")
    assert 'buckets create "$LOG_BUCKET" --location "$GCP_REGION" --retention-days 30' in script


@needs_bash
def test_a_missing_log_bucket_is_created_and_the_default_sink_pointed_at_it(tmp_path):
    """4.1.7, C.2: a bucket in the project's region, 30 days; then _Default to it, before the
    service accounts, so that nothing a service writes reaches the global bucket."""
    done, calls, _ = run_project(tmp_path, POLICY)
    assert done.returncode == 0, done.stderr
    create = calls[position(calls, "logging buckets create")]
    assert "crowdtrust-logs --location asia-southeast1 --retention-days 30" in create
    assert not any(call.startswith("logging buckets update") for call in calls)
    sink = calls[position(calls, "logging sinks update _Default")]
    assert sink.split()[4] == SINK_DESTINATION
    assert 'NOT LOG_ID("cloudaudit.googleapis.com/activity")' in sink
    first_account = position(calls, "iam service-accounts")
    assert position(calls, "logging buckets create") < position(calls, "logging sinks update")
    assert position(calls, "logging sinks update") < first_account


@needs_bash
def test_an_existing_log_bucket_only_gets_its_retention_set(tmp_path):
    done, calls, _ = run_project(tmp_path, POLICY, bucket_exists=True)
    assert done.returncode == 0, done.stderr
    assert not any(call.startswith("logging buckets create") for call in calls)
    update = calls[position(calls, "logging buckets update")]
    assert "crowdtrust-logs --location asia-southeast1 --retention-days 30" in update
    assert position(calls, "logging sinks update _Default") > position(calls, "logging buckets")


@needs_bash
def test_the_audit_logs_are_written_once_after_the_accounts_and_before_any_role(tmp_path):
    """C.2: the policy is read, merged and written back, keeping its bindings and etag; the
    exempted accounts exist by then, and no role is granted before it."""
    done, calls, written = run_project(tmp_path, POLICY)
    assert done.returncode == 0, done.stderr
    assert written is not None
    assert written["bindings"] == POLICY["bindings"] and written["etag"] == POLICY["etag"]
    services = {entry["service"] for entry in written["auditConfigs"]}
    assert services == {"datastore.googleapis.com", "secretmanager.googleapis.com"}
    read = position(calls, "projects get-iam-policy")
    write = position(calls, "projects set-iam-policy crowdtrust-test")
    made = ("iam service-accounts describe", "iam service-accounts create")
    last_account = max(i for i, call in enumerate(calls) if call.startswith(made))
    first_role = position(calls, "projects add-iam-policy-binding")
    assert last_account < read < write < first_role
    assert position(calls, "logging sinks update") < read


@needs_bash
def test_a_policy_that_has_the_audit_logs_is_not_written_again(tmp_path):
    merged = audit_logs.merge(
        POLICY,
        [
            "serviceAccount:crowdtrust-api@crowdtrust-test.iam.gserviceaccount.com",
            "serviceAccount:crowdtrust-jobs@crowdtrust-test.iam.gserviceaccount.com",
        ],
    )
    done, calls, written = run_project(tmp_path, merged)
    assert done.returncode == 0, done.stderr
    assert written is None
    assert not any(call.startswith("projects set-iam-policy") for call in calls)
    assert "Data Access audit logs already on" in done.stdout


def test_the_image_scanning_api_is_enabled():
    script = (ROOT / "infra" / "01-project.sh").read_text(encoding="utf-8")
    apis = script[script.index("gcloud services enable") : script.index("--quiet")]
    assert "containerscanning.googleapis.com" in apis


def test_the_budgets_api_is_enabled_with_the_others():
    """infra/06-monitoring.sh budget calls the Budget API in the line after it enables it, and a
    service just enabled can refuse a call for a while: 01 enables it long before."""
    script = (ROOT / "infra" / "01-project.sh").read_text(encoding="utf-8")
    apis = script[script.index("gcloud services enable") : script.index("--quiet")]
    assert "billingbudgets.googleapis.com" in apis


# ---------------------------------------------------------------- 02-secrets.sh


def bare_env(**values: str) -> str:
    """A config/prod.env of the project crowdtrust-test with every known key, the others empty."""
    chosen = {
        **dict.fromkeys(config.KNOWN, ""),
        "GCP_PROJECT_ID": "crowdtrust-test",
        "GCP_PROJECT_NUMBER": "123456",
        "FREEZE": "false",
        **values,
    }
    return "".join(f"{key}={value}\n" for key, value in chosen.items())


def run_secrets(tmp_path, held: tuple[str, ...]):
    """infra/02-secrets.sh in a copy of infra/ and config/, against a `gcloud` that logs every
    call and whose `secrets describe` finds only the secrets in `held`. Returns the process and
    the calls."""
    root = tmp_path / "repo"
    shutil.copytree(ROOT / "infra", root / "infra")
    (root / "config").mkdir()
    (root / "config" / "prod.env").write_text(bare_env(), encoding="utf-8", newline="\n")
    tools, log = tmp_path / "bin", tmp_path / "gcloud.log"
    tools.mkdir()
    scripts = {
        "gcloud": f'echo "$*" >> "{log.as_posix()}"\n'
        'if [ "$1 $2" = "secrets describe" ]; then\n'
        '  case " $HELD " in *" $3 "*) exit 0 ;; *) exit 1 ;; esac\n'
        "fi\n",
        "python3": f'exec "{pathlib.Path(sys.executable).as_posix()}" "$@"\n',
    }
    for name, body in scripts.items():
        (tools / name).write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8", newline="\n")
        (tools / name).chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "HELD": " ".join(held),
    }
    env.pop("CROWDTRUST_ENV_FILE", None)
    done = subprocess.run(
        [BASH, (root / "infra" / "02-secrets.sh").as_posix()],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return done, calls


@needs_bash
def test_the_three_secrets_are_made_and_each_account_reads_only_its_own(tmp_path):
    """4.1.7: the public service's account reads the fact-check key alone, the internal one's all
    three, and CD may list each; no other secret is made or granted."""
    done, calls = run_secrets(tmp_path, held=())
    assert done.returncode == 0, done.stderr
    made = [call.split()[2] for call in calls if call.startswith("secrets create ")]
    assert made == list(config.SECRETS)

    def granted(role: str, account: str) -> list[str]:
        return [
            call.split()[2]
            for call in calls
            if call.startswith("secrets add-iam-policy-binding ")
            and f"serviceAccount:{account}@crowdtrust-test." in call
            and f"--role {role}" in call
        ]

    accessor = "roles/secretmanager.secretAccessor"
    assert granted(accessor, "crowdtrust-api") == list(config.PUBLIC_SECRETS)
    assert granted(accessor, "crowdtrust-jobs") == list(config.JOBS_SECRETS)
    assert granted("roles/secretmanager.viewer", "crowdtrust-deploy") == list(config.SECRETS)
    # An earlier version let the public service read the chain's secrets: they are taken away.
    taken = [call.split()[2] for call in calls if call.startswith("secrets remove-iam-policy")]
    assert taken == ["chain-private-key", "chain-rpc-url"]
    retired = [name for name in config.RETIRED_SECRETS if name in done.stdout]
    assert retired == []
    asked = {call.split()[2] for call in calls if not call.startswith("secrets describe ")}
    assert not asked & set(config.RETIRED_SECRETS)


@needs_bash
def test_a_project_set_up_before_is_told_how_to_delete_the_retired_key(tmp_path):
    """Such a project still holds audit-hmac-key, which no service reads now (4.1.8.5): the script
    prints the one command that deletes it, and the deleting is a person's. Run again, it makes
    nothing that exists."""
    done, calls = run_secrets(tmp_path, held=(*config.SECRETS, *config.RETIRED_SECRETS))
    assert done.returncode == 0, done.stderr
    told = [line for line in done.stdout.splitlines() if "gcloud secrets delete" in line]
    assert len(told) == 1
    assert told[0].endswith("gcloud secrets delete audit-hmac-key --project crowdtrust-test")
    assert not any(call.startswith(("secrets delete", "secrets create")) for call in calls)


# ---------------------------------------------------------------- CD: what it needs first


def workflow_steps(job: str) -> list[dict]:
    text = (ROOT / ".github" / "workflows" / "cd.yml").read_text(encoding="utf-8")
    return yaml.safe_load(text)["jobs"][job]["steps"]


def run_step(
    tmp_path,
    step: dict,
    files: dict[str, str],
    env: dict[str, str],
    tools=(),
    answers: dict[str, str] | None = None,
):
    """A step's run text, as GitHub runs it (bash -eo pipefail), in a folder holding `files` (path
    to text) and a copy of infra/, with the step's own env, then `env`, and $GITHUB_OUTPUT. On
    PATH, `python` is this interpreter and each of `tools` a stand-in that logs its arguments and
    then runs its lines of `answers`, if any. Returns the process, what the step wrote to
    $GITHUB_OUTPUT and the stand-ins' calls."""
    root = tmp_path / "checkout"
    shutil.copytree(ROOT / "infra", root / "infra")
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8", newline="\n")
    bin_dir, log, output = tmp_path / "bin", tmp_path / "tools.log", tmp_path / "output"
    bin_dir.mkdir()
    output.write_text("", encoding="utf-8")
    answers = answers or {}
    scripts = {"python": f'exec "{pathlib.Path(sys.executable).as_posix()}" "$@"\n'}
    scripts.update(
        {
            tool: f'echo "{tool} $*" >> "{log.as_posix()}"\n' + answers.get(tool, "")
            for tool in tools
        }
    )
    for name, body in scripts.items():
        (bin_dir / name).write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8", newline="\n")
        (bin_dir / name).chmod(0o755)
    script = tmp_path / "step.sh"
    script.write_text(step["run"], encoding="utf-8", newline="\n")
    given = {key: str(value) for key, value in step.get("env", {}).items()}
    done = subprocess.run(
        [BASH, "--noprofile", "--norc", "-eo", "pipefail", script.as_posix()],
        cwd=root,
        env={
            **os.environ,
            **given,
            **env,
            "GITHUB_OUTPUT": output.as_posix(),
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        },
        capture_output=True,
        text=True,
        timeout=120,
    )
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return done, output.read_text(encoding="utf-8"), calls


def configuration_step() -> dict:
    (step,) = [step for step in workflow_steps("config") if step.get("id") == "read"]
    return step


def provider_env(provider: str) -> str:
    """config/prod.env of the project crowdtrust-test with this workload identity provider."""
    return re.sub(
        r"(?m)^GCP_WORKLOAD_IDENTITY_PROVIDER=.*$",
        f"GCP_WORKLOAD_IDENTITY_PROVIDER={provider}",
        project_env("crowdtrust-test"),
    )


PROVIDER = "projects/123456/locations/global/workloadIdentityPools/github/providers/github"


@needs_bash
def test_a_project_named_without_the_identity_provider_stops_cd_at_the_configuration(tmp_path):
    """Merged before infra/03-github.sh was run, the file names the project and no provider: every
    later job would fail at Google's sign-in without saying why. The configuration job stops there
    instead and says what to do."""
    files = {"config/prod.env": provider_env("")}
    done, output, _ = run_step(tmp_path, configuration_step(), files, {})
    assert done.returncode == 1
    assert "::error::" in done.stdout and "infra/03-github.sh" in done.stdout
    assert "configured=true" not in output


@needs_bash
@pytest.mark.parametrize(
    ("project", "provider", "configured"),
    [("crowdtrust-test", PROVIDER, "true"), ("", "", "false")],
)
def test_the_configuration_job_goes_on_with_a_provider_or_without_a_project(
    tmp_path, project, provider, configured
):
    env = re.sub(r"(?m)^GCP_PROJECT_ID=.*$", f"GCP_PROJECT_ID={project}", provider_env(provider))
    done, output, _ = run_step(tmp_path, configuration_step(), {"config/prod.env": env}, {})
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == f"configured={configured}\n"


@needs_bash
def test_a_project_named_without_the_web_api_key_stops_cd_at_the_configuration(tmp_path):
    """The website's and the extension's jobs come after the backend's: a missing Actions secret
    stops the run at its first job, before anything is built or deployed."""
    files = {"config/prod.env": provider_env(PROVIDER)}
    done, output, _ = run_step(tmp_path, configuration_step(), files, {"VITE_FIREBASE_API_KEY": ""})
    assert done.returncode == 1
    assert "::error::" in done.stdout and "VITE_FIREBASE_API_KEY" in done.stdout
    assert "configured=true" not in output


def test_the_runs_summary_names_the_websites_own_address():
    """A Hosting site whose id has a suffix is not at https://<project id>.web.app."""
    (publish,) = [step for step in workflow_steps("web") if step.get("name") == "Publish"]
    assert '"- $VITE_WEB_BASE_URL, commit' in publish["run"]
    assert ".web.app" not in publish["run"]


def test_the_files_check_lets_the_scripts_run_before_the_provider_exists():
    """infra/01-project.sh to 03-github.sh run with the project named and no provider yet, and
    each checks the file first (infra/lib.sh): only CD refuses that state."""
    values = {**NAMED, "GCP_WORKLOAD_IDENTITY_PROVIDER": ""}
    assert config.problems(values) == []


def secrets_step() -> dict:
    """CD's step that finds, for each service, which of its secrets have a version."""
    steps = workflow_steps("backend")
    (step,) = [step for step in steps if "JOBS_SECRET_BINDINGS=" in str(step.get("run", ""))]
    return step


# A `gcloud` whose `secrets versions list <name>` names a version of each secret in $VERSIONED.
VERSIONS = (
    'if [ "$1 $2 $3" = "secrets versions list" ]; then\n'
    '  case " $VERSIONED " in *" $4 "*) echo "projects/123456/secrets/$4/versions/1" ;; esac\n'
    "fi\n"
)


@needs_bash
@pytest.mark.parametrize(
    ("versioned", "public", "internal"),
    [
        ((), "", ""),
        (
            ("chain-rpc-url", "factcheck-api-key"),
            "FACTCHECK_API_KEY=factcheck-api-key:latest",
            "CHAIN_RPC_URL=chain-rpc-url:latest,FACTCHECK_API_KEY=factcheck-api-key:latest",
        ),
        (
            tuple(config.SECRETS),
            config.names(NAMED)["SECRET_BINDINGS"],
            config.names(NAMED)["JOBS_SECRET_BINDINGS"],
        ),
    ],
)
def test_each_service_is_bound_its_secrets_that_have_a_version_and_needs_none(
    tmp_path, versioned, public, internal
):
    """4.1.7: each service is given those of its secrets that have a version; one without a
    version is a warning, never a stop, since both services start without any secret."""
    github_env = tmp_path / "github.env"
    github_env.write_text("", encoding="utf-8")
    names = config.names(NAMED)
    env = {
        "GITHUB_ENV": github_env.as_posix(),
        "VERSIONED": " ".join(versioned),
        "GCP_PROJECT_ID": "crowdtrust-test",
        "SECRET_BINDINGS": names["SECRET_BINDINGS"],
        "JOBS_SECRET_BINDINGS": names["JOBS_SECRET_BINDINGS"],
        "CLOUD_RUN_SERVICE": "crowdtrust-api",
        "CLOUD_RUN_JOBS_SERVICE": "crowdtrust-jobs",
    }
    step = secrets_step()
    done, _, calls = run_step(tmp_path, step, {}, env, ("gcloud",), {"gcloud": VERSIONS})
    assert done.returncode == 0, done.stdout + done.stderr
    written = github_env.read_text(encoding="utf-8").splitlines()
    assert written == [f"SECRET_BINDINGS={public}", f"JOBS_SECRET_BINDINGS={internal}"]
    asked = [call.split()[4] for call in calls]
    assert asked == [*config.PUBLIC_SECRETS, *config.JOBS_SECRETS]
    without = [name for name in asked if name not in versioned]
    assert done.stdout.count("::warning::") == len(without)
    assert "::error::" not in done.stdout
    assert not [variable for variable in config.RETIRED_SECRETS.values() if variable in step["run"]]


# The secrets a service may be given, as the step above writes them.
BOUND = "CHAIN_RPC_URL=chain-rpc-url:latest,FACTCHECK_API_KEY=factcheck-api-key:latest"


def deploy_arguments(tmp_path, service: str, env: dict[str, str]) -> list[str]:
    """Runs the step that deploys the service named by that variable as GitHub runs it, with both
    services existing, a stand-in gcloud and `env`; returns the arguments that `gcloud run
    deploy` was given, one a line, as bash passed them."""
    arguments = tmp_path / "deploy.txt"
    keep = (
        'if [ "$1 $2" = "run deploy" ]; then\n'
        f'  printf \'%s\\n\' "$@" > "{arguments.as_posix()}"\n'
        "fi\n"
    )
    runner = tmp_path / "runner"
    runner.mkdir()
    env = {"RUNNER_TEMP": runner.as_posix(), "PUBLIC_EXISTS": "true", "JOBS_EXISTS": "true", **env}
    step, files = {"run": deploy_of(service)}, {"config/prod.env": bare_env()}
    done, _, _ = run_step(tmp_path, step, files, env, ("gcloud",), {"gcloud": keep})
    assert done.returncode == 0, done.stdout + done.stderr
    return arguments.read_text(encoding="utf-8").splitlines()


@needs_bash
@pytest.mark.parametrize(
    ("service", "bindings"),
    [("CLOUD_RUN_SERVICE", "SECRET_BINDINGS"), ("CLOUD_RUN_JOBS_SERVICE", "JOBS_SECRET_BINDINGS")],
)
@pytest.mark.parametrize(
    ("bound", "given"), [("", ["--clear-secrets"]), (BOUND, ["--set-secrets", BOUND])]
)
def test_a_revision_is_given_its_whole_list_of_secrets_or_none(
    tmp_path, service, bindings, bound, given
):
    """--set-secrets replaces a service's whole list, so a secret the service was given before and
    is not given now (one no service reads any more) goes with the next revision; it takes no
    empty list, so with no secret that has a version the step clears the list instead."""
    words = deploy_arguments(tmp_path, service, {bindings: bound})
    flags = [at for at, word in enumerate(words) if word.endswith("-secrets")]
    assert len(flags) == 1
    assert words[flags[0] : flags[0] + len(given)] == given


@needs_bash
@pytest.mark.parametrize(
    ("service", "bindings"),
    [("CLOUD_RUN_SERVICE", "SECRET_BINDINGS"), ("CLOUD_RUN_JOBS_SERVICE", "JOBS_SECRET_BINDINGS")],
)
def test_a_rerun_of_the_job_names_new_revisions(tmp_path, service, bindings):
    """A re-run of the job builds the image again, and Cloud Run refuses a revision name that
    exists with another configuration: each revision's name carries the run's attempt as well
    as its number, so re-running the failed job of a run deploys again. The suffix is read from
    what the step gives gcloud when bash runs it, whatever comments or lines surround it."""
    run = {"SHORT_SHA": "abcdef0", "GITHUB_RUN_NUMBER": "41", "GITHUB_RUN_ATTEMPT": "2"}
    words = deploy_arguments(tmp_path, service, {bindings: "", **run})
    given = [words[i + 1] for i, word in enumerate(words[:-1]) if word == "--revision-suffix"]
    given += [word.split("=", 1)[1] for word in words if word.startswith("--revision-suffix=")]
    assert given == ["abcdef0-41-2"]


def build_step(job: str) -> dict:
    """The step of the job that builds with the web API key."""
    (step,) = [
        step for step in workflow_steps(job) if "VITE_FIREBASE_API_KEY" in step.get("env", {})
    ]
    return step


# Each front end's build: the job, the folders it needs, and the setting it checks besides.
BUILDS = [
    (
        "web",
        ["web/x", "extension/dist/x"],
        {"VITE_API_BASE_URL": "https://api.example.com", "VITE_EXTENSION_PUBLIC_KEY": "a-key"},
    ),
    ("extension", ["extension/x"], {"VITE_EXTENSION_PUBLIC_KEY": "a-key"}),
]


@needs_bash
@pytest.mark.parametrize(("job", "folders", "settings"), BUILDS)
def test_a_build_without_the_web_api_key_stops_before_anything_is_built(
    tmp_path, job, folders, settings
):
    """Without the Actions secret the site would be published, and the extension packaged, with
    an empty key: a green run and a sign-in that is broken."""
    files = dict.fromkeys(folders, "")
    env = {**settings, "VITE_FIREBASE_API_KEY": "", "GITHUB_SHA": "0" * 40}
    done, _, calls = run_step(tmp_path, build_step(job), files, env, tools=("npm", "zip"))
    assert done.returncode == 1
    assert "::error::the Actions secret VITE_FIREBASE_API_KEY" in done.stdout
    assert calls == []


@needs_bash
@pytest.mark.parametrize(("job", "folders", "settings"), BUILDS)
def test_a_build_with_the_web_api_key_goes_on(tmp_path, job, folders, settings):
    files = dict.fromkeys(folders, "")
    env = {**settings, "VITE_FIREBASE_API_KEY": "a-web-api-key", "GITHUB_SHA": "0" * 40}
    done, _, calls = run_step(tmp_path, build_step(job), files, env, tools=("npm", "zip"))
    assert done.returncode == 0, done.stdout + done.stderr
    build = ["npm ci", "npm run build"]
    # The website's job packs the extension beside the pages: web/extension.html links to it.
    packed = [*build, "zip -qr ../../web/dist/crowdtrust-extension.zip ."]
    assert calls == (build + packed if job == "web" else build)
    page = (ROOT / "web" / "extension.html").read_text(encoding="utf-8")
    assert 'href="crowdtrust-extension.zip" download' in page


@needs_bash
def test_the_extension_is_packed_only_with_the_key_that_fixes_its_id(tmp_path):
    """Without it Chrome gives each copy an ID of its own, which the API does not let in."""
    for job, folders, settings in BUILDS:
        env = {**settings, "VITE_FIREBASE_API_KEY": "k", "GITHUB_SHA": "0" * 40}
        env["VITE_EXTENSION_PUBLIC_KEY"] = ""
        files = dict.fromkeys(folders, "")
        root = tmp_path / job
        root.mkdir()
        done, _, calls = run_step(root, build_step(job), files, env, tools=("npm", "zip"))
        assert done.returncode == 1 and calls == []
        assert "::error::VITE_EXTENSION_PUBLIC_KEY is empty" in done.stdout


def test_the_extensions_package_is_the_built_folder_in_one_zip():
    """GitHub zips what a run uploads: a zip put there comes down as a zip in a zip."""
    (upload,) = [
        step for step in workflow_steps("extension") if "upload-artifact" in step.get("uses", "")
    ]
    assert upload["with"]["path"] == "extension/dist"
    assert "zip" not in build_step("extension")["run"]


# ---------------------------------------------------------------- the audit-log merge

EXEMPTED = [
    "serviceAccount:api@p.iam.gserviceaccount.com",
    "serviceAccount:jobs@p.iam.gserviceaccount.com",
]


def audit_config(policy: dict, service: str) -> dict[str, list[str]]:
    """A service's audit config as log type -> exempted members."""
    (config,) = [c for c in policy.get("auditConfigs", []) if c["service"] == service]
    return {e["logType"]: e.get("exemptedMembers", []) for e in config["auditLogConfigs"]}


def test_the_merge_turns_on_both_services_data_access_logs():
    merged = audit_logs.merge(POLICY, EXEMPTED)
    assert audit_config(merged, "datastore.googleapis.com") == {
        "DATA_READ": EXEMPTED,
        "DATA_WRITE": EXEMPTED,
    }
    assert audit_config(merged, "secretmanager.googleapis.com") == {
        "DATA_READ": [],
        "DATA_WRITE": [],
    }


def test_the_merge_keeps_the_bindings_the_other_configs_and_the_etag():
    other = {"service": "storage.googleapis.com", "auditLogConfigs": [{"logType": "ADMIN_READ"}]}
    policy = {**POLICY, "auditConfigs": [other]}
    merged = audit_logs.merge(policy, EXEMPTED)
    assert merged["bindings"] == POLICY["bindings"]
    assert merged["etag"] == POLICY["etag"] and merged["version"] == POLICY["version"]
    assert other in merged["auditConfigs"]
    assert policy["auditConfigs"] == [other]  # the policy given is not changed


def test_the_merge_changes_nothing_the_second_time():
    once = audit_logs.merge(POLICY, EXEMPTED)
    assert audit_logs.merge(once, EXEMPTED) == once


def test_the_merge_widens_a_narrower_config_without_a_second_one():
    narrow = {
        "service": "datastore.googleapis.com",
        "auditLogConfigs": [
            {"logType": "ADMIN_READ"},
            {"logType": "DATA_WRITE", "exemptedMembers": ["user:someone@example.com"]},
        ],
    }
    merged = audit_logs.merge({**POLICY, "auditConfigs": [narrow]}, EXEMPTED)
    firestore = [c for c in merged["auditConfigs"] if c["service"] == "datastore.googleapis.com"]
    assert len(firestore) == 1
    # The person exempted before is no longer: only the two services are (C.2).
    assert audit_config(merged, "datastore.googleapis.com") == {
        "ADMIN_READ": [],
        "DATA_WRITE": EXEMPTED,
        "DATA_READ": EXEMPTED,
    }


def test_the_merge_leaves_nobody_exempted_from_secret_managers_logs():
    exempting = {
        "service": "secretmanager.googleapis.com",
        "auditLogConfigs": [
            {"logType": "DATA_READ", "exemptedMembers": ["user:someone@example.com"]},
            {"logType": "ADMIN_READ", "exemptedMembers": ["user:someone@example.com"]},
        ],
    }
    merged = audit_logs.merge({**POLICY, "auditConfigs": [exempting]}, EXEMPTED)
    assert audit_config(merged, "secretmanager.googleapis.com") == {
        "DATA_READ": [],
        # A log type the merge does not turn on keeps what it had.
        "ADMIN_READ": ["user:someone@example.com"],
        "DATA_WRITE": [],
    }
    assert audit_logs.merge(merged, EXEMPTED) == merged


def test_the_merge_leaves_the_same_exemptions_in_another_order_alone():
    reordered = {
        "service": "datastore.googleapis.com",
        "auditLogConfigs": [
            {"logType": "DATA_READ", "exemptedMembers": list(reversed(EXEMPTED))},
            {"logType": "DATA_WRITE", "exemptedMembers": list(reversed(EXEMPTED))},
        ],
    }
    secrets = {
        "service": "secretmanager.googleapis.com",
        "auditLogConfigs": [{"logType": "DATA_READ"}, {"logType": "DATA_WRITE"}],
    }
    policy = {**POLICY, "auditConfigs": [reordered, secrets]}
    assert audit_logs.merge(policy, EXEMPTED) == policy


def test_the_merge_command_says_whether_it_changed_the_policy(tmp_path, capsys):
    source, target = tmp_path / "in.json", tmp_path / "out.json"
    source.write_text(json.dumps(POLICY), encoding="utf-8")
    assert audit_logs.main([str(source), str(target), *EXEMPTED]) == 0
    assert capsys.readouterr().out == "changed\n"
    assert audit_logs.main([str(target), str(tmp_path / "again.json"), *EXEMPTED]) == 0
    assert capsys.readouterr().out == "unchanged\n"
    assert audit_logs.main([str(source)]) == 2


# ---------------------------------------------------------------- another env file


def test_config_reads_the_env_file_that_is_named(tmp_path, monkeypatch, capsys):
    """C.8: the decommissioning list is rehearsed in a throwaway project from a copy of the file."""
    other = tmp_path / "rehearsal.env"
    other.write_text(project_env("crowdtrust-rehearsal"), encoding="utf-8")
    monkeypatch.setenv("CROWDTRUST_ENV_FILE", str(other))
    assert config.env_file() == other
    assert config.read()["GCP_PROJECT_ID"] == "crowdtrust-rehearsal"
    assert config.main(["env"]) == 0
    assert "RUN_SERVICE_ACCOUNT=crowdtrust-api@crowdtrust-rehearsal." in capsys.readouterr().out


def test_without_the_variable_config_reads_prod_env(monkeypatch):
    monkeypatch.delenv("CROWDTRUST_ENV_FILE", raising=False)
    assert config.env_file() == ROOT / "config" / "prod.env"
    assert config.read() == PROD


@needs_bash
def test_a_script_reads_the_env_file_that_is_named(tmp_path):
    other = tmp_path / "rehearsal.env"
    other.write_text(project_env("crowdtrust-rehearsal"), encoding="utf-8", newline="\n")
    done, calls, _ = run_project(tmp_path, POLICY, env_file=other.as_posix())
    assert done.returncode == 0, done.stderr
    sink = calls[position(calls, "logging sinks update _Default")]
    assert "projects/crowdtrust-rehearsal/locations" in sink
    assert not any("crowdtrust-test" in call for call in calls)


# ---------------------------------------------------------------- the database in use (4.2.5, C.8)


def database_env(tmp_path, database: str) -> str:
    """An env file of the project crowdtrust-test whose FIRESTORE_DATABASE is `database`."""
    env = re.sub(
        r"(?m)^FIRESTORE_DATABASE=.*$",
        f"FIRESTORE_DATABASE={database}",
        project_env("crowdtrust-test"),
    )
    path = tmp_path / "restored.env"
    path.write_text(env, encoding="utf-8", newline="\n")
    return path.as_posix()


def firestore_calls(calls: list[str]) -> list[str]:
    return [call for call in calls if call.startswith("firestore ")]


@needs_bash
@pytest.mark.parametrize("database", ["(default)", ""])
def test_with_the_default_database_the_project_script_sets_it_up_as_before(tmp_path, database):
    """An empty FIRESTORE_DATABASE is (default), as it is for the service."""
    done, calls, _ = run_project(tmp_path, POLICY, env_file=database_env(tmp_path, database))
    assert done.returncode == 0, done.stderr
    assert firestore_calls(calls) == [
        "firestore databases describe --database (default)",
        "firestore databases update --database (default) --enable-pitr --quiet",
        "firestore backups schedules list --database (default) --format value(name)",
        "firestore backups schedules create --database (default) --recurrence daily "
        "--retention 14d --quiet",
    ]


@needs_bash
def test_a_missing_default_database_is_created(tmp_path):
    done, calls, _ = run_project(tmp_path, POLICY, database_exists=False)
    assert done.returncode == 0, done.stderr
    create = calls[position(calls, "firestore databases create")]
    assert (
        create
        == "firestore databases create --location asia-southeast1 --type firestore-native --quiet"
    )
    assert position(calls, "firestore databases create") < position(
        calls, "firestore databases update"
    )


def setting_calls(calls: list[str]) -> list[str]:
    """The calls that set point-in-time recovery, and the waits between them."""
    return [call for call in calls if call.startswith(("firestore databases update", "sleep"))]


@needs_bash
def test_a_setting_refused_while_the_new_database_settles_is_made_again(tmp_path):
    """The first run on a new project: the database is created, and the change to its settings is
    refused with ABORTED until it has settled. The script waits and makes the change again, then
    goes on to its end."""
    done, calls, _ = run_project(tmp_path, POLICY, database_exists=False, refusals=2)
    assert done.returncode == 0, done.stderr
    update = "firestore databases update --database (default) --enable-pitr --quiet"
    assert setting_calls(calls) == [update, "sleep 15", update, "sleep 15", update]
    assert position(calls, "firestore backups schedules create") > position(calls, "sleep 15")
    assert "== Done." in done.stdout
    assert done.stderr.count("again in 15 s") == 2


@needs_bash
def test_the_backup_schedule_refused_while_the_database_settles_is_made_again(tmp_path):
    done, calls, _ = run_project(
        tmp_path,
        POLICY,
        database_exists=False,
        refusals=1,
        refuses="firestore backups schedules create",
    )
    assert done.returncode == 0, done.stderr
    create = (
        "firestore backups schedules create --database (default) --recurrence daily "
        "--retention 14d --quiet"
    )
    made = [call for call in calls if call.startswith((create, "sleep"))]
    assert made == [create, "sleep 15", create]
    assert "== Done." in done.stdout


@needs_bash
def test_a_setting_refused_every_time_stops_the_script_with_googles_answer(tmp_path):
    """Eight tries in all; then the script ends where it is, with what Google Cloud said and what
    to do, and nothing after the setting is run."""
    done, calls, _ = run_project(tmp_path, POLICY, database_exists=False, refusals=99)
    assert done.returncode != 0
    assert [call.split()[0] for call in setting_calls(calls)] == ["firestore", "sleep"] * 7 + [
        "firestore"
    ]
    assert SETTLING in done.stderr
    assert "Run the script again" in done.stderr
    assert not any(call.startswith("firestore backups schedules") for call in calls)
    assert "== Done." not in done.stdout


@needs_bash
def test_a_setting_refused_for_another_reason_is_not_made_again(tmp_path):
    done, calls, _ = run_project(tmp_path, POLICY, refusals=99, refusal=DENIED)
    assert done.returncode != 0
    assert setting_calls(calls) == [
        "firestore databases update --database (default) --enable-pitr --quiet"
    ]
    assert DENIED in done.stderr
    assert "Run the script again" not in done.stderr


@needs_bash
def test_a_restored_database_gets_the_recovery_setting_and_the_schedule(tmp_path):
    """4.2.5: after a restore the same script, with the new id, sets up the new database."""
    env_file = database_env(tmp_path, "restored-20261201")
    done, calls, _ = run_project(tmp_path, POLICY, env_file=env_file)
    assert done.returncode == 0, done.stderr
    firestore = firestore_calls(calls)
    assert not any(call.startswith("firestore databases create") for call in firestore)
    assert (
        "firestore databases update --database restored-20261201 --enable-pitr --quiet" in firestore
    )
    schedule = calls[position(calls, "firestore backups schedules create")]
    assert "--database restored-20261201 --recurrence daily --retention 14d" in schedule
    assert not any("(default)" in call for call in firestore)


@needs_bash
def test_a_named_database_that_does_not_exist_is_never_created(tmp_path):
    env_file = database_env(tmp_path, "restored-20261201")
    done, calls, _ = run_project(tmp_path, POLICY, env_file=env_file, database_exists=False)
    assert done.returncode == 1
    assert "infra/restore.sh" in done.stderr
    assert firestore_calls(calls) == ["firestore databases describe --database restored-20261201"]


def test_the_database_step_names_the_database_in_use():
    """C.8: the rules, the indexes and the TTL policies go to FIRESTORE_DATABASE."""
    step = database_step()
    assert 'database="${FIRESTORE_DATABASE:-(default)}"' in step
    assert step.index("python infra/config.py firestore-database") < step.index(
        "deploy --only firestore"
    )
    commands = [line for line in step.splitlines() if not line.strip().startswith("#")]
    ttls = [i for i, line in enumerate(commands) if "gcloud firestore fields ttls" in line]
    assert len(ttls) == 2
    for start in ttls:
        command = " ".join(commands[start : start + 2])
        assert '--database "$database"' in command, command


def test_firebase_json_names_a_restored_database_and_is_left_alone_for_the_default(tmp_path):
    copy = tmp_path / "firebase.json"
    original = (ROOT / "firebase.json").read_bytes()
    copy.write_bytes(original)
    default = {**NAMED, "FIRESTORE_DATABASE": "(default)"}
    assert config.main(["firestore-database", str(copy)], path=env_for(tmp_path, default)) == 0
    assert copy.read_bytes() == original
    empty = {**NAMED, "FIRESTORE_DATABASE": ""}
    assert config.main(["firestore-database", str(copy)], path=env_for(tmp_path, empty)) == 0
    assert copy.read_bytes() == original
    named = {**NAMED, "FIRESTORE_DATABASE": "restored-20261201"}
    assert config.main(["firestore-database", str(copy)], path=env_for(tmp_path, named)) == 0
    written = json.loads(copy.read_text(encoding="utf-8"))
    kept = json.loads(original)
    assert written["firestore"] == {**kept["firestore"], "database": "restored-20261201"}
    assert {key: value for key, value in written.items() if key != "firestore"} == {
        key: value for key, value in kept.items() if key != "firestore"
    }


def env_for(tmp_path, values: dict[str, str]) -> pathlib.Path:
    path = tmp_path / "values.env"
    path.write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")
    return path


def test_the_secrets_are_the_same_everywhere():
    """Each secret is made by infra/02-secrets.sh and described in .env.example, which names none
    of config.RETIRED_SECRETS (no test or tool edits that file). Only names are compared, so a
    failure shows no line of it."""
    secrets_script = (ROOT / "infra" / "02-secrets.sh").read_text(encoding="utf-8")
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    unmade = [name for name in config.SECRETS if name not in secrets_script]
    assert unmade == []
    undescribed = sorted(set(config.SECRETS.values()) - names_given(example))
    assert undescribed == []
    named = set(re.findall(r"\b[A-Z][A-Z0-9_]*\b", example))
    retired = sorted(set(config.RETIRED_SECRETS.values()) & named)
    assert retired == []


@pytest.mark.parametrize("path", ["docs/setup/deployment.md", "infra/02-secrets.sh"])
def test_a_secret_is_added_without_a_line_end_from_a_posix_shell(path):
    """Secret Manager keeps the bytes it is given: `echo` and Python's `print` end the line, and
    PowerShell adds a line end to what it pipes to a program. The command the guide and the
    script give writes none, and both say which shell to run it in."""
    text = (ROOT / path).read_text(encoding="utf-8")
    added = [line for line in text.splitlines() if "gcloud secrets versions add" in line]
    assert added, path
    for line in added:
        assert "printf '%s' " in line and "| gcloud secrets versions add" in line, line
        assert "--data-file=-" in line, line
    flat = " ".join(text.split())
    assert "POSIX shell" in flat and "Git Bash on Windows" in flat
    assert "PowerShell adds a line end to what it pipes to a program" in flat
    assert "white space at both ends" in flat


def guide_step(number: int) -> str:
    """A numbered step of docs/setup/deployment.md's one-time setup, to the next step."""
    text = (ROOT / "docs" / "setup" / "deployment.md").read_text(encoding="utf-8")
    start = text.index(f"\n{number}. **")
    end = text.index(f"\n{number + 1}. **", start)
    return " ".join(text[start:end].split())


def test_the_guide_says_what_the_first_run_needs_before_it_is_needed():
    """The default Hosting site's id, which the web addresses assume; the two things CD stops
    without, before the merge that names the project, and no secret among them, since both
    services start without any; the Python that has the Admin SDK."""
    first = guide_step(1)
    assert "default site" in first and "`https://<project id>.web.app`" in first
    seventh = guide_step(7)
    before_merge = seventh[: seventh.index("Merge;")]
    for needed in ("`infra/03-github.sh`", "`VITE_FIREBASE_API_KEY`"):
        assert needed in before_merge, needed
    assert "CD stops without each" in before_merge
    assert not [name for name in (*config.SECRETS, *config.RETIRED_SECRETS) if name in seventh]
    tenth = guide_step(10)
    assert "the first of `python3` and `python` on PATH" in tenth
    assert "cannot import `firebase_admin`" in tenth


def test_firebase_hosting_serves_the_web_build():
    firebase = json.loads((ROOT / "firebase.json").read_text(encoding="utf-8"))
    assert firebase["hosting"]["public"] == "web/dist"


# ---------------------------------------------------------------- the model manifest step


def fake_downloader(contents: dict[str, bytes]):
    def download(uri: str, target: pathlib.Path) -> None:
        target.write_bytes(contents[uri])

    return download


def manifest_for(files: dict[str, bytes], bucket="gs://crowdtrust-models", version="qtrust-1"):
    return {
        "version": version,
        "bucket": bucket,
        "reference_content_score": 47.25,
        "files": [
            {"path": path, "sha256": hashlib.sha256(data).hexdigest()}
            for path, data in files.items()
        ],
    }


def test_without_a_manifest_the_image_runs_the_stub(tmp_path, capsys):
    assert fetch_models.main(["--manifest", str(tmp_path / "none.json")]) == 0
    assert capsys.readouterr().out == "MODEL_VERSION=stub-0\n"


def test_the_weights_are_downloaded_and_checked(tmp_path, capsys):
    files = {"qtrust-1/quantum_a.h5": b"weights a", "qtrust-1/tokenizer.json": b"{}"}
    manifest = tmp_path / "MODEL_MANIFEST.json"
    manifest.write_text(json.dumps(manifest_for(files)), encoding="utf-8")
    into = tmp_path / "artifacts"
    contents = {f"gs://crowdtrust-models/{path}": data for path, data in files.items()}
    code = fetch_models.main(
        ["--manifest", str(manifest), "--into", str(into)], downloader=fake_downloader(contents)
    )
    assert code == 0
    assert capsys.readouterr().out == "MODEL_VERSION=qtrust-1\n"
    assert (into / "qtrust-1" / "quantum_a.h5").read_bytes() == b"weights a"


def test_a_wrong_hash_stops_the_build_and_leaves_no_file(tmp_path):
    manifest = manifest_for({"qtrust-1/quantum_a.h5": b"expected"})
    into = tmp_path / "artifacts"
    tampered = {"gs://crowdtrust-models/qtrust-1/quantum_a.h5": b"something else"}
    with pytest.raises(SystemExit, match="SHA-256"):
        fetch_models.fetch(manifest, into, fake_downloader(tampered))
    assert not (into / "qtrust-1" / "quantum_a.h5").exists()


def test_a_malformed_manifest_stops_the_build(tmp_path):
    bad = {"version": "v 1", "bucket": "s3://x", "files": [{"path": "../a", "sha256": "zz"}]}
    with pytest.raises(SystemExit, match="malformed"):
        fetch_models.fetch(bad, tmp_path, fake_downloader({}))


@pytest.mark.parametrize("c0", ["missing", None, "47.25", True, 0, 100, -3, 101, float("nan")])
def test_a_manifest_without_c0_between_0_and_100_stops_the_build(tmp_path, c0):
    """B.10: the reference content score of the version, which the service loads with it."""
    manifest = manifest_for({"qtrust-1/tokenizer.json": b"{}"})
    if c0 == "missing":
        del manifest["reference_content_score"]
    else:
        manifest["reference_content_score"] = c0
    with pytest.raises(SystemExit, match="reference_content_score"):
        fetch_models.fetch(manifest, tmp_path, fake_downloader({}))


@pytest.mark.parametrize("path", ["tokenizer.json", "qtrust-2/tokenizer.json", "qtrust-1/"])
def test_a_file_outside_the_version_s_folder_stops_the_build(tmp_path, path):
    """A release never writes over another's, and the service reads ml/artifacts/<version>/."""
    manifest = manifest_for({path: b"{}"})
    with pytest.raises(SystemExit, match="under the version's folder, qtrust-1/"):
        fetch_models.fetch(manifest, tmp_path, fake_downloader({}))


MANIFEST = ROOT / "ml" / "MODEL_MANIFEST.json"


def release_problems(manifest: dict) -> list[str]:
    """What CD would refuse after the merge, as far as CI can see it without the bucket: the
    manifest's rules, and its bucket, the one CD's deployer may read (infra/01-project.sh)."""
    problems = fetch_models.validate(manifest)
    bucket = manifest.get("bucket")
    if isinstance(bucket, str) and bucket.rstrip("/") != PROD["MODEL_BUCKET"].rstrip("/"):
        problems.append(f"bucket: {bucket}, not MODEL_BUCKET of config/prod.env")
    return problems


@pytest.mark.skipif(not MANIFEST.exists(), reason="no model manifest: the image runs the stand-in")
def test_a_release_s_manifest_is_checked_before_its_merge():
    """4.1.9: a release is a pull request through the same CI path. CD would refuse a manifest
    that breaks a rule only after the merge, which stops every deployment until a fix; the
    hashes are CD's alone, since CI cannot read the bucket."""
    assert release_problems(json.loads(MANIFEST.read_text(encoding="utf-8"))) == []


def test_a_release_in_another_bucket_or_breaking_a_rule_is_refused_before_its_merge():
    release = manifest_for({"qtrust-1/tokenizer.json": b"{}"}, bucket=PROD["MODEL_BUCKET"])
    assert release_problems(release) == []
    assert release_problems({**release, "bucket": "gs://crowdtrust-models"}) == [
        "bucket: gs://crowdtrust-models, not MODEL_BUCKET of config/prod.env"
    ]
    assert release_problems({**release, "reference_content_score": 0}) == [
        "reference_content_score: C0 of B.10, a number between 0 and 100"
    ]


# ---------------------------------------------------------------- the smoke test

HEALTHY = (
    200,
    {},
    json.dumps({"status": "ok", "version": "stub-0", "model_loaded": True}).encode(),
)
NOT_FOUND = (404, {}, json.dumps({"code": "not_found", "message": "No such path."}).encode())
BUSY = (503, {}, json.dumps({"code": "service_unavailable", "retry_after": 1}).encode())
ORIGIN = "https://crowdtrust.web.app"


def fake_api(answers: dict[str, tuple] | None = None, health_failures: int = 0):
    answers = answers or {}
    calls: list[tuple[str, str]] = []
    state = {"failures": health_failures}

    def fetch(method: str, url: str, headers: dict[str, str]):
        path = url.split("run.app", 1)[-1]
        calls.append((method, path))
        if path == "/health":
            if state["failures"] > 0:
                state["failures"] -= 1
                return BUSY
            return answers.get(path, HEALTHY)
        if path.startswith("/audit/"):
            return answers.get("/audit", NOT_FOUND)
        if method == "OPTIONS":
            # A revision configured as CD configures it: only ORIGIN is listed.
            if headers.get("Origin") != ORIGIN:
                return answers.get("/checks from elsewhere", (400, {}, b"Disallowed CORS origin"))
            allowed = {"access-control-allow-origin": ORIGIN}
            return answers.get("/checks", (200, allowed, b""))
        return answers.get(path, NOT_FOUND)

    fetch.calls = calls
    return fetch


def run(fetch, **kwargs):
    return smoke.run(
        "https://smoke---api-1.run.app/", fetch, ORIGIN, "stub-0", sleep=lambda s: None, **kwargs
    )


def test_a_healthy_revision_passes_every_step(capsys):
    fetch = fake_api()
    assert all(ok for _, ok, _ in run(fetch))
    assert (
        smoke.main(["--url", "https://smoke---api-1.run.app", "--origin", ORIGIN], fetch=fetch) == 0
    )
    assert "smoke test passed" in capsys.readouterr().out


def test_the_health_check_is_retried_while_the_address_is_routed():
    fetch = fake_api(health_failures=2)
    results = run(fetch, retries=3)
    assert results[0][1] is True
    assert fetch.calls.count(("GET", "/health")) == 3


def test_a_revision_that_cannot_reach_the_store_fails():
    results = run(fake_api({"/audit": BUSY}))
    assert [ok for _, ok, _ in results] == [True, False, True, True, True, True]


def test_a_revision_with_the_internal_routes_fails():
    """C.2: the public service answers 404 on an internal route; a revision deployed without its
    role answers 401 there."""
    unauthorized = (401, {}, json.dumps({"code": "unauthorized", "message": "x"}).encode())
    fetch = fake_api({"/internal/recheck": unauthorized})
    results = run(fetch)
    assert results[-1][0] == "POST /internal/recheck" and results[-1][1] is False
    assert ("POST", "/internal/recheck") in fetch.calls


def test_a_missing_cors_header_or_a_wrong_version_or_model_fails():
    results = run(fake_api({"/checks": (200, {}, b"")}))
    assert results[2][1] is False
    unready = (
        200,
        {},
        json.dumps({"status": "ok", "version": "stub-0", "model_loaded": False}).encode(),
    )
    assert run(fake_api({"/health": unready}), retries=0)[0][1] is False
    other = (
        200,
        {},
        json.dumps({"status": "ok", "version": "other", "model_loaded": True}).encode(),
    )
    assert run(fake_api({"/health": other}), retries=0)[0][1] is False


def test_a_revision_that_lets_an_unlisted_origin_in_fails():
    """4.1.7: a preflight from an origin no deployment lists gets no CORS header; a revision
    that answers it with one (every origin allowed, say) fails the step, and only that step."""
    open_to_all = (200, {"access-control-allow-origin": "*"}, b"")
    fetch = fake_api({"/checks from elsewhere": open_to_all})
    results = run(fetch)
    assert [ok for _, ok, _ in results] == [True, True, True, False, True, True]
    assert results[3][0] == f"OPTIONS /checks from {smoke.UNLISTED_ORIGIN}"
    assert fetch.calls.count(("OPTIONS", "/checks")) == 2


def test_yesterday_is_the_malaysian_one():
    late_utc = datetime.datetime(2026, 11, 7, 17, 0, tzinfo=datetime.UTC)  # 01:00 on the 8th in MYT
    assert smoke.yesterday(late_utc) == "2026-11-07"
