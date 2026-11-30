"""The list of substitutes (system design 4.3.6; tests/README.md): every substitute the tests use
has a known gap and a compensating test, and the list says whether that test exists, cannot exist
without the real environment, waits for a lead, or does not exist. These tests hold the list to
the repository: a test it names exists, a row that says "exists" names one, and a row that names
no test says plainly why."""

import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
README = ROOT / "tests" / "README.md"
COLUMNS = ["Substitute", "Known gap", "Compensating test", "Status"]
STATUSES = ("exists", "needs the real environment", "waits for ", "none")
# A path in backticks, with or without the name of one test after `::`.
REFERENCE = re.compile(r"`([\w./-]+/[\w.-]+)(?:::(\w+))?`")


def table_rows(text: str) -> list[list[str]]:
    """The rows of the table under 'The substitutes and their gaps', each a list of its cells."""
    section = text.split("## The substitutes and their gaps", 1)[1]
    lines = [line for line in section.splitlines() if line.startswith("|")]
    header = [cell.strip() for cell in lines[0].strip("|").split("|")]
    assert header == COLUMNS
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in lines[2:]]


def references(cell: str) -> list[tuple[str, str | None]]:
    """The paths (and test names) a cell names in backticks."""
    return REFERENCE.findall(cell)


def problem_of(path: str, name: str | None) -> str | None:
    """Why a reference does not hold, or None: the file exists, and so does the test it names."""
    target = ROOT / path
    if not target.exists():
        return f"{path} does not exist"
    if name and not re.search(rf"^\s*def {name}\(", target.read_text("utf-8"), re.MULTILINE):
        return f"{path} has no test {name}"
    return None


ROWS = table_rows(README.read_text(encoding="utf-8"))


def test_the_table_has_a_row_for_each_substitute_of_the_design():
    """4.3.6 names four: the emulator, the memory store, the stand-ins of the outside services
    and Cloud Run's CPU; the code adds its own."""
    substitutes = " ".join(row[0] for row in ROWS)
    for named in ("Firestore emulator", "MemoryStore", "outside services", "Cloud Run's CPU"):
        assert named in substitutes
    assert len(ROWS) >= 12


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row[0][:40])
def test_every_row_has_its_gap_its_test_and_a_status(row):
    assert len(row) == len(COLUMNS)
    assert all(row), f"a cell is empty: {row}"
    assert row[3].startswith(STATUSES), f"unknown status: {row[3]}"


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row[0][:40])
def test_every_test_and_file_the_table_names_exists(row):
    problems = [problem_of(path, name) for cell in row for path, name in references(cell)]
    assert [p for p in problems if p] == []


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row[0][:40])
def test_a_row_that_says_exists_names_what_exists(row):
    if row[3] == "exists":
        assert references(row[2]), f"names no test or file: {row[0]}"


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row[0][:40])
def test_a_row_without_its_test_says_why(row):
    """A test that cannot run, waits or is missing: the row says what is missing and why."""
    if row[3] == "exists":
        return
    reason = row[2] if row[3] in ("none", "needs the real environment") else row[3]
    assert len(reason.split()) >= 4, f"no reason given: {row[0]}"
    if row[3] == "none":
        assert row[2].startswith("None:"), f"says plainly that none exists: {row[0]}"


def test_the_weekly_canary_is_listed_as_not_built():
    canary = next(row for row in ROWS if "outside services" in row[0])
    assert "weekly canary" in canary[2] and "Not built" in canary[2]
    assert canary[3].startswith("waits for ")


def test_the_folders_the_readme_lists_exist():
    """The list at the top names this folder's subfolders, and only those that exist."""
    text = README.read_text(encoding="utf-8").split("## ", 1)[0]
    listed = re.findall(r"^- `([\w-]+)/`", text, re.MULTILINE)
    present = sorted(p.name for p in (ROOT / "tests").iterdir() if p.is_dir() and p.name[0] != "_")
    assert listed and sorted(listed) == present
