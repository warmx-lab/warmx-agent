---
name: check-run
description: "Use while a run is in progress, when it has stopped, and before its output is trusted: is it progressing, did it complete, are its files intact, is the result plausible (run_health.sh, check_outputs.py, the step rule). Not for certifying a solver change (use validate); not for finding the cause of a failure (use debug)."
---

# check-run: is the run progressing, complete, intact and plausible

Both tools are read-only and take the run directory. A run can return cleanly and
still be wrong, so the plausibility checklist follows the mechanical check.

## Commands

```bash
bash skill/stages/check-run/scripts/run_health.sh [-f] <run_dir>   # live status (-f: follow)
python3 skill/stages/check-run/scripts/check_outputs.py <run_dir>  # final check
python3 skill/stages/check-run/scripts/run_state.py state <run_dir>  # the run state alone
```

- **Run state**: one rule, in `scripts/run_state.py`, which every reader calls
  (`python3 skill/stages/check-run/scripts/run_state.py state <run_dir>` prints it). The
  run log is the run manifest's `outputs.stdout`, else `run.log`, else a chain's leg log
  of the highest K (`run.seg<K>.log`), else the newest scheduler segment log
  (`--log PATH` names another). A solver-fatal line in it means
  terminated, whatever else it holds; else the engine's completion line means complete
  (`Run time  =` on the slab and the zone engine, `AMR run complete.` on the patch
  engine, `i_amr 1`); else written within 600 s, in flight; older, stopped externally (a
  wall-clock limit, by hand), the words of an empty log pointing to `--log` instead (a
  debugger wrapper or a redirect leaves it empty); no log found, not read.
  `cpu_time.out` is an output of a completed slab or zone-engine run, never evidence of
  completion.
- **`check_outputs.py` exit status**: `0` complete with no hard-fail (advisories
  allowed), `1` hard-fail, `2` usage or IO, `3` incomplete (in flight, stopped or no
  run log; the outputs so far pass). Hard-fail set: a required statistics file
  missing or empty; NaN/Inf or a torn row in `history.out`; a solver-fatal token in
  the run log; an incomplete or inconsistent checkpoint frame; a product or station
  stream that disagrees with its ledger (fewer frame files than ledger rows; more is
  an advisory, the orphans of a continuation leg); a forest without
  `amr_track.out`; an ion run without its ion columns. Its docstring is the full
  list. Advisories (decomposition, step columns, maxima tail, filtering, a forest's
  regrid reading) never fail it.
