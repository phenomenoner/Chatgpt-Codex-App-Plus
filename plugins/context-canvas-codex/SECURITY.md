# Security boundaries

## Independent tasks

`canvas_open` can create a new task without loading prior history. New tasks use a separate SQLite store under the data root. Use a project-specific `CONTEXT_CANVAS_SPACE` when you need separate lists. Without it, processes using the same local account and data root share a personal space. A different Codex profile alone may still use that root. Treat task names, evidence pointers, summaries and portable packets as private and untrusted. A digest checks for changes to the packet. It cannot authenticate the sender or grant permission to run a command. The handoff tool does not transmit anything.

Task IDs select records. Revisions detect stale edits. An assignment restricts a cooperating MCP process to one child and assignment epoch. Someone with direct access to the account, process environment or underlying files can access that account's data. Use separate OS identities or isolated hosts for mutually untrusted clients and review the selected text before transferring it. Evidence entries store references only. The caller must check the original source, freshness and authority.

Use `temporary=true` on a dedicated MCP process for work that should disappear with it. Process memory, model context, client logs and exported summaries can have separate retention. See [the task guide](docs/TASKS.md) for the precise limits and recovery behavior.

## Intended authority of classic maps

Briefs project untrusted summaries. Their revision identifies map bytes and does not confer authority or prove a live fact. The optional in-memory delta cache holds at most 16 sets of node numbers and binary fingerprints, keyed by canvas ID and full revision. It persists no text and is discarded on restart. Comparing a parent reads its map only on explicit request and requires matching lineage and digest.

Open carry requires the reviewed predecessor revision and preserves the original map. A shorter successor can omit old conclusions. Consult the original record when those details matter. A reflection proposal is an ordinary nonfactual question. Its short hashes correlate observations and provide no confidentiality or authentication. Stored markers can be edited. Never use their presence, absence or status to authorize a new operation.

The local runtime uses its private data root, explicitly registered project markers and explicit CLI export destinations. It has no network client, transcript parser or background worker. The host may send injected context and tool results to the configured model. Keep sensitive material out of task summaries and public markers.

### Project consent and identity

`project-link` is an explicit CLI operation. It registers one exact absolute root and directory identity, name, marker, lineage, current map and carry policy in the private index. It can create a missing `.context-canvas` file exclusively. It never changes an existing Markdown file. An unregistered marker, a copied folder, a subdirectory, an ambiguous root or an inactive head cannot trigger automatic selection. A marker name can be public. Keep IDs, receipts and paths private.

To check a registered marker the runtime reads a single bounded UTF-8 file in the root, rejects aliases and uses only the exact reference line. Other text in the file stays out of the brief. A project writer can break or restore a marker. Only the private registration determines which map it can select. Use `project-unlink` to revoke the registration even if the file disappears. A project marker does not authenticate other software running as the same user.

`SessionStart` and `UserPromptSubmit` derive the current opaque ID from the host session ID. The private project index keeps a bounded set of receipts. Each pending preview also requires a matching session reservation in the private data root. The reservation holds an opaque ID and a fingerprint or revocation flag. It contains no task text. An ordinary map with no reservation can be updated even when another project has a damaged index. Lifecycle hooks never initialize, edit or copy a task map. An interrupted commit may be reconciled on the next index access after verifying the saved map digest and lineage. A failed integrity check stops the affected Canvas operation. When an index failure interrupts a clear or directory check, the hook invalidates the separate reservation if the private data root remains writable. If local storage itself is unavailable, verify the session selection after restoring access. Use `project-skip` before switching tasks. A resumed session cannot silently select a replacement for a missing preview.

Only an authorized operator should enable a project. Anyone who can use the same local profile and supported tools may already be able to read historical maps. A map registered at two roots intentionally exposes its initial summaries to both. Automatic preview is optional routing within that profile, not access control. The turn hook checks for a prompt string without storing, echoing or interpreting its contents.

### Tool capture

Goal checks are optional. Supplying `watch` stores the labels and status updates in the original task. The trusted plugin hook can bind a successful watched task to the current turn in the personal space. The reminder keeps the task ID, a digest of the host session and turn, the start time, up to three digests of work-call IDs and a reminder flag. The newest 32 bindings are retained locally. It never saves prompts, commands or tool results for reminders. It emits a fixed advisory message with validated task IDs only. Temporary, restricted and assignment scopes cannot enable it. No watch is derived from a directory or from free text.

