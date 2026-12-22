---
name: arm-assembly-analyze
description: Estimate assembly throughput and CPU resource pressure with llvm-mca from the command line. Use for static analysis of hot loops and architecture-specific assembly during Arm optimization.
---

# Analyze assembly with LLVM MCA

Run `llvm-mca` in the client's shell. Use the installed binary's name or full
path if it has a version suffix or lives outside `PATH`. If LLVM is missing,
ask before installing it with the platform package manager.

Use textual assembly, not an object file or executable. Generate assembly from
source with the project's compiler and target flags (for example, Clang `-S`),
or extract a suitable instruction region from disassembly. Preprocess `.S` files
before analysis. Retain instruction syntax and target architecture.

List supported CPUs separately with `llvm-mca --mtriple=aarch64 --mcpu=help`.
Some versions exit with status 1 after printing the list. Replace `neoverse-n1`
with the deployment CPU in this example.

```sh
llvm-mca --mtriple=aarch64 --mcpu=neoverse-n1 \
  --iterations=100 --bottleneck-analysis --resource-pressure loop.s
```

Use `--mtriple=x86_64` with a supported CPU for x86 input. An x86 host can
analyze AArch64 code when LLVM includes that target. Report any unsupported
target or instruction.

Isolate a representative hot loop, optionally with `LLVM-MCA-BEGIN` and
`LLVM-MCA-END` assembly comment markers. Record LLVM version, target triple,
CPU, options, input region, instructions, cycles, IPC, block throughput, and
resource pressure. Compare equivalent work with the same settings when
evaluating changes. Estimates omit real cache misses, branch behavior, OS
effects, and workload inputs; do not present cycles or IPC as measured runtime
or claim a speedup without a benchmark. Use `knowledge_base_search` for Arm
intrinsics and CPU guidance when needed.
