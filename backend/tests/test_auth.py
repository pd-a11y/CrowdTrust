import pytest

from backend.api.verifier import FirebaseVerifier, InvalidToken, participant_of


def test_firebase_rejects_a_malformed_token_without_a_key_file():
    with pytest.raises(InvalidToken):
        FirebaseVerifier("crowdtrust-test").verify("not-a-jwt")


def test_the_participant_number_comes_from_the_tokens_custom_claim():
    """4.1.7: the test accounts carry their participant number as the claim `participant`."""
    assert participant_of({"participant": "P07"}) == "P07"
    assert participant_of({"participant": 7}) == "7"
    for claims in ({}, {"participant": None}, {"participant": ""}, {"participant": True}):
        assert participant_of(claims) is None
    assert participant_of({"participant": {"id": 7}}) is None