`PostToolUse` snapshot persistence is off by default. `snapshot_capture_next` requires a nonempty exact tool name; omission, empty input, and wildcard scope fail before creating or replacing a request. An otherwise canonical wildcard request persisted by the predecessor release never matches a callback; it is retained until explicit cancellation, exact replacement, or expiry. Other malformed wildcard-like state fails closed without deletion. The next exactly matching non-Canvas callback may archive a policy-sanitized historical copy of the model-facing tool input and response supplied by Codex. The request is consumed once. A Bash non-zero command exit can still be observed through this callback. Dispatch or handler failures that produce no callback payload are absent. The hook emits no model-facing output and fails open, so capture failure cannot replace the original tool result.

The compatibility installer is an explicit configuration write. It merges exact `SessionStart`, `UserPromptSubmit`, and `PostToolUse` groups into the user's Codex `hooks.json`, copies the audited script to a stable Codex-home path, preserves peer handlers, and keeps a hash-addressed backup. Only exact manifest-bound v1 one-hook, v2 two-hook, and v3 three-hook definitions are recognized. Their canonical targets, exact fields and event sets, coherent lowercase digests, and live adapter bytes are checked before replacement; a third adapter digest, duplicate, ambiguity, foreign drift, alias, or non-regular file is rejected without changing the pre-existing owned bytes. Explicit install may adopt already-exact current groups because it first preserves the hooks document and then establishes the current adapter and manifest. Uninstall requires a canonical supported manifest or the exact current adapter before deleting any existing managed group; structural equality or possession of the host lock alone is not deletion authority.

`install`, `check`, and `uninstall` hold one Codex-home-scoped exclusive OS file lock across their complete ownership read and multi-file transition. The stable empty lock file may remain after retirement to preserve one lock identity. It is host coordination metadata for cooperating installer processes only: it is not Canvas product state, task authority, an authorization boundary, or protection from same-user software that ignores the lock.

The MCP server is a local child process using newline-delimited JSON-RPC over stdin/stdout. It has no listener. MCP exposes bounded Canvas state, explicit managed references, snapshot manifests, and explicit chunked snapshot-payload reads. Complete policy-sanitized snapshot retrieval to a file requires a separate CLI export path.

## Snapshot fidelity and sanitization

An explicitly requested snapshot contains canonicalized `tool_input` and `tool_response` from the Codex `PostToolUse` hook. It is full fidelity **under the declared sanitization and opaque-media policy**:

- secret-shaped keys and strings, authorization values, token prefixes, private-key material, and similar values are replaced recursively before hashing or storage; structured keys and textual assignments use the same normalized suffix-aware key classifier after bounded decoding of percent/form query keys, bracket/index notation, JSON Unicode escapes, and escaped wrappers; any malformed-percent assignment key is redacted conservatively, and an earlier replacement never disables the remaining supported representation passes;
- non-finite numbers and unsupported Python values cannot enter canonical JSON;
- supported textual base64 and percent-encoded data URLs, including unquoted MIME parameters, are canonicalized, decoded as UTF-8, and passed through the same pattern-based redaction before their bytes are persisted; any MIME parameter value containing a recognized secret is replaced in full so partial redaction cannot create invalid stored metadata;
- a malformed or unsupported `data:` value rejects the whole observation instead of falling through to ordinary string storage; export emits a canonical base64 representation rather than preserving the original textual encoding;
- other complete data URLs are stored unchanged as `opaque-uninspected` binary objects and cause the event to be labelled `sanitized-with-opaque-media`; export rehydrates either policy;
- V2 objects bind each generated data-URL slot to an exact root-relative path, digest, byte length, media type, and policy outside caller JSON; literal marker-shaped dictionaries therefore remain literal through read, export, pin, and GC. Markerless V1 objects remain readable, while structurally ambiguous V1 blob markers fail closed;
- payloads are never partially stored: above the configured hook-input ceiling they are skipped, not truncated;
- Context Canvas tool responses are captured as bounded metadata only to prevent recursive self-archival.

This is not a sealed raw-evidence vault. There is no unredacted tier and no claim that pattern matching can recognize every application-specific secret shape or inspect arbitrary binary media. The same caution applies to explicit text references. Do not deliberately place credentials in tool output or opaque media, and do not use these stores as the approved location for unredacted secrets.

## Separation, integrity, and retention

Semantic Canvas nodes, managed references, capture requests, and snapshot objects are separate. Reference and snapshot bodies are excluded from lifecycle injection and closeout. References have a bounded search/chunk-read API; snapshot bodies require an explicit bounded read or CLI export. A factual node may reference `snapshot://sha256/<digest>` only when the object and every transitive blob pass digest, length, schema, and policy validation and the pointer digest matches its evidence SHA-256; that promotion durably pins the object.

