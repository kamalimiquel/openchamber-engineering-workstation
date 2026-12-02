#!/usr/bin/env python3
"""Headless checks for the stage-3 sidecars: the database, the budget, the MCP surface, the render.

    python3 sidecars/test_workstation.py

No container and no network: the modules are imported against a temporary database.
"""
import json
import os
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

TMP = tempfile.mkdtemp()
os.environ["WORKSTATION_DB"] = os.path.join(TMP, "workstation.db")
os.environ["WORKSPACES_DIR"] = TMP
os.makedirs(os.path.join(TMP, "proj-a"), exist_ok=True)
os.makedirs(os.path.join(TMP, "proj-b"), exist_ok=True)

import workstation_db as wd  # noqa: E402
import session_mcp as mcp  # noqa: E402
import dashboard  # noqa: E402

ok = fail = 0


def check(label, got, want):
    global ok, fail
    if got == want:
        ok += 1
        print("ok   %-58s %r" % (label, got))
    else:
        fail += 1
        print("FAIL %-58s got %r want %r" % (label, got, want))


conn = wd.connect(os.environ["WORKSTATION_DB"])
wd.init(conn)

# --- schema and states -------------------------------------------------------------------------
s1 = wd.create_session(conn, "architect", "/w/proj-a", sid="s-a")
check("a session is created idle", s1["state"], "idle")
check("and starts with no prompts", s1["prompts"], [])

# --- the running budget: the fourth is queued and says so ---------------------------------------
for i in range(3):
    wd.create_session(conn, "general-1", "/w/proj-%d" % i, sid="s-r%d" % i, state="running")
check("three running counted", wd.count_running(conn), 3)

store = mcp.Store(os.environ["WORKSTATION_DB"])
answer = store.start_session({"profile": "cad", "workspace": "/w/proj-a"})
check("the fourth session is queued", answer["queued"], True)
check("...with a reason", "already running" in answer["reason"], True)
check("...and its state says queued", answer["session"]["state"], "queued")

# --- prompts move the session and record the outcome --------------------------------------------
pid = store.send_prompt({"id": "s-a", "text": "write the brief"})
check("a prompt is recorded", pid["outcome"], None)
check("...and the session is running", wd.get_session(conn, "s-a")["state"], "running")
wd.finish_prompt(conn, pid["id"], "ok")
check("finishing records the outcome", wd.get_session(conn, "s-a")["prompts"][0]["outcome"], "ok")

r = mcp.dispatch({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                 "params": {"name": "get_session", "arguments": {"id": "nope"}}})
check("an unknown session is refused", r.get("error", {}).get("code"), -32602)
check("an unknown profile is refused", mcp.dispatch(
    {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
     "params": {"name": "start_session", "arguments": {"profile": "ceo", "workspace": "/w"}}}
)["error"]["code"], -32602)
check("an extra argument is refused", mcp.dispatch(
    {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
     "params": {"name": "list_sessions", "arguments": {"shell": "rm -rf"}}})["error"]["code"], -32602)
check("cancel moves the state", store.cancel_session({"id": "s-a"})["state"], "cancelled")

# --- the tools we advertise ---------------------------------------------------------------------
r = mcp.dispatch({"jsonrpc": "2.0", "id": 4, "method": "tools/list"})
check("six tools are listed", len(r["result"]["tools"]), 6)
check("no tool takes a path to read", any(t["name"] == "read_file" for t in r["result"]["tools"]), False)

# --- the reader cannot write --------------------------------------------------------------------
ro = wd.connect(os.environ["WORKSTATION_DB"], readonly=True)
try:
    ro.execute("INSERT INTO sessions(id,profile,workspace,state,created_at,updated_at) "
               "VALUES ('x','architect','/w','idle','t','t')")
    wrote = True
except sqlite3.OperationalError:
    wrote = False
check("a read-only connection cannot write", wrote, False)

# --- the dashboard renders what the database holds ----------------------------------------------
html = dashboard.page()
check("the dashboard shows a session id", "s-r0" in html, True)
check("...and says it reads read-only", "solo lectura" in html, True)
check("...and does not invent a GitHub state without a token", "not configured" in html, True)

print("\n%s" % ("all checks pass" if not fail else "%d check(s) FAILED" % fail))
sys.exit(1 if fail else 0)
