# Stage 4 — Eight agent profiles

Goal: eight named roles that exist at once, can be chosen or delegated, and whose **permissions are
enforced by what they can reach**, not by what their prompt politely asks them not to do.

> **Status.** Implemented and exercised on the reference machine: the eight profiles are committed in
> `agents/`, mounted read-only at `/agents` in the `session-mcp` sidecar, and `list_agents` reports
> each profile's mode, resolved model (from `WORKSTATION_MODEL`) and non-empty tool map with zero
> warnings. The dispatch works: three assignments (`pcb`, `cad`, `firmware-sw`) hold slots and a fourth
> is queued with its brief and the reason. `github_issue_write` is refused by the server (`-32601`,
> the tool does not exist) rather than by a prompt. Not yet proven: a real model turn inside the
> OpenChamber UI — the provider is configured and the key answers a tool-calling request, but the
> session prompt itself has not been driven from here.

## 4.1 A profile is a role, not a session

| Word | Means | Lives in |
|---|---|---|
| **Profile** | name, instructions, allowed tools, model | one file per role, committed |
| **Session** | one instance of a profile working | OpenChamber state (`oc_data`) |
| **Worker** | a service that owns a tool (KiCad, Blender, a compiler, the printer) | its own container |

Eight profiles can be defined while three sessions run. Conflating profile and session is how people
end up with "the CAD agent" as a single long-lived chat that has forgotten why it exists.

## 4.2 The eight

The IDs are used verbatim in profiles, issues, session records and the dashboard. Do not rename them
per project.

| ID | Role | What it may reach | Its artifact |
|---|---|---|---|
| `discovery` | Reads requirements, prior decisions, papers, datasheets, errata | public sources, research MCP (read-only) | a research brief and a discriminating experiment |
| `architect` | Turns research into an executable plan, owns interfaces and tests | GitHub issue writer, all reports/artifacts (read) | issues with owners, dependencies, acceptance criteria |
| `pcb` | Edits the electronics worktree | KiCad worker, vendor libraries, mechanical and firmware constraints (read) | schematic, board, BOM, ERC/DRC, Gerbers, board STEP |
| `cad` | Edits the mechanical worktree | SolidCraft, Blender, a print job | native CAD, STEP assembly, 3MF, slice report |
| `firmware-sw` | Firmware and host software | ESP-IDF / Arduino CLI / Pico SDK toolchains, device requests | source, binary + hash, toolchain versions, boot and recovery logs |
| `general-1` | Reproduction and measurement | isolated worktree, public sources, disposable builds | a runnable experiment pinned to input versions and a measurement |
| `general-2` | Independent integration testing | isolated worktree, fixtures, CI, assigned device access | a test report: revisions, expected vs observed, logs, defects |
| `general-3` | Assembly and release review | worktree, BOMs, supplier data, exports, slice reports, docs | assembly sequence, parts and substitutions, compatibility record |

`architect` is the **primary** agent; the other seven are selectable on their own or delegable. The
three `general-*` profiles are interchangeable on purpose: when software testing is the bottleneck,
all three can do it.

## 4.3 Where a profile lives

One Markdown file per role with YAML frontmatter, in the project's agent directory:

```markdown
---
description: Turns research into an executable plan; owns interfaces and acceptance criteria.
mode: primary
model: <provider>/<model>        # explicit: never inherit a previous selection
tools:
  github_issue_write: true
  github_read: true
  bash: false
  write: false
---
You are the Architect. You do not edit code or boards: you decompose, assign, and close work
against evidence. Every issue names an owner, a dependency, an interface revision and a measurable
acceptance criterion. You may not mark work done without an artifact hash.
```

The body is behaviour; the frontmatter is capability. `architect` is `mode: primary`; the other seven
are `mode: all`, which is what makes them both selectable on their own and delegable by the lead — a
`mode: subagent` profile cannot be picked at the start of a session, and half this design is being
able to open `pcb` directly when that is what the afternoon needs.

## 4.4 A prompt is not a permission

This is the rule the whole design rests on: **a role prompt describes behaviour; a scoped credential,
a filesystem boundary and worker-side validation enforce it.** A shared writable mount plus an
unrestricted shell defeats any path restriction written in prose — the agent can simply read the
other worktree.

So, per profile:

- **Its own worktree**, not a shared one. `architect` and `discovery` get read-only views of the
  others; the three `general-*` get separate directories so two tests cannot overwrite each other.
