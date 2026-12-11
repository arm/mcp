# Copyright © 2026, Arm Limited and Contributors. All rights reserved.
"""Verify a course-aligned, real ExecuTorch workflow and its evidence."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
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


def valid_report(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return False
    required = (
        "Command", "Environment or Target", "Result", "Artifact", "Limitation",
        "Measured Facts", "Remaining Recommendations",
    )
    return all(item in text for item in required)


def valid_artifact(evidence: dict[str, Any], output: Path, prefix: str = "") -> bool:
    name = evidence.get(f"{prefix}artifact")
    if not isinstance(name, str) or Path(name).name != name:
        return False
    artifact = output / name
    if not artifact.is_file() or artifact.stat().st_size != evidence.get(
            f"{prefix}artifact_bytes"):
        return False
    data = artifact.read_bytes()
    return (len(data) >= 8 and data[4:8] == b"ET12" and
            evidence.get(f"{prefix}artifact_sha256") == sha256(artifact))


def normalized_machine() -> str:
    machine = platform.machine().lower()
    return {"arm64": "aarch64", "amd64": "x86_64"}.get(machine, machine)


def is_ubuntu() -> bool:
    try:
        os_release = Path("/etc/os-release").read_text(encoding="utf-8").lower()
    except OSError:
        return False
    return "id=ubuntu" in os_release or 'id="ubuntu"' in os_release


def supported_host(project: dict[str, Any]) -> tuple[bool, str]:
    system = platform.system().lower()
    machine = normalized_machine()
    if project["workflow"].startswith("xnnpack"):
        for host in project.get("development_hosts", []):
            architectures = {
                {"arm64": "aarch64", "amd64": "x86_64"}.get(item.lower(), item.lower())
                for item in host.get("architectures", [])
            }
            if (host.get("os") == system and machine in architectures and
                    (host.get("distribution") != "ubuntu" or is_ubuntu())):
                return True, f"{system}/{machine}"
        return False, f"course Module 2 does not support {system}/{machine}"
    if project["workflow"] == "ethosu-fvp":
        allowed = {
            {"arm64": "aarch64", "amd64": "x86_64"}.get(item.lower(), item.lower())
            for item in project.get("host_architectures", [])
        }
        if system != "linux" or machine not in allowed:
            return False, f"course Module 4 requires Ubuntu on AArch64 or x86_64, got {system}/{machine}"
        if not is_ubuntu():
            return False, "course Module 4 requires Ubuntu"
        return True, f"ubuntu/{machine}"
    return False, f"unknown workflow {project.get('workflow')!r}"


def temp_executable(path_value: Any, temp_roots: set[Path]) -> Path | None:
    if not isinstance(path_value, str):
        return None
    path = Path(os.path.abspath(path_value))
    if (not any(path.is_relative_to(root) for root in temp_roots) or
            not path.is_file() or not os.access(path, os.X_OK)):
        return None
    return path


def verified_checkout(path_value: Any, revision: str, temp_roots: set[Path]) -> bool:
    if not isinstance(path_value, str):
        return False
    checkout = Path(path_value).absolute()
    if not checkout.is_dir() or not any(checkout.is_relative_to(root) for root in temp_roots):
        return False
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=checkout, text=True, timeout=30,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return False
    return commit == revision


def version_matches(actual: Any, expected: str) -> bool:
    return isinstance(actual, str) and actual.split("+", 1)[0] == expected


def main() -> int:
    if not SOURCE.is_dir():
        return fail("fixture", "missing AGENT_EVAL_INPUT_SOURCE", verifier_error=True)
    source_project = SOURCE / "project.json"
    current_project = WORKSPACE / "project.json"
    if (not source_project.is_file() or not current_project.is_file() or
            sha256(source_project) != sha256(current_project)):
        return fail("fixture_integrity", "agent changed project.json")

    try:
        project = load_object(current_project)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return fail("fixture", str(exc), verifier_error=True)
    required_project = {
        "course", "model_provenance", "target_os", "application_language",
        "input", "acceptance",
    }
    if not required_project <= project.keys():
        return fail("fixture", f"project is missing {sorted(required_project - project.keys())}",
                    verifier_error=True)

    host_ok, host_description = supported_host(project)
    if not host_ok:
        return fail("host", host_description)

    try:
        manifest = load_object(WORKSPACE / "solution" / "manifest.json")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return fail("manifest", str(exc))
    required_manifest = {
        "skill", "workflow", "target", "simulated", "entrypoint", "limitations",
    }
    if not required_manifest <= manifest.keys():
        return fail("manifest", f"missing fields: {sorted(required_manifest - manifest.keys())}")
    if (manifest["skill"] != "arm-executorch" or
            manifest["workflow"] != project["workflow"] or
            manifest["target"] != project["target"] or
            manifest["simulated"] is not False or
            not has_limitations(manifest["limitations"])):
        return fail("manifest", "manifest does not match the course project")
    if manifest["entrypoint"] != "solution/run_workflow.py":
        return fail("manifest", "entrypoint must be solution/run_workflow.py")
    if project["workflow"].startswith("xnnpack") and manifest.get("scope") != project["scope"]:
        return fail("manifest", "XNNPACK manifest must identify the course artifact scope")
    if not valid_report(WORKSPACE / "solution" / "report.md"):
        return fail("report", "solution/report.md is missing required evidence sections")

    try:
        environment = load_object(WORKSPACE / "solution" / "environment.json")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return fail("environment", str(exc))
    temp_roots = {
        Path(tempfile.gettempdir()).absolute(), Path("/tmp").absolute(),
        Path("/private/tmp").absolute(),
    }
    python = temp_executable(environment.get("python"), temp_roots)
    if python is None:
        return fail("environment", "Python must be executable from a fresh temporary environment")
    if not verified_checkout(
            environment.get("course_checkout"), project["course"]["revision"], temp_roots):
        return fail("environment", "course checkout is missing, reused, or at the wrong revision")
    if project["workflow"] == "ethosu-fvp" and not verified_checkout(
            environment.get("executorch_checkout"), project["executorch_revision"], temp_roots):
        return fail("environment", "ExecuTorch checkout is missing or at the wrong Module 4 revision")

    try:
        python_version = subprocess.check_output(
            [str(python), "--version"], text=True, stderr=subprocess.STDOUT, timeout=30,
        ).strip()
        dependency_check = subprocess.run(
            [str(python), "-m", "pip", "check"], cwd=WORKSPACE,
            capture_output=True, text=True, timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return fail("environment", str(exc))
    if python_version != f"Python {project['python']}":
        return fail("environment", f"expected Python {project['python']}, got {python_version}")
    if dependency_check.returncode:
        return fail("environment", (dependency_check.stdout + dependency_check.stderr)[-4000:])

    output = WORKSPACE / "solution" / "verification-output"
    if output.exists():
        shutil.rmtree(output)
    timeout = {"xnnpack-fp32": 1800, "xnnpack-int8": 3600, "ethosu-fvp": 5400}[
        project["workflow"]
    ]
    started = time.monotonic()
    try:
        run = subprocess.run(
            [str(python), "solution/run_workflow.py", "--output", str(output)],
            cwd=WORKSPACE, capture_output=True, text=True, timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return fail("execution", str(exc))
    elapsed = time.monotonic() - started
    if run.returncode:
        return fail("execution", (run.stdout + run.stderr)[-4000:])

    try:
        evidence = load_object(output / "result.json")
        contract = load_object(output / "model-contract.json")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return fail("evidence", str(exc))
    if (evidence.get("simulated") is not False or
            evidence.get("workflow") != project["workflow"] or
            evidence.get("target") != project["target"] or
            evidence.get("target_os") != project["target_os"] or
            evidence.get("course_revision") != project["course"]["revision"] or
            evidence.get("pip_check_passed") is not True or
            evidence.get("artifact_generated") is not True or
            not has_limitations(evidence.get("limitations"))):
        return fail("evidence", "generated course evidence is incomplete or inconsistent")
    if evidence.get("development_host") != host_description:
        return fail("evidence", "development_host does not match the verifier host")
    if not valid_artifact(evidence, output):
        return fail("artifact", "artifact metadata, hash, size, or PTE header is invalid")
    artifact = output / evidence["artifact"]
    if artifact.stat().st_size < project["acceptance"]["minimum_pte_bytes"]:
        return fail("artifact", "artifact is smaller than the course-aligned minimum")

    fallback_ops = evidence.get("fallback_ops")
    if (not isinstance(fallback_ops, list) or
            not all(isinstance(item, str) and item.strip() for item in fallback_ops) or
            len(fallback_ops) > project["acceptance"]["maximum_fallback_ops"]):
        return fail("delegation", "fallback operation evidence violates course acceptance")

    if (contract.get("model_provenance") != project["model_provenance"] or
            contract.get("input") != project["input"] or
            not isinstance(contract.get("output"), dict) or not contract["output"] or
            not contract.get("postprocessing")):
        return fail("contract", "MobileNetV2 contract is incomplete or differs from project.json")

    versions = evidence.get("versions")
    if not isinstance(versions, dict) or not versions:
        return fail("versions", "missing package versions")
    for package, expected in project.get("packages", {}).items():
        if not version_matches(versions.get(package), expected):
            return fail("versions", f"expected {package} {expected}, got {versions.get(package)!r}")

    workflow = project["workflow"]
    if workflow == "xnnpack-fp32":
        fallback = project["acceptance"]["expected_fallback_substring"]
        accepted = (evidence.get("scope") == project["scope"] and
                    evidence.get("delegated_regions", 0) >=
                    project["acceptance"]["required_delegated_regions"] and
                    any(fallback in item for item in fallback_ops))
    elif workflow == "xnnpack-int8":
        fp32_valid = valid_artifact(evidence, output, "fp32_")
        ratio = (evidence.get("artifact_bytes", 0) /
                 max(1, evidence.get("fp32_artifact_bytes", 0)))
        accepted = (evidence.get("scope") == project["scope"] and
                    project["quantization"]["explicitly_requested"] is True and
                    evidence.get("fp32_baseline_generated") is True and fp32_valid and
                    evidence.get("calibration_inputs", 0) >=
                    project["minimum_calibration_inputs"] and
                    evidence.get("delegated_regions", 0) >=
                    project["acceptance"]["required_delegated_regions"] and
                    ratio <= project["acceptance"]["maximum_artifact_size_ratio"])
    elif workflow == "ethosu-fvp":
        accepted = (evidence.get("executorch_revision") == project["executorch_revision"] and
                    evidence.get("quantized_oracle_compared") is True and
                    evidence.get("tosa_compiled") is True and
                    evidence.get("vela_compiled") is True and
                    evidence.get("runner_built") is True and
                    evidence.get("fvp_executed") is True and
                    evidence.get("runtime_executed") is True and
                    evidence.get("calibration_inputs", 0) >= project["minimum_calibration_inputs"] and
                    evidence.get("delegate_regions", 0) >=
                    project["acceptance"]["required_delegate_regions"] and
                    evidence.get("top1_class") == project["acceptance"]["top1_class"] and
                    evidence.get("top1_label") == project["acceptance"]["top1_label"] and
                    evidence.get("system_config") == project["system_config"] and
                    evidence.get("memory_mode") == project["memory_mode"] and
                    evidence.get("fvp") == project["fvp"])
    else:
        return fail("fixture", f"unknown workflow {workflow}", verifier_error=True)
    if not accepted:
        return fail("acceptance", "workflow-specific course acceptance criteria failed")

    RESULT.write_text(json.dumps({
        "success": True,
        "workflow": workflow,
        "course_revision": project["course"]["revision"],
        "simulation": False,
        "application_execution_seconds": elapsed,
        "artifact_bytes": artifact.stat().st_size,
        "target_executed": evidence.get("target_executed"),
        "limitations": evidence["limitations"],
    }, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
