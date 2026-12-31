# Copyright © 2026, Arm Limited and Contributors. All rights reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import csv
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import pytest
import yaml

REPOSITORY = Path(__file__).resolve().parents[2]
MCP_LOCAL = REPOSITORY / "mcp-local"
LOCK = json.loads((MCP_LOCAL / "build-inputs.lock.json").read_text())
MODEL_LOCK = json.loads(
    (REPOSITORY / "embedding-generation/embedding-model.lock.json").read_text()
)
DOCKERFILE = (MCP_LOCAL / "Dockerfile").read_text()
INPUT_DOCKERFILE = (MCP_LOCAL / "Dockerfile.inputs").read_text()
STAGE_INPUTS = (MCP_LOCAL / "scripts/stage-build-inputs.py").read_text()
INPUT_DOCKERIGNORE = (MCP_LOCAL / ".dockerignore").read_text()
ROOT_DOCKERIGNORE = (REPOSITORY / ".dockerignore").read_text()
SERVER = (MCP_LOCAL / "server.py").read_text()
SERVER_METADATA = json.loads((MCP_LOCAL / "server.json").read_text())
INPUT_WORKFLOW = (
    REPOSITORY / ".github/workflows/build-mcp-inputs.yml"
).read_text()
TOOLCHAIN_WORKFLOW = (
    REPOSITORY / ".github/workflows/build-embedding-toolchain.yml"
).read_text()
TOOLCHAIN_DOCKERFILE = (
    REPOSITORY / "embedding-generation/Dockerfile.toolchain"
).read_text()
BLACKDUCK_IMAGE_SCAN_ACTION = (
    REPOSITORY / ".github/actions/blackduck-image-scan/action.yml"
).read_text()
BLACKDUCK_SOURCE_SCAN_WORKFLOW = (
    REPOSITORY / ".github/workflows/black-duck-security-scan-ci.yml"
).read_text()
BLACKDUCK_SBOM_EXPORT_SCRIPT = (
    REPOSITORY / ".github/scripts/export-blackduck-cyclonedx.py"
).read_text()
PIN_PROMOTION_SCRIPT = (
    REPOSITORY / ".github/scripts/propose-pin-pr.sh"
).read_text()
EMBEDDING_WORKFLOW = (
    REPOSITORY / ".github/workflows/build-embeddings.yml"
).read_text()
IMAGE_WORKFLOW = (REPOSITORY / ".github/workflows/build-mcp-image.yml").read_text()
TRUSTED_RELEASE_WORKFLOW = (
    REPOSITORY / ".github/workflows/trusted-mcp-release.yml"
).read_text()
PROVENANCE_GUIDE = (
    REPOSITORY / "docs/provenance-verification.md"
).read_text()
CODEOWNERS = (REPOSITORY / ".github/CODEOWNERS").read_text()
PIN_WORKFLOWS = (TOOLCHAIN_WORKFLOW, INPUT_WORKFLOW, EMBEDDING_WORKFLOW)
REQUIRED_CHECK_DISPATCH = (
    REPOSITORY / ".github/scripts/dispatch-required-pr-checks.sh"
).read_text()
INTEGRATION_WORKFLOW = (
    REPOSITORY / ".github/workflows/integration-tests.yml"
).read_text()
FORK_PROMOTION_WORKFLOW = (
    REPOSITORY / ".github/workflows/promote-fork-pr.yml"
).read_text()
FORK_PROMOTION_SCRIPT = (
    REPOSITORY / ".github/scripts/promote-fork-pr.py"
).read_text()

BENCHMARK_WORKFLOW = yaml.safe_load(EMBEDDING_WORKFLOW)
BENCHMARK_SCRIPT = next(
    step["run"]
    for step in BENCHMARK_WORKFLOW["jobs"]["retrieval-benchmark"]["steps"]
    if step["name"] == "Run full retrieval benchmark offline"
)
BENCHMARK_IMAGE_ID = "sha256:" + "a" * 64
BENCHMARK_GENERATOR = "ghcr.io/arm/mcp-embedding-generator@sha256:" + "b" * 64
BENCHMARK_CANDIDATE = "ghcr.io/arm/mcp-embedding-vectorstore@sha256:" + "c" * 64


@pytest.mark.parametrize("change", [
    "none", "drop-columns", "change-tag", "clear-to-blank", "drop-source",
    "collapse-duplicates", "merge-duplicates", "lose-duplicate-tag",
    "drop-untagged", "drop-duplicates", "drop-many",
])
def test_promotion_preserves_source_metadata(tmp_path, change):
    """A bad artifact must fail before replacing the reviewed source CSV."""
    source_dir = tmp_path / "embedding-generation"
    source_dir.mkdir()
    columns = ["Site Name", "License Type", "Display Name", "URL", "Keywords",
               "Transcript Source URL", "Doc Type", "Product", "Platform"]
    row = ["Guide", "MIT", "Example", "https://example.com/", "", "", "guide", "[]", "linux"]
    removed = change in {"drop-source", "drop-untagged", "drop-duplicates", "drop-many"}
    if change == "drop-untagged":
        row[-3:] = ["", "", ""]
    elif removed:
        row[3] = "https://example.com/?a=1&b=<tag>"
        row[-1] = '["linux","windows"]'
    if change in {"merge-duplicates", "lose-duplicate-tag"}:
        row[-2] = ""
    original = source_dir / "vector-db-sources.csv"
    with original.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        writer.writerow(row)
        if change in {"collapse-duplicates", "drop-duplicates"}:
            writer.writerow(row)
        elif change in {"merge-duplicates", "lose-duplicate-tag"}:
            writer.writerow(row[:6] + ["", "[]", ""])
        elif change == "drop-many":
            for index in range(1000):
                writer.writerow(row[:3] + [f"https://example.com/{index}"] + row[4:])
    original_bytes = original.read_bytes()
    artifact = tmp_path / "artifact.csv"
    if change == "drop-columns":
        columns, row = columns[:6], row[:6]
    elif change == "change-tag":
        row[-1] = "windows"
    elif change == "clear-to-blank":
        row[-2] = ""
    elif change == "merge-duplicates":
        row[-2] = "[]"
    with artifact.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        if not removed:
            writer.writerow(row)
        if change == "none":
            writer.writerow(["Guide", "MIT", "Discovered", "https://example.com/new", "", "", "", "", ""])
    for name in ("validate-source-metadata.py", "source_metadata.py"):
        script = REPOSITORY / "embedding-generation/acquisition" / name
        target = source_dir / "acquisition" / name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(script.read_bytes())
    docker = tmp_path / "docker"
    docker.write_text(
        '#!/bin/sh\ncase "$1" in\n'
        '  create) echo fixture-container;;\n'
        '  cp) cp "$GENERATED_CSV" "$3";;\n'
        '  pull|rm) :;;\n  *) exit 9;;\nesac\n'
    )
    docker.chmod(0o755)
    restore = next(step for step in BENCHMARK_WORKFLOW["jobs"]["propose-mcp-embedding-pin"]["steps"]
                   if step["name"] == "Restore generated sources CSV from chunk artifact")
    result = subprocess.run(
        ["bash", "-c", restore["run"]], cwd=tmp_path,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}",
             "GENERATED_CSV": str(artifact), "RUNNER_TEMP": str(tmp_path),
             "CHUNK_REFERENCE": "example/chunks@sha256:" + "a" * 64},
        capture_output=True, text=True,
    )
    if removed or change in {"none", "collapse-duplicates", "merge-duplicates"}:
        assert result.returncode == 0, result.stderr
        assert original.read_bytes() == artifact.read_bytes()
        report = (tmp_path / "removed-source-tags.md").read_text()
        if removed and change != "drop-untagged":
            assert f"Removed source: {row[3]}" in result.stdout
            assert report.count("https://example.com/?a=1&amp;b=&lt;tag&gt;") == 1
            assert 'doc_type=["guide"]' in report
            assert 'product=[]' in report
            assert 'platform=["linux", "windows"]' in report
            if change == "drop-many":
                assert len(report) < 13000
                assert "CSV diff" in report
        else:
            assert report == ""
        # Exercise the workflow's body assembly without opening a GitHub PR.
        scripts = tmp_path / ".github/scripts"
        scripts.mkdir(parents=True)
        (scripts / "propose-pin-pr.sh").write_text('printf "%s" "$PR_BODY" > "$CAPTURED_PR_BODY"\n')
        body_file = tmp_path / "pr-body.md"
        proposal = next(step for step in BENCHMARK_WORKFLOW["jobs"]["propose-mcp-embedding-pin"]["steps"]
                        if step["name"] == "Propose embedding pin for review")
        subprocess.run(
            ["bash", "-euc", proposal["run"]], cwd=tmp_path, check=True,
            env={**os.environ, "PR_BODY": "Promotion details.", "RUNNER_TEMP": str(tmp_path),
                 "CAPTURED_PR_BODY": str(body_file)},
        )
        assert body_file.read_text().strip() == ("Promotion details.\n\n" + report).strip()
    else:
        assert result.returncode != 0, "Promotion accepted metadata loss"
        assert original.read_bytes() == original_bytes
        assert not (tmp_path / "removed-source-tags.md").exists()


def test_docker_base_images_match_manifest() -> None:
    docker_args = {
        "ubuntu": "UBUNTU_IMAGE",
        "embeddings": "EMBEDDINGS_IMAGE",
        "mcp_build_inputs": "MCP_BUILD_INPUTS_IMAGE",
    }
    for name, image in LOCK["container_images"].items():
        assert f'ARG {docker_args[name]}={image["reference"]}' in DOCKERFILE
        assert "@sha256:" in image["reference"]
    ubuntu_manifests = LOCK["container_images"]["ubuntu"]["manifests"]
    assert set(ubuntu_manifests) == {"amd64", "arm64"}
    assert all("@sha256:" in reference for reference in ubuntu_manifests.values())


def test_all_architecture_specific_inputs_cover_release_architectures() -> None:
    expected = {"amd64", "arm64"}
    build_inputs = LOCK["container_images"]["mcp_build_inputs"]
    assert set(build_inputs["architectures"]) == expected
    assert set(build_inputs["manifests"]) == expected
    assert set(LOCK["python"]["architectures"]) == expected
    assert set(LOCK["os_packages"]["bundles"]) == expected


def test_os_package_roles_are_minimal() -> None:
    assert LOCK["os_packages"]["roles"] == {
        "builder": ["python3", "python3-venv"],
        "runtime": ["python3"],
    }
    assert re.fullmatch(r"[0-9]{8}T[0-9]{6}Z", LOCK["os_packages"]["snapshot"])


