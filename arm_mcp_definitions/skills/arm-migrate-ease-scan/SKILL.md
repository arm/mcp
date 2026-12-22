---
name: arm-migrate-ease-scan
description: Download and run migrate-ease compatibility scanners to assess Arm portability (C/C++, Python, Go, Rust, Java, JavaScript, Dockerfile). Triggers on requests to scan local checkouts or remote repos for aarch64 migration.
---

# Assess a checkout with migrate-ease

Scan each relevant component with its supported scanner: `cpp`, `python`, `go`,
`rust`, `java`, `js`, or `docker`. Identify unsupported components as unassessed.
Use the client shell for these commands. Keep the setup and reports outside
the checkout.

## Prepare the scanner and target

Check for Git, Python 3 with `venv` and pip, and jq. The upstream preflight
also checks that Python can load the native libmagic library. On macOS this
is the Homebrew `libmagic` formula. On Debian or Ubuntu it is the system
libmagic runtime. Ask before installing missing system prerequisites.

Use Bash for the examples. Fetch the latest upstream revision for each
assessment and record its commit. Stop setup on an error and report the failed step.

```bash
set -e
tool_root="$(mktemp -d)"
report_dir="$(mktemp -d)"
git clone --depth 1 https://github.com/migrate-ease/migrate-ease.git "$tool_root/migrate-ease"
python3 -m venv "$tool_root/venv"
"$tool_root/venv/bin/python" -m pip install -r "$tool_root/migrate-ease/requirements.txt"
git -C "$tool_root/migrate-ease" rev-parse HEAD
```

For a local target, set `source_dir` to its absolute checkout path so the scan
includes edits on disk. For a remote target, clone the requested revision once
in this assessment's fresh temporary directory and record the commit. All
scanners in the assessment read this same checkout.

```bash
source_dir="$tool_root/target"
git clone -- "$repo_url" "$source_dir"
# Check out the requested revision here if one was supplied.
git -C "$source_dir" rev-parse HEAD
```

## Run the scans

Select the scanner and directory for each job. For a repository over 1 GB,
split the work across independent subdirectories and report each completed
scope. Exclude dependency trees (`.venv`, `node_modules`), caches
(`__pycache__`), and `.git`. When a scanner lacks an exclusion flag and the
scope contains these directories, scan a temporary filtered copy of the
working files, including uncommitted changes. Record the exclusions and map
findings back to the checkout.

Use `--march armv8-a` by default. For a cloud instance, check the installed
scanner's supported targets. Modules offering cloud options accept, for
example, `--vendor GCP --instance-type c4a`. The JavaScript scanner accepts
`--march` only for target selection. For GCP c4a, use `--march armv9-a`.
If the mapped ISA is unsupported, report the limitation and identify the ISA
used for any baseline scan.

In this Bash example, replace the example jobs with the planned scopes. Give
each job its own report path, including when several jobs use the same
scanner. Run from the tool directory so Python resolves the scanner modules
from the tool checkout.

```bash
cd "$tool_root/migrate-ease"
run_scan() {
  local scanner="$1" scope="$2" report="$3"
  shift 3
  [[ -d "$scope" ]] || { echo "Missing scan directory: $scope" >&2; return 1; }
  PYTHONPATH="$tool_root/migrate-ease" "$tool_root/venv/bin/python" \
    -m "$scanner" "$@" --output "$report" "$scope"
}

reports=("$report_dir/api-js.json" "$report_dir/web-js.json")
run_scan js "$source_dir/api" "${reports[0]}" --march armv8-a &
api_pid=$!
run_scan js "$source_dir/web" "${reports[1]}" --march armv8-a &
web_pid=$!

failed=0
wait "$api_pid" || { echo "api/js failed" >&2; failed=1; }
wait "$web_pid" || { echo "web/js failed" >&2; failed=1; }
for report in "${reports[@]}"; do
  if ! jq -es 'length == 1 and (.[0] |
      type == "object" and (.issues | type == "array") and
      (.errors | type == "array") and (.source_files | type == "array")
    )' "$report" >/dev/null; then
    echo "Missing or invalid report: $report" >&2
    failed=1
  elif jq -e '.errors | length > 0' "$report" >/dev/null; then
    echo "Incomplete scan: $report" >&2
    jq -r '.errors[]' "$report" >&2
    failed=1
  elif jq -e '.source_files | length == 0' "$report" >/dev/null; then
    echo "Unassessed scope (no files scanned): $report" >&2
    failed=1
  fi
done
if (( failed )); then
  echo "Assessment incomplete. Review individual reports in $report_dir" >&2
  exit 1
fi
jq -s '.' "${reports[@]}" > "$report_dir/consolidated_report.json"
```

Retain each report and record its scanner, source directory, target ISA,
findings, and scanner errors. Mark scopes with failed commands, invalid or
missing reports, or scanner errors as incomplete. Include findings from
partial reports. If a scan covered no files, mark that scope as unassessed.
Use `knowledge_base_search` for Arm-specific dependency guidance.

## Optional HTML view

Finish the requested assessment and any enclosing deliverables first. If the
user wants a browser view, generate HTML from the retained JSON covering scan
coverage, findings, errors, and source files. Serve the report directory with
`python3 -m http.server --bind 127.0.0.1 --directory "$report_dir"` on an
available port, verify the HTML is reachable, and open its localhost URL.
