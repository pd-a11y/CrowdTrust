"""The supply chain (system design 4.3, appendix D): Dependabot opens the updates as pull requests,
CI audits the dependencies, and CD stops on a HIGH or CRITICAL finding in the image's scan before
anything is deployed. The Container Analysis API is a stand-in here."""

import importlib.util
import io
import json
import pathlib
import re
import urllib.parse

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "image_scan", ROOT / ".github" / "scripts" / "image_scan.py"
)
image_scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(image_scan)

IMAGE = "asia-southeast1-docker.pkg.dev/crowdtrust-test/crowdtrust/api@sha256:" + "ab" * 32
RESOURCE = f"https://{IMAGE}"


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
