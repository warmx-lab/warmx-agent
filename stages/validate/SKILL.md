---
name: validate
description: "Use to certify a solver change: the core set on every landing, the acceptance of a change that moves results, the extended reading, arm provenance, physics gates. Not for a run's own progress or output (use check-run); not for the landing sequence as a whole (use develop)."
---

# validate: certifying a solver change

Correctness is read against independent references and exact properties: closed forms,
manufactured and dense solves, ported third-party kernels, observed orders, conservation,
restart and layout identities, twins held to a registered bound. Byte identity against the last
milestone program reads only that a change moved nothing it was not meant to move. Production is
certified by tolerance. The tiers and their rules are [develop](../develop/SKILL.md)'s; this
skill holds the lists, the runners and the reading of their verdicts.

## The core set

- **The lists**: `core.list` and `extended.list` of `amr_battery/` (`battery.tsv`) and of
  `verify_battery/` (`verify.tsv`); each manifest holds exactly the rows its lists name. One
  row per line, optionally a TAB and `d` (also under the debug build); a comment above a group
  states its stratum (the engine or `src/` directory) and the failure its rows detect. A core
  list is closed under its runner's inputs, the union too; a `rep=posture` row is a control
  tied to a listed gated row (`ctl_of=`, `ztw_diff=` or the exceed form of `hcons=` on the
  control, `ztb_ctl=` on the gated row); a `carried_fail` row only in a verify
  `extended.list` (`check_skillset.py`). A review reads one rule more: dynamic refinement only
  in smoke rows of an extended list.
