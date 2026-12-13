# docs/chain — The audit trail on Sepolia (F11)

What goes on the chain, how the contract is deployed, and how anyone checks the record, from public data alone. System design 4.1.8 and decision 0002 (D6).

## The contract

`chain/CrowdTrustAudit.sol` emits events and keeps no storage: events are the cheapest record, and a check only needs to read them, by post or by day.

| | |
|---|---|
| `ScoreRecorded(bytes32 indexed postKey, uint8 trustIndex, uint8 machineScore, uint32 realVotes, uint32 fakeVotes, uint8 cause, uint64 at, bytes32 entryHash)` | One per closed history entry (FR-HS-6): the eight fields of table 4.7, nothing about accounts (NFR-PR-6). `recordBatch(Record[])` emits one per record; CrowdTrust sends 100 a transaction. `cause` is 1 first_check, 2 votes, 3 fact_check, 4 correction (4.2.5: a fact-check matched to the wrong post, undone by an administrator); the contract takes any `uint8`, so the fourth value needed no new deployment; `at` is Unix seconds. |
| `DayRecorded(uint32 indexed day, uint32 entryCount, bytes32 merkleRoot)` | One per day (FR-HS-7): `recordDay(day, entryCount, merkleRoot)`, `day` as YYYYMMDD in Asia/Kuala_Lumpur, the root over every entry closed up to the end of that day. A day the daily job missed is recorded by its next run, before the later days, so the events follow the dates. |
| `recorder` | The service's signing address, set at deployment and immutable; both functions `require(msg.sender == recorder)`. Rotating the key means a new contract; the old one's events stay readable, and a check names the contract it reads. |

`postKey` is `HMAC-SHA256(key, post_id ‖ k_post)`: the key lives in Secret Manager and the per-post `k_post` in the database, so without them no event can be tied to a post, and once the key is destroyed at the end of the project none ever can (NFR-PR-7).

Gas, measured on an in-process chain (eth-tester, py-evm) with the committed bytecode: deployment 290,800; `recordBatch` 26,985 for one record, 73,677 for ten, 540,585 for a hundred, about 5,400 a record once the 21,000 of a transaction is shared; `recordDay` 24,043. A batch of a hundred is under a fiftieth of a 30 M block. Decision 0002 estimated 2,900 a record from the event's data alone; the calldata of each record is the rest.

`backend/tests/test_contract_batch.py` measures `recordBatch` again on every run, from the `gasUsed` of each receipt, and prints it (`pytest backend/tests/test_contract_batch.py -s`): with records whose pseudonym and hash are 32 bytes of hash-like data and whose other fields vary, 27,345 for one record and 577,641 for a hundred, 5,776 a record, or 5,559 for each record after the first. A calldata byte costs 16 gas when it is not zero and 4 when it is, so records with fewer zero bytes cost more than the ones above. The test asserts that the hundred are mined in one transaction, each record emitted as given; there they use under a fiftieth of the block's limit (30,029,122 on eth-tester).

Sepolia's prices are others since the Glamsterdam upgrade, active there since 6 October 2026: a higher floor for calldata (EIP-7976) and a price by the byte for deployed code (EIP-8037). The deployment used 1,892,644 gas (its receipt). `eth_estimateGas` on the deployed contract, asked on 1 December 2026 with records like the test's and nothing sent, gave 36,098 for one record and 1,672,076 for a hundred, 16,525 for each record after the first, and 21,566 for `recordDay`. A batch of a hundred is under a hundredth of the block's limit there (199,804,689).

## How the service sends

- One transaction at a time. The two chain jobs share one lease, and the transaction in flight is kept in their registration (`checks/running__job:chain`), saved with its hash before it is broadcast, so a run that stops anywhere leaves the hash for the next run to ask about. Only once it is settled does a run sign another.
- The batch job, about every 15 minutes, sends one transaction a run: a day's root not recorded yet, oldest first, if there is one; otherwise up to 100 closed entries waiting for the chain, oldest first. The daily job, at 00:10, anchors every finished day not anchored yet and sends the days' roots in date order, one at a time, each waited for before the next; the vote entries it closes go with the next batch.
- Two confirmations. A run waits up to three minutes for the transaction's receipt, asking every five seconds; an entry, or a day, is `on_chain` only once the block that holds its transaction has one more block after it. A transaction still waiting is asked about first by the next run; one not mined within 30 minutes is replaced with the same nonce and fees a quarter higher; one that reverted is sent again, its entries never having been marked.
- A node that says the nonce is used is not answered with a new transaction at once: the receipts of every hash the transaction had are asked for first, since the transaction may have been mined meanwhile, and only when none is found is it signed with a fresh nonce. Each entry so gets one event, and each day one `DayRecorded`.

## The artifact

