# Stage 7 — The Windows worker, devices, and the pilot

Goal: the part that touches atoms — a 3D print and a firmware flash — driven from the queue, released
by the operator, and **never repeated because a connection dropped**.

> **Status.** Implementation plan with its acceptance fixture. It is the only stage that requires a
> human in front of the machine, and the only one where a bug is measured in wasted filament or a
> bricked board.

## 7.1 The one thing WSL cannot do

Stage 1 made the container runtime **headless**: Docker Engine in WSL2 survives logout and reboot, and
that is what you want for a server. The device worker is the opposite:

- **Bambu Studio is a GUI application.** It wants a desktop session, a signed-in user, and its own
  profile with the printer, plate and filament presets.
- **USB devices** (a board in bootloader mode, a serial adapter) are claimed by whichever Windows
  session owns them; a service running as `SYSTEM` does not see the same COM port a user does.

So the worker runs **in the interactive session of the operator's account**, and the honest
consequence is: *if nobody is logged in, physical jobs wait.* That is a feature. A printer that starts
a job nobody is watching is how a failed print becomes a fire risk and a wasted spool.

## 7.2 The queue is the interface

The agent does not "print" or "flash". It **enqueues a job** that references an immutable artifact:

```sql
CREATE TABLE jobs (
  id            TEXT PRIMARY KEY,
  kind          TEXT NOT NULL,          -- print | flash | deploy
  artifact      TEXT NOT NULL,          -- sha256:… , never a path, never "latest"
  target        TEXT NOT NULL,          -- printer preset, board id, Pi host
  requested_by  TEXT NOT NULL,          -- profile id
  state         TEXT NOT NULL,          -- queued | released | running | done | failed | unknown
  released_by   TEXT,                   -- the operator, by name
  released_at   TEXT,
  started_at    TEXT,
  finished_at   TEXT,
  evidence      TEXT                    -- log path / photo / serial capture, by hash
);
```

States are few on purpose. `unknown` is the important one: it is what a job becomes when the worker
lost contact **after** it may have started. Treating `unknown` as `failed` is how a print runs twice.

## 7.3 Operator release

A `queued` job is visible in the dashboard and does nothing. Releasing it is a deliberate act by the
operator — a click that records `released_by` and `released_at` — and it is the last chance to look at
the plate, the filament and the file name.

Automatic release is a switch that this design does not provide. The proposal says "begin with
operator release in Bambu Studio"; until the slicer and the printer have a track record on a fixture,
that is also where it ends.

## 7.4 Print jobs

The worker resolves a job to **all** of these, and refuses if any is missing:

| Input | Why it cannot be defaulted |
|---|---|
| reviewed model (`sha256`) | the print must be the model that was reviewed |
| machine preset (P2S) | nozzle, plate and firmware change the result |
| plate and filament | a different spool is a different part |
| AMS slot mapping | the wrong slot prints the wrong colour or the wrong material |
| slicer profile + Studio build | recorded with the artifact, because slicing is not stable across versions |

Start with a **fit coupon** for any uncertain dimension (the CAD worker produces it), then the full
part. Compare CLI and GUI slicing on that fixture before enabling any automatic slice preparation: the
CLI is convenient and the GUI is the reference, and they do not always agree.

Evidence is a photo of the first layer and the finished part, plus the printer's own job record —
named by hash, not "looks fine".

## 7.5 Flash and deploy jobs

- **Boards (ESP32, Arduino, Pico):** the binary hash and the fully qualified board name are the job.
  If the board does not answer on the expected port, the worker **fails the job**; it does not try
  another port "just in case", because flashing the wrong board is unrecoverable in a way a retry is
  not.
- **Raspberry Pi:** build on Linux, deploy over SSH with the same commit hash, then capture a **boot
  message containing the build id**. A successful `scp` is not a deployment.
- The worker reports the port it used and the boot log hash; a board that enumerated on a different
  COM port than last time is a fact to record, not an error to hide.

## 7.6 Bytes never repeat a physical action

The rule, stated once: **a lost connection after a print or a flash may have started is reconciled
against the device before the job is reissued.**

Concretely, when a job is `running` and the worker restarts:

1. The job becomes `unknown`, not `failed`.
2. The worker asks the device: is there a job with this artifact hash on the printer? does the board
   report the build id of this binary?
3. If yes → the job is `done`, without repeating it.
4. If no → the job returns to `released` with a note, and the operator decides.

That is the whole reason the queue exists. An agent that calls `print()` in a loop cannot implement
step 2, because it has no memory of what it already did.

## 7.7 Failures that do not announce themselves

- **The file was copied but not printed.** A successful `scp` to the printer's storage looks like
  success in every log except the printer's.
- **The flash started and the cable moved.** The board is half-written and enumerates as nothing; only
  a re-flash with the same hash fixes it, and only if you know it was that job.
- **A locked Windows session.** The GUI app and the USB device are not there, and a service-style
  worker reports "device not found" forever.
- **Bambu Studio auto-updated.** The profile is gone or changed; the slicer build in the manifest no
  longer matches the one that produced the file.
- **The wrong AMS slot.** It prints, it looks plausible, and the part is the wrong material.
- **A COM port that shifted.** The worker flashes the board that happens to be there now.

## Exit check

1. A queued **print** job, released by the operator, produces the part from the reviewed model; the
   evidence names the photo hash and the printer's job record.
2. A queued **flash** job flashes the board, and the captured boot log contains the build id of the
   binary hash in the job.
3. **Restart the worker mid-print** (or mid-flash): the job comes back as `unknown`, is reconciled
   against the device, and **does not run twice**.
4. A job whose artifact hash is not in the store is refused before anything moves.
5. With nobody logged on, a released job **waits** and says so in the dashboard; it does not fail
   silently and it does not start unattended.

Step 3 is the acceptance criterion of the whole workstation: a restart mid-job does not repeat a
physical action. Everything before it can be re-run; that one cannot.
