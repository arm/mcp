"""Browser fallback must verify rendered content before upgrading blocked URLs."""

import asyncio
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import audit_source_urls as audit
import audit_source_urls_browser as browser
from audit_source_urls_browser import usable_page

URL = "https://developer.arm.com/documentation/101897/latest/"
BODY = "Arm GPU Best Practices Developer Guide. " * 10


@pytest.mark.parametrize(
    "title,body,final_url,expected",
    [
        (
            "Arm GPU Best Practices Developer Guide",
            BODY,
            "https://support.arm.com/documentation/101897/latest/",
            True,
        ),
        ("Documentation – Arm Developer", BODY, URL, False),
        ("Access Denied", BODY, URL, False),
        ("Just a moment...", BODY, URL, False),
        ("Sign in", BODY, URL, False),
        ("404 Page not found", BODY, URL, False),
        ("503 Service Unavailable", BODY, URL, False),
        ("Service Unavailable", BODY, URL, False),
        ("Arm GPU Best Practices Developer Guide", "", URL, False),
        (
            "Arm GPU Best Practices Developer Guide",
            BODY,
            "https://login.arm.com/login",
            False,
        ),
    ],
)
def test_rendered_document_validation(title, body, final_url, expected):
    assert (
        usable_page("https://community.arm.com/example", final_url, title, body)
        is expected
    )


