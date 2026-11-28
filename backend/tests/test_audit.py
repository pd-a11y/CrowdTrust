"""4.1.8 and 4.3.6: the canonical form, the hash chain and the Merkle log, against RFC 6962's test
vectors and as properties over random logs."""

import hashlib
import hmac
import json

from hypothesis import given, settings
from hypothesis import strategies as st

from backend.pipeline.audit import (
    EMPTY_ROOT,
    ZERO,
    MerkleLog,
    audit_fields,
    canonical,
    consistency_proof,
    entry_hash,
    merkle_root,
    post_key,
    unix_seconds,
    verify_consistency,
)

# The inputs and roots of RFC 6962's reference implementation (certificate-transparency's
# merkle_tree_test): leaf i is SHA-256(0x00 ‖ input i).
INPUTS = [
    b"",
    b"\x00",
    b"\x10",
    b"\x20\x21",
    b"\x30\x31",
    b"\x40\x41\x42\x43",
    b"\x50\x51\x52\x53\x54\x55\x56\x57",
    b"\x60\x61\x62\x63\x64\x65\x66\x67\x68\x69\x6a\x6b\x6c\x6d\x6e\x6f",
]
ROOTS = [
    "6e340b9cffb37a989ca544e6bb780a2c78901d3fb33738768511a30617afa01d",
    "fac54203e7cc696cf0dfcb42c92a1d9dbaf70ad9e621f4bd8d98662f00e3c125",
    "aeb6bcfe274b70a14fb067a5e5578264db0fa9b51af5e0ba159158f329e06e77",
    "d37ee418976dd95753c1c73862b9398fa2a2cf9b4ff0fdfe8b30cd95209614b7",
    "4e3bbb1f7b478dcfe71fb631631519a3bca12c9aefca1612bfce4c13a86264d4",
    "76e67dadbcdf1e10e1b74ddc608abd2f98dfb16fbce75277b5232a127f2087ef",
    "ddb89be403809e325750d3d263cd78929c2942b7942a34b77e122c9594a74c8c",
    "5dc9da79a70659a9ad559cb701ded9a2ab9d823aad2f4960cfe370eff4604328",
]
LEAVES = [hashlib.sha256(b"\x00" + data).digest() for data in INPUTS]

ENTRY = {
    "seq": 2,
    "cause": "votes",
    "before": 48,
    "after": 51,
    "machine": 48,
    "real_votes": 3,
    "fake_votes": 1,
    "at": "2026-10-13T12:00:00.250000Z",
    "day": "2026-10-13",
    "prev_hash": "ab" * 32,
}
KEY = "cd" * 32

leaves = st.lists(st.binary(min_size=32, max_size=32), min_size=1, max_size=2000)
property_settings = settings(max_examples=60, deadline=None, derandomize=True)


def test_the_roots_of_rfc_6962s_test_vectors():
    assert merkle_root([]) == EMPTY_ROOT
    assert EMPTY_ROOT.hex() == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    log = MerkleLog()
    for n, root in enumerate(ROOTS, start=1):
        assert merkle_root(LEAVES[:n]).hex() == root
        log.append(LEAVES[n - 1])
        assert log.root().hex() == root and log.count == n


@given(leaves, st.data())
@property_settings
def test_the_incremental_root_equals_the_full_rebuild_for_any_split_into_days(all_leaves, data):
    cuts = sorted(set(data.draw(st.lists(st.integers(1, len(all_leaves)), max_size=12))))
    log = MerkleLog()
    previous_count, previous_root = 0, EMPTY_ROOT
    for end in cuts + [len(all_leaves)]:
        for leaf in all_leaves[log.count : end]:
            log.append(leaf)
        assert log.root() == merkle_root(all_leaves[:end])
        restored = MerkleLog.from_hex(log.count, log.to_hex())
        assert restored.root() == log.root() and restored.count == log.count
        # Each day's log extends the previous day's: RFC 6962's consistency proof checks out.
        if previous_count and previous_count < end:
            proof = consistency_proof(previous_count, all_leaves[:end])
            assert verify_consistency(previous_count, end, previous_root, log.root(), proof)
            assert not verify_consistency(previous_count, end, log.root(), log.root(), proof)
        previous_count, previous_root = end, log.root()


def test_a_consistency_proof_rejects_a_rewritten_earlier_log():
    first, second = LEAVES[:3], LEAVES[:5]
    proof = consistency_proof(3, second)
    assert verify_consistency(3, 5, merkle_root(first), merkle_root(second), proof)
    rewritten = merkle_root([LEAVES[0], LEAVES[1], LEAVES[7]])
    assert not verify_consistency(3, 5, rewritten, merkle_root(second), proof)
    assert not verify_consistency(3, 5, merkle_root(first), merkle_root(second), proof[:-1])
    assert verify_consistency(3, 3, merkle_root(first), merkle_root(first), [])
    assert verify_consistency(0, 3, EMPTY_ROOT, merkle_root(first), [])


def test_the_canonical_form_is_a_fixed_point_and_every_field_changes_the_hash():
    fields = audit_fields(ENTRY, KEY)
    text = canonical(fields)
    assert canonical(json.loads(text)) == text
    assert text.startswith(b'{"after":51,"at":1791892800,"before":48,"cause":"votes"')
    assert b" " not in text and b"\n" not in text
    original = entry_hash(fields)
    assert len(original) == 64
    for name, value in fields.items():
        changed = dict(fields)
        if isinstance(value, bool | int):
            changed[name] = value + 1
        elif value is None:
            changed[name] = 0
        else:
            changed[name] = ("1" if value[0] == "0" else "0") + value[1:]
        assert entry_hash(changed) != original, name
    assert entry_hash({**fields, "before": None}) != original


@given(
    st.dictionaries(
        st.text(min_size=1, max_size=12),
        st.one_of(st.none(), st.integers(), st.text(max_size=20)),
        max_size=12,
    )
)
@property_settings
def test_canonicalising_any_flat_object_is_a_fixed_point(obj):
    text = canonical(obj)
    assert canonical(json.loads(text)) == text


def test_the_post_key_needs_both_the_post_and_its_key():
    key = post_key("hmac-secret", "x:1845000000000000000", "ab" * 32)
    expected = hmac.new(b"hmac-secret", b"x:1845000000000000000" + b"ab" * 32, "sha256").hexdigest()
    assert key == expected and len(key) == 64
    assert post_key("hmac-secret", "x:1845000000000000000", "cd" * 32) != key
    assert post_key("another", "x:1845000000000000000", "ab" * 32) != key


def test_at_goes_on_the_chain_as_whole_utc_seconds():
    assert unix_seconds("2026-10-13T12:00:00Z") == 1791892800
    assert unix_seconds("2026-10-13T12:00:00.999999Z") == 1791892800
    assert unix_seconds("2026-10-13T20:00:00+08:00") == 1791892800
    assert ZERO == "0" * 64
