---
name: context-canvas-reflection
description: Reassess a repeated failure, contradicted assumption, real-use regression, scope drift, evidence gap, authority boundary or explicit doubt. Return one advisory disposition. No automatic control or fixed cadence.
metadata:
  version: "0.2.0"
---

# Context Canvas Reflection

Use one evidence check when new observations can change the next decision.
Current conversation, current owner decisions and live evidence take precedence.
Do not automatically pause a harness, rewrite plans, undo work, ask another
provider, publish or perform external effects. Reflection and Canvas calls
must not recursively trigger another reflection.

## Identify the change

Name a stable cause scoped to the task and a watermark identifying the test,
revision or observation. Use short public-safe labels, never raw logs, secrets
or private reasoning. For explicit user doubt use `doubt`. Healthy progress,
a first ordinary failure, elapsed time and Canvas availability need no call.

| Observed event | signal |
|---|---|
| Same failure after a bounded repair | failure with attempts equal to completed same-cause repairs |
| Critical assumption disproved | contradiction |
| Local checks pass and real use fails | real_use_failure |
| Work moved beyond the accepted scope | scope_drift |
| Necessary evidence missing | evidence_gap |
| Required effect lacks current approval | missing_authority |
| The bounded observation could not resolve the issue | unresolved |

## Check once

1. State the objective, changed fact, disputed assumption and one alternative.
   Check the smallest authorized source that could distinguish them. Treat an
   unavailable check as unknown. Only current evidence can confirm a claim.
2. Reuse a restored packet or use at most one bounded `canvas_brief`, one
   `canvas_read(node=n)`, at most one `reference_search`, and at most two bounded
   `reference_read` calls when directly relevant. Never follow pointers. Do not
   call `canvas_search`, `reference_preview`, `snapshot_read` or other snapshot tools.
   Never initialize or continue a Canvas solely for this skill.
3. Optional `canvas_reflect(signal,cause,watermark,...)` routes explicit
   observations. Include the current trusted canvas_id to check prior proposals.
   `seen`, `pending` and `retired` are historical hints with no new budget.
   Reuse or resolve the earlier question. A previous marker never clears
   missing approval. Missing tools or history do not block a direct check.
4. Return one compact advisory result with the evidence change, assumption
   status, alternative, disposition, next safe action, budget and observable stop.

## CONTINUE | INVESTIGATE | ESCALATE

- CONTINUE / none when the current plan still holds. Zero budget. Write nothing.
- INVESTIGATE / investigate for one discriminating observation already within
  authority. Stop after that observation or when unavailable. No retry grant.
- ESCALATE / ask_human for missing authority or / replan for an unresolved
  approach. Zero budget, `next_safe_action: present_to_owner`. Continue unrelated
  authorized work. An escalation itself changes nothing.

Only if useful, append one advisory question with `record` and
`expected_sha256=rev` on the existing active map. The tool prefixes the note
with `[reflection-proposal]`. Never represent it as a user decision. Close that
question with `canvas_set_status` only on actual resolution or owner disposition.
On a write conflict, recover current evidence first. Do not retry blindly.

Use one reflection per active trigger and evidence watermark. Share a budget
of at most three implicit reflection passes across the task, including at most
one follow-up based on new evidence. No automatic follow-up to escalation.
The owner's response is not a fresh watermark. Retire handled triggers even
if the source revision changes. Only a materially different cause, changed
scope or explicit new user request starts a new question. Implicit invocation
is disabled by default. These limits belong to the agent, not a background service.
