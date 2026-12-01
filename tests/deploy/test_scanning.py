"""The supply chain (system design 4.3, appendix D): Dependabot opens the updates as pull requests,
CI audits the dependencies, and CD stops on a HIGH or CRITICAL finding in the image's scan before
anything is deployed, unless the list of accepted findings lets it through: one of the base image
that its distribution has not fixed yet, until a date. The Container Analysis API is a stand-in
here."""

import datetime
import importlib.util
import io
import json
import pathlib
import re
import urllib.parse

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "image_scan", ROOT / ".github" / "scripts" / "image_scan.py"
)
image_scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(image_scan)

IMAGE = "asia-southeast1-docker.pkg.dev/crowdtrust-test/crowdtrust/api@sha256:" + "ab" * 32
RESOURCE = f"https://{IMAGE}"


@pytest.fixture(autouse=True)
def no_run_summary(monkeypatch):
    """The findings of the tests stay out of the summary of the CI run the tests run in."""
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)


# ---------------------------------------------------------------- Dependabot and CI


def test_dependabot_watches_each_package_that_exists():
    config = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    assert config["version"] == 2
    seen = set()
    for update in config["updates"]:
        directory = ROOT / update["directory"].lstrip("/")
        ecosystem = update["package-ecosystem"]
        assert update["schedule"]["interval"] == "weekly"
        if ecosystem == "pip":
            assert (directory / "requirements.txt").is_file()
        elif ecosystem == "npm":
            assert (directory / "package-lock.json").is_file()
        else:
            assert ecosystem == "github-actions" and (directory / ".github" / "workflows").is_dir()
        seen.add((ecosystem, update["directory"]))
    assert seen == {
        ("pip", "/backend"),
        ("npm", "/web"),
        ("npm", "/extension"),
        ("github-actions", "/"),
    }


def test_dependabot_groups_the_minor_and_patch_updates_of_each_place():
    """One pull request a week for the small updates of one place, not one per package; a major
    update is in no group and comes on its own."""
    config = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    for update in config["updates"]:
        assert update["groups"] == {
            "minor-and-patch": {"patterns": ["*"], "update-types": ["minor", "patch"]}
        }, update["directory"]


FRONT_ENDS = ("web", "extension")


def package(folder: str, name: str = "package.json") -> dict:
    return json.loads((ROOT / folder / name).read_text(encoding="utf-8"))


def test_dependabot_does_not_offer_the_two_updates_that_cannot_be_taken_alone():
    """A major TypeScript needs the linter and the type generator to accept it, and the Node
    types follow the Node version CI runs: neither comes as a pull request of its own."""
    config = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    major = ["version-update:semver-major"]
    for update in config["updates"]:
        ignored = {
            rule["dependency-name"]: rule["update-types"] for rule in update.get("ignore", [])
        }
        if update["package-ecosystem"] == "npm":
            assert ignored == {"typescript": major, "@types/node": major}, update["directory"]
        else:
            assert ignored == {}, update["directory"]


def test_the_node_types_are_those_of_the_node_version_ci_runs():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    versions = set(re.findall(r'node-version: "(\d+)"', workflow))
    assert len(versions) == 1
    (node,) = versions
    for folder in FRONT_ENDS:
        types = package(folder)["devDependencies"]["@types/node"]
        assert types.split(".")[0] == node, folder


def test_the_three_playwright_packages_are_one_version_in_each_front_end():
    """The test runner, its library and its core are released together and only work together.
    The core is pinned by an override (the accessibility checker would bring its own): the
    override names the runner's version, so an update of the runner takes the core with it."""
    for folder in FRONT_ENDS:
        assert package(folder)["overrides"]["playwright-core"] == "$@playwright/test", folder
        installed = package(folder, "package-lock.json")["packages"]
        versions = {
            name: installed[f"node_modules/{name}"]["version"]
            for name in ("@playwright/test", "playwright", "playwright-core")
        }
        assert len(set(versions.values())) == 1, (folder, versions)
        assert (
            versions["@playwright/test"] == package(folder)["devDependencies"]["@playwright/test"]
        )


