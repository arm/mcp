<!-- Place this prompt file at .github/prompts/arm-migration.prompt.md in the repo root to enable it.
     Invoke using /arm-migration in the chat.
-->
---
name: 'arm-migration'
description: 'Scan a project and migrate to Arm architecture'
agent: 'agent'
---

Migrate the local project from x86 to Arm. Confirm that `arm-mcp` exposes `knowledge_base_search`. Load each skill only when needed from its `skill://<name>/SKILL.md` resource or same-named MCP prompt. Run its commands in the client shell. If the server or a required skill is unavailable, see the [installation guide](https://github.com/arm/mcp/blob/main/agent-integrations/agent-install-instructions.md) for server setup and local skill installation.

Steps to follow:

* Identify the project's languages and build system. Use `arm-migrate-ease-scan` for supported components in the local checkout. Keep reports outside the checkout and review findings before applying fixes.
* For container images, use `arm-container-inspect` to verify each exact tag or digest. Replace incompatible base images when necessary.
* Review Dockerfile packages and dependency manifests such as `requirements.txt` for native extensions, precompiled binaries, and architecture-specific libraries. Group related dependencies and use `knowledge_base_search` only when Arm guidance could change a compatibility decision or version choice.
* Adapt x86-specific build flags and intrinsics to the target CPU. Use `arm-assembly-analyze` when analyzing assembly performance.
* OPTIONAL: If you have access to build tools, rebuild the project for Arm, if you're running on an Arm-based runner. Fix any compilation errors.
* OPTIONAL: If you have access to any benchmarks or integration tests for the codebase, run these and report the timing improvements to the user.

Pitfalls to avoid:

* Don't confuse a software version with a language wrapper package version. For example, when checking the Python Redis client, check the Python package name "redis" rather than the Redis server version. Setting the Python Redis package version to the Redis server version in requirements.txt will fail.
* NEON lane indices must be compile-time constants, not variables.
* If you're unsure about Arm equivalents, use knowledge_base_search to find documentation.
* Be sure to find out from the user or system what the target machine is, and use the appropriate intrinsics. For instance, if neoverse (Graviton, Axion, Cobalt) is targeted, use latest SVE2 (or SVE for older neoverse).

If you have good versions to update for the Dockerfile, requirements.txt, and other files, change them immediately without asking for confirmation.

Provide a summary of the changes you made and how they'll improve the project.
