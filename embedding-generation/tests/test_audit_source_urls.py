"""HTTP outcomes, scoped reports, grace period and runtime safeguards."""

import csv
import os
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError, URLError

import pytest
import yaml

import audit_source_urls as audit

NOW = datetime(2026, 11, 23, tzinfo=UTC)
URL = "https://example.com/guide"


def result(url, status="reachable", code=200):
    return dict(url=url, status=status, http_status=code, final_url=url, detail="")


@pytest.mark.parametrize(
    "codes,status",
    [
        ([404, 404], "missing"),
        ([410, 410], "missing"),
        ([404, 200], "redirected"),
        ([404, 503], "temporary_unavailable"),
        ([503, 200], "redirected"),
        ([503, 503], "temporary_unavailable"),
        ([503, 404], "uncertain"),
        ([404, 0], "uncertain"),
        ([404, 403], "blocked"),
        ([401], "blocked"),
        ([403], "blocked"),
        ([429], "blocked"),
        ([500, 500], "uncertain"),
        ([502, 200], "redirected"),
        ([504, 200], "redirected"),
        ([0, 0], "uncertain"),
        ([-1, 200], "redirected"),
        ([200], "redirected"),
    ],
)
def test_http_outcomes(monkeypatch, codes, status):
    remaining = iter(codes)

    @contextmanager
    def open_url(request, timeout):
        assert request.get_method() == "GET"
        code = next(remaining)
        if code == -1:
            raise TimeoutError("timed out")
        if not code:
            raise URLError("offline")
        if code >= 400:
            raise HTTPError(URL, code, "error", {}, None)
        yield SimpleNamespace(status=code, geturl=lambda: URL + "-new")

    monkeypatch.setattr(audit, "urlopen", open_url)
    monkeypatch.setattr(audit.time, "sleep", lambda _: None)
    checked = audit.check_url(URL)
    assert checked["status"] == status
    assert next(remaining, None) is None
    if status == "redirected":
        assert checked["final_url"] == URL + "-new"


@pytest.mark.parametrize(
    "header,retry",
    [
        ("3", True),
        ("bad", True),
        ("120", False),
        ("Thu, 01 Jan 2099 00:00:00 GMT", False),
    ],
)
def test_503_respects_retry_after_without_delaying_the_report(
    monkeypatch, header, retry
):
    calls, sleeps = [], []

    def unavailable(request, timeout):
        calls.append(request.full_url)
        raise HTTPError(URL, 503, "unavailable", {"Retry-After": header}, None)

    monkeypatch.setattr(audit, "urlopen", unavailable)
    monkeypatch.setattr(audit.time, "sleep", sleeps.append)
    checked = audit.check_url(URL)
    assert checked["status"] == "temporary_unavailable"
    assert len(calls) == (2 if retry else 1)
    assert sleeps == ([1, 3 if header == "3" else 2] if retry else [1])
    assert checked["detail"].startswith(audit.RETRY_DEFERRED)
    # A server-requested wait also prevents an immediate browser request.
    monkeypatch.setattr(
        audit.subprocess, "Popen", lambda *a, **k: pytest.fail("Retry-After bypassed")
    )
    audit.verify_in_browser([checked], budget_seconds=10)


def test_weekly_observation_dates_and_stale_history():
    previous = {}
    for day in range(8):
        now = NOW + timedelta(days=day)
        checked = audit.missing_history("missing", previous, now)
        assert checked["action"] == ("review_removal" if day == 7 else "watch")
        previous = dict(checked, status="missing", checked_at=now.isoformat())
    # Cron jitter must not delay the second weekly report's review list.
    first = NOW + timedelta(hours=9, minutes=20)
    previous = dict(
        status="missing",
        checked_at=first.isoformat(),
        first_missing_at=first.isoformat(),
    )
    assert (
        audit.missing_history(
            "missing", previous, first + timedelta(days=7, minutes=-15)
        )["action"]
        == "review_removal"
    )
    assert (
        audit.missing_history(
            "missing", previous, first + timedelta(days=14, minutes=10)
        )["action"]
        == "watch"
    )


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
    previous = dict(
        status="missing", checked_at=NOW.isoformat(), first_missing_at=NOW.isoformat()
    )
    reset = audit.missing_history(status, previous, NOW + timedelta(days=7))
    assert reset == dict(first_missing_at="", action=action)
    assert (
        audit.missing_history(
            "missing", dict(reset, status=status), NOW + timedelta(days=14)
        )["action"]
        == "watch"
    )


@pytest.mark.parametrize(
    "timestamp", ["bad", "2026-11-23", "2026-12-23T00:00:00+00:00"]
)
def test_invalid_or_future_history_cannot_qualify(timestamp):
    previous = dict(status="missing", checked_at=timestamp, first_missing_at=timestamp)
    assert (
        audit.missing_history("missing", previous, NOW + timedelta(days=7))["action"]
        == "watch"
    )


