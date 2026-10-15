"""Run QTrust's own Flask backend with timers, against the benchmark test database.

QTrust's code is not changed. Before QTrust is imported, this script
  1. connects firebase_admin to the test project, so QTrust's own Firebase setup is skipped;
  2. refuses to start unless seed_db.py prepared that database;
  3. wraps HTTP calls, database calls, model calls and QTrust's own functions with timers.
It then starts QTrust exactly as main.py does: load the model, then app.run on port 5000.
Every request is written to <session>/raw/spans.jsonl as a tree of timed spans.

Usage (QTrust's Python 3.12 environment, from the repository root):
    python -B tests/perf/qtrust_server.py --session tests/perf/results/<session>
"""

from __future__ import annotations

import time

PROCESS_T0 = time.perf_counter()

import argparse  # noqa: E402
import functools  # noqa: E402
import itertools  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
import uuid  # noqa: E402
from contextlib import contextmanager  # noqa: E402
from pathlib import Path  # noqa: E402
from urllib.parse import urlsplit  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchlib  # noqa: E402

QTRUST_MODULES = (
    "main",
    "scraping",
    "firebase_paths_db",
    "firebase_tweet_db",
    "firebase_user_db",
    "firebase_blockchain_db",
    "quantum_model",
    "preprocess",
    "trust_index",
    "entropy",
    "blockchain",
)

# QTrust functions timed one by one. Calls between them nest as child spans.
TIMED_FUNCTIONS = {
    "scraping": ("extract_tweet_details", "extract_raw_tweet_oembed", "is_tweet_available"),
    "firebase_paths_db": ("get_user_id_from_username", "get_username_from_user_id"),
    "firebase_tweet_db": (
        "is_url_in_database",
        "is_ai_index_zero",
        "generate_new_tweet_db_key",
        "add_url_to_database",
        "add_blockchain_to_database_based_on_url",
        "get_tweet_id_from_url",
        "get_tweet_entry_metrics",
        "update_vote_counts",
        "print_vote_history",
        "get_user_id_from_url_link",
        "update_ai_index_by_url",
    ),
    "firebase_user_db": ("is_user_in_database", "update_votes", "add_real_count", "add_fake_count"),
    "firebase_blockchain_db": (
        "get_history_for_record_hash",
        "update_blockchain_history_by_url",
        "generate_new_blockchain_db_key",
        "print_history",
    ),
    "quantum_model": ("evaluate_url", "load_saved_quantum_model"),
    "preprocess": ("synth_text", "init_dataset_texts_and_labels"),
    "trust_index": ("process_trust_index",),
    "entropy": ("calculate_adjusted_index",),
    "blockchain": ("generate_blockchain_from_tweet_metadata", "commit_to_chain"),
}


class Tracer:
    """Records nested, timed spans per request and appends them to a JSON-lines file."""

    def __init__(self, out_path: Path):
        self.out_path = out_path
        self._ids = itertools.count(1)
        self._local = threading.local()
        self._lock = threading.Lock()

    def _state(self):
        state = self._local
        if not hasattr(state, "stack"):
            state.stack, state.records, state.run = [], [], "idle"
        return state

    def begin(self, run: str) -> None:
        state = self._state()
        state.run, state.records, state.stack = run, [], []

    def end(self, **meta) -> None:
        state = self._state()
        lines = state.records + [{"run": state.run, "kind": "meta", **meta}]
        with self._lock, self.out_path.open("a", encoding="utf-8") as handle:
            for line in lines:
                handle.write(json.dumps(line) + "\n")
        state.records, state.run = [], "idle"

    def open(self, name: str, kind: str = "func") -> dict:
        state = self._state()
        span = {
            "run": state.run,
            "id": next(self._ids),
            "parent": state.stack[-1] if state.stack else None,
        }
        span.update(name=name, kind=kind, start=time.perf_counter())
        state.stack.append(span["id"])
        return span

    def close(self, span: dict, error: str | None = None) -> None:
        state = self._state()
        span["dur"] = time.perf_counter() - span["start"]
        if error:
            span["error"] = error
        if state.stack and state.stack[-1] == span["id"]:
            state.stack.pop()
        state.records.append(span)

    @contextmanager
    def span(self, name: str, kind: str = "func", **attrs):
        record = self.open(name, kind)
        record.update(attrs)
        error = None
        try:
            yield record
        except BaseException as exc:
            error = type(exc).__name__
            raise
        finally:
            self.close(record, error)


def timed(tracer: Tracer, func, name: str, kind: str = "func"):
    """Wrap a function so that every call is recorded as a span."""
    if getattr(func, "__bench_timed__", False):
        return func

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        with tracer.span(name, kind):
            return func(*args, **kwargs)

    wrapper.__bench_timed__ = True
    return wrapper


def rebind(modules, original, replacement) -> int:
    """Replace every module-level reference to `original` (QTrust imports functions by name)."""
    count = 0
    for module in modules:
        for attr, value in list(vars(module).items()):
            if value is original:
                setattr(module, attr, replacement)
                count += 1
    return count


