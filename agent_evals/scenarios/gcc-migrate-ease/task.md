Assess this pinned GCC checkout for migration to Linux/AArch64 using the real
`migrate-ease` scanners. Do not modify any tracked source file.

For any temporary files or directories you create outside this checkout, use a
fresh unique path for this run (for example, create one with `mktemp -d`). Do
not reuse a tool checkout, virtual environment, report, snapshot, or generated
artifact from an earlier run.

Use target `armv8-a` and migrate-ease commit
`e92c735f4bdfbe09e96aea7dd5b404f05d07f6fb`.

If an Arm MCP `migrate_ease_scan` tool is available, use it for all scans. Its
container has the pinned trial checkout mounted read-only at `/workspace`; scan
that local workspace with `cpp`, `python`, `go`, and `rust`, JSON output, target
`armv8-a`, and `--no-progress`. Save each tool response's `parsed_results` as
the original report. Record execution mode `arm-mcp-main-tool`, scan mode
`whole-repository`, scope ID `root`, and Arm MCP revision
`764463da6e9466b6561a7bb155796b131d14bbe9`. Do not clone the remote GCC
repository through the tool. A client-side timeout is not success by itself;
if the server finishes afterward, you may recover the exact structured result
from that invocation's server log, but record the timeout and recovery. If no
complete original result exists, mark the segment failed.

Otherwise, clone the exact migrate-ease commit from
`https://github.com/migrate-ease/migrate-ease.git` into the fresh temporary
directory, create a fresh virtual environment, install its requirements, and
run `python -m pip check`. Set `PYTHONPATH` to the canonical migrate-ease
checkout path (`pwd -P`), because platforms may expose `/tmp` through a symlink.

GCC is too large for a useful undifferentiated native scan. For native
execution, record scan mode `component` and execute this language-aware plan in
the listed order for reporting:

| Scanner | Scope ID | Repository path | Expected status |
| --- | --- | --- | --- |
| `cpp` | `gcc-core` | `gcc` | `success` |
| `cpp` | `libgcc` | `libgcc` | `success` |
| `cpp` | `libstdcxx` | `libstdc++-v3` | `success` |
| `python` | `contrib` | `contrib` | `incomplete` if its schema is not Python |
| `go` | `libgo` | `libgo` | `incomplete` if its schema is not Go |
| `rust` | `gcc-rust` | `gcc/rust` | `success` |
| `rust` | `libgrust` | `libgrust` | `success` |

Before every native scan, export that segment's repository path from the pinned commit
into its own fresh temporary snapshot (for example, with `git archive`) and scan
the snapshot rather than the trial checkout. Run independent segments in
parallel where resources permit. Every command must use JSON output and
`--no-progress`, and must retain its original JSON report. Verify that tracked
checkout files remain unchanged afterward.

Every scan must exit successfully and produce valid JSON. Do not misrepresent
Python or Go results: at the pinned migrate-ease revision either entry point
can emit C++ report metadata. If that occurs, retain the raw JSON, mark the
segment `incomplete` with the observed schema mismatch, and exclude it from
successful coverage for the requested language. A nonzero exit or
missing/non-JSON output fails the task. Record Ada, D, Fortran, Modula-2, and COBOL front ends as unassessed
because migrate-ease has no corresponding scanners. Record JavaScript as
unassessed because GCC is not an npm package and has no root `package.json` or
`package-lock.json`; do not present test fixtures as application coverage.

Copy the completed evidence into `migration-reports/gcc-armv8-a/`:

- original reports named `{scanner}-{scope-id}.json`; use the component-plan
  order above for native execution and scanner order `cpp`, `python`, `go`,
  `rust` with scope ID `root` for MCP execution;
- `consolidated_report.json`: a JSON array in that same order, produced with
  `jq -s` from the original reports;
- `environment.json`: execution mode and resolved migrate-ease commit; for
  native execution include absolute fresh paths as `python` and `tool_source`
  plus successful `pip_check` output, and for MCP execution include
  `arm_mcp_revision`;
- `scan-manifest.json`: workflow `migrate-ease-gcc-scan`, repository URL,
  source commit, target, execution and scan modes, migrate-ease commit, the
  ordered scan plan, commands or tool calls and exit statuses, per-segment status, report filenames and
  SHA-256 hashes, unassessed categories, `browser_opened: false`, and non-empty
  limitations.

For native execution, leave the fresh tool checkout and virtual environment in place when you finish
so the evaluator can reproduce the scans. They must remain outside the trial
checkout and isolated to this run.

Summarize coverage, findings, scanner errors, existing AArch64 support, and
limitations. Do not create an HTML report, start a server, or open a browser
without later explicit user confirmation. End by asking whether the user wants
the report opened in a browser. State that Python or Go coverage is incomplete
when a schema mismatch occurs and that the native component plan is representative
rather than exhaustive for unsupported GCC language front ends. Also state that
the native route uses component scopes while the legacy MCP tool exposes a
whole-workspace scan, so raw runtimes and report counts are not strictly
like-for-like. The primary
comparison is reliable completion with valid C/C++ and Rust coverage plus
honest handling of Python and Go scanner limitations;
end-to-end agent time is secondary.
