"""Leave-one-event-out splits of PHEME (CrowdTrust milestone 004).

Source: PHEME dataset for Rumour Detection and Veracity Classification
(Kochkina, Liakata, Zubiaga, 2018, DOI 10.6084/m9.figshare.6392078).

A sample is one rumour thread. Its id is the source tweet id, which is also the thread
folder name. Only threads labelled true or false are used, because QTrust judges real
versus fake. Unverified rumours, contradictory labels and non-rumours are left out.

For every event, the test set is all usable threads of that event and the training set
is all usable threads of the other events, so no event is shared between the two sides.
The script checks this for every fold. No tweet text is written.

Usage (from the repository root, with the QTrust .venv active):
    python ml/scripts/make_pheme_leave_one_event_out.py ^
        --root %USERPROFILE%/data/pheme-veracity/all-rnr-annotated-threads
"""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

DATASET_DOI = "10.6084/m9.figshare.6392078.v1"
EVENT_SUFFIX = "-all-rnr-threads"
USABLE = ("true", "false")


def veracity(annotation: dict) -> str | None:
    """Label rule of the dataset authors' convert_veracity_annotations.py."""
    if "misinformation" not in annotation:
        return None
    misinformation = int(annotation["misinformation"])
    if "true" in annotation:
        truth = int(annotation["true"])
        if misinformation == 0 and truth == 0:
            return "unverified"
        if misinformation == 0 and truth == 1:
            return "true"
        if misinformation == 1 and truth == 0:
            return "false"
        return None  # both 1: contradictory
    return "unverified" if misinformation == 0 else "false"


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"CHECK FAILED: {message}")


def id_order(thread_id: str) -> tuple[int, str]:
    return (len(thread_id), thread_id)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="the all-rnr-annotated-threads folder")
    parser.add_argument("--out", default="ml/splits/pheme-leave-one-event-out")
    parser.add_argument(
        "--min-class-threads",
        type=int,
        default=30,
        help="a fold is marked reportable if both classes have at least this many test threads",
    )
    args = parser.parse_args()

    root = Path(args.root)
    check(root.is_dir(), f"{root} is not a folder")

    rows: list[tuple[str, str, str | None]] = []  # thread id, event, label
    non_rumours: Counter[str] = Counter()
    for event_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        event = event_dir.name.removesuffix(EVENT_SUFFIX)
        for annotation_file in (event_dir / "rumours").glob("*/annotation.json"):
            annotation = json.loads(annotation_file.read_text(encoding="utf-8"))
            rows.append((annotation_file.parent.name, event, veracity(annotation)))
        non_rumour_dir = event_dir / "non-rumours"
        if non_rumour_dir.is_dir():
            non_rumours[event] = sum(1 for p in non_rumour_dir.iterdir() if p.is_dir())

    ids = [thread_id for thread_id, _, _ in rows]
    check(len(ids) == len(set(ids)), "a thread id appears in more than one event")
    events = sorted({event for _, event, _ in rows})
    print(f"Rumour threads read: {len(rows)} in {len(events)} events")

    usable = [(t, e, lab) for t, e, lab in rows if lab in USABLE]
    unverified = sum(1 for _, _, lab in rows if lab == "unverified")
    unlabelled = sum(1 for _, _, lab in rows if lab is None)
    print(
        f"Usable (true or false): {len(usable)}, unverified: {unverified}, "
        f"unlabelled or contradictory: {unlabelled}"
    )

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "threads.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["thread_id", "event", "label"])
        for thread_id, event, label in sorted(usable, key=lambda r: (r[1], id_order(r[0]))):
            writer.writerow([thread_id, event, label])

    event_meta: dict[str, dict] = {}
    for event in events:
        test = {t for t, e, _ in usable if e == event}
        train = {t for t, e, _ in usable if e != event}
        counts = Counter(lab for _, e, lab in rows if e == event)
        check(test.isdisjoint(train), f"{event}: a thread is in both train and test")
        check(
            {e for t, e, _ in usable if t in train}.isdisjoint({event}),
            f"{event}: the held-out event appears in training",
        )
        check(len(test) + len(train) == len(usable), f"{event}: threads are missing")
        n_true, n_false = counts["true"], counts["false"]
        reportable = min(n_true, n_false) >= args.min_class_threads
        test_file = f"test_ids_{event}.txt"
        (out_dir / test_file).write_text(
            "\n".join(sorted(test, key=id_order)) + ("\n" if test else ""),
            encoding="utf-8",
            newline="\n",
        )
        event_meta[event] = {
            "true": n_true,
            "false": n_false,
            "unverified": counts["unverified"],
            "unlabelled": counts[None],
            "non_rumour_threads": non_rumours[event],
            "n_test": len(test),
            "n_train": len(train),
            "reportable": reportable,
            "test_file": test_file,
        }
        flag = "reportable" if reportable else "too small or one class"
        print(
            f"  {event:<20} test {len(test):>4} (true {n_true}, false {n_false})  "
            f"train {len(train):>4}  {flag}"
        )

    meta = {
        "source": "PHEME dataset for Rumour Detection and Veracity Classification",
        "doi": DATASET_DOI,
        "unit": "rumour thread; id is the source tweet id (the thread folder name)",
        "label_rule": "dataset authors' convert_veracity_annotations.py; only true and false used",
        "method": "leave-one-event-out: test is one whole event, train is all other events",
        "id_files": "threads.csv lists usable threads; test_ids_<event>.txt is a fold's test",
        "min_class_threads_for_reportable": args.min_class_threads,
        "n_events": len(events),
        "n_usable_threads": len(usable),
        "n_unverified_excluded": unverified,
        "n_unlabelled_excluded": unlabelled,
        "n_non_rumour_threads_excluded": sum(non_rumours.values()),
        "events": event_meta,
        "shared_events_between_train_and_test": 0,
    }
    (out_dir / "meta.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"Shared events between train and test in every fold: 0. Saved to {out_dir}")


if __name__ == "__main__":
    main()