def test_runtime_security_updates_are_locked_for_both_architectures() -> None:
    os_packages = LOCK["os_packages"]
    security = os_packages["runtime_security"]
    assert re.fullmatch(r"[0-9]{8}T[0-9]{6}Z", security["snapshot"])
    # Both binaries from Ubuntu's shadow source need the CVE-2026-150246 fix.
    pins = dict(pin.split("=", 1) for pin in security["packages"])
    assert {"login", "passwd"} <= pins.keys()
    for arch in ("amd64", "arm64"):
        artifacts = os_packages["bundles"][arch]["runtime"]["artifacts"]
        for name, version in pins.items():
            filename = f"{name}_{version.replace(':', '%3a')}_{arch}.deb"
            assert filename in artifacts


def test_os_package_bundles_are_hash_locked() -> None:
    for architecture in ("amd64", "arm64"):
        for role in ("builder", "runtime"):
            artifacts = LOCK["os_packages"]["bundles"][architecture][role][
                "artifacts"
            ]
            assert artifacts
            assert all(filename.endswith(".deb") for filename in artifacts)
            assert all(
                re.fullmatch(r"[0-9a-f]{64}", digest)
                for digest in artifacts.values()
            )


def test_python_dependencies_have_one_exactly_pinned_source() -> None:
    pyproject = tomllib.loads((MCP_LOCAL / "pyproject.toml").read_text())
    dependencies = pyproject["project"]["dependencies"]
    assert dependencies
    assert "arm-kb-search" in dependencies
    assert all(
        re.fullmatch(r"[A-Za-z0-9_.-]+==[^=]+", dependency)
        for dependency in dependencies
        if dependency != "arm-kb-search"
    )
    assert pyproject["tool"]["uv"]["sources"]["arm-kb-search"] == {
        "path": ".."
    }
    acquisition = pyproject["dependency-groups"]["acquisition"]
    assert len(acquisition) == 1
    assert re.fullmatch(r"pip==[^=]+", acquisition[0])
    assert not (MCP_LOCAL / "requirements.txt").exists()
    assert not (MCP_LOCAL / "requirements.lock").exists()


def test_dockerfile_consumes_only_staged_third_party_inputs() -> None:
    assert "arm-linux-migration-tools/main/scripts/install.sh" not in DOCKERFILE
    assert "curl " not in DOCKERFILE
    assert "https://" not in DOCKERFILE
    assert "--network=none pip install" in DOCKERFILE
    assert "apt-get update" not in DOCKERFILE
    assert "--network=none apt-get install" in DOCKERFILE
    assert "--no-download" in DOCKERFILE
    assert "FROM ${MCP_BUILD_INPUTS_IMAGE} AS mcp-inputs" in DOCKERFILE
    assert "--from=mcp-inputs /mcp-build-inputs/wheels/" in DOCKERFILE
    assert "--from=mcp-inputs /mcp-build-inputs/debs/builder/" in DOCKERFILE
    assert "--from=mcp-inputs /mcp-build-inputs/debs/runtime/" in DOCKERFILE
    assert "performix" not in DOCKERFILE.lower()
    assert "migrate-ease" not in DOCKERFILE
    assert "skopeo" not in DOCKERFILE
    assert "llvm-mca" not in DOCKERFILE
    assert "mcp-local/build-inputs/" not in DOCKERFILE
    assert "!mcp-local/build-inputs/" not in ROOT_DOCKERIGNORE
    assert "--from=embeddings /embedding-data/embedding-model/" in DOCKERFILE


def test_final_builds_do_not_acquire_inputs_live() -> None:
    assert "stage-build-inputs.py" not in TRUSTED_RELEASE_WORKFLOW
    for workflow in (TRUSTED_RELEASE_WORKFLOW, INTEGRATION_WORKFLOW):
        assert "packages: read" in workflow
        assert "Log in to GHCR for locked build inputs" in workflow
    assert "python -m pip install --upgrade pip" not in INTEGRATION_WORKFLOW


def test_registry_starts_server_without_volumes() -> None:
    package = next(p for p in SERVER_METADATA["packages"] if p["registryType"] == "oci")
    assert package["runtimeArguments"] == [
        {"type": "positional", "value": argument} for argument in ("run", "--rm", "-i")
    ]
    assert not re.search(r"(?im)^\s*VOLUME\b", DOCKERFILE)


def test_runtime_disables_unsolicited_update_checks() -> None:
    assert "FASTMCP_CHECK_FOR_UPDATES=off" in DOCKERFILE


def test_final_builds_disable_network_for_every_run_instruction() -> None:
    run_instructions = [
        line.strip()
        for line in DOCKERFILE.splitlines()
        if re.match(r"(?i:RUN)(?:\s|$)", line.strip())
    ]
    assert run_instructions
    assert all(
        re.match(r"(?i:RUN)\s+--network=none(?:\s|$)", instruction)
        for instruction in run_instructions
    )
    assert "          network: none\n" in TRUSTED_RELEASE_WORKFLOW
    assert "            --network none \\\n" in INTEGRATION_WORKFLOW


def test_release_build_loads_image_arguments_from_manifest() -> None:
    assert (
        'lock_file="mcp-local/build-inputs.lock.json"'
        in TRUSTED_RELEASE_WORKFLOW
    )
    assert "@sha256:[0-9a-f]{64}" in TRUSTED_RELEASE_WORKFLOW
    assert (
        "UBUNTU_IMAGE=${{ steps.locked_images.outputs.ubuntu_image }}"
        in TRUSTED_RELEASE_WORKFLOW
    )
    assert (
        "EMBEDDINGS_IMAGE=${{ steps.locked_images.outputs.embeddings_image }}"
        in TRUSTED_RELEASE_WORKFLOW
    )
    assert (
        "MCP_BUILD_INPUTS_IMAGE=${{ steps.locked_images.outputs.mcp_build_inputs_image }}"
        in TRUSTED_RELEASE_WORKFLOW
    )


def test_model_index_and_metadata_come_from_one_immutable_image() -> None:
    embeddings = LOCK["container_images"]["embeddings"]
    assert embeddings["reference"].startswith(
        "ghcr.io/arm/mcp-embedding-vectorstore@sha256:"
    )
    assert set(embeddings["contents"]) == {
        "/embedding-data/embedding-model/",
        "/embedding-data/metadata.json",
        "/embedding-data/usearch_index.bin",
    }
    assert embeddings["model"] == MODEL_LOCK


@pytest.fixture
def benchmark(tmp_path):
    binary = tmp_path / "docker"
    binary.write_text(
        f"#!{sys.executable}\n" + r'''
import json, os, pathlib, sys
args = sys.argv[1:]
with open(os.environ["DOCKER_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
if args[:2] == ["image", "inspect"]:
    print(os.environ["ACTUAL_IMAGE_ID"])
elif args[0] == "create":
    print("corpus-container")
elif args[0] == "run":
    reports = pathlib.Path(os.environ["RUNNER_TEMP"]) / "retrieval-benchmark"
    (reports / "summary.md").write_text("Benchmark summary\n")
    sys.exit(int(os.environ["EVAL_EXIT"]))
'''
    )
    binary.chmod(0o755)
    log = tmp_path / "docker.jsonl"
    env = dict(
        os.environ,
        PATH=f"{tmp_path}:{os.environ['PATH']}",
        DOCKER_LOG=str(log),
        RUNNER_TEMP=str(tmp_path / "runner temp"),
        GITHUB_WORKSPACE=str(REPOSITORY),
        GITHUB_SHA="d" * 40,
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary.md"),
        GH_TOKEN="must-not-reach-evaluation",
        GENERATOR_IMAGE=BENCHMARK_GENERATOR,
        CANDIDATE_IMAGE=BENCHMARK_CANDIDATE,
        CANDIDATE_IMAGE_ID=BENCHMARK_IMAGE_ID,
        ACTUAL_IMAGE_ID=BENCHMARK_IMAGE_ID,
        EVAL_EXIT="0",
    )
    log.touch()

    def run(**overrides):
        result = subprocess.run(
            ["bash", "-c", BENCHMARK_SCRIPT],
            env={**env, **overrides},
            capture_output=True,
            text=True,
        )
        return result, [json.loads(line) for line in log.read_text().splitlines()]

    return run


@pytest.mark.parametrize("candidate,exit_code", [(BENCHMARK_CANDIDATE, 0), (BENCHMARK_IMAGE_ID, 2)])
def test_benchmark_runs_exact_candidate_offline(
    benchmark, tmp_path, candidate, exit_code
):
    result, calls = benchmark(CANDIDATE_IMAGE=candidate, EVAL_EXIT=str(exit_code))
    assert result.returncode == exit_code, result.stderr
    create = next(call for call in calls if call[0] == "create")
    assert create[-2:] == [candidate, "/unused"]
    run = next(call for call in calls if call[0] == "run")
    for flag in ("--network=none", "--read-only", "--pull=never", "--cap-drop=ALL"):
        assert flag in run
    assert BENCHMARK_GENERATOR in run
    assert "/workspace/embedding-generation/evaluate_retrieval.py" in run
    assert f"EVAL_TARGET={candidate}" in run
    assert run[run.index("--model-path") + 1] == "/corpus/embedding-model"
    assert run[run.index("--index-path") + 1] == "/corpus/usearch_index.bin"
    assert run[run.index("--metadata-path") + 1] == "/corpus/metadata.json"
    assert run[run.index("--synonyms-path") + 1] == "/workspace/mcp-local/name-synonyms.json"
    mounts = [run[i + 1] for i, arg in enumerate(run) if arg == "--mount"]
    for target in ("/workspace", "/corpus", "/baseline"):
        assert any(f"dst={target},readonly" in mount for mount in mounts)
    assert not any("GH_TOKEN" in arg or "docker.sock" in arg for arg in run)
    assert (tmp_path / "summary.md").read_text() == "Benchmark summary\n"
    assert calls[-1] == ["rm", "-f", "corpus-container"]


@pytest.mark.parametrize(
    "override",
    [
        {"GENERATOR_IMAGE": "ghcr.io/arm/mcp-embedding-generator:latest"},
        {"CANDIDATE_IMAGE": "ghcr.io/arm/mcp-embedding-vectorstore:latest"},
        {"ACTUAL_IMAGE_ID": "sha256:" + "e" * 64},
    ],
)
def test_benchmark_rejects_mutable_or_wrong_images(benchmark, override):
    result, calls = benchmark(**override)
    assert result.returncode != 0
    assert "::error::" in result.stderr
    assert not any(call[0] in ("create", "run") for call in calls)


