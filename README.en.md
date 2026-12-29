# Context Canvas for Codex

[繁體中文](README.md) · [English](README.en.md) · [Interactive example](https://phenomenoner.github.io/context-canvas/#handoff) · [Install](#install) · [Release notes](https://github.com/phenomenoner/context-canvas/releases/latest)

**Pick up where you left off.** Context Canvas is a local task plugin for Codex. Start with a goal, record what you checked, and leave a concrete next step. Return to that task in another session, explore a separate question, or share a brief you have reviewed.

[![A red thread connects the full task history to one handoff card](https://github.com/phenomenoner/context-canvas/releases/download/context-canvas-codex-v0.8.0/context-canvas-handoff.png)](https://phenomenoner.github.io/context-canvas/)

## Try a handoff

> Use Context Canvas to track two goals for the monthly report. Finish the report and confirm delivery. The service is online. Check the receipt for this version before sending anything again.

In a new conversation, ask Codex to find the monthly report task and tell you what was confirmed. The agent should check the goal, checkpoint and evidence before continuing.

| Your intent | What the agent can do |
| --- | --- |
| Resume a task | Open the exact ID with `canvas_focus` or search for a phrase in the goal. A write checks the current `rev`. |
| Start another topic | Use `canvas_open` for a separate task in the same project. The original checkpoint remains available. |
| Investigate a branch | Work on a child task, propose the result with `canvas_submit` and decide what to adopt with `canvas_review`. |
| Hand work to another profile | Preview `canvas_handoff`. Accept, edit or skip the suggested check. Share only the reviewed `packet`. The recipient starts an independent task with unverified history. |

In 0.11.0, a preview can point out a missing check. A service health check leaves delivery unconfirmed. The draft stays local until you choose to include it through `next_step`. [Read the example](plugins/context-canvas-codex/docs/TASKS.md#portable-handoffs).

## Install

Use a Codex CLI with plugin and MCP support and Python 3.11 or later with `sqlite3`. For a new marketplace registration, run these commands.

```powershell
codex plugin marketplace add phenomenoner/context-canvas --ref main
codex plugin add context-canvas-codex@codex-app-plus
codex plugin list
```

Open a fresh conversation and check that `canvas_open` is available. Independent tasks work without hooks or per-project registration.

**Already installed?** The repository has a new name. The marketplace remains `codex-app-plus` and the installation key remains `context-canvas-codex@codex-app-plus`. Check the current source with `codex plugin list` before adding anything. Local checkout users can keep the same directory and update its Git remote. [See existing installations](docs/architecture.md#existing-installations).

## Storage and sharing

- Persistent tasks use SQLite on the local machine. Processes sharing a local space can access the same task. A `temporary=true` task lasts only for that MCP process.
- Search matches a substring in the goal. Check the task when several results match. A directory or modification time alone cannot tell you which task to resume.
- Use `watch` and `goal_check` to track separate outcomes. Each observation covers only what was actually verified.
- Review the goal, summary, next step and limits before sharing. Content placed in a conversation can reach the configured model. Stored history grants no permission to access evidence or repeat an action.
- For automatic previews of classic maps, [review hook permissions and register the project](plugins/context-canvas-codex/docs/AGENT_PROTOCOL.md#enable-a-project). Each project opts in separately.

## Learn more

[Tasks and collaboration](plugins/context-canvas-codex/docs/TASKS.md) · [Plugin guide](plugins/context-canvas-codex/README.md) · [Technical details](docs/context-canvas-codex.md) · [Reproduce the measurement](plugins/context-canvas-codex/docs/AGENT_PROTOCOL.md#repeat-the-offline-exercise) · [Privacy and security](plugins/context-canvas-codex/SECURITY.md) · [Contribute](CONTRIBUTING.md)

An independent community project maintained by [phenomenoner](https://github.com/phenomenoner). [MIT license](LICENSE) · [Attribution](NOTICE.md)
