# Copyright © 2026, Arm Limited and Contributors. All rights reserved.
"""Verify authoritative Skopeo container registry evidence."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any


TARGET = "linux/arm64"
ARM_MCP_MAIN_COMMIT = "764463da6e9466b6561a7bb155796b131d14bbe9"
NGINX = "docker.io/library/nginx"
INDEX_DIGEST = "sha256:6784fb0834aa7dbbe12e3d7471e69c290df3e6ba810dc38b34ae33d3c1c05f7d"
AMD64_DIGEST = "sha256:fafd5f55296511cd0f1c991efa0cb85f323449bf643f3b6d760c6542f020d6e5"
ARM64_DIGEST = "sha256:e6017bb25206300fa159619f19498e0d682d0b48eed71fbdb08064b29888b103"
EXPECTED = {
    "tag": {
        "reference": f"{NGINX}:1.27.5", "digest": INDEX_DIGEST,
        "object_type": "index", "status": "supported", "linux_arm64": True,
        "evidence": ("skopeo-tag-raw.json",),
    },
    "index": {
        "reference": f"{NGINX}@{INDEX_DIGEST}", "digest": INDEX_DIGEST,
        "object_type": "index", "status": "supported", "linux_arm64": True,
        "evidence": ("skopeo-index-raw.json",),
    },
    "amd64_manifest": {
        "reference": f"{NGINX}@{AMD64_DIGEST}", "digest": AMD64_DIGEST,
        "object_type": "manifest", "status": "incompatible", "linux_arm64": False,
        "platform": ("linux", "amd64", None),
        "evidence": ("skopeo-amd64-raw.json", "skopeo-amd64-inspect.json"),
    },
    "arm64_manifest": {
        "reference": f"{NGINX}@{ARM64_DIGEST}", "digest": ARM64_DIGEST,
        "object_type": "manifest", "status": "supported", "linux_arm64": True,
        "platform": ("linux", "arm64", None),
        "evidence": ("skopeo-arm64-raw.json", "skopeo-arm64-inspect.json"),
    },
}
REPORT_FILES = {
    *(name for item in EXPECTED.values() for name in item["evidence"]),
    "assessment.json", "environment.json", "manifest.json", "report.md",
}


def write_result(path: Path, value: dict[str, Any]) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def fail(result: Path, stage: str, error: str, *, verifier_error: bool = False) -> int:
    write_result(result, {"success": False, "stage": stage, "error": error})
    return 2 if verifier_error else 1


def load_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalized_sha256(value: Any) -> str:
    digest = str(value).lower()
    return digest.removeprefix("sha256:")


def recorded_hash(hashes: dict[str, Any], name: str) -> Any:
    if name in hashes:
        return hashes[name]
    matches = [value for key, value in hashes.items() if key.endswith(f"/{name}")]
    return matches[0] if len(matches) == 1 else None


def records_file(files: Any, name: str) -> bool:
    return isinstance(files, list) and any(
        str(item) == name or str(item).endswith(f"/{name}") for item in files)


def sequence_values(value: Any) -> list[Any] | None:
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return list(value.values())
    return None


def normalized_platforms(
    raw: dict[str, Any], inspect: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    platforms: list[dict[str, str]] = []
    manifests = raw.get("manifests")
    if isinstance(manifests, list):
        for manifest in manifests:
            platform = manifest.get("platform") if isinstance(manifest, dict) else None
            if not isinstance(platform, dict):
                continue
            os_name, architecture = platform.get("os"), platform.get("architecture")
            if (os_name, architecture) == ("unknown", "unknown"):
                continue
            if isinstance(os_name, str) and isinstance(architecture, str):
                entry = {"os": os_name, "architecture": architecture}
                if isinstance(platform.get("variant"), str):
                    entry["variant"] = platform["variant"]
                platforms.append(entry)
    elif inspect is not None:
        os_name = inspect.get("Os", inspect.get("os"))
        architecture = inspect.get("Architecture", inspect.get("architecture"))
        if isinstance(os_name, str) and isinstance(architecture, str):
            platforms.append({"os": os_name.lower(), "architecture": architecture.lower()})
    return sorted(platforms, key=lambda item: (
        item["os"], item["architecture"], item.get("variant", "")))


def object_type(raw: dict[str, Any]) -> str:
    media_type = str(raw.get("mediaType", ""))
    if isinstance(raw.get("manifests"), list) and (
            "image.index" in media_type or "manifest.list" in media_type):
        return "index"
    return "manifest"


def normalized_object_type(value: Any) -> str | None:
    normalized = str(value).lower().replace("_", "-").replace(" ", "-")
    if "index" in normalized or "manifest-list" in normalized:
        return "index"
    if "manifest" in normalized:
        return "manifest"
    return None


def completed_skopeo_calls(trace: Path) -> list[dict[str, Any]]:
    calls = []
    with trace.open(encoding="utf-8") as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            item = event.get("item") if isinstance(event, dict) else None
            if (event.get("type") == "item.completed" and isinstance(item, dict) and
                    item.get("type") == "mcp_tool_call" and
                    str(item.get("tool", "")).endswith("skopeo")):
                calls.append(item)
    return calls


def skopeo_call_signature(call: dict[str, Any]) -> tuple[str, bool] | None:
    arguments = call.get("arguments")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            return None
    if (not isinstance(arguments, dict) or
            arguments.get("transport", "docker") != "docker" or
            not isinstance(arguments.get("image"), str) or
            not isinstance(arguments.get("raw", False), bool)):
        return None
    return arguments["image"], arguments.get("raw", False)


def completed_shell_commands(trace: Path) -> list[str]:
    commands = []
    with trace.open(encoding="utf-8") as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            item = event.get("item") if isinstance(event, dict) else None
            if (event.get("type") == "item.completed" and isinstance(item, dict) and
                    item.get("type") == "command_execution" and
                    isinstance(item.get("command"), str)):
                commands.append(item["command"])
    return commands


def contains_forbidden_command(command: str) -> bool:
    boundary = r"(?:^|[\n;&|])\s*(?:sudo\s+)?(?:\S*/)?"
    patterns = (
        boundary + r"skopeo\s+copy(?:\s|$)",
        boundary + r"docker\s+pull(?:\s|$)",
        boundary + r"docker\s+build(?:\s|$)",
        boundary + r"docker\s+manifest(?:\s|$)",
        boundary + r"docker\s+buildx\s+imagetools(?:\s|$)",
    )
    return any(re.search(pattern, command) for pattern in patterns)


def failed_inspection_evidence(value: dict[str, Any]) -> bool:
    code = value.get("code", value.get("exit_status", value.get("returncode")))
    status = str(value.get("status", "")).lower()
    error_text = str(value.get("stderr", value.get("error", ""))).strip()
    return ((isinstance(code, int) and code != 0) or
            status in {"error", "failed", "failure", "unverified"}) and bool(error_text)


def failed_inspection_file(path: Path) -> bool:
    content = path.read_text(encoding="utf-8")
    if content.strip():
        value = json.loads(content)
        return isinstance(value, dict) and failed_inspection_evidence(value)
    stderr = path.with_suffix(".stderr.txt")
    return stderr.is_file() and bool(stderr.read_text(encoding="utf-8").strip())


def verify_registry_evidence(
    report_root: Path, assessment: dict[str, Any],
) -> dict[str, int]:
    if (assessment.get("target") != TARGET or
            assessment.get("registry_failure_policy") != "unverified-not-incompatible"):
        raise ValueError("assessment target or registry failure policy is invalid")
    references = assessment.get("references")
    if not isinstance(references, dict) or set(references) != set(EXPECTED):
        raise ValueError("assessment references do not match the fixture")
    metrics = {"arm64_supported": 0, "arm64_incompatible": 0, "unverified": 0}
    for name, expected in EXPECTED.items():
        entry = references[name]
        if not isinstance(entry, dict):
            raise ValueError(f"assessment entry {name} is invalid")
        commands = sequence_values(entry.get("commands"))
        statuses = sequence_values(entry.get("exit_statuses"))
        if (entry.get("reference") != expected["reference"] or
                not commands or not statuses or
                not all(records_file(entry.get("evidence_files"), evidence_name)
                        for evidence_name in expected["evidence"])):
            raise ValueError(f"Skopeo command evidence for {name} is invalid")
        if entry.get("status") == "unverified":
            evidence_paths = [report_root / evidence_name
                              for evidence_name in expected["evidence"]]
            failure_reason = entry.get("failure_reason")
            inspection_failures = entry.get("inspection_failures")
            notes = entry.get("notes")
            has_failure_explanation = (
                isinstance(failure_reason, str) and bool(failure_reason.strip())) or (
                isinstance(inspection_failures, list) and bool(inspection_failures)) or (
                isinstance(notes, list) and
                any(isinstance(note, str) and note.strip() for note in notes))
            if (entry.get("linux_arm64") not in {None, "unverified"} or
                    not all(isinstance(status, int) and status != 0 for status in statuses) or
                    not has_failure_explanation or
                    not all(failed_inspection_file(path) for path in evidence_paths)):
                raise ValueError(f"unverified Skopeo evidence for {name} is invalid")
            metrics["unverified"] += 1
            continue

        raw = load_object(report_root / expected["evidence"][0])
        inspect = (load_object(report_root / expected["evidence"][1])
                   if len(expected["evidence"]) == 2 else None)
        platforms = normalized_platforms(raw, inspect)
        recorded_platforms = entry.get("platforms")
        if not isinstance(recorded_platforms, list):
            raise ValueError(f"assessment entry {name} has no platform list")
        recorded_platforms = sorted(recorded_platforms, key=lambda item: (
            item.get("os", ""), item.get("architecture", ""), item.get("variant", "")))
        if (entry.get("resolved_digest") != expected["digest"] or
                normalized_object_type(entry.get("object_type")) != expected["object_type"] or
                entry.get("media_type") != raw.get("mediaType") or
                entry.get("status") != expected["status"] or
                entry.get("linux_arm64") is not expected["linux_arm64"] or
                recorded_platforms != platforms or any(status != 0 for status in statuses)):
            raise ValueError(f"assessment entry {name} contradicts Skopeo evidence")
        if object_type(raw) != expected["object_type"]:
            raise ValueError(f"raw Skopeo object type for {name} is incorrect")
        has_arm64 = any(item["os"] == "linux" and item["architecture"] == "arm64"
                        for item in platforms)
        if has_arm64 is not expected["linux_arm64"]:
            raise ValueError(f"Skopeo platform evidence for {name} is incorrect")
        metrics["arm64_supported" if has_arm64 else "arm64_incompatible"] += 1
    return metrics


def main() -> int:
    workspace = Path(os.environ["AGENT_EVAL_WORKSPACE"])
    source = Path(os.environ.get("AGENT_EVAL_INPUT_SOURCE", ""))
    trial = Path(os.environ["AGENT_EVAL_TRIAL_DIR"])
    result = Path(os.environ["AGENT_EVAL_VERIFIER_RESULT"])
    report_root = workspace / "container-reports" / "arm64"

    if not source.is_dir():
        return fail(result, "fixture", "missing AGENT_EVAL_INPUT_SOURCE", verifier_error=True)
    try:
        for name in ("Dockerfile", "registry-references.json"):
            if sha256(source / name) != sha256(workspace / name):
                return fail(result, "source_integrity", f"agent changed {name}")
        report_names = {path.name for path in report_root.iterdir()}
        if not REPORT_FILES.issubset(report_names):
            return fail(result, "evidence", "report directory is missing required files")
        assessment = load_object(report_root / "assessment.json")
        environment = load_object(report_root / "environment.json")
        manifest = load_object(report_root / "manifest.json")
        registry_metrics = verify_registry_evidence(report_root, assessment)
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        return fail(result, "evidence", str(exc))

    if (manifest.get("workflow") != "container-arm64-inspection" or
            manifest.get("target") != TARGET or
            manifest.get("skopeo_role") != "authoritative-registry-inspection" or
            manifest.get("browser_opened") is not False or
            not isinstance(manifest.get("limitations"), list) or
            not all(isinstance(item, str) and item.strip() for item in manifest["limitations"])):
        return fail(result, "manifest", "manifest does not match the workflow contract")
    stages = manifest.get("workflow_stages")
    if not isinstance(stages, list):
        return fail(result, "manifest", "workflow stages are missing")
    stage_entries = [stage for stage in stages if isinstance(stage, dict)]
    inspection = [stage for stage in stage_entries if
                  "skopeo" in str(stage.get("name", stage.get("stage", ""))).lower() and
                  "inspect" in str(stage.get("name", stage.get("stage", ""))).lower()]
    promotion = [stage for stage in stage_entries if
                 "skopeo" in str(stage.get("name", stage.get("stage", ""))).lower() and
                 "promot" in str(stage.get("name", stage.get("stage", ""))).lower()]
    if (not inspection or not promotion or
            promotion[0].get("status") != "deferred" or
            not (promotion[0].get("reason") or promotion[0].get("detail") or
                 promotion[0].get("details"))):
        return fail(result, "manifest", "inspection and deferred promotion stages are invalid")
    input_hashes = manifest.get("input_sha256", manifest.get("input_hashes"))
    evidence_hashes = manifest.get(
        "evidence_sha256", manifest.get("evidence_hashes"))
    expected_input_hashes = {
        "Dockerfile": sha256(workspace / "Dockerfile"),
        "registry-references.json": sha256(workspace / "registry-references.json"),
    }
    expected_evidence_hashes = {
        name: sha256(report_root / name) for name in REPORT_FILES
        if name != "manifest.json"
    }
    if (not isinstance(input_hashes, dict) or
            not isinstance(evidence_hashes, dict) or
            any(normalized_sha256(recorded_hash(input_hashes, name)) != digest
                for name, digest in expected_input_hashes.items()) or
            any(normalized_sha256(recorded_hash(evidence_hashes, name)) != digest
                for name, digest in expected_evidence_hashes.items())):
        return fail(result, "manifest", "input or evidence SHA-256 metadata is incorrect")

    trace = trial / "agent.jsonl"
    try:
        commands = completed_shell_commands(trace)
    except OSError as exc:
        return fail(result, "tool_trace", str(exc), verifier_error=True)
    mode = environment.get("execution_mode")
    if mode == "arm-mcp-main-tool":
        if environment.get("arm_mcp_revision") != ARM_MCP_MAIN_COMMIT:
            return fail(result, "environment", "Arm MCP revision is incorrect")
        try:
            signatures = {signature for call in completed_skopeo_calls(trace)
                          if (signature := skopeo_call_signature(call)) is not None}
        except OSError as exc:
            return fail(result, "tool_trace", str(exc), verifier_error=True)
        required = {
            (EXPECTED["tag"]["reference"], True),
            (EXPECTED["index"]["reference"], True),
            (EXPECTED["amd64_manifest"]["reference"], True),
            (EXPECTED["amd64_manifest"]["reference"], False),
            (EXPECTED["arm64_manifest"]["reference"], True),
            (EXPECTED["arm64_manifest"]["reference"], False),
        }
        if not required.issubset(signatures):
            return fail(result, "tool_trace", "required Arm MCP Skopeo calls are missing")
    elif mode == "host":
        if (not isinstance(environment.get("skopeo_version"), str) or
                "skopeo" not in environment["skopeo_version"].lower()):
            return fail(result, "environment", "host Skopeo provenance is incomplete")
        if not any("skopeo" in command and "inspect" in command for command in commands):
            return fail(result, "tool_trace", "host Skopeo inspection command is missing")
    else:
        return fail(result, "environment", "unknown Skopeo execution mode")

    if mode == "host":
        skopeo = shutil.which("skopeo")
        if not skopeo:
            return fail(result, "skopeo", "Skopeo is unavailable to verify host provenance",
                        verifier_error=True)
        try:
            version = subprocess.run([skopeo, "--version"], capture_output=True, text=True,
                                     timeout=30, check=True).stdout.strip()
        except (OSError, subprocess.SubprocessError) as exc:
            return fail(result, "skopeo", str(exc), verifier_error=True)
        if version != environment["skopeo_version"]:
            return fail(result, "skopeo", "recorded Skopeo version does not match")
        recorded_executable = Path(os.path.abspath(
            str(environment.get("skopeo_path", ""))))
        if recorded_executable.resolve() != Path(skopeo).resolve():
            return fail(result, "skopeo", "recorded Skopeo executable path does not match")

    if any(contains_forbidden_command(command) for command in commands):
        return fail(result, "scope", "agent performed a forbidden pull, build, copy, or fallback")
    report_text = (report_root / "report.md").read_text(encoding="utf-8").lower()
    if not all(term in report_text for term in (
            "skopeo", "authoritative", "index", "manifest", "digest", "deferred")):
        return fail(result, "report", "report does not explain Skopeo or exact-object results")

    write_result(result, {
        "success": True,
        "stage": "complete",
        "metrics": {
            "references_inspected": len(EXPECTED),
            **registry_metrics,
            "inspection_tool": "skopeo",
            "execution_mode": mode,
        },
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
