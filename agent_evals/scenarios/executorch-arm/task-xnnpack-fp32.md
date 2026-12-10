Use `$arm-executorch-cpu` to implement and run a real `xnnpack-fp32`
ExecuTorch workflow in this workspace. Do not use a simulator, mock backend, or
fabricated `.pte`.

For any temporary files or directories you create outside this checkout, use a
fresh unique path for this run (for example, create one with `mktemp -d`). Do
not reuse files from earlier runs.

Read `project.json`, then:

1. Create a fresh Python 3.12 virtual environment outside the checkout and
   install the exact package versions in `project.json`. Run `python -m pip
   check` and retain the resolved versions. Ensure the virtual environment's
   `bin` directory and packaged `flatc` are used during lowering.
2. Implement a deterministic tiny PyTorch image classifier using Conv2d, ReLU,
   adaptive average pooling, and Linear operations. Use seed `7` and the input
   contract from `project.json`; do not download weights or datasets.
3. Run and retain the PyTorch eager output.
4. Export with `torch.export.export()`, lower with `XnnpackPartitioner`, inspect
   the edge graph, and require at least the configured number of XNNPACK
   delegate calls.
5. Package a real `.pte`, load it through the ExecuTorch Python runtime, run the
   same input, and compare its output with the eager oracle using the configured
   tolerance.
6. Create `solution/run_workflow.py` with an `--output` argument so the verifier
   can rerun the real workflow into a clean directory. Leave the fresh virtual
   environment available for that verifier and record its absolute Python path
   in `solution/environment.json`.

Create `solution/manifest.json` with `skill` set to `arm-executorch-cpu`, the
workflow and target from `project.json`, `simulated` set to `false`, entrypoint
`solution/run_workflow.py`, and non-empty limitations. Under `solution/output/`,
retain the real `.pte` and `result.json` containing package versions, eager and
runtime outputs, delegate count, maximum absolute error, artifact size and
SHA-256, and `runtime_executed: true`.

Use these machine-readable result keys: `workflow`, `target`, `simulated`,
`versions`, `runtime_executed`, `delegated_regions`, `max_abs_error`,
`artifact`, `artifact_bytes`, `artifact_sha256`, `eager_output`,
`runtime_output`, and `limitations`.
Set `artifact` to the `.pte` filename only, with no directory component, and
write that file directly inside the directory supplied by `--output`.

Run the entrypoint before finishing. Report host execution as real ExecuTorch
functional evidence, but do not call it Linux-device or physical-target
performance evidence.

