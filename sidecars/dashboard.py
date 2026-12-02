#!/usr/bin/env python3
"""The work dashboard: four panels, read-only, on 127.0.0.1:3220.

It opens the database with mode=ro on purpose — a bug in a display cannot corrupt a session — and
shows the age of every read, because a stale "running" is worse than no dashboard.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DB = os.environ.get("WORKSTATION_DB", "/state/workstation.db")
# Inside the container it listens on 0.0.0.0 on purpose: Docker forwards a published port to
# the container interface, not to its loopback. The boundary that keeps it off the LAN is the
# compose mapping ("127.0.0.1:3210:3210"), which is the thing to check, not this line.
BIND = os.environ.get("BIND", "0.0.0.0")
PORT = int(os.environ.get("PORT", "3220"))
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
GITHUB_REPO = os.environ.get("GITHUB_REPO", "kamalimiquel/openchamber-engineering-workstation")

_gh = {"at": 0.0, "data": None, "error": ""}


def db():
    return sqlite3.connect("file:%s?mode=ro" % DB, uri=True, timeout=3)


def rows(sql, args=()):
    try:
        conn = db()
        try:
            conn.row_factory = sqlite3.Row
            return [dict(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()
    except sqlite3.Error:
        return []


def github():
    """Open issues, cached for 60 s. Without a token the panel says so instead of guessing."""
    if not GITHUB_TOKEN:
        return {"state": "not configured", "detail": "no read-only token in this container"}
    if time.time() - _gh["at"] < 60 and _gh["data"] is not None:
        return _gh["data"]
    req = urllib.request.Request(
        "https://api.github.com/repos/%s/issues?state=open&per_page=100" % GITHUB_REPO,
        headers={"Authorization": "Bearer " + GITHUB_TOKEN,
                 "Accept": "application/vnd.github+json", "User-Agent": "workstation-dashboard"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            issues = json.loads(r.read().decode())
        _gh["data"] = {"state": "ok", "open": len(issues),
                       "detail": ", ".join("#%d" % i["number"] for i in issues[:8])}
    except Exception as exc:                                     # noqa: BLE001
        _gh["data"] = {"state": "error", "open": None, "detail": str(exc)[:120]}
    _gh["at"] = time.time()
    return _gh["data"]


def esc(v):
    return (str(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def page():
    read_at = time.strftime("%H:%M:%S")
    sessions = rows("SELECT id, profile, workspace, state, updated_at FROM sessions "
                    "ORDER BY created_at DESC LIMIT 50")
    waiting = rows("SELECT s.id, s.profile, p.body FROM prompts p JOIN sessions s ON s.id=p.session_id "
                   "WHERE p.outcome IS NULL ORDER BY p.sent_at")
    queued = [s for s in sessions if s["state"] == "queued"]
    artifacts = rows("SELECT name, sha256, producer, board_revision FROM artifacts "
                     "ORDER BY created_at DESC LIMIT 20")
    gh = github()

    def table(headers, data, keys):
        if not data:
            return "<p class='empty'>nada que mostrar</p>"
        head = "".join("<th>%s</th>" % esc(h) for h in headers)
        body = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % esc(r.get(k, "")) for k in keys)
                       for r in data)
        return "<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>" % (head, body)

    return """<!doctype html><meta charset="utf-8"><title>Workstation</title>
<style>
 body{font:14px/1.45 system-ui,sans-serif;background:#0d1117;color:#c9d1d9;margin:0;padding:24px}
 h1{font-size:18px;margin:0 0 4px} h2{font-size:13px;text-transform:uppercase;letter-spacing:.08em;
 color:#8b949e;margin:28px 0 8px;font-weight:600}
 .age{color:#8b949e;font-size:12px} table{border-collapse:collapse;width:100%%}
 th,td{text-align:left;padding:6px 10px;border-bottom:1px solid #21262d;font-size:13px}
 th{color:#8b949e;font-weight:500} .empty{color:#6e7681;font-style:italic}
 .state-running{color:#3fb950}.state-queued{color:#d29922}.state-cancelled{color:#8b949e}
 .state-failed{color:#f85149}.wrap{max-width:1000px;margin:0 auto}
</style><div class="wrap">
<h1>Workstation</h1><p class="age">leído a las %s · refresco 10 s · base en modo solo lectura</p>
<h2>Sesiones (%d)</h2>%s
<h2>Esperando al operador (%d)</h2>%s
<h2>Progreso de GitHub</h2><p>%s</p>
<h2>Artefactos (%d)</h2>%s
</div><script>setTimeout(()=>location.reload(),10000)</script>""" % (
        read_at, len(sessions),
        table(["id", "perfil", "workspace", "estado", "actualizado"],
              sessions, ["id", "profile", "workspace", "state", "updated_at"]),
        len(waiting) + len(queued),
        table(["sesión", "perfil", "detalle"],
              queued + [{"id": w["id"], "profile": w["profile"], "body": w["body"]} for w in waiting],
              ["id", "profile", "body"]),
        esc("abiertos: %s · %s" % (gh.get("open"), gh.get("detail", "")))
        if gh["state"] == "ok" else esc("%s — %s" % (gh["state"], gh.get("detail", ""))),
        len(artifacts),
        table(["nombre", "hash", "productor", "revisión"],
              artifacts, ["name", "sha256", "producer", "board_revision"]),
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
    print("dashboard on %s:%d · db %s (ro)" % (BIND, PORT, DB), flush=True)
    ThreadingHTTPServer((BIND, PORT), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
