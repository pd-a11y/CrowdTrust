"""Record the machine and software a benchmark ran on, for the baseline report.

Writes <session>/environment.json. It holds no keys, no database URL and no personal data:
only versions, hardware, the database region and checksums of the model files.

Usage: python -B tests/perf/env_report.py --session <session>
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
import time
from importlib import metadata
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchlib  # noqa: E402

PACKAGES = (
    "tensorflow",
    "keras",
    "pennylane",
    "numpy",
    "pandas",
    "scikit-learn",
    "nltk",
    "firebase-admin",
    "flask",
    "requests",
    "beautifulsoup4",
)


def ram_gb() -> float | None:
    try:
        if sys.platform == "win32":
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return round(status.ullTotalPhys / 2**30, 1)
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
    except (OSError, ValueError, AttributeError):
        return None


def cpu_name() -> str:
    if sys.platform == "win32":
        try:
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            )
            return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    return platform.processor() or platform.machine()


def chrome_version() -> str | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg

        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Google\Chrome\BLBeacon")
        return winreg.QueryValueEx(key, "version")[0]
    except OSError:
        return None


def command_version(*command: str) -> str | None:
    try:
        output = subprocess.run(
            command, capture_output=True, text=True, timeout=20, shell=sys.platform == "win32"
        )
        return output.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def refused_connect_seconds(port: int = 3001, tries: int = 3) -> list[float]:
    """How long a refused localhost connection takes (QTrust calls a stopped service on 3001)."""
    times = []
    for _ in range(tries):
        start = time.perf_counter()
        try:
            socket.create_connection(("127.0.0.1", port), timeout=10).close()
        except OSError:
            pass
        times.append(round(time.perf_counter() - start, 3))
    return times


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Record the benchmark environment.")
    parser.add_argument("--session", required=True)
    args = parser.parse_args()
    session = Path(args.session).resolve()
    session.mkdir(parents=True, exist_ok=True)

    config = benchlib.load_config()
    folder = benchlib.qtrust_dir(config)
    host = urlsplit(config.get("QTRUST_DATABASE_URL", "")).hostname or ""
    if host.endswith(".firebasedatabase.app"):
        region = host.split(".")[1]
    elif host.endswith(".firebaseio.com"):
        region = "us-central1"
    else:
        region = "unknown"
    files = sorted(folder.glob("*.h5")) + [
        folder / "tokenizer.json",
        folder / benchlib.REQUIRED_FILES[1],
    ]
    versions = {}
    for name in PACKAGES:
        versions[name] = None
        for dist in (name, f"{name}-intel", f"{name}-cpu"):  # TensorFlow ships under several names
            try:
                versions[name] = metadata.version(dist)
                break
            except metadata.PackageNotFoundError:
                continue
    info = {
        "started_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "os": platform.platform(),
        "cpu": cpu_name(),
        "logical_cpus": os.cpu_count(),
        "ram_gb": ram_gb(),
        "python": platform.python_version(),
        "packages": versions,
        "node": command_version("node", "-v"),
        "npm": command_version("npm", "-v"),
        "chrome": chrome_version(),
        "rtdb_region": region,
        "refused_localhost_connect_s": refused_connect_seconds(),
        "files_sha256": {f.name: sha256(f) for f in files if f.is_file()},
    }
    (session / "environment.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(f"Environment recorded in {session / 'environment.json'}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except benchlib.BenchError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
