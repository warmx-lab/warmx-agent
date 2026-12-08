# Measuring WARM-X performance correctly

The rules the efficiency campaign converged on for obtaining a timing number
that supports a verdict. Each rule was paid for by a spoiled measurement or a
wrong conclusion; citations name the issue that holds the evidence. Formats
are owned elsewhere — `prof.out` fields and phase nesting:
[file-flow §2](../../../warmx/reference/file-flow-and-invariants.md#2-key-files);
byte-compare mechanics and adjudicated residuals:
[validate](../../validate/SKILL.md#arm-provenance-and-reading-a-difference) and
[adjudication.md](../../validate/reference/adjudication.md);
launch mechanics: [worker-queue](../../run/reference/worker-queue.md) /
[launch-hpc](../../run/reference/launch-hpc.md). This file owns the
**measurement discipline**.

Contents: [1 Instrument posture](#1--instrument-posture-before-any-number-is-trusted) ·
[2 Comparison design](#2--comparison-design) ·
[3 Window and state](#3--window-and-state-selection) ·
[4 Binary and environment integrity](#4--binary-and-environment-integrity) ·
[5 Reading the profile](#5--reading-the-profile) ·
[6 Comparator and battery pitfalls](#6--comparator-and-battery-pitfalls-timing-adjacent) ·
[7 Meter implementation](#7--meter-implementation-notes) ·
[8 Checkpoint write and stripe count](#8--checkpoint-frame-write-vs-lustre-stripe-count-issue-297)

## 1 — Instrument posture (before any number is trusted)

- **Compute nodes only, exclusive whole-node allocation.** Never time on a
  login node (project convention) or a shared allocation: a worker `ppn=100`
  task was co-scheduled with another user's 40-thread job (~70× wall
  slowdown with correct results), and two PBS jobs bin-packed on one node
  collide on core binding from core 0 (~100×, cost ~14 h). Timing-sensitive
  runs — including the timing arm of a gate battery (the byte-comparison
  arms themselves stay on the worker per its SCOPE RULE) — get an exclusive
  whole-node job — request every core
  (`ppn=192` on this site; request forms:
  [site-vega §Scheduler](../../../warmx/reference/site-vega.md#scheduler)) —
  and verify placement with `qstat -n1` (issues #76/#129 record;
  worker-queue conventions).
- **Prove the node nominal first.** Nodes have been observed in recurrently
  faulty states (one ran an arm at ~100× normal cost after hours of nominal
  behavior) and carrying orphan load (load average ~383; a 192-rank job ran
  ~50× slow). A node still shedding load produced monotonic drift in rows
  whose code was identical across arms — the job was discarded. Check the
  load average before and after every timing job; as a rule of thumb, a
  1-minute load above ~1.15× the node's core count with no job of yours
  responsible is the co-scheduling/orphan-load signal (the threshold the
  debug stage's `triage.sh` NODE/PLACEMENT section applies) (issues #110,
  #139, #146).
- **Pin ranks** (`--map-by core --bind-to core`, whole-node allocations
  only — recipe and evidence:
  [launch-hpc](../../run/reference/launch-hpc.md#generate-the-batch-script-do-not-hand-edit-templates)).
  Unpinned np192 windows measured 38.0–57.0 s/step across six same-binary
  windows, degrading monotonically within a job; pinned, 30.6–30.8 in both
  arm orders, byte-identical payloads at equal CG totals. Pinning is
  simultaneously a ~25%-of-step lever and the instrument repair that shrank
  the same-binary pricing envelope from ~7 s/step to ~0.2 s/step (issue
  #152).
- **Establish the envelope, then size the claim to it.** Six same-binary
  control windows at identical CG totals spanned 39.4–46.2 s/step with
  single rows varying 3× (issue #146). A claim smaller than the envelope is
  not supported by a single pair.
- **A contaminated timing arm supports no quantitative claim — and never
  form a ratio across nodes or across layout postures.** Co-tenant load is
  unbounded and non-stationary, so a contention factor estimated at one
  moment does not bound the arm, and a cross-node ratio compounds the
  error: the issue #276 fixed-rank npy1 arm's "raw 230×" was its
  contaminated-node figure divided by ANOTHER node's armed-layout
  reference, and dividing that by a 3.4× window-start contention estimate
  produced a filed "20-70× class" that the exclusive-node repeat measured
  at 0.90× — no such cost class exists (issue #277). The admissible
  comparison, the job's own same-node companion pair, had scattered
  0.66-2.19× around parity and already showed it. Keep a contaminated
  arm's byte/CG content (still valid), discard its timing rows entirely,
  and re-run on an exclusive node before recording any factor.

## 2 — Comparison design

- **Two-arm, same node, same job.** Control and candidate windows inside one
  allocation; before this rule, single-window np192 walls ranged
  74.5–92 s/step at identical CG counts across jobs (issue #143).
- **Stage every arm's deck with `deck_edit.sh` and verify it took effect.**
  `i_prof` and the per-arm recipe flags are deck edits, and a stray blank
  line makes an appended keyword parse as nothing (the parameter silently
  keeps its default) — set flags with `run/scripts/deck_edit.sh set` and
  confirm post-run with `deck_edit.sh verify params.out <key>` (`params.out`
  is the effective-parameter echo: the value in force of every key, `DEFAULT`
  where the deck did not carry the keyword and `RESOLVED` where the solver set
  the value at run time); a `DEFAULT`-tagged key means the arm measured
  something other than what was priced, while a `RESOLVED` tag is not a
  staging failure — the solver saw the key and re-resolved its value, which is
  what the arm then priced ([worker-queue task-body rules](../../run/reference/worker-queue.md#task-body-contract)).
- **Arms that change `dt` or the step count compare at equal simulated
  time, not equal step count** — the metric is wall per simulated time
  ([catalog class 0](bottleneck-catalog.md#0--step-count-and-stiffness));
  s/step is only decomposable while `dt` matches across arms.
- **Order-balanced AB+BA for effects near the envelope.** The arm-order
  effect is not systematic (+0.1, −0.25, +5.05 s/step across three pairs)
  and whole-step deltas swung sign between orders on one candidate (issue
  #146).
- **Adjudicate on the row the change touches**, ideally with non-overlapping
  pooled row ranges across arms; a whole-step surplus beyond the
  attributable row is noise, not gain. The scoped `-O3` adoption claimed its
  own row (~1.0–1.3 s/step, pooled ranges disjoint), not the larger
  whole-step delta (issue #146).
- **Compare walls only within one binary.** Distinct binaries occupy
  distinct code-layout attractors even when pinned (~1.8 s/step offsets; one
  hot row shows a binary-stable two-state structure ~0.9 s/step apart, and
  alignment flags *selected the slow state*). Cross-binary claims need a
  same-binary anchor arm or row-level attribution (issue #146).
- **Assert trajectory equality across arms** before comparing walls: equal
  CG/Picard totals (and error-path counts) plus byte-identical payloads
  prove the arms ran the same computation — this is how launch-flag, MPI-stack
  and layout changes were shown to move no bits (issues #142, #150, #152).
- **Layout-invariance instrument needs every det-sum key the deck's solver
  stack consumes.** `i_ipot_det_sum 1` orders the ionosphere solve chain
  only; on an IMEX Krylov diffusion deck (`i_dycore 1`) the
  neutral state feeds the conductances through the IMEX PCG inner products,
  so a cross-layout A/B additionally needs `i_imp_det_sum 1` or the CG
  totals drift at the reduction-ordering class (~0.03% over the issue
  #276 300-step screening arms).
  The issue #276 unzoned 3-D pair was run with only the ipot key and its
  drift was mis-adjudicated to the potential solve — the enumeration and
  the dual-key pairs (issue #280) show the solve chain fully covered and
  the whole coupled chain bitwise once both keys are armed.  EVERY IMEX
  deck runs the implicit diffusion solve and carries the PCG inner
  products, so both keys are armed on all of them.
  This pairing rule is carried by the `layout_invariant` posture of the
  case model (`skill/stages/case-setup/case_model.yaml`), which cites this
  section as its certifying record: a spec names the posture and the
  generator writes the right key set for the deck's own core.  On the IMEX
  Krylov core the posture fixes

  <!-- posture: certifies layout_invariant -->

  ```
  i_ipot_det_sum 1
  i_imp_det_sum  1
  ```

  and the second record is GUARDED on `i_dycore 1`, so on an explicit-core
  deck the posture supplies the ipot key alone (the solver refuses
  `i_imp_det_sum` outside the Krylov core).
- **Checkpoint and product cost are EXCLUDED from a per-step comparison
  unless the cadence is identical between arms.** `n_skip_v`/`t_skip_v`,
  `n_skip_slc`/`t_skip_slc`, `n_skip_s`/`t_skip_s` and `i_slc_vol` decide how
  many frames a window writes, and one frame is orders of magnitude more
  expensive than one step; an arm that writes one extra frame in a 12-step
  window carries that whole frame in its s/step figure. So: pin every output
  cadence key across the arms and verify it in `params.out` — the
  effective-parameter echo of the values in force, whose phase-1 write (just
  before the step loop) is what the arm actually ran with — or state the
  step figure with `ckpt` and `vtk` subtracted and say so. Two arms whose
  frame counts differ are not comparable on the whole-step row at all — an
  end-only cadence (`n_skip_v = n_steps`) plus no product cadence is the
  cleanest posture for a solver-cost arm, and a deliberate output-cost arm
  measures the `ckpt`/`vtk` rows themselves, per frame, at a fixed cadence.
- **Freeze the measurement deck at job start; pin recipe flags per arm.** A
  shared deck edited mid-job contaminated later arms (their being
  byte-identical to each other was the diagnostic signature); once a deck
  carries recipe flags, a "defaults" arm must pin them off explicitly or it
  silently measures the recipe (issue #143 record).
- **State `w_pencil_ion` on every arm of a restart-chain comparison on an
  `i_pencil_ion 1` deck.** With the key absent the run resolves its band
  weight from the calibration record its restart header carries and adopts a
  new pencil layout whenever the layout objective gains more than 2% —
  whatever the deck's determinism posture (issue #332), so two legs of one
  chain can run on different layouts and a "same deck" pair is then a layout
  A/B rather than the intended control. Take the effective weight from the
  arm's `reproducing keys:` line, which prints it at the milli resolution the
  partitioner scores, and state it on every arm; a deliberate layout A/B
  states the two weights instead.

## 3 — Window and state selection

- **Measure on a developed state.** Early or unramped states make solver
  measurements vacuous: the IonoOpenY class runs its first ~20 steps before
  the coupling ramp (CG total 0), a quiet spun state runs ~1 Picard / ~11 CG
  per solve, and a wrong-metric penalty only discriminated on the production
  stretch span (issues #108, #112, #136). A null result on an
  unrepresentative state is not a negative.
- **Distinguish the gate window from the planning number.** The 12-step
  fresh-start window is the certification instrument, and it reads
  systematically higher than the sustained soak figure — plan walltimes on
  the sustained number (the current pair lives in
  [measured-baselines.md](measured-baselines.md); issue #110 record).
- **Fidelity windows must expose secular drift.** A 12-step window was
  print-identical for a lever that a 4-simulated-hour window disqualified
  (reference Te drifting +5,050 K without bound — issue #110). Cadence/skip
  levers are gated on long windows with acceptance observables defined up
  front.
- **Pick windows that actually emit the diagnostics.** The tracked np2 gate
  runs exactly 100 steps and the 50-step in-loop stage line resets its
  accumulator, so the final-window flush prints nothing when
  `n_steps % 50 == 0` — use a 12-step window for distribution/stage-line
  evidence (issue #143 record).
- **Confirm forward progress, not run state**: `showq` R with thrashing
  looks identical to a nominally progressing R — sample the growth of
  `history.out` (record count or file mtime) against the wall clock for a live
  s/step estimate (its `time` column is **simulated** time, not a
  timestamp), and wait on the last-record simulated time of a monotonically
  growing file, never on file existence (login-node reads of `/scratch` can
  serve stale content).

## 4 — Binary and environment integrity

- **Prove the recompile** per the [build checklist](../../build/SKILL.md)
  after every scripted edit; additionally: a same-second relink can link a
  stale object when cycling scoped-rule objects (`rm` the binary, `make`,
  verify md5 — one false baseline-mismatch diagnosis), and Makefile-only
  flag changes rebuild nothing unless the rule lists
  `Makefile`/`compiler.spec` as prerequisites (older checkouts: `rm` the
  object) (issues #143, #158).
- **Run official gates on the committed milestone binary** — comment-only
  edits drift the binary md5, so a pre-commit build is not the milestone.
- **Record each arm's compile posture** with `posture_probe`
  ([gate_common.sh](../../validate/scripts/gate_common.sh)) or
  `fn_identity.py --posture` — `compiler.spec` is per-tree and gitignored.
  Since issue #245 `configure` emits the measured `-O1` posture, so a
  freshly configured tree is production by construction; the probe stays
  MANDATORY because a tree configured before that change still carries
  `-O3`, a hand-edited spec carries anything, and an `-O3` measurement arm
  is deliberately non-production. Any of those is not
  byte-comparable with `-O1` milestones (the issue #58 confound; rules in
  [validate](../../validate/SKILL.md#arm-provenance-and-reading-a-difference)).
- **Verify the staged binary contains the feature the recipe enables**
  (`strings` probe for the parameter name): a production launch dir carried
  a binary predating the adopted cadence feature — the recipe would have
  been silently inert (issue #139 record, review catch).
- **Never `cp` onto the inode of a binary a queued/running job may exec**
  (Lustre page-cache corruption risk): `rm` + `cp` for a new inode; snapshot
  milestones under new names. A missing/non-executable staged binary is
  misreported by the launcher as a permissions problem.
- **Audit compiled objects unlinked, with `objdump -dr` / `nm -u`**: plain
  `objdump -d` cannot show libmvec substitution in an unlinked object (PLT
  relocations — a probe artifact that left a bit divergence unexplained for
  a session), and the site objdump silently emits nothing for
  `--disassemble=<symbol>` on linked binaries. Standing audit set for a
  bitwise kernel rule: zero `vfmadd*`/`vfmsub*`, zero `_ZGV*`, expected
  vector width present (issues #146, #158).
- **Module loads do not persist between shell calls** — chain the site
  module load into every build command (`;`, never `&&`).

## 5 — Reading the profile

- **Rows nest — never sum them** (`step` ⊃ `iono` ⊃ `ipot` ⊃ `ipdot`; the
  `mlrd` (issue #392) is the multilevel potential preconditioner's
  coarse-level redistribution: the two `alltoallv` per V-cycle that carry the
  level-1 right-hand side and correction between the native z slabs and the
  coarse levels' own balanced z tiling, and one or more per coefficient
  refresh for the assembled level-1 stencil — one collective per slot chunk,
  which is one chunk on every shipped deck but the widest strip, where the
  word cap on the transient buffer splits it in two (the `Ny = 4` strip at
  np48 reads 72 calls for 33 applications and three refreshes).  It is nested
  inside `ipot` and reads zero wherever no zone is re-tiled: a zone with fewer
  active rows than `mpi_comm_xz` members, a deck at one rank per zone, a deck
  whose zones admit no x coarsening (`levels 1`, so the stage is never built),
  and a zone the ion floor does not cut, whose balanced tiling IS its native
  one — the transfer is then a local copy.
  The
  `zcol`/`ycol` transpose rows are cross-cutting — charged wherever a
  column transpose runs, the potential solve, the ion stages, and the IMEX
  Krylov line solves alike — so they belong to no single parent); the format
  row in
  [file-flow §2](../../../warmx/reference/file-flow-and-invariants.md#2-key-files)
  states the full nesting. A communication row includes the arrival wait of
  early ranks, so a large spread there usually reflects imbalance in the
  **preceding compute**; check what a bracket actually wraps (one transpose
  row wraps only the `mpi_alltoallv`, so pack/unpack sits elsewhere)
  (issues #129, #138).
- **Use defensible idle estimators.** The per-rank minimum of a
  communication row belongs to the rank that waits least and estimates
  nothing; use the barrier row itself when its local work is negligible
  (one barrier row: mean 17.6 s/step against a 0.04 s/step bracketed local
  scan), and mean-minus-min for stall inside a row that interleaves compute
  (issue #138).
- **Separate partition-driven from physics-driven imbalance by
  identical-geometry rank cohorts** — the 44 equal-band-cell ranks showed a
  1.10 s arrival spread over a 12-step window (1.3% of the phase), proving
  the residual idle partition-driven; the same cohort contrast replaced a
  fitted ~17× cost multiplier with the measured 2.2× (issues #138, #150).
  Calibrate partitioner weights from cohorts, never from fits to aggregate
  wait tables.
- **Root-only stage scalars are suspect** when rank 0 is unrepresentative
  (rank 0 is a zero-band rank on the production layout), and arrival skew
  inflates whichever bracket ends in a collective — stage sums are the
  reliable reading (issue #137 record).
- **Re-validate call-count proxies after landings** — a caching landing
  halved a gather count and the transpose row stopped being a PCG-solve
  counter; the commit that changes a row's semantics re-documents them
  (issue #159).
- **The `filt` row aggregates the two grid-scale filters**, so read its
  COUNT before attributing its time. `pf_filt` brackets the full-field
  2-delta-z scrub (`step_sequence.f step_scrubs()`, once per step where
  `i_scrub 1` and Nz > 1) and the cleanse (`step_sequence.f step_cleanse()`,
  once per step where `i_cleanse 1`, every sweep of the step inside the one
  bracket), outside the RK loop, with the mode-2 `seam` fold brackets
  nested inside them (`prof_timing.f`, `pf_filt`). The count per step
  therefore says which filters are armed: one call per step is one filter,
  two is both; the sweep counts are in the run-end census, not in the
  count. Compare the row between arms only when their counts match, and
  attribute a change to the operator the arms actually toggled; a step that
  takes more sweeps costs more inside the same count (issue #903).
- **The two OUTPUT rows are cadence rows, not step rows** (issue #286).
  `ckpt` (`pf_ckpt`) brackets the whole checkpoint **frame** write — the
  section definitions, the payload writes, the MAX-reduce of the MPI-IO
  return codes and the header commit — and is bracketed on both engines
  (`checkpoint_driver.f` for zones, `amr_checkpoint.f` for patches), so on
  the zone engine it nests inside `outp`. `vtk` (`pf_vtk`) is the VTK
  product rendering: the per-product layout, the per-rank packing, the
  collective write and the ledger rewrite — **check that the row is actually
  bracketed in the generation you are measuring** before attributing product
  cost to it; an unbracketed slot prints as a zero row, not as an absent one
  (the §7 rule below). Their counts are frame counts,
  not step counts, so a per-step figure derived from them is meaningless on
  its own — read them as cost per frame against the frame cadence the arm
  actually ran.
- **`prof.out` is written under `i_amr=1` too** — the forest driver calls the
  same report at the end of its loop, so the file is produced on both
  drivers, and since issue #334 the forest path brackets the same
  DRIVER-LEVEL phase families the `warmx.f` step loop does (`step`, `rhs`,
  `filt`, `imexd`, `iono`, `outp`). Parity is at that level, not row by row:
  `bakw` brackets the forest wind ramp too since issue #353 (the shared
  stage applies it per patch) and, since issue #504, the background-frames
  advance of a column with `n_bframes > 1` on both drivers
  (`step_sequence.f stage_bak_frames()`: on the forest the master column and
  every window's leaf ladder and re-base), `dtred` is bracketed on both engines since
  the same landing, the base solver's `exch_z`/`exch_i`/
  `exch_y` rows carry nothing on the forest at all (the diffusion solve
  moves its own traffic through `kfil` and `tlx`/`tlz`), and the forest
  `step` residual holds the patch ghost and seam exchanges
  (`gt_ghost_fill`, `gt_zrows`, `gt_zseams`), the regrid, the stage-1
  statistics reductions and `iono_hist`. Read the COUNTS first, because
  several of the rows below are not step rows and their counts differ from
  the plain loop's.
  - `step` (`amr_driver.f`) brackets the whole step body, the mirror of the
    plain loop's — the step count line and the whole-step denominator.
  - `rhs` brackets the per-patch RHS loop as a unit (the patch RHS
    `rhs3`/`rhs1`, the two-way source apply, the reflux register store, the
    stage-1 statistics merge and the per-patch select/release), once per RK
    stage: count = `nrk_max` × steps on the one-global-dt path, and
    `nrk_max` × steps × `sum_l 2**l` under `i_amr_subcycle=1`, the sum
    running over the levels PRESENT in the forest — the live maximum level
    `sc_lmax`, refreshed at every regrid — because `amr_subcycle.f` advances
    level `l` `2**l` times per coarse step (a three-level static forest
    gives `1+2+4 = 7` level advances per coarse step; on a
    dynamic forest the sum is per step, so the expected count is the sum of
    the per-step sums).
    The bracketed unit is not the plain loop's: `warmx.f` charges the ion
    source apply OUTSIDE its `rhs` bracket and the stage-1 dt reduction
    INSIDE it (as the nested `dtred`), while the forest does the opposite,
    so the two `rhs` rows compare as shares of their own step, not as
    per-cell kernel costs.
  - `imexd` brackets the IMEX diffusion work of the forest: the stage-1
    `amr_rkc_save` (the save/zero of the coefficients; the
    spectral-radius fold is the fallback's, not the stage's) and the
    diffusion pass. On the one-global-dt path that is
    2 per step (prep + the level-coupled implicit solve). Under subcycling
    (issues #357, #358) the diffusion is ONE solve in the level-0 tail and
    no level runs a pass of its own, so the count is `sum_l 2**l` preps —
    one per level advance, the same live-maximum-level sum as `rhs` — PLUS
    one solve per coarse step: 8 per coarse step on a three-level static
    forest (`1+2+4` preps + 1), where the retired
    arrangement read `2 × sum_l 2**l` = 14. The row reads zero on the
    explicit core, which runs no such pass. `kop`, `kfil`,
    `tlx`/`tlz`, `krhs`, `krow`, `kpre` and `krfr` nest inside it, and so
    does `dflx` for the solve's own state rounds. `rflx`
    does NOT: the reflux pass runs outside `imexd`, in the step residual on
    the one-global-dt path and in the level tails under subcycling.
  - `filt` brackets the forest's cleanse block (its sweeps and the driver's
    tail after the last one, where `i_cleanse 1`) and, through the shared
    `step_sequence.f step_scrubs()`, the per-leaf full-field scrub, one
    bracket per armed filter per step on both engines, so the count
    comparison of the `filt` bullet above carries across to the forest.
  - `iono` brackets `iono_step` alone inside `amr_iono_couple`
    (`amr_iono.f`), as in `warmx.f`: count = steps at `i_ionosphere >= 1`,
    zero otherwise. The ion module's own children (`ipot`, `iadv`, `isub`,
    `iscan`, the cascade rows, `ionx`) bracket inside it as they do on the
    zone engine. The ion history store sits outside the bracket and is
    charged to the `step` residual.
  - `outp` brackets the step-loop output region: the history record, the
    slice and box products and the checkpoint frame. Count = steps (the
    region is entered every step; its writers are cadence-gated), so `ckpt`
    and `vtk` nest inside it here exactly as they do on the zone engine, and
    so does the forest budget's history-cadence domain integral
    (`abg_dom`), the whole of `abgt`.
  - `kop`, `kfil`, `tlx`, `tlz`, `krhs`, `krow`, `kpre` and `krfr`
    (`pf_kop` 41, `pf_kfil` 50, `pf_tlx` 51, `pf_tlz` 52, `pf_krhs` 53,
    `pf_krow` 54, `pf_kpre` 55, `pf_krfr` 56; issues #357, #358) are the
    eight rows of the hierarchy-native implicit diffusion solve, all of
    them nested inside `imexd`. `kop` is the per-patch operator
    applications — the kernel loop under `patch_select`, the solve's
    compute — so its count is applications × local patches, not steps.
    `kfil` is the increment ghost rounds `gt_kfill` (one per operator
    application, filling the ring and the closure mirrors) plus the
    per-solve coefficient round `gt_cfill`. `tlx`/`tlz` are the two
    tree-line exchanges of the preconditioner (one bracket per transport in
    either direction, `amr_tree_lines.f tl_wire()`), so their counts follow
    the preconditioner applications and the once-per-solve row staging —
    the solve wire nests INSIDE `kpre` (two transports per sweep,
    `tl_solve`) and the staging wire INSIDE `krow` (one per direction,
    `tl_stage_rows`). `krhs` (`amr_krylov.f fk_rhs()`) is the
    per-patch evaluation of the complete diffusion operator `G(u^n)` that
    forms the right-hand side `b = tau*G`, with the coarse-fine face
    capture armed at weight `tau`. `krow` (`amr_krylov.f fk_rows()`) is the
    per-patch row staging of the tree-line preconditioner — the rows formed
    per cell by `kry_row_x`/`kry_row_z` and `fk_row_cf` at a seam, plus
    `tl_stage_rows` for both directions — opened once per component set,
    so twice per solve on a converging step (the three-component momentum
    block, then the scalar energy block) and once when the momentum block
    does not converge. `kpre` (`amr_tile_stage.f fk_precon()`) is the whole
    preconditioner application — one `M^-1 r`, the x, y and z sweeps
    together in mode 1 and the single-direction sweep on the retry rung —
    with the `tlx`/`tlz` wire time of those sweeps nested inside it. `krfr`
    (`amr_rkc_refresh` at `gt_lev_filter = -1`) is the solve's two
    whole-forest refreshes — the ghost fill, the deviation-form p/T
    recovery, the z BCs and the z-row seam repair, run once before the
    solve evaluates anything and once after its apply — and `ghost`, `ptbc`
    and `zrow` nest inside it, so `krfr`'s exclusive time is the refresh's
    own residual. **Counts.** `krhs`, `krow` and `krfr` are per solve, and
    there is one solve per coarse step (in the level-0 tail under
    subcycling): 60 `krhs` and 120 `krfr` over 60 steps, with `krow` at
    120 whenever the momentum block converges every step (the energy
    block's rows are staged only after it does). `kpre` is per preconditioner
    application, so it follows the conjugate-gradient iteration count —
    one application before the loop plus one per iteration, per block — as
    do `tlx` and `tlz`. `kop` and `kfil` follow it too **plus one more per
    preconditioner application whenever the block stage is engaged** (issue
    #367): the correction opens an operator application of its own inside
    `kblk`, so on an engaged forest `kop` and `kfil` are about twice the
    unengaged count for the same iteration count, and reading a drop in
    iterations off `kop` alone will mislead. Read all nine as shares of
    `imexd`, never as step rows.
  - `kblk` (`pf_kblk` 58; issue #367) is the per-patch two-dimensional block
    stage of that preconditioner, nested INSIDE `kpre`: one bracket per
    preconditioner application on every forest with a coarse-fine face (the
    seam tiles of issue #347, engaged from the first solve at every
    `i_pcg_blk`, a level-0 coarse-role leaf included) and while the run's
    leaf-tile latch is raised, and no bracket at all otherwise, so the row
    reads **zero** on a forest with no coarse-fine face whose primary line
    product never exceeded `pcg_blk_it` (every level-0 tiling) and on the
    base solver. Its exclusive time is the band forward/back substitutions
    over the engaged patches plus the stage's own gather and scatter; the
    extra operator application it opens is charged to `kop` (kernel) and
    `kfil` (the increment ghost round) nested inside it, and the band
    *factorization* is not here at all — it runs once per solve per engaged
    patch inside `krow`, with the rows it is assembled from. To split `kpre`
    between the lines and the block, read `kblk` against `kpre` and
    `tlx`+`tlz` against the remainder.
  - `cmpi` (`pf_cmpi`; issues #334, #341) is what is left of the composite
    row: `amr_compose_domain` assembling this rank's slab window of the
    level-0 composite — the per-patch restriction formed on the sender plus
    the pack and unpack of the patch-slab bridge, a permutation and not a
    reduction (the whole-domain BOR allreduce of issues #20/#59 is gone),
    with the wire time nested inside as `brdg`. **A composite row, not a
    step row.** Its three sites are the ionosphere coupling (a direct child
    of `step` — the coupling's compose runs BEFORE `amr_iono_couple` opens
    `iono`), the start-up source and `tau_open` assembly (two-way, or
    one-way with `tau_open_fac /= 0`; one call per run) and the restart
    preload (one per leg); because those sites have different parents the
    row is not wholly nested in `step`. Count on an IMEX ionosphere forest:
    `cmpi` 60 over 60 steps, plus the start-up and preload calls, which run
    outside `step` altogether. **The `cmps` row is gone** (with the
    composite-Krylov arrangement it timed): the implicit solve composes
    nothing since issues #357/#358, and a profile that still carries a
    `cmps` row was written by a binary at or before `warmx.77c1a06` — its
    measured values are the record of that arrangement, not of this one.
  - Two further forest-only rows: `abgt` (the conservation instrument's
    domain integral at the history cadence, `i_amr_budget=1`) and `dflx`
    (`pf_dflx` 39; issue #347): the state round of the coarse-fine
    diffusive closure, `amr_krylov.f amr_krylov_sround()` -- the seam
    descriptors, the coefficient round, the record pass over the seam
    cells, the three state exchanges and the planes, the exchanges and the
    coefficient round nested inside it as `kfil` -- live on every IMEX
    forest with a coarse-fine face.  Its count is rounds: three per step at
    the per-stage default (one at each stage head, a direct child of `step`
    OUTSIDE `rhs`), plus one per stage whose frames advance or mean-wind
    ramp moved the state, plus the out-of-loop pass's and every fallback
    stage's (inside `imexd`).  Read its slowest rank against its mean for
    the round's imbalance, not `kfil`, which also holds the increment
    rounds.
  - `rflx` (`pf_rflx` 57; issue #369) is the reflux round
    `gt_reflux_exchange` — the fine→coarse interface-flux payload of the
    coarse-fine flux correction, one isend/irecv/waitall per peer — with one
    bracket per `amr_reflux_apply`. **A pass row, not a step row**: one pass
    per coarse step on the one-global-dt path, and under
    `i_amr_subcycle=1` one whole-forest diffusive closure (channel 2) plus
    one hyperbolic closure per level `l < amr_max_level` per substep of that
    level — 4 passes per coarse step on a three-level forest, 2 on a
    two-level one. The rest of the pass is charged where it always
    was: the per-receiver `recover_pt`/`z_bc` to `ptbc`, the `gt_zrows` seam
    refresh to `zrow` and the `pny>1` y wrap to `ghost`, so `rflx` is the
    wire alone. The payload it ships is channel-dependent since issue #369
    (the hyperbolic six, the diffusive four, or both) and, on a per-level
    closure, restricted to the entries whose coarse receiver sits at that
    level; the run-end traffic report's second line prints that round's own
    rounds and bytes as a subset of the first line's totals.
  - `acar` (`pf_acar` 78; issue #347) is the patch forest's per-stage
    coarse-fine flux carry (`amr_carry.f`): the donor windows' folds and the
    sends of the stage message, nested inside `rhs`, and the completion of
    the message with the receivers' corrections, once per Runge-Kutta stage
    (communication class, beside `zhfx`, the zone engine's twin row).  Since
    the carry the step reflux's `rflx` pass runs on a forest only under
    `i_amr_subcycle=1` (the hyperbolic faces between time levels) or, with
    `i_amr_budget=1` on an IMEX forest, to book the diffusive face; a pass
    with no channel returns before any round.  Read on `IonoAMR` refined
    (np 48, profile-grade): `acar` about 1 ms per step.
  - `rbld` (`pf_rbld` 79; issue #347) is the forest implicit solve's
    rebuild at a new ownership revision: the branch of
    `amr_krylov.f fk_prepare()` (the containers, the seam descriptors, the
    donor roles, the two tree-line plans) and of
    `amr_tile_stage.f fkb_engage()` (the block stage's face roles, ring and
    donor sets) that a regrid or a migration takes, two brackets per
    revision, nested inside `imexd`.  It is a TRANSPARENT row (class 4 in
    both tables): an inclusive accumulation at `i_prof 1` alone, never
    pushed on the nesting stack and never folded, so `imexd`'s exclusive
    time and every calibration sum are what they were before the row
    existed, and at `i_prof 0` it makes no clock call.
  - `scrbx` (`pf_scrbx` 84; issue #626) is the x-face fill of the forest's
    full-field 2-delta-z scrub buffer (`amr_wire_filter.f gt_aux_fill_x()`:
    the same-level local copies and the one round of tag 129), three
    brackets per sweep of the scrub and 3*nsw per step (nsw, the step's
    sweep count, at most 8), zero off a forest with the scrub on;
    transparent (class 4) like `rbld`, so the
    meter's sums do not move.  Its cost is read on the W3-1536 forest,
    A/B/B/A, with the Phase 5 delivery's gate.
  - Since issue #339 the forest also brackets the phases that used to sit in
    the `step` residual, and `dtred` is live there:
    - `dtred` — the stage-1 statistics allreduces (max/min/sum) that set the
      coarse `dt`, plus the history-cadence Ri `minloc` and its `bcast`.
      Since issue #353 the shared stage sequence folds it AFTER the `rhs`
      bracket on both engines, so `dtred` is a direct child of `step`
      everywhere (base `rhs` rows recorded before that landing include
      the fold; later rows do not). Count: 1 per step from the
      statistics block plus 1 on each history-cadence step; under
      subcycling both live in the level-0 `nrk=1` arm of
      `amr_advance_level`, so the count is still per coarse step.
    - `ghost` — every `gt_ghost_fill` round: the per-stage fill of the
      stage tail, the cleanse tail's fill inside the filter block, the
      post-regrid and post-spinup consistency passes, the subcycled
      per-level fill of the stage halo (`amr_step_halo`, the parents held blended by `sc_blend_parents`) and `sc_final_sync`, and the
      whole-forest `amr_rkc_refresh` — twice per implicit solve (before it
      evaluates anything and after its apply, both inside the solve's own
      `krfr` bracket) plus once per stage of an RKC
      fallback pass. **Not a step row**: count = fills.
    - `zrow` — every `gt_zrows`, `gt_zseams` and `gt_seam_x` refresh,
      charged wherever it runs. The two `gt_seam_x` calls inside
      `amr_cleanse` therefore NEST inside `filt`, so `filt`'s exclusive
      time no longer hides them. **Not a step row**: count = refreshes.
    - `ptbc` — each per-patch `recover_pt` or `z_bc` sweep: the stage
      tail's two, the cleanse tail's three, and the
      post-regrid, post-spinup and `sc_final_sync` passes'. **Not a step
      row**: count = sweeps, and each sweep is a separate bracket so the
      collective that sits between the p/T recovery and its stop decision
      is not charged here.
    - `regrd` — the whole `amr_regrid` pipeline (tag pass, release veto,
      adapt, partition, plan rebuild and the post-regrid consistency pass),
      one bracket per regrid CHECK including the two early exits that adapt
      nothing. `migr`, `ghost`, `ptbc` and `zrow` open inside it, so
      `regrd`'s EXCLUSIVE time is the tag/adapt/partition/plan work alone.
    - `migr` — `gt_migrate`, the cross-rank patch-state migration, at both
      call sites: the static-spinup rounds (a direct child of nothing, since
      setup runs outside `step`) and the regrid (nested inside `regrd`).
    - `brdg` — the patch-slab bridge wire (`bp_exchange` in `amr_bridge.f`:
      the isend/irecv/waitall of one forward gather or one inverse
      scatter), charged wherever a compose or a scatter runs — nested in
      `cmpi` on the gather, a direct child of `step` on the two-way source
      and the ion-interest scatters — so it aggregates call sites with
      different parents and is never subtracted from one of them. Its count
      is exchanges. The solve's own increment scatter is gone with the
      composite arrangement, so a coupled forest ships fewer exchanges per
      step than the 180 over 60 steps (two gathers and one scatter per step)
      the pre-#357 IonoAMR np48 baseline recorded.
    - The forest `step` residual still holds the stage update loop, the
      per-patch wind ramp, the ion history record, the budget's per-step
      gap fold and, with `tau_open_fac /= 0`, the `tau_open` folds
      (`amr_tau_open_means` per substage and the EMA copy per step, the
      whole-domain bitwise-OR assemblies that remain on the forest path
      pending the later phases of issue #337).
    - `gtrep` (issues #354, #376) — the cleanse's segmented reductions in
      `amr_wire_filter.f`, on the segmented ordered reduction of
      `amr_transport.f`: the detector's plane-average row-sum fold (one per
      sweep) and the bak_scale bitwise-OR fold, each a segmented ordered
      reduction
      since issue #376 (per-patch partials folded per gid segment by the
      owner of the segment's first leaf, the segment subtotals gathered
      once); nested inside `filt`, so the cleanse's collective share is
      read off its own row.  A count of folds, not steps.
    - `krydot` on the forest (issue #376) — one bracket per inner-product
      fold of the level-coupled implicit solve, spanning the whole
      segmented reduction: the point-to-point pieces, the subtotal gather
      and the fold in segment order.  The run-end traffic report's third
      line (` AMR solve folds per step:`) carries the solve's fold count
      and bytes per rank per step.
- **The memory lines** (issue #642).  `prof.out`'s header and the run log
  carry the whole-run high-water mark and, below it, the stepping
  window's (`mem_hwm.f mem_hwm_reset()` at the stepping loop's entry of
  both drivers).  Read a leg's per-rank memory constraint as the window
  line's max, with its mean reported: the whole-run mark includes the
  load and the entry transient.  A window figure of -1 means the node
  refused the reset (`/proc/self/clear_refs`), and the line is then not
  read.  The window's failable control is the verify-only `hwm_plant_mb`
  of module `mem_hwm_win` (MiB, 0 in production): a planted allocation
  inside the window lifts every rank's window figure to at least its
  resident set at the reset plus the plant.  On a forest at
  `i_prof >= 1` the `AMR_POOL` lines give the pool per rank at the loop's
  entry and after every regrid that grows it
  (`amr_driver.f amr_pool_census()`), the measured counterpart of the
  forest pools `estimate_mem` does not price.

## 6 — Comparator and battery pitfalls (timing-adjacent)

The battery mechanics live in
[validate](../../validate/SKILL.md#the-core-set);
these are the failure modes that have spoiled perf arms specifically:

- The history streams (`history.out` and the separate event/profile/station
  files beside it) open through
  `hist_open` under `i_restart=1`: rows beyond the restored step are pruned,
  then the unit appends. A rerun into a dirty arm directory therefore keeps
  the earlier leg's rows up to the restart step, so byte compares can still
  fail on exactly those files while the payloads match — wipe arm
  directories before reruns. Product ledgers (`<tag>.vtu.series`,
  `<tag>.pvd`) heal the same way, and superseded `.vtu` frame files are
  never deleted, so a rerun leaves more product files than ledger rows.
- Formatted text output is too coarse to adjudicate ULP-level re-baselines
  (compare binary payloads), and max-relative gates fail spuriously on
  numerically-zero fields (use per-component max-abs vs rms). Wall-clock
  artifacts can never byte-match across arms: `cmp_dirs` excludes
  `cpu_time.out` and `prof.out` (`times.out` is retired and no longer
  written), and compares `amr_track.out`
  column-scoped (wall-clock columns blanked, forest counts and crc still
  gated); any new file carrying wall-clock columns needs the same
  treatment.
- Any deck row the arms **toggle** must be in the header-exclusion set — in
  every copy of it (the shared comparator plus inline copies in task
  scripts and PBS templates).
- Engagement checks on one-way decks must compare **ion** payloads — the
  neutral files are identical by construction.
- Verify programs never run `check_inputs`, and each verify row is scored
  on its count of gated lines and its reference lines, not an overall-PASS
  token (one vehicle emits two rungs as informational by design: an
  overall-token gate fails spuriously; issues #80, #159).

## 7 — Meter implementation notes

For anyone extending the profiling instrument itself — the meter is
`prof_timing.f`:

- **Adding a phase row**: add a `pf_<name>` integer parameter, bump
  `np_ph`, append a 6-character entry to the `pf_name` table (positional,
  fixed width), and bracket the call site with `prof_beg(id)`/`prof_end(id)`.
  Same-id brackets must not nest (different ids may). Then document the row
  (`doc/source/user/running.rst` + the
  [file-flow §2](../../../warmx/reference/file-flow-and-invariants.md#2-key-files)
  row).
- `system_clock` with `integer(8)` counters, not `MPI_WTIME` — under
  `-fdefault-real-8` the promoted return type breaks the ABI and deltas
  read exactly 0 (issue #129).
- Rank-local accumulation only, no communication on the stepping path, one
  gather after the last solution write; the meter ships certified byte-inert
  (flag-on vs flag-off payload identity in every battery) and its own cost
  measured — ≤0.2 s/step at `i_prof 1`, zero at the default (issues #129,
  #138).
- Bracket **conditionally-executed branches** or their rows silently read
  zero in the posture that matters — the deterministic-sum reduction
  branches were initially unbracketed and would have read two key rows as
  exactly zero in the production posture (issue #129 review catch).
- **The meter has a second consumer since issue #332**: the layout-weight
  calibration.  `prof_beg`/`prof_end` carry a nesting stack (depth ≤ 16) and
  per-id child accumulators, so each bracket's EXCLUSIVE duration is known at
  `prof_end`; a static class table `pf_class(np_ph)` then folds those
  exclusive durations into a cells class (1: `rhs`, `filt`, `imexd`), a band
  class (2: `iono`, `ipot`, `iadv`, `isub`, `iscan`, `rphot`, `rcond`,
  `yzasm`, `yzfac`, `yzcnd`, `yzbks`, `zcolw`, `idrv`, `icond`), an
  excluded communication
  class (0: `exch_z`, `exch_i`, `exch_y`, `zcol`, `ycol`, `bandx`, `dtred`,
  `krydot`, `ipdot`, `ipgr`, `ipkv`, `ipxy`, `iprf`, `ipzt`, `pcol`, `ccol`,
  `mlrd`, `icfl`, `radv`,
  `abgt`, `ionx`, `ghost`, `zrow`, `migr`, `brdg`, `cmpi`,
  `gtrep`, `kfil`, `tlx`, `tlz`, `rflx`, `ifam`, `icfh`, `irst`, `iprl`,
  `tomn`, `iclx`, `iclz`, `iclr`, `ipfw`, `ipbk`, `yhx`, `ytr`, `icpy`,
  `ipif`, `pcen`;
  `icpy` the ion coupling's y round `iono_couple.f icp_yround()` on the
  lattice sheared in y, issue #623, zero calls where t_y = 0; `ipif` the
  potential's zone-interface half-rows' messages, issue #790: the wait of
  the per-application moments on tag 65 and, above one y block, the
  coarse row's y round on tags 58/59 in `ion_potential.f ipot_apply_hif()`
  per Hall application, and the y margins' round on tags 56/57 in
  `ion_potential.f ipot_ifc_ymg()` per coefficient refresh, nested in
  `ipot`, zero calls off an active in-band interface of the half-rows'
  class; `pcen` the three world reductions of the forest's pool census
  `amr_driver.f amr_pool_census()`, at the loop's entry and after every
  regrid at `i_prof >= 1`, outside `regrd`)
  and an excluded other class (3: `step`, `outp`, `bakw`, `seam`, `ckpt`,
  `vtk`, `regrd`); `ptbc`, `kop`, `krhs`, `krow`, `kpre`, `krfr`, `kblk`
  and `dflx` are class 1 (per-cell work over the
  rank's own patches), and `rbld`, `scrbx` and `zphot` are class 4, transparent -- not on the
  stack, not folded; a new row that must not move the meter's exclusive
  sums takes it (`zphot` the live photoionization pass of the slab and the
  zone engine, `ionospheric_dynamics.f iono_step()`'s `iono_photo_macro()`
  with the column part `iono_photo_cols()` where the wrap-taper columns are
  produced from their sub-columns, issue #647, the twin of the companion
  pass's `rphot`; the forest's per-window photo rates stay in `idrv`).  The forest-only rows — those added by issue #339,
  the solve's eight (`kop`, `kfil`, `tlx`, `tlz`, `krhs`, `krow`, `kpre`,
  `krfr`; issues #357, #358), `rflx` (issue #369), `kblk` (issue #367)
  `ifam` (the raw family ghost round, issue #449) and the nine rows of the
  forest-resident ion plasma (`icfh`, `idrv`, `irst`, `iprl`, `icond`,
  `tomn`, issue #346, and the leaf heat conduction's face round and line
  wire `iclr`, `iclx`, `iclz`, issue #475, and the overlap plan's forward and
  back rounds `ipfw`, `ipbk` of the lattice class, issue #601, and the y-block rounds of issue #640,
  `yhx` the y halo round's exchange path nested in its caller's `ghost`, `kfil`, `filt`, `ovmx` (the overturning closure's ring) or,
  for the leaf plasma at `Ny > 1`, `ifam` (the leaf y halo of the ion sequence's halo points, `iono_leaf_yhalo.f`) and `ytr`
  the y-line stage's transposes nested in `kpre`, both zero at one y block (the cleanse stages its three y planes in one
  fused round, `amr_yhalo.f yh_round_m()`, and above one y block the run log's line 'AMR y halo rounds per step by caller'
  splits the neutral rounds per step into state fill, increment fill, cleanse, closure ring and other (the ion
  families' rounds and the ion pre-rounds, the coarse-fine closure's reverse and record rounds, the scrub's images and
  the coefficient ring's y images), `amr_yhalo.f yh_report()`; where the zone steps halve y (a zoned forest at `Ny > 1`) it also counts,
  under state fill and increment fill, the zone-step donors' depth-1 pre-round before each fill's prolongation phase
  (`amr_transport.f gt_ghost_fill()`, `gt_kfill()`, one per fill), under cleanse the zone-step staging round of the
  cleanse's interface rows (`amr_filter.f flt_zpre()`, one per cleanse: 3.00 per step at one cleanse a step), and under
  other the scrub buffer's y image rounds (`amr_wire_filter.f gt_aux_yimg()`, three per scrub), the closure's reverse
  rounds of the coarse role's y bands (`amr_transport.f gt_kform_all()` once per increment fill, `gt_sform_y()` once
  per state round), the ion family round's two in-round y rounds of the zone-step donors
  (`amr_fam_ghost.f gt_fam_round_k()`, inside `ifam`), the record
  round of the closure's state (`amr_transport.f gt_sxchg()`, inside `kfil`) and the coefficient ring's y images of
  its z ghost rows (`amr_transport.f gt_coef_yimg()`, one per coefficient ring, inside `ghost`), so `yhx` nests in
  `ghost`, `kfil`,
  `filt`, `ovmx`, `ifam`, `dflx` (`gt_sform_y()`) or the scrub's row (`gt_aux_yimg()`); the run-end transport report's
  'rounds per step' and 'MB' fold the y rounds of the state and increment fills alone (`amr_transport.f gt_ycount()`),
  not the cleanse's, the ion families', the pre-rounds' or the reverse rounds'; with four y-line gathers per cleanse of the keyed zoned
  statistics fold under the determinism posture; every one is a self copy at one y block and none runs where the zone steps keep y; at `Ny > 1`
  on the lattice sheared in y, `idrv`
  also holds the host-depth meter's back round and its y-line allreduce, `iono_xb_forest.f ixb_host3`, and the frame's
  `vtk`/`ckpt` row the host render's back round, `iono_leaf_host.f ilh_rnd_y3()`); `tomn` brackets the row means of the
  `tau_open` relaxation and of the interior mean-state closure through the
  row-mean service, issue #455, and counts on every forest deck with
  `tau_open_fac` or `tau_mean_fac` nonzero) —
  never feed the slab fold, which is disarmed on the forest, so their
  `pf_class` entries state the intent and keep the table complete.  The
  forest mode of the meter (issue #462), armed by the forest-resident ion
  plasma alone (every forest ion deck), folds by its own table `pf_fcls`:
  class 1 the neutral per-leaf compute (`rhs`, `filt`, `imexd`, `kop`,
  `ptbc`, `krhs`, `krow`, `kpre`, `krfr`, `kblk`, `zbnd`, `dflx`), class 2 the ion
  work on the leaves of the ion set -- the advance and the per-window drive
  (`isub`, `iadv`, `iscan`, `idrv`) and, since the heat conduction runs on
  the leaves (issue #475), `icond` (its face round and line wire `iclr`,
  `iclx`, `iclz` stay 0, as the neutral solve's `tlx`, `tlz` do) -- every
  other row excluded (0), the base-slab host of the potential included, and
  a class-2 bracket closed while a bracket of the companion reference's
  pass (`radv`, `rphot`, `rcond`) lies below it on the nesting stack is
  folded as 0 (`prof_timing.f pf_inref()`, issue #347: the reference pass
  runs on the host slab); so
  the calibrated ion rate of a frame's `pcal_` record written since issue
  #475 carries the leaf conduction, which only a continuation that resolves
  an unstated `w_amr_ion` reads.  **A new phase row must be given
  a class entry in BOTH tables** in the same edit: `pf_class` and `pf_fcls`
  are each a `parameter` array constructor of exactly `np_ph` entries, so a
  row added without one is a compile-time shape mismatch rather than a
  silent default — the hazard the rule guards is a MISCLASSIFIED row (a new
  communication row given class 1 or 2 in either table), which no compiler
  catches.  The two live classes are per-cell work, so anything
  that is waiting, whole-step, or output belongs in 0 or 3.  The inclusive
  `pf_acc` rows keep their documented semantics — the class fold is a second,
  exclusive accounting beside them.  What the two accumulators exclude is the
  BRACKETED communication and container rows: per-step collectives that carry
  no bracket of their own — several inside `ipot` and `iono` — remain in the
  class-2 residual, and each nested child bracket charges its parent one
  clock-call pair (2.56 µs measured on the hpet node) which lands in the
  parent's class.  The rates therefore RANK layouts, which is what the
  selection needs and what the issue #332 A1 study certified them for; they
  are not portable absolute per-cell rates (A1 §3, §4, §7).
- **Sampling and cost.** The calibration fold runs on a contiguous block of
  eight steps in every sixty-four, and the block's position sweeps by one
  block each period, so every residue class of every step cadence that
  divides 64 is sampled equally often (64/N times per 512 steps for a cadence N).  That is what removes the
  aliasing a fixed stride would have carried with the cadence gates keyed on
  `mod(nt, N)` — `n_skip_iono` (the whole ion step) and `n_iono_ref_adv`
  (and the cleanse cadence until issue #903 and the conduction cadence
  `n_iono_cond` until issue #601 removed them) — each of which a stride sharing a
  factor with it would have over-represented by exactly that factor.  The
  duty stays one step in eight and the phase is taken on the ABSOLUTE step
  index, so the sampled set is restart-independent.  Clock calls are made
  when `i_prof > 0` **or** the calibration is armed, and the fold itself only
  when the step is sampled, so the record has identical semantics whether or
  not `i_prof` is armed and an unsampled step at `i_prof 0` makes no clock
  call at all.  Estimated ceiling: ≤0.15% of the step — a bracket census
  times the measured per-call clock cost on the hpet-clocksource node, where
  one `system_clock` call costs 1.28 µs, at per-step cadence and before the
  one-in-eight duty amortizes it.  It is NOT an end-to-end measurement of the
  landed build; the measured figure is recorded on
  issue #332.  A window of fewer
  than four sampled steps pools into the next window rather than being
  discarded (a frame cadence of 68 steps or more -- the 64-step sampling
  period plus the four-sample floor -- always closes on a long enough one).  Arming is a property of the deck
  (`i_ionosphere >= 1` with `i_amr 0`), not of `i_prof`.
- **New row `ionx`** (`pf_ionx`, issue #332): the ion module's halo exchange.
  The brackets sit INSIDE `iono_exchange_z`, `iono_exchange_z3` and
  `iono_exchange_y`, around their `mpi_sendrecv` groups, so the row is charged
  wherever those routines are called — the transport substeps, the frozen-drift
  refresh in `iono_electro`, the mixed-source conduction pass — plus the
  positivity-retry allreduce inside the `isub` span.  It gives the ion halo
  share its own row instead of leaving it to be backed out of
  `iadv`-`isub`-`iscan`-`icfl`, which the `prof.out` header comment used to
  state and which was never correct.  Because its callers straddle the `isub`
  span, the row supports no subtraction identity of its own either: `isub`
  minus `ionx` is not the transport compute.


## 8 — Checkpoint frame write vs Lustre stripe count (issue #297)

Vehicle: the IonoOpenY deck scaled to Nx=512, Ny=96, Nz=272 (13.4 M cells,
one-way ionosphere, `i_prof 1`), one exclusive ppn=192 node (cn09), three
steps per arm writing one checkpoint frame (`vel.<ext>`, 4,137,838,400
bytes) and one box product (`sub01`, 25,483,183 bytes) per step; the
development site's `/scratch` is Lustre 2.15.8 with two OSTs
(`stripe_count 1` default, `stripe_size 1 MB`); AB+BA order at each rank
count; the rows are the `prof.out` `ckpt` and `vtk` phases divided by their
counts (seconds per frame / per product, rank mean; the rank spread is
below 0.1%).  Gate record: [issue #297](https://github.com/warmx-lab/WARM-X/issues/297) (binary
warmx.new2 = the issue #291-#298 landing).

| arm | np | stripe | ckpt s/frame | write rate GB/s | vtk s/product | wall s (3 steps) |
|---|---|---|---|---|---|---|
| np96_c1_p1  | 96  | 1 | 3.29 | 1.26 | 0.068 | 38.0 |
| np96_c2_p1  | 96  | 2 | 2.72 | 1.52 | 0.078 | 37.0 |
| np96_c2_p2  | 96  | 2 | 2.67 | 1.55 | 0.075 | 36.1 |
| np96_c1_p2  | 96  | 1 | 3.03 | 1.37 | 0.071 | 37.6 |
| np192_c1_p1 | 192 | 1 | 4.54 | 0.91 | 0.136 | 32.0 |
| np192_c2_p1 | 192 | 2 | 5.51 | 0.75 | 0.141 | 34.2 |
| np192_c2_p2 | 192 | 2 | 4.77 | 0.87 | 0.131 | 31.9 |
| np192_c1_p2 | 192 | 1 | 5.45 | 0.76 | 0.127 | 34.0 |

Reading: at np96 a stripe count of 2 (every OST) shortens the frame write by
15-19% (3.29/3.03 s at one stripe against 2.72/2.67 s at two, per 4.1 GB
frame); at np192 the two settings are indistinguishable, because the order in
which the two arms ran moves the number further than the setting does --
4.54 s (AB) and 5.45 s (BA) at one stripe against 5.51 s (AB) and 4.77 s (BA)
at two, an order-swap spread of about 20% -- and the write is slower than at
np96 -- 192 writers on one node contend for the same node egress -- so on this
site the per-node egress, not the OST count, bounds the frame write.  The product write (25 MB) is independent of the
stripe count.  Recipe: `lfs setstripe -c -1 <rundir>` before the first
launch (cost-free; a modest gain at moderate rank counts per node), and
plan the checkpoint cadence around 3-5 s per 4 GB frame per node.  A site
with more OSTs should repeat the two-arm pair before adopting a number.
