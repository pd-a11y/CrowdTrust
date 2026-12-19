"""The node's URL holds the provider's key (NFR-SC-2), and the HTTP library web3 sends through
quotes it in its errors. Here the errors are the libraries' own, from one JSON-RPC call through
web3's HTTP provider with only the network replaced (the name does not resolve, or the node
answers 401), for keys in the path, the query, the password and the host, and for URLs the library
rewrites before it sends them or cannot parse at all: none of the keys is left once the URL is
taken out (rpc_url.py)."""

import io
import socket

import pytest

from backend.adapters.rpc_url import HIDDEN, pieces, without_url

KEYS = ("not-a-real-path-key", "not-a-real-password", "not-a-real-query-key", "notarealhostkey")
URLS = {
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
    # Not sent at all: a host the library cannot parse, with a path, a query or a fragment right
    # after it (its error quotes the host alone), a scheme it has no adapter for, none.
    "bracket": "https://[notarealhostkey.rpc.invalid/v2/not-a-real-path-key",
    "bracket-and-password": "https://user:not-a-real-password@[notarealhostkey.rpc.invalid/v2/x",
    "bracket-and-port": "https://notarealhostkey.rpc.invalid]:8545/v2/not-a-real-path-key",
    "bracket-and-query": "https://[notarealhostkey.rpc.invalid?apikey=not-a-real-query-key",
    "bracket-and-fragment": "https://[notarealhostkey.rpc.invalid#not-a-real-path-key",
    "port-word": "https://notarealhostkey.rpc.invalid:port/v2/not-a-real-path-key",
    "scheme": "ftp://user:not-a-real-password@rpc.invalid/v2/not-a-real-path-key",
    "no-scheme": "rpc.invalid/v2/not-a-real-path-key",
}


@pytest.fixture(params=["unresolved", "answered-401"])
def network(request, monkeypatch):
    """The network under the HTTP library, replaced: the node's name does not resolve, or every
    request is answered with HTTP 401, as a provider answers a wrong key."""
    import urllib3

    if request.param == "unresolved":

        def unresolved(*args, **kwargs):
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

        monkeypatch.setattr(socket, "getaddrinfo", unresolved)
    else:

        def answered(self, method, url, *args, **kwargs):
            body = io.BytesIO(b"")
            return urllib3.response.HTTPResponse(
                body=body, status=401, reason="Unauthorized", preload_content=False, headers={}
            )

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


@pytest.mark.parametrize("url", URLS.values(), ids=URLS.keys())
def test_no_key_of_the_url_is_left_in_the_libraries_errors(network, url):
    error = error_of(url)
    text = f"{type(error).__name__}: {error}"
    assert any(key in text for key in KEYS), "the error does not quote the URL"
    said = without_url(text, url)
    assert [key for key in KEYS if key in said] == []
    assert HIDDEN in said and said.startswith(f"{type(error).__name__}: ")


def test_a_text_without_the_url_is_left_as_it_is():
    text = "ChainError: execution reverted: only the recorder"
    assert without_url(text, URLS["password-and-query"]) == text
    assert without_url(text, "") == text and pieces("") == []


def test_the_pieces_go_from_the_longest_and_none_is_a_slash_or_one_character():
    assert pieces("https://ab.invalid/?q") == ["https://ab.invalid/?q", "ab.invalid"]
