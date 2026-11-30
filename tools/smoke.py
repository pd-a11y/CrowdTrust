"""The smoke test of a Cloud Run revision before it takes traffic (system design 4.1.9), or of any
running instance, with no key and no token:

    python tools/smoke.py --url https://smoke---crowdtrust-api-123456.asia-southeast1.run.app \\
        [--origin https://crowdtrust.web.app] [--version stub-0] [--timeout 10] [--retries 10]

Six requests, for the public service. GET /health answers 200 with status ok and the model
loaded (and the expected version, when given); it is retried while the address is still being
routed. GET /audit/<yesterday> answers 200 or 404, never 503, which shows the instance reaches
Firestore as its service account. A preflight from the given origin gets the CORS header (the
allowed origins are configured), and one from a fixed origin that no deployment lists gets none
(4.1.7: only the listed origins may read the API from a browser). An unknown path gets the API's
own 404 body (the `Error` schema with `code`, FR-HS-9). POST /internal/recheck gets the same
404: the public service mounts no internal route (C.2), so a revision deployed without
SERVICE_ROLE=public fails here. Exit 0 when every step passes.
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable

Response = tuple[int, dict[str, str], bytes]
Fetch = Callable[[str, str, dict[str, str]], Response]

MALAYSIA = datetime.timezone(datetime.timedelta(hours=8))
# An origin no deployment lists: its preflight must get no CORS header.
UNLISTED_ORIGIN = "https://unlisted-origin.invalid"


def http(timeout: float) -> Fetch:
    def fetch(method: str, url: str, headers: dict[str, str]) -> Response:
        request = urllib.request.Request(url, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
                headers = {k.lower(): v for k, v in response.headers.items()}
                return response.status, headers, response.read()
        except urllib.error.HTTPError as error:
            return error.code, {k.lower(): v for k, v in error.headers.items()}, error.read()

    return fetch


def yesterday(now: datetime.datetime | None = None) -> str:
    now = now or datetime.datetime.now(datetime.UTC)
    return (now.astimezone(MALAYSIA).date() - datetime.timedelta(days=1)).isoformat()


def body_of(data: bytes) -> dict:
    try:
        parsed = json.loads(data or b"null")
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def run(
    base: str,
    fetch: Fetch,
    origin: str = "",
    version: str = "",
    retries: int = 10,
    sleep: Callable[[float], None] = time.sleep,
    now: datetime.datetime | None = None,
) -> list[tuple[str, bool, str]]:
    base = base.rstrip("/")
    results: list[tuple[str, bool, str]] = []

    status, _, data = 0, {}, b""
    for attempt in range(retries + 1):
        try:
            status, _, data = fetch("GET", base + "/health", {})
        except OSError as error:
            status, data = 0, str(error).encode()
        if status == 200:
            break
        if attempt < retries:
            sleep(3)
    health = body_of(data)
    ok = (
        status == 200
        and health.get("status") == "ok"
        and health.get("model_loaded") is True
        and (not version or health.get("version") == version)
    )
    results.append(("GET /health", ok, f"{status} {data[:200]!r}"))

    day = yesterday(now)
    try:
        status, _, data = fetch("GET", f"{base}/audit/{day}", {})
        ok = status == 200 or (status == 404 and body_of(data).get("code") == "not_found")
        results.append((f"GET /audit/{day}", ok, f"{status} {data[:200]!r}"))
    except OSError as error:
        results.append((f"GET /audit/{day}", False, str(error)))

    if origin:
        try:
            status, headers, _ = fetch(
                "OPTIONS",
                base + "/checks",
                {"Origin": origin, "Access-Control-Request-Method": "POST"},
            )
            allowed = headers.get("access-control-allow-origin", "")
            ok = status == 200 and allowed == origin
            results.append((f"OPTIONS /checks from {origin}", ok, f"{status} {allowed!r}"))
        except OSError as error:
            results.append((f"OPTIONS /checks from {origin}", False, str(error)))

    step = f"OPTIONS /checks from {UNLISTED_ORIGIN}"
    try:
        status, headers, _ = fetch(
            "OPTIONS",
            base + "/checks",
            {"Origin": UNLISTED_ORIGIN, "Access-Control-Request-Method": "POST"},
        )
        allowed = headers.get("access-control-allow-origin")
        results.append((step, allowed is None, f"{status} {allowed!r}"))
    except OSError as error:
        results.append((step, False, str(error)))

    try:
        status, _, data = fetch("GET", base + "/no-such-path", {})
        ok = status == 404 and body_of(data).get("code") == "not_found"
        results.append(("GET /no-such-path", ok, f"{status} {data[:200]!r}"))
    except OSError as error:
        results.append(("GET /no-such-path", False, str(error)))

    # C.2: the public service has no internal route, so a revision deployed without its role
    # (which would mount every route) is caught here.
    try:
        status, _, data = fetch("POST", base + "/internal/recheck", {})
        ok = status == 404 and body_of(data).get("code") == "not_found"
        results.append(("POST /internal/recheck", ok, f"{status} {data[:200]!r}"))
    except OSError as error:
        results.append(("POST /internal/recheck", False, str(error)))
    return results


def main(argv: list[str] | None = None, fetch: Fetch | None = None) -> int:
    parser = argparse.ArgumentParser(description="Smoke test of a running CrowdTrust API.")
    parser.add_argument("--url", required=True, help="the instance's address")
    parser.add_argument("--origin", default="", help="an allowed origin, to check CORS")
    parser.add_argument("--version", default="", help="the model version /health must report")
    parser.add_argument("--timeout", type=float, default=10.0, help="seconds per request")
    parser.add_argument("--retries", type=int, default=10, help="retries of /health, 3 s apart")
    args = parser.parse_args(argv)
    results = run(args.url, fetch or http(args.timeout), args.origin, args.version, args.retries)
    for step, ok, detail in results:
        sys.stdout.write(f"{'ok  ' if ok else 'FAIL'} {step}: {detail}\n")
    passed = all(ok for _, ok, _ in results)
    sys.stdout.write("smoke test passed\n" if passed else "smoke test failed\n")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
