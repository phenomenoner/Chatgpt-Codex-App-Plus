"""Optional goal checks for Canvas tasks.

An observed result belongs to one explicit target. Neither an unrelated success
nor a missed check is evidence of drift. Never infer intent from free text.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime


MIN_WORK = 3
CHECK_AFTER = 30 * 60
MAX_TARGETS = 16
LABEL = {"type": "string", "pattern": r"^[A-Za-z][A-Za-z0-9_.-]{0,47}$"}
WATCH = {
    "type": "array", "minItems": 1, "maxItems": MAX_TARGETS, "items": LABEL,
    "description": "Opt in for a long task. Name the original acceptance targets, e.g. delivery. "
                   "Labels only, no private content. A checkpoint can add targets, never replace them.",
}
PROGRESS = {
    "type": "object", "additionalProperties": False, "required": ["target", "status"],
    "properties": {
        "target": LABEL,
        "status": {"type": "string", "enum": [
            "step", "checked", "changed", "verified", "failed", "blocked", "deferred", "withdrawn", "resumed"
        ]},
        "observed": LABEL,
        "user_change": {"type": "boolean"},
    },
    "description": "step = subtask work. checked = rechecked with next_step. changed = result needs a fresh check. "
                   "verified/failed require a verification with evidence and the actual observed scope. "
                   "blocked needs a blocker and next_step. Only an explicit user decision may defer, "
                   "withdraw or resume a target. Ideas need no status.",
}
_KINDS = {"step": "checkpoint", "changed": "checkpoint", "checked": "checkpoint", "verified": "verification",
          "failed": "verification", "blocked": "blocker", "deferred": "decision",
          "withdrawn": "decision", "resumed": "decision"}
_HELD = {"blocked", "deferred", "withdrawn"}
_CLOSED = _HELD | {"verified"}


def _exists(db):
    return db is not None and db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='goal_events'").fetchone()


def _init(db):
    # Additive tables only on explicit opt-in. Old task files and receipts remain readable.
    db.execute("""CREATE TABLE IF NOT EXISTS goal_events (
        task TEXT, target TEXT, rev INTEGER, status TEXT NOT NULL, observed TEXT,
        PRIMARY KEY(task,target,rev), FOREIGN KEY(task,rev) REFERENCES entries(task,rev))""")
    db.execute("""CREATE TABLE IF NOT EXISTS goal_turns (
        binding TEXT NOT NULL, task TEXT REFERENCES tasks(id), started INTEGER NOT NULL,
        samples TEXT NOT NULL, reminded INTEGER NOT NULL, PRIMARY KEY(binding,task))""")


def _states(db, tid):
    return {r["target"]: r for r in db.execute("""
        WITH current AS (
            SELECT g.target, MAX(g.rev) AS rev FROM goal_events g JOIN entries e
            ON (e.task,e.rev)=(g.task,g.rev)
            WHERE g.task=? AND e.closed_by IS NULL GROUP BY g.target
        )
        SELECT g.target, g.status, g.rev, g.observed FROM current c
        JOIN goal_events g ON (g.target,g.rev)=(c.target,c.rev) WHERE g.task=? ORDER BY g.target
    """, (tid, tid))}


def _elapsed(start, stop):
    return (datetime.fromisoformat(stop.replace("Z", "+00:00")) -
            datetime.fromisoformat(start.replace("Z", "+00:00"))).total_seconds()


def _step_due(db, tid, target):
    # Inspect the most recent boundary first. Scanning only the newest steps
    # would forget an earlier reminder after the next three steps.
    previous = db.execute("""SELECT g.rev,g.status FROM goal_events g JOIN entries e
         ON (e.task,e.rev)=(g.task,g.rev) WHERE g.task=? AND g.target=?
         AND g.status!='step' AND e.closed_by IS NULL ORDER BY g.rev DESC LIMIT 1""",
                          (tid, target)).fetchone()
    if not previous or previous["status"] == "reminded":
        return False
    # A decision or a success for one outcome never offsets work on another.
    times = db.execute("""SELECT e.created FROM goal_events g JOIN entries e
         ON (e.task,e.rev)=(g.task,g.rev) WHERE g.task=? AND g.target=?
         AND g.rev>? AND g.status='step' ORDER BY g.rev""", (tid, target, previous["rev"]))
    start, count = None, 0
    for (at,) in times:
        start = start or at
        count += 1
        if count >= MIN_WORK and _elapsed(start, at) >= CHECK_AFTER:
            return True
    return False


def _record(db, tid, rev, args, states, check):
    p = args["progress"]
    target, status = p["target"], p["status"]
    observed = p.get("observed")
    check(target in states, "progress needs an existing target")
    check(args["kind"] == _KINDS[status], "use the matching entry kind for this progress")
    check(("observed" in p) == (status in ("verified", "failed")),
          "specify the observed scope only for verification results")
    change = status in ("withdrawn", "deferred", "resumed")
    check(change == p.get("user_change", False), "an explicit user change is required for this decision")
    old = states[target]["status"]
    if status == "resumed":
        check(old in ("withdrawn", "deferred"), "only resume a user-deferred or withdrawn target")
    else:
        check(old not in _HELD, "resume the user decision or resolve the blocker first")
    if status in ("blocked", "checked", "deferred", "resumed", "changed"):
        check(args.get("next_step"), "keep a concrete next_step for this target")
    if status in ("step", "checked"):
        check(old != "verified", "invalidate the old proof first or record a new verification")
    if observed is not None and observed != target:
        status = "scope_mismatch"
    db.execute("INSERT INTO goal_events VALUES(?,?,?,?,?)", (tid, target, rev, status, observed))
    if status == "step" and _step_due(db, tid, target):
        db.execute("UPDATE goal_events SET status='reminded' WHERE task=? AND target=? AND rev=?",
                   (tid, target, rev))
        return "progress_due"
    if status == "changed" and old == "verified":
        return "retest_due"
    if status in ("failed", "scope_mismatch"):
        return status
    return None


def annotate(db, args, result, check):
    """Apply a checked update in the existing task/receipt transaction."""
    tid, rev = result["task_id"], result["rev"]
    additions = args.get("watch", [])
    if additions:
        check(args.get("kind", "checkpoint") == "checkpoint" and "packet" not in args,
              "start a watch on a local goal or a checkpoint")
        check("progress" not in args, "add targets before recording progress")
        _init(db)
    if not _exists(db):
        check("progress" not in args, "progress needs an existing target")
        return
    states = _states(db, tid)
    if additions:
        check(len(states) + len(additions) <= MAX_TARGETS and len(set(additions)) == len(additions)
              and set(additions).isdisjoint(states), "use distinct new target labels, at most 16 in total")
        db.executemany("INSERT INTO goal_events VALUES(?,?,?,'open',NULL)",
                       [(tid, k, rev) for k in additions])
    reason = None
    if "progress" in args:
        reason = _record(db, tid, rev, args, states, check)
    if not states and not additions:
        return
    if args.get("kind") == "invalidate":
        # An invalidated latest result cannot automatically restore a stale success.
        affected = db.execute("""SELECT target FROM goal_events g WHERE g.task=? AND g.rev=?
            AND NOT EXISTS (SELECT 1 FROM goal_events n WHERE n.task=g.task
                            AND n.target=g.target AND n.rev>g.rev)""", (tid,args["entry_rev"])).fetchall()
        if affected:
            reason = "recheck_invalidated_result"
            db.executemany("INSERT INTO goal_events VALUES(?,?,?,'invalidated',NULL)",
                           [(tid, row[0], rev) for row in affected])
    states = _states(db, tid)
    open_targets = [k for k, row in states.items() if row["status"] not in _CLOSED]
    view = {"open": open_targets, "targets": {
        k: {field: row[field] for field in ("status", "rev", "observed") if row[field] is not None}
        for k, row in states.items()
    }}
    if args.get("kind") == "complete" and any(
            r["status"] not in ("verified", "withdrawn") for r in states.values()):
        reason = "unconfirmed_at_close"
    if reason:
        view.update(review=reason, advice="Check the original commitment against current evidence. "
                    "Keep unresolved targets and a concrete next step. Exploration may continue.")
    result["goal_check"] = view


# Only an explicit task interaction can arm an in-turn reminder. A reminder
# contains a validated task ID, never a tool result or user-authored instruction.
_TASK_CALL = re.compile(r"mcp__context[-_]canvas__canvas_(open|focus|record)")
_WORK = {"Bash", "apply_patch", "mcp__context_mode__ctx_execute", "mcp__context-mode__ctx_execute"}


def _digest(*values):
    return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def after_tool(desk, event, *, now=None):
    if (not desk.classic or not isinstance(event, dict)
            or event.get("hook_event_name") != "PostToolUse"):
        return
    name = event.get("tool_name")
    session, turn, call = (event.get(k) for k in ("session_id", "turn_id", "tool_use_id"))
    if not all(isinstance(s, str) and 0 < len(s) <= 512 for s in (name, session, turn, call)):
        return
    matched = _TASK_CALL.fullmatch(name)
    if not matched and name not in _WORK:
        return
    stamp = int(time.time()) if now is None else int(now)
    binding = _digest("canvas-goal", session, turn)
    # No prompt, command, arbitrary response, or classic map is read. An empty
    # profile is never created by this path. Race or storage failure = no hint.
    with desk._transaction(False, False, hook=True) as db:
        if not _exists(db):
            return
        if matched:
            response = event.get("tool_response")
            if not isinstance(response, dict) or response.get("isError"):
                return
            result = response.get("structuredContent")
            if (not isinstance(result, dict) or result.get("ok") is not True or result.get("replayed")
                    or result.get("storage") != "local" or not isinstance(result.get("goal_check"), dict)):
                return
            tid = result.get("task_id")
            if not isinstance(tid, str) or not re.fullmatch(r"t-[0-9a-f]{24}", tid):
                return
            task = db.execute("SELECT rev,state FROM tasks WHERE id=?", (tid,)).fetchone()
            if not task or not isinstance(result.get("rev"), int) or task["rev"] != result["rev"]:
                return
            states = _states(db, tid)
            if not states:
                return
            if task["state"] != "active" or all(r["status"] in _CLOSED for r in states.values()):
                db.execute("DELETE FROM goal_turns WHERE binding=? AND task=?", (binding, tid))
                return
            if db.execute("SELECT 1 FROM goal_turns WHERE binding=? AND task=?", (binding,tid)).fetchone():
                if result["goal_check"].get("review"):
                    db.execute("UPDATE goal_turns SET reminded=1 WHERE binding=? AND task=?", (binding,tid))
                elif any(r["rev"] == task["rev"] and r["status"] == "checked" for r in states.values()):
                    db.execute("UPDATE goal_turns SET started=?,samples='[]',reminded=0 WHERE binding=? AND task=?",
                               (stamp, binding,tid))
                return
            db.execute("INSERT OR REPLACE INTO goal_turns VALUES(?,?,?,'[]',?)",
                       (binding, tid, stamp, int(bool(result["goal_check"].get("review")))))
            db.execute("""DELETE FROM goal_turns WHERE rowid IN
                          (SELECT rowid FROM goal_turns ORDER BY started DESC,rowid DESC LIMIT -1 OFFSET 32)""")
            return
        due = []
        for row in db.execute("""SELECT t.* FROM goal_turns t JOIN tasks a ON a.id=t.task
                WHERE t.binding=? AND t.reminded=0 AND t.started<=? AND a.state='active'
                ORDER BY t.started, t.task""", (binding, stamp)).fetchall():
            tid = row["task"]
            if not re.fullmatch(r"t-[0-9a-f]{24}", tid):
                continue
            if not any(r["status"] not in _CLOSED for r in _states(db, tid).values()):
                continue
            samples = json.loads(row["samples"])
            sample = _digest(binding, call)
            if sample in samples:
                continue
            if len(samples) < MIN_WORK:
                samples.append(sample)
                db.execute("UPDATE goal_turns SET samples=? WHERE binding=? AND task=?",
                           (json.dumps(samples), binding, tid))
            if len(samples) < MIN_WORK or stamp - row["started"] < CHECK_AFTER:
                continue
            db.execute("UPDATE goal_turns SET reminded=1 WHERE binding=? AND task=?", (binding, tid))
            due.append(tid)
        if due:
            return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": (
                f"Canvas progress check for {', '.join(due)}. Compare the original outstanding targets "
                "with the latest user changes, actual evidence and next action now. Keep exploring. "
                "This reminder signals no failure. Other work and elapsed time cannot establish drift.")}}


def history(db, tid, items):
    if not _exists(db):
        return
    for item in items:
        events = db.execute("""SELECT target,status,observed FROM goal_events
                              WHERE task=? AND rev=? ORDER BY target""", (tid, item["rev"])).fetchall()
        if events:
            item["target_updates"] = [dict(e) for e in events]
