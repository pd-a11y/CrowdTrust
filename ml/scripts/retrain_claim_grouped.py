"""Retrain the QTrust content model on the claim-grouped TruthSeeker split (milestone 008).

Three models share every layer up to cnn_features (Embedding, Conv1D, max pooling, Dense 4):

  hybrid  : cnn_features -> QuantumLayer (QTrust's, 18 weights) -> Dense 1
  dense4  : cnn_features -> Dense 4 with tanh (20 weights, the same size) -> Dense 1
  none    : cnn_features -> Dense 1 (the quantum layer removed)

The question is whether the quantum layer adds enough to keep it. Each model is trained with
several seeds and scored on the claim-grouped test rows (ml/splits/truthseeker-claim-grouped).

Three leaks in QTrust's own pipeline are closed here:
  - the test rows are whole claims that never appear in training;
  - the validation set is 10% of the training claims, split by claim (Keras validation_split is
    not grouped, so its validation tweets share claims with the training tweets);
  - the tokenizer is fitted on training tweets only (QTrust fitted it on every tweet).

Every finished run is saved, so the script can be stopped and started again, and run in parts
(for example the classical variants first). The summary is rebuilt from all saved runs.

Usage (from the repository root):
    python ml/scripts/retrain_claim_grouped.py --variants none,dense4 --seeds 0,1,2
    python ml/scripts/retrain_claim_grouped.py --variants hybrid --seeds 0,1,2
    python ml/scripts/retrain_claim_grouped.py --limit-train 3000 --limit-test 1000 --epochs 1
        --seeds 0 --out %USERPROFILE%/scratch/smoke     # quick check, the numbers mean nothing
"""

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
EXT = REPO / "baseline" / "qtrust" / "extension"
CSV_PATH = EXT / "Truth_Seeker_DS_With_TimeStamps.csv"
TEST_ROWS = REPO / "ml" / "splits" / "truthseeker-claim-grouped" / "test_rows.txt"
VARIANTS = ("hybrid", "dense4", "none")
ROWS_AFTER_CLEANING = 134_194
PAIRS = (("hybrid", "none"), ("hybrid", "dense4"))


def check(condition, message):
    if not condition:
        raise SystemExit(f"CHECK FAILED: {message}")


def import_ml_components(need_quantum):
    """Use the shared ML text cleaning and quantum layer."""
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))

    from ml.text import clean_text

    layer = None
    if need_quantum:
        from ml.quantum import QuantumLayer

        layer = QuantumLayer
    return clean_text, layer


def load_data(clean_text):
    import pandas as pd

    raw = pd.read_csv(CSV_PATH, low_memory=False)
    kept = raw.loc[raw["timestamp"].notna()]
    check(
        len(kept) == ROWS_AFTER_CLEANING,
        f"expected {ROWS_AFTER_CLEANING} rows, got {len(kept)}",
    )
    test_ids = {int(r) for r in TEST_ROWS.read_text().split()}
    is_test = kept.index.isin(test_ids)
    check(
        int(is_test.sum()) == len(test_ids),
        "test_rows.txt has rows missing from the data",
    )
    texts = np.array([clean_text(t) for t in kept["tweet"]], dtype=object)

    # Stance-aware: keep the claim label for agreement; flip it for Disagree.
    labels = kept["target"].astype(int).to_numpy(copy=True)
    disagree = (
        kept["3_label_majority_answer"]
        .astype(str)
        .str.strip()
        .eq("Disagree")
        .to_numpy()
    )
    labels[disagree] = 1 - labels[disagree]

    claims = kept["statement"].astype(str).str.strip().to_numpy()
    return texts, labels, claims, kept.index.to_numpy(), is_test


