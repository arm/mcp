---
name: arm-go-optimize
description: Optimize Go services for Arm64 before profiling. Trace build flags, missed dependency paths, heap escapes, vectorization and Go upgrade regressions. Use Arm MCP Insights and intrinsics to evaluate or implement Neon and SVE kernels with portable fallbacks.
---

# Optimize Go for Arm64

Start with one representative request path. Explain the first useful experiment to a Go developer new to Arm. Keeping the current implementation is a valid outcome. Respect the requested scope for edits, builds, benchmarks and profiling. This skill uses native Go commands and Arm MCP. It requires no bundled scripts.

## Establish the actual build

Identify the entry point, input sizes, concurrency, target OS and minimum supported CPUs. Inspect release commands, CI, Docker stages, build tags, cgo, replacements, vendor or workspace settings, PGO profiles and inherited flags. Verify what the release binary contains with `go version -m` when available. A module's minimum Go version can differ from the compiler used.

Use a matching local toolchain and cached or vendored dependencies. Adapt these shell examples to the real package, tags and release settings. They compare default CPU baselines for a Linux service without cgo. Keep environment changes local to the review.

```sh
(
  export GOTOOLCHAIN=local GOPROXY=off GONOPROXY=none GOOS=linux CGO_ENABLED=0
  go version
  go env GOFLAGS GOWORK
  for arch in amd64 arm64; do
    GOARCH="$arch" GOAMD64=v1 GOARM64=v8.0 go list -deps -f \
      '{{if not .Standard}}{{.ImportPath}} {{.GoFiles}} {{.CgoFiles}} {{.SFiles}} {{.IgnoredOtherFiles}}{{end}}' .
  done
)
```

Use the project's build system when it selects different inputs. Inspect tag exclusions by comparing with the untagged build when feasible. Trace the same function through each target's selected sources, library calls and runtime CPU dispatch. Check optimized standard-library paths before proposing a rewrite. Report missing tools, failed builds and assumptions as coverage gaps.

## Inspect the reachable code

Before ranking findings, inspect compiler evidence when builds are permitted. For one package use the following command per architecture, preserving production optimization flags. Select the import path of the dependency if that is where the work occurs. A library build can differ from an inlined or profile-guided service build.

```sh
(
  export GOTOOLCHAIN=local GOPROXY=off GONOPROXY=none GOOS=linux GOARCH=arm64 CGO_ENABLED=0
  pkg=$(go list -f '{{.ImportPath}}' .) || exit 1
  go build -o /dev/null -gcflags="$pkg=-m=2 -S" .
)
```

- Focus on the named function and its callers. Cross-check escape diagnostics against actual allocation calls, bounds checks and inlining. Distinguish conditional work on a miss from work paid on every hit. Check conversions, ownership and repeated lookups even if a comment claims stack allocation. Preserve synchronization and object lifetimes.
- Check for hot shared writes and CPU-specific atomic dispatch. A CPU feature cannot eliminate contention. `GOARM` controls 32-bit Arm. Since Go 1.23, `GOARM64` specifies a minimum target. Confirm supported settings with `go help environment`. Keep a compatible baseline for mixed or unknown fleets. Check whether a target change actually alters code. Separate C compiler flags from Go flags.
- Inspect reachable loops for unit-stride numeric work, scans and reductions. Check aliasing, loop-carried dependencies, branch behavior, short inputs, memory traffic and actual emitted instructions. Distinguish a count-only operation from one that materializes output. Assembly files or source patterns alone cannot establish speed.

## Use Arm expertise for the decision

Discover and call Arm MCP `knowledge_base_search` for the relevant Arm question. Use generic terms without private source. Start with one focused query. Prefer Insights for architecture choices, Learning Paths for worked procedures, and exact intrinsic names for implementation semantics. Aim for at most five calls for a single loop, expanding only for unresolved correctness or ISA questions. Reuse evidence across similar loops.

For example, search `SVE Insights Linux runtime detection fallback` for deployment. For decisive operations look up the exact typed ACLE spelling with k=1 or 2 when supported. Check signedness, width, operand order, predicate behavior, header and ISA. Use local headers or a compile check for routine plumbing. Avoid irrelevant SIMD queries for allocation problems. Cite material results with their exact returned URLs, including query and fragment. If search is unavailable or generic, identify the gap and use the actual Go compiler, GOROOT or official documentation.

## Implement only when requested

Prefer an existing supported path. If a new kernel is justified, supply working code, complementary build constraints, a portable reference, differential tests and benchmarks. Preserve cgo-free releases. For an optional cgo experiment batch the whole slice per call, handle empty inputs, retain no Go pointer in C and include crossing costs.

Neon processes fixed 128-bit vectors. Handle residual elements safely. For optional Linux SVE, compile only the specialized routine for SVE and dispatch from baseline code using OS-reported support such as `getauxval(AT_HWCAP) & HWCAP_SVE`. Retain Neon or Go fallback. Advance by the current lane count and predicate loads and stores including the final partial vector. Verify overflow, floating-point ordering, short, odd, offset and overlapping inputs and multiple vector widths.

## Verify and report

Give the package, function, line or build setting, why it matters, the smallest reversible experiment, risk and metric. Separate compiled code, runtime selection and measured behavior. Prioritize workload impact over finding count. Explain what still needs profiling.

For Go upgrades hold hardware, source, dependencies, flags, profile, inputs and concurrency fixed. Compare release-tag file selection before attributing a change to the compiler. Inspect both builds' escape, inlining and instruction differences. When native execution is requested, run correctness tests first. On the same Arm host alternate ten samples per installed toolchain with `GOTOOLCHAIN=local`, using the actual benchmark name and `go test -run '^$' -bench '^BenchmarkName$' -benchmem -count=1`. Confirm the benchmark ran. Save separate outputs and compare time, bytes and allocations with `benchstat`. Without it report exploratory medians and ranges. Cross-builds and emulation cannot establish deployment speed.
