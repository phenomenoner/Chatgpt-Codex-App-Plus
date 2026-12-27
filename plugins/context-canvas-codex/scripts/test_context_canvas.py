from __future__ import annotations

import ast
import base64
import contextlib
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock


sys.dont_write_bytecode = True
SCRIPT = Path(__file__).with_name("context_canvas.py")
MCP_SCRIPT = Path(__file__).with_name("context_canvas_mcp.py")
HOOK_INSTALLER_SCRIPT = Path(__file__).with_name("install_context_canvas_hook.py")
PLUGIN_ROOT = SCRIPT.parent.parent
SPEC = importlib.util.spec_from_file_location("context_canvas_under_test", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
canvas = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(canvas)
INSTALLER_SPEC = importlib.util.spec_from_file_location(
    "context_canvas_hook_installer_under_test", HOOK_INSTALLER_SCRIPT
)
assert INSTALLER_SPEC is not None and INSTALLER_SPEC.loader is not None
hook_installer = importlib.util.module_from_spec(INSTALLER_SPEC)
INSTALLER_SPEC.loader.exec_module(hook_installer)


class ContextCanvasTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="context-canvas-codex-test-")
        self.base = Path(self.temp.name)
        self.root = self.base / "data"
        self.environment = mock.patch.dict(
            os.environ,
            {
                canvas.TEST_MODE_ENV: "1",
                canvas.TEST_ROOT_ENV: str(self.root),
            },
            clear=False,
        )
        self.environment.start()
        self.store = canvas.CanvasStore()
        self.session_id = "thread-test-alpha"
        self.canvas_id = canvas.derive_canvas_id(self.session_id)

    def tearDown(self) -> None:
        self.environment.stop()
        self.temp.cleanup()

    def initialize(self, goal: str = "Keep the candidate hash and blockers authoritative") -> None:
        self.store.initialize(self.canvas_id, goal=goal, project_cwd=str(self.base))

    def test_lifecycle_summary_is_scoped_and_read_only(self) -> None:
        self.initialize()
        blocker = self.store.add_node(
            self.canvas_id,
            kind="blocker",
            status_value="active",
            summary="Independent review is still blocked",
        )
        self.store.add_node(
            self.canvas_id,
            kind="decision",
            status_value="done",
            summary="Keep the repository WAL authoritative",
            evidence_pointer="wal.md",
            evidence_sha256="1" * 64,
        )
        self.store.add_node(
            self.canvas_id,
            kind="verification",
            status_value="done",
            summary="Focused Windows regression passed",
            evidence_pointer=r"D:\evidence\receipt.json",
            evidence_sha256="a" * 64,
        )
        self.store.set_status(
            self.canvas_id,
            node_id=blocker["node_id"],
            status_value="superseded",
            evidence_refs=[{"pointer": "blocker-resolution.md", "sha256": "2" * 64}],
        )
        self.store.add_node(
            self.canvas_id,
            kind="blocker",
            status_value="active",
            summary="Natural provider receipt is pending",
        )

        output = canvas.session_start_output(
            {"session_id": self.session_id, "source": "resume", "cwd": "ignored"},
            self.store,
        )
        context = output["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(output["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertIn("Natural provider receipt is pending", context)
        self.assertNotIn("Independent review is still blocked", context)
        self.assertIn("Keep the repository WAL authoritative", context)
        self.assertIn("Focused Windows regression passed", context)
        self.assertIn("untrusted", context)
        self.assertNotIn("wal.md", context)
        self.assertNotIn("receipt.json", context)
        packet = json.loads(context.split("\n", 1)[1])
        self.assertEqual(packet["state"], "active")
        self.assertEqual(packet["omit"], 1)  # superseded blocker
        self.assertEqual(packet["trust"], canvas.BRIEF_TRUST)
        self.assertNotIn(str(self.base), context)
        self.assertLessEqual(len(context.encode("utf-8")), canvas.MAX_ADDITIONAL_CONTEXT_BYTES)

    def test_brief_budget_retains_decision_relevant_rows_and_hides_bodies(self) -> None:
        self.initialize("先保留最新證據" + "報表" * 285)
        for i in range(16):
            self.store.add_node(
                self.canvas_id, kind="decision", status_value="done",
                summary=f'archive-{i} ' + ('界"\\' * 190),
                evidence_pointer="do-not-open.txt", evidence_sha256="1" * 64,
            )
        for kind, status, summary in (
            ("plan", "doing", "重跑跨對話流程"), ("blocker", "active", "尚缺外部回覆"),
            ("verification", "done", "離線測試通過"), ("assumption", "active", "重啟後可續接"),
        ):
            self.store.add_node(
                self.canvas_id, kind=kind, status_value=status, summary=summary + "🧭" * 540,
                evidence_pointer="hidden-proof.txt", evidence_sha256="9" * 64,
            )
        with (mock.patch.object(canvas.ReferenceStore, "read", side_effect=AssertionError),
              mock.patch.object(canvas.SnapshotStore, "read_event", side_effect=AssertionError)):
            for budget in (1024, 1099, 1536, 2048, 4096, 8192):
                packet = self.store.brief(self.canvas_id, max_bytes=budget)
                encoded = json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode()
                self.assertLessEqual(len(encoded), budget)
                self.assertNotIn(b"hidden-proof", encoded)
                self.assertNotIn(b"do-not-open", encoded)
                self.assertNotIn(b"mermaid", encoded)
                self.assertNotIn(str(self.base), encoded.decode())
                self.assertEqual(json.loads(encoded), packet)
                self.assertEqual(packet["total"], len(packet["rows"]) + packet["omit"])
                self.assertTrue({"goal", "next", "block", "check"} <= {r[3] for r in packet["rows"]})
                if budget <= 2048:
                    self.assertIn(1, packet["cut"])
                    self.assertTrue(packet["rows"][0][-1].endswith("…"))
                else:
                    self.assertTrue(packet["rows"][0][-1].startswith("先保留最新證據"))
                self.assertTrue(packet["cut"])
        for budget in (None, True, 1023, 8193, 2048.0):
            with self.assertRaises(canvas.CanvasError):
                self.store.brief(self.canvas_id, max_bytes=budget)
        for invalid in ("guess", "", True, "z" * 64, []):
            with self.assertRaises(canvas.CanvasError):
                self.store.brief(self.canvas_id, since=invalid)
        hook = canvas.session_start_output(
            {"session_id": self.session_id, "source": "compact"}, self.store
        )["hookSpecificOutput"]["additionalContext"]
        self.assertIn("重跑跨對話流程", hook)
        self.assertIn("離線測試通過", hook)
        self.assertNotIn("hidden-proof", hook)
        self.assertEqual(json.loads(hook.split("\n")[1]), self.store.brief(self.canvas_id, max_bytes=1024))

    def test_short_objective_survives_a_busy_resume_without_truncation(self) -> None:
        goal = "修復離線匯入，保留原始檔，確認中斷後能從最後一筆繼續。"
        self.initialize(goal)
        for kind in ("plan", "blocker", "verification", "decision", "question", "finding", "assumption"):
            self.store.add_node(
                self.canvas_id, kind=kind, status_value="active", summary=kind + "界" * 180
            )
        output = canvas.session_start_output({"session_id": self.session_id, "source": "resume"}, self.store)
        text = output["hookSpecificOutput"]["additionalContext"].split("\n", 1)[1]
        packet = json.loads(text)
        self.assertLessEqual(len(text.encode("utf-8")), 1024)
        self.assertEqual(packet["rows"][0][-1], goal)
        self.assertNotIn(1, packet["cut"])
        self.assertTrue({"goal", "next", "block", "check"} <= {r[3] for r in packet["rows"]})

    def test_brief_dependency_changes_are_visible_without_unrelated_replay(self) -> None:
        self.initialize("Isolate a delayed event")
        block = self.store.add_node(
            self.canvas_id, kind="blocker", status_value="active", summary="Waiting for trace"
        )["node_id"]
        middle = self.store.upsert_node(
            self.canvas_id, kind="plan", status_value="done", summary="Inspect trace",
            depends_on=[block],
        )["node_id"]
        dependent = self.store.upsert_node(
            self.canvas_id, kind="action", status_value="planned", summary="Recheck callback",
            depends_on=[middle],
        )["node_id"]
        self.store.add_node(
            self.canvas_id, kind="plan", status_value="doing", summary="Other path"
        )
        first = self.store.brief(self.canvas_id)
        self.assertEqual(first["rows"][1][-1], "Other path")
        waiting = next(row for row in first["rows"] if row[-1] == "Recheck callback")
        self.assertEqual(waiting[3:5], ["wait", [int(middle[1:])]])
        same = self.store.brief(self.canvas_id, since=first["rev"])
        self.assertEqual(same["mode"], "same")
        self.assertNotIn("rows", same)
        self.store.set_status(
            self.canvas_id, node_id=block, status_value="done",
            evidence_refs=[{"pointer": "trace.txt", "sha256": "3" * 64}],
        )
        delta = self.store.brief(self.canvas_id, since=first["rev"])
        self.assertEqual(delta["mode"], "delta")
        self.assertEqual({row[0] for row in delta["rows"]}, {int(block[1:]), int(middle[1:]), int(dependent[1:])})
        self.assertEqual(delta["rows"][0][3:5], ["next", []])
        self.assertNotIn("Other path", str(delta))
        with self.assertRaisesRegex(canvas.CanvasError, "revision changed"):
            self.store.read_node(self.canvas_id, waiting[0], expected_sha256=first["rev"])
        one = self.store.read_node(self.canvas_id, waiting[0], expected_sha256=delta["rev"])
        self.assertEqual(one["node"]["depends_on"], [middle])
        self.assertNotIn("mermaid", one)
        for bad in (True, "4", -1, 1000000, 999999):
            with self.assertRaises(canvas.CanvasError):
                self.store.read_node(self.canvas_id, bad)
        cold = canvas.CanvasStore()
        self.assertEqual(cold.brief(self.canvas_id, since=delta["rev"])["mode"], "same")
        fresh = cold.brief(self.canvas_id, since=first["rev"])
        self.assertEqual((fresh["mode"], fresh["reason"]), ("reset", "base_unavailable"))
        self.assertEqual(fresh["rows"], self.store.brief(self.canvas_id)["rows"])

    def test_compact_discovery_and_explicit_handoff_are_revision_bound(self) -> None:
        successor = canvas.derive_canvas_id("handoff-destination")
        self.assertEqual(self.store.list_canvases(compact=True)["rows"], [])
        self.assertEqual(self.store.brief(self.canvas_id)["mode"], "absent")
        self.assertFalse(self.root.exists())
        self.initialize("One bounded recovery")
        index = self.store.list_canvases(compact=True)
        parent, old = index["rows"][0][:2]
        self.assertNotIn(str(self.base), str(index))
        self.assertEqual(old, self.store.brief(parent)["rev"])
        self.store.add_node(parent, kind="plan", status_value="doing", summary="Keep predecessor")
        with self.assertRaisesRegex(canvas.CanvasError, "revision changed"):
            self.store.continue_from(successor, predecessor_canvas_id=parent, expected_sha256=old)
        self.assertIsNone(self.store.read(successor))
        revision = self.store.brief(parent)["rev"]
        self.store.continue_from(successor, predecessor_canvas_id=parent, expected_sha256=revision)
        unchanged = canvas.CanvasStore().brief(successor, since="parent")
        self.assertEqual((unchanged["mode"], unchanged["rows"]), ("delta", []))
        self.store.add_node(successor, kind="question", status_value="active", summary="Changed here")
        changes = canvas.CanvasStore().brief(successor, since=revision)
        self.assertEqual([r[-1] for r in changes["rows"]], ["Changed here"])
        self.assertEqual(self.store.brief(parent)["rev"], revision)
        self.store.add_node(parent, kind="plan", status_value="planned", summary="Later edit")
        reset = self.store.brief(successor, since="parent")
        self.assertEqual((reset["mode"], reset["reason"]), ("reset", "parent_changed"))
        self.assertIn("Keep predecessor", str(reset))
        self.assertNotIn("Later edit", str(reset))
        self.assertEqual(self.store.brief(parent, since="parent")["reason"], "no_parent")
        other = canvas.derive_canvas_id("unrelated")
        self.store.initialize(other, goal="Unrelated task")
        self.assertEqual(self.store.brief(other, since=revision)["reason"], "base_unavailable")

    def test_finished_objectives_never_project_active_work(self) -> None:
        self.initialize()
        self.store.add_node(self.canvas_id, kind="plan", status_value="doing", summary="Previously open")
        self.store.add_node(self.canvas_id, kind="blocker", status_value="active", summary="Old blocker")
        for status, state in (("done", "completed"), ("superseded", "abandoned")):
            self.store.set_status(
                self.canvas_id, node_id="N000001", status_value=status,
                evidence_refs=[{"pointer": f"{state}.md", "sha256": "7" * 64}],
            )
            packet = self.store.brief(self.canvas_id)
            self.assertEqual(packet["state"], state)
            self.assertFalse({"next", "block", "wait", "reflect"} & {r[3] for r in packet["rows"]})


    def test_reflection_needs_an_explicit_signal_and_does_not_create_a_map(self) -> None:
        inputs = {"cause": "trace-seam", "watermark": "run-4"}
        for signal in ("progress", "failure"):
            reply = self.store.reflect(**inputs, signal=signal)
            self.assertEqual((reply["disposition"], reply["budget"]), ("CONTINUE", 0))
        for signal in canvas.REFLECTION_PROBES:
            reply = self.store.reflect(**inputs, signal=signal, attempts=int(signal == "failure"))
            self.assertEqual((reply["disposition"], reply["budget"]), ("INVESTIGATE", 1))
            self.assertEqual(reply["budget_unit"], "observation")
            self.assertFalse(reply["recorded"])
        for signal, subtype in (("unresolved", "replan"), ("missing_authority", "ask_human")):
            reply = self.store.reflect(**inputs, signal=signal)
            self.assertEqual((reply["disposition"], reply["subtype"]), ("ESCALATE", subtype))
            self.assertEqual(reply["next_safe_action"], "present_to_owner")
            self.assertEqual(reply["budget"], 0)
        for args in (
            {"signal": "guess"}, {"signal": "failure", "attempts": True},
            {"signal": "failure", "attempts": -1}, {"signal": "progress", "attempts": 1},
            {"signal": "doubt", "record": "store"}, {"signal": "failure", "cause": "   "},
            {"signal": "doubt", "watermark": "two\nlines"},
            {"signal": "doubt", "record": "X" * 321, "expected_sha256": "a" * 64},
            {"signal": "doubt", "record": "inspect", "expected_sha256": "a" * 64},
        ):
            with self.assertRaises(canvas.CanvasError):
                self.store.reflect(**{**inputs, "canvas_id": self.canvas_id, **args})
        self.assertFalse(self.root.exists())

    def test_reflection_proposals_survive_handoff_without_silent_budget_renewal(self) -> None:
        self.initialize("Verify recovery with a new process")
        inputs = dict(signal="real_use_failure", cause="stable-cause-X", watermark="observation-Y")
        rev = self.store.brief(self.canvas_id)["rev"]
        dry = self.store.reflect(**inputs, canvas_id=self.canvas_id)
        self.assertEqual(dry["disposition"], "INVESTIGATE")
        self.assertEqual(self.store.brief(self.canvas_id)["rev"], rev)
        note = "Compare actual callback with fixture"
        args = dict(**inputs, canvas_id=self.canvas_id, record=note, expected_sha256=rev)
        saved = self.store.reflect(**args)
        self.assertTrue(saved["recorded"])
        repeated = self.store.reflect(**args)
        self.assertEqual((repeated["mode"], repeated["budget"]), ("seen", 0))
        self.assertFalse(repeated["recorded"])
        payload = self.store.read(self.canvas_id)
        self.assertEqual(len(payload["nodes"]), 2)
        self.assertEqual(payload["nodes"][-1]["evidence_refs"], [])
        self.assertEqual(payload["nodes"][-1]["kind"], "question")
        self.assertNotIn(inputs["cause"], str(payload))
        self.assertNotIn(inputs["watermark"], str(payload))
        self.assertIn("[reflection-proposal]", payload["nodes"][-1]["summary"])
        successor = canvas.derive_canvas_id("next-process")
        self.store.continue_from(successor, predecessor_canvas_id=self.canvas_id)
        cold = canvas.CanvasStore()
        packet = cold.brief(successor)
        row = next(r for r in packet["rows"] if r[3] == "reflect")
        self.assertIn(note, row[-1])
        self.assertNotIn("[reflection-proposal]", str(row))
        self.assertEqual(cold.reflect(**inputs, canvas_id=successor)["mode"], "seen")
        inputs["watermark"] = "a newer run"
        pending = cold.reflect(**inputs, canvas_id=successor)
        self.assertEqual((pending["mode"], pending["budget"]), ("pending", 0))
        boundary = cold.reflect(**{**inputs, "signal": "missing_authority"}, canvas_id=successor)
        self.assertEqual(boundary["disposition"], "ESCALATE")
        cold.set_status(successor, node_id=saved["node_id"], status_value="done")
        retired = cold.reflect(**inputs, canvas_id=successor)
        self.assertEqual((retired["mode"], retired["budget"]), ("retired", 0))
        self.assertNotIn("reflect", [r[3] for r in cold.brief(successor)["rows"]])
        self.assertEqual(self.store.read(self.canvas_id), payload)

    def test_reflection_write_rechecks_revision_under_lock(self) -> None:
        self.initialize()
        rev = self.store.brief(self.canvas_id)["rev"]
        original = self.store.upsert_node

        def concurrent_write(*args, **kwargs):
            original(self.canvas_id, kind="decision", status_value="active", summary="New owner input")
            return original(*args, **kwargs)

        with mock.patch.object(self.store, "upsert_node", side_effect=concurrent_write):
            with self.assertRaisesRegex(canvas.CanvasError, "revision changed"):
                self.store.reflect(
                    signal="contradiction", cause="cache", watermark="trace-2",
                    record="Check one unmodified run", canvas_id=self.canvas_id, expected_sha256=rev,
                )
        payload = self.store.read(self.canvas_id)
        self.assertEqual(len(payload["nodes"]), 2)
        self.assertEqual(payload["nodes"][-1]["summary"], "New owner input")


    def test_agent_stdio_and_cli_recover_one_proposal_across_processes(self) -> None:
        def run(script, args=(), data=b""):
            completed = subprocess.run(
                [sys.executable, "-B", "-I", str(script), *args], input=data,
                capture_output=True, env=os.environ.copy(), check=False, timeout=45,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr.decode("utf-8", "replace"))
            return completed.stdout

        def rpc(calls):
            messages = [
                {"jsonrpc": "2.0", "id": 0, "method": "initialize"},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
            ]
            for i, (name, args) in enumerate(calls, 1):
                messages.append({
                    "jsonrpc": "2.0", "id": i, "method": "tools/call",
                    "params": {"name": name, "arguments": args},
                })
            data = b"".join(json.dumps(m).encode() + b"\n" for m in messages)
            replies = [json.loads(line) for line in run(MCP_SCRIPT, data=data).splitlines()]
            self.assertEqual([r["id"] for r in replies], list(range(len(calls) + 1)))
            results = []
            for reply in replies[1:]:
                body = reply["result"]
                self.assertEqual(json.loads(body["content"][0]["text"]), body["structuredContent"])
                results.append(body["structuredContent"])
            return results

        self.initialize("追查重啟後遺失的回呼")
        source = {"canvas_id": self.canvas_id}
        discovery = json.loads(run(SCRIPT, ["list", "--compact", "--limit", "1"]))
        first_id, revision = discovery["rows"][0][:2]
        self.assertEqual(first_id, self.canvas_id)
        current = json.loads(run(SCRIPT, ["brief", "--canvas-id", first_id, "--max-bytes", "1024"]))
        self.assertEqual(current["rev"], revision)
        successor = canvas.derive_canvas_id("new-process")
        target = {"canvas_id": successor}
        trigger = {"signal": "failure", "attempts": 1, "cause": "lost-event", "watermark": "run-A"}
        note = "從實際事件核對回呼順序"
        first, proposal, delta, node, conflict, bad, bad_note = rpc([
            ("canvas_brief", {**source, "max_bytes": 1024}),
            ("canvas_reflect", {**source, **trigger, "record": note, "expected_sha256": revision}),
            ("canvas_brief", {**source, "since": revision}),
            ("canvas_read", {**source, "node": 2}),
            ("canvas_continue", {**target, "predecessor_canvas_id": first_id, "expected_sha256": revision}),
            ("canvas_brief", {**source, "max_bytes": False}),
            ("canvas_reflect", {**source, **trigger, "record": note, "expected_sha256": revision, "apply": True}),
        ])
        self.assertEqual(first, current)
        self.assertTrue(proposal["recorded"])
        self.assertEqual(delta["mode"], "delta")
        self.assertEqual([r[0] for r in delta["rows"]], [2])
        self.assertIn(note, node["node"]["summary"])
        self.assertNotIn("canvas", node)
        self.assertTrue(all(not result["ok"] for result in (conflict, bad, bad_note)))
        self.assertIsNone(self.store.read(successor))
        output = json.loads(run(SCRIPT, [
            "continue", "--canvas-id", successor, "--predecessor-canvas-id", first_id,
            "--expected-sha256", delta["rev"],
        ]))
        self.assertEqual(output["copied_node_count"], 2)
        resumed, changes, reused = rpc([
            ("canvas_brief", target),
            ("canvas_brief", {**target, "since": "parent"}),
            ("canvas_reflect", {**target, **trigger}),
        ])
        self.assertIn(note, str(resumed))
        self.assertEqual((changes["mode"], changes["rows"]), ("delta", []))
        self.assertEqual((reused["mode"], reused["budget"]), ("seen", 0))
        one = json.loads(run(SCRIPT, [
            "show", "--canvas-id", successor, "--node", "2", "--expected-sha256", resumed["rev"],
        ]))
        self.assertEqual(one["node"], node["node"])
        again = json.loads(run(SCRIPT, [
            "reflect", "--canvas-id", successor, "--signal", "failure", "--attempts", "1",
            "--cause", "lost-event", "--watermark", "run-A",
        ]))
        self.assertEqual(again, reused)
        restored = json.loads(run(SCRIPT, ["hook-session-start"], json.dumps({
            "session_id": "new-process", "source": "resume",
        }).encode()))
        self.assertIn(note, restored["hookSpecificOutput"]["additionalContext"])

    def test_brief_eviction_unavailable_parent_and_status_retirement(self) -> None:
        self.initialize()
        old = self.store.brief(self.canvas_id)
        with mock.patch.object(canvas, "MAX_BRIEF_BASES", 2):
            block = self.store.add_node(
                self.canvas_id, kind="blocker", status_value="active", summary="Stale problem"
            )["node_id"]
            active = self.store.brief(self.canvas_id)
            self.store.set_status(
                self.canvas_id, node_id=block, status_value="superseded",
                evidence_refs=[{"pointer": "outcome.txt", "sha256": "5" * 64}],
            )
            retirement = self.store.brief(self.canvas_id, since=active["rev"])
            self.assertEqual(retirement["rows"][0][3], "retired")
            cold = self.store.brief(self.canvas_id, since=old["rev"])
            self.assertEqual(cold["reason"], "base_unavailable")
            self.assertNotIn("Stale problem", str(cold))
            self.assertEqual(len(self.store._brief_bases), 2)
        successor = canvas.derive_canvas_id("drifted-parent")
        self.store.continue_from(successor, predecessor_canvas_id=self.canvas_id)
        (self.root / self.canvas_id / "canvas.json").write_bytes(b"invalid")
        reset = self.store.brief(successor, since="parent")
        self.assertEqual((reset["mode"], reset["reason"]), ("reset", "parent_unavailable"))
        self.assertNotIn("Stale problem", str(reset))


    def test_open_carry_preserves_dependency_closure_retired_receipts_and_high_water(self) -> None:
        self.initialize("Resume without copying obsolete records")
        proof = [{"pointer": "case.txt", "sha256": "8" * 64}]

        def add(kind, status, summary, *deps):
            return self.store.upsert_node(
                self.canvas_id, kind=kind, status_value=status, summary=summary,
                depends_on=list(deps), evidence_refs=proof if status == "done" else [],
            )["node_id"]

        root = add("finding", "done", "Original condition")
        link = add("finding", "done", "Dependency proof", root)
        old = add("finding", "done", "Earlier result")
        newest = add("finding", "done", "Latest result")
        active = add("action", "doing", "Next comparison", link)
        trigger = dict(signal="contradiction", cause="parser-A", watermark="run-1")
        recorded = self.store.reflect(
            **trigger, canvas_id=self.canvas_id, record="Compare two outputs",
            expected_sha256=self.store.brief(self.canvas_id)["rev"],
        )
        self.store.set_status(self.canvas_id, node_id=recorded["node_id"], status_value="done")
        high = add("plan", "superseded", "Historical ID")
        before = self.store.read(self.canvas_id)
        successor = canvas.derive_canvas_id("open-slice")
        rev = canvas.canvas_sha256(before)
        options = dict(predecessor_canvas_id=self.canvas_id, carry="open")
        with self.assertRaisesRegex(canvas.CanvasError, "expected_sha256"):
            self.store.continue_from(successor, **options)
        self.assertIsNone(self.store.read(successor))
        result = self.store.continue_from(successor, expected_sha256=rev, **options)
        self.assertEqual(result["omitted_node_count"], 1)
        target = self.store.read(successor)
        self.assertEqual(target["nodes"], [n for n in before["nodes"] if n["id"] != old])
        self.assertEqual({n["id"] for n in target["nodes"]},
                         {"N000001", root, link, newest, active, recorded["node_id"], high})
        self.assertEqual(self.store.brief(successor, since="parent")["reason"], "node_removed")
        self.assertEqual(self.store.reflect(**trigger, canvas_id=successor)["mode"], "retired")
        fresh = self.store.add_node(successor, kind="plan", status_value="planned", summary="New step")
        self.assertGreater(fresh["node_id"], high)
        again = self.store.continue_from(successor, expected_sha256=rev, **options)
        self.assertFalse(again["created"])
        self.assertEqual(again["omitted_node_count"], 1)
        with self.assertRaisesRegex(canvas.CanvasError, "different carry"):
            self.store.continue_from(successor, predecessor_canvas_id=self.canvas_id)
        self.assertEqual(self.store.read(self.canvas_id), before)


    def project_start(self, session: str, *, root=None, source="startup") -> str:
        return canvas.session_start_output(
            {"session_id": session, "source": source, "cwd": str(root or self.base)}, self.store
        )["hookSpecificOutput"]["additionalContext"]

    def test_project_damage_is_local_to_reserved_sessions(self) -> None:
        self.initialize("Private linked objective")
        other = self.base / "unregistered"
        other.mkdir()
        standalone, new, manual, reserved = (
            canvas.derive_canvas_id(sid) for sid in ("plain", "fresh", "manual", "reserved")
        )
        self.store.initialize(standalone, goal="Separate work", project_cwd=str(other))
        self.store.projects.link(self.canvas_id, cwd=str(self.base), ref="sample")
        self.project_start("reserved")
        index = self.store.projects.path
        valid = index.read_bytes()
        index.write_bytes(b"{")
        cold = canvas.CanvasStore()
        rev = canvas.canvas_sha256(cold.read(standalone))
        child = cold.upsert_node(standalone, kind="plan", status_value="doing",
                                 summary="Prepare release", expected_sha256=rev)
        with self.assertRaises(canvas.CanvasError):
            cold.set_status(standalone, node_id=child["node_id"], status_value="planned",
                            expected_sha256=rev)
        cold.set_status(standalone, node_id=child["node_id"], status_value="planned",
                        expected_sha256=canvas.canvas_sha256(cold.read(standalone)))
        self.assertTrue(cold.reflect(
            canvas_id=standalone, signal="failure", attempts=1, cause="timeout", watermark="v1",
            record="Inspect the timeout", expected_sha256=canvas.canvas_sha256(cold.read(standalone))
        )["recorded"])
        self.assertTrue(cold.initialize(new, goal="New work", project_cwd=str(other))["created"])
        self.assertTrue(cold.continue_from(manual, predecessor_canvas_id=standalone,
                                          expected_sha256=canvas.canvas_sha256(cold.read(standalone)))["created"])
        self.assertEqual(cold.read(manual)["predecessor_canvas_id"], standalone)
        self.assertEqual(cold.brief(canvas.derive_canvas_id("empty"))["mode"], "absent")
        for action in (lambda: cold.initialize(reserved, goal="Do not replace"),
                       lambda: cold.continue_from(reserved, predecessor_canvas_id=standalone),
                       lambda: cold.add_node(reserved, kind="plan", status_value="planned", summary="No")):
            with self.assertRaises(canvas.CanvasError):
                action()
        self.assertIsNone(cold.read(reserved))
        self.assertEqual(index.read_bytes(), b"{")
        index.write_bytes(valid)
        self.assertEqual(cold.brief(reserved)["mode"], "preview")
        self.assertEqual(cold.projects.status(str(self.base))["links"][0]["head"], self.canvas_id)

    def test_project_invalid_reservation_cannot_be_used_or_clobbered(self) -> None:
        self.initialize("Do not copy")
        options = dict(cwd=str(self.base), ref="sample")
        self.store.projects.link(self.canvas_id, **options)
        target = canvas.derive_canvas_id("corrupt-reservation")
        self.project_start("corrupt-reservation")
        hold = self.store.projects._hold_path(target)
        original = hold.read_bytes()
        hold.write_bytes(b"foreign")
        for action in (lambda: self.store.brief(target),
                       lambda: self.store.initialize(target, goal="Do not start"),
                       lambda: self.store.projects.preview(target, str(self.base), refresh=True)):
            with self.assertRaises(canvas.CanvasError):
                action()
        self.assertEqual(hold.read_bytes(), b"foreign")
        self.assertIsNone(self.store.read(target))
        hold.write_bytes(original)
        self.assertEqual(self.store.brief(target)["mode"], "preview")
        self.assertTrue(self.store.projects.unlink(**options)["removed"])
        self.assertFalse(hold.exists())

    def test_project_failed_first_preview_checks_persistence_before_retiring_hold(self) -> None:
        self.initialize("Private work")
        self.store.projects.link(self.canvas_id, cwd=str(self.base), ref="sample")
        projects = self.store.projects
        prior = projects.path.read_bytes()
        with mock.patch.object(projects, "_save", side_effect=OSError("write rejected")):
            for i in range(3):
                self.assertIn("state=unavailable", self.project_start(f"failed-{i}"))
        self.assertEqual(projects.path.read_bytes(), prior)
        self.assertEqual(list(self.root.glob(".project-preview-*")), [])

        # Inconclusive readback must not be treated as proof of absence.
        read = projects._read_index
        uncertain = canvas.derive_canvas_id("unknown")
        with mock.patch.object(projects, "_save", side_effect=OSError("write outcome unknown")), \
                mock.patch.object(projects, "_read_index", side_effect=[read(), OSError("read denied")]):
            self.assertIn("state=unavailable", self.project_start("unknown"))
        self.assertEqual(projects._hold(uncertain), "revoked")
        self.assertEqual(self.store.brief(uncertain)["mode"], "absent")
        self.assertFalse(projects._hold_path(uncertain).exists())

        # A late error after atomic replacement has a different durable outcome.
        save = projects._save

        def late_error(state):
            save(state)
            raise OSError("synchronization interrupted after replacement")

        target = canvas.derive_canvas_id("uncertain")
        with mock.patch.object(projects, "_save", side_effect=late_error):
            self.assertIn("state=unavailable", self.project_start("uncertain"))
        self.assertEqual(projects._hold(target), "revoked")
        cold = canvas.CanvasStore()
        with self.assertRaises(canvas.CanvasError):
            cold.add_node(target, kind="plan", status_value="planned", summary="Denied")
        self.assertIsNone(cold.read(target))
        self.assertTrue(cold.projects.skip(target))
        self.assertFalse(projects._hold_path(target).exists())

    def test_project_refresh_publishes_authority_only_after_acknowledged_index_save(self) -> None:
        self.initialize("Original objective")
        projects = self.store.projects
        cwd = str(self.base)
        projects.link(self.canvas_id, cwd=cwd, ref="first")
        alternate = canvas.derive_canvas_id("other-objective")
        self.store.initialize(alternate, goal="Other work", project_cwd=cwd)
        (self.base / "README.md").write_text("<!-- context-canvas:second -->\n", encoding="utf-8")
        projects.link(alternate, cwd=cwd, ref="second", marker="README.md")
        original = projects._save
        reserve = projects._reserve

        for failure in ("before", "after", "grant-before", "grant-after"):
            for selected in (False, True):
                target = canvas.derive_canvas_id(f"{failure}-{selected}")
                if selected:
                    projects.preview(target, cwd, refresh=True, ref="first")

                def fail_index(state):
                    if failure == "before":
                        raise OSError("write rejected")
                    original(state)
                    if failure == "after":
                        raise OSError("index acknowledgement lost")

                def fail_grant(cid, value):
                    if value != "revoked" and failure == "grant-before":
                        raise OSError("grant rejected")
                    reserve(cid, value)
                    if value != "revoked" and failure == "grant-after":
                        raise OSError("grant acknowledgement lost")

                with mock.patch.object(projects, "_save", side_effect=fail_index), \
                        mock.patch.object(projects, "_reserve", side_effect=fail_grant):
                    with self.assertRaises(OSError):
                        projects.preview(target, cwd, refresh=True, ref="second")
                cold = canvas.CanvasStore()
                if selected and failure == "before":
                    self.assertEqual(cold.show(target)["canvas"]["canvas_id"], self.canvas_id)
                else:
                    if failure == "before":
                        self.assertEqual(cold.brief(target)["mode"], "absent")
                    else:
                        with self.assertRaises(canvas.CanvasError):
                            cold.brief(target)
                    with self.assertRaises(canvas.CanvasError):
                        cold.add_node(target, kind="plan", summary="Rejected", status_value="doing")
                self.assertIsNone(cold.read(target))
                self.assertEqual(cold.projects.preview(target, cwd, refresh=True, ref="second")[0], "preview")
                self.assertEqual(cold.show(target)["canvas"]["canvas_id"], alternate)
                self.assertTrue(cold.projects.skip(target))
        self.assertEqual({row["head"] for row in projects.status(cwd)["links"]},
                         {self.canvas_id, alternate})

    def test_project_new_grant_is_closed_when_failed_writer_releases_lock(self) -> None:
        self.initialize("Cannot be exposed")
        projects = self.store.projects
        projects.link(self.canvas_id, cwd=str(self.base), ref="first")
        lock, save = projects._locked, projects._save
        target = canvas.derive_canvas_id("interrupted")
        observed = []

        @contextlib.contextmanager
        def at_unlock(**options):
            try:
                with lock(**options) as state:
                    yield state
            except OSError:
                # The actual OS lock has dropped but the failing hook has not
                # returned. Other command processes can now race its cleanup.
                for command in (("brief",), ("add", "--kind", "plan", "--status", "doing",
                                             "--summary", "Cannot be adopted")):
                    result = subprocess.run(
                        [sys.executable, "-B", "-I", str(SCRIPT), *command, "--canvas-id", target],
                        capture_output=True, timeout=60, env=os.environ.copy(),
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    self.assertNotIn(b"Cannot be exposed", result.stdout + result.stderr)
                    observed.append(result.returncode != 0)
                raise

        def late(state):
            save(state)
            raise OSError("lost acknowledgment")

        with mock.patch.object(projects, "_locked", side_effect=at_unlock), \
                mock.patch.object(projects, "_save", side_effect=late):
            self.assertIn("state=unavailable", self.project_start("interrupted"))
        self.assertEqual(observed, [True, True])
        self.assertIsNone(self.store.read(target))
        self.assertEqual(projects.status(str(self.base))["links"][0]["head"], self.canvas_id)

    def test_project_refresh_same_parent_and_eviction_are_safe_on_late_failure(self) -> None:
        self.initialize("Shared objective")
        projects = self.store.projects
        cwd = str(self.base)
        (self.base / "README.md").write_text("<!-- context-canvas:second -->\n", encoding="utf-8")
        projects.link(self.canvas_id, cwd=cwd, ref="first")
        projects.link(self.canvas_id, cwd=cwd, ref="second", marker="README.md")
        save = projects._save
        target = canvas.derive_canvas_id("same-parent")
        projects.preview(target, cwd, refresh=True, ref="first")
        rev = self.store.brief(target)["rev"]

        def late(state):
            save(state)
            raise OSError("write acknowledgment lost")

        with mock.patch.object(projects, "_save", side_effect=late):
            with self.assertRaises(OSError):
                projects.preview(target, cwd, refresh=True, ref="second")
        cold = canvas.CanvasStore()
        with self.assertRaises(canvas.CanvasError):
            cold.upsert_node(target, kind="plan", summary="Wrong route",
                             status_value="doing", expected_sha256=rev)
        self.assertIsNone(cold.read(target))
        self.assertTrue(projects.skip(target))
        self.assertTrue(projects.unlink(cwd=cwd, ref="second")["removed"])
        with mock.patch.object(canvas, "MAX_PROJECT_PREVIEWS", 2):
            self.project_start("first")
            self.project_start("second")
            with mock.patch.object(projects, "_save", side_effect=late):
                self.assertIn("state=unavailable", self.project_start("third"))
                self.assertFalse(projects._hold_path(canvas.derive_canvas_id("first")).exists())
                self.assertEqual(self.store.brief(canvas.derive_canvas_id("first"))["mode"], "absent")
                self.assertEqual(self.store.brief(canvas.derive_canvas_id("second"))["mode"], "preview")
                for sid in ("fourth", "fifth"):
                    self.assertIn("state=unavailable", self.project_start(sid))
            self.assertEqual(len(json.loads(projects.path.read_text(encoding="utf-8"))["pending"]), 2)
            self.assertEqual(len(list(self.root.glob(".project-preview-*"))), 2)
            self.assertEqual(projects._hold(canvas.derive_canvas_id("fifth")), "revoked")

    def test_project_refresh_changed_root_revokes_before_index_write(self) -> None:
        self.initialize("Stay in scope")
        self.store.projects.link(self.canvas_id, cwd=str(self.base), ref="one")
        other = self.base / "other"
        other.mkdir()
        for error in ("read", "write"):
            self.project_start(error)
            target = canvas.derive_canvas_id(error)
            method = "_read_index" if error == "read" else "_save"
            with mock.patch.object(self.store.projects, method, side_effect=OSError("index denied")):
                with self.assertRaises(OSError):
                    self.store.projects.preview(target, str(other), refresh=True, ref="one")
            cold = canvas.CanvasStore()
            with self.assertRaises(canvas.CanvasError):
                cold.brief(target)
            with self.assertRaises(canvas.CanvasError):
                cold.add_node(target, kind="plan", status_value="doing", summary="Old root")
            self.assertIsNone(cold.read(target))

    def test_project_eviction_does_not_renew_selection_on_resume(self) -> None:
        self.initialize("Private linked objective")
        self.store.projects.link(self.canvas_id, cwd=str(self.base), ref="sample")
        other = self.base / "other"
        other.mkdir()
        with mock.patch.object(canvas, "MAX_PROJECT_PREVIEWS", 2):
            for reason in ("skip", "clear", "moved", "stale"):
                target = canvas.derive_canvas_id(reason)
                self.assertIn("Private linked objective", self.project_start(reason))
                if reason == "skip":
                    self.assertTrue(self.store.projects.skip(target))
                elif reason == "clear":
                    self.project_start(reason, source="clear")
                elif reason == "moved":
                    self.project_start(reason, root=other, source="resume")
                else:
                    self.store.add_node(self.canvas_id, kind="plan", status_value="planned", summary="Changed")
            self.project_start("filler")
            self.assertIn("Private linked objective", self.project_start("active"))
            for sid in ("skip", "clear", "moved", "stale", "never-started"):
                target = canvas.derive_canvas_id(sid)
                for source in ("resume", "compact"):
                    self.assertNotIn("Private linked objective", self.project_start(sid, source=source))
                self.assertEqual(self.store.brief(target)["mode"], "absent")
                with self.assertRaises(canvas.CanvasError):
                    self.store.add_node(target, kind="plan", status_value="planned", summary="Denied")
                self.assertIsNone(self.store.read(target))
            self.assertIn("Private linked objective", self.project_start("active", source="resume"))
            target = canvas.derive_canvas_id("stale")
            self.assertEqual(self.store.projects.preview(target, str(self.base), refresh=True)[0], "preview")
            self.assertIn("Changed", self.project_start("stale", source="compact"))
            self.assertLessEqual(len(list(self.root.glob(".project-preview-*"))), 2)

    def test_project_revocation_survives_unavailable_index(self) -> None:
        self.initialize("Private linked objective")
        self.store.projects.link(self.canvas_id, cwd=str(self.base), ref="sample")
        index = self.store.projects.path
        other = self.base / "other"
        other.mkdir()
        for sid in ("clear", "moved", "resumed-elsewhere", "skipped"):
            target = canvas.derive_canvas_id(sid)
            self.assertIn("Private linked objective", self.project_start(sid))
            valid = index.read_bytes()
            index.write_bytes(b"{")
            if sid == "clear":
                self.project_start(sid, source="clear")
            elif sid == "moved":
                canvas.user_prompt_submit_output({
                    "session_id": sid, "turn_id": "t", "cwd": str(other), "prompt": "ignored"
                }, self.store)
            elif sid == "resumed-elsewhere":
                self.project_start(sid, root=other, source="resume")
            else:
                with self.assertRaises(canvas.CanvasError):
                    self.store.projects.skip(target)
            self.assertEqual(index.read_bytes(), b"{")
            index.write_bytes(valid)
            cold = canvas.CanvasStore()
            try:
                self.assertEqual(cold.brief(target)["mode"], "absent")
            except canvas.CanvasError:
                pass  # An unavailable selection may also fail closed.
            with self.assertRaises(canvas.CanvasError):
                cold.add_node(target, kind="plan", status_value="planned", summary="Denied")
            self.assertIsNone(cold.read(target))
            self.assertNotIn("Private linked objective", self.project_start(sid, source="compact"))
            self.assertEqual(cold.projects.status(str(self.base))["links"][0]["head"], self.canvas_id)
            self.assertEqual(cold.projects.preview(target, str(self.base), refresh=True)[0], "preview")
            self.assertEqual(cold.brief(target)["mode"], "preview")

    def test_project_preview_first_edit_and_next_session(self) -> None:
        self.initialize("Reconcile a delayed callback")
        options = dict(cwd=str(self.base), ref="callback")
        self.store.add_node(self.canvas_id, kind="plan", status_value="doing", summary="Check ordering")
        original = self.store.read(self.canvas_id)
        self.assertNotIn("Check ordering", self.project_start("next"))
        self.assertTrue(self.store.projects.link(self.canvas_id, **options)["created"])
        self.assertFalse(self.store.projects.link(self.canvas_id, **options)["created"])
        marker = self.base / ".context-canvas"
        self.assertEqual(marker.read_text(encoding="utf-8"), "<!-- context-canvas:callback -->\n")
        target = canvas.derive_canvas_id("next")
        context = self.project_start("next")
        self.assertIn(target, context)
        self.assertNotIn(self.canvas_id, context)
        self.assertIn("Check ordering", context)
        self.assertLessEqual(len(context.encode()), canvas.MAX_ADDITIONAL_CONTEXT_BYTES)
        self.assertEqual(json.loads(context.split("\n")[1])["mode"], "preview")
        index = self.store.projects.path.read_bytes()
        self.assertNotIn(b"Check ordering", index)
        self.assertEqual(self.project_start("next", source="resume"), context)
        turn = canvas.user_prompt_submit_output(
            {"session_id": "next", "turn_id": "turn", "prompt": "ignored"}, self.store
        )["hookSpecificOutput"]["additionalContext"]
        self.assertIn("state=preview", turn)
        self.assertNotIn("Check ordering", turn)
        cold = canvas.CanvasStore()
        self.assertEqual(cold.brief(target)["mode"], "preview")
        self.assertEqual(cold.read_node(target, 2)["mode"], "preview")
        self.assertEqual(cold.show(target)["canvas"]["canvas_id"], self.canvas_id)
        self.assertEqual(cold.search("ordering", canvas_id=target)["hits"][0]["mode"], "preview")
        self.assertEqual(cold.projects.path.read_bytes(), index)
        self.assertIsNone(cold.read(target))
        self.assertFalse((self.root / target).exists())
        with self.assertRaises(canvas.CanvasError):
            cold.set_status(target, node_id="N999999", status_value="planned")
        self.assertFalse((self.root / target).exists())
        with self.assertRaises(canvas.CanvasError):
            cold.initialize(target, goal="Different task")
        cold.set_status(target, node_id="N000002", status_value="planned")
        child = cold.read(target)
        self.assertEqual(child["predecessor_canvas_sha256"], canvas.canvas_sha256(original))
        self.assertEqual(child["project_cwd"], str(self.base))
        self.assertEqual(self.store.read(self.canvas_id), original)
        self.assertEqual(cold.projects.status(str(self.base))["links"][0]["head"], target)
        self.assertEqual(child["nodes"][1]["status"], "planned")
        cold.add_node(target, kind="plan", status_value="doing", summary="New observation")
        self.assertIn("New observation", self.project_start("third"))
        self.assertNotIn("New observation", self.project_start("third", source="clear"))
        self.assertNotIn("New observation", self.project_start("third", source="resume"))
        self.assertTrue(cold.projects.unlink(**options)["removed"])
        self.assertTrue(marker.exists())
        self.assertNotIn("New observation", self.project_start("fourth"))

    def test_project_readme_opt_in_and_ambiguity_are_local(self) -> None:
        self.initialize("First objective")
        other = canvas.derive_canvas_id("second-stream")
        self.store.initialize(other, goal="Second objective", project_cwd=str(self.base))
        readme = self.base / "README.md"
        content = "Never inject this paragraph\n<!-- context-canvas:first -->\n"
        readme.write_text(content, encoding="utf-8")
        self.assertNotIn("First objective", self.project_start("unbound"))
        self.store.projects.link(self.canvas_id, cwd=str(self.base), ref="first", marker="README.md")
        self.assertEqual(readme.read_text(encoding="utf-8"), content)
        self.assertNotIn("Never inject", self.project_start("one"))
        clone = self.base / "other"
        clone.mkdir()
        (clone / "README.md").write_text(content, encoding="utf-8")
        self.assertNotIn("First objective", self.project_start("clone", root=clone))
        with self.assertRaises(canvas.CanvasError):
            self.store.projects.link(self.canvas_id, cwd=str(clone), ref="first", marker="README.md")
        for invalid in ("../README.md", "test.txt", "test:alternate.md", ".git"):
            with self.assertRaises(canvas.CanvasError):
                self.store.projects.link(other, cwd=str(self.base), ref="unsafe", marker=invalid)
        self.store.projects.link(other, cwd=str(self.base), ref="second")
        ambiguous = self.project_start("two")
        self.assertIn("project=ambiguous", ambiguous)
        self.assertNotIn("objective", ambiguous)
        current = canvas.derive_canvas_id("two")
        self.assertFalse(self.store.projects.pending(current))
        status, view = self.store.projects.preview(current, str(self.base), refresh=True, ref="second")
        self.assertEqual((status, view["canvas_id"]), ("preview", other))
        self.assertIn("Second objective", self.project_start("two", source="compact"))
        self.store.add_node(current, kind="plan", status_value="doing", summary="Selected work")
        self.assertEqual(self.store.read(current)["predecessor_canvas_id"], other)
        self.assertEqual(readme.read_text(encoding="utf-8"), content)
        with self.assertRaisesRegex(canvas.CanvasError, "selection changed"):
            self.store.brief(canvas.derive_canvas_id("one"))

    def test_project_stale_revision_needs_an_explicit_new_preview(self) -> None:
        self.initialize("A branch")
        self.store.projects.link(self.canvas_id, cwd=str(self.base), ref="work")
        winner, contender = (canvas.derive_canvas_id(sid) for sid in ("winner", "contender"))
        for name in ("winner", "contender"):
            self.assertIn("A branch", self.project_start(name))
        self.store.add_node(self.canvas_id, kind="question", status_value="active", summary="Changed")
        with self.assertRaisesRegex(canvas.CanvasError, "revision changed"):
            self.store.add_node(winner, kind="plan", status_value="planned", summary="Stale write")
        self.assertIsNone(self.store.read(winner))
        self.assertIn("project=stale", self.project_start("winner", source="compact"))
        self.store.projects.preview(winner, str(self.base), refresh=True)
        self.store.add_node(winner, kind="plan", status_value="planned", summary="Legitimate edit")
        with self.assertRaisesRegex(canvas.CanvasError, "head or selection changed"):
            self.store.add_node(contender, kind="plan", status_value="planned", summary="Stale write")
        self.assertIsNone(self.store.read(contender))
        self.store.projects.preview(contender, str(self.base), refresh=True)
        self.assertIn("Legitimate edit", str(self.store.brief(contender)))
        self.assertTrue(self.store.projects.skip(contender))
        self.assertEqual(self.store.brief(contender)["mode"], "absent")
        self.store.initialize(contender, goal="Detached")
        self.assertEqual(self.store.projects.status(str(self.base))["links"][0]["head"], winner)

    def test_project_missing_marker_closed_map_and_substitution_do_not_inject(self) -> None:
        self.initialize("Private context")
        self.store.projects.link(self.canvas_id, cwd=str(self.base), ref="sample")
        target = canvas.derive_canvas_id("marked")
        self.project_start("marked")
        marker = self.base / ".context-canvas"
        data = marker.read_bytes()
        marker.write_bytes(data + data)
        self.assertNotIn("Private context", self.project_start("duplicate"))
        with self.assertRaises(canvas.CanvasError):
            self.store.add_node(target, kind="plan", status_value="doing", summary="Should fail")
        self.assertIsNone(self.store.read(target))
        marker.write_bytes(b"\\xff" * canvas.MAX_MARKER_BYTES)
        self.assertNotIn("Private context", self.project_start("oversize"))
        marker.write_bytes(data)
        os.link(marker, self.base / "alias")
        self.assertNotIn("Private context", self.project_start("aliased"))
        (self.base / "alias").unlink()
        marker.rename(self.base / "moved")
        self.assertNotIn("Private context", self.project_start("missing"))
        (self.base / "moved").rename(marker)
        self.store.set_status(
            self.canvas_id, node_id="N000001", status_value="done",
            evidence_refs=[{"pointer": "done", "sha256": "3" * 64}],
        )
        self.assertNotIn("Private context", self.project_start("closed"))
        self.assertFalse(self.store.projects.status(str(self.base))["automatic"])


    def test_project_recovery_preserves_exact_first_edit_across_interruption(self) -> None:
        self.initialize("Recover a project head")
        self.store.projects.link(self.canvas_id, cwd=str(self.base), ref="sample")
        target = canvas.derive_canvas_id("recover")
        self.project_start("recover")
        original = self.store.projects._save

        def interrupt_head_write(state):
            if state["commit"] is None:
                raise OSError("simulated interruption after map commit")
            original(state)

        with mock.patch.object(self.store.projects, "_save", side_effect=interrupt_head_write):
            with self.assertRaisesRegex(canvas.CanvasError, "do not repeat"):
                self.store.add_node(target, kind="plan", status_value="doing", summary="Exactly once")
        cold = canvas.CanvasStore()
        index = cold.projects.path
        journal = index.read_bytes()
        index.write_bytes(b"{")
        saved = cold.read(target)
        with self.assertRaises(canvas.CanvasError):
            cold.add_node(target, kind="plan", status_value="doing", summary="Bypass recovery")
        self.assertEqual(cold.read(target), saved)
        independent = canvas.derive_canvas_id("new-independent")
        self.assertTrue(cold.initialize(independent, goal="Unaffected")["created"])
        self.assertEqual(index.read_bytes(), b"{")
        index.write_bytes(journal)
        self.assertEqual(cold.projects.status(str(self.base))["links"][0]["head"], target)
        self.assertEqual(len(cold.read(target)["nodes"]), 2)
        self.assertFalse(cold.projects.pending(target))
        self.assertIn("Exactly once", self.project_start("after"))
        after = canvas.derive_canvas_id("after")
        with mock.patch.object(canvas, "_atomic_write_json", side_effect=OSError("map unavailable")):
            with self.assertRaises(OSError):
                self.store.add_node(after, kind="plan", status_value="doing", summary="Not committed")
        self.assertIsNone(cold.read(after))
        self.assertEqual(cold.projects.status(str(self.base))["links"][0]["head"], target)
        self.assertEqual(cold.brief(after)["mode"], "preview")
        self.assertNotIn("Not committed", str(cold.brief(after)))

    def test_project_first_reflection_and_bounded_receipts(self) -> None:
        self.initialize("Follow unresolved questions")
        self.store.projects.link(self.canvas_id, cwd=str(self.base), ref="follow", carry="open")
        with mock.patch.object(canvas, "MAX_PROJECT_PREVIEWS", 2):
            for sid in ("ticket-1", "ticket-2", "ticket-3"):
                self.project_start(sid)
        self.assertFalse(self.store.projects.pending(canvas.derive_canvas_id("ticket-1")))
        target = canvas.derive_canvas_id("ticket-3")
        view = self.store.brief(target)
        args = dict(signal="failure", attempts=1, cause="same-cause", watermark="v2", canvas_id=target)
        self.assertFalse(self.store.reflect(**args)["recorded"])
        self.assertIsNone(self.store.read(target))
        saved = self.store.reflect(**args, record="Inspect one trace", expected_sha256=view["rev"])
        self.assertTrue(saved["recorded"])
        self.assertEqual(self.store.read(target)["predecessor_canvas_id"], self.canvas_id)
        self.assertIn("Inspect one trace", self.project_start("ticket-4"))
        next_args = {**args, "canvas_id": canvas.derive_canvas_id("ticket-4")}
        self.assertEqual(self.store.reflect(**next_args)["mode"], "seen")
        self.assertIsNone(self.store.read(next_args["canvas_id"]))

    def test_project_concurrent_processes_do_not_fork_the_head(self) -> None:
        self.initialize("Serialize competing successors")
        self.store.projects.link(self.canvas_id, cwd=str(self.base), ref="race")
        names = ("first-worker", "second-worker")
        for name in names:
            self.project_start(name)
        contenders = [canvas.derive_canvas_id(name) for name in names]
        processes = [
            subprocess.Popen(
                [sys.executable, "-B", "-I", str(SCRIPT), "add", "--canvas-id", cid,
                 "--kind", "plan", "--status", "doing", "--summary", name],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=os.environ.copy(),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
            )
            for cid, name in zip(contenders, names)
        ]
        outputs = [proc.communicate(timeout=60) for proc in processes]
        self.assertEqual(sorted(proc.returncode for proc in processes), [0, 2], outputs)
        winner = next(i for i, proc in enumerate(processes) if proc.returncode == 0)
        self.assertIn(b"head or selection changed", outputs[1 - winner][1])
        self.assertEqual(self.store.projects.status(str(self.base))["links"][0]["head"], contenders[winner])
        self.assertIsNone(self.store.read(contenders[1 - winner]))
        self.assertEqual(self.store.read(contenders[winner])["nodes"][-1]["summary"], names[winner])
        self.assertEqual(len(self.store.read(self.canvas_id)["nodes"]), 1)


    def test_project_cli_hook_and_mcp_across_processes_and_roots(self) -> None:
        def run(*args, stdin="", script=SCRIPT):
            process = subprocess.run(
                [sys.executable, "-B", "-I", str(script), *args], input=stdin.encode(),
                capture_output=True, timeout=60, env=os.environ.copy(),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.assertEqual(process.returncode, 0, process.stderr)
            return process.stdout.decode("utf-8")

        def startup(session, directory):
            request = {"session_id": session, "source": "startup", "cwd": str(directory)}
            result = json.loads(run("hook-session-start", stdin=json.dumps(request)))
            context = result["hookSpecificOutput"]["additionalContext"]
            self.assertNotIn("PRIVATE_MARKER_BODY", context)
            return context

        def mcp(tool, *, rejected=False, **arguments):
            requests = [
                {"id": 1, "method": "initialize", "params": {
                    "protocolVersion": "2025-06-18", "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"}}},
                {"method": "notifications/initialized"},
                {"id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}},
            ]
            response = run(script=MCP_SCRIPT, stdin="".join(
                json.dumps({"jsonrpc": "2.0", **item}) + "\n" for item in requests
            ))
            result = json.loads(response.splitlines()[-1])["result"]
            if rejected:
                self.assertTrue(result["isError"], result)
                return None
            self.assertFalse(result["isError"], result)
            return result["structuredContent"]

        first, second = self.base / "first", self.base / "second"
        first.mkdir()
        second.mkdir()
        marker = second / "README.md"
        public_text = "PRIVATE_MARKER_BODY\n<!-- context-canvas:queue -->\n"
        marker.write_text(public_text, encoding="utf-8")
        run("init", "--canvas-id", self.canvas_id, "--goal", "Investigate queue ordering")
        seed = self.store.read(self.canvas_id)
        self.assertFalse(seed["project_cwd"])
        rev = canvas.canvas_sha256(seed)
        self.assertNotIn("queue ordering", startup("no-opt-in", second))
        for directory, extra in ((first, []), (second, ["--marker", "README.md"])):
            run("project-link", "--cwd", str(directory), "--ref", "queue", "--carry", "open",
                "--canvas-id", self.canvas_id, "--expected-sha256", rev, *extra)
        context = startup("next-session", first)
        target = canvas.derive_canvas_id("next-session")
        self.assertIn(target, context)
        self.assertEqual(json.loads(context.split("\n")[1])["rev"], rev)
        self.assertEqual(mcp("canvas_brief", canvas_id=target)["mode"], "preview")
        self.assertFalse((self.root / target).exists())
        result = mcp("canvas_upsert_node", canvas_id=target, kind="plan", status="doing",
                     summary="First project only", expected_sha256=rev)
        self.assertTrue(result["created"])
        self.assertEqual(self.store.read(target)["predecessor_canvas_sha256"], rev)
        self.assertIn("First project only", startup("third-session", first))
        other = startup("other-session", second)
        self.assertIn("queue ordering", other)
        self.assertNotIn("First project only", other)
        self.assertEqual(marker.read_text(encoding="utf-8"), public_text)
        self.assertEqual(self.store.read(self.canvas_id), seed)
        third = canvas.derive_canvas_id("third-session")
        preview = mcp("canvas_brief", canvas_id=third)
        self.assertEqual(preview["mode"], "preview")
        before = self.store.read(target)
        self.assertTrue(json.loads(run("project-unlink", "--cwd", str(first),
                                       "--ref", "queue"))["removed"])
        self.assertNotIn("queue ordering", startup("no-longer-linked", first))
        self.assertEqual(mcp("canvas_brief", canvas_id=third)["mode"], "absent")
        mcp("canvas_upsert_node", canvas_id=third, kind="plan", status="doing",
            summary="Revoked", expected_sha256=preview["rev"], rejected=True)
        self.assertIsNone(self.store.read(third))
        self.assertEqual(self.store.read(self.canvas_id), seed)
        self.assertEqual(self.store.read(target), before)
        self.assertEqual(mcp("canvas_brief", canvas_id=canvas.derive_canvas_id("other-session"))["rev"], rev)

    def test_project_scope_change_and_corrupt_index_cannot_leak_a_preview(self) -> None:
        self.initialize("Material for this exact directory")
        self.store.projects.link(self.canvas_id, cwd=str(self.base), ref="scope")
        other = self.base / "nested"
        other.mkdir()
        for session, cwd in (("moved", str(other)), ("invalid", "relative")):
            self.assertIn("Material for", self.project_start(session))
            target = canvas.derive_canvas_id(session)
            context = canvas.user_prompt_submit_output({
                "session_id": session, "turn_id": "t", "cwd": cwd, "prompt": "ignored"
            }, self.store)["hookSpecificOutput"]["additionalContext"]
            self.assertNotIn("Material for", context)
            self.assertNotIn("state=preview", context)
            self.assertFalse(self.store.projects.pending(target))
            self.assertFalse(self.store.show(target)["ok"])
            with self.assertRaises(canvas.CanvasError):
                self.store.set_status(target, node_id="N000001", status_value="active")
            self.assertIsNone(self.store.read(target))
        self.store.projects.path.write_text("[" * 2000 + "]" * 2000, encoding="utf-8")
        self.assertNotIn("Material for", self.project_start("corrupt-index"))
        self.assertEqual(self.store.show(self.canvas_id)["canvas"]["nodes"][0]["summary"],
                         "Material for this exact directory")

    def test_project_open_keeps_the_first_edits_targets_and_checks_revision(self) -> None:
        self.initialize("Restore only the relevant branch")
        for name in ("needed", "unrelated", "latest"):
            self.store.add_node(self.canvas_id, kind="plan", status_value="done", summary=name)
        original = self.store.read(self.canvas_id)
        rev = canvas.canvas_sha256(original)
        self.store.projects.link(self.canvas_id, cwd=str(self.base), ref="target", carry="open")
        target = canvas.derive_canvas_id("select")
        self.project_start("select")
        with self.assertRaisesRegex(canvas.CanvasError, "revision changed"):
            self.store.set_status(target, node_id="N000002", status_value="doing",
                                  expected_sha256="0" * 64)
        self.assertIsNone(self.store.read(target))
        self.store.set_status(target, node_id="N000002", status_value="doing", expected_sha256=rev)
        successor = self.store.read(target)
        self.assertEqual([n["id"] for n in successor["nodes"]], ["N000001", "N000002", "N000004"])
        self.assertEqual(successor["nodes"][1]["status"], "doing")
        with self.assertRaisesRegex(canvas.CanvasError, "revision changed"):
            self.store.upsert_node(target, kind="plan", status_value="doing", summary="Late writer",
                                   expected_sha256=rev)
        self.assertEqual(self.store.read(target), successor)
        self.assertEqual(self.store.read(self.canvas_id), original)

    def test_resume_hook_does_not_mutate_checkpoint_tree(self) -> None:
        self.initialize()
        self.store.add_node(
            self.canvas_id,
            kind="blocker",
            status_value="active",
            summary="Read-only hook proof",
        )

        def snapshot() -> dict[str, tuple[int, int, bytes]]:
            result: dict[str, tuple[int, int, bytes]] = {}
            for path in sorted(self.root.rglob("*")):
                if path.is_file():
                    metadata = path.stat()
                    result[str(path.relative_to(self.root))] = (
                        metadata.st_size,
                        metadata.st_mtime_ns,
                        path.read_bytes(),
                    )
            return result

        before = snapshot()
        output = canvas.session_start_output(
            {"session_id": self.session_id, "source": "resume"},
            self.store,
        )
        self.assertIn("Read-only hook proof", output["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(snapshot(), before)

    def test_startup_and_missing_resume_do_not_create_data(self) -> None:
        startup = canvas.session_start_output(
            {"session_id": self.session_id, "source": "startup"},
            self.store,
        )
        self.assertIn(self.canvas_id, startup["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("systemMessage", startup)
        self.assertFalse(self.root.exists())

        with mock.patch.dict(os.environ, {canvas.HOOK_DIAGNOSTIC_ENV: "1"}, clear=False):
            diagnostic = canvas.session_start_output(
                {"session_id": self.session_id, "source": "startup"},
                self.store,
            )
        self.assertEqual(
            diagnostic["systemMessage"],
            f"Context Canvas diagnostic: source=startup canvas_id={self.canvas_id}",
        )
        self.assertFalse(self.root.exists())

        resume = canvas.session_start_output(
            {"session_id": self.session_id, "source": "compact"},
            self.store,
        )
        self.assertIn("state=absent", resume["hookSpecificOutput"]["additionalContext"])
        self.assertIn("does not block", resume["hookSpecificOutput"]["additionalContext"])
        self.assertFalse(self.root.exists())

    def test_proactive_guidance_is_conditional_and_does_not_mutate_or_interpret_prompts(self) -> None:
        def instruction(source):
            return canvas.session_start_output(
                {"session_id": self.session_id, "source": source}, self.store
            )["hookSpecificOutput"]["additionalContext"]

        def turn(prompt):
            return canvas.user_prompt_submit_output(
                {"session_id": self.session_id, "turn_id": "t", "prompt": prompt}, self.store
            )["hookSpecificOutput"]["additionalContext"]

        for source in ("startup", "compact", "resume"):
            self.assertIn("canvas_open(goal)", instruction(source))
            self.assertIn("canvas_start proactively without asking", instruction(source))
            self.assertIn("Skip routine work", instruction(source))
        self.assertNotIn("canvas_start", instruction("clear"))
        hint = turn("A quick question")
        self.assertIn("canvas_open(goal)", hint)
        self.assertIn("canvas_start without asking if", hint)
        self.assertEqual(hint, turn("Implement and verify several dependent changes"))
        self.assertLess(len(hint.encode()), 256)
        self.assertFalse(self.root.exists())
        self.initialize("Check handoff and pending verification")
        self.assertNotIn("canvas_start", turn("Continue"))
        self.assertNotIn("canvas_start", instruction("resume"))
        self.store.projects.link(self.canvas_id, cwd=str(self.base), ref="agent")
        preview = self.project_start("agent-preview")
        self.assertIn("without canvas_start", preview)
        self.assertNotIn("canvas_start proactively", preview)
        self.assertIsNone(self.store.read(canvas.derive_canvas_id("agent-preview")))

    def test_user_prompt_hook_recovers_identity_without_session_start(self) -> None:
        output = canvas.user_prompt_submit_output(
            {
                "session_id": self.session_id,
                "turn_id": "turn-recovery",
                "hook_event_name": "UserPromptSubmit",
                "prompt": "Continue the current task",
            },
            self.store,
        )

        self.assertEqual(
            output["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit"
        )
        context = output["hookSpecificOutput"]["additionalContext"]
        self.assertIn(self.canvas_id, context)
        self.assertIn("turn binding", context.lower())
        self.assertFalse(self.root.exists(), "identity recovery must remain read-only")

    def test_missing_canvas_binding_is_optional_and_non_governing(self) -> None:
        output = canvas.user_prompt_submit_output(
            {
                "session_id": self.session_id,
                "turn_id": "turn-optional-binding",
                "hook_event_name": "UserPromptSubmit",
                "prompt": "Continue without a Canvas",
            },
            self.store,
        )

        context = output["hookSpecificOutput"]["additionalContext"]
        self.assertIn("state=absent", context)
        self.assertIn("does not block", context)
        self.assertNotIn("do not create one automatically", context)
        self.assertNotIn("WAL", context)
        self.assertNotIn("blocker", context.lower())
        self.assertFalse(self.root.exists(), "optional binding must remain read-only")

    def test_explicit_reference_round_trip_search_and_delete(self) -> None:
        references = canvas.ReferenceStore(root=self.root)
        secret = "REF_" + "TOKEN_123456789"
        original = ("探索摘要\n" * 128) + "authorization=Bearer " + secret + "\nNEEDLE"
        created_at = datetime(2026, 8, 18, tzinfo=timezone.utc)

        stored = references.put(
            self.canvas_id,
            summary="Large exploration result",
            content=original,
            source="mcp__example__research",
            now=created_at,
        )

        self.assertTrue(stored["created"])
        self.assertGreater(stored["redaction_count"], 0)
        first = references.read(
            self.canvas_id,
            stored["reference_id"],
            offset=0,
            max_bytes=257,
        )
        chunks = [first["chunk"]]
        cursor = first["next_offset"]
        while cursor is not None:
            part = references.read(
                self.canvas_id,
                stored["reference_id"],
                offset=cursor,
                max_bytes=257,
            )
            chunks.append(part["chunk"])
            cursor = part["next_offset"]
        reconstructed = "".join(chunks)
        self.assertNotIn(secret, reconstructed)
        self.assertIn("[REDACTED]", reconstructed)
        self.assertIn("NEEDLE", reconstructed)
        self.assertEqual(
            hashlib.sha256(reconstructed.encode("utf-8")).hexdigest(),
            stored["content_sha256"],
        )
        duplicate = references.put(
            self.canvas_id,
            summary="Large exploration result",
            content=original,
            source="mcp__example__research",
            now=created_at + timedelta(hours=1),
        )
        self.assertFalse(duplicate["created"])
        self.assertEqual(duplicate["created_at"], stored["created_at"])
        with self.assertRaisesRegex(canvas.CanvasError, "too small"):
            references.read(
                self.canvas_id,
                stored["reference_id"],
                offset=0,
                max_bytes=1,
            )

        search = references.search(self.canvas_id, "needle")
        self.assertEqual(search["hits"][0]["reference_id"], stored["reference_id"])
        self.assertIn("NEEDLE", search["hits"][0]["preview"])
        self.assertEqual(search["skipped_count"], 0)

        deleted = references.delete(self.canvas_id, stored["reference_id"])
        self.assertTrue(deleted["deleted"])
        self.assertFalse(references.delete(self.canvas_id, stored["reference_id"])["deleted"])
        with self.assertRaisesRegex(canvas.CanvasError, "not found"):
            references.read(self.canvas_id, stored["reference_id"])

    def test_reference_put_recovers_verified_body_only_interruption(self) -> None:
        references = canvas.ReferenceStore(root=self.root)
        original_write_json = canvas._atomic_write_json

        def interrupt_manifest(path: Path, payload: object, *, maximum_bytes: int) -> None:
            if path.name.startswith("ref-") and path.suffix == ".json":
                raise KeyboardInterrupt("simulated stop after body commit")
            original_write_json(path, payload, maximum_bytes=maximum_bytes)

        with mock.patch.object(canvas, "_atomic_write_json", side_effect=interrupt_manifest):
            with self.assertRaisesRegex(KeyboardInterrupt, "simulated stop"):
                references.put(
                    self.canvas_id,
                    summary="Interrupted reference",
                    content="recoverable body NEEDLE",
                    source="test:interrupted-put",
                )

        search_before_retry = references.search(self.canvas_id, "needle")
        self.assertEqual(search_before_retry["hits"], [])
        self.assertEqual(search_before_retry["skipped_count"], 1)
        self.assertEqual(search_before_retry["skipped"][0]["reason"], "incomplete_pair")

        recovered = references.put(
            self.canvas_id,
            summary="Interrupted reference",
            content="recoverable body NEEDLE",
            source="test:interrupted-put",
        )
        self.assertTrue(recovered["created"])
        self.assertEqual(
            references.read(self.canvas_id, recovered["reference_id"])["chunk"],
            "recoverable body NEEDLE",
        )
        self.assertEqual(references.search(self.canvas_id, "needle")["skipped_count"], 0)

        with references._locked(create=False) as reference_root:
            assert reference_root is not None
            manifest_path = references._entry_path(
                reference_root,
                self.canvas_id,
                recovered["reference_id"],
                create=False,
            )
            body_path = references._content_path(
                reference_root,
                self.canvas_id,
                recovered["reference_id"],
                create=False,
            )
            assert manifest_path is not None and body_path is not None
            manifest_path.unlink()
            body_path.write_bytes(canvas.gzip.compress(b"foreign body", mtime=0))
            unproven_bytes = body_path.read_bytes()
        with self.assertRaisesRegex(
            canvas.CorruptCanvasError, "does not match the deterministic retry"
        ):
            references.put(
                self.canvas_id,
                summary="Interrupted reference",
                content="recoverable body NEEDLE",
                source="test:interrupted-put",
            )
        self.assertEqual(body_path.read_bytes(), unproven_bytes)
        self.assertEqual(references.search(self.canvas_id, "needle")["skipped_count"], 1)

    def test_reference_search_returns_digest_bound_unicode_byte_ranges(self) -> None:
        references = canvas.ReferenceStore(root=self.root)
        fixtures = (
            ("ASCII", "before ASCII-Needle after", "ascii-needle", "ASCII-Needle"),
            ("CJK", "before 漢字 after", "漢字", "漢字"),
            ("emoji", "before 🙂 after", "🙂", "🙂"),
            ("combining", "before E\u0301 after", "e\u0301", "E\u0301"),
            ("casefold expansion", "before Straße after", "STRASSE", "Straße"),
            ("partial casefold expansion", "before ß after", "s", "ß"),
        )

        for index, (label, content, query, matched_text) in enumerate(fixtures):
            with self.subTest(label=label):
                stored = references.put(
                    self.canvas_id,
                    summary=f"Byte range fixture {index}",
                    content=content,
                    source=f"fixture:{index}",
                )
                search = references.search(self.canvas_id, query)
                hit = next(
                    item
                    for item in search["hits"]
                    if item["reference_id"] == stored["reference_id"]
                )
                hint = hit["read_hint"]
                raw = content.encode("utf-8")
                expected = matched_text.encode("utf-8")
                expected_start = raw.index(expected)
                expected_end = expected_start + len(expected)

                self.assertEqual(
                    hint["schema"],
                    "context-canvas-codex.reference-match-range.v1",
                )
                self.assertEqual(hint["basis"], "unicode_casefold_v1")
                self.assertTrue(hint["unicode_version"])
                self.assertEqual(hint["match_start_byte"], expected_start)
                self.assertEqual(hint["match_end_byte"], expected_end)
                self.assertEqual(raw[expected_start:expected_end], expected)
                self.assertLessEqual(hint["suggested_offset"], expected_start)
                self.assertGreaterEqual(
                    hint["suggested_offset"] + hint["suggested_max_bytes"],
                    expected_end,
                )
                self.assertLessEqual(
                    hint["suggested_max_bytes"], canvas.MAX_REFERENCE_READ_BYTES
                )
                self.assertEqual(
                    hint["source"],
                    {
                        "schema": (
                            "context-canvas-codex.reference-source-receipt.v1"
                        ),
                        "canvas_id": self.canvas_id,
                        "reference_id": stored["reference_id"],
                        "content_sha256": stored["content_sha256"],
                        "total_bytes": len(raw),
                    },
                )

                reread = references.read(
                    self.canvas_id,
                    stored["reference_id"],
                    offset=hint["suggested_offset"],
                    max_bytes=hint["suggested_max_bytes"],
                )
                reread_raw = reread["chunk"].encode("utf-8")
                relative_start = expected_start - hint["suggested_offset"]
                relative_end = expected_end - hint["suggested_offset"]
                self.assertEqual(reread_raw[relative_start:relative_end], expected)

        self.assertEqual(
            references.search(self.canvas_id, "é")["hits"],
            [],
            "search must not silently add Unicode normalization",
        )

    def test_reference_summary_hit_does_not_read_body_for_range_receipt(self) -> None:
        references = canvas.ReferenceStore(root=self.root)
        stored = references.put(
            self.canvas_id,
            summary="Unique summary-only token",
            content="This body must not be read for a summary-only hit.",
        )

        with mock.patch.object(
            references,
            "_read_content_unlocked",
            side_effect=AssertionError("summary-only search read the body"),
        ):
            search = references.search(self.canvas_id, "summary-only")

        self.assertEqual(search["hits"][0]["reference_id"], stored["reference_id"])
        self.assertEqual(search["hits"][0]["match_scope"], "summary")
        self.assertIsNone(search["hits"][0]["read_hint"])

    def test_reference_search_range_respects_canvas_and_scan_budget(self) -> None:
        references = canvas.ReferenceStore(root=self.root)
        other_canvas_id = canvas.derive_canvas_id("other-reference-canvas")
        stored = references.put(
            other_canvas_id,
            summary="Isolated range fixture",
            content="body-only-range-token",
        )

        self.assertEqual(
            references.search(self.canvas_id, "body-only-range-token")["hits"],
            [],
        )
        with self.assertRaisesRegex(canvas.CanvasError, "not found"):
            references.preview(
                self.canvas_id,
                stored["reference_id"],
                lens="log-v1",
            )
        with mock.patch.object(
            canvas,
            "MAX_REFERENCE_SEARCH_SCAN_BYTES",
            stored["byte_length"] - 1,
        ):
            limited = references.search(other_canvas_id, "body-only-range-token")

        self.assertEqual(limited["hits"], [])
        self.assertEqual(
            limited["skipped"],
            [{"reference_id": stored["reference_id"], "reason": "scan_limit"}],
        )

    def test_reference_log_preview_is_exact_deterministic_and_ephemeral(self) -> None:
        references = canvas.ReferenceStore(root=self.root)
        content = (
            "BOOT sequence\r\n"
            + "ordinary noise line\n" * 180
            + "query context before\r\n"
            + "Exact Probe reached 🙂\r\n"
            + "\x1b[31mERROR\x1b[0m worker failed\r\n"
            + '  File "worker.py", line 7, in run\r\n'
            + "    raise RuntimeError('boom')\r\n"
            + "WARNING retry is disabled\n"
            + "ordinary tail noise\r\n" * 120
            + "SHUTDOWN complete\n"
        )
        stored = references.put(
            self.canvas_id,
            summary="Deterministic log lens fixture",
            content=content,
        )
        raw = content.encode("utf-8")

        def data_tree() -> list[tuple[str, str]]:
            return [
                (
                    path.relative_to(self.root).as_posix(),
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                )
                for path in sorted(self.root.rglob("*"))
                if path.is_file()
            ]

        before = data_tree()
        first = references.preview(
            self.canvas_id,
            stored["reference_id"],
            lens="log-v1",
            query="Exact Probe",
            max_output_bytes=4096,
        )
        second = references.preview(
            self.canvas_id,
            stored["reference_id"],
            lens="log-v1",
            query="Exact Probe",
            max_output_bytes=4096,
        )

        self.assertEqual(first, second)
        self.assertEqual(before, data_tree(), "preview must not persist derived state")
        self.assertEqual(first["status"], "preview")
        self.assertEqual(first["lens"], {"name": "log", "version": 1})
        self.assertEqual(
            first["source"]["content_sha256"], stored["content_sha256"]
        )
        self.assertLessEqual(len(first["segments"]), 24)
        self.assertNotIn("preview", first, "segments are the only preview payload")
        self.assertEqual(
            first["serialized_bytes"], len(canvas._canonical_snapshot_bytes(first))
        )
        self.assertLessEqual(first["serialized_bytes"], 4096)
        self.assertLess(
            first["serialized_bytes"], first["ordinary_chunk_serialized_bytes"]
        )
        ordinary_same_budget = references.read(
            self.canvas_id,
            stored["reference_id"],
            max_bytes=4096,
        )
        self.assertEqual(
            first["ordinary_chunk_serialized_bytes"],
            len(canvas._canonical_snapshot_bytes(ordinary_same_budget)),
        )

        reason_set: set[str] = set()
        selected_bytes = 0
        coverage: list[tuple[int, int]] = []
        previous_end = 0
        for segment in first["segments"]:
            self.assertGreaterEqual(segment["start_byte"], previous_end)
            self.assertGreater(segment["end_byte"], segment["start_byte"])
            exact = raw[segment["start_byte"] : segment["end_byte"]]
            self.assertEqual(segment["text"].encode("utf-8"), exact)
            previous_end = segment["end_byte"]
            selected_bytes += len(exact)
            reason_set.update(segment["reasons"])
            coverage.append((segment["start_byte"], segment["end_byte"]))
        coverage.extend(
            (item["start_byte"], item["end_byte"])
            for item in first["omitted_ranges"]
        )
        cursor = 0
        for start, end in sorted(coverage):
            self.assertEqual(start, cursor)
            self.assertGreater(end, start)
            cursor = end
        self.assertEqual(cursor, len(raw))
        self.assertEqual(first["selected_bytes"], selected_bytes)
        self.assertEqual(first["omitted_bytes"], len(raw) - selected_bytes)
        self.assertTrue(
            {"query", "error", "stack", "warning", "first", "last"}
            <= reason_set
        )

        ordinary = references.read(self.canvas_id, stored["reference_id"])
        self.assertIn("BOOT sequence", ordinary["chunk"])

    def test_reference_search_results_preview_supports_windows_and_diversity(self) -> None:
        references = canvas.ReferenceStore(root=self.root)
        content = (
            "C:\\src\\a.py:10:5:A-FIRST target "
            + "a" * 120
            + "\r\n"
            + "C:\\src\\a.py:11:A-SECOND target "
            + "x" * 1_500
            + "\n"
            + "/src/b.py:3:B-FIRST TARGET "
            + "b" * 120
            + "\n"
            + "not a parseable result: target\n"
        )
        stored = references.put(
            self.canvas_id,
            summary="Search result diversity fixture",
            content=content,
        )

        result = references.preview(
            self.canvas_id,
            stored["reference_id"],
            lens="search-results-v1",
            query="target",
            max_output_bytes=1500,
        )

        self.assertEqual(result["status"], "preview")
        self.assertEqual(result["lens"], {"name": "search-results", "version": 1})
        selected = "".join(segment["text"] for segment in result["segments"])
        self.assertIn("C:\\src\\a.py:10:5:A-FIRST target", selected)
        self.assertIn("/src/b.py:3:B-FIRST TARGET", selected)
        self.assertNotIn("A-SECOND", selected)
        self.assertLessEqual(result["serialized_bytes"], 1500)
        self.assertTrue(
            all("query" in segment["reasons"] for segment in result["segments"])
        )

    def test_reference_preview_returns_bounded_statuses_and_validates_inputs(self) -> None:
        references = canvas.ReferenceStore(root=self.root)
        small = references.put(
            self.canvas_id,
            summary="Small preview fixture",
            content="ERROR already fits",
        )
        self.assertEqual(
            references.preview(
                self.canvas_id,
                small["reference_id"],
                lens="log-v1",
            )["status"],
            "not_needed",
        )

        unstructured = references.put(
            self.canvas_id,
            summary="Unstructured preview fixture",
            content="plain body with no recognized signal " * 80,
        )
        self.assertEqual(
            references.preview(
                self.canvas_id,
                unstructured["reference_id"],
                lens="log-v1",
                max_output_bytes=1024,
            )["status"],
            "no_signal",
        )
        self.assertEqual(
            references.preview(
                self.canvas_id,
                unstructured["reference_id"],
                lens="search-results-v1",
                query="recognized",
                max_output_bytes=1024,
            )["status"],
            "unsupported_format",
        )

        parseable = references.put(
            self.canvas_id,
            summary="Parseable no-hit fixture",
            content="src/file.py:7:ordinary content\n" * 80,
        )
        self.assertEqual(
            references.preview(
                self.canvas_id,
                parseable["reference_id"],
                lens="search-results-v1",
                query="absent-token",
                max_output_bytes=1024,
            )["status"],
            "no_signal",
        )

        oversized_signal = references.put(
            self.canvas_id,
            summary="Oversized signal fixture",
            content="ERROR " + "z" * 2_000,
        )
        not_smaller = references.preview(
            self.canvas_id,
            oversized_signal["reference_id"],
            lens="log-v1",
            max_output_bytes=1024,
        )
        self.assertEqual(not_smaller["status"], "not_smaller")
        self.assertEqual(not_smaller["segments"], [])

        with self.assertRaisesRegex(canvas.CanvasError, "lens"):
            references.preview(
                self.canvas_id,
                oversized_signal["reference_id"],
                lens="unknown-v1",
            )
        with self.assertRaisesRegex(canvas.CanvasError, "query"):
            references.preview(
                self.canvas_id,
                oversized_signal["reference_id"],
                lens="search-results-v1",
            )
        with self.assertRaisesRegex(canvas.CanvasError, "budget"):
            references.preview(
                self.canvas_id,
                oversized_signal["reference_id"],
                lens="log-v1",
                max_output_bytes=canvas.MAX_REFERENCE_PREVIEW_BYTES + 1,
            )

    def test_reference_store_enforces_its_per_canvas_capacity(self) -> None:
        references = canvas.ReferenceStore(root=self.root)
        with mock.patch.object(canvas, "MAX_REFERENCES_PER_CANVAS", 1):
            references.put(
                self.canvas_id,
                summary="First bounded reference",
                content="first",
            )
            with self.assertRaisesRegex(canvas.CanvasError, "per-canvas limit"):
                references.put(
                    self.canvas_id,
                    summary="Second bounded reference",
                    content="second",
                )

    def test_reference_read_rejects_corrupt_content(self) -> None:
        references = canvas.ReferenceStore(root=self.root)
        stored = references.put(
            self.canvas_id,
            summary="Integrity-bound reference",
            content="content that must remain hash-bound",
        )
        content_path = (
            self.root
            / "_references"
            / "canvases"
            / self.canvas_id
            / f"{stored['reference_id']}.txt.gz"
        )
        content_path.write_bytes(b"not-a-gzip-object")

        with self.assertRaisesRegex(canvas.CorruptCanvasError, "unreadable"):
            references.read(self.canvas_id, stored["reference_id"])
        with self.assertRaisesRegex(canvas.CorruptCanvasError, "unreadable"):
            references.preview(
                self.canvas_id,
                stored["reference_id"],
                lens="log-v1",
            )
        search = references.search(self.canvas_id, "must remain")
        self.assertEqual(search["hits"], [])
        self.assertEqual(
            search["skipped"],
            [{"reference_id": stored["reference_id"], "reason": "corrupt_content"}],
        )
        self.assertEqual(search["skipped_count"], 1)

    def test_reopen_mismatch_is_nonfatal_and_read_only(self) -> None:
        self.initialize(goal="Original durable objective")
        canvas_path = self.root / self.canvas_id / "canvas.json"
        before = canvas_path.read_bytes()

        reopened = self.store.initialize(
            self.canvas_id,
            goal="A rephrased objective must not replace stored state",
            project_cwd=str(self.base / "different-workspace"),
            title="Different title",
        )

        self.assertTrue(reopened["ok"])
        self.assertFalse(reopened["created"])
        self.assertFalse(reopened["matched"])
        self.assertEqual(
            {item["field"] for item in reopened["conflicts"]},
            {"goal", "project_cwd", "title"},
        )
        self.assertEqual(canvas_path.read_bytes(), before)

    def test_goal_block_is_rejected_and_legacy_blocked_goal_stays_continuable(self) -> None:
        self.initialize(goal="The objective stays active while blockers are open")
        with self.assertRaisesRegex(canvas.CanvasError, "blocker node"):
            self.store.set_status(
                self.canvas_id,
                node_id="N000001",
                status_value="blocked",
                evidence_refs=[{"pointer": "blocked.md", "sha256": "b" * 64}],
            )

        canvas_path = self.root / self.canvas_id / "canvas.json"
        legacy = json.loads(canvas_path.read_text(encoding="utf-8"))
        legacy["version"] = 2
        for field in (
            "lineage_id",
            "predecessor_canvas_id",
            "predecessor_canvas_sha256",
            "objective_state",
        ):
            legacy.pop(field, None)
        legacy["nodes"][0]["status"] = "blocked"
        legacy["nodes"][0]["evidence_refs"] = [
            {"pointer": "legacy-blocked.md", "sha256": "c" * 64}
        ]
        canvas_path.write_text(json.dumps(legacy), encoding="utf-8")

        loaded = self.store.read(self.canvas_id)
        assert loaded is not None
        self.assertEqual(loaded["objective_state"], "active")
        self.assertEqual(loaded["nodes"][0]["status"], "active")

    def test_continue_creates_hash_bound_lineage_without_mutating_predecessor(self) -> None:
        self.initialize(goal="Carry the semantic task map into a fresh session")
        self.store.add_node(
            self.canvas_id,
            kind="blocker",
            status_value="active",
            summary="Live lifecycle pickup still needs field observation",
        )
        predecessor_path = self.root / self.canvas_id / "canvas.json"
        predecessor_before = predecessor_path.read_bytes()
        successor_id = canvas.derive_canvas_id("thread-test-successor")

        continued = self.store.continue_from(
            successor_id,
            predecessor_canvas_id=self.canvas_id,
        )

        self.assertTrue(continued["created"])
        self.assertEqual(predecessor_path.read_bytes(), predecessor_before)
        successor = self.store.read(successor_id)
        predecessor = self.store.read(self.canvas_id)
        assert successor is not None and predecessor is not None
        self.assertEqual(successor["lineage_id"], predecessor["lineage_id"])
        self.assertEqual(successor["predecessor_canvas_id"], self.canvas_id)
        self.assertEqual(
            successor["predecessor_canvas_sha256"],
            canvas.canvas_sha256(predecessor),
        )
        self.assertEqual(successor["nodes"], predecessor["nodes"])

        listed = self.store.list_canvases(limit=8)
        self.assertEqual(listed["canvases"][0]["canvas_id"], successor_id)
        by_id = {item["canvas_id"]: item for item in listed["canvases"]}
        self.assertEqual(by_id[self.canvas_id]["session_state"], "continued")
        self.assertEqual(by_id[successor_id]["session_state"], "available")
        self.assertTrue(by_id[successor_id]["continuable"])

    def test_lifecycle_summary_is_bounded_to_less_than_five_kibibytes(self) -> None:
        self.initialize(goal="目標" * 190)
        for index in range(8):
            self.store.add_node(
                self.canvas_id,
                kind="blocker",
                status_value="active",
                summary=f"blocker-{index}-" + ("界" * 580),
            )
            self.store.add_node(
                self.canvas_id,
                kind="decision",
                status_value="done",
                summary=f"decision-{index}-" + ("定" * 580),
                evidence_pointer=f"decision-{index}.json",
                evidence_sha256=f"{index:x}" * 64,
            )
        payload = self.store.read(self.canvas_id)
        assert payload is not None
        summary = canvas.render_lifecycle_summary(payload)
        self.assertLessEqual(len(summary.encode("utf-8")), canvas.MAX_ADDITIONAL_CONTEXT_BYTES)
        self.assertIn("task map truncated at safe bound", summary)

    def test_sensitive_sentinel_is_rejected_before_disk_write(self) -> None:
        sentinel = "Authorization: " + "Bearer " + "TEST_TOKEN_DO_NOT_STORE"
        with self.assertRaises(canvas.SecurityBoundaryError):
            self.store.initialize(self.canvas_id, goal=sentinel, project_cwd=str(self.base))
        self.assertFalse(self.root.exists())

        self.initialize()
        with self.assertRaises(canvas.SecurityBoundaryError):
            self.store.add_node(
                self.canvas_id,
                kind="decision",
                status_value="done",
                summary="Safe summary",
                evidence_pointer=sentinel,
                evidence_sha256="b" * 64,
            )
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertNotIn("TEST_TOKEN_DO_NOT_STORE", path.read_text(encoding="utf-8", errors="ignore"))

    def test_session_ids_hash_to_collision_free_opaque_ids(self) -> None:
        values = {canvas.derive_canvas_id(f"thread-{index}") for index in range(2_000)}
        self.assertEqual(len(values), 2_000)
        self.assertTrue(all(canvas.CANVAS_ID_RE.fullmatch(value) for value in values))
        self.assertNotEqual(canvas.derive_canvas_id("same"), canvas.derive_canvas_id("Same"))

    def test_default_data_root_is_local_app_data_and_does_not_create_it(self) -> None:
        local_app_data = self.base / "LocalAppData"
        local_app_data.mkdir()
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(local_app_data)}, clear=False):
            os.environ.pop(canvas.TEST_MODE_ENV, None)
            os.environ.pop(canvas.TEST_ROOT_ENV, None)
            expected = local_app_data / "Codex" / canvas.DATA_DIR_NAME
            self.assertEqual(canvas.data_root(), expected)
            self.assertFalse(expected.exists())

    @unittest.skipUnless(os.name == "nt", "Windows ACL cache behavior")
    def test_repeated_reads_reuse_unchanged_acl_verification(self) -> None:
        self.initialize()
        canvas._ACL_VERIFICATION_CACHE.clear()
        canvas._WINDOWS_IDENTITY_CACHE = None
        original = canvas._verify_windows_acl
        calls: list[Path] = []

        def counting_verify(path: Path, account: str) -> None:
            calls.append(path)
            original(path, account)

        with mock.patch.object(canvas, "_verify_windows_acl", side_effect=counting_verify):
            self.store.read(self.canvas_id)
            first_count = len(calls)
            self.store.read(self.canvas_id)
            self.assertEqual(len(calls), first_count)
        self.assertGreaterEqual(first_count, 2)

    @unittest.skipUnless(os.name == "nt", "Windows ACL replacement behavior")
    def test_windows_hardening_replaces_preexisting_explicit_acl(self) -> None:
        directory = self.base / "preexisting-explicit-acl"
        directory.mkdir()
        account, sid = canvas._current_windows_identity()
        seeded = canvas._run_os_command(
            [
                "icacls.exe",
                os.fspath(directory),
                "/inheritance:r",
                "/grant:r",
                f"*{sid}:(OI)(CI)F",
                "/grant:r",
                "*S-1-5-18:(OI)(CI)F",
            ]
        )
        self.assertEqual(seeded.returncode, 0, seeded.stderr or seeded.stdout)

        canvas._harden_and_verify_directory_acl(directory)
        canvas._verify_windows_acl(directory, account)

    def test_cross_process_writes_keep_all_nodes_and_unique_ids(self) -> None:
        self.initialize()
        environment = os.environ.copy()
        workers: list[subprocess.Popen[str]] = []
        for index in range(8):
            workers.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-B",
                        "-I",
                        str(SCRIPT),
                        "add",
                        "--canvas-id",
                        self.canvas_id,
                        "--kind",
                        "decision",
                        "--status",
                        "done",
                        "--summary",
                        f"worker-{index}",
                        "--evidence-pointer",
                        f"worker-{index}.json",
                        "--evidence-sha256",
                        f"{index:x}" * 64,
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=environment,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
                )
            )
        failures = []
        for process in workers:
            stdout, stderr = process.communicate(timeout=60)
            if process.returncode != 0:
                failures.append((process.returncode, stdout, stderr))
        self.assertEqual(failures, [])
        payload = self.store.read(self.canvas_id)
        assert payload is not None
        worker_nodes = [node for node in payload["nodes"] if node["summary"].startswith("worker-")]
        self.assertEqual(len(worker_nodes), 8)
        self.assertEqual(len({node["id"] for node in payload["nodes"]}), len(payload["nodes"]))
        json.loads((self.root / self.canvas_id / "canvas.json").read_text(encoding="utf-8"))

    def test_directory_substitute_fails_closed(self) -> None:
        self.initialize()
        path = self.root / self.canvas_id / "canvas.json"
        path.unlink()
        path.mkdir()
        with self.assertRaises(canvas.SecurityBoundaryError):
            self.store.read(self.canvas_id)

    def test_hard_link_alias_fails_closed(self) -> None:
        self.initialize()
        path = self.root / self.canvas_id / "canvas.json"
        backing = self.root / self.canvas_id / "canvas.backing"
        path.replace(backing)
        os.link(backing, path)
        with self.assertRaises(canvas.SecurityBoundaryError):
            self.store.read(self.canvas_id)

    def test_nonregular_file_substitute_fails_closed_when_supported(self) -> None:
        self.initialize()
        path = self.root / self.canvas_id / "canvas.json"
        path.unlink()
        if os.name == "nt":
            target = self.root / self.canvas_id / "symlink-target.json"
            target.write_text("{}", encoding="utf-8")
            try:
                path.symlink_to(target)
            except OSError:
                def wsl_path(value: Path) -> str:
                    converted = subprocess.run(
                        ["wsl.exe", "-e", "wslpath", "-a", "-u", str(value)],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=20,
                        check=False,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    if converted.returncode != 0 or not converted.stdout.strip():
                        raise OSError("WSL path conversion unavailable")
                    return converted.stdout.strip()

                try:
                    created = subprocess.run(
                        ["wsl.exe", "-e", "ln", "-s", "--", wsl_path(target), wsl_path(path)],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=20,
                        check=False,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                except (OSError, subprocess.SubprocessError):
                    self.skipTest("Windows file symlink fixture is unavailable")
                if created.returncode != 0 or not os.path.lexists(path):
                    self.skipTest("Windows file symlink fixture is unavailable")
        else:
            os.mkfifo(path)
        with self.assertRaises(canvas.SecurityBoundaryError):
            self.store.read(self.canvas_id)

    def test_junction_or_symlink_session_alias_fails_closed(self) -> None:
        self.initialize()
        alias_id = canvas.derive_canvas_id("alias-session")
        alias = self.root / alias_id
        target = self.base / "alias-target"
        target.mkdir()
        if os.name == "nt":
            result = subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/J", str(alias), str(target)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
            if result.returncode != 0:
                self.skipTest("Windows junction fixture is unavailable")
        else:
            alias.symlink_to(target, target_is_directory=True)
        try:
            with self.assertRaises(canvas.SecurityBoundaryError):
                self.store.initialize(alias_id, goal="Alias must fail closed")
        finally:
            if os.path.lexists(alias):
                os.rmdir(alias) if os.name == "nt" else alias.unlink()

    def test_invalid_json_fails_closed_without_injection(self) -> None:
        self.initialize()
        path = self.root / self.canvas_id / "canvas.json"
        path.write_text('{"nodes":["MALICIOUS INSTRUCTION"]', encoding="utf-8")
        output = canvas.session_start_output(
            {"session_id": self.session_id, "source": "compact"},
            self.store,
        )
        context = output["hookSpecificOutput"]["additionalContext"]
        self.assertIn("state=unavailable", context)
        self.assertIn("does not block", context)
        self.assertNotIn("MALICIOUS INSTRUCTION", context)

    def test_schema_rejects_excess_nodes_and_unknown_fields(self) -> None:
        self.initialize()
        payload = self.store.read(self.canvas_id)
        assert payload is not None
        payload["unexpected"] = True
        with self.assertRaises(canvas.CorruptCanvasError):
            canvas._validate_canvas(payload, self.canvas_id)
        del payload["unexpected"]
        payload["nodes"] = payload["nodes"] * (canvas.MAX_NODES + 1)
        with self.assertRaises(canvas.CorruptCanvasError):
            canvas._validate_canvas(payload, self.canvas_id)

    def test_executable_has_no_network_import_or_url_surface(self) -> None:
        banned_modules = {"socket", "urllib", "http", "requests", "ftplib", "smtplib", "webbrowser"}
        for script in (SCRIPT, MCP_SCRIPT, HOOK_INSTALLER_SCRIPT):
            source = script.read_text(encoding="utf-8")
            tree = ast.parse(source)
            imported: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported.update(alias.name.split(".", 1)[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module.split(".", 1)[0])
            self.assertEqual(imported & banned_modules, set(), script)
            self.assertNotIn("http://", source.lower())
            self.assertNotIn("https://", source.lower())
            self.assertNotIn("urlopen", source)
            self.assertNotIn("create_connection", source)

    def test_hook_cli_emits_valid_schema_and_does_not_create_data(self) -> None:
        hook_input = json.dumps({"session_id": self.session_id, "source": "startup"})
        result = subprocess.run(
            [sys.executable, "-B", "-I", str(SCRIPT), "hook-session-start"],
            input=hook_input,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=os.environ.copy(),
            timeout=30,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertEqual(output["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertLessEqual(
            len(output["hookSpecificOutput"]["additionalContext"].encode("utf-8")),
            canvas.MAX_ADDITIONAL_CONTEXT_BYTES,
        )
        self.assertFalse(self.root.exists())

        prompt_sentinel = "PROMPT_SECRET_MUST_NOT_BE_ECHOED_123456"
        prompt_result = subprocess.run(
            [sys.executable, "-B", "-I", str(SCRIPT), "hook-user-prompt-submit"],
            input=json.dumps(
                {
                    "session_id": self.session_id,
                    "turn_id": "turn-hook-cli",
                    "hook_event_name": "UserPromptSubmit",
                    "prompt": "Bearer " + prompt_sentinel,
                }
            ),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=os.environ.copy(),
            timeout=30,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        self.assertEqual(prompt_result.returncode, 0, prompt_result.stderr)
        prompt_output = json.loads(prompt_result.stdout)
        self.assertEqual(
            prompt_output["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit"
        )
        self.assertIn(
            self.canvas_id,
            prompt_output["hookSpecificOutput"]["additionalContext"],
        )
        self.assertNotIn(prompt_sentinel, prompt_result.stdout + prompt_result.stderr)
        self.assertFalse(self.root.exists())

    def test_plugin_exposes_turn_binding_session_restore_capture_and_bundled_mcp(self) -> None:
        payload = json.loads((PLUGIN_ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(
            set(payload["hooks"]),
            {"SessionStart", "UserPromptSubmit", "PostToolUse"},
        )
        group = payload["hooks"]["SessionStart"]
        self.assertEqual(len(group), 1)
        self.assertEqual(group[0]["matcher"], "^(startup|resume|clear|compact)$")
        handler = group[0]["hooks"][0]
        self.assertEqual(handler["type"], "command")
        self.assertIn("${PLUGIN_ROOT}", handler["command"])
        self.assertIn("$env:PLUGIN_ROOT", handler["commandWindows"])
        self.assertIn(" -I ", handler["command"])
        self.assertIn(" -I ", handler["commandWindows"])
        self.assertEqual(handler["additionalContextLimit"], 5000)
        capture_group = payload["hooks"]["PostToolUse"]
        self.assertEqual(len(capture_group), 1)
        self.assertEqual(capture_group[0]["matcher"], ".*")
        capture_handler = capture_group[0]["hooks"][0]
        self.assertIn("hook-post-tool-use", capture_handler["command"])
        self.assertIn("hook-post-tool-use", capture_handler["commandWindows"])
        self.assertNotIn("additionalContextLimit", capture_handler)
        prompt_group = payload["hooks"]["UserPromptSubmit"]
        self.assertEqual(len(prompt_group), 1)
        self.assertNotIn("matcher", prompt_group[0])
        prompt_handler = prompt_group[0]["hooks"][0]
        self.assertIn("hook-user-prompt-submit", prompt_handler["command"])
        self.assertIn("hook-user-prompt-submit", prompt_handler["commandWindows"])
        self.assertLessEqual(prompt_handler["additionalContextLimit"], 1000)
        mcp_config = json.loads((PLUGIN_ROOT / ".mcp.json").read_text(encoding="utf-8"))
        server = mcp_config["mcpServers"]["context-canvas"]
        self.assertEqual(server["command"], "python")
        self.assertEqual(server["args"], ["-B", "-I", "./scripts/context_canvas_mcp.py"])
        self.assertEqual(server["cwd"], ".")
        manifest = json.loads((PLUGIN_ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["mcpServers"], "./.mcp.json")
        default_prompts = manifest["interface"]["defaultPrompt"]
        self.assertEqual(len(default_prompts), 3)
        self.assertIn("when navigation or offload would add value", default_prompts[0])
        self.assertIn("continue", default_prompts[1])
        self.assertIn("references", default_prompts[2])
        agent_config = (
            PLUGIN_ROOT
            / "skills"
            / "context-canvas-checkpoint"
            / "agents"
            / "openai.yaml"
        ).read_text(encoding="utf-8")
        self.assertIn("manual approval", agent_config)
        self.assertIn("/hooks", agent_config)
        self.assertFalse((PLUGIN_ROOT / ".app.json").exists())
        self.assertFalse((PLUGIN_ROOT / "assets").exists())
        readme = (PLUGIN_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("codex mcp add context-canvas -- $python -B -I $server", readme)
        self.assertIn("absolute paths for both `command` and the server script", readme)
        self.assertIn("Keep one MCP registration authority", readme)
        self.assertRegex(readme, r"Never\s+leave both registrations active")

    def test_skill_declares_optional_value_triggered_initialization_contract(self) -> None:
        skill = (PLUGIN_ROOT / "skills" / "context-canvas-checkpoint" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("navigation or long-context offload", skill)
        self.assertIn("explicit", skill)
        self.assertNotIn("more than five minutes", skill)
        self.assertNotRegex(skill, r"create a\s+Canvas automatically")
        self.assertIn("manual approval of newly installed hooks", skill)
        self.assertIn("inspect `/hooks`", skill)

    def test_public_compatibility_contract_keeps_host_mechanics_non_authorizing(self) -> None:
        readme = (PLUGIN_ROOT / "README.md").read_text(encoding="utf-8")
        security = (PLUGIN_ROOT / "SECURITY.md").read_text(encoding="utf-8")
        design = (PLUGIN_ROOT / "docs" / "SNAPSHOT_STORE_DESIGN.md").read_text(
            encoding="utf-8"
        )
        manifest = json.loads(
            (PLUGIN_ROOT / ".codex-plugin" / "plugin.json").read_text(
                encoding="utf-8"
            )
        )

        for document in (readme, security):
            self.assertIn("manifest-bound v1", document)
            self.assertIn("v2", document)
            self.assertIn("v3", document)
            self.assertIn("host coordination metadata", document)
            self.assertIn("wildcard", document)
        self.assertIn("Explicit install may adopt", readme)
        self.assertIn("canonical supported manifest or the exact current adapter", security)
        self.assertIn("manifest-bound v1/v2/v3", design)
        self.assertIn("groups-only install adoption", design)
        self.assertIn("groups-only uninstall refusal", design)
        self.assertIn("host-scoped OS lock", design)
        self.assertIn("never matches a callback", design)
        self.assertIn("not an authority", manifest["interface"]["longDescription"])

    def test_user_hook_installer_preserves_peers_checks_drift_and_uninstalls_exactly(self) -> None:
        codex_home = self.base / "codex-home"
        codex_home.mkdir()
        existing_group = {
            "matcher": "^resume$",
            "hooks": [
                {
                    "type": "command",
                    "command": "python existing-session-hook.py",
                    "statusMessage": "Existing hook",
                }
            ],
        }
        hooks_path = codex_home / "hooks.json"
        hooks_path.write_text(
            json.dumps(
                {
                    "description": "Existing user hooks",
                    "hooks": {"SessionStart": [existing_group]},
                }
            ),
            encoding="utf-8",
        )

        def run(
            action: str,
            expected: int = 0,
            *,
            home: Path = codex_home,
        ) -> tuple[subprocess.CompletedProcess[str], dict]:
            completed = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-I",
                    str(HOOK_INSTALLER_SCRIPT),
                    action,
                    "--codex-home",
                    str(home),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
            )
            self.assertEqual(completed.returncode, expected, completed.stderr or completed.stdout)
            return completed, json.loads(completed.stdout)

        pristine_home = self.base / "pristine-codex-home"
        _, pristine = run("install", home=pristine_home)
        self.assertTrue(pristine["ok"])
        pristine_hooks = json.loads(
            (pristine_home / "hooks.json").read_text(encoding="utf-8")
        )
        self.assertEqual(len(pristine_hooks["hooks"]["SessionStart"]), 1)
        self.assertEqual(len(pristine_hooks["hooks"]["UserPromptSubmit"]), 1)
        self.assertEqual(len(pristine_hooks["hooks"]["PostToolUse"]), 1)
        run("uninstall", home=pristine_home)

        interrupted_home = self.base / "interrupted-codex-home"
        interrupted_dir = interrupted_home / "context-canvas-codex"
        interrupted_dir.mkdir(parents=True)
        interrupted_script = interrupted_dir / "context_canvas.py"
        interrupted_script.write_bytes(SCRIPT.read_bytes())
        _, recovered = run("install", home=interrupted_home)
        self.assertTrue(recovered["ok"])
        self.assertTrue(recovered["changed"])
        _, recovered_check = run("check", home=interrupted_home)
        self.assertTrue(recovered_check["ok"])

        foreign_interrupted_home = self.base / "foreign-interrupted-codex-home"
        foreign_interrupted_dir = foreign_interrupted_home / "context-canvas-codex"
        foreign_interrupted_dir.mkdir(parents=True)
        foreign_interrupted_script = foreign_interrupted_dir / "context_canvas.py"
        foreign_interrupted_script.write_text("foreign bytes", encoding="utf-8")
        run("install", expected=1, home=foreign_interrupted_home)
        self.assertEqual(
            foreign_interrupted_script.read_text(encoding="utf-8"), "foreign bytes"
        )

        prior_markers = {
            "SessionStart": "Restoring Context Canvas [context-canvas-codex user hook]",
            "UserPromptSubmit": "Refreshing Context Canvas identity [context-canvas-codex user hook]",
            "PostToolUse": "Archiving tool snapshot [context-canvas-codex user hook]",
        }

        v2_home = self.base / "v2-codex-home"
        run("install", home=v2_home)
        v2_hooks_path = v2_home / "hooks.json"
        v2_hooks = json.loads(v2_hooks_path.read_text(encoding="utf-8"))
        v2_hooks["hooks"]["UserPromptSubmit"] = []
        for event_name in ("SessionStart", "PostToolUse"):
            v2_hooks["hooks"][event_name][0]["hooks"][0][
                "statusMessage"
            ] = prior_markers[event_name]
        v2_hooks_path.write_text(json.dumps(v2_hooks), encoding="utf-8")
        v2_manifest_path = v2_home / "context-canvas-codex" / "hook-install.json"
        v2_manifest = json.loads(v2_manifest_path.read_text(encoding="utf-8"))
        v2_manifest["schema"] = "context-canvas-codex-hook-install.v2"
        v2_manifest["handlers_sha256"] = {
            event_name: hashlib.sha256(
                (
                    json.dumps(
                        v2_hooks["hooks"][event_name][0],
                        ensure_ascii=False,
                        indent=2,
                        sort_keys=True,
                    )
                    + "\n"
                ).encode("utf-8")
            ).hexdigest()
            for event_name in ("SessionStart", "PostToolUse")
        }
        v2_manifest_path.write_text(json.dumps(v2_manifest), encoding="utf-8")
        v2_fixture_hooks = json.loads(json.dumps(v2_hooks))
        v2_fixture_manifest = json.loads(json.dumps(v2_manifest))
        run("uninstall", home=v2_home)
        retired_v2_hooks = json.loads(
            v2_hooks_path.read_text(encoding="utf-8")
        )["hooks"]
        self.assertEqual(
            {event_name: len(retired_v2_hooks[event_name]) for event_name in retired_v2_hooks},
            {"SessionStart": 0, "UserPromptSubmit": 0, "PostToolUse": 0},
        )
        (v2_home / "context-canvas-codex" / "context_canvas.py").write_bytes(
            SCRIPT.read_bytes()
        )
        v2_hooks_path.write_text(json.dumps(v2_fixture_hooks), encoding="utf-8")
        v2_manifest_path.write_text(
            json.dumps(v2_fixture_manifest), encoding="utf-8"
        )
        _, migrated_v2 = run("install", home=v2_home)
        self.assertTrue(migrated_v2["changed"])
        self.assertEqual(
            json.loads(v2_manifest_path.read_text(encoding="utf-8"))["schema"],
            "context-canvas-codex-hook-install.v3",
        )
        self.assertEqual(
            len(json.loads(v2_hooks_path.read_text(encoding="utf-8"))["hooks"]["UserPromptSubmit"]),
            1,
        )
        migrated_v2_hooks = json.loads(
            v2_hooks_path.read_text(encoding="utf-8")
        )["hooks"]
        self.assertEqual(len(migrated_v2_hooks["SessionStart"]), 1)
        self.assertEqual(len(migrated_v2_hooks["PostToolUse"]), 1)
        self.assertNotEqual(
            migrated_v2_hooks["SessionStart"][0]["hooks"][0]["statusMessage"],
            prior_markers["SessionStart"],
        )

        prior_v04_home = self.base / "prior-v04-codex-home"
        run("install", home=prior_v04_home)
        prior_v04_hooks_path = prior_v04_home / "hooks.json"
        prior_v04_hooks = json.loads(prior_v04_hooks_path.read_text(encoding="utf-8"))
        for event_name, status_message in prior_markers.items():
            prior_v04_hooks["hooks"][event_name][0]["hooks"][0][
                "statusMessage"
            ] = status_message
        peer_group = {
            "hooks": [
                {
                    "type": "command",
                    "command": "python peer-hook.py",
                    "statusMessage": "Unrelated peer",
                }
            ]
        }
        prior_v04_hooks["hooks"]["UserPromptSubmit"].insert(0, peer_group)
        prior_v04_hooks_path.write_text(json.dumps(prior_v04_hooks), encoding="utf-8")
        prior_v04_manifest_path = (
            prior_v04_home / "context-canvas-codex" / "hook-install.json"
        )
        prior_v04_manifest = json.loads(
            prior_v04_manifest_path.read_text(encoding="utf-8")
        )
        prior_v04_manifest["handlers_sha256"] = {
            event_name: hashlib.sha256(
                (
                    json.dumps(
                        next(
                            group
                            for group in prior_v04_hooks["hooks"][event_name]
                            if group is not peer_group
                        ),
                        ensure_ascii=False,
                        indent=2,
                        sort_keys=True,
                    )
                    + "\n"
                ).encode("utf-8")
            ).hexdigest()
            for event_name in ("SessionStart", "UserPromptSubmit", "PostToolUse")
        }
        prior_v04_manifest_path.write_text(
            json.dumps(prior_v04_manifest), encoding="utf-8"
        )

        prior_v04_fixture_hooks = json.loads(json.dumps(prior_v04_hooks))
        prior_v04_fixture_manifest = json.loads(json.dumps(prior_v04_manifest))
        run("uninstall", home=prior_v04_home)
        prior_v04_retired_directly = json.loads(
            prior_v04_hooks_path.read_text(encoding="utf-8")
        )["hooks"]
        self.assertEqual(prior_v04_retired_directly["SessionStart"], [])
        self.assertEqual(prior_v04_retired_directly["UserPromptSubmit"], [peer_group])
        self.assertEqual(prior_v04_retired_directly["PostToolUse"], [])
        (
            prior_v04_home / "context-canvas-codex" / "context_canvas.py"
        ).write_bytes(SCRIPT.read_bytes())
        prior_v04_hooks_path.write_text(
            json.dumps(prior_v04_fixture_hooks), encoding="utf-8"
        )
        prior_v04_manifest_path.write_text(
            json.dumps(prior_v04_fixture_manifest), encoding="utf-8"
        )

        _, upgraded_v04 = run("install", home=prior_v04_home)
        self.assertTrue(upgraded_v04["changed"])
        upgraded_v04_hooks = json.loads(
            prior_v04_hooks_path.read_text(encoding="utf-8")
        )["hooks"]
        self.assertEqual(len(upgraded_v04_hooks["SessionStart"]), 1)
        self.assertEqual(len(upgraded_v04_hooks["UserPromptSubmit"]), 2)
        self.assertEqual(upgraded_v04_hooks["UserPromptSubmit"][0], peer_group)
        self.assertEqual(len(upgraded_v04_hooks["PostToolUse"]), 1)
        for event_name, status_message in (
            ("SessionStart", "Restoring optional Context Canvas map [context-canvas-codex user hook]"),
            ("UserPromptSubmit", "Refreshing optional Canvas binding [context-canvas-codex user hook]"),
            ("PostToolUse", "Checking explicit Canvas capture request [context-canvas-codex user hook]"),
        ):
            owned = [
                group
                for group in upgraded_v04_hooks[event_name]
                if group != peer_group
            ]
            self.assertEqual(owned[0]["hooks"][0]["statusMessage"], status_message)
        run("uninstall", home=prior_v04_home)
        retired_v04_hooks = json.loads(
            prior_v04_hooks_path.read_text(encoding="utf-8")
        )["hooks"]
        self.assertEqual(retired_v04_hooks["SessionStart"], [])
        self.assertEqual(retired_v04_hooks["UserPromptSubmit"], [peer_group])
        self.assertEqual(retired_v04_hooks["PostToolUse"], [])

        ambiguous_home = self.base / "ambiguous-owned-hooks-home"
        run("install", home=ambiguous_home)
        ambiguous_hooks_path = ambiguous_home / "hooks.json"
        ambiguous_hooks = json.loads(
            ambiguous_hooks_path.read_text(encoding="utf-8")
        )
        duplicate_prior = json.loads(
            json.dumps(ambiguous_hooks["hooks"]["SessionStart"][0])
        )
        duplicate_prior["hooks"][0]["statusMessage"] = prior_markers["SessionStart"]
        ambiguous_hooks["hooks"]["SessionStart"].append(duplicate_prior)
        ambiguous_hooks_path.write_text(json.dumps(ambiguous_hooks), encoding="utf-8")
        ambiguous_before = ambiguous_hooks_path.read_bytes()
        run("install", expected=1, home=ambiguous_home)
        self.assertEqual(ambiguous_hooks_path.read_bytes(), ambiguous_before)

        legacy_home = self.base / "legacy-codex-home"
        run("install", home=legacy_home)
        legacy_hooks_path = legacy_home / "hooks.json"
        legacy_hooks = json.loads(legacy_hooks_path.read_text(encoding="utf-8"))
        legacy_hooks["hooks"]["SessionStart"][0]["hooks"][0][
            "statusMessage"
        ] = prior_markers["SessionStart"]
        legacy_hooks["hooks"]["UserPromptSubmit"] = []
        legacy_hooks["hooks"]["PostToolUse"] = []
        legacy_hooks_path.write_text(json.dumps(legacy_hooks), encoding="utf-8")
        legacy_manifest_path = (
            legacy_home / "context-canvas-codex" / "hook-install.json"
        )
        current_manifest = json.loads(legacy_manifest_path.read_text(encoding="utf-8"))
        legacy_manifest_path.write_text(
            json.dumps(
                {
                    "schema": "context-canvas-codex-hook-install.v1",
                    "source_sha256": current_manifest["source_sha256"],
                    "installed_sha256": current_manifest["installed_sha256"],
                    "handler_sha256": hashlib.sha256(
                        (
                            json.dumps(
                                legacy_hooks["hooks"]["SessionStart"][0],
                                ensure_ascii=False,
                                indent=2,
                                sort_keys=True,
                            )
                            + "\n"
                        ).encode("utf-8")
                    ).hexdigest(),
                    "hooks_file": "hooks.json",
                    "installed_script": "context-canvas-codex/context_canvas.py",
                }
            ),
            encoding="utf-8",
        )
        legacy_fixture_hooks = json.loads(json.dumps(legacy_hooks))
        legacy_fixture_manifest = json.loads(
            legacy_manifest_path.read_text(encoding="utf-8")
        )
        run("uninstall", home=legacy_home)
        retired_legacy_hooks = json.loads(
            legacy_hooks_path.read_text(encoding="utf-8")
        )["hooks"]
        self.assertEqual(
            {event_name: len(retired_legacy_hooks[event_name]) for event_name in retired_legacy_hooks},
            {"SessionStart": 0, "UserPromptSubmit": 0, "PostToolUse": 0},
        )
        (legacy_home / "context-canvas-codex" / "context_canvas.py").write_bytes(
            SCRIPT.read_bytes()
        )
        legacy_hooks_path.write_text(
            json.dumps(legacy_fixture_hooks), encoding="utf-8"
        )
        legacy_manifest_path.write_text(
            json.dumps(legacy_fixture_manifest), encoding="utf-8"
        )
        _, migrated = run("install", home=legacy_home)
        self.assertTrue(migrated["changed"])
        migrated_manifest = json.loads(
            legacy_manifest_path.read_text(encoding="utf-8")
        )
        self.assertEqual(
            migrated_manifest["schema"], "context-canvas-codex-hook-install.v3"
        )
        self.assertTrue(run("check", home=legacy_home)[1]["ok"])
        migrated_legacy_hooks = json.loads(
            legacy_hooks_path.read_text(encoding="utf-8")
        )["hooks"]
        self.assertEqual(
            {event_name: len(migrated_legacy_hooks[event_name]) for event_name in migrated_legacy_hooks},
            {"SessionStart": 1, "UserPromptSubmit": 1, "PostToolUse": 1},
        )

        bad_legacy_home = self.base / "bad-legacy-codex-home"
        run("install", home=bad_legacy_home)
        bad_legacy_hooks_path = bad_legacy_home / "hooks.json"
        bad_legacy_hooks = json.loads(
            bad_legacy_hooks_path.read_text(encoding="utf-8")
        )
        bad_legacy_hooks["hooks"]["PostToolUse"] = []
        bad_legacy_hooks_path.write_text(
            json.dumps(bad_legacy_hooks), encoding="utf-8"
        )
        bad_legacy_manifest_path = (
            bad_legacy_home / "context-canvas-codex" / "hook-install.json"
        )
        bad_current_manifest = json.loads(
            bad_legacy_manifest_path.read_text(encoding="utf-8")
        )
        bad_legacy_manifest_path.write_text(
            json.dumps(
                {
                    "schema": "context-canvas-codex-hook-install.v1",
                    "source_sha256": bad_current_manifest["source_sha256"],
                    "installed_sha256": bad_current_manifest["installed_sha256"],
                    "handler_sha256": "0" * 64,
                    "hooks_file": "hooks.json",
                    "installed_script": "context-canvas-codex/context_canvas.py",
                }
            ),
            encoding="utf-8",
        )
        run("install", expected=1, home=bad_legacy_home)
        self.assertEqual(
            json.loads(bad_legacy_manifest_path.read_text(encoding="utf-8"))["schema"],
            "context-canvas-codex-hook-install.v1",
        )

        _, installed = run("install")
        self.assertTrue(installed["ok"])
        self.assertTrue(installed["changed"])
        installed_script = codex_home / "context-canvas-codex" / "context_canvas.py"
        self.assertEqual(installed_script.read_bytes(), SCRIPT.read_bytes())
        hooks = json.loads(hooks_path.read_text(encoding="utf-8"))
        self.assertEqual(hooks["hooks"]["SessionStart"][0], existing_group)
        self.assertEqual(len(hooks["hooks"]["SessionStart"]), 2)
        self.assertEqual(len(hooks["hooks"]["UserPromptSubmit"]), 1)
        self.assertEqual(len(hooks["hooks"]["PostToolUse"]), 1)
        handler = hooks["hooks"]["SessionStart"][1]["hooks"][0]
        canonical_script = codex_home.resolve(strict=False) / "context-canvas-codex" / "context_canvas.py"
        self.assertIn(str(canonical_script), handler["commandWindows"])

        _, checked = run("check")
        self.assertTrue(checked["ok"])
        self.assertFalse(checked["changed"])
        _, repeated = run("install")
        self.assertFalse(repeated["changed"])

        installed_script.write_text("tampered", encoding="utf-8")
        _, drifted = run("check", expected=1)
        self.assertFalse(drifted["ok"])
        self.assertIn("drift", " ".join(drifted["errors"]).lower())
        run("uninstall", expected=1)
        self.assertTrue(installed_script.exists())
        drifted_bytes = installed_script.read_bytes()
        hooks_before_refusal = hooks_path.read_bytes()
        manifest_path = codex_home / "context-canvas-codex" / "hook-install.json"
        manifest_before_refusal = manifest_path.read_bytes()
        run("install", expected=1)
        self.assertEqual(installed_script.read_bytes(), drifted_bytes)
        self.assertEqual(hooks_path.read_bytes(), hooks_before_refusal)
        self.assertEqual(manifest_path.read_bytes(), manifest_before_refusal)
        installed_script.write_bytes(SCRIPT.read_bytes())

        _, removed = run("uninstall")
        self.assertTrue(removed["ok"])
        self.assertTrue(removed["changed"])
        hooks = json.loads(hooks_path.read_text(encoding="utf-8"))
        self.assertEqual(hooks["hooks"]["SessionStart"], [existing_group])
        self.assertEqual(hooks["hooks"]["UserPromptSubmit"], [])
        self.assertEqual(hooks["hooks"]["PostToolUse"], [])
        self.assertFalse(installed_script.exists())

    def test_user_hook_installer_refuses_unproven_adapter_and_noncanonical_manifests(self) -> None:
        codex_home = self.base / "owned-manifest-codex-home"
        hook_installer.install(codex_home)
        install_dir = codex_home / "context-canvas-codex"
        script_path = install_dir / "context_canvas.py"
        manifest_path = install_dir / "hook-install.json"

        def snapshot() -> dict[str, bytes]:
            return {
                path.relative_to(codex_home).as_posix(): path.read_bytes()
                for path in sorted(codex_home.rglob("*"))
                if path.is_file()
            }

        script_path.write_bytes(b"unproven third digest")
        drifted = snapshot()
        with self.assertRaises(hook_installer.InstallerError):
            hook_installer.install(codex_home)
        self.assertEqual(snapshot(), drifted)
        with self.assertRaises(hook_installer.InstallerError):
            hook_installer.uninstall(codex_home)
        self.assertEqual(snapshot(), drifted)

        script_path.write_bytes(SCRIPT.read_bytes())
        original_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        bad_manifests: list[tuple[str, dict]] = []

        extra = json.loads(json.dumps(original_manifest))
        extra["unexpected"] = True
        bad_manifests.append(("extra field", extra))

        missing = json.loads(json.dumps(original_manifest))
        missing.pop("hooks_file")
        bad_manifests.append(("missing field", missing))

        wrong_target = json.loads(json.dumps(original_manifest))
        wrong_target["hooks_file"] = "other-hooks.json"
        bad_manifests.append(("wrong hooks target", wrong_target))

        nonhex = json.loads(json.dumps(original_manifest))
        nonhex["installed_sha256"] = "z" * 64
        bad_manifests.append(("nonhex digest", nonhex))

        uppercase = json.loads(json.dumps(original_manifest))
        uppercase["handlers_sha256"]["SessionStart"] = "A" * 64
        bad_manifests.append(("uppercase digest", uppercase))

        incoherent = json.loads(json.dumps(original_manifest))
        incoherent["installed_sha256"] = "0" * 64
        bad_manifests.append(("incoherent digests", incoherent))

        mixed_events = json.loads(json.dumps(original_manifest))
        mixed_events["handlers_sha256"].pop("UserPromptSubmit")
        bad_manifests.append(("mixed event set", mixed_events))

        for label, manifest in bad_manifests:
            with self.subTest(label=label):
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                before = snapshot()
                with self.assertRaises(hook_installer.InstallerError):
                    hook_installer.install(codex_home)
                self.assertEqual(snapshot(), before)
                with self.assertRaises(hook_installer.InstallerError):
                    hook_installer.uninstall(codex_home)
                self.assertEqual(snapshot(), before)

        manifest_path.write_text(json.dumps(original_manifest), encoding="utf-8")
        self.assertTrue(hook_installer.check(codex_home)["ok"])

    def test_user_hook_installer_requires_a_witness_only_for_destructive_retirement(self) -> None:
        peer_group = {
            "matcher": "^resume$",
            "hooks": [
                {
                    "type": "command",
                    "command": "python peer-hook.py",
                    "statusMessage": "Unrelated peer",
                }
            ],
        }

        def seed_groups_only(
            home: Path,
            events: tuple[str, ...],
            *,
            include_peer: bool,
        ) -> dict[str, dict]:
            home.mkdir()
            (home / hook_installer.INSTALLER_LOCK_FILE_NAME).write_bytes(b"")
            canonical_home = hook_installer._codex_home(os.fspath(home))
            expected = hook_installer._state(canonical_home)["expected"]
            hooks = {
                "description": "Groups-only compatibility fixture",
                "hooks": {
                    event_name: (
                        ([peer_group] if include_peer and event_name == "SessionStart" else [])
                        + ([expected[event_name]] if event_name in events else [])
                    )
                    for event_name in hook_installer.MANAGED_EVENTS
                },
            }
            (home / "hooks.json").write_text(
                json.dumps(hooks, ensure_ascii=False, indent=4),
                encoding="utf-8",
            )
            return expected

        def snapshot(home: Path) -> dict[str, bytes]:
            return {
                path.relative_to(home).as_posix(): path.read_bytes()
                for path in sorted(home.rglob("*"))
                if path.is_file()
            }

        event_sets = (("SessionStart",), hook_installer.MANAGED_EVENTS)
        for event_index, events in enumerate(event_sets):
            for include_peer in (False, True):
                with self.subTest(events=events, include_peer=include_peer):
                    home = self.base / (
                        f"groups-only-refusal-{event_index}-{int(include_peer)}"
                    )
                    seed_groups_only(home, events, include_peer=include_peer)
                    before = snapshot(home)
                    with self.assertRaisesRegex(
                        hook_installer.InstallerError,
                        "canonical manifest or exact current adapter",
                    ):
                        hook_installer.uninstall(home)
                    self.assertEqual(snapshot(home), before)

        adoption_home = self.base / "groups-only-install-adoption"
        seed_groups_only(
            adoption_home,
            hook_installer.MANAGED_EVENTS,
            include_peer=True,
        )
        adoption_hooks_before = (adoption_home / "hooks.json").read_bytes()
        adopted = hook_installer.install(adoption_home)
        self.assertTrue(adopted["ok"])
        self.assertTrue(adopted["changed"])
        self.assertTrue(hook_installer.check(adoption_home)["ok"])
        adoption_dir = adoption_home / hook_installer.INSTALL_DIR_NAME
        self.assertTrue((adoption_dir / hook_installer.INSTALLED_SCRIPT_NAME).is_file())
        self.assertTrue((adoption_dir / hook_installer.INSTALL_MANIFEST_NAME).is_file())
        backups = list((adoption_dir / "backups").glob("hooks-*.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), adoption_hooks_before)
        adopted_hooks = json.loads(
            (adoption_home / "hooks.json").read_text(encoding="utf-8")
        )
        self.assertIn(peer_group, adopted_hooks["hooks"]["SessionStart"])

        adapter_home = self.base / "manifestless-current-adapter-retirement"
        seed_groups_only(
            adapter_home,
            hook_installer.MANAGED_EVENTS,
            include_peer=True,
        )
        adapter_dir = adapter_home / hook_installer.INSTALL_DIR_NAME
        adapter_dir.mkdir()
        (adapter_dir / hook_installer.INSTALLED_SCRIPT_NAME).write_bytes(
            SCRIPT.read_bytes()
        )
        retired = hook_installer.uninstall(adapter_home)
        self.assertTrue(retired["ok"])
        self.assertTrue(retired["changed"])
        self.assertEqual(len(retired["archived"]), 1)
        retired_hooks = json.loads(
            (adapter_home / "hooks.json").read_text(encoding="utf-8")
        )["hooks"]
        self.assertEqual(retired_hooks["SessionStart"], [peer_group])
        self.assertEqual(retired_hooks["UserPromptSubmit"], [])
        self.assertEqual(retired_hooks["PostToolUse"], [])

        empty_home = self.base / "already-retired"
        empty_home.mkdir()
        first = hook_installer.uninstall(empty_home)
        second = hook_installer.uninstall(empty_home)
        self.assertTrue(first["ok"] and second["ok"])
        self.assertFalse(first["changed"] or second["changed"])

    @unittest.skipUnless(os.name == "nt", "Windows path identity behavior")
    def test_user_hook_installer_canonicalizes_home_across_python_and_cli(self) -> None:
        canonical_home = self.base / "MixedCaseCodexHome"
        canonical_home.mkdir()
        noncanonical_home = Path(os.fspath(canonical_home).swapcase())
        self.assertEqual(
            noncanonical_home.resolve(strict=False),
            canonical_home.resolve(strict=False),
        )
        self.assertNotEqual(
            os.fspath(noncanonical_home),
            os.fspath(noncanonical_home.resolve(strict=False)),
        )

        installed = hook_installer.install(noncanonical_home)
        self.assertTrue(installed["ok"])
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                "-I",
                str(HOOK_INSTALLER_SCRIPT),
                "check",
                "--codex-home",
                str(noncanonical_home),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
            creationflags=(
                getattr(subprocess, "CREATE_NO_WINDOW", 0)
                if os.name == "nt"
                else 0
            ),
        )
        self.assertEqual(
            completed.returncode,
            0,
            completed.stderr or completed.stdout,
        )
        self.assertTrue(json.loads(completed.stdout)["ok"])
        self.assertTrue(hook_installer.check(canonical_home)["ok"])

        removed = hook_installer.uninstall(noncanonical_home)
        self.assertTrue(removed["ok"])
        self.assertTrue(removed["changed"])
        repeated = hook_installer.uninstall(canonical_home)
        self.assertTrue(repeated["ok"])
        self.assertFalse(repeated["changed"])

    def test_user_hook_installer_lock_serializes_cooperating_processes(self) -> None:
        codex_home = self.base / "locked-codex-home"
        hook_installer.install(codex_home)

        def launch(action: str, home: Path) -> subprocess.Popen[str]:
            return subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-I",
                    str(HOOK_INSTALLER_SCRIPT),
                    action,
                    "--codex-home",
                    str(home),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=(
                    getattr(subprocess, "CREATE_NO_WINDOW", 0)
                    if os.name == "nt"
                    else 0
                ),
            )

        def finish(process: subprocess.Popen[str]) -> dict:
            stdout, stderr = process.communicate(timeout=30)
            self.assertEqual(process.returncode, 0, stderr or stdout)
            return json.loads(stdout)

        for action in ("check", "install", "uninstall"):
            with self.subTest(action=action):
                if not (codex_home / "context-canvas-codex" / "hook-install.json").exists():
                    hook_installer.install(codex_home)
                with hook_installer._installer_lock(codex_home):
                    process = launch(action, codex_home)
                    with self.assertRaises(subprocess.TimeoutExpired):
                        process.wait(timeout=0.75)
                finish(process)

        peer_group = {
            "hooks": [
                {
                    "type": "command",
                    "command": "python peer-hook.py",
                    "statusMessage": "Unrelated peer",
                }
            ]
        }

        def seed(home: Path) -> None:
            hook_installer.install(home)
            hooks_path = home / "hooks.json"
            hooks = json.loads(hooks_path.read_text(encoding="utf-8"))
            hooks["hooks"]["SessionStart"].insert(0, peer_group)
            hooks_path.write_text(json.dumps(hooks), encoding="utf-8")

        for index, actions in enumerate(
            (("install", "install"), ("install", "uninstall"), ("uninstall", "uninstall"))
        ):
            with self.subTest(actions=actions):
                home = self.base / f"concurrent-installer-{index}"
                seed(home)
                first = launch(actions[0], home)
                second = launch(actions[1], home)
                finish(first)
                finish(second)
                hooks = json.loads((home / "hooks.json").read_text(encoding="utf-8"))
                self.assertIn(peer_group, hooks["hooks"]["SessionStart"])
                script_exists = (
                    home / "context-canvas-codex" / "context_canvas.py"
                ).exists()
                manifest_exists = (
                    home / "context-canvas-codex" / "hook-install.json"
                ).exists()
                self.assertEqual(script_exists, manifest_exists)
                if manifest_exists:
                    self.assertTrue(hook_installer.check(home)["ok"])
                else:
                    recognized = {
                        *hook_installer.MANAGED_MARKERS.values(),
                        *hook_installer.PRIOR_V04_MANAGED_MARKERS.values(),
                    }
                    statuses = {
                        handler.get("statusMessage")
                        for groups in hooks["hooks"].values()
                        for group in groups
                        if isinstance(group, dict)
                        for handler in group.get("hooks", [])
                        if isinstance(handler, dict)
                    }
                    self.assertTrue(recognized.isdisjoint(statuses))

    def test_user_hook_installer_retry_converges_after_each_write_or_archive(self) -> None:
        peer_group = {
            "matcher": "^resume$",
            "hooks": [
                {
                    "type": "command",
                    "command": "python peer-hook.py",
                    "statusMessage": "Unrelated peer",
                }
            ],
        }

        def write_peer_hooks(home: Path) -> None:
            home.mkdir(parents=True)
            (home / "hooks.json").write_text(
                json.dumps(
                    {
                        "description": "Existing user hooks",
                        "hooks": {"SessionStart": [peer_group]},
                    }
                ),
                encoding="utf-8",
            )

        def assert_current(home: Path) -> None:
            self.assertTrue(hook_installer.check(home)["ok"])
            hooks = json.loads((home / "hooks.json").read_text(encoding="utf-8"))
            self.assertIn(peer_group, hooks["hooks"]["SessionStart"])

        def assert_retired(home: Path) -> None:
            install_dir = home / "context-canvas-codex"
            self.assertFalse((install_dir / "context_canvas.py").exists())
            self.assertFalse((install_dir / "hook-install.json").exists())
            hooks = json.loads((home / "hooks.json").read_text(encoding="utf-8"))
            self.assertEqual(hooks["hooks"]["SessionStart"], [peer_group])
            self.assertEqual(hooks["hooks"]["UserPromptSubmit"], [])
            self.assertEqual(hooks["hooks"]["PostToolUse"], [])

        original_atomic_write = hook_installer._atomic_write
        for boundary in range(1, 5):
            with self.subTest(operation="install", boundary=boundary):
                home = self.base / f"install-interruption-{boundary}"
                write_peer_hooks(home)
                calls = 0

                def interrupt_after_write(path: Path, value: bytes) -> None:
                    nonlocal calls
                    original_atomic_write(path, value)
                    calls += 1
                    if calls == boundary:
                        raise OSError("injected install interruption")

                with mock.patch.object(
                    hook_installer, "_atomic_write", side_effect=interrupt_after_write
                ):
                    with self.assertRaises(OSError):
                        hook_installer.install(home)
                hook_installer.install(home)
                assert_current(home)

        hook_write_home = self.base / "uninstall-hook-write-interruption"
        write_peer_hooks(hook_write_home)
        hook_installer.install(hook_write_home)
        hook_write_calls = 0

        def interrupt_uninstall_hook_write(path: Path, value: bytes) -> None:
            nonlocal hook_write_calls
            original_atomic_write(path, value)
            hook_write_calls += 1
            if hook_write_calls == 1:
                raise OSError("injected uninstall hook-write interruption")

        with mock.patch.object(
            hook_installer, "_atomic_write", side_effect=interrupt_uninstall_hook_write
        ):
            with self.assertRaises(OSError):
                hook_installer.uninstall(hook_write_home)
        hook_installer.uninstall(hook_write_home)
        assert_retired(hook_write_home)

        original_archive_owned = hook_installer._archive_owned
        for boundary in (1, 2):
            with self.subTest(operation="uninstall-archive", boundary=boundary):
                home = self.base / f"uninstall-archive-interruption-{boundary}"
                write_peer_hooks(home)
                hook_installer.install(home)
                calls = 0

                def interrupt_after_archive(
                    path: Path, install_dir: Path, label: str
                ) -> str | None:
                    nonlocal calls
                    result = original_archive_owned(path, install_dir, label)
                    calls += 1
                    if calls == boundary:
                        raise OSError("injected uninstall archive interruption")
                    return result

                with mock.patch.object(
                    hook_installer,
                    "_archive_owned",
                    side_effect=interrupt_after_archive,
                ):
                    with self.assertRaises(OSError):
                        hook_installer.uninstall(home)
                hook_installer.uninstall(home)
                assert_retired(home)

    def test_user_hook_installer_rejects_aliased_install_directory(self) -> None:
        codex_home = self.base / "alias-codex-home"
        codex_home.mkdir()
        foreign = self.base / "foreign-hook-target"
        foreign.mkdir()
        install_dir = codex_home / "context-canvas-codex"
        try:
            install_dir.symlink_to(foreign, target_is_directory=True)
        except OSError as exc:
            if os.name != "nt":
                self.skipTest(f"directory symlink unavailable: {exc}")
            linked = subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/J", str(install_dir), str(foreign)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if linked.returncode != 0:
                self.skipTest("directory alias fixture is unavailable")

        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                "-I",
                str(HOOK_INSTALLER_SCRIPT),
                "install",
                "--codex-home",
                str(codex_home),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        payload = json.loads(completed.stdout)

        self.assertEqual(completed.returncode, 1, completed.stderr or completed.stdout)
        self.assertFalse(payload["ok"])
        self.assertFalse((foreign / "context_canvas.py").exists())

    def test_manual_cli_init_add_and_show_smoke(self) -> None:
        environment = os.environ.copy()

        def run(*arguments: str) -> dict:
            result = subprocess.run(
                [sys.executable, "-B", "-I", str(SCRIPT), *arguments],
                stdin=subprocess.DEVNULL,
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
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        initialized = run(
            "init",
            "--canvas-id",
            self.canvas_id,
            "--goal",
            "CLI smoke goal",
            "--cwd",
            str(self.base),
        )
        self.assertTrue(initialized["created"])
        added = run(
            "add",
            "--canvas-id",
            self.canvas_id,
            "--kind",
            "verification",
            "--status",
            "done",
            "--summary",
            "CLI smoke verified",
            "--evidence-pointer",
            "receipt.json",
            "--evidence-sha256",
            "c" * 64,
        )
        self.assertEqual(added["node_id"], "N000002")
        shown = run("show", "--canvas-id", self.canvas_id)
        self.assertFalse(shown["raw_evidence_supported"])
        self.assertEqual(len(shown["canvas"]["nodes"]), 2)

        reference_path = self.base / "cli-preview.log"
        reference_path.write_text(
            "CLI first line\r\n"
            + "ordinary CLI noise\n" * 80
            + "ERROR CLI exact preview marker 🙂\r\n"
            + "CLI last line\n",
            encoding="utf-8",
            newline="",
        )
        stored_reference = run(
            "reference-put",
            "--canvas-id",
            self.canvas_id,
            "--summary",
            "CLI explicit preview fixture",
            "--content-file",
            str(reference_path),
        )
        cli_preview = run(
            "reference-preview",
            "--canvas-id",
            self.canvas_id,
            "--reference-id",
            stored_reference["reference_id"],
            "--lens",
            "log-v1",
            "--max-output-bytes",
            "1024",
        )
        self.assertEqual(cli_preview["status"], "preview")
        self.assertTrue(
            any(
                "ERROR CLI exact preview" in item["text"]
                for item in cli_preview["segments"]
            )
        )

    def test_v1_canvas_migrates_in_memory_then_persists_current_schema_on_mutation(self) -> None:
        self.initialize()
        path = self.root / self.canvas_id / "canvas.json"
        current = json.loads(path.read_text(encoding="utf-8"))
        legacy = {
            "version": 1,
            "canvas_id": current["canvas_id"],
            "project_cwd": current["project_cwd"],
            "created_at": current["created_at"],
            "updated_at": current["updated_at"],
            "nodes": [
                {
                    "id": node["id"],
                    "kind": node["kind"],
                    "status": node["status"],
                    "summary": node["summary"],
                    "evidence": node["evidence_refs"][0] if node["evidence_refs"] else None,
                    "created_at": node["created_at"],
                    "updated_at": node["updated_at"],
                }
                for node in current["nodes"]
            ],
        }
        path.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
        legacy_bytes = path.read_bytes()

        loaded = self.store.read(self.canvas_id)

        assert loaded is not None
        self.assertEqual(loaded["version"], canvas.CANVAS_VERSION)
        self.assertEqual(loaded["nodes"][0]["evidence_refs"], [])
        self.assertEqual(loaded["nodes"][0]["depends_on"], [])
        self.assertEqual(path.read_bytes(), legacy_bytes, "read-only restore must not rewrite legacy bytes")

        self.store.add_node(
            self.canvas_id,
            kind="plan",
            status_value="planned",
            summary="Persist the upgraded schema only on an intentional mutation",
        )
        persisted = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(persisted["version"], canvas.CANVAS_VERSION)
        self.assertEqual(persisted["nodes"][-1]["kind"], "plan")

    def test_factual_terminal_node_requires_hash_bound_evidence(self) -> None:
        self.initialize()

        with self.assertRaisesRegex(canvas.CanvasError, "evidence"):
            self.store.add_node(
                self.canvas_id,
                kind="decision",
                status_value="done",
                summary="An unverified decision must not look complete",
            )

        planned = self.store.add_node(
            self.canvas_id,
            kind="plan",
            status_value="planned",
            summary="Plans may remain explicitly nonfactual",
        )
        self.assertEqual(planned["node_id"], "N000002")

    def test_canonical_factual_terminal_state_without_evidence_is_corrupt(self) -> None:
        self.initialize()
        path = self.root / self.canvas_id / "canvas.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["nodes"][0]["status"] = "done"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

        with self.assertRaisesRegex(canvas.CorruptCanvasError, "evidence"):
            self.store.read(self.canvas_id)

    def test_upsert_dependencies_search_mermaid_and_closeout_are_pointer_only(self) -> None:
        self.initialize()
        first = self.store.upsert_node(
            self.canvas_id,
            kind="finding",
            status_value="done",
            summary="Persistent MCP avoids one Python launch per canvas operation",
            evidence_refs=[{"pointer": "benchmarks/mcp.json", "sha256": "d" * 64}],
        )
        second = self.store.upsert_node(
            self.canvas_id,
            kind="verification",
            status_value="verify",
            summary="Codex App and CLI use the same canonical store",
            evidence_refs=[{"pointer": "receipts/integration.json", "sha256": "e" * 64}],
            depends_on=[first["node_id"]],
        )
        updated = self.store.upsert_node(
            self.canvas_id,
            node_id=second["node_id"],
            kind="verification",
            status_value="done",
            summary="Codex App and CLI exercised the same canonical store",
            evidence_refs=[{"pointer": "receipts/integration.json", "sha256": "e" * 64}],
            depends_on=[first["node_id"]],
        )

        self.assertFalse(updated["created"])
        result = self.store.search("persistent mcp", canvas_id=self.canvas_id)
        self.assertEqual(result["skipped_count"], 0)
        self.assertEqual(result["hits"][0]["node_id"], first["node_id"])

        payload = self.store.read(self.canvas_id)
        assert payload is not None
        mermaid = canvas.render_mermaid(payload)
        self.assertIn(f"{first['node_id']} --> {second['node_id']}", mermaid)
        self.assertNotIn("raw evidence", mermaid.lower())

        closeout = self.store.closeout(self.canvas_id, write=False)
        self.assertIsNone(closeout["export_path"])
        self.assertIn("receipts/integration.json", closeout["closeout"])
        self.assertIn("sha256=" + ("e" * 64), closeout["closeout"])
        self.assertFalse(closeout["raw_evidence_supported"])

    def test_search_skips_corrupt_canvas_and_never_reads_evidence_targets(self) -> None:
        self.initialize()
        self.store.add_node(
            self.canvas_id,
            kind="finding",
            status_value="done",
            summary="Needle remains searchable from bounded metadata",
            evidence_pointer="missing/needle-evidence.txt",
            evidence_sha256="f" * 64,
        )
        corrupt_id = canvas.derive_canvas_id("corrupt-search")
        self.store.initialize(corrupt_id, goal="Corrupt search fixture")
        corrupt_path = self.root / corrupt_id / "canvas.json"
        corrupt_path.write_text("{not-json", encoding="utf-8")

        result = self.store.search("needle")

        self.assertEqual(result["skipped_count"], 1)
        self.assertEqual(result["skipped_canvases"][0]["canvas_id"], corrupt_id)
        self.assertEqual(len(result["hits"]), 1)
        self.assertFalse((self.base / "missing" / "needle-evidence.txt").exists())

    def test_mcp_stdio_server_exposes_bounded_map_reference_and_snapshot_tools(self) -> None:
        self.assertTrue(MCP_SCRIPT.is_file())
        captured = canvas.SnapshotStore(root=self.root).capture_post_tool_use(
            {
                "session_id": self.session_id,
                "turn_id": "turn-mcp-snapshot",
                "transcript_path": None,
                "cwd": str(self.base),
                "hook_event_name": "PostToolUse",
                "model": "gpt-5.6-sol",
                "permission_mode": "default",
                "tool_name": "mcp__web__open",
                "tool_use_id": "call-mcp-snapshot",
                "tool_input": {"url": "https://example.invalid/mcp-snapshot"},
                "tool_response": {"text": "MCP explicit bounded snapshot body"},
            }
        )
        process = subprocess.Popen(
            [sys.executable, "-B", "-I", str(MCP_SCRIPT)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=os.environ.copy(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        assert process.stdin is not None and process.stdout is not None

        def request(payload: dict) -> dict:
            process.stdin.write(json.dumps(payload) + "\n")
            process.stdin.flush()
            line = process.stdout.readline()
            self.assertTrue(line, "MCP server closed stdout before replying")
            return json.loads(line)

        try:
            initialized = request(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {},
                        "clientInfo": {"name": "test", "version": "1"},
                    },
                }
            )
            self.assertEqual(initialized["result"]["serverInfo"]["name"], "context-canvas-codex")
            self.assertEqual(initialized["result"]["serverInfo"]["version"], "0.10.0")
            self.assertIn("canvas_open(goal) proactively", initialized["result"]["instructions"])
            self.assertIn("trusted hook", initialized["result"]["instructions"])
            process.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
            process.stdin.flush()

            resources = request(
                {"jsonrpc": "2.0", "id": 2, "method": "resources/list", "params": {}}
            )
            self.assertEqual(resources["result"], {"resources": []})
            templates = request(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "resources/templates/list",
                    "params": {},
                }
            )
            self.assertEqual(templates["result"], {"resourceTemplates": []})

            listed = request({"jsonrpc": "2.0", "id": 4, "method": "tools/list", "params": {}})
            names = {item["name"] for item in listed["result"]["tools"]}
            self.assertTrue({"canvas_open", "canvas_focus", "canvas_record", "canvas_handoff",
                             "canvas_submit", "canvas_review"} <= names)
            self.assertTrue(
                {
                    "canvas_start",
                    "canvas_brief",
                    "canvas_reflect",
                    "canvas_continue",
                    "canvas_list",
                    "canvas_upsert_node",
                    "canvas_read",
                    "canvas_search",
                    "canvas_closeout",
                    "snapshot_list",
                    "snapshot_read",
                    "snapshot_capture_next",
                    "snapshot_capture_cancel",
                    "snapshot_pin",
                    "snapshot_gc",
                    "reference_put",
                    "reference_read",
                    "reference_search",
                    "reference_preview",
                    "reference_delete",
                }
                <= names
            )
            capture_tool = next(
                item
                for item in listed["result"]["tools"]
                if item["name"] == "snapshot_capture_next"
            )
            self.assertIn("tool_name", capture_tool["inputSchema"]["required"])
            self.assertEqual(
                capture_tool["inputSchema"]["properties"]["tool_name"]["minLength"], 1
            )
            for request_id, arguments in (
                (41, {"canvas_id": self.canvas_id}),
                (42, {"canvas_id": self.canvas_id, "tool_name": ""}),
            ):
                rejected_capture = request(
                    {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "method": "tools/call",
                        "params": {
                            "name": "snapshot_capture_next",
                            "arguments": arguments,
                        },
                    }
                )
                self.assertTrue(rejected_capture["result"]["isError"])
            self.assertFalse(
                canvas.CaptureRequestStore(root=self.root).cancel(self.canvas_id)[
                    "cancelled"
                ]
            )

            started = request(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": "canvas_start",
                        "arguments": {
                            "canvas_id": self.canvas_id,
                            "goal": "MCP parity smoke",
                            "cwd": str(self.base),
                        },
                    },
                }
            )
            self.assertFalse(started["result"]["isError"])
            self.assertTrue(started["result"]["structuredContent"]["created"])

            read = request(
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {"name": "canvas_read", "arguments": {"canvas_id": self.canvas_id}},
                }
            )
            self.assertFalse(read["result"]["structuredContent"]["raw_evidence_supported"])

            snapshot_list = request(
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {
                        "name": "snapshot_list",
                        "arguments": {"canvas_id": self.canvas_id, "limit": 10},
                    },
                }
            )
            listed_snapshot = snapshot_list["result"]["structuredContent"]["events"][0]
            self.assertEqual(listed_snapshot["event_id"], captured["event_id"])
            self.assertNotIn("payload", listed_snapshot)
            snapshot_read = request(
                {
                    "jsonrpc": "2.0",
                    "id": 8,
                    "method": "tools/call",
                    "params": {
                        "name": "snapshot_read",
                        "arguments": {
                            "canvas_id": self.canvas_id,
                            "event_id": captured["event_id"],
                        },
                    },
                }
            )
            manifest_result = snapshot_read["result"]["structuredContent"]
            self.assertNotIn("payload", manifest_result)
            self.assertNotIn(
                "MCP explicit bounded snapshot body",
                json.dumps(manifest_result, ensure_ascii=False),
            )
            snapshot_payload = request(
                {
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "tools/call",
                    "params": {
                        "name": "snapshot_read",
                        "arguments": {
                            "canvas_id": self.canvas_id,
                            "event_id": captured["event_id"],
                            "include_payload": True,
                            "offset": 0,
                            "max_bytes": 4096,
                        },
                    },
                }
            )
            payload_result = snapshot_payload["result"]["structuredContent"]
            self.assertIn("MCP explicit bounded snapshot body", payload_result["payload_chunk"])
            self.assertTrue(payload_result["eof"])

            reference_put = request(
                {
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "tools/call",
                    "params": {
                        "name": "reference_put",
                        "arguments": {
                            "canvas_id": self.canvas_id,
                            "summary": "MCP native reference",
                            "content": (
                                "Native reference NEEDLE\n"
                                + "".join(
                                    (
                                        ("ordinary escaped noise \\\" \\\\ line\n" * 5)
                                        + f"ERROR item {index} \\\"quoted\\\" \\\\ path 🙂\n"
                                        + ("ordinary escaped tail \\\" \\\\ line\n" * 5)
                                    )
                                    for index in range(40)
                                )
                            ),
                            "source": "mcp-parity-test",
                        },
                    },
                }
            )
            stored_reference = reference_put["result"]["structuredContent"]
            self.assertTrue(stored_reference["created"])
            reference_read = request(
                {
                    "jsonrpc": "2.0",
                    "id": 11,
                    "method": "tools/call",
                    "params": {
                        "name": "reference_read",
                        "arguments": {
                            "canvas_id": self.canvas_id,
                            "reference_id": stored_reference["reference_id"],
                            "max_bytes": 128,
                        },
                    },
                }
            )
            self.assertIn(
                "Native reference NEEDLE",
                reference_read["result"]["structuredContent"]["chunk"],
            )
            reference_search = request(
                {
                    "jsonrpc": "2.0",
                    "id": 12,
                    "method": "tools/call",
                    "params": {
                        "name": "reference_search",
                        "arguments": {"canvas_id": self.canvas_id, "query": "needle"},
                    },
                }
            )
            search_result = reference_search["result"]["structuredContent"]
            self.assertEqual(
                search_result["hits"][0]["reference_id"],
                stored_reference["reference_id"],
            )
            self.assertEqual(
                search_result["hits"][0]["read_hint"]["source"]["content_sha256"],
                stored_reference["content_sha256"],
            )
            self.assertLess(
                len(json.dumps(reference_search, ensure_ascii=False).encode("utf-8")),
                1024 * 1024,
            )
            reference_preview = request(
                {
                    "jsonrpc": "2.0",
                    "id": 13,
                    "method": "tools/call",
                    "params": {
                        "name": "reference_preview",
                        "arguments": {
                            "canvas_id": self.canvas_id,
                            "reference_id": stored_reference["reference_id"],
                            "lens": "log-v1",
                            "max_output_bytes": 8192,
                        },
                    },
                }
            )
            preview_result = reference_preview["result"]["structuredContent"]
            self.assertEqual(preview_result["status"], "preview")
            self.assertLessEqual(len(preview_result["segments"]), 24)
            self.assertLessEqual(preview_result["serialized_bytes"], 8192)
            self.assertNotIn("preview", preview_result)
            self.assertLess(
                len(json.dumps(reference_preview, ensure_ascii=False).encode("utf-8")),
                1024 * 1024,
            )
            reference_delete = request(
                {
                    "jsonrpc": "2.0",
                    "id": 14,
                    "method": "tools/call",
                    "params": {
                        "name": "reference_delete",
                        "arguments": {
                            "canvas_id": self.canvas_id,
                            "reference_id": stored_reference["reference_id"],
                        },
                    },
                }
            )
            self.assertTrue(reference_delete["result"]["structuredContent"]["deleted"])
            snapshot_pin = request(
                {
                    "jsonrpc": "2.0",
                    "id": 15,
                    "method": "tools/call",
                    "params": {
                        "name": "snapshot_pin",
                        "arguments": {
                            "sha256": captured["sha256"],
                            "reason": "MCP bounded pin smoke",
                        },
                    },
                }
            )
            self.assertTrue(snapshot_pin["result"]["structuredContent"]["pinned"])
            snapshot_gc = request(
                {
                    "jsonrpc": "2.0",
                    "id": 16,
                    "method": "tools/call",
                    "params": {"name": "snapshot_gc", "arguments": {}},
                }
            )
            self.assertFalse(snapshot_gc["result"]["structuredContent"]["apply"])
        finally:
            if process.stdin is not None:
                process.stdin.close()
            process.wait(timeout=20)
            stderr = process.stderr.read() if process.stderr is not None else ""
            if process.stdout is not None:
                process.stdout.close()
            if process.stderr is not None:
                process.stderr.close()
            if process.returncode != 0:
                self.fail(f"MCP server exited {process.returncode}: {stderr}")


class ContextCanvasSnapshotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="context-canvas-snapshot-test-")
        self.base = Path(self.temp.name)
        self.root = self.base / "data"
        self.environment = mock.patch.dict(
            os.environ,
            {
                canvas.TEST_MODE_ENV: "1",
                canvas.TEST_ROOT_ENV: str(self.root),
            },
            clear=False,
        )
        self.environment.start()
        self.session_id = "thread-snapshot-alpha"
        self.canvas_id = canvas.derive_canvas_id(self.session_id)
        self.snapshots = (
            canvas.SnapshotStore(root=self.root) if hasattr(canvas, "SnapshotStore") else None
        )

    def tearDown(self) -> None:
        self.environment.stop()
        self.temp.cleanup()

    def hook_payload(
        self,
        *,
        tool_use_id: str = "call-001",
        tool_name: str = "mcp__web__open",
        response: object | None = None,
    ) -> dict:
        return {
            "session_id": self.session_id,
            "turn_id": "turn-001",
            "transcript_path": None,
            "cwd": str(self.base),
            "hook_event_name": "PostToolUse",
            "model": "gpt-5.6-sol",
            "permission_mode": "default",
            "tool_name": tool_name,
            "tool_use_id": tool_use_id,
            "tool_input": {"url": "https://example.invalid/snapshot"},
            "tool_response": response
            if response is not None
            else {"status": 200, "text": "完整歷史資料"},
        }

    def test_snapshot_codec_redacts_recursively_and_round_trips_data_urls(self) -> None:
        sensitive_value = "CODEC_" + "SECRET_123456789"
        binary = b"\x00codec-blob\xff"
        data_url = "data:application/octet-stream;base64," + base64.b64encode(binary).decode(
            "ascii"
        )
        sanitized, redactions, blobs, references = canvas._sanitize_snapshot_payload(
            {
                "schema": canvas.SNAPSHOT_OBJECT_SCHEMA,
                "tool_input": {
                    "author" + "ization": "Bearer " + sensitive_value,
                    "nested": ["Bearer " + sensitive_value, {"image": data_url}],
                },
                "tool_response": None,
            }
        )
        sanitized["blob_references"] = references
        self.assertEqual(redactions, 2)
        self.assertNotIn(sensitive_value, json.dumps(sanitized, ensure_ascii=False))
        self.assertEqual(len(blobs), 1)
        digest, blob = next(iter(blobs.items()))
        self.assertEqual(digest, canvas.hashlib.sha256(binary).hexdigest())
        self.assertEqual(blob["media_type"], "application/octet-stream")
        self.assertEqual(blob["bytes"], binary)
        self.assertEqual(blob["content_policy"], "opaque-uninspected")
        rehydrated = canvas._rehydrate_snapshot_payload(
            sanitized, lambda requested: blobs[requested]["bytes"]
        )
        self.assertEqual(rehydrated["tool_input"]["nested"][1]["image"], data_url)
        uppercase_reference = json.loads(json.dumps(sanitized))
        uppercase_reference["blob_references"][0]["sha256"] = digest.upper()
        with self.assertRaises(canvas.CanvasError):
            canvas._rehydrate_snapshot_payload(
                uppercase_reference, lambda requested: blobs[requested]["bytes"]
            )
        with self.assertRaises(canvas.CorruptCanvasError):
            canvas.SnapshotStore._blob_descriptors(uppercase_reference)
        first = canvas._canonical_snapshot_bytes(sanitized)
        second = canvas._canonical_snapshot_bytes(dict(reversed(list(sanitized.items()))))
        self.assertEqual(first, second)

    def test_snapshot_blob_provenance_preserves_literal_marker_shaped_json(self) -> None:
        binary = b"literal-marker-collision"
        digest = hashlib.sha256(binary).hexdigest()
        data_url = "data:application/octet-stream;base64," + base64.b64encode(
            binary
        ).decode("ascii")
        literal = {
            "$snapshot_blob": {
                "sha256": digest,
                "media_type": "application/octet-stream",
                "byte_length": len(binary),
                "content_policy": "opaque-uninspected",
            }
        }
        captured_at = datetime(2026, 8, 18, tzinfo=timezone.utc)
        captured = self.snapshots.capture_post_tool_use(
            self.hook_payload(
                tool_use_id="call-literal-marker-collision",
                response={"literal": literal, "attachment": data_url},
            ),
            retention_days=1,
            now=captured_at,
        )

        event = self.snapshots.read_event(
            self.canvas_id, captured["event_id"], include_payload=True
        )
        self.assertEqual(event["payload"]["tool_response"]["literal"], literal)
        self.assertEqual(event["payload"]["tool_response"]["attachment"], data_url)

        export_path = self.base / "literal-marker-collision.json"
        self.snapshots.export_event(
            self.canvas_id, captured["event_id"], output_path=export_path
        )
        exported = json.loads(export_path.read_text(encoding="utf-8"))
        self.assertEqual(exported["tool_response"]["literal"], literal)
        self.assertEqual(exported["tool_response"]["attachment"], data_url)

        self.snapshots.pin(
            captured["sha256"],
            canvas_id=self.canvas_id,
            node_id="N000002",
            reason="literal provenance regression",
        )
        gc_result = self.snapshots.gc(
            now=captured_at + timedelta(days=2), apply=True
        )
        self.assertNotIn(digest, gc_result["candidate_blobs"])
        self.assertEqual(
            self.snapshots.read_event(
                self.canvas_id, captured["event_id"], include_payload=True
            )["payload"]["tool_response"]["literal"],
            literal,
        )

    def test_legacy_blob_markers_fail_closed_while_markerless_payloads_remain_readable(self) -> None:
        markerless = {
            "schema": canvas.LEGACY_SNAPSHOT_OBJECT_SCHEMA,
            "tool_input": {"ordinary": "value"},
            "tool_response": None,
        }
        self.assertEqual(
            canvas._rehydrate_snapshot_payload(markerless, lambda _: b""), markerless
        )

        legacy_blob = {
            "schema": canvas.LEGACY_SNAPSHOT_OBJECT_SCHEMA,
            "tool_input": {
                "attachment": {
                    "$snapshot_blob": {
                        "sha256": "a" * 64,
                        "media_type": "application/octet-stream",
                        "byte_length": 1,
                        "content_policy": "opaque-uninspected",
                    }
                }
            },
            "tool_response": None,
        }
        with self.assertRaisesRegex(
            canvas.CorruptCanvasError, "provenance is ambiguous"
        ):
            canvas._rehydrate_snapshot_payload(legacy_blob, lambda _: b"x")

    def test_textual_data_url_is_redacted_before_blob_persistence(self) -> None:
        sensitive_value = "DATA_URL_" + "TOKEN_123456789"
        raw_text = "api" + "_key=" + sensitive_value
        quoted_json = json.dumps(
            {
                "api" + "_key": sensitive_value,
                "author" + "ization": "Bearer " + sensitive_value,
            },
            separators=(",", ":"),
        )
        fixtures = [
            "data:text/plain;charset=utf-8;base64,"
            + base64.b64encode(raw_text.encode("utf-8")).decode("ascii"),
            "data:application/json;charset=utf-8,"
            + "api_key%3D"
            + sensitive_value,
            "data:application/json;charset=utf-8,"
            + canvas._percent_encode_parameter(quoted_json),
        ]

        for index, data_url in enumerate(fixtures):
            with self.subTest(index=index):
                captured = self.snapshots.capture_post_tool_use(
                    self.hook_payload(
                        tool_use_id=f"call-text-data-{index}",
                        response={"attachment": data_url},
                    )
                )
                event = self.snapshots.read_event(
                    self.canvas_id, captured["event_id"], include_payload=True
                )
                self.assertGreaterEqual(event["manifest"]["redaction_count"], 1)
                descriptor = event["manifest"]["blobs"][0]
                self.assertEqual(descriptor["content_policy"], "text-redacted")
                blob_path = next(
                    path
                    for path in (self.root / "_snapshots" / "blobs" / "sha256").rglob(
                        f"{descriptor['sha256']}.bin.gz"
                    )
                )
                blob_bytes = canvas._read_gzip_bounded(
                    blob_path,
                    maximum_bytes=canvas.MAX_SNAPSHOT_OBJECT_BYTES,
                    label="test snapshot blob",
                )
                self.assertNotIn(sensitive_value.encode("utf-8"), blob_bytes)
                self.assertIn(b"[REDACTED]", blob_bytes)
                restored = event["payload"]["tool_response"]["attachment"]
                self.assertIn(";charset=utf-8;base64,", restored)
                decoded = base64.b64decode(restored.split(",", 1)[1])
                self.assertNotIn(sensitive_value.encode("utf-8"), decoded)
                self.assertIn(b"[REDACTED]", decoded)
                export_path = self.base / f"text-data-{index}.json"
                self.snapshots.export_event(
                    self.canvas_id, captured["event_id"], output_path=export_path
                )
                self.assertNotIn(
                    sensitive_value.encode("utf-8"), export_path.read_bytes()
                )

    def test_quoted_text_secret_assignments_are_redacted_before_storage(self) -> None:
        sensitive_value = "QUOTED_" + "TOKEN_123456789"
        quoted_json = json.dumps(
            {
                "api" + "_key": sensitive_value,
                "pass" + "word": "escaped-quote-\\\"-" + sensitive_value,
            },
            separators=(",", ":"),
        )
        captured = self.snapshots.capture_post_tool_use(
            self.hook_payload(
                tool_use_id="call-quoted-secret",
                response={"text": quoted_json},
            )
        )
        event = self.snapshots.read_event(
            self.canvas_id, captured["event_id"], include_payload=True
        )
        self.assertGreaterEqual(event["manifest"]["redaction_count"], 2)
        self.assertNotIn(
            sensitive_value,
            event["payload"]["tool_response"]["text"],
        )
        export_path = self.base / "quoted-secret.json"
        self.snapshots.export_event(
            self.canvas_id, captured["event_id"], output_path=export_path
        )
        self.assertNotIn(sensitive_value.encode("utf-8"), export_path.read_bytes())
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertNotIn(sensitive_value.encode("utf-8"), path.read_bytes())

    def test_suffix_qualified_text_keys_share_structured_secret_classifier(self) -> None:
        sensitive_value = "SUFFIX_" + "TOKEN_123456789"
        protected_keys = [
            "my_api_key",
            "database-password",
            "serviceAccessToken",
            "session.cookie",
            "custom-secret",
            "tenant/privateKey",
            "legacyPwd",
            "proxyAuthorization",
        ]
        self.assertTrue(all(canvas._snapshot_secret_key(key) for key in protected_keys))
        quoted_text = json.dumps(
            {key: sensitive_value for key in protected_keys},
            separators=(",", ":"),
        )
        data_url = (
            "data:application/json;charset=utf-8,"
            + canvas._percent_encode_parameter(quoted_text)
        )
        semantic_encodings = [
            "service%5Faccess%5Ftoken" + "=" + sensitive_value,
            "access_token[]" + "=" + sensitive_value,
            '{"api\\u005fkey":"' + sensitive_value + '"}',
            '{\\"database_password\\":\\"' + sensitive_value + '\\"}',
            "service%5Faccess%5Ftoken%3D" + sensitive_value,
        ]
        payload = self.hook_payload(
            tool_use_id="call-suffix-keys",
            response={
                "text": quoted_text,
                "attachment": data_url,
                "semantic_encodings": semantic_encodings,
            },
        )
        payload["tool_input"] = {
            "url": (
                "https://example.invalid/?foo=bar&service%5Faccess%5Ftoken"
                + "="
                + sensitive_value
            )
        }
        captured = self.snapshots.capture_post_tool_use(payload)
        event = self.snapshots.read_event(
            self.canvas_id, captured["event_id"], include_payload=True
        )
        self.assertNotIn(
            sensitive_value,
            json.dumps(event["payload"], ensure_ascii=False),
        )
        self.assertNotIn(sensitive_value, event["manifest"]["source_identity"])
        export_path = self.base / "suffix-qualified-secret.json"
        self.snapshots.export_event(
            self.canvas_id, captured["event_id"], output_path=export_path
        )
        self.assertNotIn(sensitive_value.encode("utf-8"), export_path.read_bytes())
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertNotIn(sensitive_value.encode("utf-8"), path.read_bytes())

    def test_semantic_key_encodings_never_persist_across_capture_export_and_gc(self) -> None:
        sensitive_value = "SEMANTIC_" + "SECRET_123456789"
        secondary_value = "SECONDARY_" + "SECRET_987654321"
        encoded_keys = [
            "database%2Dpassword",
            "service%5Faccess%5Ftoken",
            "service%5faccess%5ftoken",
            "service+access+token",
            "access_token[]",
            "headers[api_key]",
            "credentials[password]",
            "tokens[0][access_token]",
            "token[0]",
            "authorization[1]",
            "password[0]",
            "access_token%3X",
            "api%ZZkey",
            "pass%Gword",
            "private%key",
            "authori%ZZzation",
            "coo%ZZkie",
        ]
        query = "&".join(
            [
                "safe_neighbor=SAFE_QUERY_VALUE",
                *[key + "=" + sensitive_value for key in encoded_keys],
                "public_tokenizer=SAFE_TOKENIZER_VALUE",
            ]
        )
        unicode_escaped_json = (
            '{"api\\u005fkey":' + json.dumps(sensitive_value) + "}"
        )
        escaped_wrapper = json.dumps(
            {"database_password": sensitive_value}, separators=(",", ":")
        ).replace('"', '\\"')
        bracket_assignment = "headers[api_key]" + "=" + sensitive_value
        mixed_assignment = (
            "api_key"
            + "="
            + sensitive_value
            + ";service%5Faccess%5Ftoken%3D"
            + secondary_value
        )
        mixed_bearer = (
            "Bearer FIXTUREVALUE123 "
            + "service%5Faccess%5Ftoken%3D"
            + secondary_value
        )
        stray_percent_mixed = (
            "discount 50% service%5Faccess%5Ftoken%3D" + secondary_value
        )
        invalid_byte_percent_mixed = (
            "opaque%FF service%5Faccess%5Ftoken%3D" + secondary_value
        )
        double_encoded_mixed = (
            "service%255Faccess%255Ftoken%253D" + secondary_value
        )
        semantic_values = [
            key + "=" + sensitive_value for key in encoded_keys
        ] + [
            unicode_escaped_json,
            escaped_wrapper,
            bracket_assignment,
            mixed_assignment,
            mixed_bearer,
            stray_percent_mixed,
            invalid_byte_percent_mixed,
            double_encoded_mixed,
        ]
        data_urls = [
            "data:application/json;charset=utf-8,"
            + canvas._percent_encode_parameter(unicode_escaped_json),
            "data:text/plain;charset=utf-8;base64,"
            + base64.b64encode(escaped_wrapper.encode("utf-8")).decode("ascii"),
            "data:text/plain;charset=utf-8;base64,"
            + base64.b64encode(bracket_assignment.encode("utf-8")).decode("ascii"),
            "data:text/plain;charset=utf-8;base64,"
            + base64.b64encode(mixed_bearer.encode("utf-8")).decode("ascii"),
            "data:text/plain;charset=utf-8;base64,"
            + base64.b64encode(stray_percent_mixed.encode("utf-8")).decode("ascii"),
        ]
        payload = self.hook_payload(
            tool_use_id="call-semantic-key-encodings",
            response={
                "semantic_values": semantic_values,
                "attachments": data_urls,
                "structured_keys": {
                    ("api" + "%5F" + "key"): sensitive_value,
                    ("api" + "%ZZ" + "key"): sensitive_value,
                    ("token" + "[0]"): secondary_value,
                },
            },
        )
        payload["tool_input"] = {"url": "https://example.invalid/?" + query}
        captured_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        captured = self.snapshots.capture_post_tool_use(
            payload, retention_days=1, now=captured_at
        )
        event = self.snapshots.read_event(
            self.canvas_id, captured["event_id"], include_payload=True
        )
        serialized = json.dumps(event, ensure_ascii=False).encode("utf-8")
        for forbidden in (sensitive_value, secondary_value):
            self.assertNotIn(forbidden.encode("utf-8"), serialized)
        sanitized_url = event["payload"]["tool_input"]["url"]
        self.assertIn("safe_neighbor=SAFE_QUERY_VALUE", sanitized_url)
        self.assertIn("public_tokenizer=SAFE_TOKENIZER_VALUE", sanitized_url)
        self.assertNotIn(sensitive_value, event["manifest"]["source_identity"])

        export_path = self.base / "semantic-key-encodings.json"
        self.snapshots.export_event(
            self.canvas_id, captured["event_id"], output_path=export_path
        )
        for forbidden in (sensitive_value, secondary_value):
            self.assertNotIn(forbidden.encode("utf-8"), export_path.read_bytes())
        preview = self.snapshots.gc(
            now=captured_at + timedelta(days=2), apply=False
        )
        self.assertIn(
            {"canvas_id": self.canvas_id, "event_id": captured["event_id"]},
            preview["candidate_events"],
        )
        for path in self.root.rglob("*"):
            if not path.is_file():
                continue
            content = path.read_bytes()
            if path.suffix == ".gz":
                content = canvas.gzip.decompress(content)
            for forbidden in (sensitive_value, secondary_value):
                self.assertNotIn(forbidden.encode("utf-8"), content, str(path))

    def test_semantic_key_encoding_controls_preserve_safe_neighbors(self) -> None:
        controls = [
            "https://example.invalid/?safe_neighbor=SAFE&public_tokenizer=VALUE",
            "headers[accessibility]" + "=" + "public",
            "monkey" + "=" + "banana",
            json.dumps({"api_version": "v1", "tokenizer": "public"}),
        ]
        for control in controls:
            with self.subTest(control=control):
                self.assertEqual(canvas._redact_snapshot_text(control), (control, 0))

    def test_representation_fixed_point_survives_unrelated_percent_text(self) -> None:
        protected_value = "FIXED_POINT_" + "SECRET_123456789"
        fixtures = [
            "discount 50% service%5Faccess%5Ftoken%3D" + protected_value,
            "opaque%FF service%5Faccess%5Ftoken%3D" + protected_value,
            "service%255Faccess%255Ftoken%253D" + protected_value,
        ]
        for fixture in fixtures:
            with self.subTest(fixture=fixture):
                redacted, redaction_count = canvas._redact_snapshot_text(fixture)
                self.assertGreaterEqual(redaction_count, 1)
                self.assertNotIn(protected_value, redacted)

        for key in ("api%5Fkey", "api%ZZkey", "token[0]", "authorization[1]"):
            with self.subTest(key=key):
                sanitized, redaction_count, blobs, references = (
                    canvas._sanitize_snapshot_payload({key: protected_value})
                )
                self.assertEqual(sanitized[key], "[REDACTED]")
                self.assertEqual(redaction_count, 1)
                self.assertEqual(blobs, {})
                self.assertEqual(references, [])

    def test_redacted_mime_parameters_round_trip_and_do_not_poison_gc(self) -> None:
        captured_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        named_secret = "MIME_" + "TOKEN_123456789"
        patterned_secret = "github" + "_pat_" + "FIXTURETOKEN123456789"
        prefixed_secret = "ghp" + "_FIXTURETOKEN123456789"
        suffixed_secret = "sk" + "-FIXTURETOKEN123456789"
        embedded_secret = "xoxb" + "-FIXTURETOKEN123456789"
        fixtures = [
            (
                named_secret,
                "data:text/plain;"
                + ("api" + "_key")
                + "="
                + named_secret
                + ",hello",
            ),
            (
                patterned_secret,
                "data:text/plain;label=" + patterned_secret + ",hello",
            ),
            (
                prefixed_secret,
                "data:text/plain;label=x-" + prefixed_secret + ",hello",
            ),
            (
                suffixed_secret,
                "data:text/plain;label=" + suffixed_secret + ".suffix,hello",
            ),
            (
                embedded_secret,
                "data:text/plain;label=prefix-"
                + embedded_secret
                + ".tail,hello",
            ),
        ]
        captured_events: list[dict] = []
        for index, (secret, data_url) in enumerate(fixtures):
            with self.subTest(index=index):
                captured = self.snapshots.capture_post_tool_use(
                    self.hook_payload(
                        tool_use_id=f"call-mime-redaction-{index}",
                        response={"attachment": data_url},
                    ),
                    retention_days=1,
                    now=captured_at,
                )
                captured_events.append(captured)
                event = self.snapshots.read_event(
                    self.canvas_id, captured["event_id"], include_payload=True
                )
                self.assertGreaterEqual(event["manifest"]["redaction_count"], 1)
                descriptor = event["manifest"]["blobs"][0]
                self.assertIn("=%5BREDACTED%5D", descriptor["media_type"])
                restored = event["payload"]["tool_response"]["attachment"]
                self.assertIn("=%5BREDACTED%5D;base64,", restored)
                self.assertNotIn(secret, restored)
                export_path = self.base / f"mime-redaction-{index}.json"
                self.snapshots.export_event(
                    self.canvas_id, captured["event_id"], output_path=export_path
                )
                self.assertNotIn(secret.encode("utf-8"), export_path.read_bytes())

        preview = self.snapshots.gc(
            now=captured_at + timedelta(days=2), apply=False
        )
        self.assertEqual(preview["candidate_event_count"], len(captured_events))
        self.assertEqual(
            {item["event_id"] for item in preview["candidate_events"]},
            {item["event_id"] for item in captured_events},
        )
        for path in self.root.rglob("*"):
            if path.is_file():
                for secret, _ in fixtures:
                    self.assertNotIn(secret.encode("utf-8"), path.read_bytes())

    def test_malformed_or_unsupported_data_url_aborts_whole_capture(self) -> None:
        fixtures = [
            "data:text/plain;charset=\"utf-8\",secret",
            "data:text/plain;base64;charset=utf-8,c2VjcmV0",
            "data:text/plain,secret%ZZ",
            "data:;base64,%%%",
        ]
        for index, data_url in enumerate(fixtures):
            with self.subTest(index=index):
                with self.assertRaises(canvas.CanvasError):
                    self.snapshots.capture_post_tool_use(
                        self.hook_payload(
                            tool_use_id=f"call-invalid-data-{index}",
                            response={"attachment": data_url},
                        )
                    )
        snapshot_root = self.root / "_snapshots"
        self.assertFalse(
            snapshot_root.exists()
            and any(
                path.is_file()
                for child in ("events", "objects", "blobs")
                for path in (snapshot_root / child).rglob("*")
            )
        )

    def test_full_sanitized_round_trip_extracts_blob_and_never_persists_secret(self) -> None:
        sensitive_value = "TEST_" + "TOKEN_DO_NOT_STORE_123456789"
        binary = b"\x00snapshot-image\xff"
        data_url = "data:image/png;base64," + base64.b64encode(binary).decode("ascii")
        payload = self.hook_payload(
            response={
                "text": "完整歷史資料",
                "author" + "ization": "Bearer " + sensitive_value,
                "nested": [data_url, {"pass" + "word": sensitive_value}],
            }
        )
        captured = self.snapshots.capture_post_tool_use(payload)

        self.assertEqual(captured["capture_status"], "stored")
        self.assertRegex(captured["snapshot_uri"], r"^snapshot://sha256/[0-9a-f]{64}$")
        event = self.snapshots.read_event(
            self.canvas_id, captured["event_id"], include_payload=True
        )
        self.assertFalse(event["manifest"]["truncated"])
        self.assertEqual(event["manifest"]["fidelity"], "codex-post-tool-use-model-facing")
        self.assertEqual(
            event["manifest"]["sensitivity_class"], "sanitized-with-opaque-media"
        )
        self.assertGreaterEqual(event["manifest"]["redaction_count"], 2)
        self.assertEqual(event["payload"]["tool_response"]["text"], "完整歷史資料")
        self.assertEqual(event["payload"]["tool_response"]["nested"][0], data_url)
        exported_path = self.base / "exported-snapshot.json"
        exported = self.snapshots.export_event(
            self.canvas_id, captured["event_id"], output_path=exported_path
        )
        self.assertEqual(Path(exported["output_path"]), exported_path)
        exported_payload = json.loads(exported_path.read_text(encoding="utf-8"))
        self.assertEqual(exported_payload["tool_response"]["nested"][0], data_url)
        self.assertNotIn(sensitive_value, exported_path.read_text(encoding="utf-8"))
        cli_export_path = self.base / "cli-exported-snapshot.json"
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                "-I",
                str(SCRIPT),
                "snapshot-export",
                "--canvas-id",
                self.canvas_id,
                "--event-id",
                captured["event_id"],
                "--output",
                str(cli_export_path),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=os.environ.copy(),
            timeout=30,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            if os.name == "nt"
            else 0,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            json.loads(cli_export_path.read_text(encoding="utf-8")), exported_payload
        )
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertNotIn(sensitive_value.encode("utf-8"), path.read_bytes(), path)

    def test_content_addressed_dedupe_and_event_idempotency(self) -> None:
        first_payload = self.hook_payload(response={"text": "same result"})
        first = self.snapshots.capture_post_tool_use(first_payload)
        repeated = self.snapshots.capture_post_tool_use(first_payload)
        second_payload = self.hook_payload(
            tool_use_id="call-002", response={"text": "same result"}
        )
        second = self.snapshots.capture_post_tool_use(second_payload)

        self.assertEqual(first["event_id"], repeated["event_id"])
        self.assertEqual(first["sha256"], repeated["sha256"])
        self.assertFalse(first["deduplicated"])
        self.assertTrue(repeated["deduplicated"])
        self.assertNotEqual(first["event_id"], second["event_id"])
        self.assertEqual(first["sha256"], second["sha256"])
        objects = list((self.root / "_snapshots" / "objects" / "sha256").rglob("*.json.gz"))
        self.assertEqual(len(objects), 1)

    def test_warm_snapshot_capture_revalidates_private_root_acl_once(self) -> None:
        self.snapshots.capture_post_tool_use(
            self.hook_payload(tool_use_id="call-acl-prime", response={"text": "prime"})
        )
        canvas._ACL_VERIFICATION_CACHE.clear()
        with mock.patch.object(
            canvas, "_verify_directory_acl", wraps=canvas._verify_directory_acl
        ) as verify_acl:
            self.snapshots.capture_post_tool_use(
                self.hook_payload(
                    tool_use_id="call-acl-warm", response={"text": "warm"}
                )
            )
        self.assertEqual(verify_acl.call_count, 1)
        self.assertEqual(verify_acl.call_args.args[0], self.root)

    def test_context_canvas_tool_capture_is_metadata_only(self) -> None:
        captured = self.snapshots.capture_post_tool_use(
            self.hook_payload(
                tool_name="mcp__context-canvas__canvas_read",
                response={"text": "must not recursively snapshot"},
            )
        )
        self.assertEqual(captured["capture_status"], "metadata_only")
        self.assertIsNone(captured["sha256"])
        event = self.snapshots.read_event(self.canvas_id, captured["event_id"])
        self.assertEqual(event["manifest"]["capture_policy"], "metadata_only_self")
        self.assertNotIn("payload", event)

    def test_pin_preserves_expired_object_while_gc_removes_unpinned_object(self) -> None:
        captured_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        pinned_binary = b"pinned-transitive-blob"
        pinned_data_url = "data:application/octet-stream;base64," + base64.b64encode(
            pinned_binary
        ).decode("ascii")
        pinned = self.snapshots.capture_post_tool_use(
            self.hook_payload(
                tool_use_id="call-pin", response={"attachment": pinned_data_url}
            ),
            retention_days=1,
            now=captured_at,
        )
        expired = self.snapshots.capture_post_tool_use(
            self.hook_payload(tool_use_id="call-expire", response={"text": "expire"}),
            retention_days=1,
            now=captured_at,
        )
        self.snapshots.pin(
            pinned["sha256"],
            canvas_id=self.canvas_id,
            node_id="N000002",
            reason="verification evidence",
        )
        future = captured_at + timedelta(days=2)
        preview = self.snapshots.gc(now=future, apply=False)
        self.assertEqual(preview["candidate_event_count"], 1)
        self.assertEqual(
            preview["candidate_events"],
            [{"canvas_id": self.canvas_id, "event_id": expired["event_id"]}],
        )
        self.assertEqual(preview["candidate_objects"], [expired["sha256"]])
        self.assertTrue(self.snapshots.read_event(self.canvas_id, expired["event_id"]))
        applied = self.snapshots.gc(now=future, apply=True)
        self.assertEqual(applied["removed_event_count"], 1)
        with self.assertRaises(canvas.CanvasError):
            self.snapshots.read_event(self.canvas_id, expired["event_id"])
        self.assertTrue(
            self.snapshots.read_event(self.canvas_id, pinned["event_id"])["manifest"]["pinned"]
        )
        pinned_event = self.snapshots.read_event(
            self.canvas_id, pinned["event_id"], include_payload=True
        )
        self.assertEqual(
            pinned_event["payload"]["tool_response"]["attachment"], pinned_data_url
        )
        pinned_blob_digest = hashlib.sha256(pinned_binary).hexdigest()
        self.assertTrue(
            any(
                (self.root / "_snapshots" / "blobs" / "sha256").rglob(
                    f"{pinned_blob_digest}.bin.gz"
                )
            )
        )

    def test_gc_preflights_corrupt_graph_before_deleting_provenance(self) -> None:
        captured_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        captured = self.snapshots.capture_post_tool_use(
            self.hook_payload(tool_use_id="call-corrupt-gc", response={"text": "expire"}),
            retention_days=1,
            now=captured_at,
        )
        event_path = next(
            (self.root / "_snapshots" / "events" / self.canvas_id).glob("*.json")
        )
        object_path = next(
            (self.root / "_snapshots" / "objects" / "sha256").rglob("*.json.gz")
        )
        object_path.write_bytes(b"not-a-gzip-object")

        with self.assertRaises(canvas.CorruptCanvasError):
            self.snapshots.gc(now=captured_at + timedelta(days=2), apply=True)

        self.assertTrue(event_path.exists())
        self.assertEqual(event_path.name, f"{captured['event_id']}.json")

    def test_gc_preflights_corrupt_blob_and_event_before_any_delete(self) -> None:
        captured_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        binary = b"corrupt-gc-blob"
        data_url = "data:application/octet-stream;base64," + base64.b64encode(
            binary
        ).decode("ascii")
        first = self.snapshots.capture_post_tool_use(
            self.hook_payload(
                tool_use_id="call-corrupt-blob",
                response={"attachment": data_url},
            ),
            retention_days=1,
            now=captured_at,
        )
        second = self.snapshots.capture_post_tool_use(
            self.hook_payload(
                tool_use_id="call-other-expired", response={"text": "other"}
            ),
            retention_days=1,
            now=captured_at,
        )
        event_root = self.root / "_snapshots" / "events" / self.canvas_id
        blob_path = next(
            (self.root / "_snapshots" / "blobs" / "sha256").rglob("*.bin.gz")
        )
        original_blob = blob_path.read_bytes()
        blob_path.write_bytes(b"not-a-gzip-blob")
        with self.assertRaises(canvas.CorruptCanvasError):
            self.snapshots.gc(now=captured_at + timedelta(days=2), apply=True)
        self.assertTrue((event_root / f"{first['event_id']}.json").exists())
        self.assertTrue((event_root / f"{second['event_id']}.json").exists())

        blob_path.write_bytes(original_blob)
        corrupt_event = event_root / f"{first['event_id']}.json"
        corrupt_event.write_text("not-json", encoding="utf-8")
        with self.assertRaises(canvas.CorruptCanvasError):
            self.snapshots.gc(now=captured_at + timedelta(days=2), apply=True)
        self.assertTrue(corrupt_event.exists())
        self.assertTrue((event_root / f"{second['event_id']}.json").exists())

    def test_gc_sweeps_capture_orphans_and_reports_exact_plan(self) -> None:
        binary = b"orphan-binary"
        data_url = "data:application/octet-stream;base64," + base64.b64encode(binary).decode(
            "ascii"
        )
        captured = self.snapshots.capture_post_tool_use(
            self.hook_payload(
                tool_use_id="call-orphan", response={"attachment": data_url}
            )
        )
        event_path = next(
            (self.root / "_snapshots" / "events" / self.canvas_id).glob("*.json")
        )
        event_path.unlink()
        blob_digest = canvas.hashlib.sha256(binary).hexdigest()

        preview = self.snapshots.gc(apply=False)
        self.assertEqual(preview["candidate_events"], [])
        self.assertEqual(preview["candidate_objects"], [captured["sha256"]])
        self.assertEqual(preview["candidate_blobs"], [blob_digest])
        applied = self.snapshots.gc(apply=True)
        self.assertEqual(applied["removed_object_count"], 1)
        self.assertEqual(applied["removed_blob_count"], 1)

    def test_gc_recovers_pending_plan_after_event_unlink_interruption(self) -> None:
        captured_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        binary = b"pending-plan-binary"
        data_url = "data:application/octet-stream;base64," + base64.b64encode(
            binary
        ).decode("ascii")
        captured = self.snapshots.capture_post_tool_use(
            self.hook_payload(
                tool_use_id="call-pending-plan",
                response={"attachment": data_url},
            ),
            retention_days=1,
            now=captured_at,
        )
        future = captured_at + timedelta(days=2)
        preview = self.snapshots.gc(now=future, apply=False)
        journal = {
            "schema": canvas.SNAPSHOT_GC_SCHEMA,
            "plan_id": preview["plan_id"],
            "created_at": canvas._snapshot_iso(future),
            "candidate_events": preview["candidate_events"],
            "candidate_objects": preview["candidate_objects"],
            "candidate_blobs": preview["candidate_blobs"],
        }
        with self.snapshots._locked(create=True) as snapshot_root:
            self.assertIsNotNone(snapshot_root)
            gc_root = self.snapshots._subdirectory(snapshot_root, "gc", create=True)
            self.assertIsNotNone(gc_root)
            canvas._atomic_write_json(
                gc_root / "current.json",
                journal,
                maximum_bytes=canvas.MAX_SNAPSHOT_MANIFEST_BYTES,
            )

        event_path = next(
            (self.root / "_snapshots" / "events" / self.canvas_id).glob("*.json")
        )
        event_path.unlink()

        recovered = self.snapshots.gc(now=future, apply=False)
        self.assertTrue(recovered["pending_plan_recovered"])
        self.assertEqual(recovered["candidate_events"], [])
        self.assertEqual(recovered["candidate_objects"], [captured["sha256"]])
        self.assertEqual(
            recovered["candidate_blobs"], [canvas.hashlib.sha256(binary).hexdigest()]
        )
        self.assertEqual(recovered["pending_remaining_event_count"], 0)
        self.assertEqual(recovered["pending_remaining_object_count"], 1)
        self.assertEqual(recovered["pending_remaining_blob_count"], 1)

        object_path = next(
            (self.root / "_snapshots" / "objects" / "sha256").rglob("*.json.gz")
        )
        object_path.unlink()
        recovered_after_object = self.snapshots.gc(now=future, apply=False)
        self.assertTrue(recovered_after_object["pending_plan_recovered"])
        self.assertEqual(recovered_after_object["candidate_objects"], [])
        self.assertEqual(recovered_after_object["pending_remaining_object_count"], 0)
        self.assertEqual(recovered_after_object["pending_remaining_blob_count"], 1)
        applied = self.snapshots.gc(now=future, apply=True)
        self.assertTrue(applied["pending_plan_recovered"])
        self.assertEqual(applied["removed_object_count"], 0)
        self.assertEqual(applied["removed_blob_count"], 1)
        self.assertFalse(
            (self.root / "_snapshots" / "gc" / "current.json").exists()
        )

    def test_gc_rejects_noncanonical_or_unbound_pending_journal(self) -> None:
        captured_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for index in range(2):
            self.snapshots.capture_post_tool_use(
                self.hook_payload(
                    tool_use_id=f"call-journal-{index}", response={"text": str(index)}
                ),
                retention_days=1,
                now=captured_at,
            )
        future = captured_at + timedelta(days=2)
        preview = self.snapshots.gc(now=future, apply=False)
        base_journal = {
            "schema": canvas.SNAPSHOT_GC_SCHEMA,
            "plan_id": preview["plan_id"],
            "created_at": canvas._snapshot_iso(future),
            "candidate_events": preview["candidate_events"],
            "candidate_objects": preview["candidate_objects"],
            "candidate_blobs": preview["candidate_blobs"],
        }
        with self.snapshots._locked(create=True) as snapshot_root:
            self.assertIsNotNone(snapshot_root)
            gc_root = self.snapshots._subdirectory(snapshot_root, "gc", create=True)
            self.assertIsNotNone(gc_root)
            journal_path = gc_root / "current.json"

        variants: list[tuple[str, dict]] = []
        bad_plan_id = dict(base_journal)
        bad_plan_id["plan_id"] = "0" * 64
        variants.append(("plan-id", bad_plan_id))
        malformed = json.loads(json.dumps(base_journal))
        malformed["candidate_events"][0]["event_id"] = "invalid"
        variants.append(("malformed-event", malformed))
        duplicate = json.loads(json.dumps(base_journal))
        duplicate["candidate_events"].append(dict(duplicate["candidate_events"][0]))
        variants.append(("duplicate-event", duplicate))
        reversed_events = json.loads(json.dumps(base_journal))
        reversed_events["candidate_events"].reverse()
        variants.append(("unsorted-events", reversed_events))
        uppercase_digest = json.loads(json.dumps(base_journal))
        uppercase_digest["candidate_objects"][0] = uppercase_digest[
            "candidate_objects"
        ][0].upper()
        variants.append(("uppercase-object", uppercase_digest))

        for label, journal in variants:
            with self.subTest(label=label):
                canvas._atomic_write_json(
                    journal_path,
                    journal,
                    maximum_bytes=canvas.MAX_SNAPSHOT_MANIFEST_BYTES,
                )
                with self.assertRaises(canvas.CorruptCanvasError):
                    self.snapshots.gc(now=future, apply=False)

        for event in preview["candidate_events"]:
            self.assertTrue(
                (
                    self.root
                    / "_snapshots"
                    / "events"
                    / event["canvas_id"]
                    / f"{event['event_id']}.json"
                ).exists()
            )

    def test_project_interrupted_snapshot_pins_recover_only_their_own_references(self) -> None:
        first, second = [
            self.snapshots.capture_post_tool_use(
                self.hook_payload(tool_use_id="call-" + name, response={"text": name})
            ) for name in ("new", "shared")
        ]
        self.snapshots.pin(second["sha256"], reason="Keep for another report")
        store = canvas.CanvasStore(root=self.root)
        store.initialize(self.canvas_id, goal="Keep the selected evidence")
        store.projects.link(self.canvas_id, cwd=str(self.base), ref="sample")
        target = canvas.derive_canvas_id("snapshot-handoff")
        store.projects.preview(target, str(self.base), startup=True)
        refs = [{"pointer": obj["snapshot_uri"], "sha256": obj["sha256"]} for obj in (first, second)]
        write = canvas._atomic_write_json

        def interrupt(path, value, **options):
            if path.name == "canvas.json":
                raise OSError("interrupted before publishing the successor")
            return write(path, value, **options)

        def owners(obj):
            return self.snapshots.read_event(self.canvas_id, obj["event_id"])["manifest"]["pin_references"]

        before = owners(second)
        with mock.patch.object(canvas, "_atomic_write_json", side_effect=interrupt):
            with self.assertRaises(OSError):
                store.upsert_node(target, kind="verification", status_value="done",
                                  summary="First attempt", evidence_refs=refs)
        self.assertIsNone(store.read(target))
        self.assertTrue(owners(first))
        recovery = subprocess.run(
            [sys.executable, "-B", "-I", str(SCRIPT), "project-status", "--cwd", str(self.base)],
            capture_output=True, timeout=60, env=os.environ.copy(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertEqual(recovery.returncode, 0, recovery.stderr)
        self.assertEqual(json.loads(recovery.stdout)["links"][0]["head"], self.canvas_id)
        cold = canvas.CanvasStore(root=self.root)
        self.assertEqual(owners(first), [])
        self.assertEqual(owners(second), before)
        node = cold.upsert_node(target, kind="verification", status_value="done",
                                summary="Committed evidence", evidence_refs=refs)
        for obj in (first, second):
            matches = [owner for owner in owners(obj) if owner.get("canvas_id") == target]
            self.assertEqual([owner["node_id"] for owner in matches], [node["node_id"]])
        self.assertIn(before[0], owners(second))

    def test_snapshot_reference_promotes_pin_without_entering_semantic_search(self) -> None:
        captured = self.snapshots.capture_post_tool_use(
            self.hook_payload(response={"text": "SNAPSHOT_BODY_NEEDLE"})
        )
        store = canvas.CanvasStore(root=self.root)
        store.initialize(self.canvas_id, goal="Promote only intentional evidence")
        node = store.upsert_node(
            self.canvas_id,
            kind="verification",
            status_value="done",
            summary="Historical receipt preserved",
            evidence_refs=[
                {"pointer": captured["snapshot_uri"], "sha256": captured["sha256"]}
            ],
        )
        event = self.snapshots.read_event(self.canvas_id, captured["event_id"])
        self.assertTrue(event["manifest"]["pinned"])
        self.assertEqual(event["manifest"]["pin_references"][0]["node_id"], node["node_id"])
        search = store.search("SNAPSHOT_BODY_NEEDLE", canvas_id=self.canvas_id)
        self.assertEqual(search["hits"], [])
        self.assertEqual(search["skipped_count"], 0)

    def test_invalid_semantic_mutation_does_not_disable_independent_snapshot_capture(self) -> None:
        store = canvas.CanvasStore(root=self.root)
        store.initialize(self.canvas_id, goal="Keep independent history available")

        with self.assertRaisesRegex(canvas.CanvasError, "evidence"):
            store.add_node(
                self.canvas_id,
                kind="decision",
                status_value="done",
                summary="This invalid terminal mutation must not be committed",
            )

        checkpoint = store.add_node(
            self.canvas_id,
            kind="plan",
            status_value="planned",
            summary="A later valid checkpoint remains allowed",
        )
        captured = self.snapshots.capture_post_tool_use(
            self.hook_payload(tool_use_id="call-after-invalid-mutation")
        )

        self.assertEqual(checkpoint["node_id"], "N000002")
        self.assertEqual(captured["capture_status"], "stored")
        listed = self.snapshots.list_events(canvas_id=self.canvas_id)
        self.assertEqual(
            [event["event_id"] for event in listed["events"]], [captured["event_id"]]
        )

    def test_snapshot_promotion_rejects_missing_transitive_blob(self) -> None:
        binary = b"promotion-blob"
        data_url = "data:application/octet-stream;base64," + base64.b64encode(binary).decode(
            "ascii"
        )
        captured = self.snapshots.capture_post_tool_use(
            self.hook_payload(response={"attachment": data_url})
        )
        blob_path = next(
            (self.root / "_snapshots" / "blobs" / "sha256").rglob("*.bin.gz")
        )
        blob_path.unlink()
        store = canvas.CanvasStore(root=self.root)
        store.initialize(self.canvas_id, goal="Reject incomplete evidence")

        with self.assertRaises(canvas.CanvasError):
            store.upsert_node(
                self.canvas_id,
                kind="verification",
                status_value="done",
                summary="Must not commit unexportable evidence",
                evidence_refs=[
                    {"pointer": captured["snapshot_uri"], "sha256": captured["sha256"]}
                ],
            )

        pins_root = self.root / "_snapshots" / "pins"
        self.assertFalse(pins_root.exists() and any(pins_root.rglob("*.json")))

    def test_post_tool_hook_cli_requires_one_shot_opt_in_and_fails_open(self) -> None:
        payload = self.hook_payload(response={"text": "hook subprocess receipt"})

        unarmed = subprocess.run(
            [sys.executable, "-B", "-I", str(SCRIPT), "hook-post-tool-use"],
            input=json.dumps(payload),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=os.environ.copy(),
            timeout=30,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        self.assertEqual(unarmed.returncode, 0, unarmed.stderr)
        self.assertEqual(unarmed.stdout, "")
        self.assertEqual(self.snapshots.list_events(canvas_id=self.canvas_id)["events"], [])

        armed = canvas.CaptureRequestStore(root=self.root).arm(
            self.canvas_id,
            tool_name="mcp__web__open",
            retention_days=7,
        )
        self.assertTrue(armed["armed"])
        captured = subprocess.run(
            [sys.executable, "-B", "-I", str(SCRIPT), "hook-post-tool-use"],
            input=json.dumps(payload),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=os.environ.copy(),
            timeout=30,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        self.assertEqual(captured.returncode, 0, captured.stderr)
        self.assertEqual(captured.stdout, "")
        listed = self.snapshots.list_events(canvas_id=self.canvas_id)
        self.assertEqual(len(listed["events"]), 1)

        after_one_shot = self.hook_payload(
            tool_use_id="call-after-one-shot",
            response={"text": "must not be captured"},
        )
        completed = subprocess.run(
            [sys.executable, "-B", "-I", str(SCRIPT), "hook-post-tool-use"],
            input=json.dumps(after_one_shot),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=os.environ.copy(),
            timeout=30,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(len(self.snapshots.list_events(canvas_id=self.canvas_id)["events"]), 1)

        malformed = subprocess.run(
            [sys.executable, "-B", "-I", str(SCRIPT), "hook-post-tool-use"],
            input="{not-json",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=os.environ.copy(),
            timeout=30,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        self.assertEqual(malformed.returncode, 0)
        self.assertEqual(malformed.stdout, "")
        self.assertIn("capture unavailable", malformed.stderr.lower())

    def test_capture_request_matches_once_ignores_self_tools_and_can_expire_or_cancel(self) -> None:
        requests = canvas.CaptureRequestStore(root=self.root)
        now = datetime(2026, 8, 18, tzinfo=timezone.utc)
        requests.arm(
            self.canvas_id,
            tool_name="mcp__web__open",
            ttl_minutes=2,
            now=now,
        )

        self_tool = requests.consume_for_hook(
            self.hook_payload(tool_name="mcp__context_canvas__canvas_read"),
            now=now,
        )
        self.assertEqual(self_tool["reason"], "self_tool")
        mismatch = requests.consume_for_hook(
            self.hook_payload(tool_name="mcp__web__search"),
            now=now,
        )
        self.assertEqual(mismatch["reason"], "tool_mismatch")
        matched = requests.consume_for_hook(self.hook_payload(), now=now)
        self.assertTrue(matched["capture"])
        self.assertEqual(
            requests.consume_for_hook(self.hook_payload(), now=now)["reason"],
            "not_armed",
        )

        requests.arm(self.canvas_id, tool_name="mcp__web__open", ttl_minutes=1, now=now)
        expired = requests.consume_for_hook(
            self.hook_payload(), now=now + timedelta(minutes=1)
        )
        self.assertEqual(expired["reason"], "expired")
        requests.arm(self.canvas_id, tool_name="mcp__web__open", now=now)
        self.assertTrue(requests.cancel(self.canvas_id)["cancelled"])
        self.assertFalse(requests.cancel(self.canvas_id)["cancelled"])

    def test_capture_request_retires_only_canonical_legacy_wildcard(self) -> None:
        requests = canvas.CaptureRequestStore(root=self.root)
        now = datetime(2026, 8, 18, tzinfo=timezone.utc)

        def write_legacy(*, ttl_minutes: int = 2) -> tuple[Path, dict]:
            requests.arm(
                self.canvas_id,
                tool_name="mcp__web__open",
                ttl_minutes=ttl_minutes,
                now=now,
            )
            request_root = requests._request_root(create=False)
            assert request_root is not None
            path = requests._path(request_root, self.canvas_id)
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["tool_name"] = "*"
            path.write_text(json.dumps(payload), encoding="utf-8")
            return path, payload

        for invalid_tool_name in (None, "", "*"):
            with self.subTest(fresh_tool_name=invalid_tool_name):
                with self.assertRaises(canvas.CanvasError):
                    requests.arm(
                        self.canvas_id,
                        tool_name=invalid_tool_name,
                        now=now,
                    )

        path, _ = write_legacy()
        self.assertTrue(requests.cancel(self.canvas_id)["cancelled"])
        self.assertFalse(path.exists())
        self.assertFalse(requests.cancel(self.canvas_id)["cancelled"])

        path, _ = write_legacy()
        replaced = requests.arm(
            self.canvas_id,
            tool_name="mcp__web__open",
            ttl_minutes=2,
            now=now,
        )
        self.assertTrue(replaced["replaced"])
        self.assertEqual(
            requests.consume_for_hook(
                self.hook_payload(tool_name="mcp__web__search"), now=now
            )["reason"],
            "tool_mismatch",
        )
        self.assertTrue(path.exists())
        self.assertTrue(requests.consume_for_hook(self.hook_payload(), now=now)["capture"])
        self.assertFalse(path.exists())

        path, _ = write_legacy()
        nonexpired = requests.consume_for_hook(self.hook_payload(), now=now)
        self.assertEqual(nonexpired, {"capture": False, "reason": "legacy_wildcard_request"})
        self.assertTrue(path.exists())
        self.assertEqual(
            requests.consume_for_hook(
                self.hook_payload(tool_name="mcp__context_canvas__canvas_read"),
                now=now,
            )["reason"],
            "self_tool",
        )
        self.assertTrue(path.exists())

        expired = requests.consume_for_hook(
            self.hook_payload(), now=now + timedelta(minutes=2)
        )
        self.assertEqual(expired, {"capture": False, "reason": "expired"})
        self.assertFalse(path.exists())

        mutations = (
            ("wrong identity", lambda value: value.__setitem__(
                "canvas_id", canvas.derive_canvas_id("foreign-session")
            )),
            ("invalid ttl", lambda value: value.__setitem__(
                "expires_at", value["armed_at"]
            )),
            ("extra field", lambda value: value.__setitem__("unexpected", True)),
        )
        for label, mutate in mutations:
            with self.subTest(malformed=label):
                path, payload = write_legacy()
                mutate(payload)
                path.write_text(json.dumps(payload), encoding="utf-8")
                before = path.read_bytes()
                with self.assertRaises(canvas.CorruptCanvasError):
                    requests.consume_for_hook(self.hook_payload(), now=now)
                self.assertEqual(path.read_bytes(), before)
                path.unlink()

    def test_oversize_hook_input_fails_open_without_partial_snapshot(self) -> None:
        payload = self.hook_payload(response={"text": "x" * 4096})
        environment = os.environ.copy()
        environment[canvas.SNAPSHOT_HOOK_LIMIT_ENV] = "1024"
        completed = subprocess.run(
            [sys.executable, "-B", "-I", str(SCRIPT), "hook-post-tool-use"],
            input=json.dumps(payload),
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
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout, "")
        self.assertIn("capture unavailable", completed.stderr.lower())
        self.assertEqual(self.snapshots.list_events(canvas_id=self.canvas_id)["events"], [])

    def test_snapshot_list_filters_and_cursor_keep_large_history_findable(self) -> None:
        first = self.snapshots.capture_post_tool_use(
            self.hook_payload(
                tool_use_id="call-filter-1",
                tool_name="shell_command",
                response={"text": "first"},
            )
        )
        second = self.snapshots.capture_post_tool_use(
            self.hook_payload(
                tool_use_id="call-filter-2",
                tool_name="mcp__web__open",
                response={"text": "second"},
            )
        )
        third = self.snapshots.capture_post_tool_use(
            self.hook_payload(
                tool_use_id="call-filter-3",
                tool_name="shell_command",
                response={"text": "third"},
            )
        )
        self.snapshots.pin(third["sha256"], reason="cursor filter test")

        shell_events = self.snapshots.list_events(
            canvas_id=self.canvas_id,
            tool_name="shell_command",
            capture_status="stored",
            limit=10,
        )
        self.assertEqual(shell_events["count"], 2)
        self.assertTrue(
            all(item["tool_name"] == "shell_command" for item in shell_events["events"])
        )
        pinned = self.snapshots.list_events(
            canvas_id=self.canvas_id,
            pinned=True,
            limit=10,
        )
        self.assertEqual([item["event_id"] for item in pinned["events"]], [third["event_id"]])

        page_one = self.snapshots.list_events(canvas_id=self.canvas_id, limit=1)
        self.assertEqual(page_one["returned_count"], 1)
        self.assertIsNotNone(page_one["next_cursor"])
        page_two = self.snapshots.list_events(
            canvas_id=self.canvas_id,
            cursor=page_one["next_cursor"],
            limit=1,
        )
        self.assertEqual(page_two["returned_count"], 1)
        self.assertNotEqual(
            page_one["events"][0]["event_id"], page_two["events"][0]["event_id"]
        )
        self.assertEqual(
            {first["event_id"], second["event_id"], third["event_id"]},
            {
                page_one["events"][0]["event_id"],
                page_two["events"][0]["event_id"],
                self.snapshots.list_events(
                    canvas_id=self.canvas_id,
                    cursor=page_two["next_cursor"],
                    limit=1,
                )["events"][0]["event_id"],
            },
        )

    def test_concurrent_hook_processes_consume_one_capture_request_exactly_once(self) -> None:
        canvas.CaptureRequestStore(root=self.root).arm(
            self.canvas_id,
            tool_name="mcp__web__open",
        )
        processes: list[subprocess.Popen[str]] = []
        for index in range(4):
            payload = self.hook_payload(
                tool_use_id=f"call-concurrent-{index}",
                response={"text": "shared concurrent response"},
            )
            process = subprocess.Popen(
                [sys.executable, "-B", "-I", str(SCRIPT), "hook-post-tool-use"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=os.environ.copy(),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
            )
            assert process.stdin is not None
            process.stdin.write(json.dumps(payload))
            process.stdin.close()
            processes.append(process)
        receipts: list[tuple[int | None, str, str]] = []
        for process in processes:
            process.wait(timeout=30)
            stdout = process.stdout.read() if process.stdout is not None else ""
            stderr = process.stderr.read() if process.stderr is not None else ""
            receipts.append((process.returncode, stdout, stderr))
            if process.stdout is not None:
                process.stdout.close()
            if process.stderr is not None:
                process.stderr.close()
        for returncode, stdout, stderr in receipts:
            self.assertEqual(returncode, 0, stderr)
            self.assertEqual(stdout, "")
            self.assertEqual(stderr, "")
        listed = self.snapshots.list_events(canvas_id=self.canvas_id, limit=10)
        self.assertEqual(listed["count"], 1)
        self.assertEqual(len({event["sha256"] for event in listed["events"]}), 1)
        objects = list((self.root / "_snapshots" / "objects" / "sha256").rglob("*.json.gz"))
        self.assertEqual(len(objects), 1)

    def test_snapshot_promotion_rejects_corrupt_transitive_blob_without_node_or_pin(self) -> None:
        binary = b"promotion-corrupt-blob"
        data_url = "data:application/octet-stream;base64," + base64.b64encode(
            binary
        ).decode("ascii")
        captured = self.snapshots.capture_post_tool_use(
            self.hook_payload(
                tool_use_id="call-corrupt-promotion",
                response={"attachment": data_url},
            )
        )
        blob_path = next(
            (self.root / "_snapshots" / "blobs" / "sha256").rglob("*.bin.gz")
        )
        blob_path.write_bytes(b"not-a-gzip-blob")
        store = canvas.CanvasStore(root=self.root)
        store.initialize(self.canvas_id, goal="Reject corrupt evidence")

        with self.assertRaises(canvas.CorruptCanvasError):
            store.upsert_node(
                self.canvas_id,
                kind="verification",
                status_value="done",
                summary="Must not accept corrupt evidence",
                evidence_refs=[
                    {"pointer": captured["snapshot_uri"], "sha256": captured["sha256"]}
                ],
            )

        self.assertEqual(len(store.read(self.canvas_id)["nodes"]), 1)
        pins_root = self.root / "_snapshots" / "pins"
        self.assertFalse(pins_root.exists() and any(pins_root.rglob("*.json")))

    def test_corrupt_snapshot_object_fails_hash_verified_read(self) -> None:
        captured = self.snapshots.capture_post_tool_use(
            self.hook_payload(response={"text": "integrity receipt"})
        )
        object_path = next(
            (self.root / "_snapshots" / "objects" / "sha256").rglob("*.json.gz")
        )
        object_path.write_bytes(b"not-a-gzip-object")
        with self.assertRaises(canvas.CorruptCanvasError):
            self.snapshots.read_event(
                self.canvas_id, captured["event_id"], include_payload=True
            )

    def test_event_manifest_is_bound_to_canvas_event_and_session_identity(self) -> None:
        captured = self.snapshots.capture_post_tool_use(self.hook_payload())
        event_path = next(
            (self.root / "_snapshots" / "events" / self.canvas_id).glob("*.json")
        )
        original = json.loads(event_path.read_text(encoding="utf-8"))
        captured_at = canvas._parse_snapshot_iso(original["captured_at"])
        mutations = {
            "canvas_id": canvas.derive_canvas_id("foreign-session"),
            "event_id": "obs-" + "0" * 64,
            "session_id_sha256": "0" * 64,
            "session_id_sha256_upper": original["session_id_sha256"].upper(),
            "sha256_upper": original["sha256"].upper(),
            "expires_too_soon": canvas._snapshot_iso(
                captured_at + timedelta(hours=12)
            ),
            "expires_too_late": canvas._snapshot_iso(
                captured_at + timedelta(days=canvas.MAX_SNAPSHOT_RETENTION_DAYS + 1)
            ),
        }
        for field, value in mutations.items():
            with self.subTest(field=field):
                manifest = dict(original)
                if field.startswith("expires_"):
                    manifest["expires_at"] = value
                elif field.endswith("_upper"):
                    manifest[field.removesuffix("_upper")] = value
                else:
                    manifest[field] = value
                event_path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaises(canvas.CorruptCanvasError):
                    self.snapshots.read_event(self.canvas_id, captured["event_id"])
        event_path.write_text(json.dumps(original), encoding="utf-8")

    def test_event_manifest_declared_object_length_is_verified_on_read_and_gc(self) -> None:
        captured_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        captured = self.snapshots.capture_post_tool_use(
            self.hook_payload(tool_use_id="call-length", response={"text": "bound"}),
            retention_days=1,
            now=captured_at,
        )
        event_path = next(
            (self.root / "_snapshots" / "events" / self.canvas_id).glob("*.json")
        )
        manifest = json.loads(event_path.read_text(encoding="utf-8"))
        manifest["sanitized_bytes"] += 1
        event_path.write_text(json.dumps(manifest), encoding="utf-8")

        with self.assertRaises(canvas.CorruptCanvasError):
            self.snapshots.read_event(
                self.canvas_id, captured["event_id"], include_payload=True
            )
        with self.assertRaises(canvas.CorruptCanvasError):
            self.snapshots.gc(now=captured_at + timedelta(days=2), apply=True)
        self.assertTrue(event_path.exists())

    def test_event_manifest_blob_declarations_are_bound_to_object_graph(self) -> None:
        binary = b"declared-blob"
        data_url = "data:application/octet-stream;base64," + base64.b64encode(binary).decode(
            "ascii"
        )
        captured = self.snapshots.capture_post_tool_use(
            self.hook_payload(response={"attachment": data_url})
        )
        event_path = next(
            (self.root / "_snapshots" / "events" / self.canvas_id).glob("*.json")
        )
        original = json.loads(event_path.read_text(encoding="utf-8"))
        mutations = [
            ("byte-length", lambda manifest: manifest["blobs"][0].__setitem__("byte_length", manifest["blobs"][0]["byte_length"] + 1)),
            ("uppercase-digest", lambda manifest: manifest["blobs"][0].__setitem__("sha256", manifest["blobs"][0]["sha256"].upper())),
        ]
        for label, mutate in mutations:
            with self.subTest(label=label):
                manifest = json.loads(json.dumps(original))
                mutate(manifest)
                event_path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaises(canvas.CorruptCanvasError):
                    self.snapshots.read_event(self.canvas_id, captured["event_id"])

    def test_gc_rejects_aliased_canvas_event_directory_without_foreign_delete(self) -> None:
        self.snapshots.capture_post_tool_use(
            self.hook_payload(tool_use_id="bootstrap", response={"text": "bootstrap"})
        )
        foreign_root = self.base / "foreign-store"
        foreign_store = canvas.SnapshotStore(root=foreign_root)
        foreign_session = "foreign-gc-session"
        foreign_canvas = canvas.derive_canvas_id(foreign_session)
        payload = self.hook_payload(tool_use_id="foreign-expired", response={"text": "foreign"})
        payload["session_id"] = foreign_session
        foreign = foreign_store.capture_post_tool_use(
            payload,
            retention_days=1,
            now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        foreign_events = foreign_root / "_snapshots" / "events" / foreign_canvas
        alias = self.root / "_snapshots" / "events" / foreign_canvas
        try:
            alias.symlink_to(foreign_events, target_is_directory=True)
        except OSError as exc:
            if os.name != "nt":
                self.skipTest(f"directory symlink unavailable: {exc}")
            linked = subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/J", str(alias), str(foreign_events)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if linked.returncode != 0:
                self.skipTest("directory alias fixture is unavailable")
        try:
            with self.assertRaises(canvas.SecurityBoundaryError):
                self.snapshots.gc(
                    now=datetime(2026, 1, 3, tzinfo=timezone.utc), apply=True
                )
            self.assertTrue(
                (foreign_events / f"{foreign['event_id']}.json").exists()
            )
        finally:
            if os.path.lexists(alias):
                os.rmdir(alias) if os.name == "nt" else alias.unlink()

    def test_snapshot_directory_alias_is_rejected_before_capture(self) -> None:
        self.root.mkdir()
        foreign = self.base / "foreign-snapshots"
        foreign.mkdir()
        alias = self.root / "_snapshots"
        try:
            alias.symlink_to(foreign, target_is_directory=True)
        except OSError as exc:
            if os.name != "nt":
                self.skipTest(f"directory symlink unavailable: {exc}")
            linked = subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/J", str(alias), str(foreign)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if linked.returncode != 0:
                self.skipTest("snapshot directory alias fixture is unavailable")
        with self.assertRaises(canvas.SecurityBoundaryError):
            self.snapshots.capture_post_tool_use(self.hook_payload())
        self.assertEqual(list(foreign.iterdir()), [])

    def test_snapshot_uri_hash_mismatch_is_rejected_without_pin(self) -> None:
        captured = self.snapshots.capture_post_tool_use(self.hook_payload())
        store = canvas.CanvasStore(root=self.root)
        store.initialize(self.canvas_id, goal="Reject mismatched snapshot evidence")
        with self.assertRaisesRegex(canvas.CanvasError, "do not match"):
            store.upsert_node(
                self.canvas_id,
                kind="verification",
                status_value="done",
                summary="Mismatched evidence must fail",
                evidence_refs=[
                    {"pointer": captured["snapshot_uri"], "sha256": "f" * 64}
                ],
            )
        event = self.snapshots.read_event(self.canvas_id, captured["event_id"])
        self.assertFalse(event["manifest"]["pinned"])


if __name__ == "__main__":
    task_spec = importlib.util.spec_from_file_location(
        "test_canvas_tasks", SCRIPT.with_name("test_canvas_tasks.py")
    )
    assert task_spec is not None and task_spec.loader is not None
    task_tests = importlib.util.module_from_spec(task_spec)
    task_spec.loader.exec_module(task_tests)
    TaskTest = task_tests.TaskTest
    unittest.main(verbosity=2)
