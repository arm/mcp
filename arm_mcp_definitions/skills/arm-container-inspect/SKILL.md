---
name: arm-container-inspect
description: Inspect container tags and exact digests for Arm64 support using Skopeo or Docker Buildx from the command line. Use when assessing container images for an Arm migration.
---

# Inspect container architecture support

In the client's shell, set `image` to the project's exact image reference,
including its tag or digest. Prefer Skopeo for registry images.

```sh
skopeo inspect --raw "docker://$image"
```

If Skopeo is unavailable, use Docker Buildx to inspect the manifest without
pulling image layers.

```sh
docker buildx imagetools inspect --raw "$image"
```

If neither is available, ask before installing Skopeo with the platform
package manager.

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
failures mean support is unverified, not absent. Use the user's existing registry
authentication; a Docker subprocess does not automatically inherit host Skopeo
credentials. Do not print secrets or put passwords in command arguments.

For `oci:` or `dir:` transports, use the real local path with Skopeo. Remote
image inspection needs registry networking. Docker Buildx requires access to
the user's Docker daemon; Skopeo does not.
