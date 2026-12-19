"""The three keys of 4.1.4.10 (figure 4.4's Keys): read from the environment, without the white
space around them, and never in a repr. That no key stands behind a post's pseudonym is
test_pseudonym's."""

import pytest

from backend.adapters.keys import Keys

SAMPLE = "a sample value"


def test_no_key_reaches_a_repr():
    keys = Keys(signing_key=SAMPLE, rpc_url=SAMPLE, fact_check_api_key=SAMPLE)
    assert SAMPLE not in repr(keys) and SAMPLE not in str(keys)


def test_the_environment_variables_are_the_way_in(monkeypatch):
    """4.1.9: Cloud Run fills them from Secret Manager when a revision starts."""
    monkeypatch.setenv("CHAIN_PRIVATE_KEY", "s")
    monkeypatch.setenv("CHAIN_RPC_URL", "r")
    monkeypatch.setenv("FACTCHECK_API_KEY", "f")
    assert Keys.from_environment() == Keys("s", "r", "f")


@pytest.mark.parametrize("around", [("", "\r\n"), ("", "\n"), ("  ", " \t ")])
def test_the_white_space_around_a_value_is_dropped(monkeypatch, around):
    """A secret added with a line end (print on Windows writes CR LF) is kept with it by Secret
    Manager and handed over as it is: the key is the value without it."""
    before, after = around
    for name in ("CHAIN_PRIVATE_KEY", "CHAIN_RPC_URL", "FACTCHECK_API_KEY"):
        monkeypatch.setenv(name, f"{before}{name.lower()}{after}")
    assert Keys.from_environment() == Keys(
        "chain_private_key", "chain_rpc_url", "factcheck_api_key"
    )


def test_an_empty_value_stays_empty(monkeypatch):
    """Empty, or white space only: no key, as when the variable is not there."""
    monkeypatch.setenv("CHAIN_PRIVATE_KEY", "\r\n")
    monkeypatch.delenv("CHAIN_RPC_URL", raising=False)
    monkeypatch.setenv("FACTCHECK_API_KEY", " ")
    assert Keys.from_environment() == Keys()
