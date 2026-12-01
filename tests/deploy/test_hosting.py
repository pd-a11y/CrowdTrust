"""The website's content security policy on Firebase Hosting (system design 4.1.7, table 4.6):
firebase.json gives the site's own pages a policy built from what the site loads, the sign-in's
reserved pages under /__/auth/ are left alone, and both deployments of the website fill the
policy's two addresses from config/prod.env before they publish it."""

import base64
import hashlib
import importlib.util
import json
import pathlib
import re

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("hosting_config", ROOT / "infra" / "config.py")
config = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config)

FIREBASE = ROOT / "firebase.json"
PAGES = ("/", "/*.html")  # the site's own pages; not "**", which reaches /__/auth/ too


def headers_by_source() -> dict[str, dict[str, str]]:
    hosting = json.loads(FIREBASE.read_text(encoding="utf-8"))["hosting"]
    return {
        entry["source"]: {h["key"]: h["value"] for h in entry["headers"]}
        for entry in hosting["headers"]
    }


def directives(policy: str) -> dict[str, list[str]]:
    """Directive name -> its sources."""
    parsed = {}
    for part in policy.split(";"):
        name, *sources = part.split()
        parsed[name] = sources
    return parsed


def head_script_hash() -> str:
    """The script-src source of web/index.html's inline head script; the build checks the built
    page's against the same policy (shared/vite/check-dist.mjs)."""
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    script = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode()
    return f"'sha256-{digest}'"


def policies() -> list[str]:
    return [headers_by_source()[source]["Content-Security-Policy"] for source in PAGES]


# ---------------------------------------------------------------- the policy


def test_the_sites_pages_carry_the_policy_and_nothing_more():
    expected = {
        "default-src": ["'self'"],
        # The head script by its hash; the sign-in's script host, from the Firebase SDK's own code.
        "script-src": ["'self'", head_script_hash(), "https://apis.google.com"],
        # Stylesheets from the site only; the style attributes that scripts set are allowed, and an
        # older browser that knows neither of the two newer directives falls back to the first.
        "style-src": ["'self'", "'unsafe-inline'"],
        "style-src-elem": ["'self'"],
        "style-src-attr": ["'unsafe-inline'"],
        "img-src": ["'self'", "data:"],
        "font-src": ["'self'"],
        # C.2: the API, and the only two APIs the web API key may call.
        "connect-src": [
            "'self'",
            config.API_ORIGIN_TOKEN,
            "https://identitytoolkit.googleapis.com",
            "https://securetoken.googleapis.com",
        ],
        "frame-src": [f"https://{config.AUTH_DOMAIN_TOKEN}"],
        "object-src": ["'none'"],
        "base-uri": ["'none'"],
        "form-action": ["'self'"],
        "frame-ancestors": ["'none'"],
    }
    first, second = policies()
    assert first == second
    assert directives(first) == expected


@pytest.mark.threat("untrusted_rendering")
def test_the_policy_allows_no_eval_no_inline_script_and_no_wildcard():
    for policy in policies():
        parsed = directives(policy)
        assert "'unsafe-inline'" not in parsed["script-src"]
        every_source = [source for sources in parsed.values() for source in sources]
        assert "'unsafe-eval'" not in every_source
        assert not any(source in ("*", "https:", "http:") for source in every_source)


def test_the_other_headers_stay_where_they_belong():
    """The sign-in's pages under /__/auth/ get no policy and no X-Frame-Options (the sign-in uses
    a frame there); every path keeps nosniff and the referrer policy; the assets, whose names
    change with their content, are kept for a year, and the pages that name them are asked for
    again on each visit: after a deployment a page kept by a browser would name files that
    Hosting no longer has. So is the extension's package, whose name stays."""
    by_source = headers_by_source()
    assert set(by_source) == {"**", *PAGES, "/crowdtrust-extension.zip", "/assets/**"}
    assert by_source["/crowdtrust-extension.zip"] == {"Cache-Control": "no-cache"}
    assert by_source["**"] == {
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "strict-origin-when-cross-origin",
    }
    for source in PAGES:
        assert set(by_source[source]) == {
            "Content-Security-Policy",
            "X-Frame-Options",
            "Cache-Control",
        }
        assert by_source[source]["X-Frame-Options"] == "DENY"
        assert by_source[source]["Cache-Control"] == "no-cache"
    assert by_source["/assets/**"] == {"Cache-Control": "public, max-age=31536000, immutable"}


def test_each_token_is_in_its_one_directive_and_nowhere_else():
    text = FIREBASE.read_text(encoding="utf-8")
    for token, directive in (
        (config.API_ORIGIN_TOKEN, "connect-src"),
        (config.AUTH_DOMAIN_TOKEN, "frame-src"),
    ):
        assert text.count(token) == len(PAGES), token
        for policy in policies():
            holding = [
                name for name, sources in directives(policy).items() if token in " ".join(sources)
            ]
            assert holding == [directive], token


