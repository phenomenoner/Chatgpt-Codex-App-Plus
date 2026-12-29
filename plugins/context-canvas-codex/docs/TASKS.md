# Start, interrupt and hand off a task

Start with a goal when you need to preserve a decision, a dependency or a
useful stopping point. The six task tools work without lifecycle hooks, a
project marker or a conversation ID. Use the same tools for a short detour
or a longer investigation. Routine questions can skip storage entirely.

## A first task

1. Call `canvas_open` with `{"goal":"Explain the delay in the dashboard","next_step":"Compare the same input in both builds"}`.
2. Keep the returned `task_id` and integer `rev`. Call `canvas_record` with
   those values, `kind="pause"`, a short `summary` and a concrete `next_step`.
3. Start a different goal with `return_to` set to the first ID. When ready,
   use `canvas_focus(task_id=...)` on that original ID, then record `resume`
   at its current revision.
4. A new process in the same local space can call
   `canvas_focus(query="dashboard")`. Select by goal, next step and evidence.
   If the match is ambiguous, compare candidates before writing. No result
   authorizes a global search, an external action or automatic project linking.

Use `temporary=true` on `canvas_open` for an in-memory task in a dedicated
MCP process. This is useful for a detour you do not want to persist. It
survives only as long as that process. For an intentional list or query of
temporary tasks, specify `temporary=true` again. Temporary and durable work
cannot be linked directly. A reviewed packet can transfer a selected summary.

### Read just enough

| Call on `canvas_focus` | Result |
|---|---|
| `view="status"` | Configured space, storage mode and classic access for the owner, or the assigned task ID for a worker. The owner check never creates a map. |
| `task_id` | Goal, state, next step, limits, recent entries, blockers and pending work. |
| `task_id, since_rev` | Recent changes after that revision. `map_unchanged` refers only to this task's revision. Dependencies, proposals, permissions and original evidence can change independently. |
| `task_id, view="history"` | Entries, revisions, recorded evidence and the revision that superseded an entry. |
| `task_id, view="children"` or `"dependencies"` | Related work or explicit prerequisites. |
| `task_id, view="inbox"` or `"outbox"` | Received or submitted results with their evidence and review decisions. |
| `query` or `view="list"` | Intentional lookup in the current space. No match is selected or opened for editing. |
| `view="receipt", request_id` | The original mutation result or a missing receipt. |

The brief shows at most three recent entries and up to eight open blocker
or outdated proposal IDs. `more_blockers` and `more_changed` flag omitted
items. Use history or the inbox to inspect additional
items. Follow `next_offset` for more results and restart a scan if the set
changed during pagination. For a changed baseline, request a fresh brief.
Recorded evidence is always historical. The tools never open a file or URL
to verify it. Check its accessibility, digest, relevance and version yourself.

## Check commitments while working

For long work, name the outcomes already promised. For example, a support task may
need both a running service and a delivered message. These can be checked separately.

```json
{"goal":"Restore message delivery","watch":["service","delivery"]}
```

Use this with `canvas_open`. For work already in progress add `watch` to a
`canvas_record` checkpoint. Use up to 16 distinct short labels. A later checkpoint
can add labels. It cannot silently replace the original set. Keep sensitive values
out of labels. Everything also works in a temporary task, except the optional
hook reminder.

At a meaningful point use `canvas_record` with the current ID, revision, summary
and one `progress` object. Supply the actual evidence or next step as indicated.

| Entry kind | Progress fields | Meaning |
| --- | --- | --- |
| `checkpoint` | `{"target":"delivery","status":"step"}` | Partial work. The target stays open. |
| `checkpoint` | `{"target":"delivery","status":"checked"}` | You compared current evidence with the original commitment. Save `next_step`. |
| `checkpoint` | `{"target":"delivery","status":"changed"}` | The inputs changed. Save the next check and test again. |
| `verification` | `{"target":"delivery","status":"verified","observed":"service"}` | The evidence covers only the service. The result requests a scope check. |
| `verification` | `{"target":"delivery","status":"verified","observed":"delivery"}` | An exact observation is recorded with the supplied evidence. A later `failed` result reopens the target. |
| `blocker` | `{"target":"delivery","status":"blocked"}` | Record the actual dependency and a next step. Resolve the blocker by its entry revision. |
| `decision` | `{"target":"delivery","status":"deferred","user_change":true}` | Record an explicit user revision. Use `withdrawn` for removal and `resumed` to resume. Deferral and resumption need a next step. |

A normal note, child task, new idea or unrelated success never satisfies a target.
A verification needs a checked pointer and SHA-256. The caller is responsible
for the meaning of labels, the evidence and any claimed user instruction.
Canvas does not inspect files, infer intent or change permissions.

Read `goal_check` in the result or the next `canvas_focus(task_id)`. It shows
each target's state and its source revision. History includes the updates.
An explicit scope mismatch, failed result or invalidated proof prompts a check.
Three recorded steps over at least 30 minutes without a target check can also
prompt a review. A reminder asks for an evidence check. It never stops execution
or declares that a task has drifted. Keep exploring. Record the next action on
an outstanding commitment when useful. Handoff previews keep this local view
outside the portable packet. Check open items yourself before sharing a brief.

