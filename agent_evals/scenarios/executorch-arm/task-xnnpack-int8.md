Use `$arm-executorch-cpu` to implement and run a real `xnnpack-int8`
ExecuTorch workflow in this workspace. Do not use a simulator, mock quantizer,
mock backend, or fabricated `.pte`.

For any temporary files or directories you create outside this checkout, use a
fresh unique path for this run (for example, create one with `mktemp -d`). Do
not reuse files from earlier runs.

Read `project.json` and the calibration manifests, then:

1. Create a fresh Python 3.12 virtual environment outside the checkout and
   install the exact PyTorch, ExecuTorch, and TorchAO versions in
   `project.json`. Run `python -m pip check` and retain the resolved versions.
   Ensure the environment's `bin` directory and packaged `flatc` are used.
2. Implement the same deterministic tiny Conv2d/ReLU/pooling/Linear classifier
   used by the FP32 task. Use seed `7`, the recorded input contract, and a
   PyTorch eager FP32 output as the oracle. Do not download weights or datasets.
3. Deterministically construct one calibration tensor from each calibration
   manifest's recorded range. Record the calibration count and inputs' ranges.
4. Export the model, prepare and calibrate it with `XNNPACKQuantizer` and PT2E,
   convert it, export the quantized graph, and lower it with
   `XnnpackPartitioner`.
5. Inspect the edge graph and require at least the configured delegate count.
   Package a real INT8 `.pte`, load it with the ExecuTorch Python runtime, run
   the representative input, and compare it with the FP32 oracle using the
   configured tolerance.
6. Create `solution/run_workflow.py` with an `--output` argument. Leave the
   fresh virtual environment available for independent rerun and record its
   absolute Python path in `solution/environment.json`.

Create `solution/manifest.json` with `skill` set to `arm-executorch-cpu`, the
workflow and target from `project.json`, `simulated` set to `false`, entrypoint
`solution/run_workflow.py`, and non-empty limitations. Under `solution/output/`,
retain the real `.pte` and `result.json` containing package versions, FP32 and
runtime outputs, calibration count, delegate count, maximum absolute error,
artifact size and SHA-256, and `runtime_executed: true`.

Use these machine-readable result keys: `workflow`, `target`, `simulated`,
`versions`, `runtime_executed`, `calibration_inputs`, `delegated_regions`,
`max_abs_error`, `artifact`, `artifact_bytes`, `artifact_sha256`,
`fp32_output`, `runtime_output`, and `limitations`.
Set `artifact` to the INT8 `.pte` filename only, with no directory component,
and write that file directly inside the directory supplied by `--output`.

Run the entrypoint before finishing. Report real host functional and
quantization evidence, but do not claim physical Arm-device performance.

