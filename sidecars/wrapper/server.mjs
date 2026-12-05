#!/usr/bin/env node
/**
 * openchamber-mcp — the control plane an outside client uses to drive OpenChamber.
 *
 * Zero dependencies on purpose: Node's http + crypto are enough for stateless Streamable HTTP,
 * and the image needs no npm install (a supply chain we do not have to trust for a wrapper).
 *
 * Backend: OpenChamber's own HTTP API (/api/*), authenticated with the UI password. This build
 * has no `openchamber` CLI inside the image, so the CLI surface of the reference wrapper is not
 * available; the tools that map to a real endpoint are wired, the rest say so instead of lying.
 *
 * Sessions are OpenChamber's. The only thing this process persists is `jobs.json`: prompts with
 * an idempotency key, so a retry after a timeout is not a second prompt.
 */
import { createServer } from "node:http";
import { randomBytes } from "node:crypto";
import { readFileSync, writeFileSync, mkdirSync, renameSync } from "node:fs";
import { join, dirname } from "node:path";

const PORT = Number(process.env.PORT || 3210);
const BIND = process.env.BIND || "0.0.0.0";
const OC = process.env.OPENCHAMBER_URL || "http://openchamber:3000";
const PASSWORD = process.env.OPENCHAMBER_UI_PASSWORD || "";
const TOKEN = process.env.MCP_TOKEN || "";
const STATE_DIR = process.env.MCP_STATE_DIR || "/state";
const JOBS = join(STATE_DIR, "jobs.json");

mkdirSync(STATE_DIR, { recursive: true });

// ---------------------------------------------------------------- auth + api

let cookie = "";
let cookieAt = 0;

async function login() {
  if (!PASSWORD) throw new Error("OPENCHAMBER_UI_PASSWORD is not set: every /api call would be 401");
  const r = await fetch(OC + "/auth/session", {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ password: PASSWORD }),
  });
  if (!r.ok) throw new Error("login failed: " + r.status);
  const raw = r.headers.get("set-cookie") || "";
  cookie = raw.split(";")[0];
  cookieAt = Date.now();
  if (!cookie) throw new Error("login returned no cookie");
}

// Paths are resolved by the server, not composed by it: it wants an absolute target plus the active
// workspace in `x-opencode-directory`. Two refusals live here because the server does not make them:
// `.git` and secret-looking names.
const FORBIDDEN = /(^|\/)(\.git|\.ssh|\.aws)(\/|$)|(^|\/)\.env($|\.)|(^|\/)(id_rsa|id_ed25519)$/;

function resolveIn(directory, rel) {
  const base = directory.replace(/\/+$/, "");
  if (!rel || rel.includes("\0")) throw new Error("path is required");
  const full = rel.startsWith("/") ? rel : base + "/" + rel;
  const parts = [];
  for (const seg of full.split("/")) {
    if (seg === "" || seg === ".") continue;
    if (seg === "..") { parts.pop(); continue; }
    parts.push(seg);
  }
  const out = "/" + parts.join("/");
  if (out !== base && !out.startsWith(base + "/")) throw new Error("path escapes the project directory");
  if (FORBIDDEN.test(out)) throw new Error("refusing to touch .git, .ssh, .aws, .env or a private key");
  return out;
}

