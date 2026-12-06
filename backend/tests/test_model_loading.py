"""Which machine score each service builds (4.1.9, figure 4.2): the stand-in while the image has
no model; the Machine Score Lead's QTrustScorer, loaded once by the public service from its
version's files with the C0 of the manifest (B.10); and no content model on the internal
service."""

import json
import sys
import types

import pytest

from backend import main
from backend.main import NoContentModel, create_app, default_machine
from backend.pipeline.interfaces import ReadPost
from backend.pipeline.pipeline import Pipeline
from backend.pipeline.stubs import StubMachine
from backend.settings import Settings

from .conftest import FakeScheduler, FakeVerifier

VERSION = "qtrust-2026.12"


class Loaded:
    """Stands in for ml.scorer.QTrustScorer: keeps what it was built with."""

    built: list = []

    def __init__(self, folder, *, model_version, reference_content_score):
        self.folder, self.model_version = folder, model_version
        self.reference_content_score = reference_content_score
        Loaded.built.append(self)


@pytest.fixture
def scorer_module(monkeypatch):
    """ml/scorer.py as the Machine Score Lead will add it, without TensorFlow."""
    module = types.ModuleType("ml.scorer")
    module.QTrustScorer = Loaded
    monkeypatch.setitem(sys.modules, "ml.scorer", module)
    Loaded.built = []
    return module


def release(tmp_path, **manifest):
    found = {
        "version": VERSION,
        "bucket": "gs://crowdtrust-models",
        "files": [{"path": f"{VERSION}/tokenizer.json", "sha256": "0" * 64}],
        "reference_content_score": 47.25,
    }
    found.update(manifest)
    path = tmp_path / "MODEL_MANIFEST.json"
    path.write_text(json.dumps(found), encoding="utf-8")
    return path


def settings(role, version=VERSION):
    return Settings(firebase_project_id="test", service_role=role, model_version=version)


@pytest.mark.parametrize("role", ["public", "internal", "all"])
def test_without_a_model_every_service_runs_the_stand_in(tmp_path, role):
    machine = default_machine(settings(role, "stub-0"), tmp_path / "none.json", tmp_path)
    assert isinstance(machine, StubMachine)


@pytest.mark.parametrize("role", ["public", "all"])
def test_the_public_service_loads_the_version_s_files_with_the_manifest_s_c0(
    tmp_path, scorer_module, role
):
    machine = default_machine(settings(role), release(tmp_path), tmp_path / "artifacts")
    assert isinstance(machine, Loaded) and Loaded.built == [machine]
    assert machine.folder == tmp_path / "artifacts" / VERSION
    assert machine.model_version == VERSION
    assert machine.reference_content_score == 47.25


def test_the_internal_service_loads_no_content_model(tmp_path, scorer_module):
    machine = default_machine(settings("internal"), release(tmp_path), tmp_path)
    assert isinstance(machine, NoContentModel) and Loaded.built == []
    post = ReadPost("text", "pasted", None, None, None, "Buses are free.")
    with pytest.raises(RuntimeError, match="no content model"):
        machine.score(post, None)
    with pytest.raises(RuntimeError, match="no content model"):
        machine.explain_words("Buses are free.")


def test_a_model_without_its_manifest_does_not_start(tmp_path, scorer_module):
    with pytest.raises(ValueError, match="there is no"):
        default_machine(settings("public"), tmp_path / "none.json", tmp_path)
    assert Loaded.built == []


def test_a_manifest_of_another_version_does_not_start(tmp_path, scorer_module):
    with pytest.raises(ValueError, match="is the release of 'qtrust-2026.11'"):
        default_machine(settings("public"), release(tmp_path, version="qtrust-2026.11"), tmp_path)
    assert Loaded.built == []


@pytest.mark.parametrize("c0", [None, "47.25", True, 0, 100, -1, 150])
def test_a_manifest_without_a_c0_between_0_and_100_does_not_start(tmp_path, scorer_module, c0):
    manifest = release(tmp_path, reference_content_score=c0)
    if c0 is None:
        found = json.loads(manifest.read_text(encoding="utf-8"))
        del found["reference_content_score"]
        manifest.write_text(json.dumps(found), encoding="utf-8")
    with pytest.raises(ValueError, match="reference_content_score"):
        default_machine(settings("public"), manifest, tmp_path)
    assert Loaded.built == []


def test_a_c0_that_json_reads_as_not_a_number_does_not_start(tmp_path, scorer_module):
    manifest = release(tmp_path)
    text = manifest.read_text(encoding="utf-8").replace("47.25", "NaN")
    manifest.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="reference_content_score"):
        default_machine(settings("public"), manifest, tmp_path)


def test_the_app_builds_its_pipeline_with_the_service_s_machine(monkeypatch):
    asked = []

    def machine_for(found):
        asked.append(found.service_role)
        return StubMachine()

    monkeypatch.setattr(main, "default_machine", machine_for)
    app = create_app(settings("public"), FakeVerifier(), scheduler=FakeScheduler())
    assert asked == ["public"]
    assert isinstance(app.state.service.pipeline.machine, StubMachine)
    # A pipeline handed in is kept: nothing is loaded for it.
    given = Pipeline()
    app = create_app(settings("public"), FakeVerifier(), pipeline=given, scheduler=FakeScheduler())
    assert asked == ["public"] and app.state.service.pipeline is given
