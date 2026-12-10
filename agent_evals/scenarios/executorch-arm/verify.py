# Copyright © 2026, Arm Limited and Contributors. All rights reserved.
"""Verify an agent-produced, real ExecuTorch workflow and its evidence."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any


WORKSPACE = Path(os.environ["AGENT_EVAL_WORKSPACE"])
SOURCE = Path(os.environ.get("AGENT_EVAL_INPUT_SOURCE", ""))
RESULT = Path(os.environ["AGENT_EVAL_VERIFIER_RESULT"])


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fail(stage: str, error: str, *, verifier_error: bool = False) -> int:
    RESULT.write_text(json.dumps({"success": False, "stage": stage, "error": error}) + "\n")
    return 2 if verifier_error else 1


def load_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain an object")
    return value


def has_limitations(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    return (isinstance(value, list) and bool(value) and
            all(isinstance(item, str) and item.strip() for item in value))


def main() -> int:
    if not SOURCE.is_dir():
        return fail("fixture", "missing AGENT_EVAL_INPUT_SOURCE", verifier_error=True)
    for relative in ("project.json",):
        source = SOURCE / relative
        current = WORKSPACE / relative
        if not source.is_file() or not current.is_file() or sha256(source) != sha256(current):
            return fail("fixture_integrity", f"agent changed {relative}")
    for source in sorted((SOURCE / "calibration").glob("*.json")):
        current = WORKSPACE / "calibration" / source.name
        if not current.is_file() or sha256(source) != sha256(current):
            return fail("fixture_integrity", f"agent changed calibration/{source.name}")

    try:
        project = load_object(WORKSPACE / "project.json")
        manifest = load_object(WORKSPACE / "solution" / "manifest.json")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return fail("manifest", str(exc))
    required = {"skill", "workflow", "target", "simulated", "entrypoint", "limitations"}
    if not required <= manifest.keys():
        return fail("manifest", f"missing fields: {sorted(required - manifest.keys())}")
    if (manifest["skill"] != "arm-executorch-cpu" or
            manifest["workflow"] != project["workflow"] or
            manifest["target"] != project["target"] or
            manifest["simulated"] is not False or
            not has_limitations(manifest["limitations"])):
        return fail("manifest", "manifest does not identify the skill, match the project, or include a limitation")
    if manifest["entrypoint"] != "solution/run_workflow.py":
        return fail("manifest", "entrypoint must be solution/run_workflow.py")

    try:
        environment = load_object(WORKSPACE / "solution" / "environment.json")
        # Keep the venv path itself: resolving it follows the usual ``python``
        # symlink to the base interpreter and incorrectly makes a temporary
        # virtual environment appear to live outside its temporary directory.
        python = Path(os.path.abspath(environment["python"]))
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        return fail("environment", str(exc))
    temp_roots = {
        Path(tempfile.gettempdir()).absolute(),
        Path("/tmp").absolute(),
        Path("/private/tmp").absolute(),
    }
    if (not any(python.is_relative_to(root) for root in temp_roots) or
            not python.is_file() or
            not os.access(python, os.X_OK)):
        return fail("environment", "Python must be executable from a fresh temporary environment")

    if project["workflow"].startswith("xnnpack") and platform.machine().lower() not in (
            "arm64", "aarch64"):
        return fail("host", f"XNNPACK scenario requires an Arm64 host, got {platform.machine()}")
    if project["workflow"] == "ethosu-fvp" and platform.system().lower() != "linux":
        return fail("host", f"Ethos-U scenario requires Linux, got {platform.system()}")

    output = WORKSPACE / "solution" / "verification-output"
    if output.exists():
        shutil.rmtree(output)
    started = time.monotonic()
    try:
        run = subprocess.run(
            [str(python), "solution/run_workflow.py", "--output", str(output)],
            cwd=WORKSPACE, capture_output=True, text=True, timeout=1700,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return fail("execution", str(exc))
    elapsed = time.monotonic() - started
    if run.returncode:
        return fail("execution", (run.stdout + run.stderr)[-4000:])

    try:
        evidence = load_object(output / "result.json")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return fail("evidence", str(exc))
    artifact_name = evidence.get("artifact")
    if not isinstance(artifact_name, str) or Path(artifact_name).name != artifact_name:
        return fail("evidence", "artifact must be a file name inside the output directory")
    artifact = output / artifact_name
    if (evidence.get("simulated") is not False or
            evidence.get("workflow") != project["workflow"] or
            evidence.get("target") != project["target"] or
            evidence.get("runtime_executed") is not True or
            not artifact.is_file() or
            artifact.stat().st_size < project["acceptance"]["minimum_pte_bytes"] or
            evidence.get("artifact_sha256") != sha256(artifact) or
            not has_limitations(evidence.get("limitations"))):
        return fail("evidence", "generated evidence is incomplete or inconsistent")
    artifact_data = artifact.read_bytes()
    if len(artifact_data) < 8 or artifact_data[4:8] != b"ET12":
        return fail("artifact", "artifact does not have the expected ExecuTorch PTE header")

    versions = evidence.get("versions")
    if not isinstance(versions, dict):
        return fail("versions", "missing package versions")
    for package, expected in project.get("packages", {}).items():
        if versions.get(package) != expected:
            return fail("versions", f"expected {package} {expected}, got {versions.get(package)!r}")

    workflow = project["workflow"]
    if workflow == "xnnpack-fp32":
        accepted = (evidence.get("delegated_regions", 0) >=
                    project["acceptance"]["required_delegated_regions"] and
                    evidence.get("max_abs_error", 1) <=
                    project["acceptance"]["max_abs_error"])
    elif workflow == "xnnpack-int8":
        accepted = (evidence.get("calibration_inputs", 0) >=
                    project["minimum_calibration_inputs"] and
                    evidence.get("delegated_regions", 0) >=
                    project["acceptance"]["required_delegated_regions"] and
                    evidence.get("max_abs_error", 1) <=
                    project["acceptance"]["max_abs_error"])
    elif workflow == "ethosu-fvp":
        accepted = (evidence.get("vela_compiled") is True and
                    evidence.get("runner_built") is True and
                    evidence.get("fvp_executed") is True and
                    evidence.get("delegate_regions", 0) >=
                    project["acceptance"]["required_delegate_regions"] and
                    evidence.get("top1_class") == project["acceptance"]["top1_class"] and
                    evidence.get("system_config") == project["system_config"] and
                    evidence.get("memory_mode") == project["memory_mode"])
    else:
        return fail("fixture", f"unknown workflow {workflow}", verifier_error=True)
    if not accepted:
        return fail("acceptance", "workflow-specific acceptance criteria failed")

    RESULT.write_text(json.dumps({
        "success": True,
        "workflow": workflow,
        "simulation": False,
        "application_execution_seconds": elapsed,
        "artifact_bytes": artifact.stat().st_size,
        "limitations": evidence["limitations"],
    }, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