`CrowdTrustAudit.json` holds the ABI, the creation bytecode, the deployed bytecode, the compiler (`solc 0.8.26`), the settings (optimizer on, 200 runs, EVM `paris`, no metadata hash in the bytecode, so the same source gives the same bytes) and the source's SHA-256. `python chain/compile.py` rebuilds it, and `backend/tests/test_contract_source.py` (marked `slow`) checks it against the source. The backend reads the ABI from this file, so the file ships with the service.

## Deploying, once per environment

1. A Sepolia account for the service, funded from a faucet. Its private key is the service's `CHAIN_PRIVATE_KEY` in Secret Manager (NFR-SC-6), and it deploys the contract too, so the recorder is the service's address.
2. From the repository root, with the key only in the environment:

   ```bash
   CHAIN_RPC_URL=https://... CHAIN_PRIVATE_KEY=0x... python chain/deploy.py
   ```

   It prints the address and the transaction. `--recorder 0x...` sets a different recorder. The transaction is in a block, which the explorer's page of that transaction shows: it is the contract's deployment block, from which every read of its events starts (no event is older).
3. `CHAIN_CONTRACT_ADDRESS` takes the address in the service's configuration (`config/prod.env` when it exists, a local `.env` otherwise). With `CHAIN_RPC_URL` set the backend uses `EthereumChain`; without it nothing is sent and the entries stay pending.
4. Verify the source on the explorer (Sepolia Etherscan, *Verify and publish*: a single Solidity file, compiler 0.8.26, optimization on with 200 runs, EVM version paris, the recorder's address as the constructor argument), so that readers see the code behind the events.
5. Record the address and the deployment block below. The first contract's block also goes into `config/prod.env` as `CHAIN_FIRST_BLOCK`: the nightly audit check reads the events from it.

One row per contract, oldest first. The recorder is immutable (table 4.14, R16), so a new signing key or a database restore means a new contract; the first contract holds the roots from the first day, and each later one from the day in its row on. The old contract's events stay valid for the days before that.

| Environment | Contract | Recorder | Deployed | Deployment block | First day whose root it holds | Why it replaced the one before |
|---|---|---|---|---|---|---|
| Sepolia (production) | [`0x925751B684f7fF703119dC94D845B8E4E6374E37`](https://sepolia.etherscan.io/address/0x925751B684f7fF703119dC94D845B8E4E6374E37) | `0x84699c486E2a74b29E4e316874De2ccE4B283968` | 2026-12-01 | [12249651](https://sepolia.etherscan.io/tx/0x97fc71bc58ae00719e63581cf84b144b2fdfd2354f283965800a6ce94db6548e) | 2026-12-01, the first day | (the first contract) |

## Checking the record

Anyone, with no key and no access to the database:

```bash
python tools/verify_audit.py --api https://<api> --rpc https://<sepolia node> --contract 0x<address> --from-block <its deployment block> https://x.com/<user>/status/<id> --day 2026-11-07
```

The four steps of figure 4.14: (1) the post's history from the API, with its chain of `prev_hash`; (2) the post's `ScoreRecorded` events, read from the chain by `postKey`, field by field, with the seconds between each entry's time and its block's, and how long a pending entry has waited (more than two hours is listed as late, which fails no step); (3) each closed entry's hash recomputed from the history and the event's vote counts, which must equal both the history's `entry_hash` and the event's `entryHash`; (4) the Merkle log rebuilt day by day from `GET /audit/{day}`, back to the first anchor, each day's root and count equal to its `DayRecorded` event; every day has an anchor, so a day missing on the way fails the step. Step 2 shows the entry was recorded at that time and not changed since; step 3 that what the panel shows is what was hashed; step 4 that no closed entry was removed. The exit status is 0 when every step passes. The same steps run in `backend/tests/test_ethereum.py` against the contract on an in-process chain.

The events are read from `--from-block`, the contract's deployment block in the table above, to the latest block, in spans of `--span` blocks, one query each (`EthereumChain` in `backend/adapters/ethereum.py`; the default span is 2,000). A hosted node caps the blocks of one query at a number that depends on the provider and the plan: from 5 to 10,000 on the plans read on 30 November 2026, and the provider's own documentation says which. One read serves both events: each query asks for `ScoreRecorded` and `DayRecorded` together, and the client keeps what it read and later reads only the blocks added since, so `tools/verify_audit.py` and `tools/lost_entries.py` read each block once per contract. A node also limits how much an account asks a second, so the queries start at least `--interval` seconds apart (default 1: on the plan in use a log query counts as 255 of the 500 credits a second that the whole account has, and the service shares them). A query the node refuses for its rate (HTTP 429) or fails (HTTP 5xx) is asked again, twenty times in all at most, after pauses drawn around 1, 2, 4 and 8 seconds and then 15, never shorter than the node's `Retry-After`; a node that asks for more than a minute is not waited for. The tool's output has a line for each query that was refused before it was answered, with the number of refusals. The attempts are many because a node can refuse at random: on 12 December 2026 the node in use refused 128 of 255 log queries sent from three of GitHub's machines, which run the nightly check, at one query every 0.25 to 2 seconds, and none of the calls the service makes to it. Such a node answers once it is asked often enough, and fewer queries mean fewer refusals: the same node takes 10,000 blocks a query, so the nightly check asks for that many (`CHAIN_LOG_SPAN` in `config/prod.env`). Any other refused query, or the last refusal, fails the read, and the tool then says so and names the span it used: a smaller `--span` answers a range the node refuses, a longer `--interval` a node that keeps refusing for its rate, and another network or node one that refuses at any interval. A read is as many queries as the blocks from the deployment block to the latest one divided by the span: Sepolia adds about 7,200 blocks a day, so half a year is about 1,300,000 blocks, 648 queries at the default span and 260,000 at a span of 5, and a plan capped at a handful of blocks cannot read months of history in reasonable time.

A first block later than the deployment hides the events before it: the check then fails on the entries and the days whose event it cannot find, and the list of lost entries is short. Block 0 is no safe fallback: from it a read of Sepolia is thousands of queries, and a node that has dropped Sepolia's oldest history refuses a query that starts that early, whatever the span. Use the deployment block. A plan that serves only recent blocks (one without archive data) refuses the older spans whatever their width: a smaller `--span` does not help there, and the record is read through another node.

## After a database restore

A restored database is older than the chain (4.2.5): its history sequence numbers and its count of leaves go back to the backup's moment. The restore is done in maintenance mode, and the contract is replaced before the routes open again, so that nothing recorded after the restore lands beside what the old contract recorded after the backup.

What the service does, unchanged by the restore: the Merkle log is not restarted. The daily job goes on from the last anchor the restored database holds, so the new contract's first `DayRecorded` continues that anchor's count. The new contract's first day is the day after the last one whose root the old contract holds as the database has it: usually the day after the backup's last anchor, and earlier when the backup held anchors whose roots had not been sent yet (those roots go to the new contract). A transaction that was in flight in the backup is settled from its receipt, which is found by its hash on whichever contract it went to, so its entries carry the old contract's transaction. Every entry pending in the backup, every entry written after the restore and every day from the first new day on go to the new contract. `backend/tests/test_restore.py` runs the whole sequence on an in-process chain with two contracts.

What a reader of the chain then sees:

- two contracts, each holding the days of its row in the table above;
- an overlap: from the new contract's first day on, the old contract also holds the entries and roots it recorded between the backup and the restore. Entries that were pending in the backup were recorded on both; the roots of those days differ, since the restored database lacks the lost entries;
- the lost entries: `ScoreRecorded` events on the old contract that no history entry has any more. Their scores and vote totals are in the events; who voted is not, and cannot be recovered.

After the restore the administrator lists them (before the jobs run again or after: the answers are the same), with the RPC node the service uses in the environment (it reads only and needs no key):

```bash
CHAIN_RPC_URL=https://... python tools/lost_entries.py --env config/prod.env --contract 0x<old> --from-block <its deployment block> --since <the backup's day>
```

It prints each lost entry (day, time, the post's pseudonym, the Trust Index, the machine score, the Real and Fake counts, the cause and the transaction), the days whose roots the new contract will hold instead, and the new contract's first day, which goes into its row above.

The check then names both contracts, in order, the later one with its first day:

```bash
python tools/verify_audit.py --api https://<api> --rpc https://<sepolia node> --contract 0x<old> --contract 0x<new>@<first day> --from-block <the old contract's deployment block> https://x.com/<user>/status/<id> --day <day>
```

One `--from-block` serves both contracts: the first contract's deployment block. The new contract has no events before its own deployment, so reading it from the old one's block only costs empty queries. `--span` works as in the check above.

Steps 2 and 3 find each entry's event on whichever contract holds it; step 4 takes each day's root from the contract whose row covers it. The old contract's entries that are no longer in the history and its superseded roots are printed after the steps, as `restore:` lines, and fail nothing. With only one of the two contracts the check fails, on the entries and the days the other holds.

The nightly audit check (`.github/workflows/audit-nightly.yml`) names the same contracts. In the pull request that sets the new `CHAIN_CONTRACT_ADDRESS`, `CHAIN_AUDIT_CONTRACTS` in `config/prod.env` takes every `--contract` value above, in order, separated by spaces: `0x<old> 0x<new>@<first day>`. `python infra/config.py check` refuses a list whose last address is not `CHAIN_CONTRACT_ADDRESS`. While the key is empty the check names the contract in use alone. A new signing key means a new contract too, and the same line. `CHAIN_FIRST_BLOCK` does not change: it stays the first contract's deployment block, which serves every contract.
