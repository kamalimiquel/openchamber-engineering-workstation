#!/usr/bin/env python3
"""Session-control MCP: the six tools of stage 3, over the one database.

Streamable-HTTP JSON-RPC on 127.0.0.1:3210 (loopback is the authentication — there is none other).
It is the only writer to workstation.db; the dashboard opens it read-only.

What it deliberately does not expose: a shell, a filesystem read, an OpenChamber admin endpoint, or a
tool that takes a path and returns its contents.
"""
from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workstation_db as wd  # noqa: E402

DB = os.environ.get("WORKSTATION_DB", "/state/workstation.db")
# Inside the container it listens on 0.0.0.0 on purpose: Docker forwards a published port to
# the container interface, not to its loopback. The boundary that keeps it off the LAN is the
# compose mapping ("127.0.0.1:3210:3210"), which is the thing to check, not this line.
BIND = os.environ.get("BIND", "0.0.0.0")
PORT = int(os.environ.get("PORT", "3210"))
WORKSPACES = os.environ.get("WORKSPACES_DIR", "/workspaces")
MAX_RUNNING = int(os.environ.get("WORKSTATION_MAX_RUNNING", "3"))
# Stage 4: the eight profiles are files, not rows. A bind mount, so an edit is a git commit and a
# restart, not a database migration.
PROFILES_DIR = os.environ.get("PROFILES_DIR", "/agents")
# A profile that names no model would inherit whatever was selected last, and nobody would notice
# until the bill or the answers look wrong. One variable fills the gap and `list_agents` reports it.
DEFAULT_MODEL = os.environ.get("WORKSTATION_MODEL", "").strip()
PROFILES = ("discovery", "architect", "pcb", "cad", "firmware-sw",
            "general-1", "general-2", "general-3")