- **OLD** is `src/warmx.<sha>` of the candidate's base, `git log -1 --first-parent --format=%h
  $(git merge-base HEAD master) -- src config`, its mesh program beside it; **NEW** a copy of
  the candidate's build (`freeze_check` refuses another).
- **The solver tier**, `amr_battery/run_battery.sh` (OLD against NEW) and
  `verify_battery/run_verify.sh` (NEW) over the core lists with the debug subset, is the body
  [`scripts/readings/solver_tier.sh`](scripts/readings/solver_tier.sh) (parts and settings in its
  header), a task file written by `scripts/readings/reading_task.sh solver
  READ_SHA=<commit> READ_RIG=<dir> [KEY=VALUE ...]`.
- **A one-program reading** runs each row once (`AMR_SAME_BIN=1 AMR_NEW_ROWS='.*'`, one
  program as both arguments; the verify runner has one arm): the extended reading, the debug
  subset and the pattern-filled passes.
- **The debug subset** (`dbg`): the candidate's debug build ([build](../build/SKILL.md)) with
  `AMR_TIMEOUT_SCALE=10` and `VERIFY_TIMEOUT_SCALE=10`, from a writable copy of the skill tree;
  read on exit status, fatal tokens and the checker's reports.
- **Budget**: 30 minutes of one node (measured: the AMR core list about 10 minutes for both
  arms, the verify core list about 6 for its one arm, the debug subset about 12 with its
  build). A list that outgrows it is cut by a decision on an issue, never run in part.
- **Verdicts.** A RUN row of class `identity` reads IDENTICAL, DIFFERS or VACUOUS (a failure),
  a row `AMR_NEW_ROWS` names `NEW-ONLY` (a pass when every gate passes); record gates and
  directives gate on every class (`AMRBAT_RESULT:`). A verify row passes on its exit status (0;
  an `expect_fail` row's refusal; 1 on a `carried_fail` row), a clean fatal-token sweep, a
  count of gated lines not below its `gated=<n>` and each reference line (at most five); the
  summary prints `GATED <row> <c>` and, for a rise, `GATED-ROSE <row> <n> -> <c>` (a pass;
  `VERIFYBAT_RESULT:`). Read a task by its `rc` and a fatal-token grep, then the result line.
- **Two trees.** A landing that renames or removes a deck key stages each AMR arm from its own
  tree ([the OLD arm's own tree](amr_battery/README.md#the-old-arms-own-tree): `AMR_SKILL_OLD`,
  `AMR_OLD_TREE`, `AMR_OLD_TREE_DIGEST`, `AMR_HDR_NEW`, `AMR_NEW_ROWS` for the rows it adds),
  and runs each tree's `run_verify.sh` with that tree's programs, comparing the two rigs'
  whole row logs under `solver_tier.sh vcmp()`'s mask (issue #1125). A landing that raises the frame form reads the refusal of its
  parent's frame in its first execution.
- **Where**: a worker-queue task ([worker-queue.md](../run/reference/worker-queue.md)), running
  snapshots of the scripts; on a login node only `--dry-run`, `--census-only` and a body's
  `READ_CHECK=1`. Grammar: each
  manifest's header; procedures: [`amr_battery/README.md`](amr_battery/README.md),
  [`verify_battery/README.md`](verify_battery/README.md),
  [`scripts/gate_common.sh`](scripts/gate_common.sh).

## A change that moves results

The five steps are develop's (*Verification tiers*); the mechanics of three:

- **Step 3**: the core set with `AMR_REBASE='<ERE>'` (full-matched against the arm name: a
  prefix needs `.*`) and `AMR_REBASE_WHY='#<issue>: <reason>'`: a named row is scored as a
  report with its comparison printed ([the words](amr_battery/README.md#the-words-that-name-moved-rows)).
  Size in field units: `amr_battery/pair_distance.py <rig>/arms/<row>_old <rig>/arms/<row>_new`
  (`twin_distance.py` for a slab row). A moved verify row is restated in the landing; a
  landing that adds or removes rungs restates `gated=` from the `GATED` lines of its reading.
- **Step 4**: the rows develop's step 4 selects (by stratum, by the rows of an edited verify
  or tool program, by the reach of a removed deck key or option), a one-program reading of
  the candidate where that step names no OLD arm.
- **Step 5**: the W3 `OneWay` deck (and `TwoWay` where the change reaches the
  ion coupling) from the short restart's trunk frame, np 96, 3 600 model s, slices every 600 s,
  history every 100 steps; milestone and candidate on the committed deck, the floor the
  milestone at np 96 against np 48 with `i_imp_det_sum 0` and `i_ipot_det_sum 0`; read on the
  `diag_bands.py` families `bands` (rms of u′, w′, T′ over 150–300 km), `departure` and `pair`
  (as `measure_w3.py` invokes them) and the history columns, against the floor and the τ of
  [convergence.md](../grid/reference/convergence.md) section 3 (#919). Where the change alters
  the background a frame's state stands against, a window continued from the milestone's trunk
  frame measures the restart's imbalance and not the change (#1123), so the window is read on
  straight runs from t = 0 and the landing raises the frame form. The window ends before
  the case's breaking onset (W3: about 12 000 s) and is not lengthened past it: after the
  onset the two-way rows of two programs that are not byte-identical differed at the level of
  unrelated runs on the one pair read (#1103), so no tolerance applies there.
  On this deck a pair's difference can be amplified inside the window, by the cleanse
  (#930) and by a rise at 60 to 80 km that also occurs without it, so the floor is one
  realization and a difference late in the window does not measure the size of a change:
  [adjudication.md](reference/adjudication.md), *A difference on a deck that arms the
  cleanse*.

## The extended reading

When it is due and how it is recorded: develop. Its content, budget 6 node-hours: both core and
both extended lists whole as a one-program reading of the candidate in lanes side by side, each
confined by `PRTE_MCA_hwloc_default_cpu_list` and holding whole groups of rows that read one
another (the runners refuse a lane that does not); the physics gates below on their standing
vehicles; the debug subset over every row flagged `d` in the four lists; the production build
over those rows with `MALLOC_PERTURB_` 1, then 128 in the task's environment (the runners pass it to the ranks;
[pattern-filled allocation](amr_battery/README.md#what-it-certifies)); the short restart with
`O` and `G` the candidate's own programs; the cost reading, the `prof.out` step row (rank
maximum per step) of the short restart's np 96 legs, run alone on the node, beside the s/step of record
([measured-baselines.md](../perf/reference/measured-baselines.md), *The W3 production pair*):
a ratio to the mean of that record's four arms outside its envelope is read again as the
record's paired reading before it is called a change, and is then a finding for
[perf](../perf/SKILL.md), not a failure of the reading. The body
[`scripts/readings/extended_reading.sh`](scripts/readings/extended_reading.sh) runs it as one
worker task (`reading_task.sh extended ...`), its lanes formed and checked by
[`scripts/readings/lane_plan.py`](scripts/readings/lane_plan.py) from the candidate's lists.

**The short restart** of the maintained decks. `O`, `G` the milestone's `warmx` and
`grid_generation`, `C` the candidate, absolute: the NZ2D W3 `OneWay` trunk of `O` to 7 200
model s at np 96, once per milestone (about 32 minutes), then 200-step restart legs of the
`OneWay` and `TwoWay` decks from its last frame at np 96 and np 48 with `C`, and with `O` where
`O` is not `C` (a leg 1 to 3 minutes). [`scripts/readings/short_restart.sh`](scripts/readings/short_restart.sh)
runs it from the root of the tree whose decks it reads (inputs `R O G C`, the `SAME` and
`DIFFERS` lines, one `SHORT_RESTART_RESULT:` line).

A leg passes on rc 0 and no fatal token, a deck on `SAME` (both hold the determinism keys):
the frames byte for byte, the histories as `hist=xnp` reads a rank-count pair (`xnp`, from
`battery_lib.sh`: a printed zero of either sign, and a location column `<q>_i|j|k` where both
legs print the same `<q>_min`, are admitted, every other word compared), and the headers through `hdr`, which leaves out the layout rows `n_pencil_y`,
`n_pencil_z`, `pcal_np`, `pcal_wmil` and the meter's rates `pcal_rate_c`, `pcal_rate_b`.

A shared-core landing runs it before its fold ([develop](../develop/SKILL.md), *The shared
core*), the legs with `O` too, each read by `same` against the candidate's of its deck and
rank count. Two settings adapt it, set by `solver_tier.sh`: where the landing renames or
removes a deck key, the trunk and the legs of `O` take their decks from a worktree of the
milestone commit (`SR_W_OLD`); a header row the landing adds, removes or redefines leaves
`hdr` for this comparison alone (`SR_HDR_NEW`). Where the candidate raises the frame form,
`solver_tier.sh` refuses part S and the short restart is a task of its own with `SR_G_NEW` the
candidate's `grid_generation`: each program continues its own trunk, its np 96 and np 48 legs
read `SAME` (the certificate), and the trunks' last frames and the legs are read across the
programs as `same` reads them less the `#frame form` row, a report the result line names:
`IDENTICAL` where the landing only raises the form (required: set `SR_X_SAME=1`),
`DIFFERS` where it moves results by intent. The landing's record names every row and field
left out and the reader used.

