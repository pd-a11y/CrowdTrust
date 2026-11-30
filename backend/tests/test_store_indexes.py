"""System design 4.3.1 and 4.3.6, table 4.12 (NFR-PF-4): the Firestore emulator does not ask for
composite indexes, so a query that needs one runs in the tests and fails on the real database.
The compensation is this static check of backend/firestore/firestore.indexes.json against the
queries the code really sends.

A stand-in client records every query FirestoreStore runs: its collection, the fields compared for
equality, the field compared by range, and the fields it is ordered by. Every method of the store
that runs a query, in its own source or in the methods it calls, is found and called, so a query
added later is checked without a table to edit. From each query's shape follows the composite
index it needs, if any (table 4.3): a query on one field is served by that field's own index; a
query on more than one needs a composite index of its equality fields, then its order, then its
range field when the order does not hold it, the order Firestore's index overview gives."""

import inspect
import json
import pathlib
import re
from dataclasses import dataclass

import pytest

from backend.adapters.firestore_store import FirestoreStore, _Access

INDEXES = pathlib.Path(__file__).parents[1] / "firestore" / "firestore.indexes.json"
UP, DOWN = "ASCENDING", "DESCENDING"
RANGE = ("<", "<=", ">", ">=", "!=", "not-in")
# Text that only the source of a method that runs a query has: it streams a query, or reads its
# records or documents through the store's helpers, or counts it.
RUNS_A_QUERY = (".stream(", "self._stream(", "self._records(", "self._documents(", ".count(")
# The name of each method that a method's source calls on its own object, as in self._pending(.
CALLED_ON_SELF = re.compile(r"self\.(\w+)\(")


@dataclass(frozen=True)
class Shape:
    """What a query asks of the database's indexes."""

    collection: str
    equal: tuple[str, ...]
    ranged: str | None
    order: tuple[tuple[str, str], ...]

    def fields(self) -> set[str]:
        ranged = {self.ranged} if self.ranged else set()
        return set(self.equal) | ranged | {field for field, _ in self.order}

    def index(self) -> tuple[str, tuple[tuple[str, str], ...]] | None:
        """The composite index this query needs, as the index file writes one; None when one
        field's own index serves it. Its fields are the equality fields, then the order, then
        the range field when the order does not already hold it."""
        if len(self.fields()) < 2:
            return None
        fields = [(field, UP) for field in self.equal] + list(self.order)
        ordered = [field for field, _ in self.order]
        if self.ranged and self.ranged not in ordered:
            fields.append((self.ranged, UP))
        return self.collection, tuple(fields)


# ---- a stand-in client that records the queries


class Query:
    """A collection, or a query built on it: `where`, `order_by` and `limit` each give a new
    query, as the client library's do, and `stream` and `count` record the one that runs."""

    def __init__(self, ran: list[Shape], collection: str, equal=(), ranged=None, order=()):
        self.ran = ran
        self.shape = Shape(collection, tuple(equal), ranged, tuple(order))

    def _with(self, **changes) -> "Query":
        shape = self.shape
        fields = {"equal": shape.equal, "ranged": shape.ranged, "order": shape.order}
        fields.update(changes)
        return Query(self.ran, shape.collection, **fields)

    def where(self, filter):
        if filter.op_string in RANGE:
            return self._with(ranged=filter.field_path)
        return self._with(equal=self.shape.equal + (filter.field_path,))

    def order_by(self, field, direction=UP):
        return self._with(order=self.shape.order + ((field, direction),))

    def limit(self, n):
        return self._with()

    def stream(self, **kwargs):
        self.ran.append(self.shape)
        return iter(())

    def count(self):
        return Counted(self)

    def document(self, key):
        return Document()


class Counted:
    """A count query: it runs when its result is asked for, and finds nothing."""

    def __init__(self, query: Query):
        self.query = query

    def get(self, **kwargs):
        self.query.ran.append(self.query.shape)
        return [[Found()]]


class Found:
    value = 0


class Document:
    """A document that exists and is empty, so a method that reads one goes on to its queries."""

    exists = True

    def get(self, **kwargs):
        return self

    def to_dict(self):
        return {}

    def set(self, data, **kwargs):
        pass

    def delete(self, **kwargs):
        pass


class Client:
    def __init__(self):
        self.ran: list[Shape] = []

    def collection(self, name):
        return Query(self.ran, name)


# ---- calling every method that runs a query

# A value for each parameter of a query method, by its name.
ARGUMENTS = {
    "post_id": "x:1",
    "uid": "alice",
    "handle": "sample_city_news",
    "day": "2026-10-12",
    "cause": "votes",
    "limit": 10,
    "before": "2026-10-12T00:00:00Z",
    "close": lambda entry: entry,
}


def reaches_a_query(cls, name: str) -> bool:
    """Whether the method `name` of `cls` runs a query in its own source, or in the source of a
    method it calls as self.<name>(, or of one that method calls, to any depth."""
    seen = set()
    waiting = [name]
    while waiting:
        current = waiting.pop()
        if current in seen:
            continue
        seen.add(current)
        method = getattr(cls, current, None)
        if not inspect.isfunction(method):
            continue
        source = inspect.getsource(method)
        if any(mark in source for mark in RUNS_A_QUERY):
            return True
        waiting += CALLED_ON_SELF.findall(source)
    return False


