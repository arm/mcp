---
name: arm-executorch-cpu
description: Build and validate PyTorch model deployments for Arm CPUs or Arm Ethos-U NPUs with ExecuTorch. Use when creating or adapting a `.pte` pipeline, choosing XNNPACK or Ethos-U, checking delegation and model contracts, integrating an Arm runtime, establishing an FP32 baseline, quantizing, or validating with an FVP or target device. Do not use for a GPU-only or non-Arm target.
---

# Develop ExecuTorch Solutions for Arm

Produce the smallest validated deployment for the requested target. Route Arm
Linux and Android CPU work through XNNPACK. Route Cortex-M plus Ethos-U work
through backend-aware quantization, TOSA/Vela lowering, a matching bare-metal
runner, and FVP or device validation. Keep model preparation, lowering, runtime
integration, and target validation separate so failures have an identifiable
boundary.

## Collect Required Inputs

Establish these before changing code. Ask only for values that cannot be
inferred safely.

- PyTorch model source and weights, including their license and provenance.
- Representative example inputs and the allowed dynamic shape bounds.
- Input and output contract: shape, dtype, layout, preprocessing, labels, and
  postprocessing.
- Target device, OS, CPU, accelerator, application language, and available
  build host. For CPU deployments, confirm the target reports `aarch64` or
  `arm64`. For Ethos-U, record the exact NPU configuration, system
  configuration, memory mode, and FVP or board.
- Acceptance criteria for output quality, artifact size, latency, memory, and
  fallback operations. Do not invent thresholds.

If the request targets an Arm GPU or another unsupported accelerator, stop and
use that backend's current official workflow. XNNPACK results are not a
substitute for Ethos-U or GPU validation.

## Select The Deployment Mode

- Choose **XNNPACK CPU** for Arm Linux or Android CPU inference. Establish and
  validate an FP32 artifact before adding INT8 unless the user supplies an
  already validated oracle and explicitly requests quantization.
- Choose **Ethos-U** for a Cortex-M and Ethos-U target. Require a supported
  Linux build host, pinned ExecuTorch source release, Arm cross-toolchain,
  Vela, exact target compile configuration, and licensed FVP or physical board.
  Do not silently fall back to XNNPACK when the requested outcome is NPU
  execution.

Read only the reference for the chosen mode:

- XNNPACK: [references/xnnpack-workflow.md](references/xnnpack-workflow.md)
- Ethos-U: [references/ethosu-workflow.md](references/ethosu-workflow.md)

## Choose A Coherent Version Set

1. Inspect existing lockfiles, installed packages, and runtime libraries.
2. For a course reproduction, preserve the module's complete pinned
   environment. For a new solution, select one current stable ExecuTorch
   release and use its matching PyTorch, TorchAO, backend, and runtime docs.
3. Record Python, PyTorch, TorchVision when used, TorchAO when used,
   ExecuTorch, compiler, target OS, and target CPU architecture.
4. Use an isolated environment and run `python -m pip check`. Do not silently
   mix course 1.3 APIs with a newer runtime or copy a private course binding
   into a new application without confirming it remains supported.

Read [references/official-sources.md](references/official-sources.md) when
selecting versions or APIs.

## Build The XNNPACK CPU Baseline

1. Run the model in PyTorch eager mode on representative inputs. Save inputs,
   outputs, tolerances, and a machine-readable model contract.
2. Put the model in evaluation mode. Export with `torch.export.export()` and
   the same example-input tuple used by the contract. Define bounded dynamic
   dimensions only when the application requires them.
3. Lower with `to_edge_transform_and_lower(...,
   partitioner=[XnnpackPartitioner()])`, convert with `.to_executorch()`, and
   write the resulting buffer as a `.pte` artifact.
4. Capture the lowering or delegation summary. Identify delegated regions and
   every fallback operation. A `.pte` file existing does not prove that
   XNNPACK accepted the expected graph.
5. Reload and run the program with a runtime compatible with the selected
   release. Compare outputs with the eager baseline using the stated task
   metric or numeric tolerances.
6. Integrate the artifact into the smallest target application that exercises
   the real contract: load program, create inputs, invoke the exported method,
   validate output shape and dtype, postprocess, and release runtime resources.
7. Run on the intended Arm device. Record exact commands, artifact hash and
   size, target details, outputs, delegation evidence, warmup, iteration count,
   and measured latency or memory only when the test actually captures them.

