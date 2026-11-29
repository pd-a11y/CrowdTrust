"""The deployment's files agree with each other (system design 4.1.9): config/prod.env holds only
known keys and no secret, the Dockerfile copies what exists, the CD workflow uses the names of
infra/config.py, the scheduler's jobs call the contract's internal routes, the manifest step stops
on a wrong hash, and the smoke test judges the responses it gets."""

import datetime
import hashlib
import importlib.util
import json
import pathlib
import re

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]


def load(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


config = load("deploy_config", ROOT / "infra" / "config.py")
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
    lines = [f"{key}=" for key in config.KNOWN] + ["AUDIT_HMAC_KEY=abc", "SOMETHING_ELSE=1"]
    bad.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert config.main(["check"], path=bad) == 1
    err = capsys.readouterr().err
    assert "AUDIT_HMAC_KEY" in err and "SOMETHING_ELSE" in err
    missing = tmp_path / "short.env"
    missing.write_text("GCP_PROJECT_ID=\n", encoding="utf-8")
    assert any(p.endswith("missing") for p in config.problems(config.read(missing)))


def test_the_front_end_keys_are_the_ones_env_example_describes():
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    for key in config.FRONT_END:
        assert f"{key}=" in example, key


def test_the_runtime_keys_are_the_ones_the_service_reads():
    settings = (ROOT / "backend" / "settings.py").read_text(encoding="utf-8")
    for key in config.RUNTIME:
        assert f'"{key}"' in settings, key


def test_the_derived_names_follow_the_project():
    names = config.names(NAMED)
    assert names["RUN_SERVICE_ACCOUNT"] == "crowdtrust-api@crowdtrust-test.iam.gserviceaccount.com"
    assert names["IMAGE"] == "asia-southeast1-docker.pkg.dev/crowdtrust-test/crowdtrust/api"
    assert names["SERVICE_URL"] == "https://crowdtrust-api-123456.asia-southeast1.run.app"
    assert names["SECRET_BINDINGS"].startswith("AUDIT_HMAC_KEY=audit-hmac-key:latest,")


def test_the_revisions_environment_has_the_settings_and_never_a_secret():
    env = config.runtime_env(NAMED)
    assert set(config.RUNTIME) <= set(env)
    assert env["GOOGLE_CLOUD_PROJECT"] == env["FIREBASE_PROJECT_ID"] == "crowdtrust-test"
    assert env["SCHEDULER_AUDIENCE"] == config.names(NAMED)["SERVICE_URL"]
    assert env["SCHEDULER_SERVICE_ACCOUNT"].startswith("crowdtrust-scheduler@")
    assert not set(config.SECRETS.values()) & set(env)
    assert "MODEL_VERSION" not in env  # baked into the image


def test_the_project_number_can_come_from_the_environment(monkeypatch, capsys):
    monkeypatch.setenv("GCP_PROJECT_NUMBER", "777")
    assert config.main(["env"]) == 0
    assert (
        "SERVICE_URL=https://crowdtrust-api-777.asia-southeast1.run.app" in capsys.readouterr().out
    )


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


def test_the_secrets_are_the_same_everywhere():
    secrets_script = (ROOT / "infra" / "02-secrets.sh").read_text(encoding="utf-8")
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    for name, variable in config.SECRETS.items():
        assert name in secrets_script, name
        assert f"{variable}=" in example, variable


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
            allowed = {"access-control-allow-origin": headers.get("Origin", "")}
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
    assert [ok for _, ok, _ in results] == [True, False, True, True]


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


def test_yesterday_is_the_malaysian_one():
    late_utc = datetime.datetime(2026, 11, 7, 17, 0, tzinfo=datetime.UTC)  # 01:00 on the 8th in MYT
    assert smoke.yesterday(late_utc) == "2026-11-07"