def query_methods(cls) -> list[str]:
    """The public methods of `cls` that run a query, themselves or through the methods they call,
    so that a query built in a private helper is found too."""
    return sorted(
        name
        for name, _ in inspect.getmembers(cls, inspect.isfunction)
        if not name.startswith("_") and reaches_a_query(cls, name)
    )


def every_method():
    """(class, method name) of every method that runs a query, in the store and in one of its
    transactions."""
    return [(FirestoreStore, name) for name in query_methods(FirestoreStore)] + [
        (_Access, name) for name in query_methods(_Access)
    ]


def run(owner, name) -> list[Shape]:
    """Calls the method `name` of a store, or of the store's access outside a transaction, with a
    value for each of its parameters; the queries it ran."""
    client = Client()
    s = FirestoreStore(client=client)
    method = getattr(s if owner is FirestoreStore else _Access(s, None), name)
    names = list(inspect.signature(method).parameters)
    missing = [n for n in names if n not in ARGUMENTS]
    assert not missing, f"{owner.__name__}.{name}: no value for {missing} in ARGUMENTS"
    method(*[ARGUMENTS[n] for n in names])
    return client.ran


def shapes_of_every_query() -> set[Shape]:
    shapes = set()
    for owner, name in every_method():
        shapes |= set(run(owner, name))
    return shapes


def index_file() -> set[tuple[str, tuple[tuple[str, str], ...]]]:
    indexes = json.loads(INDEXES.read_text(encoding="utf-8"))["indexes"]
    scopes = {i["queryScope"] for i in indexes}
    assert scopes == {"COLLECTION"}, "the store queries one collection at a time, never a group"
    found = {
        (i["collectionGroup"], tuple((f["fieldPath"], f["order"]) for f in i["fields"]))
        for i in indexes
    }
    assert len(found) == len(indexes), "an index is in the file twice"
    return found


# ---- the tests


def test_every_query_method_is_found_and_runs_a_query():
    """The search by source finds the store's query methods, and each one, called through the
    stand-in client, runs at least one query; a method found but running none would hide a query
    from the check below."""
    methods = every_method()
    assert (FirestoreStore, "posts_needing_votes") in methods
    assert (_Access, "votes_of_post") in methods
    for owner, name in methods:
        assert run(owner, name), f"{owner.__name__}.{name} ran no query"


@pytest.mark.parametrize(
    "owner, name", every_method(), ids=lambda part: getattr(part, "__name__", part)
)
def test_each_query_that_needs_a_composite_index_has_one(owner, name):
    """NFR-PF-4: a query on more than one field has its composite index in the file."""
    indexes = index_file()
    for shape in run(owner, name):
        needed = shape.index()
        assert needed is None or needed in indexes, f"{owner.__name__}.{name} needs {needed}"


def test_the_index_file_has_no_index_the_code_does_not_use():
    needed = {shape.index() for shape in shapes_of_every_query()} - {None}
    assert index_file() == needed


def test_a_query_on_one_field_needs_no_composite_index():
    """Table 4.3: equality on one field, or a range on it with an order by the same field, is
    served by the field's own index."""
    assert Shape("posts", ("post.author_handle",), None, ()).index() is None
    assert Shape("day_anchors", (), "day", (("day", DOWN),)).index() is None
    assert Shape("history", (), None, (("day", UP),)).index() is None


def test_a_query_on_two_fields_needs_its_equality_fields_then_its_order():
    shape = Shape("votes", ("uid",), None, (("cast_at", DOWN),))
    assert shape.index() == ("votes", (("uid", UP), ("cast_at", DOWN)))
    two = Shape("history", ("day", "cause"), None, ())
    assert two.index() == ("history", (("day", UP), ("cause", UP)))


def test_a_range_on_a_field_the_query_is_not_ordered_by_comes_after_the_order():
    """Firestore's index overview, index properties: the fields of equality filters, then those
    of the sort orders, then those of range and inequality filters the sort orders do not hold."""
    shape = Shape("posts", ("needs_votes",), "post.first_checked_at", (("crowd.n_eff", UP),))
    assert shape.index() == (
        "posts",
        (("needs_votes", UP), ("crowd.n_eff", UP), ("post.first_checked_at", UP)),
    )
    ordered = Shape("day_anchors", ("tx_hash",), "day", (("day", DOWN),))
    assert ordered.index() == ("day_anchors", (("tx_hash", UP), ("day", DOWN)))


# ---- finding the query methods through the methods they call


class Helpers:
    """A stand-in store: one public method reaches a query only through two private helpers, one
    runs no query at all, and one calls itself so the search must stop."""

    def by_choice(self, post_id):
        return self._sorted(post_id)

    def _sorted(self, post_id):
        return self._records(post_id)

    def _records(self, post_id):
        return list(post_id.stream())

    def name(self):
        return self._label()

    def _label(self):
        return "votes"

    def again(self):
        return self.again()


def test_a_query_run_in_a_private_helper_is_found_through_the_public_method():
    assert query_methods(Helpers) == ["by_choice"]
