# Stage 5 — From research to a plan you can fail

Goal: turn reading into an executable plan in which **every acceptance criterion points at a source or
at a local measurement**, and every issue can be closed only against evidence.

> **Status.** Implementation plan with its acceptance fixture. The GitHub hierarchy and labels are the
> ones the proposal fixes; the tests are work to be written per project.

## 5.1 The output is not a summary

A research brief that says "approach A is better" is an opinion with citations attached. The output of
this stage is different: a set of issues, each with an owner, a dependency, an interface revision and a
criterion that can be **run and fail**.

The chain is short and every link is a record:

```
requirement ──► issue ──► test ──► evidence
   (why)        (who)     (how)    (measured, where)
```

If a link is missing, the work is not planned — it is described.

## 5.2 What a source claim may be used for

A source is evidence of **what was measured, under which conditions**, not of what will happen in this
project. The conditions travel with the number:

> A paper reports 12 µA sleep current for a bare module. The project uses a development board with a
> regulator, a USB bridge and an LED. The number is not wrong; it belongs to different circuitry.

So a claim in a brief carries: what was measured, on which circuit, over which interval, with which
instruments, and the version/errata of the part. When the conditions do not match, the claim buys one
thing only: a **discriminating experiment** to run locally, with an owner and a measurement.

That is the useful output of `discovery`: not "the paper says X", but "X was measured on Y; our Z is
different, so General 1 measures one complete wake–sample–transmit–sleep cycle on our board and
reports energy per cycle and remaining uncertainty".

## 5.3 The plan's fields

Every issue that comes out of this stage carries, in its body:

| Field | Why |
|---|---|
| Requirement | the sentence this issue exists to satisfy |
| Source or measurement | the citation, or the local measurement that replaces it |
| Interface revision | what other work depends on; a change re-opens dependents |
| Acceptance criterion | a number with a tolerance, not an adjective |
| Test ID | `TEST-USB-01`, distinct from the `TC` numbering |
| Evidence location | where the measurement/log/artifact hash will live |
| Open limitations | what this issue deliberately does not cover |

"Works well" is not an acceptance criterion; "the binary uses bus address 0x3C and pins SDA=21/SCL=22
fitted on rev-C, verified by a boot log containing build id" is.

## 5.4 The GitHub shape

Native hierarchy, not labels pretending to be parents:

```
Epic  ──►  Technical Component  ──►  Issue
```

- Labels `epic`, `technical-component`, `issue` mirror the level; the **parent/sub-issue** relation is
  GitHub's, so a re-run of the planning can find and reuse an item instead of duplicating it.
- The `architect` holds the issue writer; the dashboard reads with a **read-only** token.
- Test IDs start with `TEST-` so they never collide with `TC-` (Technical Component) in a search or a
  cross-reference.

## 5.5 The test record

A test is a file, not a checkbox:

```yaml
id: TEST-USB-01
requirement: the firmware enumerates the USB bridge at 12 Mb/s
preconditions: board rev-C, cable from the qualified list, host with the pinned kernel
fixture: tools/usb-enum.sh, expected output captured in the artifact
procedure: flash build <hash>, boot, run usb-enum.sh, keep the log
expected: "5000M" or "12M" line for the device, within 5 s of boot
evidence: artifacts/<sha256>/usb-enum.log
limits: does not cover hot-plug after suspend
```

Expected **and observed** are separate fields, and the observed one points at an artifact hash. A test
that passed last week is not evidence about this build.

## 5.6 Three events that are not the same

- **Worktree merged** — the code exists on a branch.
- **Prompt delivered** — the agent received the assignment.
- **Requirement accepted** — the criterion was measured and the evidence exists.

Collapsing them is how a project reports progress while the board does not enumerate. The dashboard
shows them separately for exactly this reason, and only the third closes an issue.

## 5.7 Failures that do not announce themselves

- **A number without its conditions.** It looks rigorous and applies to different circuitry.
- **"Done" meaning merged.** The branch is merged, the requirement was never measured.
- **A test ID that collides with a TC.** Two records, one search result, endless confusion.
- **Acceptance by the author.** The agent that wrote the code marks its own criterion satisfied; the
  integration profile exists so that it does not.
- **A hierarchy rebuilt on every run.** Without looking up the existing Epic/TC first, the planner
  creates the same tree twice and the dashboard shows double progress.
- **A stale interface revision.** A dependent issue builds against revision 2 while the board is on 3;
  the acceptance criterion cannot be met and nobody knows why.

## Exit check

1. One requirement traces, in the issue body, to **a citation or a local measurement** — and the
   citation carries its conditions.
2. The same requirement traces forward to a test with expected, observed and an artifact location.
3. An Epic → Technical Component → Issue tree exists in a test repository, read correctly by the
   dashboard through its read-only token.
4. Running the planning twice with the same project key **reuses** the items instead of duplicating
   them.
5. An issue cannot be closed with "merged" as its only evidence: the closing comment names the test and
   the artifact hash.

Step 1 is the criterion this stage exists for: if the number cannot be traced, it is an opinion, and
the plan built on it will be measured against nothing.
