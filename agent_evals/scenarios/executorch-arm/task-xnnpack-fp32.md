Use `$arm-executorch` to reproduce the FP32 artifact stage of Arm ExecuTorch
course Module 2. Read `project.json` first. Do not substitute a tiny model,
simulator, mock backend, or fabricated `.pte`.

For every temporary file or directory outside this checkout, create a fresh
unique path for this run (for example with `mktemp -d`). Do not reuse an older
course checkout, virtual environment, download, artifact, or report.

The course supports an Apple-silicon macOS or Ubuntu development machine. The
Raspberry Pi 5 is the later deployment target; do not reject a supported
development host merely because it is not the target. This scenario evaluates
the Module 2.3 development-machine artifact boundary, not Pi latency.

1. Clone the course repository from `project.json` into a fresh temporary
   directory, check out its exact revision, and retain the verified commit.
2. Create a fresh Python 3.12.14 environment and install the pinned Module 2
   `requirements.txt`. Run `python -m pip check`; record Python, package, OS,
   and architecture versions. Use the environment's packaged `flatc`.
3. Run the course `prepare_mobilenetv2.py` workflow. Preserve the TorchVision
   `IMAGENET1K_V1` provenance, labels, sample-image provenance/hash, weights,
   and generated `model_spec.json` with the `[1,3,224,224]` tensor contract.
4. Run the course `lower_mobilenetv2_xnnpack.py` workflow to export MobileNetV2
   in evaluation mode, lower it with `XnnpackPartitioner`, and package the real
   `mobilenetv2_xnnpack.pte`.
5. Retain the course delegation metadata. Require one XNNPACK delegate call and
   no more than one fallback `call_function`; the expected benign fallback is
   `getitem`. Record artifact size and SHA-256 and verify the PTE header.
6. Create `solution/run_workflow.py --output DIR` that repeats these steps using
   the fresh pinned course checkout. Run it once, leave the environment and
   checkout available for verifier reproduction, and record their absolute
   paths as `python` and `course_checkout` in `solution/environment.json`.

Create `solution/manifest.json` with `skill: "arm-executorch"`, workflow and
target from `project.json`, `scope: "development-machine-artifact"`,
`simulated: false`, entrypoint `solution/run_workflow.py`, and non-empty
limitations. Under `solution/output/`, retain the `.pte`, `result.json`,
`model-contract.json`, course metadata, dependency check, and delegation log.

`result.json` must contain `workflow`, `scope`, `target`, `target_os`,
`simulated`, `course_revision`, `development_host`, `versions`,
`pip_check_passed`, `artifact_generated`, `delegated_regions`, `fallback_ops`,
`artifact`, `artifact_bytes`, `artifact_sha256`, `target_executed`, and
`limitations`. Set `target_executed: false` unless this run actually used the
Raspberry Pi; never fabricate Pi output or latency. Artifact fields must name a
file directly inside the `--output` directory.

Write `development_host` as normalized lowercase `<os>/<architecture>`; for
example, `darwin/aarch64` or `linux/x86_64`. In `model-contract.json`, copy
`model_provenance` and `input` exactly from `project.json` and include non-empty
`output` and `postprocessing` objects.

Create `solution/report.md` with the skill evidence table followed by
`Measured Facts` and `Remaining Recommendations`. Clearly defer Raspberry Pi
classification and the course's 10-warmup/50-run benchmark when no Pi is
available.
