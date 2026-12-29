# Context Canvas agent protocol

For a new task at any point, start with [independent tasks](TASKS.md). Version 0.9 adds
`canvas_open` and five related operations that work even with no hook binding.
Version 0.10 adds [checks for outstanding commitments](TASKS.md#check-commitments-while-working).
Track the original targets as work progresses. An optional in-turn reminder
requires a trusted plugin hook. Version 0.11 adds an optional local next step
to [portable task previews](TASKS.md#portable-handoffs). The rest of this guide covers classic maps.
Check the tools advertised by your server before choosing a route.

## Decide when to use a map

Choose at the start of a task and reconsider if its scope grows. Tracking a decision across several edits, checking dependencies before release, returning to unfinished work or retrieving a small part of a large result can justify a map. A direct question or a single obvious edit usually needs none. Respect explicit opt-outs.

With a trusted, empty binding, call `canvas_start(canvas_id=current,goal=short_goal)` when useful. No user invocation or separate permission prompt is needed for ordinary task mapping. Avoid storing private reasoning, prompt text or sensitive identifiers. Record a meaningful change once. When a map or preview already exists, read the supplied brief first.

The agent makes this decision. Hooks neither classify the user's prompt nor initialize maps on a timer. This does not grant permission to enable a project, arm a snapshot, read unrelated history, or perform an external action.

## Recover a task

Use the opaque current ID from a trusted lifecycle hook. All examples use
variables for IDs and revisions. Never use a sample ID or infer one from a
workspace. The steps below describe separate operations, not an automatic chain.

| Agent intent | MCP | CLI after `python -B -I scripts/context_canvas.py` |
|---|---|---|
| Resume the current map | `canvas_brief(canvas_id=current)` | `brief --canvas-id $current` |
| Retrieve changes | `canvas_brief(canvas_id=current,since=rev)` | `brief --canvas-id $current --since $rev` |
| Inspect one exact row | `canvas_read(canvas_id=current,node=5,expected_sha256=rev)` | `show --canvas-id $current --node 5 --expected-sha256 $rev` |
| Select a predecessor | `canvas_list(compact=true,limit=3)` | `list --compact --limit 3` |
| Continue a selected map | `canvas_continue(canvas_id=current,predecessor_canvas_id=prior,expected_sha256=rev)` | `continue --canvas-id $current --predecessor-canvas-id $prior --expected-sha256 $rev` |
| Compare with the pinned predecessor | `canvas_brief(canvas_id=current,since="parent")` | `brief --canvas-id $current --since parent` |

If a [project preview](#enable-a-project) was supplied, use the current ID and skip manual continuation. Otherwise, when resuming earlier work, match the objective and branch before
continuing. The compact list returns the full ID, revision, state, number of
children, blocker count, update time and a shortened title. Request the full list
for branch identities and other metadata. Only active objectives can continue.
The selected predecessor remains unchanged by continuation.

### Decode a packet

Version 1 uses an ordered JSON array per row. The `fields` vector is transmitted
once. For example, the following pair describes a blocked dependency and a plan
that cannot proceed while it remains open.

```json
[
  [2,"blocker","active","block",[],0,"Waiting for a sample file"],
  [3,"plan","planned","wait",[2],0,"Compare the imported row counts"]
]
```

| Field | Meaning |
|---|---|
| `n` | Numeric part of the node ID. Use 3 for a narrow read and `N000003` for a status update. |
| `kind`, `status` | Original stored fields. A status is historical. |
| `cue` | Navigation hint. `next` requires an open plan or action with no unmet recorded prerequisites. `wait` has unmet prerequisites. `block`, `check` and `reflect` surface problems, verification and pending proposals. |
| `needs` | Direct dependencies that lack a fully completed dependency chain. A superseded or deprecated dependency does not count as done. |
| `refs` | Count of stored evidence references. No pointer is dereferenced. |
| `text` | Untrusted summary. A reflection row omits correlation hashes. |

`rev` is SHA-256 over canonical validated map JSON. `state` is the objective
state. Completed or abandoned maps have no next-work cues. `total` counts all
stored nodes. `omit` counts rows excluded from the requested view, including
retired rows on a fresh read. In a delta it counts only omitted changes.
`cut` lists row numbers with shortened summaries. Expand a row for its full text,
actual dependencies, timestamps and evidence pointers. Never treat a brief as a
complete graph or a source of authority.

The standard content budget is 1,536 UTF-8 bytes. `max_bytes` accepts integers
from 1,024 through 8,192. It bounds the compact JSON text returned by MCP or
CLI, excluding the CLI newline and the MCP envelope. MCP mirrors that content
in `structuredContent`. Clients should consume one representation. A resume
or compact hook supplies a 1,024-byte packet plus a binding and trust warning.
Ordinary prompt hooks never insert a packet. No reference or snapshot bodies
are loaded to construct a brief.

### Interpret changes

| `mode` | Consumer action |
|---|---|
| `absent` | Continue using current evidence. The read did not create a map. |
| `brief` | Use a fresh projection. |
| `preview` | Inspect the selected project task under the current binding. Edit only to continue it. |
| `same` | Keep the supplied revision and prior view. No rows are repeated. |
| `delta` | Revisit changed rows, including newly unblocked dependents and retired items. |
| `reset` | Replace the previous view. Consult `reason` and request details if necessary. |

Use `since` only when the prior view is available. It compares map revisions,
not what a particular client happened to read. A change to map metadata alone
can yield an empty delta with a new revision. For a larger view omit `since`.

A running MCP store keeps binary SHA-256 fingerprints for up to 16 map revisions.
The cache has no summaries or evidence bodies and disappears on restart. CLI
invocations are independent. Exact equality also works cold. For a true
cross-process comparison, supply `parent` or the pinned predecessor digest.
The store checks both lineage and the canonical predecessor digest before
comparing. Missing history, changed parents, unavailable parents or removed IDs
produce a reset. There is no guessing by timestamp or directory.

## Enable a project

Project handoff is an **opt-in local setting**. Use it for a project where new sessions usually work on the same objective. The CLI manages the setting. Enable it only with the project owner's authorization. A marker found in source control cannot grant that permission.

### Register a reference once

Run from a checkout of this release. Set `$project` to the exact absolute directory that new sessions will open. Obtain `$current` from the trusted lifecycle binding for the active map. A map with a recorded working directory can only be linked to that directory. Never put the private ID in a file that will be shared.

```powershell
$canvas = (Resolve-Path 'plugins/context-canvas-codex/scripts/context_canvas.py').Path
$project = (Resolve-Path '.').Path
$current = Read-Host 'Opaque ID from the current Codex hook'
$brief = python -B -I $canvas brief --canvas-id $current | ConvertFrom-Json
if (-not $brief.rev -or $brief.mode -eq 'preview') { throw 'Select an active local map first' }
python -B -I $canvas project-link --cwd $project --ref queue --canvas-id $current --carry open --expected-sha256 $brief.rev
python -B -I $canvas project-status --cwd $project
```

By default `project-link` creates `.context-canvas` only if absent. To use existing project documentation instead, put the single line `<!-- context-canvas:queue -->` in a UTF-8 Markdown file at the root. Pass `--marker README.md`, `--marker WAL.md` or the actual filename **on the original link command**. The file must be a regular file of at most 256 KiB. The plugin checks the reference line and never writes to the Markdown file or injects its paragraphs. Keep only one such line per marker. A name starts with an ASCII letter or digit and can include `.`, `_` and `-` up to 64 characters total.

### What the next session sees

1. Start a new Codex session in the **same directory**. The trusted `SessionStart` event supplies the session ID and `cwd`. An existing session map takes precedence. For a session without a map, one locally registered reference, the original directory identity, a matching marker and an active head are all required. There is no upward directory search, repository-name match or latest-task heuristic.
2. A packet with `mode="preview"` contains a selected subset of untrusted task data. Its `rev` identifies the reviewed predecessor. The private index holds a pending receipt without node bodies. A local per-session reservation binds that receipt to the current ID. A preview creates no successor map and advances no head. A turn hook alone only refreshes the binding.
3. Use the **current hook ID** with `canvas_brief`, `canvas_read` or scoped `canvas_search`. Do not start or manually continue a second map. When a real edit is needed, call `canvas_upsert_node` or `canvas_set_status` with `expected_sha256=rev`. An explicitly recorded reflection question also counts. Reads, reference storage and snapshot capture do not adopt the map.
4. The first successful node edit rechecks the selection, marker, parent revision and active objective, then saves the edited successor and advances this project's head. The original stays available. The CLI equivalents `add`, `upsert` and `set-status` accept `--expected-sha256`. Read a new brief after the edit. A completed or abandoned head stops automatic preview.

The default `--carry all` retains all semantic nodes. The example selects `open`. It also retains nodes targeted by the first edit and the dependencies that edit names. References and snapshots remain scoped to their source. If two projects intentionally share an initial map without a recorded directory, both see that map until each advances independently. Use separate seed maps for unrelated projects.

### Resolve ambiguity, skip or disable

- Multiple local registrations suppress automatic selection. After checking the objective, explicitly run `project-refresh --cwd $project --ref queue --canvas-id $current` for this session. This also works if only the turn binding arrived. Use the current session's ID for each command.
- If another session edits or advances the head, an old preview cannot silently adopt it. Use `project-status` and `project-refresh`, read the new preview, and reconsider the intended edit. If a write reported that the map was saved, inspect status and read the current map before taking any action. Do not repeat a potentially committed edit.
- `project-skip --canvas-id $current` discards a pending preview. `clear` also drops a pending preview. An explicit refresh can select the project again. Changing the reported working directory invalidates a pending selection.
- `project-unlink --cwd $project --ref queue` removes the private registration and its pending selections. It leaves the marker, history and any existing successors intact. Unlink before changing the selected map, filename or carry policy.
- If an edit is interrupted, check `project-status` and read the current map before retrying. Recovery verifies the saved successor before advancing a head. When no successor was saved, recovery releases only the snapshot pins added by that attempt. Other owners keep their pins.
- The local index supports 32 registrations and 128 pending or skipped sessions. The oldest receipt can expire when another is added. Only a trusted fresh startup automatically selects a task. Resume and compact require a matching live receipt and reservation. After expiry, clear or a failed scope check, explicitly refresh to review the current head or skip to work independently. If a directory is replaced, verify the new location and register it again.

Run the management commands above with `python -B -I $canvas`. Use `project-status` to check `automatic`. This describes local eligibility. To confirm host delivery, look for `mode="preview"` in the next session.

## Continue without exhausting the map

By default `canvas_continue` copies every semantic node. For an active map
with at least 96 of 128 slots occupied, a brief includes `capacity` and
`open_carry`, the projected retained count. A selective continuation is explicit.

```powershell
python -B -I scripts/context_canvas.py continue --canvas-id $current --predecessor-canvas-id $prior --expected-sha256 $rev --carry open
```

Use `carry="open"` with MCP. The successor keeps the objective, open work, the
latest completed decision, finding, verification and action, all machine-recorded
reflection markers, the highest node ID and every transitive prerequisite of
these items. Preserving the highest ID prevents reuse. The operation checks the
selected revision, reports copied and omitted counts, and refuses to repurpose
an existing successor with a different selection. If all nodes are still
needed, no slots are freed. Old evidence remains at its original location.

Open carry can omit historical conclusions. Choose full continuation when those
conclusions matter. After a selective copy, a comparison against a parent with
omitted rows returns `reset` with `node_removed`. Read the new brief. Managed
references and snapshot events remain scoped to the original canvas. Request
them deliberately with its historical ID. A historical ID cannot replace the
current hook binding for writes to the current task.

## Record a bounded reflection

The agent supplies observations. The helper has no model, prompt scanner or
background process. For example, one repair was tried and the same fault recurred.

```powershell
python -B -I scripts/context_canvas.py reflect --signal failure --attempts 1 --cause import-offset --watermark failing-case-2
```

The advisory result proposes one observation. With zero completed attempts an
ordinary failure returns a quiet `CONTINUE`. Progress also stays quiet.
`contradiction`, `real_use_failure`, `scope_drift`, `evidence_gap` and `doubt`
propose distinct checks. `missing_authority` and `unresolved` return
`ESCALATE` with zero budget. A proposal grants no permission and does not
run the check. The [reflection skill](../skills/context-canvas-reflection/SKILL.md)
describes how the agent tests the disputed assumption and stops.

A read-only call needs no map. To remember one question, include the active
`canvas_id`, its `expected_sha256`, and a short `record` string. This appends
a nonfactual question after a revision check under the write lock. Only the
note, signal, disposition and two 96-bit correlation hashes are stored in the
summary. Use short nonsensitive labels. Hashing is not anonymization.

For the same signal and cause, a recorded watermark returns `seen`. A different
watermark while the question is open returns `pending`. A closed question
returns `retired`. These modes return the historical `prior` disposition and
no new budget. A different issue needs a distinct cause. Dry runs have no
persistent deduplication. A caller must still check authority and respect its
own task budget. Rewriting a marker removes the correlation information.

## Repeat the offline exercise

```powershell
python -B -I scripts/benchmark_context_canvas.py --agent bytes
python -B -I scripts/benchmark_context_canvas.py --agent samples
```

The commands generate an isolated synthetic map with 1, 12, 64 and 128 nodes.
The first reports UTF-8 content sizes and cues. The second emits the exact text
for an offline tokenizer. The exercise checks that the short objective survives,
that resolving a blocker updates its dependent, that the selective carry count
matches its preview and that a new question can be recorded without changing
the predecessor. It makes no provider calls and measures no billed usage.

To check the published [measurements](https://phenomenoner.github.io/Chatgpt-Codex-App-Plus/context-canvas/measurements.json), run the following Python snippet from the plugin root in an environment that already has [tiktoken](https://github.com/openai/tiktoken) and the `o200k_base` encoding. This optional counting step is separate from the standard-library plugin.

```python
import json
import subprocess
import sys
import tiktoken

sample = subprocess.check_output([
    sys.executable, "-B", "-I", "scripts/benchmark_context_canvas.py", "--agent", "samples"
])
encoding = tiktoken.get_encoding("o200k_base")
for name, text in json.loads(sample).items():
    if name.startswith(("full_", "brief_", "same_", "node_", "delta_")):
        print(name, len(text.encode("utf-8")), len(encoding.encode(text)))
```

The fixture projects 128 nodes into a full map with Mermaid (66,210 bytes, 19,732 tokens) or a default brief (12 rows, 1,523 bytes, 433 tokens). An unchanged revision returns 31 bytes, 13 tokens. Counts cover the response text once, excluding transport, tool definitions and follow-up reads. The two projections contain different information. Model usage depends on the host and task.
