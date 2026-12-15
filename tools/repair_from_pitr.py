"""Repairing documents from point-in-time recovery (system design 4.2.5, docs/runbook.md section
11): after one of the system's own errors, such as a job that wrote a wrong field, an
administrator reads the affected documents as they were at the minute before the error and writes
them back.

    python tools/repair_from_pitr.py posts/x:1845000000000000000 [<collection>/<id> ...] \\
        --at 2026-12-01T03:14 --env config/prod.env [--yes]

`--at` is a whole minute in UTC that point-in-time recovery still keeps: one version a minute for
seven days, and nothing from before the database's earliest version, which after a restore is the
restore itself (`gcloud firestore databases describe` shows `earliestVersionTime`; earlier minutes
are in the old database only). Without --yes the script prints, for each document, the fields
that differ between that minute and now, and writes nothing; for `users` it prints only the names
of those fields, never their values. With --yes it writes each document back as it was.

It refuses the whole call, before any write, for:

- a collection the store does not have; more than 100 documents in one call; a minute that is not
  whole, is in the future or is older than seven days; a minute the database cannot be read at;
- a document that did not exist at that minute (the script never deletes);
- a document that does not exist now: an erasure (UC-12), an account's deletion or the TTL removed
  it, and bringing it back would undo that;
- a `users` document that is now the tombstone of a deleted account, and an `authors` document
  that is now the mark of a removed author: neither record is ever written again (FR-VT-6, UC-12);
- for `posts` and `history`, a document whose pseudonym is not the one it had at that minute: the
  post was erased after it and checked again, which made a new document with a new pseudonym,
  even for a check that ended without a result; an erasure is never undone, and the erased post's
  old pseudonym is never written back under its post ID (4.1.8.5, UC-12);
- for `posts` and `history`, a post whose history has an entry written after that minute: writing
  it back alone would leave a score that is not its last entry's (I1) and a hash chain that no
  longer continues (I6);
- a `history` entry that was closed or recorded on the chain after that minute, and a
  `day_anchors` document whose root was sent or recorded after it: a closed entry changes in
  nothing but its chain status (I4), and written back either would be sent a second time.

For the last two the answer is the whole database to one moment, infra/restore.sh (docs/runbook.md,
section 10).

The writes of a call are one transaction, which writes only while every one of the documents
still is the version the script read and checked: all are written, or none. A vote or a check
that arrives in between is therefore not overwritten: the script names the document that changed,
and the preview is run again. So no maintenance mode is needed.

The script runs on production's settings and the administrator's own credentials (tools/admin.py,
C.2): each write is in the Data Access audit logs under that account, so it logs nothing of its
own. The exit status is 0 on success, 1 when the call is refused or nothing could be written, and
2 when the environment is not production's.
"""

import argparse
import json
import pathlib
import sys
from datetime import UTC, datetime, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from backend.adapters.store import StoreUnavailable  # noqa: E402
from tools import admin  # noqa: E402

# The store's collections (4.1.4, backend/adapters/firestore_store.py).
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
# A post and its history are written by the same transaction (I1).
WITH_THE_HISTORY = ("posts", "history")
# Collections whose values are personal: only the names of the fields that differ are printed.
NAMES_ONLY = ("users",)
# How far back point-in-time recovery reads (4.2.5).
RECOVERY_DAYS = 7
# The documents of one call: they are written in one transaction, which is kept small.
AT_ONCE = 100
# What the chain jobs write on a document that exists already (table 4.3, C.1): closing an entry
# and recording it, and sending and recording a day's root (FR-HS-7). An entry's pseudonym is not
# among them: it is written with the entry and never changes (4.1.8.5).
CHAIN_FIELDS = {
    "history": (
        "entry_hash",
        "chain_status",
        "closed_at",
        "batch_id",
        "tx_hash",
        "recorded_at",
    ),
    "day_anchors": ("tx_hash", "recorded_at"),
}
WHOLE = "Restore the whole database to one moment instead (infra/restore.sh)."
WINDOW = (
    "Point-in-time recovery keeps one version a minute for seven days, and nothing from before "
    "the database's earliest version (gcloud firestore databases describe shows "
    "earliestVersionTime): after a restore, earlier minutes are in the old database only."
)


