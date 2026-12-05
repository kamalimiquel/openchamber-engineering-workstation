# OpenChamber Engineering Workstation

An eight-agent engineering workstation on Windows 11: **OpenChamber + OpenCode** as the control
surface, **MCP** as the way agents reach engineering tools, and a **Windows worker** for the things
that need real hardware — a Bambu Lab P2S printer, USB development boards and Raspberry Pis.

This repository is the step-by-step build guide. Each stage has commands, a reason, and an
**exit check** you can fail.

> **Status.** Stages 1–3 are deployed on the reference machine. Stage 1: Docker Engine in WSL2 that
> survives logout and reboot. Stage 2: OpenChamber pinned by digest, `healthy`, four volumes, loopback
> only, state surviving a restart (a real *prompt* record still needs a model provider). Stage 3: the
> session MCP and the read-only dashboard are running — six tools, one SQLite writer, `healthy`, and
> **unreachable from the LAN** — with one honest gap: sessions live in the sidecar database, not yet
> mirrored into the OpenChamber UI. Stage 4 is half done: the eight profiles and `list_agents` are in
> place and pass their checks; the three-assignment dispatch is next. Stages 5–7 are an implementation
> plan with acceptance fixtures.

## The shape of it

```mermaid
flowchart TD
    Operator["Windows browser"] --> Chamber["OpenChamber + OpenCode<br/>127.0.0.1:3000"]
    Operator --> Dashboard["Work dashboard<br/>127.0.0.1:3220"]
    External["External MCP client"] --> Session["Session-control MCP<br/>127.0.0.1:3210"]
    Dashboard --> Session
    Session --> Chamber
    Chamber --> Research["Research + GitHub MCP"]
    Chamber --> PCB["KiCad worker"]
    Chamber --> CAD["CAD + Blender workers"]
    Chamber --> FW["Firmware build workers"]
    CAD --> Queue["Device job queue<br/>SQLite + artifacts"]
    FW --> Queue
    Queue --> Win["Windows worker<br/>(signed-in desktop session)"]
    Win --> Printer["Bambu Studio → P2S Combo"]
    Win --> Targets["USB boards, Raspberry Pi targets"]
```

Vocabulary that this guide keeps consistent:

| Word | Means |
|---|---|
| **Profile** | A role: name, instructions, permissions. Eight exist at once. |
| **Session** | One instance of a profile doing work. |
| **Worker** | A service or process that owns an engineering tool (KiCad, Blender, a compiler, a printer). |

Eight profiles, one runtime, one model provider. Three sessions can work while one printer is busy.

## Reference environment

Everything in `docs/` was run or measured on this machine; deviations elsewhere are called out.

| Item | Value |
|---|---|
| Host | Windows 11 Home, build 26300, AMD Ryzen 3 PRO 7330U |
| Runtime | WSL 3.0.5, Ubuntu, systemd, **Docker Engine 29.1.3** (not Docker Desktop) |
| OpenChamber image | `ghcr.io/openchamber/openchamber@sha256:e4cd02c26e393eba9fa2f8e2576811e82e7d5d11067d975cc15f16def8a77aae` (v2.8.2) |
| UI | `http://127.0.0.1:3000` |
| Admin access | `ssh` from another machine, public key, elevated session |

## Stages

| # | Document | Exit check |
|---|---|---|
| 1 | [Host and container runtime](docs/01-host-and-container-runtime.md) | `docker run --rm hello-world` works after a reboot, with nobody logged in |
| 2 | [OpenChamber core](docs/02-openchamber-core.md) | A prompt survives `docker compose restart openchamber` |
| 3 | [Session MCP and dashboard sidecars](docs/03-sidecars-mcp-and-dashboard.md) | One session visible through MCP, the UI and the dashboard; restart keeps its prompt records |
| 4 | [Eight agent profiles](docs/04-agent-profiles.md) | `list_agents` returns all eight; Architect can dispatch three assignments |
| 5 | [Research to plan](docs/05-research-to-plan.md) | An acceptance criterion traces to a source or a local measurement |
| 6 | [Engineering workers](docs/06-engineering-workers.md) | KiCad report + board STEP + enclosure + firmware binary from compatible revisions — the enclosure is built from the [PCB→CAD envelope](docs/interfaces/pcb-to-cad.md), never from copied dimensions |
| 7 | [Windows worker, devices, pilot](docs/07-windows-worker-and-pilot.md) | One operator-released print and one verified flash; a restart mid-job does not repeat a physical action |

Pitfalls that cost real time — the ones that fail *silently* — are collected in
[docs/troubleshooting.md](docs/troubleshooting.md).

## Quick start (stage 1 and 2 only)

```
git clone <this repo> openchamber-workstation
cd openchamber-workstation/deploy
cp .env.example .env
# edit .env: set OPENCHAMBER_UI_PASSWORD to a fresh secret
docker compose config --quiet
docker compose pull
docker compose up -d
docker compose ps
```

Then open `http://localhost:3000`, set the model provider, and open a disposable Git project from
`/home/openchamber/workspaces`.

## Rules this design keeps

1. **Prompts are not permissions.** A role prompt describes behaviour; a scoped credential, a
   filesystem boundary and worker-side validation enforce it. A shared writable mount with an
   unrestricted shell defeats any path restriction written in prose.
2. **Pin and record.** Image digests, toolchain versions, slicer profiles and reference revisions
   are recorded together, because some reads depend on application APIs.
3. **A digital check is not a physical observation.** Every result says which one it is, and where
   the evidence lives.
4. **Immutable artifacts.** Device jobs reference an artifact by hash, never by "latest".
5. **Bytes never repeat a physical action.** A lost connection after a print or flash may have
   started is reconciled against the device before the job is reissued.

## Licence

MIT. The architecture text this repository expands on is a proposal; the OpenChamber image and
OpenCode are their own projects under their own licences.
