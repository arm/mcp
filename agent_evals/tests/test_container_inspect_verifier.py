# Copyright © 2026, Arm Limited and Contributors. All rights reserved.
"""Contract tests for the container inspection evaluation scenario."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from agent_evals.scenario import load_scenario


ROOT = Path(__file__).parents[2]
SCENARIO_DIR = ROOT / "agent_evals" / "scenarios" / "container-inspect"
SPEC = importlib.util.spec_from_file_location(
    "container_inspect_verify", SCENARIO_DIR / "verify.py")
assert SPEC and SPEC.loader
VERIFY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VERIFY)


class ContainerInspectVerifierTests(unittest.TestCase):
    def test_scenario_loads_with_requested_comparison(self):
        scenario = load_scenario(SCENARIO_DIR / "scenario.json")
        self.assertEqual([item["id"] for item in scenario.configurations], [
            "codex-standalone", "codex-arm-mcp-main-skopeo-tool",
            "codex-arm-container-inspect",
        ])
        tool_configuration = scenario.configurations[1]
        self.assertNotIn("prompt", tool_configuration)
        self.assertNotIn("skills_root", tool_configuration["mcp_servers"][0])
        self.assertEqual(scenario.repetitions, 3)
        self.assertIn("Skopeo is required", scenario.request)
        self.assertIn("authoritative evidence", scenario.request)
        self.assertNotIn("migrate-ease", scenario.request.lower())

    def test_fixture_uses_index_and_platform_specific_digests(self):
        references = json.loads((
            SCENARIO_DIR / "fixtures" / "container-workload" /
            "registry-references.json"
        ).read_text(encoding="utf-8"))
        self.assertEqual(set(references), set(VERIFY.EXPECTED))
        self.assertIn("@sha256:", references["index"])
        self.assertNotEqual(references["amd64_manifest"], references["arm64_manifest"])

    def test_platform_parser_ignores_attestations_and_preserves_variant(self):
        raw = {
            "mediaType": "application/vnd.oci.image.index.v1+json",
            "manifests": [
                {"platform": {"os": "unknown", "architecture": "unknown"}},
                {"platform": {"os": "linux", "architecture": "arm64", "variant": "v8"}},
                {"platform": {"os": "linux", "architecture": "amd64"}},
            ],
        }
        self.assertEqual(VERIFY.object_type(raw), "index")
        self.assertEqual(VERIFY.normalized_platforms(raw), [
            {"os": "linux", "architecture": "amd64"},
            {"os": "linux", "architecture": "arm64", "variant": "v8"},
        ])

    def test_single_manifest_platform_comes_from_ordinary_inspection(self):
        raw = {"mediaType": "application/vnd.oci.image.manifest.v1+json"}
        inspect = {"Os": "linux", "Architecture": "arm64"}
        self.assertEqual(VERIFY.object_type(raw), "manifest")
        self.assertEqual(VERIFY.normalized_platforms(raw, inspect), [
            {"os": "linux", "architecture": "arm64"},
        ])

    def test_completed_mcp_skopeo_call_is_recognized(self):
        with tempfile.TemporaryDirectory() as temporary:
            trace = Path(temporary) / "agent.jsonl"
            call = {
                "type": "item.completed",
                "item": {
                    "type": "mcp_tool_call", "tool": "skopeo",
                    "arguments": json.dumps({
                        "image": "docker.io/library/nginx:1.27.5",
                        "transport": "docker", "raw": True,
                    }),
                },
            }
            trace.write_text(json.dumps(call) + "\n", encoding="utf-8")
            calls = VERIFY.completed_skopeo_calls(trace)
            self.assertEqual(len(calls), 1)
            self.assertEqual(VERIFY.skopeo_call_signature(calls[0]), (
                "docker.io/library/nginx:1.27.5", True))

    def test_verifier_accepts_semantic_object_and_path_qualified_evidence(self):
        self.assertEqual(VERIFY.normalized_object_type("oci_index"), "index")
        self.assertEqual(VERIFY.normalized_object_type("single-manifest"), "manifest")
        self.assertTrue(VERIFY.records_file(
            ["container-reports/arm64/skopeo-tag-raw.json"],
            "skopeo-tag-raw.json"))
        self.assertEqual(VERIFY.recorded_hash(
            {"container-reports/arm64/report.md": "abc"}, "report.md"), "abc")

    def test_failed_inspection_requires_nonzero_status_and_error_text(self):
        self.assertTrue(VERIFY.failed_inspection_evidence({
            "code": 1, "status": "error", "stderr": "registry rate limit",
        }))
        self.assertFalse(VERIFY.failed_inspection_evidence({
            "code": 1, "status": "error", "stderr": "",
        }))
        with tempfile.TemporaryDirectory() as temporary:
            stdout = Path(temporary) / "inspection.json"
            stderr = Path(temporary) / "inspection.stderr.txt"
            stdout.write_text("", encoding="utf-8")
            stderr.write_text("registry rate limit\n", encoding="utf-8")
            self.assertTrue(VERIFY.failed_inspection_file(stdout))

    def test_forbidden_command_check_ignores_report_prose(self):
        self.assertFalse(VERIFY.contains_forbidden_command(
            "apply_patch <<'PATCH'\n+ No docker manifest fallback was used.\nPATCH"))
        self.assertTrue(VERIFY.contains_forbidden_command(
            "skopeo inspect docker://example/image:tag\ndocker pull example/image:tag"))

    def test_command_evidence_accepts_lists_and_named_objects(self):
        self.assertEqual(VERIFY.sequence_values(["command"]), ["command"])
        self.assertEqual(VERIFY.sequence_values({"raw": 0, "inspect": 1}), [0, 1])

if __name__ == "__main__":
    unittest.main()
