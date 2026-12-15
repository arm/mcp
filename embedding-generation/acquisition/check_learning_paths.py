# Copyright © 2026, Arm Limited and Contributors. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Check production Learn repository parsing without chunk or vector generation."""

import argparse
import csv
import json
import os
import re
import sys
from pathlib import Path
from time import perf_counter

import requests

from document_chunking import normalize_source_url
from learn_public import is_public_learn_url
from learn_repository import (
    REPOSITORIES,
    Repository,
    acquire_repository,
    is_learn_url,
    public_url,
    validate_published_families,
)


def read_checkout(root, revision):
    """Index the same source files as production's archive reader."""
    files = {}
    paths = sorted((root / "content").rglob("*.md"))
    template = root / "layouts/shortcodes/comparison-results-table.html"
    if template.exists():
        paths.append(template)
    for path in paths:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError(f"Invalid or oversized Learn source: {path}")
        files[path.relative_to(root).as_posix()] = path.read_bytes().decode("utf-8-sig")
    snapshot = Repository(REPOSITORIES["learning_paths"], revision, files)
    validate_published_families(snapshot, "learning_paths")
    return snapshot


def source_urls(repository, sources_csv):
    """Cover discovery and curated repository sources, including transcripts."""
    urls = {source["url"] for source in repository.discovered_sources()}
    with sources_csv.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        if "URL" not in (reader.fieldnames or []):
            raise ValueError(f"{sources_csv}: missing URL column")
        for row in reader:
            primary_url = normalize_source_url(row.get("URL", ""))
            if (
                is_learn_url(primary_url)
                and not is_public_learn_url(primary_url)
                and public_url(primary_url) not in repository.by_url
            ):
                # Production reconciliation discards the entire row, including
                # its transcript, before validating any remaining sources.
                continue
            for field in ("URL", "Transcript Source URL"):
                url = normalize_source_url(row.get(field, ""))
                if not is_learn_url(url) or is_public_learn_url(url):
                    continue
                url = public_url(url)
                # Production reconciliation omits retired/unpublished CSV URLs.
                if url in repository.by_url:
                    urls.add(repository.by_url[url].url)
                elif field == "Transcript Source URL":
                    raise ValueError(f"Missing or unpublished Learn transcript: {url}")
    return sorted(urls)


def check_repository(repository, sources_csv):
    urls = source_urls(repository, sources_csv)
    if not urls:
        raise ValueError("No published Learn repository sources selected")
    failures, selected_paths, parsed_paths = [], set(), set()
    documents = 0
    started = perf_counter()
    for url in urls:
        pages = repository.selected_pages(url)
        paths = {page.path for page in pages}
        selected_paths.update(paths)
        if paths <= parsed_paths:
            continue
        try:
            # The same entry point used by LearnSources in generate-chunks.py.
            # No chunking, output assertions, model loading or vector-store calls.
            documents += len(repository.documents(url))
            parsed_paths.update(paths)
        except Exception as error:
            failure = {"url": url, "paths": sorted(paths),
                       "error": f"{type(error).__name__}: {error}"}
            failures.append(failure)
            print("[LEARN PARSE FAILED] " + json.dumps(failure), file=sys.stderr)
    return {
        "source_urls": len(urls),
        "pages_selected": len(selected_paths),
        "pages_parsed": len(parsed_paths),
        "documents": documents,
        "parser_seconds": perf_counter() - started,
        "failures": failures,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path,
                        default=Path(__file__).resolve().parents[1] / "vector-db-sources.csv")
    parser.add_argument("--report", type=Path, help="Write revision, coverage and timings as JSON")
    parser.add_argument("--content-root", type=Path, help="Use a sparse content checkout instead of the archive")
    parser.add_argument("--content-revision", help="Full commit SHA of the content checkout")
    args = parser.parse_args(argv)
    if bool(args.content_root) != bool(args.content_revision):
        parser.error("--content-root and --content-revision must be supplied together")
    if args.content_revision and not re.fullmatch(r"[0-9a-f]{40}", args.content_revision):
        parser.error("--content-revision must be a full commit SHA")
    started = perf_counter()
    result = {
        "repository": REPOSITORIES["learning_paths"],
        "ref": os.getenv("LEARN_LEARNING_PATHS_REF", "production"),
        "revision": args.content_revision,
        "acquisition": "sparse-checkout" if args.content_root else "production-archive",
        "status": "failure",
    }
    try:
        if args.content_root:
            repository = read_checkout(args.content_root, args.content_revision)
        else:
            with requests.Session() as session:
                repository = acquire_repository("learning_paths", session)
        result["acquisition_and_index_seconds"] = perf_counter() - started
        result["revision"] = repository.revision
        result.update(check_repository(repository, args.sources))
        result["status"] = "failure" if result["failures"] else "success"
    except Exception as error:
        result["error"] = f"{type(error).__name__}: {error}"
    result["command_seconds"] = perf_counter() - started
    report = json.dumps(result, indent=2) + "\n"
    print(report)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(report, encoding="utf-8")
    return int(result["status"] != "success")


if __name__ == "__main__":
    sys.exit(main())
