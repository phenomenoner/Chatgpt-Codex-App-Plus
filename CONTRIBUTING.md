# Contributing to Context Canvas

Start with a reproducible task and the outcome you expected. Use synthetic data. Keep task databases, hook state, account details, prompts from real sessions and private evidence out of patches. Report sensitive findings through the [security process](SECURITY.md).

## Development

Use Python 3.11 or later with SQLite. The plugin and its tests use the standard library. Run the smallest relevant check as you work. For a packaging change, run these commands from the repository root.

```sh
python -B -m unittest discover -s tests -v
python -B -W error::ResourceWarning -I plugins/context-canvas-codex/scripts/test_context_canvas.py
python -B scripts/public_sync.py validate
git diff --check
```

When changing files inside `plugins/context-canvas-codex`, first review the entire plugin diff. For added, renamed or removed files, update the sorted [package allowlist](manifest/public-sources.json) explicitly. Then run `python -B scripts/public_sync.py lock` and review `manifest/public-lock.json` before validating again. The command records normalized UTF-8 sizes and SHA-256 digests. The old export command has been retired. The checker reads only this checkout. Do not suppress scanner findings for credentials or private paths.

## User-facing changes

Keep the [Traditional Chinese](README.md) and [English](README.en.md) instructions consistent. Check the install commands in a clean profile and preserve the stable marketplace identity for existing installations. For website changes, preview `pages/index.html`, try the three handoff scenarios, verify the copy fallback and test a narrow viewport. Keep measurement claims tied to the version and fixture in `pages/measurements.json`.

Document compatibility limits and evidence for behavior changes. Keep commits focused and preserve [attribution](NOTICE.md).
