# docs/chain — The audit trail on Sepolia (F11)

What goes on the chain, how a contract is deployed, and how anyone checks the record, from public data alone. System design 4.1.8; decision 0002 (D6), and decision 0004, which replaces its keyed pseudonym and its root of the whole history.

## The contract

`chain/CrowdTrustAudit.sol` emits events and keeps no storage: events are the cheapest record, and a check only needs to read them, by post or by day.

| | |
|---|---|
| `ScoreRecorded(bytes32 indexed postKey, uint8 trustIndex, uint8 machineScore, uint32 realVotes, uint32 fakeVotes, uint8 cause, uint64 at, bytes32 entryHash)` | One per closed history entry (FR-HS-6): the eight fields of table 4.7, nothing about accounts (NFR-PR-6). `recordBatch(Record[])` emits one per record; CrowdTrust sends 100 a transaction. `cause` is 1 first_check, 2 votes, 3 fact_check, 4 correction (4.2.5: a fact-check matched to the wrong post, undone by an administrator); the contract takes any `uint8`, so the fourth value needed no new deployment; `at` is Unix seconds. |
| `DayRecorded(uint32 indexed day, uint32 entryCount, bytes32 merkleRoot)` | One per day (FR-HS-7): `recordDay(day, entryCount, merkleRoot)`, `day` as YYYYMMDD in Asia/Kuala_Lumpur, the number of that day's leaves and the root of that day's own tree (below). A day the daily job missed is recorded by its next run, before the later days, so the events follow the dates. |
| `recorder` | The service's signing address, set at deployment and immutable; both functions `require(msg.sender == recorder)`. A new signing key means a new contract; the old one's events stay readable, and a check names the contract it reads. |

`postKey` is the post's pseudonym: 32 random bytes, made when the post document is first created and kept in it and in each of the post's history entries (4.1.8.5). Nothing derives it, so no key stands behind it. Only the database and its backups link a pseudonym to its post: once a post is erased, its document deleted and its entries rewritten as tombstones, the database no longer does, and a backup does until it is deleted or expires (C.3). At the end of the project the database and its backups are deleted, and with them every record's link to its post (NFR-PR-7). The history route shows each post's pseudonym, so whoever saved that pairing while the system ran can still make it (4.1.8.6).

Each day has a tree of its own (4.1.8.7, figure 4.13), the Merkle tree of RFC 6962: a leaf is `SHA-256(0x00 ‖ entry_hash)`, a node `SHA-256(0x01 ‖ left ‖ right)`, and the tree splits at the largest power of two below the number of leaves. A day's leaves are the closed entries and the tombstones whose `day` is that day, in (`post_key`, `seq`) order, so a root computed late equals one computed on time (C.7). A day without entries is recorded too, with 0 and the empty tree's root, the SHA-256 of the empty string. Each root is an event that cannot be changed, so a closed entry that is later changed or removed makes its day's rebuild fail; no proof joins one day's root to the next.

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

## Deploying a contract

1. A Sepolia account for the service, funded from a faucet. Its private key is the service's `CHAIN_PRIVATE_KEY` in Secret Manager (NFR-SC-6), and it deploys the contract too, so the recorder is the service's address.
2. From the repository root, with the key only in the environment. `read -rs` takes each value as it is pasted, and neither shows it nor keeps it in the shell's history:

   ```bash
   read -rs CHAIN_RPC_URL && export CHAIN_RPC_URL
   read -rs CHAIN_PRIVATE_KEY && export CHAIN_PRIVATE_KEY
   python chain/deploy.py
   unset CHAIN_PRIVATE_KEY CHAIN_RPC_URL
   ```

   It prints the address, the transaction and the block the transaction is in: the contract's deployment block, from which every read of its events starts (no event is older). Then it names the places that take the address and the block (steps 3 and 5). `--recorder 0x...` sets a different recorder. The script prints nothing before the receipt, which it waits five minutes for. A value left empty stops it before it connects, and nothing is sent. If it stops with an error or is interrupted, said in one line that leaves out the RPC URL, the deploying account's page on the explorer shows whether the deployment was sent. A contract creation of that day there, pending, or mined and successful, is the deployment: the script is not run again, since a second run sends a second one, and its address and block are on that page once it is mined. A creation that failed (the script says "the deployment reverted") or was dropped made no contract, and the script is run again. With none listed, the page is reloaded a few minutes later first, since the explorer can list a pending transaction late.