def prepare(args, texts, labels, claims, rows, is_test):
    from sklearn.model_selection import GroupShuffleSplit
    from tensorflow.keras.preprocessing.sequence import pad_sequences
    from tensorflow.keras.preprocessing.text import Tokenizer

    rng = np.random.default_rng(0)
    train_all = np.flatnonzero(~is_test)
    test_idx = np.flatnonzero(is_test)

    if args.limit_train:
        train_all = np.sort(
            rng.choice(train_all, args.limit_train, replace=False)
        )
    if args.limit_test:
        test_idx = np.sort(
            rng.choice(test_idx, args.limit_test, replace=False)
        )

    splitter = GroupShuffleSplit(
        n_splits=1,
        test_size=0.1,
        random_state=0,
    )
    tr_pos, va_pos = next(
        splitter.split(train_all, groups=claims[train_all])
    )
    tr_idx, va_idx = train_all[tr_pos], train_all[va_pos]

    check(
        set(claims[tr_idx]).isdisjoint(claims[va_idx]),
        "a claim is in training and validation",
    )
    check(
        set(claims[tr_idx]).isdisjoint(claims[test_idx]),
        "a claim is in training and test",
    )
    check(
        set(claims[va_idx]).isdisjoint(claims[test_idx]),
        "a claim is in validation and test",
    )

    for name, idx in (
        ("train", tr_idx),
        ("validation", va_idx),
        ("test", test_idx),
    ):
        print(
            f"{name:<10} {len(idx):>7} rows, "
            f"{len(set(claims[idx])):>5} claims"
        )

    tokenizer = Tokenizer(num_words=5000)
    tokenizer.fit_on_texts(list(texts[tr_idx]))

    def encode(idx):
        sequences = tokenizer.texts_to_sequences(list(texts[idx]))
        return pad_sequences(sequences, maxlen=150)

    return {
        "x_tr": encode(tr_idx),
        "y_tr": labels[tr_idx].astype("float32"),
        "x_va": encode(va_idx),
        "y_va": labels[va_idx].astype("float32"),
        "claims_va": claims[va_idx],
        "x_te": encode(test_idx),
        "y_te": labels[test_idx],
        "claims_te": claims[test_idx],
        "rows_te": rows[test_idx],
        "tokenizer": tokenizer,
        "sequence_length": 150,
        "vocabulary_size": 5000,
    }


def build(variant, quantum_layer):
    from tensorflow.keras.layers import (
        Conv1D,
        Dense,
        Embedding,
        GlobalMaxPooling1D,
        Input,
    )
    from tensorflow.keras.models import Model

    inputs = Input(shape=(150,))
    x = Embedding(5000, 100)(inputs)
    x = Conv1D(256, 5, activation="linear")(x)
    x = GlobalMaxPooling1D()(x)
    x = Dense(4, activation="linear", name="cnn_features")(x)

    if variant == "hybrid":
        x = quantum_layer(name="quantum_layer_output")(x)
    elif variant == "dense4":
        x = Dense(4, activation="tanh", name="classical_layer")(x)

    outputs = Dense(1, activation="sigmoid", name="class_pred")(x)
    return Model(inputs, outputs)


def fit_temperature(y_true, probabilities):
    """Fit temperature scaling on validation data only."""
    y = np.asarray(y_true, dtype=np.float64)
    p = np.clip(
        np.asarray(probabilities, dtype=np.float64),
        1e-7,
        1.0 - 1e-7,
    )
    logits = np.log(p / (1.0 - p))

    def binary_cross_entropy(log_temperature):
        temperature = np.exp(log_temperature)
        scaled = logits / temperature
        losses = (
            np.maximum(scaled, 0.0)
            - scaled * y
            + np.log1p(np.exp(-np.abs(scaled)))
        )
        return float(np.mean(losses))

    # Search for the temperature using validation data only.
    left, right = -4.0, 4.0
    ratio = (np.sqrt(5.0) - 1.0) / 2.0
    c = right - ratio * (right - left)
    d = left + ratio * (right - left)
    fc = binary_cross_entropy(c)
    fd = binary_cross_entropy(d)

    for _ in range(100):
        if fc <= fd:
            right, d, fd = d, c, fc
            c = right - ratio * (right - left)
            fc = binary_cross_entropy(c)
        else:
            left, c, fc = c, d, fd
            d = left + ratio * (right - left)
            fd = binary_cross_entropy(d)

    return float(np.exp((left + right) / 2.0))


def apply_temperature(probabilities, temperature):
    """Apply the fitted temperature to sigmoid probabilities."""
    p = np.clip(
        np.asarray(probabilities, dtype=np.float64),
        1e-7,
        1.0 - 1e-7,
    )
    logits = np.log(p / (1.0 - p))
    scaled = logits / temperature
    return 1.0 / (1.0 + np.exp(-scaled))


