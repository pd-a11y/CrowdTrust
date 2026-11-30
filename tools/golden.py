"""The golden samples (system design 4.3.2, appendix D.2): fixed texts, each with the bands it may
get, how many reasons it may have and the longest time one check of it may take, run through
POST /checks of the service built in memory: the memory store, no network, no key.

    python tools/golden.py [--samples tests/golden/samples.json]

They guard the model's boundary (UC-11): weights that quietly got worse pass every contract test,
and fail here. CD runs the script inside the image it has just built, after the image's scan and
before anything is deployed, with tools/ and tests/golden/ mounted read-only, so that the image
itself gains no test file (.github/workflows/cd.yml). The model is the image's own: the
MODEL_VERSION it was built with.

The samples and their expected values are the Machine Score Lead's (tests/golden/README.md). The
script stops at the first sample outside its bands, its count of reasons or its time. With no
samples it passes only while the model is the stand-in scorer (stub-0), for which no band is
defined; a real model does not ship without its twenty samples, and fewer than twenty fail. The
exit status is 0 when every sample holds and 1 otherwise.

FastAPI's test client builds the requests; it needs httpx, which the image has through
firebase-admin.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time
from collections.abc import Callable

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from backend.adapters.keys import Keys  # noqa: E402
from backend.adapters.memory_store import MemoryStore  # noqa: E402
from backend.api.verifier import InvalidToken  # noqa: E402
from backend.main import create_app  # noqa: E402
from backend.settings import Settings  # noqa: E402

SAMPLES = ROOT / "tests" / "golden" / "samples.json"
# The bands from the lowest to the highest (the contract's Band).
BANDS = ("fake", "uncertain", "real")
STAND_IN_MODEL = "stub-0"
SAMPLES_NEEDED = 20  # 4.3.2: twenty fixed texts
FIELDS = ("id", "text", "band_min", "band_max", "reasons_min", "reasons_max", "max_seconds")


class NoSignIn:
    """The samples are checked signed out; any token is refused, and nothing is deleted."""

    def verify(self, token: str):
        raise InvalidToken("the golden samples are checked signed out")

    def delete_user(self, uid: str) -> None:
        raise InvalidToken("the golden samples delete no account")


def read_samples(path: pathlib.Path) -> list[dict]:
    """The samples of the file, each checked for its fields; a malformed file stops the script."""
    samples = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(samples, list):
        raise SystemExit(f"{path}: a list of samples, [] when there is none")
    for number, sample in enumerate(samples, start=1):
        missing = [name for name in FIELDS if name not in sample]
        if missing:
            raise SystemExit(f"{path}: sample {number} lacks {', '.join(missing)}")
        if sample["band_min"] not in BANDS or sample["band_max"] not in BANDS:
            raise SystemExit(f"{path}: sample {sample['id']}: a band is one of {', '.join(BANDS)}")
    return samples


def build_client() -> TestClient:
    """The public service on the memory store, with the image's model and no key: nothing it
    does reaches the network. The rate limits are raised so that every sample is checked."""
    settings = Settings(
        store="memory", service_role="public", checks_per_minute=10_000, checks_per_day=100_000
    )
    app = create_app(settings, verifier=NoSignIn(), store=MemoryStore(), keys=Keys())
    return TestClient(app)


def missing_samples(samples: list[dict], model_version: str) -> str | None:
    """Why a model may not ship with these samples, or None: a real model needs its twenty."""
    if model_version == STAND_IN_MODEL or len(samples) >= SAMPLES_NEEDED:
        return None
    return (
        f"the model {model_version} needs at least {SAMPLES_NEEDED} golden samples, "
        f"and tests/golden/samples.json has {len(samples)}"
    )


def sample_problem(client: TestClient, sample: dict, clock: Callable[[], float]) -> str | None:
    """What is wrong with one sample's check, or None when it holds."""
    started = clock()
    response = client.post("/checks", json={"text": sample["text"]})
    seconds = clock() - started
    name = sample["id"]
    if response.status_code != 200:
        return f"{name}: POST /checks answered {response.status_code}"
    result = response.json().get("result") or {}
    score = result.get("score")
    if score is None:
        gate = (result.get("gate") or {}).get("status")
        return f"{name}: no score (the relevance gate says {gate})"
    lowest, highest = BANDS.index(sample["band_min"]), BANDS.index(sample["band_max"])
    if not lowest <= BANDS.index(score["band"]) <= highest:
        return (
            f"{name}: band {score['band']}, expected {sample['band_min']} to {sample['band_max']}"
        )
    reasons = len(result["reasons"]["items"])
    if not sample["reasons_min"] <= reasons <= sample["reasons_max"]:
        return (
            f"{name}: {reasons} reasons, expected {sample['reasons_min']} to "
            f"{sample['reasons_max']}"
        )
    if seconds > sample["max_seconds"]:
        return f"{name}: {seconds:.2f} s, longer than {sample['max_seconds']} s"
    return None


def run(samples: list[dict], client: TestClient, clock: Callable[[], float], out) -> int:
    """Every sample in order, stopping at the first that fails."""
    model_version = client.app.state.service.settings.model_version
    problem = missing_samples(samples, model_version)
    if problem is not None:
        out.write(f"FAIL: {problem}\n")
        return 1
    for sample in samples:
        problem = sample_problem(client, sample, clock)
        if problem is not None:
            out.write(f"FAIL {problem}\n")
            return 1
        out.write(f"ok   {sample['id']}\n")
    out.write(f"PASS: {len(samples)} golden samples hold, model {model_version}\n")
    return 0


def main(argv: list[str] | None = None, clock: Callable[[], float] = time.monotonic) -> int:
    """`clock` is for the tests, which make a check look slow without waiting."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--samples", type=pathlib.Path, default=SAMPLES, help="the samples' file")
    args = parser.parse_args(argv)
    return run(read_samples(args.samples), build_client(), clock, sys.stdout)


if __name__ == "__main__":
    sys.exit(main())
