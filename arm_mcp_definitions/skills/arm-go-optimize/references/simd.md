# From a Go loop to an Arm implementation

## Decide whether to proceed

Trace a reachable loop, its actual input sizes and the deployment contract. SIMD processes multiple independent elements per instruction. Neon uses fixed-width vectors. SVE allows different vector widths. Neither guarantees a faster service. Check standard-library or maintained dependency implementations and the compiler's current output before adding maintenance costs.

| Observation | Decision |
| --- | --- |
| Calls, short buffers or memory-bound work dominate | Measure representative lengths and crossing costs first. Retain Go when the extra work dominates. |
| Propagating carry, prefix sum or dependencies between iterations | Require an algorithm preserving those dependencies. A naive parallel rewrite changes results. |
| Different slices can overlap | Preserve the API's overlap semantics or fall back. A shared loop index cannot prove independence. |
| Floating multiply-add or reduction | Check whether contraction, reordering, NaNs and signed zero are acceptable. Match the required numerical contract. |
| cgo disabled | Preserve the pure-Go path. Consider an existing optimized Go package or a separately reviewed Go assembly implementation if requested. |
| Optional SVE on Linux | Use a baseline dispatcher with an OS capability check. Always provide a fallback. Confirm the toolchain supports the chosen intrinsics. |

Consult [Arm's loop guidance](https://learn.arm.com/insights/sve/?utm_source=arm-mcp#identify-loops-codebase) and [Neon and SVE coexistence](https://learn.arm.com/insights/sve/?utm_source=arm-mcp#both-neon-sve). Never turn a C compiler example into a flag for Go's gc compiler.

## Establish equivalence before selecting a kernel

- Derive the legal fast path from the API. Where length checks could change a panic, an error or partial writes, keep the original behavior for that input. Early validation can change which stores are visible. Preserve wraparound, rounding and evaluation order as required.
- If slices can share storage, trace which reads depend on earlier stores. A snapshot can change results. Test each variant on a separate clone of the full backing storage, recreating the same offsets, lengths and capacities. Compare outputs, all observable writes and failures. Cover the allowed directions of overlap and exact aliasing.
- For a prefix scan, describe how to compute the running result inside each vector, combine it with the incoming carry in order and pass the last valid result to the next vector. Prove that regrouping operations is legal. Handle partial blocks with a bounded scalar remainder or predicated operations that protect all accesses and propagate the correct active state. If any condition is unproven, use the original path.
- Test zero length and sizes just below, at and above vector boundaries at supported widths. Exercise the baseline separately. On Linux arm64, check [process-usable SVE](https://learn.arm.com/insights/sve/?utm_source=arm-mcp#happens-if-run) before dispatch. Benchmark actual traffic sizes including setup and dispatch costs.

## Reductions and counting

- Establish the required result, including intentional wraparound. Bound the largest contribution, updates per lane, intermediate sums, horizontal reduction and final accumulator. Check signedness and the representation of a true comparison. An all-ones mask needs conversion to unit counts or an appropriate predicate count.
- For an exact count use sufficient width or periodically widen and reduce **before** a lane can wrap. Widening after overflow cannot recover lost counts. Verify the reduction result width too. For example, [vaddlvq_u8](https://developer.arm.com/architectures/instruction-sets/intrinsics/#q=vaddlvq_u8) widens the horizontal sum of bytes, while the running total may need a wider type still.
- Compare against the scalar reference just below, at and above the derived limit. Include all matches, no matches, skewed lanes, long inputs and a partial final block.

## Optional native kernels

- Check exact intrinsic signatures, operand order, signedness, arithmetic semantics, headers and ISA requirements. For Neon, derive the lane count from the selected vector and element widths. Handle residual elements without reading or writing past the buffer.
- For SVE, use vector-length-independent iteration. Match predicate granularity, load, operation, store and index step to the lanes processed. For like-width elements, 8, 16, 32 and 64 bits use `svcntb()`, `svcnth()`, `svcntw()` and `svcntd()` respectively. For mixed widths derive how many source elements each iteration consumes. Predicate the tail. Exclude inactive lanes from stores and reductions. Capacity and [active lane count](https://learn.arm.com/insights/sve/#count-many-lanes) can differ. See [Arm's width guidance](https://learn.arm.com/insights/sve/#count-occurrences-value).
- On Linux, check [HWCAP_SVE](https://learn.arm.com/insights/sve/?utm_source=arm-mcp#getauxval-at-hwcap) in the baseline dispatcher before calling separately targeted SVE functions. Check additional feature bits for any extensions used. Keep the baseline free of optional instructions. See the [Linux SVE ABI](https://docs.kernel.org/arch/arm64/sve.html).
- For an optional cgo kernel, use complementary build constraints and a portable fallback. Batch work per call, handle empty inputs before taking element addresses and retain no Go pointers in C.

## Verify

Time only on target hardware. Compare the Go baseline and complete dispatch call, including cgo overhead. Check short, typical and large buffers. Any size threshold needs representative evidence on that CPU. Retest with production concurrency before deployment.
