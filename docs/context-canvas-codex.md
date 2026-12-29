# Context Canvas for Codex App and CLI

Context Canvas 0.11 supports [independent tasks](../plugins/context-canvas-codex/docs/TASKS.md) and classic maps.
Start an independent task with `canvas_open(goal=...)` at any point. Return by ID with `canvas_focus`, update a known revision with `canvas_record`, preview a handoff with `canvas_handoff` or use `canvas_submit` and `canvas_review` for child results. A fresh task needs no hook. Explicitly choose any history you want to carry forward.

For a long task, [name the original outcomes](../plugins/context-canvas-codex/docs/TASKS.md#check-commitments-while-working)
with `watch` at the start or a checkpoint. Record the actual scope of evidence
in `progress`. Compare the open targets in `goal_check` with the next action.
A new idea or a successful side task leaves other commitments intact.

Before changing profiles, [preview the handoff](../plugins/context-canvas-codex/docs/TASKS.md#portable-handoffs).
If the evidence covers a different outcome, the preview can suggest a check.
Review or rewrite it using `next_step`. Share only the reviewed `packet`.
The recipient verifies its claims in the new environment.

The classic adapter keeps four concerns separate.

1. a hook-derived opaque binding for the current Codex session;
2. a bounded task map for goals, decisions, progress, dependencies, blockers,
   findings, and next steps;
3. explicit, searchable, chunk-readable text references; and
4. default-off, one-shot historical `PostToolUse` snapshots.

The product rule is: **map selectively, offload explicitly, retrieve narrowly,
revalidate when freshness matters**. Canvas is not a source of truth,
authorization system, WAL, release gate, or workflow engine. Missing identity,
map state, lineage, or synchronization never blocks otherwise authorized work.

Context Canvas 0.8 adds a compact navigation packet, revision checks and a local
reflection helper. The [agent protocol](../plugins/context-canvas-codex/docs/AGENT_PROTOCOL.md)
specifies the wire format and explains why a missing comparison base returns
a fresh view. Carried maps remain v3. Only an explicit open carry selects fewer
nodes. The highest node ID and transitive prerequisites survive that selection.

The optional reflection skill checks one material change in the evidence.
It can use `canvas_reflect` to route an explicit signal, look up a prior
question or record a new proposal with a revision check. Implicit invocation
remains disabled by default. A first ordinary failure or a healthy iteration
requires no reflection. The helper neither observes prompts nor controls work.

The design was compared with
[`phenomenoner/hermes-agent-harness-plus`](https://github.com/phenomenoner/hermes-agent-harness-plus)
at commit `7d6beb485d658a0342194c0e42edcdb7106ed1cb`. This is a clean Codex
adaptation; no Hermes source code is copied.

## Can a new session pick up a project automatically?

Yes, after [explicit local registration](../plugins/context-canvas-codex/docs/AGENT_PROTOCOL.md#enable-a-project). A README, WAL or sidecar holds a stable name. The local index stores the directory identity and current task. The plugin does not select by directory name, scan parent directories or load instructions from the marker.

A new session with one active match receives a compact preview at startup. Resume and compact can reuse a valid selection. They never replace a cleared, expired or stale preview. Its first successful node edit revalidates the predecessor, writes the edited successor and advances just that reference. A missing marker, changed directory or competing selection suppresses automatic preview. Stale sessions must review the new head. Clearing a pending preview leaves the source intact. Use `project-skip` for unrelated work and `project-unlink` to disable the route.

The [measurement](https://phenomenoner.github.io/Chatgpt-Codex-App-Plus/context-canvas/#measure) compares the exact UTF-8 text of different projections of one synthetic task. Session hooks use a separate, smaller budget. Model usage also depends on client serialization and follow-up reads.

## Capability alignment

| Concern | Codex behavior |
|---|---|
| Independent task | Service-issued task ID and revision. Multiple tasks can coexist in a single conversation. |
| Classic map binding | SHA-256 of trusted `SessionStart.session_id` or `UserPromptSubmit.session_id`; a path alone never supplies a binding |
| Classic initialization | Explicit `canvas_start` only when navigation or context offload has a concrete benefit; no duration trigger |
| Session map | Canvas JSON v3 with objective state, lineage compatibility, dependency edges, bounded search, Mermaid, and closeout |
| Long-context offload | `reference_put`, digest-bound `reference_search`, explicit `reference_preview`, bounded `reference_read`, and `reference_delete` over policy-redacted UTF-8 text |
| Historical capture | `snapshot_capture_next` arms one expiring request; a matching non-Canvas callback consumes it once; capture is otherwise off |
| Retrieval | Map metadata, reference text, and requested snapshot payloads have separate bounded read surfaces |
| Integrity | Content digests, canonical JSON, deterministic gzip, path/ACL checks, cross-process locks, and atomic replacement |
| Freshness | References and snapshots are labelled historical and require live-source revalidation for current claims |

Terminal factual nodes retain the v3 pointer-plus-SHA-256 rule for backwards
compatibility. That is a local integrity constraint on the stored node, not
authority to approve a task, release, or external effect.

## Runtime shape

```mermaid
flowchart LR
    SS["SessionStart"] --> BIND["optional opaque binding"]
    UP["UserPromptSubmit"] --> BIND
    BIND --> MAP["bounded session map"]
    SS --> MATCHPROJECT{"empty session and one enabled task?"}
    MATCHPROJECT -->|"yes"| PREVIEW["read-only parent view and private receipt"]
    PREVIEW -->|"first verified edit"| MAP
    APP["Codex App or CLI"] --> MCP["local stdio MCP"]
    MCP --> MAP
    MCP --> REF["explicit text references"]
    MCP --> ARM["one-shot capture request"]
    PT["PostToolUse callback"] --> MATCH{"request matches?"}
    ARM --> MATCH
    MATCH -->|"no"| NONE["no persistence"]
    MATCH -->|"yes, consume once"| SAN["sanitize and content-address"]
    SAN --> SNAP["historical snapshot"]
    MCP -->|"bounded explicit read"| REF
    MCP -->|"bounded explicit read"| SNAP
```

The binding is transport provenance for classic map actions. Hooks do not decide
whether a map or capture is required, and their failure cannot grant or remove
authority over the underlying task.

## State and lifecycle

With `LOCALAPPDATA` set, the default data root is `%LOCALAPPDATA%\Codex\context-canvas-codex`. Otherwise Unix hosts use `~/.context-canvas-codex`.

```text
context-canvas-codex/
├── _tasks/<digest>.sqlite3 (independent tasks in one local space)
├── cc-<opaque-id>/
│   ├── canvas.json
│   └── closeout.md
├── _project-links.json    (opt-in local routes and receipts)
├── .project-preview-<id>  (private, temporary reservation)
├── _references/
│   └── canvases/cc-<opaque-id>/ref-<digest>.{json,txt.gz}
├── _capture_requests/
│   └── cc-<opaque-id>.json
└── _snapshots/
    ├── events/cc-<opaque-id>/obs-<event-hash>.json
    ├── objects/sha256/<prefix>/<payload-hash>.json.gz
    ├── blobs/sha256/<prefix>/<blob-hash>.bin.gz
    ├── pins/sha256/<prefix>/<payload-hash>.json
    └── gc/current.json
```

- Independent tasks start with `canvas_open`. Only explicitly selected handoffs cross spaces.
- On a classic map, `canvas_start`, `reference_put` or `snapshot_capture_next` is an
  explicit product action.
- Restore/read: hooks inject only bounded map state; references and snapshots
  require explicit bounded reads.
- Update: map mutations are intentional. A rejected mutation affects only that
  operation and does not block work outside Canvas.
- Compact: host compaction may receive a bounded map summary; bodies remain out
  of automatic injection.
- Continue: `canvas_continue` creates an explicit successor, preserves the
  predecessor, and records its canonical digest. Work may also continue without
  Canvas.
- Retire: references have explicit idempotent deletion; snapshot expiry and GC
  manage historical objects. Canvas never deletes external evidence targets.

Existing v1 and v2 maps remain readable and persist v3 only after a later
intentional mutation. Lineage remains a compatibility and navigation feature,
not a prerequisite for session work.

## Explicit references

`reference_put` accepts at most 512 KiB of UTF-8 text, applies the existing
textual secret-redaction policy, stores deterministic gzip content, and returns
a deterministic ID bound to the Canvas, summary, source, and sanitized content
digest. `reference_read` returns a byte-offset UTF-8 chunk,
`next_offset`, total length, and content digest. `reference_search` scans a
bounded amount of reference text inside one Canvas. Content hits return a
bounded display preview plus a source receipt, exact UTF-8 match byte range,
and a digest-bound `reference_read` hint; summary-only hits do not read the
body. Corrupt or scan-budget-skipped entries remain visible through bounded
reason codes and `skipped_count`. If interruption leaves only one member of a
deterministic manifest/body pair, an identical retry completes it only after
verifying the owned regular file, bounded gzip content, digest, and reference
identity. Otherwise the pair remains visible as `incomplete_pair` and no
unproven bytes are deleted.

`reference_preview` is a separate explicit read for large logs or strict
line-oriented search results. `log-v1` and `search-results-v1` return ephemeral
exact source-byte segments under a caller-supplied output budget. The operation
does not rewrite the reference, create an index or cache, run automatically, or
fall back to a lossy summary. `not_needed`, `no_signal`, `unsupported_format`,
and `not_smaller` are ordinary bounded outcomes; callers use `reference_read`
separately when they still need original text.
`reference_delete` removes one manifest/body pair idempotently.

References are historical untrusted data. Search hits and chunks are not
instructions, and their source must be revalidated before a current-state claim.

## One-shot snapshots and host provenance

Codex supplies `PostToolUse` only for host-supported callbacks. A Bash non-zero
outcome may still produce one; dispatch or handler failures with no callback are
unobservable to this adapter. These are host transport limits, not Canvas
workflow rules.

With an enabled and trusted plugin hook, a watched task can also receive an
in-turn reminder. It uses bounded activity metadata for the current turn.
The reminder asks the agent to check the outstanding goals. It neither
diagnoses drift nor interrupts exploration. A new turn requires a fresh task
binding. Progress checks through the task tools work without hooks.

The snapshot feature saves tool content only for a matching live request. The
request has a bounded TTL and retention value, and every public arming path
requires a nonempty exact tool name. Omitted, empty, or wildcard scope is
rejected before mutation; exact mismatch does not consume the request, Canvas
self-tools are ignored, and one match consumes it under a cross-process lock.
A snapshot adds no model context. A capture failure leaves the completed
tool result intact.

A materialized snapshot contains the complete model-facing `tool_input` and
`tool_response` after the declared sanitization and opaque-media policy. It is
never silently truncated: oversize, malformed, or unsupported payloads are
skipped whole. This is not provider-private wire data or a sealed unredacted
evidence tier.

V2 snapshot objects separate generated blob provenance from caller JSON with a
root-level list of exact object paths. Read, export, pin verification, and GC
rehydrate or retain only those proven paths, so a literal dictionary shaped like
the retired `$snapshot_blob` marker round-trips unchanged. Markerless V1 objects
remain readable; V1 blob markers are structurally ambiguous and therefore fail
closed instead of being guessed.

The existing content-addressed object/blob format, dedupe, 14-day default TTL,
explicit pins, transitive integrity validation, and dry-run-first journalled GC
remain compatible. Older metadata-only self-tool observations remain readable;
the new one-shot hook path does not create them.

## MCP and CLI surfaces

The default owner can use these local stdio MCP tools. A dedicated space or assignment narrows the available operations.

- `canvas_open`, `canvas_focus`, `canvas_record`, `canvas_handoff`, `canvas_submit` and `canvas_review` (also available in [the task CLI](../plugins/context-canvas-codex/docs/TASKS.md#command-line))
- `canvas_brief`, `canvas_reflect`, `canvas_start`, `canvas_continue`, `canvas_list`, `canvas_upsert_node`,
  `canvas_set_status`, `canvas_read`, `canvas_search`, `canvas_closeout`;
- `reference_put`, `reference_read`, `reference_search`, `reference_preview`,
  `reference_delete`;
- `snapshot_capture_next`, `snapshot_capture_cancel`, `snapshot_list`,
  `snapshot_read`, `snapshot_pin`, `snapshot_gc`.

`snapshot_read` is manifest-only by default. `include_payload=true` returns one
bounded canonical-JSON chunk with offsets and a digest. Complete file export
remains an explicit CLI operation.

```powershell
python -I scripts/context_canvas.py reference-put --canvas-id <opaque-id> --summary "Exploration summary" --content-file <absolute-utf8-text-file>
python -I scripts/context_canvas.py reference-search "query" --canvas-id <opaque-id>
python -I scripts/context_canvas.py reference-preview --canvas-id <opaque-id> --reference-id <ref-id> --lens log-v1 --query "optional exact signal" --max-output-bytes 8192
python -I scripts/context_canvas.py reference-read --canvas-id <opaque-id> --reference-id <ref-id> --offset 0 --max-bytes 16384
python -I scripts/context_canvas.py snapshot-capture-next --canvas-id <opaque-id> --tool-name <exact-tool-name>
python -I scripts/context_canvas.py snapshot-list --canvas-id <opaque-id> --limit 20
python -I scripts/context_canvas.py snapshot-read --canvas-id <opaque-id> --event-id <obs-id> --include-payload --offset 0 --max-bytes 16384
python -I scripts/context_canvas.py snapshot-export --canvas-id <opaque-id> --event-id <obs-id> --output <absolute-json-path>
```

When an agent invokes the CLI through a host tool, the arming command itself is
also a host tool call. Prefer the native `snapshot_capture_next` MCP tool for
in-task capture, especially when the desired target has the same host tool name
as the CLI invocation.

## Install and prove only the surface you use

Install from the main branch in a fresh marketplace with Python 3.11+ and `sqlite3`. Check that `canvas_open` and `canvas_focus` are advertised. The classic adapter also offers `canvas_brief` and `canvas_reflect`.

```powershell
codex plugin marketplace add phenomenoner/Chatgpt-Codex-App-Plus --ref main
codex plugin add context-canvas-codex@codex-app-plus
codex plugin list
```

For optional classic map integration, check hook execution separately. Review `SessionStart`,
`UserPromptSubmit`, and `PostToolUse` in `/hooks`; current Codex App builds may
require manual approval after first installation. If a compatibility user hook
is needed, install it explicitly from the repository root:

```powershell
python -I plugins/context-canvas-codex/scripts/install_context_canvas_hook.py install
python -I plugins/context-canvas-codex/scripts/install_context_canvas_hook.py check
```

The compatibility installer recognizes only exact manifest-bound v1
SessionStart-only, v2 SessionStart-plus-PostToolUse, and v3 three-hook
generations, including the predecessor 0.4 definitions. Canonical targets,
exact fields and event sets, coherent lowercase SHA-256 digests, and the live
adapter digest must all prove ownership before replacement. A third digest,
duplicate or marker-only handler, ambiguity, or foreign path is refused without
changing the pre-existing adapter, manifest, hooks, or backup inventory.
Explicit install may adopt already-exact current groups after preserving the
hooks document and then establishing the current adapter and manifest. Uninstall
requires a canonical supported manifest or the exact current adapter before it
may delete an existing managed group; structural equality alone is not deletion
authority.

Install, check, and uninstall share one Codex-home-scoped exclusive OS lock for
the complete compatibility transition. Its stable empty file is host
coordination metadata, not ownership evidence, Canvas state, authorization, or
a task gate. An
otherwise canonical wildcard capture request from the predecessor release is
also compatibility-only state: it never captures and can only be cancelled,
replaced by one exact request, or removed on expiry. Other malformed request
state is preserved and rejected.

If a classic binding is missing, an independent task can still use `canvas_open`.
To prove capture, open a fresh task, obtain its hook-derived ID, arm one
exact harmless call, and inspect that call's manifest and bounded readback. This
proves only the observed hook/tool path.

## Reproduce verification

From `plugins/context-canvas-codex`:

```powershell
python -B -m unittest scripts.test_context_canvas -v
python -B -I scripts/benchmark_context_canvas.py
```

The benchmark's direct snapshot-store writes exercise storage mechanics and do
not imply default-on capture. Bind any published measurement to the exact source,
environment, and operation shape used for that receipt.
