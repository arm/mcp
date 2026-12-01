"""Availability decisions, weekly reports and bounded browser verification."""

import asyncio
import csv
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.error import HTTPError, URLError

import pytest

import audit_source_urls as audit
import audit_source_urls_browser as browser

NOW = datetime(2026, 11, 23, 9, 20, tzinfo=UTC)
URL = "https://developer.arm.com/documentation/101897/latest/"
GUIDE = "Arm GPU Best Practices Developer Guide"
BODY = (GUIDE + ". ") * 10
OBSERVED = dict(
    status="missing", checked_at=NOW.isoformat(), first_missing_at=NOW.isoformat()
)


def result(url=URL, status="reachable", code=200, **extra):
    return (
        dict(url=url, status=status, http_status=code, final_url=url, detail="") | extra
    )


@pytest.mark.parametrize(
    "codes,header,status",
    [
        ([404, 404], "", "missing"),
        ([410, 410], "", "missing"),
        ([404, 200], "", "redirected"),
        ([404, 503], "", "temporary_unavailable"),
        ([503, 200], "", "redirected"),
        ([503, 503], "", "temporary_unavailable"),
        ([503, 404], "", "uncertain"),
        ([404, 0], "", "uncertain"),
        ([404, 403], "", "blocked"),
        ([401], "", "blocked"),
        ([403], "", "blocked"),
        ([429], "", "blocked"),
        ([500, 500], "", "uncertain"),
        ([502, 200], "", "redirected"),
        ([504, 200], "", "redirected"),
        ([0, 0], "", "uncertain"),
        ([-1, 200], "", "redirected"),
        ([200], "", "redirected"),
        ([503, 503], "3", "temporary_unavailable"),
        ([503, 503], "bad", "temporary_unavailable"),
        ([503], "120", "temporary_unavailable"),
        ([503], "Thu, 01 Jan 2099 00:00:00 GMT", "temporary_unavailable"),
    ],
)
def test_http_outcomes_and_retry_after(monkeypatch, codes, header, status):
    remaining, sleeps = iter(codes), []

    @contextmanager
    def open_url(request, timeout):
        assert request.get_method() == "GET"
        code = next(remaining)
        if code == -1:
            raise TimeoutError("timed out")
        if not code:
            raise URLError("offline")
        if code >= 400:
            raise HTTPError(URL, code, "error", {"Retry-After": header}, None)
        yield SimpleNamespace(status=code, geturl=lambda: URL + "-new")

    monkeypatch.setattr(audit, "urlopen", open_url)
    monkeypatch.setattr(audit.time, "sleep", sleeps.append)
    checked = audit.check_url(URL)
    assert checked["status"] == status and next(remaining, None) is None
    if status == "redirected":
        assert checked["final_url"] == URL + "-new"
    if header:
        expected = {"3": [1, 3], "bad": [1, 2]}.get(header, [1])
        assert sleeps == expected and checked["detail"].startswith(audit.RETRY_DEFERRED)
        monkeypatch.setattr(
            audit.subprocess,
            "Popen",
            lambda *a, **k: pytest.fail("Retry-After bypassed"),
        )
        audit.verify_in_browser([checked], budget_seconds=10)


@pytest.mark.parametrize(
    "elapsed,stamp,action",
    [
        (timedelta(days=6), NOW.isoformat(), "watch"),
        (timedelta(days=7, minutes=-15), NOW.isoformat(), "review_removal"),
        (timedelta(days=14, minutes=10), NOW.isoformat(), "watch"),
        (timedelta(days=7), "bad", "watch"),
        (timedelta(days=7), "2026-11-23", "watch"),
        (timedelta(days=7), "2026-12-23T00:00:00+00:00", "watch"),
    ],
)
def test_weekly_dates_and_invalid_history(elapsed, stamp, action):
    previous = OBSERVED | dict(checked_at=stamp, first_missing_at=stamp)
    assert audit.missing_history("missing", previous, NOW + elapsed)["action"] == action


@pytest.mark.parametrize(
    "status,action",
    [
        ("reachable", "keep"),
        ("redirected", "keep"),
        ("uncertain", "investigate"),
        ("blocked", "retry"),
        ("temporary_unavailable", "retry"),
    ],
)
def test_recovery_or_uncertainty_resets_history(status, action):
    reset = audit.missing_history(status, OBSERVED, NOW + timedelta(days=7))
    assert reset == dict(first_missing_at="", action=action)
    assert (
        audit.missing_history(
            "missing", reset | dict(status=status), NOW + timedelta(days=14)
        )["action"]
        == "watch"
    )