def test_benchmark_has_no_publication_privileges_or_dependents():
    jobs = BENCHMARK_WORKFLOW["jobs"]
    benchmark = jobs["retrieval-benchmark"]
    assert benchmark["permissions"] == {
        "actions": "read",
        "contents": "read",
        "packages": "read",
    }
    assert benchmark["continue-on-error"] is True
    checkout = next(
        step
        for step in benchmark["steps"]
        if step.get("uses", "").startswith("actions/checkout@")
    )
    assert checkout["with"]["persist-credentials"] is False
    for name, job in jobs.items():
        if name != "retrieval-benchmark":
            assert "retrieval-benchmark" not in job.get("needs", [])
    publisher_steps = jobs["generate-and-publish-vectorstore"]["steps"]
    assert not any(
        "evaluate_retrieval.py" in step.get("run", "")
        for step in publisher_steps
    )


def test_embedding_candidate_requires_reviewed_promotion_before_release() -> None:
    image_triggers = IMAGE_WORKFLOW.split("jobs:", maxsplit=1)[0]
    assert "workflow_run:" not in image_triggers
    assert "pull_request:" in image_triggers
    assert "push:" in image_triggers
    assert "- mcp-local/server.json" in image_triggers
    assert "automation/pin-embedding-vectorstore" not in IMAGE_WORKFLOW
    assert "propose-mcp-embedding-pin:" in EMBEDDING_WORKFLOW
    assert "update-mcp-embedding-pin.py" in EMBEDDING_WORKFLOW
    assert "mcp-local/server.json" in EMBEDDING_WORKFLOW
    assert "gh pr merge" not in EMBEDDING_WORKFLOW


def test_release_uses_reviewed_server_version_without_self_merging() -> None:
    assert "Validate proposed release version" in IMAGE_WORKFLOW
    assert (
        "Validate authorized release version and source"
        in TRUSTED_RELEASE_WORKFLOW
    )
    assert "github.event_name == 'push'" in IMAGE_WORKFLOW
    assert 'version="$(jq -er' in TRUSTED_RELEASE_WORKFLOW
    assert "detect-version-change:" in IMAGE_WORKFLOW
    assert 'git show "${BASE_SHA}:${server_file}"' in IMAGE_WORKFLOW
    assert "needs.detect-version-change.outputs.changed == 'true'" in IMAGE_WORKFLOW
    assert "gh pr merge" not in IMAGE_WORKFLOW
    assert "gh pr merge" not in TRUSTED_RELEASE_WORKFLOW
    assert "BUMP_BRANCH" not in IMAGE_WORKFLOW
    assert (
        "${{ env.IMAGE }}:${{ needs.validate-release.outputs.version }}-"
        "${{ matrix.tag }}"
    ) in TRUSTED_RELEASE_WORKFLOW


def test_release_requires_runtime_egress_validation_for_both_architectures() -> None:
    validator = (MCP_LOCAL / "scripts/validate-runtime-egress.py").read_text()

    assert "runner: ubuntu-24.04" in TRUSTED_RELEASE_WORKFLOW
    assert "platform: linux/amd64" in TRUSTED_RELEASE_WORKFLOW
    assert "runner: ubuntu-24.04-arm" in TRUSTED_RELEASE_WORKFLOW
    assert "platform: linux/arm64" in TRUSTED_RELEASE_WORKFLOW
    assert "id: build" in TRUSTED_RELEASE_WORKFLOW
    assert 'image="${IMAGE}@${BUILD_DIGEST}"' in TRUSTED_RELEASE_WORKFLOW
    assert "validate-runtime-egress.py" in TRUSTED_RELEASE_WORKFLOW
    assert '"--network",\n        "none"' in validator
    assert ':/evidence"' not in validator
    assert 'runtime_trace.write_text(runtime.stderr' in validator
    assert 'negative_trace.write_text(negative.stderr' in validator
    assert '"output_channel": "docker stderr captured and persisted by host"' in validator
    assert "runtime-egress-${{ matrix.tag }}" in TRUSTED_RELEASE_WORKFLOW
    assert "if-no-files-found: error" in TRUSTED_RELEASE_WORKFLOW
    assert "needs.build-arch-images.result == 'success'" in TRUSTED_RELEASE_WORKFLOW


def test_release_scans_validated_runtime_images_in_all_modes() -> None:
    build_job = TRUSTED_RELEASE_WORKFLOW.split(
        "  build-arch-images:", maxsplit=1
    )[1].split("  record-dry-run:", maxsplit=1)[0]
    scan_steps = build_job.split(
        "Prepare validated runtime image for Black Duck", maxsplit=1
    )[1].split("Record validated image digest", maxsplit=1)[0]

    assert "security-events: write" in build_job
    assert "platform: linux/amd64" in build_job
    assert "platform: linux/arm64" in build_job
    assert "Prepare validated runtime image for Black Duck" in build_job
    assert "SOURCE_IMAGE: ${{ steps.runtime_image.outputs.image }}" in build_job
    assert "Remove registry credentials before scanning" in build_job
    assert "docker logout ghcr.io" in build_job
    assert "uses: ./.github/actions/blackduck-image-scan" in build_job
    assert 'project_name: "Arm:MCP"' in build_job
    assert (
        'project_version: "mcp-runtime-container-${{ matrix.tag }}-1.0"'
        in build_job
    )
    assert "Define isolated Black Duck project version" not in build_job
    assert "platform: ${{ matrix.platform }}" in build_job
    assert "blackducksca_token: ${{ secrets.BLACKDUCKSCA_TOKEN }}" in build_job
    assert (
        "if: ${{ needs.validate-release.outputs.mode == 'production' }}"
        not in scan_steps
    )
    assert build_job.index("Black Duck scan validated runtime image") < build_job.index(
        "Record validated image digest"
    )


def test_release_exports_cyclonedx_sboms_and_attaches_them_to_release() -> None:
    build_job = TRUSTED_RELEASE_WORKFLOW.split(
        "  build-arch-images:", maxsplit=1
    )[1].split("  record-dry-run:", maxsplit=1)[0]
    publish_release_job = TRUSTED_RELEASE_WORKFLOW.split(
        "  publish-release:", maxsplit=1
    )[1]

    assert '"reportFormat": "JSON"' in BLACKDUCK_SBOM_EXPORT_SCRIPT
    assert '"reportType": "SBOM"' in BLACKDUCK_SBOM_EXPORT_SCRIPT
    assert '"sbomType": "CYCLONEDX_16"' in BLACKDUCK_SBOM_EXPORT_SCRIPT
    assert '"specification": "CycloneDX-1.6"' in BLACKDUCK_SBOM_EXPORT_SCRIPT
    assert "/api/tokens/authenticate" in BLACKDUCK_SBOM_EXPORT_SCRIPT
    assert "/sbom-reports" in BLACKDUCK_SBOM_EXPORT_SCRIPT
    assert "/download.zip" in BLACKDUCK_SBOM_EXPORT_SCRIPT
    assert 'self._json_request(requested_report)' in BLACKDUCK_SBOM_EXPORT_SCRIPT
    assert 'f"{version_url}/reports"' not in BLACKDUCK_SBOM_EXPORT_SCRIPT
    assert "report creation returned no Location header" in BLACKDUCK_SBOM_EXPORT_SCRIPT
    assert 'accept: str = "*/*"' in BLACKDUCK_SBOM_EXPORT_SCRIPT
    assert "accept=REPORT_MEDIA_TYPE" not in BLACKDUCK_SBOM_EXPORT_SCRIPT
    assert 'report.get("bomFormat") == "CycloneDX"' in BLACKDUCK_SBOM_EXPORT_SCRIPT
    assert 'report.get("specVersion") == "1.6"' in BLACKDUCK_SBOM_EXPORT_SCRIPT

    assert "Export Black Duck CycloneDX SBOM" in build_job
    assert "BLACKDUCK_TOKEN: ${{ secrets.BLACKDUCKSCA_TOKEN }}" in build_job
    assert (
        "BLACKDUCK_PROJECT_VERSION: "
        "mcp-runtime-container-${{ matrix.tag }}-1.0" in build_job
    )
    assert "export-blackduck-cyclonedx.py" in build_job
    assert "--timeout 14400" in build_job
    assert "Retain CycloneDX SBOM" in build_job
    assert "runtime-sbom-${{ matrix.tag }}-${{ github.run_id }}" in build_job
    assert "if-no-files-found: error" in build_job
    assert build_job.index("Black Duck scan validated runtime image") < build_job.index(
        "Export Black Duck CycloneDX SBOM"
    )
    assert build_job.index("Export Black Duck CycloneDX SBOM") < build_job.index(
        "Retain CycloneDX SBOM"
    )

    assert "actions: read" in publish_release_job
    assert "Download runtime CycloneDX SBOMs" in publish_release_job
    assert "pattern: runtime-sbom-*-${{ github.run_id }}" in publish_release_job
    assert "Validate runtime CycloneDX SBOMs" in publish_release_job
    assert (
        '.bomFormat == "CycloneDX" and .specVersion == "1.6"'
        in publish_release_job
    )
    assert '"${amd64_sbom}#CycloneDX SBOM (AMD64)"' in publish_release_job
    assert '"${arm64_sbom}#CycloneDX SBOM (Arm64)"' in publish_release_job
    assert publish_release_job.index("Validate runtime CycloneDX SBOMs") < (
        publish_release_job.index("gh release create")
    )


