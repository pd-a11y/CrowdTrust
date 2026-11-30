"""Table 4.6 held row by row (system design 4.1.7, 4.3: the trust boundaries are checked by
security tests; 4.3.3: each row of the threat table has a group of tests, with at least one that
fails if the bypass succeeds).

A test that shows a row's countermeasure refusing or holding carries the marker
`@pytest.mark.threat("<row>")`, registered in pyproject.toml. The rows are listed below in the
table's order, each by a short name. A row whose countermeasure cannot be tested here (a property
of a platform, or a step people take) says why instead, and needs no test.

The check collects the Python suite in a separate run (pytest --collect-only), reads the markers
of the collected tests, and fails when a row that can be tested has none, or when a marker names a
row the table does not have. Tests skipped here, such as those that need an emulator, are
collected all the same.
"""

import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SUITES = ("backend", "tests")

# The rows of table 4.6 in the table's order: (short name, why it has no test here, or None).
ROWS = [
    ("forged_requests", None),  # forged or altered vote and account requests
    ("client_changes_data", None),  # a client changes the data
    ("client_post_text", None),  # the post text a client supplies
    ("internal_routes", None),  # an internal route called without authority
    ("secret_leak", None),  # a key leaks
    ("check_abuse", None),  # the check route abused, the quotas spent
    ("coordinated_voting", None),  # coordinated voting, many new accounts
    ("personal_data", None),  # personal data collected too much or leaked
    ("chain_personal_data", None),  # personal data exposed on the chain
    (
        "eavesdropping",
        "HTTPS comes with Cloud Run, Firebase Hosting and the Chrome Web Store: a property of the"
        " platforms, not of this code",
    ),
    ("untrusted_rendering", None),  # untrusted content rendered
    ("reregister_revote", None),  # an account deleted, made again, voting again on a post
    ("impersonated_removal", None),  # a removal of records asked for by a false author
    ("operator_or_stolen_account", None),  # the operator or a stolen team account changes data
]

# Collects the suites named on the command line and prints, on its last line, each test's id with
# the rows its threat markers name.
COLLECT = """
import json, sys
import pytest

class Markers:
    def __init__(self):
        self.found = []

    def pytest_collection_modifyitems(self, items):
        for item in items:
            for mark in item.iter_markers("threat"):
                self.found.append([mark.args[0], item.nodeid])

markers = Markers()
code = pytest.main(["--collect-only", "-q", "-p", "no:cacheprovider", *sys.argv[1:]],
                   plugins=[markers])
print("threats: " + json.dumps(markers.found))
sys.exit(int(code))
"""


def marked_tests() -> dict[str, list[str]]:
    """The collected tests that carry a threat marker, by the row the marker names."""
    run = subprocess.run(
        [sys.executable, "-c", COLLECT, *SUITES],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert run.returncode == 0, run.stdout[-3000:] + run.stderr[-3000:]
    last = run.stdout.strip().splitlines()[-1]
    assert last.startswith("threats: "), last
    found: dict[str, list[str]] = {}
    for row, test in json.loads(last.removeprefix("threats: ")):
        found.setdefault(row, []).append(test)
    return found


def test_every_row_of_table_4_6_has_a_test_or_says_why_it_cannot():
    found = marked_tests()
    names = [name for name, _ in ROWS]
    assert len(names) == len(set(names)) == 14
    unknown = sorted(set(found) - set(names))
    assert unknown == [], f"markers name rows table 4.6 does not have: {unknown}"
    missing = [name for name, reason in ROWS if reason is None and not found.get(name)]
    assert missing == [], f"rows of table 4.6 without a test: {missing}"
    # A row that says it cannot be tested here must not hide a test either.
    untestable = [name for name, reason in ROWS if reason is not None and found.get(name)]
    assert untestable == [], f"rows marked untestable that have tests: {untestable}"
