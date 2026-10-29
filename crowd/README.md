# crowd/ — Reputation engine, dynamic entropy, crowd simulator (F6, F7, F12)

Owner: Crowd and Reputation Lead. Milestones 006 and 011.

- **Trust Index.** TI = (1 − w)·M + w·crowd, with w = g(n_eff)·(1 − e²) and g = n_eff / (n_eff + k). The simulation sets k. When g jumps from 0 to 1 at 50 votes and every vote weighs the same, this reduces to QTrust's formula.
- **Reputation.** (r + 1) / (r + s + 2), updated when a fact-check is published, counting only votes cast before it.
- **Simulator.** Virtual voters under three attacks: coordinated vote brigading, building reputation before attacking, and mass new accounts.

## Status

| Feature | File | Status |
|---|---|---|
| F6 Dynamic entropy algorithm | `blend.py` | Done (Milestone 006) |
| F7 Beta reputation engine | `reputation.py` | Done (Milestone 006) |
| F12 Crowd simulator | — | Milestone 011 |

## Using it from the backend

The functions are plain Python with no database or network calls. The backend reads the data, calls them and stores the results.

### Blending the votes (F6)

```python
from crowd.blend import blend

votes = [(0.9, "real"), (0.5, "fake")]  # (vote weight, vote) for each vote
result = blend(machine_score=62, votes=votes)
```

- The vote weight is the voter's reputation, after any new-account cap (FR-VT-3, F8) that the backend applies.
- `result` holds `trust_index` (0–100) and the fields of the API's `Crowd` object: `weight`, `real_share` (0–100), `n_eff`, `weight_level` and `low_weight_reason`.
- Before a user votes, the API returns only `weight_level` and `low_weight_reason` (FR-VT-5).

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

## Design choices

- k starts at 20, so g is 0.5 at 20 effective votes. The simulator (F12) will tune it.
- With no votes, the Real share is 0.5. w is 0 then, so it does not change the score.
- `low_weight_reason` names the smaller factor: `few_votes` when g is smaller, `split_votes` when 1 − e² is smaller. A tie, as with no votes, counts as `few_votes`.
- A mapped score of 75 or 90 counts as true and 10 or 25 as false. A score of 50, or a rating outside the table, changes no one's reputation.
- Votes cast at or after the verdict do not count towards reputation.

## Tests

```
pytest crowd
```