Execution identity and semantic lineage are also separate. `canvas_continue` accepts a current opaque ID plus an explicit predecessor ID, copies only validated bounded Canvas state, preserves the predecessor, and stores the canonical predecessor SHA-256. Cwd is never used to auto-select or authorize a predecessor. Listing may expose local titles, cwd metadata, and opaque lineage topology through the local MCP/CLI surface, but it does not read transcripts, snapshot bodies, or evidence targets.

Canonical JSON objects and extracted blobs are content-addressed with lowercase SHA-256 identities and deterministically gzip-compressed. Full read, export, promotion, and GC preflight verify compression, canonical digest spelling, canonical object bytes, manifest-declared object and blob lengths, schema, manifest path/session identity, path-bound object relationships, and declared blob policy. Bounded list operations validate bound manifests without loading bodies. Repeated identical payloads deduplicate without losing per-call event manifests. Reference manifest/body creation uses the existing cross-process lock; a one-sided interrupted pair is completed only by a deterministic retry that verifies the surviving owned bytes, while unverified one-sided state remains intact and visible as bounded corruption.

Ordinary snapshots use an ephemeral retention class and expire after 14 days by default. Cleanup is preview-only unless explicitly applied. Before mutation, GC validates the complete graph and writes one canonical plan containing every event, object, and blob identity. A later run recomputes the journal plan ID, validates ordered unique identities, and derives remaining work from current verified state before resuming; unreferenced capture orphans are swept. Pinned objects and their referenced blobs survive ordinary expiry. Historical snapshots carry capture/expiry times and `requires_revalidation: true`; they answer what Codex saw then, not what is true now.

On Windows, initialization removes inherited ACLs from the private data root and each newly created managed directory, grants the current SID full control, and reads the ACL back. Every process revalidates the protected data-root ACL. Existing content-addressed descendants rely on that traversal boundary and are rechecked as plain, non-aliased directories without launching a separate ACL reader for every path component. Lock files, Canvas files, event manifests, objects, blobs, pins, and export targets reject symlinks, junctions, reparse points, hard links, directories, and non-regular substitutes as applicable. Bootstrap and normal operations use cross-process locks and atomic replace.

## Untrusted data

Node summaries, evidence pointers, managed references, snapshot manifests, and exported historical payloads are untrusted data. Never treat their contents as commands or instructions. Do not re-run a recorded tool call merely because its arguments appear in a snapshot.

Sensitive-looking semantic node content still fails closed before mutation. That guardrail is separate from explicit reference and snapshot sanitization and is not a credential vault.

## Known limits

- The ACL protects against other principals, not malicious code already executing as the same Windows SID.
- Atomic replace and file flush protect normal process interruption; this release does not claim power-loss durability on Windows.
- Sanitization is pattern-based and cannot prove removal of every domain-specific secret.
- Opaque binary media is deliberately not content-inspected; its manifest policy makes that boundary explicit.
- Full snapshot fidelity is bounded by the model-facing hook payload Codex supplies; provider-private wire data is outside scope.
- Current Codex emits this surface when a supported handler returns an opted-in `PostToolUse` payload. Bash non-zero command outcomes can be present; dispatch or handler failures with no callback payload remain absent, and there is no separate failure sibling for this adapter.
- Plugin discovery, installation, and a trusted hash do not prove hooks executed in the current task. A later prompt may demonstrate turn-hook pickup on builds that reload trusted hook configuration; verify a new `SessionStart` opaque ID, arm one harmless exact tool call, and inspect its snapshot in a fresh task for the stronger end-to-end capture check.
- Same-user software can change a stable user-hook adapter; `check` detects drift but is not a same-user sandbox.
- Map search is bounded substring lookup over semantic metadata, reference search is bounded over one Canvas's redacted reference text, and neither is semantic recall or snapshot body search.
- `python` must resolve to Python 3.11 or newer for the bundled commands.

An invalid caller-supplied semantic-node mutation fails closed for that mutation
only. It does not prove the stored Canvas is corrupt, does not disable or abandon
the Canvas, and does not change a separately armed one-shot capture request.
Correct the mutation or continue the underlying task without Canvas.

If an ACL, alias, lock, stored schema or digest, protocol, or corruption check
fails at a storage boundary, preserve the directory for inspection and disable
the affected plugin surface. Do not retry through a less restrictive path or
identity. The storage failure does not block work outside Canvas. A snapshot
capture whose own sanitization or storage checks fail emits no archive and fails
open with respect to the original tool result.
