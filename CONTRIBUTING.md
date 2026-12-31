# Contributing to Arm MCP Server

Thank you for contributing. This guide covers repository development, testing,
reproducible build inputs, and the reviewed release workflows.

## Repository Structure

- **`mcp-local/`**: The MCP server implementation
  - `server.py`: FastMCP server with knowledge-base search and skill registration
  - `utils/`: Helper modules for each tool
  - `data/`: Pre-built knowledge base (embeddings and metadata)
  - `Dockerfile`: Multi-stage Docker build
- **`arm_mcp_definitions/`**: Knowledge-search contract, server instructions, skill
  resources/prompts, and canonical CLI Agent Skills. Each server supplies its own
  search handler; see [sharing registrations](docs/shared-registrations.md).
- **`embedding-generation/`**: Scripts for regenerating the knowledge base from source documents
- **`arm_kb_search/`**: The independently versioned Python package used by
  other applications

## Versioning `arm-kb-search`

The root `pyproject.toml` builds `arm-kb-search`; it is not a shared workspace
manifest. Changes to `arm_kb_search/`, the root `pyproject.toml`, or other
packaged metadata must increase its independent semantic version. Embedding,
MCP tooling, and container-only changes do not require a package bump.

Use a patch bump by default, or a minor/major bump when the package API or
compatibility contract changes. The pull-request package job compares package
inputs and versions with the base branch, then builds the wheel using the
minimum supported Python version.

## Integration Testing

### Pre-requisites

