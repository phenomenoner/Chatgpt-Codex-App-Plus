# Context Canvas for Codex

**Pick up any task, even in the middle of a conversation.** Context Canvas 0.11 lets a Codex agent start a local task from a goal, park a detour, resume an exact revision and review another agent’s result. Independent tasks work without hooks, a project marker or a pre-existing ID.

[![A red thread from a stack of historical records to one handoff card](https://github.com/phenomenoner/Chatgpt-Codex-App-Plus/releases/download/context-canvas-codex-v0.8.0/context-canvas-handoff.png)](https://phenomenoner.github.io/Chatgpt-Codex-App-Plus/context-canvas/)

[Task guide](docs/TASKS.md) · [Optional project previews](docs/AGENT_PROTOCOL.md#enable-a-project) · [Classic packet format](docs/AGENT_PROTOCOL.md#decode-a-packet) · [Measure context size](https://phenomenoner.github.io/Chatgpt-Codex-App-Plus/context-canvas/#measure)

For a long task, add `watch` to keep the original goals visible as evidence arrives. A partial check or a new idea leaves unrelated commitments open. [See examples and the optional in-turn reminder](docs/TASKS.md#check-commitments-while-working).

## Try it

The agent can start a local map without waiting for a request when decisions, dependencies or checks would be useful later. Routine tasks can skip it. Hooks never classify prompts or create empty maps. Automatic history is a separate opt-in per project.

Use Codex with plugin and MCP support and Python 3.11 or later with the standard `sqlite3` module. For a new marketplace registration use the current main branch. If this marketplace is already configured, check its source and revision before updating.

```powershell
codex plugin marketplace add phenomenoner/Chatgpt-Codex-App-Plus --ref main
codex plugin add context-canvas-codex@codex-app-plus
codex plugin list
```

1. In a fresh conversation check that `canvas_open` is available. Call it with a goal such as `{"goal":"Find the first failing import"}`. Retain the returned `task_id` and `rev`.
2. Use `canvas_record` for a meaningful finding and next step. Call `canvas_focus` with that task ID to return after an interruption. A separate goal can have its own ID, even within this conversation.
3. For another agent, open a child and inspect the results in the parent’s inbox. For a different profile, preview `canvas_handoff`. A service check can leave delivery unverified. Use, edit or skip the suggested check before sharing the [reviewed packet](docs/TASKS.md#portable-handoffs).

### Optional project preview for classic maps

1. Review `/hooks` and start a new session. With a trusted binding, ask Codex to save a goal, an unresolved dependency and the next check on a classic map.
2. [Register the active map](docs/AGENT_PROTOCOL.md#enable-a-project) at the project root. A private registration pairs a stable name in `.context-canvas` or a Markdown file with the active map. Cloning a repository does not enable handoff.
3. Start a fresh session at the same root. Look for `mode="preview"`. Inspect one row with `canvas_read` or use the packet directly. The first successful node edit creates a successor. The predecessor remains available.

**What changes for the agent?** In the included 128-node synthetic task, a default `canvas_brief` selects 12 rows. A full `canvas_read` also returns the other 116 nodes and a Mermaid diagram. The agent can ask for changes since a known revision and retrieve the original evidence pointer only when needed.

## How it works

Independent tasks use a separate local store. The classic map adapter keeps four concerns separate.

- hook-derived execution identity for the current Codex session;
- an optional, explicitly continuable session map for goals, decisions, progress, dependencies, blockers, findings, and next steps;
- explicit, bounded text references for long-context offload, native search, and chunked retrieval; and
- a default-off historical snapshot store for the next explicitly requested Codex `PostToolUse` callback.

The split follows one rule: **map selectively, offload explicitly, retrieve narrowly, revalidate when freshness matters**. Canvas is a reference layer, not task authority, a source of truth, an authorization system, a WAL, a release gate, or a workflow engine. Missing Canvas state never blocks the underlying work.

The optional `context-canvas-reflection` skill and `canvas_reflect` turn explicit observations into one advisory decision. A first failure stays quiet. A repeated failure can prompt one discriminating check. Missing authority is referred to the owner. Explicitly saved questions can be recognized in the next conversation. Neither the tool nor the skill can approve an effect or run a background controller.

The adapter follows the factual-node to evidence-ref invariant from [`phenomenoner/hermes-agent-harness-plus`](https://github.com/phenomenoner/hermes-agent-harness-plus) at comparison commit `7d6beb485d658a0342194c0e42edcdb7106ed1cb`. It is a clean Codex adaptation; no upstream source code was copied.

## Capability map

| Capability | Codex adaptation |
|---|---|
| Start or return to any task | `canvas_open` issues an ID. `canvas_focus` retrieves one task, a history page or a chosen list. |
| Keep work separate | `canvas_record` checks the revision, tracks dependencies and records when results need another check. |
| Transfer or review work | `canvas_handoff` previews a portable summary. `canvas_submit` proposes a child result. `canvas_review` records a parent decision. |
| Resume with a small packet | `canvas_brief` returns prioritized rows, unresolved prerequisites and a revision. Use `since` for changes and `canvas_read(node=n)` to expand one row. |
| Automatic project handoff | Register a local reference. Only a single match can preview. Recheck the parent on first write and advance the project without replacing the source. |
| Continue a classic map | Only a trusted hook supplies the current classic ID. `canvas_list(compact=true)` returns candidates and revisions. `canvas_continue` copies the selected active map by default. Optional `carry="open"` requires its exact revision and retains a dependency-complete subset. |
| Reflect on a changed observation | `canvas_reflect` is advisory. Only an explicit note, existing active map and matching revision can record a proposal. |
| Classic map initialization | Call `canvas_start` only when a classic map or long-context offload would materially help. Hooks supply trusted transport identity; they never decide that a map is required. |
| Non-destructive reopen | Repeating `canvas_start` never overwrites an existing ID. A rephrased goal, cwd, or title returns reviewable conflicts instead of a blocking security error. |
| Objective versus blocker state | The durable objective is `active`, `completed`, or `abandoned`. Open problems are blocker nodes; a goal cannot be marked `blocked`. Legacy blocked goals restore as active objectives. |
| Evidence-backed semantic nodes | Terminal factual nodes require pointer plus SHA-256 evidence. A `snapshot://sha256/<digest>` pointer is verified and durably pinned before the node commit. |
| Explicit references | `reference_put` stores bounded policy-redacted text; content hits from `reference_search` include digest-bound UTF-8 byte ranges and a directly usable bounded `reference_read` hint; explicit `reference_preview` derives ephemeral byte-exact `log-v1` or `search-results-v1` slices; `reference_delete` removes one reference idempotently. An interrupted deterministic pair write is either verified and completed on retry or reported as bounded `incomplete_pair` corruption without deleting unproven bytes. Summary-only hits do not read the body. |
| One-shot historical tool snapshots | Capture is off by default. `snapshot_capture_next` requires one nonempty exact tool name and arms one expiring request for that matching non-Canvas callback; omission, empty input, and the former implicit wildcard are rejected before persistence. An otherwise canonical wildcard request left by the predecessor release is non-authorizing compatibility state: it can only be cancelled, replaced by an exact request, or removed on expiry. Other malformed requests remain intact and fail closed. |
| Content-addressed storage | Canonical JSON and extracted data-URL blobs are SHA-256 addressed, deterministically gzip-compressed, integrity-checked, and deduplicated. V2 snapshot objects keep generated blob provenance in path-bound root metadata, so an ordinary literal `$snapshot_blob`-shaped dictionary remains ordinary JSON. Supported textual base64 and percent-encoded data URLs, including unquoted MIME parameters, are decoded and redacted before persistence; opaque binary media is stored unchanged and explicitly labelled uninspected. |
| Retention | Ordinary snapshots expire after 14 days by default. GC previews an exact integrity-checked plan and is non-mutating unless `--apply`; referenced or explicitly pinned objects survive ordinary TTL cleanup. |
| Selective projection | Reference and snapshot bodies stay outside lifecycle injection and closeout. References have their own bounded search/read surface; snapshots require an explicit bounded payload read or complete CLI export. Only an intentional evidence pointer promotes a snapshot into the semantic map. |
| Historical truth | Manifests label snapshots `historical-only`, record capture and expiry times, and require revalidation before making a current-state claim. |
| Native tool surface | The local MCP server exposes `canvas_*`, `reference_*`, and `snapshot_*` tools. Reference reads, explicit previews, and opted-in snapshot payload reads are bounded; complete snapshot export remains an explicit CLI operation. |
| Concurrency | Writes use cross-process locks, atomic replacement, strict path checks, and a bootstrap lock that covers first-use directory hardening. The explicit compatibility installer separately serializes its own multi-file host-config transition through one stable OS lock; that coordination file is not Canvas state or task authority. |

“Full” means the complete model-facing payload supplied to the hook after the declared sanitization policy—not a provider-private wire response that Codex never exposed. Structured and textual assignments share the same normalized secret-key classifier, including suffix-qualified names, percent/form-encoded query keys, bracket/index decoration, JSON Unicode escapes, and bounded escaped wrappers. Any assignment key containing a malformed percent escape is redacted conservatively, and supported encoded/escaped representations are scanned to a bounded fixed point even after an earlier replacement. Secret-shaped keys and strings are replaced before storage while unrelated adjacent query parameters remain usable. Supported textual data URLs are canonicalized, decoded as UTF-8, and redacted before their bytes are persisted; if any MIME parameter value contains a recognized secret, that whole value becomes the redaction sentinel so the stored media type remains valid. Export follows V2 path-bound provenance to rehydrate only generated data-URL slots in canonical base64 form, preserving identical-looking caller dictionaries as literals. Markerless V1 payloads remain readable; a V1 object containing the old structurally ambiguous blob marker fails closed instead of guessing provenance. A malformed or unsupported `data:` value rejects the whole observation instead of being stored as an ordinary string. Other media is preserved byte-for-byte as `opaque-uninspected`, and the manifest is labelled `sanitized-with-opaque-media`; this is not a claim that image, audio, video, or arbitrary binary content was inspected for secrets. Payloads above the configured 64 MiB hook-input ceiling are skipped rather than silently truncated, and the hook fails open so archiving cannot break the original tool call.

Context Canvas calls do not recursively archive their own response bodies. Their event manifests retain bounded metadata only.

## State layout and identity

When `LOCALAPPDATA` is available, the default data root is the following directory. Other systems use `~/.context-canvas-codex`.

```text
%LOCALAPPDATA%\Codex\context-canvas-codex
```

Independent tasks use `_tasks/<space-digest>.sqlite3`. In-memory tasks last for one MCP process. See [storage and retry boundaries](docs/TASKS.md#storage-and-retry-boundaries) before sharing a profile. Classic semantic canvases remain in `cc-*` directories. References, one-shot capture requests and snapshots have separate paths.

```text
_project-links.json    (only after explicit project registration)
.project-preview-<id>  (private reservation for a pending preview)
_references/canvases/<opaque-canvas-id>/ref-<reference-hash>.{json,txt.gz}
_capture_requests/<opaque-canvas-id>.json
_snapshots/
  events/<opaque-canvas-id>/obs-<event-hash>.json
  objects/sha256/<prefix>/<payload-hash>.json.gz
  blobs/sha256/<prefix>/<blob-hash>.bin.gz
  pins/sha256/<prefix>/<payload-hash>.json
  gc/current.json
```

Lifecycle hooks derive an opaque binding from the exact Codex `session_id`. A path cannot supply an identity. Resume and compact can return an existing session brief. A fresh startup can select one registered task at the exact project root. Resume and compact can show a still-valid preview, but cannot select a new one. The packet is at most 1,024 UTF-8 bytes plus the binding and trust warning. A pending receipt stays private. Clear drops a pending preview. The turn hook refreshes the binding without injecting node text. Neither hook reads reference or snapshot bodies.

Schema v3 gives each initial Canvas a stable lineage ID. `canvas_continue` requires a current hook-provided ID and an explicit predecessor ID. It records the canonical predecessor digest and leaves the predecessor unchanged. A selected `expected_sha256` detects drift before the copy. References and snapshots remain scoped to their original session.

## App, MCP, CLI, references, and snapshots

Once the plugin is enabled, Codex App and CLI can use the bundled MCP tools. MCP supports bounded native reference and snapshot-payload reads. Use the CLI when a complete policy-sanitized snapshot must be exported to a local file.

Keep one MCP registration authority. The plugin-provided local stdio server is the default; do not
also retain a user-level `context-canvas` entry, because an absolute cache path can pin an older
plugin version and duplicate server processes after an upgrade.

For an older Codex build that cannot launch plugin-provided MCP servers, use this explicit-path
compatibility fallback only while the plugin-provided registration is disabled or unavailable,
then restart the Codex App:

```powershell
$python = (Get-Command python -ErrorAction Stop).Source
$server = (Resolve-Path .\scripts\context_canvas_mcp.py).Path
codex mcp add context-canvas -- $python -B -I $server
codex mcp get context-canvas
```

The final `get` output must show absolute paths for both `command` and the server script. Never
leave both registrations active. A fresh task must still call a `canvas_*` tool successfully;
configuration readback alone is not runtime proof.

```powershell
python -I scripts/context_canvas.py reference-put --canvas-id <opaque-id> --summary "Exploration summary" --content-file <absolute-utf8-text-file>
python -I scripts/context_canvas.py reference-search "query" --canvas-id <opaque-id>
python -I scripts/context_canvas.py reference-preview --canvas-id <opaque-id> --reference-id <ref-id> --lens log-v1 --query "optional exact signal" --max-output-bytes 8192
python -I scripts/context_canvas.py reference-read --canvas-id <opaque-id> --reference-id <ref-id> --offset 0 --max-bytes 16384
python -I scripts/context_canvas.py reference-delete --canvas-id <opaque-id> --reference-id <ref-id>
python -I scripts/context_canvas.py snapshot-capture-next --canvas-id <opaque-id> --tool-name <exact-tool-name>
python -I scripts/context_canvas.py snapshot-list --canvas-id <opaque-id> --limit 20
python -I scripts/context_canvas.py snapshot-read --canvas-id <opaque-id> --event-id <obs-id> --include-payload --offset 0 --max-bytes 16384
python -I scripts/context_canvas.py snapshot-export --canvas-id <opaque-id> --event-id <obs-id> --output <absolute-json-path>
python -I scripts/context_canvas.py snapshot-pin --sha256 <payload-sha256> --reason "Referenced by incident finding"
python -I scripts/context_canvas.py snapshot-gc
python -I scripts/context_canvas.py snapshot-gc --apply
```

`reference-preview` is always an explicit read. `log-v1` selects deterministic first/last, query, error, stack/context, and warning lines; `search-results-v1` accepts strict `path:line[:column]:content` rows and preserves the first query hit per file before additional hits. Every segment is an exact UTF-8 source byte range bound to the stored digest. `not_needed`, `no_signal`, `unsupported_format`, and `not_smaller` are ordinary bounded outcomes: the tool neither invents a summary nor silently falls back to an ordinary chunk. It writes no cache, index, telemetry, or derived reference.

The ordinary semantic map remains intentional:

```powershell
python -I scripts/context_canvas.py init --canvas-id <opaque-id> --goal "Bounded goal" --cwd <absolute-workspace>
python -I scripts/context_canvas.py list --limit 8 --cwd <absolute-workspace>
python -I scripts/context_canvas.py continue --canvas-id <current-opaque-id> --predecessor-canvas-id <prior-opaque-id>
python -I scripts/context_canvas.py upsert --canvas-id <opaque-id> --kind plan --status planned --summary "Inspect the boundary"
python -I scripts/context_canvas.py search "boundary" --canvas-id <opaque-id>
python -I scripts/context_canvas.py closeout --canvas-id <opaque-id> --no-write
```

To promote a snapshot as durable evidence, attach its exact URI and digest to a factual node. The store verifies the URI, object, every transitive blob, digest, length, and declared media policy, then pins the object before committing the Canvas mutation.

## Hook installation

The plugin bundles three hooks:

- `SessionStart` restores bounded semantic state;
- `UserPromptSubmit` refreshes the current opaque ID and objective state without interpreting the prompt or writing a map.
- `PostToolUse` checks for an explicit snapshot request. Separately, a task with `watch` can receive one advisory progress check during a long turn. Neither mechanism can stop an operation.

If the current Codex build does not execute plugin-bundled hooks, install the same audited hook set through the user configuration layer:

```powershell
python -I scripts/install_context_canvas_hook.py install
python -I scripts/install_context_canvas_hook.py check
```

The installer migrates only exact manifest-bound v1 SessionStart-only, v2 SessionStart-plus-PostToolUse, and v3 three-hook generations, including the predecessor 0.4 definitions. Each manifest must use its exact field and event set, canonical targets, coherent lowercase SHA-256 digests, and a live adapter matching either the manifest-bound bytes or the current candidate. A third digest, duplicate or marker-only handler, ambiguous ownership, or foreign path is refused before any owned configuration bytes are changed. Peer handlers are preserved, and interrupted script-first recovery is allowed only when the unmanifested bytes exactly match the current source. Explicit install may adopt already-exact current groups by first backing up the hooks document and then establishing the current adapter and manifest. Uninstall requires either a canonical supported manifest or the exact current adapter before deleting any existing managed group; structural equality alone is not deletion authority.

`install`, `check`, and `uninstall` share one Codex-home-scoped exclusive OS lock across the complete adapter, manifest, and hook transition. The stable empty lock file may remain after uninstall so cooperating processes cannot split lock identities; it is host coordination metadata only, not Canvas state, authorization, or a workflow gate. Re-run `install` after each plugin upgrade.

Codex invokes `PostToolUse` for supported tool results. A shell command that exits with an error can also produce a callback. Canvas stores a tool snapshot only on explicit request. A watched task uses separate, bounded activity metadata for reminders. Check coverage in a fresh task after installation. See the [official hook behavior](https://learn.chatgpt.com/docs/hooks#posttooluse).

## Performance probe

Run `python -B -I scripts/benchmark_context_canvas.py --agent bytes` for an isolated context-size and handoff exercise. Use `--agent samples` to obtain the exact synthetic text for offline tokenization.

Run the reproducible probe on the target machine:

```powershell
python -B -I scripts/benchmark_context_canvas.py
```

The probe reports persistent MCP reads, fresh CLI startup, snapshot-store writes, warmed content dedupe, manifest reads, exact GC preview, and cold small/large hook execution as machine-readable JSON. The store-write measurements exercise storage internals directly; they do not imply default-on product capture. GC verifies event/object/blob relationships and includes orphan discovery. Snapshot latency depends strongly on Python startup, ACL verification, storage, antivirus, concurrent load, and payload shape.

## Security and truth boundary

- The snapshot layer stores policy-sanitized structured/textual content plus explicitly labelled opaque media from the model-facing payload, not a sealed unredacted evidence tier and not provider-private transport data.
- One-shot capture and explicit references have no sealed-secret tier. If preserving an unredacted secret is genuinely necessary, use a separately approved encrypted evidence system.
- Export answers “what did Codex see then?” It does not prove the source is still current; manifests require revalidation.
- Snapshot bodies never participate in Canvas search or lifecycle injection. MCP exposes only explicit bounded chunks; complete export is a separate CLI boundary.
- The store verifies the protected private-root ACL in every process and rejects descendant aliases, reparse points, hard links, non-regular files, corrupt hashes, invalid manifests, and unprovable locks. GC recomputes and validates the journal plan identity before mutation, derives remaining work from current verified state after interruption, and sweeps unreferenced objects and blobs.

See [SECURITY.md](SECURITY.md) and [docs/SNAPSHOT_STORE_DESIGN.md](docs/SNAPSHOT_STORE_DESIGN.md).

## Activation and retirement

Verify independent tasks in a fresh conversation with `canvas_open` followed by `canvas_focus`. If a classic session map is needed, inspect `/hooks` and check the Context Canvas trust state. Some Codex hosts require manual review after installation or an update. For an end-to-end capture check, obtain a new opaque ID from `SessionStart`, arm one harmless exact tool call and verify the new manifest. Capture remains off by default.

To retire a project link, use `project-unlink` first. For the compatibility adapter, run `python -I scripts/install_context_canvas_hook.py uninstall` to remove only managed user-hook groups whose ownership is witnessed by the canonical manifest or exact current adapter, and to recoverably retire owned files. Disable the MCP server and skill before archiving the plugin and its data root. External evidence targets remain outside Canvas ownership and are never deleted by these commands.
