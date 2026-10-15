#!/usr/bin/env python3
"""Repository hygiene check: key files, secrets, model weights and the 5 MB limit.

Prints only file names, line numbers and rule names, never the matched values.

Usage:
    python .github/scripts/check_repo.py FILE [FILE ...]   # pre-commit passes the staged files
    python .github/scripts/check_repo.py --all             # CI checks every tracked file

To accept a deliberate match on one line (for example an example in documentation),
add the text "check-repo: allow" to that line.
"""

from __future__ import annotations

import argparse
import fnmatch
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

MAX_BYTES = 5 * 1024 * 1024
ALLOW_MARKER = "check-repo: allow"

# Base names that must never be committed (matched case-insensitively).
FORBIDDEN_NAMES: dict[str, tuple[str, ...]] = {
    "environment file": (".env", ".env.*"),
    "service-account or OAuth key file": (
        "*-firebase-adminsdk-*.json",
        "*service-account*.json",
        "*service_account*.json",
        "serviceaccount*.json",
        "credentials*.json",
        "client_secret*.json",
    ),
    "private key file": ("*.pem", "*.key", "*.p12", "*.pfx"),
    "model weights file": (
        "*.h5",
        "*.keras",
        "*.pt",
        "*.pth",
        "*.onnx",
        "*.ckpt",
        "*.safetensors",
        "*.pkl",
        "*.joblib",
    ),
}
ALLOWED_NAMES = (".env.example",)

# Content that must not appear in committed text files.
# Firebase database URLs are treated as secrets in this project: they come from env vars.
CONTENT_RULES: dict[str, re.Pattern[str]] = {
    "private key block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "service-account JSON": re.compile(r'"type"\s*:\s*"service_account"'),
    "Google API key": re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    "Google OAuth client secret": re.compile(r"GOCSPX-[0-9A-Za-z_\-]{20,}"),
    "GitHub token": re.compile(r"\b(?:gh[pousr]_[0-9A-Za-z]{36,}|github_pat_[0-9A-Za-z_]{50,})"),
    "Firebase database URL": re.compile(
        r"https?://[0-9A-Za-z-]+(?:\.[0-9a-z-]+)?\.(?:firebaseio\.com|firebasedatabase\.app)"
    ),
}


def tracked_files() -> list[str]:
    """Return every file tracked by Git, relative to the repository root."""
    result = subprocess.run(["git", "ls-files", "-z"], capture_output=True, check=True)
    return [path for path in result.stdout.decode("utf-8").split("\0") if path]


def name_problems(path: str) -> list[str]:
    """Return the rules that a file name breaks."""
    name = PurePosixPath(path.replace("\\", "/")).name.lower()
    if name in ALLOWED_NAMES:
        return []
    return [
        rule
        for rule, patterns in FORBIDDEN_NAMES.items()
        if any(fnmatch.fnmatchcase(name, pattern.lower()) for pattern in patterns)
    ]


def content_problems(data: bytes) -> list[tuple[int, str]]:
    """Return (line number, rule) for each secret-like line in a text file."""
    if b"\0" in data[:8192]:  # binary file
        return []
    text = data.decode("utf-8", errors="replace")
    found = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if ALLOW_MARKER in line:
            continue
        for rule, pattern in CONTENT_RULES.items():
            if pattern.search(line):
                found.append((lineno, rule))
    return found


def check(paths: list[str]) -> list[str]:
    """Check each path and return human-readable problems."""
    problems = []
    for path in paths:
        file = Path(path)
        if not file.is_file():  # deleted or renamed in this commit
            continue
        for rule in name_problems(path):
            problems.append(f"{path}: {rule} must not be committed")
        size = file.stat().st_size
        if size > MAX_BYTES:
            problems.append(f"{path}: {size / 1_048_576:.1f} MB is over the 5 MB limit")
            continue
        for lineno, rule in content_problems(file.read_bytes()):
            problems.append(f"{path}:{lineno}: looks like a {rule}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Repository hygiene check.")
    parser.add_argument("files", nargs="*", help="files to check")
    parser.add_argument("--all", action="store_true", help="check every file tracked by Git")
    args = parser.parse_args(argv)

    problems = check(tracked_files() if args.all else args.files)
    for problem in problems:
        print(problem)
    if problems:
        print(
            f"\n{len(problems)} problem(s) found. Keep secrets in environment variables and "
            "data or model weights out of Git (README.md, section Rules)."
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
