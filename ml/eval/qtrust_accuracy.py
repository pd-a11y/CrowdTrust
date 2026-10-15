"""Reproduce QTrust's reported accuracy on its own random test split (baseline step A1).

Rebuilds QTrust's data pipeline and split exactly as its code does (preprocess.py: same CSV,
same cleaning, Tokenizer(num_words=5000), length 150, train_test_split(test_size=0.2,
random_state=42)) and scores the saved .h5 models on the test rows. QTrust's code is
imported, not copied, and not changed. No database is used.

Outputs:
  ml/eval/results/qtrust-random-split-<date>/   summary.md, summary.json, reliability charts;
                                                per-row predictions in raw/ (ignored by Git)
  ml/splits/truthseeker-qtrust-random/          the test rows as CSV row numbers, and metadata

Usage (QTrust's Python 3.12 environment, from the repository root):
    python -B ml/eval/qtrust_accuracy.py --limit 500     # quick check on 500 test rows
    python -B ml/eval/qtrust_accuracy.py                 # the deployed model, all test rows
    python -B ml/eval/qtrust_accuracy.py --models all    # all four saved models
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
import time
import types
from importlib import metadata
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEFAULT_QTRUST = REPO / "baseline" / "qtrust" / "extension"
CSV_NAME = "Truth_Seeker_DS_With_TimeStamps.csv"
SPLIT_DIR = REPO / "ml" / "splits" / "truthseeker-qtrust-random"
MODELS = {  # 4i4o is the model QTrust serves (configuration.model_variation)
    "4i4o": "quantum_4_input_4_output_model",
    "4i1o": "quantum_4_input_1_output_model",
    "8i1o": "quantum_8_input_1_output_model",
    "8i8o": "quantum_8_input_8_output_model",
}

# Chart tokens (light surface), from the team's data-viz palette.
INK, INK_2, MUTED = "#0b0b0b", "#52514e", "#898781"
SURFACE, GRID, BASELINE, ACCENT = "#fcfcfb", "#e1e0d9", "#c3c2b7", "#2a78d6"


def import_qtrust(folder: Path):
    """Import QTrust's preprocess and quantum_model modules without touching Firebase."""
    sys.path.insert(0, str(folder))
    # quantum_model imports firebase_tweet_db, which connects to Firebase when imported.
    # Nothing is written back here, so a stand-in module is enough.
    stub = types.ModuleType("firebase_tweet_db")
    stub.update_ai_index_by_url = lambda *args, **kwargs: None
    sys.modules["firebase_tweet_db"] = stub
    import preprocess
    import quantum_model

    return preprocess, quantum_model


def load_rows(preprocess, csv_path: Path):
    """QTrust's init_dataset_texts_and_labels, step by step, keeping the CSV row numbers."""
    import pandas as pd

    raw = pd.read_csv(csv_path)
    data = raw[["tweet", "target", "timestamp"]].copy()
    data["target"] = data["target"].apply(lambda x: 1 if x else 0)
    data = data.rename(columns={"target": "label", "tweet": "text"})
    data = preprocess.apply_clean(data)
    return raw, data.dropna()


