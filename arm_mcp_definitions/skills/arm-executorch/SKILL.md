---
name: arm-executorch
description: Use this skill when deploying, exporting, quantizing, or validating PyTorch models on Arm CPUs (Linux/Android via XNNPACK) or Arm Ethos-U NPUs (Cortex-M via TOSA/Vela) using ExecuTorch. Trigger when creating `.pte` artifacts, checking operator delegation, integrating Arm C++ runners, troubleshooting export/lowering/FVP failures, benchmarking latency/memory, or testing on Corstone FVPs and edge boards—even if the user only mentions PyTorch on Raspberry Pi, Android, Cortex-M, or Ethos-U. Do not use for GPU-only or non-Arm targets.
compatibility: Requires Python, PyTorch, and ExecuTorch. Ethos-U workflows additionally require a Linux build host, Arm GNU cross-toolchain, Vela compiler, and Corstone FVP or target hardware.
---

# Develop ExecuTorch Solutions for Arm

Produce the smallest validated deployment for the requested Arm target. Keep model preparation, lowering, runtime integration, and target validation separate so every failure has an identifiable boundary.

## 1. Collect Required Inputs

Establish these values before modifying code. Ask only for details that cannot be inferred from the workspace:

- **Model & Provenance:** PyTorch model source, weights, and license.
- **Tensor Contract:** Representative example inputs, allowed dynamic shape bounds, shapes, dtypes, memory layout, preprocessing, labels, and postprocessing.
- **Target Hardware & Host:** Target OS, CPU (`aarch64`/`arm64` for Linux/Android CPU; Cortex-M for bare-metal), accelerator, application language, and build host OS. For Ethos-U, record exact NPU config, system config, memory mode, and FVP or board.
- **Acceptance Criteria:** Explicit thresholds for accuracy/numeric tolerance, artifact size, latency, memory, and allowed fallback ops. Do not invent thresholds.

*Boundary Check:* If the request targets an Arm GPU or unsupported accelerator, stop and direct the user to that backend's official workflow. XNNPACK results do not substitute for Ethos-U or GPU validation.

## 2. Select Mode & Pin Environment

1. Inspect existing lockfiles, installed packages, and runtime libraries. Read [references/official-sources.md](references/official-sources.md) when selecting releases or APIs.
2. **Arm-Specific Guidance:** Use `knowledge_base_search` for Arm-specific dependency guidance.
3. Create or verify an isolated environment and run `python -m pip check`. Record exact versions of Python, PyTorch, TorchAO/TorchVision (if used), ExecuTorch, compiler, target OS, and CPU architecture.
4. Choose one deployment mode and read **only** its corresponding reference guide:
    - **XNNPACK CPU (Arm Linux / Android):** Establish and validate an FP32 baseline `.pte` first; treat INT8 quantization as a measured follow-up experiment only if FP32 misses size/latency requirements (unless the user supplies a validated oracle and explicitly requests quantization). Read [references/xnnpack-workflow.md](references/xnnpack-workflow.md).
    - **Ethos-U NPU (Cortex-M + Ethos-U):** Requires Linux build host, pinned ExecuTorch submodules, `EthosUQuantizer`, TOSA/Vela lowering, and a matching bare-metal runner. Read [references/ethosu-workflow.md](references/ethosu-workflow.md).

## 3. Execution Checklist

Track progress through each boundary in order:

- [ ] **Eager Oracle:** Run PyTorch eager inference on representative inputs; save inputs, outputs, tolerances, and a machine-readable contract.
- [ ] **Export & Lower:** Export in `eval()` mode with `torch.export.export()` and lower to `.pte` using `XnnpackPartitioner` or `EthosUPartitioner` + `EthosUCompileSpec`.
- [ ] **Inspect Delegation:** Save the partition summary and Vela/TOSA diagnostics. Record exact delegated regions and every fallback op.
- [ ] **Verify `.pte` Artifact:** Confirm `.pte` is non-empty, compute its SHA-256 hash, and verify host reloadability against the eager oracle. Keep generated binaries/weights out of source control unless explicitly tracked and licensed.
- [ ] **Target Integration & Execution:** Build and run the minimal target runner (Arm CPU app or bare-metal Ethos-U runner on FVP/board) using the exact contract.
- [ ] **Benchmark (If Required):** Measure target latency and memory using a release build, fixed input, explicit warmup, and repeated iterations. Never synthesize or fabricate arbitrary metrics or metric counts.

