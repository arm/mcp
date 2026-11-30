# Copyright © 2026, Arm Limited and Contributors. All rights reserved.
"""Exercise one complete local run without network or Codex credentials."""

from __future__ import annotations

import json
import io
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from functools import partial
from pathlib import Path
from unittest.mock import Mock, call, patch

from agent_evals import Scenario, load_scenario
from agent_evals.codex_adapter import (
    _activity_from_trace, _docker_socket, _install_skills, _read_file_operands,
    _write_provider_config, run_codex,
    run_codex_trial, tomllib,
)
from agent_evals.runner import (
    RunnerError, _built_image_metadata, _command, _patch, _stop_process_group,
    _verify, run_scenario,
)


class RunnerTests(unittest.TestCase):
    def test_existing_output_is_preserved_and_dated_sibling_collisions_are_retried(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            document = {
                "schema_version": 1, "id": "output-siblings",
                "task": {"request": "Answer.",
                         "verifier": {"command": [sys.executable, "-c", "pass"]}},
                "run": {"execution_target": "local", "repetitions": 1,
                        "agent_timeout_seconds": 30},
                "configurations": [
                    {"id": "test", "agent": {"kind": "test-agent", "model": "test"}},
                ],
            }
            path = root / "scenario.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            scenario = load_scenario(path)

            def run_agent(*args, **kwargs):
                return ({"status": "completed", "elapsed_seconds": 0.1,
                         "usage": None, "trace": None, "final_answer": None}, [])

            requested = root / "output"
            names = ("output", "output-20261130-153045-123456",
                     "output-20261130-153045-123457")
            for name in names:
                progress = []
                with patch("agent_evals.runner.datetime") as clock:
                    clock.now.side_effect = [datetime(2026, 11, 30, 15, 30, 45, 123456),
                                             datetime(2026, 11, 30, 15, 30, 45, 123457),
                                             datetime(2026, 11, 30, 15, 30, 45, 123457)]
                    summary = run_scenario(scenario, requested, progress=progress.append,
                                           adapters={"test-agent": run_agent})
                actual = root / name
                self.assertEqual(Path(summary["output"]), actual)
                self.assertEqual(summary["passed"], 1)
                self.assertIn(f"Saving run to {actual}", progress)
                self.assertTrue((actual / "report.md").is_file())
                marker = actual / "keep.txt"
                marker.write_text(name, encoding="utf-8")
            for name in names:
                self.assertEqual((root / name / "keep.txt").read_text(encoding="utf-8"), name)

    def test_codex_adapter_defaults_effort_and_preserves_explicit_values(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fake_codex = root / "fake-codex"
            fake_codex.write_text(
                f"#!{sys.executable}\n"
                "import json, sys\nfrom pathlib import Path\n"
                "args = sys.argv[1:]\n"
                "Path(args[args.index('-o') + 1]).with_name('args.json').write_text(json.dumps(args))\n"
                "sys.stdin.read()\n"
                "print(json.dumps({'type': 'turn.completed'}))\n",
                encoding="utf-8",
            )
            fake_codex.chmod(0o755)
            for explicit in (None, "high"):
                with self.subTest(explicit=explicit):
                    trial = root / (explicit or "default")
                    workspace = trial / "workspace"
                    workspace.mkdir(parents=True)
                    agent = {"kind": "codex", "model": "test"}
                    if explicit is not None:
                        agent["reasoning_effort"] = explicit
                    with patch("sys.stderr", new_callable=io.StringIO) as stderr:
                        result = run_codex({"agent": agent}, [], workspace, trial,
                                           "Answer.", 10, executable=str(fake_codex))
                    expected = explicit or "medium"
                    self.assertEqual(result["status"], "completed")
                    self.assertEqual(result["reasoning_effort"], expected)
                    args = json.loads((trial / "args.json").read_text(encoding="utf-8"))
                    self.assertIn(f'model_reasoning_effort="{expected}"', args)
                    if explicit is None:
                        self.assertIn("using default reasoning effort: medium", stderr.getvalue())
                        self.assertNotIn("reasoning_effort", agent)
                    else:
                        self.assertEqual(stderr.getvalue(), "")

    def test_skill_read_operands_handle_attached_options_and_redirections(self):
        skill = "/tmp/profile/.agents/skills/example/SKILL.md"
        self.assertEqual(_read_file_operands(f"grep -ename {skill}"), [skill])
        self.assertEqual(_read_file_operands(f"grep --regexp=name {skill}"), [skill])
        self.assertEqual(_read_file_operands(f"sed -e'1,3p' {skill}"), [skill])
        self.assertEqual(_read_file_operands(f"awk -fscript.awk {skill}"), [skill])
        self.assertEqual(_read_file_operands(f"grep -A 1 -F '{skill}' agent.log"),
                         ["agent.log"])
        self.assertEqual(_read_file_operands(f"cat <<< {skill}"), [])
        self.assertEqual(_read_file_operands(f"cat &> {skill}"), [])

    def test_activity_counts_kb_calls_and_names_observed_skill_reads(self):
        with tempfile.TemporaryDirectory() as temporary:
            trace = Path(temporary) / "agent.jsonl"
            events = [
                {"type": "item.started", "item": {"id": "kb-1", "type": "mcp_tool_call",
                                                  "tool": "knowledge_base_search"}},
                {"type": "item.completed", "item": {"id": "kb-1", "type": "mcp_tool_call",
                                                    "tool": "knowledge_base_search"}},
                {"type": "item.started", "item": {"id": "kb-2", "type": "mcp_tool_call",
                                                  "tool": "knowledge_base_search"}},
                {"type": "item.completed", "item": {"id": "other", "type": "mcp_tool_call",
                                                    "tool": "another_tool"}},
                {"type": "item.completed", "item": {
                    "id": "read", "type": "command_execution", "exit_code": 0,
                    "command": "/bin/zsh -lc 'cat /tmp/profile/.agents/skills/{first,second}/SKILL.md'",
                }},
                {"type": "item.completed", "item": {
                    "id": "failed-read", "type": "command_execution", "exit_code": 1,
                    "command": "cat /tmp/profile/.agents/skills/third/SKILL.md",
                }},
                {"type": "item.completed", "item": {
                    "id": "mention", "type": "command_execution", "exit_code": 0,
                    "command": "echo 'cat /tmp/profile/.agents/skills/third/SKILL.md'",
                }},
                {"type": "item.completed", "item": {
                    "id": "unrelated-read", "type": "command_execution", "exit_code": 0,
                    "command": "cat unrelated.txt && echo /tmp/profile/.agents/skills/third/SKILL.md",
                }},
                {"type": "item.completed", "item": {
                    "id": "write-skill", "type": "command_execution", "exit_code": 0,
                    "command": "cat > /tmp/profile/.agents/skills/third/SKILL.md",
                }},
                {"type": "item.completed", "item": {
                    "id": "append-skill", "type": "command_execution", "exit_code": 0,
                    "command": "cat >> /tmp/profile/.agents/skills/third/SKILL.md",
                }},
                {"type": "item.completed", "item": {
                    "id": "skipped-read", "type": "command_execution", "exit_code": 0,
                    "command": "true || cat /tmp/profile/.agents/skills/third/SKILL.md",
                }},
                {"type": "item.completed", "item": {
                    "id": "commented-read", "type": "command_execution", "exit_code": 0,
                    "command": "cat unrelated.txt # /tmp/profile/.agents/skills/third/SKILL.md",
                }},
                {"type": "item.completed", "item": {
                    "id": "search-pattern", "type": "command_execution", "exit_code": 0,
                    "command": "grep -F '/tmp/profile/.agents/skills/third/SKILL.md' agent.log",
                }},
                {"type": "item.completed", "item": {
                    "id": "quoted-pattern", "type": "command_execution", "exit_code": 0,
                    "command": "grep -E 'name|description' /tmp/profile/.agents/skills/fourth/SKILL.md",
                }},
            ]
            trace.write_text("".join(json.dumps(event) + "\n" for event in events),
                             encoding="utf-8")
            self.assertEqual(_activity_from_trace(trace, ["first", "second", "third", "fourth"]), {
                "knowledge_base_calls": 2, "skills_read": ["first", "fourth", "second"],
            })

    def test_skill_reads_do_not_require_an_installation_path(self):
        cases = [
            ("cat /custom/arm-scan/SKILL.md", ["arm-scan"]),
            ("head -n 5 arm-scan/SKILL.md", ["arm-scan"]),
            ("cat /custom/arm-{scan,inspect}/SKILL.md", ["arm-inspect", "arm-scan"]),
            ("cat /custom/{arm-scan,arm-inspect}/SKILL.md", ["arm-inspect", "arm-scan"]),
            ("cat SKILL.md", ["unknown"]),
            ("cat ./SKILL.md", ["unknown"]),
            ('cat "$SKILLS_ROOT/SKILL.md"', ["unknown"]),
            ("cat /custom/unrecognized/SKILL.md", ["unknown"]),
            ("cat > SKILL.md", []),
            ("cat >> SKILL.md", []),
            ("echo SKILL.md", []),
            ("grep SKILL.md other.txt", []),
            ("cat SKILL.md.backup", []),
            ("sed -i 's/a/b/' SKILL.md", []),
        ]
        with tempfile.TemporaryDirectory() as temporary:
            trace = Path(temporary) / "agent.jsonl"
            for command, expected in cases:
                with self.subTest(command=command):
                    trace.write_text(json.dumps({
                        "type": "item.completed", "item": {
                            "type": "command_execution", "exit_code": 0,
                            "command": command,
                        },
                    }) + "\n", encoding="utf-8")
                    self.assertEqual(_activity_from_trace(trace, ["arm-scan", "arm-inspect"]), {
                        "knowledge_base_calls": 0, "skills_read": expected,
                    })

    def test_records_the_image_built_and_launched_for_an_mcp_server(self):
        server = {
            "build": ["docker", "buildx", "build", "--load", "-t", "arm-mcp:test", "."],
            "launch": ["docker", "run", "--rm", "-i", "arm-mcp:test"],
        }
        image = {"Id": "sha256:abc", "Os": "linux", "Architecture": "arm64",
                 "RepoDigests": []}
        with patch("agent_evals.runner.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess(
                [], 0, json.dumps(image), "",
            )
            metadata = _built_image_metadata(server, {"DOCKER_CONTEXT": "test"})
        self.assertEqual(metadata, {
            "reference": "arm-mcp:test", "id": "sha256:abc", "os": "linux",
            "architecture": "arm64", "repo_digests": [],
        })
        self.assertEqual(run.call_args.kwargs["env"]["DOCKER_CONTEXT"], "test")

    def test_skills_root_is_explicit_and_must_exist_in_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "server"
            skill = source / "skills" / "example-skill"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("Example skill.\n", encoding="utf-8")
            profile = root / "profile"
            self.assertEqual(_install_skills([({"name": "server"}, source)], profile), [])
            self.assertFalse((profile / ".agents" / "skills").exists())
            with self.assertRaisesRegex(RunnerError, "invalid skills_root"):
                _install_skills([({"name": "server", "skills_root": "missing"}, source)], profile)

    def test_timeout_and_cleanup_error_still_verify_saved_workspace(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            check = (
                "import os, pathlib, sys\n"
                "workspace = pathlib.Path(os.environ['AGENT_EVAL_WORKSPACE'])\n"
                "sys.exit(0 if (workspace / 'working.txt').is_file() else 1)\n"
            )
            document = {
                "schema_version": 1, "id": "timeout-check",
                "task": {"request": "Create working.txt.",
                         "verifier": {"command": [sys.executable, "-c", check]}},
                "run": {"execution_target": "local", "repetitions": 1,
                        "agent_timeout_seconds": 30},
                "configurations": [
                    {"id": "standalone", "agent": {"kind": "test-agent", "model": "test"}}
                ],
            }
            scenario_path = root / "scenario.json"
            scenario_path.write_text(json.dumps(document), encoding="utf-8")

            def timed_out_agent(configuration, servers, workspace, trial_dir, prompt,
                                timeout_seconds, *, docker_access=False):
                (workspace / "working.txt").write_text("done\n", encoding="utf-8")
                return ({"status": "timeout", "elapsed_seconds": 30.0,
                         "usage": None, "trace": None, "final_answer": None,
                         "mcp_cleanup_error": "Docker daemon unavailable"}, [])

            output = root / "output"
            summary = run_scenario(
                load_scenario(scenario_path), output, adapters={"test-agent": timed_out_agent}
            )
            result_path = next((output / "trials").glob("*/result.json"))
            result = json.loads(result_path.read_text(encoding="utf-8"))
            self.assertEqual(result["agent"]["status"], "timeout")
            self.assertEqual(result["verifier"]["status"], "passed")
            self.assertEqual(result["status"], "timeout")
            self.assertEqual(result["agent"]["mcp_cleanup_error"], "Docker daemon unavailable")
            self.assertEqual(summary["passed"], 0)
            self.assertEqual(summary["timeouts"], 1)

    def test_timeout_retry_uses_fresh_workspace_and_completed_attempt_metrics(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            check = (
                "import os, pathlib, sys\n"
                "workspace = pathlib.Path(os.environ['AGENT_EVAL_WORKSPACE'])\n"
                "sys.exit(0 if (workspace / 'working.txt').is_file() else 1)\n"
            )
            document = {
                "schema_version": 1, "id": "retry-check",
                "task": {"request": "Create working.txt.",
                         "verifier": {"command": [sys.executable, "-c", check]}},
                "run": {"execution_target": "local", "repetitions": 1,
                        "agent_timeout_seconds": 30, "max_attempts": 3},
                "configurations": [
                    {"id": "standalone", "agent": {"kind": "test-agent", "model": "test"}}
                ],
            }
            scenario_path = root / "scenario.json"
            scenario_path.write_text(json.dumps(document), encoding="utf-8")
            calls = []

            def run_agent(configuration, servers, workspace, trial_dir, prompt,
                          timeout_seconds, *, docker_access=False):
                calls.append(workspace)
                if len(calls) == 2:
                    self.assertFalse((workspace / "timed-out-only.txt").exists())
                (workspace / "working.txt").write_text("done\n", encoding="utf-8")
                (trial_dir / "agent.jsonl").write_text("{}\n", encoding="utf-8")
                if len(calls) == 1:
                    (workspace / "timed-out-only.txt").write_text("old\n", encoding="utf-8")
                    return ({"status": "timeout", "elapsed_seconds": 30.0,
                             "usage": {"total_tokens": 999}, "trace": "agent.jsonl",
                             "final_answer": None}, [])
                return ({"status": "completed", "elapsed_seconds": 5.0,
                         "usage": {"total_tokens": 12}, "trace": "agent.jsonl",
                         "final_answer": None}, [])

            output = root / "output"
            summary = run_scenario(
                load_scenario(scenario_path), output, adapters={"test-agent": run_agent}
            )
            trial_dir = output / "trials" / "task+standalone+001"
            result = json.loads((trial_dir / "result.json").read_text(encoding="utf-8"))
            report = json.loads((output / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(len(calls), 2)
            self.assertNotEqual(calls[0], calls[1])
            self.assertEqual((summary["trials"], summary["passed"], summary["timeouts"]),
                             (1, 1, 1))
            self.assertEqual(len((output / "results.jsonl").read_text().splitlines()), 1)
            self.assertEqual((result["timeout_count"], result["final_attempt"]), (1, 2))
            self.assertEqual((result["agent"]["elapsed_seconds"],
                              result["agent"]["usage"]["total_tokens"]), (5.0, 12))
            first_attempt = json.loads(
                (trial_dir / "attempts" / "001" / "result.json").read_text()
            )
            self.assertEqual(first_attempt["agent"]["status"], "timeout")
            self.assertEqual(first_attempt["verifier"]["status"], "passed")
            self.assertEqual(report["metrics"]["agent_elapsed_seconds"]["mean"], 5.0)
            self.assertEqual(report["metrics"]["total_tokens"]["mean"], 12.0)
            self.assertEqual(report["timeouts"], 1)
            self.assertIn("attempts/002/agent.jsonl", report["trials"][0]["artifacts"]["trace"])

    def test_retry_stops_after_three_timeouts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            document = {
                "schema_version": 1, "id": "retry-limit",
                "task": {"request": "Answer.",
                         "verifier": {"command": [sys.executable, "-c", "pass"]}},
                "run": {"execution_target": "local", "repetitions": 1,
                        "agent_timeout_seconds": 30, "max_attempts": 3},
                "configurations": [
                    {"id": "standalone", "agent": {"kind": "test-agent", "model": "test"}}
                ],
            }
            scenario_path = root / "scenario.json"
            scenario_path.write_text(json.dumps(document), encoding="utf-8")
            calls = []

            def timed_out_agent(configuration, servers, workspace, trial_dir, prompt,
                                timeout_seconds, *, docker_access=False):
                calls.append(workspace)
                return ({"status": "timeout", "elapsed_seconds": 30.0,
                         "usage": None, "trace": None, "final_answer": None}, [])

            output = root / "output"
            summary = run_scenario(
                load_scenario(scenario_path), output,
                adapters={"test-agent": timed_out_agent},
            )
            result = json.loads((output / "trials" / "task+standalone+001" /
                                 "result.json").read_text(encoding="utf-8"))
            report = json.loads((output / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(len(calls), 3)
            self.assertEqual(len(set(calls)), 3)
            self.assertEqual((summary["trials"], summary["failed"], summary["timeouts"]),
                             (1, 1, 3))
            self.assertEqual(len((output / "results.jsonl").read_text().splitlines()), 1)
            self.assertEqual((result["status"], result["timeout_count"],
                              result["final_attempt"]), ("timeout", 3, 3))
            self.assertIsNone(report["metrics"]["agent_elapsed_seconds"]["mean"])
            self.assertIsNone(report["metrics"]["total_tokens"]["mean"])

    def test_patch_respects_gitignore_and_captures_other_new_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repository = root / "repository"
            repository.mkdir()
            subprocess.run(["git", "init", "-q", str(repository)], check=True)
            (repository / ".gitignore").write_text("ignored-output/\n", encoding="utf-8")
            (repository / "tracked.cpp").write_text("int old_value = 0;\n", encoding="utf-8")
            build = repository / "build-arm"
            build.mkdir()
            (build / "tracked.txt").write_text("old\n", encoding="utf-8")
            subprocess.run(["git", "add", ".gitignore", "tracked.cpp", "build-arm/tracked.txt"],
                           cwd=repository, check=True)
            subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
                            "commit", "-qm", "initial"], cwd=repository, check=True)
            baseline = subprocess.check_output(["git", "rev-parse", "HEAD"],
                                               cwd=repository, text=True).strip()
            (repository / "tracked.cpp").write_text("int old_value = 1;\n", encoding="utf-8")
            (build / "tracked.txt").write_text("new\n", encoding="utf-8")
            (repository / "new_feature.cpp").write_text("int new_value = 2;\n", encoding="utf-8")
            (build / "CMakeCache.txt").write_text("generated cache\n", encoding="utf-8")
            (build / "megahit_core").write_bytes(b"generated binary")
            other = repository / "other-output"
            other.mkdir()
            (other / "CMakeCache.txt").write_text("not excluded\n", encoding="utf-8")
            ignored = repository / "ignored-output"
            ignored.mkdir()
            (ignored / "CMakeCache.txt").write_text("ignored by Git\n", encoding="utf-8")

            patch_name = _patch(repository, baseline, root)
            patch_text = (root / patch_name).read_text(encoding="utf-8")

            self.assertIn("tracked.cpp", patch_text)
            self.assertIn("build-arm/tracked.txt", patch_text)
            self.assertIn("new_feature.cpp", patch_text)
            self.assertIn("other-output/CMakeCache.txt", patch_text)
            self.assertIn("build-arm/CMakeCache.txt", patch_text)
            self.assertIn("build-arm/megahit_core", patch_text)
            self.assertNotIn("ignored-output/CMakeCache.txt", patch_text)

    def test_non_codex_kind_selects_its_adapter(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            verify_script = (
                "import os, pathlib, sys\n"
                "workspace = pathlib.Path(os.environ['AGENT_EVAL_WORKSPACE'])\n"
                "sys.exit(0 if (workspace / 'agent-output.txt').is_file() else 1)\n"
            )
            document = {
                "schema_version": 1, "id": "other-agent",
                "task": {
                    "request": "Answer the question.",
                    "verifier": {"command": [sys.executable, "-c", verify_script]},
                },
                "run": {"execution_target": "local", "repetitions": 1,
                        "agent_timeout_seconds": 30, "docker_access": True},
                "configurations": [
                    {"id": "other", "agent": {"kind": "other-agent", "model": "test"}}
                ],
            }
            path = root / "scenario.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            calls = []

            def run_other(configuration, servers, workspace, trial_dir, prompt,
                          timeout_seconds, *, docker_access=False):
                calls.append((configuration["agent"]["kind"], servers, prompt,
                              timeout_seconds, docker_access))
                (workspace / "agent-output.txt").write_text("done", encoding="utf-8")
                return ({"status": "completed", "elapsed_seconds": 0.1, "usage": None,
                         "trace": None, "final_answer": None}, [])

            output = root / "output"
            progress = []
            summary = run_scenario(load_scenario(path), output,
                                   adapters={"other-agent": run_other},
                                   progress=progress.append)
            self.assertEqual((summary["trials"], summary["passed"]), (1, 1))
            self.assertTrue(any("[1/1] task+other+001: running other-agent" in message
                                for message in progress))
            self.assertTrue(any("[1/1] task+other+001: verifier passed" in message
                                for message in progress))
            self.assertEqual(calls, [("other-agent", [], "Answer the question.\n",
                                      30, True)])
            result = json.loads((output / "trials" / "task+other+001" /
                                 "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["skills"], [])

    def test_unsupported_agent_kind_fails_before_creating_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            document = {
                "schema_version": 1, "id": "unknown-agent",
                "task": {
                    "request": "Answer the question.",
                    "verifier": {"command": [sys.executable, "-c", "pass"]},
                },
                "run": {"execution_target": "local", "repetitions": 1,
                        "agent_timeout_seconds": 30},
                "configurations": [
                    {"id": "other", "agent": {"kind": "unknown-agent", "model": "test"}}
                ],
            }
            path = root / "scenario.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            output = root / "output"
            with self.assertRaisesRegex(RunnerError, "agent kind"):
                run_scenario(load_scenario(path), output)
            self.assertFalse(output.exists())

    def test_docker_access_resolves_an_explicit_unix_socket(self):
        with tempfile.TemporaryDirectory() as temporary, socket.socket(socket.AF_UNIX) as listener:
            path = Path(temporary) / "docker.sock"
            listener.bind(str(path))
            with patch.dict(os.environ, {"DOCKER_HOST": f"unix://{path}"}):
                self.assertEqual(_docker_socket(), path.resolve())

    def test_docker_stdio_mcp_receives_socket_without_exposing_it_to_other_servers(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fake_codex = root / "fake-codex"
            fake_codex.write_text(
                f"#!{sys.executable}\n"
                "import json, os, sys\nfrom pathlib import Path\n"
                "args = sys.argv[1:]\n"
                "configs = dict(args[i + 1].split('=', 1) for i, arg in enumerate(args[:-1]) "
                "if arg == '-c')\n"
                "capture = Path(args[args.index('-o') + 1]).with_name('capture.json')\n"
                "capture.write_text(json.dumps({'docker_host': os.environ.get('DOCKER_HOST'), "
                "'docker_context': os.environ.get('DOCKER_CONTEXT'), "
                "'env_vars': configs.get('mcp_servers.test.env_vars')}))\n"
                "sys.stdin.read()\n"
                "print(json.dumps({'type': 'turn.completed', 'usage': "
                "{'input_tokens': 1, 'output_tokens': 1}}))\n",
                encoding="utf-8",
            )
            fake_codex.chmod(0o755)
            socket_path = root / "docker.sock"
            config = {
                "agent": {"kind": "codex", "model": "test"},
                "environment": {"ARM_MCP_IMAGE": "test-image"},
            }
            with patch("agent_evals.codex_adapter._docker_socket", return_value=socket_path), \
                 patch.dict(os.environ, {"DOCKER_CONTEXT": "unavailable"}):
                for command in ("docker", "python3"):
                    with self.subTest(command=command):
                        trial = root / command
                        workspace = trial / "workspace"
                        workspace.mkdir(parents=True)
                        server = {"name": "test", "launch": [command, "serve"]}
                        result = run_codex(
                            config, [(server, root)], workspace, trial, "Test.", 10,
                            docker_access=True, executable=str(fake_codex),
                        )
                        self.assertEqual(result["status"], "completed")
                        capture = json.loads((trial / "capture.json").read_text(encoding="utf-8"))
                        self.assertEqual(capture["docker_host"], f"unix://{socket_path}")
                        self.assertIsNone(capture["docker_context"])
                        env_vars = json.loads(capture["env_vars"])
                        expected = ["ARM_MCP_IMAGE", "DOCKER_HOST"] if command == "docker" else ["ARM_MCP_IMAGE"]
                        self.assertEqual(env_vars, expected)

    def test_verifier_setup_error_is_not_a_task_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            trial = root / "trial"
            trial.mkdir()
            script = (
                "import json, os\n"
                "from pathlib import Path\n"
                "Path(os.environ['AGENT_EVAL_VERIFIER_RESULT']).write_text("
                "json.dumps({'success': False, 'stage': 'setup'}))\n"
                "raise SystemExit(2)\n"
            )
            scenario = Scenario(
                path=root / "scenario.json",
                document={"task": {"verifier": {"command": [sys.executable, "-c", script]}}},
                request="",
            )
            result = _verify(scenario, root, trial)
            self.assertEqual(result["status"], "error")
            self.assertEqual(result["result"]["stage"], "setup")

    def test_signal_terminated_verifier_is_unscored(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            trial = root / "trial"
            trial.mkdir()
            scenario = Scenario(
                path=root / "scenario.json",
                document={"task": {"verifier": {"command": [
                    sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGTERM)",
                ]}}},
                request="",
            )
            result = _verify(scenario, root, trial)
            self.assertEqual(result["status"], "error")
            self.assertEqual(result["exit_code"], -15)

    def test_interrupted_command_stops_process_group(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch("agent_evals.runner.subprocess.Popen") as popen, \
                 patch("agent_evals.runner._stop_process_group") as stop_group:
                process = popen.return_value
                process.wait.side_effect = KeyboardInterrupt
                process.pid = 12345
                with self.assertRaises(KeyboardInterrupt):
                    _command(["example"], root, root / "command.log")
                stop_group.assert_called_once_with(process)

    def test_completed_command_stops_background_child(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            heartbeat = root / "heartbeat.txt"
            pid_file = root / "child.pid"
            child = (
                "import sys, time\n"
                "while True:\n"
                "    with open(sys.argv[1], 'a') as output: output.write('x')\n"
                "    time.sleep(0.02)\n"
            )
            parent = (
                "import os, subprocess, sys, time\n"
                f"child = subprocess.Popen([sys.executable, '-c', {child!r}, sys.argv[1]])\n"
                "open(sys.argv[2], 'w').write(str(child.pid))\n"
                "while not os.path.exists(sys.argv[1]): time.sleep(0.01)\n"
            )
            try:
                self.assertEqual(_command([sys.executable, "-c", parent,
                                           str(heartbeat), str(pid_file)],
                                          root, root / "command.log"), 0)
                before = heartbeat.stat().st_size
                time.sleep(0.2)
                self.assertEqual(heartbeat.stat().st_size, before)
            finally:
                if pid_file.exists():
                    try:
                        os.kill(int(pid_file.read_text()), signal.SIGKILL)
                    except ProcessLookupError:
                        pass

    def test_stopping_process_group_escalates_after_grace_period(self):
        process = Mock(pid=12345)
        process.wait.side_effect = [subprocess.TimeoutExpired("example", 35), 0]
        with patch("agent_evals.runner.os.killpg") as killpg:
            _stop_process_group(process)
        self.assertEqual(killpg.call_args_list, [
            call(12345, signal.SIGTERM), call(12345, signal.SIGKILL),
        ])
        self.assertEqual(process.wait.call_args_list, [call(timeout=35), call()])

    def test_stopping_process_group_clears_surviving_children(self):
        process = Mock(pid=12345)
        process.wait.return_value = 0
        with patch("agent_evals.runner.os.killpg") as killpg:
            _stop_process_group(process)
        self.assertEqual(killpg.call_args_list, [
            call(12345, signal.SIGTERM), call(12345, signal.SIGKILL),
        ])

    def test_isolated_codex_config_keeps_builtin_provider(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = root / "original"
            isolated = root / "isolated"
            original.mkdir()
            isolated.mkdir()
            (original / "config.toml").write_text('model_provider = "openai"\n',
                                                   encoding="utf-8")
            _write_provider_config(original, isolated)
            with (isolated / "config.toml").open("rb") as file:
                config = tomllib.load(file)
            self.assertEqual(config, {"model_provider": "openai"})

    def test_server_snapshots_do_not_collide_for_hyphenated_ids(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "server"
            source.mkdir()
            (source / "marker.txt").write_text("source", encoding="utf-8")
            configurations = [
                {"id": "a-b", "agent": {"kind": "test-agent", "model": "test"},
                 "mcp_servers": [{"name": "c", "source": {"kind": "local", "path": str(source)},
                                  "launch": ["true"]}]},
                {"id": "a", "agent": {"kind": "test-agent", "model": "test"},
                 "mcp_servers": [{"name": "b-c", "source": {"kind": "local", "path": str(source)},
                                  "launch": ["true"]}]},
            ]
            document = {
                "schema_version": 1, "id": "distinct-sources",
                "task": {"request": "Answer.", "verifier": {"command": [sys.executable, "-c", "pass"]}},
                "run": {"execution_target": "local", "repetitions": 1,
                        "agent_timeout_seconds": 30},
                "configurations": configurations,
            }
            scenario_path = root / "scenario.json"
            scenario_path.write_text(json.dumps(document), encoding="utf-8")

            def run_agent(configuration, servers, workspace, trial_dir, prompt,
                          timeout_seconds, *, docker_access=False):
                return ({"status": "completed", "elapsed_seconds": 0.1,
                         "usage": None, "trace": None, "final_answer": None}, [])

            output = root / "output"
            run_scenario(load_scenario(scenario_path), output,
                         adapters={"test-agent": run_agent})
            self.assertTrue((output / "sources" / "server-a-b+c" / "marker.txt").is_file())
            self.assertTrue((output / "sources" / "server-a+b-c" / "marker.txt").is_file())

    def test_isolated_codex_config_keeps_provider_but_not_user_servers(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = root / "original"
            isolated = root / "isolated"
            original.mkdir()
            isolated.mkdir()
            (original / "config.toml").write_text(
                'model_provider = "proxy"\n'
                '[model_providers.proxy]\n'
                'name = "proxy"\n'
                'base_url = "https://example.invalid/api"\n'
                'wire_api = "responses"\n'
                'requires_openai_auth = true\n'
                '[mcp_servers.other]\n'
                'command = "false"\n'
                '[plugins."other@example"]\n'
                'enabled = true\n', encoding="utf-8",
            )
            _write_provider_config(original, isolated)
            with (isolated / "config.toml").open("rb") as file:
                config = tomllib.load(file)
            self.assertEqual(set(config), {"model_provider", "model_providers"})
            self.assertEqual(config["model_provider"], "proxy")
            self.assertEqual(config["model_providers"]["proxy"]["base_url"],
                             "https://example.invalid/api")

    def test_git_comparison_keeps_workspaces_and_artifacts_separate(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repository = root / "repository"
            repository.mkdir()
            subprocess.run(["git", "init", "-q", str(repository)], check=True)
            (repository / "README.md").write_text("original\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=repository, check=True)
            subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
                            "commit", "-qm", "initial"], cwd=repository, check=True)
            revision = subprocess.check_output(["git", "rev-parse", "HEAD"],
                                               cwd=repository, text=True).strip()

            server_source = root / "server"
            for name in ("example-skill", "second-skill"):
                skill = server_source / "bundled" / "skills" / name
                skill.mkdir(parents=True)
                (skill / "SKILL.md").write_text(
                    f"---\nname: {name}\ndescription: Test skill\n---\nDo work.\n",
                    encoding="utf-8",
                )
            unrelated = server_source / "agent-integrations" / "codex" / "arm-enablement"
            unrelated.mkdir(parents=True)
            (unrelated / "SKILL.md").write_text("Separate Codex integration skill.\n",
                                                  encoding="utf-8")

            scenario_dir = root / "scenario"
            scenario_dir.mkdir()
            (scenario_dir / "prompt.md").write_text("Use the selected skill.", encoding="utf-8")
            (scenario_dir / "verify.py").write_text(
                "import json, os\nfrom pathlib import Path\n"
                "workspace = Path(os.environ['AGENT_EVAL_WORKSPACE'])\n"
                "source = Path(os.environ['AGENT_EVAL_INPUT_SOURCE'])\n"
                "passed = (workspace / 'agent-output.txt').is_file() and (source / 'README.md').read_text() == 'original\\n'\n"
                "Path(os.environ['AGENT_EVAL_VERIFIER_RESULT']).write_text("
                "json.dumps({'success': passed, 'application_execution_seconds': 1.5}))\n"
                "raise SystemExit(0 if passed else 1)\n", encoding="utf-8",
            )
            document = {
                "schema_version": 1, "id": "local-smoke",
                "task": {"request": "Update the project.", "inputs": [{
                    "id": "repo", "kind": "git", "repository": str(repository),
                    "revision": revision,
                }], "verifier": {"command": [sys.executable, "verify.py"]}},
                "run": {"execution_target": "local", "repetitions": 1,
                        "agent_timeout_seconds": 30},
                "configurations": [
                    {"id": "standalone", "agent": {"kind": "codex", "model": "test",
                                                    "reasoning_effort": "medium"}},
                    {"id": "with-mcp", "agent": {"kind": "codex", "model": "test",
                                                  "reasoning_effort": "medium"},
                     "prompt": "prompt.md", "mcp_servers": [{
                         "name": "test-server", "source": {"kind": "local", "path": str(server_source)},
                         "skills_root": "bundled/skills",
                         "build": [sys.executable, "-c",
                                   "from pathlib import Path; Path('built.txt').write_text('built')"],
                         "launch": [sys.executable, "-c", "print('server')"],
                     }]},
                ],
            }
            path = scenario_dir / "scenario.json"
            path.write_text(json.dumps(document), encoding="utf-8")

            fake_codex = root / "fake-codex"
            fake_codex.write_text(
                f"#!{sys.executable}\n"
                "import json, os, sys\nfrom pathlib import Path\n"
                "if sys.argv[1:] == ['--version']:\n"
                "    print('codex-cli 0.test')\n"
                "    raise SystemExit(0)\n"
                "args = sys.argv[1:]\n"
                "workspace = Path(args[args.index('-C') + 1])\n"
                "answer = Path(args[args.index('-o') + 1])\n"
                "prompt = sys.stdin.read()\n"
                "assert '--ignore-user-config' not in args\n"
                "assert 'model_reasoning_effort=\"medium\"' in args\n"
                "with_mcp = 'Use the selected skill.' in prompt\n"
                "skills = Path(os.environ['HOME']) / '.agents/skills'\n"
                "for name in ('example-skill', 'second-skill'):\n"
                "    assert (skills / name / 'SKILL.md').is_file() == with_mcp\n"
                "assert not (skills / 'arm-enablement').exists()\n"
                "assert any(arg.startswith('mcp_servers.test-server.command=') "
                "for arg in args) == with_mcp\n"
                "assert not any('enabled_tools' in arg for arg in args)\n"
                "(workspace / 'agent-output.txt').write_text(prompt)\n"
                "(workspace / 'build-arm').mkdir()\n"
                "(workspace / 'build-arm/CMakeCache.txt').write_text('generated')\n"
                "answer.write_text('Finished.')\n"
                "print(json.dumps({'type': 'turn.completed', 'usage': "
                "{'input_tokens': 10, 'cached_input_tokens': 3, 'output_tokens': 4}}))\n",
                encoding="utf-8",
            )
            fake_codex.chmod(0o755)
            output = root / "output"
            summary = run_scenario(
                load_scenario(path), output,
                adapters={"codex": partial(run_codex_trial, executable=str(fake_codex))},
            )

            self.assertEqual((summary["trials"], summary["passed"]), (2, 2))
            standalone = output / "trials" / "repo+standalone+001"
            variant = output / "trials" / "repo+with-mcp+001"
            self.assertFalse((standalone / "profile" / ".agents" / "skills" /
                              "example-skill").exists())
            self.assertTrue((variant / "profile" / ".agents" / "skills" /
                             "example-skill" / "SKILL.md").is_file())
            self.assertTrue((variant / "profile" / ".agents" / "skills" /
                             "second-skill" / "SKILL.md").is_file())
            self.assertTrue((output / "sources" / "server-with-mcp+test-server" /
                             "built.txt").is_file())
            result = json.loads((variant / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["trial_id"], variant.name)
            self.assertEqual(result["agent"]["usage"]["total_tokens"], 14)
            self.assertNotIn("cli_version", result["agent"])
            self.assertEqual(result["skills"], ["example-skill", "second-skill"])
            self.assertEqual(result["verifier"]["result"]["application_execution_seconds"], 1.5)
            comparison = json.loads((output / "report.json").read_text(encoding="utf-8"))
            self.assertEqual((comparison["scored"], comparison["passing"]), (2, 2))
            sources = json.loads((output / "sources.json").read_text(encoding="utf-8"))
            self.assertEqual(sources["inputs"]["repo"]["commit"], revision)
            self.assertEqual(sources["mcp_servers"]["with-mcp"][0]["name"], "test-server")
            self.assertIsNone(sources["mcp_servers"]["with-mcp"][0]["image"])
            run_metadata = json.loads((output / "run.json").read_text(encoding="utf-8"))
            self.assertTrue(run_metadata["host"]["architecture"])
            self.assertEqual(run_metadata["agent_versions"], {"codex": ["codex-cli 0.test"]})
            patch = (variant / "changes.patch").read_text(encoding="utf-8")
            self.assertIn("agent-output.txt", patch)
            self.assertNotIn("example-skill", patch)
            self.assertIn("build-arm/CMakeCache.txt", patch)


if __name__ == "__main__":
    unittest.main()
