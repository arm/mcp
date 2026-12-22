# CLI skills and MCP client compatibility

Arm MCP exposes only `knowledge_base_search` as a tool. Image inspection,
migration scans, assembly analysis and Go compiler checks run through the agent's
shell. The server ships their instructions as portable Agent Skills.

| Skill/prompt name | Resource URI |
| --- | --- |
| `arm-container-inspect` | `skill://arm-container-inspect/SKILL.md` |
| `arm-migrate-ease-scan` | `skill://arm-migrate-ease-scan/SKILL.md` |
| `arm-assembly-analyze` | `skill://arm-assembly-analyze/SKILL.md` |
| `arm-go-optimize` | `skill://arm-go-optimize/SKILL.md` |

## How the server publishes skills

The canonical files live in
`arm_mcp_definitions/skills/` and are copied to
`/app/arm_mcp_definitions/skills` in the image. Each has Agent Skills YAML
frontmatter (`name`, `description`).
FastMCP's built-in
[SkillsDirectoryProvider](https://gofastmcp.com/servers/providers/skills)
publishes them through `resources/list` and `resources/read`, including a
`skill://<name>/_manifest` resource with file sizes and SHA-256 hashes.
Same-named, zero-argument MCP prompts return the same document through
`prompts/list` and `prompts/get`. Server instructions point agents to these
entry points without putting every workflow into tool descriptions.

This uses standard resources and prompts, supported by existing clients.
The server does not advertise the newer
[`io.modelcontextprotocol/skills` extension](https://skills.extensions.modelcontextprotocol.io/):
the bundled FastMCP provider uses resource discovery, not that extension's
`skills/list` and `skills/get` methods. Reading a resource supplies context;
automatic installation or activation in a client's native skill system is a
separate client capability. No extra skill-loading MCP tool is registered.

## Go optimization references

The `arm-go-optimize` prompt returns the main instructions. For build selection,
allocation or regression analysis, read `skill://arm-go-optimize/references/rules.md`.
For vectorization, read `skill://arm-go-optimize/references/simd.md`. Use
`resources/read` with the full URI. Supporting files can be served through a
resource template even when they are absent from `resources/list`. If the client
only supports prompts, install the complete folder locally or attach the relevant
guide to the request.

## Loading instructions in clients

| Client | Loading path |
| --- | --- |
| Claude Code | Select a server prompt from slash-command completion, or attach its MCP resource. See [Claude MCP documentation](https://code.claude.com/docs/en/mcp). |
| VS Code / GitHub Copilot | Use **MCP: Browse Resources** or **Add Context → MCP Resources**, or select the server prompt from slash-command completion. See [VS Code MCP capabilities](https://code.visualstudio.com/docs/agent-customization/mcp-servers#other-mcp-capabilities). |
| Gemini CLI | Use the discovered skill prompt as a slash command, for example `/arm-migrate-ease-scan`; `/mcp` shows the server's resources and prompts. See [Gemini MCP documentation](https://geminicli.com/docs/tools/mcp-server/). |
| Codex and other clients with MCP resource access | List the `arm-mcp` resources and read the relevant `skill://` URI. For native skill discovery, install the files locally as below. |
| Clients exposing only MCP tools | Knowledge search works directly. Install or attach the skill files using the client's local instructions mechanism; the server cannot force resource/prompt support. |

These are protocol-compatible loading paths, not a claim that every client
automatically activates remote skills. A client must also provide a shell to
execute the workflow; a chat-only host can display commands for a person to run.
CLI execution uses the client's normal permissions, credentials, timeouts, and
filesystem access. The server does not execute commands when a skill is read.

## Installing the same skills locally

Copy the skill directories from `arm_mcp_definitions/skills/` into the skill directory
supported by your client. For example, from a repository checkout:

```sh
# Codex user skills; choose your client's directory if using a different host.
mkdir -p "$HOME/.agents/skills"
cp -R arm_mcp_definitions/skills/arm-container-inspect \
  arm_mcp_definitions/skills/arm-migrate-ease-scan \
  arm_mcp_definitions/skills/arm-assembly-analyze \
  arm_mcp_definitions/skills/arm-go-optimize "$HOME/.agents/skills/"
```

For an image-only installation, extract the same files to a fresh staging
directory, inspect them, and then copy the skill folders into the client's skill
directory. Set the image to the version/digest used by the project. This uses
Docker's copy operation and does not depend on extra utilities in the server
image:

```sh
skill_stage="$(mktemp -d)"
skill_container="$(docker create "${ARM_MCP_IMAGE:-armlimited/arm-mcp:latest}")"
docker cp "$skill_container:/app/arm_mcp_definitions/skills/." "$skill_stage"
docker rm "$skill_container"
```

Restart or reload the client's skills after installation. The CLI skills are
self-contained; they do not depend on the repository being available later.

## Migrating existing configurations

Remove `check_image`, `skopeo`, `migrate_ease_scan`, and `mca` from explicit MCP
tool allowlists and reload the server. Keep `knowledge_base_search`. Existing
stdio Docker configurations still work. Remove the `-v` argument and its
`/workspace` mapping unless you want to [persist logs](../README.md#logging).
CLI workflows use the client's source and report paths.

Skopeo, LLVM MCA, migrate-ease, Git, and their support packages are not bundled
in the server image. The skills run through the client's shell and contain the
user-environment prerequisite and isolated-install guidance. Scans retain
output files for review and validation.

## Validation

The container integration suite checks the legacy stdio wire format, real
knowledge retrieval, and bundled skill delivery. CLI workflows are tested in
their user environment rather than through the server image.
Client-specific UI behavior should be checked in the client versions used for
a release; protocol tests do not automate those UIs.