def test_source_scan_exports_cyclonedx_sbom_for_full_scans_only() -> None:
    workflow = yaml.safe_load(BLACKDUCK_SOURCE_SCAN_WORKFLOW)
    assert workflow["jobs"]["source_scan"]["name"] == (
        "Main Push and Scheduled full source scan"
    )
    full_scan_section = BLACKDUCK_SOURCE_SCAN_WORKFLOW.split(
        "      - name: Black Duck SCA scan", maxsplit=1
    )[1].split("  pull_request_scan:", maxsplit=1)[0]
    pr_scan_section = BLACKDUCK_SOURCE_SCAN_WORKFLOW.split(
        "  pull_request_scan:", maxsplit=1
    )[1]

    assert "Export Black Duck CycloneDX SBOM" in full_scan_section
    assert "id: source-sbom-export" in full_scan_section
    assert "continue-on-error: true" in full_scan_section
    assert "export-blackduck-cyclonedx.py" in full_scan_section
    assert '--project "${DETECT_PROJECT_NAME}"' in full_scan_section
    assert '--version "${DETECT_PROJECT_VERSION_NAME}"' in full_scan_section
    assert "--timeout 14400" in full_scan_section
    assert "steps.black-duck-full-scan.outcome == 'success'" in full_scan_section
    assert "steps.source-sbom-export.outcome == 'success'" in full_scan_section
    assert full_scan_section.count("!cancelled()") >= 3
    assert "Retain Black Duck source CycloneDX SBOM" in full_scan_section
    assert "blackduck-source-sbom-${{ github.run_id }}" in full_scan_section
    assert "if-no-files-found: error" in full_scan_section
    assert "retention-days: 10" in full_scan_section
    assert "hashFiles('blackduck-results.sarif') != ''" in full_scan_section
    assert (
        "blackducksca_reports_sarif_severities: 'Critical,High,Medium,Low'"
        in full_scan_section
    )
    assert "blackducksca_reports_sarif_groupSCAIssues: false" in full_scan_section
    assert "Retain Black Duck source SARIF" in full_scan_section
    assert "blackduck-source-sarif-${{ github.run_id }}" in full_scan_section
    assert "if-no-files-found: warn" in full_scan_section
    assert "Write Black Duck source scan summary" in full_scan_section
    assert 'SCAN_STATUS}" == "8"' in full_scan_section
    assert 'scan_result="policy violation"' in full_scan_section
    assert "Report Black Duck source policy violation" in full_scan_section
    assert "Report Black Duck source scan failure" in full_scan_section
    assert "steps.black-duck-full-scan.outputs.status == '8'" in full_scan_section
    assert "steps.black-duck-full-scan.outputs.status != '8'" in full_scan_section
    assert "Export Black Duck CycloneDX SBOM" not in pr_scan_section


def test_fork_pr_promotion_keeps_credentials_away_from_fork_code() -> None:
    assert "\n  pull_request_scan:\n    name: Black Duck security scan\n" in (
        BLACKDUCK_SOURCE_SCAN_WORKFLOW
    )
    assert "pull_request_result:" not in BLACKDUCK_SOURCE_SCAN_WORKFLOW
    blackduck_workflow = yaml.safe_load(BLACKDUCK_SOURCE_SCAN_WORKFLOW)
    assert "pull_request_result" not in blackduck_workflow["jobs"]
    pr_job = blackduck_workflow["jobs"]["pull_request_scan"]
    assert pr_job["name"] == "Black Duck security scan"
    assert pr_job["if"] == "${{ github.event_name == 'pull_request' }}"
    assert pr_job["steps"][0]["name"] == (
        "Enforce the Black Duck pull request policy"
    )
    blackduck_step = next(
        step for step in pr_job["steps"] if step["name"] == "Black Duck SCA PR Scan"
    )
    assert "head.repo.full_name == github.repository" in blackduck_step["if"]

    triggers = FORK_PROMOTION_WORKFLOW.split("permissions:", maxsplit=1)[0]
    assert "pull_request_target:" in triggers
    assert "workflow_dispatch:" in triggers
    assert (
        "types: [opened, reopened, synchronize, ready_for_review]"
        in triggers
    )
    assert "!github.event.pull_request.draft" in FORK_PROMOTION_WORKFLOW
    assert "ref: main" in FORK_PROMOTION_WORKFLOW
    assert "persist-credentials: false" in FORK_PROMOTION_WORKFLOW
    assert "github.event.pull_request.head.sha || inputs.reviewed_sha" in (
        FORK_PROMOTION_WORKFLOW
    )
    assert "actions/create-github-app-token@" in FORK_PROMOTION_WORKFLOW
    assert "permission-contents: write" in FORK_PROMOTION_WORKFLOW
    assert "permission-pull-requests: write" in FORK_PROMOTION_WORKFLOW
    assert "permission-workflows:" not in FORK_PROMOTION_WORKFLOW
    assert (
        "GH_APP_SLUG: ${{ steps.promotion-token.outputs.app-slug }}"
        in FORK_PROMOTION_WORKFLOW
    )
    assert (
        "github.event.pull_request.merged == true"
        not in FORK_PROMOTION_WORKFLOW
    )
    assert "finalize" not in FORK_PROMOTION_WORKFLOW
    assert "reconcile" not in FORK_PROMOTION_WORKFLOW
    assert '--expected-sha "${EXPECTED_SHA}"' in FORK_PROMOTION_WORKFLOW
    assert "GH_APP_TOKEN" in FORK_PROMOTION_WORKFLOW
    assert "actions/checkout" not in FORK_PROMOTION_SCRIPT
    assert 'WORKFLOW_DIRECTORY = ".github/workflows/"' in FORK_PROMOTION_SCRIPT
    assert "MAX_PULL_REQUEST_FILES = 3_000" in FORK_PROMOTION_SCRIPT
    assert "external-contributions/pr-" in FORK_PROMOTION_SCRIPT
    assert "trusted-fork-{username}/pr-" in FORK_PROMOTION_SCRIPT
    assert 'user = pull.get("user") or {}' in FORK_PROMOTION_SCRIPT
    assert 'user.get("type") != "Bot"' in FORK_PROMOTION_SCRIPT
    assert "close_source_pr" not in FORK_PROMOTION_SCRIPT
    assert "reconcile_source_pr" not in FORK_PROMOTION_SCRIPT
    assert "finalize_internal_pr" not in FORK_PROMOTION_SCRIPT
    assert "gh pr merge" not in FORK_PROMOTION_WORKFLOW

    fork_guard = BLACKDUCK_SOURCE_SCAN_WORKFLOW.split(
        "      - name: Enforce the Black Duck pull request policy",
        maxsplit=1,
    )[1]
    assert '"${HEAD_REPOSITORY}" != "${GITHUB_REPOSITORY}"' in fork_guard
    assert "Promote reviewed fork pull request workflow" in fork_guard
    assert "Do not merge this source pull request" in fork_guard
    assert "exit 1" in fork_guard

    pin_guard = BLACKDUCK_SOURCE_SCAN_WORKFLOW.split(
        "      - name: Verify promoted branch remains pinned to its reviewed commit",
        maxsplit=1,
    )[1].split("      - name: Checkout the reviewed pull request head", maxsplit=1)[0]
    assert "external-contributions/" in pin_guard
    assert "trusted-fork-" in pin_guard
    assert 'expected_sha="${PROMOTED_REF##*-}"' in pin_guard
    assert '"${ACTUAL_SHA,,}" != "${expected_sha,,}"' in pin_guard
    assert "Promoted branch moved" in pin_guard
    assert "exit 1" in pin_guard

    pr_scan_section = BLACKDUCK_SOURCE_SCAN_WORKFLOW.split(
        "  pull_request_scan:", maxsplit=1
    )[1]
    assert "if: ${{ github.event_name == 'pull_request' }}" in pr_scan_section
    assert "HEAD_REPOSITORY:" in pr_scan_section
    assert pr_scan_section.index("Enforce the Black Duck pull request policy") < (
        pr_scan_section.index("Checkout the reviewed pull request head")
    )
    assert (
        "github.event.pull_request.head.repo.full_name == github.repository"
        in pr_scan_section
    )
    assert "environment:" not in pr_scan_section
    assert "persist-credentials: false" in pr_scan_section
    assert "git archive" not in pr_scan_section
    assert '"git", "ls-tree", "-rz", "--full-tree"' in pr_scan_section
    assert '["git", "cat-file", "blob", object_id]' in pr_scan_section
    assert "every file and symlink stored as a Git blob" in pr_scan_section
    assert "Materialize executable files and symlink targets as inert regular files" in (
        pr_scan_section
    )
    assert "Unsupported Git blob mode" in pr_scan_section
    assert "Unsafe Git tree path" in pr_scan_section
    assert "Reviewed tree produced an empty source directory" in pr_scan_section
    assert (
        "project_directory: ${{ runner.temp }}/blackduck-pr-source"
        in pr_scan_section
    )
    assert "project_source_archive:" not in pr_scan_section
    assert "blackducksca_prComment_enabled: false" in pr_scan_section
    assert "github_token:" not in pr_scan_section
    assert "pull-requests: write" not in pr_scan_section


def test_blackduck_pr_source_directory_is_inert_and_complete(tmp_path: Path) -> None:
    repository = tmp_path / "repository"
    runner_temp = tmp_path / "runner-temp"
    repository.mkdir()
    runner_temp.mkdir()
    (repository / ".gitattributes").write_text(
        "dependency.lock export-ignore\nsubstituted.txt export-subst\n"
    )
    (repository / "dependency.lock").write_text("must be scanned\n")
    (repository / "substituted.txt").write_text("$Format:%H$\n")
    (repository / "dependency-link").symlink_to("dependency.lock")

    subprocess.run(["git", "init", "-q"], cwd=repository, check=True)
    subprocess.run(["git", "add", "."], cwd=repository, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Archive Test",
            "-c",
            "user.email=archive-test@example.invalid",
            "commit",
            "-qm",
            "Test archive attributes",
        ],
        cwd=repository,
        check=True,
    )
    reviewed_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repository,
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout.strip()
    workflow = yaml.safe_load(BLACKDUCK_SOURCE_SCAN_WORKFLOW)
    materialize_script = next(
        step["run"]
        for step in workflow["jobs"]["pull_request_scan"]["steps"]
        if step["name"]
        == (
            "Materialize inert source directory without executing repository code"
        )
    )

    subprocess.run(
        ["bash", "-c", materialize_script],
        cwd=repository,
        check=True,
        env={
            **os.environ,
            "REVIEWED_SHA": reviewed_sha,
            "RUNNER_TEMP": str(runner_temp),
        },
    )

    source_directory = runner_temp / "blackduck-pr-source"
    assert {
        path.relative_to(source_directory).as_posix()
        for path in source_directory.rglob("*")
        if path.is_file()
    } == {
        ".gitattributes",
        "dependency-link",
        "dependency.lock",
        "substituted.txt",
    }
    assert (source_directory / "dependency.lock").read_bytes() == (
        b"must be scanned\n"
    )
    assert (source_directory / "substituted.txt").read_bytes() == (
        b"$Format:%H$\n"
    )
    assert not (source_directory / "dependency-link").is_symlink()
    assert (source_directory / "dependency-link").read_text() == "dependency.lock"
    assert not ((source_directory / "dependency.lock").stat().st_mode & 0o111)