### Optional in-turn reminder

With an enabled and trusted plugin `PostToolUse` hook, a successful watched
open, focus or record can also enable an in-turn reminder in the personal host.
After at least 30 minutes and three distinct supported work calls, the hook can
suggest a current check even if the agent forgot to log progress. It counts
shell, patch and context-mode execution callbacks only. It does not use
associations, search results, tool text or prompts as evidence. One reminder is
enough until a new check. Paused and closed tasks stay quiet.

There is no background timer. A silent process, an unsupported tool, a new
turn without a fresh task binding, disabled hooks and detached clients give no
such signal. Typed checks still work through the task API. See the [storage
boundaries](../SECURITY.md) before enabling watches.

## A second task or another agent

A new question can be a note on the same task. When it has its own outcome
or another person can take it over, open a child with `goal`, `parent_id` and
`parent_rev`. An optional `assignee` labels the work. State the relevant
constraints in `limits`. On pause or completion the owner sees the parent as
the return target. Add `return_to` to return to a different task instead.

- A child does not block completion of its parent by default. On the task
  that needs the result, use `canvas_record(kind="require",related_id=...,related_rev=...)`.
  A changed prerequisite needs `recheck` with current evidence or an
  intentional `release`. Both use the related ID and current revision.
- To group existing independent work, record `attach` on the child with
  the parent's `related_id` and `related_rev`. Use `detach` first to change
  parents. The old assignment ends. An attachment cannot create a parent
  cycle. Accepted results and prerequisites cannot introduce an input cycle.
- A worker calls `canvas_submit` with its child ID, revision, a short summary,
  optional limits and evidence. Send one proposal per independently useful
  result. Submitting leaves the parent revision unchanged.
- Read the parent's inbox and compare the actual inputs. Call `canvas_review`
  with the parent `task_id`, its current `rev`, `offer_id`, `decision` and
  `reason`. An `accept` needs evidence. After a parent revision change,
  inspect the differences before explicitly passing `compared=true`.
  A stale child or assignment needs a fresh proposal. Acceptance records
  the submitted conclusion in the parent brief. The inbox keeps the reason.
- Use `return` to request more work, `decline` to keep an alternative for
  reference, or `withdraw` to supersede an earlier acceptance. Decisions
  are part of parent history. Adopting a result never runs code, merges files
  or grants permission. A closed task rejects new work except explicit
  invalidation of a completed result.

### Record a checkpoint

Every `canvas_record` needs `task_id`, the expected `rev`, `kind` and a
one-line `summary`. Use `next_step` to save the next check. The supported
kinds are listed by the CLI's `record --schema`.

| Purpose | Kinds and additional fields |
|---|---|
| Explain the current state | `note`, `checkpoint`, `decision`, `assumption`, `rejected` |
| Record a checked observation | `finding` and `verification` require `evidence` |
| Track impediments | `blocker` and `resolve`. Resolve names the open blocker's `entry_rev`. |
| Change focus | `pause` needs `next_step`. Use `resume` to continue. |
| Change ownership | `assign` with a new `assignee` or `retire` on a child rotates its assignment. |
| Change a relationship | `attach`, `detach`, `require`, `release`, `recheck` as described above |
| Finish | `complete` requires evidence and checks blockers, prerequisites and outdated adopted results. `abandon` preserves history. |
| Correct a prior claim | `invalidate` with `entry_rev` records why that result no longer applies. Invalidate the closing result first to revisit a completed task. |

An `evidence` object has `pointer` (a short label or location) and `sha256`
(the actual 64-character hex digest). A task pointer does not pin a classic
snapshot. Use the classic map for snapshot retention. A handoff never
transmits raw evidence automatically.

## Portable handoffs

Call `canvas_handoff(task_id,rev)`. Inspect the packet's goal, summary,
next step and limits. Supply a safer `goal`, `summary`, `next_step` or `limits`
when previewing to avoid carrying unrelated context. Share only the reviewed
`packet` with an authorized recipient. The rest of the preview stays local.
The digest checks consistency. Verify the sender separately.

### Choose the next check

Suppose you checked that a service was running. You still need to know
whether a report arrived. In the source preview, `goal_check` shows
`delivery` as open with `observed="service"`. The optional local
`suggestion` has a reason (`scope_mismatch`) and a draft `next_step`.
It suggests looking for direct evidence such as a receipt.

1. **Skip** the suggestion by keeping the original packet. Previewing leaves
   the task, packet and digest unchanged.
2. **Use or edit** the draft by calling `canvas_handoff` again with the same
   task ID, revision and redactions. Supply `suggestion.next_step` or your
   own text as `next_step` (up to 240 characters). For example, “Check the
   receipt for this version of the report. If delivery is unknown, do not
   resend.” Keep any existing conditions on retries.
3. Review the new packet. If the revision changed, use `canvas_focus` and
   start a new preview. Recheck dependencies even at the same revision.
   Editing the packet by hand breaks its digest.

