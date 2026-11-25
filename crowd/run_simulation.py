"""Runs the crowd simulator (F12) and saves the results.

Run it from the repository's root folder:

    python -m crowd.run_simulation

It prints four tables and writes each one to a CSV file in crowd/results/.
"""

import csv
from dataclasses import replace
from pathlib import Path

from crowd.simulator import ALGORITHMS, ATTACKS, Settings, run_attack, run_honest

RESULTS = Path(__file__).parent / "results"
K_VALUES = (5, 10, 20, 40, 80)
CAP_VALUES = (0.05, 0.1, 0.2, 0.3, 0.5)


def show_and_save(name, rows):
    """Print rows (a list of dicts with the same keys) as a table, and save them as a CSV file."""
    columns = list(rows[0].keys())
    print(f"\n== {name} ==")
    print(" | ".join(columns))
    for row in rows:
        cells = []
        for column in columns:
            value = row[column]
            if isinstance(value, float):
                value = round(value, 3)
            cells.append(str(value))
        print(" | ".join(cells))

    RESULTS.mkdir(exist_ok=True)
    with open(RESULTS / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def compare_algorithms(settings):
    """Table 1: the three algorithms with honest voters only (FR-CR-7, FR-CR-9)."""
    rows = []
    for algorithm in ALGORITHMS:
        row = {"algorithm": algorithm}
        row.update(run_honest(algorithm, settings))
        rows.append(row)
    return rows


def compare_attacks(settings):
    """Table 2: the three attacks against the three algorithms (FR-CR-8, FR-CR-9)."""
    rows = []
    for attack in ATTACKS:
        for algorithm in ALGORITHMS:
            row = {"attack": attack, "algorithm": algorithm}
            row.update(run_attack(algorithm, attack, settings))
            rows.append(row)
    return rows


def tune_k(settings):
    """Table 3: how k changes speed (votes needed) and safety (attack success)."""
    rows = []
    for k in K_VALUES:
        trial = replace(settings, k=k)
        honest = run_honest("full", trial)
        row = {"k": k, "median_votes": honest["median_votes"], "error_at_20": honest["error_at_20"]}
        for attack in ATTACKS:
            row[f"{attack}_success"] = run_attack("full", attack, trial)["success"]
        rows.append(row)
    return rows


def tune_cap(settings):
    """Table 4: how the new-account cap changes safety and the cost to honest new users."""
    rows = []
    for cap in CAP_VALUES:
        trial = replace(settings, new_account_cap=cap)
        honest = run_honest("full", trial)
        attack = run_attack("full", "new_accounts", trial)
        rows.append(
            {
                "new_account_cap": cap,
                "median_votes": honest["median_votes"],
                "new_accounts_shift": attack["shift"],
                "new_accounts_success": attack["success"],
            }
        )
    return rows


def main():
    settings = Settings()
    show_and_save("1_algorithms", compare_algorithms(settings))
    show_and_save("2_attacks", compare_attacks(settings))
    show_and_save("3_tune_k", tune_k(settings))
    show_and_save("4_tune_cap", tune_cap(settings))
    print(f"\nSaved the tables in {RESULTS}")


if __name__ == "__main__":
    main()
