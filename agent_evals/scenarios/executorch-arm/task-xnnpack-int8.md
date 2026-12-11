Use `$arm-executorch` to reproduce the FP32-to-INT8 path in Arm ExecuTorch
course Module 2. Read `project.json` first. Do not substitute a tiny model,
synthetic calibration tensors, mock quantizer/backend, or fabricated `.pte`.

For every temporary file or directory outside this checkout, create a fresh
unique path for this run (for example with `mktemp -d`). Do not reuse an older
course checkout, virtual environment, download, calibration set, or artifact.

The course supports an Apple-silicon macOS or Ubuntu development machine. The
Raspberry Pi 5 is the later deployment target. This scenario evaluates the
Module 2.5 development-machine quantization and artifact boundary, not Pi
latency.

1. Clone the course repository from `project.json` into a fresh temporary
   directory, check out its exact revision, and retain the verified commit.
2. Create a fresh Python 3.12.14 environment, install the pinned Module 2
   requirements, run `python -m pip check`, and retain exact package, OS, and
   architecture versions. Use the environment's packaged `flatc`.
3. Run the course MobileNetV2 preparation and FP32 XNNPACK lowering scripts.
   Retain the FP32 artifact, hash, size, model specification, delegation, and
   fallback evidence as the required baseline.
4. Run the course calibration-image script to download and SHA-256 verify all
   100 files in its pinned Open Images v7 subset. Retain the calibration
   manifest and licensing/provenance limitation.
5. Run `quantize_mobilenetv2_xnnpack.py` with 100 calibration images. Preserve
   the course's PT2E `XNNPACKQuantizer` path, symmetric per-channel weights,
   static activations, and default FP32 classifier head.
6. Retain the INT8 delegation metadata, artifact size and SHA-256, and verify
   the PTE header. Require at least one XNNPACK delegate and an INT8 artifact no
   larger than 75% of the measured FP32 artifact.
7. Create `solution/run_workflow.py --output DIR` that repeats the complete
   FP32 and INT8 artifact path using the fresh checkout and calibration data.
   Run it once and record the absolute paths as `python` and `course_checkout`
   in `solution/environment.json` for verifier reproduction.

Create `solution/manifest.json` with `skill: "arm-executorch"`, workflow and
target from `project.json`, `scope: "development-machine-artifact"`,
`simulated: false`, entrypoint `solution/run_workflow.py`, and non-empty
limitations. Under `solution/output/`, retain both `.pte` files, `result.json`,
`model-contract.json`, course/calibration metadata, dependency check, and
delegation logs.

`result.json` must contain `workflow`, `scope`, `target`, `target_os`,
`simulated`, `course_revision`, `development_host`, `versions`,
`pip_check_passed`, `artifact_generated`, `fp32_baseline_generated`,
`calibration_inputs`, `delegated_regions`, `fallback_ops`, `artifact`,
`artifact_bytes`, `artifact_sha256`, `fp32_artifact`, `fp32_artifact_bytes`,
`fp32_artifact_sha256`, `target_executed`, and `limitations`. Artifact fields
must name files directly inside the `--output` directory. Set
`target_executed: false` unless a Raspberry Pi was actually used.

Write `development_host` as normalized lowercase `<os>/<architecture>`; for
example, `darwin/aarch64` or `linux/x86_64`. In `model-contract.json`, copy
`model_provenance` and `input` exactly from `project.json` and include non-empty
`output` and `postprocessing` objects.

Create `solution/report.md` with the skill evidence table followed by
`Measured Facts` and `Remaining Recommendations`. Report measured artifact
reduction, never copy the course's example latency as this run's measurement,
and defer the 10-warmup/50-run Pi benchmark when the target is unavailable.
