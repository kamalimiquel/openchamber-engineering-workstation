# Stage 6 — Engineering workers

Goal: give the agents **engineering tools they cannot misuse** — a KiCad, a CAD kernel, a firmware
toolchain — each independently pinned, each reached through a narrow MCP surface, and each producing
artifacts addressed by hash.

> **Status.** Implementation plan with its acceptance fixture. The workers are services you build or
> wrap; the tools they drive are upstream, and their versions are part of the artifact record.

## 6.1 A worker is not a shell

The agents do not get a container with `kicad-cli` on the PATH and a shell to drive it. That is the
same thing as giving them root on the design: an arbitrary command line can rewrite any file the
mount allows and leave no record of what it ran.

A worker is a **service with a small, named surface**:

| Worker | Exposes | Refuses |
|---|---|---|
| `kicad` | export STEP/Gerbers/drills/BOM, run ERC/DRC, read the board envelope | editing a schematic (until qualified), arbitrary `kicad-cli` flags |
| `cad` | build/parametrise a model, export STEP/3MF, render a preview | reading another session's model state |
| `firmware` | build a target image, list board/toolchain versions, hash the binary | flashing a device (it *requests* it, stage 7 performs it) |

Every tool takes **structured arguments**, validates them worker-side, and returns a result that names
the artifact hash. A refusal says which check failed and with what values — the same rule as the
robot endpoint.

## 6.2 Artifacts are content-addressed, never "latest"

The store is a directory of blobs named by SHA-256 plus one manifest per artifact:

```json
{
  "sha256": "…",
  "name": "board.step",
  "producer": "kicad",
  "board_revision": "rev-C",
  "tool": "kicad-cli 10.0.x",
  "source_hash": "sha256:…",
  "created_at": "2026-12-02T18:40:00Z",
  "session": "s-7f3a"
}
```

Three consequences, all deliberate:

- A job references `sha256:…`, never `board-latest.step`; "latest" is a different file tomorrow.
- Two sessions cannot silently share a mutable file; they share a hash or nothing.
- Deleting a blob that a closed issue references is detectable, because the manifest still names it.

## 6.3 The KiCad worker, in practice

It drives the pinned KiCad release in two ways and no others:

```bash
kicad-cli pcb export step --subst-models --output board.step board.kicad_pcb
kicad-cli pcb drc --output drc.rpt --severity-all board.kicad_pcb
python3 pcb-envelope.py board.kicad_pcb > board-envelope.json   # pcbnew API
```

`pcb-envelope.py` is the producer side of the [PCB → CAD contract](interfaces/pcb-to-cad.md): it reads
the same file the STEP was exported from and writes the envelope the `cad` worker validates. The three
outputs are stored together, from one `source_hash`.

What it deliberately does **not** claim: schematic authoring through an API. Until that is qualified
against the pinned release, a reviewed schematic is an input and the manual step is recorded in the
artifact manifest — a documented gap beats a silent one.

## 6.4 The CAD worker

- **SolidCraft headless** (`solidcraft-cli mcp --headless`) for parametric models, one model state per
  session; two CAD sessions must not mix parts.
- **Blender** in background mode for mesh analysis and renders.
- **The first action of any enclosure job is the envelope check**: STEP bounding box vs JSON outline
  (0.1 mm), matching `source_hash`, current `board_revision`. Failure is a refusal with both values.
- Parameters that belong to the *box* (wall, clearance, lid height over `max_component_height`,
  bosses) are arguments of the model, never edits to the board's numbers.

The result is a native model, a STEP assembly, a 3MF and a slice report tied to the preset and the
artifact hash. For uncertain dimensions, the worker produces a **fit coupon** before the full part —
cheap to print, and it answers the only question that matters: does it fit.

## 6.5 The firmware worker

- Pinned toolchains per target: ESP-IDF, Arduino CLI with fully qualified board names, Pico SDK/CMake.
- It builds from a **clean checkout of a named revision**, not from whatever is in the worktree, and
  records the commit, the toolchain versions and the binary hash together.
- It returns a binary; it does **not** flash. A flash is a physical action, released by the operator
  through the queue (stage 7).
- Host-only results and device observations are labelled differently, always: a unit test that passed
  on Linux says nothing about the board.

## 6.6 Physical actions go through the queue

Anything that moves atoms — a print, a flash, a deploy to a Pi — is a **job row** with an immutable
artifact reference, not a tool call that runs immediately:

- the job names `sha256:…`, the profile that requested it, and the device;
- the operator releases it (stage 7);
- the outcome is recorded with its evidence, which is a measurement or a log, not "completed".

That indirection is what makes "a restart mid-job does not repeat a physical action" possible at all:
the job's state survives the agent, and the device is reconciled before anything is reissued.

## 6.7 Failures that do not announce themselves

- **Tool version drift.** A `kicad-cli` upgraded between the board and the enclosure produces a STEP
  that is subtly different; the version is in the manifest for exactly that reason.
- **A hand-edited envelope.** If anyone can edit `board-envelope.json`, the contract is decorative.
  It is generated, hashed, and never committed by hand.
- **A shared Blender/SolidCraft state.** Two sessions, one model store: parts leak between them and
  each looks fine on its own.
- **A build from a dirty tree.** The binary exists, so it looks reproducible; the commit says
  otherwise.
- **"Latest" in a device job.** The print that runs is not the model that was reviewed, and nobody
  notices until the part is in hand.
- **A DRC with exceptions nobody justified.** The report passes because the exceptions were added to
  make it pass. Exceptions carry a reason in the manifest or the check fails.

## Exit check

1. From one `source_hash`: a KiCad report, `board.step`, `board-envelope.json`, an enclosure STEP built
   from that envelope, and a firmware binary — all with manifests naming their tool versions.
2. The enclosure's bosses land on the mounting holes within **0.1 mm** and its openings line up with
   the STEP connector bodies.
3. Move a mounting hole 2 mm, re-export, and rebuild: the CAD worker **refuses** the stale envelope and
   names both coordinates (the [contract](interfaces/pcb-to-cad.md) exit check).
4. The firmware binary is rebuilt from a clean checkout of the recorded commit and the hash matches.
5. No artifact in the store is referenced as "latest"; every job and issue points at a hash.

Step 3 is the one that keeps the box and the board in step; the rest keeps the record honest.
