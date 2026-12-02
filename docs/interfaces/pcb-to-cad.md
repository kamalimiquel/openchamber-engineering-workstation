# Interface — PCB → CAD (board envelope for the enclosure)

The `pcb` agent designs the board; the `cad` agent designs the box around it. The box is only correct
if it is built from **the board that exists**, not from numbers somebody copied into a chat.

This contract is what makes that automatic: the KiCad worker emits a **board envelope** — geometry plus
a machine-readable description — and the CAD worker refuses to build against anything else.

> **Status.** Design contract, not yet implemented. It is referenced by stage 6 (engineering workers)
> and by the exit check of stage 5.

## 1. Two artifacts, one revision

The KiCad worker produces, for every board revision it exports:

| Artifact | Produced by | Used for |
|---|---|---|
| `board.step` | `kicad-cli pcb export step` | the real geometry: outline, holes, connector bodies |
| `board-envelope.json` | a small `pcbnew` script over the same `.kicad_pcb` | the parameters a CAD model needs: dimensions, holes, heights, keep-outs |

Both carry the same `board_revision` and the same `source_hash` (the hash of the `.kicad_pcb` and the
KiCad version string). The CAD worker checks that the STEP's bounding box agrees with the JSON and
that the hashes match **before** it starts a model. A mismatch is a refusal, not a warning.

## 2. The envelope schema

Millimetres, right-handed, **datum = the board outline's lower-left corner**, Z up from the board's
bottom face. The datum is stated in the file because a STEP with a different origin is the most
common way two correct models end up 40 mm apart.

```json
{
  "schema": "board-envelope/1",
  "board_revision": "rev-C",
  "source_hash": "sha256:…",
  "kicad_version": "10.0.x",
  "units": "mm",
  "datum": "outline-lower-left",
  "outline": { "width": 62.0, "height": 41.0, "thickness": 1.6, "layers": 4 },
  "bounding_box": { "min": [0, 0, 0], "max": [62.0, 41.0, 18.4] },
  "max_component_height": 18.4,
  "mounting_holes": [
    { "ref": "H1", "x": 3.5, "y": 3.5, "diameter": 3.2, "plated": false },
    { "ref": "H2", "x": 58.5, "y": 3.5, "diameter": 3.2, "plated": false }
  ],
  "connectors": [
    { "ref": "J1", "type": "USB-C", "edge": "south", "x": 28.0, "y": 0.0,
      "envelope": [9.0, 7.5, 3.2], "cable_exit": "south" }
  ],
  "keep_outs": [
    { "ref": "ANT1", "x": 50.0, "y": 30.0, "w": 12.0, "h": 10.0, "reason": "antenna clearance" }
  ]
}
```

Rules the CAD worker derives from it, instead of being told each time:

- **Outline** → the cavity: outline + a stated clearance (default 0.4 mm per side) and a wall
  thickness (default 2.0 mm), both parameters of the CAD model, not of the board.
- **Mounting holes** → bosses at the same coordinates, with the hole diameter and a screw-head
  counterbore; the boss height is `max_component_height` + the standoff the design chooses.
- **Connectors** → openings on the stated edge, sized from `envelope`, with `cable_exit` deciding
  which side gets the slot.
- **Keep-outs** → no material above the board in that rectangle (antenna, tall parts, a flex exit).
- **Max height** → the lid's internal height; a lid that clips a capacitor is a failed print, not a
  cosmetic defect.

## 3. What the CAD worker must refuse

1. **A missing envelope.** No `board-envelope.json` for that revision → no model. Guessing dimensions
   is how the first enclosure gets printed twice.
2. **STEP and JSON that disagree.** Bounding box mismatch > 0.1 mm, or different `source_hash`.
3. **A stale revision.** `board_revision` older than the board the session is working on (the
   `architect` owns the current revision; the CAD worker asks it, it does not infer).
4. **A missing datum.** No `datum` field → refuse; assume nothing about origins.

The refusal is data: it names which check failed and the two values, so the operator can see whether
the board or the export is wrong.

## 4. How the KiCad worker produces it

```bash
kicad-cli pcb export step --subst-models --output board.step board.kicad_pcb
python3 pcb-envelope.py board.kicad_pcb > board-envelope.json   # pcbnew API, same revision
sha256sum board.kicad_pcb board.step board-envelope.json
```

`pcb-envelope.py` reads the same file the STEP was exported from, with `pcbnew` from the pinned KiCad
release, and writes the schema above. It does not re-implement geometry: it asks the board.

The artifacts go to the artifact store (stage 6) addressed by hash, with `board_revision` in the
record — never as `board-latest.step`.

## 5. Exit check

1. Export a board → `board.step` and `board-envelope.json` with the same `source_hash`.
2. Build the enclosure from the envelope: mounting bosses land on the holes within **0.1 mm**, and the
   connector openings line up with the STEP bodies.
3. **Change one board dimension** (move a hole 2 mm) and re-export. The CAD build against the old
   envelope must **refuse** with the two coordinates named.
4. Print a fit coupon of the boss pattern before the full box; record its measured fit.

Step 3 is the whole point: a box is only as good as the board revision it was measured against, and
the interface is what keeps that true without anybody remembering it.
