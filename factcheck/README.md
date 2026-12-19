# factcheck/ — Post retrieval, relevance gate, fact-check lookup (F3, F4)

Owner: Fact-Check Lead. Milestones 010 and 014.

- **Post retrieval.** Reads the text, author and date of a post from its link. When a link cannot be read, the user pastes the text instead.
- **Relevance gate.** Only English posts that make a checkable factual claim are scored. Other posts get "No checkable claim", with a "Check anyway" option. Evaluated on CheckThat! 2022 Task 1B (English) and a small set of non-news texts.
- **Fact-check lookup.** Google Fact Check Tools API (`claims:search`, v1alpha1). A verdict applies only when the post supports the checked claim, and none applies until the evaluation sample has set the threshold: until then a match is shown as a related fact-check. Results are cached, and posts without a match are rechecked daily for a set period.

## The fact-check lookup (`fact_check.py`)

`GoogleFactChecks` is the backend's `FactChecks` (`backend/pipeline/interfaces.py`, system design B.10). The backend builds it in `backend/main.py` (`default_fact_checks`) when the service is given the key, and the pipeline calls `lookup(post)` under its time limit N.

- **The key.** The backend reads it from `FACTCHECK_API_KEY`, which Cloud Run fills from the secret `factcheck-api-key` (4.1.7). It is sent in the `X-Goog-Api-Key` header, never in the address, since the HTTP library quotes an address whole in its errors and log lines. Redirects are not followed, so the key never reaches another host, and an error of the lookup names no address.
- **The query.** The post's text without its links, with `@` and `#` dropped from handles and tags, cut between words at 500 characters, in English (`languageCode=en`), 10 claims at most.
- **The match.** Each review of each claim is compared with the post on the words that carry a claim (`STOPWORDS` leaves out articles, auxiliaries, pronouns, prepositions, conjunctions, a few adverbs and say, says and said; a plural's or a verb's final -s is dropped), the Dice coefficient of the two lists of words, a word counted as often as it is repeated. Negations and numbers are not among those words. The best match is the most similar claim; between equals, one with a rating in the table, then the latest review. Its numbers (in any order: 1,000 is 1000) and its count of negations (not, no, never, n't and the like) are then compared with the post's for the stance.
- **Found, stance and applies (4.2.3.6).** A claim is a related fact-check from a similarity of 0.5 up (`found`), and changes nothing. The stance is `supports` from 0.8 up, with the same numbers and polarity, in a post that neither asks (a `?`), quotes (12 characters or more between double quotation marks, straight or curly) nor disputes the claim (a word such as "hoax" or "myth" the claim does not have). It is `refutes` for such a match where only one of the two has a negation, and `unclear` otherwise. A verdict applies only with `supports` and a rating in the table. The two thresholds are provisional, until the evaluation sample sets the threshold for precision, and until then no verdict applies (`VERDICTS` is off): every match is shown as a related fact-check, with its stance, and changes no score. A verdict applied to a post that mocks or warns against the claim it repeats ("Oh sure, …", "Stop sharing this: …", both `supports` here) would give the post the claim's rating, settle its votes and its author's record on it, and be recorded on the chain. Once the sample has set the threshold, `VERDICTS` is turned on with it, and with the tests that cover it.
- **The rating table (FR-FC-3, decision D4).** The rating's words, in lower case without punctuation: 10 for false, fake, pants on fire, fabricated, incorrect, not true, untrue, hoax and four pinocchios; 25 for mostly false, largely false, partly false, misleading and three pinocchios; 50 for half true, mixture, mixed and two pinocchios; 75 for mostly true, largely true and one pinocchio; 90 for true, correct and accurate. Any other rating is shown word for word and changes no score. A new wording is added to `RATINGS`, with its test.
- **The claim's hash.** The SHA-256 of the claim's words in lower case, one space apart. Posts keep it, for a settled verdict and for a match corrected as wrong (4.2.5), so the rule must not change.
- **The cache (FR-FC-4).** The store's `factcheck_cache`, keyed by the hash of the query's words. An answer is kept only as long as its `Cache-Control` header lets a shared cache keep it, less its `Age`, and a day at most; an answer marked `private`, `no-store` or `no-cache`, or without `max-age`, is not kept. The Google APIs Terms of Service allow no cached copy longer than the cache header permits. A first check reads the cache first. A recheck (UC-09) asks the API without reading it, and keeps what it may. A cache that fails is passed by.
- **Failures (table 4.9).** A request that fails, times out or is answered with anything but 200 and JSON raises `FactCheckUnavailable`. The pipeline takes that, any other error of the lookup and a lookup that runs over its budget alike: it marks the post not searched, and the next daily recheck searches again.

Run by hand, with the key in `FACTCHECK_API_KEY` (never in a file of the repository):

```
python -m factcheck.fact_check "COVID-19 vaccines cause infertility"
```

The tests are in `factcheck/tests/` and need no key and no network: the HTTP session is a stand-in.
