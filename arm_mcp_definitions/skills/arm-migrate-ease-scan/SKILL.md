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

Check for Git and Python 3 with `venv` and pip. The upstream preflight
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

Run each applicable scanner from the tool checkout. Adapt this JavaScript
example to the scanner, source directory, and target ISA. Give each scan a
unique report filename, even when scanning multiple directories with the
same scanner. Run independent scans in parallel when practical.

```bash
cd "$tool_root/migrate-ease"
PYTHONPATH="$PWD" "$tool_root/venv/bin/python" \
  -m js --march armv8-a --output "$report_dir/app-js.json" "$source_dir"
```

## Verify coverage and summarize findings

- Check each command's exit status and read its JSON report. Mark the scan
  incomplete if the command failed, the report is missing or invalid, or
  the scanner reported errors.
- Compare the files and counts actually processed with the expected inputs
  for each scanner. A listed file can still be skipped during parsing. For
  example, check that the npm manifest count matches the manifests selected
  for scanning. Flag gaps as incomplete and mark scopes with no files
  processed as unassessed.
- Retain each report, including partial findings. Summarize coverage,
  findings, and errors across scans, identifying the scanner, source
  directory, and target ISA for each.

Use `knowledge_base_search` for Arm-specific dependency guidance.

## Optional HTML view

Finish the requested assessment and any enclosing deliverables first. If the
user wants a browser view, generate HTML from the retained JSON covering scan
coverage, findings, errors, and source files. Serve the report directory with
`python3 -m http.server --bind 127.0.0.1 --directory "$report_dir"` on an
available port, verify the HTML is reachable, and open its localhost URL.
