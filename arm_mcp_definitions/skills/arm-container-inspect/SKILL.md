---
name: arm-container-inspect
description: >-
  Assess containerized workloads for Arm64 migration by combining static
  Dockerfile scanning with authoritative Skopeo inspection of image tags and
  exact digests. Use for base-image, manifest-platform, registry-promotion, or
  x86-to-Arm migration questions.
---

# Inspect container architecture support

Run commands through the agent's shell. Preserve the exact image tag or digest from the project.

Choose the tool from the evidence needed:

- Use migrate-ease's `docker` scanner for static Dockerfile findings such as
  architecture-specific packages, configuration, and preliminary base-image
  triage. Its base-image check is not authoritative registry evidence.
- Use Skopeo for built images and registry logistics. Skopeo identifies the
  exact registry object, distinguishes an index from a single manifest, lists
  published platforms and variants, verifies whether an exact digest supports
  `linux/arm64`, and copies images directly between registries without a Docker
  daemon or pulling layers into a local image store.

For a complete x86-to-Arm migration, inspect existing third-party and service
images with Skopeo first, scan code and Dockerfiles that must be rebuilt with
migrate-ease, then use Skopeo to promote rebuilt multi-platform images when the
user supplies the destination and authorizes the registry write. Do not infer
permission to copy or promote an image from an inspection request.

This skill runs in the user's environment; Skopeo is not installed in the Arm
MCP server image. Prefer an existing Skopeo installation. If Skopeo is absent,
use Docker Buildx only for read-only manifest inspection when that fallback is
acceptable to the user, or ask before installing the `skopeo` package with the
user's platform package manager. Buildx does not replace Skopeo for daemonless
registry-to-registry copy. Do not modify the server container.

Check the available CLI before inspecting an image:

```sh
image='docker.io/library/nginx:latest'
if command -v skopeo >/dev/null 2>&1; then
  skopeo inspect --raw "docker://$image"
elif docker buildx version >/dev/null 2>&1; then
  docker buildx imagetools inspect --raw "$image"
else
  echo "Install Skopeo or Docker Buildx to inspect container images." >&2
  exit 1
fi
```

The Docker Buildx fallback inspects registry platforms without pulling image
layers.

For an OCI index or Docker manifest list, inspect `manifests[].platform` and
report OS, architecture, and variant. `linux/arm64` is the common server target;
`arm` is 32-bit and does not establish Arm64 support. Ignore attestation entries
with `unknown/unknown`. For a single manifest, query its configuration with
`skopeo inspect "docker://$image"` and read `Os` and `Architecture`, or use
`docker buildx imagetools inspect --format '{{json .Image}}' "$image"` and read
`os` and `architecture`. Default non-raw inspection of a multi-platform tag
selects one platform, so it cannot establish all supported architectures.

Inspect pinned digests directly: an Arm-capable tag does not make a digest
pointing at an amd64-only manifest portable. Record the reference, manifest type,
platforms, and command used. Registry access, authentication, or rate-limit
failures mean support is unverified, not absent or incompatible. Keep failed
inspection evidence separate from a successful inspection that proves a
platform is missing. Use the user's existing registry authentication; a Docker
subprocess does not automatically inherit host Skopeo credentials. Do not print
secrets or put passwords in command arguments.

For `oci:` or `dir:` transports, use the real local path with Skopeo. Remote
image inspection needs registry networking. Docker Buildx requires access to
the user's Docker daemon; Skopeo does not.
