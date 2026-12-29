# How Context Canvas is distributed

The [marketplace entry](../.agents/plugins/marketplace.json) loads one plugin from [its checked-in directory](../plugins/context-canvas-codex). The code, prompts, hooks, MCP entry point and plugin documentation are maintained together. Installation requires Codex with plugin and MCP support, plus Python 3.11 or later with SQLite.

## Existing installations

The GitHub repository is [phenomenoner/context-canvas](https://github.com/phenomenoner/context-canvas). The marketplace ID is still `codex-app-plus`, and the plugin key is `context-canvas-codex@codex-app-plus`. Keep these identifiers when updating. A second marketplace ID can create a separate installation.

1. Inspect the existing source with `codex plugin list --marketplace codex-app-plus --json`.
2. For a local checkout, keep its folder. In the matching clone, inspect `git remote -v`. Only if `origin` points at the former home of this same repository, update it with `git remote set-url origin https://github.com/phenomenoner/context-canvas.git`. A local marketplace continues to use its registered folder.
3. For an existing Git-backed marketplace tracking the default branch, use `codex plugin marketplace upgrade codex-app-plus`. Respect any intentionally pinned revision. Avoid adding a second source with the same marketplace ID.
4. Check the reported version and enabled state. In a fresh session, check for one `context-canvas` MCP service and the `canvas_open` tool. Review changed hook definitions individually in `/hooks` if you use them. Independent tasks do not require these hooks.

For a first installation, follow the [new registration instructions](../README.en.md#install). The release ZIP contains plugin files. The Git repository also contains the marketplace definition.

## What crosses a boundary

- **Processes on the same device.** The same local account, storage root and space can open the same persistent task by ID. A revision protects against stale writes. Process-only tasks disappear when the server exits.
- **Related work.** A child can submit a proposal. A parent reviews it against the original goal and current evidence.
- **Different profiles.** A handoff preview lets the author select text for a portable brief. The receiver creates an independent task. The brief conveys no access rights or verification status.
- **Classic maps.** A project can opt in to a bounded historical preview. Registration is local. A marker in a shared checkout cannot register another user's project.

[Task examples](../plugins/context-canvas-codex/docs/TASKS.md) · [Storage and consent](../plugins/context-canvas-codex/SECURITY.md) · [Technical reference](context-canvas-codex.md)

## Publishing

The [source list](../manifest/public-sources.json) permits only the reviewed files in the plugin directory. It cannot select an external source. The package [inventory](../manifest/public-lock.json) records each plugin file, normalized UTF-8 size and SHA-256 digest. The checker walks the public repository, rejects linked paths and sensitive files, and compares the plugin with that inventory. A deliberate `lock` operation refreshes only the inventory after successful scanning. There is no import from an installed plugin or a personal skill directory.

The checks workflow tests the repository and the plugin on Windows and Linux. The Pages workflow publishes the [website directory](../pages) from the default branch. Its root page contains the interactive example. The published measurement retains the original benchmark version and scope.
