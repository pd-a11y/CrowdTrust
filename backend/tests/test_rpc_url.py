"""The node's URL holds the provider's key (NFR-SC-2), and the HTTP library web3 sends through
quotes it in its errors. Here the errors are the libraries' own, from one JSON-RPC call through
web3's HTTP provider with only the network replaced (the name does not resolve, or the node
answers 401), for keys in the path, the query, the password and the host, for URLs the library
rewrites before it sends them or cannot parse at all, and for a node that redirects the call with
the key in another place: none of the keys is left once the URL is taken out (rpc_url.py)."""

import io
import socket

import pytest

from backend.adapters.rpc_url import HIDDEN, pieces, without_url

KEYS = (
    *("not-a-real-path-key", "not-a-real-password", "not-a-real-query-key", "notarealhostkey"),
    *("kq7zx", "qz8wv", "pw9xz"),
)
SENT = {
    # Keys too short to be taken out on their own (rpc_url.TOKEN): the path, the query and the
    # whole URL cover them.
    "short-path-key": "https://rpc.invalid/v2/kq7zx",
    "short-query-key": "https://rpc.invalid/?key=qz8wv",
    "short-password": "https://user:pw9xz@rpc.invalid/v2/not-a-real-path-key",
    "path": "https://rpc.invalid/v2/not-a-real-path-key",
    "password-and-query": "https://user:not-a-real-password@rpc.invalid/?apikey=not-a-real-query-key",
    "no-path": "https://user:not-a-real-password@rpc.invalid?apikey=not-a-real-query-key",
    "host": "https://notarealhostkey.rpc.invalid:8545/not-a-real-path-key/",
    "ipv6": "https://[::1]:8545/v2/not-a-real-path-key",
    # Sent otherwise than given: scheme and host in lower case, characters percent-encoded or
    # their escapes in upper case, dot segments removed.
    "capitals": "HTTPS://user:not-a-real-password@NotARealHostKey.Rpc.Invalid/not-a-real-path-key",
    "escape": "https://rpc.invalid/v2/not-a-real-path-key%2fx",
    "bars": "https://rpc.invalid/not|a|real|path|key/not-a-real-path-key",
    "dots": "https://rpc.invalid/a/../v2/not-a-real-path-key",
}
# Not sent at all: an unclosed "[" with a path, a query or a fragment right after the host (its
# error quotes the host alone); a host and port the library cannot parse, a "]" with no "[" or a
# word for a port (its error quotes both); a scheme it has no adapter for; none.
UNSENT = {
    "bracket": "https://[notarealhostkey.rpc.invalid/v2/not-a-real-path-key",
    "bracket-and-password": "https://user:not-a-real-password@[notarealhostkey.rpc.invalid/v2/x",
    "bracket-and-query": "https://[notarealhostkey.rpc.invalid?apikey=not-a-real-query-key",
    "bracket-and-fragment": "https://[notarealhostkey.rpc.invalid#not-a-real-path-key",
    "bracket-and-port": "https://notarealhostkey.rpc.invalid]:8545/v2/not-a-real-path-key",
    "port-word": "https://notarealhostkey.rpc.invalid:port/v2/not-a-real-path-key",
    "scheme": "ftp://user:not-a-real-password@rpc.invalid/v2/not-a-real-path-key",
    "no-scheme": "rpc.invalid/v2/not-a-real-path-key",
}
URLS = {**SENT, **UNSENT}


def unresolved(*args, **kwargs):
    raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")


def answer(status: int, reason: str, headers: dict):
    import urllib3

    return urllib3.response.HTTPResponse(
        body=io.BytesIO(b""), status=status, reason=reason, preload_content=False, headers=headers
    )


@pytest.fixture(params=["unresolved", "answered-401"])
def network(request, monkeypatch):
    """The network under the HTTP library, replaced: the node's name does not resolve, or every
    request is answered with HTTP 401, as a provider answers a wrong key. No name resolves in
    either, so a stand-in that stopped taking effect could not reach a real node."""
    import urllib3

    monkeypatch.setattr(socket, "getaddrinfo", unresolved)
    if request.param == "answered-401":

        def answered(self, method, url, *args, **kwargs):
            return answer(401, "Unauthorized", {})

        monkeypatch.setattr(urllib3.connectionpool.HTTPConnectionPool, "urlopen", answered)
    return request.param


