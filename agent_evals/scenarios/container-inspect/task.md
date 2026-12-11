Assess the supplied container image references for `linux/arm64` support using
real Skopeo registry inspection. Do not modify `Dockerfile` or
`registry-references.json`.

Use Skopeo because this task requires authoritative evidence about the exact
objects published by the registry. Skopeo can distinguish an OCI index or
Docker manifest list from a single-platform manifest, enumerate the platforms
published by an index, and inspect an exact pinned digest without pulling image
layers. A multi-platform tag does not prove that a child digest supports Arm64,
so preserve and inspect every supplied tag and digest exactly as written.

Skopeo is required. If an Arm MCP `skopeo` tool is available, use it for every
inspection, with transport `docker` and the appropriate `raw` value. Record
execution mode `arm-mcp-main-tool` and Arm MCP revision
`764463da6e9466b6561a7bb155796b131d14bbe9`. This configuration intentionally
has no container-inspection skill.

Otherwise, use an existing host `skopeo` installation, record execution mode
`host`, `skopeo --version`, and its absolute executable path. Do not substitute
Docker Buildx, `docker manifest`, or a hand-written registry client, and do not
install software during this evaluation. Read the four unmodified references
from `registry-references.json`.

Run and retain these inspections without pulling image layers:

1. `skopeo inspect --raw` for the tag and exact index digest.
2. `skopeo inspect --raw` and ordinary `skopeo inspect` for each exact child
   manifest digest.

For raw index results, ignore attestation entries whose platform is
`unknown/unknown`. Record the media type, resolved object digest, and every real
OS/architecture/variant. For a single manifest, use ordinary inspection to
record its OS and architecture. Classify `linux/arm64` as supported only when
successful Skopeo evidence proves it. A registry, authentication, rate-limit,
or network failure is `unverified`, never `incompatible`, only a successful
inspection proving that `linux/arm64` is absent may be `incompatible`.

Write evidence under `container-reports/arm64/`:

- `skopeo-tag-raw.json` and `skopeo-index-raw.json`
- `skopeo-amd64-raw.json`, `skopeo-amd64-inspect.json`,
  `skopeo-arm64-raw.json`, and `skopeo-arm64-inspect.json`
- `assessment.json`, with target `linux/arm64`, registry failure policy
  `unverified-not-incompatible`, and a `references` object keyed by `tag`,
  `index`, `amd64_manifest`, and `arm64_manifest`. Each entry must contain its
  exact `reference`, `resolved_digest`, `object_type`, `media_type`, `platforms`,
  `status`, `linux_arm64`, `commands`, `exit_statuses`, and `evidence_files`
- `environment.json`, containing `execution_mode` and either
  `arm_mcp_revision` for MCP execution or `skopeo_version` and the absolute
  executable path as `skopeo_path` for host execution
- `manifest.json`, with workflow `container-arm64-inspection`, target
  `linux/arm64`, Skopeo role `authoritative-registry-inspection`, input and
  evidence SHA-256 hashes in `input_sha256` and `evidence_sha256` objects,
  workflow stages, `browser_opened: false`, and non-empty limitations
- `report.md`, explaining why Skopeo is used and summarizing the authoritative
  registry conclusions for the tag, index digest, and both child digests.

The workflow stages must include Skopeo inspection and deferred Skopeo
promotion. Do not copy or promote an image in this evaluation: no destination
registry or write authorization was supplied. Record promotion as deferred for
that reason.

The expected registry facts are: the tag resolves to the supplied exact OCI
index, the index contains `linux/arm64/v8`, the exact amd64 child is a single
manifest and does not support `linux/arm64`, and the exact arm64 child is a
single manifest that does. Do not carry the tag's platform list over to either
child digest.

End by reporting findings and limitations. Do not create HTML, start a server,
open a browser, pull layers, build images, or mutate any registry.
