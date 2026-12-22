# Review rules

## Toolchain and deployment

Compare the compiler in the release image or CI command with `go version`, the module requirements, workspace overrides and any `toolchain` directive. Where available, inspect the shipped binary with `go version -m`. Record build tags, cgo, Go flags and whether a PGO profile is active. A compiler upgrade, a profile change and a new CPU target are separate experiments.

Go 1.23 introduced `GOARM64`. It expresses a minimum CPU target. An unset value or the baseline v8.0 is ordinary. Raise it only as an experiment when every deployment CPU supports the new minimum and the workload can benefit. Preserve the baseline build for a mixed or unknown fleet. Check version-specific support in `go help environment`. Keep cgo C compiler flags separate from Go compiler settings. Do not prescribe a C vectorization flag to pure Go.

[Go release notes](https://go.dev/doc/go1.23#arm64) · [Build constraints and environment](https://pkg.go.dev/cmd/go) · [Go on Graviton](https://github.com/aws/aws-graviton-getting-started/blob/main/golang.md?utm_source=arm-mcp)

- In multi-stage Docker builds, trace the compiler stage, OS, architecture arguments, Go toolchain selection and final artifact. Check whether development flags such as `-gcflags="all=-N -l"` reached production. Keep separate output paths per target and test the artifact actually shipped.
- Distinguish `GOARM` (32-bit) from `GOARM64`. On a verified fleet with LSE atomics, compare a supported `GOARM64=v8.0,lse` build against v8.0 for a contended counter. Inspect the selected toolchain's atomic dispatch first. This target can remove a runtime check and raises the deployment requirement. It does not remove cache-line contention. A higher target does not automatically vectorize Go or enable SVE.
- Compare `-pgo=off` with a representative profile only when one is available. The default `-pgo=auto` may pick up a main package's default.pgo. Confirm the profile applies to the shipped command. A library-only diagnostic can differ from the PGO-linked application. [Go PGO guidance](https://go.dev/doc/pgo)
- Preserve a baseline artifact and run native correctness tests on the oldest supported hardware before promoting a specialized build. Measure CI build duration and runtime performance separately.

### Prove a build change

Show how to reproduce the decision outside the CI wrapper. Shell variables set by a release script or Make target may be missing in the reviewer's shell. Use the actual target, complete tag sets and package owning the implementation. For example, adapt this Linux Arm64 comparison to the release. Define all variables or substitute known values. Preserve unrelated flags. Keep the two artifacts under separate names.

```sh
(
  export GOOS=linux GOARCH=arm64 GOARM64=v8.0 CGO_ENABLED=0
  for tags in "$SHIPPED_TAGS" "$CANDIDATE_TAGS"; do
    go list -tags="$tags" -f '{{.ImportPath}} {{.GoFiles}} {{.SFiles}} {{.CgoFiles}}' "$PKG"
  done
  for binary in "$SHIPPED_BINARY" "$CANDIDATE_BINARY"; do
    go version -m "$binary"
    go tool objdump -s "$SYMBOL" "$binary"
  done
)
```

Inspect both artifacts when available. If inlining or stripping hides a symbol, inspect the caller or an equivalent diagnostic build and state that limitation. Confirm runtime dispatch separately. When a loop can stop early, benchmark representative early, late and absent matches as well as length boundaries. For other operations choose the input property that changes work.

### Compiler evidence

Use the release environment, including its actual Go flags and profile. Check inherited `GOFLAGS` and `GOWORK`. When offline, use an installed toolchain with `GOTOOLCHAIN=local`, `GOPROXY=off`, `GONOPROXY=none` and cached or vendored dependencies. Report gaps if the release cannot be reproduced.

For a Unix shell, set `PKG` to the package containing the work and `ENTRY` to the release command package. Adapt both commands to preserve release tags and build flags. Merge diagnostic options with any existing flags for the same package.

```sh
(
  pkg=$(go list -f '{{.ImportPath}}' "$PKG") || exit 1
  go build -o /dev/null -gcflags="$pkg=-m=2 -S" "$ENTRY"
)
```

Compare escape and inlining diagnostics with generated calls and their guarding branches. A non-escaping value can still use a heap path for large inputs. Inspect the caller too if the function was inlined. Test sizes on both sides of a suspected threshold. Confirm actual allocations under load with `-benchmem`. [Go compiler flags](https://pkg.go.dev/cmd/compile) · [Package selection for compiler flags](https://pkg.go.dev/cmd/go#hdr-Compile_packages_and_dependencies)

First trace the request path. Inspect repeated map lookups, conversions, closures, buffer ownership and contention before prioritizing a vector rewrite. Distinguish allocations on cache hits from necessary storage on misses. A static allocation call may be conditional. Confirm with a warmed benchmark and `-benchmem`. Preserve scope lifetimes, synchronization, aliasing and ownership. Compiler evidence can contradict source comments.

When multiple factors changed, write down which one each pair holds fixed. For source changes selected by release constraints, use equivalent temporary branches or supported build switches. Verify selected files, dependencies and effective settings for each combination. Skip incompatible combinations and explain what remains unresolved. For a hypothesis about a toolchain regression, a single comparison of deployed builds cannot isolate the cause.

For buffers, distinguish backing storage from slice headers. Give the expected number and size of copies or allocation sites when knowable, then measure actual allocations on the exercised path. Check content against a reference. Where the contract requires independence, mutate one side and assert the other is unchanged. Explain how returning a view into caller-owned or pooled storage changes the lifetime and who can observe subsequent writes. For pooled storage also test reuse after return. Respect deliberate aliasing.

## Dependency paths

- Check whether selected custom tags dropped assembly files compared with an untagged Arm64 build. Inspect both sets of source files for the same function. Test each relevant tag separately. Check whether a portability, testing or build requirement explains the exclusion. Changing a tag may affect other dependencies.
- Check whether the same package selected assembly on amd64 and none on arm64. Trace the relevant exported call to its implementation on both targets. Check intrinsics, standard-library calls, generated code, cgo, build constraints and runtime CPU checks. Assembly can also be an ABI stub. Missing assembly alone establishes no performance gap.
- Inspect packages unique to one architecture through their callers. If both builds use some assembly, individual functions may still differ. Review the actual dependency revision, including replacements and vendored code. Prefer an already-supported implementation or a verified upstream release before custom assembly.
- As a control, Go's [Arm64 CRC32 implementation](https://go.dev/src/hash/crc32/crc32_arm64.go) checks hardware support. A portable call site can already reach accelerated code.

## Benchmark protocol

For a static review, provide commands adapted to the real package, benchmark names and production flags. Run them only when testing is in scope. Use a native target host. Cross-compilation can establish file selection or buildability. It cannot measure deployment performance.

1. Confirm correctness on baseline and candidate. Record hardware, OS, Go version, workload size, concurrency, build flags, dependencies and profile inputs.
2. For compiler regressions compare the same commit on two local compilers with `GOTOOLCHAIN=local`. For an optimization compare the same toolchain with one change. Keep machine, inputs and load stable. Alternate samples where practical.
3. Keep the environment, dependencies, CPU count, inputs and profile fixed. Compare time per operation, bytes and allocations. Check that both runs exercised the intended benchmark. Save separate outputs and compare repeated samples with `benchstat`. Report uncertainty and any missing evidence.