def test_each_front_end_lock_file_holds_the_versions_its_package_asks_for():
    """A lock file that disagrees with package.json makes `npm ci` fail: nothing can be installed,
    so nothing can be checked or built."""
    for folder in FRONT_ENDS:
        asked = package(folder)
        root = package(folder, "package-lock.json")["packages"][""]
        for group in ("dependencies", "devDependencies"):
            assert root.get(group, {}) == asked.get(group, {}), (folder, group)


def ci_job(name: str) -> str:
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    return "\n".join(str(step.get("run", "")) for step in workflow["jobs"][name]["steps"])


def test_ci_audits_the_backends_and_each_front_ends_dependencies():
    text = ci_job("dependencies")
    assert "pip-audit -r backend/requirements.txt" in text
    assert "npm audit --audit-level=high" in text
    assert "for dir in extension web" in text
    assert "|| true" not in text  # a finding fails the job
    # The list of accepted findings is the image scan's alone: the audits accept none.
    for excuse in ("--ignore-vuln", "--omit", "image-scan-accepted"):
        assert excuse not in text


# ---------------------------------------------------------------- CD


def backend_runs() -> list[str]:
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "cd.yml").read_text("utf-8"))
    return [str(step.get("run", "")) for step in workflow["jobs"]["backend"]["steps"]]


def test_cd_reads_the_scan_after_the_push_and_before_anything_is_deployed():
    texts = backend_runs()

    def first(needle):
        return next(i for i, text in enumerate(texts) if needle in text)

    scan = first("image_scan.py")
    assert first('docker push "$IMAGE:$GITHUB_SHA"') < scan
    assert scan < first("deploy --only firestore")
    assert scan < first("gcloud run deploy")
    assert "RepoDigests" in texts[scan] and '--image "$image"' in texts[scan]


def test_cd_gives_the_scan_the_list_of_accepted_findings():
    """The option is on the command's own line, and the file is the repository's."""
    (scan,) = [text for text in backend_runs() if "image_scan.py" in text]
    (command,) = [
        line for line in scan.replace("\\\n", " ").splitlines() if "image_scan.py" in line
    ]
    assert "#" not in command
    assert command.split()[-2:] == ["--accepted", ".github/image-scan-accepted.toml"]
    assert (ROOT / ".github" / "image-scan-accepted.toml").is_file()


# ---------------------------------------------------------------- the scan's verdict


def fake_api(statuses: list[str | None], vulnerabilities: list[dict], page_size: int = 2):
    """Answers DISCOVERY with the next state of `statuses` (None: no occurrence yet) and
    VULNERABILITY with `vulnerabilities`, `page_size` a page; records each query."""
    calls: list[dict] = []
    state = {"looks": 0}

    def fetch(url: str) -> dict:
        assert url.startswith(f"{image_scan.API}/projects/crowdtrust-test/occurrences?")
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        calls.append(query)
        assert f'resourceUrl="{RESOURCE}"' in query["filter"]
        if 'kind="DISCOVERY"' in query["filter"]:
            status = statuses[min(state["looks"], len(statuses) - 1)]
            state["looks"] += 1
            return (
                {}
                if status is None
                else {"occurrences": [{"discovery": {"analysisStatus": status}}]}
            )
        start = int(query.get("pageToken", "0"))
        page = {"occurrences": vulnerabilities[start : start + page_size]}
        if start + page_size < len(vulnerabilities):
            page["nextPageToken"] = str(start + page_size)
        return page

    fetch.calls = calls
    return fetch


def finding(effective: str | None, severity: str = "LOW", note: str = "CVE-1") -> dict:
    vulnerability = {"severity": severity}
    if effective:
        vulnerability["effectiveSeverity"] = effective
    return {"noteName": f"projects/goog-vulnz/notes/{note}", "vulnerability": vulnerability}


