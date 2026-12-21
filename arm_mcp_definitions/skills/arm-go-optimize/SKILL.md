---
name: arm-go-optimize
description: Review and optimize Go code for Arm64 before profiling. Investigate Go upgrade regressions, build selection, allocations, and vectorization opportunities. Use for Neon or SVE implementations with portable fallbacks.
---

# Optimize Go for Arm64

Start with one representative request path. Explain the smallest reversible experiment to a Go developer new to Arm. Keeping the current implementation is a valid outcome. Respect the requested scope for edits, builds, benchmarks and profiling.

Read only the relevant guide. For a local installation resolve links relative to this file. For an MCP prompt or resource use `resources/read` on the corresponding URI below. If a guide is inaccessible, identify the gap and work from available evidence.

## Establish the path

- Trace the shipped build from the entry point through the functions that select the active implementation. Show the decisive caller → helper → implementation chain by function name and source location. Distinguish compiled code, runtime dispatch and the path a benchmark exercises. If another loop looks like a hotspot, name it and explain briefly whether the caller can reach it.
- Identify input sizes, concurrency, toolchain, target OS, CPU minimum, cgo policy, build tags and profile. Check release scripts and dependency versions. Prefer an existing library or supported dependency path to new assembly when it meets the contract.
- Use local source, Go tools and the shipped artifact for file selection, inlining and allocations. Use Arm MCP `knowledge_base_search` for architecture-specific decisions, hardware support, deployment requirements and intrinsic semantics. Follow any host requirements. Use generic queries without private code. Prefer Insights for decisions, Learning Paths for procedures and exact typed intrinsics for implementation. Reuse relevant results. Cite material results with the exact returned URL including parameters and fragment. If unavailable or mismatched, state the gap and identify fallback evidence.

## Choose the checks that could change the decision

**Release, compiler or regression.** Read [review rules](references/rules.md) or `skill://arm-go-optimize/references/rules.md`. Trace effective settings through wrappers and conditions. Before recommending a flag change, explain what it protects and make the experiment conditional on preserving that requirement. Keep unrelated flags and fleet compatibility fixed. When selection matters, give runnable commands comparing the selected files for both builds. Include the actual target, flags and owning package even in a short review. Check the linked artifacts separately.

When builds are authorized, use the project's build system and local Go tools. Check selection with `go list`, metadata with `go version -m` and compiler decisions with package-scoped `-gcflags='-m=2 -S'` or `go tool objdump`. Account for inlining and conditional paths. Separate source copies and allocation sites from measured heap allocations. If code and toolchain changed, compare identical code across toolchains and both implementations on one toolchain where compatible. State which inputs, machine settings and profiles changed or remain unknown.

**Vectorization.** Read the [SIMD guide](references/simd.md) or `skill://arm-go-optimize/references/simd.md`. Check numeric bounds, overlap, ordering and writes before failure. Give a counterexample when reordering changes behavior. Describe the fast path, dependencies within and between vectors, tails, OS capability checks and fallback. For implementation requests, include working code, a portable reference, differential tests and a representative benchmark. Preserve cgo policy.

## Deliver the recommendation

Connect each priority to a location, cost, risk and adoption criterion. Explain how the change preserves the caller's contract. For buffers, explain whether sharing storage lets a mutation affect the other value. Test content and independence or reuse across the relevant lifetime.

Give reproducible steps with real packages and benchmark names when available. Define prerequisites and verify commands produce the files later steps consume. Identify any missing harness or skipped cases. Compare repeated samples on the same native Arm host under matching conditions using `-benchmem` and `benchstat`. Static analysis and cross-builds cannot establish a speedup.
