"""Export the lowest-validation-loss hybrid run as an immutable QTrust release.

Example (from the repository root, in the scorer environment):
    python ml/scripts/export_qtrust_release.py --run-dir <training-output> \
        --version qtrust-2026.12

The script writes only data files (weights, tokenizer JSON and config JSON), never a full model,
pickle or joblib. It also writes the selected run's calibrated test evaluation and reliability
diagram for the later release PR.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _ece(y: np.ndarray, p: np.ndarray, bins: int = 10) -> tuple[float, list[dict]]:
    edges = np.linspace(0.0, 1.0, bins + 1)
    records = []
    ece = 0.0
    for i in range(bins):
        mask = (p >= edges[i]) & (p < edges[i + 1] if i < bins - 1 else p <= edges[i + 1])
        count = int(mask.sum())
        if count == 0:
            records.append({"bin": i, "count": 0, "mean_confidence": None, "accuracy": None})
            continue
        confidence = float(p[mask].mean())
        accuracy = float(y[mask].mean())
        ece += count / len(y) * abs(confidence - accuracy)
        records.append(
            {
                "bin": i,
                "count": count,
                "mean_confidence": confidence,
                "accuracy": accuracy,
            }
        )
    return float(ece), records


def _write_reliability_svg(path: Path, bins: list[dict]) -> None:
    width, height, left, top, side = 640, 480, 64, 32, 360
    bottom = top + side
    plot_right = left + side
    bars = []
    for row in bins:
        if not row["count"]:
            continue
        i = row["bin"]
        x = left + i * side / 10 + 5
        bw = side / 10 - 10
        conf_h = row["mean_confidence"] * side
        acc_h = row["accuracy"] * side
        bars.append(
            f'<rect x="{x:.1f}" y="{bottom - conf_h:.1f}" '
            f'width="{bw:.1f}" height="{conf_h:.1f}" fill="#9bb8d3"/>'
            f'<rect x="{x + bw * 0.25:.1f}" y="{bottom - acc_h:.1f}" '
            f'width="{bw * 0.5:.1f}" height="{acc_h:.1f}" fill="#d77a37"/>'
        )
    ticks = []
    for i in range(6):
        y = bottom - i * side / 5
        x = left + i * side / 5
        value = i / 5
        ticks.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{plot_right}" y2="{y:.1f}" stroke="#ddd"/>'
        )
        ticks.append(f'<text x="{left - 12}" y="{y + 4:.1f}" text-anchor="end">{value:.1f}</text>')
        ticks.append(f'<text x="{x:.1f}" y="{bottom + 22}" text-anchor="middle">{value:.1f}</text>')
    svg = "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
            f'height="{height}" viewBox="0 0 {width} {height}">',
            "<style>text{font:13px sans-serif;fill:#222} "
            ".title{font-size:18px;font-weight:bold}</style>",
            f'<text class="title" x="{width / 2}" y="22" '
            'text-anchor="middle">TruthSeeker calibrated reliability (seed 2)</text>',
            *ticks,
            f'<line x1="{left}" y1="{bottom}" x2="{plot_right}" '
            f'y2="{top}" stroke="#555" stroke-dasharray="5 5"/>',
            f'<line x1="{left}" y1="{bottom}" x2="{plot_right}" y2="{bottom}" stroke="#222"/>',
            f'<line x1="{left}" y1="{bottom}" x2="{left}" y2="{top}" stroke="#222"/>',
            *bars,
            f'<text x="{left + side / 2}" y="{height - 30}" '
            'text-anchor="middle">Mean predicted probability</text>',
            f'<text transform="translate(18 {top + side / 2}) rotate(-90)" '
            'text-anchor="middle">Observed positive rate</text>',
            f'<rect x="{plot_right + 28}" y="{top + 80}" width="14" '
            f'height="14" fill="#9bb8d3"/><text x="{plot_right + 48}" '
            f'y="{top + 92}">Confidence</text>',
            f'<rect x="{plot_right + 28}" y="{top + 106}" width="14" '
            f'height="14" fill="#d77a37"/><text x="{plot_right + 48}" '
            f'y="{top + 118}">Accuracy</text>',
            "</svg>",
        ]
    )
    path.write_text(svg, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-dir",
        type=Path,
        required=True,
        help="folder containing runs.json, raw/ and candidate_models/",
    )
    parser.add_argument("--version", required=True, help="release version, e.g. qtrust-2026.12")
    parser.add_argument("--output-dir", type=Path, help="default: ml/artifacts/<version>")
    parser.add_argument("--eval-dir", type=Path, help="default: ml/eval/results/<version>")
    args = parser.parse_args(argv)

    if (
        not args.version
        or len(args.version) > 63
        or any(
            c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-"
            for c in args.version
        )
    ):
        parser.error("version must be at most 63 letters, digits, dots, underscores or hyphens")
    run_dir = args.run_dir.resolve()
    output_dir = (args.output_dir or ROOT / "ml" / "artifacts" / args.version).resolve()
    eval_dir = (args.eval_dir or ROOT / "ml" / "eval" / "results" / args.version).resolve()
    runs = json.loads((run_dir / "runs.json").read_text(encoding="utf-8"))
    candidates = [r for r in runs if r.get("variant") == "hybrid"]
    if not candidates:
        raise SystemExit("runs.json contains no hybrid runs")
    selected = min(candidates, key=lambda r: min(r["val_loss"]))
    seed = int(selected["seed"])
    candidate_dir = run_dir / "candidate_models" / f"hybrid-seed-{seed}"
    candidate_config = json.loads((candidate_dir / "config.json").read_text(encoding="utf-8"))
    temperature = float(candidate_config["calibration"]["temperature"])
    if not math.isclose(temperature, float(selected["calibration_temperature"]), rel_tol=1e-9):
        raise SystemExit("selected run and candidate model calibration temperatures do not match")

    # Rebuild exactly the grouped validation/test inputs used during training. C0 is anchored at
    # the mean calibrated validation content score, so a neutral source and that reference content
    # value produce M=50 by construction. Test labels are not used to choose C0.
    from ml.scripts.retrain_claim_grouped import import_ml_components, load_data, prepare

    clean, _ = import_ml_components(need_quantum=True)
    texts, labels, claims, rows, is_test = load_data(clean)
    data = prepare(
        argparse.Namespace(limit_train=0, limit_test=0), texts, labels, claims, rows, is_test
    )
    import tensorflow as tf
    from tensorflow.keras.preprocessing.text import tokenizer_from_json

    from ml.quantum import QuantumLayer
    from ml.scorer import QTrustScorer

    saved_tokenizer = tokenizer_from_json(
        (candidate_dir / "tokenizer.json").read_text(encoding="utf-8")
    )
    if saved_tokenizer.word_index != data["tokenizer"].word_index:
        raise SystemExit("saved tokenizer differs from the training split tokenizer")
    model = QTrustScorer.__new__(QTrustScorer)
    model.sequence_length = int(candidate_config["sequence_length"])
    model.vocabulary_size = int(candidate_config["vocabulary_size"])
    model.embedding_dimension = int(candidate_config["embedding_dimension"])
    model.model = model._build_model(tf, QuantumLayer)
    model.model.load_weights(str(candidate_dir / "model.weights.h5"))

    def predict_content(x: np.ndarray) -> np.ndarray:
        raw = model.model.predict(x, batch_size=256, verbose=0)[:, 0].astype(np.float64)
        raw = np.clip(raw, 1e-7, 1.0 - 1e-7)
        logits = np.log(raw / (1.0 - raw)) / temperature
        return 1.0 / (1.0 + np.exp(-logits))

    validation_probabilities = predict_content(data["x_va"])
    c0 = float(100.0 * np.mean(validation_probabilities))
    test_probabilities = predict_content(data["x_te"])
    expected = np.load(run_dir / "raw" / f"probs_hybrid_seed{seed}.npy")
    if expected.shape != test_probabilities.shape or not np.allclose(
        expected, test_probabilities, atol=2e-5, rtol=2e-5
    ):
        raise SystemExit(
            "exported weights do not reproduce the selected run's calibrated test predictions"
        )

    from sklearn.metrics import accuracy_score, brier_score_loss, f1_score, roc_auc_score

    y = np.asarray(data["y_te"], dtype=np.int32)
    ece, bins = _ece(y, test_probabilities)
    metrics = {
        "accuracy": float(accuracy_score(y, test_probabilities >= 0.5)),
        "f1": float(f1_score(y, test_probabilities >= 0.5, zero_division=0)),
        "auc_roc": float(roc_auc_score(y, test_probabilities)),
        "brier": float(brier_score_loss(y, test_probabilities)),
        "ece_10_bins": ece,
    }
    config = {
        "variant": "hybrid",
        "seed": seed,
        "best_epoch": int(selected["best_epoch"]),
        "best_validation_loss": float(min(selected["val_loss"])),
        "sequence_length": int(candidate_config["sequence_length"]),
        "vocabulary_size": int(candidate_config["vocabulary_size"]),
        "embedding_dimension": int(candidate_config["embedding_dimension"]),
        "calibration": {"method": "temperature_scaling", "temperature": temperature},
        "combining": {
            "source_weight": 0.4,
            "content_weight": 0.6,
            # Two neutral pseudo-observations temper sparse author reputations.
            "source_prior_strength": 2.0,
        },
        "reference_content_score": c0,
        "label_rule": candidate_config["label_rule"],
    }

    if output_dir.exists() and any(output_dir.iterdir()):
        raise SystemExit(f"refusing to overwrite non-empty release folder: {output_dir}")
    if eval_dir.exists() and any(eval_dir.iterdir()):
        raise SystemExit(f"refusing to overwrite non-empty evaluation folder: {eval_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(candidate_dir / "model.weights.h5", output_dir / "quantum_4i4o.weights.h5")
    shutil.copyfile(candidate_dir / "tokenizer.json", output_dir / "tokenizer.json")
    (output_dir / "config.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

    eval_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "version": args.version,
        "dataset": "TruthSeeker claim-grouped test split",
        "selected_seed": seed,
        "best_epoch": config["best_epoch"],
        "best_validation_loss": config["best_validation_loss"],
        "validation_claims": len(set(data["claims_va"])),
        "test_rows": len(y),
        "test_claims": len(set(claims[is_test])),
        "calibration": config["calibration"],
        "reference_content_score": c0,
        "metrics": metrics,
        "reliability_bins": bins,
    }
    (eval_dir / "evaluation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    _write_reliability_svg(eval_dir / "reliability.svg", bins)
    (eval_dir / "summary.md").write_text(
        "# QTrust release evaluation\n\n"
        f"- Version: `{args.version}`\n- Variant: hybrid\n- Selected seed: {seed}\n"
        f"- Best epoch: {config['best_epoch']}\n"
        f"- Best validation loss: {config['best_validation_loss']:.6f}\n"
        f"- Test: {len(y):,} rows, {len(set(claims[is_test])):,} claims\n"
        f"- Temperature: {temperature:.6f} (fit on validation data)\n"
        f"- Reference content score C0: {c0:.6f} (mean calibrated validation score)\n\n"
        "| Metric | Selected model on claim-grouped test set |\n|---|---:|\n"
        + "\n".join(f"| {name} | {value:.6f} |" for name, value in metrics.items())
        + "\n\nReliability diagram: [reliability.svg](reliability.svg)\n",
        encoding="utf-8",
    )
    print(f"Selected seed {seed}; best validation loss {config['best_validation_loss']:.6f}")
    print(
        f"C0={c0:.6f}; calibrated test accuracy={metrics['accuracy']:.6f}; "
        f"AUC={metrics['auc_roc']:.6f}"
    )
    print(f"Release files: {output_dir}")
    print(f"Evaluation files: {eval_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
