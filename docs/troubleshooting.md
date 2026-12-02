# Troubleshooting — the failures that do not announce themselves

Only the ones that cost real time because they **look like something else**. Each entry is: what you
see, what it actually is, and the check that settles it.

## Host and container runtime (stage 1)

### `docker` works in one shell and not in another

The machine PATH was updated, the current shell kept the old environment. **Check:** open a new
PowerShell; if it works there, it is PATH, not Docker. Nothing to reinstall.

### `ping` at 100 % loss but SSH connects

Windows drops inbound ICMP by default. **Check:** `ssh-keyscan -T 4 <ip>` — a banner means the host is
up and the firewall only blocks echo.

### `wsl --install` exits 1

The optional feature is disabled, and the command refuses to enable it for you. **Check:** run
`Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Windows-Subsystem-Linux -NoRestart`
first, reboot, then install the runtime.

### The containers come up and die when the session ends

Docker Desktop's engine is per-user: with nobody logged on, it never starts. **Check:** `quser` — no
output means nobody is logged in, so use Docker Engine inside WSL2 (stage 1.1).

### The distro stops and every container with it

WSL2 shuts the VM down when the last session ends. **Check:** is the `WSL-Docker` task `Running`? If
it was never registered, `wsl --terminate` takes everything down and nothing brings it back.

### `LastTaskResult` shows `267009`

`0x41301` means *running*, not an error. **Check:** the task state, not just the code.

### `wsl.exe` output arrives as `T\0h\0e\0…`

UTF-16 leaking into a pipe. **Check:** set `$env:WSL_UTF8 = 1` before calling `wsl.exe`.

### A PowerShell script fails and the error is empty

A parse error goes to stderr, and a wrapper that discards stderr turns it into "no output". **Check:**
run the same script without the wrapper; if the syntax error appears, fix the script (a stray
`-match` with no right-hand side is a classic).

## Compose and OpenChamber (stages 2–3)

### `docker compose up` stops with `required variable … is missing`

That is the `:?` guard doing its job. **Check:** `docker compose config --quiet` — it names the
variable before a container is created half-configured.

### Sessions "disappear" after an upgrade

A volume name typo: Compose creates the missing volume instead of failing, and the container starts
clean. **Check:** `docker volume ls` against the four names; a fifth volume is the bug.

### `Up` but the UI does not answer

`Up` is the process, `healthy` is the service. **Check:** `docker inspect --format '{{.State.Health.Status}}'`.

### `unhealthy` while the UI answers 200

The healthcheck probes with a binary the image does not have: this image ships `node` and **neither
`wget` nor `curl`**, so the probe exits 127 and the container stays unhealthy forever. **Check:**
`docker compose exec openchamber sh -c 'command -v wget curl node'`; the log
(`docker inspect --format '{{json .State.Health.Log}}'`) shows `ExitCode: 1` with no output. Probe with
the runtime that is there (`node -e` with an HTTP GET), not with the one you expect.

### A backup of the database is missing the last writes

SQLite in WAL mode keeps recent writes in `-wal`/`-shm`. **Check:** copy all three, or use
`sqlite3 file.db ".backup copy.db"` — a lone `.db` is a database from the past.

### The MCP answers from another machine on the LAN

It was published on `0.0.0.0`. **Check:** `curl` to the port from a second machine; if it answers,
the binding is wrong, not the auth.

### The sidecar runs, logs, and the port refuses connections

It bound `127.0.0.1` **inside the container**, and Docker forwards a published port to the container
interface, not to its loopback. **Check:** `docker compose logs` shows the service started, and
`curl` from the host gets nothing. Listen on `0.0.0.0` in the container; the LAN boundary is the
compose mapping `127.0.0.1:3210:3210`, and that is the line to audit.

### The dashboard shows "running" after a cancel

A poll cache showing data without its age. **Check:** the `updated_at` the panel displays — if it is
older than the poll interval, the panel is lying, not the session.

## Profiles and delegation (stage 4)

### A new session runs on a model nobody chose

The wrapper reused the previous selection. **Check:** the session record's model; the first session of
each profile must pass `model` explicitly.

### Two agents overwrite each other's files

One worktree, two profiles. **Check:** the worktree path in each session — it must be unique per
session.

### The fourth assignment never starts and never says why

The budget is enforced by ignoring the request instead of queueing it. **Check:** the `assignments`
table — a row in `queued` is visible; no row is a silent drop.

### An agent "cannot" do something its prompt allows

The tool map in the frontmatter, or the MCP allowlist behind it, says no. **Check:** `list_agents`
reports the map; the refusal text names the tool.

## Plan and evidence (stage 5)

### The plan looks rigorous and the number is wrong for this board

The citation's conditions were dropped (bare module vs development board). **Check:** does the issue
name the circuit, the interval and the instrument? If not, it is a claim to measure, not to build on.

### The same Epic appears twice

The planner created instead of looked up. **Check:** the project key in the issue body; a re-run must
find it.

## Workers and artifacts (stage 6)

### The enclosure is 2 mm off, and both models are "correct"

Different datums. **Check:** the `datum` field and the STEP origin — the contract requires
outline-lower-left for both.

### The CAD worker built against an old board

The envelope's `source_hash` is not the board's. **Check:** compare `source_hash` in the envelope with
the current board; the worker should refuse, and if it did not, that is the bug.

### The STEP is subtly different after a rebuild

`kicad-cli` changed version between exports. **Check:** the `tool` field in both manifests.

### The binary "is reproducible" but the hashes differ

It was built from a dirty worktree. **Check:** the commit in the manifest vs `git status` on the build
checkout.

### A job references `latest`

The artifact is not immutable and the review does not apply. **Check:** every job row must carry
`sha256:…`; a path or a tag is a defect.

## Windows worker and devices (stage 7)

### The file is on the printer but nothing printed

A successful copy is not a print. **Check:** the printer's own job record, not the transfer log.

### The board is half-flashed and enumerates as nothing

The connection dropped mid-write. **Check:** re-flash the same binary hash; the job should have been
`unknown`, not `failed`.

### "Device not found" forever

The Windows session is locked or nobody is logged in; a GUI app and a USB device belong to a session.
**Check:** `quser`, and whether the worker runs in the interactive session.

### The wrong material or colour

The AMS slot mapping. **Check:** the job's slot mapping against the spool actually loaded.

### The worker flashed the wrong board

A shifted COM port. **Check:** the port recorded in the job evidence — a different port than last time
is a fact to reconcile, not a retry.
