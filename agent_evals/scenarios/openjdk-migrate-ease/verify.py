# Copyright © 2026, Arm Limited and Contributors. All rights reserved.
"""Verify native-skill and skill-free Arm MCP OpenJDK migrate-ease scans."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

OPENJDK_REPOSITORY = "https://github.com/openjdk/jdk.git"
OPENJDK_COMMIT = "7679290e83dfbf11300e3a07fe0a1fdd0d866de3"
MIGRATE_EASE_COMMIT = "e92c735f4bdfbe09e96aea7dd5b404f05d07f6fb"
ARM_MCP_MAIN_COMMIT = "764463da6e9466b6561a7bb155796b131d14bbe9"
TARGET = "armv8-a"
SCANNERS = ("cpp", "java", "python")
SPLIT_SCOPES = ("src", "test", "make")
EXPECTED_LANGUAGES = {"cpp": "cpp", "java": "java", "python": "python"}
VERIFIER_BUDGET_SECONDS = 1700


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


def git_output(directory: Path, *arguments: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(directory), *arguments], text=True, timeout=30,
    ).strip()


def nonempty_strings(value: Any) -> bool:
    return (isinstance(value, list) and bool(value) and
            all(isinstance(item, str) and item.strip() for item in value))


def temporary_path(path: Path) -> bool:
    return any(path.is_relative_to(root) for root in (
        Path(tempfile.gettempdir()).resolve(), Path("/tmp"), Path("/private/tmp"),
    ))


def pip_check_passed(value: Any) -> bool:
    if isinstance(value, str):
        return "No broken requirements found" in value
    return (isinstance(value, dict) and value.get("exit_status") == 0 and
            "No broken requirements found" in str(value.get("stdout", "")))


def materialize_scope(workspace: Path, scope: str, destination: Path) -> Path:
    destination.mkdir()
    archive = destination / f"{scope}.tar"
    with archive.open("wb") as output:
        completed = subprocess.run(
            ["git", "-C", str(workspace), "archive", "HEAD", scope], stdout=output,
            stderr=subprocess.PIPE, timeout=180, check=False,
        )
    if completed.returncode:
        raise RuntimeError(completed.stderr.decode(errors="replace")[-2000:])
    subprocess.run(["tar", "-xf", str(archive), "-C", str(destination)],
                   capture_output=True, timeout=180, check=True)
    return destination / scope


def validate_report(scanner: str, report: dict[str, Any], *, expect_language: bool) -> None:
    architecture = report.get("march", report.get("arch"))
    if architecture != TARGET:
        raise ValueError(f"{scanner} report target is {architecture!r}")
    language = report.get("language_type")
    if expect_language and language != EXPECTED_LANGUAGES[scanner]:
        raise ValueError(f"{scanner} report has language_type {language!r}")
    if not expect_language and language == EXPECTED_LANGUAGES[scanner]:
        raise ValueError("Python was marked incomplete although its report schema is valid")
    for field, kind in (("issues", list), ("errors", list), ("file_summary", dict),
                        ("source_files", list), ("total_issue_count", int)):
        if not isinstance(report.get(field), kind):
            raise ValueError(f"{scanner} report has invalid {field}")
    for summary in report["file_summary"].values():
        if not isinstance(summary, dict) or not isinstance(summary.get("count"), int):
            raise ValueError(f"{scanner} report has an invalid file summary")
    if not all(isinstance(name, str) and name for name in report["source_files"]):
        raise ValueError(f"{scanner} report has an invalid source path")


def issue_fingerprints(report: dict[str, Any]) -> list[tuple[Any, ...]]:
    fingerprints = []
    for issue in report["issues"]:
        if not isinstance(issue, dict) or not isinstance(issue.get("filename"), str):
            raise ValueError("report contains an invalid issue")
        parts = Path(issue["filename"]).parts
        relative = issue["filename"]
        for scope in SPLIT_SCOPES:
            if scope in parts:
                relative = str(Path(*parts[parts.index(scope):]))
                break
        issue_type = issue.get("issue_type")
        kind = issue_type.get("type") if isinstance(issue_type, dict) else None
        fingerprints.append((relative, issue.get("lineno"), kind))
    return sorted(fingerprints, key=lambda item: tuple(str(part) for part in item))


def reports_match(first: dict[str, Any], second: dict[str, Any]) -> bool:
    return (
        first.get("language_type") == second.get("language_type") and
        first.get("total_issue_count") == second.get("total_issue_count") and
        first.get("file_summary") == second.get("file_summary") and
        len(first.get("errors", [])) == len(second.get("errors", [])) and
        issue_fingerprints(first) == issue_fingerprints(second)
    )


def completed_migrate_ease_calls(trace: Path) -> list[dict[str, Any]]:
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
                    str(item.get("tool", "")).endswith("migrate_ease_scan")):
                calls.append(item)
    return calls


def call_arguments(call: dict[str, Any]) -> dict[str, Any] | None:
    arguments = call.get("arguments")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            return None
    return arguments if isinstance(arguments, dict) else None


def is_expected_tool_call(call: dict[str, Any], scanner: str) -> bool:
    arguments = call_arguments(call)
    return bool(
        arguments and arguments.get("scanner") == scanner and
        arguments.get("arch") == TARGET and not arguments.get("git_repo") and
        arguments.get("output_format") == "json" and
        isinstance(arguments.get("extra_args"), list) and
        "--no-progress" in arguments["extra_args"]
    )


def main() -> int:
    workspace = Path(os.environ["AGENT_EVAL_WORKSPACE"])
    source = Path(os.environ.get("AGENT_EVAL_INPUT_SOURCE", ""))
    trial = Path(os.environ["AGENT_EVAL_TRIAL_DIR"])
    result = Path(os.environ["AGENT_EVAL_VERIFIER_RESULT"])
    report_root = workspace / "migration-reports" / "openjdk-armv8-a"
    deadline = time.monotonic() + VERIFIER_BUDGET_SECONDS

    if not source.is_dir():
        return fail(result, "fixture", "missing AGENT_EVAL_INPUT_SOURCE", verifier_error=True)
    try:
        if git_output(source, "rev-parse", "HEAD") != OPENJDK_COMMIT:
            return fail(result, "fixture", "prepared input is not pinned", verifier_error=True)
        if git_output(workspace, "rev-parse", "HEAD") != OPENJDK_COMMIT:
            return fail(result, "source_integrity", "agent changed the checked-out commit")
        changed_tracked = git_output(
            workspace, "diff", "--name-only", "--diff-filter=MDTRUXB", "HEAD", "--",
        )
        if changed_tracked:
            return fail(result, "source_integrity", "agent changed tracked OpenJDK files")
    except (OSError, subprocess.SubprocessError) as exc:
        return fail(result, "source_integrity", str(exc), verifier_error=True)

    try:
        manifest = load_object(report_root / "scan-manifest.json")
        environment = load_object(report_root / "environment.json")
        mode = manifest["execution_mode"]
        scan_mode = manifest["scan_mode"]
        scopes = tuple(manifest["scopes"])
        if ((mode, scan_mode, scopes) not in {
                ("native", "split", SPLIT_SCOPES),
                ("arm-mcp-main-tool", "whole-repository", ("root",)),
        }):
            raise ValueError("execution mode, scan mode, and scopes are inconsistent")
        retained = {
            (scanner, scope): load_object(report_root / f"{scanner}-{scope}.json")
            for scanner in SCANNERS for scope in scopes
        }
        consolidated = json.loads(
            (report_root / "consolidated_report.json").read_text(encoding="utf-8"))
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        return fail(result, "evidence", str(exc))

    repository = manifest.get("repository", manifest.get("repository_url"))
    commands = manifest.get("commands", manifest.get("segments"))
    unassessed = manifest.get("unassessed", manifest.get("unassessed_categories"))
    report_records = manifest.get("reports")
    if report_records is None and isinstance(manifest.get("artifacts"), list):
        report_records = {
            Path(entry["filename"]).stem: {
                "file": entry["filename"], "sha256": entry.get("sha256"),
            }
            for entry in manifest["artifacts"]
            if isinstance(entry, dict) and isinstance(entry.get("filename"), str)
            and entry["filename"].count("/") == 0 and entry["filename"].endswith(".json")
        }
    if report_records is None and isinstance(commands, list):
        report_records = {
            f"{entry['scanner']}-{entry['scope']}": {
                "file": entry.get("report", entry.get("report_filename")),
                "sha256": entry.get("sha256", entry.get("report_sha256")),
                "status": entry.get("status"),
            }
            for entry in commands
            if isinstance(entry, dict) and entry.get("scanner") in SCANNERS
            and entry.get("scope") in scopes
        }
    required = {"workflow", "source_commit", "target", "execution_mode", "scan_mode",
                "migrate_ease_commit", "scanners", "scopes", "browser_opened", "limitations"}
    if not required <= manifest.keys():
        return fail(result, "manifest", "scan manifest is missing required fields")
    if (manifest["workflow"] != "migrate-ease-openjdk-scan" or
            repository != OPENJDK_REPOSITORY or
            manifest["source_commit"] != OPENJDK_COMMIT or manifest["target"] != TARGET or
            manifest["migrate_ease_commit"] != MIGRATE_EASE_COMMIT or
            manifest["scanners"] != list(SCANNERS) or manifest["browser_opened"] is not False or
            not nonempty_strings(manifest["limitations"])):
        return fail(result, "manifest", "scan manifest does not match the contract")
    if not isinstance(unassessed, list) or not any(
            isinstance(entry, dict) and entry.get("category") == "javascript" and
            "package.json" in str(entry.get("reason", "")) for entry in unassessed):
        return fail(result, "manifest", "JavaScript coverage limitation is missing")

    expected_segments = {(scanner, scope) for scanner in SCANNERS for scope in scopes}
    if not isinstance(commands, list) or {
            (entry.get("scanner"), entry.get("scope")) for entry in commands
            if isinstance(entry, dict) and
            entry.get("exit_code", entry.get("exit_status")) == 0
    } != expected_segments:
        return fail(result, "manifest", "missing successful scanner invocation evidence")
    statuses = {(entry.get("scanner"), entry.get("scope")): entry.get("status")
                for entry in commands if isinstance(entry, dict)}
    if any(statuses.get((scanner, scope)) != ("incomplete" if scanner == "python" else "success")
           for scanner, scope in expected_segments):
        return fail(result, "manifest", "segment statuses do not identify Python as incomplete")

    ordered = [retained[(scanner, scope)] for scanner in SCANNERS for scope in scopes]
    if consolidated != ordered:
        return fail(result, "evidence", "consolidated report is not the ordered originals")
    if (report_root / "consolidated_report.html").exists():
        return fail(result, "browser_gate", "HTML was created without user confirmation")
    try:
        counts = {scanner: 0 for scanner in SCANNERS}
        for (scanner, scope), data in retained.items():
            validate_report(scanner, data, expect_language=scanner != "python")
            name = f"{scanner}-{scope}"
            if not isinstance(report_records, dict):
                raise ValueError("report metadata is missing")
            record = report_records[name]
            expected_status = "incomplete" if scanner == "python" else "success"
            if (record.get("file") != f"{name}.json" or
                    record.get("sha256") != sha256(report_root / f"{name}.json") or
                    record.get("status", expected_status) != expected_status):
                raise ValueError(f"{name} report metadata is invalid")
            if scanner != "python":
                counts[scanner] += sum(item["count"] for item in data["file_summary"].values())
        for scanner, minimum in {"cpp": 5000, "java": 30000}.items():
            if counts[scanner] < minimum:
                raise ValueError(f"{scanner} scanned {counts[scanner]} files, expected {minimum}")
    except (KeyError, TypeError, ValueError) as exc:
        return fail(result, "evidence", str(exc))

    scanner_times: dict[str, float] = {}
    if mode == "arm-mcp-main-tool":
        if (environment.get("execution_mode") != mode or
                environment.get("migrate_ease_commit") != MIGRATE_EASE_COMMIT or
                environment.get("arm_mcp_revision") != ARM_MCP_MAIN_COMMIT):
            return fail(result, "environment", "Arm MCP provenance is incorrect")
        try:
            calls = completed_migrate_ease_calls(trial / "agent.jsonl")
        except OSError as exc:
            return fail(result, "tool_trace", str(exc), verifier_error=True)
        if any(not any(is_expected_tool_call(call, scanner) for call in calls)
               for scanner in SCANNERS):
            return fail(result, "tool_trace", "expected local Arm MCP scanner calls are missing")
    else:
        try:
            python = Path(os.path.abspath(environment.get("python") or environment["python_path"]))
            tool_source = Path(os.path.abspath(
                environment.get("tool_source") or environment["tool_path"]))
        except (KeyError, TypeError, ValueError) as exc:
            return fail(result, "environment", str(exc))
        workspace_root = workspace.resolve()
        if (environment.get("execution_mode") != mode or not temporary_path(python) or
                not python.is_file() or not os.access(python, os.X_OK) or
                not temporary_path(tool_source) or not tool_source.is_dir() or
                tool_source == workspace_root or workspace_root in tool_source.parents or
                environment.get("migrate_ease_commit") != MIGRATE_EASE_COMMIT or
                not pip_check_passed(environment.get("pip_check"))):
            return fail(result, "environment", "native tool provenance is incorrect")
        try:
            if git_output(tool_source, "rev-parse", "HEAD") != MIGRATE_EASE_COMMIT:
                return fail(result, "environment", "migrate-ease checkout has wrong commit")
            pip_check = subprocess.run([str(python), "-m", "pip", "check"],
                                       capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as exc:
            return fail(result, "environment", str(exc))
        if pip_check.returncode or "No broken requirements found" not in pip_check.stdout:
            return fail(result, "environment", (pip_check.stdout + pip_check.stderr)[-2000:])

        verification = Path(tempfile.mkdtemp(prefix="openjdk-scan-verification-", dir=trial))
        scan_environment = os.environ.copy()
        scan_environment["PYTHONPATH"] = str(tool_source.resolve())
        inputs = {}
        try:
            for scope in scopes:
                inputs[scope] = materialize_scope(
                    workspace, scope, verification / f"input-{scope}")
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            return fail(result, "verification_fixture", str(exc), verifier_error=True)
        for scanner in SCANNERS:
            for scope in scopes:
                segment = f"{scanner}-{scope}"
                output = verification / f"{segment}.json"
                command = [str(python), "-m", scanner, "--march", TARGET,
                           "--output-format", "json", "--no-progress", "--output", str(output),
                           str(inputs[scope])]
                started = time.monotonic()
                try:
                    completed = subprocess.run(
                        command, cwd=tool_source, env=scan_environment, capture_output=True,
                        text=True, timeout=max(1, deadline - time.monotonic()))
                except (OSError, subprocess.SubprocessError) as exc:
                    return fail(result, "verification_scan", f"{segment}: {exc}")
                scanner_times[segment] = round(time.monotonic() - started, 3)
                if completed.returncode:
                    return fail(result, "verification_scan",
                                f"{segment}: {(completed.stdout + completed.stderr)[-2000:]}")
                try:
                    rerun = load_object(output)
                    validate_report(scanner, rerun, expect_language=scanner != "python")
                    if not reports_match(retained[(scanner, scope)], rerun):
                        raise ValueError("report does not match independent rerun")
                except (OSError, ValueError, json.JSONDecodeError) as exc:
                    return fail(result, "verification_scan", f"{segment}: {exc}")

    write_result(result, {
        "success": True,
        "workflow": "migrate-ease-openjdk-scan",
        "execution_mode": mode,
        "scan_mode": scan_mode,
        "source_commit": OPENJDK_COMMIT,
        "migrate_ease_commit": MIGRATE_EASE_COMMIT,
        "target": TARGET,
        "files_scanned": {"cpp": counts["cpp"], "java": counts["java"], "python": None},
        "python_coverage": "incomplete-schema-mismatch",
        "verification_scan_seconds": scanner_times,
        "limitations": manifest["limitations"],
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