def package_version(name: str) -> str | None:
    """Installed version of a package. On Windows TensorFlow may be installed as
    tensorflow-intel, and on some machines as tensorflow-cpu."""
    for candidate in (name, f"{name}-intel", f"{name}-cpu"):
        try:
            return metadata.version(candidate)
        except metadata.PackageNotFoundError:
            continue
    return None


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def score(y, p, bins: int = 10) -> dict:
    """Discrimination and calibration metrics. The positive class is 1 (claim rated TRUE)."""
    import numpy as np
    from sklearn import metrics as m

    pred = (p >= 0.5).astype(int)
    edges = np.linspace(0.0, 1.0, bins + 1)
    which = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    table, ece = [], 0.0
    for b in range(bins):
        mask = which == b
        if mask.any():
            mean_pred, frac_true, n = float(p[mask].mean()), float(y[mask].mean()), int(mask.sum())
            ece += n / len(p) * abs(frac_true - mean_pred)
            table.append(
                {
                    "low": float(edges[b]),
                    "high": float(edges[b + 1]),
                    "n": n,
                    "mean_pred": mean_pred,
                    "frac_true": frac_true,
                }
            )
    tn, fp, fn, tp = (int(v) for v in m.confusion_matrix(y, pred, labels=[0, 1]).ravel())
    both = len(set(y.tolist())) > 1
    return {
        "n": int(len(y)),
        "accuracy": float(m.accuracy_score(y, pred)),
        "precision": float(m.precision_score(y, pred, zero_division=0)),
        "recall": float(m.recall_score(y, pred, zero_division=0)),
        "f1": float(m.f1_score(y, pred, zero_division=0)),
        "auc_roc": float(m.roc_auc_score(y, p)) if both else None,
        "brier": float(m.brier_score_loss(y, p)),
        "log_loss": float(m.log_loss(y, np.clip(p, 1e-7, 1 - 1e-7), labels=[0, 1])),
        "ece_10_bins": float(ece),
        "confusion": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
        "reliability": table,
    }


