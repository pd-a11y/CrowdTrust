"""The golden samples' gate (system design 4.3.2, appendix D.2; tools/golden.py): every sample is
checked through POST /checks of the service built in memory, and the gate fails on the first one
outside its bands, its count of reasons or its time; a real model does not pass without twenty
samples. CD runs it inside the image it has built, before anything is deployed."""

import importlib.util
import json
import pathlib

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]


def load(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


golden = load("golden", ROOT / "tools" / "golden.py")


def sample(name: str, **changes) -> dict:
    """A made-up sample that the stand-in scorer meets: it scores every text uncertain, with one
    reason, at once."""
    found = {
        "id": name,
        "text": f"The city council will open {name} new parks next spring.",
        "band_min": "uncertain",
        "band_max": "real",
        "reasons_min": 1,
        "reasons_max": 2,
        "max_seconds": 5.0,
    }
    found.update(changes)
    return found


def write(tmp_path: pathlib.Path, samples: list[dict]) -> pathlib.Path:
    path = tmp_path / "samples.json"
    path.write_text(json.dumps(samples), encoding="utf-8")
    return path


def gate(tmp_path, capsys, samples, clock=None) -> tuple[int, str]:
    """The script on these samples: its exit status and what it printed."""
    args = ["--samples", str(write(tmp_path, samples))]
    code = golden.main(args) if clock is None else golden.main(args, clock=clock)
    return code, capsys.readouterr().out


class SlowClock:
    """A clock that moves `seconds_a_check` between the two readings of one check."""

    def __init__(self, seconds_a_check: float):
        self.step, self.now, self.readings = seconds_a_check, 0.0, 0

    def __call__(self) -> float:
        self.readings += 1
        if self.readings % 2 == 0:
            self.now += self.step
        return self.now


# ---------------------------------------------------------------- the stand-in scorer


def test_with_the_stand_in_scorer_and_no_samples_it_passes(tmp_path, capsys):
    code, out = gate(tmp_path, capsys, [])
    assert code == 0 and "PASS: 0 golden samples hold, model stub-0" in out


def test_the_repository_s_samples_are_enough_for_its_model():
    """A release brings its twenty samples (4.3.2): CI sees that they are there before the
    merge, and CD runs them inside the image after it. Without a manifest, the stand-in runs."""
    manifest = ROOT / "ml" / "MODEL_MANIFEST.json"
    if not manifest.exists():
        assert golden.main([]) == 0
        return
    version = json.loads(manifest.read_text(encoding="utf-8"))["version"]
    assert golden.missing_samples(golden.read_samples(golden.SAMPLES), version) is None


def test_samples_whose_ranges_hold_pass(tmp_path, capsys):
    code, out = gate(tmp_path, capsys, [sample("two"), sample("three", band_max="uncertain")])
    assert code == 0
    assert "ok   two" in out and "ok   three" in out and "PASS: 2 golden samples" in out


@pytest.mark.parametrize(
    "changes, reason",
    [
        ({"band_min": "real", "band_max": "real"}, "band uncertain, expected real to real"),
        ({"band_min": "fake", "band_max": "fake"}, "band uncertain, expected fake to fake"),
        ({"reasons_min": 0, "reasons_max": 0}, "1 reasons, expected 0 to 0"),
        ({"reasons_min": 2, "reasons_max": 5}, "1 reasons, expected 2 to 5"),
    ],
)
def test_a_sample_outside_its_range_fails_and_is_named(tmp_path, capsys, changes, reason):
    code, out = gate(tmp_path, capsys, [sample("first"), sample("second", **changes)])
    assert code == 1
    assert "ok   first" in out and f"FAIL second: {reason}" in out


def test_a_sample_over_its_time_fails_and_is_named(tmp_path, capsys):
    code, out = gate(tmp_path, capsys, [sample("slow", max_seconds=2.0)], clock=SlowClock(3.0))
    assert code == 1 and "FAIL slow: 3.00 s, longer than 2.0 s" in out
    code, _ = gate(tmp_path, capsys, [sample("in-time", max_seconds=2.0)], clock=SlowClock(1.5))
    assert code == 0


def test_the_gate_stops_at_the_first_sample_that_fails(tmp_path, capsys):
    samples = [sample("bad", band_min="real"), sample("never-checked")]
    code, out = gate(tmp_path, capsys, samples)
    assert code == 1 and "FAIL bad" in out and "never-checked" not in out


class Answering:
    """A client that answers POST /checks with one fixed response: the stand-in scorer passes
    every text through the relevance gate and never fails, so these two cases need their own."""

    def __init__(self, status: int, body: dict):
        self.status_code, self.body = status, body

    def post(self, path: str, json: dict):
        assert path == "/checks" and set(json) == {"text"}
        return self

    def json(self) -> dict:
        return self.body


def test_a_text_the_relevance_gate_refuses_has_no_score_and_fails():
    refused = {"status": "done", "result": {"gate": {"status": "no_claim"}, "score": None}}
    problem = golden.sample_problem(Answering(200, refused), sample("opinion"), SlowClock(0))
    assert problem == "opinion: no score (the relevance gate says no_claim)"


def test_a_check_that_fails_fails_the_sample():
    busy = {"code": "service_unavailable", "message": "busy"}
    problem = golden.sample_problem(Answering(503, busy), sample("busy"), SlowClock(0))
    assert problem == "busy: POST /checks answered 503"


def test_a_malformed_file_stops_the_gate(tmp_path):
    with pytest.raises(SystemExit, match="lacks max_seconds"):
        golden.read_samples(
            write(tmp_path, [{k: v for k, v in sample("x").items() if k != "max_seconds"}])
        )
    with pytest.raises(SystemExit, match="a band is one of"):
        golden.read_samples(write(tmp_path, [sample("x", band_max="true")]))
    with pytest.raises(SystemExit, match="a list of samples"):
        golden.read_samples(write(tmp_path, {"samples": []}))


# ---------------------------------------------------------------- a real model


@pytest.fixture
def real_model(monkeypatch):
    """An image built with the model qtrust-1, whose scorer here is the stand-in: the samples are
    made for it, and the gate reads only the version (the loading is backend/main.py's)."""
    from backend import main
    from backend.pipeline.stubs import StubMachine

    monkeypatch.setenv("MODEL_VERSION", "qtrust-1")
    monkeypatch.setattr(main, "default_machine", lambda settings: StubMachine())


@pytest.mark.parametrize("count", [0, 19])
def test_a_real_model_with_fewer_than_twenty_samples_fails(tmp_path, capsys, real_model, count):
    code, out = gate(tmp_path, capsys, [sample(f"s{n}") for n in range(count)])
    assert code == 1
    assert "the model qtrust-1 needs at least 20 golden samples" in out
    assert f"tests/golden/samples.json has {count}" in out
    assert "ok   s0" not in out


def test_a_real_model_with_twenty_samples_that_hold_passes(tmp_path, capsys, real_model):
    code, out = gate(tmp_path, capsys, [sample(f"s{n}") for n in range(20)])
    assert code == 0 and "PASS: 20 golden samples hold, model qtrust-1" in out


# ---------------------------------------------------------------- where CD runs it


def backend_steps() -> list[str]:
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "cd.yml").read_text("utf-8"))
    return [str(step.get("run", "")) for step in workflow["jobs"]["backend"]["steps"]]


def test_cd_runs_the_samples_in_the_built_image_before_the_first_step_that_deploys():
    texts = backend_steps()

    def first(needle):
        return next(i for i, text in enumerate(texts) if needle in text)

    samples = first("tools/golden.py")
    assert first("docker build") < samples and first("image_scan.py") < samples
    assert samples < first("deploy --only firestore") and samples < first("gcloud run deploy")
    step = texts[samples]
    assert "docker run --rm" in step and '"$IMAGE:$GITHUB_SHA" python tools/golden.py' in step
    assert '-v "$PWD/tools:/app/tools:ro"' in step
    assert '-v "$PWD/tests/golden:/app/tests/golden:ro"' in step


def test_the_image_gains_no_test_file():
    """The script and the samples are mounted, never copied: the build context keeps them out,
    with the tests of the packages the image copies."""
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    allowed = [line[1:].rstrip("/") for line in lines if line.startswith("!")]
    assert not any(entry.startswith(("tools", "tests")) for entry in allowed)
    for package in ("backend", "crowd", "factcheck", "ml"):
        assert f"{package}/tests/" in lines, package
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "WORKDIR /app" in dockerfile
    assert not any(line.startswith("COPY t") for line in dockerfile.splitlines())