# ---------------------------------------------------------------- filling the two addresses


def env_with(tmp_path, api: str, domain: str) -> pathlib.Path:
    """config/prod.env with the API's address and the sign-in domain set."""
    env = (ROOT / "config" / "prod.env").read_text(encoding="utf-8")
    env = re.sub(r"(?m)^VITE_API_BASE_URL=.*$", f"VITE_API_BASE_URL={api}", env)
    env = re.sub(r"(?m)^VITE_FIREBASE_AUTH_DOMAIN=.*$", f"VITE_FIREBASE_AUTH_DOMAIN={domain}", env)
    path = tmp_path / "prod.env"
    path.write_text(env, encoding="utf-8")
    return path


def firebase_copy(tmp_path) -> pathlib.Path:
    copy = tmp_path / "firebase.json"
    copy.write_bytes(FIREBASE.read_bytes())
    return copy


def test_hosting_headers_fills_the_api_origin_and_the_sign_in_domain(tmp_path):
    env = env_with(
        tmp_path, "https://crowdtrust-api-123456.asia-southeast1.run.app/v1/", "x.web.app"
    )
    copy = firebase_copy(tmp_path)
    assert config.main(["hosting-headers"], path=env, hosting=copy) == 0
    filled = copy.read_bytes().decode("utf-8")
    # Scheme and host only, and every other byte of the file as it was.
    expected = (
        FIREBASE.read_bytes()
        .decode("utf-8")
        .replace(config.API_ORIGIN_TOKEN, "https://crowdtrust-api-123456.asia-southeast1.run.app")
        .replace(config.AUTH_DOMAIN_TOKEN, "x.web.app")
    )
    assert filled == expected
    for entry in json.loads(filled)["hosting"]["headers"]:
        if entry["source"] not in PAGES:
            continue
        parsed = directives(
            {h["key"]: h["value"] for h in entry["headers"]}["Content-Security-Policy"]
        )
        assert "https://crowdtrust-api-123456.asia-southeast1.run.app" in parsed["connect-src"]
        assert parsed["frame-src"] == ["https://x.web.app"]


@pytest.mark.parametrize(
    ("api", "domain"),
    [
        ("", "x.web.app"),
        ("https://api.example.com", ""),
        ("http://api.example.com", "x.web.app"),
        ("https://api.example.com; script-src *", "x.web.app"),
        ("https://api.example.com", "https://x.web.app"),
        ("https://api.example.com", "x.web.app; script-src *"),
    ],
)
def test_hosting_headers_writes_nothing_for_a_missing_or_wrong_address(
    tmp_path, capsys, api, domain
):
    copy = firebase_copy(tmp_path)
    assert config.main(["hosting-headers"], path=env_with(tmp_path, api, domain), hosting=copy) == 1
    assert copy.read_bytes() == FIREBASE.read_bytes()
    assert "nothing written" in capsys.readouterr().err


def test_a_file_filled_already_is_not_filled_again(tmp_path):
    env = env_with(tmp_path, "https://api.example.com", "x.web.app")
    copy = firebase_copy(tmp_path)
    assert config.main(["hosting-headers"], path=env, hosting=copy) == 0
    once = copy.read_bytes()
    assert config.main(["hosting-headers"], path=env, hosting=copy) == 1
    assert copy.read_bytes() == once


# ---------------------------------------------------------------- the two deployments


def jobs(workflow: str) -> dict[str, list[dict]]:
    """Each job of the workflow -> its steps, in order."""
    text = (ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8")
    return {name: job["steps"] for name, job in yaml.safe_load(text)["jobs"].items()}


DEPLOYS_THE_WEBSITE = ("deploy --only hosting", "hosting:channel:deploy")


def test_both_deployments_fill_the_policy_before_they_publish_the_website():
    publishing = 0
    for workflow in ("cd.yml", "ci.yml"):
        for name, steps in jobs(workflow).items():
            runs = [str(step.get("run", "")) for step in steps]
            deploys = [
                i for i, run in enumerate(runs) if any(d in run for d in DEPLOYS_THE_WEBSITE)
            ]
            if not deploys:
                continue
            publishing += len(deploys)
            fills = [
                i for i, run in enumerate(runs) if "python infra/config.py hosting-headers" in run
            ]
            assert fills, f"{workflow} {name}"
            assert all(fills[0] < i for i in deploys), f"{workflow} {name}"
            # The fill runs whenever the deployment does: a file published with its tokens still
            # in it would refuse the API and the sign-in.
            for i in deploys:
                assert steps[fills[0]].get("if") == steps[i].get("if"), f"{workflow} {name}"
    # CD's web job and CI's website preview.
    assert publishing == 2