The preview offers at most one draft. It prioritizes a blocker, an input
that needs review, invalidated evidence, changed inputs on a watched target,
a scope mismatch, a failed check, then partial work. See `goal_check` for
other targets. Starting a watch alone produces no draft. An explicit preview
`summary` or `next_step` suppresses suggestions, as does an existing copy
of the same draft. Canvas does not interpret arbitrary prose or inspect files.
The fixed drafts use no private labels, evidence or identifiers. Review your
own text for private details, including the original goal and latest summary.

### Recheck at the destination

An open blocker or an outdated dependency sets `needs_recheck=true`.
The packet summary becomes a blocker at revision 1 in the new task.
Resolve it before completing that task or adopting a result from it.
An unfinished target alone leaves the flag false. A false flag makes no
claim about completion.

On the destination, `canvas_open(packet=...)` creates a separate active task
from the reviewed text. It cannot revive an old assignment, mark work
verified or read the source. Recheck claims against today's local evidence.
If evidence is unavailable, keep the outcome unknown and avoid repeating
an action based on the packet alone.
If two people independently worked on the same problem while disconnected,
keep both histories and explicitly select the results worth sharing.

### Carry a selected classic map

On the default owner server, explicitly select a classic map using the
[classic protocol](AGENT_PROTOCOL.md). Use `canvas_handoff` with `legacy_id`,
`expected_sha256`, a safe `summary` and `next_step` instead of a task ID and
integer revision. The server checks the selected map revision. Review its
goal before importing the packet. No other map, project link, reference,
snapshot, permission or original ID is copied. Older versions continue to
see their classic data. Retain the task database when rolling back.

## Storage and retry boundaries

The default server serves one trusted local account. Durable work stays
under the private data root in `_tasks`, one SQLite database per space.
Python 3.11+ with its standard `sqlite3` module is required. Windows uses
`%LOCALAPPDATA%\Codex\context-canvas-codex`. On POSIX without
`LOCALAPPDATA` the root is `~/.context-canvas-codex`. No background server,
cloud sync, project linking or automatic deletion is part of this workflow.

Select host settings before launching a dedicated process. The bundled
MCP definition forwards only the three Canvas settings below. Set them on
the host process as well so that any classic CLI or hook it starts sees
the same restrictions. For a dedicated worker, disable classic hooks in its
host. Never reuse a personal server for a restricted assignment. Before
sending work, verify that `canvas_focus(view="status")` reports the intended
access and that an assigned worker has exactly three tools. If the host
cannot forward these settings, use a reviewed packet in an isolated profile.

- `CONTEXT_CANVAS_SPACE` selects a local space. The default is `personal`.
  Use a separate space per audience. Use a short ASCII name beginning with
  a letter or digit. Dots, underscores and hyphens are allowed. Only the
  default owner's server includes classic tools.
- `CONTEXT_CANVAS_VOLATILE=1` serves only in-memory tasks. End the process
  to discard them. Do not share a process between mutually untrusted callers.
- For a narrower agent view, set `CONTEXT_CANVAS_ASSIGNMENT` to the exact
  `assignment` returned by opening or assigning a durable child in that
  space. Use a separate MCP process for that worker. It can call
  `canvas_focus()`, record progress and submit results for that child.
  Rotation cuts off subsequent access through that view, including receipt
  retries. A replacement sees its own assignment history and the current goal.
  Include only information it may see in the goal, limits and new assignment.

A space or assignment is a host routing choice, **not an OS security boundary**.
A process with the account's shell or direct file access can act as that
account. Use separate OS principals or sandboxes for untrusted parties.
An ID is never a credential. External actions need independent authorization.

For a retryable mutation provide a fresh `request_id` for the exact operation.
Replaying it with the same arguments returns a historical receipt. Reusing it
with changed arguments is an error. Explicit IDs matter most on creation,
where identical goals may legitimately mean two different tasks. Without a
key, each open creates a task. Other mutations use a digest of the exact call.
For an intentional resubmission of identical content after review, use a new
key. An old receipt records the original submission, even if the proposal has
since been returned. Inspect the current outbox before acting. If a reply
is lost, check the receipt and read current state. With an unknown outcome,
reconcile before attempting the operation again.

## Command line

Run from the plugin directory. A persistent task can move between the CLI
and MCP server sharing the same local space. Use UTF-8 JSON on stdin for
structured commands. The examples below use PowerShell.

```powershell
$tool = "scripts/canvas_tasks.py"
$task = python -B -I $tool open "Compare the same input" | ConvertFrom-Json
@{
  task_id = $task.task_id
  rev = $task.rev
  kind = "pause"
  summary = "Captured a baseline"
  next_step = "Confirm the candidate input digest"
} | ConvertTo-Json -Compress | python -B -I $tool record
python -B -I $tool focus $task.task_id
python -B -I $tool review --schema
```

Use `open`, `focus`, `record`, `handoff`, `submit` and `review` for the six
corresponding tools. A one-shot CLI process cannot retain temporary tasks.
If task storage fails, continue the underlying work with a minimal checkpoint
where authorized. Do not guess a classic hook ID or claim an unsaved checkpoint
survived.
