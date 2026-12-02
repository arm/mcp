# Copyright © 2026, Arm Limited and Contributors. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Fail closed when a generated CSV loses contributor tags."""

import argparse
import csv
import json
import sys
from html import escape
from pathlib import Path

from source_metadata import (
    METADATA_COLUMNS,
    read_metadata_overrides,
    validate_metadata_columns,
)


def read_sources(path):
    by_url = {}
    with Path(path).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        columns = reader.fieldnames or []
        if "URL" not in columns:
            raise ValueError(f"{path}: missing URL column")
        validate_metadata_columns(columns, str(path))
        for row in reader:
            url = (row.get("URL") or "").strip()
            tags = read_metadata_overrides(row, url)
            if url:
                # Merge duplicate rows by field. Ignore inherited blanks, but
                # retain explicit clears as () so losing [] fails validation.
                assignments = by_url.setdefault(url, {})
                for field, labels in tags.items():
                    if labels is not None:
                        assignments.setdefault(field, set()).add(tuple(sorted(labels)))
    return set(columns) & METADATA_COLUMNS.keys(), by_url


def validate(expected, actual):
    expected_columns, expected_sources = read_sources(expected)
    actual_columns, actual_sources = read_sources(actual)
    missing = expected_columns - actual_columns
    if missing:
        raise ValueError(f"Generated CSV lost metadata columns: {', '.join(sorted(missing))}")
    removed = {}
    for url, tags in expected_sources.items():
        if url not in actual_sources:
            print(f"Removed source: {url}")
            if tags:
                removed[url] = tags
            continue
        if actual_sources[url] != tags:
            raise ValueError(f"Generated CSV lost a source or changed metadata for {url}")
    return removed


def removed_tags_report(removed):
    if not removed:
        return ""
    report = (
        f"### Removed sources with explicit tags ({len(removed)})\n\n"
        "Review possible URL moves and carry verified tags to replacement sources.\n\n"
    )
    for index, (url, tags) in enumerate(removed.items()):
        assignments = "; ".join(
            f"`{field}={json.dumps(labels)}`"
            for field, variants in tags.items()
            for labels in sorted(variants)
        )
        line = f"- <code>{escape(url)}</code>: {assignments}\n"
        # Leave room for the normal PR body and release notes.
        if len((report + line).encode("utf-8")) > 12000:
            report += f"\n{len(removed) - index} additional removed sources: see the CSV diff.\n"
            break
        report += line
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected", type=Path)
    parser.add_argument("actual", type=Path)
    parser.add_argument("--removed-tags-report", type=Path, help="Write a Markdown summary for the promotion PR")
    args = parser.parse_args()
    try:
        removed = validate(args.expected, args.actual)
        if args.removed_tags_report:
            args.removed_tags_report.write_text(removed_tags_report(removed), encoding="utf-8")
    except (ValueError, OSError) as error:
        print(f"Source metadata validation failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