def test_weekly_report_scope_recovery_and_source_preservation(
    tmp_path, monkeypatch, capsys
):
    source, first, second = (
        tmp_path / name for name in ("sources.csv", "first.csv", "second.csv")
    )
    dashboard = "https://developer.arm.com/ecosystem-dashboard/linux?package=example"
    learning_path, malformed = (
        "https://learn.arm.com/learning-paths/example/",
        "https://[invalid",
    )
    contents = f"URL,Transcript Source URL\n{URL},{URL}/transcript\n{URL},{dashboard}\n{dashboard},\n{learning_path},\n{malformed},\n"
    source.write_text(contents)
    responses = {}
    monkeypatch.setattr(
        audit,
        "check_url",
        lambda url, deadline: responses.get(url, result(url, "missing", 404)),
    )
    rows = audit.run_audit(source, first, now=NOW)
    expected = [URL, URL + "/transcript", learning_path, malformed]
    assert [row["url"] for row in rows] == expected
    assert all(row["action"] == "watch" for row in rows)
    original = first.read_bytes()

    def recover(checks, budget_seconds):
        assert 0 < budget_seconds <= audit.AUDIT_BUDGET_SECONDS
        assert checks[2]["status"] == "blocked"
        checks[2].update(result(learning_path, detail="Browser verified"))

    responses[learning_path] = result(learning_path, "blocked", 403)
    monkeypatch.setattr(audit, "verify_in_browser", recover)
    rows = audit.run_audit(
        source,
        second,
        previous=first,
        now=NOW + timedelta(days=7),
        browser_fallback=True,
    )
    assert [row["action"] for row in rows] == [
        "review_removal",
        "review_removal",
        "keep",
        "review_removal",
    ]
    assert rows[2]["first_missing_at"] == ""
    assert len(list(csv.DictReader(second.open()))) == len(expected)
    audit.print_summary(
        rows * 8 + [result(status="blocked", code=403, action="retry")] * 2
    )
    summary = capsys.readouterr().out
    assert "review_removal" in summary and "Showing 20 of 24" in summary
    assert "| developer.arm.com | 403 | 2 |" in summary
    with pytest.raises(ValueError, match="source CSV"):
        audit.run_audit(source, source)
    with pytest.raises(ValueError, match="previous report"):
        audit.run_audit(source, second, previous=source)
    assert source.read_text() == contents and first.read_bytes() == original


