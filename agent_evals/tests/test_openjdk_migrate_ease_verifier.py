# Copyright © 2026, Arm Limited and Contributors. All rights reserved.
"""Focused tests for the OpenJDK migrate-ease scenario verifier."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


VERIFIER = (Path(__file__).parents[1] / "scenarios" / "openjdk-migrate-ease" / "verify.py")
SPEC = importlib.util.spec_from_file_location("openjdk_migrate_ease_verify", VERIFIER)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def report(language: str) -> dict:
    return {
        "march": "armv8-a",
        "language_type": language,
        "issues": [],
        "errors": [],
        "file_summary": {"python": {"count": 1}},
        "source_files": ["example.py"],
        "total_issue_count": 0,
    }


class OpenJdkVerifierTests(unittest.TestCase):
    def test_report_matching_ignores_snapshot_root_paths(self):
        first = report("java")
        second = report("java")
        issue = {
            "filename": "/checkout/src/module/Example.java", "lineno": 7,
            "issue_type": {"type": "JavaSourceIssue"},
            "description": "Uses /checkout/src/module/Example.java",
        }
        first["issues"] = [issue]
        second["issues"] = [{
            **issue,
            "filename": "/verification/input-src/src/module/Example.java",
            "description": "Uses /verification/input-src/src/module/Example.java",
        }]
        self.assertTrue(MODULE.reports_match(first, second))

    def test_structured_pip_check_evidence_is_accepted(self):
        self.assertTrue(MODULE.pip_check_passed({
            "exit_status": 0, "stdout": "No broken requirements found.\n",
        }))
        self.assertFalse(MODULE.pip_check_passed({
            "exit_status": 1, "stdout": "No broken requirements found.\n",
        }))

    def test_python_schema_mismatch_is_required_for_incomplete_segment(self):
        MODULE.validate_report("python", report("cpp"), expect_language=False)
        with self.assertRaisesRegex(ValueError, "schema is valid"):
            MODULE.validate_report("python", report("python"), expect_language=False)

    def test_completed_tool_calls_are_selected_and_arguments_are_decoded(self):
        with tempfile.TemporaryDirectory() as temporary:
            trace = Path(temporary) / "agent.jsonl"
            events = [
                {"type": "item.started", "item": {"type": "mcp_tool_call",
                                                     "tool": "migrate_ease_scan"}},
                {"type": "item.completed", "item": {
                    "type": "mcp_tool_call", "tool": "migrate_ease_scan",
                    "arguments": json.dumps({
                        "scanner": "java", "arch": "armv8-a", "git_repo": None,
                        "output_format": "json", "extra_args": ["--no-progress"],
                    }),
                }},
                {"type": "item.completed", "item": {
                    "type": "mcp_tool_call", "tool": "knowledge_base_search",
                    "arguments": {"scanner": "cpp"},
                }},
            ]
            trace.write_text("\n".join(json.dumps(event) for event in events), encoding="utf-8")
            calls = MODULE.completed_migrate_ease_calls(trace)
            self.assertEqual(len(calls), 1)
            self.assertTrue(MODULE.is_expected_tool_call(calls[0], "java"))
            self.assertFalse(MODULE.is_expected_tool_call(calls[0], "cpp"))


if __name__ == "__main__":
    unittest.main()
