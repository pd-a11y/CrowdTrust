"""The reports of a problem reach the person on call (4.1.6, 4.2.5, UC-14): tools/reports.py
lists the stored reports, newest first, narrowed by option and by day, prints only the reports'
own fields and writes nothing."""

import pytest

from tools import admin, reports

from .conftest import count_documents
from .test_robustness import BUSES, Clock, make

FORWARDED = {"X-Forwarded-For": "203.0.113.9"}


def sent(client, post_id, option, note=""):
    response = client.post(
        f"/posts/{post_id}/reports", json={"option": option, "note": note}, headers=FORWARDED
    )
    assert response.status_code == 204, response.text


def three_days_of_reports():
    """Day 1: a wrong match on the buses post. Day 2: a broken link on a pasted text, and the
    wrong match again (only its count goes up). Day 3: an author's request, with a note on two
    lines."""
    clock = Clock()  # 2026-10-12 12:00 in Kuala Lumpur
    client, _ = make(clock=clock)
    buses = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    pasted = client.post("/checks", json={"text": "Buses are free on Sundays."}).json()["post_id"]
    sent(client, buses, "different_claim", "The fact-check is about trains.")
    clock.advance(days=1)
    sent(client, pasted, "broken_link")
    sent(client, buses, "different_claim", "The fact-check is about trains.")
    clock.advance(days=1)
    sent(client, buses, "other", "Please remove my record.\nhttps://x.com/a/status/1")
    return client, buses, pasted


def printed_lines(capsys):
    return capsys.readouterr().out.splitlines()


def test_the_script_lists_the_reports_newest_first(capsys):
    client, buses, pasted = three_days_of_reports()
    service = client.app.state.service
    stored = count_documents(service.store, "reports")
    assert reports.main([], service=service) == 0
    assert printed_lines(capsys) == [
        f"2026-10-14  {buses}  other  x1  Please remove my record. https://x.com/a/status/1",
        f"2026-10-13  {pasted}  broken_link  x1  (no note)",
        f"2026-10-12  {buses}  different_claim  x2  The fact-check is about trains.",
        "3 reports (nothing written).",
    ]
    assert count_documents(service.store, "reports") == stored


def test_the_script_narrows_the_list_by_option_and_by_day(capsys):
    client, buses, pasted = three_days_of_reports()
    service = client.app.state.service
    assert reports.main(["--option", "different_claim"], service=service) == 0
    assert [line.split("  ")[2] for line in printed_lines(capsys)[:-1]] == ["different_claim"]
    assert reports.main(["--since", "2026-10-13"], service=service) == 0
    assert [line[:10] for line in printed_lines(capsys)[:-1]] == ["2026-10-14", "2026-10-13"]
    assert reports.main(["--since", "2026-10-13", "--option", "other"], service=service) == 0
    assert printed_lines(capsys)[-1] == "1 reports (nothing written)."
    with pytest.raises(SystemExit):
        reports.main(["--option", "spam"], service=service)


def test_the_script_prints_the_reports_fields_and_nothing_else(capsys):
    client, _, _ = three_days_of_reports()
    assert reports.main([], service=client.app.state.service) == 0
    out = capsys.readouterr().out
    # No IP address, no account, no expiry, no key of the document.
    assert "203.0.113" not in out and "expires" not in out and "__" not in out


def test_the_script_refuses_an_env_that_is_not_productions(tmp_path, monkeypatch):
    monkeypatch.setenv("CROWDTRUST_STORE", "memory")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")
    env = tmp_path / "prod.env"
    env.write_text("CROWDTRUST_STORE=memory\n", encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        reports.main(["--env", str(env)])
    assert stopped.value.code == admin.NOT_PRODUCTION