3. `CHAIN_CONTRACT_ADDRESS` takes the address in the service's configuration (`config/prod.env` when it exists, a local `.env` otherwise). With `CHAIN_RPC_URL` set the backend uses `EthereumChain`; without it nothing is sent and the entries stay pending.
4. Verify the source on the explorer, so that readers see the code behind the events: Sepolia Etherscan, *Verify and publish* on the new address's page, *Compiler Type* Solidity (Standard-Json-Input), *Compiler Version* v0.8.26+commit.8a97fa7a, *License Type* MIT. The file uploaded is a standard JSON input, `{"language": "Solidity", "sources": {"CrowdTrustAudit.sol": {"content": ...}}, "settings": ...}`, with the source as the content and the artifact's settings. The constructor argument is the recorder's address, which the explorer reads from the transaction. The single-file form has no field for the metadata hash, so the bytes it compiles do not match. A contract deployed from the same artifact for the same recorder has the same creation code and accepts the same upload: check that the page is the new address's, and afterwards that its *Contract* tab shows the source.
5. Add the contract's row to the table below, "in use" as its last day; the row of the contract it replaces says "replaced on" the day of the change until its last day is known (below). Its deployment block goes into `config/prod.env` as `CHAIN_FIRST_BLOCK`, in the same change as `CHAIN_CONTRACT_ADDRESS`: the nightly audit check reads the contract in use from that block. The root `README.md` links to the same contract, and its check command reads it from the same block. `tests/deploy/test_contract_in_use.py` holds the table, `README.md` and `config/prod.env` to one another, with one row in use.

## The contracts

One contract at a time (4.2.5.4): the service records on the one `CHAIN_CONTRACT_ADDRESS` names. The recorder is immutable (table 4.14, R16), so a new signing key or a database restore means a new contract (below), and the old one's events stay valid for the days they cover. One row per contract, oldest first. A contract's first day is the day of its first `DayRecorded` event, and its last day the day before the next contract's first; the contract in use has no last day yet, and its row says "in use". A replaced contract's row says "replaced on" the day of the change until the next contract's first `DayRecorded` is mined.