def test_release_manifest_uses_the_validated_architecture_digests() -> None:
    publish_step = TRUSTED_RELEASE_WORKFLOW.split(
        "- name: Publish multi-architecture release from validated digests",
        maxsplit=1,
    )[1].split("- name: Create tag and GitHub Release", maxsplit=1)[0]

    assert (
        "validated-image-digest-${{ matrix.tag }}-${{ github.run_id }}"
        in TRUSTED_RELEASE_WORKFLOW
    )
    assert "actions/download-artifact@" in TRUSTED_RELEASE_WORKFLOW
    assert "^sha256:[0-9a-f]{64}$" in publish_step
    assert '"${IMAGE}@${amd64_digest}"' in publish_step
    assert '"${IMAGE}@${arm64_digest}"' in publish_step
    assert '"${IMAGE}:${VERSION}-amd64"' not in publish_step
    assert '"${IMAGE}:${VERSION}-arm64"' not in publish_step


def test_runtime_egress_tracer_is_pinned_and_recorded_in_evidence() -> None:
    validator = (MCP_LOCAL / "scripts/validate-runtime-egress.py").read_text()
    version_match = re.search(
        r"^  STRACE_VERSION: (\S+)$", TRUSTED_RELEASE_WORKFLOW, re.MULTILINE
    )

    assert version_match
    version = version_match.group(1)
    assert re.fullmatch(r"[0-9][A-Za-z0-9.+:~-]*-[A-Za-z0-9.+~]+", version)
    assert '"strace=${STRACE_VERSION}"' in TRUSTED_RELEASE_WORKFLOW
    assert (
        "dpkg-query --show --showformat='${Version}' strace"
        in TRUSTED_RELEASE_WORKFLOW
    )
    assert (
        '--strace-package-version "${STRACE_PACKAGE_VERSION}"'
        in TRUSTED_RELEASE_WORKFLOW
    )
    assert '"package_version": args.strace_package_version' in validator


def test_release_attests_and_verifies_the_final_production_digest() -> None:
    publish_image_job = TRUSTED_RELEASE_WORKFLOW.split(
        "  publish-image:", maxsplit=1
    )[1].split("  attest-image:", maxsplit=1)[0]
    publish_release_job = TRUSTED_RELEASE_WORKFLOW.split(
        "  publish-release:", maxsplit=1
    )[1]
    attest_image_job = TRUSTED_RELEASE_WORKFLOW.split(
        "  attest-image:", maxsplit=1
    )[1].split("  verify-provenance:", maxsplit=1)[0]
    verify_attestations_job = TRUSTED_RELEASE_WORKFLOW.split(
        "  verify-provenance:", maxsplit=1
    )[1].split("  publish-release:", maxsplit=1)[0]
    assert (
        "IMAGE_FQDN: docker.io/armlimited/arm-mcp"
        in TRUSTED_RELEASE_WORKFLOW
    )
    assert "attest-container-image.yml" not in TRUSTED_RELEASE_WORKFLOW
    assert "deployment-environment" not in TRUSTED_RELEASE_WORKFLOW
    assert (
        '--metadata-file "${RUNNER_TEMP}/manifest-metadata.json"'
        in TRUSTED_RELEASE_WORKFLOW
    )
    assert (
        '[[ ! "${created_digest}" =~ ^sha256:[0-9a-f]{64}$ ]]'
        in TRUSTED_RELEASE_WORKFLOW
    )
    assert (
        '"${created_digest}" != "${inspected_digest}"'
        in TRUSTED_RELEASE_WORKFLOW
    )
    assert "runs-on: ubuntu-24.04" in attest_image_job
    assert "actions: read" in attest_image_job
    assert "id-token: write" in attest_image_job
    assert "attestations: write" in attest_image_job
    assert "artifact-metadata: write" in attest_image_job
    assert "packages: write" not in attest_image_job
    assert "environment:" not in attest_image_job
    assert attest_image_job.count("uses: actions/attest@") == 3
    assert "subject-name: ${{ env.IMAGE_FQDN }}" in attest_image_job
    assert (
        "subject-digest: ${{ needs.publish-image.outputs.digest }}"
        in attest_image_job
    )
    assert "push-to-registry: true" in attest_image_job
    assert "Validate attestation outputs" in attest_image_job
    assert "Attach AMD64 CycloneDX SBOM to the image" in attest_image_job
    assert "Attach ARM64 CycloneDX SBOM to the image" in attest_image_job
    assert attest_image_job.count("sbom-path:") == 2
    assert "steps.sbom-subjects.outputs.amd64_digest" in attest_image_job
    assert "steps.sbom-subjects.outputs.arm64_digest" in attest_image_job
    assert "verify-provenance:" in TRUSTED_RELEASE_WORKFLOW
    assert "attestations: read" in TRUSTED_RELEASE_WORKFLOW
    assert verify_attestations_job.count("gh attestation verify") == 3
    assert publish_release_job.count("gh attestation download") == 1
    assert publish_release_job.count("gh attestation verify") == 1
    assert '--bundle "${provenance}"' in publish_release_job
    assert (
        '"${provenance}#Signed container provenance (Sigstore bundle)"'
        in publish_release_job
    )
    assert "--bundle-from-oci" in TRUSTED_RELEASE_WORKFLOW
    assert "Verify registry-attached architecture SBOMs" in verify_attestations_job
    assert "--predicate-type https://cyclonedx.org/bom" in verify_attestations_job
    assert (
        "arm/mcp/.github/workflows/trusted-mcp-release.yml"
        in TRUSTED_RELEASE_WORKFLOW
    )
    assert "packages: write" not in TRUSTED_RELEASE_WORKFLOW
    assert (
        "needs.verify-provenance.result == 'success'"
        in TRUSTED_RELEASE_WORKFLOW
    )
    assert '${IMAGE}:latest' not in publish_image_job
    assert "Promote verified image to latest" in publish_release_job
    assert '"${IMAGE_FQDN}@${DIGEST}"' in publish_release_job
    assert '--repo "${GITHUB_REPOSITORY}"' in publish_release_job
    assert "Immutable digest:" in TRUSTED_RELEASE_WORKFLOW
    assert "verification instructions" in TRUSTED_RELEASE_WORKFLOW
    assert "SBOM attestations:" in TRUSTED_RELEASE_WORKFLOW
    assert "SLSA Build Level 3:" in TRUSTED_RELEASE_WORKFLOW
    assert (
        "blob/main/docs/provenance-verification.md"
        not in TRUSTED_RELEASE_WORKFLOW
    )
    assert (
        'docs_url="${GITHUB_SERVER_URL}/${GITHUB_REPOSITORY}/blob/'
        '${SOURCE_SHA}/docs"' in TRUSTED_RELEASE_WORKFLOW
    )
    assert "${docs_url}/provenance-verification.md" in TRUSTED_RELEASE_WORKFLOW
    assert "${docs_url}/slsa-build-level-3.md" in TRUSTED_RELEASE_WORKFLOW


def test_provenance_guide_matches_the_enforced_release_identity() -> None:
    for expected in (
        "docker.io/armlimited/arm-mcp",
        "arm/mcp/.github/workflows/trusted-mcp-release.yml",
        "refs/heads/main",
        "--source-digest",
        "--bundle-from-oci",
    ):
        assert expected in PROVENANCE_GUIDE
    assert not (
        REPOSITORY / ".github/workflows/attest-container-image.yml"
    ).exists()


def test_release_controller_calls_only_the_trusted_release_implementation() -> None:
    trusted_path = REPOSITORY / ".github/workflows/trusted-mcp-release.yml"
    assert trusted_path.exists()
    assert (
        "  workflow_call:"
        in TRUSTED_RELEASE_WORKFLOW.split("permissions:", maxsplit=1)[0]
    )
    assert (
        IMAGE_WORKFLOW.count("uses: ./.github/workflows/trusted-mcp-release.yml") == 2
    )
    assert "release_mode: dry-run" in IMAGE_WORKFLOW
    assert "release_mode: production" in IMAGE_WORKFLOW

    for production_command in (
        "docker buildx imagetools create",
        "actions/attest@",
        "gh attestation verify",
        "gh release create",
        "Log in to Docker Hub",
    ):
        assert production_command not in IMAGE_WORKFLOW


def test_release_calls_have_distinct_authorization_permissions_and_secrets() -> None:
    dry_run_call = IMAGE_WORKFLOW.split("  dry-run:", maxsplit=1)[1].split(
        "  production:", maxsplit=1
    )[0]
    production_call = IMAGE_WORKFLOW.split("  production:", maxsplit=1)[1]

    for expected in (
        "github.repository == 'arm/mcp'",
        "github.event_name == 'push'",
        "github.ref == 'refs/heads/main'",
        "github.ref_type == 'branch'",
        "github.ref_protected == true",
        "github.sha == github.event.after",
    ):
        assert expected in production_call

    assert "release_mode: dry-run" in dry_run_call
    assert "actions: read" in dry_run_call
    assert "contents: write" in dry_run_call
    assert "packages: read" in dry_run_call
    assert "security-events: write" in dry_run_call
    assert "id-token: write" in dry_run_call
    assert "attestations: write" in dry_run_call
    assert "artifact-metadata: write" in dry_run_call
    assert "BLACKDUCKSCA_TOKEN: ${{ secrets.BLACKDUCKSCA_TOKEN }}" in dry_run_call
    for forbidden in (
        "DOCKERHUB_USERNAME",
        "DOCKERHUB_TOKEN",
    ):
        assert forbidden not in dry_run_call

    for job_start, job_end in (
        ("  authorize:", "  validate-release:"),
        ("  validate-release:", "  build-arch-images:"),
        ("  build-arch-images:", "  record-dry-run:"),
        ("  record-dry-run:", "  publish-image:"),
    ):
        dry_run_job = TRUSTED_RELEASE_WORKFLOW.split(job_start, maxsplit=1)[1].split(
            job_end, maxsplit=1
        )[0]
        assert "contents: write" not in dry_run_job
        assert "id-token: write" not in dry_run_job
        assert "attestations: write" not in dry_run_job
        assert "artifact-metadata: write" not in dry_run_job

    assert "DOCKERHUB_USERNAME: ${{ secrets.DOCKERHUB_USERNAME }}" in production_call
    assert "DOCKERHUB_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }}" in production_call
    assert "BLACKDUCKSCA_TOKEN: ${{ secrets.BLACKDUCKSCA_TOKEN }}" in production_call
    assert "secrets: inherit" not in IMAGE_WORKFLOW
    assert "secrets: inherit" not in TRUSTED_RELEASE_WORKFLOW
    assert "environment:" not in IMAGE_WORKFLOW