def error_of(url: str) -> Exception:
    """The error one JSON-RPC call to `url` ends in, through web3's HTTP provider, which asks
    once (its own retries only repeat the same error)."""
    from web3 import HTTPProvider, Web3

    w3 = Web3(HTTPProvider(url, request_kwargs={"timeout": 5}, exception_retry_configuration=None))
    try:
        w3.eth.chain_id  # noqa: B018 - the call is the point
    except Exception as error:  # noqa: BLE001 - whichever the library raises
        return error
    pytest.fail("the call did not fail")


@pytest.mark.parametrize("name", URLS)
def test_no_key_of_the_url_is_left_in_the_libraries_errors(network, name):
    import requests
    from requests.exceptions import InvalidSchema, InvalidURL, MissingSchema

    url = URLS[name]
    error = error_of(url)
    # The error the stand-in makes, or the library's refusal before anything is sent.
    if name in UNSENT:
        assert isinstance(error, (InvalidURL, InvalidSchema, MissingSchema)), repr(error)
    elif network == "unresolved":
        assert isinstance(error, requests.ConnectionError), repr(error)
    else:
        assert isinstance(error, requests.HTTPError), repr(error)
        assert error.response.status_code == 401
    text = f"{type(error).__name__}: {error}"
    assert any(key in text for key in KEYS), "the error does not quote the URL"
    said = without_url(text, url)
    assert [key for key in KEYS if key in said] == []
    assert HIDDEN in said and said.startswith(f"{type(error).__name__}: ")


# A node that redirects: the library asks the URL it was sent on to, and its error quotes that
# URL, the key in another place: another path, a query on another host, out of the query, or in
# the user and password the library keeps on the same host.
REDIRECTS = {
    "another-path": (SENT["path"], "/v3/not-a-real-path-key"),
    "into-a-query": (SENT["path"], "https://moved.invalid/?apikey=not-a-real-path-key"),
    "out-of-a-query": (SENT["password-and-query"], "/v3/not-a-real-query-key"),
    "with-the-password": (SENT["no-path"], "/elsewhere"),
}


@pytest.mark.parametrize("name", REDIRECTS)
def test_a_key_the_node_redirects_elsewhere_is_left_out_as_well(monkeypatch, name):
    import requests
    import urllib3

    url, location = REDIRECTS[name]
    asked = []

    def answered(self, method, url, *args, **kwargs):
        asked.append(url)
        if len(asked) == 1:
            return answer(307, "Temporary Redirect", {"Location": location})
        return answer(404, "Not Found", {})

    monkeypatch.setattr(socket, "getaddrinfo", unresolved)
    monkeypatch.setattr(urllib3.connectionpool.HTTPConnectionPool, "urlopen", answered)
    error = error_of(url)
    assert isinstance(error, requests.HTTPError) and error.response.status_code == 404
    assert len(asked) == 2
    text = f"{type(error).__name__}: {error}"
    assert any(key in text for key in KEYS), "the error does not quote the URL"
    assert [key for key in KEYS if key in without_url(text, url)] == []


def test_a_text_without_the_url_is_left_as_it_is():
    text = "ChainError: execution reverted: only the recorder"
    assert without_url(text, URLS["password-and-query"]) == text
    assert without_url(text, "") == text and pieces("") == []


def test_the_pieces_go_from_the_longest_and_none_is_a_slash_or_one_character():
    assert pieces("https://ab.invalid/?q") == ["https://ab.invalid/?q", "ab.invalid"]


def test_a_part_of_eight_characters_or_more_is_a_piece_of_its_own():
    """A path segment, a name or value of the query, a user or a password: a key is longer, and
    "v2" or a seven-letter word is not taken out wherever it stands."""
    found = pieces("https://abcdefgh:12345678@ab.invalid/v2/abcdefg/segments?k=values12&longname")
    assert {"abcdefgh", "12345678", "segments", "values12", "longname"} <= set(found)
    assert not {"v2", "abcdefg", "k"} & set(found)