class Refused(Exception):
    """Why the call writes nothing."""


def minute_of(text: str, now: datetime) -> datetime:
    """The UTC minute `--at` names, or Refused: not a time, not a whole minute, in the future, or
    older than RECOVERY_DAYS. A time without a zone is UTC."""
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as error:
        raise Refused(f"--at {text}: not a time; give a UTC minute as YYYY-MM-DDTHH:MM") from error
    moment = moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)
    if moment.second or moment.microsecond:
        raise Refused(f"--at {text}: not a whole minute (one version is kept a minute)")
    if moment > now:
        raise Refused(f"--at {text}: in the future")
    if moment < now - timedelta(days=RECOVERY_DAYS):
        raise Refused(
            f"--at {text}: older than {RECOVERY_DAYS} days, beyond point-in-time recovery"
        )
    return moment


def document_of(text: str) -> tuple[str, str]:
    """`<collection>/<id>` as (collection, id), or Refused for a collection the store lacks."""
    collection, _, key = text.partition("/")
    if collection not in COLLECTIONS or not key:
        raise Refused(f"{text}: not <collection>/<id> of one of {', '.join(COLLECTIONS)}")
    return collection, key


def documents_of(texts: list[str]) -> list[tuple[str, str]]:
    """The call's documents, each once and in the order given, or Refused for more than AT_ONCE."""
    documents = list(dict.fromkeys(document_of(text) for text in texts))
    if len(documents) > AT_ONCE:
        raise Refused(
            f"{len(documents)} documents: one call takes at most {AT_ONCE}, "
            "because it writes them in one transaction"
        )
    return documents


def post_of(collection: str, key: str) -> str:
    """The post a `posts` or `history` document belongs to: history/{post_id}__{seq}."""
    return key if collection == "posts" else key.rsplit("__", 1)[0]


def entries_after(store, post_id: str, minute: datetime) -> list[int]:
    """The numbers of the post's history entries written after `minute`. An entry's `at` is the
    time its score was last written: a new entry takes the time of its change, and the day's open
    votes entry the time of each vote (table 4.7). Closing and recording do not move it."""
    return [
        entry.seq
        for entry in store.entries_of(post_id)
        if datetime.fromisoformat(entry.at).astimezone(UTC) > minute
    ]


def removed_now(collection: str, now: dict) -> str | None:
    """Why a record that is now only the mark of a removal is never written again, or None."""
    if collection == "users" and "deleted_at" in now:
        return "the account was deleted after that minute; its record is never written again"
    if collection == "authors" and now.get("removed"):
        return "the author's record was removed after that minute; it is never written again"
    return None


def made_again(collection: str, then: dict, now: dict) -> bool:
    """Whether a post's document, or one of its entries, is not the one of the minute: its
    pseudonym never changes while the document lives (4.1.8.5), so another one means the post was
    erased since and a check made it again."""
    return collection in WITH_THE_HISTORY and then.get("post_key") != now.get("post_key")


def moved_on_the_chain(collection: str, then: dict, now: dict) -> bool:
    """Whether the chain jobs closed, sent or recorded the document between the two versions."""
    return any(then.get(name) != now.get(name) for name in CHAIN_FIELDS.get(collection, ()))


def refusal(store, collection: str, key: str, then, now, minute: datetime) -> str | None:
    """Why `collection/key` may not be written back as it was (`then`) over what it is (`now`),
    or None when it may."""
    if then is None:
        return "did not exist at that minute (nothing is deleted)"
    if now is None:
        return (
            "does not exist now: an erasure, an account's deletion or the TTL removed it after "
            "that minute, and a document that is gone is never brought back"
        )
    removed = removed_now(collection, now)
    if removed:
        return removed
    if made_again(collection, then, now):
        return (
            "the post was erased after that minute and checked again, under a new pseudonym; an "
            "erasure is never undone, and the old pseudonym is never written back (4.1.8.5)"
        )
    if collection in WITH_THE_HISTORY:
        post_id = post_of(collection, key)
        later = entries_after(store, post_id, minute)
        if later:
            return (
                f"the post {post_id} has history entries written after that minute "
                f"({', '.join(map(str, later))}); writing it back alone would break I1 and I6. "
                + WHOLE
            )
    if moved_on_the_chain(collection, then, now):
        return (
            "it was closed, sent or recorded on the chain after that minute; written back it "
            "would be sent a second time (I4). " + WHOLE
        )
    return None


