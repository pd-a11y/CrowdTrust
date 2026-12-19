"""The node's URL holds the provider's key (NFR-SC-2), and the HTTP library web3 sends through
quotes it in its errors: whole on an HTTP status or a scheme it has no adapter for, by its host
and its path and query when a connection fails, by its host and port when it cannot parse them,
and as it sent the URL, not always as it was given. `without_url` takes it out of an error's text,
so that the chain client's errors, the deploy script's and the tools' can be printed and logged;
`pieces` are the strings it takes out, which the nightly check masks in its log as well."""

import re
import urllib.parse

HIDDEN = "<CHAIN_RPC_URL>"


def pieces(url: str) -> list[str]:
    """The URL and each part of it the library's errors quote, longest first: the host and port
    after any user and password, the host, the path and the query. Each both as given and as the
    library sends it (scheme and host in lower case, some characters percent-encoded, dot
    segments removed). A part of one character, or of slashes alone, is left out."""
    forms = [url]
    try:
        import requests

        forms.append(requests.Request("POST", url).prepare().url)
    except Exception:  # noqa: BLE001 - a URL the library refuses: its error quotes it as given
        pass
    found = set()
    for form in forms:
        authority = re.split(r"[/?#]", form.split("://", 1)[-1], maxsplit=1)[0]
        found |= {form, authority.rpartition("@")[2]}
        try:
            parts = urllib.parse.urlsplit(form)
        except ValueError:  # a host urllib cannot take apart, an unclosed "[" for one
            continue
        found |= {parts.hostname, parts.path, parts.query}
    kept = (piece for piece in found if piece and len(piece.strip("/")) > 1)
    return sorted(kept, key=lambda piece: (-len(piece), piece))


def without_url(text: str, url: str) -> str:
    """`text` with each of the URL's pieces replaced by HIDDEN, in one pass, the longest piece
    first where two start at the same place."""
    found = pieces(url)
    if not found:
        return text
    return re.sub("|".join(map(re.escape, found)), HIDDEN, text)