def train_one(variant, seed, data, args, quantum_layer, score):
    import tensorflow as tf
    from tensorflow.keras.callbacks import EarlyStopping

    tf.keras.utils.set_random_seed(seed)
    model = build(variant, quantum_layer)
    model.compile(
        optimizer="adam",
        loss="binary_crossentropy",
        metrics=["accuracy"],
    )

    before = None
    if variant == "hybrid":
        before = np.array(
            model.get_layer("quantum_layer_output").get_weights()[0]
        )

    stop = EarlyStopping(
        monitor="val_loss",
        patience=2,
        restore_best_weights=True,
    )
    start = time.perf_counter()
    history = model.fit(
        data["x_tr"],
        data["y_tr"],
        validation_data=(data["x_va"], data["y_va"]),
        epochs=args.epochs,
        batch_size=args.batch_size,
        callbacks=[stop],
        verbose=2,
    )
    seconds = time.perf_counter() - start

    # Fit calibration on validation predictions, not test predictions.
    validation_probs = model.predict(
        data["x_va"],
        batch_size=256,
        verbose=0,
    )[:, 0]
    temperature = fit_temperature(data["y_va"], validation_probs)

    raw_test_probs = model.predict(
        data["x_te"],
        batch_size=256,
        verbose=0,
    )[:, 0]
    probs = apply_temperature(raw_test_probs, temperature)

    moved = None
    if before is not None:
        after = np.array(
            model.get_layer("quantum_layer_output").get_weights()[0]
        )
        moved = float(np.abs(after - before).max())

    val_loss = history.history["val_loss"]
    metrics = score(data["y_te"], probs)
    keep = ("accuracy", "f1", "auc_roc", "brier", "ece_10_bins")

    if variant == "hybrid":
        candidate_dir = (
            Path(args.out)
            / "candidate_models"
            / f"hybrid-seed-{seed}"
        )
        candidate_dir.mkdir(parents=True, exist_ok=True)

        model.save_weights(
            str(candidate_dir / "model.weights.h5")
        )
        (candidate_dir / "tokenizer.json").write_text(
            data["tokenizer"].to_json(),
            encoding="utf-8",
        )

        config = {
            "variant": variant,
            "seed": seed,
            "best_epoch": int(np.argmin(val_loss)) + 1,
            "best_validation_loss": float(np.min(val_loss)),
            "sequence_length": data["sequence_length"],
            "vocabulary_size": data["vocabulary_size"],
            "embedding_dimension": 100,
            "calibration": {
                "method": "temperature_scaling",
                "temperature": temperature,
            },
            "label_rule": (
                "Label 1 means the tweet agrees with a true claim "
                "or disagrees with a false claim."
            ),
        }
        (candidate_dir / "config.json").write_text(
            json.dumps(config, indent=2) + "\n",
            encoding="utf-8",
        )

    return probs, {
        "variant": variant,
        "seed": seed,
        "seconds": seconds,
        "epochs_run": len(val_loss),
        "best_epoch": int(np.argmin(val_loss)) + 1,
        "train_loss": [float(v) for v in history.history["loss"]],
        "val_loss": [float(v) for v in val_loss],
        "calibration_temperature": temperature,
        "quantum_weight_max_change": moved,
        "metrics": {key: metrics[key] for key in keep},
    }



def claim_bootstrap(y, p_a, p_b, claims, reps, seed=0):
    """95% interval of A minus B for AUC and accuracy, resampling whole test claims."""
    from sklearn.metrics import roc_auc_score

    rng = np.random.default_rng(seed)
    _, inverse = np.unique(claims, return_inverse=True)
    groups = [
        np.flatnonzero(inverse == k)
        for k in range(inverse.max() + 1)
    ]
    auc, acc = [], []

    for _ in range(reps):
        idx = np.concatenate(
            [
                groups[k]
                for k in rng.integers(0, len(groups), len(groups))
            ]
        )
        if len(set(y[idx])) < 2:
            continue

        auc.append(
            roc_auc_score(y[idx], p_a[idx])
            - roc_auc_score(y[idx], p_b[idx])
        )
        acc.append(
            ((p_a[idx] >= 0.5) == y[idx]).mean()
            - ((p_b[idx] >= 0.5) == y[idx]).mean()
        )

    out = {}
    for name, values in (("auc_roc", auc), ("accuracy", acc)):
        low, high = np.percentile(values, [2.5, 97.5])
        out[name] = {
            "low": float(low),
            "high": float(high),
            "resamples": len(values),
        }
    return out


def mean_sd(values):
    sd = f" +/- {np.std(values, ddof=1):.4f}" if len(values) > 1 else ""
    return f"{np.mean(values):.4f}{sd}"


