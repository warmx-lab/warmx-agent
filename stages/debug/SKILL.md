---
name: debug
description: "Use when a run will not start, terminates, stalls, diverges or gives a wrong result: collect the evidence with triage.sh, decide whether the fault is case-level or code-level, then route or localize it. Not for whether a run is complete and intact (use check-run); a code repair lands through develop; a nominal but costly run is perf."
---

# debug: locate the fault of a run before changing anything

Diagnosis is read-only. It decides where the fault lives before anything changes:
**case-level** (deck, mesh, launch or environment: fixed in the stage that owns the input,
re-entered through its gate) or **code-level** (a defect in `src/`: repaired as a change to
the repository through [develop](../develop/SKILL.md)). The symptom rows (evidence, cause,
action, code entry point) are in [reference/symptom-catalog.md](reference/symptom-catalog.md).
Elsewhere: interpreting valid output is [postprocess](../postprocess/SKILL.md); scheduler or
allocation trouble is [launch-hpc.md](../run/reference/launch-hpc.md); a missing `mpirun`
or compiler is [build](../build/SKILL.md).

## Step 1 — Gather the evidence

```bash
bash skill/stages/debug/scripts/triage.sh <run_dir> [-t <worker_base>/done/<name>.log]
```

It never writes to the run directory and prints, in order: RUN STATE (inventory; the run
state by the rule of [check-run](../check-run/SKILL.md), fatal line first), PROGRESS,
STABILITY (monotonic growth of the maxima), LOG SCAN, EFFECTIVE PARAMS (`params.out`
against `warmx.inp`, with the `DECK NOT READ?` flag), DECOMPOSITION (`launch_check.py`),
NODE/PLACEMENT (host load, PBS placement), INVARIANTS (`check_dims.py`; `check_outputs.py`
once complete), CHECKPOINT FRAMES, IONO/AMR, WORKER TASK (with `-t`, the
[two-signal verdict](../run/reference/worker-queue.md#reading-results--the-two-signal-rule)
of a worker result) and a suggested CLASSIFICATION. Read it before forming a hypothesis.

## Step 2 — Classify: case-level or code-level

| Class | Symptom (triage signal) | First reading: case-level | Code-level when |
|---|---|---|---|
| 1 | Will not start: zero `history.out` records | gate refusal, missing `grid.dat` or `warmx.inp`, dims mismatch, MPI environment (RUN STATE, INVARIANTS) | rarely |
| 2 | Terminates at or near step 1 | deck values (`T<0`, `N²<0`, unpaired BC faces), a diffusion-stiffness stop | the verified example also terminates on the same build |
| 3 | Diverges mid-run (STABILITY GROWING) | a step too large for the stepping class (the [step rule](../check-run/SKILL.md#step-rule)), stretching, sponge, boundaries, shear | the verified example also diverges at its defaults |
| 3s | Stopped after step 0 by a located line, or stopped without one (no completion or fatal line, the run log older than 600 s) | a forest's patch cap, terrain-fade guard or top-row guard: a deck condition; no line: a wall-clock limit or a stop by hand, restart from the newest committed frame; an empty log: the output went elsewhere, name it with `--log` | an `AMR BUG` or forest-engine invariant line |
| 4 | Completes, but the check-run verdict fails or the result is implausible | cadence, frame count, dims | wrong physics on a run-verified case |
| 5 | Slow or imbalanced | an uneven z slab (`launch_check.py` exit 4), an environmental fault (NODE/PLACEMENT) | per-step cost far above the run's own baseline at the same deck and ranks, attributed with `i_prof 1` first (`prof.out` on both drivers; a forest's rows per [measurement.md §5](../perf/reference/measurement.md#5--reading-the-profile), beside `amr_track.out`); cost nominal for the deck is [perf](../perf/SKILL.md), not a defect |

**The discriminator.** Re-run the nearest run-verified example of the same class (the
Status column of [skill/examples/README.md](../../examples/README.md); for instance
`Packet2` for the neutral core, `IonoQuiet` for the ionosphere, `IonoAMR` for the patch
forest) on the same build. If it misbehaves too, the defect is in the code (Step 3b); if
only the case misbehaves, its inputs are at fault (Step 3a).

**Second signal: `params.out` against `warmx.inp`** (EFFECTIVE PARAMS). A row tagged
`RESOLVED` is a value the solver derived at run time (expected); an untagged override is a
silent default overwrite of an out-of-range or superseded value (case-level: fix the deck);
a legal keyword ignored or mis-parsed is code-level (start at `check_inputs.f`).

**Rule out the pitfalls that fake any class before concluding code-level** (rows:
[ops pitfalls](reference/symptom-catalog.md#cross-cutting--ops-pitfalls-that-fake-any-class)):

- **A stale binary.** Prove the recompile by the checklist of [build](../build/SKILL.md);
  a stale binary fakes a failed repair and voids the iteration.
- **A deck that was not read.** Only a program whose name begins with `warmx` takes a
  positional deck; every other program reads `./warmx.inp` unless given `-i <deck>`. A blank line ends the deck scan. Signature: `DEFAULT` on most deck keys in
  `params.out`, which triage flags as `DECK NOT READ?`.
- **An exit status 0 is not success.** Read the status together with the fatal-token
  sweep (the two-signal rule).

## Step 3a — Case-level: fix in the owning stage

Fix the input in its stage, then re-enter that stage's gate. A
[restart](../run/reference/restart.md) from the newest committed frame with the adjusted
settings is often cheaper than a new run.

| Symptom | Likely cause | Fix in |
|---|---|---|
| Maxima grow monotonically | a step too large for the stepping class ([step rule](../check-run/SKILL.md#step-rule)): `cfl0` on the explicit core, `dt_acc` on the IMEX core | [run](../run/SKILL.md), [case-setup](../case-setup/SKILL.md) |
| Late-time divergence; the cleanse's detector stays saturated | a marginal step or under-resolution | [case-setup](../case-setup/SKILL.md), [grid](../grid/SKILL.md) |
| Divergence near edges; 2Δ noise where the spacing jumps | stretching steeper than the 2 % rule (`*_points.out`) | [grid](../grid/SKILL.md) |
| Divergence or reflection at a boundary; a packet not absorbed | boundary conditions or sponge (`i_sponge`) | [case-setup](../case-setup/SKILL.md) |
| Too few or wrong frames; unexpected `params.out` | `n_skip_*`, `n_steps`, dims | [case-setup](../case-setup/SKILL.md) |
| A diffusion-solver line: the RKC split `NOTE`, an RKC stop, the Krylov demotion `WARNING` or its return `NOTE` | stiffness at this `dt`, or a defective field behind an RKC stop | the [class 2 rows](reference/symptom-catalog.md#class-2--nan--terminates-at-step-1) state each line's reading and remedies; [case-setup](../case-setup/SKILL.md) |
| Load imbalance, poor parallel efficiency (silent) | `-np` not a divisor of `Nz` on the unzoned slab | [run](../run/SKILL.md) (`launch_check.py`) |
| Departure from the expected phenomenon of the case's README | resolution, step, boundaries | [grid](../grid/SKILL.md), [case-setup](../case-setup/SKILL.md) |
| An effective parameter differs from the deck | a default overrode it | Step 2, second signal |

Parameter names: [warmx-inp-parameters.md](../../warmx/reference/warmx-inp-parameters.md);
cross-file invariants (dims, ranks, the background.neutral format):
[file-flow-and-invariants.md §3](../../warmx/reference/file-flow-and-invariants.md#3-invariants-must-hold).

## Step 3b — Code-level root-cause protocol

Only when the discriminator points at the code.

1. **Minimal reproduction.** Shrink to the smallest deck, mesh and step count that still
   shows the defect, ideally the verified example at its defaults. On an `i_pencil_ion 1`
   chain, state `w_pencil_ion` before reproducing from a checkpoint, at the value the
   failed leg's `reproducing keys:` echo line prints: with the key absent the leg resolves
   its band weight from the header's calibration record and may adopt another pencil
   layout, which moves the bits at roundoff level unless the deterministic-summation keys
   are armed (issue #332).
2. **Locate the defect in `src/`** at a routine, from the evidence: input refusals in
   `check_inputs.f`; IMEX and RKC steps in `imex_*.f`; output gaps in
   `output_registry.f` and `slice_output.f`; wind ingest in `read_background_wind.f`; the
   catalog names the entry point of each symptom.
3. **Root cause, not a patch.** The repair holds for any case and restores a stated
   invariant; a repair that references this case's values is a patch.
4. **Approval, then develop.** A code repair leaves the case's scope: present the defect,
   its root cause, the proposed repair and its reach, and wait for the user's approval
   before editing `src/`. A repair the owner requested on its issue (the develop route) has
   that approval. The repair then follows [develop](../develop/SKILL.md) at the solver tier.
5. **Verify** by the loop of Step 3c.
6. **Document.** The commit message states what, why and the root cause; a confirmed trap
   is written where the next agent reads it (AGENTS.md, *Skill curation*); where
   user-facing behaviour changed, `doc/` is updated through the doc map of
   [develop](../develop/SKILL.md).

## Step 3c — Fix-verification loop (build on login, run on compute)

1. **Build** on the login node from `src/` ([build](../build/SKILL.md)) and prove the
   recompile by its checklist.
2. **Run on a compute node** (AGENTS.md, *Compute and workspace safety*): a worker-queue
   task for bounded reproductions and arms ([worker-queue.md](../run/reference/worker-queue.md),
   whose scope rule admits diagnosis on existing decks), a batch job for a full-size run
   ([launch-hpc.md](../run/reference/launch-hpc.md)); a new science case enters through the
   gated launch of [run](../run/SKILL.md).
3. **Read the result by the two-signal rule**: the exit status together with the
   fatal-token sweep (an older milestone binary exits 0 after a fatal error). A script
   sources `skill/warmx/scripts/fatal_tokens.sh` and calls `warmx_fatal_lines`, never a
   pasted literal. Then confirm in `params.out` that the changed keywords took effect.
4. **Compare against the milestone.** Run the same short deck and ranks under the
   milestone `src/warmx.<sha>` and the new binary, `cmp` the `vel.*` payloads and compare
   `history.out` byte for byte (`run_arm()` and `cmp_dirs()` in
   [gate_common.sh](../validate/scripts/gate_common.sh)). A default-off repair reads
   byte-identical; an intended change shows and justifies its difference, named as
   [validate](../validate/SKILL.md#a-change-that-moves-results) states. The example re-run of Step 2 answers *is the
   code at fault*; the milestone comparison answers *did the repair move anything it
   should not*.
5. **Attribute a verify-program FAIL at the milestone.** When `ipot_verify`, `iono_verify`
   or `krylov_verify` reports FAIL and no snapshot of that program sits beside the
   milestone, build it at the milestone commit in a throwaway worktree in the campaign rig
   (`git worktree add <rig>/wx-<sha> <sha>`; `./configure ; make <verify_program>` in its
   `src/`; `git worktree remove` afterwards) and run both programs with `-i` on the same
   deck. Diff the arm-level rows (iteration counts, residuals, per-combination verdicts),
   not the verdict line: identical rows prove the failure predates the change, a changed
   row localizes it. A failure present at the milestone on this deck is deck-dependent, not
   a regression, even where the milestone's record states the battery passed (that record
   read another deck).

## Step 3d — Localizing a divergence or a conservation departure

**A straight run and its restart differ.** Each rung is one worker cycle; escalate in
order. Standing premise: the halo and interface exchange family writes ghost planes only,
so an interior plane that changes across a halo or interface exchange call is a defect
(the column transposes, which own interior planes, are excluded; issue #179).

1. **Header-row triage.** `diff` the two legs' `header.<ext>` at the first differing frame
   and read which dynamic rows moved (the restart-bookkeeping rows aside): filter-family
   rows moving while `time` and `dt` hold implicate the state upstream of the filter; a
   `dt` row implicates the step-size path.
2. **Per-step dumps.** Rerun the pair at `n_skip_v 1` and find the first differing `nt`
   and payload family (volume writes are trajectory-inert unless a write-cadence-keyed
   flush is on: check the deck for `i_pcg_warm` and the ion checkpoint flush first).
3. **Staged in-step probe.** A temporary `zz_`-prefixed dump routine (per-rank stream
   writes of `u`, `p`, `T`, `rho_inv`, `r_new`) called at tagged points of the first
   differing step (entry, RHS, post-sources, post-stage-update, post-BC per stage,
   post-filter), built in through `make depend` and compared with `cmp` per tag and rank:
   the first differing tag names the seed site. Remove the probe and rerun `make depend`
   before the real edit.
4. **Scratch-consumption canary.** When the divergence survives the probe with the entry
   state byte-identical, zero the candidate scratch families at the first post-restart
   step's entry on both legs from a temporary `zz_` hook (`r_flat`; the `kry_*`/`g_d`
   family). A pair that goes byte-exact proves a scratch read and bisects to the family; a
   canaried straight leg that stays byte-identical to its uncanaried run proves the step
   reads none of that scratch.

Compare restart pairs on the frame pair (`vel.<ext>`, and `header.<ext>` less the
restart-bookkeeping rows), never on the ion cumulative ledgers, which are not bitwise
across a restart by construction. A one-way ion deck with a quiescent neutral state masks a
defect that acts on the neutral deviations (the corrections are exactly zero there):
certify a restart pair on a deck whose neutral state moves, even when the one-way twin is
byte-exact.

**A conservation row departs.** Before attributing the departure to a regime or a class
limitation, partition it: first the volume sum of each piece of the update against the
step's change of the integral (which piece carries it), then the face partition of that
piece (which faces carry it). A departure that scales with elapsed time is a flux defect
accumulating, not a regime.

## Gate

Diagnosis (Steps 1 and 2, the analysis of Step 3a) is read-only and needs no approval. A
fix re-enters the gate of the stage that owns it: a deck, mesh or launch change that
stage's gate ([stage-gate.md](../../warmx/reference/stage-gate.md)), a `src/` repair the
approval of Step 3b and then develop. Never edit `src/` before that approval.