- Use a full MCP image build for the complete suite. For a quick development
  build, run the [stdio smoke test](#testing-a-local-mcp-image).
- Install the locked test dependencies with `uv sync --locked --only-group test`
  within the `mcp-local` directory.

### Testing Steps

- Run the test script with
  `uv run --locked --only-group test pytest -s tests/test_mcp.py tests/test_retrieval_smoke.py`
- The tests start the MCP server and a separate offline retrieval container.
  The retrieval test runs all 50 smoke questions through the shared evaluator.
- All tests should pass without any errors. Warnings can be ignored.

## Reproducible MCP Build Inputs

The final MCP image build does not resolve or download Python or Ubuntu
packages. Those inputs are acquired separately by
the **Build MCP Input Bundle** workflow and published as a
private, multi-architecture OCI image at `ghcr.io/arm/mcp-build-inputs`.

The acquisition workflow runs natively on AMD64 and Arm64. For each
architecture it:

1. verifies the checked-in uv lock and exports hash-locked pip requirements;
2. downloads the exact Python wheels allowed by those hashes;
3. downloads the complete `.deb` closures from the recorded Ubuntu snapshot
   and checks every package against `mcp-local/build-inputs.lock.json`;
4. publishes those bytes and their lock metadata in a scratch image, then
   combines both architecture images into one private OCI image index.

`mcp-local/Dockerfile` selects the matching architecture from that index and
copies the files from it. Python and apt installation use only those local
files with network access disabled. The Ubuntu base image, input bundle, and
embedding vector-store image are all selected by immutable OCI digest. The
current input bundle is recorded in `container_images.mcp_build_inputs.reference`
in `mcp-local/build-inputs.lock.json`.

### Why the Build Uses Multiple Dockerfiles

Each Dockerfile represents a different trust or network boundary:

- `mcp-local/Dockerfile.inputs` has no `RUN` commands and starts from
  `scratch`. It packages the verified wheels, `.deb` files, and lock
  metadata into the multi-architecture OCI artifact that GHCR can store.
- `mcp-local/Dockerfile` is the final application build. It consumes the
  approved MCP-input and embedding artifacts by digest and installs their
  contents with networking disabled.
- `embedding-generation/Dockerfile.toolchain` creates the pinned Python and
  model environment used by the embedding pipeline.
- `embedding-generation/Dockerfile.acquire` is the controlled network phase
  that collects source material and publishes the resulting chunks.
- `embedding-generation/Dockerfile.vectorstore` consumes the pinned toolchain
  and chunks, generates the model index and metadata offline, and packages the
  output in a `scratch` artifact for the MCP image.

These could technically be stages in one large Dockerfile, but keeping the
artifacts separate lets the workflows publish, inspect, cache, approve, and
pin each boundary independently. It also makes it difficult for a supposedly
offline phase to acquire dependencies accidentally. `Dockerfile.inputs` is
the small adapter needed because GHCR stores OCI images rather than arbitrary
directories; using a `scratch` image adds no runtime operating system.

### Building the MCP Image

Authenticate Docker to GHCR before building because the build-input and
embedding images are private:

```bash
docker login ghcr.io
docker buildx build \
  --network none \
  --file mcp-local/Dockerfile \
  --tag arm-mcp:local \
  --load \
  .
```

The local build defaults to the Docker host's native architecture. GitHub
Release builds perform the same GHCR login and explicitly build both release
architectures from promoted inputs. PR integration builds reuse the promoted
input bundle when its fingerprint matches the checkout for that architecture.
Otherwise they stage a temporary bundle before running the final build offline.

### Building with Changed Python Dependencies

A change to `mcp-local/uv.lock` needs a matching input bundle. The final build
fails early if the pinned bundle contains a different lock. For a branch build
on Linux, use Docker and the uv version recorded in `generated_with.uv` in
`mcp-local/build-inputs.lock.json`. Stage and build an unpublished bundle for
the host architecture (the example uses `arm64`).

```bash
uv run --directory mcp-local --locked --only-group acquisition \
  python scripts/stage-build-inputs.py --arch arm64
docker buildx build --builder default --network none \
  -f mcp-local/Dockerfile.inputs -t arm-mcp-inputs:local --load mcp-local
docker buildx build --builder default --network none \
  --build-arg MCP_BUILD_INPUTS_IMAGE=arm-mcp-inputs:local \
  -f mcp-local/Dockerfile -t arm-mcp:local --load .
```

The default Docker builder can consume the locally loaded input image. The
acquisition script requires Linux; macOS developers can use the PR integration
runners or a Linux development host. After the source changes
merge to `main`, follow [Publishing and Pinning the Updated Bundle](#publishing-and-pinning-the-updated-bundle)
before starting a release.

### Quick Local Development Builds

For Python source changes, build on the latest public release from the
repository root:

```bash
docker buildx build --pull \
  --file mcp-local/Dockerfile.local \
  --tag arm-mcp:local \
  --load \
  .
```

This copies `server.py`, `utils/`, `arm_kb_search/`, and `arm_mcp_definitions/` over the released image
and reuses its Python environment and knowledge base. Omit
`--pull` during repeated edits to reuse the cached base, or select a particular
release with `--build-arg BASE_IMAGE=armlimited/arm-mcp:VERSION`.

To try additional Python packages, add a `RUN python -m pip install ...` line
before the source copies in `Dockerfile.local`. This modifies only the derived
image's existing `/app/.venv`; a fresh environment would require reinstalling
the release dependencies. This shortcut does not install changes from
`pyproject.toml` or `uv.lock` automatically. Use the full build above for OS,
Python dependency, or knowledge-base artifact changes.

### Testing a Local MCP Image

For either build, check imports and run the stdio test from the repository
root. The test starts the server without a project mount, checks tool and
skill discovery, reads the skill resources and prompts, and runs a search.

```bash
docker run --rm --network none --entrypoint python arm-mcp:local \
  -c 'import arm_kb_search; from arm_mcp_definitions import register_capabilities'
MCP_IMAGE=arm-mcp:local uv run --directory mcp-local --locked --only-group test \
  pytest -s tests/test_mcp.py::test_mcp_stdio_transport_responds
```

The packaged embedding model can be checked separately without network
access:

```bash
docker run --rm \
  --network none \
  --entrypoint python \
  arm-mcp:local \
  -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('/app/embedding-model', local_files_only=True, trust_remote_code=False)"
```

For a full build, tag the local image as `arm-mcp:latest` or set
`MCP_IMAGE=arm-mcp:local` and follow the [integration-test setup](#integration-testing).
The full suite checks that CLI binaries are absent. Quick builds inherit
any binaries installed in the base release.

### Runtime Egress Release Gate

The trusted release workflow validates each final AMD64 and Arm64 image after
the architecture-specific image is pushed and before the production
multi-architecture tags or GitHub release are created. The validator addresses
runtime behavior; the build-time network isolation described above is a
separate control.

Each image is selected by the immutable digest emitted by BuildKit and run with
Docker's `none` network. The runner's `strace` executable records network
syscalls from the MCP process and all children. Trace output is collected from
Docker's host-captured standard-error channel and persisted only after the
container exits; the image under test receives no writable evidence mount. The
workflow pins the Ubuntu package version, verifies the installed version, and
records it in both `runtime-egress-evidence.json` and the workflow summary. The
test exercises MCP startup, the embedded knowledge/vector search, the single-tool
catalog, and skill resource/prompt listing and retrieval. Any non-loopback IPv4 or IPv6 `connect`, `sendto`, `sendmsg`, or
`sendmmsg` destination fails the gate.
The production image sets `FASTMCP_CHECK_FOR_UPDATES=off` so FastMCP does not
contact PyPI during server startup; dependency updates remain a build/release
responsibility rather than a runtime side effect.
MCP communication over standard input/output, Unix-domain sockets, and local
loopback traffic are permitted because they cannot produce outbound traffic.

A negative control deliberately attempts DNS, UDP, TCP, HTTP, and HTTPS egress
to the documentation-only `203.0.113.0/24` range. The gate also fails unless
those attempts are both blocked and present in the trace, proving that an empty
application trace is meaningful. The workflow retains the raw traces, process
output, and `runtime-egress-evidence.json` for 90 days and adds a digest- and
platform-specific summary to the workflow run.

After both architecture gates pass, the release job retrieves their validated
image digests from workflow artifacts and creates the production manifest from
digest-qualified references. Mutable architecture tags are never used as
manifest sources, so the published AMD64 and Arm64 images are the exact images
that passed validation.

There are no approved unsolicited-runtime exceptions. Tools whose explicit
purpose is remote access are covered by the separate integration suite and are
not invoked by this offline gate. A future exception must be documented here
with its destination,
protocol, port, owner, and rationale, implemented as a narrow reviewed rule in
`mcp-local/scripts/validate-runtime-egress.py`, and approved before release.
Missing, skipped, or failed evidence in either architecture matrix leg prevents
the production manifest and release from being published.

### Inspecting the Published Inputs

The index and its platform manifests can be inspected without unpacking it:

```bash
MCP_INPUTS="$(jq -er '.container_images.mcp_build_inputs.reference' mcp-local/build-inputs.lock.json)"
docker buildx imagetools inspect "$MCP_INPUTS"
docker buildx imagetools inspect "$MCP_INPUTS" --format '{{json .Manifest}}' | jq
```

To inspect the actual files for the Docker host's native architecture:

```bash
docker pull "$MCP_INPUTS"
container_id="$(docker create "$MCP_INPUTS")"
docker cp "$container_id:/mcp-build-inputs" ./mcp-build-inputs-inspect
docker rm "$container_id"
find ./mcp-build-inputs-inspect -maxdepth 3 -type f | sort
```

The copied `metadata/` directory contains the checked-in dependency metadata
and the generated pip-compatible lock used during acquisition. The checked-in
manifest additionally records the published index digest, per-architecture
manifest digests, source commit, workflow run, and verification method.

### Refreshing the Inputs

Refreshing is deliberately a reviewed two-commit process because an OCI artifact
cannot contain its own not-yet-known digest:

#### Updating Python Packages

`mcp-local/pyproject.toml` is the only direct dependency declaration, and
`mcp-local/uv.lock` is the only checked-in transitive dependency lock. Use the
uv version recorded in `mcp-local/build-inputs.lock.json` to update the lock:

```bash
uv --version
uv lock --directory mcp-local --upgrade-package PACKAGE_NAME
```

Review and commit the `pyproject.toml` and `uv.lock` changes. Rebuild and promote
the input bundle before a release: the final Docker build verifies its bundled
lock matches the source lock and rejects stale dependencies. During input
acquisition, pinned uv exports a pip-compatible hashed lock from `uv.lock`.
That generated file is used to download the AMD64 and Arm64 wheelhouses and is
preserved as `metadata/requirements.lock` in the immutable GHCR input artifact;
it is not checked into the repository.

#### Updating the Python Interpreter

An interpreter upgrade changes the wheel ABI and the Ubuntu package closure.
Update all of the following together:

- `mcp-local/.python-version`;
- `project.requires-python` in `mcp-local/pyproject.toml`;
- `generated_with.python` in `mcp-local/build-inputs.lock.json`;
- `python-version` in `.github/workflows/build-mcp-inputs.yml`;
- the `--python-version` and `--abi` arguments in
  `mcp-local/scripts/stage-build-inputs.py`; and
- the builder and runtime Python packages in the Ubuntu package lock, if the
  selected Ubuntu base does not provide the new interpreter through the
  existing `python3` package.

Regenerate the uv lock, refresh the Ubuntu package manifests as described
below, and build both architectures before accepting the upgrade.

#### Updating Ubuntu Packages

For targeted runtime fixes, pin exact `package=version` entries and a
`noble-security` snapshot under `os_packages.runtime_security`. These packages
are resolved separately so the Python dependencies can stay on their existing
snapshot. Revisit the pins when updating the Ubuntu base image to avoid
downgrading packages already fixed in the base.

Change the snapshot timestamp and/or requested package roles in
`mcp-local/build-inputs.lock.json`. On Linux with Docker configured for both
target architectures, regenerate the exact `.deb` closures and hashes with:

```bash
python3 mcp-local/scripts/stage-build-inputs.py \
  --arch all \
  --skip-wheels \
  --refresh-os-lock
```

Review every package addition, removal, version change, and checksum change in
the manifest before committing it. The normal publication workflow does not
rewrite this lock; it fails if the snapshot produces different bytes.

#### Updating Container Images or Embeddings

Record immutable `@sha256:` references for new Ubuntu or MCP-input images. For
a multi-architecture image, also record its AMD64 and Arm64 platform manifest
digests. Keep the corresponding `UBUNTU_IMAGE` or `MCP_BUILD_INPUTS_IMAGE`
default in `mcp-local/Dockerfile` synchronized with the checked-in manifest.
Production must never consume a mutable tag.

Embedding updates use an automated promotion PR instead of being copied into
the MCP release directly:

1. Let **Build Offline Embedding Pipeline** run from `main` every Sunday at
   09:00 UTC, or start it manually for an out-of-band update.
2. The workflow publishes an immutable candidate vector-store image and opens
   or updates `automation/pin-embedding-vectorstore`.
3. The promotion branch updates both `container_images.embeddings` in
   `mcp-local/build-inputs.lock.json` and `EMBEDDINGS_IMAGE` in
   `mcp-local/Dockerfile`. It also records the embedding source commit and
   workflow run and proposes the next minor version in `mcp-local/server.json`.
4. Review the source revision, digest, and proposed version before merging.
5. Merge the approved promotion PR to publish the MCP release using that exact
   embedding digest and version.

The promotion workflow never merges its own PR. This preserves the reviewed,
checked-in digest as the release boundary and keeps MCP releases independent
from unsuccessful or unwanted embedding candidates.

#### Creating a Reviewed MCP Release

`mcp-local/server.json` is the checked-in MCP registry manifest and release
control file. Metadata-only changes are validated without publishing; changing
its version and matching OCI image identifier initiates a release.

Production releases are initiated only by a reviewed PR that updates
`mcp-local/server.json` on `main`. Embedding promotion PRs make this update
automatically as a minor release. For a release that does not promote a new
embedding, use the normal release procedure:

1. Start **Build MCP Image** manually and select `hotfix`, `minor`, or `major`.
   From the CLI, for example:

   ```bash
   gh workflow run build-mcp-image.yml -f release_action=hotfix
   ```

2. The workflow opens or updates a version PR with the matching semantic
   version change in `mcp-local/server.json`.
3. Allow the required status checks and security-team review to complete.
4. Merge the approved PR. The trusted workflow builds AMD64 and Arm64 images,
   verifies their provenance, and publishes the image tags and GitHub Release.
5. Verify the release using the digest and commit recorded in the GitHub Release
   and the [provenance verification guide](docs/provenance-verification.md).

For a dry run, start **Build MCP Image** with `release_action=dry-run`. Confirm
that both architectures and both runtime-egress checks pass, and that the
summary says no image, manifest, attestation, tag, or release was published.

To roll back a production release, do not overwrite or delete immutable release
tags or digests. Submit a new reviewed patch release that restores the last
approved source or input pins, merge it normally, and use the same trusted
workflow and provenance checks.

Generated PRs use the workflow's short-lived `GITHUB_TOKEN`. Because GitHub
leaves `pull_request` runs created by that token awaiting manual workflow
approval, the automation explicitly dispatches the required test workflows
against the generated branch after opening or updating the PR.

#### Publishing and Pinning the Updated Bundle

1. Merge the reviewed source-input changes into `main`. Changes to watched
   inputs such as `mcp-local/uv.lock` trigger **Build MCP Input Bundle**. For
   changes outside its path filters, such as an OS-package-lock-only update,
   start publication from `main`:

   ```bash
   gh workflow run build-mcp-inputs.yml --ref main -f dry_run=false
   ```

2. After both architecture jobs pass, review the workflow's promotion PR.
   Check the index digest, platform digests, source commit, and workflow run
   in `mcp-local/build-inputs.lock.json` and the matching
   `MCP_BUILD_INPUTS_IMAGE` default in `mcp-local/Dockerfile`.
3. Merge the promotion PR before starting the MCP release workflow. Release
   builds verify the input fingerprint and consume the promoted digest.

The publication workflow also creates a tag containing the source commit,
workflow run ID, and attempt. That tag is only a discovery aid; production
builds always use the digest.

#### Rolling Back an Input Update

Rollback is a reviewed pin change. Restore the last approved image references
and metadata in `mcp-local/build-inputs.lock.json`, and keep the corresponding
image defaults in `mcp-local/Dockerfile` synchronized. Submit the rollback
through the normal pull-request process and run the AMD64 and Arm64 integration
builds before release. Do not delete, overwrite, or retag the immutable GHCR
artifacts.

## Contribution guidelines

Contributions are welcome! Please feel free to submit issues or pull requests.

When contributing:
- Follow PEP 8 style guidelines for Python code
- Update documentation for any new features or changes
- Ensure the Docker image builds successfully before submitting

**Note:**
Images tagged `latest` and semantic version tags (e.g., `2.3.0`) should be treated as the **prod** environment, while dated tags (`YYYY-MM-DD-<run_number>`, e.g., `2026-05-31-123`) should be treated as the **stage** environment. The **dev** environment refers only to locally built images created by individual developers.


## Retrieval evaluations

The existing `embedding-generation/evaluate_retrieval.py` is the single runner:

- Every PR runs all questions in `evals/smoke.json` against the candidate MCP
  image's pinned corpus. Every case must retrieve an accepted source in its top
  five results. This pytest test is part of Integration Tests; repository administrators
  must keep that check required in the branch ruleset.
- The existing recurring embedding workflow runs `evals/benchmark.json` against
  the exact candidate corpus in a separate job with read-only permissions and
  retains a JSON report. Evaluation runs offline in the digest-pinned generator
  image with its locked dependencies; publication and promotion do not depend
  on benchmark success. Its summary compares
  overall, topic, and intent metrics with the benchmark from the latest
  successful run on the same branch, when available and compatible.
  All benchmark steps are report-only;
  execution failures are visibly reported but do not block publication.
  Corpus build and security failures still block publication, and its promotion
  PR still runs smoke.

Use the [local commands](embedding-generation/README.md#test-locally) to run a
full smoke or benchmark suite. For a source addition,
rebuild the corpus before evaluating; an old deployed/pinned corpus cannot
verify ingestion of that source.

### Adding questions and accepted URLs

Keep the checked-in smoke and benchmark questions, accepted URLs, and matching
rules fixed while improving retrieval. Additions to these suites require a
separate reviewed dataset change and a fresh baseline.
For proposed questions, use stable IDs and the existing topic/intent fields.
Describe one realistic developer need with accurate premises; avoid copied
titles, keyword stuffing, and duplicate intents.

Inspect the source content independently of its retrieval score. Each accepted
URL should support the question's central need; alternatives are independently
acceptable sources, not arbitrary pages that appeared in a run. Preserve exact
resource/version/platform identity and meaningful URL selectors. Review newly
found alternatives on their content before adding them. Do not broaden a label
or change a question simply to turn a miss into a pass.

Source keywords must truthfully describe the source and natural developer
vocabulary. Do not copy evaluation questions into metadata or add misleading
terms to improve individual scores. Existing smoke and benchmark matching rules
are documented with the runner; a change to those rules requires explicit review
and a fresh baseline.

### Investigating misses

Record the question ID, candidate corpus/code identity, expected and returned
URLs, rank, and any execution error. Check that the expected content was
actually ingested, inspect retrieved passages, and distinguish incorrect labels,
missing content, ranking misses, and execution failures. Compare with a report
using unchanged questions and rules before claiming a retrieval regression.

Smoke regressions, execution failures, broken ingestion, and demonstrated
regressions caused by the contribution require investigation before merge.
A valid new benchmark miss may be linked follow-up work when the limitation is
outside the contribution's scope and the contribution does not claim to fix it.
Keep that miss visible. Full-benchmark review uses introduced regressions on
comparable inputs, not a 100% score requirement or an arbitrary threshold.

If a source moves or an anchor becomes stale, verify the replacement against
the source content, including its section, version, and intrinsic identity.
Propose the correction separately with the old/new URLs and supporting evidence;
preserve the question ID and intent. After review, establish a fresh baseline.
A label correction is not a retrieval improvement. A valid label with a ranking
miss stays unchanged and becomes retrieval work.