Before a shared-core fold a failure is a finding of the landing, repaired on the branch
first; where that landing moves results by intent ([develop](../develop/SKILL.md),
*Verification tiers*, steps 1 to 5), the legs of `O` against the candidate's are a report,
each `DIFFERS` recorded with its leg, the candidate's own rank-count pairs still read `SAME`,
and step 5's window decides. In the extended reading a failure is recorded as develop states
for it and located by bisection with the solver tier.

## A row that fails

First the milestone against itself (`AMR_SAME_BIN=1`; a verify row twice on its programs): a
difference one program reproduces is repaired in the row, or the row leaves its list with an
issue. Else prove both arms production (below): the move is the stated intent (step 3) or a
finding ([the order](amr_battery/README.md#reading-a-row-that-fails)). A verify leg that reads
VACUOUS after its source's state moved is restated; a moved zone-twin bound asset is registered
again ([the procedure](amr_battery/README.md#registering-a-zone-twin-bound-asset)).

## Arm provenance and reading a difference

- **Same source is not the same build** (`compiler.spec` is per tree and ignored by git). Prove
  both arms production first: the snapshot's `.prov`/`.spec` sidecars, or `posture_probe` /
  `fn_identity.py --posture`; the production `-O1` binary has zero `_ZGV` references (#58,
  #146, #245).
- **Decide a surviving difference statically**: `scripts/fn_identity.py <old> <new>` lists the
  functions whose executed code differs; `--bss` the layout-neighbour changes.
- Both arms read one `grid.dat`. A comparator that matched nothing reads `VACUOUS`, never an
  identity. Drop `i_restart`, `nt_restart`, `n_steps` before diffing two restart legs' headers.
- Residual classes and merged branches: [reference/adjudication.md](reference/adjudication.md).
  Slices are read through `block_mosaic.py` and `slice_io`, never a hand-parsed VTK.

## Launch isolation and the burst rule

Every scripted launch sets `OMPI_MCA_btl_sm_backing_directory` to a fresh
`mktemp -d /dev/shm/warmx_sm.XXXXXX` and removes it after the launch. A production arm that fails
in the MPI layer during a burst while its bounds-checked and perturbed arms run clean is re-read
by a repeat burst of at least 24 launches before it is read as a solver defect
([site-vega.md](../../warmx/reference/site-vega.md), *Site-specific pitfalls*).

## A new site or a fresh clone

Rebuild OLD from the milestone commit with the site's toolchain (`git worktree add <rig>/old
<sha>`; in its `src/`: `./configure; make all; ./snapshot_milestone.sh warmx grid_generation
<verify programs>`); never compare programs of two toolchains or postures. Site values are keys
of `skill/warmx/reference/site-<name>.env` (`skill/warmx/scripts/site_env.sh`); a row whose site
data the site lacks is skipped by name and the battery reads FAIL.

## Physics gates

A physical property carries a threshold, hence a **regime** (outside it a rung withholds with a
located reason) and a **non-vacuity control** (an arm that must FAIL, or a named certificate
that discriminates); a control that passes leaves the gate uncalibrated: lengthen the window,
never lower a bar. `gate_common.sh gate_result()`: PASS 0, FAIL non-zero, WITHHELD 0.
[reflect_gate](scripts/reflect_gate/README.md) (an open lateral face lets an outgoing wave
leave), [striping_gate](scripts/striping_gate/README.md) (no 2-cell mode at an in-band zone
interface), [seam_gate](scripts/seam_gate/README.md) (the carry corrects every crossed
interface and the mass budget closes), [ridge_gate](scripts/ridge_gate/README.md) (a ridge's
wave holds the linear drag, flux and amplitude), and `iono_verify`'s floor-lock rungs (`iv_fl8`).
In the extended reading each gate runs on the gated vehicles its README states:
`twin_reflect.sh` its eight arms, `ridge_gate.sh` its two (h1, h2) beside them; `seam_gate.sh`
`IonoZoned3D` with and without the budget and `IonoThreeSeam3D`, and its decider `seam_close.py` the trunk the candidate ran in the short
restart; `stripe_gate.sh` rungs S1 and S3 on the newest `slc_xz01` frame of that trunk,
without the milestone replay of its rung D (`tests/test_striping_diff.py` pins the analyzer
on planted mosaics; that frame carries no control of its own). A gate whose verdict is
WITHHELD or VACUOUS on its standing vehicle is a finding: the vehicle has left the regime.

A twin against a base engine: `history.out` prints seven significant digits, so it admits no
finer relative bar; where the step ratio is not 1 the step-dosed filters differ everywhere.

## Authoring rows and readers

- A row enters a list with the failure it detects stated in its stratum comment, a new row
  `extended.list`, `core.list` only as a reference certificate or a row with a catch record.
  A list's ceiling is its row count, which the lint holds equal (`check_skillset.py`
  `LIST_CEILINGS`): a budget against growth without a decision, never a bar to a needed row. A row that reads a defect, a
  numerical path or a configuration no listed row reads is added with the ceiling raised by
  one in the same commit, whose message states what it detects and why no listed row does; a
  row that repeats a listed row's reading replaces that row or is not added; a row that
  leaves lowers the ceiling with it, and the sentences of the design records
  (`skill/warmx/reference/arch-*`) and the manual (`doc/source/`) that state its reading are
  restated as design: search them by the row's manifest records, rung selectors and control
  words, since many name no row. A row that one program does not repeat is repaired or
  leaves its list with an issue.
- Each subsystem holds a certificate that varies sign, dimension and edge. A certificate whose
  PASS could be vacuous keeps a failable control (a plant in the verify program, or a
  verify-only word on the NEW arm); one read against an independent reference owes none. An
  IEEE flag bracket stays inline in its caller (#910).
- A verify row's reference lines name the verdict of an independent reference or of an order
  (a golden cross-check, a ladder's order, a dense solve), never a count of rungs or a value
  round-off moves. Three verify rows carry a failing rung (`carried_fail`) in
  `extended.list`: each is the only host of passing reference rungs.
- Read the realized layout (`n_pencil_*`) from `params.out`; capture a fixture from the
  producing program; a hygiene reader parses the program's count
  fields, never counts matching lines (the verify runner's count of gated lines is a floor on
  what a row gates, not a hygiene reading); a control whose plant may never land prints
  VACUOUS.
- A test exercises a tool's logic, never restates manifest rows
  ([`tests/test_battery_manifest.py`](tests/test_battery_manifest.py) holds the structural
  rules); the suite runs on a compute node.

## What the stage keeps

Every tracked file under `skill/stages/validate/` outside `tests/` and `assets/` is named in
`entries.tsv` with its kind, consumer and recurring task; `check_skillset.py` refuses an unlisted
file and an asset no manifest row stages. A reader or vehicle that serves one issue stays in the
campaign rig.