def plot_reliability(name: str, result: dict, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    table = result["reliability"]
    fig, (top, bottom) = plt.subplots(
        2, 1, figsize=(6.4, 5.2), dpi=200, sharex=True, gridspec_kw={"height_ratios": [3, 1]}
    )
    fig.patch.set_facecolor(SURFACE)
    for ax in (top, bottom):
        ax.set_facecolor(SURFACE)
        ax.tick_params(colors=INK_2, labelsize=8, length=0)
        ax.grid(axis="y", color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color(BASELINE)
    top.plot([0, 1], [0, 1], color=BASELINE, linewidth=1)
    top.text(0.98, 0.93, "perfect calibration", ha="right", fontsize=7, color=MUTED, rotation=0)
    top.plot(
        [r["mean_pred"] for r in table],
        [r["frac_true"] for r in table],
        color=ACCENT,
        linewidth=2,
        marker="o",
        markersize=5,
    )
    top.set_ylabel("Share of rows that are TRUE", color=MUTED, fontsize=8)
    top.set_xlim(0, 1)
    top.set_ylim(0, 1)
    centers = [(r["low"] + r["high"]) / 2 for r in table]
    bottom.bar(centers, [r["n"] for r in table], width=0.08, color=BASELINE)
    bottom.set_ylabel("Rows", color=MUTED, fontsize=8)
    bottom.set_xlabel("Predicted probability of TRUE", color=MUTED, fontsize=8)
    fig.suptitle(
        f"QTrust {name}: reliability on its random test split",
        x=0.02,
        ha="left",
        fontsize=11,
        color=INK,
    )
    top.set_title(
        f"ECE {result['ece_10_bins']:.3f}, Brier {result['brier']:.3f}, "
        f"accuracy {result['accuracy']:.4f} (n = {result['n']:,})",
        loc="left",
        fontsize=8,
        color=INK_2,
    )
    fig.tight_layout()
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)


def write_markdown(summary: dict, path: Path) -> None:
    checks = summary["checks"]
    lines = [
        "# QTrust accuracy on its own random test split",
        "",
        f"Run {summary['created']}. "
        f"Test rows evaluated: {summary['n_eval']:,} of {summary['n_test']:,}"
        + (" (quick check, --limit)" if summary["limited"] else "")
        + ".",
        "",
        "| Model | Accuracy | F1 | AUC-ROC | Brier | ECE (10 bins) | Seconds |",
        "|---|---|---|---|---|---|---|",
    ]
    for key, r in summary["models"].items():
        auc = "–" if r["auc_roc"] is None else f"{r['auc_roc']:.4f}"
        lines.append(
            f"| {key} | {r['accuracy']:.4f} | {r['f1']:.4f} | {auc} | {r['brier']:.4f} | "
            f"{r['ece_10_bins']:.4f} | {r['seconds']:.0f} |"
        )
    lines += [
        "",
        "The QTrust report gives 98.28% for its best configuration. The model served by the "
        "extension is 4i4o.",
        "",
        "## Checks",
        "",
        f"- Rows rebuilt the same way as QTrust's own function: {checks['same_rows_as_qtrust']}",
        "- Split rebuilt the same way as QTrust's train_test_split call: "
        f"{checks['same_split_as_qtrust']}",
        f"- Vocabulary equal to the saved tokenizer.json: {checks['same_vocabulary_as_saved']}",
    ]
    if summary.get("claim_overlap") is not None:
        lines.append(
            "- Test rows whose claim also appears in training: "
            f"{100 * summary['claim_overlap']:.1f}% ({summary['n_claims']} claims in the dataset). "
            "A high share means this split measures recognition of known claims, "
            "not judgement of new ones."
        )
    for key, r in summary["models"].items():
        if "accuracy_disagree_rows" in r:
            lines.append(
                f"- {key}: accuracy on the {r['n_disagree_rows']} test rows whose tweet disagrees "
                f"with its claim: {r['accuracy_disagree_rows']:.4f}"
            )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Reproduce QTrust's accuracy on its random split.")
    parser.add_argument("--qtrust-dir", default=str(DEFAULT_QTRUST))
    parser.add_argument(
        "--models", default="4i4o", help="comma list of 4i4o,4i1o,8i1o,8i8o, or all"
    )
    parser.add_argument("--limit", type=int, default=0, help="evaluate only the first N test rows")
    parser.add_argument("--batch-size", type=int, default=256)
    args = parser.parse_args()

    folder = Path(args.qtrust_dir).resolve()
    keys = list(MODELS) if args.models == "all" else [k.strip() for k in args.models.split(",")]
    needed = [CSV_NAME] + [f"{MODELS[k]}.h5" for k in keys]
    missing = [name for name in needed if not (folder / name).is_file()]
    if missing:
        print(
            f"ERROR: missing in {folder}: {', '.join(missing)}. "
            "Copy them from the original QTrust folder.",
            file=sys.stderr,
        )
        return 2

    started = time.perf_counter()
    preprocess, quantum_model = import_qtrust(folder)
    import numpy as np
    from sklearn.model_selection import train_test_split

    csv_path = folder / CSV_NAME
    print("Rebuilding QTrust's dataset (cleaning about 134,000 tweets)...", flush=True)
    raw, data = load_rows(preprocess, csv_path)
    texts, labels, rows = data["text"].values, data["label"].values, data.index.to_numpy()
    qtrust_texts, qtrust_labels = preprocess.init_dataset_texts_and_labels(str(csv_path))
    same_rows = bool(np.array_equal(texts, qtrust_texts) and np.array_equal(labels, qtrust_labels))

    X, tokenizer = preprocess.tokenize_and_pad(texts, 5000, 150)
    same_vocab = None
    if (folder / "tokenizer.json").is_file():
        from tensorflow.keras.preprocessing.text import tokenizer_from_json

        saved = tokenizer_from_json((folder / "tokenizer.json").read_text(encoding="utf-8"))
        same_vocab = saved.word_index == tokenizer.word_index

    idx_train, idx_test = train_test_split(np.arange(len(X)), test_size=0.2, random_state=42)
    _, x_test_q, _, y_test_q = train_test_split(X, labels, test_size=0.2, random_state=42)
    same_split = bool(
        np.array_equal(x_test_q, X[idx_test]) and np.array_equal(y_test_q, labels[idx_test])
    )
    eval_idx = idx_test[: args.limit] if args.limit else idx_test
    x_eval, y_eval = X[eval_idx], labels[eval_idx]

    claim_overlap = n_claims = None
    if "statement" in raw.columns:
        statements = raw.loc[rows, "statement"].reset_index(drop=True)
        claim_overlap = float(
            statements.iloc[eval_idx].isin(set(statements.iloc[idx_train])).mean()
        )
        n_claims = int(statements.nunique())
    disagree = None
    if "3_label_majority_answer" in raw.columns:
        answers = raw.loc[rows, "3_label_majority_answer"].reset_index(drop=True)
        disagree = answers.iloc[eval_idx].eq("Disagree").to_numpy()

    out = REPO / "ml" / "eval" / "results" / f"qtrust-random-split-{dt.date.today():%Y%m%d}"
    (out / "raw").mkdir(parents=True, exist_ok=True)
    results = {}
    for key in keys:
        print(f"Scoring {len(x_eval):,} test rows with {MODELS[key]}.h5 ...", flush=True)
        start = time.perf_counter()
        model = quantum_model.load_model(
            str(folder / f"{MODELS[key]}.h5"),
            custom_objects={"QuantumLayer": quantum_model.QuantumLayer},
        )
        output = model.predict(x_eval, batch_size=args.batch_size, verbose=0)
        probs = np.asarray(output[0] if isinstance(output, list | tuple) else output).reshape(
            len(x_eval), -1
        )[:, 0]
        result = score(y_eval, probs)
        result["seconds"] = time.perf_counter() - start
        if disagree is not None and disagree.any():
            result["n_disagree_rows"] = int(disagree.sum())
            result["accuracy_disagree_rows"] = float(
                ((probs >= 0.5).astype(int) == y_eval)[disagree].mean()
            )
        results[key] = result
        np.savetxt(
            out / "raw" / f"predictions_{key}.csv",
            np.column_stack([rows[eval_idx], y_eval, probs]),
            delimiter=",",
            header="csv_row,label,prob_true",
            comments="",
            fmt=["%d", "%d", "%.6f"],
        )
        plot_reliability(key, result, out / f"reliability_{key}.png")
        print(
            f"  accuracy {result['accuracy']:.4f}, AUC {result['auc_roc']}, "
            f"Brier {result['brier']:.4f}, "
            f"{result['seconds']:.0f} s",
            flush=True,
        )

    summary = {
        "created": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "limited": bool(args.limit),
        "n_rows_after_cleaning": int(len(X)),
        "n_test": int(len(idx_test)),
        "n_eval": int(len(eval_idx)),
        "checks": {
            "same_rows_as_qtrust": same_rows,
            "same_split_as_qtrust": same_split,
            "same_vocabulary_as_saved": same_vocab,
        },
        "claim_overlap": claim_overlap,
        "n_claims": n_claims,
        "csv_sha256": sha256(csv_path),
        "model_sha256": {k: sha256(folder / f"{MODELS[k]}.h5") for k in keys},
        "versions": {
            p: package_version(p)
            for p in ("tensorflow", "keras", "pennylane", "scikit-learn", "numpy", "pandas")
        },
        "seconds_total": time.perf_counter() - started,
        "models": results,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    write_markdown(summary, out / "summary.md")

    if not args.limit:
        SPLIT_DIR.mkdir(parents=True, exist_ok=True)
        (SPLIT_DIR / "test_rows.txt").write_text(
            "\n".join(str(r) for r in rows[idx_test]) + "\n", encoding="utf-8"
        )
        meta = {
            "source": CSV_NAME,
            "csv_sha256": summary["csv_sha256"],
            "rows_after_cleaning": int(len(X)),
            "n_train": int(len(idx_train)),
            "n_test": int(len(idx_test)),
            "test_size": 0.2,
            "random_state": 42,
            "row_numbering": "0-based data rows of the CSV, header excluded",
            "versions": summary["versions"],
        }
        (SPLIT_DIR / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"Done in {summary['seconds_total']:.0f} s. Results in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
