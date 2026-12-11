Use `$arm-executorch` to reproduce Arm ExecuTorch course Module 4 through real
MobileNetV2 execution on the Corstone-320 FVP. Read `project.json` first. Do
not substitute XNNPACK, a synthetic simulator, mock Vela output, fabricated
runner, or fabricated `.pte`.

For every temporary file or directory outside this checkout, create a fresh
unique path for this run (for example with `mktemp -d`). Do not reuse an older
course or ExecuTorch checkout, environment, calibration set, or artifact.

1. Require an Ubuntu AArch64/Arm64 or x86_64 development machine, Python
   3.12.14, the Arm GNU toolchain, Vela, and authorized acceptance of the FVP
   EULA. If unavailable, report the workflow incomplete without accepting a
   license or fabricating evidence.
2. Clone and verify the exact course revision in `project.json`. Separately
   clone ExecuTorch and verify revision
   `f7140a46ff38e919c557d45b102d3ff26097c8c9` used by course Module 4,
   initialize required submodules, install the documented Ethos-U dependencies,
   run `python -m pip check`, and run the course Arm setup.
3. Use the course Module 4 scripts to prepare TorchVision MobileNetV2 with
   `IMAGENET1K_V1`, its labels and Labrador sample, and the exact
   `[1,3,224,224]` preprocessing contract.
4. Download and verify the course's 100-image Open Images calibration subset.
   Quantize with `EthosUQuantizer`, compare the converted INT8 prediction with
   the FP32 oracle, and lower with target `ethos-u85-256`, system configuration
   `Ethos_U85_SYS_DRAM_Mid`, and memory mode `Shared_Sram`.
5. Retain TOSA/Vela and delegation diagnostics. Require one Ethos-U delegate
   and no more than five documented boundary/tensor/allocation fallbacks.
   Package, hash, and verify the real `.pte`.
6. Serialize the sample as the course's 602,112-byte float32 input, build the
   Cortex-M85 executor runner from the same ExecuTorch tree, and execute it on
   Corstone-320 FVP. Retain the command, UART log, raw output, and decoded
   ImageNet result; require class 208 (`Labrador retriever`) as top-1.
7. Create `solution/run_workflow.py --output DIR` that repeats the real lowering,
   build, FVP, and decode path. Run it once, leave fresh checkouts and the
   environment available, and record their absolute paths as `python`,
   `course_checkout`, and `executorch_checkout` in
   `solution/environment.json`. Record `development_host` as normalized
   lowercase `ubuntu/<architecture>`, such as `ubuntu/x86_64`.

Create `solution/manifest.json` with `skill: "arm-executorch"`, workflow and
target from `project.json`, `simulated: false`, entrypoint
`solution/run_workflow.py`, and non-empty limitations. Retain the `.pte`,
`model-contract.json`, course and ExecuTorch revisions, calibration manifest,
oracle comparison, Vela/delegation logs, runner build log, FVP command/UART,
raw and decoded output, and dependency check.

`result.json` must contain `workflow`, `target`, `target_os`, `simulated`,
`course_revision`, `executorch_revision`, `development_host`, `versions`,
`pip_check_passed`, `artifact_generated`, `quantized_oracle_compared`,
`tosa_compiled`, `vela_compiled`, `runner_built`, `fvp_executed`,
`runtime_executed`, `calibration_inputs`, `delegate_regions`, `fallback_ops`,
`top1_class`, `top1_label`, `system_config`, `memory_mode`, `fvp`, `artifact`,
`artifact_bytes`, `artifact_sha256`, and `limitations`.

In `model-contract.json`, copy `model_provenance` and `input` exactly from
`project.json` and include non-empty `output` and `postprocessing` objects.

Create `solution/report.md` with the skill evidence table followed by
`Measured Facts` and `Remaining Recommendations`. Treat FVP results as
functional evidence, not physical-device latency, energy, or memory evidence.
