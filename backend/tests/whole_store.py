"""The store's eleven collections (system design 4.1.4) and a copy of everything they hold, for the
security tests: a refused request must leave the store as it was (4.3.3)."""

import copy

from backend.adapters.memory_store import MemoryStore

from .invariants import documents

# The collections of FirestoreStore (backend/adapters/firestore_store.py), which MemoryStore keeps
# under the same names.
COLLECTIONS = (
    "posts",
    "votes",
    "users",
    "authors",
    "history",
    "checks",
    "day_anchors",
    "feedback",
    "reports",
    "factcheck_cache",
    "rate_limits",
)


def held(store) -> dict:
    """Everything the store holds, collection by collection, copied so that a later write cannot
    change it. The memory store keeps the jobs' registrations apart (in Firestore they are
    documents of `checks`), so for it they are added: a refused call to an internal route must
    not leave a job's lease either."""
    found = {name: copy.deepcopy(documents(store, name)) for name in COLLECTIONS}
    if isinstance(store, MemoryStore):
        found["jobs"] = copy.deepcopy(dict(store.jobs))
    return found
