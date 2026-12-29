#!/usr/bin/env python3
"""Hook-independent, local task maps. The MCP server and CLI share this contract.

A host selects one local space, optionally reducing a server to one assignment.
These are views for a trusted local account, not a sandbox for hostile shell users.
Task names and IDs never select a directory, a principal, or a legacy canvas.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import sys
from contextlib import contextmanager
from typing import Any

# SQLite is part of standard CPython distributions. Keep legacy tools available
# on installations built without it.
try:
    import sqlite3
except ImportError:
    sqlite3 = None

_GOAL_SPEC = importlib.util.spec_from_file_location("canvas_goals", Path(__file__).with_name("canvas_goals.py"))
if not _GOAL_SPEC or not _GOAL_SPEC.loader:
    raise ImportError("goal checks unavailable")
goals = importlib.util.module_from_spec(_GOAL_SPEC)
_GOAL_SPEC.loader.exec_module(goals)

VERSION = 1
APPLICATION = 0x43435431
PAGE = 8
MAX_LINKS = 16
# Only traverse inputs of this result. Prerequisites and accepted results both
# carry evidence. A graph of either kind can be acyclic while their union is not.
INPUTS = """WITH RECURSIVE inputs(id) AS (
    SELECT ?
    UNION SELECT d.needed FROM dependencies d JOIN inputs i ON d.task=i.id
    UNION SELECT o.child FROM offers o JOIN inputs i ON o.parent=i.id WHERE o.status='accepted'
) """
MAX_INPUT = 16 * 1024
MAX_REPLY = 64 * 1024  # Eight full proposals, including four-byte Unicode and review reasons.
MAX_REV = 2_147_483_647
TASK = r"^[tw]-[0-9a-f]{24}$"
OFFER = r"^o-[0-9a-f]{24}$"
LABEL = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
WORKER = r"^t-[0-9a-f]{24}@[1-9][0-9]{0,9}$"
IDENTIFIER = {"type": "string", "pattern": TASK}
REV = {"type": "integer", "minimum": 1, "maximum": MAX_REV}
REQUEST = {"type": "string", "pattern": LABEL,
           "description": "Stable retry key for one exact request. Use a fresh key for a new intent."}
NOTE = {"type": "string", "minLength": 1, "maxLength": 600}
SMALL = {"type": "string", "minLength": 1, "maxLength": 240}
PROOF = {
    "type": "object",
    "properties": {"pointer": SMALL, "sha256": {"type": "string", "pattern": "^[a-fA-F0-9]{64}$"}},
    "required": ["pointer", "sha256"], "additionalProperties": False,
}
PACKET = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "format": {"type": "string", "enum": ["task-brief/1"]},
        "goal": NOTE, "summary": NOTE, "next_step": SMALL, "limits": SMALL,
        "needs_recheck": {"type": "boolean"},
        "source_rev": REV, "source_map_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        "digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
    },
    "required": ["format", "goal", "summary", "next_step", "limits", "digest"],
}
TARGET = {"task_id": IDENTIFIER, "rev": REV, "request_id": REQUEST}
KINDS = (
    "note", "checkpoint", "decision", "assumption", "rejected", "finding", "verification",
    "blocker", "resolve", "pause", "resume", "complete", "abandon", "attach", "detach",
    "require", "release", "recheck", "assign", "retire", "invalidate",
)
WORKER_KINDS = ("note", "checkpoint", "decision", "assumption", "rejected", "finding",
                "verification", "blocker", "resolve", "pause", "resume")
VIEWS = ("brief", "history", "children", "inbox", "outbox", "dependencies",
         "status", "receipt", "list")


def tool(name, description, properties, *required):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties,
                            "required": list(required), "additionalProperties": False}}


TOOLS = [
    tool("canvas_open",
         "Start useful work ANY TIME with just goal. No hook, session ID or existing map needed. "
         "For a child pass parent_id + parent_rev. temporary=true lasts for this MCP process. "
         "For an explicit handoff use packet. For long work, watch original acceptance targets. "
         "Optional in-turn reminders require trusted hooks. No automatic history search.",
         {"goal": NOTE, "next_step": SMALL, "limits": SMALL, "parent_id": IDENTIFIER,
          "parent_rev": REV, "return_to": IDENTIFIER, "assignee": SMALL, "request_id": REQUEST,
          "temporary": {"type": "boolean"}, "packet": PACKET, "watch": goals.WATCH}),
    tool("canvas_focus",
         "Resume or switch. Pass task_id, or query for explicit rediscovery within the host's space. "
         "No global current task. Use view=history, children, dependencies, inbox, outbox or status. "
         "Use view=list only for intentional discovery. For receipt use request_id. "
         "Revalidate evidence before relying on it.",
         {"task_id": IDENTIFIER, "query": SMALL, "temporary": {"type": "boolean"},
          "view": {"type": "string", "enum": list(VIEWS)}, "request_id": REQUEST,
          "offset": {"type": "integer", "minimum": 0, "maximum": MAX_REV},
          "since_rev": REV}),
    tool("canvas_record",
         "Record a meaningful change at the current rev. Save next_step before switching. "
         "finding/verification/complete need evidence. Link with related_id + related_rev. "
         "resolve/invalidate use entry_rev. assign rotates a child assignment. "
         "Use progress at milestones, watch to add targets. Exploration is independent.",
         {**TARGET, "kind": {"type": "string", "enum": list(KINDS)}, "summary": NOTE,
          "next_step": SMALL, "evidence": PROOF, "related_id": IDENTIFIER,
          "related_rev": REV, "entry_rev": REV, "assignee": SMALL,
          "watch": goals.WATCH, "progress": goals.PROGRESS},
         "task_id", "rev", "kind", "summary"),
    tool("canvas_handoff",
         "Preview a portable, untrusted task brief. Inspect local goal_check and optional suggestion. "
         "Skip it or preview again at the same rev with a reviewed next_step and all redactions. "
         "Share only the reviewed packet. Evidence and permissions stay local. "
         "Import with canvas_open(packet=...).",
         {"task_id": IDENTIFIER, "rev": REV, "goal": NOTE, "summary": NOTE,
          "next_step": SMALL, "limits": SMALL,
          "legacy_id": {"type": "string", "pattern": "^cc-[0-9a-f]{64}$"},
          "expected_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"}}),
    tool("canvas_submit",
         "Submit one independent result from a child for parent review. No parent changes. "
         "Submit separately for partial adoption. Include evidence for verifiable results.",
         {**TARGET, "summary": NOTE, "evidence": PROOF, "limits": SMALL},
         "task_id", "rev", "summary"),
    tool("canvas_review",
         "Review one proposal at the parent's current rev. accept requires evidence. "
         "If the base changed, inspect the differences before setting compared=true. "
         "Return, decline or withdraw without erasing the original.",
         {**TARGET, "offer_id": {"type": "string", "pattern": OFFER},
          "decision": {"type": "string", "enum": ["accept", "return", "decline", "withdraw"]},
          "reason": NOTE, "compared": {"type": "boolean"}},
         "task_id", "rev", "offer_id", "decision", "reason"),
]
SCHEMAS = {t["name"]: t["inputSchema"] for t in TOOLS}
WORKER_TOOLS = ("canvas_focus", "canvas_record", "canvas_submit")

_SCHEMA = (
    """CREATE TABLE tasks (
        id TEXT PRIMARY KEY, goal TEXT NOT NULL, state TEXT NOT NULL, rev INTEGER NOT NULL,
        parent TEXT REFERENCES tasks(id), base INTEGER, back TEXT REFERENCES tasks(id),
        epoch INTEGER NOT NULL, assignee TEXT, limits_text TEXT, next_step TEXT, modified TEXT NOT NULL
    )""",
    "CREATE INDEX children ON tasks(parent, id)",
    """CREATE TABLE entries (
        task TEXT REFERENCES tasks(id), rev INTEGER, kind TEXT NOT NULL, summary TEXT NOT NULL,
        next_step TEXT, evidence TEXT, epoch INTEGER NOT NULL, created TEXT NOT NULL,
        closed_by INTEGER, PRIMARY KEY(task, rev)
    )""",
    "CREATE INDEX blockers ON entries(task, kind, closed_by, rev)",
    """CREATE TABLE dependencies (
        task TEXT REFERENCES tasks(id), needed TEXT REFERENCES tasks(id), observed INTEGER NOT NULL,
        PRIMARY KEY(task, needed)
    )""",
    """CREATE TABLE offers (
        id TEXT PRIMARY KEY, parent TEXT REFERENCES tasks(id), child TEXT REFERENCES tasks(id),
        epoch INTEGER NOT NULL, base INTEGER NOT NULL, source_rev INTEGER NOT NULL,
        summary TEXT NOT NULL, evidence TEXT, limits_text TEXT, status TEXT NOT NULL,
        created TEXT NOT NULL, decision_rev INTEGER, reason TEXT, reviewed TEXT
    )""",
    "CREATE INDEX inbox ON offers(parent, created, id)",
    "CREATE INDEX outbox ON offers(child, epoch, created, id)",
    "CREATE INDEX adopted ON offers(parent, status, child)",
    "CREATE TABLE origins(task TEXT PRIMARY KEY REFERENCES tasks(id), source_rev INTEGER, "
    "source_map_sha256 TEXT, digest TEXT)",
    """CREATE TABLE receipts (
        actor TEXT, key TEXT, signature TEXT NOT NULL, result TEXT NOT NULL,
        PRIMARY KEY(actor, key)
    )""",
)


def digest(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _handoff_suggestion(check, blocker, changed_inputs, packet):
    """Pick one check without interpolating private labels, observations or stored text."""
    states = {row["status"] for row in check.get("targets", {}).values()}
    if blocker:
        reason = "blocker"
        step = "A blocker remains. Check whether it has cleared and verify the outcome before proceeding."
    elif changed_inputs:
        reason = "inputs"
        step = "An input needs review. Check its current version and completion before relying on earlier results."
    elif "invalidated" in states:
        reason = "invalidated"
        step = "Earlier evidence was invalidated. Find current evidence for the intended outcome."
    elif "changed" in states:
        reason = "changed"
        step = "Inputs changed. Check the result against the current version before using the earlier finding."
    elif "scope_mismatch" in states:
        reason = "scope_mismatch"
        step = ("The check covered a different scope. Look for direct evidence of the intended outcome, "
                "such as a receipt for this version.")
    elif "failed" in states:
        reason = "failed"
        step = "A check failed. Inspect the failure and confirm the current outcome before proceeding."
    elif states & {"step", "reminded"} or {"open", "verified"} <= states:
        reason = "open"
        step = "Part of the work remains unverified. Check the outstanding outcome against a current result or receipt."
    else:
        return None
    step += " If the outcome is unknown, do not repeat the action."
    if step not in packet["summary"] and step not in packet["next_step"]:
        return {"reason": reason, "next_step": step}
    return None


class TaskDesk:
    """One server-owned namespace, explicit targets and a transaction per operation."""

    def __init__(self, core, root=None):
        self.core = core
        self.root = root
        self.space = os.environ.get("CONTEXT_CANVAS_SPACE", "personal")
        self.worker = os.environ.get("CONTEXT_CANVAS_ASSIGNMENT")
        self.volatile = os.environ.get("CONTEXT_CANVAS_VOLATILE", "0")
        self.memory = None

    def close(self):
        if self.memory is not None:
            self.memory.close()
            self.memory = None

    @property
    def classic(self):
        return self.core.allows_classic_maps(self.space, self.worker, self.volatile)

    def _check(self, valid, message):
        if not valid:
            raise self.core.CanvasError(message)

    def _validate(self, spec, value, field="arguments"):
        kind = spec["type"]
        if kind == "object":
            self._check(type(value) is dict and set(spec["required"]) <= set(value)
                        and set(value) <= set(spec["properties"]), f"invalid {field} fields")
            for key, part in value.items():
                self._validate(spec["properties"][key], part, key)
        elif kind == "array":
            self._check(type(value) is list and spec["minItems"] <= len(value) <= spec["maxItems"],
                        f"invalid {field}")
            for item in value:
                self._validate(spec["items"], item, field)
        elif kind == "integer":
            self._check(type(value) is int and spec["minimum"] <= value <= spec["maximum"],
                        f"invalid {field}")
        elif kind == "boolean":
            self._check(type(value) is bool, f"invalid {field}")
        elif kind == "string":
            self._check(isinstance(value, str) and value.strip() and len(value) <= 600,
                        f"invalid {field}")
            if "pattern" in spec:
                self._check(re.fullmatch(spec["pattern"], value), f"invalid {field}")
                if field in ("request_id", "watch", "observed", "target"):
                    self.core._validated_text(field, value, 64)
            elif "enum" in spec:
                self._check(value in spec["enum"], f"invalid {field}")
            else:
                self._check(not any(0xD800 <= ord(ch) <= 0xDFFF for ch in value),
                            f"invalid {field}")
                self.core._validated_text(field, value, spec["maxLength"])

    def _ready(self):
        self._check(sqlite3 is not None, "SQLite unavailable. Keep a short caller-held checkpoint.")
        self._check(re.fullmatch(LABEL, self.space) and self.volatile in ("0", "1"),
                    "invalid host configuration; use an isolated local space")
        if self.worker is not None:
            self._check(re.fullmatch(WORKER, self.worker) and self.volatile == "0",
                        "invalid host assignment")

    def _configure(self, db, create):
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE" if create else "BEGIN")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        app = db.execute("PRAGMA application_id").fetchone()[0]
        if create and not app and not version and not db.execute(
                "SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            for sql in _SCHEMA:
                db.execute(sql)
            db.execute(f"PRAGMA application_id={APPLICATION}")
            db.execute(f"PRAGMA user_version={VERSION}")
        else:
            self._check((app, version) == (APPLICATION, VERSION),
                        "unknown task format; use a compatible reader without rewriting it")

    @contextmanager
    def _transaction(self, temporary, write, *, hook=False):
        db = None
        try:
            if temporary:
                if self.memory is None:
                    self.memory = sqlite3.connect(":memory:", isolation_level=None)
                db = self.memory
            else:
                root = self.root or self.core.data_root()
                if (write and self.root is None and self.core.TEST_ROOT_ENV not in os.environ
                        and os.environ.get("LOCALAPPDATA") and not self.core._lexists(root.parent)):
                    # A fresh host may have no Codex directory yet. Never change
                    # permissions on a shared parent or create arbitrary ancestors.
                    self.core._assert_existing_path_chain_is_plain(root.parent.parent)
                    self.core._require_plain_directory(root.parent.parent)
                    root.parent.mkdir(exist_ok=True)
                base = self.core._ensure_data_root(root, create=write)
                folder = (self.core._ensure_private_child_directory(base, "_tasks", create=write)
                          if base else None)
                path = folder / (digest(self.space) + ".sqlite3") if folder else None
                if not path or (not write and not self.core._lexists(path)):
                    yield None
                    return
                for suffix in ("", "-journal", "-wal", "-shm"):
                    candidate = path.with_name(path.name + suffix)
                    if self.core._lexists(candidate):
                        self.core._require_plain_regular_file(candidate)
                db = sqlite3.connect(path, timeout=0.1 if hook else 5, isolation_level=None)
                self.core._require_plain_regular_file(path)
                if os.name != "nt" and not hook:
                    path.chmod(0o600)
            self._configure(db, write or temporary)
            yield db
            db.commit()
        except (sqlite3.Error, OSError) as exc:
            raise self.core.CanvasError(
                "Task storage unavailable. Check the original receipt before retrying. "
                "Use a temporary task or keep a short checkpoint if needed."
            ) from exc
        finally:
            if db is not None:
                try:
                    if db.in_transaction:
                        db.rollback()
                finally:
                    if not temporary:
                        db.close()

    def call(self, name, args):
        self._ready()
        self._check(name in SCHEMAS, "unknown task action")
        self._validate(SCHEMAS[name], args)
        self._check(self.core._wire_length(args) <= MAX_INPUT, "task request is too large")
        if self.worker is not None:
            assigned, generation = self.worker.split("@")
            self._check(name in WORKER_TOOLS and args.get("task_id", assigned) == assigned
                        and not ({"query", "temporary", "related_id", "return_to", "watch", "progress"} & args.keys())
                        and args.get("view", "brief") in ("status", "brief", "history", "outbox", "receipt")
                        and args.get("kind", "note") in WORKER_KINDS, "outside this assignment")
            if name == "canvas_focus" and args.get("view") not in ("status", "receipt"):
                args = dict(args, task_id=assigned)
        if "evidence" in args:
            self.core._validated_evidence_refs([args["evidence"]])
            self._check(not args["evidence"]["pointer"].lower().startswith("snapshot://"),
                        "task notes cannot pin historical tool snapshots")
        if name == "canvas_handoff":
            legacy = "legacy_id" in args
            self._check(legacy == ("expected_sha256" in args) and
                        legacy != ("task_id" in args) and legacy != ("rev" in args),
                        "supply task_id + rev, or one explicitly selected legacy_id + expected_sha256")
            if legacy:
                self._check(self.classic, "classic handoffs require the default owner space")
                return self._legacy_packet(args)
        temporary = (self.volatile == "1" or args.get("temporary", False)
                     or args.get("task_id", "").startswith("w-"))
        if name == "canvas_open":
            linked = args.get("parent_id") or args.get("return_to")
            if linked and linked.startswith("w-"):
                temporary = True
        scope = {"storage": "process" if temporary else "local",
                 "retention": "until disconnect" if temporary else "owner managed"}
        if name == "canvas_focus" and args.get("view") == "status" and self.worker is None:
            return {"ok": True, **scope, "hooks_required": False, "access": "local owner",
                    "space": self.space, "classic_available": self.classic,
                    "start": "canvas_open(goal)", "resume": "canvas_focus(query or task_id)",
                    "handoff": "canvas_handoff(task_id, rev)"}
        write = name not in ("canvas_focus", "canvas_handoff")
        handlers = {"canvas_open": self._open, "canvas_focus": self._focus,
                    "canvas_record": self._record, "canvas_handoff": self._handoff,
                    "canvas_submit": self._submit, "canvas_review": self._review}
        with self._transaction(temporary, write) as db:
            if self.worker is not None:
                row = self._task(db, assigned)
                self._check(row["epoch"] == int(generation) and row["parent"] and row["assignee"]
                            and row["state"] in ("active", "paused"), "assignment no longer active")
            result = self._invoke(db, name, args, write, handlers[name], temporary)
            out = {"ok": True, **scope, **result}
            self._check(self.core._wire_length(out) <= MAX_REPLY, "use a narrower task view")
            return out

    def _invoke(self, db, name, args, write, handler, temporary):
        actor = self.worker or "owner"
        if name == "canvas_focus" and args.get("view") == "receipt":
            self._check("request_id" in args, "receipt needs the original request_id")
            hit = db and db.execute("SELECT result FROM receipts WHERE actor=? AND key=?",
                                    (actor, args["request_id"])).fetchone()
            return {"receipt": json.loads(hit[0]) if hit else None,
                    "notice": "Historical receipt only. Check current state." if hit else
                              "No receipt here. Do not infer an external outcome."}
        if not write:
            result = handler(db, args)
            if (not self.worker and name == "canvas_focus" and args.get("view", "brief") == "brief"
                    and args.get("task_id") and result.get("task_id") == args["task_id"]):
                goals.annotate(db, args, result, self._check)
            return result
        signature = digest([name, {k: v for k, v in args.items() if k != "request_id"}])
        key = args.get("request_id")
        if not key:
            key = secrets.token_hex(16) if name == "canvas_open" else signature[:32]
        prior = db.execute("SELECT signature, result FROM receipts WHERE actor=? AND key=?",
                           (actor, key)).fetchone()
        if prior:
            self._check(signature == prior[0], "request_id already used with different input")
            return {**json.loads(prior[1]), "replayed": True,
                    "notice": "Historical receipt. Read the current task before editing."}
        result = handler(db, args, temporary) if name == "canvas_open" else handler(db, args)
        if not self.worker and name in ("canvas_open", "canvas_record"):
            goals.annotate(db, args, result, self._check)
        result["request_id"] = key
        db.execute("INSERT INTO receipts VALUES(?,?,?,?)",
                   (actor, key, signature, self.core._compact_json(result)))
        return result

    def _task(self, db, identifier, expected=None):
        row = db and db.execute("SELECT * FROM tasks WHERE id=?", (identifier,)).fetchone()
        self._check(row, "task unavailable here; provide a reviewed brief or open a new task")
        if expected is not None:
            self._check(row["rev"] == expected,
                        "revision changed; read canvas_focus(task_id) and compare before editing")
        return row

    def _require_open(self, row):
        self._check(row["state"] in ("active", "paused"), "closed task; open a follow-up")

    @staticmethod
    def _row(row):
        return {"task_id": row["id"], "goal": row["goal"], "rev": row["rev"],
                "state": row["state"], "modified": row["modified"]}

    @staticmethod
    def _page(rows, offset):
        return {"items": [dict(r) for r in rows[:PAGE]],
                "next_offset": offset + PAGE if len(rows) > PAGE else None}

    @staticmethod
    def _entry(db, task_id, rev, kind, summary, epoch, now, next_step=None, proof=None):
        db.execute("""INSERT INTO entries(task, rev, kind, summary, next_step, evidence, epoch, created)
                      VALUES(?, ?, ?, ?, ?, ?, ?, ?)""",
                   (task_id, rev, kind, summary, next_step,
                    json.dumps(proof, ensure_ascii=False) if proof else None, epoch, now))

    def _open(self, db, a, temporary):
        packet = a.get("packet")
        if packet:
            self._check(not ({"goal", "limits", "next_step"} & a.keys()),
                        "import a packet as untrusted history without overriding fields")
            self._check(("source_rev" in packet) != ("source_map_sha256" in packet),
                        "packet must have one source revision")
            content = {k: v for k, v in packet.items() if k != "digest"}
            self._check(digest(content) == packet["digest"], "handoff packet changed")
            goal, next_step, limits = packet["goal"], packet["next_step"], packet["limits"]
        else:
            self._check("goal" in a, "supply goal or a reviewed handoff packet")
            goal, next_step, limits = a["goal"], a.get("next_step"), a.get("limits")
        parent, back = a.get("parent_id"), a.get("return_to")
        self._check(bool(parent) == ("parent_rev" in a), "use parent_id with parent_rev")
        self._check(parent or not a.get("assignee"), "assign a child of an active task")
        if parent:
            self._require_open(self._task(db, parent, a["parent_rev"]))
        if back:
            self._task(db, back)
        task_id = ("w-" if temporary else "t-") + secrets.token_hex(12)
        now = self.core.now_iso()
        db.execute("""INSERT INTO tasks(id, goal, state, rev, parent, base, back, epoch, assignee,
                        limits_text, next_step, modified) VALUES(?,?,'active',1,?,?,?,1,?,?,?,?)""",
                   (task_id, goal, parent, a.get("parent_rev"), back, a.get("assignee"),
                    limits, next_step, now))
        first = "import" if packet else "goal"
        if packet and packet.get("needs_recheck"):
            first = "blocker"
        self._entry(db, task_id, 1, first,
                    packet["summary"] if packet else goal, 1, now, next_step)
        result = {"task_id": task_id, "rev": 1, "state": "active", "created": True,
                  "resume": "canvas_focus(task_id)", "space": self.space}
        if packet:
            result["notice"] = "Imported as unverified history. Recheck inputs and authority."
            if first == "blocker":
                result["notice"] += " Source reported a blocker or stale input. Check entry 1."
            db.execute("INSERT INTO origins VALUES(?,?,?,?)",
                       (task_id, packet.get("source_rev"), packet.get("source_map_sha256"), packet["digest"]))
        if a.get("assignee"):
            result["assignment"] = task_id + "@1"
        return result

    def _deps(self, db, task_id):
        rows = db.execute("""SELECT d.needed AS task_id, d.observed, t.rev, t.state,
                                     t.goal FROM dependencies d JOIN tasks t ON t.id=d.needed
                              WHERE d.task=? ORDER BY d.needed""", (task_id,))
        return [{**dict(r), "ready": r["observed"] == r["rev"] and r["state"] == "completed"
                 and not self._changed_inputs(db, r["task_id"])} for r in rows]

    @staticmethod
    def _changed_inputs(db, task_id):
        # Follow only this task's input graph, never the reverse set of consumers.
        return db.execute(INPUTS + """
            SELECT 1 FROM inputs i JOIN dependencies d ON d.task=i.id
                   JOIN tasks t ON t.id=d.needed
              WHERE t.rev!=d.observed OR t.state!='completed'
            UNION ALL
            SELECT 1 FROM inputs i JOIN offers o ON o.parent=i.id JOIN tasks t ON t.id=o.child
              WHERE o.status='accepted' AND (o.source_rev!=t.rev OR o.epoch!=t.epoch
                    OR t.parent IS NOT o.parent) LIMIT 1""", (task_id,)).fetchone() is not None

    def _stale(self, db, task_id):
        changed = []
        for oid, child, altered in db.execute(
            """SELECT o.id, o.child, (o.source_rev!=t.rev OR o.epoch!=t.epoch OR t.parent IS NOT o.parent)
               FROM offers o JOIN tasks t ON t.id=o.child
               WHERE o.parent=? AND o.status='accepted' ORDER BY o.id""", (task_id,)):
            if altered or self._changed_inputs(db, child):
                changed.append(oid)
                if len(changed) > PAGE:
                    break
        return changed

    def _focus(self, db, a):
        view = a.get("view", "brief")
        offset = a.get("offset", 0)
        if view == "status":
            return {"access": "assignment", "task_id": self.worker.split("@")[0],
                    "hooks_required": False}
        if "query" in a or view == "list":
            self._check("task_id" not in a and view in ("brief", "list") and "since_rev" not in a,
                        "choose either a goal query or an explicit task")
            rows = db.execute(
                """SELECT id AS task_id, goal, state, rev, next_step, modified FROM tasks
                   WHERE instr(lower(goal),lower(?))>0 ORDER BY modified DESC,id LIMIT ? OFFSET ?""",
                (a.get("query", ""), PAGE+1, offset)).fetchall() if db else []
            return {**self._page(rows, offset), "selection": "explicit" if rows else "none",
                    "hint": "Compare goal, next step and version. Never select by recency." if rows else
                            "Provide an approved handoff packet or open a new task."}
        self._check("task_id" in a, "give a goal query or task_id, or start with canvas_open(goal)")
        tid = a["task_id"]
        task = self._task(db, tid)
        since = a.get("since_rev", 0)
        self._check(not since or (since <= task["rev"] and view in ("brief", "history")),
                    "invalid baseline; request a fresh brief")
        epoch = task["epoch"] if self.worker else 0
        out = self._row(task)
        if not self.worker:
            out.update(parent_id=task["parent"], parent_rev=task["base"],
                       return_to=task["back"] or task["parent"])
            if task["assignee"]:
                out.update(assignee=task["assignee"], assignment=f"{tid}@{task['epoch']}")
        if view == "history":
            rows = db.execute("""SELECT rev,kind,summary,next_step,evidence,created,closed_by,epoch
                                 FROM entries WHERE task=? AND epoch>=? AND rev>?
                                 ORDER BY rev DESC LIMIT ? OFFSET ?""",
                              (tid, epoch, since, PAGE+1, offset)).fetchall()
            page = self._page(rows, offset)
            for item in page["items"]:
                item["evidence"] = json.loads(item["evidence"]) if item["evidence"] else None
            if not self.worker:
                goals.history(db, tid, page["items"])
            return {**out, **page, "evidence_status": "historical, never dereferenced"}
        if view == "children":
            children = db.execute("""SELECT id AS task_id,goal,state,rev,modified,assignee
                                     FROM tasks WHERE parent=? ORDER BY id LIMIT ? OFFSET ?""",
                                  (tid, PAGE+1, offset)).fetchall()
            return {**out, **self._page(children, offset)}
        if view in ("inbox", "outbox"):
            col = "parent" if view == "inbox" else "child"
            rows = db.execute(f"""SELECT * FROM offers WHERE {col}=? AND epoch>=?
                                   ORDER BY created DESC, id DESC LIMIT ? OFFSET ?""",
                              (tid, epoch, PAGE+1, offset)).fetchall()
            page = self._page(rows, offset)
            for item in page["items"]:
                item["evidence"] = json.loads(item["evidence"]) if item["evidence"] else None
                if self.worker:
                    del item["parent"], item["base"]
            return {**out, **page, "evidence_status": "submitted, verify before use"}
        if view == "dependencies":
            return {**out, "items": self._deps(db, tid)}
        self._check(not offset, "offset applies to paginated views only")
        out.update(next_step=task["next_step"], limits=task["limits_text"],
                   evidence_status="History only. Recheck sources and access, even at the same rev.")
        if not self.worker:
            origin = db.execute("SELECT source_rev,source_map_sha256,digest FROM origins WHERE task=?",
                                (tid,)).fetchone()
            if origin:
                out["imported"] = dict(origin)
            out["waiting_on"] = [d["task_id"] for d in self._deps(db, tid) if not d["ready"]]
            stale = self._stale(db, tid)
            out["check_accepted"] = stale[:PAGE]
            out["more_changed"] = len(stale) > PAGE
            out["pending_offers"] = db.execute(
                "SELECT count(*) FROM offers WHERE parent=? AND status='pending'", (tid,)).fetchone()[0]
            out["children"] = db.execute("SELECT count(*) FROM tasks WHERE parent=?", (tid,)).fetchone()[0]
        blockers = [r[0] for r in db.execute(
            """SELECT rev FROM entries WHERE task=? AND kind='blocker' AND closed_by IS NULL
               AND epoch>=? ORDER BY rev DESC LIMIT ?""", (tid, epoch, PAGE+1))]
        out["blockers"] = blockers[:PAGE]
        out["more_blockers"] = len(blockers) > PAGE
        records = db.execute("""SELECT rev,kind,summary,created FROM entries WHERE task=?
                                AND epoch>=? AND rev>? AND closed_by IS NULL
                                ORDER BY rev DESC LIMIT 4""", (tid, epoch, since)).fetchall()
        out["recent"] = [dict(r) for r in records[:3]]
        if not self.worker:
            out["requires_revalidation"] = bool(out["waiting_on"] or out["check_accepted"] or blockers)
        out["more_history"] = len(records) > 3
        if since:
            out["map_unchanged"] = since == task["rev"]
        return out

    def _link(self, db, t, a, kind):
        """Check both graphs under the same writer lock as the mutation."""
        tid = t["id"]
        self._check("related_id" in a and "related_rev" in a, "supply related_id and related_rev")
        other = a["related_id"]
        target = self._task(db, other, a["related_rev"])
        self._check(other != tid, "a task cannot target itself")
        if kind == "attach":
            self._require_open(target)
            self._check(not t["parent"], "detach from the previous parent first")
            cycle = db.execute("""WITH RECURSIVE up(id) AS
                (SELECT ? UNION SELECT parent FROM tasks JOIN up ON tasks.id=up.id
                 WHERE parent IS NOT NULL) SELECT 1 FROM up WHERE id=?""", (other, tid)).fetchone()
            self._check(not cycle, "attachment would form a parent cycle")
            db.execute("UPDATE tasks SET parent=?,base=?,epoch=epoch+1 WHERE id=?",
                       (other, target["rev"], tid))
            return
        if kind == "require":
            cycle = db.execute(INPUTS + "SELECT 1 FROM inputs WHERE id=?", (other, tid)).fetchone()
            self._check(not cycle, "prerequisite would form a cycle")
            deps = self._deps(db, tid)
            self._check(len(deps) < MAX_LINKS, "too many prerequisites; split the goal")
            self._check(not any(d["task_id"] == other for d in deps), "already required")
            db.execute("INSERT INTO dependencies VALUES(?,?,?)", (tid, other, target["rev"]))
        elif kind == "release":
            self._check(db.execute("DELETE FROM dependencies WHERE task=? AND needed=?",
                                   (tid, other)).rowcount, "prerequisite not found")
        else:
            self._check(target["state"] == "completed" and not self._changed_inputs(db, other),
                        "prerequisite is not complete or has stale inputs")
            self._check(db.execute("UPDATE dependencies SET observed=? WHERE task=? AND needed=?",
                                   (target["rev"], tid, other)).rowcount, "prerequisite not found")

    def _bump(self, db, t, kind, summary, next_step=None, evidence=None, state=None):
        tid, rev = t["id"], t["rev"] + 1
        self._check(rev <= MAX_REV, "task revision limit reached; hand off to a new task")
        now = self.core.now_iso()
        db.execute("""UPDATE tasks SET rev=?, state=?, modified=?, next_step=COALESCE(?,next_step)
                      WHERE id=?""", (rev, state or t["state"], now, next_step, tid))
        current = self._task(db, tid)
        self._entry(db, tid, rev, kind, summary, current["epoch"], now, next_step, evidence)
        return {"task_id": tid, "rev": rev, "state": current["state"]}

    def _record(self, db, a):
        tid, kind = a["task_id"], a["kind"]
        t = self._task(db, tid, a["rev"])
        is_link = kind in ("attach", "require", "release", "recheck")
        self._check(is_link == ("related_id" in a) == ("related_rev" in a),
                    "links require related_id and related_rev; omit both otherwise")
        self._check((kind in ("invalidate", "resolve")) == ("entry_rev" in a),
                    "use entry_rev only to resolve or invalidate")
        self._check((kind == "assign") == ("assignee" in a), "assign requires an assignee")
        if kind in ("finding", "verification", "complete", "recheck"):
            self._check("evidence" in a, "supply a checked evidence pointer and SHA-256")
        if kind == "invalidate" and t["state"] == "completed":
            self._check(a["entry_rev"] == t["rev"], "invalidate the closing result first")
        else:
            self._require_open(t)
        state = t["state"]
        if is_link:
            self._link(db, t, a, kind)
        elif kind in ("pause", "resume"):
            if kind == "pause":
                self._check(state == "active" and a.get("next_step"), "pause an active task with next_step")
                state = "paused"
            else:
                self._check(state == "paused", "only a paused task can resume")
                state = "active"
        elif kind in ("resolve", "invalidate"):
            old = db.execute("SELECT * FROM entries WHERE task=? AND rev=?",
                             (tid, a["entry_rev"])).fetchone()
            self._check(old and old["closed_by"] is None, "entry absent or already superseded")
            if self.worker:
                self._check(old["epoch"] == t["epoch"], "outside this assignment")
            if kind == "resolve":
                self._check(old["kind"] == "blocker", "resolve an open blocker")
            else:
                self._check(old["kind"] in ("decision", "assumption", "finding", "verification",
                                             "complete", "note", "rejected", "import"),
                            "invalidate a prior result; withdraw an accepted submission via review")
                if state == "completed":
                    state = "active"
            db.execute("UPDATE entries SET closed_by=? WHERE task=? AND rev=?",
                       (t["rev"]+1, tid, a["entry_rev"]))
        elif kind in ("assign", "retire", "detach"):
            self._check(t["parent"], "this needs a child task")
            if kind == "detach":
                db.execute("""UPDATE tasks SET parent=NULL, base=NULL, assignee=NULL,
                              epoch=epoch+1 WHERE id=?""", (tid,))
            else:
                parent = self._task(db, t["parent"])
                if kind == "assign":
                    self._require_open(parent)
                db.execute("""UPDATE tasks SET assignee=?,epoch=epoch+1,base=?,next_step=? WHERE id=?""",
                           (a.get("assignee"), parent["rev"], a.get("next_step"), tid))
        elif kind in ("complete", "abandon"):
            if kind == "complete":
                self._check(not db.execute("""SELECT 1 FROM entries WHERE task=? AND kind='blocker'
                                              AND closed_by IS NULL LIMIT 1""", (tid,)).fetchone(),
                            "resolve the remaining blockers first")
                self._check(all(d["ready"] for d in self._deps(db, tid)),
                            "prerequisite incomplete or changed; recheck it before completing")
                self._check(not self._stale(db, tid), "withdraw or refresh outdated accepted results")
            state = "completed" if kind == "complete" else "abandoned"
            self._check("next_step" not in a, "a closed task cannot offer a next step")
            db.execute("UPDATE tasks SET next_step=NULL WHERE id=?", (tid,))
        result = self._bump(db, t, kind, a["summary"], a.get("next_step"), a.get("evidence"), state)
        if kind == "assign":
            result["assignment"] = f"{tid}@{t['epoch']+1}"
        back = t["back"] or t["parent"]
        if not self.worker and back and kind in ("complete", "abandon", "pause"):
            result["return_to"] = back
        return result

    def _legacy_packet(self, a):
        self._check("summary" in a and "next_step" in a,
                    "select a safe summary and next_step for this classic handoff")
        payload = self.core.CanvasStore(self.root).read(a["legacy_id"])
        self._check(payload, "classic map unavailable")
        revision = self.core.canvas_sha256(payload)
        self.core._check_revision(a["expected_sha256"], revision)
        goal = next(n["summary"] for n in payload["nodes"] if n["kind"] == "goal")
        packet = {"format": "task-brief/1", "goal": a.get("goal", goal), "source_map_sha256": revision,
                  "summary": a["summary"], "next_step": a["next_step"],
                  "limits": a.get("limits", "Classic map summary only. Check original evidence.")}
        packet["digest"] = digest(packet)
        self._validate(PACKET, packet)
        return {"ok": True, "packet": packet, "state": payload["objective_state"],
                "notice": "Preview only. Original map and references stay in their current scope."}

    def _handoff(self, db, a):
        t = self._task(db, a["task_id"], a["rev"])
        latest = db.execute("""SELECT summary FROM entries WHERE task=? AND closed_by IS NULL
                               ORDER BY rev DESC LIMIT 1""", (t["id"],)).fetchone()
        blocker = bool(db.execute(
            "SELECT 1 FROM entries WHERE task=? AND kind='blocker' AND closed_by IS NULL LIMIT 1",
            (t["id"],)).fetchone())
        changed_inputs = self._changed_inputs(db, t["id"])
        needs_check = blocker or changed_inputs
        packet = {"format": "task-brief/1", "goal": a.get("goal", t["goal"]), "source_rev": t["rev"],
                  "needs_recheck": needs_check,
                  "summary": a.get("summary", latest[0]),
                  "next_step": a.get("next_step") or t["next_step"] or "Recheck state and inputs.",
                  "limits": a.get("limits") or t["limits_text"] or "Historical only. Verify before use."}
        packet["digest"] = digest(packet)
        result = {"packet": packet, "state": t["state"],
                  "requires_revalidation": needs_check,
                  "notice": "Preview only. Inspect for private data. Digest is not authorship or permission."}
        local = {"task_id": t["id"], "rev": t["rev"]}
        goals.annotate(db, {}, local, self._check)
        if "goal_check" in local:
            result["goal_check"] = local["goal_check"]
        # Keep the draft outside the digest. An explicit summary or step is the author's choice.
        if "summary" not in a and "next_step" not in a:
            draft = _handoff_suggestion(local.get("goal_check", {}), blocker, changed_inputs, packet)
            if draft:
                result["suggestion"] = draft
        return result

    def _submit(self, db, a):
        t = self._task(db, a["task_id"], a["rev"])
        self._check(t["parent"] and t["state"] != "abandoned", "submit from a current child")
        self._require_open(self._task(db, t["parent"]))
        offer = "o-" + secrets.token_hex(12)
        db.execute("""INSERT INTO offers(id,parent,child,epoch,base,source_rev,summary,evidence,
                      limits_text,status,created) VALUES(?,?,?,?,?,?,?,?,?,'pending',?)""",
                   (offer, t["parent"], t["id"], t["epoch"], t["base"], t["rev"], a["summary"],
                    self.core._compact_json(a["evidence"]) if a.get("evidence") else None,
                    a.get("limits"), self.core.now_iso()))
        return {"offer_id": offer, "status": "pending", "task_id": t["id"], "rev": t["rev"]}

    def _review(self, db, a):
        tid = a["task_id"]
        parent = self._task(db, tid, a["rev"])
        self._require_open(parent)
        offer = db.execute("SELECT * FROM offers WHERE id=? AND parent=?",
                           (a["offer_id"], tid)).fetchone()
        self._check(offer, "proposal not available for this task")
        choice = a["decision"]
        status = {"accept": "accepted", "return": "returned", "decline": "declined",
                  "withdraw": "withdrawn"}[choice]
        self._check(offer["status"] == ("accepted" if choice == "withdraw" else "pending"),
                    "proposal has already been decided or cannot be withdrawn")
        proof = None
        if choice == "accept":
            child = self._task(db, offer["child"])
            self._check(child["epoch"] == offer["epoch"] and child["parent"] == tid and
                        child["state"] != "abandoned" and child["rev"] == offer["source_rev"],
                        "assignment or result changed; request a fresh submission")
            self._check(not db.execute(INPUTS + "SELECT 1 FROM inputs WHERE id=?",
                                       (child["id"], tid)).fetchone(), "adoption would form a cycle")
            self._check(not self._changed_inputs(db, child["id"]),
                        "child inputs changed; request an updated result")
            self._check(not db.execute(
                "SELECT 1 FROM entries WHERE task=? AND rev=1 AND kind='blocker' AND closed_by IS NULL",
                (child["id"],)).fetchone(), "recheck the imported source before adopting this result")
            self._check(parent["rev"] == offer["base"] or a.get("compared"),
                        "parent changed; compare the proposal and evidence before setting compared")
            self._check(offer["evidence"], "return for evidence before accepting")
            proof = json.loads(offer["evidence"])
        if choice == "withdraw":
            db.execute("UPDATE entries SET closed_by=? WHERE task=? AND rev=?",
                       (parent["rev"]+1, tid, offer["decision_rev"]))
        summary = offer["summary"] if choice == "accept" else a["reason"]
        result = self._bump(db, parent, status, summary, evidence=proof)
        db.execute("UPDATE offers SET status=?,reason=?,decision_rev=?,reviewed=? WHERE id=?",
                   (status, a["reason"], result["rev"], self.core.now_iso(), offer["id"]))
        return {**result, "offer_id": offer["id"], "status": status}


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Work with local tasks. Pass a JSON object on stdin.")
    parser.add_argument("action", choices=[name[7:] for name in SCHEMAS])
    parser.add_argument("value", nargs="?", help="Goal for open or exact task ID for focus.")
    parser.add_argument("--schema", action="store_true", help="Print this action's JSON contract.")
    args = parser.parse_args()
    name = "canvas_" + args.action
    if args.schema:
        print(json.dumps(SCHEMAS[name], indent=2))
        return 0
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("canvas_core", Path(__file__).with_name("context_canvas.py"))
    assert spec is not None and spec.loader is not None
    core = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(core)
    desk = TaskDesk(core)
    try:
        if args.value is not None:
            if args.action not in ("open", "focus"):
                parser.error("use a JSON object on stdin for this action")
            data = {("goal" if args.action == "open" else "task_id"): args.value}
        else:
            raw = sys.stdin.buffer.read(MAX_INPUT+1)
            if len(raw) > MAX_INPUT:
                raise ValueError("input too large")
            data = json.loads(raw.decode("utf-8-sig") or "{}")
        if name == "canvas_open" and (desk.volatile == "1" or
                                      isinstance(data, dict) and data.get("temporary")):
            raise core.CanvasError("temporary tasks require a long-lived MCP process")
        result = desk.call(name, data)
    except core.CanvasError as exc:
        result = {"ok": False, "error": str(exc)}
    except (ValueError, UnicodeError, RecursionError):
        result = {"ok": False, "error": "invalid bounded JSON request"}
    finally:
        desk.close()
    sys.stdout.buffer.write((core._compact_json(result) + "\n").encode("utf-8"))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