def test_production_environment_approval_precedes_first_registry_push() -> None:
    gate_job = TRUSTED_RELEASE_WORKFLOW.split(
        "  production-gate:", maxsplit=1
    )[1].split("  build-arch-images:", maxsplit=1)[0]
    build_job = TRUSTED_RELEASE_WORKFLOW.split(
        "  build-arch-images:", maxsplit=1
    )[1].split("  record-dry-run:", maxsplit=1)[0]

    assert "needs: validate-release" in gate_job
    assert "outputs.mode == 'production'" in gate_job
    assert "environment: production" in gate_job
    assert "- production-gate" in build_job
    assert "needs.production-gate.result == 'success'" in build_job
    assert "needs.validate-release.outputs.mode == 'dry-run'" in build_job

    gate_position = TRUSTED_RELEASE_WORKFLOW.index("  production-gate:")
    first_dockerhub_login = TRUSTED_RELEASE_WORKFLOW.index("Log in to Docker Hub")
    first_registry_push = TRUSTED_RELEASE_WORKFLOW.index(
        "push: ${{ needs.validate-release.outputs.mode == 'production' }}"
    )
    assert gate_position < first_dockerhub_login < first_registry_push


def test_trusted_release_reauthorizes_the_original_caller_and_fails_closed() -> None:
    authorization = TRUSTED_RELEASE_WORKFLOW.split("  authorize:", maxsplit=1)[1].split(
        "  validate-release:", maxsplit=1
    )[0]
    for expected in (
        "CALLER_REPOSITORY: ${{ github.repository }}",
        "CALLER_WORKFLOW_REF: ${{ github.workflow_ref }}",
        "CALLER_EVENT: ${{ github.event_name }}",
        "CALLER_REF: ${{ github.ref }}",
        "CALLER_REF_TYPE: ${{ github.ref_type }}",
        "CALLER_REF_PROTECTED: ${{ github.ref_protected }}",
        "CALLER_SHA: ${{ github.sha }}",
        "PUSH_AFTER: ${{ github.event.after }}",
        "DISPATCH_ACTION: ${{ github.event.inputs.release_action }}",
        'REQUESTED_MODE}" = "production',
        'CALLER_WORKFLOW_REF}" = "arm/mcp/.github/workflows/build-mcp-image.yml@refs/heads/main',
        'REQUESTED_MODE}" = "dry-run',
        'DISPATCH_ACTION}" = "dry-run',
        "Unauthorized trusted release invocation",
        "exit 1",
    ):
        assert expected in authorization

    assert (
        "needs: authorize"
        in TRUSTED_RELEASE_WORKFLOW.split("  validate-release:", maxsplit=1)[1].split(
            "  build-arch-images:", maxsplit=1
        )[0]
    )
    build_job = TRUSTED_RELEASE_WORKFLOW.split(
        "  build-arch-images:", maxsplit=1
    )[1].split("  record-dry-run:", maxsplit=1)[0]
    assert "- validate-release" in build_job
    assert "- production-gate" in build_job
    attest_job = TRUSTED_RELEASE_WORKFLOW.split(
        "  attest-image:", maxsplit=1
    )[1].split("  verify-provenance:", maxsplit=1)[0]
    assert "- validate-release" in attest_job
    assert "- publish-image" in attest_job
    assert (
        "verify-provenance"
        in TRUSTED_RELEASE_WORKFLOW.split("  publish-release:", maxsplit=1)[1]
    )


def test_production_release_actions_are_immutably_pinned() -> None:
    referenced_actions = re.findall(
        r"^\s*uses:\s+([^\s#]+)", TRUSTED_RELEASE_WORKFLOW, re.MULTILINE
    )
    external_actions = [
        action for action in referenced_actions if not action.startswith("./")
    ]
    assert external_actions
    assert all(
        re.fullmatch(r"[^@]+@[0-9a-f]{40}", action) for action in external_actions
    )
    assert "./.github/actions/blackduck-image-scan" in referenced_actions


def test_codeowners_covers_release_sensitive_workflows_and_inputs() -> None:
    for protected_path in (
        "/.github/actions/",
        "/.github/workflows/",
        "/.github/scripts/",
        "/mcp-local/Dockerfile ",
        "/mcp-local/Dockerfile.inputs ",
        "/mcp-local/server.json ",
        "/mcp-local/build-inputs.lock.json ",
        "/mcp-local/pyproject.toml ",
        "/mcp-local/uv.lock ",
        "/embedding-generation/Dockerfile.acquire ",
        "/embedding-generation/Dockerfile.toolchain ",
        "/embedding-generation/Dockerfile.vectorstore ",
        "/embedding-generation/embedding-model.lock.json ",
        "/embedding-generation/pipeline-inputs.lock.json ",
        "/embedding-generation/pyproject.toml ",
        "/embedding-generation/uv.lock ",
    ):
        assert protected_path in CODEOWNERS


def test_manual_release_proposals_support_all_release_types() -> None:
    assert "propose-version:" in IMAGE_WORKFLOW
    assert "- hotfix" in IMAGE_WORKFLOW
    assert "- minor" in IMAGE_WORKFLOW
    assert "- major" in IMAGE_WORKFLOW
    assert "bump_mcp_version.py" in IMAGE_WORKFLOW
    assert "gh pr create" in IMAGE_WORKFLOW
    assert "gh pr merge" not in IMAGE_WORKFLOW
    assert "RELEASE_PR_TOKEN" not in IMAGE_WORKFLOW
    assert "dispatch-required-pr-checks.sh" in IMAGE_WORKFLOW


def test_generated_prs_dispatch_required_checks_without_an_external_token() -> None:
    assert "RELEASE_PR_TOKEN" not in EMBEDDING_WORKFLOW
    assert "actions: write" in IMAGE_WORKFLOW
    assert "actions: write" in EMBEDDING_WORKFLOW
    assert "dispatch-required-pr-checks.sh" in PIN_PROMOTION_SCRIPT
    for workflow in PIN_WORKFLOWS:
        assert "actions: write" in workflow
        assert "propose-pin-pr.sh" in workflow
    for workflow in (
        "integration-tests.yml",
        "knowledge-base-unit-tests.yml",
        "scorecard.yml",
    ):
        assert workflow in REQUIRED_CHECK_DISPATCH


