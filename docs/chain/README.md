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

   It prints the address and the transaction. `--recorder 0x...` sets a different recorder.
3. `CHAIN_CONTRACT_ADDRESS` takes the address in the service's configuration (`config/prod.env` when it exists, a local `.env` otherwise). With `CHAIN_RPC_URL` set the backend uses `EthereumChain`; without it nothing is sent and the entries stay pending.
4. Verify the source on the explorer (Sepolia Etherscan, *Verify and publish*: a single Solidity file, compiler 0.8.26, optimization on with 200 runs, EVM version paris, the recorder's address as the constructor argument), so that readers see the code behind the events.
5. Record the address below.

| Environment | Contract | Recorder | Deployed |
|---|---|---|---|
| Sepolia (production) | not deployed yet | | |

## Checking the record

Anyone, with no key and no access to the database:

```bash
python tools/verify_audit.py --api https://<api> --rpc https://<sepolia node> --contract 0x<address> https://x.com/<user>/status/<id> --day 2026-11-07
```

The four steps of figure 4.14: (1) the post's history from the API, with its chain of `prev_hash`; (2) the post's `ScoreRecorded` events, read from the chain by `postKey`, field by field, with the seconds between each entry's time and its block's, and how long a pending entry has waited (more than two hours is listed as late, which fails no step); (3) each closed entry's hash recomputed from the history and the event's vote counts, which must equal both the history's `entry_hash` and the event's `entryHash`; (4) the Merkle log rebuilt day by day from `GET /audit/{day}`, back to the first anchor, each day's root and count equal to its `DayRecorded` event; every day has an anchor, so a day missing on the way fails the step. Step 2 shows the entry was recorded at that time and not changed since; step 3 that what the panel shows is what was hashed; step 4 that no closed entry was removed. The exit status is 0 when every step passes. The same steps run in `backend/tests/test_ethereum.py` against the contract on an in-process chain.