def summarise(out_dir, reps):
    runs = json.loads((out_dir / "runs.json").read_text())
    meta = np.load(out_dir / "raw" / "test_meta.npz")
    y, claims = meta["y"], meta["claims"]

    lines = [
        "# Quantum layer ablation on the claim-grouped TruthSeeker split",
        "",
        f"Test: {len(y)} rows, {len(set(claims))} claims. "
        f"Written {dt.date.today()}.",
        "",
        "| Variant | Runs | AUC-ROC | Accuracy | F1 | Brier | ECE | Minutes per run |",
        "|---|---|---|---|---|---|---|---|",
    ]
    probs = {}
    summary = {"variants": {}, "pairs": {}}

    for variant in VARIANTS:
        mine = [run for run in runs if run["variant"] == variant]
        if not mine:
            continue

        cols = [
            [run["metrics"][key] for run in mine]
            for key in ("auc_roc", "accuracy", "f1", "brier")
        ]
        cols.append(
            [run["metrics"]["ece_10_bins"] for run in mine]
        )
        minutes = np.mean([run["seconds"] for run in mine]) / 60
        cells = " | ".join(mean_sd(col) for col in cols)
        lines.append(
            f"| {variant} | {len(mine)} | {cells} | {minutes:.1f} |"
        )

        stack = [
            np.load(
                out_dir / "raw" /
                f"probs_{variant}_seed{run['seed']}.npy"
            )
            for run in mine
        ]
        probs[variant] = np.mean(stack, axis=0)
        summary["variants"][variant] = {
            "runs": len(mine),
            "minutes_per_run": minutes,
        }

    lines += ["", "## Paired comparison", ""]
    lines += [
        f"Seed-averaged predictions, 95% interval over {reps} "
        "resamples of the test claims.",
        "",
        "| A minus B | AUC-ROC | Accuracy |",
        "|---|---|---|",
    ]

    for a, b in PAIRS:
        if a in probs and b in probs:
            result = claim_bootstrap(
                y, probs[a], probs[b], claims, reps
            )
            summary["pairs"][f"{a}-{b}"] = result
            cells = " | ".join(
                f"[{result[key]['low']:+.4f}, "
                f"{result[key]['high']:+.4f}]"
                for key in ("auc_roc", "accuracy")
            )
            lines.append(f"| {a} minus {b} | {cells} |")

    moved = [
        (run["seed"], run["quantum_weight_max_change"])
        for run in runs
        if run["variant"] == "hybrid"
    ]
    if moved:
        lines += [
            "",
            "Largest change of a quantum weight after training, by seed: "
            + ", ".join(
                f"seed {seed}: {change:.4f}"
                for seed, change in moved
            ),
        ]

    (out_dir / "summary.md").write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8",
    )
    summary["runs"] = runs
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n",
        encoding="utf-8",
    )
    print("\n" + "\n".join(lines))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variants", default=",".join(VARIANTS))
    parser.add_argument("--seeds", default="0,1,2")
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument(
        "--bootstrap",
        type=int,
        default=1000,
        help="resamples of the test claims",
    )
    parser.add_argument(
        "--limit-train",
        type=int,
        default=0,
        help="for a quick check only",
    )
    parser.add_argument(
        "--limit-test",
        type=int,
        default=0,
        help="for a quick check only",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="repeat runs that are already saved",
    )

    default_out = (
        REPO / "ml" / "eval" / "results"
        / f"quantum-ablation-{dt.date.today()}"
    )
    parser.add_argument("--out", default=str(default_out))
    args = parser.parse_args(argv)

    variants = args.variants.split(",")
    seeds = [int(seed) for seed in args.seeds.split(",")]
    for variant in variants:
        check(
            variant in VARIANTS,
            f"unknown variant {variant}; use {', '.join(VARIANTS)}",
        )

    clean_text, quantum_layer = import_ml_components(
        "hybrid" in variants
    )
    sys.path.insert(0, str(REPO / "ml" / "eval"))
    from qtrust_accuracy import score

    data = prepare(args, *load_data(clean_text))
    out_dir = Path(args.out)
    (out_dir / "raw").mkdir(parents=True, exist_ok=True)

    meta_path = out_dir / "raw" / "test_meta.npz"
    if meta_path.exists():
        old = np.load(meta_path)
        check(
            np.array_equal(old["rows"], data["rows_te"]),
            "this folder holds runs on other rows",
        )
    else:
        np.savez(
            meta_path,
            rows=data["rows_te"],
            y=data["y_te"],
            claims=data["claims_te"].astype(str),
        )

    runs_path = out_dir / "runs.json"
    runs = json.loads(runs_path.read_text()) if runs_path.exists() else []

    for variant in variants:
        for seed in seeds:
            done = [
                run for run in runs
                if run["variant"] == variant and run["seed"] == seed
            ]
            if done and not args.force:
                print(f"{variant} seed {seed}: already saved, skipped")
                continue

            print(f"\n=== {variant}, seed {seed} ===")
            probs, record = train_one(
                variant, seed, data, args, quantum_layer, score
            )
            np.save(
                out_dir / "raw" / f"probs_{variant}_seed{seed}.npy",
                probs,
            )
            runs = [
                run for run in runs
                if not (
                    run["variant"] == variant
                    and run["seed"] == seed
                )
            ]
            runs.append(record)
            runs_path.write_text(
                json.dumps(runs, indent=2) + "\n",
                encoding="utf-8",
            )
            print(
                f"{variant} seed {seed}: "
                f"AUC {record['metrics']['auc_roc']:.4f}, "
                f"accuracy {record['metrics']['accuracy']:.4f}, "
                f"{record['seconds'] / 60:.1f} min"
            )

    summarise(out_dir, args.bootstrap)


if __name__ == "__main__":
    main()