def test_report_scope_history_and_source_preservation(tmp_path, monkeypatch):
    source, first, second = (
        tmp_path / name for name in ("sources.csv", "first.csv", "second.csv")
    )
    dashboard = "https://developer.arm.com/ecosystem-dashboard/linux?package=example"
    learning_path = "https://learn.arm.com/learning-paths/example/"
    malformed = "https://[invalid"
    contents = (
        f"URL,Transcript Source URL\n{URL},{URL}/transcript\n{URL},{dashboard}\n"
        f"{dashboard},\n{learning_path},\n{malformed},\n"
    )
    source.write_text(contents)
    seen = []

    def check(url, deadline):
        seen.append(url)
        return result(url, "missing", 404)

    monkeypatch.setattr(audit, "check_url", check)
    rows = audit.run_audit(source, first, now=NOW)
    expected = [URL, URL + "/transcript", learning_path, malformed]
    assert sorted(seen) == sorted(expected)
    assert [row["url"] for row in rows] == expected
    assert all(row["action"] == "watch" for row in rows)
    original = first.read_bytes()

    def browser_verify(checks, budget_seconds):
        assert 0 < budget_seconds <= audit.AUDIT_BUDGET_SECONDS
        assert checks[2]["status"] == "blocked"
        checks[2].update(status="reachable", http_status=200, detail="Browser verified")

    monkeypatch.setattr(
        audit,
        "check_url",
        lambda url, deadline: result(
            url,
            "blocked" if url == learning_path else "missing",
            403 if url == learning_path else 404,
        ),
    )
    monkeypatch.setattr(audit, "verify_in_browser", browser_verify)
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
    assert source.read_text() == contents and first.read_bytes() == original
    with pytest.raises(ValueError, match="source CSV"):
        audit.run_audit(source, source)
    with pytest.raises(ValueError, match="previous report"):
        audit.run_audit(source, second, previous=source)

    def fail(*args):
        raise RuntimeError("failure")

    monkeypatch.setattr(audit, "collect_checks", fail)
    with pytest.raises(RuntimeError):
        audit.run_audit(source, first)
    assert first.read_bytes() == original and source.read_text() == contents


@pytest.mark.parametrize("mode", ["failure", "stall"])
def test_worker_failures_and_stalls_preserve_complete_report_and_process_exit(
    tmp_path, mode
):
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
    assert [row["url"] for row in rows] == urls
    assert rows[0]["action"] == "keep"
    assert all(
        row["action"] == "investigate" and not row["first_missing_at"]
        for row in rows[1:]
    )
    reason = "RuntimeError" if mode == "failure" else "budget"
    assert all(reason in row["detail"] for row in rows[1:])
    assert source.read_text() == contents


def test_budget_expiry_before_confirmation_is_not_missing(monkeypatch):
    clock, calls = [0], []

    def open_url(request, timeout):
        calls.append(request.full_url)
        clock[0] = 4
        raise HTTPError(URL, 404, "missing", {}, None)

    monkeypatch.setattr(audit.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(audit.time, "sleep", lambda _: None)
    monkeypatch.setattr(audit, "urlopen", open_url)
    assert audit.check_url(URL, deadline=3)["status"] == "uncertain"
    assert calls == [URL]


@pytest.mark.parametrize("exit_code", [0, 1])
def test_workflow_distinguishes_no_history_from_lookup_failure(
    tmp_path, monkeypatch, exit_code
):
    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load(
        (root / ".github/workflows/build-embeddings.yml").read_text()
    )
    script = next(
        step["run"]
        for step in workflow["jobs"]["source-url-audit"]["steps"]
        if step["name"] == "Download previous report"
    )
    gh = tmp_path / "gh"
    gh.write_text(
        '#!/bin/sh\ncase "$*" in\n'
        + f'  *"--branch codex/test-url-audit"*) exit {exit_code};;\n'
        + "  *) exit 99;;\nesac\n"
    )
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("GH_REPO", "arm/mcp")
    monkeypatch.setenv("GITHUB_RUN_ID", "100")
    monkeypatch.setenv("GITHUB_REF_NAME", "codex/test-url-audit")
    completed = subprocess.run(
        ["bash", "-c", script], cwd=tmp_path, capture_output=True, text=True
    )
    assert completed.returncode == exit_code
    assert ("No previous report available" in completed.stdout) == (exit_code == 0)


def test_summary_groups_blocked_redirects_and_limits_followups(capsys):
    blocked = [result(f"{URL}/{i}", "blocked", 403) for i in range(2)]
    for row in blocked:
        row.update(final_url="https://developer.arm.com/guide", action="retry")
    missing = [
        dict(result(f"{URL}/missing/{i}", "missing", 404), action="watch")
        for i in range(30)
    ]
    error = dict(result(URL + "/error", "uncertain", 500), action="investigate")
    temporary = dict(
        result(URL + "/temporary", "temporary_unavailable", 503), action="retry"
    )
    audit.print_summary(blocked + missing + [temporary, error])
    summary = capsys.readouterr().out
    assert summary.count("| developer.arm.com | 403 | 2 |") == 1
    assert "Blocked or temporarily unavailable (automatic retry) | 3" in summary
    assert "| example.com | 503 | 1 |" in summary
    assert f"<{URL}/missing/19>" in summary and f"<{URL}/missing/20>" not in summary
    assert "Showing 20 of 31" in summary and "Other errors (investigate) | 1" in summary
    assert "source-url-audit.csv" in summary
