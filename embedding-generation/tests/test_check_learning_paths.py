# Copyright © 2026, Arm Limited and Contributors. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Exercise the corpus check with the real production parser, offline."""

import json

import pytest
import requests

import check_learning_paths as check
from learn_repository import Repository

ROOT = "content/learning-paths/cross-platform/example/"
SHA = "a" * 40


def snapshot(extra=None):
    return Repository(check.REPOSITORIES["learning_paths"], SHA, {
        ROOT + "_index.md": "---\ntitle: Example\n---\nOverview.",
        ROOT + "lesson.md": "---\ntitle: Lesson\n---\nRun the example.",
        ROOT + "draft.md": '---\ndraft: true\n---\n{{< unsupported >}}',
        "content/install-guides/tool.md": "---\ntool_install: true\n---\nInstall.",
        "content/migration/_index.md": "---\ntitle: Migrate\n---\nMigrate.",
        **(extra or {}),
    })


@pytest.fixture
def sources(tmp_path, monkeypatch):
    def no_network(*args, **kwargs):
        pytest.fail("Parsing must not fetch public pages, models or iframe content")

    monkeypatch.setattr(requests.Session, "request", no_network)
    path = tmp_path / "sources.csv"
    path.write_text(
        "URL,Transcript Source URL\n"
        "https://learn.arm.com/learning-paths/cross-platform/example/,\n"
        "https://example.com/video,https://learn.arm.com/migration/\n"
        "https://learn.arm.com/deleted/,\n"
        "https://learn.arm.com/courses/public/,\n"
    )
    return path


def run_check(sources, files):
    root = sources.parent / "content-checkout"
    for path, content in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    report = sources.parent / "report.json"
    status = check.main(["--sources", str(sources), "--report", str(report),
                         "--content-root", str(root), "--content-revision", SHA])
    return status, json.loads(report.read_text())


def test_parses_discovery_csv_transcripts_and_nested_pages(sources):
    # The newly supported shortcode must flow through the real document parser.
    repo = snapshot({ROOT + "nested/lesson.md": '{{< fullscreen-iframe src="/app/" >}}'})
    original = sources.read_bytes()
    result = check.check_repository(repo, sources)
    assert result["failures"] == []
    assert result["pages_selected"] == result["pages_parsed"] == 5
    assert result["documents"] == 5
    assert sources.read_bytes() == original
    assert list(sources.parent.iterdir()) == [sources]


def test_unknown_shortcode_fails_with_source_revision_and_continues(sources, capsys):
    repo = snapshot({ROOT + "lesson.md": "{{< future-shortcode >}}"})
    status, result = run_check(sources, repo.files)
    assert status == 1
    assert result["revision"] == SHA
    assert result["status"] == "failure"
    assert result["pages_selected"] == 4
    assert result["pages_parsed"] == 2
    assert result["documents"] == 2  # The other sources were still parsed.
    assert len(result["failures"]) == 1
    assert ROOT + "lesson.md" in result["failures"][0]["error"]
    assert "future-shortcode" in capsys.readouterr().err
    assert result["command_seconds"] >= result["parser_seconds"] >= 0


@pytest.mark.parametrize("frontmatter", ["title: [invalid", "date: invalid-date"])
def test_indexing_failure_identifies_source_file(frontmatter):
    with pytest.raises(ValueError, match="content/bad.md"):
        Repository("example/repo", SHA, {"content/bad.md": f"---\n{frontmatter}\n---\nBody."})


def test_empty_selection_cannot_pass(sources):
    sources.write_text("URL\n")
    with pytest.raises(ValueError, match="No published"):
        check.check_repository(Repository("example/repo", SHA, {}), sources)


def test_sparse_checkout_uses_production_parser_and_reports_revision(sources):
    repo = snapshot({ROOT + "lesson.md": "{{< comparison-results-table >}}",
                     "layouts/shortcodes/comparison-results-table.html":
                     '(dict "area" "CPU" "decision" "Choose a core")'})
    status, result = run_check(sources, repo.files)
    assert status == 0
    assert result["status"] == "success"
    assert result["revision"] == SHA
    assert result["pages_parsed"] == 4


@pytest.mark.parametrize("family", ["learning-paths", "install-guides"])
@pytest.mark.parametrize("publication", ["missing", "draft"])
def test_sparse_checkout_requires_published_families(sources, family, publication):
    files = dict(snapshot().files)
    for path in list(files):
        if path.startswith(f"content/{family}/"):
            if publication == "missing":
                del files[path]
            else:
                files[path] = "---\ndraft: true\n---\nUnpublished."
    # A curated page outside both required families must not mask missing coverage.
    sources.write_text("URL\nhttps://learn.arm.com/migration/\n")
    status, result = run_check(sources, files)
    assert status == 1
    assert result["status"] == "failure"
    assert result["revision"] == SHA
    assert f"no published {family} pages" in result["error"]


@pytest.mark.parametrize("primary", [
    "https://learn.arm.com/retired/",
    "https://learn.arm.com/learning-paths/cross-platform/example/draft/",
])
@pytest.mark.parametrize("transcript", [
    "https://learn.arm.com/missing-transcript/",
    "https://learn.arm.com/transcript/",
])
def test_discarded_primary_rows_do_not_select_transcripts(sources, primary, transcript):
    repo = snapshot({"content/transcript.md": "{{< unsupported >}}"})
    sources.write_text(f"URL,Transcript Source URL\n{primary},{transcript}\n")
    result = check.check_repository(repo, sources)
    assert result["failures"] == []
    assert result["pages_parsed"] == 3  # Discovered LP and guide pages only.
    assert "https://learn.arm.com/transcript/" not in check.source_urls(repo, sources)


@pytest.mark.parametrize("primary", [
    "https://learn.arm.com/learning-paths/cross-platform/example/",
    "https://learn.arm.com/courses/current/",
    "https://example.com/video",
])
def test_retained_primary_rows_still_validate_transcripts(sources, primary):
    sources.write_text(f"URL,Transcript Source URL\n{primary},https://learn.arm.com/missing/\n")
    with pytest.raises(ValueError, match="Missing or unpublished Learn transcript"):
        check.check_repository(snapshot(), sources)
