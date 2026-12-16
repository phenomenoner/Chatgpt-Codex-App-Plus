#!/usr/bin/env python3
"""Small, repeatable latency probe for the Context Canvas local surfaces."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable


sys.dont_write_bytecode = True
SCRIPT = Path(__file__).with_name("context_canvas.py")
MCP_SCRIPT = Path(__file__).with_name("context_canvas_mcp.py")
SPEC = importlib.util.spec_from_file_location("context_canvas_benchmark", SCRIPT)
if SPEC is None or SPEC.loader is None:  # pragma: no cover
    raise RuntimeError("context canvas store could not be loaded")
canvas = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(canvas)


def _summary(samples: list[float]) -> dict[str, float]:
    ordered = sorted(samples)

    def percentile(fraction: float) -> float:
        index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * fraction)))
        return ordered[index]

    return {
        "count": float(len(samples)),
        "min_ms": round(ordered[0], 3),
        "p50_ms": round(percentile(0.50), 3),
        "p95_ms": round(percentile(0.95), 3),
        "max_ms": round(ordered[-1], 3),
    }


def _measure(iterations: int, action: Callable[[], Any]) -> list[float]:
    samples: list[float] = []
    for _ in range(iterations):
        started = time.perf_counter_ns()
        action()
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
    return samples


def _mcp_samples(environment: dict[str, str], canvas_id: str, iterations: int) -> list[float]:
    process = subprocess.Popen(
        [sys.executable, "-B", "-I", str(MCP_SCRIPT)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=environment,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
    )
    assert process.stdin is not None and process.stdout is not None
    request_id = 0

    def request(method: str, params: dict[str, Any]) -> dict[str, Any]:
        nonlocal request_id
        request_id += 1
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        process.stdin.write(json.dumps(payload, separators=(",", ":")) + "\n")
        process.stdin.flush()
        line = process.stdout.readline()
        if not line:
            raise RuntimeError("MCP server ended before replying")
        return json.loads(line)

    stderr = ""
    try:
        request(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "benchmark", "version": "1"},
            },
        )
        process.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        process.stdin.flush()
        request("tools/call", {"name": "canvas_read", "arguments": {"canvas_id": canvas_id}})
        return _measure(
            iterations,
            lambda: request(
                "tools/call", {"name": "canvas_read", "arguments": {"canvas_id": canvas_id}}
            ),
        )
    finally:
        process.stdin.close()
        process.wait(timeout=20)
        if process.stderr is not None:
            stderr = process.stderr.read()
            process.stderr.close()
        process.stdout.close()
        if process.returncode != 0:
            raise RuntimeError(f"MCP benchmark server exited {process.returncode}: {stderr}")


def _cold_snapshot_samples(
    environment: dict[str, str], iterations: int, *, response_text: str
) -> list[float]:
    counter = 0

    def capture() -> None:
        nonlocal counter
        counter += 1
        payload = {
            "session_id": "benchmark-snapshot-session",
            "turn_id": "benchmark-snapshot-turn",
            "transcript_path": None,
            "cwd": os.getcwd(),
            "hook_event_name": "PostToolUse",
            "model": "benchmark-model",
            "permission_mode": "default",
            "tool_name": "mcp__benchmark__read",
            "tool_use_id": f"benchmark-call-{len(response_text)}-{counter}",
            "tool_input": {"fixture": "snapshot"},
            "tool_response": {"text": response_text},
        }
        completed = subprocess.run(
            [sys.executable, "-B", "-I", str(SCRIPT), "hook-post-tool-use"],
            input=json.dumps(payload, separators=(",", ":")),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=environment,
            timeout=30,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        if completed.returncode != 0 or completed.stdout or completed.stderr:
            raise RuntimeError(
                f"snapshot hook benchmark failed ({completed.returncode}): {completed.stderr}"
            )

    return _measure(iterations, capture)


def _agent_samples() -> dict[str, str]:
    """Deterministic, isolated workload. Export response text for an offline tokenizer."""
    from unittest.mock import patch

    spec = importlib.util.spec_from_file_location("context_canvas_benchmark_mcp", MCP_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError("Context Canvas MCP is unavailable")
    mcp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mcp)
    core = mcp.canvas
    samples: dict[str, str] = {}
    session = "agent-context-sample"
    cid = core.derive_canvas_id(session)
    with tempfile.TemporaryDirectory(prefix="context-canvas-agent-") as folder, patch.dict(
        os.environ, {core.TEST_MODE_ENV: "1", core.TEST_ROOT_ENV: str(Path(folder) / "data")}
    ), patch.object(core, "now_iso", return_value="2026-01-01T12:00:00.000000Z"):
        server = mcp.Server()
        server.dispatch({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        server.dispatch({"jsonrpc": "2.0", "method": "notifications/initialized"})
        store = server.store

        def call(key: str, name: str, **arguments: Any) -> dict[str, Any]:
            response = server.dispatch({
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            })["result"]
            if response["isError"]:
                raise RuntimeError(response["structuredContent"])
            samples[key] = response["content"][0]["text"]
            return response["structuredContent"]

        samples["tools"] = json.dumps(mcp.TOOLS, ensure_ascii=False, separators=(",", ":"))
        samples["absent_turn"] = core.user_prompt_submit_output(
            {"session_id": session, "turn_id": "turn-1", "prompt": "resume"}, store
        )["hookSpecificOutput"]["additionalContext"]
        store.initialize(cid, goal="修復離線匯入，保留原始檔，確認中斷後能從最後一筆繼續。")
        has_brief = "canvas_brief" in mcp.TOOL_HANDLERS

        def measure(size: int) -> dict[str, Any]:
            call(f"full_{size}", "canvas_read", canvas_id=cid)
            samples[f"restore_{size}"] = core.session_start_output(
                {"session_id": session, "source": "compact"}, store
            )["hookSpecificOutput"]["additionalContext"]
            if not has_brief:
                return {}
            restored = json.loads(samples[f"restore_{size}"].split("\n", 1)[1])
            if 1 in restored["cut"] or (size > 1 and not {
                "next", "check", "block", "wait"
            }.issubset({row[3] for row in restored["rows"]})):
                raise RuntimeError("missing decision-relevant context in the compact restore")
            return call(f"brief_{size}", "canvas_brief", canvas_id=cid)

        measure(1)
        blocker = store.add_node(
            cid, kind="blocker", status_value="active", summary="缺少舊版本產生的多語系輸入檔"
        )["node_id"]
        store.upsert_node(
            cid, kind="plan", status_value="planned", depends_on=[blocker],
            summary="比較舊版與新版匯入後的筆數",
        )
        store.add_node(
            cid, kind="action", status_value="doing", summary="先驗證中斷後的游標位置"
        )
        store.add_node(
            cid, kind="verification", status_value="done", summary="空檔與單筆檔案測試通過",
            evidence_pointer="tests/import-results.txt", evidence_sha256="2" * 64,
        )
        for i in range(6, 129):
            store.add_node(
                cid, kind=("finding", "decision", "action")[i % 3], status_value="done",
                summary=f"Case {i}: preserve row boundaries after recovering an interrupted import.",
                evidence_pointer=f"receipts/import-{i}.json",
                evidence_sha256=f"{i:064x}",
            )
            if i in (12, 64, 128):
                packet = measure(i)
        if has_brief:
            call("same_128", "canvas_brief", canvas_id=cid, since=packet["rev"])
            call("node_128", "canvas_read", canvas_id=cid, node=5, expected_sha256=packet["rev"])
            store.set_status(
                cid, node_id=blocker, status_value="done",
                evidence_refs=[{"pointer": "tests/input.txt", "sha256": "a" * 64}],
            )
            delta = call("delta_128", "canvas_brief", canvas_id=cid, since=packet["rev"])
            if {row[0] for row in delta["rows"]} != {2, 3}:
                raise RuntimeError("unblocked dependent was lost")
            successor = core.derive_canvas_id("agent-context-successor")
            handoff = call(
                "handoff_128", "canvas_continue", canvas_id=successor,
                predecessor_canvas_id=cid, expected_sha256=delta["rev"], carry="open",
            )
            if handoff["copied_node_count"] != delta["open_carry"]:
                raise RuntimeError("the handoff differs from its preview")
            fresh = call("successor", "canvas_brief", canvas_id=successor)
            proposal = call(
                "reflection", "canvas_reflect", signal="real_use_failure",
                cause="resume-offset", watermark="sample-run-B", canvas_id=successor,
                record="核對中斷後第一筆資料的實際位移", expected_sha256=fresh["rev"],
            )
            if not proposal["recorded"] or store.brief(cid)["rev"] != delta["rev"]:
                raise RuntimeError("a new observation failed or the source map changed")
    return samples


def _report_agent_samples(export: bool) -> None:
    samples = _agent_samples()
    output: dict[str, Any] = samples if export else {
        "metric": "utf8_bytes_of_content_text_or_hook_context",
        "synthetic": True,
        "bytes": {key: len(text.encode("utf-8")) for key, text in samples.items()},
        "handoff": {
            key: json.loads(samples["handoff_128"])[key]
            for key in ("copied_node_count", "omitted_node_count")
        } if "handoff_128" in samples else None,
        "brief_cues": {
            key: [row[3] for row in json.loads(text)["rows"]]
            for key, text in samples.items() if key.startswith("brief_")
        },
    }
    sys.stdout.buffer.write((json.dumps(output, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))



def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark Context Canvas local read surfaces")
    parser.add_argument("--agent", choices=("bytes", "samples"),
                        help="measure synthetic context sizes or export text for offline tokenization")
    parser.add_argument("--iterations", type=int, default=40)
    parser.add_argument("--cold-cli-iterations", type=int, default=5)
    args = parser.parse_args(argv)
    if args.agent:
        _report_agent_samples(args.agent == "samples")
        return 0
    if not 3 <= args.iterations <= 500:
        parser.error("--iterations must be between 3 and 500")
    if not 1 <= args.cold_cli_iterations <= 20:
        parser.error("--cold-cli-iterations must be between 1 and 20")

    with tempfile.TemporaryDirectory(prefix="context-canvas-codex-benchmark-") as temporary:
        root = Path(temporary) / "data"
        environment = os.environ.copy()
        environment[canvas.TEST_MODE_ENV] = "1"
        environment[canvas.TEST_ROOT_ENV] = str(root)
        store = canvas.CanvasStore(root=root)
        canvas_id = canvas.derive_canvas_id("benchmark-session")
        store.initialize(canvas_id, goal="Benchmark bounded Context Canvas reads")
        for index in range(12):
            store.add_node(
                canvas_id,
                kind="plan",
                status_value="planned",
                summary=f"benchmark plan {index}",
            )
        store.read(canvas_id)
        in_process = _measure(args.iterations, lambda: store.read(canvas_id))
        search = _measure(
            args.iterations,
            lambda: store.search("benchmark plan", canvas_id=canvas_id, limit=10),
        )

        def cold_cli() -> None:
            completed = subprocess.run(
                [sys.executable, "-B", "-I", str(SCRIPT), "show", "--canvas-id", canvas_id],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=environment,
                timeout=30,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
            )
            if completed.returncode != 0:
                raise RuntimeError(completed.stderr)

        cli = _measure(args.cold_cli_iterations, cold_cli)
        mcp = _mcp_samples(environment, canvas_id, args.iterations)
        snapshots = canvas.SnapshotStore(root=root)
        snapshot_payload = {
            "session_id": "benchmark-snapshot-in-process",
            "turn_id": "benchmark-turn",
            "transcript_path": None,
            "cwd": str(Path.cwd()),
            "hook_event_name": "PostToolUse",
            "model": "benchmark-model",
            "permission_mode": "default",
            "tool_name": "mcp__benchmark__read",
            "tool_use_id": "benchmark-in-process",
            "tool_input": {"fixture": "small"},
            "tool_response": {"text": "snapshot-result-" + ("x" * 4096)},
        }
        started = time.perf_counter_ns()
        first_snapshot = snapshots.capture_post_tool_use(snapshot_payload)
        first_snapshot_ms = (time.perf_counter_ns() - started) / 1_000_000
        snapshots.capture_post_tool_use(snapshot_payload)
        snapshot_dedupe = _measure(
            args.iterations,
            lambda: snapshots.capture_post_tool_use(snapshot_payload),
        )
        snapshot_manifest = _measure(
            args.iterations,
            lambda: snapshots.read_event(
                first_snapshot["canvas_id"], first_snapshot["event_id"]
            ),
        )
        snapshot_gc_preview = _measure(
            args.iterations, lambda: snapshots.gc(apply=False)
        )
        cold_snapshot = _cold_snapshot_samples(
            environment,
            args.cold_cli_iterations,
            response_text="cold-hook-result-" + ("x" * 4096),
        )
        large_text = "large-snapshot-" + ("資料" * (512 * 1024))
        large_samples = _cold_snapshot_samples(
            environment, 1, response_text=large_text
        )
        object_path = next(
            (root / "_snapshots" / "objects" / "sha256").rglob(
                f"{first_snapshot['sha256']}.json.gz"
            )
        )
        manifest = snapshots.read_event(
            first_snapshot["canvas_id"], first_snapshot["event_id"]
        )["manifest"]
        report = {
            "schema": "context-canvas-codex-benchmark.v2",
            "platform": sys.platform,
            "python": sys.version.split()[0],
            "node_count": 13,
            "results": {
                "in_process_read": _summary(in_process),
                "in_process_search": _summary(search),
                "persistent_mcp_read": _summary(mcp),
                "cold_cli_read": _summary(cli),
                "snapshot_first_write": _summary([first_snapshot_ms]),
                "snapshot_dedupe_hit": _summary(snapshot_dedupe),
                "snapshot_manifest_read": _summary(snapshot_manifest),
                "snapshot_gc_preview": _summary(snapshot_gc_preview),
                "cold_post_tool_hook_small": _summary(cold_snapshot),
                "cold_post_tool_hook_large": _summary(large_samples),
            },
            "snapshot_probe": {
                "sanitized_bytes": manifest["sanitized_bytes"],
                "compressed_bytes": object_path.stat().st_size,
                "compression_ratio": round(
                    object_path.stat().st_size / manifest["sanitized_bytes"], 4
                ),
                "large_hook_input_chars": len(large_text),
            },
        }
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
