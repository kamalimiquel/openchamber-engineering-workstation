#!/usr/bin/env python3
"""The work dashboard: read-mostly, on 127.0.0.1:3220.

It asks the wrapper, not a database of its own: the wrapper is the single entry point, and this
process never sees the UI password. The token stays server-side.

Every panel shows the age of its read. A stale "running" is worse than no dashboard.
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MCP = os.environ.get("MCP_URL", "http://wrapper:3210").rstrip("/")
TOKEN = os.environ.get("MCP_TOKEN", "")
# 0.0.0.0 inside the container: Docker forwards a published port to the container interface.
# The LAN boundary is the compose mapping 127.0.0.1:3220:3220.
BIND = os.environ.get("BIND", "0.0.0.0")
PORT = int(os.environ.get("PORT", "3220"))


def tool(name, args=None):
    try:
        payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": name, "arguments": args or {}}}
        req = urllib.request.Request(MCP + "/mcp/" + TOKEN, data=json.dumps(payload).encode(),
                                     headers={"content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as r:
            d = json.loads(r.read().decode())
        if "error" in d:
            return {"error": d["error"].get("message", "error")}
        return json.loads(d["result"]["content"][0]["text"])
    except Exception as exc:                                   # noqa: BLE001
        return {"error": str(exc)[:140]}


def esc(v):
    return str(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def page():
    at = time.strftime("%H:%M:%S")
    status = tool("server_status")
    stats = tool("session_stats")
    sessions = tool("list_sessions")

    rows = []
    ss = sessions.get("statusSessions") if isinstance(sessions, dict) else None
    if isinstance(ss, dict):
        for sid, v in list(ss.items())[:40]:
            if isinstance(v, dict):
                rows.append((sid, v.get("status") or v.get("state") or "?", v.get("directory") or ""))

    st = stats.get("data", {}) if isinstance(stats, dict) else {}
    tokens = st.get("tokens") or {}
    ok = "error" not in status
    table = ("<table><thead><tr><th>sesión</th><th>estado</th><th>directorio</th></tr></thead><tbody>" +
             "".join("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (esc(a), esc(b), esc(c)) for a, b, c in rows) +
             "</tbody></table>") if rows else "<p class='age'>ninguna sesión viva</p>"

    return """<!doctype html><meta charset="utf-8"><title>Workstation</title>
<style>
 body{font:14px/1.45 system-ui,sans-serif;background:#0d1117;color:#c9d1d9;margin:0;padding:24px}
 h1{font-size:18px;margin:0 0 4px} h2{font-size:13px;text-transform:uppercase;letter-spacing:.08em;color:#8b949e;margin:26px 0 8px}
 .age{color:#8b949e;font-size:12px} table{border-collapse:collapse;width:100%%}
 th,td{text-align:left;padding:6px 10px;border-bottom:1px solid #21262d;font-size:13px}
 .ok{color:#3fb950}.bad{color:#f85149}.wrap{max-width:900px;margin:0 auto}
</style><div class="wrap">
<h1>Workstation</h1><p class="age">leído a las %s · refresco 10 s · el panel pregunta al wrapper, no a una base propia</p>
<h2>OpenChamber</h2><p class="%s">%s</p>
<h2>Sesiones (%d)</h2>%s
<h2>Contadores</h2><p>sesiones %s · subagentes %s · prompts %s · tokens entrada %s / salida %s</p>
</div><script>setTimeout(()=>location.reload(),10000)</script>""" % (
        at,
        "ok" if ok else "bad",
        "responde · home <code>%s</code>" % esc(status.get("home", "?")) if ok else "no responde: %s" % esc(status.get("error")),
        len(rows), table,
        st.get("sessions", 0), st.get("subagents", 0), st.get("prompts", 0),
        tokens.get("input", 0), tokens.get("output", 0),
    )


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):   # noqa: A002 - the base signature
        pass

    def do_GET(self):
        if self.path.rstrip("/") not in ("", "/index.html"):
            return self._send(404, b"not found", "text/plain")
        return self._send(200, page().encode(), "text/html; charset=utf-8")

    def _send(self, code, raw, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)


def main():
    print("dashboard on %s:%d · asks %s" % (BIND, PORT, MCP), flush=True)
    ThreadingHTTPServer((BIND, PORT), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