- **`rc` alone is not a verdict**: an exit status 0 is read together with the
  completion line and the fatal-token sweep (the
  [two-signal rule](../run/reference/worker-queue.md#reading-results--the-two-signal-rule));
  `check_outputs.py` applies it, so read its `RESULT` line.
- **Never decide from a blanket `grep error|warn|nan run.log`**: the spec-gate banner
  of a gated launch carries those words (`run_health.sh` prints such lines as a display
  only). A script that needs the fatal set sources `skill/warmx/scripts/fatal_tokens.sh`
  and calls `warmx_fatal_lines`, never a pasted literal.

## Reading the output files

- Read `history.out` by column name off its `#` header row, never by position: the
  column set depends on the deck, and a leg that changes it opens a new segment with
  its own header (`skill/stages/postprocess/scripts/hist_table.py history.out --names`).
  An existing empty table is a run that has not reached its first record, not a
  failure; rows come every `n_skip_h` steps, so a quiet tail is not a stall.
- A frame is the pair `header.<ext>` + `vel.<ext>`; the header is written last and is
  the commit record, so a `vel.<ext>` without its header is an interrupted write and
  never a restart source. Match a digit-leading extension (an `nt_scale > 1` deck
  writes `vel.00012k`), never `[0-9]*$`. A section a payload reader refuses on its
  digest (the solver on restart, `vel2slice`) is a damaged file, not a solver defect.
  `python3 skill/stages/run/scripts/manifest.py inventory <run_dir>` lists every frame,
  product and history file with its payload-size verdict.
- On a two-way ion deck (`i_ionosphere 2`) a growing `resid` is a defect of the closure
  formula (one formula at one state, no check of the exchange between the fluids); on a
  one-way leg the closure columns are structural zeros. At `i_amr 0` the exchange audit's
  `xa_fold` above 1 (with `WARNING: iono_hist: the stage fold`) is a departure of the
  register's stage fold from its rounding bound: route it by the symptom catalog, never
  report it as a verdict before the cause is read; `xa_d*` over `xa_ap`/`xa_aE` is the
  scheme's inter-fluid difference, reported with a result, never a failure, and it cannot
  see the chemical exchange, J x B or a defect the two fluids' collision formula shares.
- On an ion deck of the slab or the zone engine the run-time instruments (`ipot_*`,
  `vis_*`, `lock_*`, `top_*`, `iref_*`; running.rst) say what the safeguards did per
  record; none stops the run. Report with the result each `WARNING: iono_hist:` that
  prints: `... ended on stagnation above the certified ceiling` (the potential of those
  steps is below its certified accuracy; the operator's floor lies above the ceiling),
  `the floor-onset lock cap bound at` (the onset band's force is not J x B there) and
  `the domain top does not lie in a resolved topside` (a top within one scale height of
  the F peak, or a continuation share of at least 1/2: raise the top). Each names the
  record's `nt` and time. A nonzero floor or bound count is the size
  of a repair, stated beside the claim it touches.
- Every file and column:
  [file-flow §2](../../warmx/reference/file-flow-and-invariants.md#2-key-files) and
  `doc/source/user/running.rst`.

## Step rule

`cfl_x/y/z` are acoustic-inclusive per-direction Courant numbers, `(|u|+c)·dt/Δ` (on the
terrain mesh `cfl_z` is the z faces' volume flux over the cell volume, the vertical speed counted
once since issue #920); `step_cfl_rate.f step_cfl_rate()` forms the step from them.

- **Both cores**: judged on the binding (finest-spacing) direction.
  At `i_cfl 1` the step holds the per-cell RSS of the three columns at or below the
  Runge-Kutta factor times `cfl0` (`sqrt(3)·cfl0` at `nrk_max 3`, `cfl0` at 1 and 2),
  so a column above 1 is nominal (Packet2 at `cfl0 0.9`: `cfl_x ≈ 1.13`,
  `cfl_z ≈ 1.07`, RSS `= sqrt(3)·0.90`). Lower `cfl0` only when the maxima grow or the
  cleanse's detector stays saturated. At `i_cfl 0` nothing holds the step: lower `dt0` when that
  RSS passes the bound an adaptive run at the deck's `cfl0` would hold, or when the
  maxima grow.
- **IMEX core** (`i_dycore 1`) in addition: the diffusion is left to the implicit
  solve, so `cfl_vis` is outside the rule and may read above 1 by design; `dt_acc`, the
  buoyancy cap and the two-way ion-drag cap only lower the step; the production READMEs
  under `skill/examples/NZ2D` state their classes' values. A step that falls after spin-up
  while `cfl_vis` keeps rising is a growing grid-scale mode until shown otherwise, never the
  price of the mesh (issue #886): compare both columns with an earlier run of the case and
  go to [debug](../debug/SKILL.md).

`check_outputs.py` words its step advisory by this rule, from `params.out`, else the
deck; where neither states the class it names none and says that the rule is not read.

## Divergence

Bounded or oscillating maxima are nominal; monotonic growth (above all `u_max`, `v_max`,
`w_max`, `p_max`) is a loss of stability: stop the run and triage it. On a forest the
same signal is `nblk_new` in `amr_track.out` growing without bound (both tools flag
growth above 10 % over the last fifth). Read the last records: a marginal run looks
nominal early and diverges near the end.

## Physical plausibility

Before the output is post-processed or published, after a clean mechanical check:

1. Late-time maxima bounded and physical (`check_outputs.py` prints the last record).
2. The expected phenomenon of the case, stated in its example's README, visible in the
   planes ([postprocess](../postprocess/SKILL.md)); for Packet2 a coherent packet rising
   from `packet_cent_z`, no 2Δ grid-scale noise; sponges absorbing without reflection only
   on a run continued past the shipped 5000 steps (the packet reaches the lid near step 13,400).
   Whether an open lateral face lets a wave leave is a quantitative gate of
   [validate](../validate/SKILL.md) (`reflect_gate`).
3. Diagnostics evolve smoothly; a closed, unforced case does not gain energy without
   bound.
4. The grid-scale filters as the run log's census states them (steps filtered, per-cell dose
   range, sweeps per step): more than one sweep on most steps marks a step long against the
   cells' own rates. `convert_filt -s 10` decodes `filt.dat` (version 4: `filt_v4.out`, the
   conservation books `filt_book.out`, `filt_chi_<d>.out`); a net over gross of Mx My Mz E M
   above round-off is a defect; a shared detector mean chi near 1 on every record, not only at
   the start, means under-resolution, a marginal step or a grid-scale forcing
   ([executables.md](../../warmx/reference/executables.md#convert_filt-options)). More than one
   sweep is expected on a sub-cycled forest; a count above 64
   stops the run. `check_outputs.py` states every filter record of the run (any version, a
   restart's kept `filt.dat.leg<nt>` included) through `postprocess/scripts/filt_record.py`.
5. A quiet control certifies only the modes it can excite: an exactly x- (or y-) uniform
   state computes every column identically, so `kx ≠ 0` modes are never generated, not
   even by roundoff. A control meant to certify stability is seeded (`flct_u` about
   1e-3, both noise keys stated over the band of interest) and judged by decay.

## Detached runs

A detached HPC chain is read from its manifest with
`bash skill/stages/run/scripts/hpc_reattach.sh <run_dir>/run.manifest.json` (read-only,
one poll); the chain machinery is the run stage's
([launch-hpc.md](../run/reference/launch-hpc.md)).

## Gate, failure, next

- After a launch: the post-launch checkpoint of
  [stage-gate.md](../../warmx/reference/stage-gate.md) §3 (a short run waits for the
  final check; a long or detached run presents a first-N-steps status read by the step
  and divergence rules above, then stops for keep monitoring or abort).
- Before post-processing: the `check_outputs.py` verdict plus the plausibility
  checklist are the RESULT (PASS, PARTIAL or FAIL) of the gate before
  [postprocess](../postprocess/SKILL.md).
- If a check fails: `bash skill/stages/debug/scripts/triage.sh <run_dir>`, then the
  owning stage ([debug](../debug/SKILL.md)); a restart from the newest committed frame
  is described in [restart.md](../run/reference/restart.md).
- A PASS on a new case is a candidate for the [example library](../../examples/README.md).

## Changing the tools

Tests: `tests/` (pytest, fixtures under `tmp_path`; `test_run_health.py` carries
`run_health.sh --selftest`), run where AGENTS.md sends test suites. The run state has
one home, `scripts/run_state.py` (standard library, Python 3.6: compute nodes run the OS
interpreter); every reader calls it and words its result, and `tests/test_run_state.py`
holds every reader to it on the planted corpus of `tests/conftest.py`
(`RUN_STATE_CORPUS`): a new case is a row there. The `amr_track.out` reading is the
library's too (`run_state.py track`). The fatal-token set is one table,
`skill/warmx/reference/fatal-tokens.tsv`: edit it, then run
`python3 skill/warmx/scripts/gen_fatal_tokens.py --write` and `--check`.
