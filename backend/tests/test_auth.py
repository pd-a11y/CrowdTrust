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


def test_a_participant_number_that_cannot_be_part_of_a_document_key_is_no_participant(caplog):
    """The number is part of the key feedback/{post_id}__{participant}: letters, digits, - and _."""
    assert participant_of({"participant": " p-07_b "}) == "p-07_b"
    for value in ("P/07", "P 07", "P07__x:1/..", "x" * 33, 7.5):
        assert participant_of({"participant": value}) is None, value
    assert "participant claim ignored" in caplog.text
    assert "P/07" not in caplog.text


def test_deleting_an_identity_that_no_longer_exists_counts_as_deleted():
    """4.1.7: a retry of DELETE /me after a lost answer finds the Firebase account gone and ends;
    any other failure of the identity provider still reaches the service, which answers 503."""
    from firebase_admin import auth

    class Auth:
        UserNotFoundError = auth.UserNotFoundError

        def __init__(self, error):
            self.error = error

        def delete_user(self, uid, app=None):
            raise self.error

    verifier = FirebaseVerifier("crowdtrust-test")
    verifier._firebase = lambda: (Auth(auth.UserNotFoundError("no such user")), None)
    verifier.delete_user("alice")
    verifier._firebase = lambda: (Auth(ConnectionError("unreachable")), None)
    with pytest.raises(ConnectionError):
        verifier.delete_user("alice")
