# Bottleneck catalog — classes, signatures, levers

The bottleneck classes the efficiency campaign actually encountered, each with
its profile signature, the levers that addressed it, and the issue that holds
the evidence. **The ranking is not stable**: every large win promoted a
different class to the top of the profile (the measured sequence ran
iteration count → per-unit granularity → memory traffic → collectives and
partition idle → iteration count again → rank placement → partition cost
model → compute width), and a class already optimized can return to the top —
solver iteration count led the profile three separate times. Re-read this
catalog from the top after every landing rather than walking it once.
Adopted values and rejected levers are indexed in
[measured-baselines.md](measured-baselines.md); measurement rules in
[measurement.md](measurement.md).

Contents: [0 Step count](#0--step-count-and-stiffness) ·
[1 Iteration count](#1--solver-iteration-count) ·
[2 Repeated work](#2--repeated-and-duplicated-work) ·
[3 Provably-zero work](#3--provably-zero-work) ·
[4 Memory](#4--memory-traffic-and-footprint) ·
[5 Communication](#5--communication) ·
[6 Load imbalance](#6--load-imbalance-and-decomposition) ·
[7 Placement](#7--placement-and-launch-posture) ·
[8 Compiler](#8--compiler-and-isa-posture) ·
[9 Defects presenting as cost](#9--correctness-defects-presenting-as-cost) ·
[10 Output](#10--output-and-io) ·
[Design-space triage](#design-space-triage-build-vs-measure-economics)

## 0 — Step count and stiffness

**Signature:** cost per simulated hour is high while every profile row looks
nominal; the adaptive `dt` is pinned by one term (read which CFL column
binds in `history.out` before optimizing any kernel).

The step *count* multiplies everything, so it outranks every per-step class:
the largest *single* wall-clock lever recorded is the IMEX core — 13.6×
larger step and 4.2× wall-clock on the zoned ALO-300 class (the two-way
campaign's ~41× is a stack of many levers)
(`doc/source/theory/imex_dycore.rst` §Measured performance; decision records
on issues #117 and #118; the 600-km testbed configuration record is #114).
That pair was measured with the former super-time-stepped deck value
(out-of-loop RKC once per step) carrying the diffusion; the wall-clock
ratio has not been re-measured with the PCG solve. Levers: implicit
treatment of the stiff term (`i_dycore 1`), subcycling the stiff term rather
than shrinking the whole step, capping the diffusivity inside the upper (z2)
sponge (`vis_cap_nu`) — on the explicit core this bounds the viscous-CFL
contribution of the low-density top rows where the adaptive `dt` is
otherwise set, while on the implicit IMEX diffusion path the cap does not
enter the `dt` rule at all (`rhs_fluxes` takes the advective limit alone on
the IMEX core) and its payoff is the PCG stiffness, and the stage count of
the RKC rung the ladder falls back to
(`vis_cap_nu = -1` derives that ceiling from the deck's own
background, reading the kinematic measure at the ANCHORING LEVEL —
`vis_cap_zfrac` of the z2 sponge width above the base of the sponge band
(`z_top - w_spongez2`), the default 0.5 being the sponge midpoint and 0 the
base-row rule of issue #114 — and is
refused on a time-varying background; the issue #315 pair measured the
derived value against the shipped one) — and, at
design time — refusing new terms an uncontrolled stability constraint (a
source that halves `dt` doubles the run). The metric consequence: price runs
in wall time per simulated time,
and compare arms with differing `dt` at equal simulated time
([measurement.md §2](measurement.md#2--comparison-design)).

## 1 — Solver iteration count

**Signature:** an iterative solve dominates; iteration totals high or capped;
per-iteration cost normal. **Reduce iteration counts before per-iteration
cost** — convergence policy moved this code more than any kernel rewrite, at
a fraction of the risk.

- Audit the exit criterion first: a certified backward-error exit collapsed a
  chronic 12-outer cap peg to 1 outer (electrostatic phase 7.7×, whole
  two-way step −24%) with solution outputs at print precision (issue #11).
- Then the inner/outer tolerance ratio (a two-decade inner over-solve),
  acceleration already implemented but off, and warm starts: inexact inner
  forcing + Anderson took a window's inner-CG total 7354 → 2005 (issue
  #143); residual tracking + a second-order warm start took it further to
  1573, and a tracked-class 100-step total 11426 → 686 (issue #110 record;
  `doc/source/theory/ionosphere.rst`).
- **Re-derive published recipes for the actual iteration map**: a textbook
  Eisenstat–Walker ratio-squared forcing pins at its cap on a linearly
  converging damped fixed-point map; the shipped form is residual-tracking
  (the review record in `doc/source/theory/ionosphere.rst`).
- **Price convergence levers on developed states only**, and re-measure a
  bench-proven gain in production before adopting — a stage that cut verify
  iteration floors 3× transferred nil to production because warm starts and
  pinning had already taken the prize (issue #148). Record zero-headroom classes
  explicitly (the quiet spun class prices these levers at exactly 0).
- **When the count grows with a structural depth, fix the preconditioner, not
  the tolerance.** On the patch forest's implicit diffusion solve the
  conjugate-gradient count per coarse step rose from 11 to a plateau of 53
  as the two-level thermosphere forest developed, while the same window at
  one level needed 3–7 and its level-0 tiling one. The cause was the line
  product's cross term `a**2*Lx*Lz` — on a mode rough in both directions the
  x,y,z product is no better than one sweep — so no exit-criterion or
  tolerance lever could reach it; a per-patch two-dimensional block
  correction of the product's residual halved the plateau to 24–25 with the
  condition estimate flat at 2.6–2.8 (issue #367,
  `doc/source/theory/amr.rst`). Two method notes travel with it: **measure
  the engagement, do not predict it** — a coefficient criterion for the same
  stage engaged the wrong forests, because the product's difficulty is a
  property of the modes the state excites and not of the coefficients (the
  one-level arm reaches a predicted defect of 0.9 at a condition number of
  1.1) and changed no count there while adding 14 percent to the diffusion
  pass, where engaging every leaf costs 43 percent more iterations; and **read the iteration
  count off the diagnostic, not off `kop`**, since an engaged block stage
  opens an operator application of its own per preconditioner application.
  The instrument is `i_pcg_diag` (per-solve Ritz extremes, condition
  estimate and the per-level partition of the residual).
  A second, independently measured instance of the same lesson is the
  electrostatic-potential preconditioner at `Ny > 1` (issues #383/#387):
  each line stage lumps the other transverse direction's face conductance
  into its diagonal, and on a tilted field that lump sits three to four
  orders above the couplings the stage inverts, leaving a 5e-4 eigenvalue
  family of the preconditioned operator that no tolerance lever reaches —
  261 Krylov iterations per warm solve on the `Ny = 4` strip against 4 at
  `Ny = 1`. The negative result is part of the record: **the lump is
  load-bearing**, and simply removing it (from the z-line stage, or from the
  z- and x-line stages) drove every solve to the 2000-iteration cap, because
  the stage then over-corrects the y-oscillatory modes and the composite
  loses its contraction — so the remedy had to invert both directions
  together (one exact y-z plane stage per x column, issue #387,
  `doc/source/theory/ionosphere.rst`), not delete a term. The instrument
  there is the same `i_pcg_diag` Ritz estimate, ported to the potential
  solve for the attribution.

## 2 — Repeated and duplicated work

**Signature:** a row's cost is a multiple of what one execution should cost;
call counts exceed the algorithmic need.

- **Frozen-quantity caches:** a quantity recomputed inside an iteration but
  frozen for an outer stage (metric constants, conductance-derived
  coefficients, gathered coefficient planes) is cached behind an explicitly
  bumped generation key, with the freeze invariant stated and enforced at
  the read site — bit-identical by construction, found at every level of the
  code (issues #143, #151, #159). Hazard: invalidation is driver-scoped, so
  a future edit refreshing state between the driver's solves must bump the
  generation; and call-count proxies change meaning (re-document the row).
- **Architectural duplication:** a whole subsystem executing more than once
  per step for booking purposes (the tracked-reference companion runs the
  full ion machinery a second time) doubles the payoff of every improvement
  to it and makes cadence levers on the duplicate first-order — but a
  cadence on physics is a fidelity decision needing a long-horizon study,
  not a print-identity check (issues #137, #110).
- **Cadence levers on subcycled work can be void:** if the work is
  CFL-subcycled, an accumulated-interval cadence conserves the substep count
  — one such lever, projected at 3–4 s/step, measured −0.7 (issue #138).

## 3 — Provably-zero work

**Signature:** arithmetic on values that are exactly zero by structure —
container-sized loops over shorter true bandwidths, dense scans over sparse
write sets, transport of identically-zero velocities.

Skipping it is bit-identical by construction when the zero is exact: no
accuracy argument needed, only an **enumeration of the structure** (stated in
the code as the contract future writes must stay inside) and a **runtime
guard that refuses anything outside it**. Instances: per-segment true
bandwidth (~1/6 of the arithmetic multiplied exact zeros; 1.15e11 → 9.6e10
flops/unit), sparse-offset band zero/scan, the zero-transport x-sweep skip
(issues #137, #158, #138 follow-on).

## 4 — Memory traffic and footprint

**Signature:** kernels far below peak flops; serial speedups that evaporate
in situ; RSS growth with rank count.

- **On a fully-subscribed node the currency is bytes moved, not flops —
  this is also the operative form of the cache-locality principle here.**
  Transformations that remove streaming traffic survive in situ (a batched
  condensation predicted from bytes-and-flops arithmetic over-delivered:
  5.8× serial, 6.2× in situ; a bandwidth-halving fold delivered its
  predicted ~3.9×); equal-traffic locality/scheduling wins do not (2.42×
  serial → 1.40× in situ; a cache-blocking 1.60× serial → 0.99× and was
  reverted) (issues #139, #143). The screening question for a layout or
  blocking idea is therefore "does it reduce bytes moved?", not "does it
  improve reuse?" — predict the in-situ gain from the traffic reduction,
  and distrust serial speedups that reduce neither bytes nor flops.
- **Screen retention before designing:** GB/rank and bytes moved per step
  ([`estimate_mem`](../../../warmx/reference/executables.md) for the deck's
  own footprint). A factored-forest reuse priced at ~100 TB-class; replicated
  mirrors at ~7.5 GB/rank were replaced by a pure permutation (one
  `alltoallv` out, owned storage, reverse back) that is np-invariant **by
  construction** and cut max RSS ~2× (issues #110, #76). The same arithmetic
  that closes a retention scheme often points at the permutation redesign.
  The forest's level-0 composite was the same shape a second time: a
  whole-domain assembly reduced by seven or eight `MPI_BOR` allreduces per
  compose on every rank, replaced by an owner-computes permutation between
  patch owners and slab owners (`amr_bridge.f`, issue #341) that delivers
  each rank only the rows its slab consumers read — step 2.55 s to 0.89 s on
  IonoAMR np48, the composite rows 89.2 s to 2.7 s over 60 steps; the
  base arrays are allocated at the rank's slab since issue #342 (the
  per-rank high-water mark on that vehicle fell from 0.79 to 0.38 GB).
  The last step of that arc is to stop assembling at all: issues #357/#358
  made the implicit diffusion solve hierarchy-native — it applies the same
  operator kernels per patch and solves the hierarchy's own lines — so the
  composite (and its `cmps` row) is gone from the solve path, and the
  figures above are the record of the arrangement that needed it.
- Allocation-rate reduction is measured, not assumed: eliminating ~1.33M
  heap pairs per substep per rank measured +0.06 s/step (the allocator
  absorbs same-size pairs) and was reverted (issue #143 record).

## 5 — Communication

**Signature:** collective-heavy rows; cost scaling with iteration count
rather than message size; cross-node cost cliffs.

- **Per-iteration collective count is a first-class cost independent of
  bytes.** Fuse independent reductions into one message with each
  component's fold order preserved element-for-element (bit-identical
  restatement); cache reductions of frozen quantities; restrict gathers to
  contributor rows when excluded rows are exact zeros. One landing cut
  collectives per CG iteration from 7 to ~4 (issue #143).
- **Verify what the MPI stack was built against before planning scale-out**
  — a transport-layer gap can make a second node strictly harmful, and even
  with the fabric proven transparent at fixed np, added ranks can be
  consumed by the code's own granularity floors and cross-fabric transposes.
  Judge a stack by whether the **scaling rows** improve, not the fixed-np
  wall (issue #142; the site's current stack verdict, with its expiry
  condition, is in the infrastructure rows of
  [measured-baselines.md](measured-baselines.md)). Know the strong-scaling
  knee of the configuration and re-derive it when the code changes (the
  #128 knee record; the #130 imbalance bar).
- **A bitwise-OR assembly of a disjointly owned field is a permutation
  wearing a reduction's cost.** Its payload is the whole domain on every
  rank and independent of the rank count, so it cannot scale; when every
  cell has exactly one writer and every reader needs a known window, ship
  each cell once from its owner to the ranks whose window holds it, from
  plans built on replicated metadata (no collective to build them), with a
  coverage assertion at every rebuild.  Size the receiving array to that
  window and the audit comes free: once the window IS the array (issue #342
  retired the forest's full-domain range override), a stray read outside it
  is an out-of-bounds reference a bounds-checking build reports at its site,
  rather than a silent read of a parked row (`amr_bridge.f`, issue #341: the
  forest composite rows 89.2 s to 2.7 s over 60 steps on IonoAMR np48; the
  `tau_open` folds of the same path still carry the old shape, issue #337
  Phase 2).  The cheapest permutation is the one that is never needed: the
  same field can often be consumed where it already lives — the forest's
  implicit diffusion solve stopped assembling a composite altogether once
  its operator was applied per patch (issues #357, #358).

## 6 — Load imbalance and decomposition

**Signature:** large max−mean spread on a compute row; a barrier row whose
bracketed local work is negligible; many ranks owning zero work of the
dominant kind.

- **When a subsystem occupies part of the domain, the decomposition sets the
  floor, not the kernel.** Check how many ranks own zero work of the
  dominant kind before optimizing that kernel (55% of ranks owned zero
  ion-band cells; 92.5% of the barrier idle sat on them — issue #138).
- **A partitioner that balances one work class concentrates every other
  class.** Price all classes in the objective, calibrate weights from
  identical-geometry cohort measurements (the fit said ~17×, cohorts said
  2.2×), split at the physical boundary where cost changes, and score the
  critical path, not the mean. Expect a declared diagnostic re-baseline —
  payload identity does not extend to rank-grouped sums (issues #150, #144,
  #138).
- **Ownership maps are load-balance mechanisms:** a single `mod(u, np)` map
  couples unit type to rank through `gcd`; at np192 it left 128 of 192 ranks
  with zero internal units. Per-type round-robin with a phase shift bounds
  per-rank counts; ownership-only changes are bit-identical because they
  select which rank executes unchanged serial arithmetic (issue #143).
- **Decomposition shape is a lever in itself:** halving the band quantum via
  `n_pencil_y` 2 → 4 measured −2.1 s/step at identical CG totals — a
  feasibility knob that is also a performance knob
  ([measured-baselines.md](measured-baselines.md)).
- Structural refusals to respect: relocating a wait does not remove it (a
  band-scoped communicator), substep-serial reductions cannot be batched
  (each dt depends on the previous), and compute savings that accrue to
  already-idle ranks buy zero critical path (issue #138).

## 7 — Placement and launch posture

**Signature:** wall variance far above row-level variance; monotonic
degradation within a job; cost concentrated in collective-wait rows with
byte-identical payloads.

Unpinned ranks migrate under the kernel scheduler — establish the pinned
posture (owned by
[launch-hpc](../../run/reference/launch-hpc.md#generate-the-batch-script-do-not-hand-edit-templates))
before pricing anything; it was both ~25% of step time and the instrument
repair (issue #152). Distinct binaries additionally occupy distinct
code-layout attractors (~1 s/step scale, size-insensitive, selected — not
stabilized — by alignment flags); see
[measurement.md](measurement.md) for the comparison rules this forces
(issue #146).

## 8 — Compiler and ISA posture

**Signature:** kernel-bound rows on files compiled at the conservative
posture; vectorization absent where profitable.

Compiler posture is **per translation unit, measured, and double-gated**: its
own byte gate against the same source at the old posture, plus a paired
same-node measured benefit. Optimization levels are not bit-neutral on this
toolchain — an optimizer can substitute differently-rounding vectorized math,
and floating-point contraction is armed by target flags independently of the
FMA switches — and whole-tree `-O3` failed both bars at once: not
byte-compatible **and** slower. The flag strings, the scoped rules, the
load-bearing guard flag, and the mechanism record are owned by
[build](../../build/SKILL.md);
object-audit rules in [measurement.md](measurement.md) (issues #143, #146,
#158).

## 9 — Correctness defects presenting as cost

**Signature:** a phase intrinsically "expensive"; solver iteration counts
that resist every tuning lever; a partition that no weight setting fixes.

Before accepting a cost as intrinsic, instrument the phase's own internal
invariants — operator adjointness, preconditioner definiteness, metric
consistency, realized ownership counts. A mis-specified inner-product metric
broke the coarse solve outright (issue #108) and an indefinite
preconditioner cost an order of magnitude (issue #112); an undocumented
weight constant cost a partition (issue #144); and the campaign surfaced
further latent defects because its gates and reviews compared what ordinary
runs never compare (#145, #156, #157, #160 through the gates; #147 through
an adversarial review). File each as its own issue.

## 10 — Output and I/O

**Signature:** a large `outp` row *that scales with write cadence*;
rank-serialized or single-file writes. Read `outp` with the arrival-skew
rule: on a history step its first statements are collective (the `iono_hist`
reductions, the per-zone stiffness trace), so skew from the preceding
compute is charged here — a large `outp` that tracks rank imbalance rather
than cadence is [class 6](#6--load-imbalance-and-decomposition), not I/O.

Output cost is attributed by the `outp` phase row (issue #168): the
step-loop output region — the history record including its collective
reductions, the slice stream, the box and station region writers
(`region_output.f` since issue #192), and the checkpoint frame —
so an added writer shows up in the profile
rather than folding silently into `step` (row semantics:
[file-flow §2](../../../warmx/reference/file-flow-and-invariants.md#2-key-files);
a genuinely new writer outside that region still needs its own bracket —
[measurement.md §7](measurement.md#7--meter-implementation-notes)).
Levers this project already relies on: the output-cadence knobs
(`n_skip_*`), binary payloads over formatted text for anything compared at
the ULP level, keeping writers off the inner substeps, and Lustre hygiene
(bounded frame cadence, tar/clean finished run dirs —
[site-vega §Identity & filesystem](../../../warmx/reference/site-vega.md#identity--filesystem)).
At design time, price bytes per frame per rank × frame cadence against the
step budget (design checklist item 8).

## Design-space triage (build vs measure economics)

Before any large architectural option, quantify: (i) the fraction of the
step it can address, (ii) the scope of change (files/SLOC and certification
debt), (iii) whether its accuracy premise is established — then convert the
open premise into a cheap measurement rather than a design assumption. A
proposed grid migration implicated 95 of 157 files for a 2.25%-of-step
neutral-side prize, and a 44-point accuracy sweep removed its accuracy
rationale entirely (issue #110 record, grid-strategy study). Analysis with
explicit inequalities can close an option more cheaply than a prototype —
check the inequalities against production numbers, and **record the closure
as a negative** in [measured-baselines.md](measured-baselines.md) so it is
not re-derived.