class Clock:
    """Time that moves only when the script sleeps. A wait far past any bound the tests give is a
    failure, not a test that never ends."""

    def __init__(self):
        self.now = 0.0
        self.sleeps: list[float] = []

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds
        assert len(self.sleeps) <= 1000, "the script kept waiting past its bound"

    def __call__(self):
        return self.now


def verdict(fetch, wait=900, interval=20):
    clock, out = Clock(), io.StringIO()
    code = image_scan.check(
        fetch, "crowdtrust-test", RESOURCE, wait, interval, clock.sleep, clock, out
    )
    return code, out.getvalue(), clock


def test_an_image_with_only_low_and_medium_findings_passes():
    found = [finding("LOW"), finding("MEDIUM"), finding(None, "MINIMAL")]
    code, out, _ = verdict(fake_api(["FINISHED_SUCCESS"], found))
    assert code == 0
    assert "1 LOW, 1 MEDIUM, 1 MINIMAL" in out


def test_a_high_or_critical_finding_stops_the_deployment():
    for worst in ("HIGH", "CRITICAL"):
        found = [finding("LOW"), finding(worst, note="CVE-9")]
        code, out, _ = verdict(fake_api(["FINISHED_SUCCESS"], found))
        assert code == 1, worst
        assert f"::error::{worst} projects/goog-vulnz/notes/CVE-9" in out


def test_the_distributions_severity_counts_before_the_vulnerabilitys():
    """A CRITICAL that the distribution rates LOW does not stop it; a HIGH with no rating does."""
    assert verdict(fake_api(["COMPLETE"], [finding("LOW", severity="CRITICAL")]))[0] == 0
    assert verdict(fake_api(["COMPLETE"], [finding(None, severity="HIGH")]))[0] == 1


def test_every_page_of_findings_is_read():
    found = [finding("LOW")] * 4 + [finding("HIGH")]
    fetch = fake_api(["FINISHED_SUCCESS"], found, page_size=2)
    assert verdict(fetch)[0] == 1
    tokens = [q.get("pageToken") for q in fetch.calls if 'kind="VULNERABILITY"' in q["filter"]]
    assert tokens == [None, "2", "4"]


def test_the_script_waits_for_a_scan_that_is_still_running():
    fetch = fake_api([None, "PENDING", "SCANNING", "FINISHED_SUCCESS"], [])
    code, out, clock = verdict(fetch)
    assert code == 0 and clock.sleeps == [20, 20, 20]
    assert "no vulnerability" in out


def test_a_scan_without_a_result_in_time_stops_the_deployment():
    code, out, clock = verdict(fake_api(["SCANNING"], []), wait=100, interval=20)
    assert code == 1 and "did not finish (SCANNING)" in out
    assert clock.now == 100
    code, out, _ = verdict(fake_api([None], []), wait=40, interval=20)
    assert code == 1 and "NO_RESULT" in out


def test_a_failed_or_unsupported_scan_stops_the_deployment_at_once():
    for status in ("FINISHED_FAILED", "FINISHED_UNSUPPORTED"):
        code, out, clock = verdict(fake_api([status], []))
        assert code == 1 and status in out and clock.sleeps == []


def test_the_image_must_be_named_by_its_digest():
    fetch = fake_api(["FINISHED_SUCCESS"], [])
    tagged = "asia-southeast1-docker.pkg.dev/crowdtrust-test/crowdtrust/api:main"
    assert image_scan.main(["--project", "crowdtrust-test", "--image", tagged], fetch=fetch) == 2
    assert fetch.calls == []
    args = ["--project", "crowdtrust-test", "--image", IMAGE]
    assert image_scan.main(args, fetch=fetch, sleep=lambda s: None) == 0


# ---------------------------------------------------------------- the list of accepted findings

TODAY = datetime.date(2026, 12, 20)
LATER = datetime.date(2027, 1, 15)
LIBFOO = ("CVE-9", "libfoo1")