@pytest.mark.parametrize("mode", ["failure", "stall"])
def test_workers_publish_complete_report_and_exit(tmp_path, mode):
    source, report = tmp_path / "sources.csv", tmp_path / "report.csv"
    urls = [f"{URL}/{i}" for i in range(10)]
    contents = "URL\n" + "\n".join(urls) + "\n"
    source.write_text(contents)
    script = """
import sys
from threading import Event
import audit_source_urls as audit

def check(url, deadline):
    if not url.endswith('/0'):
        if sys.argv[3] == 'stall':
            Event().wait()
        raise RuntimeError('unexpected request failure')
    return dict(url=url, status='reachable', http_status=200, final_url=url, detail='')

audit.check_url = check
audit.run_audit(sys.argv[1], sys.argv[2], budget_seconds=0.5)
"""
    completed = subprocess.run(
        [sys.executable, "-c", script, str(source), str(report), mode],
        cwd=Path(audit.__file__).parent,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert completed.returncode == 0, completed.stderr
    rows = list(csv.DictReader(report.open()))
    assert [row["url"] for row in rows] == urls and rows[0]["action"] == "keep"
    reason = "RuntimeError" if mode == "failure" else "budget"
    assert all(
        row["action"] == "investigate"
        and not row["first_missing_at"]
        and reason in row["detail"]
        for row in rows[1:]
    )
    assert source.read_text() == contents


@pytest.mark.parametrize(
    "title,body,final_url,expected",
    [
        (GUIDE, BODY, "https://support.arm.com/documentation/101897/latest/", True),
        ("Documentation – Arm Developer", BODY, URL, False),
        ("Access Denied", BODY, URL, False),
        ("Just a moment...", BODY, URL, False),
        ("Sign in", BODY, URL, False),
        ("404 Page not found", BODY, URL, False),
        ("503 Service Unavailable", BODY, URL, False),
        ("Service Unavailable", BODY, URL, False),
        (GUIDE, "", URL, False),
        (GUIDE, BODY, "https://login.arm.com/login", False),
    ],
)
def test_rendered_document_validation(title, body, final_url, expected):
    assert (
        browser.usable_page("https://community.arm.com/example", final_url, title, body)
        is expected
    )


@pytest.fixture
def page_context(monkeypatch):
    callbacks = {}
    body, password = (
        SimpleNamespace(inner_text=AsyncMock(return_value=BODY)),
        SimpleNamespace(count=AsyncMock(return_value=0)),
    )
    page = SimpleNamespace(
        main_frame=object(),
        url=URL,
        on=lambda name, callback: callbacks.update({name: callback}),
        title=AsyncMock(return_value=GUIDE),
        close=AsyncMock(),
        locator=lambda selector: body if selector == "body" else password,
    )

    def navigate(status):
        callbacks["response"](
            SimpleNamespace(
                request=SimpleNamespace(is_navigation_request=lambda: True),
                frame=page.main_frame,
                status=status,
                url=URL,
            )
        )

    async def goto(*args, **kwargs):
        navigate(200)

    page.navigate, page.goto = navigate, goto
    context = SimpleNamespace(new_page=AsyncMock(return_value=page))
    monkeypatch.setitem(
        sys.modules, "playwright.async_api", SimpleNamespace(Error=RuntimeError)
    )
    return context, page, body, password


@pytest.mark.parametrize(
    "initial,later,title,expected",
    [
        (403, 200, GUIDE, 200),
        (503, 200, GUIDE, 200),
        (503, 200, "503 Service Unavailable", None),
        (403, None, GUIDE, None),
        (503, None, GUIDE, None),
        (403, 200, "Documentation – Arm Developer", None),
        (404, 200, GUIDE, 404),
        (410, None, GUIDE, 410),
        (403, 404, GUIDE, 404),
    ],
)
def test_browser_challenges_require_usable_success(
    page_context, monkeypatch, initial, later, title, expected
):
    context, page, _, _ = page_context
    page.title.return_value = title
    clock = [0.0]

    async def goto(*args, **kwargs):
        page.navigate(initial)

    async def advance(seconds):
        clock[0] += seconds
        if later is not None:
            page.navigate(later)

    page.goto = goto
    monkeypatch.setattr(browser, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(
        browser, "asyncio", SimpleNamespace(sleep=advance, timeout=asyncio.timeout)
    )
    checked = asyncio.run(browser.verify_page(context, URL, deadline=1.0))
    assert (checked or {}).get("http_status") == expected
    page.close.assert_awaited_once()


@pytest.mark.parametrize(
    "stage", ["new_page", "goto", "title", "body", "password", "close"]
)
def test_browser_deadline_allows_the_next_page(page_context, stage):
    context, page, body, password = page_context
    target, attribute = {
        "new_page": (context, "new_page"),
        "goto": (page, "goto"),
        "title": (page, "title"),
        "body": (body, "inner_text"),
        "password": (password, "count"),
        "close": (page, "close"),
    }[stage]
    original = getattr(target, attribute)

    async def stall(*args, **kwargs):
        await asyncio.Event().wait()

    async def scenario():
        setattr(target, attribute, stall)
        assert (
            await asyncio.wait_for(
                browser.verify_page(context, URL, time.monotonic() + 0.05), timeout=0.5
            )
            is None
        )
        setattr(target, attribute, original)
        checked = await browser.verify_page(context, URL, time.monotonic() + 1)
        assert checked and checked["http_status"] == 200

    asyncio.run(scenario())


@pytest.mark.parametrize("deadline", [0, 1])
def test_expired_or_late_browser_results_are_rejected(
    page_context, monkeypatch, deadline
):
    context, page, _, _ = page_context
    clock = [0.0]

    async def late_title():
        clock[0] = 2.0
        return GUIDE

    page.title = late_title
    monkeypatch.setattr(browser, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    assert asyncio.run(browser.verify_page(context, URL, deadline)) is None
    if deadline == 0:
        context.new_page.assert_not_awaited()


@pytest.mark.parametrize(
    "mode,code,browser_code,budget",
    [
        ("failure", 403, 0, 1),
        ("stall", 403, 200, 1),
        ("stall", 503, 200, 1),
        ("missing", 403, 404, 1),
        ("missing", 403, 410, 1),
        ("skip", 200, 200, 5),
        ("skip", 429, 0, 5),
        ("skip", 403, 0, 0),
    ],
)
def test_browser_selection_failures_and_partial_results(
    monkeypatch, mode, code, browser_code, budget
):
    status = {200: "reachable", 403: "blocked", 429: "blocked"}.get(
        code, "temporary_unavailable"
    )
    checks = [result(url, status, code) for url in [URL, URL + "other"]]
    popen, started = subprocess.Popen, []

    def browser_process(command, **kwargs):
        if mode == "skip":
            pytest.fail("Browser should not have started")
        script = f"""
import json, time
from pathlib import Path
if {mode!r} == 'failure':
    raise SystemExit(1)
source, output = map(Path, {command[2:4]!r})
url = json.loads(source.read_text())[0]
output.write_text(json.dumps(dict(url=url, final_url=url, http_status={browser_code}, title='Working guide')) + '\\n')
if {mode!r} == 'stall':
    time.sleep(60)
"""
        process = popen([sys.executable, "-c", script], **kwargs)
        started.append(process)
        return process

    monkeypatch.setattr(audit.subprocess, "Popen", browser_process)
    audit.verify_in_browser(checks, budget_seconds=budget)
    if mode == "skip":
        assert checks == [result(url, status, code) for url in [URL, URL + "other"]]
        return
    assert started[0].poll() is not None and checks[1]["status"] == status
    assert checks[0]["status"] == {"stall": "reachable", "missing": "uncertain"}.get(
        mode, status
    )
    if mode == "missing":
        assert checks[0]["http_status"] == browser_code
        assert f"Browser saw HTTP {browser_code}" in checks[0]["detail"]
    if mode == "stall":
        assert f"after HTTP {code}" in checks[0]["detail"]