- **A tool allowlist** in the frontmatter, and behind it the MCP server refusing anything not on it.
- **The narrow credential**: the dashboard's GitHub token is read-only; only `architect` holds the
  issue writer. `firmware-sw` can *request* a flash; the Windows worker decides and performs it.

## 4.5 Delegation: the Architect's three assignments

`architect` dispatches by creating sessions, not by doing the work. The MCP call is
`start_session(profile, workspace)` plus an `assignments` row (stage 3's empty table) carrying the
brief; the dashboard shows the assignment next to the session so a brief never becomes a chat message
that scrolls away.

Budget: **three implementation sessions at once**, as the proposal sizes it. A fourth request is
queued with its brief intact and says so — it is not silently dropped and it is not started "just a
little", because a partially started assignment is indistinguishable from a finished one in the
session list.

The budget counts **`idle` and `running`**, not only `running`: an `idle` session is an assignment
that has been dispatched and not prompted yet, and it already owns a worktree and a slot. Counting
only `running` let a fourth assignment start while three sat half-started — a bug the dashboard
made visible the moment the fourth appeared as `queued` next to three untouched sessions.

## 4.6 First session: choose the model, explicitly

The wrapper can reuse a previously selected model when a new session does not name one, and that
produces a session running on a model nobody chose — usually discovered later, from the bill or from
the answers. So the first `start_session` for each profile passes `model` explicitly, and
`list_agents` reports which model each profile would use.

## 4.7 Failures that do not announce themselves

- **A profile with no tools.** It looks fine in the list and every task it takes stalls on the first
  action. `list_agents` must report the tool map, and a test asserts a non-empty one.
- **Two profiles on one worktree.** Both work, and the second commit silently rewrites the first.
  One worktree, one profile.
- **A prompt that "forbids" writing.** With a writable mount it is a suggestion. The boundary is the
  mount and the credential, in that order.
- **The fourth assignment.** If the budget is enforced by refusal with a queue, it is visible; if it
  is enforced by ignoring the request, the operator waits forever for work that never started.
- **An inherited model.** See 4.6: correct behaviour with the wrong model is still the wrong run.

## 4.8 Where the profiles actually live here

Committed in `agents/` at the repository root, one file per role, and bind-mounted read-only into the
sidecar:

```
session-mcp:
  volumes:
    - ../agents:/agents:ro
  environment:
    PROFILES_DIR: /agents
    WORKSTATION_MODEL: ${WORKSTATION_MODEL:-}
```

Two consequences worth keeping:

- **An edit is a commit, not a migration.** Change a role, restart the sidecar, `list_agents` shows
  the new tool map. Nothing is stored in SQLite, so a profile cannot drift from what the repository says.
- **`list_agents` reads on every call.** A mounted file is the truth; there is no startup cache to
  go stale, which also means a typo in a frontmatter shows up immediately as a warning.

`WORKSTATION_MODEL` fills the model for profiles that do not name one, and `list_agents` reports
`model_source` (`profile`, `WORKSTATION_MODEL` or `unset`) so "which model did this run on?" is a
query, not an investigation. When `unset` appears, the profile set is not ready to run: every
`start_session` would fall back to whatever was selected last.

The same files are what you copy into a project's `.opencode/agents/` for OpenCode itself to pick up;
this sidecar needs them in `/agents` only because it reports the set over MCP.

## Exit check

1. `list_agents` returns **all eight** with their `mode` (`primary` for `architect`, `all` for the
   rest), their model, and a non-empty tool map.
2. `architect` dispatches **three** assignments: three sessions exist, each with its brief in
   `assignments` and its own worktree.
3. A fourth dispatch is **queued and says so**, and the dashboard shows it as waiting, not as running.
4. A `general-2` session **cannot create issues**: the control-plane wrapper's GitHub tools
   (`list_github_issues`, `get_github_issue`) are read-only by construction, and the Architect's write
   path is a separate repository-scoped credential on the agent side. The boundary is the credential,
   not a tool that answers "no".

> Correction to an earlier draft of this document: it claimed a `github_issue_write` tool would be
> refused with `-32601`, and that this proved the design. It proved nothing — that tool never existed
> on the control plane, and inventing a failure is not a permission model. The reference wrapper has no
> issue-writing tool at all, deliberately.

Step 4 is the one that proves the design: `general-2` cannot write issues because it holds no
credential that could, and the Architect can because it holds one — not because a prompt asks nicely.
