# 0002 — Platform, inputs and audit trail

- Status: partly superseded by 0004 (the pseudonym and the daily root)
- Date: 2026-10-24
- Decided by: all leads

## Context

Milestone 001 measured QTrust as it is (`docs/baseline/`). A new check took 29.2 s (median), and whole-table reads of the Firebase database took 55% of that time. QTrust's backend ran on each user's computer, shipped the Firebase admin key in every install and wrote to ProximaX during each check; ProximaX has since stopped operating.

CrowdTrust needs one hosted service that both the extension and the web version call (FR-CL-4, FR-HS-3). This record holds six linked decisions; the requirements each one sets are in brackets. The API that follows from them is `docs/api/openapi.yaml`.

## D1. Backend framework (NFR-MT-1, FR-HS-4)

| Option | Pros | Cons |
|---|---|---|
| A. FastAPI (chosen) | Validates requests against typed models; generates OpenAPI docs from the code, so the code can be checked against `openapi.yaml`; async calls to oEmbed and the Fact Check API | New to part of the team |
| B. Flask, as in QTrust | Known from QTrust's local backend | No request validation or API docs built in |
| C. Node.js (Express) | QTrust's chain service used it | The model code is Python, so scoring would need a second service |

**Decision.** A. FastAPI validates requests and generates the API docs for one shared contract.

**Consequences.**
- The model loads once when the service starts (FR-HS-4).
- A test can compare FastAPI's generated schema with `docs/api/openapi.yaml`.

## D2. Hosting (FR-HS-3, NFR-PF-5, NFR-SC-2)

| Option | Pros | Cons |
|---|---|---|
| A. Cloud Run in asia-southeast1 (chosen) | Same Google Cloud project and region as Firebase; runs as its own service account, so no key file; one instance can stay on during the user test | Needs a billing account; a cold instance takes about 8.5 s to start |
| B. Cloud Functions | Simple deployment | Built on Cloud Run anyway, with fewer settings |
| C. A virtual machine (Compute Engine) | Full control | Pays for idle time; the team patches and secures it |
| D. Azure App Service | Student credit may cover it | Outside Google Cloud, so it needs a Firebase key file again (QTrust's leaked-key problem) |

**Decision.** A. The backend runs on Cloud Run in asia-southeast1. It shares Firebase's project and region and needs no key file.

**Consequences.**
- Someone opens a Google Cloud billing account, or D2 moves to Azure.
- Cost is estimated at 1 vCPU and 2 GiB per instance; the baseline peaked at 621 MB.
- The service is reachable from the internet, so the internal routes accept only the scheduler's OIDC token (NFR-SC-5).

## D3. Reading X posts (FR-RG-1, FR-RG-2, FR-CL-5, NFR-PR-3)

| Option | Pros | Cons |
|---|---|---|
| A. oEmbed on the server (chosen) | Official, free, no key; returns the text, author and date | Public posts only; QTrust's seven calls per check took 5.2 s, which puts the 5 s target at risk |
| B. X API v2 | Full post data | Paid access and another key to protect |
| C. Text the extension reads from the page | Instant, works on any page | The client can change it, so it cannot be trusted for the author or the source score |
| D. Scraping, as in QTrust | No key | Not allowed by FR-RG-1; breaks when X changes its pages |

**Decision.** A. The server reads X posts through oEmbed. The extension's page text is only a fallback, scored like pasted text with no source score, because client text cannot be trusted.

**Consequences.**
- CrowdTrust calls oEmbed once per new post; repeat checks use the stored result (FR-RG-3).
- oEmbed time is measured on Cloud Run in milestone 010. If it keeps a new check above 5 s, the targets in NFR-PF-1 become 10 s (median) and 20 s (95th percentile).

## D4. Fact-check ratings (FR-FC-3)

| Option | Pros | Cons |
|---|---|---|
| A. Keyword table to 10, 25, 50, 75 or 90 (chosen) | Simple to explain and test; keeps "Mostly false" apart from "False" | New wordings are added by hand |
| B. Two values, false or true | Simplest | Loses "Mixture", "Mostly true" and similar ratings |
| C. The publisher's own numeric rating | No table to keep | Often missing, and each publisher uses its own scale |
| D. A model that reads the rating text | Handles new wordings | Needs labelled data and is hard to explain |

**Decision.** A. A keyword table maps each rating to 10, 25, 50, 75 or 90, for example False 10, Mostly false 25 and True 90. A rating outside the table does not change the score.

**Consequences.**
- The panel shows the rating word for word (`rating_text`); `mapped_score` is null for a rating outside the table.
- The Fact-Check Lead owns the table and its tests.

## D5. Database (NFR-PF-4, NFR-SC-3, FR-HS-1, FR-VT-2)

| Option | Pros | Cons |
|---|---|---|
| A. Firestore in asia-southeast1 (chosen) | Reads by key; queries over history and votes; a vote, its new score and the history entry save in one transaction; same project as Firebase Authentication | Queries need planned indexes; billed per read |
| B. Firebase Realtime Database, as in QTrust | Known from QTrust | One JSON tree; QTrust's whole-table reads took 55% of check time |
| C. Cloud SQL (PostgreSQL) | Full SQL | An always-on instance to pay for and manage |

**Decision.** A. CrowdTrust data lives in Firestore in asia-southeast1. Firestore supports the history and vote queries.

**Consequences.**
- The database is read by key, never as a whole table (NFR-PF-4).
- Database rules stop clients from writing; only the backend writes (NFR-SC-3).

## D6. Audit trail on chain (FR-HS-6, FR-HS-7, FR-HS-8, NFR-PR-6, NFR-PR-7)

The supervisor set the chain and what goes on it: the scores and vote counts themselves, as QTrust did with ProximaX.

| Option | Pros | Cons |
|---|---|---|
| A. Ethereum Sepolia test network (chosen) | Public and readable by anyone; free test ETH from a faucet; web3.py on the backend; Ethereum recommends Sepolia for application development | Test ETH must be collected in advance |
| B. ProximaX, as in QTrust | Keeps QTrust's chain | ProximaX has stopped operating |
| C. Ethereum Mainnet | The same public record | Every write costs real ETH |
| D. A chain the team runs | No gas | The operator controls it, so outsiders cannot check the record on their own |
| E. Database log only | Simplest | Outsiders must trust the operator |

**Decision.** A. Records go to Sepolia in scheduled batches, never during a check or a vote.
- First scores and fact-check changes: about every 15 minutes. Vote changes: once a day, one record per post. A Merkle root of the whole history: once a day.
- Each record holds the HMAC-SHA256 of the post ID, the Trust Index, the machine score, the Real and Fake vote counts, the reason, the time and the hash of the history entry.
- The HMAC key stays in Secret Manager and is deleted when the project ends. No voter or author identity goes on chain.

Decision 0004 replaces the keyed pseudonym and the root of the whole history with a random pseudonym kept with the post and a Merkle root of each day's own entries.

**Consequences.**
- Checks and votes never wait for the chain (NFR-PF-6). Entries from a failed transaction stay pending for the next batch.
- Each record costs about 2,900 gas as an event log (two topics, seven 32-byte fields), plus 21,000 gas per transaction shared across the batch.
- Test ETH is collected before milestone 010, with an alert when the wallet runs low.
