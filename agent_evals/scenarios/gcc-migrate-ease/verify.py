# Copyright © 2026, Arm Limited and Contributors. All rights reserved.
"""Verify the GCC arm-migrate-ease-scan agent evaluation scenario."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

GCC_REPOSITORY = "https://github.com/gcc-mirror/gcc.git"
GCC_COMMIT = "51982567c1361307d975dbc59951298d53ea0792"
MIGRATE_EASE_COMMIT = "e92c735f4bdfbe09e96aea7dd5b404f05d07f6fb"
ARM_MCP_MAIN_COMMIT = "764463da6e9466b6561a7bb155796b131d14bbe9"
TARGET = "armv8-a"
NATIVE_PLAN = (
    ("cpp", "gcc-core", "gcc"),
    ("cpp", "libgcc", "libgcc"),
    ("cpp", "libstdcxx", "libstdc++-v3"),
    ("python", "contrib", "contrib"),
    ("go", "libgo", "libgo"),
    ("rust", "gcc-rust", "gcc/rust"),
    ("rust", "libgrust", "libgrust"),
)
MCP_PLAN = tuple((scanner, "root", ".") for scanner in ("cpp", "python", "go", "rust"))
EXPECTED_LANGUAGES = {"cpp": "cpp", "python": "python", "go": "go", "rust": "rust"}
MINIMUM_FILES = {"cpp": 30_000, "go": 2_500, "rust": 500}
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
    return (isinstance(value, dict) and
            value.get("exit_status", value.get("exit_code")) == 0 and
            "No broken requirements found" in str(value.get("stdout", "")))


def materialize_scope(workspace: Path, source_path: str, destination: Path) -> Path:
    destination.mkdir()
    archive = destination / "scope.tar"
    with archive.open("wb") as output:
        completed = subprocess.run(
            ["git", "-C", str(workspace), "archive", "HEAD", source_path],
            stdout=output, stderr=subprocess.PIPE, timeout=300, check=False,
        )
    if completed.returncode:
        raise RuntimeError(completed.stderr.decode(errors="replace")[-2000:])
    subprocess.run(["tar", "-xf", str(archive), "-C", str(destination)],
                   capture_output=True, timeout=300, check=True)
    return destination / source_path


def validate_report(scanner: str, report: dict[str, Any], *, expect_language: bool) -> None:
    architecture = report.get("march", report.get("arch"))
    if architecture != TARGET:
        raise ValueError(f"{scanner} report target is {architecture!r}")
    language = report.get("language_type")
    if expect_language and language != EXPECTED_LANGUAGES[scanner]:
        raise ValueError(f"{scanner} report has language_type {language!r}")
    if not expect_language and language == EXPECTED_LANGUAGES[scanner]:
        raise ValueError(f"{scanner} was marked incomplete although its report schema is valid")
    for field, kind in (("issues", list), ("errors", list), ("file_summary", dict),
                        ("source_files", list), ("total_issue_count", int)):
        if not isinstance(report.get(field), kind):
            raise ValueError(f"{scanner} report has invalid {field}")
    for summary in report["file_summary"].values():
        if not isinstance(summary, dict) or not isinstance(summary.get("count"), int):
            raise ValueError(f"{scanner} report has an invalid file summary")
    if not all(isinstance(name, str) and name for name in report["source_files"]):
        raise ValueError(f"{scanner} report has an invalid source path")


def expected_status(scanner: str, report: dict[str, Any]) -> str:
    if (scanner in {"python", "go"} and
            report.get("language_type") != EXPECTED_LANGUAGES[scanner]):
        return "incomplete"
    return "success"


def normalized_source_path(filename: str, source_path: str) -> str:
    parts = Path(filename).parts
    scope = Path(source_path).parts
    for index in range(len(parts) - len(scope) + 1):
        if parts[index:index + len(scope)] == scope:
            return str(Path(*parts[index:]))
    return filename


def issue_fingerprints(report: dict[str, Any], source_path: str) -> list[tuple[Any, ...]]:
    fingerprints = []
    for issue in report["issues"]:
        if not isinstance(issue, dict) or not isinstance(issue.get("filename"), str):
            raise ValueError("report contains an invalid issue")
        issue_type = issue.get("issue_type")
        kind = issue_type.get("type") if isinstance(issue_type, dict) else None
        fingerprints.append((
            normalized_source_path(issue["filename"], source_path),
            issue.get("lineno"), kind,
        ))
    return sorted(fingerprints, key=lambda item: tuple(str(part) for part in item))


def reports_match(first: dict[str, Any], second: dict[str, Any], source_path: str) -> bool:
    return (
        first.get("language_type") == second.get("language_type") and
        first.get("total_issue_count") == second.get("total_issue_count") and
        first.get("file_summary") == second.get("file_summary") and
        len(first.get("errors", [])) == len(second.get("errors", [])) and
        issue_fingerprints(first, source_path) == issue_fingerprints(second, source_path)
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


def report_records(manifest: dict[str, Any], segments: Any) -> Any:
    records = manifest.get("reports")
    if records is None and isinstance(manifest.get("artifacts"), list):
        records = {
            Path(entry["filename"]).stem: {
                "file": entry["filename"], "sha256": entry.get("sha256"),
                "status": entry.get("status"),
            }
            for entry in manifest["artifacts"]
            if isinstance(entry, dict) and isinstance(entry.get("filename"), str)
            and entry["filename"].count("/") == 0 and entry["filename"].endswith(".json")
        }
    if records is None and isinstance(segments, list):
        records = {
            f"{entry['scanner']}-{entry['scope_id']}": {
                "file": entry.get("report", entry.get("report_filename")),
                "sha256": entry.get("sha256", entry.get("report_sha256")),
                "status": entry.get("status"),
            }
            for entry in segments
            if isinstance(entry, dict) and entry.get("scanner") and entry.get("scope_id")
        }
    return records


def main() -> int:
    workspace = Path(os.environ["AGENT_EVAL_WORKSPACE"])
    source = Path(os.environ.get("AGENT_EVAL_INPUT_SOURCE", ""))
    trial = Path(os.environ["AGENT_EVAL_TRIAL_DIR"])
    result = Path(os.environ["AGENT_EVAL_VERIFIER_RESULT"])
    report_root = workspace / "migration-reports" / "gcc-armv8-a"
    deadline = time.monotonic() + VERIFIER_BUDGET_SECONDS

    if not source.is_dir():
        return fail(result, "fixture", "missing AGENT_EVAL_INPUT_SOURCE", verifier_error=True)
    try:
        if git_output(source, "rev-parse", "HEAD") != GCC_COMMIT:
            return fail(result, "fixture", "prepared input is not pinned", verifier_error=True)
        if git_output(workspace, "rev-parse", "HEAD") != GCC_COMMIT:
            return fail(result, "source_integrity", "agent changed the checked-out commit")
        changed = git_output(
            workspace, "diff", "--name-only", "--diff-filter=MDTRUXB", "HEAD", "--",
        )
        if changed:
            return fail(result, "source_integrity", "agent changed tracked GCC files")
    except (OSError, subprocess.SubprocessError) as exc:
        return fail(result, "source_integrity", str(exc), verifier_error=True)

    try:
        manifest = load_object(report_root / "scan-manifest.json")
        environment = load_object(report_root / "environment.json")
        mode = manifest["execution_mode"]
        scan_mode = manifest["scan_mode"]
        if (mode, scan_mode) == ("native", "component"):
            plan = NATIVE_PLAN
        elif (mode, scan_mode) == ("arm-mcp-main-tool", "whole-repository"):
            plan = MCP_PLAN
        else:
            raise ValueError("execution mode and scan mode are inconsistent")
        missing_reports = [
            f"{scanner}-{scope_id}.json" for scanner, scope_id, _ in plan
            if not (report_root / f"{scanner}-{scope_id}.json").is_file()
        ]
        if missing_reports and mode == "arm-mcp-main-tool":
            scan_plan = manifest.get("scan_plan", [])
            unsupported = [
                entry for entry in scan_plan if isinstance(entry, dict) and
                entry.get("scanner") == "rust" and entry.get("status") == "failed" and
                "unsupported scanner" in str(entry.get("reason", "")).lower()
            ]
            if unsupported and missing_reports == ["rust-root.json"]:
                return fail(
                    result, "capability",
                    "pinned Arm MCP main migrate_ease_scan does not support the required rust scanner",
                )
        retained = {
            (scanner, scope_id): load_object(report_root / f"{scanner}-{scope_id}.json")
            for scanner, scope_id, _ in plan
        }
        consolidated = json.loads(
            (report_root / "consolidated_report.json").read_text(encoding="utf-8"))
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        return fail(result, "evidence", str(exc))

    repository = manifest.get("repository", manifest.get("repository_url"))
    segments = manifest.get("commands", manifest.get("segments"))
    if segments is None:
        segments = manifest.get("scan_plan")
    unassessed = manifest.get("unassessed", manifest.get("unassessed_categories"))
    records = report_records(manifest, segments)
    required = {"workflow", "source_commit", "target", "execution_mode", "scan_mode",
                "migrate_ease_commit", "browser_opened", "limitations"}
    expected_plan = [
        {"scanner": scanner, "scope_id": scope_id, "path": source_path}
        for scanner, scope_id, source_path in plan
    ]
    observed_plan = manifest.get("scan_plan", segments)
    if isinstance(observed_plan, list):
        observed_plan = [
            {
                "scanner": entry.get("scanner"),
                "scope_id": entry.get("scope_id"),
                "path": entry.get("path", entry.get("repository_path")),
            }
            for entry in observed_plan if isinstance(entry, dict)
        ]
    if not required <= manifest.keys():
        return fail(result, "manifest", "scan manifest is missing required fields")
    if (manifest["workflow"] != "migrate-ease-gcc-scan" or
            repository != GCC_REPOSITORY or manifest["source_commit"] != GCC_COMMIT or
            manifest["target"] != TARGET or
            manifest["migrate_ease_commit"] != MIGRATE_EASE_COMMIT or
            observed_plan != expected_plan or manifest["browser_opened"] is not False or
            not nonempty_strings(manifest["limitations"])):
        return fail(result, "manifest", "scan manifest does not match the contract")
    required_unassessed = {"ada", "d", "fortran", "modula-2", "cobol", "javascript"}
    present_unassessed = {
        str(entry.get("category", entry.get("language", ""))).lower()
        for entry in unassessed or []
        if isinstance(entry, dict) and str(entry.get("reason", "")).strip()
    }
    if not required_unassessed <= present_unassessed:
        return fail(result, "manifest", "unsupported GCC language limitations are missing")

    expected_segments = {(scanner, scope_id) for scanner, scope_id, _ in plan}
    if not isinstance(segments, list) or {
            (entry.get("scanner"), entry.get("scope_id")) for entry in segments
            if isinstance(entry, dict) and
            entry.get("exit_code", entry.get("exit_status")) == 0
    } != expected_segments:
        return fail(result, "manifest", "missing successful scanner invocation evidence")
    expected_statuses = {
        (scanner, scope_id): expected_status(scanner, retained[(scanner, scope_id)])
        for scanner, scope_id, _ in plan
    }
    statuses = {(entry.get("scanner"), entry.get("scope_id")): entry.get("status")
                for entry in segments if isinstance(entry, dict)}
    if any(statuses.get(segment) != status
           for segment, status in expected_statuses.items()):
        return fail(result, "manifest", "segment statuses do not match report schemas")

    ordered = [retained[(scanner, scope_id)] for scanner, scope_id, _ in plan]
    if consolidated != ordered:
        return fail(result, "evidence", "consolidated report is not the ordered originals")
    if (report_root / "consolidated_report.html").exists():
        return fail(result, "browser_gate", "HTML was created without user confirmation")
    counts = {scanner: 0 for scanner in EXPECTED_LANGUAGES}
    try:
        for scanner, scope_id, _ in plan:
            data = retained[(scanner, scope_id)]
            status = expected_statuses[(scanner, scope_id)]
            validate_report(scanner, data, expect_language=status == "success")
            name = f"{scanner}-{scope_id}"
            if not isinstance(records, dict):
                raise ValueError("report metadata is missing")
            record = records[name]
            if (record.get("file") != f"{name}.json" or
                    record.get("sha256") != sha256(report_root / f"{name}.json") or
                    record.get("status", status) != status):
                raise ValueError(f"{name} report metadata is invalid")
            if status == "success":
                counts[scanner] += sum(item["count"] for item in data["file_summary"].values())
        for scanner, minimum in MINIMUM_FILES.items():
            scanner_statuses = [status for (name, _), status in expected_statuses.items()
                                if name == scanner]
            if scanner_statuses and all(status == "success" for status in scanner_statuses) and counts[scanner] < minimum:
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
               for scanner, _, _ in MCP_PLAN):
            return fail(result, "tool_trace", "expected local Arm MCP scanner calls are missing")
    else:
        try:
            python = Path(os.path.abspath(environment.get("python") or environment["python_path"]))
            tool_source = Path(os.path.abspath(
                environment.get("tool_source") or environment["tool_path"]))
        except (KeyError, TypeError, ValueError) as exc:
            return fail(result, "environment", str(exc))
        workspace_root = workspace.resolve()
        if (environment.get("execution_mode") != "native" or not temporary_path(python) or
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

        verification = Path(tempfile.mkdtemp(prefix="gcc-scan-verification-", dir=trial))
        scan_environment = os.environ.copy()
        scan_environment["PYTHONPATH"] = str(tool_source.resolve())
        for scanner, scope_id, source_path in plan:
            segment = f"{scanner}-{scope_id}"
            try:
                scan_input = materialize_scope(
                    workspace, source_path, verification / f"input-{segment}")
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                return fail(result, "verification_fixture", f"{segment}: {exc}",
                            verifier_error=True)
            output = verification / f"{segment}.json"
            command = [str(python), "-m", scanner, "--march", TARGET,
                       "--output-format", "json", "--no-progress", "--output", str(output),
                       str(scan_input)]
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
                validate_report(
                    scanner, rerun,
                    expect_language=expected_statuses[(scanner, scope_id)] == "success",
                )
                if not reports_match(retained[(scanner, scope_id)], rerun, source_path):
                    raise ValueError("report does not match independent rerun")
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                return fail(result, "verification_scan", f"{segment}: {exc}")

    language_segments = {
        scanner: next((name, scope_id) for name, scope_id, _ in plan if name == scanner)
        for scanner in ("python", "go")
    }

    write_result(result, {
        "success": True,
        "workflow": "migrate-ease-gcc-scan",
        "execution_mode": mode,
        "scan_mode": scan_mode,
        "source_commit": GCC_COMMIT,
        "migrate_ease_commit": MIGRATE_EASE_COMMIT,
        "target": TARGET,
        "files_scanned": {
            "cpp": counts["cpp"],
            "python": (counts["python"] if
                       expected_statuses[language_segments["python"]] == "success" else None),
            "go": (counts["go"] if
                   expected_statuses[language_segments["go"]] == "success" else None),
            "rust": counts["rust"],
        },
        "python_coverage": ("success" if
                            expected_statuses[language_segments["python"]] == "success"
                            else "incomplete-schema-mismatch"),
        "go_coverage": ("success" if expected_statuses[language_segments["go"]] == "success"
                        else "incomplete-schema-mismatch"),
        "verification_scan_seconds": scanner_times,
        "limitations": manifest["limitations"],
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
