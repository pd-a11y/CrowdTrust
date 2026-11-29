"""Removal (figure 4.1, service layer): erasing a post, and removing an author's record (UC-12,
4.1.7, table 4.4, C.2).

An administrator runs these through a script with a personal account (C.2), after checking the
request: an author's proof post read through oEmbed, or a report asking to remove a pasted text.
No route reaches them. Erasing a post is one transaction of the store (`Store.erase_post`): its
history entries become tombstones that keep their leaves in the Merkle log (4.1.8, C.3), and its
document, its k_post and its votes are deleted. Removing an author first writes the author's
tombstone, so a check that arrives meanwhile already scores the author as removed, then erases
the author's posts one transaction each; a rerun writes the same tombstone and finds only the
posts not yet erased.

What stays, and why: the voters' reputations (`r` and `s`, earned before the removal); a check
document of the post (it holds no result, and its TTL removes it within seven days); a report of
the post (it may hold the request itself, and its TTL removes it after 30 days, table 4.4); a
feedback answer (no account, kept until the project ends); the events already on the chain, which
are permanent and which nobody can tie to the post once its k_post is gone (4.1.8).
"""

from ..adapters.store import (
    TRANSACTION_WRITES,
    HistoryEntry,
    TooManyWrites,
    erasure_writes,
)
from .base import UseCase
from .errors import ServiceError


class Removals(UseCase):
    # ------------------------------------------------------------------ what an erasure takes

    def erasure(self, post_id: str) -> dict | None:
        """What erasing the post would erase, read outside a transaction and writing nothing:
        `{post_id, entries, votes, writes, too_large}`, the last true when the erasure would not
        fit in one transaction. None when there is no post."""
        if self.store.get_post(post_id) is None:
            return None
        entries = len(self.store.entries_of(post_id))
        votes = len(self.store.votes_of_post(post_id))
        writes = erasure_writes(entries, votes)
        return {
            "post_id": post_id,
            "entries": entries,
            "votes": votes,
            "writes": writes,
            "too_large": writes > TRANSACTION_WRITES,
        }

    def erasures_of_author(self, handle: str) -> list[dict]:
        """`erasure` for each of the author's posts."""
        found = [self.erasure(post_id) for post_id in self.store.posts_of_author(handle)]
        return [erasure for erasure in found if erasure is not None]

    # ------------------------------------------------------------------ erasing

    def close(self, entry: HistoryEntry) -> HistoryEntry:
        """Closes an entry still open, under the pseudonym it already carries (every open entry is
        written with it), so the erasure needs no HMAC key."""
        if entry.post_key is None:
            raise ValueError(f"{entry.post_id} seq {entry.seq}: an open entry without post_key")
        return self.recorder.close(entry, entry.post_key)

    def erase_post(self, post_id: str) -> dict:
        """Erases one post (a pasted text's, or one of an author's) in one transaction:
        `{post_id, entries_erased}`. not_found when there is no post; TooManyWrites, writing
        nothing, when it would not fit in one transaction."""
        erased = self.store.erase_post(post_id, self.close)
        if erased is None:
            raise ServiceError("not_found", "No such post.")
        return {"post_id": post_id, "entries_erased": erased}

    def remove_author(self, handle: str) -> dict:
        """UC-12: the author's tombstone first, then each of the author's posts erased, one
        transaction each. A post too large for one transaction is left as it is and listed in
        `posts_too_large`. Returns `{handle, posts_erased, entries_erased, posts_too_large}`."""
        self.store.put_author_tombstone(handle)
        posts_erased, entries_erased, too_large = 0, 0, []
        for post_id in self.store.posts_of_author(handle):
            try:
                erased = self.store.erase_post(post_id, self.close)
            except TooManyWrites:
                too_large.append(post_id)
                continue
            if erased is not None:
                posts_erased += 1
                entries_erased += erased
        return {
            "handle": handle,
            "posts_erased": posts_erased,
            "entries_erased": entries_erased,
            "posts_too_large": too_large,
        }
