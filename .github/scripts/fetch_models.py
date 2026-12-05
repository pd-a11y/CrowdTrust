#!/usr/bin/env python3
"""CD steps 1 and 2 (system design 4.1.9, UC-11): read the model manifest, download the weights
from the private bucket, check each file's SHA-256, and name the model version for the image.

    python .github/scripts/fetch_models.py [--manifest ml/MODEL_MANIFEST.json] [--into ml/artifacts]

Prints `MODEL_VERSION=<version>` for GITHUB_ENV. Without a manifest nothing is downloaded and the
version is stub-0: the service runs the skeleton's scorer. A hash that does not match stops the
build, so a wrong download never becomes a revision.

The manifest, kept by the Machine Score Lead and changed only through a pull request
(docs/setup/model.md):

    {
      "version": "qtrust-2026.12",
      "bucket": "gs://crowdtrust-models",
      "reference_content_score": 47.25,
      "files": [
        {"path": "qtrust-2026.12/quantum_4i4o.weights.h5", "sha256": "<64 hex digits>"},
        {"path": "qtrust-2026.12/tokenizer.json", "sha256": "<64 hex digits>"}
      ]
    }

`path` is the object's path in the bucket and the file's path under --into, which the Dockerfile
copies with the rest of ml/. Every path is under the version's own folder, so a release never
writes over another's files, and the public service finds them in ml/artifacts/<version>/
(backend/main.py). `reference_content_score` is C0 (B.10), computed once for each model
version: between 0 and 100. `bucket` is MODEL_BUCKET of config/prod.env, which CD's deployer is
given read access to (infra/01-project.sh). CI checks these rules and the bucket before a
release's merge (tests/deploy/test_deployment.py); the hashes, only CD can.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import subprocess
import sys
from collections.abc import Callable

STUB_VERSION = "stub-0"
VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
Downloader = Callable[[str, pathlib.Path], None]


def download(uri: str, target: pathlib.Path) -> None:
    """One object from the bucket, with the deployer's credentials (no key file)."""
    subprocess.run(["gcloud", "storage", "cp", uri, str(target)], check=True)


def sha256_of(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate(manifest: dict) -> list[str]:
    found = []
    version = manifest.get("version")
    if not isinstance(version, str) or not VERSION.match(version):
        found.append("version: a name of letters, digits, dots, dashes and underscores")
    bucket = manifest.get("bucket")
    if not isinstance(bucket, str) or not bucket.startswith("gs://"):
        found.append("bucket: a gs:// URI")
    c0 = manifest.get("reference_content_score")
    if isinstance(c0, bool) or not isinstance(c0, int | float) or not 0 < c0 < 100:
        found.append("reference_content_score: C0 of B.10, a number between 0 and 100")
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        found.append("files: a non-empty list")
        return found
    folder = f"{version}/" if isinstance(version, str) else None
    for i, entry in enumerate(files):
        path = entry.get("path") if isinstance(entry, dict) else None
        if not isinstance(path, str) or not path or path.startswith("/") or ".." in path.split("/"):
            found.append(f"files[{i}].path: a relative path inside the bucket")
        elif folder and (not path.startswith(folder) or path.endswith("/")):
            found.append(f"files[{i}].path: a file under the version's folder, {folder}")
        digest = entry.get("sha256") if isinstance(entry, dict) else None
        if not isinstance(digest, str) or not SHA256.match(digest.lower()):
            found.append(f"files[{i}].sha256: 64 hex digits")
    return found


def fetch(manifest: dict, into: pathlib.Path, downloader: Downloader = download) -> str:
    """Downloads every file of the manifest under `into`, checking each; returns the version."""
    found = validate(manifest)
    if found:
        raise SystemExit("the model manifest is malformed:\n  " + "\n  ".join(found))
    bucket = manifest["bucket"].rstrip("/")
    for entry in manifest["files"]:
        target = into / entry["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        downloader(f"{bucket}/{entry['path']}", target)
        digest = sha256_of(target)
        if digest != entry["sha256"].lower():
            target.unlink(missing_ok=True)
            raise SystemExit(
                f"{entry['path']}: SHA-256 {digest} is not the manifest's {entry['sha256']}; "
                "the build stops (UC-11)"
            )
        sys.stderr.write(f"{entry['path']}: {target.stat().st_size} bytes, SHA-256 ok\n")
    return manifest["version"]


def main(argv: list[str] | None = None, downloader: Downloader = download) -> int:
    parser = argparse.ArgumentParser(description="The model manifest step of CD.")
    parser.add_argument("--manifest", default="ml/MODEL_MANIFEST.json")
    parser.add_argument("--into", default="ml/artifacts")
    args = parser.parse_args(argv)
    manifest_path = pathlib.Path(args.manifest)
    if not manifest_path.exists():
        sys.stderr.write(f"no {manifest_path}: the image runs the stub scorer ({STUB_VERSION})\n")
        sys.stdout.write(f"MODEL_VERSION={STUB_VERSION}\n")
        return 0
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    version = fetch(manifest, pathlib.Path(args.into), downloader)
    sys.stdout.write(f"MODEL_VERSION={version}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
