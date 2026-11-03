# tests/perf — timing harness

Times QTrust on one machine with a fixed list of posts, so that CrowdTrust can be measured the same way. The results are the baseline in `docs/baseline/README.md`: where QTrust's time per tweet goes.

QTrust's code runs unchanged. `qtrust_server.py` connects it to a **separate test Firebase project** and wraps its HTTP calls, database calls, model steps and functions with timers. The shared QTrust database is never used: every script refuses a database that `seed_db.py` did not prepare.

| File | What it does |
|---|---|
| `run_all.ps1` | Runs everything below in order (about one hour) |
| `env_report.py` | Records OS, CPU, RAM, package versions, database region and model checksums |
| `seed_db.py` | Fills the test database with synthetic data of production size (191 tweets) |
| `qtrust_server.py` | Starts QTrust's backend with timers; writes `raw/spans.jsonl` |
| `run_timing.py` | Calls the backend like the extension: cold check, warm check, vote |
| `report.py` | Writes `summary.md`, `runs.csv` and two charts |
| `posts.txt` | The fixed list of public X posts |

## One-time setup

1. **Test Firebase project.** In the Firebase console create a new project (for example `crowdtrust-baseline`), add a Realtime Database in Singapore (`asia-southeast1`, the same region as QTrust's) in locked mode, and download a service-account key (Project settings → Service accounts → Generate new private key). Save the key **outside** the repository, for example in a `secrets` folder next to it.
2. **`.env`.** Copy `.env.example` to `.env` in the repository root and fill in `QTRUST_PROJECT_ID`, `QTRUST_DATABASE_URL` and `QTRUST_CREDENTIALS` (the key's path).
3. **Model and data.** Copy the four `quantum_*.h5` files, `tokenizer.json` and `Truth_Seeker_DS_With_TimeStamps.csv` from the original QTrust folder into `baseline/qtrust/extension/`. Git ignores them there. In PowerShell, from the repository root:

   ```powershell
   $src = "<the original QTrust extension folder>"
   Copy-Item "$src\quantum_*.h5", "$src\tokenizer.json", "$src\Truth_Seeker_DS_With_TimeStamps.csv" baseline\qtrust\extension\
   ```
4. **Python.** Use the Python 3.12 environment QTrust runs in (TensorFlow, PennyLane, Flask, firebase-admin; `environment.json` in a results folder lists the versions). `run_all.ps1` uses the `python` on the path; pass another interpreter with `-Python <path>`. Nothing else needs installing.

## Run

From the repository root, in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File tests\perf\run_all.ps1
```

A quick trial first (about ten minutes): `... run_all.ps1 -Repeats 1 -SweepSizes 191`.

Results go to `tests/perf/results/<date-time>/`: commit `summary.md`, `runs.csv`, `environment.json`, `posts_checked.csv` and the charts; `raw/` stays local. The scenarios:

- **cold**: a post QTrust has never seen; its records are removed first, so every cold check sees the same table size.
- **warm**: the same post again; QTrust reuses the stored AI index.
- **vote**: a Real vote by the synthetic user `bench_voter`.
- **sweep**: cold checks with 10 to 400 stored tweets (QTrust cannot add a tweet to an empty table), to show how QTrust's whole-table reads grow.

The test database stays within the free Spark plan: a full run downloads about 0.7 GB, against a monthly allowance of 10 GB.