def issue(package: str | None = "libfoo1", **changes) -> dict:
    """A package's part of a finding, as the scan gives a Debian package with no fix: the fixed
    version's kind is MAXIMUM, and a fixAvailable that is false is left out. `changes` replaces a
    field, or takes it out (None)."""
    part = {
        "affectedCpeUri": "cpe:/o:debian:debian_linux:13",
        "affectedPackage": package,
        "affectedVersion": {
            "name": "1.34+dfsg",
            "revision": "1",
            "kind": "NORMAL",
            "fullName": "1.34+dfsg-1",
        },
        "fixedCpeUri": "cpe:/o:debian:debian_linux:13",
        "fixedVersion": {"kind": "MAXIMUM"},
        "packageType": "OS",
        "effectiveSeverity": "HIGH",
    } | changes
    return {key: value for key, value in part.items() if value is not None}


def unfixed(*issues: dict, severity: str = "HIGH", note: str = "CVE-9", **vulnerability) -> dict:
    """A finding of those packages (by default one Debian package with no fix)."""
    occurrence = finding(severity, note=note)
    occurrence["vulnerability"] |= {"packageIssue": list(issues) or [issue()]} | vulnerability
    return occurrence


def accepting(*keys: tuple[str, str], expires=LATER, reason="no fix in Debian yet") -> dict:
    return {key: image_scan.Accepted(*key, expires, reason) for key in keys}


def judged(found, accepted, today=TODAY, summary=None):
    out = io.StringIO()
    code = image_scan.check(
        fake_api(["FINISHED_SUCCESS"], found),
        "crowdtrust-test",
        RESOURCE,
        900,
        20,
        out=out,
        accepted=accepted,
        today=today,
        summary=summary,
    )
    return code, out.getvalue()


def lines(out: str, kind: str) -> list[str]:
    return [line for line in out.splitlines() if line.startswith(f"::{kind}::")]


def test_an_accepted_finding_of_the_base_image_passes_and_is_a_warning():
    for worst in ("HIGH", "CRITICAL"):
        code, out = judged([unfixed(severity=worst)], accepting(LIBFOO))
        assert code == 0, worst
        assert lines(out, "error") == []
        assert lines(out, "warning") == [
            f"::warning::{worst} CVE-9 in libfoo1 accepted until 2027-01-15: no fix in Debian yet"
        ]


def test_a_false_that_the_scan_writes_out_is_no_fix_either():
    found = unfixed(issue(fixAvailable=False), fixAvailable=False)
    assert judged([found], accepting(LIBFOO))[0] == 0


def test_without_an_entry_a_finding_with_no_fix_stops_the_deployment():
    """An empty list, no list, an entry for another finding and one for another package; the last
    two match nothing, which a run that stops says too."""
    others = [{}, None, accepting(("CVE-8", "libfoo1")), accepting(("CVE-9", "libfoo"))]
    for accepted in others:
        code, out = judged([unfixed()], accepted)
        assert code == 1
        assert lines(out, "error") == [
            "::error::HIGH projects/goog-vulnz/notes/CVE-9 "
            "(libfoo1 1.34+dfsg-1: no fix yet, and no entry accepts it)"
        ]
        assert lines(out, "warning") == [
            f"::warning::the entry {finding_id} in {name}, until 2027-01-15, matches no HIGH or "
            "CRITICAL finding of this image: remove it"
            for finding_id, name in accepted or {}
        ]
        assert "1 HIGH or CRITICAL findings: nothing is deployed" in out


def test_an_entry_names_the_whole_id_and_the_whole_package():
    """No wildcard, no beginning of a name, no other case."""
    for key in (("*", "libfoo1"), ("CVE-9", "*"), ("cve-9", "libfoo1"), ("CVE-9", "LIBFOO1")):
        assert judged([unfixed()], accepting(key))[0] == 1, key
    found = unfixed(note="CVE-99")
    assert judged([found], accepting(LIBFOO))[0] == 1


def test_the_id_is_the_last_part_of_the_notes_name():
    found = unfixed() | {"noteName": "projects/goog-vulnz/locations/global/notes/CVE-9"}
    assert judged([found], accepting(LIBFOO))[0] == 0
    whole = accepting(("projects/goog-vulnz/locations/global/notes/CVE-9", "libfoo1"))
    assert judged([found], whole)[0] == 1