| Environment | Contract | Recorder | Deployed | Deployment block | First day whose root it holds | Last day it served | Why it replaced the one before |
|---|---|---|---|---|---|---|---|
| Sepolia (production) | [`0x925751B684f7fF703119dC94D845B8E4E6374E37`](https://sepolia.etherscan.io/address/0x925751B684f7fF703119dC94D845B8E4E6374E37) | `0x84699c486E2a74b29E4e316874De2ccE4B283968` | 2026-12-01 | [12249651](https://sepolia.etherscan.io/tx/0x97fc71bc58ae00719e63581cf84b144b2fdfd2354f283965800a6ce94db6548e) | 2026-12-01, the first day | in use | (the first contract) |

## Checking the record

Anyone, with no key and no access to the database, checks one post and one day against one contract:

```bash
python tools/verify_audit.py --api https://<api> --rpc https://<sepolia node> --contract 0x<address> --from-block <its deployment block> https://x.com/<user>/status/<id> --day 2026-11-07
```

The input is the post, as its link or its ID (`x:<status id>`, or `text:<SHA-256>` for a pasted text, as in the address of its result), and optionally the day whose root step 4 checks, a Malaysian date (`--day`; yesterday when it is left out). The four steps of figure 4.9 (4.1.8.2):

1. The post's history from the API (`GET /posts/{id}/history`).
2. The post's `ScoreRecorded` events, read from the chain by its `postKey`, each compared with its entry field by field, with the seconds between the entry's time and its block's, and how long a pending entry has waited (more than two hours is listed as late, which fails no step).
3. Each closed entry's hash recomputed from the history and the event's vote counts; it must equal both the history's `entry_hash` and the event's `entryHash`. And the chain: each entry's `prev_hash` must be the hash of the entry before it, 64 zeros for the first.
4. The day's tree rebuilt from that day's leaves alone (`GET /audit/{day}`): its root and count must equal the day's anchor and the day's `DayRecorded` event. The script reads every `DayRecorded` the contract holds for the day, and the service records a day's root once on a contract, so a contract that holds more than one root for the day fails the step ("this contract holds N roots for the day, and the service records one"). An erased leaf, a removed post's tombstone, counts by its place in the list, and the step says how many the day has, so a lawful erasure is not taken for tampering. A day whose root is not on the chain yet is reported as pending and fails nothing; a day without an anchor fails: it is not closed yet.

Step 2 shows the entry was recorded at that time and not changed since; step 3 that what the panel shows is what was hashed; step 4 that no closed entry of the day was removed. The exit status is 0 when every step passes and 1 otherwise. The same steps run in `backend/tests/test_ethereum.py` against the contract on an in-process chain.

The script reads one contract a run (4.2.5.4). An entry, or the day's root, whose event the contract does not hold is looked up by its transaction: one the node places on another contract is printed as "recorded on another contract", with that contract's address, and fails no step, since the run against that contract checks it; a transaction the node does not know, or one sent to this contract without its event, fails. Each contract is so checked on its own, from its own deployment block, for the days of its row in the table above.

The events are read from `--from-block`, the contract's deployment block in the table above, to the latest block, in spans of `--span` blocks, one query each (`EthereumChain` in `backend/adapters/ethereum.py`; the default span is 2,000). A hosted node caps the blocks of one query at a number that depends on the provider and the plan: from 5 to 10,000 on the plans read on 30 November 2026, and the provider's own documentation says which. One read serves both events: each query asks for `ScoreRecorded` and `DayRecorded` together, and the client keeps what it read and later reads only the blocks added since, so `tools/verify_audit.py` and `tools/lost_entries.py` read each block once. A node also limits how much an account asks a second, so the queries start at least `--interval` seconds apart (default 1: on the plan in use a log query counts as 255 of the 500 credits a second that the whole account has, and the service shares them). A query the node refuses for its rate (HTTP 429) or fails (HTTP 5xx) is asked again, twenty times in all at most, after pauses drawn around 1, 2, 4 and 8 seconds and then 15, never shorter than the node's `Retry-After`; a node that asks for more than a minute is not waited for. The tool's output has a line for each query that was refused before it was answered, with the number of refusals. The attempts are many because a node can refuse at random: on 12 December 2026 the node in use refused 128 of 255 log queries sent from three of GitHub's machines, which run the nightly check, at one query every 0.25 to 2 seconds, and none of the calls the service makes to it. Such a node answers once it is asked often enough, and fewer queries mean fewer refusals: the same node takes 10,000 blocks a query, so the nightly check asks for that many (`CHAIN_LOG_SPAN` in `config/prod.env`). Any other refused query, or the last refusal, fails the read, and the tool then says so and names the span it used: a smaller `--span` answers a range the node refuses, a longer `--interval` a node that keeps refusing for its rate, and another network or node one that refuses at any interval. A read is as many queries as the blocks from the deployment block to the latest one divided by the span: Sepolia adds about 7,200 blocks a day, so half a year is about 1,300,000 blocks, 648 queries at the default span and 260,000 at a span of 5, and a plan capped at a handful of blocks cannot read months of history in reasonable time.

A first block later than the deployment hides the events before it: the check then fails on the entries and the days whose event it cannot find, and the list of lost entries is short. Block 0 is no safe fallback: from it a read of Sepolia is thousands of queries, and a node that has dropped Sepolia's oldest history refuses a query that starts that early, whatever the span. Use the deployment block. A plan that serves only recent blocks (one without archive data) refuses the older spans whatever their width: a smaller `--span` does not help there, and the record is read through another node.

## After a restore or a new signing key

The recorder is immutable, so a new signing key means a new contract. So does a database restore (4.2.5.4): a restored database is older than the chain, its history sequence numbers go back, and what it records from then on would not connect to what the old contract holds. Verification does not join the two. The old contract's events stay valid for the days they cover, and each contract is checked on its own, for the days of its row. The whole procedure is in `docs/runbook.md`, sections 4 and 10; in short, in maintenance mode, so that nothing is recorded meanwhile:

1. The new contract is deployed and its source verified, as above.
2. One pull request changes `CHAIN_CONTRACT_ADDRESS` and `CHAIN_FIRST_BLOCK` in `config/prod.env` together, to the new contract's address and deployment block, adds its row to the table, "in use" as its last day, with the old row "replaced on" the day of the change, and points the root `README.md`'s link and check command at the new contract and its block. Its merge deploys revisions that record on the new contract, and the nightly audit check reads the new contract alone from then on.
3. The new contract's first day is the day of its first `DayRecorded` event, and the old contract's last day the day before it. Once that event is mined (the contract's page on the explorer lists its events), both days go into the table, the old contract's in place of "replaced on".
4. The old contract is checked on its own, from its own deployment block, with a day it holds (below).

After a restore the jobs go on as before. The daily job anchors the days after the newest anchor the restored database holds, each from its own leaves, and their roots go to the new contract, with any root the backup held unsent, every entry pending in the backup and every entry written since. A transaction that was in flight in the backup is settled from its receipt, found by its hash on the old contract, so its entries carry the old contract's transaction. Nothing is sent twice to one contract. `backend/tests/test_restore.py` runs the whole sequence on an in-process chain with two contracts.

What a reader of the chain then sees:

- two contracts, each the record of the days of its row in the table above;
- on the old contract, the entries and the roots it recorded between the backup and the restore. The entries the restored database does not hold are lost: their scores and vote totals are in the events; who voted is not, and cannot be recovered. The new contract holds the restored database's roots of those days. A day with an entry the restore lost among its leaves gets another root there, and its root on the old contract is superseded: against the old contract that day fails step 4, since the old root counts what the restore lost. A day whose leaves the restore did not change gets the same root on both contracts, and passes step 4 on either;
- an entry, or a day's root, recorded on the other contract than the one checked, which the check prints as recorded there, with that contract's address, and which fails nothing.

After the restore the administrator lists the lost entries and the superseded days, with the RPC node the service uses in the environment, pasted as above (it reads only and needs no signing key):

```bash
read -rs CHAIN_RPC_URL && export CHAIN_RPC_URL
python tools/lost_entries.py --env config/prod.env --contract 0x<old> --from-block <its deployment block> --since <the backup's day>
```

It prints each lost entry (day, time, the post's pseudonym, the Trust Index, the machine score, the Real and Fake counts, the cause and the transaction), then the days from `--since` on whose root the new contract will hold instead, each day compared with that day's anchor alone.

Run before the jobs go on again, it can list more than the restore lost: an entry the backup holds open is listed until the daily job closes it, and a day the restored database has no anchor of until the daily job anchors it. Closed, an entry that took no vote after the backup has the hash the old contract holds, since the closing time is not hashed; anchored, a day whose leaves the restore did not change has the old contract's root. Both then drop out, and the lists only shrink. So it is run once more once the daily job has run on the new contract (at 00:10, the first night after the routes reopen), and that run's lists are the ones the incident record keeps (`docs/runbook.md`, section 10).

Once the new contract holds a day's root, each contract is checked on its own, a run each, from its own deployment block: the old one with a day before the backup, the new one with a day from its first day on.

```bash
python tools/verify_audit.py --api https://<api> --rpc https://<sepolia node> --contract 0x<old> --from-block <the old contract's deployment block> https://x.com/<user>/status/<id> --day <a day before the backup>
python tools/verify_audit.py --api https://<api> --rpc https://<sepolia node> --contract 0x<new> --from-block <the new contract's deployment block> https://x.com/<user>/status/<id> --day <a day from its first day on>
```

`--span` works as in the check above. The nightly audit check (`.github/workflows/audit-nightly.yml`) reads the contract in use alone, `CHAIN_CONTRACT_ADDRESS` from `CHAIN_FIRST_BLOCK`, its deployment block; what the example post or the day has on an earlier contract it prints as recorded there, and fails nothing.
