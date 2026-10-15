"""Shared helpers for the QTrust baseline benchmark (tests/perf).

Only the standard library is imported at module level. firebase_admin is imported inside
the functions that need it, so the pure helpers can be unit-tested in CI.
"""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_QTRUST_DIR = REPO_ROOT / "baseline" / "qtrust" / "extension"
MARKER_PATH = "qtrust/_bench_marker"
MARKER_OWNER = "crowdtrust-bench"
REQUIRED_FILES = ("quantum_4_input_4_output_model.h5", "Truth_Seeker_DS_With_TimeStamps.csv")


class BenchError(RuntimeError):
    """A problem the user has to fix. Printed as a message, without a traceback."""


def parse_env_file(text: str) -> dict[str, str]:
    """Parse KEY=VALUE lines of a .env file. Comments and blank lines are skipped."""
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def load_config(env_file: Path | None = None) -> dict[str, str]:
    """Read the repository's .env; real environment variables of the same name win."""
    path = env_file or REPO_ROOT / ".env"
    config = parse_env_file(path.read_text(encoding="utf-8")) if path.is_file() else {}
    for key, value in os.environ.items():
        if key.startswith("QTRUST_") or key == "FIREBASE_DATABASE_EMULATOR_HOST":
            config[key] = value
    return config


def qtrust_dir(config: dict[str, str]) -> Path:
    """Return the QTrust extension folder and check that the model and dataset are there."""
    folder = Path(config.get("QTRUST_DIR") or DEFAULT_QTRUST_DIR)
    folder = (folder if folder.is_absolute() else REPO_ROOT / folder).resolve()
    missing = [name for name in REQUIRED_FILES if not (folder / name).is_file()]
    if missing:
        raise BenchError(
            f"Missing in {folder}: {', '.join(missing)}. Copy the model files and the dataset "
            "from the original QTrust folder first (see tests/perf/README.md)."
        )
    return folder


def init_firebase(config: dict[str, str]):
    """Connect firebase_admin to the benchmark test project. Refuses unsafe settings."""
    import firebase_admin
    from firebase_admin import credentials

    if firebase_admin._apps:
        return firebase_admin.get_app()
    url = config.get("QTRUST_DATABASE_URL", "")
    project = config.get("QTRUST_PROJECT_ID", "")
    if not url or not project:
        raise BenchError(
            "Set QTRUST_PROJECT_ID and QTRUST_DATABASE_URL in .env (tests/perf/README.md)."
        )
    if os.environ.get("FIREBASE_DATABASE_EMULATOR_HOST"):
        # Local Firebase emulator, for developing these scripts: no key is used.
        return firebase_admin.initialize_app(options={"databaseURL": url, "projectId": project})

    key = Path(config.get("QTRUST_CREDENTIALS", "")).expanduser()
    if not key.is_file():
        raise BenchError("QTRUST_CREDENTIALS must be the path of the test project's key file.")
    if REPO_ROOT == key.resolve() or REPO_ROOT in key.resolve().parents:
        raise BenchError(
            "Move the key file outside the repository folder, then update QTRUST_CREDENTIALS."
        )
    cred = credentials.Certificate(str(key))
    if cred.project_id != project:
        raise BenchError(
            f"The key file belongs to project {cred.project_id!r}, but QTRUST_PROJECT_ID is "
            f"{project!r}. Use the key of the benchmark test project."
        )
    return firebase_admin.initialize_app(cred, {"databaseURL": url})


def read_marker():
    from firebase_admin import db

    return db.reference(MARKER_PATH).get()


def require_marker() -> dict:
    """Stop unless seed_db.py prepared this database, so the shared QTrust data is never touched."""
    marker = read_marker()
    if not (isinstance(marker, dict) and marker.get("owner") == MARKER_OWNER):
        raise BenchError(
            "This database was not prepared by seed_db.py. Run seed_db.py first, "
            "and only against the benchmark test project."
        )
    return marker


def percentile(values: list[float], q: float) -> float:
    """Linear-interpolation percentile (q from 0 to 100), like numpy's default."""
    if not values:
        return float("nan")
    ordered = sorted(values)
    position = (len(ordered) - 1) * q / 100
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def summarize(values: list[float]) -> dict[str, float]:
    """n, median, quartiles and 95th percentile of a list of numbers."""
    return {
        "n": len(values),
        "median": percentile(values, 50),
        "p25": percentile(values, 25),
        "p75": percentile(values, 75),
        "p95": percentile(values, 95),
    }
