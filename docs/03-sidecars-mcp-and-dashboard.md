# Stage 3 — Session MCP and the dashboard sidecars

Goal: one session that can be **started, prompted and inspected from three places** — the OpenChamber
UI, an MCP client, and a read-only dashboard — without three copies of the truth.

> **Status.** Implementation plan with its acceptance fixture. Nothing in this stage is an upstream
> component you can pull: the MCP sidecar and the dashboard are small services you build, and the
> schema below is the contract between them.

## 3.1 One writer, three readers

The failure this stage prevents is the obvious one: an MCP server that keeps its own list of sessions
and a dashboard that keeps another. They drift the first time a session is cancelled, and then nobody
knows which one is right.

So the rule is: **OpenChamber owns sessions; the sidecars share one SQLite file with a single
writer.** The MCP server is the only process that writes the sidecar tables; the dashboard opens the
same file read-only.

```
OpenChamber (session truth)
      │  events (HTTP, loopback)
      ▼
session-mcp  ── writes ──►  state/workstation.db   ◄── reads ──  dashboard
   :3210                        (WAL, one writer)                   :3220
```

`PRAGMA journal_mode=WAL` and one writer are not tuning: they are what makes a second reader safe
while a prompt is being recorded.

## 3.2 The schema is the contract

Small on purpose — every column is something a reader displays or a test asserts:

```sql
CREATE TABLE IF NOT EXISTS sessions (
  id           TEXT PRIMARY KEY,          -- the OpenChamber session id
  profile      TEXT NOT NULL,             -- stage 4: which of the eight roles
  workspace    TEXT NOT NULL,             -- absolute path inside the container
  state        TEXT NOT NULL,             -- running | idle | cancelled | failed
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prompts (
  id           TEXT PRIMARY KEY,
  session_id   TEXT NOT NULL REFERENCES sessions(id),
  body         TEXT NOT NULL,
  sent_at      TEXT NOT NULL,
  finished_at  TEXT,
  outcome      TEXT                       -- ok | error | cancelled
);

CREATE TABLE IF NOT EXISTS assignments (   -- stage 4 fills this, stage 3 leaves it empty
  id           TEXT PRIMARY KEY,
  session_id   TEXT NOT NULL REFERENCES sessions(id),
  brief        TEXT NOT NULL,
  created_at   TEXT NOT NULL
);
```

No artifact blobs and no transcripts in the database: those live on disk by hash (stage 6), and a
database full of blobs is a database you cannot copy.

## 3.3 The MCP surface

Streamable HTTP published on **`127.0.0.1:3210`**. Two layers, and they are not the same: the
process listens on `0.0.0.0` **inside the container** (Docker forwards a published port to the
container interface, not to its loopback), and the compose mapping `127.0.0.1:3210:3210` is what
keeps it off the LAN. Six tools, each one something the operator would otherwise do by hand:

| Tool | Arguments | Answers |
|---|---|---|
| `list_sessions` | `state?` | every session with profile, workspace and state |
| `get_session` | `id` | one session and its prompt records |
| `start_session` | `profile`, `workspace` | the new session id |
| `send_prompt` | `id`, `text` | the prompt id, and whether it was accepted |
| `cancel_session` | `id` | the new state |
| `list_workspaces` | — | the directories OpenChamber can open |

What it must **not** expose: a shell, a filesystem write, a raw OpenChamber admin endpoint, or a tool
that takes a path and reads it. The MCP is a session control surface, not a remote shell with a
nickname.

A refusal is data, not silence — the same rule the robot endpoint follows: a request for a session
that does not exist returns an error the client can branch on, not an empty list.

```bash
curl -s http://127.0.0.1:3210/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

## 3.4 The dashboard reads, it does not drive

The dashboard on **`127.0.0.1:3220`** answers one question per screen: *what is running, what is
waiting for me, and what changed since I last looked.* It opens `state/workstation.db` with
`file:...?mode=ro`, so a bug in the dashboard cannot corrupt a session.

- **Sessions** — id, profile, workspace, state, age of the last prompt.
- **Waiting for the operator** — the questions and approvals that block an agent. This is the screen
  that earns the dashboard: without it, an agent that stops to ask is invisible.
- **Work and GitHub progress** — the Work canvas and the issue hierarchy
  (Epic → Technical Component → Issue), read from GitHub with a **read-only** token: what is open,
  what closed since the last look, and which session each issue belongs to. The token is read-only on
  purpose: the writer belongs to `architect` (stage 4), not to a display.
- **The office** — the reference's spatial view: each session or page is a desk in a room, so the
  number of agents working and the number stopped is legible at a glance without reading a table.
  It is decoration on the surface and a capacity check underneath: more desks than the budget allows
  is a bug the eye catches before the log does.
- **Artifacts** — stage 6: name, hash, producer, revision.
- **No write buttons.** An approval happens through the MCP or the UI that owns it; two write paths
  is how an approval gets recorded twice.

## 3.5 Compose: two more services, two more lifetimes

Add to `deploy/compose.yaml`, sharing a `state` directory and nothing else:

```yaml
  session-mcp:
    build: ../sidecars/session-mcp
    restart: unless-stopped
    ports: ["127.0.0.1:3210:3210"]
    volumes:
      - state:/state
    environment:
      OPENCHAMBER_URL: http://openchamber:3000
      WORKSTATION_DB: /state/workstation.db

  dashboard:
    build: ../sidecars/dashboard
    restart: unless-stopped
    ports: ["127.0.0.1:3220:3220"]
    volumes:
      - state:/state:ro          # read-only on purpose: the dashboard cannot write
```

`state` is a fifth volume. It holds the database, not the sessions: losing it loses the index, not
the work, which is why it is acceptable to rebuild.

Reaching OpenChamber by service name (`http://openchamber:3000`) keeps the sidecar independent of
the host port mapping — and means the MCP does not need the UI password, only a scoped internal
credential.

## 3.6 Failures that do not announce themselves

- **Two databases.** If the MCP and the dashboard each create `workstation.db` in their own working
  directory, both work perfectly and never agree. Mount one named volume and assert the path.
- **A WAL file that is not shared.** Copying `workstation.db` without `-wal`/`-shm` gives a database
  that is missing the last writes. Back up the three together or use `sqlite3 .backup`.
- **`0.0.0.0` on the MCP.** Streamable HTTP with no auth on every interface is a session-control API
  for the whole LAN. Loopback binding is the authentication.
- **The dashboard caching.** A dashboard that polls every 30 s and shows a stale "running" after a
  cancel is worse than no dashboard; show the age of the read, not just the data.
- **A restart that resets state.** `restart: unless-stopped` restarts the process, not the volume —
  if sessions vanish, the volume is wrong, not the restart.

## Exit check

1. `start_session` through the MCP returns an id; the same id is visible in the OpenChamber UI.
2. The dashboard shows that session with the same profile, workspace and state — no second row.
3. `send_prompt`, wait for the answer, then `docker compose restart session-mcp dashboard`: both
   readers still show the session **and its prompt record**, with `outcome` filled.
4. `cancel_session` moves the state in the MCP answer and in the dashboard within one poll interval.
5. `curl` against `127.0.0.1:3210` from another machine on the LAN **fails to connect**.

Steps 1–3 are the "one session, three places" fixture. Step 5 is the one people skip and the one
that decides whether this box is safe to leave on.
