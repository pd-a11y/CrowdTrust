"""The security rules refuse every read and write of a client (NFR-SC-3, system design 4.1.7,
table 4.6, table 4.12).

The clients never reach the database: they call the API, which reaches Firestore with the
service's own credentials, outside the rules (backend/firestore/firestore.rules). This test
reaches the Firestore emulator as a client would, through its REST interface and without the
administrator's bypass, once with no token and once with a signed-in user's: for each of the
store's eleven collections, reading a document, listing, writing (over a document or a new one)
and deleting are each refused with PERMISSION_DENIED, and what the service wrote is still there,
unchanged.

It needs the emulator, which loads the rules named in firebase.json, and is skipped without it
(CROWDTRUST_TEST_STORE=firestore under `firebase emulators:exec`, as CI runs the suite).
"""

import os
import uuid

import httpx
import pytest

from .conftest import make_store
from .signed_tokens import claims_of, unsigned
from .whole_store import COLLECTIONS

pytestmark = pytest.mark.skipif(
    os.environ.get("CROWDTRUST_TEST_STORE") != "firestore"
    or not os.environ.get("FIRESTORE_EMULATOR_HOST"),
    reason="needs the Firestore emulator, which enforces the security rules",
)

PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT", "demo-crowdtrust")
# A signed-in user's ID token as a client holds it; the emulator reads its claims without
# checking a signature.
USER = unsigned(
    "emulator", {**claims_of(PROJECT, "mallory", "mallory@example.com"), "user_id": "mallory"}
)
CALLERS = {"no token": {}, "a signed-in user": {"Authorization": f"Bearer {USER}"}}
WRITTEN = {"note": "written by the service"}


def documents_url(collection: str, key: str | None = None) -> str:
    host = os.environ["FIRESTORE_EMULATOR_HOST"]
    url = f"http://{host}/v1/projects/{PROJECT}/databases/(default)/documents/{collection}"
    return url if key is None else f"{url}/{key}"


def client_calls(collection: str, key: str) -> dict[str, tuple[str, str, dict | None]]:
    """What a client could try on a collection, each as (method, url, body): read the service's
    document, list the collection, overwrite the document, create another, delete the document."""
    body = {"fields": {"note": {"stringValue": "written by a client"}}}
    return {
        "read": ("GET", documents_url(collection, key), None),
        "list": ("GET", documents_url(collection), None),
        "write": ("PATCH", documents_url(collection, key), body),
        "create": ("PATCH", documents_url(collection, f"{key}-new"), body),
        "delete": ("DELETE", documents_url(collection, key), None),
    }


@pytest.fixture
def seeded():
    """One document in each of the eleven collections, written with the service's credentials,
    under a key of this test's own; removed afterwards."""
    store = make_store()
    key = f"rules-{uuid.uuid4().hex[:10]}"
    refs = [store.db.collection(name).document(key) for name in COLLECTIONS]
    for ref in refs:
        ref.set(WRITTEN)
    yield store, key
    for ref in refs:
        ref.delete()
        ref.parent.document(f"{key}-new").delete()


@pytest.mark.threat("client_changes_data")
@pytest.mark.parametrize("caller", CALLERS)
def test_a_client_can_read_or_write_none_of_the_eleven_collections(seeded, caller):
    store, key = seeded
    with httpx.Client(timeout=10.0) as http:
        for collection in COLLECTIONS:
            for action, (method, url, body) in client_calls(collection, key).items():
                response = http.request(method, url, json=body, headers=CALLERS[caller])
                where = (caller, collection, action)
                assert response.status_code == 403, (where, response.text)
                assert response.json()["error"]["status"] == "PERMISSION_DENIED", where
    for collection in COLLECTIONS:
        assert store.db.collection(collection).document(key).get().to_dict() == WRITTEN
        assert not store.db.collection(collection).document(f"{key}-new").get().exists