@pytest.fixture
def page_context(monkeypatch):
    callbacks = {}
    body = SimpleNamespace(inner_text=AsyncMock(return_value=BODY))
    password = SimpleNamespace(count=AsyncMock(return_value=0))
    page = SimpleNamespace(
        main_frame=object(),
        url=URL,
        on=lambda name, callback: callbacks.update({name: callback}),
        title=AsyncMock(return_value="Working guide"),
        locator=lambda selector: body if selector == "body" else password,
        close=AsyncMock(),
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

    page.navigate = navigate
    page.goto = goto
    context = SimpleNamespace(new_page=AsyncMock(return_value=page))
    monkeypatch.setitem(
        sys.modules, "playwright.async_api", SimpleNamespace(Error=RuntimeError)
    )
    return context, page, body, password


@pytest.mark.parametrize(
    "initial_status,later_status,title,expected_code",
    [
        (403, 200, "Working guide", 200),
        (503, 200, "Working guide", 200),
        (503, 200, "503 Service Unavailable", None),
        (403, None, "Working guide", None),
        (503, None, "Working guide", None),
        (403, 200, "Documentation – Arm Developer", None),
        (404, 200, "Working guide", 404),
        (410, None, "Working guide", 410),
        (403, 404, "Working guide", 404),
    ],
)
def test_browser_challenges_require_later_success_before_deadline(
    page_context, monkeypatch, initial_status, later_status, title, expected_code
):
    context, page, _, _ = page_context
    page.title.return_value = title
    clock = [0.0]

    async def goto(*args, **kwargs):
        page.navigate(initial_status)

    async def advance(seconds):
        clock[0] += seconds
        if later_status is not None:
            page.navigate(later_status)

    page.goto = goto
    monkeypatch.setattr(browser, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(
        browser, "asyncio", SimpleNamespace(sleep=advance, timeout=asyncio.timeout)
    )
    result = asyncio.run(browser.verify_page(context, URL, deadline=1.0))
    assert (result or {}).get("http_status") == expected_code
    if expected_code == 200:
        assert result["http_status"] == 200
        assert 0 < clock[0] < 1.0
    elif expected_code is None and initial_status in {403, 503}:
        assert clock[0] == 1.0
    elif initial_status in {404, 410}:
        assert clock[0] == 0
    else:
        assert 0 < clock[0] < 1.0
    page.close.assert_awaited_once()


@pytest.mark.parametrize(
    "stage", ["new_page", "goto", "title", "body", "password", "close"]
)
def test_page_deadline_covers_every_browser_operation(page_context, stage):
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
    cancelled = []

    async def stall(*args, **kwargs):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(True)

    setattr(target, attribute, stall)

    async def scenario():
        started = time.monotonic()
        result = await asyncio.wait_for(
            browser.verify_page(context, URL, started + 0.05), timeout=0.5
        )
        assert result is None and cancelled
        assert time.monotonic() - started < 0.5
        setattr(target, attribute, original)
        # A timed-out URL must not prevent the next page from being checked.
        result = await browser.verify_page(context, URL, time.monotonic() + 1)
        assert result and result["http_status"] == 200

    asyncio.run(scenario())


@pytest.mark.parametrize("stage", ["new_page", "close"])
def test_page_lifecycle_errors_remain_unverified(page_context, stage):
    context, page, _, _ = page_context
    setattr(
        context if stage == "new_page" else page,
        stage,
        AsyncMock(side_effect=RuntimeError("browser failure")),
    )
    assert asyncio.run(browser.verify_page(context, URL, time.monotonic() + 1)) is None


def test_late_browser_result_is_never_accepted(page_context, monkeypatch):
    context, page, _, _ = page_context
    clock = [0.0]

    async def late_title():
        clock[0] = 2.0
        return "Working guide"

    page.title = late_title
    monkeypatch.setattr(browser, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    assert asyncio.run(browser.verify_page(context, URL, deadline=1.0)) is None


def test_expired_browser_budget_never_opens_page(page_context):
    context, _, _, _ = page_context
    assert asyncio.run(browser.verify_page(context, URL, deadline=0)) is None
    context.new_page.assert_not_awaited()


@pytest.mark.parametrize(
    "mode,code,browser_code",
    [
        ("failure", 403, 0),
        ("stall", 403, 200),
        ("stall", 503, 200),
        ("missing", 403, 404),
        ("missing", 403, 410),
    ],
)
def test_browser_failure_or_stall_preserves_unverified_and_completed_results(
    monkeypatch, mode, code, browser_code
):
    checks = [
        dict(
            url=url,
            status="blocked" if code == 403 else "temporary_unavailable",
            http_status=code,
            final_url=url,
            detail="Forbidden",
        )
        for url in [URL, URL + "other"]
    ]
    popen, started = subprocess.Popen, []

    def browser_process(command, **kwargs):
        script = r"""
import json, sys, time
from pathlib import Path
if sys.argv[3] == 'failure':
    raise SystemExit(1)
url = json.loads(Path(sys.argv[1]).read_text())[0]
with Path(sys.argv[2]).open('w') as output:
    output.write(json.dumps(dict(url=url, final_url=url, http_status=int(sys.argv[4]), title='Working guide')) + '\n')
    output.flush()
if sys.argv[3] == 'stall':
    time.sleep(60)
"""
        process = popen(
            [
                sys.executable,
                "-c",
                script,
                command[2],
                command[3],
                mode,
                str(browser_code),
            ],
            **kwargs,
        )
        started.append(process)
        return process

    monkeypatch.setattr(audit.subprocess, "Popen", browser_process)
    audit.verify_in_browser(checks, budget_seconds=1)
    assert started[0].poll() is not None
    unchanged = "blocked" if code == 403 else "temporary_unavailable"
    expected = {"stall": "reachable", "missing": "uncertain"}.get(mode, unchanged)
    assert checks[0]["status"] == expected
    if mode == "missing":
        assert checks[0]["http_status"] == browser_code
        assert f"Browser saw HTTP {browser_code}" in checks[0]["detail"]
    if mode == "stall":
        assert f"after HTTP {code}" in checks[0]["detail"]
    assert checks[1]["status"] == unchanged


@pytest.mark.parametrize(
    "code,status,budget",
    [(200, "reachable", 5), (429, "blocked", 5), (403, "blocked", 0)],
)
def test_browser_only_rechecks_forbidden_urls_with_remaining_budget(
    monkeypatch, code, status, budget
):
    def unexpected(*args, **kwargs):
        raise AssertionError("Browser should not have started")

    monkeypatch.setattr(audit.subprocess, "Popen", unexpected)
    checks = [dict(url=URL, status=status, http_status=code, final_url=URL, detail="")]
    audit.verify_in_browser(checks, budget_seconds=budget)
    assert checks[0]["status"] == status