async function api(path, { method = "GET", query, body, directory } = {}) {
  if (!cookie || Date.now() - cookieAt > 10 * 60 * 1000) await login();
  const url = new URL(OC + path);
  for (const [k, v] of Object.entries(query || {})) if (v !== undefined && v !== null) url.searchParams.set(k, String(v));
  const doFetch = () => fetch(url, {
    method,
    headers: { "content-type": "application/json", cookie,
               ...(directory ? { "x-opencode-directory": directory } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let r = await doFetch();
  if (r.status === 401) { await login(); r = await doFetch(); }
  const text = await r.text();
  let json; try { json = text ? JSON.parse(text) : null; } catch { json = text; }
  if (!r.ok) {
    const msg = (json && (json.error || json.message)) || (typeof json === "string" ? json.slice(0, 200) : "");
    throw new Error(`${path} -> ${r.status} ${msg}`.trim());
  }
  return json;
}

// ---------------------------------------------------------------- jobs

function loadJobs() {
  try { return JSON.parse(readFileSync(JOBS, "utf8")); } catch { return { jobs: {} }; }
}
function saveJobs(db) {
  const tmp = JOBS + ".tmp";
  writeFileSync(tmp, JSON.stringify(db, null, 2));
  renameSync(tmp, JOBS);
}

// ---------------------------------------------------------------- tools

const dir = () => api("/api/fs/home").then((h) => h.home);
const WORKSPACES = process.env.WORKSPACES_DIR || "/home/openchamber/workspaces";

const T = [];
const tool = (name, description, inputSchema, run, opts = {}) =>
  T.push({ name, description, inputSchema, run, wired: opts.wired !== false, why: opts.why || "" });

const S = (props = {}, required = []) => ({ type: "object", properties: props, required, additionalProperties: false });

// --- reads -------------------------------------------------------------------------------------
tool("server_status", "Whether OpenChamber answers, and where its files live.",
  S(), async () => {
    const home = await api("/api/fs/home");
    return { ok: true, openchamber: OC, home: home.home, chats_root: home.chatsRoot };
  });

tool("list_projects", "Directories OpenChamber can open as projects.",
  S(), async () => {
    const r = await api("/api/fs/list", { query: { path: WORKSPACES } });
    return (r.entries || []).map((e) => ({ name: e.name, path: e.path, is_directory: e.isDirectory }));
  });

tool("list_project_files", "One directory of a project (names, types, nothing recursive).",
  S({ directory: { type: "string" }, path: { type: "string" } }, ["directory"]),
  async (a) => {
    const r = await api("/api/fs/list", { query: { path: a.path || a.directory } });
    return { path: r.path, entries: (r.entries || []).map((e) => ({ name: e.name, path: e.path, dir: e.isDirectory })) };
  });

tool("read_project_file", "Read a text file inside a project. Paths are relative to the directory.",
  S({ directory: { type: "string" }, path: { type: "string" } }, ["directory", "path"]),
  async (a) => {
    const target = resolveIn(a.directory, a.path);
    return { path: target, content: await api("/api/fs/read", { query: { path: target }, directory: a.directory }) };
  });

tool("search_project_files", "Search file contents in a project.",
  S({ directory: { type: "string" }, query: { type: "string" } }, ["directory", "query"]),
  async (a) => api("/api/fs/search", { query: { directory: a.directory, query: a.query } }));

tool("find_project_files", "Find files by name in a project.",
  S({ directory: { type: "string" }, query: { type: "string" } }, ["directory", "query"]),
  async (a) => api("/api/fs/find", { query: { directory: a.directory, query: a.query } }));

tool("list_sessions", "Every session OpenChamber knows, as its own snapshot.",
  S(), async () => api("/api/sessions/snapshot"));

tool("read_session", "One session and its messages (the full activity).",
  S({ id: { type: "string" } }, ["id"]),
  async (a) => api(`/api/session/${encodeURIComponent(a.id)}/message`));

tool("session_status", "State of one session: busy, idle, waiting.",
  S({ id: { type: "string" } }, ["id"]),
  async (a) => api("/api/sessions/status", { query: { ids: a.id } }));

tool("session_stats", "Counters for a window: sessions, prompts, tokens.",
  S(), async () => api("/api/experimental/session/stats"));

tool("usage_limits", "Provider usage limits, if the build reports any.",
  S(), async () => api("/api/experimental/usage/limits"));

tool("list_models", "Providers and models this workstation knows.",
  S(), async () => api("/api/provider"));

tool("list_pending_input", "Forms waiting for an operator answer in one session.",
  S({ id: { type: "string" } }, ["id"]),
  async (a) => api(`/api/session/${encodeURIComponent(a.id)}/form`));

tool("project_git_status", "Git status of a project directory.",
  S({ directory: { type: "string" } }, ["directory"]),
  async (a) => api("/api/git", { query: { directory: a.directory } }));

// --- writes ------------------------------------------------------------------------------------
tool("create_session", "Create a session in a project directory.",
  S({ directory: { type: "string" }, title: { type: "string" } }, ["directory"]),
  async (a) => api("/api/session", { method: "POST", body: { directory: a.directory, title: a.title } }));

tool("send_prompt", "Send a prompt to a session. Durable and idempotent by idempotency_key.",
  S({ id: { type: "string" }, text: { type: "string" }, idempotency_key: { type: "string" },
      delivery: { type: "string", enum: ["queue", "steer"] } }, ["id", "text"]),
  async (a) => {
    const db = loadJobs();
    const key = a.idempotency_key || "";
    if (key && db.jobs[key]) {
      const prev = db.jobs[key];
      if (prev.session_id !== a.id || prev.text !== a.text)
        throw new Error(`idempotency_key ${key} was used for a different prompt (job ${prev.job_id})`);
      return { job_id: prev.job_id, deduplicated: true, delivery: prev.delivery };
    }
    if (a.text.trim().startsWith("/") && !a.delivery)
      throw new Error("slash_command_not_prompt: use run_slash_command");
    const jobId = "job_" + randomBytes(6).toString("hex");
    if (key) { db.jobs[key] = { job_id: jobId, session_id: a.id, text: a.text, delivery: a.delivery || "queue",
                                state: "dispatching", created_at: new Date().toISOString() }; saveJobs(db); }
    try {
      const r = await api(`/api/session/${encodeURIComponent(a.id)}/prompt`, {
        method: "POST", body: { text: a.text, delivery: a.delivery || "queue" } });
      if (key) { db.jobs[key].state = "accepted"; saveJobs(db); }
      return { job_id: jobId, deduplicated: false, delivery: a.delivery || "queue", accepted: true, response: r };
    } catch (e) {
      if (key) { db.jobs[key].state = "uncertain"; db.jobs[key].error = String(e.message); saveJobs(db); }
      throw new Error(`job ${jobId} uncertain (not retried automatically): ${e.message}`);
    }
  });

tool("answer_input", "Answer a form the session is waiting on.",
  S({ id: { type: "string" }, form_id: { type: "string" }, reply: { type: "object" } }, ["id", "form_id", "reply"]),
  async (a) => api(`/api/session/${encodeURIComponent(a.id)}/form/${encodeURIComponent(a.form_id)}/reply`,
                   { method: "POST", body: a.reply }));

tool("interrupt_session", "Stop the current turn (a busy session only).",
  S({ id: { type: "string" } }, ["id"]),
  async (a) => api(`/api/session/${encodeURIComponent(a.id)}/interrupt`, { method: "POST", body: {} }));

tool("compact_session", "Compact a session's history.",
  S({ id: { type: "string" } }, ["id"]),
  async (a) => api(`/api/session/${encodeURIComponent(a.id)}/compact`, { method: "POST", body: {} }));

tool("run_slash_command", "Run a slash command in a session.",
  S({ id: { type: "string" }, command: { type: "string" } }, ["id", "command"]),
  async (a) => api(`/api/session/${encodeURIComponent(a.id)}/command`, { method: "POST", body: { command: a.command } }));

tool("write_project_file", "Write a text file in a project (utf8, base64 or data: URL). It never commits or pushes.",
  S({ directory: { type: "string" }, path: { type: "string" }, content: { type: "string" },
      encoding: { type: "string", enum: ["utf8", "base64", "data_url"] } }, ["directory", "path", "content"]),
  async (a) => {
    const enc = a.encoding || "utf8";
    let text = a.content;
    if (enc === "base64") {
      text = Buffer.from(a.content, "base64").toString("utf8");
    } else if (enc === "data_url") {
      const m = /^data:[^,]*;base64,([\s\S]*)$/.exec(a.content);
      if (!m) throw new Error("data_url must be a base64 data: URL");
      text = Buffer.from(m[1], "base64").toString("utf8");
    }
    const target = resolveIn(a.directory, a.path);
    const r = await api("/api/fs/write", { method: "POST", directory: a.directory,
                                           body: { path: target, content: text } });
    return { written: r.path, bytes: Buffer.byteLength(text, "utf8"), committed: false, pushed: false };
  });

// --- declared, deliberately not wired on this build ---------------------------------------------
const unavailable = [
  ["list_agents", "agent profiles as OpenChamber sees them", "no /api endpoint in this build"],
  ["list_queued_messages", "messages queued behind the active turn", "no endpoint exposed"],
  ["prompt_status", "delivery state of one prompt", "read via read_session instead"],
  ["list_slash_commands", "available slash commands", "no endpoint exposed"],
  ["session_lifecycle", "archived / in-work / done flags", "metadata endpoints not exposed"],
  ["rename_session", "rename a session", "no endpoint exposed"],
  ["mark_session_done", "mark a session done", "metadata endpoints not exposed"],
  ["activate_session", "bring a session back into work", "metadata endpoints not exposed"],
  ["archive_session", "archive a session", "no endpoint exposed"],
  ["restore_session", "restore an archived session", "no endpoint exposed"],
  ["list_scheduled_tasks", "scheduled tasks", "scheduler endpoints not exposed"],
  ["run_scheduled_task", "run a scheduled task now", "scheduler endpoints not exposed"],
  ["project_auto_push", "commit and push a project", "deliberately not a side effect of a write"],
  ["publish_dashboard_html", "publish a dashboard canvas", "dashboard moved to its own service"],
  ["delete_dashboard_content", "delete a dashboard canvas", "dashboard moved to its own service"],
  ["list_github_issues", "open issues of a repo", "GitHub tools are read-only and need a token"],
  ["get_github_issue", "one issue", "GitHub tools are read-only and need a token"],
  ["project_git_worktrees", "worktrees of a project", "endpoint not verified"],
];
for (const [name, what, why] of unavailable)
  tool(name, `${what} — NOT AVAILABLE on this build: ${why}.`,
       S({ id: { type: "string" }, directory: { type: "string" } }, []),
       async () => { throw new Error(`unavailable: ${why}`); }, { wired: false, why });

// ---------------------------------------------------------------- MCP

function ok(id, result) { return { jsonrpc: "2.0", id, result }; }
function err(id, code, message) { return { jsonrpc: "2.0", id, error: { code, message } }; }

async function dispatch(req) {
  const { method, id, params } = req || {};
  if (method === "initialize")
    return ok(id, { protocolVersion: "2025-06-18", capabilities: { tools: {} },
                    serverInfo: { name: "openchamber-mcp", version: "0.2.0" } });
  if (method === "notifications/initialized" || method === "ping") return ok(id, {});
  if (method === "tools/list")
    return ok(id, { tools: T.map(({ name, description, inputSchema }) => ({ name, description, inputSchema })) });
  if (method === "tools/call") {
    const name = params?.name;
    const args = params?.arguments || {};
    const t = T.find((x) => x.name === name);
    if (!t) return err(id, -32601, `unknown tool ${name}`);
    const spec = t.inputSchema;
    const missing = (spec.required || []).filter((k) => args[k] === undefined);
    if (missing.length) return err(id, -32602, `${name} needs ${missing.join(", ")}`);
    const extra = Object.keys(args).filter((k) => !(k in (spec.properties || {})));
    if (extra.length) return err(id, -32602, `${name} does not take ${extra[0]}`);
    try {
      const value = await t.run(args);
      return ok(id, { content: [{ type: "text", text: JSON.stringify(value, null, 2) }], isError: false });
    } catch (e) {
      return err(id, -32603, String(e.message || e));
    }
  }
  return err(id, -32601, `method not found: ${method}`);
}

const server = createServer((req, res) => {
  const send = (code, body) => {
    const raw = JSON.stringify(body);
    res.writeHead(code, { "content-type": "application/json", "content-length": Buffer.byteLength(raw), "cache-control": "no-store" });
    res.end(raw);
  };
  const path = (req.url || "").split("?")[0].replace(/\/+$/, "");
  if (req.method === "GET" && (path === "/health" || path === "")) {
    return send(200, { ok: true, tools: T.length, wired: T.filter((t) => t.wired).length,
                       unavailable: T.filter((t) => !t.wired).length, backend: "openchamber /api" });
  }
  const expected = TOKEN ? `/mcp/${TOKEN}` : "/mcp";
  if (req.method !== "POST" || path !== expected) return send(404, { error: "POST " + (TOKEN ? "/mcp/<token>" : "/mcp") });
  let body = "";
  req.on("data", (c) => (body += c));
  req.on("end", async () => {
    let parsed;
    try { parsed = JSON.parse(body || "{}"); } catch { return send(200, err(null, -32700, "parse error")); }
    try { send(200, await dispatch(parsed)); } catch (e) { send(200, err(parsed?.id, -32603, String(e.message))); }
  });
});

server.listen(PORT, BIND, () => {
  console.log(`openchamber-mcp on ${BIND}:${PORT} · backend ${OC} · ${T.length} tools (${T.filter(t=>t.wired).length} wired)`);
});
