"""The node's URL holds the provider's key (NFR-SC-2), and the HTTP library web3 sends through
quotes it in its errors: whole on an HTTP status or a scheme it has no adapter for, by its host
and its path and query when a connection fails, by its host and port when it cannot parse them,
and as it sent the URL, not always as it was given; a node that redirects has it quote the URL it
was sent on to, where the key can sit in another place. `without_url` takes it out of an error's
text, so that the chain client's errors, the deploy script's and the tools' can be printed and
logged; `pieces` are the strings it takes out, which the nightly check masks in its log as well.
The library also logs the URL itself when an answer's headers do not parse, which
`leave_out_of_logs` covers."""

import logging
import re
import urllib.parse

HIDDEN = "<CHAIN_RPC_URL>"
# The shortest part taken out on its own, wherever it stands: a path segment, a name or value of
# the query, the user, the password or a label of the host. A key is longer; "v2" or "rpc" is not
# one.
TOKEN = 8
# A percent-escape, which a redirect can write again in the other case.
ESCAPE = re.compile(r"%[0-9A-Fa-f]{2}")
# The library's loggers whose records can quote a URL it asked: at WARNING, an answer whose
# headers do not parse (urllib3.connection). A filter on a logger sees only the records logged on
# it, not those of the loggers under it, so it goes on each of these.
LIBRARY_LOGGERS = ("urllib3.connection", "urllib3.connectionpool")


def spellings(part: str) -> set[str]:
    """A part as given, and as a redirect can write it again: its escapes in upper or in lower
    case (the library keeps the escape of a reserved character as the node wrote it), or
    decoded."""
    if not ESCAPE.search(part):
        return {part}
    upper = ESCAPE.sub(lambda escape: escape.group().upper(), part)
    lower = ESCAPE.sub(lambda escape: escape.group().lower(), part)
    return {part, upper, lower, urllib.parse.unquote(part)}


def pieces(url: str) -> list[str]:
    """The URL and each part of it the library's errors quote, longest first: the host and port
    after any user and password, the host, the path and the query, and on their own each path
    segment, name or value of the query, the user, the password and each label of the host of
    TOKEN characters or more, which a redirect can move elsewhere, in each of their spellings.
    Each both as given and as the library sends it (scheme and host in lower case, some
    characters percent-encoded, dot segments removed). A part of one character, or of slashes
    alone, is left out."""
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
        tokens = [*re.split(r"[/;]", parts.path), *re.split(r"[&=;]", parts.query)]
        tokens += [parts.username, parts.password, *(parts.hostname or "").split(".")]
        found |= {
            spelled
            for token in tokens
            if token and len(token) >= TOKEN
            for spelled in spellings(token)
        }
    kept = (piece for piece in found if piece and len(piece.strip("/")) > 1)
    return sorted(kept, key=lambda piece: (-len(piece), piece))


def without_url(text: str, *urls: str) -> str:
    """`text` with each piece of the URLs replaced by HIDDEN, in one pass, the longest piece first
    where two start at the same place (so a piece of one URL inside a longer piece of another
    does not cut that one short)."""
    found = sorted({piece for url in urls for piece in pieces(url)}, key=lambda p: (-len(p), p))
    if not found:
        return text
    return re.sub("|".join(map(re.escape, found)), HIDDEN, text)


class WithoutUrls(logging.Filter):
    """Takes the URLs it holds out of a record's message and out of the error the record carries,
    as `without_url` does. The error's text, cleaned, joins the message and the error is dropped
    from the record: the header warning carries one whose text quotes the answer's header lines,
    which can quote the URL (a Location), and the services' handler writes a record's error as it
    is (backend/logs.py)."""

    def __init__(self) -> None:
        super().__init__()
        self.urls: list[str] = []

    def filter(self, record: logging.LogRecord) -> bool:
        if self.urls:
            try:
                message = record.getMessage()
                if record.exc_info:
                    message += "\n" + logging.Formatter().formatException(record.exc_info)
            except Exception:  # noqa: BLE001 - a record that does not format is logging's to report
                return True
            record.msg, record.args = without_url(message, *self.urls), ()
            record.exc_info = record.exc_text = None
        return True


LEFT_OUT = WithoutUrls()


def leave_out_of_logs(url: str) -> None:
    """From now on, in this process, the library's own log records leave `url` out (the services
    write a WARNING to their log as it is, backend/logs.py)."""
    if url and url not in LEFT_OUT.urls:
        LEFT_OUT.urls.append(url)
    for name in LIBRARY_LOGGERS:
        logger = logging.getLogger(name)
        if LEFT_OUT not in logger.filters:
            logger.addFilter(LEFT_OUT)
