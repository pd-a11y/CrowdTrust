"""Remove an author's record, or erase one post (UC-12, table 4.4, system design C.2), as an
administrator, with a personal account, after the request has been checked (docs/runbook.md,
section 9).

    python tools/erase.py author sample_city_news --env config/prod.env
    python tools/erase.py author sample_city_news --env config/prod.env --yes
    python tools/erase.py post text:3f1a... --env config/prod.env --yes

`author <handle>` writes the author's tombstone, {handle, removed}, then erases each of the author's
posts; `post <post_id>` erases one post, such as a pasted text a report asked to remove. Erasing a
post rewrites its history entries as tombstones that keep their leaves in their days' Merkle
trees, and deletes its document, which holds its pseudonym (post_key), and its votes, in one
transaction (4.1.8.5, figure 4.13, C.3).

Without `--yes` it reads what it would erase (the posts, their entries and votes, and the writes
each takes) and writes nothing. A post too large for one transaction is reported and not erased.
It runs on production's settings and the administrator's own credentials (tools/admin.py), and
writes through the store, not through the API: maintenance mode does not hold it, and it needs
none, since each post is erased in one transaction and the author's tombstone is written first.

The exit status is 0 when everything asked for was erased (or would be, without --yes), 1 when
it was not (no such post, or a post too large for one transaction), and 2 when the environment
is not production's.
"""

import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from tools import admin  # noqa: E402


def say(text: str) -> None:
    sys.stdout.write(text + "\n")


def describe(erasure: dict) -> str:
    """One post's line: what erasing it takes."""
    line = (
        f"post {erasure['post_id']}: {erasure['entries']} history entries, "
        f"{erasure['votes']} votes, {erasure['writes']} writes"
    )
    return line + (", too large for one transaction: not erased" if erasure["too_large"] else "")


def erase_one(service, post_id: str, yes: bool) -> int:
    erasure = service.erasure(post_id)
    if erasure is None:
        say(f"no such post: {post_id}")
        return 1
    say(describe(erasure))
    if erasure["too_large"]:
        return 1
    if not yes:
        say("nothing written; run again with --yes to erase it")
        return 0
    result = service.erase_post(post_id)
    say(f"erased {result['post_id']}: {result['entries_erased']} history entries")
    return 0


def remove_author(service, handle: str, yes: bool) -> int:
    erasures = service.erasures_of_author(handle)
    say(f"author {handle}: {len(erasures)} posts")
    for erasure in erasures:
        say(describe(erasure))
    if not yes:
        say("nothing written; run again with --yes to write the tombstone and erase the posts")
        return 0
    result = service.remove_author(handle)
    say(
        f"author {result['handle']}: tombstone written, {result['posts_erased']} posts and "
        f"{result['entries_erased']} history entries erased"
    )
    for post_id in result["posts_too_large"]:
        say(f"not erased, too large for one transaction: {post_id}")
    return 1 if result["posts_too_large"] else 0


def main(argv=None, service=None) -> int:
    """`service` can be handed in, so the tests run the script on the memory store; without it
    the env file decides and the administrator's service is built (tools/admin.py)."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("what", choices=("post", "author"), help="erase one post, or an author")
    parser.add_argument("target", help="the post id (x:..., text:...) or the author's handle")
    parser.add_argument("--env", required=service is None, help="the env file, config/prod.env")
    parser.add_argument("--yes", action="store_true", help="write; without it nothing is written")
    args = parser.parse_args(argv)
    if service is None:
        service = admin.production_service(args.env)
    if args.what == "post":
        return erase_one(service, args.target, args.yes)
    return remove_author(service, args.target, args.yes)


if __name__ == "__main__":
    sys.exit(main())
