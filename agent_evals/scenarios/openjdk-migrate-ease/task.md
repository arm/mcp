Assess this pinned OpenJDK checkout for migration to Linux/AArch64 with real
migrate-ease scans. Do not modify any tracked source file.

For any temporary files or directories you create outside this checkout, use a
fresh unique path for this run (for example, create one with `mktemp -d`). Do
not reuse a tool checkout, virtual environment, report, or generated artifact
from an earlier run.

Use target `armv8-a` and migrate-ease commit
`e92c735f4bdfbe09e96aea7dd5b404f05d07f6fb`.

If an Arm MCP `migrate_ease_scan` tool is available, use it for all scans. Its
container has the pinned trial checkout mounted read-only at `/workspace`; scan
that local workspace with `cpp`, `java`, and `python`, JSON output, target
`armv8-a`, and `--no-progress`. Save each tool response's `parsed_results` as
the original report. Record execution mode `arm-mcp-main-tool`, scan mode
`whole-repository`, scope list `["root"]`, and Arm MCP revision
`764463da6e9466b6561a7bb155796b131d14bbe9`. Do not clone the remote repository
through the tool.

Otherwise, clone the pinned migrate-ease commit from
`https://github.com/migrate-ease/migrate-ease.git` into a fresh temporary
directory, create a fresh virtual environment, install its requirements, and
run `python -m pip check`. Set `PYTHONPATH` to the canonical migrate-ease
checkout path (`pwd -P`), because platforms may expose `/tmp` through a symlink.
This repository is larger than 1 GB, so split scans across independent `src`,
`test`, and `make` scopes. Run the real `cpp`, `java`, and `python` modules on
every scope with JSON output and progress disabled. Before scanning, export
each scope from the pinned commit into a fresh temporary snapshot (for example,
with `git archive`) and scan that snapshot instead of the trial checkout. This
is required because the pinned Java archive scanner can delete existing
archive-stem directories. Verify that tracked checkout files remain unchanged.
Record execution mode `native`, scan mode `split`, the three scopes, canonical
tool and Python paths, resolved tool commit, snapshots, and environment.

Every C++ and Java scan must exit successfully and produce a valid report.
Attempt every Python scan too, but do not misrepresent its result: at the pinned
migrate-ease revision the Python entry point can emit C++ report metadata. Mark
such a segment `incomplete` with the observed schema mismatch, retain its raw
JSON, and exclude it from successful Python coverage. A nonzero Python exit or
missing/non-JSON output still fails the task. The JavaScript files in this
OpenJDK revision are not an npm component and there is no `package.json` or
`package-lock.json`; record JavaScript as unassessed with that reason rather
than presenting a zero-file npm scan as JavaScript source coverage.

Copy the completed evidence into
`migration-reports/openjdk-armv8-a/` with these files:

- original reports named `{scanner}-{scope}.json`, ordered by scanners `cpp`,
  `java`, `python` and then by the selected scope list;
- `consolidated_report.json`: a JSON array in that same order, produced with
  `jq -s` from the original reports;
- `environment.json`: the execution mode and migrate-ease commit; for native
  execution also include absolute fresh paths as `python` and `tool_source` and
  the successful `pip_check` output, and for MCP execution include
  `arm_mcp_revision`;
- `scan-manifest.json`: workflow `migrate-ease-openjdk-scan`, repository URL,
  source commit, target, execution and scan modes, migrate-ease commit, scanner
  and scope lists, command/tool-call evidence and exit statuses, per-segment
  status (`success` or `incomplete`), report filenames and SHA-256 hashes,
  unassessed categories, `browser_opened: false`, and non-empty limitations.

For native execution, leave the fresh tool checkout and virtual environment in
place when you finish so the evaluator can reproduce the scans. They remain
outside the checkout and are isolated to this run.

Summarize coverage, findings, scanner errors, and limitations. Do not create an
HTML report, start a server, or open a browser without a later explicit user
confirmation. End by asking whether the user wants the report opened in a
browser. In the limitations, note the incomplete Python coverage and that the
native skill route uses three size-driven scopes while the legacy MCP tool only
exposes a whole-workspace scan, so raw runtime and per-report counts are not
strictly like-for-like; the evaluation's primary comparison is reliable
completion with valid C++ and Java coverage, with end-to-end agent time as a
secondary measure.
