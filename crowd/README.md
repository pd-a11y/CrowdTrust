# crowd/ — Reputation engine, dynamic entropy, crowd simulator (F6, F7, F12)

Owner: Crowd and Reputation Lead. Milestones 006 and 011.

- **Trust Index.** TI = (1 − w)·M + w·crowd, with w = g(n_eff)·(1 − e²) and g = n_eff / (n_eff + k). The simulation set k to 40. When g jumps from 0 to 1 at 50 votes and every vote weighs the same, this reduces to QTrust's formula.
- **Reputation.** (r + 1) / (r + s + 2), updated when a fact-check is published, counting only votes cast before it.
- **Simulator.** Simulated posts and voters under three attacks: coordinated vote brigading, building reputation before attacking, and mass new accounts. It compares QTrust's algorithm with CrowdTrust's and sets k and the new-account cap.

## Status

| Feature | File | Status |
|---|---|---|
| F6 Dynamic entropy algorithm | `blend.py` | Done (Milestone 006) |
| F7 Beta reputation engine | `reputation.py` | Done (Milestone 006) |
| F12 Crowd simulator | `simulator.py`, `run_simulation.py` | Done (Milestone 011) |

## Using it from the backend

The functions are plain Python with no database or network calls. The backend reads the data, calls them and stores the results.

### Blending the votes (F6)

```python
from crowd.blend import blend

votes = [(0.9, "real"), (0.5, "fake")]  # (vote weight, vote) for each vote
result = blend(machine_score=62, votes=votes)
```

- The vote weight is min(reputation, cap × (right + 1)), where `right` is the voter's number of right votes (FR-VT-3). The backend works it out in `CrowdModule.vote_weight`.
- `result` holds `trust_index` (0–100) and the fields of the API's `Crowd` object: `weight`, `real_share` (0–100), `n_eff`, `weight_level` and `low_weight_reason`.
- Before a user votes, the API returns only `weight_level` and `low_weight_reason` (FR-VT-5).
- The backend passes its own k from `CROWD_K` (`blend(..., k=settings.crowd_k)`), not `K` in `blend.py`. Both `config/prod.env` and the default in `backend/settings.py` are 40; change all three together.

### After a fact-check verdict (F7)

Call these only when the fact-check `applies`.

```python
from crowd.reputation import judge_votes, reputation, update_author, verdict_from_score

verdict = verdict_from_score(mapped_score)  # "real", "fake" or None
right_voters, wrong_voters = judge_votes(votes, verdict, verdict_at)
```

- Here `votes` is a list of `(voter_id, vote, cast_at)`. `cast_at` and `verdict_at` must both be timezone-aware (UTC); Python cannot compare a datetime with a time zone to one without.
- Add 1 to each right voter's right count and to each wrong voter's wrong count, then store `reputation(right, wrong)` as their new reputation.
- For the post's author: `true_count, false_count = update_author(true_count, false_count, verdict)`, then store `reputation(true_count, false_count)`.
- Anyone with no record yet has reputation 0.5, which is `reputation(0, 0)`.

## Crowd simulator (F12)

Run it from the repository's root folder:

```
python -m crowd.run_simulation
```

It takes about 35 seconds, prints four tables and writes each one to `crowd/results/` as a CSV file. A fixed random seed makes every run give the same numbers, and every algorithm is tested on the same posts and voters.

### What it compares

| Algorithm | Vote weight | When votes start to count |
|---|---|---|
| `qtrust` | 1 per vote | From 50 votes; before that, the machine score alone |
| `smooth` | 1 per vote | From the first vote, through the smooth g |
| `full` | min(reputation, cap × (right + 1)) | From the first vote, through the smooth g |

| Attack | Attackers (50, all vote "real" on a false post) |
|---|---|
| `brigading` | Older accounts with a guessing record, reputation about 0.5 |
| `build_then_attack` | Accounts that first voted right 20 times, reputation 21/22 ≈ 0.95 |
| `new_accounts` | New accounts, reputation 0.5, weight 0.2 (the new-account cap) |

### The four tables

| File | Question it answers |
|---|---|
| `1_algorithms.csv` | With honest voters only: Trust Index error at 5, 20 and 100 votes, and the votes needed to correct a wrong machine score (FR-CR-7, FR-CR-9) |
| `2_attacks.csv` | How far each attack moves the Trust Index, and how often it lifts a false post to 50 or more (FR-CR-8, FR-CR-9) |
| `3_tune_k.csv` | Speed against safety for k = 5, 10, 20, 40 and 80 (FR-CR-1) |
| `4_tune_cap.csv` | The new-account attack and honest correction for caps from 0.05 to 0.5 (FR-VT-3) |

### Main results

- A wrong machine score is corrected after a median of 20 honest votes with the full algorithm (k = 20), against 50 for QTrust.
- The cap of 0.2 cuts the mass new-account attack's success from 15.6% (QTrust) to 10.4%.
- Build-then-attack succeeds more often against the full algorithm (42.6%) than against QTrust (15.6%), because the attackers' reputation is high. It is costly, and the attackers lose reputation once the post is fact-checked.
- **k = 40.** Correction takes 27 votes instead of 20, and every attack succeeds less often (build-then-attack 42.6% → 29.6%). k = 80 needs 41 votes, close to QTrust.
- **New-account cap = 0.2.** Lower caps save little and make a new user's vote almost worthless.

### Changing an assumption

Every assumption is a field of `Settings` in `simulator.py`: the machine score's spread, voter accuracy, the share of new accounts, the number of honest voters and attackers, k and the cap. Change one and run the simulator again.

`Settings.k` stays at 20 on purpose: tables 1 and 2 show the algorithm before tuning, and table 3 tests the other values of k.

## Design choices

- k is 40, set by the crowd simulation (F12), so g is 0.5 at 40 effective votes. Against k = 20, a wrong machine score takes 27 honest votes to correct instead of 20, and every simulated attack succeeds less often.
- The limit on a vote's weight starts at the cap (0.2) and rises by the cap with each right vote. A wrong vote does not raise it. From three right votes and no wrong ones, the weight is the reputation.
- With no votes, the Real share is 0.5. w is 0 then, so it does not change the score.
- `low_weight_reason` names the smaller factor: `few_votes` when g is smaller, `split_votes` when 1 − e² is smaller. A tie, as with no votes, counts as `few_votes`.
- A mapped score of 75 or 90 counts as true and 10 or 25 as false. A score of 50, or a rating outside the table, changes no one's reputation.
- Votes cast at or after the verdict do not count towards reputation.

## Tests

```
pytest crowd
```

47 tests: F6 and F7, and for the simulator the bands, QTrust's formula, the new-account cap, the attackers and that the same seed gives the same results.
