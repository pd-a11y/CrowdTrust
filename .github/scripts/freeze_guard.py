#!/usr/bin/env python3
"""The freeze of the user test (system design 4.1.9; 4.3.5, item 13), checked on a pull request.

    python .github/scripts/freeze_guard.py --base-env BASE.env --head-env config/prod.env \\
        --base-manifest BASE.json --head-manifest ml/MODEL_MANIFEST.json

During the user test only bug-fix revisions ship: the model manifest and the scoring parameters do
not change, and a change of either starts a new period of data. While the pull request's own
config/prod.env says FREEZE=true, the script fails when the pull request changes what the freeze
covers: the keys PARAMS_VERSION, CROWD_K and NEW_ACCOUNT_CAP, and ml/MODEL_MANIFEST.json (added,
removed or changed). A pull request that sets FREEZE=false passes whatever it changes, so lifting
the freeze is a visible line of the diff, and the new period of data starts there.

The two versions of each file are given as paths: the base's, which CI takes with `git show` from
the base's tip, and the pull request's. A manifest path that does not exist means that version
has no manifest. The exit status is 1 when the freeze is broken and 0 otherwise.
"""

from __future__ import annotations

import argparse
import pathlib
import sys

# infra/config.py reads the env file, as everything else that reads it does.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "infra"))
import config  # noqa: E402

# 4.1.9: the scoring parameters (B.1: PARAMS_VERSION names the set in force).
FROZEN_KEYS = ("PARAMS_VERSION", "CROWD_K", "NEW_ACCOUNT_CAP")
MANIFEST = "ml/MODEL_MANIFEST.json"


def is_frozen(head_values: dict[str, str]) -> bool:
    """The pull request's own config/prod.env decides: a pull request that lifts the freeze is
    not held by it."""
    return head_values.get("FREEZE") == "true"


def changed_keys(base_values: dict[str, str], head_values: dict[str, str]) -> list[str]:
    """Each frozen key whose value differs, with both values."""
    changes = []
    for key in FROZEN_KEYS:
        before, after = base_values.get(key), head_values.get(key)
        if before != after:
            changes.append(f"{key} changed from {before!r} to {after!r}")
    return changes


def file_bytes(path: pathlib.Path) -> bytes | None:
    """The file's contents, or None when there is no such file."""
    return path.read_bytes() if path.is_file() else None


def manifest_change(base_manifest: pathlib.Path, head_manifest: pathlib.Path) -> str | None:
    """How the model manifest changed, or None when both versions are the same (or both absent)."""
    before, after = file_bytes(base_manifest), file_bytes(head_manifest)
    if before == after:
        return None
    if before is None:
        return f"{MANIFEST} added"
    if after is None:
        return f"{MANIFEST} removed"
    return f"{MANIFEST} changed"


def freeze_problems(
    base_env: pathlib.Path,
    head_env: pathlib.Path,
    base_manifest: pathlib.Path,
    head_manifest: pathlib.Path,
) -> list[str]:
    """What the pull request changes that the freeze covers; nothing while it is not frozen."""
    head_values = config.read(head_env)
    if not is_frozen(head_values):
        return []
    problems = changed_keys(config.read(base_env), head_values)
    change = manifest_change(base_manifest, head_manifest)
    if change is not None:
        problems.append(change)
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    for name in ("--base-env", "--head-env", "--base-manifest", "--head-manifest"):
        parser.add_argument(name, type=pathlib.Path, required=True)
    args = parser.parse_args(argv)
    if not is_frozen(config.read(args.head_env)):
        sys.stdout.write("FREEZE is not true: the freeze of the user test is off.\n")
        return 0
    problems = freeze_problems(args.base_env, args.head_env, args.base_manifest, args.head_manifest)
    if not problems:
        sys.stdout.write("Frozen, and nothing the freeze covers changed.\n")
        return 0
    for problem in problems:
        sys.stdout.write(f"::error::the user test's freeze is on (FREEZE=true): {problem}\n")
    sys.stdout.write(
        "Only bug fixes ship during the freeze (system design 4.1.9). To change this, set "
        "FREEZE=false in the same pull request: a new period of data starts with it.\n"
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
