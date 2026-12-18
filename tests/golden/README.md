# tests/golden/ — The golden samples

System design 4.3.2 and appendix D.2: twenty fixed texts that guard the model's boundary (UC-11). Weights that quietly got worse pass every contract test; a golden sample catches them. `tools/golden.py` runs each through `POST /checks` of the service built in memory (the memory store, no network, no key), and CD runs it inside the image it has just built, after the image's scan and before anything is deployed (`.github/workflows/cd.yml`). This folder and `tools/` are mounted into the container read-only: the image itself holds no test file.

The samples and their expected values are the Machine Score Lead's (`ml/`), and change with the model's version, in the same pull request that changes `ml/MODEL_MANIFEST.json`. Where they run and that a failure stops the deployment are the deployment's.

## The format

`samples.json` is a list. Each sample is an object:

| Field | Meaning |
|---|---|
| `id` | a short name, printed when the sample fails |
| `text` | the text, checked as pasted text (`{"text": ...}`) |
| `band_min`, `band_max` | the lowest and the highest band its score may get, from `fake`, `uncertain`, `real` (in that order); the same band twice when only one will do |
| `reasons_min`, `reasons_max` | the fewest and the most reasons (`result.reasons.items`) it may have; at most five (FR-MS-5) |
| `max_seconds` | the longest one check of it may take, in seconds, measured around the request |

```json
[
  {
    "id": "buses-free",
    "text": "From next month all city buses will be free on weekends.",
    "band_min": "uncertain",
    "band_max": "real",
    "reasons_min": 1,
    "reasons_max": 5,
    "max_seconds": 2.0
  }
]
```

The texts are invented, like every text of the tests (4.3.5): no real user's or author's post. A text that the relevance gate refuses has no score, and fails.

## The samples of the model in use

The file holds twenty samples, `s01` to `s20`, written for `qtrust-2026.12.1`. `qtrust-2026.12.2`, the version `ml/MODEL_MANIFEST.json` names now, has the same weights and tokenizer and passes the same samples. With no samples the script passes only while the model is the stand-in scorer (`stub-0`), which gives every text the same score, so no band can be expected of it: a real model does not ship without its twenty samples, and fewer than twenty fail.

## Not in the smoke test

The samples run inside the image after CD has built it and before it is deployed (4.3.2.4), and not again in the smoke test, on the tagged revision, for two reasons. A check of a text the database already holds returns the stored result without running the model, so a second run after the first deployment would test nothing. And the smoke test runs against production's database: the samples' texts would be written there as posts, each rechecked for thirty days and recorded on the chain. The run inside the image uses the same weights and the same code as the revision; what it does not see is Cloud Run's CPU, which the smoke test's timings and the performance measurement cover.