def http_target(url: str) -> str:
    """Name the service behind a URL without recording the URL itself."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host == "publish.twitter.com":
        return "x-oembed"
    if host.endswith((".firebasedatabase.app", ".firebaseio.com")) or parts.port == 9000:
        return "firebase-rtdb"
    if host in ("127.0.0.1", "localhost") and parts.port == 3001:
        return "chain-service"
    if host.endswith("googleapis.com"):
        return "google-auth"
    return "other"


def patch_http(tracer: Tracer) -> None:
    import requests

    original = requests.sessions.Session.request

    @functools.wraps(original)
    def request(self, method, url, *args, **kwargs):
        with tracer.span(
            "http", "http", method=str(method).upper(), target=http_target(url)
        ) as span:
            response = original(self, method, url, *args, **kwargs)
            span["status"] = response.status_code
            if not kwargs.get("stream"):
                span["bytes"] = len(response.content)
            return response

    requests.sessions.Session.request = request


def patch_rtdb(tracer: Tracer) -> None:
    from firebase_admin import db

    def make(original, op):
        @functools.wraps(original)
        def method(self, *args, **kwargs):
            path = "/".join(self.path.strip("/").split("/")[:2])  # e.g. qtrust/tweets, no keys
            with tracer.span(f"rtdb.{op}", "db", path=path):
                return original(self, *args, **kwargs)

        return method

    for op in ("get", "set", "update", "push", "delete", "transaction"):
        setattr(db.Reference, op, make(getattr(db.Reference, op), op))


def patch_qtrust(tracer: Tracer) -> list:
    """Time QTrust's functions and the model steps inside them. Returns QTrust's modules."""
    import keras

    modules = [sys.modules[name] for name in QTRUST_MODULES if name in sys.modules]
    for module_name, names in TIMED_FUNCTIONS.items():
        module = sys.modules[module_name]
        for name in names:
            original = getattr(module, name)
            rebind(modules, original, timed(tracer, original, f"{module_name}.{name}"))

    quantum_model = sys.modules["quantum_model"]
    original_load = quantum_model.load_model
    rebind(modules, original_load, timed(tracer, original_load, "keras.load_model", "model"))
    keras.Model.predict = timed(tracer, keras.Model.predict, "keras.predict", "model")
    tokenizer = sys.modules["preprocess"].Tokenizer
    tokenizer.fit_on_texts = timed(tracer, tokenizer.fit_on_texts, "keras.tokenizer_fit", "model")
    return modules


def peak_rss_mb() -> float | None:
    """Peak memory of this process in MB (Windows working set, or Unix max RSS)."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            kernel32, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(Counters),
                wintypes.DWORD,
            ]
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            counters = Counters()
            counters.cb = ctypes.sizeof(Counters)
            if psapi.GetProcessMemoryInfo(
                kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
            ):
                return round(counters.PeakWorkingSetSize / 2**20, 1)
            return None
        import resource

        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    except Exception:
        return None


def add_flask_hooks(tracer: Tracer, main_module) -> None:
    from flask import jsonify, request

    app = main_module.app

    @app.before_request
    def bench_begin():
        if request.path.startswith("/__bench"):
            return None
        tracer.begin(request.headers.get("X-Bench-Run") or f"adhoc-{uuid.uuid4().hex[:8]}")
        request.environ["bench.root"] = tracer.open(f"route {request.path}", "route")
        return None

    @app.after_request
    def bench_status(response):
        request.environ["bench.status"] = response.status_code
        return response

    @app.teardown_request
    def bench_end(exc):
        root = request.environ.get("bench.root")
        if root is None:
            return
        tracer.close(root, type(exc).__name__ if exc else None)
        tracer.end(
            path=request.path, status=request.environ.get("bench.status"), peak_rss_mb=peak_rss_mb()
        )

    @app.get("/__bench/health")
    def bench_health():
        return jsonify(ready=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run QTrust's backend with timers.")
    parser.add_argument("--session", required=True, help="session folder for the results")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    session = Path(args.session).resolve()
    (session / "raw").mkdir(parents=True, exist_ok=True)
    tracer = Tracer(session / "raw" / "spans.jsonl")
    config = benchlib.load_config()
    folder = benchlib.qtrust_dir(config)

    tracer.begin(f"startup-{uuid.uuid4().hex[:8]}")
    with tracer.span("startup.firebase", "startup"):
        benchlib.init_firebase(config)  # before QTrust: its own Firebase setup is then skipped
        marker = benchlib.require_marker()
    patch_http(tracer)
    patch_rtdb(tracer)

    os.chdir(folder)  # QTrust opens its model and dataset by relative path
    sys.path.insert(0, str(folder))
    with tracer.span("startup.import_qtrust", "startup"):
        import main as qtrust_main  # QTrust's main.py: routes are defined, nothing runs yet
    patch_qtrust(tracer)
    add_flask_hooks(tracer, qtrust_main)

    with tracer.span("startup.load_model", "startup"):
        qtrust_main.load_saved_quantum_model()  # what main.py does before app.run
    tracer.end(
        startup=True,
        process_seconds=time.perf_counter() - PROCESS_T0,
        peak_rss_mb=peak_rss_mb(),
        db_rows=marker.get("tweets"),
    )
    print(
        f"[bench] QTrust ready on http://127.0.0.1:{args.port} "
        f"(database rows: {marker.get('tweets')})",
        flush=True,
    )
    qtrust_main.app.run(host="127.0.0.1", port=args.port, debug=False, use_reloader=False)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except benchlib.BenchError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
