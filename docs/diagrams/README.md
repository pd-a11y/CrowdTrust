# CrowdTrust — common diagrams, version 2.4 (14 Dec 2026)

The system-level diagrams every member's report can cite. Each report adds its own figure numbers and captions,
and its own role-specific diagrams (module internals, model structure, crowd algorithm, test strategy, UI).
Version 2 brought every file in line with the analysis and design chapters as of 20 November 2026. Version 2.1
added the optional word-level explanation to 10 and 13. Version 2.2 changed 13 (one label) and 14 (rebuilt from
the final interface design). Version 2.3 added the collections for explanation feedback
and problem reports to 10 and 11. Version 2.4 changes nine files for the simpler on-chain record (a random post_key,
three keys, one Merkle tree per day) and the review of the analysis and design chapters (the recheck every 2 h
throughout, and a vote's refusals before its transaction); 03, 04, 07, 13 and 14 are unchanged. The change log at
the end lists what changed since v1.1.

Rules for the set:

- One version for all five reports. Cite as "common diagram v2.4, <file name>". Do not edit a private copy:
  propose a change by pull request to `docs/diagrams/` in the repository, then everyone picks up the new version.
- Labels are English, draw.io default style (Helvetica 12, white boxes, black lines). `.drawio` files open in
  app.diagrams.net (File → Open) and export to PNG, SVG or PDF; the `.png` files here are 2x renders.
- Palette: blue = CrowdTrust code, orange = Google Cloud services used as provided, grey = external systems,
  yellow = people or notes. The two owner-coloured diagrams (11, 13) use blue backend/extension/web, green factcheck/,
  purple ml/, yellow crowd/.
- The four sequence diagrams (05–08) number each message with the step of its use case (UC-01, UC-07, UC-09,
  UC-10); a number with a letter is one of that use case's alternative flows. A narrow box on a lifeline means
  that participant is handling a message.

| File | What it shows | Suits |
|---|---|---|
| 01-context-diagram | Level-0 data flow: the system, its users, the five external systems, the trust boundary | Analysis: system boundary |
| 02-data-flow-diagram-level-1 | Seven processes and five data stores, Gane and Sarson notation | Analysis: data flow |
| 03-use-case-diagram | Sixteen use cases; visitor, voter, administrator, Cloud Scheduler, the offline simulator | Analysis: use cases |
| 04-activity-diagram-check | One check from click to result, client and API swimlanes, the four early returns, parallel scoring and lookup | Analysis: system flow |
| 05-sequence-check | Checking a new post (UC-01): registration, oEmbed, gate, machine score with factor-level reasons, fact-check cache, time limits, Check anyway (UC-02) | Analysis: sequence |
| 06-sequence-vote | Voting (UC-07): ID token, the five refusals, the transaction, simultaneous votes | Analysis: sequence |
| 07-sequence-daily-recheck | Recheck job (UC-09): runs every 2 h on the posts due that day; stance check, reputation update, IP-record expiry (UC-15) | Analysis: sequence |
| 08-sequence-record-on-ethereum | The two scheduled chain batches (UC-10), Merkle root, pending records | Analysis: sequence |
| 09-domain-class-diagram | The ten domain classes and their multiplicities | Analysis: domain model |
| 10-erd-storage | Eleven Firestore collections with keys and fields, plus the model bucket and Secret Manager | Design: database |
| 11-architecture-layers | Five layers; modules coloured by owner; dependencies point downwards | Design: architecture |
| 12-deployment | User device; Google Cloud project with two Cloud Run services built from one image (public API, internal jobs); external services; build and release paths | Design: deployment |
| 13-module-interfaces | The five Protocols (Reader, Gate, FactChecks, MachineScorer, Crowd), the values they exchange, and Pipeline; MachineScorer includes the optional explain_words | Design: integration contract |
| 14-storyboard | One visitor's three days with a sample post, drawn with the final interface design (PNG and the HTML it was rendered from) | Analysis: user journey |

Field names and enumerations in 10 and 13 follow the API contract, `docs/api/openapi.yaml`. Where a diagram and
the contract differ, the contract wins and the diagram is corrected by pull request.

Change log

- v1 (3 Nov 2026): first set. 01–09 and 14 are the analysis-chapter figures; 10 the design-chapter ERD;
  11 and 12 are the architecture and deployment views with owner-neutral legends; 13 is new.
- v1.1 (3 Nov 2026): 10-erd-storage — day_anchors gains subtree_hashes (the daily Merkle root is computed
  incrementally); the rate_limits TTL label reads "IP keys ≤ 30 days". No other file changed.
- v2 (20 Nov 2026):
  - 01, 02, 03 and 09 are unchanged.
  - 04: the page text is used only when oEmbed gives no answer.
  - 05–08: messages numbered with the use-case steps, alternative flows labelled on breaks, guards and notes,
    and a legend line for the numbers and the activation boxes. 05 adds Check anyway (UC-02) and calls the
    reasons factor-level: exact Shapley values computed together with the score, so no SHAP runs during a check;
    word-level SHAP is for offline analysis (to be confirmed by the Machine Score Lead). 06 adds a missing ID
    token (2a) and simultaneous votes (5a). 07: the job runs every 2 h and takes the posts due that day, so each
    post is still rechecked once a day. 08 adds "none pending: no transaction" (2a).
  - 10: posts gain k_post (32 random bytes, never returned by the API) and, as proposals, params_version,
    has_votes, settled_fact_check and check_failures; users gain privacy_notice_version and consented_at; votes
    gain settled; history gains the cause "correction", the chain status "open" and erased tombstones; checks keep
    the in-flight chain batch; rate_limits keys read checks__<ip> or votes__<uid>, with minute and day windows.
  - 11: MachineScorer gives factor-level reasons; the Firestore store lists day anchors and rate limits.
  - 12: one image, two Cloud Run services: crowdtrust-api (public routes; reads the fact-check and HMAC keys)
    and crowdtrust-jobs (internal routes, internal ingress, invoked only by Cloud Scheduler; all four keys; scales
    to zero). The recheck runs every 2 h. Solid lines are runtime calls, dashed lines build and release.
  - 13: MachineResult carries text_sha256, the hash of the text that was scored. The Pipeline note no longer says
    that a failing module only degrades a check: a failed machine score now fails the check with 503, and so does
    a failed gate (proposed; Fact-Check Lead to confirm); a failed fact-check lookup still only degrades it
    (searched = false, retried the next day).
  - 14: the caption line above the panels is removed.
  - scripts/ removed: the v1 generators would rebuild the old 11–13; edit the .drawio files instead.
- v2.1 (21 Nov 2026): the optional word-level explanation (FR-OP-3, a Could requirement). It is computed when a
  reader opens the details of a result and asks for it, never during a check.
  - 10: posts gains word_explanation {words, model_version, text_sha256}, written once, the first time someone
    asks for it. It is not part of the result and changes neither the score nor the history.
  - 13: MachineScorer gains explain_words(text): WordExplanation. The MachineResult box also lists
    WordExplanation: words {word, direction {real, fake}, weight 0..1}, model_version, text_sha256. The method
    also takes an optional callback, called before each batch of model evaluations so that a waiting check can
    run first (not drawn).
  - Field and route names are to be confirmed in docs/api/openapi.yaml. No other file changed.
- v2.2 (22 Nov 2026):
  - The word-level explanation stays in the design as an optional extra. It is not a numbered requirement, and
    the number FR-OP-3 is no longer used.
  - 13: the WordExplanation part of the MachineResult box is labelled "(optional)". Nothing else changed.
  - 14: rebuilt from the final interface design (Pass 7.9.1). The six panels and their titles are the same; the
    wording and layout inside the panels are the final ones (for example the band text, and the row
    "Was this explanation helpful?").
  - No other file changed.
- v2.3 (27 Nov 2026): two collections for input that is not a vote.
  - 10: feedback (key post_id__participant) keeps one "Was this explanation helpful?" answer per post and
    participant, overwritten on repeat: helpful and updated_at, no uid, kept until the project ends. reports (key
    post_id__digest, the SHA-256 of the option and the note) keeps option, note (at most 500 characters), count and
    created_at; a repeat only increases count; expires_at is a TTL field, 30 days after the first report; no uid,
    no IP. Both link to posts by post_id. rate_limits keys also read reports__<ip> or feedback__<uid>, counted apart
    from the per-IP check limit.
  - 11: the Firestore store lists feedback and reports.
  - No other file changed.
- v2.4 (14 Dec 2026): the simpler on-chain record, and the review of the analysis and design chapters.
  - 01 and 02: Cloud Scheduler starts the recheck, and the clean-up with it, every 2 h, as 07 and 12 have said
    since v2. Each post is still rechecked once a day.
  - 05: 7b: a post whose search failed is tried again by the next day's recheck.
  - 06: an invalid ID token, an unverified email and too many votes (3a–3b) are refused in a break of their own
    before the transaction, so such a request reads no post. A repeated vote and closed voting (3c–3d) are still
    decided inside it, from the post and the existing vote.
  - 08: each entry carries the post's pseudonym, not HMAC-SHA256(key, post ID). The daily batch reads that day's
    vote changes and history entries, and its Merkle root covers that day's entries only.
  - 09: an entry is covered by the root of its own day, so the DayAnchor end of "covered by" reads 0..1 (was 0..*).
  - 10: posts: k_post becomes post_key, 32 random bytes that are the post's pseudonym on chain; no key derives it.
    day_anchors loses subtree_hashes (added in v1.1), and entry_count counts that day's entries. Secret Manager
    loses the HMAC key.
  - 11: the chain recorder reads "batches, daily Merkle root, web3"; Secret Manager loses the HMAC key.
  - 12: crowdtrust-api reads only the fact-check key; Secret Manager holds three keys, all of them read by
    crowdtrust-jobs.
  - The API contract and the chain code still describe the keyed hash and the cumulative Merkle log. They change to
    match in a separate pull request; until it is merged, these diagrams describe the agreed design and the
    contract the running code.
  - No other file changed.