TOOLS = [
    {"name": "list_sessions",
     "description": "Every session, with profile, workspace, state and age of the last prompt.",
     "inputSchema": {"type": "object", "properties": {"state": {"type": "string"}},
                     "additionalProperties": False}},
    {"name": "get_session",
     "description": "One session and its prompt records.",
     "inputSchema": {"type": "object", "required": ["id"],
                     "properties": {"id": {"type": "string"}}, "additionalProperties": False}},
    {"name": "start_session",
     "description": ("Start a session for a profile. Beyond the running budget it is queued, and says so."),
     "inputSchema": {"type": "object", "required": ["profile", "workspace"],
                     "properties": {"profile": {"type": "string", "enum": list(PROFILES)},
                                    "workspace": {"type": "string"},
                                    "brief": {"type": "string"}},
                     "additionalProperties": False}},
    {"name": "send_prompt",
     "description": "Send one prompt to a session and record it.",
     "inputSchema": {"type": "object", "required": ["id", "text"],
                     "properties": {"id": {"type": "string"}, "text": {"type": "string"}},
                     "additionalProperties": False}},
    {"name": "cancel_session",
     "description": "Cancel a session; its state becomes cancelled and pending work stops there.",
     "inputSchema": {"type": "object", "required": ["id"],
                     "properties": {"id": {"type": "string"}}, "additionalProperties": False}},
    {"name": "list_workspaces",
     "description": "The directories OpenChamber can open.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    # Stage 4. Read out of the mounted profile files, so the list cannot drift from what the
    # profiles actually say: mode, model and the tool map, including the empty ones.
    {"name": "list_agents",
     "description": ("The eight profiles with their mode, resolved model, tool map and any"
                     " warning (no tools enabled, no model set, wrong primary)."),
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
]


def parse_profile(text):
    """Frontmatter out of one Markdown profile, without a YAML dependency.

    Only what the eight profiles use: scalars, and a one-level `tools:` map of booleans. Anything
    else stays in the body, where OpenCode will read it.
    """
    if not text.startswith("---"):
        return {}, text.strip()
    _, _, rest = text.partition("---")
    front, _, body = rest.partition("\n---")
    meta, tools, section = {}, {}, None
    for raw in front.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith((" ", "\t")) and section == "tools":
            key, _, val = line.strip().partition(":")
            tools[key.strip()] = val.strip().lower() in ("true", "yes", "1")
            continue
        key, _, val = line.partition(":")
        key, val = key.strip(), val.strip()
        section = key
        if key != "tools":
            meta[key] = val
    if tools:
        meta["tools"] = tools
    return meta, body.strip()


def read_profiles(dirpath=None):
    """Every profile on disk, resolved, with the warnings a silent failure would hide."""
    dirpath = dirpath or PROFILES_DIR
    profiles, warnings = [], []
    try:
        names = sorted(n for n in os.listdir(dirpath) if n.endswith(".md"))
    except OSError as exc:
        return {"profiles": [], "count": 0, "primary": [], "profiles_dir": dirpath,
                "warnings": ["cannot read %s: %s" % (dirpath, exc)]}
    for name in names:
        pid = name[:-3]
        try:
            with open(os.path.join(dirpath, name), encoding="utf-8") as fh:
                meta, _body = parse_profile(fh.read())
        except OSError as exc:
            warnings.append("%s: %s" % (pid, exc))
            continue
        enabled = sorted(k for k, v in meta_tools(meta).items() if v)
        model = meta.get("model") or DEFAULT_MODEL or "unset"
        profiles.append({"id": pid,
                         "mode": meta.get("mode") or "all",
                         "model": model,
                         "model_source": ("profile" if meta.get("model")
                                          else "WORKSTATION_MODEL" if DEFAULT_MODEL else "unset"),
                         "description": meta.get("description", ""),
                         "tools": meta_tools(meta),
                         "tools_enabled": enabled,
                         "tool_count": len(enabled)})
        if not enabled:
            warnings.append("%s has no tools enabled: every task it takes will stall" % pid)
        if model == "unset":
            warnings.append("%s has no model: set WORKSTATION_MODEL or add model: to the profile" % pid)
    primaries = [p["id"] for p in profiles if p["mode"] == "primary"]
    if primaries != ["architect"]:
        warnings.append("the primary profile must be architect, got %r" % (primaries,))
    missing = [p for p in PROFILES if p not in {x["id"] for x in profiles}]
    if missing:
        warnings.append("declared profiles with no file: %s" % (", ".join(missing),))
    return {"profiles": profiles, "count": len(profiles), "primary": primaries,
            "profiles_dir": dirpath, "warnings": warnings}


def meta_tools(meta):
    """The tool map parse_profile attached, or an empty one — never a missing key."""
    tools = meta.get("tools")
    return tools if isinstance(tools, dict) else {}


class Store:
    def __init__(self, path=DB):
        self.path = path
        self.conn = wd.connect(path)
        wd.init(self.conn)

    # -- the seven tools ----------------------------------------------------------------------
    def list_sessions(self, args):
        return wd.list_sessions(self.conn, args.get("state"))

    def get_session(self, args):
        sess = wd.get_session(self.conn, args["id"])
        if sess is None:
            raise LookupError("no session %r" % args["id"])
        return sess

    def start_session(self, args):
        profile = args.get("profile")
        if profile not in PROFILES:
            raise ValueError("profile must be one of %s" % (list(PROFILES),))
        running = wd.count_running(self.conn)
        queued = running >= MAX_RUNNING
        sess = wd.create_session(self.conn, profile, args["workspace"], state="queued" if queued else "idle")
        if args.get("brief"):
            wd.add_assignment(self.conn, sess["id"], args["brief"])
            sess = wd.get_session(self.conn, sess["id"])
        return {"session": sess, "queued": queued, "running_budget": MAX_RUNNING,
                "reason": ("queued: %d sessions are already running" % running) if queued else ""}

    def send_prompt(self, args):
        return wd.add_prompt(self.conn, args["id"], args["text"])

    def cancel_session(self, args):
        sess = wd.set_state(self.conn, args["id"], "cancelled")
        if sess is None:
            raise LookupError("no session %r" % args["id"])
        return sess

    def list_workspaces(self, _args):
        try:
            names = sorted(n for n in os.listdir(WORKSPACES)
                           if os.path.isdir(os.path.join(WORKSPACES, n)))
        except OSError as exc:
            return {"workspaces": [], "detail": "cannot list %s: %s" % (WORKSPACES, exc)}
        return {"workspaces": names}

    # -- stage 4: profiles are files ------------------------------------------------------------
    def list_agents(self, _args):
        # Read on every call: an edit to a profile shows up without restarting anything, and the
        # list a client sees is what is on disk right now.
        return read_profiles()


STORE = Store()


def dispatch(req):
    method = req.get("method")
    rid = req.get("id")
    params = req.get("params") or {}
    if method == "initialize":
        return ok(rid, {"protocolVersion": "2025-06-18",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "session-mcp", "version": "0.1.0"}})
    if method in ("notifications/initialized", "ping"):
        return ok(rid, {})
    if method == "tools/list":
        return ok(rid, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        fn = getattr(STORE, name, None)
        if name not in {t["name"] for t in TOOLS} or fn is None:
            return err(rid, -32601, "unknown tool %r" % name)
        # validate against the schema we advertise: no silent extra arguments
        spec = next(t for t in TOOLS if t["name"] == name)
        missing = [k for k in spec["inputSchema"].get("required", []) if k not in args]
        if missing:
            return err(rid, -32602, "%s needs %s" % (name, ", ".join(missing)))
        extra = [k for k in args if k not in spec["inputSchema"].get("properties", {})]
        if extra:
            return err(rid, -32602, "%s does not take %r" % (name, extra[0]))
        try:
            answer = fn(args)
        except (LookupError, ValueError) as exc:
            return err(rid, -32602, str(exc))
        return ok(rid, {"content": [{"type": "text", "text": json.dumps(answer, indent=2)}],
                        "isError": False})
    return err(rid, -32601, "method not found: %r" % method)


def ok(rid, result):
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def err(rid, code, message):
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):   # noqa: A002 - the base signature
        pass

    def _send(self, code, payload):
        raw = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path.rstrip("/") in ("/health", ""):
            return self._send(200, {"ok": True, "tools": len(TOOLS), "db": DB,
                                    "max_running": MAX_RUNNING})
        return self._send(404, {"error": "POST /mcp"})

    def do_POST(self):
        if self.path.rstrip("/") != "/mcp":
            return self._send(404, {"error": "POST /mcp"})
        n = int(self.headers.get("Content-Length") or 0)
        try:
            req = json.loads(self.rfile.read(n).decode() or "{}")
        except ValueError:
            return self._send(200, err(None, -32700, "parse error"))
        return self._send(200, dispatch(req))


def main():
    os.makedirs(os.path.dirname(DB) or ".", exist_ok=True)
    print("session-mcp on %s:%d · db %s · budget %d" % (BIND, PORT, DB, MAX_RUNNING), flush=True)
    ThreadingHTTPServer((BIND, PORT), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
