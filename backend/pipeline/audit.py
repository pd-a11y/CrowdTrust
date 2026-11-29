"""The audit trail of system design 4.1.8: a history entry's canonical form and hash, the post's
pseudonym, and the RFC 6962 Merkle log of the closed entries that the daily anchors commit to.

Everything here is a function of public standards (HMAC-SHA256, RFC 8785 JSON canonicalisation,
SHA-256, RFC 6962), so an outsider can recompute every value with no software of ours. The chain
records the hash of each closed entry (FR-HS-6) and, once a day, the root of the log of all closed
entries (FR-HS-7); nothing about accounts or voters goes in (NFR-PR-6).
"""

import hashlib
import hmac
import json
from dataclasses import dataclass, field
from datetime import datetime

# The version of the canonical form, the `v` field of table 4.7.
VERSION = 1
# The prev_hash of a post's first entry.
ZERO = "0" * 64
# How the chain encodes the cause (table 4.7): a correction (4.2.5) is 4.
CAUSES = {"first_check": 1, "votes": 2, "fact_check": 3, "correction": 4}
# MTH of the empty log: SHA-256 of nothing.
EMPTY_ROOT = hashlib.sha256(b"").digest()


# ---------------------------------------------------------------- entries (table 4.7, upper half)


def post_key(hmac_key: str, post_id: str, k_post: str) -> str:
    """HMAC-SHA256(hmac_key, post_id ‖ k_post), 64 hex characters: the post's pseudonym.

    Both keys are needed: without the post's k_post, or after the HMAC key is destroyed, no one can
    tell which post a record belongs to (NFR-PR-7).
    """
    message = (post_id + k_post).encode("utf-8")
    return hmac.new(hmac_key.encode("utf-8"), message, hashlib.sha256).hexdigest()


def unix_seconds(iso_time: str) -> int:
    """The entry's `at` as the chain carries it: whole UTC seconds."""
    return int(datetime.fromisoformat(iso_time.replace("Z", "+00:00")).timestamp())


def audit_fields(entry: dict, key: str) -> dict:
    """The twelve fields of table 4.7, from a history document and the post's pseudonym."""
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


# ---------------------------------------------------------------- the Merkle log (RFC 6962 §2.1)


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
    """MTH by its recursive definition, over leaf hashes; odd nodes are never duplicated."""
    if not leaves:
        return EMPTY_ROOT
    if len(leaves) == 1:
        return leaves[0]
    k = split_point(len(leaves))
    return node_hash(merkle_root(leaves[:k]), merkle_root(leaves[k:]))


@dataclass
class MerkleLog:
    """A log of `count` leaves as the roots of its perfect subtrees, largest first.

    The subtree sizes are the 1 bits of `count`, so a new leaf only ever joins on the right and the
    earlier leaves keep their place: a day's root is a function of the previous day's subtrees and
    the day's new leaves (4.2.4). `day_anchors` keeps this list, at most log2(n) hashes.
    """

    count: int = 0
    subtrees: list[bytes] = field(default_factory=list)

    @classmethod
    def from_hex(cls, count: int, hashes: list[str]) -> "MerkleLog":
        return cls(count, [bytes.fromhex(h) for h in hashes])

    def to_hex(self) -> list[str]:
        return [h.hex() for h in self.subtrees]

    def append(self, leaf: bytes) -> None:
        self.subtrees.append(leaf)
        size = 1
        # Merge while the subtree to the left has the same size: the carry chain of count + 1.
        while self.count & size:
            right = self.subtrees.pop()
            left = self.subtrees.pop()
            self.subtrees.append(node_hash(left, right))
            size <<= 1
        self.count += 1

    def root(self) -> bytes:
        """The right fold of the subtree roots, which is MTH's split at the largest power of two."""
        if not self.subtrees:
            return EMPTY_ROOT
        acc = self.subtrees[-1]
        for left in reversed(self.subtrees[:-1]):
            acc = node_hash(left, acc)
        return acc


def consistency_proof(m: int, leaves: list[bytes]) -> list[bytes]:
    """PROOF(m, D[n]), RFC 6962 §2.1.2: the first m leaves are a prefix of all n (0 < m ≤ n)."""
    if not 0 < m <= len(leaves):
        raise ValueError("0 < m <= n")
    return _subproof(m, leaves, True)


def _subproof(m: int, leaves: list[bytes], known_root: bool) -> list[bytes]:
    n = len(leaves)
    if m == n:
        return [] if known_root else [merkle_root(leaves)]
    k = split_point(n)
    if m <= k:
        return _subproof(m, leaves[:k], known_root) + [merkle_root(leaves[k:])]
    return _subproof(m - k, leaves[k:], False) + [merkle_root(leaves[:k])]


def verify_consistency(
    first: int, second: int, first_root: bytes, second_root: bytes, proof: list[bytes]
) -> bool:
    """RFC 6962 §2.1.4, in the form RFC 9162 §2.1.4.2 gives: does the log of `second` leaves with
    root `second_root` extend the log of `first` leaves with root `first_root`?
    """
    if first == second:
        return proof == [] and first_root == second_root
    if first == 0:
        return proof == []
    if first > second or not proof:
        return False
    path = list(proof)
    if first & (first - 1) == 0:
        path.insert(0, first_root)
    fn, sn = first - 1, second - 1
    while fn & 1:
        fn >>= 1
        sn >>= 1
    fr = sr = path[0]
    for c in path[1:]:
        if sn == 0:
            return False
        if fn & 1 or fn == sn:
            fr = node_hash(c, fr)
            sr = node_hash(c, sr)
            while fn and not fn & 1:
                fn >>= 1
                sn >>= 1
        else:
            sr = node_hash(sr, c)
        fn >>= 1
        sn >>= 1
    return fr == first_root and sr == second_root and sn == 0
