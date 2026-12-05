"""The workstation database: one writer, several readers.

Stage 3 of ../docs/03-sidecars-mcp-and-dashboard.md. The schema is the contract between the MCP
sidecar (the only writer) and the dashboard (read-only). Pure sqlite3, no dependencies, so it can be
tested without a container.
"""
from __future__ import annotations

import sqlite3
import time
import uuid

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  id         TEXT PRIMARY KEY,
  profile    TEXT NOT NULL,
  workspace  TEXT NOT NULL,
  state      TEXT NOT NULL CHECK (state IN ('queued','running','idle','cancelled','failed')),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS prompts (
  id          TEXT PRIMARY KEY,
  session_id  TEXT NOT NULL REFERENCES sessions(id),
  body        TEXT NOT NULL,
  sent_at     TEXT NOT NULL,
  finished_at TEXT,
  outcome     TEXT
);
CREATE TABLE IF NOT EXISTS assignments (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions(id),
  brief      TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS prompts_by_session ON prompts(session_id, sent_at);
"""


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def connect(path: str, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        # mode=ro: a bug in a reader cannot corrupt a session. The file must exist.
        conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True, check_same_thread=False, timeout=5)
    else:
        conn = sqlite3.connect(path, check_same_thread=False, timeout=5)
        # WAL + one writer is what makes a second reader safe while a prompt is being recorded.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
    conn.row_factory = sqlite3.Row
    return conn


def init(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def create_session(conn, profile: str, workspace: str, sid: str | None = None,
                   state: str = 'idle') -> dict:
    if not profile or not workspace:
        raise ValueError("profile and workspace are required")
    sid = sid or "s-" + uuid.uuid4().hex[:8]
    ts = now()
    conn.execute("INSERT INTO sessions(id, profile, workspace, state, created_at, updated_at) "
                 "VALUES (?,?,?,?,?,?)", (sid, profile, workspace, state, ts, ts))
    conn.commit()
    return get_session(conn, sid)


def get_session(conn, sid: str) -> dict | None:
    row = conn.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
    if row is None:
        return None
    out = dict(row)
    out["prompts"] = [dict(r) for r in conn.execute(
        "SELECT id, body, sent_at, finished_at, outcome FROM prompts WHERE session_id=? ORDER BY sent_at",
        (sid,))]
    return out


def list_sessions(conn, state: str | None = None) -> list[dict]:
    if state:
        rows = conn.execute("SELECT * FROM sessions WHERE state=? ORDER BY created_at DESC", (state,))
    else:
        rows = conn.execute("SELECT * FROM sessions ORDER BY created_at DESC")
    return [dict(r) for r in rows]


def set_state(conn, sid: str, state: str) -> dict | None:
    if state not in ("queued", "running", "idle", "cancelled", "failed"):
        raise ValueError("state must be queued, running, idle, cancelled or failed")
    conn.execute("UPDATE sessions SET state=?, updated_at=? WHERE id=?", (state, now(), sid))
    conn.commit()
    return get_session(conn, sid)


def add_prompt(conn, sid: str, body: str) -> dict:
    if not body or not body.strip():
        raise ValueError("a prompt needs text")
    if conn.execute("SELECT 1 FROM sessions WHERE id=?", (sid,)).fetchone() is None:
        raise LookupError("no session %r" % sid)
    pid = "p-" + uuid.uuid4().hex[:8]
    conn.execute("INSERT INTO prompts(id, session_id, body, sent_at) VALUES (?,?,?,?)",
                 (pid, sid, body, now()))
    conn.execute("UPDATE sessions SET state='running', updated_at=? WHERE id=?", (now(), sid))
    conn.commit()
    return dict(conn.execute("SELECT * FROM prompts WHERE id=?", (pid,)).fetchone())


def finish_prompt(conn, pid: str, outcome: str) -> dict | None:
    if outcome not in ("ok", "error", "cancelled"):
        raise ValueError("outcome must be ok, error or cancelled")
    conn.execute("UPDATE prompts SET finished_at=?, outcome=? WHERE id=?", (now(), outcome, pid))
    conn.commit()
    row = conn.execute("SELECT * FROM prompts WHERE id=?", (pid,)).fetchone()
    return dict(row) if row else None


def add_assignment(conn, sid: str, brief: str) -> dict:
    if conn.execute("SELECT 1 FROM sessions WHERE id=?", (sid,)).fetchone() is None:
        raise LookupError("no session %r" % sid)
    aid = "a-" + uuid.uuid4().hex[:8]
    conn.execute("INSERT INTO assignments(id, session_id, brief, created_at) VALUES (?,?,?,?)",
                 (aid, sid, brief, now()))
    conn.commit()
    return dict(conn.execute("SELECT * FROM assignments WHERE id=?", (aid,)).fetchone())


def count_running(conn) -> int:
    return int(conn.execute("SELECT count(*) FROM sessions WHERE state='running'").fetchone()[0])


def count_active(conn) -> int:
    """Sessions that hold a slot: running, or created and waiting for its first prompt.

    An `idle` session is a dispatched assignment that has not been prompted yet. Counting only
    `running` would let a fourth assignment start while three sit half-started, which is exactly
    the state the proposal calls indistinguishable from a finished one.
    """
    return int(conn.execute(
        "SELECT count(*) FROM sessions WHERE state IN ('idle','running')").fetchone()[0])
