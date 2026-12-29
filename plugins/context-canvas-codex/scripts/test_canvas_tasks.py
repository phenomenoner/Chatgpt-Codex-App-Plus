"""Exercise the public task protocol without any lifecycle hook or real user history."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
MCP = HERE / "context_canvas_mcp.py"
CLI = HERE / "canvas_tasks.py"
spec = importlib.util.spec_from_file_location("task_test_server", MCP)
assert spec and spec.loader
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)
core, tasks = server.canvas, server.tasks
PROOF = {"pointer": "test-output.txt", "sha256": hashlib.sha256(b"example").hexdigest()}


class TaskTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="canvas-test-")
        self.addCleanup(d.cleanup)
        self.root = Path(d.name) / "data"
        restore = patch.dict(os.environ, {core.TEST_MODE_ENV: "1", core.TEST_ROOT_ENV: str(self.root)})
        restore.start()
        self.addCleanup(restore.stop)
        for name in ("CONTEXT_CANVAS_ASSIGNMENT", "CONTEXT_CANVAS_SPACE", "CONTEXT_CANVAS_VOLATILE"):
            os.environ.pop(name, None)
        self.desk = self.client()

    def client(self, **env):
        with patch.dict(os.environ, env):
            desk = tasks.TaskDesk(core, self.root)
            self.addCleanup(desk.close)
            return desk

    def use(self, name, client=None, **fields):
        return (client or self.desk).call("canvas_" + name, fields)

    def start(self, goal="Test latency", **args):
        return self.use("open", goal=goal, **args)["task_id"]

    def child(self, parent, rev=1, **args):
        return self.start("Check a component", parent_id=parent, parent_rev=rev, **args)

    def focus(self, tid, **args):
        return self.use("focus", task_id=tid, **args)

    def record(self, tid, rev, kind, **args):
        args.setdefault("summary", "A documented change")
        return self.use("record", task_id=tid, rev=rev, kind=kind, **args)

    def submit(self, child, rev=1, **args):
        args.setdefault("summary", "Compare the results")
        return self.use("submit", task_id=child, rev=rev, **args)["offer_id"]

    def review(self, parent, rev, offer, decision="accept", **args):
        return self.use("review", task_id=parent, rev=rev, offer_id=offer, decision=decision,
                        reason="Compared against the same sample", **args)

    def rejects(self, detail):
        return self.assertRaisesRegex(core.CanvasError, detail)

    def test_voluntary_targets_survive_side_tasks_and_partial_evidence(self):
        plain = self.start()
        self.assertNotIn("goal_check", self.focus(plain))
        task = self.start(watch=["delivery", "workspace"])
        child = self.child(task)
        self.record(child, 1, "complete", evidence=PROOF)
        self.record(task, 1, "note", summary="Explore another idea")
        self.assertEqual(self.focus(task)["goal_check"]["open"], ["delivery", "workspace"])
        mismatch = dict(target="delivery", status="verified", observed="process")
        r = self.record(task, 2, "verification", evidence=PROOF, progress=mismatch)
        self.assertEqual(r["goal_check"]["review"], "scope_mismatch")
        self.assertEqual(r["goal_check"]["open"], ["delivery", "workspace"])
        retry = self.record(task, 2, "verification", evidence=PROOF, progress=mismatch)
        self.assertTrue(retry["replayed"])
        same = {**mismatch, "observed": "delivery"}
        self.record(task, 3, "verification", evidence=PROOF, progress=same)
        self.assertEqual(self.focus(task, client=self.client())["goal_check"]["open"], ["workspace"])
        r = self.record(task, 4, "invalidate", entry_rev=4)
        self.assertEqual(r["goal_check"]["review"], "recheck_invalidated_result")
        self.assertIn("delivery", r["goal_check"]["open"])
        result = self.record(task, 5, "complete", evidence=PROOF)
        self.assertEqual(result["goal_check"]["review"], "unconfirmed_at_close")

    def test_target_revision_authority_and_hold(self):
        task = self.start()
        self.record(task, 1, "checkpoint", watch=["send"])
        with self.rejects("user"):
            self.record(task, 2, "decision", progress={"target": "send", "status": "withdrawn"})
        with self.rejects("explicit|matching"):
            self.record(task, 2, "verification", evidence=PROOF,
                        progress={"target": "send", "status": "verified", "user_change": True,
                                  "observed": "send"})
        with self.rejects("distinct"):
            self.record(task, 2, "checkpoint", watch=["send", "other"])
        self.assertEqual(self.focus(task)["rev"], 2)
        hold = dict(target="send", status="blocked")
        self.record(task, 2, "blocker", next_step="wait for access", progress=hold)
        self.assertEqual(self.focus(task)["goal_check"]["open"], [])
        self.record(task, 3, "resolve", entry_rev=3)
        self.assertEqual(self.focus(task)["goal_check"]["open"], ["send"])
        change = dict(target="send", status="deferred", user_change=True)
        self.record(task, 4, "decision", next_step="pending owner request", progress=change)
        self.assertEqual(self.focus(task)["goal_check"]["open"], [])
        self.record(task, 5, "decision", next_step="recheck", progress={**change, "status": "resumed"})
        self.assertEqual(self.focus(task)["goal_check"]["open"], ["send"])
        self.record(task, 6, "decision", progress={**change, "status": "withdrawn"})
        self.assertNotIn("review", self.record(task, 7, "complete", evidence=PROOF)["goal_check"])

    def test_step_advisory_before_handoff_with_unrelated_success_and_deduplication(self):
        task = self.start(watch=["delivery", "workspace"])
        def step(rev, when, status="step"):
            with patch.object(core, "now_iso", return_value="2030-01-01T" + when + ":00Z"):
                return self.record(task, rev, "checkpoint", next_step="inspect delivery",
                                   progress=dict(target="delivery", status=status))["goal_check"]
        self.assertNotIn("review", step(1, "01:00"))
        self.assertNotIn("review", step(2, "01:23"))
        self.record(task, 3, "verification", evidence=PROOF,
                    progress=dict(target="workspace", status="verified", observed="workspace"))
        self.assertEqual(step(4, "01:30")["review"], "progress_due")
        self.assertNotIn("review", step(5, "02:00"))
        self.assertNotIn("review", step(6, "02:05", "checked"))
        self.assertNotIn("review", step(7, "02:30"))
        self.assertNotIn("review", step(8, "02:42"))
        self.assertEqual(step(9, "03:00")["review"], "progress_due")
        self.assertEqual(self.focus(task)["state"], "active")

    def test_new_failure_supersedes_an_old_verification_and_workers_cannot_attest(self):
        task = self.start()
        child = self.child(task, assignee="worker", watch=["render"])
        worker = self.client(CONTEXT_CANVAS_ASSIGNMENT=child+"@1")
        observation = dict(target="render", status="verified", observed="render")
        with self.rejects("outside this assignment"):
            self.record(child, 1, "verification", client=worker, evidence=PROOF, progress=observation)
        self.record(child, 1, "verification", evidence=PROOF, progress=observation)
        self.assertFalse(self.focus(child)["goal_check"]["open"])
        r = self.record(child, 2, "verification", evidence=PROOF, progress={**observation, "status": "failed"})
        self.assertEqual(r["goal_check"]["review"], "failed")
        self.assertEqual(r["goal_check"]["open"], ["render"])

    @staticmethod
    def event(name, number, result=None, turn="turn-A"):
        return {"hook_event_name": "PostToolUse", "session_id": "session-test", "turn_id": turn,
                "tool_name": name, "tool_use_id": str(number), "tool_input": {"secret": "never save this"},
                "tool_response": {"isError": False, "structuredContent": result or {"text": "do not retain"}}}

    def test_optional_work_reminder_requires_an_active_binding_and_never_reads_other_content(self):
        def run(event, stamp):
            return tasks.goals.after_tool(self.desk, event, now=stamp)
        self.assertIsNone(run(self.event("Bash", 1), 0))
        self.assertFalse(self.root.exists())
        result = self.use("open", goal="Original", watch=["delivery"])
        tid = result["task_id"]
        arm = self.event("mcp__context_canvas__canvas_open", 0, result)
        self.assertIsNone(run(arm, 0))
        for n in range(4):
            self.assertIsNone(run(self.event("mcp__drift__explore", n), 2000))
            self.assertIsNone(run(self.event("Bash", n, turn="turn-B"), 2000))
            self.assertIsNone(run(self.event("Bash", 1), 2000))
        self.assertIsNone(run(self.event("apply_patch", 2), 2000))
        hint = run(self.event("mcp__context_mode__ctx_execute", 3), 2001)
        self.assertEqual(set(hint), {"hookSpecificOutput"})
        self.assertIn(tid, hint["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("Original", json.dumps(hint))
        self.assertIsNone(run(self.event("Bash", 4), 4000))
        self.assertEqual(self.focus(tid)["rev"], 1)
        for f in self.root.rglob("*.sqlite3"):
            for data in (b"never save this", b"do not retain", b"session-test", b"turn-A"):
                self.assertNotIn(data, f.read_bytes())

    def test_hook_process_can_nudge_mid_task_and_stays_silent_on_pause(self):
        def run(event):
            p = subprocess.run([sys.executable, "-B", "-I", str(HERE/"context_canvas.py"), "hook-post-tool-use"],
                               input=json.dumps(event), text=True, capture_output=True, check=True)
            return json.loads(p.stdout) if p.stdout.strip() else {}
        task = self.use("open", goal="Keep evidence", watch=["delivery"])
        self.assertFalse(run(self.event("mcp__context-canvas__canvas_open", "start", task)))
        with self.desk._transaction(False, True) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM goal_turns").fetchone()[0], 1)
            db.execute("UPDATE goal_turns SET started=started-1900")
        for n in [1, 2]:
            self.assertFalse(run(self.event("Bash", n)))
        self.assertIn("additionalContext", run(self.event("Bash", 3))["hookSpecificOutput"])
        self.record(task["task_id"], 1, "pause", next_step="Check tomorrow")
        with self.desk._transaction(False, True) as db:
            db.execute("UPDATE goal_turns SET reminded=0")
        self.assertFalse(run(self.event("Bash", 4)))

    def test_unrelated_watch_cannot_hide_the_first_or_restore_an_invalid_proof(self):
        first = self.use("open", goal="One", watch=["delivery"])
        second = self.use("open", goal="Two", watch=["other"])
        a, b = first["task_id"], second["task_id"]
        for number, record in enumerate((first, second)):
            event = self.event("mcp__context_canvas__canvas_open", number, record)
            self.assertIsNone(tasks.goals.after_tool(self.desk, event, now=0))
        for n in range(1, 4):
            out = tasks.goals.after_tool(self.desk, self.event("Bash", n), now=600*n)
        message = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn(a, message)
        self.assertIn(b, message)
        observation = dict(target="delivery", status="verified", observed="delivery")
        for rev in [1, 2]:
            self.record(a, rev, "verification", evidence=PROOF, progress=observation)
        self.record(a, 3, "invalidate", entry_rev=3)
        self.assertEqual(self.focus(a)["goal_check"]["open"], ["delivery"])
        self.record(a, 4, "verification", evidence=PROOF, progress=observation)
        result = self.record(a, 5, "checkpoint", next_step="rerun relevant check",
                             progress={"status":"changed", "target":"delivery"})
        self.assertEqual(result["goal_check"]["review"], "retest_due")
        self.assertEqual(self.focus(a, view="history")["items"][0]["target_updates"][0]["status"], "changed")
        preview = self.use("handoff", task_id=a, rev=6)
        self.assertEqual(preview["goal_check"]["open"], ["delivery"])
        self.assertNotIn("goal_check", preview["packet"])

    def test_opt_out_errors_empty_events_and_assignment_never_arm(self):
        task = self.use("open", goal="One", watch=["a"])
        arm = self.event("mcp__context-canvas__canvas_open", 1, task)
        other = self.client(CONTEXT_CANVAS_SPACE="another")
        for desk in [other, self.client(CONTEXT_CANVAS_VOLATILE="1"),
                     self.client(CONTEXT_CANVAS_ASSIGNMENT=task["task_id"]+"@1")]:
            self.assertIsNone(tasks.goals.after_tool(desk, arm, now=0))
        for bad in [dict(arm, hook_event_name="PreToolUse"), dict(arm, turn_id=""),
                    dict(arm, tool_response={"isError":True, "structuredContent":task}),
                    dict(arm, tool_response={"structuredContent":dict(task,replayed=True)}),
                    dict(arm, tool_response={"structuredContent":dict(task,rev=18)})]:
            self.assertIsNone(tasks.goals.after_tool(self.desk, bad, now=0))
        with self.desk._transaction(False, False) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM goal_turns").fetchone()[0], 0)

    def test_one_review_until_the_same_target_is_rechecked(self):
        tid = self.start(watch=["delivery", "other"])
        advice = []
        for i in range(10):
            with patch.object(core, "now_iso", return_value=f"2030-01-01T{i:02}:00:00Z"):
                r = self.record(tid, i+1, "checkpoint", progress=dict(target="delivery", status="step"))
                if r["goal_check"].get("review"):
                    advice.append(i)
        self.assertEqual(advice, [2])
        for rev in range(11, 13):
            with patch.object(core, "now_iso", return_value=f"2030-01-01T{rev:02}:00:00Z"):
                r = self.record(tid, rev, "checkpoint", progress=dict(target="other", status="step"))
                self.assertNotIn("review", r["goal_check"])
        with patch.object(core, "now_iso", return_value="2030-01-01T13:00:00Z"):
            r = self.record(tid, 13, "checkpoint", progress=dict(target="other", status="step"))
            self.assertEqual(r["goal_check"]["review"], "progress_due")

    def test_no_identity_no_preflight_and_no_empty_map(self):
        status = self.use("focus", view="status")
        self.assertFalse(status["hooks_required"])
        self.assertEqual(status["space"], "personal")
        self.assertTrue(status["classic_available"])
        self.assertEqual(self.use("focus", query="test")["items"], [])
        self.assertFalse(self.root.exists())
        first = self.start("九窗延遲")
        second = self.start("九窗延遲")
        self.assertNotEqual(first, second)
        found = self.use("focus", query="九窗", client=self.client())
        self.assertEqual({r["task_id"] for r in found["items"]}, {first, second})
        self.assertEqual(found["selection"], "explicit")
        self.assertFalse(list(self.root.glob("cc-*")))
        self.assertFalse((self.root / "_project-links.json").exists())

    def test_interrupt_returns_to_checkpoint_without_cross_writes(self):
        a = self.start()
        self.record(a, 1, "pause", next_step="Repeat with the same inputs")
        before = self.focus(a)
        sibling = self.start("Reject expired gestures", return_to=a)
        self.record(sibling, 1, "verification", evidence=PROOF)
        result = self.record(sibling, 2, "complete", evidence=PROOF)
        self.assertEqual(result["return_to"], a)
        self.assertEqual(self.focus(a), before)
        self.assertEqual(before["next_step"], "Repeat with the same inputs")
        self.record(a, 2, "resume")
        self.assertEqual(self.focus(a)["state"], "active")
        self.assertIsNone(self.focus(sibling)["next_step"])
        with self.rejects("closed task"):
            self.record(sibling, 3, "note")

    def test_volatile_and_multiple_spaces_never_list_each_other(self):
        secret = self.start("Shared title", temporary=True)
        self.assertFalse(self.root.exists())
        self.assertEqual(self.focus(secret)["storage"], "process")
        self.assertFalse(self.use("focus", client=self.client(), query="Shared", temporary=True)["items"])
        space_a = self.client(CONTEXT_CANVAS_SPACE="A")
        space_b = self.client(CONTEXT_CANVAS_SPACE="B")
        status = self.use("focus", client=space_a, view="status")
        self.assertEqual(status["space"], "A")
        self.assertFalse(status["classic_available"])
        a = self.start("Shared title", client=space_a)
        visible = self.use("focus", client=space_b, query="Shared")
        self.assertEqual(visible["items"], [])
        with self.rejects("unavailable"):
            self.focus(a, client=space_b)
        with self.rejects("invalid arguments"):
            self.use("focus", query="Shared", space="A")
        with self.rejects("invalid host"):
            self.use("focus", client=self.client(CONTEXT_CANVAS_SPACE="../mixed"), view="status")
        self.desk.close()
        with self.rejects("unavailable"):
            self.focus(secret)

    def test_handoff_scope_choice_is_local_until_reviewed(self):
        def preview(observed):
            task = self.start("Prepare a report and check delivery", watch=["report", "delivery"])
            self.record(task, 1, "verification", summary="Report created", evidence=PROOF,
                        progress=dict(target="report", status="verified", observed="report"))
            self.record(task, 2, "verification", summary="Checked the available receipt",
                        progress=dict(target="delivery", status="verified", observed=observed),
                        evidence=PROOF, next_step="Review the result")
            return task, self.use("handoff", task_id=task, rev=3)

        _, done = preview("delivery")
        task, partial = preview("service")
        self.assertEqual(done["goal_check"]["open"], [])
        self.assertEqual(partial["goal_check"]["open"], ["delivery"])
        self.assertEqual(partial["packet"], done["packet"])
        self.assertFalse(partial["packet"]["needs_recheck"])
        self.assertNotIn("suggestion", done)
        self.assertEqual(partial["suggestion"]["reason"], "scope_mismatch")
        draft = partial["suggestion"]["next_step"]
        self.assertIn("receipt", draft)
        self.assertIn("do not repeat", draft.lower())
        self.assertNotIn("service", draft)
        self.assertEqual(self.use("handoff", task_id=task, rev=3), partial)
        other = self.client(CONTEXT_CANVAS_SPACE="recipient")
        for step in (draft, "先核對此版的交付回執。結果不明時不要重送。"):
            chosen = self.use("handoff", task_id=task, rev=3, next_step=step)
            self.assertNotIn("suggestion", chosen)
            packet = chosen["packet"]
            self.assertEqual(packet.keys(), done["packet"].keys())
            self.assertEqual({k for k in packet if packet[k] != done["packet"][k]},
                             {"next_step", "digest"})
            imported = self.use("open", client=other, packet=packet)
            self.assertNotEqual(imported["task_id"], task)
            self.assertIn("unverified", imported["notice"])
            resumed = self.focus(imported["task_id"], client=other)
            self.assertEqual(resumed["next_step"], step)
            self.assertNotIn("goal_check", resumed)
            self.assertEqual(resumed["blockers"], [])
        self.assertEqual(self.focus(task)["next_step"], "Review the result")
        self.record(task, 3, "verification", evidence=PROOF,
                    progress=dict(target="delivery", status="verified", observed="delivery"))
        with self.rejects("revision changed"):
            self.use("handoff", task_id=task, rev=3, next_step=draft)
        self.assertNotIn("suggestion", self.use("handoff", task_id=task, rev=4))

    def test_handoff_draft_is_independent_of_private_labels_and_evidence(self):
        drafts = []
        for tag in ("SecretA", "PrivateB"):
            proof = dict(PROOF, pointer=f"{tag}/internal.log")
            t = self.start("Review", watch=[tag], limits="Read only")
            self.record(t, 1, "verification", evidence=proof,
                        progress=dict(target=tag, status="verified", observed=tag + ".probe"))
            result = self.use("handoff", task_id=t, rev=2)
            draft = result["suggestion"]
            drafts.append(draft)
            packet = self.use("handoff", task_id=t, rev=2, next_step=draft["next_step"])["packet"]
            self.assertEqual(packet["limits"], "Read only")
            for private in (tag, t, proof["pointer"], proof["sha256"]):
                self.assertNotIn(private, json.dumps([draft, packet]))
            with self.rejects("invalid packet"):
                self.use("open", packet=dict(packet, suggestion=draft))
        self.assertEqual(drafts[0], drafts[1])

    def test_handoff_uses_current_checks_without_turning_gaps_into_blockers(self):
        t = self.start(watch=["report", "delivery"])

        def check(rev, reason=None, blocked=False):
            preview = self.use("handoff", task_id=t, rev=rev)
            self.assertEqual(preview["packet"]["needs_recheck"], blocked)
            self.assertEqual(preview["requires_revalidation"], blocked)
            if reason is None:
                self.assertNotIn("suggestion", preview)
                return
            self.assertEqual(preview["suggestion"]["reason"], reason)
            step = preview["suggestion"]["next_step"]
            self.assertLessEqual(len(step), tasks.SMALL["maxLength"])
            self.assertIn("do not repeat", step.lower())
            self.assertNotIn("suggestion", self.use("handoff", task_id=t, rev=rev, next_step=step))

        check(1)
        passed = dict(target="report", status="verified", observed="report")
        self.record(t, 1, "verification", evidence=PROOF, progress=passed)
        check(2, "open")
        self.record(t, 2, "checkpoint", next_step="Check inputs",
                    progress=dict(target="report", status="changed"))
        check(3, "changed")
        self.record(t, 3, "verification", evidence=PROOF, progress=dict(passed, status="failed"))
        check(4, "failed")
        self.record(t, 4, "verification", evidence=PROOF, progress=passed)
        self.record(t, 5, "invalidate", entry_rev=5)
        check(6, "invalidated")
        self.record(t, 6, "blocker", next_step="Wait for access",
                    progress=dict(target="delivery", status="blocked"))
        check(7, "blocker", True)
        self.record(t, 7, "resolve", entry_rev=7)
        check(8, "invalidated")
        self.record(t, 8, "verification", evidence=PROOF, progress=passed)
        self.record(t, 9, "decision", next_step="Wait for owner",
                    progress=dict(target="delivery", status="deferred", user_change=True))
        check(10)
        self.record(t, 10, "decision", next_step="Review the receipt",
                    progress=dict(target="delivery", status="resumed", user_change=True))
        check(11)
        self.record(t, 11, "checkpoint", progress=dict(target="delivery", status="step"))
        check(12, "open")
        self.record(t, 12, "checkpoint", next_step="Review the receipt",
                    progress=dict(target="delivery", status="checked"))
        check(13)
        self.record(t, 13, "decision",
                    progress=dict(target="delivery", status="withdrawn", user_change=True))
        check(14)

    def test_handoff_keeps_ordinary_and_reviewed_steps_quiet(self):
        task = self.start(next_step="Read the local log")
        self.assertNotIn("suggestion", self.use("handoff", task_id=task, rev=1))
        self.record(task, 1, "blocker", summary="Access unavailable")
        result = self.use("handoff", task_id=task, rev=2)
        self.assertEqual(result["suggestion"]["reason"], "blocker")
        self.assertNotIn("suggestion", self.use("handoff", task_id=task, rev=2,
                                                summary="Wait for access before checking the log."))
        self.record(task, 2, "note", summary=result["suggestion"]["next_step"])
        self.assertNotIn("suggestion", self.use("handoff", task_id=task, rev=3))
        self.record(task, 3, "resolve", entry_rev=2)
        self.assertNotIn("suggestion", self.use("handoff", task_id=task, rev=4))

    def test_packet_is_portable_bounded_and_untrusted(self):
        a = self.start("Check transport", limits="Offline only")
        self.record(a, 1, "finding", evidence=PROOF, summary="Original claim", next_step="Run again")
        b = self.use("handoff", task_id=a, rev=2, summary="Selected text")
        packet = b["packet"]
        self.assertNotIn("test-output", str(packet))
        self.assertNotIn(a, str(packet))
        self.assertEqual(packet["limits"], "Offline only")
        other = self.client(CONTEXT_CANVAS_SPACE="elsewhere")
        imported = self.use("open", client=other, packet=packet)
        self.assertNotEqual(imported["task_id"], a)
        self.assertIn("unverified", imported["notice"])
        info = self.focus(imported["task_id"], client=other)
        self.assertEqual(info["recent"][0]["summary"], "Selected text")
        self.assertEqual(info["imported"]["source_rev"], 2)
        with self.rejects("packet changed"):
            self.use("open", packet=dict(packet, goal="replaced"))
        with self.rejects("invalid packet"):
            self.use("open", packet=dict(packet, assignee="impostor"))
        with self.rejects("revision changed"):
            self.use("handoff", task_id=a, rev=1)

    def test_fresh_profile_can_create_a_first_durable_task(self):
        with patch.dict(os.environ, {"LOCALAPPDATA": str(self.root.parent)}):
            os.environ.pop(core.TEST_MODE_ENV, None)
            os.environ.pop(core.TEST_ROOT_ENV, None)
            client = tasks.TaskDesk(core)
            self.addCleanup(client.close)
            self.assertFalse((self.root.parent / "Codex").exists())
            self.use("focus", client=client, view="status")
            self.assertFalse((self.root.parent / "Codex").exists())
            created = self.use("open", client=client, goal="First task")
            self.assertEqual(self.focus(created["task_id"], client=client)["goal"], "First task")
            self.assertEqual(created["space"], "personal")
            self.assertEqual(created["storage"], "local")

    def test_blockers_travel_in_the_packet_without_leaking_the_original_title(self):
        a = self.start("Internal client")
        for rev in range(1, 10):
            self.record(a, rev, "blocker")
        self.assertTrue(self.focus(a)["more_blockers"])
        packet = self.use("handoff", task_id=a, rev=10, goal="Check the report",
                          summary="Missing report")["packet"]
        self.assertTrue(packet["needs_recheck"])
        self.assertNotIn("Internal client", str(packet))
        parent = self.start(temporary=True)
        other = self.use("open", packet=packet, parent_id=parent, parent_rev=1)["task_id"]
        proposal = self.submit(other, evidence=PROOF)
        with self.rejects("recheck the imported"):
            self.review(parent, 1, proposal)
        self.assertEqual(self.focus(other)["blockers"], [1])
        with self.rejects("blockers"):
            self.record(other, 1, "complete", evidence=PROOF)
        self.record(other, 1, "resolve", entry_rev=1)
        self.assertEqual(self.record(other, 2, "complete", evidence=PROOF)["return_to"], parent)
        self.review(parent, 1, self.submit(other, rev=3, evidence=PROOF))
        self.assertEqual(self.focus(a)["rev"], 10)

    def test_receipt_replays_once_and_never_confuses_different_inputs(self):
        a = self.start(request_id="create-A")
        self.assertEqual(a, self.start(request_id="create-A"))
        with self.rejects("different input"):
            self.start("Other intent", request_id="create-A")
        old = self.record(a, 1, "checkpoint", request_id="checkpoint-A")
        self.record(a, 2, "decision")
        replay = self.record(a, 1, "checkpoint", request_id="checkpoint-A", client=self.client())
        self.assertTrue(replay["replayed"])
        self.assertEqual(self.focus(a)["rev"], 3)
        receipt = self.use("focus", view="receipt", request_id="checkpoint-A")["receipt"]
        self.assertEqual(receipt, {k: old[k] for k in ("task_id", "rev", "state", "request_id")})
        self.assertIsNone(self.use("focus", view="receipt", request_id="unknown")["receipt"])
        with self.rejects("revision changed"):
            self.record(a, 1, "note")

    def test_parent_links_and_prerequisites_have_different_meanings(self):
        a, b = self.start(), self.start()
        self.record(b, 1, "attach", related_id=a, related_rev=1)
        self.assertEqual(self.focus(a, view="children")["items"][0]["task_id"], b)
        with self.rejects("cycle"):
            self.record(a, 1, "attach", related_id=b, related_rev=2)
        self.assertFalse(self.focus(a)["waiting_on"])
        self.record(a, 1, "require", related_id=b, related_rev=2)
        with self.rejects("cycle"):
            self.record(b, 2, "require", related_id=a, related_rev=2)
        with self.rejects("prerequisite"):
            self.record(a, 2, "complete", evidence=PROOF)
        self.record(b, 2, "complete", evidence=PROOF)
        self.assertEqual(self.focus(a)["waiting_on"], [b])
        self.record(a, 2, "recheck", related_id=b, related_rev=3, evidence=PROOF)
        self.assertFalse(self.focus(a)["waiting_on"])
        self.record(b, 3, "invalidate", entry_rev=3)
        current = self.focus(a, since_rev=3)
        self.assertTrue(current["map_unchanged"])
        self.assertEqual(current["waiting_on"], [b])
        self.record(a, 3, "release", related_id=b, related_rev=4)
        self.record(a, 4, "complete", evidence=PROOF)

    def test_record_facts_and_resolve_only_real_blockers(self):
        a = self.start()
        for kind in ["verification", "finding", "complete"]:
            with self.rejects("evidence"):
                self.record(a, 1, kind)
        self.record(a, 1, "blocker")
        with self.rejects("remaining blockers"):
            self.record(a, 2, "complete", evidence=PROOF)
        with self.rejects("resolve an open"):
            self.record(a, 2, "resolve", entry_rev=1)
        self.record(a, 2, "resolve", entry_rev=2)
        self.record(a, 3, "complete", evidence=PROOF)
        result = self.focus(a, view="history")
        self.assertEqual(result["items"][2]["closed_by"], 3)
        self.assertEqual(result["items"][0]["evidence"], PROOF)

    def test_two_independent_results_and_changed_baseline(self):
        a = self.start()
        x, y = self.child(a), self.child(a)
        px = self.submit(x, evidence=PROOF)
        py = self.submit(y, evidence=PROOF)
        self.assertEqual(self.focus(a)["pending_offers"], 2)
        self.assertEqual(self.focus(a)["rev"], 1)
        first = self.review(a, 1, px, request_id="adopt-x")
        self.assertEqual(first["rev"], 2)
        packet = self.use("handoff", task_id=a, rev=2)["packet"]
        self.assertEqual(packet["summary"], "Compare the results")
        self.assertFalse(packet["needs_recheck"])
        self.assertTrue(self.review(a, 1, px, request_id="adopt-x")["replayed"])
        with self.rejects("already been decided"):
            self.review(a, 2, px)
        with self.rejects("compare"):
            self.review(a, 2, py)
        self.review(a, 2, py, compared=True)
        self.assertEqual(len(self.focus(a, view="inbox")["items"]), 2)
        self.record(x, 1, "note")
        self.assertEqual(self.focus(a)["check_accepted"], [px])
        with self.rejects("outdated"):
            self.record(a, 3, "complete", evidence=PROOF)
        self.review(a, 3, px, decision="withdraw")
        self.assertEqual(self.focus(a)["check_accepted"], [])
        self.record(a, 4, "complete", evidence=PROOF)

    def test_return_without_evidence_and_partial_adoption(self):
        a = self.start()
        x = self.child(a)
        missing = self.submit(x)
        with self.rejects("evidence"):
            self.review(a, 1, missing)
        self.review(a, 1, missing, decision="return")
        good = self.submit(x, evidence=PROOF)
        self.review(a, 2, good, compared=True)
        other = self.submit(x, evidence=PROOF, summary="unconfirmed")
        self.review(a, 3, other, decision="decline")
        rows = self.focus(x, view="outbox")["items"]
        self.assertEqual({r["status"] for r in rows}, {"returned", "declined", "accepted"})


    def test_rotated_assignment_cannot_use_or_replay_old_access(self):
        parent = self.start("Private parent")
        x = self.child(parent, assignee="first")
        worker = self.client(CONTEXT_CANVAS_ASSIGNMENT=x+"@1")
        self.assertNotIn("parent_id", self.use("focus", client=worker))
        self.assertNotIn("Private parent", str(self.focus(x, client=worker)))
        for action, fields in [
            ("focus", {"query": "Private"}), ("focus", {"task_id": parent}),
            ("focus", {"view": "inbox"}), ("open", {"goal": "Another"}),
            ("record", {"task_id": x, "rev": 1, "kind": "complete", "summary": "done",
                        "evidence": PROOF}),
        ]:
            with self.rejects("outside"):
                self.use(action, client=worker, **fields)
        self.record(x, 1, "note", summary="old private note", client=worker)
        oid = self.submit(x, 2, evidence=PROOF, client=worker, request_id="worker-sent")
        next_assignment = self.record(x, 2, "assign", assignee="replacement")
        with self.rejects("no longer active"):
            self.submit(x, 2, evidence=PROOF, client=worker, request_id="worker-sent")
        with self.rejects("assignment or result changed"):
            self.review(parent, 1, oid)
        replacement = self.client(CONTEXT_CANVAS_ASSIGNMENT=next_assignment["assignment"])
        self.assertNotIn("old private note", str(self.use("focus", view="history", client=replacement)))
        self.record(x, 3, "retire")
        with self.rejects("no longer active"):
            self.use("focus", client=replacement)
        self.record(x, 4, "detach")
        self.assertIsNone(self.focus(x)["parent_id"])

    def test_one_explicit_classic_handoff_does_not_import_old_history(self):
        store = core.CanvasStore(self.root)
        old = core.derive_canvas_id("fixture-source")
        store.initialize(old, goal="Selected project")
        store.initialize(core.derive_canvas_id("fixture-other"), goal="Other project")
        before = store.read(old)
        args = dict(legacy_id=old, expected_sha256=core.canvas_sha256(before),
                    summary="Chosen result", next_step="Verify the original inputs")
        packet = self.use("handoff", **args)["packet"]
        self.assertNotIn(old, str(packet))
        with self.rejects("default owner"):
            self.use("handoff", client=self.client(CONTEXT_CANVAS_SPACE="separate"), **args)
        with self.rejects("revision changed"):
            self.use("handoff", **dict(args, expected_sha256="0"*64))
        self.use("open", packet=packet)
        items = self.use("focus", view="list")["items"]
        self.assertEqual([i["goal"] for i in items], ["Selected project"])
        self.assertEqual(before, store.read(old))

    def test_accepted_child_depends_on_revised_input(self):
        source = self.start()
        self.record(source, 1, "complete", evidence=PROOF)
        parent = self.start()
        child = self.child(parent)
        self.record(child, 1, "require", related_id=source, related_rev=2)
        proposal = self.submit(child, 2, evidence=PROOF)
        self.review(parent, 1, proposal)
        with self.rejects("cycle"):
            self.record(child, 2, "require", related_id=parent, related_rev=2)
        self.record(source, 2, "invalidate", entry_rev=2)
        self.assertIn(proposal, self.focus(parent, since_rev=2)["check_accepted"])
        stale = self.use("handoff", task_id=parent, rev=2)
        self.assertTrue(stale["packet"]["needs_recheck"])
        self.assertEqual(stale["suggestion"]["reason"], "inputs")
        self.assertNotIn(source, stale["suggestion"]["next_step"])
        with self.rejects("outdated"):
            self.record(parent, 2, "complete", evidence=PROOF)

    def test_transaction_rolls_back_if_receipt_cannot_be_completed(self):
        tid = self.start()
        old = self.desk._bump
        def fail(*args, **kwargs):
            old(*args, **kwargs)
            raise sqlite3.OperationalError("simulated disconnect")
        with patch.object(self.desk, "_bump", side_effect=fail):
            with self.rejects("original receipt"):
                self.record(tid, 1, "note", request_id="lost")
        self.assertEqual(self.focus(tid)["rev"], 1)
        self.assertIsNone(self.use("focus", view="receipt", request_id="lost")["receipt"])
        self.record(tid, 1, "note", request_id="lost")
        self.assertEqual(self.focus(tid)["rev"], 2)

    def test_bounded_history_and_secret_rejection(self):
        x = self.start(temporary=True)
        for rev in range(1, 14):
            self.record(x, rev, "note", summary="測" * 600)
        self.assertEqual(self.focus(x, view="history")["next_offset"], 8)
        self.assertEqual(len(self.focus(x, view="history", offset=8)["items"]), 6)
        self.assertTrue(self.focus(x)["more_history"])
        self.assertEqual(self.focus(x, since_rev=14)["recent"], [])
        for change in ({"summary": "a" * 601}, {"rev": True}, {"summary": "secret" + "\n"},
                       {"evidence": {"pointer": "snapshot://unbound", "sha256": "0"*64}},
                       {"summary": "Bearer " + "a" * 60}, {"summary": "\ud800"}):
            with self.assertRaises(core.CanvasError):
                self.use("record", **dict({"task_id": x, "rev": 14, "kind": "note",
                                           "summary": "valid"}, **change))
        self.assertEqual(self.focus(x)["rev"], 14)

    def test_long_unicode_proposals_remain_readable_after_review(self):
        parent = self.start("🔍" * 600, temporary=True)
        child = self.child(parent)
        for rev in range(1, 9):
            offer = self.submit(child, evidence=dict(PROOF, pointer="🔍" * 240),
                                summary="🔍" * 600, limits="🔍" * 240, request_id=f"proposal-{rev}")
            self.use("review", task_id=parent, rev=rev, offer_id=offer, decision="decline",
                     reason="🔍" * 600)
        self.assertEqual(len(self.focus(parent, view="inbox")["items"]), 8)

    def test_retry_same_proposal_and_intentional_resubmission(self):
        parent = self.start(temporary=True)
        child = self.child(parent)
        first = self.submit(child, evidence=PROOF)
        self.assertEqual(first, self.submit(child, evidence=PROOF))
        self.review(parent, 1, first, decision="return")
        self.assertEqual(first, self.submit(child, evidence=PROOF))
        second = self.submit(child, evidence=PROOF, request_id="new-intent")
        self.assertNotEqual(first, second)
        self.assertEqual(self.focus(parent)["pending_offers"], 1)

    def test_incompatible_storage_and_hard_link_are_rejected(self):
        x = self.start()
        path = next((self.root / "_tasks").glob("*.sqlite3"))
        connection = sqlite3.connect(path)
        try:
            connection.execute("PRAGMA user_version=2")
        finally:
            connection.close()
        with self.rejects("unknown task format"):
            self.record(x, 1, "note")
        before = path.read_bytes()
        try:
            os.link(path, path.with_name("other"))
        except OSError:
            self.skipTest("hard links unavailable")
        with self.rejects("hard-linked"):
            self.focus(x)
        self.assertEqual(before, path.read_bytes())

    def wire(self, requests, **env):
        messages = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
        for n, (name, args) in enumerate(requests, 3):
            messages.append({"jsonrpc": "2.0", "id": n, "method": "tools/call",
                             "params": {"name": name, "arguments": args}})
        payload = b"".join(json.dumps(m).encode()+b"\n" for m in messages)
        p = subprocess.run([sys.executable, "-B", "-I", str(MCP)], input=payload,
                           capture_output=True, env={**os.environ, **env}, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        rows = [json.loads(line) for line in p.stdout.splitlines()]
        self.assertEqual(len(rows), len(messages)-1)
        return rows[1]["result"]["tools"], rows[2:]

    def test_restricted_hosts_never_fall_back_to_personal_hooks_or_cli(self):
        for field, value in (("CONTEXT_CANVAS_SPACE", "private"),
                             ("CONTEXT_CANVAS_ASSIGNMENT", "invalid"),
                             ("CONTEXT_CANVAS_VOLATILE", "1")):
            host = {**os.environ, field: value}
            for action in ("hook-session-start", "hook-user-prompt-submit", "hook-post-tool-use", "list"):
                with self.subTest(setting=field, action=action):
                    p = subprocess.run([sys.executable, "-B", "-I", str(HERE/"context_canvas.py"), action],
                                       input=b'{"source":"startup","session_id":"test"}',
                                       capture_output=True, env=host, timeout=30)
                    if action == "list":
                        self.assertEqual(p.returncode, 2)
                        self.assertIn(b"classic maps", p.stderr)
                    else:
                        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b"", b""))
        self.assertFalse(self.root.exists())

    def test_memory_only_mcp_does_not_require_any_writable_location(self):
        _, calls = self.wire([("canvas_open", {"goal": "Detour", "temporary": True}),
                              ("canvas_open", {"goal": "Durable"}),
                              ("canvas_focus", {"query": "Detour", "temporary": True})],
                             **{core.TEST_ROOT_ENV: "invalid-relative-path"})
        created, failed, found = [r["result"] for r in calls]
        self.assertFalse(created["isError"])
        self.assertTrue(failed["isError"])
        self.assertEqual(found["structuredContent"]["items"][0]["task_id"],
                         created["structuredContent"]["task_id"])
        self.assertFalse(self.root.exists())

    def test_mcp_handoff_draft_across_processes(self):
        t = self.start("Confirm receipt", watch=["receipt"])
        self.record(t, 1, "verification", evidence=PROOF,
                    progress=dict(target="receipt", status="verified", observed="network"))

        def call(name, space="personal", **args):
            _, replies = self.wire([("canvas_" + name, args)], CONTEXT_CANVAS_SPACE=space)
            result = replies[0]["result"]
            self.assertFalse(result["isError"], result)
            return result["structuredContent"]

        preview = call("handoff", task_id=t, rev=2)
        draft = preview["suggestion"]["next_step"]
        packet = call("handoff", task_id=t, rev=2, next_step=draft)["packet"]
        imported = call("open", space="other", packet=packet)
        self.assertIn("unverified", imported["notice"])
        resumed = call("focus", space="other", task_id=imported["task_id"])
        self.assertEqual(resumed["next_step"], draft)
        self.assertNotIn("network", json.dumps(resumed))
        self.assertNotIn("suggestion", resumed)
        self.assertNotIn("goal_check", resumed)

    def test_mcp_restart_cli_handoff_and_worker_surface(self):
        listed, calls = self.wire([("canvas_open", {"goal": "Latency comparison"})])
        self.assertIn("canvas_start", {r["name"] for r in listed})
        self.assertTrue(tasks.SCHEMAS.keys() <= {r["name"] for r in listed})
        x = calls[0]["result"]["structuredContent"]["task_id"]
        _, followup = self.wire([("canvas_focus", {"query": "Latency"}),
                                 ("canvas_open", {"parent_id": x, "parent_rev": 1,
                                                  "assignee": "reader", "goal": "Compare"})])
        self.assertEqual(followup[0]["result"]["structuredContent"]["items"][0]["task_id"], x)
        link = followup[1]["result"]["structuredContent"]["assignment"]
        tools, actions = self.wire([("canvas_focus", {}), ("canvas_list", {}),
                                    ("canvas_review", {}), ("canvas_focus", {"task_id": x})],
                                   CONTEXT_CANVAS_ASSIGNMENT=link)
        self.assertEqual({r["name"] for r in tools}, set(tasks.WORKER_TOOLS))
        self.assertEqual(actions[0]["result"]["structuredContent"]["goal"], "Compare")
        self.assertIn("error", actions[1])
        for action in actions[2:]:
            self.assertTrue(action["result"]["isError"])
        p = subprocess.run([sys.executable, "-B", "-I", str(CLI), "focus", x],
                           capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["children"], 1)

    def test_concurrent_review_has_one_winner(self):
        a = self.start()
        proposals = [self.submit(self.child(a), evidence=PROOF) for _ in range(2)]
        procs = []
        for offer in proposals:
            data = json.dumps({"task_id": a, "rev": 1, "decision": "accept",
                               "offer_id": offer, "reason": "checked"}).encode()
            p = subprocess.Popen([sys.executable, "-B", "-I", str(CLI), "review"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            p.stdin.write(data)
            p.stdin.close()
            p.stdin = None
            procs.append(p)
        outputs = [p.communicate(timeout=60) for p in procs]
        self.assertEqual(sorted(p.returncode for p in procs), [0, 2], outputs)
        self.assertIn("revision changed", str(outputs))
        self.assertEqual(self.focus(a)["pending_offers"], 1)
        self.assertEqual(self.focus(a)["rev"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
