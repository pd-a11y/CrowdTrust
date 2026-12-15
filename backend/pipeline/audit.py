"""The audit trail of system design 4.1.8: a history entry's canonical form and hash, and the
RFC 6962 Merkle tree of one day's closed entries that the day's anchor commits to.

Everything here is a function of public standards (RFC 8785 JSON canonicalisation, SHA-256,
RFC 6962), so an outsider can recompute every value with no software of ours. The chain
records the hash of each closed entry (FR-HS-6) and, once a day, the root of the tree of that
day's own closed entries (FR-HS-7; one tree a day, figure 4.13); nothing about accounts or voters
goes in (NFR-PR-6).
"""

import hashlib
import json
from datetime import datetime

# The version of the canonical form, the `v` field of table 4.7.
VERSION = 1
# The prev_hash of a post's first entry.
ZERO = "0" * 64
# How the chain encodes the cause (table 4.7): a correction (4.2.5) is 4.
CAUSES = {"first_check": 1, "votes": 2, "fact_check": 3, "correction": 4}
# MTH of the empty tree, SHA-256 of the empty string: the root of a day without entries (4.1.8.7).
EMPTY_ROOT = hashlib.sha256(b"").digest()


# ---------------------------------------------------------------- entries (table 4.7, upper half)


def unix_seconds(iso_time: str) -> int:
    """The entry's `at` as the chain carries it: whole UTC seconds."""
    return int(datetime.fromisoformat(iso_time.replace("Z", "+00:00")).timestamp())


def audit_fields(entry: dict, key: str) -> dict:
    """The twelve fields of table 4.7, from a history document and the post's pseudonym. Nothing
    else the document holds is hashed: its params_version (4.1.4.7), its closing time and its
    chain fields are kept beside the canonical form, which stays at version 1."""
    return {
        "v": VERSION,
        "post_key": key,
        "seq": entry["seq"],
        "cause": entry["cause"],
        "before": entry["before"],
        "after": entry["after"],
        "machine": entry["machine"],
        "real_votes": entry["real_votes"],
        "fake_votes": entry["fake_votes"],
        "at": unix_seconds(entry["at"]),
        "day": entry["day"],
        "prev_hash": entry["prev_hash"],
    }


def canonical(fields: dict) -> bytes:
    """RFC 8785: keys sorted by code point, no whitespace, UTF-8, integers without a fraction."""
    return json.dumps(
        fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def entry_hash(fields: dict) -> str:
    """SHA-256 of the canonical form, 64 hex characters: the `entryHash` on the chain."""
    return hashlib.sha256(canonical(fields)).hexdigest()


# ---------------------------------------------------------------- the day's tree (RFC 6962 §2.1)


def leaf_hash(entry_hash_hex: str) -> bytes:
    """SHA-256(0x00 ‖ entry_hash): the leaf. The prefix keeps a node from posing as a leaf."""
    return hashlib.sha256(b"\x00" + bytes.fromhex(entry_hash_hex)).digest()


def node_hash(left: bytes, right: bytes) -> bytes:
    """SHA-256(0x01 ‖ left ‖ right): an inner node."""
    return hashlib.sha256(b"\x01" + left + right).digest()


def split_point(n: int) -> int:
    """The largest power of two smaller than n (n ≥ 2): where RFC 6962 splits a tree of n leaves."""
    return 1 << ((n - 1).bit_length() - 1)


def merkle_root(leaves: list[bytes]) -> bytes:
    """MTH by its recursive definition, over one day's leaf hashes in their order; odd nodes are
    never duplicated, and a day without leaves has EMPTY_ROOT. Each day's tree is built from that
    day's leaves alone, so no root reads another day's (4.1.8.7, figure 4.13)."""
    if not leaves:
        return EMPTY_ROOT
    if len(leaves) == 1:
        return leaves[0]
    k = split_point(len(leaves))
    return node_hash(merkle_root(leaves[:k]), merkle_root(leaves[k:]))