def differing(then: dict, now: dict) -> list[str]:
    """The names of the fields whose values differ between the two versions, sorted."""
    return sorted(name for name in set(then) | set(now) if then.get(name) != now.get(name))


def read_all(store, documents: list[tuple[str, str]], minute: datetime) -> list[tuple]:
    """(collection, id, the version at the minute, the version now) for each document, or
    Refused, listing every reason, when any of them may not be written back."""
    found, reasons = [], []
    for collection, key in documents:
        then = store.document_at(collection, key, minute)
        now = store.document_at(collection, key, None)
        reason = refusal(store, collection, key, then, now, minute)
        if reason:
            reasons.append(f"{collection}/{key}: {reason}")
        else:
            found.append((collection, key, then, now))
    if reasons:
        raise Refused("\n".join(reasons))
    return found


def show(collection: str, key: str, then: dict, now: dict) -> None:
    """The fields that differ: names and values, or only the names for NAMES_ONLY."""
    fields = differing(then, now)
    print(f"{collection}/{key}: {len(fields)} field(s) differ")
    for name in fields:
        if collection in NAMES_ONLY:
            print(f"  {name}")
            continue
        was = json.dumps(then.get(name), default=str, ensure_ascii=False)
        is_now = json.dumps(now.get(name), default=str, ensure_ascii=False)
        print(f"  {name}: then {was}, now {is_now}")


def write_back(store, changed: list[tuple]) -> int:
    """Writes the documents back, all of them in one transaction and only while each still is the
    version that was read: the exit status, 1 with nothing written when a document changed
    meanwhile or the store did not answer."""
    try:
        moved = store.write_documents([(c, key, then, now) for c, key, then, now in changed])
    except StoreUnavailable as error:
        print(f"nothing written: the store did not answer ({error})")
        return 1
    if moved:
        for collection, key in moved:
            print(f"changed while the script ran: {collection}/{key}")
        print("nothing written: run the preview again, then the repair.")
        return 1
    for collection, key, _, _ in changed:
        print(f"written back: {collection}/{key}")
    return 0


def run(args: argparse.Namespace, store, now: datetime) -> int:
    """The preview without --yes, the repair with it; 1, writing nothing, when refused."""
    try:
        minute = minute_of(args.at, now)
        found = read_all(store, documents_of(args.documents), minute)
    except Refused as refused:
        print(f"refused: {refused}")
        return 1
    except StoreUnavailable as error:
        print(f"refused: the database could not be read: {error}\n{WINDOW}")
        return 1
    for collection, key, then, current in found:
        show(collection, key, then, current)
    changed = [item for item in found if differing(item[2], item[3])]
    if not args.yes:
        print(
            f"Would write back {len(changed)} document(s) (nothing written; run again with --yes)."
        )
        return 0
    return write_back(store, changed) if changed else 0


def main(argv=None, store=None, now=None) -> int:
    """`store` and `now` are for the tests, which run the script on a stand-in that keeps two
    versions; the administrator leaves them out and the env file decides."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("documents", nargs="+", help="<collection>/<id>, such as posts/x:1845")
    parser.add_argument("--at", required=True, help="a whole UTC minute, YYYY-MM-DDTHH:MM")
    parser.add_argument(
        "--env", required=store is None, type=pathlib.Path, help="production's config/prod.env"
    )
    parser.add_argument("--yes", action="store_true", help="write; without --yes, only show it")
    args = parser.parse_args(argv)
    if store is None:
        store = admin.production_service(args.env).store
    return run(args, store, now or datetime.now(UTC))


if __name__ == "__main__":
    sys.exit(main())
