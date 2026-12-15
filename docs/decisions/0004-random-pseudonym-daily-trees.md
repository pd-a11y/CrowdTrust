# 0004 — A random pseudonym, a tree a day, one contract at a time

- Status: accepted
- Date: 2026-12-15
- Decided by: Extension and Backend Lead

## Context

Decision 0002 (D6) put the HMAC-SHA256 of the post ID on the chain as the post's pseudonym, under a key kept in Secret Manager and destroyed at the end of the project, and recorded once a day a Merkle root of the whole history. The final system design keeps the chain, the scheduled batches and the other fields of each record, and changes three things (4.1.8): the pseudonym is no longer derived from the post ID (4.1.8.5), each day has a Merkle tree of its own (4.1.8.7, figure 4.13), and the outsider's check reads one contract at a time (4.2.5.4).

A keyed pseudonym is one more secret to guard, to rotate and to destroy in the right order: whoever holds the key can compute the pseudonym of any post ID and find its records. A root of the whole history carries the tree's state from one day to the next, and each new root needs a proof that it extends the one before, as the tree heads of a Certificate Transparency log do. And a restore or a new signing key already means a new contract (the recorder is immutable, table 4.14, R16): a check that joins the old contract and the new one needs the day on which one ends and the other begins, carried in the configuration and in every check.

## Options

| Option | Pros | Cons |
|---|---|---|
| A. As in 0002: a keyed hash of the post ID, a root of the whole history, a check across contracts | Already built | A key to guard and destroy last; the tree's state kept from day to day; consistency proofs; a first day carried with each contract |
| B. A random `post_key` kept with the post, a tree a day, one contract a check (chosen) | No key behind the pseudonym; the daily job reads one day; a late root equals an on-time one; each contract checked on its own | The database and its backups link each record to its post until they are deleted; a pseudonym seen beside its post ID stays linked for whoever saw it |
| C. The post ID itself on the chain | Simplest; nothing to keep | Every record names its post for good, so neither a removal nor the end of the project can unlink it (NFR-PR-7) |

## Decision

B. A pseudonym that nothing derives needs no key, and a tree a day needs no state and no proof between days.
- A post's pseudonym, `post_key`, is 32 random bytes, made when the post document is first created and kept in the post document and in each of the post's history entries.
- One Merkle tree a day (RFC 6962): its leaves are the closed entries and the tombstones whose day is that day, in (`post_key`, `seq`) order. A day without entries is recorded with 0 and the empty tree's root.
- One contract at a time: the service records on the contract its configuration names, and a check reads one contract, from its deployment block. What it finds recorded on another contract it reports, and a run against that contract checks it.

## Consequences

- No pseudonym key to guard, rotate or destroy: the service has three secrets, the signing key, the node's address and the fact-check key.
- The database and its backups are what links a record on the chain to its post: an erased post's document is deleted and its entries become tombstones, and at the end of the project the database and its backups are deleted (`docs/decommissioning.md`). Whoever saved a post's pseudonym beside its post ID while the system ran can still pair them (4.1.8.6).
- A late root equals an on-time one, since a day's leaves are fixed by their day. Each root is an event that cannot be changed, so there are no consistency proofs, and the daily job reads only that day's entries and that day's anchor.
- A restore or a new signing key means a new contract, checked on its own; the old contract's events stay valid for the days they cover. `docs/chain/README.md` lists every contract with its deployment block and the days it holds.
- The development data recorded under 0002's design are cleared at the cut-over to this one, and what is recorded from then on goes to a new contract.
