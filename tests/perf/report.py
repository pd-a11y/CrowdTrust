"""Summarise a benchmark session: time per scenario, where the time goes, and the table-size sweep.

Reads <session>/raw/client.jsonl and <session>/raw/spans.jsonl and writes, in <session>:
  summary.md           tables for the baseline report
  runs.csv             one row per timed request
  cold_breakdown.png   where a cold check spends its time
  db_size_sweep.png    cold-check time against the number of stored tweets

Usage: python -B tests/perf/report.py --session <session>
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchlib  # noqa: E402

CATEGORY_ORDER = (
    "X oEmbed requests",
    "Firebase database",
    "Model file reload (.h5)",
    "Dataset reload (CSV + cleaning)",
    "Tokenizer refit",
    "Model prediction",
    "Chain service (refused)",
    "Other Python (logging, parsing)",
)
HTTP_CATEGORY = {
    "x-oembed": "X oEmbed requests",
    "firebase-rtdb": "Firebase database",
    "google-auth": "Firebase database",
    "chain-service": "Chain service (refused)",
}
MODEL_CATEGORY = {
    "keras.load_model": "Model file reload (.h5)",
    "preprocess.init_dataset_texts_and_labels": "Dataset reload (CSV + cleaning)",
    "keras.tokenizer_fit": "Tokenizer refit",
    "keras.predict": "Model prediction",
}

# Chart tokens (light surface), from the team's data-viz palette.
INK, INK_2, MUTED = "#0b0b0b", "#52514e", "#898781"
SURFACE, GRID, BASELINE = "#fcfcfb", "#e1e0d9", "#c3c2b7"
ACCENT, NEUTRAL_BAR = "#2a78d6", "#c3c2b7"


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def category(span: dict) -> str | None:
    if span.get("kind") == "http":
        return HTTP_CATEGORY.get(span.get("target"), "Other Python (logging, parsing)")
    if span.get("kind") == "db":
        return "Firebase database"
    return MODEL_CATEGORY.get(span.get("name"))


def analyse_run(spans: list[dict]) -> dict:
    """Split a request's server time into categories; each span counts at its outermost one."""
    nodes = [s for s in spans if s.get("kind") != "meta"]
    children = defaultdict(list)
    for span in nodes:
        children[span.get("parent")].append(span)
    roots = [s for s in nodes if s.get("kind") == "route"]
    if not roots:
        return {}
    root = roots[0]
    totals = dict.fromkeys(CATEGORY_ORDER, 0.0)
    counts = {"oembed_calls": 0, "db_reads": 0, "db_writes": 0, "db_mb": 0.0}
    steps: dict[str, float] = defaultdict(float)
    for child in children[root["id"]]:
        steps[child["name"]] += child["dur"]

    def visit(span: dict, inside: str | None) -> None:
        cat = category(span)
        if cat and inside is None:
            totals[cat] += span["dur"]
        if span.get("kind") == "http" and span.get("target") == "x-oembed":
            counts["oembed_calls"] += 1
        if span.get("kind") == "db":
            counts["db_reads" if span["name"] == "rtdb.get" else "db_writes"] += 1
        if span.get("kind") == "http" and span.get("target") == "firebase-rtdb":
            counts["db_mb"] += span.get("bytes", 0) / 1e6
        for child in children[span["id"]]:
            visit(child, inside or cat)

    for child in children[root["id"]]:
        visit(child, None)
    other = root["dur"] - sum(totals.values())
    totals["Other Python (logging, parsing)"] += max(other, 0.0)
    return {"server_s": root["dur"], "categories": totals, "counts": counts, "steps": dict(steps)}


def load_session(session: Path) -> tuple[list[dict], list[dict]]:
    spans_by_run = defaultdict(list)
    for span in read_jsonl(session / "raw" / "spans.jsonl"):
        spans_by_run[span["run"]].append(span)
    runs = []
    for client in read_jsonl(session / "raw" / "client.jsonl"):
        runs.append({**client, **analyse_run(spans_by_run.get(client["run"], []))})
    startups = []
    for run, spans in spans_by_run.items():
        if run.startswith("startup-"):
            meta = next((s for s in spans if s.get("kind") == "meta"), {})
            parts = {s["name"]: s["dur"] for s in spans if s.get("kind") == "startup"}
            startups.append({**meta, **parts})
    return runs, startups


def seconds_label(value: float) -> str:
    """1 decimal below 10 s, whole seconds above; 2 decimals for tiny values."""
    if value < 0.1:
        return f"{value:.2f} s"
    return f"{value:.1f} s" if value < 10 else f"{value:.0f} s"


def fmt(value: float, digits: int = 1) -> str:
    return "–" if value != value else f"{value:.{digits}f}"


def ok_runs(runs: list[dict], label: str, scenario: str) -> list[dict]:
    return [
        r
        for r in runs
        if r["label"] == label
        and r["scenario"] == scenario
        and r.get("status") == 200
        and "server_s" in r
    ]


