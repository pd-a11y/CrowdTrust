"""The runbook (system design 4.2.5, C.8): the nine things the design names, in its order, then
its two sections on getting data back, restoring the whole database and repairing documents from
point-in-time recovery. Every pointer at a section, in any file, names the section it means; the
table of alerts agrees with the alert policies; and each command the runbook and the other
documents print names a script or a tool that is in the repository, with the subcommands and the
options it really takes, so that the person on call never meets a command that is not there."""

import importlib.util
import pathlib
import re
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
RUNBOOK = (ROOT / "docs" / "runbook.md").read_text(encoding="utf-8")

RESTORE = "Restoring the database"
REPAIR = "Repairing documents from point-in-time recovery"

# A path of the repository's own scripts and tools, as a command names it.
PROGRAM = re.compile(r"(?:infra|tools|chain)/[\w-]+\.(?:sh|py)")


def numbered_sections(text: str) -> dict[str, str]:
    """The runbook's numbered sections, `## N. Title`, by title, each with its text."""
    parts = re.split(r"^## \d+\. (.+)$", text, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def commands(section: str) -> list[str]:
    """The lines of the section's bash blocks."""
    blocks = re.findall(r"```bash\n(.*?)```", section, flags=re.DOTALL)
    return [line.strip() for block in blocks for line in block.splitlines() if line.strip()]


# The options of the tools that read the chain are declared in one module both use.
SHARED_OPTIONS = "tools/chain_reads.py"


def options_of(program: str) -> set[str]:
    """The long options a Python tool declares to argparse, with those it takes from
    SHARED_OPTIONS when it calls that module's add_read_options."""
    source = (ROOT / program).read_text(encoding="utf-8")
    if "add_read_options(" in source:
        source += (ROOT / SHARED_OPTIONS).read_text(encoding="utf-8")
    return set(re.findall(r"add_argument\(\s*\"(--[\w-]+)\"", source))


def subcommands_of(script: str) -> set[str]:
    """The subcommands a shell script's final `case` takes, such as `on)`."""
    source = (ROOT / script).read_text(encoding="utf-8")
    return set(re.findall(r"^  ([\w-]+)\)$", source, flags=re.MULTILINE))


SECTIONS = numbered_sections(RUNBOOK)


ON_CALL = "On call"
MAINTENANCE = "Maintenance mode"
INCIDENTS = "Incidents"
CORRECTION = "Correcting a wrongly matched fact-check"
BREACH = "A personal-data breach"
VOIDING = "Voiding a group of suspicious accounts"
REMOVAL = "Removing an author's record or a pasted text"

# The nine things of 4.2.5, in the design's order, then what the design describes beside them.
TITLES = [
    ON_CALL,
    MAINTENANCE,
    "Rollback",
    "Key rotation",
    INCIDENTS,
    CORRECTION,
    BREACH,
    VOIDING,
    REMOVAL,
    RESTORE,
    REPAIR,
]


def number(title: str) -> int:
    """The number of the runbook's section with this title."""
    return TITLES.index(title) + 1


def test_the_runbook_has_the_nine_things_in_the_designs_order_then_the_two_ways_back():
    assert list(SECTIONS) == TITLES
    numbers = re.findall(r"^## (\d+)\. ", RUNBOOK, flags=re.MULTILINE)
    assert numbers == [str(n) for n in range(1, len(TITLES) + 1)]
    assert "the runbook states nine things, sections 1 to 9 in the design's order" in RUNBOOK
    assert "Sections 10 and 11 are what the design describes beside the nine" in RUNBOOK


def test_on_call_answers_within_the_designs_hour_and_names_roles_only():
    on_call = SECTIONS[ON_CALL]
    assert "answers within an hour between 09:00 and 23:00 Malaysian time" in on_call
    assert "Extension and Backend Lead" in on_call and "Coordinator and Test Lead" in on_call
    assert "to be confirmed" not in RUNBOOK


def test_the_breach_section_states_the_designs_steps_and_what_is_left_open():
    breach = SECTIONS[BREACH]
    steps = [
        "infra/maintenance.sh on",
        "Rotate the keys (section 4)",
        "within 72 hours",
        "within seven days after telling the Commissioner",
        "Record it (section 5)",
    ]
    places = [breach.index(step) for step in steps]
    assert places == sorted(places)
    # The keys are the secrets the configuration keeps; the runbook names no retired one.
    for secret in monitoring.config.SECRETS:
        assert secret in breach, secret
    for secret, variable in monitoring.config.RETIRED_SECRETS.items():
        assert secret not in RUNBOOK and variable not in RUNBOOK, secret
    assert "a new contract" in breach
    # 4.1.8.5: a post's pseudonym is random and kept with the post, so no key is rotated for it.
    assert "No key stands behind a post's pseudonym" in one_line(breach)
    assert "the outsider's check needs both" not in one_line(RUNBOOK)
    assert "depends on what leaked" in breach
    open_points = breach.split("What the design leaves open", 1)[1]
    assert "who tells the Commissioner, and through which form" in open_points
    assert "who judges whether the breach causes or may cause significant harm" in open_points


def test_a_new_signing_key_means_a_new_contract_checked_on_its_own():
    """The recorder is immutable, so a new signing key means a new contract (docs/chain/README.md).
    The verification reads one contract at a time (4.2.5.4): the new contract's address and
    deployment block change together, as after a restore, and the old contract is checked on its
    own, from its own deployment block; the breach section's rotation points at section 4."""
    together = "`CHAIN_CONTRACT_ADDRESS` and `CHAIN_FIRST_BLOCK` together"
    keys = one_line(SECTIONS[KEYS])
    signing = keys.split("- The signing key:", 1)[1]
    assert together in signing
    assert together in one_line(SECTIONS[RESTORE])
    assert signing.index("python chain/deploy.py") < signing.index("CHAIN_FIRST_BLOCK")
    assert f"done in maintenance mode (section {number(MAINTENANCE)})" in signing
    # The table of contracts: the new contract's first day is its first DayRecorded event, and
    # the old contract served to the day before it.
    assert "the day of its first `DayRecorded` event" in signing
    assert "the old contract's last day the day before it" in signing
    # The old contract's own check: one contract, from its block, with the options the tool takes.
    (check,) = [line for line in commands(SECTIONS[KEYS]) if "tools/verify_audit.py" in line]
    given = re.findall(r"(?<![\w-])--[\w-]+", check)
    assert set(given) <= options_of("tools/verify_audit.py")
    assert given.count("--contract") == 1 and "--from-block" in given
    assert "--contract <the old contract>" in check
    breach = one_line(SECTIONS[BREACH])
    rotation = breach.split("the signing key (`chain-private-key`)", 1)[1]
    assert f"the old contract checked on its own, as section {number(KEYS)} says" in rotation
    chain = one_line((ROOT / "docs" / "chain" / "README.md").read_text(encoding="utf-8"))
    assert "A new signing key means a new contract" in chain
    for text in (RUNBOOK, chain):
        assert "CHAIN_AUDIT_CONTRACTS" not in text


def one_line(text: str) -> str:
    """The text with every run of white space, line breaks and comment marks between words
    included, made one space, so that a sentence wrapped over two lines is found whole."""
    return re.sub(r"\s+(?:#\s+)?", " ", text)


ROLLBACK = "Rollback"
KEYS = "Key rotation"

# Where a file points at a section of the runbook: the words around the number, as the file has
# them, with {} for each number, and the title of each section meant, in the same order. Every
# reference of every file that cites the runbook is a row: the test below the table counts them.
POINTERS = [
    # ---- the tools
    ("tools/repair_from_pitr.py", "(system design 4.2.5, docs/runbook.md section {})", REPAIR),
    ("tools/repair_from_pitr.py", "infra/restore.sh (docs/runbook.md, section {})", RESTORE),
    (
        "tools/erase.py",
        "after the request has been checked (docs/runbook.md, section {})",
        REMOVAL,
    ),
    (
        "tools/correct_fact_check.py",
        "docs/runbook.md, section {} (system design 4.2.5): an administrator",
        CORRECTION,
    ),
    # ---- the service
    (
        "backend/service/service.py",
        "(4.2.5; docs/runbook.md, section {}): a script calls it",
        CORRECTION,
    ),
    (
        "backend/service/settlement.py",
        "docs/runbook.md, section {} (4.2.5): an administrator",
        CORRECTION,
    ),
    # ---- infra/
    ("infra/maintenance.sh", "(system design 4.2.5, docs/runbook.md section {})", MAINTENANCE),
    ("infra/maintenance.sh", "then run this again (docs/runbook.md, section {})", MAINTENANCE),
    (
        "infra/restore.sh",
        "docs/incidents/YYYY-MM-DD-<slug>.md (docs/runbook.md, section {})",
        INCIDENTS,
    ),
    ("infra/README.md", "no build (`docs/runbook.md`, section {})", MAINTENANCE),
    ("infra/README.md", "which are a person's (`docs/runbook.md`, section {})", RESTORE),
    # infra/monitoring.py: each policy's response, then the record every alert leaves.
    ("infra/monitoring.py", "Record the alert as docs/runbook.md, section {} says", INCIDENTS),
    (
        "infra/monitoring.py",
        "section {} (the request lines with status 500 and up), and section {} if it",
        (ON_CALL, ROLLBACK),
    ),
    ("infra/monitoring.py", "section {} (the request lines' `calls`, by dependency)", ON_CALL),
    ("infra/monitoring.py", "section {} (the events external_failure, by dependency)", ON_CALL),
    (
        "infra/monitoring.py",
        "section {} (the events degraded_check and external_failure)",
        ON_CALL,
    ),
    ("infra/monitoring.py", "section {} (the run_summary lines of the chain jobs)", ON_CALL),
    ("infra/monitoring.py", "section {} (the events chain_balance_low)", ON_CALL),
    (
        "infra/monitoring.py",
        "section {} (Cloud Scheduler's last runs and the internal service's lines)",
        ON_CALL,
    ),
    ("infra/monitoring.py", "section {} (the run_summary lines of the recheck)", ON_CALL),
    ("infra/monitoring.py", 'is billed from its first read.", "section {}",', ON_CALL),
    ("infra/monitoring.py", "section {} (Cloud Run, Metrics)", ON_CALL),
    ("infra/monitoring.py", "section {} (Cloud Run, Metrics, and the request log)", ON_CALL),
    (
        "infra/monitoring.py",
        "section {} (the events rate_limited), and the limits in config/prod.env",
        ON_CALL,
    ),
    ("infra/monitoring.py", "section {} (the events check_failed)", ON_CALL),
    ("infra/monitoring.py", "section {} (the events check_done)", ON_CALL),
    (
        "infra/monitoring.py",
        "section {} (the events client_recognition_failures, by client_version)",
        ON_CALL,
    ),
    ("infra/monitoring.py", 'with suspicious votes (R5, FR-VT-3).", "section {}",', VOIDING),
    ("infra/monitoring.py", 'compute it by hand and report the defect.", "section {}",', VOIDING),
    ("infra/monitoring.py", "section {} (the events expired_rate_limits_deleted)", ON_CALL),
    (
        "infra/monitoring.py",
        "section {} (the events unhandled_error and the request lines at 503)",
        ON_CALL,
    ),
    (
        "infra/monitoring.py",
        "section {} (Cloud Run, Revisions and Metrics), and section {} if it began",
        (ON_CALL, ROLLBACK),
    ),
    # ---- backend/README.md
    (
        "backend/README.md",
        "the three scheduler jobs with it (`docs/runbook.md`, section {})",
        MAINTENANCE,
    ),
    ("backend/README.md", "after the request is checked (`docs/runbook.md`, section {})", REMOVAL),
    ("backend/README.md", "the wrong post (4.2.5) | section {} |", CORRECTION),
    ("backend/README.md", "or erases one post (UC-12) | section {} |", REMOVAL),
    ("backend/README.md", "(reads only, UC-14) | section {} |", ON_CALL),
    ("backend/README.md", "an account's deletion removed (4.2.5) | section {} |", REPAIR),
    ("backend/README.md", "voids a group of accounts (4.1.7) | section {} |", VOIDING),
    # ---- docs/
    (
        "docs/setup/deployment.md",
        "`docs/runbook.md`, section {}, lists every alert and where",
        ON_CALL,
    ),
    (
        "docs/setup/deployment.md",
        "and back to `false` after (`docs/runbook.md`, section {})",
        MAINTENANCE,
    ),
    ("docs/setup/deployment.md", "**Alerts** (table 4.10): `docs/runbook.md`, section {}", ON_CALL),
    (
        "docs/setup/deployment.md",
        "A failed run is the alarm (`docs/runbook.md`, section {})",
        ON_CALL,
    ),
    (
        "docs/setup/deployment.md",
        "Two ways back (`docs/runbook.md`, sections {} and {})",
        (RESTORE, REPAIR),
    ),
    (
        "docs/setup/deployment.md",
        "the restore's own pull request (`docs/runbook.md`, section {}, step 8)",
        RESTORE,
    ),
    (
        "docs/decommissioning.md",
        "reports nothing pending (`docs/runbook.md`, section {}, where to look)",
        ON_CALL,
    ),
    ("docs/decommissioning.md", "a restore left behind (`docs/runbook.md`, section {};", RESTORE),
    (
        "docs/troubleshooting.md",
        "An alert email has its own page: `docs/runbook.md`, section {}",
        ON_CALL,
    ),
    (
        "docs/troubleshooting.md",
        "Going back to the revision before is `docs/runbook.md`, section {}",
        ROLLBACK,
    ),
    ("docs/readiness.md", "each alert of `docs/runbook.md`, section {}, raised once", ON_CALL),
    ("docs/readiness.md", "`docs/runbook.md`, section {} (the answering hours", ON_CALL),
    ("docs/readiness.md", "the two open points of section {}, a personal-data breach", BREACH),
    (
        "docs/incidents/README.md",
        "Each operation of `docs/runbook.md`, sections {} to {}, leaves one too",
        (CORRECTION, REPAIR),
    ),
    ("docs/incidents/README.md", "| An alert | section {} |", ON_CALL),
    (
        "docs/incidents/README.md",
        "| A correction of a wrongly matched fact-check | section {} |",
        CORRECTION,
    ),
    ("docs/incidents/README.md", "| A personal-data breach | section {} |", BREACH),
    ("docs/incidents/README.md", "| A voiding of suspicious accounts | section {} |", VOIDING),
    (
        "docs/incidents/README.md",
        "| A removal of an author's record or a pasted text | section {} |",
        REMOVAL,
    ),
    ("docs/incidents/README.md", "| A database restore | section {} |", RESTORE),
    ("docs/incidents/README.md", "| A repair from point-in-time recovery | section {} |", REPAIR),
    (
        "docs/drills.md",
        "a revision of `crowdtrust-jobs` that reads it (`docs/runbook.md`, section {})",
        KEYS,
    ),
    ("docs/drills.md", "The drill follows `docs/runbook.md`, section {}, with two", RESTORE),
    ("docs/drills.md", "stays with the first database made (section {})", RESTORE),
    ("docs/drills.md", "through the preview of section {}, which reads", REPAIR),
    ("docs/drills.md", "steps 3, 4, 7 and 8 of section {}, whose pull request", RESTORE),
    ("docs/drills.md", "and anything that differed from section {}.", RESTORE),
    (
        "docs/chain/README.md",
        "The whole procedure is in `docs/runbook.md`, sections {} and {}",
        (KEYS, RESTORE),
    ),
    (
        "docs/chain/README.md",
        "the ones the incident record keeps (`docs/runbook.md`, section {})",
        RESTORE,
    ),
    # ---- the runbook's references to itself
    (
        "docs/runbook.md",
        "the runbook states nine things, sections {} to {} in the design's order",
        (ON_CALL, REMOVAL),
    ),
    ("docs/runbook.md", "Sections {} and {} are what the design describes", (RESTORE, REPAIR)),
    (
        "docs/runbook.md",
        "the request lines with `jsonPayload.status>=500`; section {} if it began with a "
        "deployment | sections {} and {} |",
        (ROLLBACK, ON_CALL, ROLLBACK),
    ),
    (
        "docs/runbook.md",
        "the request lines of `/checks` and their `calls`, by dependency | section {} |",
        ON_CALL,
    ),
    ("docs/runbook.md", '`jsonPayload.event="external_failure"` | section {} |', ON_CALL),
    (
        "docs/runbook.md",
        '`"degraded_check"` (`kind`) and `"external_failure"` | section {} |',
        ON_CALL,
    ),
    ("docs/runbook.md", "the chain jobs' `run_summary`; the wallet | section {} |", ON_CALL),
    ("docs/runbook.md", "`balance_days_left`; top the wallet up | section {} |", ON_CALL),
    (
        "docs/runbook.md",
        "Cloud Scheduler's last runs; the internal service's lines | section {} |",
        ON_CALL,
    ),
    ("docs/runbook.md", "the recheck's `run_summary` | section {} |", ON_CALL),
    ("docs/runbook.md", "Firestore, that database's Usage | section {} |", ON_CALL),
    ("docs/runbook.md", "Cloud Run, Metrics (instances) | section {} |", ON_CALL),
    ("docs/runbook.md", "Cloud Run's request log; Metrics | section {} |", ON_CALL),
    ("docs/runbook.md", "the limits in `config/prod.env` | section {} |", ON_CALL),
    ("docs/runbook.md", "`post_id` and `model_version` | section {} |", ON_CALL),
    ("docs/runbook.md", "the recheck backlog follows | section {} |", ON_CALL),
    ("docs/runbook.md", "a release, or X changed its pages | section {} |", ON_CALL),
    (
        "docs/runbook.md",
        "any `suspicious_votes` event | section {} | section {} |",
        (VOIDING, VOIDING),
    ),
    (
        "docs/runbook.md",
        "Cloud Run, Revisions and Metrics; section {} if it began with a deployment "
        "| sections {} and {} |",
        (ROLLBACK, ON_CALL, ROLLBACK),
    ),
    (
        "docs/runbook.md",
        "compute the report by hand (section {}) and report the defect | section {} |",
        (VOIDING, VOIDING),
    ),
    ("docs/runbook.md", "the TTL policy on `rate_limits` (Firestore, TTL) | section {} |", ON_CALL),
    ("docs/runbook.md", "its `kind`; the request lines at 503 | section {} |", ON_CALL),
    ("docs/runbook.md", "Each failure is an incident (section {})", INCIDENTS),
    ("docs/runbook.md", "The allowance is the first database's (section {})", RESTORE),
    ("docs/runbook.md", "Each alert handled is recorded as section {} says", INCIDENTS),
    ("docs/runbook.md", "(table 4.10, alert above 0); section {} says what to do", VOIDING),
    ("docs/runbook.md", "(`tools/void_accounts.py report <day>`, section {})", VOIDING),
    ("docs/runbook.md", "once each on-call day, signed in as in section {}, step 2", CORRECTION),
    ("docs/runbook.md", "A `different_claim` goes to section {}.", CORRECTION),
    (
        "docs/runbook.md",
        "a pasted text to go goes to section {}, and must be done within 21 days",
        REMOVAL,
    ),
    ("docs/runbook.md", "After a rollback (section {})", ROLLBACK),
    ("docs/runbook.md", "each operation of sections {} to {} and each drill", (CORRECTION, REPAIR)),
    ("docs/runbook.md", "during a restore (section {}) it waits", RESTORE),
    ("docs/runbook.md", "--option different_claim` lists them (section {}; one document", ON_CALL),
    ("docs/runbook.md", "`votes_voided` in the output: section {})", VOIDING),
    ("docs/runbook.md", "(section {}): the report, what you checked, the post", INCIDENTS),
    (
        "docs/runbook.md",
        "(C.2). Maintenance mode (section {}), which holds the routes",
        MAINTENANCE,
    ),
    ("docs/runbook.md", "Maintenance mode on (section {}), so that nothing more", MAINTENANCE),
    ("docs/runbook.md", "Rotate the keys (section {})", KEYS),
    ("docs/runbook.md", "and the old contract checked on its own, as section {} says", KEYS),
    ("docs/runbook.md", "so it is done in maintenance mode (section {})", MAINTENANCE),
    ("docs/runbook.md", "Record it (section {}): what leaked", INCIDENTS),
    ("docs/runbook.md", "were told. Section {} ends maintenance mode", MAINTENANCE),
    ("docs/runbook.md", "each post it lists is one `suspicious_votes` line (section {})", ON_CALL),
    ("docs/runbook.md", "as in section {}, step 2. Print the day's", CORRECTION),
    ("docs/runbook.md", "if that verdict is ever corrected (section {})", CORRECTION),
    ("docs/runbook.md", "On a post a correction paused today (section {})", CORRECTION),
    ("docs/runbook.md", "(section {}): the alert's lines", INCIDENTS),
    ("docs/runbook.md", "not through the API (as in section {}): the Data Access", CORRECTION),
    ("docs/runbook.md", "not through the API, so maintenance mode (section {})", MAINTENANCE),
    (
        "docs/runbook.md",
        "Record the request and the run in `docs/incidents/` (section {})",
        INCIDENTS,
    ),
    ("docs/runbook.md", "a point repair (section {}) cannot mend it", REPAIR),
    ("docs/runbook.md", "The monthly budget of section {} is what watches that cost", ON_CALL),
    ("docs/runbook.md", "the Firestore alert of section {} counts each database apart", ON_CALL),
    ("docs/runbook.md", "1. Maintenance on (section {}):", MAINTENANCE),
    (
        "docs/runbook.md",
        "`gcloud auth application-default login`, as in section {}, step 2)",
        CORRECTION,
    ),
    ("docs/runbook.md", "The incident record (section {}): the cause", INCIDENTS),
    ("docs/runbook.md", "An author's record or a pasted text removed since (section {})", REMOVAL),
    ("docs/runbook.md", "accounts voided since (section {})", VOIDING),
    ("docs/runbook.md", "as in section {}, step 2. 2. Find the minute", CORRECTION),
    ("docs/runbook.md", "the minute before the error (from the logs, section {})", ON_CALL),
    ("docs/runbook.md", "does not exist now: an erasure (section {})", REMOVAL),
    ("docs/runbook.md", "the mark of a removed author (section {})", REMOVAL),
    ("docs/runbook.md", "restore the whole database to that minute instead (section {})", RESTORE),
    ("docs/runbook.md", "Record the incident (section {}): the error, the minute", INCIDENTS),
]


def titles_of(title) -> tuple[str, ...]:
    return title if isinstance(title, tuple) else (title,)


def pointer(words: str, title) -> str:
    """The words of a row with the numbers of the sections it means."""
    return words.format(*(number(each) for each in titles_of(title)))


@pytest.mark.parametrize("path, words, title", POINTERS)
def test_a_pointer_at_the_runbook_names_the_section_it_means(path, words, title):
    text = one_line((ROOT / path).read_text(encoding="utf-8"))
    assert words.count("{}") == len(titles_of(title))
    assert pointer(words, title) in text


# A section of the runbook named in another file, after the runbook's name.
CITED = re.compile(r"docs/runbook\.md`?,? sections? (\d+)(?: and (\d+))?")


def tracked_text_files() -> list[pathlib.Path]:
    """The repository's files that could cite the runbook (documents, scripts, Python and
    workflows): the tracked ones and the new ones git does not ignore."""
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"]
        + ["*.md", "*.py", "*.sh", "*.yml"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    return [ROOT / name for name in listed if (ROOT / name).is_file()]


def test_every_section_of_the_runbook_another_file_cites_exists():
    for path in tracked_text_files():
        for cited in CITED.finditer(one_line(path.read_text(encoding="utf-8", errors="replace"))):
            for n in filter(None, cited.groups()):
                assert 1 <= int(n) <= len(TITLES), f"{path}: {cited.group()}"


def test_every_section_the_runbook_cites_of_itself_exists():
    for n in re.findall(r"\bsections? (\d+)", RUNBOOK):
        assert 1 <= int(n) <= len(TITLES), n


# A reference to a numbered section in a file that cites the runbook: "section 6", "Section 2",
# "sections 10 and 11", "sections 6 to 11". A number followed by a dot and a digit is the
# design's (4.2.5), not the runbook's.
REFERENCE = re.compile(r"\b[Ss]ections? \d+(?!\.\d|\d)(?:(?:,| and| to) \d+(?!\.\d|\d))*")


def citing_files() -> dict[str, str]:
    """Every file that names the runbook, by its path, as one line; the tests are left out,
    since they only build such strings."""
    found = {}
    for path in tracked_text_files():
        relative = path.relative_to(ROOT).as_posix()
        if "tests" in relative.split("/"):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if "runbook" in text:
            found[relative] = one_line(text)
    return found


def test_every_reference_to_a_section_of_the_runbook_is_a_row_of_the_table():
    """A new reference, in any file, without its row in POINTERS fails here: each file's numbers
    are as many as its rows give, and each lies inside the words of one of its rows."""
    files = citing_files()
    assert "docs/runbook.md" in files and "infra/monitoring.py" in files
    assert {path for path, _, _ in POINTERS} <= set(files)
    for path, text in files.items():
        numbers = [
            reference.start() + found.start()
            for reference in REFERENCE.finditer(text)
            for found in re.finditer(r"\d+", reference.group())
        ]
        rows = [(words, title) for where, words, title in POINTERS if where == path]
        assert len(numbers) == sum(len(titles_of(title)) for _, title in rows), path
        covered = set()
        for words, title in rows:
            said = pointer(words, title)
            start = text.find(said)
            while start != -1:
                covered.update(range(start, start + len(said)))
                start = text.find(said, start + 1)
        missing = [text[max(0, at - 40) : at + 10] for at in numbers if at not in covered]
        assert not missing, f"{path}: no row for {missing}"


def test_a_section_of_the_runbook_is_named_by_its_number_in_digits():
    """The table above holds a reference by the digits of its number: "item six of the runbook"
    would stand outside it, and a renumbering would pass it by."""
    words = r"one|two|three|four|five|six|seven|eight|nine|ten|eleven"
    in_words = re.compile(rf"\b(?:item|section|part) (?:{words}) of the runbook\b", re.IGNORECASE)
    for path, text in citing_files().items():
        assert not in_words.search(text), path


@pytest.mark.parametrize("title", [RESTORE, REPAIR])
def test_every_command_of_the_section_is_in_the_repository(title):
    lines = [line for line in commands(SECTIONS[title]) if PROGRAM.search(line)]
    assert lines, "the section gives no command of the repository"
    for line in lines:
        program = PROGRAM.search(line).group()
        assert (ROOT / program).is_file(), f"{program} is not in the repository"
        if program.endswith(".py"):
            given = set(re.findall(r"(?<![\w-])--[\w-]+", line))
            missing = given - options_of(program)
            assert not missing, f"{program} takes no {sorted(missing)}"
        elif subcommands_of(program):
            words = line.split()
            subcommand = words[words.index(program) + 1]
            assert subcommand in subcommands_of(program), f"{program} has no {subcommand}"


def test_the_restore_runs_every_step_from_maintenance_on_to_off():
    section = SECTIONS[RESTORE]
    lines = commands(section)
    steps = [
        "infra/maintenance.sh on",
        "infra/restore.sh from-backup",
        "infra/restore.sh to-minute",
        "infra/01-project.sh",
        "python chain/deploy.py",
        "python tools/lost_entries.py",
        "infra/maintenance.sh off",
        "python tools/verify_audit.py",
    ]
    places = [next(i for i, line in enumerate(lines) if step in line) for step in steps]
    assert places == sorted(places)
    assert "FIRESTORE_DATABASE=" in section and "CHAIN_CONTRACT_ADDRESS" in section
    assert "docs/chain/README.md" in section and "incident record" in section


def test_the_restore_says_at_maintenance_on_that_nothing_else_is_merged():
    """config/prod.env keeps MAINTENANCE_MODE=false until the restore's own pull request, so any
    other merge to main would reopen the routes on the old database."""
    section = SECTIONS[RESTORE]
    said = section.index("merge nothing else to main")
    assert (
        section.index("infra/maintenance.sh on") < said < section.index("infra/restore.sh backups")
    )


def test_every_read_of_the_chain_names_the_block_it_starts_from():
    """The two tools that read the contract's events build no reader without --from-block
    (docs/chain/README.md records each contract's deployment block). Each run reads one contract
    (4.2.5.4), so the restore checks the new contract and the old one in a run each."""
    lines = [
        line
        for line in commands(SECTIONS[RESTORE])
        if "tools/lost_entries.py" in line or "tools/verify_audit.py" in line
    ]
    assert len(lines) == 3
    for line in lines:
        assert "--from-block <" in line, line
        assert len(re.findall(r"(?<![\w-])--contract(?![\w-])", line)) == 1, line
    checked = [re.search(r"--contract <([^>]+)>", line).group(1) for line in lines[1:]]
    assert "tools/lost_entries.py" in lines[0]
    assert sorted(checked) == ["the new contract", "the old contract"]


def test_the_restore_says_what_the_list_of_lost_entries_prints():
    """Step 6 says what tools/lost_entries.py prints: the lost entries, then the days whose root
    the new contract will hold instead. It prints no first day: a contract's first day is the day
    of its first DayRecorded event (docs/chain/README.md)."""
    printed = (ROOT / "tools" / "lost_entries.py").read_text(encoding="utf-8")
    assert "Days whose root the new contract will hold instead:" in printed
    assert "The new contract's first day: " not in printed
    restore = one_line(SECTIONS[RESTORE])
    assert "It prints each lost entry, then the days whose roots the new contract will hold" in (
        restore
    )
    assert "the day of its first `DayRecorded` event" in restore


def test_the_restore_says_once_that_the_new_database_is_billed_from_its_first_read():
    """Firestore's free allowance is the first database's; a restore writes a new one, and
    deleting the old one later does not move the allowance to it."""
    section = SECTIONS[RESTORE]
    assert "Firestore's free allowance is one database's, the first one made" in section
    assert "from the restore on, the service's reads and writes go to the new database" in section
    assert "does not move the allowance to the restored one" in section
    assert "The monthly budget of section 1" in section and "counts each database apart" in section
    assert RUNBOOK.count("free allowance is one database's") == 1


def test_the_repair_previews_before_it_writes():
    lines = [line for line in commands(SECTIONS[REPAIR]) if "repair_from_pitr.py" in line]
    assert len(lines) == 2
    assert "--yes" not in lines[0] and lines[1].endswith("--yes")


def constant_of(program: str, name: str) -> str:
    """The value a Python tool gives one of its constants, as it is written there."""
    source = (ROOT / program).read_text(encoding="utf-8")
    return re.search(rf"^{name} = (\S+)$", source, flags=re.MULTILINE).group(1)


def test_the_repair_section_states_the_tools_limits_and_each_of_its_refusals():
    tool = "tools/repair_from_pitr.py"
    section = SECTIONS[REPAIR]
    assert f"at most {constant_of(tool, 'AT_ONCE')} documents" in section
    assert f"the last {constant_of(tool, 'RECOVERY_DAYS')} days" in section
    refusals = section.split("What it refuses", 1)[1].split("What it does not check", 1)[0]
    for said in (
        "a collection the store does not have",
        f"more than {constant_of(tool, 'AT_ONCE')} documents",
        "from before its earliest version",
        "did not exist at that minute",
        "does not exist now",
        "the tombstone of a deleted account",
        "the mark of a removed author",
        "erased and checked again since that minute",
        "an entry written after that minute",
        "closed or recorded on the chain after that minute",
        "sent or recorded after it",
    ):
        assert said in refusals, said


# ---------------------------------------------------------------- the alerts of section 1

spec = importlib.util.spec_from_file_location("infra_monitoring", ROOT / "infra" / "monitoring.py")
monitoring = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitoring)
PROD = monitoring.config.read(ROOT / "config" / "prod.env")


def every_policy() -> list:
    """Every alert policy infra/monitoring.py makes, the availability one with a stand-in check."""
    return [*monitoring.policies(PROD).values(), monitoring.uptime_policy("check-1")]


def answered_in(title: str) -> set[int]:
    """The sections the last column of section 1's tables gives for the alert with this title."""
    (row,) = [line for line in SECTIONS[ON_CALL].splitlines() if line.startswith(f"| {title}")]
    cell = row.rstrip(" |").rsplit(" | ", 1)[1]
    return {int(n) for n in re.findall(r"\d+", cell)}


def test_each_alert_is_answered_in_the_section_its_policy_names():
    """The table of section 1 and each policy's documentation agree on the section that answers
    the alert; the incident record of section 5 follows every one of them."""
    for policy in every_policy():
        named = {int(n) for n in re.findall(r"section (\d+)", policy.documentation)}
        assert number(INCIDENTS) in named, policy.key
        assert answered_in(policy.title) == named - {number(INCIDENTS)}, policy.key


def test_the_suspicious_votes_are_answered_by_the_voiding_section():
    policy = monitoring.policies(PROD)["suspicious_votes"]
    assert f"docs/runbook.md, section {number(VOIDING)}." in policy.documentation


# ---------------------------------------------------------------- the commands the documents print

DOCUMENTS = [
    "docs/runbook.md",
    "docs/decommissioning.md",
    "docs/drills.md",
    "docs/readiness.md",
    "docs/setup/deployment.md",
    "docs/chain/README.md",
    "infra/README.md",
    "backend/README.md",
]


def printed_commands(text: str) -> list[str]:
    """The lines of a document's bash blocks and its inline code that run a script or a tool of
    the repository."""
    lines = commands(text)
    lines += re.findall(r"`([^`\n]+)`", re.sub(r"```.*?```", "", text, flags=re.DOTALL))
    return [line for line in lines if PROGRAM.search(line)]


def problems_of(line: str) -> list[str]:
    """What is wrong with one printed command: a program that is not there, an option a Python
    tool does not take, or a subcommand a script does not have."""
    program = PROGRAM.search(line).group()
    if not (ROOT / program).is_file():
        return [f"{program} is not in the repository"]
    if program.endswith(".py"):
        given = set(re.findall(r"(?<![\w-])--[\w-]+", line))
        return [f"{program} takes no {option}" for option in sorted(given - options_of(program))]
    words = line[line.index(program) + len(program) :].split()
    known = subcommands_of(program)
    if not known or not words or not re.match(r"[a-z]", words[0]):
        return []
    # `on|off`, written `on\|off` inside a table, names each of its subcommands.
    choices = words[0].replace("\\", "").split("|")
    return [f"{program} has no {word}" for word in choices if word not in known]


@pytest.mark.parametrize("document", DOCUMENTS)
def test_every_command_a_document_prints_is_in_the_repository_as_printed(document):
    text = (ROOT / document).read_text(encoding="utf-8")
    lines = printed_commands(text)
    assert lines, f"{document} prints no command of the repository"
    found = [problem for line in lines for problem in problems_of(line)]
    assert not found, found


def test_every_read_of_the_chain_a_document_prints_names_its_first_block():
    """tools/verify_audit.py and tools/lost_entries.py read no events without --from-block."""
    for document in DOCUMENTS:
        text = (ROOT / document).read_text(encoding="utf-8")
        for line in commands(text):
            if "tools/verify_audit.py" in line or "tools/lost_entries.py" in line:
                assert "--from-block" in line, f"{document}: {line}"
