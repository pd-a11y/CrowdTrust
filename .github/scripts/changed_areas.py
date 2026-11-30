#!/usr/bin/env python3
"""Which of CI's jobs a change needs (.github/workflows/ci.yml, the job `hygiene`).

    git diff --name-only --no-renames <base> HEAD | python .github/scripts/changed_areas.py
    python .github/scripts/changed_areas.py --all

A change that touches only the backend's side does not need the two front-end jobs, and a change
that touches only the front end's sources does not need the backend's tests or the image. The
script reads the changed files, one a line, and prints two lines for $GITHUB_OUTPUT:
`backend=true|false` and `frontend=true|false`.

It errs on the side of running. A file on neither list counts for both sides, and so does the
contract. No file at all, or `--all`, runs everything.

The two lists are held to the repository by tests/deploy/test_ci_areas.py: every entry exists, no
Python file sits under a front-end folder, and neither side's tests read a file of the other's
list. Add a folder to a list only when those tests still pass.
"""

from __future__ import annotations

import sys

# What no front-end job reads. Those jobs lint, test and build web/ and extension/, which take
# their inputs from themselves, from shared/ and from the contract.
BACKEND_ONLY = (
    "backend/",
    "baseline/",
    "chain/",
    "crowd/",
    "docs/",
    "factcheck/",
    "infra/",
    "ml/",
    "tests/",
    "tools/",
    ".dockerignore",
    "Dockerfile",
    "pyproject.toml",
    "requirements-dev.txt",
)
# The contract sits under docs/ and is read by both sides: the backend's contract tests, and the
# clients' generated types and mock.
BOTH_SIDES = ("docs/api/",)
# The front end's sources, which no backend job reads: no Python file lives under them, and no
# Python test opens a file there.
FRONTEND_ONLY = (
    "extension/src/",
    "extension/tests/",
    "shared/mock/",
    "shared/src/",
    "shared/ui/",
    "web/src/",
    "web/tests/",
)


def under(path: str, entries: tuple[str, ...]) -> bool:
    """Whether `path` is one of `entries` or lies under one that is a folder."""
    return any(
        path == entry or (entry.endswith("/") and path.startswith(entry)) for entry in entries
    )


def side(path: str) -> str:
    """`backend`, `frontend`, or `both` for a file on neither list."""
    if under(path, BOTH_SIDES):
        return "both"
    if under(path, BACKEND_ONLY):
        return "backend"
    if under(path, FRONTEND_ONLY):
        return "frontend"
    return "both"


def areas(paths: list[str]) -> dict[str, bool]:
    """Which sides' jobs the changed files need. Nothing changed, as far as we can tell, is not
    a reason to skip: both run."""
    sides = {side(path) for path in paths}
    if not sides:
        return {"backend": True, "frontend": True}
    return {"backend": sides != {"frontend"}, "frontend": sides != {"backend"}}


def changed_files(argv: list[str]) -> list[str]:
    """The changed files from the standard input, one a line; none with `--all`, which asks for
    every job and reads nothing."""
    if "--all" in argv:
        return []
    return [line.strip() for line in sys.stdin.read().splitlines() if line.strip()]


def main(argv: list[str]) -> int:
    for name, needed in areas(changed_files(argv)).items():
        sys.stdout.write(f"{name}={'true' if needed else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