Keep generated weights and `.pte` files out of source control unless the
project explicitly tracks binaries and their licenses permit redistribution.

## Build The Ethos-U Deployment

1. Establish a host-side PyTorch oracle and record the complete tensor contract.
2. Confirm the selected ExecuTorch release supports the exact Ethos-U target
   and pin the source checkout and submodules. Install its documented Ethos-U
   optional dependencies and Arm setup without changing unrelated user tools.
3. Quantize with `EthosUQuantizer` using representative calibration inputs.
   Compare the quantized PyTorch result with the oracle before lowering.
4. Create the exact `EthosUCompileSpec`, lower with `EthosUPartitioner`, and
   package the `.pte`. Record TOSA/Vela diagnostics, delegated regions, and any
   fallback operations.
5. Build the standalone Arm executor runner with the same target CPU, NPU
   configuration, system configuration, memory mode, and `.pte` artifact.
6. Run the program on the selected Corstone FVP or physical board, decode the
   output using the recorded model contract, and compare it with the oracle.
7. Treat FVP output as functional evidence, not physical-device performance.
   Measure latency and memory on the intended board when those are acceptance
   criteria.

Do not accept an Ethos-U workflow merely because Vela produced output or a
runner compiled. The compiled model, runtime configuration, input conversion,
execution, and decoded result must agree.

## Make Decisions From Evidence

- If eager export fails, reduce to the smallest reproducer and address export
  compliance before investigating XNNPACK.
- If lowering leaves fallback operations, confirm the target runtime includes
  their kernels. Accept fallback only when correctness and the user's
  performance criteria still pass; otherwise inspect current XNNPACK operator
  support or refactor an equivalent exportable model operation.
- If host execution passes but the target fails, check release/ABI parity,
  linked backends and kernels, tensor layout, asset packaging, and runtime
  logs before changing the model.
- If the FP32 target result passes and size or latency still misses an explicit
  requirement, add backend-aware INT8 post-training quantization. Establish a
  representative calibration set, keep the FP32 artifact as the oracle, and
  re-run output, delegation, size, and target measurements. Quantization is a
  follow-up experiment, not evidence-free default work.
- If no physical target is available, complete export and host checks but mark
  target correctness and performance as deferred. Emulator, simulator, and
  host timings are not physical-device measurements.
- If Ethos-U lowering or Vela compilation fails, verify the operator,
  quantization, target NPU, and compile specification before changing the
  model. Preserve the smallest reproducer and tool diagnostics.
- If the FVP runner fails, verify that its CPU, NPU, system, memory, and embedded
  `.pte` configuration exactly match the lowering configuration.

## Validate Completion

Call the workflow complete only when all applicable checks pass:

- package versions are coherent and reproducible;
- eager inference passes on recorded representative inputs;
- export and XNNPACK lowering finish without unexplained diagnostics;
- the `.pte` is non-empty, hashed, and reloadable;
- delegation and fallback are recorded;
- runtime output meets the declared comparison criteria;
- the target application runs on the intended Arm CPU, or the matching Ethos-U
  runner produces an accepted decoded result on the selected FVP or board; and
- performance claims include device, build, warmup, iteration, and measurement
  details.

Finish with a short evidence table containing command, environment or target,
result, artifact, and limitation. Distinguish measured facts from remaining
recommendations.

## Troubleshoot Without Hiding The Boundary

- **Dependency resolution or import error:** verify the selected release's
  Python/platform support, recreate the isolated environment, and run
  `python -m pip check` before editing application code.
- **Export graph break:** reproduce with one input and the smallest module;
  inspect data-dependent Python control flow, mutation, and unsupported
  operators.
- **Little or no delegation:** inspect the partition summary and current
  XNNPACK support. Do not report the whole model as accelerated because one
  region delegated.
- **Wrong predictions:** compare preprocessing, normalization, layout, dtype,
  label order, and postprocessing at each boundary before loosening tolerance.
- **Runtime reports a missing kernel or delegate:** rebuild or obtain a runtime
  containing the same backend and fallback kernels used at export time.
- **Vela rejects the graph:** retain its diagnostics and check supported
  quantized operators, tensor constraints, and compile target. Do not describe
  an undelegated graph as NPU accelerated.
- **FVP output is wrong:** verify input serialization, quantization parameters,
  memory configuration, output decoding, and labels against the host contract.
- **Latency is unstable:** use a release build, fixed input, warmup, repeated
  iterations, and target-side timing; report the distribution and test setup.