## 4. Troubleshoot Without Hiding The Boundary

Diagnose failures strictly at the layer where they occur:

- **Dependency resolution or import error:** Use `knowledge_base_search` for Arm-specific dependency guidance, verify the selected release's Python/platform support, recreate the isolated environment, and run `python -m pip check` before editing application code. Do not mix pinned course module APIs (e.g., 1.3 bindings) with newer ExecuTorch runtimes without confirming support.
- **Export graph break:** Reproduce with one input and the smallest module; inspect data-dependent Python control flow, mutation, and unsupported operators before investigating backend lowering.
- **Little or no delegation:** Inspect the partition summary and current XNNPACK support. Accept fallback ops only when correctness and user performance criteria still pass; never report the whole model as accelerated because one region delegated.
- **Wrong predictions:** Compare preprocessing, normalization, layout, dtype, label order, and postprocessing at each boundary before loosening tolerance.
- **Runtime reports a missing kernel or delegate:** Rebuild or obtain a runtime containing the exact same backend and fallback kernels (and ABI parity) used at export time.
- **Vela rejects the graph:** Retain its diagnostics and check supported quantized operators, tensor constraints, and compile target before changing the model. Do not silently fall back to XNNPACK or describe an undelegated graph as NPU-accelerated.
- **FVP output is wrong:** Verify input serialization, quantization parameters, CPU/NPU/system/memory configuration, embedded `.pte` parity, output decoding, and labels against the host contract.
- **Latency is unstable:** Use a release build, fixed input, warmup, repeated iterations, and target-side timing; report the distribution and test setup. Treat FVP, emulator, and host timings strictly as functional evidence, not physical-device performance.

## 5. Validate Completion

Call the workflow complete **only** when all applicable checks pass:

- [ ] Package versions are coherent and reproducible (`python -m pip check` clean).
- [ ] Eager inference passes on recorded representative inputs.
- [ ] Export and XNNPACK or Ethos-U lowering finish without unexplained diagnostics.
- [ ] The `.pte` artifact is non-empty, SHA-256 hashed, and reloadable.
- [ ] Delegation and fallback operations are explicitly recorded.
- [ ] Runtime output meets the declared comparison criteria.
- [ ] The target application runs on the intended Arm CPU, or the matching Ethos-U runner produces an accepted decoded result on the selected FVP or board.
- [ ] Performance claims include device, build type, warmup, iteration count, and measurement details (or are explicitly marked deferred if no physical hardware is available). Never synthesize or fabricate arbitrary metrics or metric counts.

Finish every deployment report with a short evidence table using the columns below, and explicitly distinguish **measured facts** from **remaining recommendations**:

| Command | Environment or Target | Result | Artifact | Limitation |
| :--- | :--- | :--- | :--- | :--- |
| `python -m pip check` | Host OS / Python X.Y / ExecuTorch X.Y | Pass (0 conflicts) | `requirements.txt` / lockfile | Host build environment only |
| `<export_and_lower_cmd>` | Host CPU / Partitioner | Delegated X/Y ops; Z fallbacks | `model.pte` (`sha256:...`, `N KB`) | List specific fallback ops |
| `<target_runner_cmd>` | Target CPU or Corstone FVP (`Release`) | Matches oracle within `tol` | Decoded output tensor | e.g., FVP functional only; N warmup, M iters |

### Summary of Findings
- **Measured Facts:** List verified metrics, exact hashes, delegation ratios, and target/FVP outputs.
- **Remaining Recommendations:** List deferred physical-device benchmarks, optional INT8 quantization experiments, or unverified edge cases.