def test_an_entry_counts_to_the_end_of_its_last_day():
    accepted = accepting(LIBFOO, expires=datetime.date(2027, 1, 15))
    for day, expected in ((14, 0), (15, 0), (16, 1)):
        code, out = judged([unfixed()], accepted, today=datetime.date(2027, 1, day))
        assert code == expected, day
    assert lines(out, "error") == [
        "::error::HIGH projects/goog-vulnz/notes/CVE-9 "
        "(libfoo1 1.34+dfsg-1: its entry expired, the last day was 2027-01-15)"
    ]
    assert lines(out, "warning") == []


def test_the_day_is_the_one_in_utc(monkeypatch):
    """At half past four in the afternoon of 15 January in UTC it is 16 January in Malaysia."""

    class Now(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            assert tz is datetime.UTC
            return cls(2027, 1, 15, 16, 30, tzinfo=tz)

    monkeypatch.setattr(image_scan, "datetime", Now)
    assert judged([unfixed()], accepting(LIBFOO), today=None)[0] == 0
    expired = accepting(LIBFOO, expires=datetime.date(2027, 1, 14))
    assert judged([unfixed()], expired, today=None)[0] == 1


NO_FIX_NOT_SAID = "the scan does not say that there is no fix"


@pytest.mark.parametrize(
    "found, why",
    [
        (unfixed(issue(fixAvailable=True)), "a fix is available"),
        (unfixed(fixAvailable=True), "a fix is available"),
        # Written, and not a boolean: what cannot be read counts against the finding.
        (unfixed(issue(fixAvailable="true")), "a fix is available"),
        (unfixed(fixAvailable="true"), "a fix is available"),
        (unfixed(issue() | {"fixAvailable": None}), "a fix is available"),
        (unfixed(fixAvailable=None), "a fix is available"),
        (
            unfixed(issue(fixedVersion={"kind": "NORMAL", "fullName": "1.34+dfsg-2"})),
            "a fix is available",
        ),
        (unfixed(issue(fixedVersion=None)), NO_FIX_NOT_SAID),
        (unfixed(issue(fixedVersion={})), NO_FIX_NOT_SAID),
        (unfixed(issue(fixedVersion={"kind": "MINIMUM"})), NO_FIX_NOT_SAID),
        (unfixed(issue(fixedVersion={"kind": "VERSION_KIND_UNSPECIFIED"})), NO_FIX_NOT_SAID),
    ],
)
def test_a_listed_finding_with_a_fix_stops_the_deployment_and_its_entry_is_named(found, why):
    code, out = judged([found], accepting(LIBFOO))
    assert code == 1
    assert lines(out, "error") == [
        "::error::HIGH projects/goog-vulnz/notes/CVE-9 "
        f"(libfoo1 1.34+dfsg-1: {why}; its entry, until 2027-01-15, does not count)"
    ]
    assert lines(out, "warning") == []  # it matches a finding: there is no "remove it"


@pytest.mark.parametrize("kind", ["PYPI", "GO", "os", "DEBIAN", "", None])
def test_a_listed_finding_of_another_kind_of_package_stops_the_deployment(kind):
    """Only what the scan calls exactly OS is a package of the operating system."""
    code, out = judged([unfixed(issue(packageType=kind))], accepting(LIBFOO))
    assert code == 1
    (error,) = lines(out, "error")
    assert f"a package of type {kind or 'unknown'}, not of the operating system" in error
    assert "its entry, until 2027-01-15, does not count" in error


def test_a_finding_without_a_packages_name_is_never_let_through():
    """Not even by an entry without a name, which the file cannot hold."""
    for package in ("", None):
        code, out = judged([unfixed(issue(package))], accepting(("CVE-9", ""), LIBFOO))
        assert code == 1
        assert "the scan does not name the package" in lines(out, "error")[0]
    found = unfixed()
    for empty in ([], None):
        if empty is None:
            del found["vulnerability"]["packageIssue"]
        else:
            found["vulnerability"]["packageIssue"] = empty
        code, out = judged([found], accepting(("CVE-9", ""), LIBFOO))
        assert code == 1
        assert "(the scan names no package)" in lines(out, "error")[0]


def test_a_finding_of_several_packages_passes_only_when_each_of_them_does():
    both = accepting(LIBFOO, ("CVE-9", "libfoo-bin"))
    found = unfixed(issue(), issue("libfoo-bin"))
    code, out = judged([found], both)
    assert code == 0 and len(lines(out, "warning")) == 2
    for accepted in (accepting(LIBFOO), accepting(("CVE-9", "libfoo-bin"))):
        code, out = judged([found], accepted)
        assert code == 1
        (error,) = lines(out, "error")
        assert error.count("no fix yet, and no entry accepts it") == 1
        assert lines(out, "warning") == []  # nothing is let through, and the entry matches
    for spoiled in (
        issue("libfoo-bin", fixAvailable=True),
        issue("libfoo-bin", packageType="PYPI"),
        issue("libfoo-bin", fixedVersion={"kind": "NORMAL"}),
    ):
        for order in ((issue(), spoiled), (spoiled, issue())):
            assert judged([unfixed(*order)], both)[0] == 1
    expired = accepting(("CVE-9", "libfoo-bin"), expires=datetime.date(2026, 12, 19))
    assert judged([found], accepting(LIBFOO) | expired)[0] == 1


def test_a_package_the_scan_names_twice_is_one_warning():
    """Two versions of one package in one finding, and the finding once more."""
    code, out = judged([unfixed(issue(), issue()), unfixed()], accepting(LIBFOO))
    assert code == 0 and len(lines(out, "warning")) == 1
    for order in ((issue(), issue(fixAvailable=True)), (issue(fixAvailable=True), issue())):
        assert judged([unfixed(*order)], accepting(LIBFOO))[0] == 1


def test_one_accepted_finding_does_not_let_the_others_through():
    found = [unfixed(), unfixed(note="CVE-7"), finding("LOW")]
    code, out = judged(found, accepting(LIBFOO))
    assert code == 1
    assert len(lines(out, "error")) == 1 and "CVE-7" in lines(out, "error")[0]
    assert len(lines(out, "warning")) == 1 and "CVE-9" in lines(out, "warning")[0]
    assert "1 HIGH or CRITICAL findings: nothing is deployed" in out


def test_an_entry_that_matches_nothing_is_a_warning_and_does_not_stop_the_deployment():
    """No finding at all, a finding the distribution has lowered, and an expired entry."""
    lowered = unfixed(severity="LOW")
    for found, expires in (
        ([], LATER),
        ([lowered], LATER),
        ([unfixed(note="CVE-7", severity="MEDIUM")], LATER),
        ([], datetime.date(2026, 12, 1)),
    ):
        code, out = judged(found, accepting(LIBFOO, expires=expires))
        assert code == 0
        assert lines(out, "warning") == [
            f"::warning::the entry CVE-9 in libfoo1, until {expires}, matches no HIGH or "
            "CRITICAL finding of this image: remove it"
        ]


def test_what_is_let_through_is_a_table_in_the_runs_summary(tmp_path):
    """After what the summary already holds, on a run that passes and on one that stops."""
    summary = tmp_path / "summary.md"
    accepted = accepting(LIBFOO, reason="no fix | yet,\nsee the tracker")
    for found, expected in (([unfixed()], 0), ([unfixed(), finding("HIGH")], 1)):
        summary.write_text("before\n", encoding="utf-8")
        assert judged(found, accepted, summary=str(summary))[0] == expected
        rows = summary.read_text(encoding="utf-8").splitlines()
        assert rows == [
            "before",
            "## Image scan: findings let through",
            "",
            "| Severity | Finding | Package | Accepted until | Reason |",
            "| --- | --- | --- | --- | --- |",
            "| HIGH | CVE-9 | libfoo1 | 2027-01-15 | no fix \\| yet, see the tracker |",
            "",
        ]


def test_the_summary_is_left_alone_when_nothing_is_let_through(tmp_path):
    summary = tmp_path / "summary.md"
    judged([unfixed(fixAvailable=True)], accepting(LIBFOO), summary=str(summary))
    assert not summary.exists()


def test_a_reason_of_two_lines_stays_one_line_of_the_log():
    """The second line would be read as a line, or a command, of the log's own."""
    _, out = judged([unfixed()], accepting(LIBFOO, reason="no fix\n::error::not one"))
    assert lines(out, "error") == []
    assert lines(out, "warning")[0].endswith("accepted until 2027-01-15: no fix ::error::not one")


def test_an_unmatched_entry_of_two_lines_stays_one_line_of_the_log():
    """The id and the package come from the file too, where an escape can hold a line break."""
    for key in (("CVE-9", "lib\n::error::not one"), ("CVE-9\n::error::not one", "lib")):
        _, out = judged([], accepting(key))
        assert lines(out, "error") == []
        assert len(lines(out, "warning")) == 1


# ---------------------------------------------------------------- the list's file

ENTRY = """
[[accepted]]
id = "CVE-9"
package = "libfoo1"
expires = 2027-01-15
reason = "no fix in Debian yet"
"""


def run_with(tmp_path, content: str | bytes | None, found=(), options=(), today=TODAY):
    """main() with the list in a file; the queries it made are in the fetch it returns."""
    path = tmp_path / "accepted.toml"
    if content is not None:
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    fetch = fake_api(["FINISHED_SUCCESS"], list(found))
    args = ["--project", "crowdtrust-test", "--image", IMAGE, *options]
    if "--accepted" not in options:
        args += ["--accepted", str(path)]
    return image_scan.main(args, fetch=fetch, sleep=lambda s: None, today=today), fetch


def test_the_list_is_read_from_the_file_and_used(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    assert run_with(tmp_path, ENTRY, [unfixed()])[0] == 0
    assert lines(capsys.readouterr().out, "warning") == [
        "::warning::HIGH CVE-9 in libfoo1 accepted until 2027-01-15: no fix in Debian yet"
    ]
    assert "| CVE-9 |" in (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert run_with(tmp_path, ENTRY, [unfixed()], today=datetime.date(2027, 1, 16))[0] == 1


def test_without_the_option_nothing_is_accepted(monkeypatch):
    """No list is read at all: not the repository's, whatever it holds, either."""
    monkeypatch.setattr(image_scan, "load_accepted", lambda path: accepting(LIBFOO))
    fetch = fake_api(["FINISHED_SUCCESS"], [unfixed()])
    args = ["--project", "crowdtrust-test", "--image", IMAGE]
    assert image_scan.main(args, fetch=fetch, sleep=lambda s: None, today=TODAY) == 1


def test_a_list_without_an_entry_accepts_nothing(tmp_path):
    for empty in ("", "# no entry\n", "accepted = []\n"):
        assert run_with(tmp_path, empty, [finding("LOW")])[0] == 0
        assert run_with(tmp_path, empty, [unfixed()])[0] == 1


def test_two_entries_may_share_the_id_or_the_package(tmp_path):
    more = ENTRY + ENTRY.replace("libfoo1", "libfoo-bin") + ENTRY.replace("CVE-9", "CVE-7")
    found = [unfixed(issue(), issue("libfoo-bin")), unfixed(note="CVE-7")]
    assert run_with(tmp_path, more, found)[0] == 0


def without(key: str) -> str:
    return "\n".join(line for line in ENTRY.splitlines() if not line.startswith(key))


BROKEN = {
    "no file": (None, "cannot be read"),
    "not TOML": ("[[accepted]\n", "cannot be read"),
    "not UTF-8": (ENTRY.encode("utf-8").replace(b"Debian", b"D\xe9bian"), "cannot be read"),
    "an unknown key of the file": ("version = 1\n" + ENTRY, "unknown key: version"),
    "a misspelt table": (ENTRY.replace("[[accepted]]", "[[acepted]]"), "unknown key: acepted"),
    "a table, not a list of them": (
        ENTRY.replace("[[accepted]]", "[accepted]"),
        "accepted is not a list",
    ),
    "a text, not a table": ('accepted = ["CVE-9"]\n', "entry 1 is not a table"),
    "an unknown key": (ENTRY + 'severity = "HIGH"\n', "entry 1 has an unknown key: severity"),
    "a mistake in the second entry": (ENTRY + without("reason"), "entry 2 has no reason"),
    "the id is not a text": (ENTRY.replace('"CVE-9"', "9"), "id is not a text"),
    "the package is a list": (ENTRY.replace('"libfoo1"', '["libfoo1"]'), "package is not a text"),
    "the reason is not a text": (ENTRY.replace('"no fix in Debian yet"', "true"), "reason is not"),
    "an empty id": (ENTRY.replace("CVE-9", ""), "id is not a text, or an empty one"),
    "an empty package": (ENTRY.replace("libfoo1", ""), "package is not a text, or an empty one"),
    "a blank reason": (ENTRY.replace("no fix in Debian yet", " "), "or an empty one"),
    "an expiry in quotes": (ENTRY.replace("2027-01-15", '"2027-01-15"'), "expires is not a date"),
    "an expiry with a time": (
        ENTRY.replace("2027-01-15", "2027-01-15T00:00:00"),
        "expires is not a date",
    ),
    "an expiry with a time and a zone": (
        ENTRY.replace("2027-01-15", "2027-01-15T00:00:00Z"),
        "expires is not a date",
    ),
    "an expiry that is a time": (ENTRY.replace("2027-01-15", "00:00:00"), "expires is not a date"),
    "an expiry that is a number": (ENTRY.replace("2027-01-15", "20270115"), "expires is not"),
    "a day that does not exist": (ENTRY.replace("2027-01-15", "2027-02-30"), "cannot be read"),
    "a repeated entry": (ENTRY + ENTRY, "entry 2 repeats CVE-9 in libfoo1"),
    "a repeated entry with a later date": (
        ENTRY + ENTRY.replace("2027-01-15", "2028-01-15"),
        "entry 2 repeats CVE-9 in libfoo1",
    ),
} | {
    f"no {key}": (without(key), f"entry 1 has no {key}")
    for key in ("id", "package", "expires", "reason")
}


@pytest.mark.parametrize("name", BROKEN)
def test_a_broken_list_stops_the_deployment_before_the_scan_is_asked_for(name, tmp_path, capsys):
    """Even when the image has no finding: the mistake is not left for the day it matters."""
    content, message = BROKEN[name]
    code, fetch = run_with(tmp_path, content)
    assert code == 2
    assert fetch.calls == []
    (error,) = lines(capsys.readouterr().out, "error")
    assert "accepted.toml: " in error and message in error
    assert error.endswith("; nothing is deployed")


def test_a_list_named_by_an_empty_option_is_a_broken_one(tmp_path, capsys):
    """A variable that was never set is not a run without a list."""
    code, fetch = run_with(tmp_path, None, options=["--accepted", ""])
    assert code == 2 and fetch.calls == []


def test_the_repositorys_list_is_well_formed():
    """Its dates are not looked at: an entry that expires stops a deployment, not the tests."""
    path = ROOT / ".github" / "image-scan-accepted.toml"
    for (finding_id, package_name), entry in image_scan.load_accepted(str(path)).items():
        assert (entry.id, entry.package) == (finding_id, package_name)
        assert re.fullmatch(r"[A-Z0-9-]+", finding_id), finding_id


def test_the_example_in_the_lists_head_is_a_well_formed_entry(tmp_path):
    text = (ROOT / ".github" / "image-scan-accepted.toml").read_text(encoding="utf-8")
    example = "\n".join(line[4:] for line in text.splitlines() if line.startswith("#   "))
    path = tmp_path / "example.toml"
    path.write_text(example, encoding="utf-8")
    (entry,) = image_scan.load_accepted(str(path)).values()
    assert entry[:3] == ("CVE-2025-12345", "libfoo1", datetime.date(2027, 1, 15))