def write_runs_csv(runs: list[dict], path: Path) -> None:
    fields = [
        "run",
        "label",
        "scenario",
        "post",
        "rep",
        "db_rows",
        "status",
        "client_s",
        "server_s",
    ]
    fields += list(CATEGORY_ORDER) + [
        "oembed_calls",
        "db_reads",
        "db_writes",
        "db_mb",
        "ai_index",
        "trust_index",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for r in runs:
            row = {**r, **r.get("categories", {}), **r.get("counts", {})}
            writer.writerow(
                {k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items()}
            )


def summary_markdown(runs: list[dict], startups: list[dict], env: dict, posts: list[dict]) -> str:
    lines = ["# QTrust baseline timing", ""]
    if env:
        packages = env.get("packages", {})
        lines += [
            f"Machine: {env.get('os', '?')}, {env.get('cpu', '?')}, "
            f"{env.get('ram_gb', '?')} GB RAM. Python {env.get('python', '?')}, "
            f"TensorFlow {packages.get('tensorflow', '?')}, "
            f"PennyLane {packages.get('pennylane', '?')}. "
            f"Database region: {env.get('rtdb_region', '?')}. "
            f"Run started {env.get('started_at', '?')}.",
            "",
        ]
    if posts:
        bad = [p["url"] for p in posts if p.get("readable") != "True"]
        lines += [
            f"Posts: {len(posts) - len(bad)} of {len(posts)} readable through X's oEmbed endpoint.",
            "",
        ]

    main_rows = [r for r in runs if r["label"] == "main"]
    lines += [
        "## Time per request (main batch)",
        "",
        "| Scenario | n | Median (s) | IQR (s) | p95 (s) |",
    ]
    lines += ["|---|---|---|---|---|"]
    for scenario in ("cold", "warm", "vote"):
        stats = benchlib.summarize([r["client_s"] for r in ok_runs(main_rows, "main", scenario)])
        if stats["n"]:
            lines.append(
                f"| {scenario} | {stats['n']} | {fmt(stats['median'])} | "
                f"{fmt(stats['p25'])}–{fmt(stats['p75'])} | {fmt(stats['p95'])} |"
            )
    failed = [r for r in runs if r.get("status") != 200 or r.get("details_missing")]
    if failed:
        by_label: dict[str, int] = defaultdict(int)
        for r in failed:
            by_label[r["label"]] += 1
        where = ", ".join(f"{label} {n}" for label, n in sorted(by_label.items()))
        lines += ["", f"Failed requests, or 'Tweet details missing' ({where}): see runs.csv."]

    cold = ok_runs(runs, "main", "cold")
    if cold:
        total = benchlib.percentile([r["server_s"] for r in cold], 50)
        lines += ["", "## Where a cold check spends its time", ""]
        lines += [f"Median of {len(cold)} cold checks; server time {fmt(total)} s.", ""]
        lines += ["| Part | Median (s) | Share of server time |", "|---|---|---|"]
        for cat in CATEGORY_ORDER:
            value = benchlib.percentile([r["categories"][cat] for r in cold], 50)
            lines.append(f"| {cat} | {fmt(value)} | {fmt(100 * value / total, 0)}% |")

    lines += ["", "## Calls per request (main batch, medians)", ""]
    lines += [
        "| Scenario | oEmbed calls | Database reads | Database writes | Database MB |",
        "|---|---|---|---|---|",
    ]
    for scenario in ("cold", "warm", "vote"):
        rows = ok_runs(runs, "main", scenario)
        if rows:
            med = {
                k: benchlib.percentile([r["counts"][k] for r in rows], 50)
                for k in rows[0]["counts"]
            }
            lines.append(
                f"| {scenario} | {fmt(med['oembed_calls'], 0)} | {fmt(med['db_reads'], 0)} | "
                f"{fmt(med['db_writes'], 0)} | {fmt(med['db_mb'], 1)} |"
            )

    sweep = sorted(
        {r["label"] for r in runs if r["label"].startswith("db")}, key=lambda s: int(s[2:])
    )
    if sweep:
        lines += ["", "## Cold check against stored tweets", ""]
        lines += [
            "| Stored tweets | n | Median (s) | Database reads | Database MB |",
            "|---|---|---|---|---|",
        ]
        for label in sweep:
            rows = ok_runs(runs, label, "cold")
            if rows:
                lines.append(
                    f"| {rows[0]['db_rows']} | {len(rows)} | "
                    f"{fmt(benchlib.percentile([r['client_s'] for r in rows], 50))} | "
                    f"{fmt(benchlib.percentile([r['counts']['db_reads'] for r in rows], 50), 0)} | "
                    f"{fmt(benchlib.percentile([r['counts']['db_mb'] for r in rows], 50), 1)} |"
                )

    if startups:

        def median_of(key: str) -> float:
            return benchlib.percentile([s.get(key) or 0 for s in startups], 50)

        lines += ["", "## Backend start-up", ""]
        lines += [
            "| n | Median to ready (s) | Import QTrust (s) | Load model (s) | Peak memory (MB) |"
        ]
        lines += ["|---|---|---|---|---|"]
        lines.append(
            f"| {len(startups)} | {fmt(median_of('process_seconds'))} | "
            f"{fmt(median_of('startup.import_qtrust'))} | {fmt(median_of('startup.load_model'))} | "
            f"{fmt(median_of('peak_rss_mb'), 0)} |"
        )
    lines += [
        "",
        "Reference: the single run in the QTrust Baseline Reproduction Log (11 Oct 2026) "
        "took 52.6 s for a new tweet, of which 2.3 s was model prediction.",
        "",
    ]
    return "\n".join(lines)


def plot_breakdown(cold: list[dict], path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    medians = {
        c: benchlib.percentile([r["categories"][c] for r in cold], 50) for c in CATEGORY_ORDER
    }
    items = sorted(medians.items(), key=lambda kv: kv[1])
    total = benchlib.percentile([r["server_s"] for r in cold], 50)
    fig, ax = plt.subplots(figsize=(7.2, 3.9), dpi=200)
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    colors = [ACCENT if name == "Model prediction" else NEUTRAL_BAR for name, _ in items]
    bars = ax.barh([n for n, _ in items], [v for _, v in items], height=0.55, color=colors)
    for bar, (_, value) in zip(bars, items, strict=True):
        ax.text(
            bar.get_width() + total * 0.01,
            bar.get_y() + bar.get_height() / 2,
            seconds_label(value),
            va="center",
            ha="left",
            fontsize=8,
            color=INK_2,
        )
    ax.set_xlim(0, max(v for _, v in items) * 1.18 or 1)
    ax.set_xlabel("Seconds (median)", color=MUTED, fontsize=8)
    ax.tick_params(colors=INK_2, labelsize=8, length=0)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(BASELINE)
    fig.suptitle(
        "Where a cold QTrust check spends its time", x=0.02, ha="left", fontsize=11, color=INK
    )
    ax.set_title(
        f"Median of {len(cold)} cold checks; total server time {total:.1f} s",
        loc="left",
        fontsize=8,
        color=INK_2,
    )
    fig.tight_layout()
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)


def plot_sweep(runs: list[dict], path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    points = []
    for label in {r["label"] for r in runs if r["label"].startswith("db")}:
        rows = ok_runs(runs, label, "cold")
        if rows:
            values = [r["client_s"] for r in rows]
            points.append(
                (
                    rows[0]["db_rows"],
                    benchlib.percentile(values, 50),
                    benchlib.percentile(values, 25),
                    benchlib.percentile(values, 75),
                )
            )
    if len(points) < 2:
        return
    points.sort()
    xs, med, low, high = zip(*points, strict=True)
    fig, ax = plt.subplots(figsize=(7.2, 3.9), dpi=200)
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    ax.plot(xs, med, color=ACCENT, linewidth=2, marker="o", markersize=6, zorder=3)
    ax.vlines(xs, low, high, color=ACCENT, linewidth=1.2, zorder=2)
    for x, y in zip(xs, med, strict=True):
        ax.annotate(
            seconds_label(y) + (" (QTrust's table size)" if x == 191 else ""),
            (x, y),
            textcoords="offset points",
            xytext=(6, 6),
            fontsize=8,
            color=INK_2,
        )
    ax.set_xlabel("Tweets stored in the database", color=MUTED, fontsize=8)
    ax.set_ylabel("Cold check (s)", color=MUTED, fontsize=8)
    ax.set_ylim(0, max(high) * 1.15)
    ax.tick_params(colors=INK_2, labelsize=8, length=0)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(BASELINE)
    fig.suptitle(
        "A cold check slows down as the tweet table grows",
        x=0.02,
        ha="left",
        fontsize=11,
        color=INK,
    )
    ax.set_title(
        "Median and interquartile range per table size", loc="left", fontsize=8, color=INK_2
    )
    fig.tight_layout()
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description="Summarise a benchmark session.")
    parser.add_argument("--session", required=True)
    args = parser.parse_args()
    session = Path(args.session).resolve()

    runs, startups = load_session(session)
    if not runs:
        raise benchlib.BenchError(f"No timed requests found in {session / 'raw'}.")
    env_path = session / "environment.json"
    env = json.loads(env_path.read_text(encoding="utf-8")) if env_path.is_file() else {}
    posts_path = session / "posts_checked.csv"
    posts = list(csv.DictReader(posts_path.open(encoding="utf-8"))) if posts_path.is_file() else []

    write_runs_csv(runs, session / "runs.csv")
    (session / "summary.md").write_text(
        summary_markdown(runs, startups, env, posts), encoding="utf-8"
    )
    cold = ok_runs(runs, "main", "cold")
    if cold:
        plot_breakdown(cold, session / "cold_breakdown.png")
    plot_sweep(runs, session / "db_size_sweep.png")
    print(f"Wrote summary.md, runs.csv and charts to {session}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except benchlib.BenchError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
