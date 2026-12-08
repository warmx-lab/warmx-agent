# Measured baselines, adopted levers, and the measured-negative ledger

The measured record of the 2026 efficiency campaign on the np192 production
two-way class (256×256×432, `i_dycore=1, i_ionosphere=2`), kept
so future work starts from the adopted posture and does **not re-attempt a
recorded negative**. Quantitative evidence lives in the cited GitHub issues;
this file is the index. Update rules at the end. No per-landing section is
added (Update rules): the measurement narrative of a landing is on its issue
and in its commit message (`git log --grep '#<n>'`).

- [The production baseline ladder](#the-production-baseline-ladder)
- [Current baselines](#current-baselines)
- [The measured layout objective of issue #276](#issue-276--the-measured-two-block-layout-objective-the-exact-band-cut-partitioner-and-the-unzoned-coverage)
- [The NZ2D W3 production pair of issue #490](#the-nz2d-w3-production-pair-on-the-closed-domain-top-face-issue-490)
- [Adopted levers and where each lives](#adopted-levers-and-where-each-lives)
- [The measured-negative ledger](#the-measured-negative-ledger)
- [Reading and certification rules](#reading-and-certification-rules)
- [Measurement vehicles](#measurement-vehicles)
- [Update rules](#update-rules)

## The production baseline ladder

Whole-step cost at np192 on the production two-way class, 12-step gate
windows unless noted. Entries are measured on the stack current at that
date — figures are not comparable across rows beyond their ordering, and
savings on the same profile row do not add. Rows through 116.3 → 74.5 are
at the certified-bitwise cadence-1 posture; from the `n_iono_ref_cond 4`
adoption on, figures are at the production recipe posture (the key removed
by issue #601).

| s/step | What landed | Issues |
|---|---|---|
| ~1000 → 357 | Electrostatic preconditioner repairs (face-only palindromic composite, direction-adaptive coarse stage) + certified backward-error exit | #11, #112, #134 |
| 357 → 267 | In-place ion-solver ladder: per-segment true bandwidth, sub-unit ownership granularity | #137 |
| 266.2 → 116.3 | Conduction kernel-stream rework (right-looking factor, batched sparse-start condensation) + scoped `-O3` band-kernel unit — byte-identical throughout | #139 |
| 116.3 → 74.5 | Electrostatic collective restructure, ownership rebalance, partitioner weight repair (icfl 17.1 → 5.0 s/step) | #143 Waves 0–2, #144 |
| ≈74 → 67.0 | `n_iono_ref_cond 4` reference-conduction cadence adoption (fidelity-certified; the recipe posture starts here; the key removed by issue #601) | #143 Wave A four-arm table; fidelity #110, parameter #137 |
| 67.0 → 41.3 | Inexact-Picard inner forcing + Anderson (recipe), odd-even y fold (window CG 7354 → 2005) | #143 Wave A |
| 41.3 → ~30.7 | Whole-node rank pinning (`--map-by core --bind-to core`) | #152 |
| 31.4 → 29.6 | Multi-metric segment-split partitioner cost model (zero-band ranks 106 → 74; 31.4 = the re-measured baseline on the pinned stack) | #150 |
| 29.6 → 26.4 | Residual-tracking inner forcing + extrapolated warm start (recipe), zero-transport x-sweep skip, AVX2 no-FMA scoped compile, sparse-offset fold, coefficient-gather cache (chained across sessions; the #158/#159 measured pair is 29.1 → 26.4) | #110 record, #138 follow-on, #158, #159 |
| 26.4 → 24.3 | `n_pencil_y` 2 → 4 (band-quantum load balance; electro solve 13.1 → 8.6 s per 12-step window, ≈1.1 → 0.7 s/step, at identical CG) — adopted into the launch deck | #110 record |

Sustained long-horizon figure on the adopted recipe: **21.3 s/step** over a
1,070+ step, 6+ hour soak (the 12-step gate window reads higher; plan
walltimes on the sustained figure).

## Current baselines

Each row is a baseline that later work is judged against; its table follows the rows where one row cannot hold it.
Provenance: the rows of this section were read on the programs they name; those before master e1178e9c4 ran under the grid-scale filter form of record that precedes the rule of issue #903, and they are restated with the re-baselining of the terrain suites (issue #909).

| Class | Program | Posture | Ranks | Window | Figure | Issue |
|---|---|---|---|---|---|---|
| The production pair of NZ2D W3_20250625, on the 1544 x 1 x 432 terrain mesh with `i_ovmix 1` and `c_ovmix 0.3` | The reading of record on e1178e9c4 (`warmx` md5 ebab46310e54), #986 | the IMEX core, the two-way leg branched at the trunk's step 7 008 | np 96; the two legs on one 192-core node, one socket each, concurrently for most of their walls; the cost pair alone on the node | the whole leg; the cost pair 200 steps per arm from the trunk's 2-h frame, N O O N against 16bea45f6 | the leg rows read under the shared node's condition and not a cost baseline; the program's cost by the paired ratio R with its envelope: the two tables of *The W3 production pair on e1178e9c4* | #986 |
| The W3 zone-engine baseline (the defended baseline of the zone engine) | db3ae4ab | NZ2D W3 `DiffusionIMEX` restart, 1544-column mesh | np 48, 96 and 192; OneWay np 96 | 200 steps per arm, exclusive node | seconds per step with the share of the step, frames byte-identical across np: the table of *The W3 zone-engine baseline on db3ae4ab* | #488, #489, #522, #468 |
| The tables of record (the defended baseline of the W3-1536 forest against the zone engine) | the program of the conduction halves, the conserved regrid transfer, the concave corner, the sponge predicate and the refined overturning closure | closure-free posture (valid to 12 600 s) | Z G G Z at np 48 and 96, three arms at np 192, medians | windows A, B and C' | step less output: the tables of *The cost tables of record of the W3-1536 forest* | #347, #566 |
| Defended-baseline note: the transport positivity retry | -- | -- | -- | an identical-trajectory 23 100-step trunk pair | costs +3-5 % of the 2-D two-way class's step (+3.8 % on the trunk pair) | #262 |
| The design gate of the forest-resident plasma: ion advance cost per ion cell per substep on a refined forest against a uniform-fine slab, `g_ion <= 2.0`. | -- | IonoAMR two-way, level-1 band 150-250 km (V3) against the halved-spacing slab twin (V4) | np48 | -- | `g_ion` = 1.37 (1.13 against `i_pencil_ion 0`), critical-rank ratio 1.34, `G` (step per leaf cell) 1.28 -- PASS; per model second the forest takes 0.92 of the slab's wall time. The level-0 tiling is the certificate vehicle, not a production posture; the design's cost gate is the refined-forest measurement of issue #461. | #461 |

### The W3 production pair on e1178e9c4

| leg | steps | s/step | wall s | wall s per model s | wall s per simulated hour | `iono` share | `ipot` s/step | Krylov per solve |
|---|---|---|---|---|---|---|---|---|
| W3 OneWay | 56 863 | 0.33435 | 19 016 | 0.4402 | 1 584.7 | 0.5623 | 0.07703 | 14.026 |
| W3 TwoWay | 48 552 | 0.50089 | 24 323 | 0.6756 | 2 432.3 | 0.7052 | 0.08091 | 15.209 |

The `iono` share is the ion row's rank mean over the step row's rank mean, `ipot` s/step the
potential row (max rank) per solve at one solve per step, and the Krylov count is the live
potential's iterations per solve. The two legs ran on one 192-core node, one socket (96 cores)
each, the branch launched 2 003 s after the trunk, so they ran concurrently for most of their
walls: every wall and rate of this table, and TwoWay over OneWay per model second (1.535), is
read under that condition and is not a cost baseline. The cost of this program against the one
before it is the paired reading of record of #986: each deck ran 200 steps from the trunk's
2-h frame (step 7 008) at np 96 on cores 0-95 of an otherwise idle node, in the order N O O N
(N e1178e9c4, O 16bea45f6), an arm's cost its `prof.out` step row's rank maximum over its
steps, R the geometric mean of the two orders' N/O ratios and its envelope the two ratios
widened by the larger same-program spread:

| deck | s/step N, O, O, N | R | envelope | reading |
|---|---|---|---|---|
| W3 OneWay | 0.29579, 0.29694, 0.29497, 0.29692 | 1.0014 | [0.9895, 1.0133] | UNCHANGED |
| W3 TwoWay | 0.47940, 0.45432, 0.45539, 0.45746 | 1.0296 | [0.9588, 1.1010] | UNCHANGED |

The two arms of each program are byte-identical in frames and history outside the layout
meter's header rows, and the TwoWay arm's history rows equal the branch leg's at the same steps.

### The W3 zone-engine baseline on db3ae4ab

| row | np 48 | np 96 | np 192 | OneWay np 96 |
|---|---|---|---|---|
| step | 1.1119 | 0.7796 | 0.7491 | 0.5545 |
| wall s per simulated hour | 4064 | 2850 | 2738 | 2027 |
| `iono` | 0.9221 (82.9 %) | 0.6958 (89.3 %) | 0.6764 (90.3 %) | 0.4692 (84.6 %) |
| `ipot` | 0.2137 (19.2 %) | 0.2387 (30.6 %) | 0.2461 (32.8 %) | 0.2387 (43.1 %) |
| `isub` (substep body) | 0.5011 (45.1 %) | 0.2955 (37.9 %) | 0.2443 (32.6 %) | 0.1478 (26.6 %) |
| `imexd` | 0.1401 (12.6 %) | 0.0605 (7.8 %) | 0.0516 (6.9 %) | 0.0623 (11.2 %) |

The Sep-6 frame `vel.007024` of the 1544 run tree is not a state of the current program (it grows an x-uniform w at 121 km); the W3-1536 vehicle (Nx 1536, its own trunk) replaces it (*Measurement vehicles*).

### The cost tables of record of the W3-1536 forest

Without the overturning closure all three W3-1536 configurations terminate with T < 0 on one
lower-thermosphere cell: the key-off dynamic forest at 12 639.5 s (107.9 km), the keyed dynamic
forest at 12 872.4 s, the zone engine at 13 225.6 s. Cause: the primary mountain wave overturns
where only molecular dissipation acts, and the closure-free 2-D solution carries a shock-like front
to the grid scale; the remedy is `i_ovmix 1`. Readings of record on the closure-free posture stand
within these horizons. W3-1536's production recipe takes `i_ovmix 1` on both engines (decision on
issue #347).

| window | np | Z ms/step | Z s/h | G ms/step | G s/h | G/Z per step | G/Z per hour |
|---|---|---|---|---|---|---|---|
| A | 48 | 644.15 | 2 378 | 671.77 | 3 729 | 1.043 | 1.568 |
| A | 96 | 384.18 | 1 418 | 424.97 | 2 359 | 1.106 | 1.664 |
| A | 192 | 364.66 | 1 346 | 372.02 | 2 065 | 1.020 | 1.534 |
| B | 48 | 695.87 | 3 699 | 990.10 | 10 700 | 1.423 | 2.893 |
| B | 96 | 418.21 | 2 223 | 609.58 | 6 587 | 1.458 | 2.963 |
| B | 192 | 404.12 | 2 148 | 489.18 | 5 287 | 1.210 | 2.461 |
| C' | 48 | 616.45 | 3 643 | 1 066.22 | 12 644 | 1.730 | 3.471 |
| C' | 96 | 412.34 | 2 437 | 645.39 | 7 654 | 1.565 | 3.141 |
| C' | 192 | 402.26 | 2 377 | 523.76 | 6 212 | 1.302 | 2.613 |

Window C' on the closure posture (`i_ovmix 1`): G/Z per hour 3.912 / 3.492 / 2.832 at np 48 / 96 /
192; the closure costs the forest 1.12-1.16 times its step and the zone engine 1.02-1.03. Windows A
and B on the closure posture are not read. The ion vote on W3-1536 (np 192, 4 800 s): 6 225 s per
simulated hour.

The defended baseline's posture: on the zone engine a W3-1536 step reading compares against the W3
zone-engine baseline (db3ae4ab) and the cost tables of record with no conduction factor; the keyed
static forest keeps the host route of issue #494 with the split on the host field, its factors
stated on issue #494. The readings, the substep count the field-aligned spacing allows and the keyed
static forest's factor are stated on issue #601; the cost tables of record above were read on the
split diagonal tensor, and a W3-1536 step on the program of issue #601 or later compares against
them with that factor stated.

## Issue #276 — the measured two-block layout objective, the exact band-cut partitioner, and the unzoned coverage

Evidence: the issue #276 closing comment.

**The measured objective (the issue's step 1).** The whole step on the coupled 3-D class is a sum of
barrier-separated blocks with two currencies: the neutral-dynamics blocks follow max-over-ranks
CELLS and the ion blocks (transport substeps + potential solve) follow max-over-ranks BAND cells,
plus a layout-invariant floor — fitted per block on the six archived #275 M2 arms with no parameter
fitted to the step totals; assembled step predictions -0.46..+0.86% (np8) / -2.31..+0.86% (np16),
correct L0/L1/L2 ranking at both rank counts. The historical blended single-weight form
misidentifies the critical rank on 3 of 6 arms (the recorded 1.4x-vs-1.25x isub-spread discrepancy
resolves as wrong currency + a large flat floor). Block-sensitivity ratio (band/cells per cell) 9.4
(np8) / 11.0 (np16): 10.0 is therefore the `w_pencil_ion` value fitted here, and on this class and
rank count the selection is flat in the weight at and above it. (Both statements are scoped to this
class as of issue #306, which measured the flatness failing at another rank count on another class,
and 10.0 is the FALLBACK of a per-leg resolution (issue #332) rather than the value every armed run
consumes.)

**Straddling the band bottom measured a NET COST** even with the
transport sweeps floored: the pre-registered confirmation screening
(cn13 exclusive, one task) measured the straddle-free L2 layout at
223.93 s/300 against the two straddling optima C1 229.39 and C3
226.41 (identical CG everywhere; OLD-binary L2 anchor 233.54
reproduces the archived 234.41).  The residual mechanism is the
potential solve's per-iteration loops over a pencil's FULL slab;
the backed-out penalty class 0.04-0.07 of a band cell per sub-band
cell sits at the model's precomputed 0.045-0.053 crossover, which
is why the straddles lose narrowly.  The shipped partitioner
therefore makes the band bottom a mandatory cut (with a thickness-
floor guard and a feasibility fallback); at the recommended weight
it reproduces the measured-best layout exactly.

**Measured adopted-lever rows (all payload-identical under the
standing certificates):**

- The sweep floors (`iono_sweep_y` per-level floor, `iono_sweep_z`
  window restriction, `iono_fill_y` band-floored variant): -4.1%
  whole step on the coupled 3-D class at the standing L2 layout
  (233.54 -> 223.93 s/300, np8, bit-identical in situ), engaging on
  any layout with sub-band-owning ranks.
- The exact partitioner on the armed np96 2-D production class
  (TwoWayNight replay, the deck's live `w_pencil_ion 1.2` of the
  time; `i_pencil_ion 1` at the present defaults selects the same
  cuts on this class, mirror- and echo-verified): whole
  step 51.03 -> 48.95 s/100 (-4.1%) at IDENTICAL CG totals; peak
  per-rank cells 9264 -> 7720 at unchanged peak band 4632; the
  declared layout re-baseline of the armed class (`dims.out` moves;
  every payload byte-identical; the w=0 pair fully byte-identical
  including `dims.out`).
- Unzoned coverage (previously excluded entirely): the shipped
  band-cut selection measured -7.0% whole step on the unzoned 3-D
  coupled class (IonoOpenY np8, 2636.4 -> 2451.3 s/300,
  exclusive-node sequential pair) — the low edge of the modeled
  -7..-12% window.  On the unzoned 2-D one-way class the shipped
  selection measured NO gain (IonoQuiet np8, 7.234 -> 7.371 s/300,
  +1.9% on a 7-second vehicle — noise-class); a superseded
  intermediate build whose selection could straddle the band bottom
  had measured -16.3% there, i.e. the mandatory band-bottom cut
  (selected by the coupled-class screening, where straddling
  measures WORSE) forfeits the straddle-balanced layout this tiny
  2-D vehicle preferred.  Recommendation for the unzoned 2-D class
  therefore stays `i_pencil_ion 0`; the 3-D recommendation stands.

**The layout intent as a deck record.**  The measured selection above is
carried by the `iono_band_layout` posture of the case model
(`skill/stages/case-setup/case_model.yaml`), which cites this section as
its certifying record and fixes exactly

<!-- posture: certifies iono_band_layout -->

```
i_pencil_ion 1
```

The three cost-model controls the armed partition consults
(`w_pencil_ion`, `f_pencil_ncap`, `n_pencil_zmin`) are internal-tier
overrides, so the posture fixes the intent key alone; and the routing
model notes the neutral result on the unzoned 2-D class (an advisory
row; the posture stands, as the solver admits it with a NOTE).  `f_pencil_ncap` and `n_pencil_zmin` carry the certified values
above as their `set_labels.f` defaults.  The weight does not: an absent
`w_pencil_ion` is RESOLVED by the run from its own calibration record (issue #332)
and 10.0 is the fallback taken where no record exists, so the rows above --
measured at the compiled 10.0 -- are reproduced by a first leg and by any leg
that states the key, and a calibrated chain may select a different layout on a
later leg.

**The y question (issue #277).** Per-cell iono cost is y-uniform on every committed path (no
state-dependent per-cell iteration exists; measured y-pair asymmetry 0.25%), and no committed
forcing can structure per-cell cost in y (the y-structured drivers are RHS-only) — a y-imbalance
vehicle is not constructible without new physics; recorded as a derived negative. On clean hardware
the shape at fixed rank count moves the solve ~10% and the whole step ~13-22% on this vehicle
(58.4/65.7/71.0 s/100 at np16 across npy 1/2/4; 35.4/37.6/40.6 at np32), the whole-step spread
dominated by the ion transport advance (`iadv` 17.4/20.7/25.3) — i.e. by band-cell balance at the
measured unarmed posture (`i_pencil_ion 0`), where npy1's thin pencils split the band most evenly;
the armed partitioner supplies that balance at any shape, so the ordering is NOT established at the
armed posture (single unpinned arms in a fixed run order — indicative, not a rule). The CG
trajectory is layout- and rank-count-invariant across np5/np8/np16/np32 on this vehicle (the np96
leg of the certificate is the 2-D production class's own sequence). No `n_pencil_y >= 2` rule is
warranted for the coupled zoned 3-D class and none is documented; the adopted `n_pencil_y 4` row of
the np192 production ladder above is unaffected (a different class and geometry — the same
band-balance mechanism selects the opposite direction there).

**Measured negatives recorded this campaign:** the straddling optima C1/C2/C3 on the coupled class
(above; the pin-probe pattern reproduces them for future study); bitwise layout invariance did NOT
extend to the unzoned 3-D COUPLED PAIR at `i_ipot_det_sum 1` (CG drift 0.03% across layouts at equal
ierr3/convergence class; the 2-D unzoned and every zoned class were bitwise) — the "mixed y
channels" adjudication recorded here was REFUTED by the issue #280 enumeration and dual-key pairs:
the potential solve chain was already fully det-sum covered, and the drift came from the IMEX Krylov
diffusion inner products (`i_imp_det_sum` was 0 in those arms; the layout-invariant zoned vehicle
ran the former super-time-stepped deck value, which has no such inner products -- that deck now
runs the Krylov solve and carries both det-sum keys). With both keys armed the unzoned 3-D coupled
pairs are payload-byte-identical at identical CG 97341 across npy1/npy2/npy4 and z-split changes,
measured on the PRE-#280 binary — the drift was never in the potential solve, so no code change was
needed for this class; the #280 landing closes the residual diagnostic escapes (the `ipot_resid.out`
per-level sums and the history/restart export-sink ledgers), whose armed-mode fold adds an
Lz*13-word world allreduce (plus a per-xy-group allgatherv at n_pencil_y>1) per history/checkpoint
record in place of the 13-word gather — history-cadence payloads, off the stepping path. Armed-mode
cost row (indicative; sequential arms on the shared gate node): the 20-step IonoOpenY np8 vehicle
ran 319.3 s at both keys 0 and 381.1 s at both keys 1 (~+19% whole-run, the per-iteration
ordered-fold collectives of both solvers — the instrument's known price class, paid only on armed
decks); a deck-key/file layout-pin mechanism was declined (the selection is a deterministic pure
function at a fixed factorization and the armed echo prints the layout with its reproducing keys;
the temporary `pencil_pin.txt` probe pattern covers one-off studies). Issue #332 partially REVERSES
that decision rather than deleting it: the selection stays a deterministic pure function, but of one
more input -- the calibration record of the restart header -- so a chain that must hold one layout
now PINS it by stating `w_pencil_ion`, which is the pin mechanism the declined option asked for,
obtained from the key that already existed and with no new file.

## The NZ2D W3 production pair on the closed domain-top face (issue #490)

The NZ2D W3_20250625 `DiffusionIMEX` pair (1544 x 1 x 432 terrain mesh, three zone interfaces, `i_ovmix 1`, `c_ovmix 0.3`): one-way trunk cold-started to 43 200 s and two-way leg branched at the trunk's first 2-h frame, np 96, one leg per exclusive node, read on 8a9619ae over the whole leg (`prof.out` step row; wall from the task log; wall per simulated hour over the leg's own model time), beside the program before the closed face (a4289aba, the same inputs) and the record of 2026-09-08:

| leg | steps | s/step | wall s | wall s per simulated hour | `iono` share | `ipot` s/step | TwoWay/OneWay per step | a4289aba s/step | 2026-09-08 record s/step |
|---|---|---|---|---|---|---|---|---|---|
| W3 OneWay | 58 663 | 0.3267 | 19 167 | 1 597 | 0.582 | 0.078 | -- | 0.3249 | terminated at 12 684 s |
| W3 TwoWay | 51 048 | 0.4667 | 23 829 | 2 383 | 0.713 | 0.083 | 1.429 | 0.477 (to its stop at 20 672 s) | terminated at 12 642 s |

The neutral rows of the TwoWay leg read its OneWay leg's (0.134-0.137 s/step; 0.091-0.093 on the NZ2D W1_20250528 pair of the same reading); the TwoWay increment, 0.140 s/step (0.138 on W1), is the reference companion (`radv` + `rphot` + `rcond`, 0.119 s/step on both windows, 85-87 per cent of it), the rest the doubled substep-scan and ion-halo rows. Potential Krylov iterations per solve 14.39 and 15.27 (a4289aba 13.15 and 14.59 to its stop; the W1 pair 5.85 and 6.19, a4289aba 5.64 and 5.92). Record, with the W1 pair read beside it: [issue #490](https://github.com/warmx-lab/WARM-X/issues/490).

## Adopted levers and where each lives

Link, never duplicate — each lever's authoritative statement:

| Lever | Home | Issues |
|---|---|---|
| Whole-node rank pinning (`--map-by core --bind-to core`) | [launch-hpc](../../run/reference/launch-hpc.md#generate-the-batch-script-do-not-hand-edit-templates) | #152 |
| `-O1` tree posture + two scoped `-O3` rules (the band-kernel unit carrying the AVX2 no-FMA guard set, `-ffp-contract=off` load-bearing; and the IMEX diffusion unit) — since #245 the posture is emitted by `config/configure` (gnu branch) rather than applied as a post-`configure` edit, so `make opt` restores it | [build](../../build/SKILL.md) · [site-vega §Toolchain](../../../warmx/reference/site-vega.md#toolchain) · `doc/source/user/build.rst` §Optimization posture | #143, #146, #158, #245 |
| Exact ion-band z-pencil partition `i_pencil_ion 1` (default 0, bit-identical; issue #276 replaced the greedy with the exact band-cut partitioner under the measured two-block objective, and issue #281 made the intent key the sole arming condition — the internal controls it consumes need no deck record: `f_pencil_ncap 2.5` and `n_pencil_zmin 2` are certified defaults, and the band weight is RESOLVED per leg from the calibration record the checkpoint header carries, falling back to the compiled 10.0 on a first leg and pinned by a stated `w_pencil_ion` (issue #332), so `i_pencil_ion 1` alone reproduces it. The selection is flat in the weight only at and above the coupled zoned 3-D class that fitted 10.0: issue #306 measured the same mesh at np48 selecting a layout 8.90% more expensive per step than the weight-1.2 layout, which is why the weight is measured rather than compiled; unzoned decks are first-class; the np96 production decks re-baselined at −4.1% whole step, and the present defaults select the same cuts there as the `w_pencil_ion 1.2` those decks carried before; the #275 `2.2/2.5/2` posture and its −27% row are the interim-greedy record; `w_pencil_host` was retired with the uniform host raster at #256) | [parameter catalog](../../../warmx/reference/warmx-inp-parameters.md) · `doc/source/user/zones.rst` | #150, #275, #276, #281, #306, #332 |
| Electrostatic recipe flags: `i_ipot_extrap` (default 0, bitwise-inert there; the second-order warm start of the driver solve's initial guess, a guess only). The four keys that stood beside it -- `i_ipot_conv_be`, `i_ipot_anderson`, `ipot_tol_in`, `i_ipot_ew` -- and the two-way damping `ipot_pic_relax` all configured the lagged-Hall Picard outer and were removed with it at issue #386; the zoned in-band recipe they formed (zero inner-CG cap exits against the archived posture's 103 over the full night window and 1,326 over the dawn continuation, and −20.2 % night / −8.7 % day per step on same-binary same-node pairs, issue #266) is now a historical cost record rather than a lever | `doc/source/theory/ionosphere.rst` · [parameter catalog](../../../warmx/reference/warmx-inp-parameters.md) | #11, #143, #110 record, #248/#256, #266 |
| Reference-conduction cadence `n_iono_ref_cond 4` (fidelity-certified; default 1; RETIRED: the key removed by issue #601, whose thermal block conducts at every substep, so the lever no longer exists) | `doc/source/theory/ionosphere.rst` | #110, #137 |
| Odd-even y fold `i_iono_yz_fold` (default 0; declared rounding-level re-baseline when on; RETIRED: the key and the fold removed by issue #621, the y-z plane bands serving the open ion y alone since #536, where the fold is inert, so the lever no longer exists) | `doc/source/theory/ionosphere.rst` | #143 Wave A, #158 |
| Profiling instrument `i_prof` | [file-flow §2](../../../warmx/reference/file-flow-and-invariants.md#2-key-files) · `doc/source/user/running.rst` | #129 |
| **Analytic zone-interface seam rows of the multilevel potential preconditioner** — no key, no default: the two rows a zone interface touches are assembled in closed form from the interface closure's own frozen tables instead of being recovered by colored probing, so the setup applies the fine operator not at all on any deck class.  The cost it removes is the probing's operator applications, 144 probes per level per refresh on `IonoZoned3D` and 39 on the `NZ2D` leg, of which the level-1 probes are applications of the world-collective level-0 operator and the level-2 probes are applications of the stored level-1 stencil (a halo and a matvec, no collective): over the twenty refreshes of the 20-step `IonoZoned3D` window at np8 the multilevel setup falls from 3.16 s to 0.35 s (0.158 s to 0.018 s each, a factor of nine) and the window's potential solve from 7.22 s to 4.41 s (-39 per cent), and the same operator to round-off means every Krylov count of the issue #394 sweep is unchanged on every leg.  Composite ion arms are a declared re-baseline for the landing (the last bits of the iterate move); neutral and single-zone arms are byte-identical | `doc/source/theory/ionosphere.rst` | #392 |
| **The coarse levels of the multilevel potential preconditioner own their z tiling** — no key, no default: per zone the coarse levels' ACTIVE rows are balanced over ALL of that zone's `mpi_comm_xz` members, because the native slabs are balanced in DEPTH while the coarse levels live on the active rows alone, so the ion floor and the zone boundaries left the shares uneven (`IonoZoned3D` np8: four of eight ranks hold no active row and the busiest 7680 level-1 cells against a balanced 5568; the `Ny = 4` strip np48: seventeen of forty-eight below the floor, 29088 against 19392).  The V-cycle is the critical rank's stencil matvec on every 3-D class (65-75 % of its apply seconds, the coarse transposes 3-10 %, the halo 1.5-4 %) and its time tracks that rank's cells (`IonoZoned3D` 5.51 / 2.70 / 1.55 s at np4 / np8 / np16 for 16512 / 7680 / 3840 cells), so the balance is worth the ratio of the two counts.  MEASURED on the V-cycle's own census seconds (the multilevel `apply` line, `warmx` 42b991c50cdb against the pre-change `warmx` 639d6e5021ba, worker78/cn15, 20-step windows on the 3-D decks and 3 to 6 steps on the production legs; exp/H2D against exp/NEW5 in the issue #392 record): `IonoZoned3D` at np8 2.58 -> 1.43 s (1.80x, and 1.80x / 1.79x at the other two field orientations), at np4 5.37 -> 3.86 (1.39x), at np16 with `n_pencil_y 2` 1.43 -> 0.84 (1.70x); `IonoTwoSeam3D` 2.20 -> 0.95 (2.32x) and 1.16 -> 0.53 (2.19x); the stretched two-zone vehicle 4.76 -> 2.80 (1.70x); the `Ny = 4` strip at np48 1.85 -> 1.21 (1.53x, the cleanest read on the tiling alone since a single-zone deck gets nothing from the trim); the single-zone twin 2.21 -> 1.85 (1.19x) and `IonoOpenY` 2.90 -> 2.41 (1.20x), which fall short of the cell ratio because the matvec is 65-75 % of the apply and the trim is inert on a single-zone deck; the `Ny = 1` production class neutral (`NZ2D` 0.39 -> 0.38 s inside a step of 4.976 -> 4.987 s, within its own run-to-run spread).  The ~1.5x at the 3-D production posture (np192) is a PROJECTION from the cell counts, not a measurement.  Bought with two `mpi_alltoallv` over `mpi_comm_xz` per V-cycle (one double per level-1 cell of the window each way, profiler row `mlrd`, 1-4 % of the apply it balances) and one per coefficient refresh for the assembled level-1 stencil; a zone whose balanced tiling is already its native one -- every zone the ion floor does not cut -- is served by a rank-local copy with no collective at all, which on the `NZ2D` leg is 22 of 96 ranks including the critical one.  The per-plane y-range trim of the matvec rides with it (75 -> 45 box entries per cell on the 4:1 composite class, measured alone on the np4 leg, where zone 1 holds all 172 of its active rows on a single z slot so the tiling cannot move the critical rank: 1.39x there), and the census reports per level how many active planes the matvec evaluates at each y half width (`IonoZoned3D` at np8 reads 191 planes at `|dj| <= 1` and one at 2), so the trim's engagement is a printed fact.  Byte-identical to the pre-change binary -- the SOLVER: `history.out`, every checkpoint frame and every per-solve Krylov count -- on all eighteen sweep legs and on a raised-floor leg that puts a zone below the balance's row-count restriction, because the V-cycle's arithmetic is per cell and per line and contains no reduction (the verification harness's own unordered world diagnostic sums move at their round-off floor with the ownership, which is excluded by construction) | `doc/source/theory/ionosphere.rst` | #392 |
| **The zoned IMEX diffusion preconditioner's z sweep is one cross-interface line TREE** — no key, no default: on a `k_interface` deck the z line runs through the whole zone stack on the world composite-column partition instead of being clamped at every zone boundary, so the interface coupling the operator carries is inverted rather than left to the iteration.  Measured on NZ2D W3 (three thermospheric interfaces) with the binary this landing ships: per-solve PCG count 16-17 -> 10-11 and the whole step −22.7 % at np 96 / −24.3 % at np 48 (−23.3 / −27.2 % on the tree-only binary; a band, since one pair spans 7 %), with `imexd` −28 to −30 %; the `Ny 16` strip 24-26 -> 14-17 iterations and the step 113.1 -> 84.6 s at np 96, one battery run per arm.  `ccol` (2.62 s) costs slightly LESS than the `zcol` it replaces (2.77 s) at np 96 and `ipzt` is exactly zero there.  Where a deck's solve already converges in four iterations it can only cost: +0.25 % of the step on `IonoZoned3D` np 24 and +3.0 % on `IonoThreeSeam3D` np 8, the one deck whose coarsest zone has four x columns so every rank count above four is served by rank groups.  What a line cannot take is measured and left open: the x-y-z PRODUCT exceeds its own uniform-raster band by 1.33-2.93x on synthetic 2-3-interface 3-D arms while every single-direction stage stays inside it, invisible on the production vehicles.  A single-zone, forest or explicit-core deck is bitwise; zoned decks re-baseline at the implicit solve's own tolerance `tol_pcg`, not at round-off. Size an archived zoned result against the frame moves (9.5e-9 rms relative in W3's lowest zone), not the whole-frame figure. | `doc/source/theory/imex_dycore.rst` | #434, #261 |
| **The zoned IMEX diffusion preconditioner carries a SEAM BAND stage inside its composite z-line tree** -- no key, no default, armed on EVERY zoned deck under the production composition (`Ny = 1` and `Ny > 1`, both grid classes): the tree's seam rows LUMP the closure's tangential reconstruction, and on the production top-heavy coefficient profile that lump is the whole of the interface's remaining per-solve cost (the injected-closure and raster-held controls both read 7.00 against a product at 10.00 on NZ2D W3, 5.00 against 6.45 on the `Ny 16` strip, 4.15 against 5.25 on the 3-D zoned Cartesian deck).  One multiplicative Schwarz correction `z += B^-1 W (r - A z)` on the fine role's top two rows and the coarse role's bottom two rows of every interface, evaluated on the WORLD COMPOSITE-COLUMN PARTITION between the tree's backward pass and its scatter (issue #448; issue #447 placed it on the native pencils, `Ny = 1` alone): one banded system per (interface, role, parent plane) -- the parent's child planes x the zone's FULL y ring, folded so the periodic wrap sits inside the band -- from the line stages' own rows with the interface face's entry the statement `zone_seam.f zs_face_w()` shares with the tree, the PRODUCTION operator evaluated on composite-column windows by the unchanged kernels (bitwise the native rows, stated by the in-code invariant `zone_band_block.f zbb_check()` on every run), the residual and coefficient inputs riding the tree's own gathers as appendices, and one static point-to-point halo plan.  Counts per solve (tail-20 on W3, tail-100 on the 3-D Cartesian pair -- a count over another window is a different number): W3 `cz3` 10 -> 7, `czr3` 11 -> 8, the matched `CUT` control 7. Adopted: W3 step -10.7 % (np48) and -8.2 % (np96). `zbb_m = 2` is the smallest band depth reaching the count floor (one more row per role costs +58 %). Read the stage's census line (the slowest role rank), not the `zbnd` mean. Measured loss kept: the raster control `czlo` +19.6 %. Per application on the slowest rank: W3 0.11 ms at np48, 0.07 ms at np96, 0.17 ms at np192.  Every zoned implicit-diffusion deck re-baselines at `tol_pcg`; single-zone, explicit-core and forest decks are bitwise | `doc/source/theory/imex_dycore.rst` | #448, #447, #434, #444 |
| **Flexible conjugate gradient as the standing recurrence of the implicit diffusion solve, and the periodic line kernels exact at every length** -- no key, no default: `bet = -<z,q>/<p,q>` in Notay's form in BOTH loops (the slab's `imex_krylov_pcg` and the forest's `fk_pcg`, which the issue #353 tiling identity requires to be one arithmetic), the third inner product fused into the existing reduction (no extra collective, one multiply-add per interior cell per iteration), the two positivity guards kept as the ladder's detector; and the cyclic batch solver solved directly at `n = 2` and `n = 1`, which returns the y stage of the line product to every two-point periodic line it used to skip (35.98 -> 4.00 iterations per solve on a single-zone `Ny 2` deck; the `Ny 16` W3 strip -34.9 per cent whole step, `imexd` -41.9 per cent).  The recurrence's own price on a deck whose counts do not move is the step +1.8 per cent (`imexd` +2.2 per cent) on W3, and on the developed W3 frame's census it costs +32 and +23 per cent of the leg's Krylov count at h/dt 16 and 64: it is adopted as the recurrence VALID for a nonsymmetric composition, not as a speedup. Rule it imposes: the flexible beta reads `q` after the preconditioner, so a preconditioner stage needing scratch must carry its own. | `doc/source/theory/imex_dycore.rst` (*The standing recurrence is flexible conjugate gradient*, *The tangential line at two and at one point*) | #444 |
| **The ion transport rate as the stability limit of the substep's split operators** -- no key, no default (GEMINI's per-species, per-direction rule is bit 1 of the verify-only mask `iono_step_ref`): the largest own terms by branch, one electron term summed by density fraction, the advective term and the ion-ion guard along the field-aligned spacing, with the ion-neutral frequencies cached per window once per macro step; the wave rate the exact inverse of the substep's chemistry-complete sufficient stability condition; a trace species no longer sets the band's one substep (W3-1536 7 -> 3 substeps per neutral step, the step -28 to -30 per cent at np 48-192 on the exclusive node).  The substep is first order in time, so `cfl_iono`/`dt_iono_max` are accuracy controls | `doc/source/theory/ionosphere.rst` (*The transport rate*, *The ion substep is first order in time*) | #488 (with #489, #522) |
| **`n_pencil_y 4` at np192** — stated here: halving the y band quantum rebalances the ion band; −2.1 s/step at identical CG totals, adopted in the production launch deck | this file is the authoritative home for the adopted value (semantics: [parameter catalog](../../../warmx/reference/warmx-inp-parameters.md); cross-referenced from [bottleneck-catalog §6](bottleneck-catalog.md#6--load-imbalance-and-decomposition) and the knowledge-map) | #110 record |
| **The forest implicit solve's tree lines move point to point** -- no key, no default, byte-identical: each tree line's members exchange only the counts they hold, with a count handshake per plan revision and a received-count check as located stops, in place of `mpi_alltoallv`, which Open MPI 5.0.2 runs with its pairwise algorithm at 96 ranks.  Window A of W3-1536 at np 96 -56.2 ms per step (the tree lines 84.5 -> 27.1 ms), the zoned neutral overlay -33.1 ms; within 0.5 per cent of the collective's linear algorithm, a timing instrument | `skill/warmx/reference/arch-forest/solve-kernels.md` | #547 |
| **The converged exit of both PCG loops** (the slab's and the forest's, one arithmetic) -- no key, byte-identical: the residual's norm is reduced before the preconditioner and the exit taken there, gated to the first two iterations and to where the residual rate predicts the exit; a NaN residual reaches the breakdown test.  IonoAMR np 48 -34.9 ms per step (the ungated form), W3-1536 window A -12.5 ms | `skill/warmx/reference/arch-core/imex-core.md` | #547 |
| **The host slab's transposes by a sparse exchange** -- no key, byte-identical: sixteen call sites post one receive per member with a nonzero count (a count handshake per count table and a received-count check).  W3-1536 window A -14.1 ms per step (forest) and -9.1 (zone engine); CONTRADICTED on the zoned neutral overlay's zone engine (+1.67 ms at np 96) and on the stiff zoned box (+0.53 ms at np 8); +91 / +150 MB per rank VmHWM (shared-memory transport pages, about 2 MB per rank physically) | `skill/warmx/reference/arch-core/mpi-decomposition.md` | #547 |
| **`i_pencil_ion 1` on the patch forest's host slab** at the compiled weight 10.0 (the layout meter is disarmed under `i_amr`): every frame and history word identical to the cell-balanced cut under the determinism keys; the ion row -50.9 (key-off) and -27.7 (keyed) ms per step on W3-1536 at np 96, -109.7 and -60.7 at np 48 (+92 and +59 MB per rank), -2.7 at np 192; stated in the W3-1536 forest recipe | `doc/source/user/amr.rst` · `doc/source/user/zones.rst` | #347, #547 |
| **The subnormal repair of the shared line kernels and the ion module's decay factors** -- no key, byte-identical: a sweep result below the normal range is set to zero at the sites a trap build located.  W3-1536 window A -23.6 ms per step (key-off forest), -13.8 (keyed), -16.3 (zone engine); a process-wide flush-to-zero arm recovers nothing further | `skill/warmx/reference/arch-ionosphere/forest-host.md` | #547 |
| **2-D coupled-class transport.** Ny=1 y-ghost retirement, sub-band substep floors and a shared Coulomb pair kernel, all bit-identical: np96 ALO2D OneWay s/step 0.553 -> 0.358 (-35 %), TwoWayNight 0.876 -> 0.479 (-45 %); identical CG totals, so the change is transport-side. | `ionospheric_dynamics.f` | #205 |
| **Cross-seam z lines in the composite potential preconditioner.** The P1z z-line stage coupled across every in-band interface by an exact cross-seam tree solve (point-to-point seam messages, no new collective). np96 ALO2D: OneWay CG/step 41.9 -> 4.7 (-89 %), s/step 0.359 -> 0.288 (-20 %); TwoWayNight CG/step 22.4 -> 6.8, s/step -3 %. | `ipot_zline_tree.f` | #261 |
| **The seam-recursive coarse transfer of the composite potential preconditioner.** Issue #270 replaced the coarse space by a seam-recursive operator-consistent prolongation with the exact Galerkin operator factored dense and replicated: TwoWayNight np96 +100 replay electro 49.2 / 99.8 -> 2.4 / 4.5 s per 50 steps, CG per 100 steps 80 424 -> 2 925, no cap exits. Bit-identical: the x-line stage factor cache keyed on `(ipot_coefs_gen, ipot_k0)` and the `SAVE` staging buffer of the non-zoned det-sum coarse restriction. | `ion_potential.f` | #270, #269 |
| **The sliced det-sum fold of the coarse-plane rows.** The sliced fold (one `alltoallv` of row slices, a fold over the identical global row order, one `allgatherv`) is bit-identical by construction and certified in situ (identical CG counters; np8-vs-np16 payloads identical), with the per-stage split corner lumps of issue #273's successor. The corner Galerkin fold gates on the corner-threading mode key. | `ion_potential.f` (`ipot_dsum_cpl_a`) | #274, #271 |
| **Banded per-row det-sum staging, the floor-restricted y-line transpose and band+border coarse factors.** Banded per-row det-sum staging (91 % of the staged plane was structural zeros on `IonoZoned3D`): coupled i3, 300 steps, np8 step 346.2 -> 318.3 s (-8.1 %), `ipot` -15.2 %, `ipdot` critical-path minimum 24.6 -> 9.9 s (-60 %); np16 -7.7 %. Adjudicate `ipdot` on the min (critical-path) column, not the mean. The floor-restricted y-line transpose with whole-slab early return and band+border coarse factors. | `ion_potential.f` | #271 |
| **The active-depth clip of the z-line batch.** The P1 z-line batch clipped to the active rows plus one identity guard row (`ipot_zclip`), bit-identical: coupled IonoZoned3D np16 step -0.8 %, `ipot` -1.4 %, inside the 0.7 % envelope, so recorded as indicative (arithmetic hygiene, not a measured bottleneck). | `ion_potential.f` | #283 |
| **The active-row clip of the y-line and conduction batches.** The y-line and conduction batches clipped at their floors through the `tridiag_*_batch_l` kernels (whole independent systems removed, bit-identical by construction). Not shape-independent: only a z slab straddling the floor carries removable rows (32-35 % of that slab's batch), and the armed partitioner's band-bottom cut removes the straddle; timings support no claim either way. | `tridiag_batch.f` | #284 |
| **The patch-slab permutation bridge.** Measured on the retired composite-Krylov arrangement. The level-0 composite assembled by seven or eight whole-domain `mpi_allreduce(MPI_BOR)` calls per step became a permutation bridge: IonoAMR np48, 60 steps, step 153.2 -> 53.6 s, `imexd` 72.0 -> 6.9 s, `cmps` 89.2 -> 1.7 s. | `amr_bridge.f` | #339, #340, #341 |
| **The forest preconditioner's block stage.** The hierarchy-native solve's count grows with refinement depth (line product alone plateau 53 per coarse step at two levels; x the stiff direction on the fine-x core). Adopted: a per-patch two-dimensional block correction of the line product's residual after the lines, engaged by a measured run-level latch (`kry_blk`, raised when a primary solve exceeds `pcg_blk_it`, default 16; carried in the header as `i_kry_blk`): 24-25 iterations with the Ritz condition flat at 2.6-2.8. | `amr_tile_stage.f` | #367, #369 |
| **The staging kernels and the symmetric block factor of the forest preconditioner application.** Explicit-shape staging kernels gave -1.6 % of `kpre`; the repeated work the reading exposed paid more; the bar (kpre -35 %) was not met at -17.6 %. A symmetric single-precision block factor was measured with them. | `amr_tile_stage.f` | #374 |
| **The two remaining terms of the forest preconditioner application.** Both levers bitwise: the segment-tree workspace carries the staged block's own leading dimension (`amr_tree_lines.f tl_map()`), and the block stage's extra operator application fills only what its engaged leaves read (`amr_krylov.f fk_ghost()` under `eng_only`). The shipped one-way IonoAMR arm read 46.92 -> 36.21 s per 60 steps (-23 %) through the potential solve's convergence (issue #382). | `amr_tree_lines.f` · `amr_krylov.f` | #381 |
| **The potential solve as one Krylov solve.** The landing replaced the lagged-Hall Picard outer and its inner CG solves by one right-preconditioned flexible-GMRES solve of the full operator with a backward-error exit (`ipot_tol`); the former inner solves ran to 1e-10 while the outer certified 1e-8. | `doc/source/theory/ionosphere.rst` · `ion_potential.f` | #386, #383 |
| **The y-z plane stage of the potential preconditioner.** Both line stages lumped the other transverse face conductance into their diagonal, which on a field tilted out of the x-z plane is three to four orders above the couplings they invert; the y-z plane stage removes that count term at its cause. IonoAMR strip Ny = 4, np48: Krylov iterations per solve 261 mean (312 max) -> 2-3 warm, 40 cold. Above the plane system's size bound, or on a lost pivot, the rank-uniform latch `ipl_ok` falls and the line stages carry the composite (worst case the milestone's cost, not a failure). Issue #393 admitted the stage per zone on the composite class. | `ipot_plane_tree.f` | #387, #393 |
| **The exact row means.** The forest's row means of the `tau_open` relaxation and the mean-state closure became the row-mean service's exact sums (`row_mean_service.f rms_sum()`), one integer MAX and one 64-bit integer SUM reduction per substage in place of the bitwise-OR replication of the band (10.5 MB per substage on the dynamic two-way `IonoAMR` forest at np 48): `tomn` 5.81 -> 0.18 s per 60 steps (bar 0.5 s), step -18 %; on the W3-1536 slab +0.18 % of the step (bar 1 %). | `row_mean_service.f` | #455 |
| **The state restriction of the forest-resident plasma.** The state restriction after the advance (`iono_leaf_host.f ilh_fwd_state()`) carries ns and ts alone: `irst` -8.3 %, step -0.77 % on IonoAMR level 0 np48, identical frames and history. | `iono_leaf_host.f` | #460 |
| **The two-currency partition of the leaf plasma and the ion-leaf weight fallback.** The ion-leaf weight fallback: by the pre-registered rule it is the mean of the two refined-window rate ratios of the forest meter on the dynamic two-way IonoAMR vehicle (4.96 and 4.74), rounded to 4.8; the ratio depends on layout and binding (3.6-15.5 across vehicles and windows), so a calibrated continuation resolves its own weight. The two-currency partition (`amr_partition.f partition_sfc2()`) was measured against the count partition under a pre-registered 15 % bound; the partitioner's own time is 5.4-5.8 ms per call at about 1e5 leaves. | `amr_partition.f` | #462 |
| In-translation-unit inlining (`-finline-small-functions` on the `-O1` base, issue #796): byte-identical on every program and battery read (the identity battery, the verify battery, every eighth run row of the AMR battery with its directives, W3-1536's zone engine and static forest); W3-1536 at np 96, step less output, the static forest at host depth 0.99213 and the zone engine 0.99661 times the build without it (six legs A B A B A B, median of the pair ratios), the forest's `kfil` about x0.77 and `krydot` about x0.96 per call, np 192 the static forest 0.98665 on its one clean pair and the zone engine 0.98844 and 0.99189 reported. | `config/configure` | #796 |
| Floating-point contraction off (`-ffp-contract=off` in the gnu production and debug postures, issue #779): no expression is fused into a multiply-add under any later ISA flag. Object evidence, gfortran 13.2.0 with no `-march`, a whole-tree compile of f13694b2e with and without the flag: production 280 of 281 objects and all 114 module files byte-identical, the 281st (`input_processing.o`, whose `write_params_out()` holds the recorded posture string as immediates) byte-identical with and without the flag once the string is held fixed; debug 280 of 281 objects identical after `strip --strip-debug` (the debug information records the switches and the build directory), the 281st identical under the same string swap; zero `vfmadd`/`vfmsub`/`vfnmadd`/`vfnmsub` in all four builds (the count reads 1 at `-O2 -mfma` and 3 at `-O3 -mfma` on a one-loop control, 0 with the flag). Identical code makes a paired timing moot. The planar byte identity is certified on the gnu posture only. | `config/configure` · `doc/source/user/build.rst` §Optimization posture | #779 |
| **The hoists of issues #772 and #686 (byte-identical).** The closure classes' packers and appliers of `amr_transport.f` form the tangential-layer offset inline with the strides formed once per call (`gt_ikk()` keeps the statement of the layout), on the path of `kfil`; the patch-slab bridge's three per-plane loops (`amr_bridge.f`) take their y plane range inline at a y fan-out of one; and the tree lines' coupling staging (`amr_tree_lines.f tl_put_rows()`) walks a running index, on the path of `krow`. | `amr_transport.f` · `amr_bridge.f` · `amr_tree_lines.f` | #772, #686 |

**The assembled np192 launch recipe** = exclusive whole node + rank pinning +
`n_pencil_y 4` + the `-O1`/scoped-`-O3` build posture + the recipe deck flags
above. Deck **defaults** deliberately reproduce the historical solver
byte-for-byte; only the recipe adopts the non-default values.

## The measured-negative ledger

Levers tried (or closed by screening/analysis) and **not** landed. Do not
re-attempt a row without new evidence; note the stack a verdict was measured
on — lever interactions can revive one (see the Anderson row).

**Measured negative or flat in situ (implemented, certified, then removed):**

| Idea | Verdict / mechanism | Issues |
|---|---|---|
| Migrating the eligible shipped decks from `vis_cap_nu 1.3e8` to the derived form `-1` | The BASE-ROW form (`vis_cap_zfrac 0` under the issue #321 rule) was fidelity-refused by the pre-registered rule: on the reflect vehicle it lets 2.15x the below-sponge signal of the shipped value through against the uncapped column (`rho_max` 0.032 vs 0.015, both inside the 0.10 R3 bar), 4.1x on IonoZoned3D, for a 3 % (PCG) to 24 % (RKC, on the former super-time-stepped deck value) saving on the diffusion row; tighter caps cost PCG time (stack: warmx 7652234 build, `-O1`). The ANCHORED default (issue #321, 1.387e8 / 1.339e8 on the two backgrounds) passes the same rule with 0.84x the shipped cap's deviation and costs 3.7 % of the diffusion row on that same former deck value; the shipped decks nevertheless keep the explicit value by decision, because every certification record of those decks was taken at `1.3e8` and a migration would re-baseline them for no fidelity gain (the derive is the authoring rule for a new background). | #315, #321, #308, #114 |
| Whole-tree `-O3` | Not byte-compatible (libmvec 1–3 ULP) **and** 2.2 s/step slower (contention losses in already-`-O3` rows exceeded neutral-side gains) | #143, #146 |
| Agglomerating the small coarse levels of the multilevel potential preconditioner onto ONE rank (issue #392 item 1) | Refuted by the profile before implementation: the V-cycle is compute-bound on the busiest band rank on every measured 3-D class, not latency-bound on the collective transposes.  On `IonoZoned3D` at np8 the multilevel apply is 2.59 s over 297 applications (8.7 ms each) while the critical rank carries the whole of zone 0's band (20 x 32 x 24 cells) and four of eight ranks hold no ion cell at all; serial agglomeration of both coarse levels (24.2k + 12.1k cells) would cost about twice the present critical path, and one rank would carry 28 M stencil entries per V-cycle.  The `NZ2D` production leg is larger still (64 of 96 ranks hold band cells, 32 idle).  What the profile DOES expose is the coarse levels' inherited slab imbalance -- below-floor ranks idle in the stencil and x stages, and the band ranks are imbalanced by zone (15360 against 10944 cells) -- which is a re-TILING and not an agglomeration; agglomeration to one rank is the degenerate corner of that mechanism and is never selected by a cost rule on a shipped deck.  The re-tiling itself was measured and ADOPTED (row above); what stayed unbuilt is the cross-zone grouping, worth 2.29x against 1.38x on the zoned 3-D TEST decks and nothing at all on the production posture, at the price of making a rank's zone a property of the row (stack: the refuting apply/idle-rank profile is the issue #394 measurement sweep of `warmx.087ab8c` at np8 on the exclusive worker worker76/cn06; the per-rank stage timers are the rig build `warmx.meas`, md5 a30e2e619c2c, 83167ba plus rig-only multilevel timers, on worker78/cn15 at np8/np4/np16 and on the `NZ2D` leg at np96/48/24) | #392, #391 |
| A MEMBER-COUNT RULE for the coarse levels of the multilevel potential preconditioner (hosting a level on fewer ranks than its zone has) | Measured and not built.  It is the right lever for the ONE class whose V-cycle is latency-bound rather than compute-bound -- the `Ny = 1` `NZ2D` production leg at np96, where the critical rank carries only 2316 level-1 cells and the twelve z transposes over a 74-member communicator are ~1.8 ms of a 3.15 ms V-cycle against ~0.4 ms of arithmetic (per-transpose 0.14 ms at 74 members, 0.082 at ~37, 0.08 at ~19, so alpha ~ 0.07 ms and beta ~ 1.6 us per member; the matvec ~0.29 us per level-1 cell per application).  The cost model `T(p) = A cells/p + 12 (alpha + beta p)` puts zone 0's optimum at `p* = sqrt(A cells/(12 beta))` ~ 38 members -- essentially the 42 slots that already hold rows -- with `T(38)/T(74) = 2.31/2.64` ms: a 12 % gain on a V-cycle that is 8 % of the step (0.44 s of a 0.96 s solve inside a ~5 s step), i.e. ~1 % of the step, below the step's own run-to-run spread (1.2 %, issue #394 record).  On that class the within-zone re-tiling that WAS built is itself neutral, and for a reason worth stating exactly: it leaves the critical level-1 cell count UNCHANGED at 2316 (the census of the landed binary reads `level-1 cells 679 - 2316`), because the binding zone after the balance is zone 1 at `ceil(89/15) = 6` rows of 386 cells -- the 1544 figure is the CROSS-ZONE optimum [63,23,4,6], which was not built.  Zone 0 is the only zone the floor cuts and so the only one re-tiled (`re-tiled on 74 of 96 ranks`); the other three coincide with their native tiling and run no collective, so the critical rank pays nothing for the transfers.  The measured effect on that leg is the V-cycle 0.39 -> 0.38 s inside a step of 4.976 -> 4.987 s, both within the leg's own run-to-run spread.  So no rule and no design constant is built (stack: warmx.meas = 83167ba + rig timers, np96/np48/np24, worker cn18; the landed figures warmx 42b991c50cdb against 639d6e5021ba, worker78/cn15, exp/H2D against exp/NEW5) | #392 |
| Cache-blocked band factor (`fac_blk`) | 1.60× serial, 0.99× in situ — full-node DRAM contention absorbs equal-traffic scheduling wins; pre-registered ≤1.05× bar | #143 |
| Scoped `-O3 -fno-tree-loop-vectorize` on the ion-dynamics unit (radvNV) | Own rows improve ~1.3–1.5 s/step, whole step +0.6/+0.8 in both orders — code-layout attractor shift in an unrelated hot row | #146 |
| Function/loop alignment pins on the kernel rule | Deterministically select the *slow* placement attractor (+24% on the target row) — the opposite of the declared purpose | #146 |
| Heap-allocation elimination in the advection kernel | Byte-identical, +0.06 s/step on the targeted advance row (whole step order-balanced +1.25 ± ~5 s/step — below the instrument); the allocator already absorbs same-size pairs; patch preserved off-tree | #143, #151 |
| Diagonal cap-row lump in the potential preconditioner (`i_ipot_capmix`) | Monotone iteration **penalty** in the lump weight; a diagonal cannot represent one-sided mixed coupling; removed pre-commit (issue #108 precedent) | #136, #111, #112 |
| Additive two-column cap-slab Galerkin stage in the potential preconditioner (`i_ipot_capslab`) | The exact principal-submatrix subspace (the design that CAN carry the mixed corner block whole), certified by an assembly-identity gate (max rel 5e-16), still measures a monotone iteration **penalty** on the open-twin ramp: mixed-ON plateau 1288 vs the untreated 1187 at the 80 km band, face-only variant 1489, mixed-free floor 226 vs 172 — the additive-subspace family over-corrects rows the palindromic stages already treat; removed pre-commit (issue #108 precedent), instrument tables on the issue | #136 |
| Batching the preconditioner's z-column transposes | Structurally empty (stages separated by mandatory residual updates); the row's wait component was placement, resolved by pinning | #151, #152, #138 |
| Corner-completed single-zone transverse coarse stage (the recorded `ipot_sxy` cross plane consumed by `ipot_c2_apply`, with corner threading + lumps armed on the single-zone 3-D class) | Certified term-for-term against the volume corner kernel by review, then measured a ~2x iteration regression on the open-lateral MMS arms (335/963/1347 → 611/2396/4000-cap on the `b_ipv3d` test-9 combos): the Gershgorin corner damping of the line stages exceeds the threading gain wherever the corner masses ride the field-aligned-conductance scale, and the open-BC singular class is the worst case; removed pre-commit, and the corner-threading latch scopes the arming to the zoned dense-plane class where the completion measures −20%/−18% (stack: i273c5, worker cn18) | #273, #112 |
| Loose (per-corner triangle-bound) corner lump | ~2x the tight signed Gershgorin mass (the four corners' diagonal entries alternate in sign and nearly cancel on smooth coefficients): Z11 margin −0.92 where the tight bound sits at 0, and the over-damped stages return most of the threading gain (Z5 265 vs the 166 bare-threading ceiling, i3 class); replaced by the tight signed form | #273 |
| Defect-correction (multiplicative Schwarz) composition of the direction line sweeps in the neutral Krylov preconditioner -- issue #444's candidate 1 | REFUTED by measurement on a 13-arm matched-stiffness matrix: more iterations than the plain product on **12 of 13 arms**, uniform arms included (`kj_z0` 6/7 -> 30/19, `ki_c2` 12/16 -> 41/39, `ki_z3` 36/52 -> 7/67 breakdown), indefinite (`ier = 2`) in eight cells on five arms, and a measured 1.45x (three-stage x,y,z) to 2.40x (five-stage x,y,z,y,x) per iteration, so the one arm that wins on count (`kw_z0`, 3/5 against 5/5) still loses on wall time.  The implementation's dispatcher and entry copy were cleared by a one-stage plumbing control that reproduces the plain x sweep digit for digit; the composition's own body is not covered by that control and no defect was found in it by reading.  What the measurement DOES locate is that the product's residual excess at a 2:1 interface is approximation QUALITY on grid-scale seam content (approximate-inverse error 0.49-0.92 on the zoned arms' grid-scale probe against 0.14-0.33 on their uniform controls), which no Krylov recurrence and no re-composition of the same three factors removes.  Candidates 2 (a seam-band block stage) and 3 (a tangentially semicoarsened multilevel correction) remain the right shape for it and are recorded in issue #447, not built (stack: the throwaway build of `$R/x444`, 350 runs at np 8 and np 48 on an exclusive node) | #444, #434, #447 |
| Shared tangential momentum rows of the tree lines (the forest condenses the distinct line systems once and copies; the slab's shared component applies the other's factor) | Built, read byte-identical, withdrawn: the forest condensation +4.3 to +5.5 ms per step on IonoAMR, the slab sharing unreachable on every shipped deck and +1.4 to +3.8 per cent on the zone engine where forced (the solve-cost landing of #547; stack: the program of `8a9ec183` plus the point-to-point tree lines) | #547 |
| z-line ownership by the largest share within the split's largest load | Built, read byte-identical, withdrawn: the peers fall by about a quarter with no change of the `tlz` row or of the step | #547 |
| The 32 x 8 patch shape on W3-1536 | Admitted by the static bound procedure on a bound re-registered at its pedge, but 1.019-1.040 times 16 x 8 per simulated hour at np 48 / 96 / 192 (the row staging and tree lines of the wider patches outweigh the halved leaf count); an earlier -6 per cent was a keyed static reading before the point-to-point tree lines | #547 |
| RKC as a deck-selectable implicit diffusion route | Measurement basis of the decision that leaves the IMEX core one implicit route, the matrix-free PCG, with the RKC pass internal machinery of the solve. Same-node screening arms (`warmx.38a3047`), read for the ordering: on the 550-km terrain grid the Krylov arm beat RKC at every cap (at `vis_cap_nu 1.3e8` 19.8 s against 72.6 s, 200 steps); where the operator is not stiff the ordering reverses (the 200-km terrain pair: RKC 18.2 s against Krylov 24.8 s), which is the decision's stated cost. | #323 |
| Other compositions of the forest block stage | Composition negatives: block-then-lines 23, additive 32, blocks alone 60. | #367 |
| The per-stage implicit solve as the cost lever of the single-zone W3-1536 level-0 forest | Single-zone W3-1536 as a level-0 forest (10 368 leaves, np96, 100 steps): the forest's default per-stage solve against a stated `i_imp_lie 1`, step 156.37 against 147.06 s (1.063), `imexd` 1.283 times -- the registered prediction (at most 0.50) not met; on the single-zone raster three per-stage solves (31 iterations each) cost more than one Lie solve (65). The zoned forest is the production cost vehicle. | #347 |

**Closed by screening or analysis (never built — the record is the closure):**

| Idea | Closure | Issues |
|---|---|---|
| Frozen factorization + iterative refinement | Redirected by the bracket split (solve stream, not factor, dominated) and ~1 GB/rank retention vs a bitwise rework worth more | #139 |
| Cross-step factor reuse | ~100 TB-class retention at np192 (same class as the removed replicated mirrors) | #110, #76 |
| Woodbury periodic-wrap correction | Not bit-identical, correction rank caps the gain; dominated by the bitwise kernel-stream levers (#139); the odd-even y fold later took the same bandwidth prize at its own declared rounding-level re-baseline (removed by issue #621 with its key) | #139, #110 |
| Sheared field-aligned Galerkin coarse stage | Provably blind to the dominant column-mode floor; its real target measured 1.8–2.4×, not the extrapolated ~100× | #148 |
| Any line/block stage carrying the y-z mixed corner block (four constructions) | Closed by explicit inequalities checked against production numbers (domination violated 29–100×; multiplicative insertion unsafe in proportion to usefulness).  Distinct from the issue #274 split treatment, which carries PSD Young BOUNDS of each family's own-direction half (never the coupling itself) and is validated by its own eigenvalue model and battery — the four rejected constructions represented the block's off-diagonal coupling inside a stage solve | #143, #148, #274 |
| Band-idle engagement (band communicator / batched CFL reductions / band-guarding sweeps) | Relocates the wait, or breaks substep-serial dependencies, or saves compute only on already-idle ranks; the working engagement was partition-side | #138, #150 |
| Detached ion-band ownership | Only route to the balance ceiling, but the permutation moves ~1.9 GB per direction twice per macro step — priced as a barrier, left undesigned | #138, #150 |
| Two-deep z-halo fusion; `x**0.5 → sqrt` | Buffer doubling erases the sibling win, engagement flag disarms at `nzp=1`; glibc-dependent identity below measurability | #151 |
| `w_pencil_ion` re-derivation after the issue #205 transport landing (np96 ALO2D, warmx.i205 stack) | Raising the band weight (2.5/4.0/6.0 vs the adopted 1.2) measures +0.9 to +1.4 s per np96 window on both vehicles: with the sub-band dead work retired, the per-pencil fixed cost (halo latency + ghost-padded conversions) dominates, so thinner band pencils add fixed cost faster than they shed cell cost.  Stack-dependent — the pre-#205 law (46 % fixed term at 5-row ghosts) no longer applies.  Scope note (issue #281): these arms were taken on the pre-#276 segment greedy, where the weight changed the selected layout.  Under the exact partition the np96 ALO2D class is weight-invariant across 1.2 through 20 — the `check_decomp.py` mirror gives identical cuts and the solver echo confirms them (gate G3 of the #281 landing) — so the row bounds the greedy's weight sensitivity and does not argue against the `w_pencil_ion` default 10.0 that `i_pencil_ion 1` consumes | #205, #276, #281 |
| Species-batching the band kernels | Wrong idiom for the cache geometry (the batched working set exceeds the per-core L2; unit-stride vector lengths are already 128–258, so there is no width to gain) — analytically closed for the production tilted path | #158 |
| Field-aligned ion/neutral grid migration | 95/157 files for a 2.25%-of-step neutral prize; the 44-point oblique-conduction sweep removed the accuracy rationale (0.49–1.10% L1 vs a 5% bar) | #110, grid-strategy study |
| Third-order warm start of the diffusion PCG (`i_pcg_warm` order 3) | Measured on an instrumented arm, not landed. Orders 0/1/2/3 cost 6180 / 4742 / 4394 / 4266 PCG iterations over 20 steps of the issue #1 stall vehicle: the first order buys 23 %, the second a further 7 %, and the third only 3 % over the second, because the increment's time history is smooth enough that the quadratic extrapolant already sits inside the solver's own tolerance ball. The extra stored slot and the deeper `dt`-ratio guard are not worth 3 % of the iteration count | #329, #159 |
| Row-sum backward-error PCG exit (accept on the scaled residual rather than the plain relative one) | Measured, not landed. Would save 8.9 % of the CONVERGED solves' iterations on the stall vehicle -- 4-7 % on the momentum block, 14-22 % on the energy block, the split following the row scaling of the two operators -- but it changes the accepted solution class, so every certified deck would re-baseline for a single-digit saving on solves that are not the cost problem (the stalled solves, which the ladder handles, are) | #329 |
| Restore-on-wander PCG exit (roll back to the best iterate when the residual leaves its minimum) | Closed by inspection: it has no consumer. The solver ladder DISCARDS a non-converged iterate outright -- the retry rung and the out-of-loop fallback both re-integrate from the untouched state -- and the stalled primary does not wander but plateaus, so there is no better iterate to restore | #329, #1 |
| The slab REGION-TILE block for the zoned implicit-diffusion preconditioner (the patch forest's whole-leaf device generalized to the slab, issue #447) | Measured on the production instrument and not built.  It removes MORE iterations than the seam band on the 2-D terrain vehicle (W3 `cz3` 10.00 -> 6.00 per solve at np 48 AND np 96, below the 7.00 the raster-held `CUT` control reads, so what it removes is the direction-split product's bulk cross term and not the interface term) but needs a full extra whole-slab operator application per iteration BY CONSTRUCTION: on every vehicle and every tile shape tried (bx 8/16/32/64 x bz 4/8/16/slab, x-fastest and z-fastest) the stage's own seconds exceed the seconds of iteration it removes and the step is SLOWER than the unarmed control -- by 4.8 per cent at its cheapest (the 64-column z-fastest shape at np 96) to 180 per cent at its worst (the single-zone 3-D control `az0` at a 16-column tile, 56.676 s against a node-matched 20.213 s), and never faster on any vehicle or shape; the 4.8-to-23-per-cent band belongs to that one shape at the two W3 layouts alone.  In ITERATIONS it is worse wherever there is no live interface and on the strip -- the `Ny 16` strip 6.45 -> 6.50-7.35, its raster control `dzlo` 4.00 -> 6.75-7.80, and the single-zone 3-D control `az0` 4.00 -> **10.29** -- but NOT on the y-coarsening 3-D zoned Cartesian vehicle `az3`, where every tile shape reads 3.59-3.60 against a product of 5.25, below even that deck's own `INJ`/`CUT` bound of 4.15.  The refutation rests on WALL TIME, where it is sound on every vehicle and every shape.  Stack: production decks at production coefficients, the #434 tree standing, the #444 flexible recurrence | #447 |
| The COMPACT-ROW residual for a seam block correction (the sum of the three line rows in place of the production operator) | Refuted by measurement on the same instrument: W3 16 to 19 iterations per solve against 10 with no stage at all, the `Ny 16` strip 13.45, the 3-D zoned Cartesian deck 5.92 -- worse than doing nothing on every vehicle.  The closure's tangential wings, which are the whole defect the stage exists to repair, are exactly what the compact rows do not carry, so the residual must be the PRODUCTION operator; the landed stage restricts it to the band rows by a k-range entry of the four kernels instead of approximating it | #447 |
| The ITERATED (two-pass) z-line tree -- a Neumann correction of the tree's lumped seam rows INSIDE the z stage | Refuted by the model instrument before implementation.  In iterations it matches or beats a band stage on every arm (18/11/8/6 against 20/12/8/7 on the W3-shaped vehicle) and is W-self-adjoint at round-off for every pass count, but it costs a SECOND tree solve per iteration -- 1.78x to 2.31x the band's tree solves on every arm where it converges -- and it is refused on DEFINITENESS: its Neumann factor `rho(T^-1 E) = 0.081 sqrt(a rho)` crosses 1 at `a rho ~ 140`, which is W3's own top zone, where the two-pass stage is indefinite (`lam_min(W P_2)` = -1.9 at `a rho` 1000) and the model's flexible CG reaches its 400-iteration cap, so the ladder's retry rung would break there.  The three-pass form is positive definite for every coefficient field (`1 - g + g^2 >= 3/4`) and costs three tree solves for what one narrow band substitution buys. | #447 |
| The one-sided per-y-plane seam band on interfaces that also coarsen y (the 3-D zoned class), on the native pencils | Measured under issue #447 on the production instrument and NOT armed there: the injected-closure bound is 5.00 against a product at 6.45 on the `Ny 16` strip and 4.15 against 5.25 on the 3-D zoned Cartesian deck, but the per-y-plane x-z band reads 6.95 on the strip (WORSE than no stage, because the block drops the y coupling the residual carries) and the y-lumped band 7.00 at m = 1 and 6.75 at m = 2, while on `az3` the count fell to 3.97 with the wall time 8 to 10 per cent slower.  RESOLVED by issue #448: the tile on the composite-column partition carries the FULL y ring with its periodic wrap inside the band, reaches the strip's bound (6.000 tail-20 against 8.000) and the 3-D deck's (4.000 against 6.000 at np 8 and 24), and is armed on the class (issue #448) | #447, #448 |
| A tile-work currency of the leaf partition (a second, binary currency for tile and seam work) | Refuted by measurement: about 2 ms per step, and heavier weights triple the state round's slowest rank | #547 |
| A cache of the census recounts | Its whole cost lies within the arms' spread | #547 |
| The capture armed per carried face | 0.11 ms per step on the carry's post against a 0.2-ms threshold; not built | #547 |
| A wall-clock calibration of the preconditioner's choice (the calibration idiom of #332 applied to a preconditioner) | Refused by design: the trajectory would depend on a timing | #547 |
| Process-wide flush-to-zero and denormals-are-zero | After the site repair a process-wide arm recovers nothing (+1.68 ms per step, within the spread); a model-wide arithmetic convention, not taken | #547 |
| Hoisting the restriction-packer division of the det-sum coarse restriction | Declined: hoisting the restriction-packer division (it changes rounding order and would re-baseline every 2-D composite byte anchor for 0.1-1 % of the electro row). | #271 |
| Subdividing the RKC interval for accuracy | The subdivision is a cost lever, not an accuracy one: stages scale as sqrt(tau/m), so the total grows as sqrt(m). | #324, #327 |

*Deferred, not closed* (exempt from the do-not-re-attempt rule):
order-preserving register blocking / q-tiling of the band kernels — scoped
at ~1.2–1.4× on the remaining arithmetic and deferred on
implementation/review cost (#158).
The ion advance as one window-set sequence (issue #450) is accepted under the design threshold (5 % of the ion substep); the row-batched kernels of issue #454 are the remedy if the forest mode's per-window efficiency reads above 1.5.
The column-content chain's wait row has its trigger (issue #675): the zone engine above 1.002 at np 96 or 192 with `zcolw` carrying at least half of the excess.

**Fidelity-disqualified (cost lever works, physics refuses it):**

| Idea | Verdict | Issues |
|---|---|---|
| `n_iono_ref_cond 0` (reference conduction off; the key removed by issue #601) | Largest single saving found — 155.6 s/step on the pre-#137-rungs baseline-flops stack (378.8 → 223.2 on that stack's window) — and print-identical at 12 steps; disqualified by a 4-simulated-hour window (reference Te secular drift +5,050 K; W_drag −12.6%, TEC −5.7%, NmF2 7%). `N=4` is the certified posture (shifts ≤ 0.07%) | #110, #137 |
| `n_skip_iono` 2/4 (skipping ion macro steps) | Two orders coarser in fidelity-per-saving than the conduction cadence (Q_tot 2.6% / 7.1%); scouting posture only | #110 |
| `n_iono_ref_adv > 1` (reference-transport cadence) | Premise falsified: the transport is CFL-subcycled, an accumulated-interval cadence conserves substeps; measured −0.7 s/step vs the projected 3–4 | #138, #110 |
| A cadence of the reference potential (its extrapolated hold) | The reference's extrapolated hold fails the cadence rule through sunrise, so the program solves on every step (issue #523). | #523 |

**Infrastructure verdicts:**

| Idea | Verdict | Issues |
|---|---|---|
| Multi-node on the site OpenMPI/MPICH/MVAPICH modules | Built without fast-fabric transport (Ethernet fallback; cross-node transposes ~0.78 s each) — infrastructure limit, durable fix is an admin rebuild | #142, #110 |
| Intel MPI adoption / np288 | Certified byte-identical and fabric-transparent at fixed np, but ~4 s/step single-node cost vs OpenMPI, and np288 trails np192 (granularity floor grows, transposes cross the fabric). Adoption not indicated; the code-side scaling rows rank first | #142 |

**Posture-dependent verdicts (the record-the-stack rule):**

| Idea | History | Issues |
|---|---|---|
| Anderson acceleration standalone | "Adds nothing further" on the 2026-08-04 stack (after the backward-error exit) — **revived and adopted** once inexact inner forcing landed; a negative is a property of the stack it was measured on | #11, #143 |
| Direction-adaptive coarse preconditioner priced on an early-state A/B | Timing-neutral on that vehicle — a null on an unrepresentative state, not a negative; the lever was load-bearing at production | #112, #110 |
| Exact lower-seam biharmonic completion of the hat-transfer coarse operator as the issue #270 fix | Verified exact against brute-force seam energy yet measured no-effect (1e7 battery still 600-cap, production CG unchanged): the lower seams' masses are 1/16 and 1/128 of the top seam's, and the defect was the coarse space, not the operator's entries; retained only for fallback-operator exactness | #270 |

## Reading and certification rules

- Counting convention: ` PCG diffusion iterations (last solve):` is the sum of the momentum and energy counts of the step's last solve (issue #444).
- On an ion-vote forest, count flaps with every ancestor of a refined leaf as refined; the first comparator's direct-parent count overstated it (issue #464).
- Lesson for a two-grid measurement of the F peak: state the running-mean telltale's bound relative to the unrefined forest's reading (issue #465).
- A consistent 1e-6 coefficient perturbation of the RKC pass is caught only by the forced-arm byte-identity gate, which is what that class of edit needs (issues #324, #327).
- A zone-twin bound wider than its bound of record is a finding, never a registration (issue #642).

## Measurement vehicles

The classes the record above is measured on, so a future session can
re-measure or re-baseline them:

- **Tracked np2 gate class** — the 100-step tracked two-way vehicle of the
  class-A batteries; **tilted deep np8** and the **two-way restart** arms are
  its siblings. Their decks and checkpoints were staged in each landing's
  campaign directory and are not kept; each landing's issue states its
  readings.
- **NZ3D production class (issue #642)** -- `skill/examples/NZ3D` (the
  W3_20250625 two-way DiffusionIMEX recipe in three dimensions, Nx 256 x
  Ny 64 x Nz 432, np 96): the three-dimensional production vehicle; its
  trunk frames and the windows of the dynamic forest are the developed
  state of the class, the readings recorded on #337.
- **Driven-wave neutral vehicle** -- `skill/stages/validate/scripts/reflect_gate/vehicle/` in its neutral posture (`i_ionosphere 0`, `tau_open_fac 0`): a 330 s surface tone through the 500-600 km sponge with `dt` pinned at 2.0 s, 3600 steps, np8 (~66 s per arm); the fidelity vehicle of the issue #315 sponge-cap pair, analysed with `reflect_diff.py` rung R3 against an uncapped arm.
- **Solver-architecture screening set (2026-09-03)** -- four shipped or test
  vehicles run as concurrent same-node arms for the diffusion-route decision:
  the `tests/iono` 550-km terrain mesh at `i_ionosphere 0` (np48, 200 steps),
  the shipped `IonoZoned3D` two-way deck (np8, 300 cold steps), the
  `tests/imex` 200-km terrain decks (np48, 300 steps) and
  `IonoAMR` on its archived `grid_iono` mesh (np48, 100 and 200 steps).
- **Neutral zoned IMEX timing pair (issues #434, #444)** -- the NZ2D W3
  terrain production deck (1544 x 1 x 432, `i_grid 2`, three interfaces,
  np 48 or 96, restarted from one checkpoint frame) and its `Ny 16`
  periodic-y strip `G3`, both run-directory decks of the issue #405 and
  #418 campaigns, which were not kept.  The W3 deck was the committed deck
  `skill/examples/NZ2D/W3_20250625/OneWay` in that campaign's
  neutral posture: the ionosphere off (`i_ionosphere 0`, `i_pencil_ion 0`,
  `i_ipot_extrap 1`, `i_tau_open_neutral 1`), no overturning closure
  (`i_ovmix`), its own output cadence and window and two keys the program
  has since removed, so the committed deck forms the reading's mesh but not
  its posture.  The strip's top zone has two y
  cells, which is why it is the vehicle that sized the issue #444 defect;
  the counts reproduce exactly on repeats while the seconds carry a 0.7 to
  4.9 per cent node spread, so quote the counts and read the seconds as a
  band.  The matched-stiffness iteration matrix that accompanies them is
  `krylov_verify` test 4 on staged zoned arms (`ki_*` 3-D, `kj_*` 2-D,
  `kw_*` W3), whose three-interface member `ki_z3` is the verify battery's
  row `kv_kiz3` (`IonoZoned3D` with `k_interface2 140 k_interface3 180`)
  of the recurrence certificate.
  Issue #447 added four CONTROL vehicles to that pair, stated with their
  readings on issue #447: the W3 restart anchor `czr3`
  (`i_restart 1` at `nt_restart 100`, the adoption anchor), the raster
  controls `czlo` and `dzlo` (the same decks with their interfaces moved
  into the dense lower atmosphere, k = 50/100/150), and the 3-D zoned
  Cartesian pair `az3`/`az0` (`IonoZoned3D` class at np 8, 200 steps, with
  and without interfaces).  A raster control is matched only where the
  middle zones' rasters match, so quote the `CUT` arm beside it whenever an
  interface term is claimed.
- **W3-1536 zone-engine vehicle (issue #347)** -- the NZ2D W3 mesh
  regenerated at Nx 1536 with its own trunk run by db3ae4ab: the class of
  the committed decks `skill/examples/NZ2D/W3_1536/Zoned/{OneWay,TwoWay}` on
  the mesh that `skill/examples/NZ2D/W3_1536/grid.inp` generates, its
  developed state a frame near t = 7 200 s
  of a run of the OneWay deck (the readings of record restarted from the
  trunk's frame 007051, t 7200.86 s, in the closure-free posture of *The
  cost tables of record*, where the committed decks arm `i_ovmix 1`); the
  Sep-6 frame 007024 of the 1544
  run tree is not a state of any program from e5e961e on and is not used
  (*Current baselines* above).
- **Milestone binaries** — `src/warmx.<sha>`, untracked, snapshotted per
  [build](../../build/SKILL.md); every ladder row's OLD arm is one of these.

## Update rules

- **One row per adopted lever or closed idea**, citing the issue (comment)
  that holds the measured evidence; keep the mechanism, not just the number.
- Adding an adopted lever: state its home (or "this file" if it has no other
  repo home), and update the ladder only for whole-step landings at the
  production class. The ladder's terminal row is the **defended baseline**
  ([perf Step 6](../SKILL.md#step-6--re-profile-and-record)) — keep it
  current, with its posture and window stated.
- No per-landing section: a landing changes a row of the ladder, the
  current baselines, the adopted-lever index or the negative ledger, or nothing. A row whose
  measurement is superseded is replaced, not appended beside; the reading
  itself (the landing's numbers and their narrative) goes on its issue.
- Adding a negative: record the **stack** (milestone SHA / posture) the
  verdict was measured on and the pre-registered criterion if one existed.
- A future stack change that plausibly invalidates a row (allocator, MPI
  rebuild against a real fabric, node architecture) justifies re-testing;
  cite the row when re-opening, and update it with the new verdict either
  way.
- This file is the home of the measured performance baselines that later work
  is judged against.