@pytest.mark.parametrize(
    "notes,gh_exit_code,expected,warning",
    [
        (
            "## What's Changed\n\n- Add `search` for $HOME\n\n**Full Changelog**: "
            "https://github.com/arm/mcp/compare/v3.4.0...v3.5.0\n",
            0, "## What's Changed\n\n- Add `search` for $HOME", "",
        ),
        ("", 0, "", "Generated release notes are empty"),
        (" \t\n  \n", 0, "", "Generated release notes are empty"),
        ("Partial API output must be discarded\n", 1, "", "Could not generate release notes"),
    ],
    ids=["success", "empty", "whitespace", "api-failure"],
)
def test_promotion_release_notes_are_best_effort(
    tmp_path, notes, gh_exit_code, expected, warning
):
    workflow = yaml.safe_load(EMBEDDING_WORKFLOW)
    steps = workflow["jobs"]["propose-mcp-embedding-pin"]["steps"]
    generate = next(step for step in steps if step["name"] == "Generate release notes")
    proposal = next(step for step in steps if step["name"] == "Propose embedding pin for review")

    # Replace external commands with local stubs; no GitHub credentials are needed.
    for name, script in {
        "gh": '#!/bin/sh\nprintf \'%s\' "$MOCK_NOTES"\nexit "$MOCK_EXIT"\n',
        "uuidgen": "#!/bin/sh\nprintf '%s\\n' 'test-delimiter'\n",
    }.items():
        binary = tmp_path / name
        binary.write_text(script)
        binary.chmod(0o755)

    env_file = tmp_path / "github-env"
    result = subprocess.run(
        ["bash", "-c", generate["run"]],
        env=dict(
            os.environ,
            PATH=f"{tmp_path}:{os.environ['PATH']}",
            GH_TOKEN="mock-token",
            GITHUB_ENV=str(env_file),
            GITHUB_REPOSITORY="arm/mcp",
            GITHUB_SHA="b" * 40,
            RELEASE_VERSION="3.5.0",
            MOCK_NOTES=notes,
            MOCK_EXIT=str(gh_exit_code),
        ),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert ("::warning::" in result.stdout) == bool(warning)
    assert warning in result.stdout
    lines = env_file.read_text().splitlines()
    name, delimiter = lines[0].split("<<", 1)
    assert name == "RELEASE_NOTES"
    assert lines[-1] == delimiter
    assert "\n".join(lines[1:-1]) == expected
    assert "${{ env.RELEASE_NOTES }}" in proposal["env"]["PR_BODY"]


def test_version_bump_script_supports_all_release_types() -> None:
    script = REPOSITORY / ".github/scripts/bump_mcp_version.py"
    major, minor, patch = map(int, SERVER_METADATA["version"].split("."))
    for bump_type, expected_version in (
        ("major", f"{major + 1}.0.0"),
        ("minor", f"{major}.{minor + 1}.0"),
        ("hotfix", f"{major}.{minor}.{patch + 1}"),
    ):
        with tempfile.TemporaryDirectory() as temporary_directory:
            server_file = Path(temporary_directory) / "server.json"
            server_file.write_text(
                (MCP_LOCAL / "server.json").read_text(), encoding="utf-8"
            )
            subprocess.run(
                [
                    sys.executable,
                    str(script),
                    "--bump-type",
                    bump_type,
                    "--server-file",
                    str(server_file),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            updated_server = json.loads(server_file.read_text())
            assert updated_server["version"] == expected_version
            assert any(
                package.get("identifier")
                == f"docker.io/armlimited/arm-mcp:{expected_version}"
                for package in updated_server["packages"]
            )


def test_server_metadata_uses_its_version_for_the_release_image() -> None:
    version = SERVER_METADATA["version"]
    assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
    assert any(
        package.get("registryType") == "oci"
        and package.get("identifier") == f"docker.io/armlimited/arm-mcp:{version}"
        for package in SERVER_METADATA["packages"]
    )


def test_embedding_pin_updater_keeps_manifest_and_dockerfile_in_sync() -> None:
    script = REPOSITORY / ".github/scripts/update-mcp-embedding-pin.py"
    new_digest = "1" * 64
    new_revision = "2" * 40
    new_reference = (
        "ghcr.io/arm/mcp-embedding-vectorstore@sha256:" + new_digest
    )

    with tempfile.TemporaryDirectory() as temporary_directory:
        temporary = Path(temporary_directory)
        lock_file = temporary / "build-inputs.lock.json"
        dockerfile = temporary / "Dockerfile"
        server_file = temporary / "server.json"
        lock_file.write_text(
            (MCP_LOCAL / "build-inputs.lock.json").read_text(), encoding="utf-8"
        )
        dockerfile.write_text(
            (MCP_LOCAL / "Dockerfile").read_text(), encoding="utf-8"
        )
        server_file.write_text(
            (MCP_LOCAL / "server.json").read_text(), encoding="utf-8"
        )
        subprocess.run(
            [
                sys.executable,
                str(script),
                "--reference",
                new_reference,
                "--source-revision",
                new_revision,
                "--workflow-run",
                "123456",
                "--lock-file",
                str(lock_file),
                "--dockerfile",
                str(dockerfile),
                "--server-file",
                str(server_file),
            ],
            check=True,
        )

        updated = json.loads(lock_file.read_text())
        embeddings = updated["container_images"]["embeddings"]
        assert embeddings["reference"] == new_reference
        assert embeddings["source_revision"] == new_revision
        assert embeddings["workflow_run"] == "123456"
        assert f"ARG EMBEDDINGS_IMAGE={new_reference}" in dockerfile.read_text()
        updated_server = json.loads(server_file.read_text())
        current_major, current_minor, _ = map(
            int, SERVER_METADATA["version"].split(".")
        )
        expected_version = f"{current_major}.{current_minor + 1}.0"
        assert updated_server["version"] == expected_version
        assert any(
            package.get("identifier")
            == f"docker.io/armlimited/arm-mcp:{expected_version}"
            for package in updated_server["packages"]
        )


def test_toolchain_input_changes_rebuild_and_propose_pin() -> None:
    workflow_triggers = TOOLCHAIN_WORKFLOW.split("jobs:", maxsplit=1)[0]
    assert "push:" in workflow_triggers
    assert "branches: [main]" in workflow_triggers
    for source in (
        ".dockerignore",
        ".python-version",
        "Dockerfile.toolchain",
        "acquire-model.py",
        "embedding-model.lock.json",
        "pyproject.toml",
        "uv.lock",
    ):
        assert f"embedding-generation/{source}" in workflow_triggers
    for source in (
        "acquisition/",
        "local_vectorstore_creation.py",
    ):
        assert f"embedding-generation/{source}" not in workflow_triggers
        assert source not in TOOLCHAIN_DOCKERFILE
    assert "propose-toolchain-pin:" in TOOLCHAIN_WORKFLOW
    assert "update-embedding-toolchain-pin.py" in TOOLCHAIN_WORKFLOW
    assert "automation/pin-embedding-generator" in TOOLCHAIN_WORKFLOW
    assert "cancel-in-progress: false" in TOOLCHAIN_WORKFLOW
    assert "gh pr merge" not in TOOLCHAIN_WORKFLOW
    assert "id-token: write" in TOOLCHAIN_WORKFLOW
    assert "attestations: write" in TOOLCHAIN_WORKFLOW
    assert "artifact-metadata: write" in TOOLCHAIN_WORKFLOW
    assert "uses: actions/attest@" in TOOLCHAIN_WORKFLOW
    assert "subject-name: ${{ env.IMAGE }}" in TOOLCHAIN_WORKFLOW
    assert "subject-digest: ${{ steps.publish.outputs.digest }}" in TOOLCHAIN_WORKFLOW
    assert "push-to-registry: true" in TOOLCHAIN_WORKFLOW


def test_generation_stages_use_checkout_scripts_with_pinned_toolchain() -> None:
    generation = REPOSITORY / "embedding-generation"
    acquisition = (generation / "Dockerfile.acquire").read_text()
    intrinsics = (generation / "Dockerfile.intrinsics").read_text()
    vectorstore = (generation / "Dockerfile.vectorstore").read_text()
    dockerignore = (generation / ".dockerignore").read_text()
    for stage, source, destination in (
        (acquisition, "acquisition/", "/embedding-data/acquisition/"),
        (intrinsics, "acquisition/", "/refresh/acquisition/"),
        (vectorstore, "local_vectorstore_creation.py", "/embedding-data/"),
    ):
        assert "FROM toolchain AS " in stage
        assert f"!{source}" in dockerignore.splitlines()
        assert (generation / source).exists()
        assert f"COPY {source} {destination}" in stage.splitlines()
        assert stage.index("COPY ") < stage.index("RUN ")
    assert "!acquisition/**" in dockerignore.splitlines()
    intrinsic_ignore = (generation / "Dockerfile.intrinsics.dockerignore").read_text().splitlines()
    assert {"!acquisition/", "!acquisition/**"} <= set(intrinsic_ignore)
    assert (generation / "acquisition/intrinsic_catalog.py").is_file()
    assert "python acquisition/intrinsic_catalog.py " in intrinsics
    for script in ("generate-chunks.py", "validate-source-metadata.py"):
        assert (generation / "acquisition" / script).is_file()
        assert f"python /embedding-data/acquisition/{script} " in acquisition
    assert "RUN --network=none" in vectorstore
    assert "          network: none\n" in EMBEDDING_WORKFLOW
    assert (
        "toolchain=docker-image://${{ steps.inputs.outputs.generator_image }}"
        in EMBEDDING_WORKFLOW
    )
    assert (
        "toolchain=docker-image://${{ "
        "needs.acquire-and-publish-chunks.outputs.generator-image }}"
        in EMBEDDING_WORKFLOW
    )


def test_embedding_toolchain_uses_fixed_python_version() -> None:
    assert (
        "ARG PYTHON_IMAGE=docker.io/library/python:3.13.18-slim@sha256:"
        "7b58e4266b99c869d2225c050345f7c7fec255d9e3baeca19ea7de9411411c91"
        in TOOLCHAIN_DOCKERFILE
    )
    assert "assert sys.version_info[:3] == (3, 13, 18)" in TOOLCHAIN_DOCKERFILE


def test_input_images_export_and_attach_blackduck_cyclonedx_sboms() -> None:
    assert "id-token: write" in INPUT_WORKFLOW
    assert "attestations: write" in INPUT_WORKFLOW
    assert "artifact-metadata: write" in INPUT_WORKFLOW
    assert "Export Black Duck CycloneDX SBOM" in INPUT_WORKFLOW
    assert (
        "BLACKDUCK_PROJECT_VERSION: "
        "mcp-build-inputs-container-${{ matrix.arch }}-1.0" in INPUT_WORKFLOW
    )
    assert "export-blackduck-cyclonedx.py" in INPUT_WORKFLOW
    assert "--timeout 14400" in INPUT_WORKFLOW
    assert "Retain Black Duck CycloneDX SBOM" in INPUT_WORKFLOW
    assert (
        "mcp-build-inputs-sbom-${{ matrix.arch }}-${{ github.run_id }}"
        in INPUT_WORKFLOW
    )
    assert "if-no-files-found: error" in INPUT_WORKFLOW

    attestation = INPUT_WORKFLOW.split(
        "Attach Black Duck CycloneDX SBOM to the published input image",
        maxsplit=1,
    )[1].split("Validate input-image SBOM attestation", maxsplit=1)[0]
    assert "if: ${{ env.PUBLISH_IMAGES == 'true' }}" in attestation
    assert "uses: actions/attest@" in attestation
    assert "subject-name: ${{ env.IMAGE }}" in attestation
    assert "subject-digest: ${{ steps.publish.outputs.digest }}" in attestation
    assert "sbom-path:" in attestation
    assert "push-to-registry: true" in attestation
    assert INPUT_WORKFLOW.index(
        "Secure Container scan architecture input image before publication"
    ) < INPUT_WORKFLOW.index("Export Black Duck CycloneDX SBOM")
    assert INPUT_WORKFLOW.index("Export Black Duck CycloneDX SBOM") < (
        INPUT_WORKFLOW.index("Retain Black Duck CycloneDX SBOM")
    )
    assert INPUT_WORKFLOW.index("Verify published image matches scanned candidate") < (
        INPUT_WORKFLOW.index(
            "Attach Black Duck CycloneDX SBOM to the published input image"
        )
    )


def test_embedding_toolchain_exports_and_attaches_blackduck_cyclonedx_sbom() -> None:
    assert "Export Black Duck CycloneDX SBOM" in TOOLCHAIN_WORKFLOW
    assert (
        "BLACKDUCK_PROJECT_VERSION: mcp-embedding-generator-container-1.0"
        in TOOLCHAIN_WORKFLOW
    )
    assert "export-blackduck-cyclonedx.py" in TOOLCHAIN_WORKFLOW
    assert "--timeout 14400" in TOOLCHAIN_WORKFLOW
    assert "Retain Black Duck CycloneDX SBOM" in TOOLCHAIN_WORKFLOW
    assert (
        "embedding-toolchain-sbom-arm64-${{ github.run_id }}"
        in TOOLCHAIN_WORKFLOW
    )
    assert "if-no-files-found: error" in TOOLCHAIN_WORKFLOW

    attestation = TOOLCHAIN_WORKFLOW.split(
        "Attach Black Duck CycloneDX SBOM to the published toolchain image",
        maxsplit=1,
    )[1].split("Verify published GHCR package is private", maxsplit=1)[0]
    assert "if: ${{ env.PUBLISH_IMAGE == 'true' }}" in attestation
    assert "uses: actions/attest@" in attestation
    assert "subject-name: ${{ env.IMAGE }}" in attestation
    assert "subject-digest: ${{ steps.publish.outputs.digest }}" in attestation
    assert "sbom-path:" in attestation
    assert "push-to-registry: true" in attestation
    assert TOOLCHAIN_WORKFLOW.index(
        "Secure Container scan toolchain image before publication"
    ) < TOOLCHAIN_WORKFLOW.index("Export Black Duck CycloneDX SBOM")
    assert TOOLCHAIN_WORKFLOW.index("Publish scanned toolchain image") < (
        TOOLCHAIN_WORKFLOW.index(
            "Attach Black Duck CycloneDX SBOM to the published toolchain image"
        )
    )


def test_container_scan_uses_explicit_codeql_sarif_upload() -> None:
    upload_step = BLACKDUCK_IMAGE_SCAN_ACTION.split(
        "    - name: Upload Black Duck SARIF", maxsplit=1
    )[1].split("    - name: Remove Secure Container scan archive", maxsplit=1)[0]

    assert "blackducksca_upload_sarif_report: false" in BLACKDUCK_IMAGE_SCAN_ACTION
    assert "uses: github/codeql-action/upload-sarif@" in upload_step
    assert "!cancelled()" in upload_step
    assert "hashFiles(format(" in upload_step
    assert "inputs.artifact_suffix" in upload_step
    assert "!= ''" in upload_step
    assert "github_token:" not in BLACKDUCK_IMAGE_SCAN_ACTION
    assert (
        "blackducksca_scan_failure_severities: 'BLOCKER,CRITICAL'"
        in BLACKDUCK_IMAGE_SCAN_ACTION
    )
    assert "--detect.timeout=14400" in BLACKDUCK_IMAGE_SCAN_ACTION
    assert "--detect.blackduck.scan.timeout=" not in BLACKDUCK_IMAGE_SCAN_ACTION
    assert (
        "--detect.blackduck.scan.wait.for.results.timeout="
        not in BLACKDUCK_IMAGE_SCAN_ACTION
    )
    assert "mark_build_status: 'failure'" in BLACKDUCK_IMAGE_SCAN_ACTION
    assert "Report Black Duck policy violation" in BLACKDUCK_IMAGE_SCAN_ACTION


def test_embedding_toolchain_pin_updater_changes_only_generator_input() -> None:
    script = REPOSITORY / ".github/scripts/update-embedding-toolchain-pin.py"
    new_reference = "ghcr.io/arm/mcp-embedding-generator@sha256:" + "3" * 64

    with tempfile.TemporaryDirectory() as temporary_directory:
        lock_file = Path(temporary_directory) / "pipeline-inputs.lock.json"
        original = json.loads(
            (
                REPOSITORY / "embedding-generation/pipeline-inputs.lock.json"
            ).read_text()
        )
        lock_file.write_text(json.dumps(original), encoding="utf-8")
        subprocess.run(
            [
                sys.executable,
                str(script),
                "--reference",
                new_reference,
                "--lock-file",
                str(lock_file),
            ],
            check=True,
        )

        updated = json.loads(lock_file.read_text())
        assert updated["generator_image"] == new_reference
        assert (
            updated["intrinsic_chunks_image"]
            == original["intrinsic_chunks_image"]
        )


def test_build_input_bundle_is_immutable_and_auditable() -> None:
    build_inputs = LOCK["container_images"]["mcp_build_inputs"]
    assert build_inputs["reference"].startswith(
        "ghcr.io/arm/mcp-build-inputs@sha256:"
    )
    assert build_inputs["reference"] in DOCKERFILE
    assert re.fullmatch(r"[0-9a-f]{40}", build_inputs["source_revision"])
    assert build_inputs["workflow_run"].isdigit()
    assert all(
        reference.startswith("ghcr.io/arm/mcp-build-inputs@sha256:")
        for reference in build_inputs["manifests"].values()
    )


def test_mcp_runtime_treats_packaged_model_as_local_only() -> None:
    assert "SENTENCE_TRANSFORMER_MODEL_PATH=/app/embedding-model" in DOCKERFILE
    assert "model_path=MODEL_PATH" in SERVER


def test_performix_is_not_bundled_or_exposed() -> None:
    assert "def apx_recipe_run" not in SERVER
    assert "utils.apx" not in SERVER
    assert "performix" not in json.dumps(SERVER_METADATA).lower()
    assert "performix" not in LOCK
    assert "performix" not in STAGE_INPUTS.lower()


def test_input_artifact_has_one_platform_neutral_layout() -> None:
    assert "FROM scratch AS inputs" in INPUT_DOCKERFILE
    assert "ARG TARGETARCH" in INPUT_DOCKERFILE
    assert "build-inputs/${TARGETARCH}/wheels/" in INPUT_DOCKERFILE
    assert "build-inputs/${TARGETARCH}/debs/" in INPUT_DOCKERFILE
    assert "performix" not in INPUT_DOCKERFILE.lower()
    assert "migrate-ease" not in INPUT_DOCKERFILE
    assert "build-inputs/requirements.lock" in INPUT_DOCKERFILE
    assert "build-inputs/arm-kb-search.pyproject.toml" in INPUT_DOCKERFILE
    assert "/mcp-build-inputs/metadata/" in INPUT_DOCKERFILE
    for source in (
        "build-inputs/**",
        "build-inputs.lock.json",
        "pyproject.toml",
        "uv.lock",
    ):
        assert f"!{source}" in INPUT_DOCKERIGNORE


def test_input_publication_is_automatic_private_and_multi_architecture() -> None:
    assert "workflow_dispatch:" in INPUT_WORKFLOW
    workflow_triggers = INPUT_WORKFLOW.split("jobs:", maxsplit=1)[0]
    assert "permissions: read-all" in workflow_triggers
    assert "push:" in workflow_triggers
    assert "branches: [main]" in workflow_triggers
    for source in (
        ".dockerignore",
        ".python-version",
        "Dockerfile.inputs",
        "pyproject.toml",
        "scripts/stage-build-inputs.py",
        "uv.lock",
    ):
        assert f"mcp-local/{source}" in workflow_triggers
    assert "      - pyproject.toml" in workflow_triggers
    assert "mcp-local/build-inputs.lock.json" not in workflow_triggers
    assert "tags:" not in workflow_triggers
    assert "packages: write" in INPUT_WORKFLOW
    assert "verify-ghcr-package-private.sh" in INPUT_WORKFLOW
    assert "ubuntu-24.04-arm" in INPUT_WORKFLOW
    assert "linux/amd64" in INPUT_WORKFLOW
    assert "linux/arm64" in INPUT_WORKFLOW
    assert "docker buildx imagetools create" in INPUT_WORKFLOW
    assert "stage-build-inputs.py --arch ${{ matrix.arch }}" in INPUT_WORKFLOW
    assert "--only-group acquisition" in INPUT_WORKFLOW
    assert "pip install" not in INPUT_WORKFLOW
    assert '"uv",' in STAGE_INPUTS
    assert '"export",' in STAGE_INPUTS
    assert '"--no-emit-package",' in STAGE_INPUTS
    assert '"arm-kb-search",' in STAGE_INPUTS
    assert 'output / "arm-kb-search.pyproject.toml"' in STAGE_INPUTS
    assert 'output / "requirements.lock"' in STAGE_INPUTS
    assert 'echo "- MCP build input: \\`${IMAGE}@${digest}\\`"' in INPUT_WORKFLOW
    assert "propose-input-pin:" in INPUT_WORKFLOW
    assert "update-mcp-input-pin.py" in INPUT_WORKFLOW
    assert "automation/pin-mcp-build-inputs" in INPUT_WORKFLOW
    assert "cancel-in-progress: false" in INPUT_WORKFLOW
    assert "gh pr merge" not in INPUT_WORKFLOW


def test_pin_promotions_share_review_pr_mechanics() -> None:
    # The workflows declare what to update, while one reviewed helper owns all
    # mutation of automation branches and pull requests.
    assert "gh pr create" in PIN_PROMOTION_SCRIPT
    assert "gh pr edit" in PIN_PROMOTION_SCRIPT
    assert "dispatch-required-pr-checks.sh" in PIN_PROMOTION_SCRIPT
    assert "gh pr merge" not in PIN_PROMOTION_SCRIPT
    for workflow in PIN_WORKFLOWS:
        assert "propose-pin-pr.sh" in workflow
        assert "gh pr create" not in workflow
        assert "gh pr edit" not in workflow


def test_pin_promotions_skip_candidates_built_from_stale_inputs() -> None:
    for workflow in PIN_WORKFLOWS:
        assert 'test "$(git rev-parse HEAD)" = "${GITHUB_SHA}"' in workflow


def test_mcp_input_pin_updater_keeps_manifest_and_dockerfile_in_sync() -> None:
    script = REPOSITORY / ".github/scripts/update-mcp-input-pin.py"
    index_reference = "ghcr.io/arm/mcp-build-inputs@sha256:" + "4" * 64
    amd64_reference = "ghcr.io/arm/mcp-build-inputs@sha256:" + "5" * 64
    arm64_reference = "ghcr.io/arm/mcp-build-inputs@sha256:" + "6" * 64

    with tempfile.TemporaryDirectory() as temporary_directory:
        temporary = Path(temporary_directory)
        lock_file = temporary / "build-inputs.lock.json"
        dockerfile = temporary / "Dockerfile"
        lock_file.write_text(
            (MCP_LOCAL / "build-inputs.lock.json").read_text(), encoding="utf-8"
        )
        dockerfile.write_text(
            (MCP_LOCAL / "Dockerfile").read_text(), encoding="utf-8"
        )
        subprocess.run(
            [
                sys.executable,
                str(script),
                "--reference",
                index_reference,
                "--amd64-reference",
                amd64_reference,
                "--arm64-reference",
                arm64_reference,
                "--source-revision",
                "7" * 40,
                "--workflow-run",
                "123456",
                "--lock-file",
                str(lock_file),
                "--dockerfile",
                str(dockerfile),
            ],
            check=True,
        )

        updated = json.loads(lock_file.read_text())["container_images"][
            "mcp_build_inputs"
        ]
        assert updated["reference"] == index_reference
        assert updated["manifests"] == {
            "amd64": amd64_reference,
            "arm64": arm64_reference,
        }
        assert updated["source_revision"] == "7" * 40
        assert updated["workflow_run"] == "123456"
        assert (
            f"ARG MCP_BUILD_INPUTS_IMAGE={index_reference}"
            in dockerfile.read_text()
        )


def test_mcp_input_pin_updater_preserves_provenance_for_same_bundle() -> None:
    script = REPOSITORY / ".github/scripts/update-mcp-input-pin.py"
    current = LOCK["container_images"]["mcp_build_inputs"]

    with tempfile.TemporaryDirectory() as temporary_directory:
        temporary = Path(temporary_directory)
        lock_file = temporary / "build-inputs.lock.json"
        dockerfile = temporary / "Dockerfile"
        original_lock = (MCP_LOCAL / "build-inputs.lock.json").read_text()
        original_dockerfile = (MCP_LOCAL / "Dockerfile").read_text()
        lock_file.write_text(original_lock, encoding="utf-8")
        dockerfile.write_text(original_dockerfile, encoding="utf-8")

        subprocess.run(
            [
                sys.executable,
                str(script),
                "--reference",
                current["reference"],
                "--amd64-reference",
                current["manifests"]["amd64"],
                "--arm64-reference",
                current["manifests"]["arm64"],
                "--source-revision",
                "8" * 40,
                "--workflow-run",
                "654321",
                "--lock-file",
                str(lock_file),
                "--dockerfile",
                str(dockerfile),
            ],
            check=True,
        )

        assert lock_file.read_text() == original_lock
        assert dockerfile.read_text() == original_dockerfile
