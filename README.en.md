# ChatGPT Codex App Plus

[繁體中文](README.md) · [English](README.en.md) · [About](ABOUT.md) · [Security](SECURITY.md) · [MIT](LICENSE)

**Start a task at any point in the conversation.** Context Canvas 0.11 lets a Codex agent switch between subtasks, hand off a short brief or review results from other agents. A goal is enough to start. There is no hook, project setup or existing ID requirement for an independent task.

[![A red thread connects a stack of navy pages to a single handoff card](https://github.com/phenomenoner/Chatgpt-Codex-App-Plus/releases/download/context-canvas-codex-v0.8.0/context-canvas-handoff.png)](https://phenomenoner.github.io/Chatgpt-Codex-App-Plus/context-canvas/)

[Install Context Canvas](#install-context-canvas) · [See a handoff](https://phenomenoner.github.io/Chatgpt-Codex-App-Plus/context-canvas/) · [Agent protocol](plugins/context-canvas-codex/docs/AGENT_PROTOCOL.md) · [Tasks and collaboration](plugins/context-canvas-codex/docs/TASKS.md)

## What happens when a new issue interrupts the task?

**No special prompt required.** The agent can start a local task map on its own when tracking dependencies or verification will help. Simple requests can stay lightweight. Reading another session’s history automatically is a separate project setting.

An agent investigating a slow dashboard discovers a broken shortcut. It saves the comparison to run next, opens a separate task and fixes the shortcut. When it returns, the earlier measurements still belong to the original investigation.

| Agent task | How Context Canvas 0.11 helps |
|---|---|
| Interrupt and resume | `canvas_open` takes a goal. `canvas_record` saves decisions and next steps. `canvas_focus` returns to one task. |
| Check the original goals | Use `watch` to name the outcomes you owe. As you record progress, `goal_check` shows which targets still need evidence. Side tasks leave those targets intact. |
| Hand off | Resume by ID in the same space. For another environment, use `canvas_handoff` to [review a next step](plugins/context-canvas-codex/docs/TASKS.md#portable-handoffs). If you checked service health but still need a delivery receipt, you can use, edit or skip the local suggestion. |
| Collaborate | Give agents separate child tasks. `canvas_submit` proposes a result. The parent can accept, return, decline or withdraw it with `canvas_review`. |
| Opt into classic project previews | A single eligible registration at an enabled project root gives `SessionStart` a preview of up to 1,024 UTF-8 bytes plus the binding. Only a successful node edit creates a successor. |
| Find what changed | `canvas_brief` returns compact JSON rows and unmet prerequisites. Pass `since` to compare revisions or `canvas_read(node=n)` to expand one row. |
| Break a retry loop | `canvas_reflect` suggests whether to proceed, investigate or ask the owner. Explicitly saved questions can be recognized in later sessions. |

In the 0.8.0 classic map **128-node synthetic example**, a full read takes 19,732 tokens. The **433-token brief** selects 12 rows and leaves the rest available on demand. These two responses contain different amounts of information. Total usage depends on the model, host and follow-up reads. [Inspect the measurement](https://phenomenoner.github.io/Chatgpt-Codex-App-Plus/context-canvas/#measure).

## Install Context Canvas

Use Codex CLI with plugins and MCP, and Python 3.11 or later with `sqlite3`. These commands register a new marketplace from the main branch. Check the source and revision first if that marketplace is already configured.

```powershell
codex plugin marketplace add phenomenoner/Chatgpt-Codex-App-Plus --ref main
codex plugin add context-canvas-codex@codex-app-plus
codex plugin list
```

Open a fresh conversation and check for `canvas_open`. The agent can start a task whenever it helps. Set `temporary=true` for work that should last only for the current MCP process.

### Optional automatic preview for classic maps

**Automatic history is off by default.** For classic project previews, review `/hooks`, obtain a trusted current binding and enable each project separately. A copied README, a similar project name, a subdirectory or multiple eligible maps cannot select a predecessor.

With an active map, try this request in Codex. Choose a short name for the task.

> Enable Context Canvas for this project. Link the current hook-provided map as `queue`, carry open work with its dependencies, and show the project status.

[Enable, skip or unlink a project](plugins/context-canvas-codex/docs/AGENT_PROTOCOL.md#enable-a-project) · [Plugin guide](plugins/context-canvas-codex/README.md). The project marker stores only a name. Registration and the task map stay local. Recheck current evidence and authorization before acting on stored information.

## Included components

The bundle includes the `context-canvas-codex` plugin and the optional `operate-a2a-superhub` skill. Context Canvas helps agents resume from a compact task map, retrieve only changes, carry open work across conversations and record advisory questions. It also supports explicit text references and one-shot historical tool snapshots.

Components that already have a canonical public home stay as versioned pointers instead of copied forks. General planning, specification, review, testing, delegation, recovery, and release workflows now live in the [Smart Agentic Engineering Toolkit](https://github.com/phenomenoner/smart-agentic-engineering-toolkit). The unified [Baton Fanout repository](https://github.com/phenomenoner/baton-fanout-skill) keeps its portable dispatch brake and applies GPT-specific model/effort routing only through its Codex adapter, while [Understand Anything](https://github.com/Egonex-AI/Understand-Anything) and [OpenAI skills](https://github.com/openai/skills) remain upstream pointers. See the [component catalog](catalog/components.json) for the complete inventory.

The [Context Canvas technical note](docs/context-canvas-codex.md) records the Hermes comparison, Codex-specific boundaries, schema, and reproducible latency probe.

## Reproduce the measurement

From the repository root, validate the bundle and run the isolated synthetic example. The second command reports UTF-8 byte lengths. Replace `bytes` with `samples` to tokenize the same text yourself.

```powershell
python scripts/public_sync.py validate
python -B -I plugins/context-canvas-codex/scripts/benchmark_context_canvas.py --agent bytes
```

### Check optional classic hook delivery

Check for an actual `SessionStart` binding in a fresh conversation. Keep one working set of hooks. Only use the compatibility installer below if your host cannot run the bundled hooks.

```powershell
python -I plugins/context-canvas-codex/scripts/install_context_canvas_hook.py install
python -I plugins/context-canvas-codex/scripts/install_context_canvas_hook.py check
```

Review all three definitions in `/hooks`. `UserPromptSubmit` refreshes the binding and state. Review the plugin’s `PostToolUse` hook for [optional in-turn reminders](plugins/context-canvas-codex/docs/TASKS.md#optional-in-turn-reminder). It keeps limited activity metadata for watched tasks. Saving tool content requires a separate, explicit capture request for the matching tool. Independent tasks remain available without any hook binding. [Activation and retirement](docs/context-canvas-codex.md#install-and-prove-only-the-surface-you-use).

### Optional engineering skills

The Smart Agentic Engineering Toolkit ships separately. The commands below use the revision in the catalog.

```powershell
codex plugin marketplace add phenomenoner/smart-agentic-engineering-toolkit --ref e64c60f946fb42289ffaabecd59660a4940c0826
codex plugin add smart-agentic-engineering-toolkit@smart-agentic-engineering-toolkit
```

Preview the optional A2A skill installation with `-WhatIf` before running the second command.

```powershell
pwsh -File scripts/install.ps1 -Skill operate-a2a-superhub -WhatIf
pwsh -File scripts/install.ps1 -Skill operate-a2a-superhub
```

## Access the original material

- `reference_put` stores explicitly supplied redacted text. `reference_search` returns byte ranges with a source digest. `reference_preview` can extract exact original slices of a log or search result.
- `snapshot_capture_next` arms one callback for an exact tool name. Reference and snapshot bodies stay outside automatic context. See [storage and sanitization limits](plugins/context-canvas-codex/SECURITY.md).
- When authorization is required, a non-interactive tool call can be cancelled. Verify the completed tool result and read the state back. See the [technical note](docs/context-canvas-codex.md).

## Native subagents

The [configuration example](config/config.example.toml) leaves `default_subagent_model` and `default_subagent_reasoning_effort` commented out. Codex supports explicit per-spawn model and reasoning settings so a project can match the worker to each task. See [Subagents](https://developers.openai.com/codex/subagents/).

## Public-safety contract

The exporter never mirrors a Codex home directory. It copies only manifest-approved text files, normalizes them deterministically, scans for private state and credentials, and binds the result to a SHA-256 lock. New sources require an explicit allow-list change and human review. Scheduled synchronization may refresh approved components, but it may not expand scope on its own.

Read [the architecture](docs/architecture.md) and [weekly sync contract](docs/weekly-sync.md) for details.

## License

Original material in this repository is available under the [MIT License](LICENSE). Pointer-only dependencies remain under their upstream licenses. See [NOTICE.md](NOTICE.md).
