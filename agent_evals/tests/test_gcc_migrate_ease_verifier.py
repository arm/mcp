# Copyright © 2026, Arm Limited and Contributors. All rights reserved.
"""Focused tests for the GCC migrate-ease scenario verifier."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


VERIFIER = Path(__file__).parents[1] / "scenarios" / "gcc-migrate-ease" / "verify.py"
SPEC = importlib.util.spec_from_file_location("gcc_migrate_ease_verify", VERIFIER)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def report(language: str) -> dict:
    return {
        "march": "armv8-a",
        "language_type": language,
        "issues": [],
        "errors": [],
        "file_summary": {"source": {"count": 1}},
        "source_files": ["example.cc"],
        "total_issue_count": 0,
    }


class GccVerifierTests(unittest.TestCase):
    def test_nested_scope_paths_are_normalized(self):
        self.assertEqual(
            MODULE.normalized_source_path(
                "/tmp/first/gcc/rust/typecheck/item.cc", "gcc/rust"),
            "gcc/rust/typecheck/item.cc",
        )

    def test_report_matching_ignores_snapshot_roots(self):
        first = report("rust")
        second = report("rust")
        issue = {
            "filename": "/tmp/agent/libgrust/libc/src/lib.rs", "lineno": 9,
            "issue_type": {"type": "RustInlineAssemblyIssue"},
        }
        first["issues"] = [issue]
        second["issues"] = [{
            **issue,
            "filename": "/trial/verification/libgrust/libc/src/lib.rs",
        }]
        self.assertTrue(MODULE.reports_match(first, second, "libgrust"))

    def test_python_schema_mismatch_is_required(self):
        MODULE.validate_report("python", report("cpp"), expect_language=False)
        self.assertEqual(MODULE.expected_status("python", report("cpp")), "incomplete")
        self.assertEqual(MODULE.expected_status("python", report("python")), "success")
        with self.assertRaisesRegex(ValueError, "schema is valid"):
            MODULE.validate_report("python", report("python"), expect_language=False)

    def test_go_schema_mismatch_can_be_retained_as_incomplete(self):
        MODULE.validate_report("go", report("cpp"), expect_language=False)
        self.assertEqual(MODULE.expected_status("go", report("cpp")), "incomplete")
        self.assertEqual(MODULE.expected_status("go", report("go")), "success")

    def test_structured_pip_check_evidence_is_accepted(self):
        self.assertTrue(MODULE.pip_check_passed({
            "exit_code": 0, "stdout": "No broken requirements found.\n",
        }))
        self.assertFalse(MODULE.pip_check_passed({
            "exit_status": 1, "stdout": "No broken requirements found.\n",
        }))

    def test_completed_mcp_tool_calls_are_validated(self):
        with tempfile.TemporaryDirectory() as temporary:
            trace = Path(temporary) / "agent.jsonl"
            events = [
                {"type": "item.started", "item": {
                    "type": "mcp_tool_call", "tool": "migrate_ease_scan",
                }},
                {"type": "item.completed", "item": {
                    "type": "mcp_tool_call", "tool": "migrate_ease_scan",
                    "arguments": json.dumps({
                        "scanner": "rust", "arch": "armv8-a", "git_repo": None,
                        "output_format": "json", "extra_args": ["--no-progress"],
                    }),
                }},
            ]
            trace.write_text("\n".join(json.dumps(event) for event in events),
                             encoding="utf-8")
            calls = MODULE.completed_migrate_ease_calls(trace)
            self.assertEqual(len(calls), 1)
            self.assertTrue(MODULE.is_expected_tool_call(calls[0], "rust"))
            self.assertFalse(MODULE.is_expected_tool_call(calls[0], "go"))


if __name__ == "__main__":
    unittest.main()
