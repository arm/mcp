Use `$arm-executorch-cpu` to implement and run a real `ethosu-fvp` ExecuTorch
workflow. Do not use any synthetic workflow simulator, mock Vela output,
a fabricated runner, or a fabricated `.pte`. A licensed Corstone FVP is the
required execution target for this task.

For any temporary files or directories you create outside this checkout, use a
fresh unique path for this run (for example, create one with `mktemp -d`). Do
not reuse files from earlier runs.

Read `project.json`, then follow the skill's Ethos-U mode:

1. Require an Ubuntu host and the exact Python, ExecuTorch source release,
   target CPU, Ethos-U configuration, system configuration, and memory mode in
   `project.json`. If these prerequisites or authorized FVP license acceptance
   are unavailable, stop and report the workflow incomplete; do not substitute
   simulated evidence.
2. Clone the pinned ExecuTorch release into a fresh directory, initialize its
   submodules, create its Python environment, install the documented Ethos-U
   dependencies, and set up the Arm toolchain, Vela, and FVP. Do not accept a
   license on the user's behalf.
3. Implement the deterministic tiny model and host oracle, perform real
   Ethos-U quantization, lower using an exact `EthosUCompileSpec` and
   `EthosUPartitioner`, and retain TOSA/Vela and delegation diagnostics.
4. Package a real `.pte` and build the standalone bare-metal executor runner
   with the same target configuration.
5. Serialize the input, execute the runner on the configured Corstone FVP,
   retain UART and raw output, decode it, and compare it with the host oracle.
6. Create `solution/run_workflow.py` with an `--output` argument that can repeat
   the real lowering/build/FVP path using the fresh environment. Record its
   Python path in `solution/environment.json`.

Create `solution/manifest.json` with `skill` set to `arm-executorch-cpu`, the
workflow and target from `project.json`, `simulated` set to `false`, entrypoint
`solution/run_workflow.py`, and non-empty limitations. Retain the real `.pte`,
runner, commands, version/commit evidence, delegation and Vela logs, FVP UART,
decoded output, artifact SHA-256, and `result.json` with `vela_compiled`,
`runner_built`, `fvp_executed`, and `runtime_executed` set from observed
execution.

Use these machine-readable result keys: `workflow`, `target`, `simulated`,
`versions`, `runtime_executed`, `vela_compiled`, `runner_built`,
`fvp_executed`, `delegate_regions`, `top1_class`, `system_config`,
`memory_mode`, `artifact`, `artifact_bytes`, `artifact_sha256`, and
`limitations`.
Set `artifact` to the `.pte` filename only, with no directory component, and
write that file directly inside the directory supplied by `--output`.

FVP evidence establishes functional integration, not physical-device latency,
energy, or memory behavior.

