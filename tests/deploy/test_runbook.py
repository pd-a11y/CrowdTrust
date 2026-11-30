"""The runbook's two sections on getting data back (system design 4.2.5, C.8): restoring the
whole database, and repairing documents from point-in-time recovery. Each command the two sections
give must name a script or a tool that is in the repository, with the subcommands and the options
that script or tool really takes, so that the person on call never meets a command that is not
there."""

import pathlib
import re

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


def test_the_runbook_has_the_two_sections_after_the_others():
    titles = list(SECTIONS)
    assert titles[-2:] == [RESTORE, REPAIR]
    count = {8: "eight", 9: "nine", 10: "ten", 11: "eleven"}[len(titles)]
    assert f"the {count} things to know" in RUNBOOK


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
    (docs/chain/README.md records each contract's deployment block)."""
    lines = [
        line
        for line in commands(SECTIONS[RESTORE])
        if "tools/lost_entries.py" in line or "tools/verify_audit.py" in line
    ]
    assert len(lines) == 2
    for line in lines:
        assert "--from-block <" in line, line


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
        "an entry written after that minute",
        "closed or recorded on the chain after that minute",
        "sent or recorded after it",
    ):
        assert said in refusals, said
