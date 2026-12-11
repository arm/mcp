"""Contract tests for the ExecuTorch-on-Arm evaluation scenarios."""

from __future__ import annotations

import importlib.util
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_evals.scenario import load_scenario


ROOT = Path(__file__).parents[2]
SCENARIOS = ROOT / "agent_evals" / "scenarios" / "executorch-arm"
SKILL = ROOT / "arm_mcp_definitions" / "skills" / "arm-executorch" / "SKILL.md"
VERIFIER = SCENARIOS / "verify.py"
with patch.dict(os.environ, {
    "AGENT_EVAL_WORKSPACE": "/tmp/executorch-test-workspace",
    "AGENT_EVAL_INPUT_SOURCE": "/tmp/executorch-test-source",
    "AGENT_EVAL_VERIFIER_RESULT": "/tmp/executorch-test-result.json",
}):
    SPEC = importlib.util.spec_from_file_location("executorch_verify", VERIFIER)
    assert SPEC and SPEC.loader
    VERIFY = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(VERIFY)


class ExecuTorchScenarioTests(unittest.TestCase):
    def test_scenarios_load_and_use_current_skill_name(self):
        self.assertIn("name: arm-executorch\n", SKILL.read_text(encoding="utf-8"))
        paths = sorted(SCENARIOS.glob("scenario-*.json"))
        self.assertEqual([path.name for path in paths], [
            "scenario-ethosu-fvp.json",
            "scenario-xnnpack-fp32.json",
            "scenario-xnnpack-int8.json",
        ])
        for path in paths:
            with self.subTest(path=path.name):
                scenario = load_scenario(path)
                self.assertIn("$arm-executorch", scenario.request)
                self.assertTrue(all(
                    configuration["id"].startswith("arm-executorch-")
                    for configuration in scenario.configurations
                ))

    def test_fixtures_define_the_skill_input_contract(self):
        for path in sorted((SCENARIOS / "fixtures").glob("*/project.json")):
            with self.subTest(path=path.parent.name):
                project = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(project["course"]["revision"],
                                 "1045d5161effcf8df08ffbb734109118f1beab28")
                self.assertEqual(project["model"], "mobilenetv2")
                self.assertIn("model_provenance", project)
                self.assertIn("target_os", project)
                self.assertIn("application_language", project)
                self.assertIn("maximum_fallback_ops", project["acceptance"])
                self.assertEqual(project["input"]["shape"], [1, 3, 224, 224])

    def test_int8_is_an_explicit_follow_up_to_fp32(self):
        project = json.loads((
            SCENARIOS / "fixtures" / "xnnpack-int8" / "project.json"
        ).read_text(encoding="utf-8"))
        task = (SCENARIOS / "task-xnnpack-int8.md").read_text(encoding="utf-8")
        self.assertIs(project["quantization"]["explicitly_requested"], True)
        self.assertEqual(project["minimum_calibration_inputs"], 100)
        self.assertIn("required baseline", task)
        self.assertIn("fp32_baseline_generated", task)

    def test_xnnpack_uses_course_development_hosts_and_pi_target(self):
        for workflow in ("xnnpack-fp32", "xnnpack-int8"):
            with self.subTest(workflow=workflow):
                project = json.loads((
                    SCENARIOS / "fixtures" / workflow / "project.json"
                ).read_text(encoding="utf-8"))
                hosts = {(host["os"], architecture)
                         for host in project["development_hosts"]
                         for architecture in host["architectures"]}
                self.assertIn(("darwin", "arm64"), hosts)
                self.assertIn(("linux", "x86_64"), hosts)
                self.assertEqual(project["target"], "raspberry-pi-5")
                self.assertEqual(project["scope"], "development-machine-artifact")

    def test_ethosu_matches_course_module_four_target(self):
        project = json.loads((
            SCENARIOS / "fixtures" / "ethosu-fvp" / "project.json"
        ).read_text(encoding="utf-8"))
        self.assertEqual(project["executorch_revision"],
                         "f7140a46ff38e919c557d45b102d3ff26097c8c9")
        self.assertEqual(project["target"], "cortex-m85-ethos-u85-256")
        self.assertEqual(project["fvp"], "Corstone-320")
        self.assertEqual(project["acceptance"]["top1_class"], 208)

    def test_module_two_accepts_course_development_hosts(self):
        project = json.loads((
            SCENARIOS / "fixtures" / "xnnpack-fp32" / "project.json"
        ).read_text(encoding="utf-8"))
        with patch.object(VERIFY.platform, "system", return_value="Darwin"), \
             patch.object(VERIFY.platform, "machine", return_value="arm64"):
            self.assertEqual(VERIFY.supported_host(project), (True, "darwin/aarch64"))
        with patch.object(VERIFY.platform, "system", return_value="Linux"), \
             patch.object(VERIFY.platform, "machine", return_value="x86_64"), \
             patch.object(VERIFY.Path, "read_text", return_value="ID=ubuntu\n"):
            self.assertEqual(VERIFY.supported_host(project), (True, "linux/x86_64"))
        with patch.object(VERIFY.platform, "system", return_value="Linux"), \
             patch.object(VERIFY.platform, "machine", return_value="x86_64"), \
             patch.object(VERIFY.Path, "read_text", return_value="ID=debian\n"):
            supported, _ = VERIFY.supported_host(project)
            self.assertFalse(supported)

    def test_course_linux_wheel_suffix_is_accepted(self):
        self.assertTrue(VERIFY.version_matches("2.12.1+cpu", "2.12.1"))


if __name__ == "__main__":
    unittest.main()
