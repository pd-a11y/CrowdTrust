import pytest

from backend.api.verifier import FirebaseVerifier, InvalidToken


def test_firebase_rejects_a_malformed_token_without_a_key_file():
    with pytest.raises(InvalidToken):
        FirebaseVerifier("crowdtrust-test").verify("not-a-jwt")
