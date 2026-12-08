---
name: perf
description: "Use when a correct run costs too much, or when an optimization, a launch-recipe or a compiler-posture change is proposed: obtain a trusted timing, attribute it, screen the levers, measure the candidate and land it under the byte-identity gate. Not for a run slower than its own baseline (use debug); not for byte-comparison mechanics (use validate)."
---

# perf: performance engineering

The question is *what does the run spend its time on, and which change is worth landing?*
The method is a loop, not a list of fixes: cost premises are often refuted by the first
direct measurement, a certified optimization can measure flat in situ, and every landing
re-ranks the remaining bottlenecks. References:
[measurement.md](reference/measurement.md) (obtaining a timing that supports a verdict,
reading the profile), [bottleneck-catalog.md](reference/bottleneck-catalog.md) (classes,
signatures, levers) and [measured-baselines.md](reference/measured-baselines.md) (the
baseline ladder, the current baselines, the adopted-lever index, the measured-negative
ledger).

**perf against debug.** Cost anomalous for the deck (slower than the run's own baseline at
the same deck and ranks) goes to [debug](../debug/SKILL.md) first; cost nominal but
unaffordable is an engineering target here (the boundary:
[symptom-catalog class 5](../debug/reference/symptom-catalog.md#class-5--slow--imbalanced)).
Out of scope: allocation trouble ([launch-hpc.md](../run/reference/launch-hpc.md)),
byte-comparison mechanics and residual adjudication
([validate](../validate/SKILL.md#arm-provenance-and-reading-a-difference)), and the
adoption of a lever that trades fidelity for cost (the owner's, on the issue; perf supplies
the evidence).

## Step 1 — Establish the instrument

**No verdict without a known noise envelope.** A timing comes from a node proven nominal,
an exclusive whole-node allocation that requests every core, a core-pinned launch
(`--map-by core --bind-to core`) and `i_prof 1`: posture and evidence in
[measurement.md §1](reference/measurement.md#1--instrument-posture-before-any-number-is-trusted),
request forms in the site profile ([site-vega.md](../../warmx/reference/site-vega.md#scheduler)),
pinning in [launch-hpc.md](../run/reference/launch-hpc.md#generate-the-batch-script-do-not-hand-edit-templates).
Pinning is both a lever and the repair of the instrument (unpinned, the same-binary
envelope is more than an order of magnitude wider; issue #152).

- `prof.out` is written only on **normal completion**, by both drivers: time a bounded
  window that completes.
- On a patch forest the rows nest differently, count per level, substep, fill or solve
  rather than per step, and the slab's exchange rows read zero: read
  [measurement.md §5](reference/measurement.md#5--reading-the-profile) before pricing
  anything there; a dynamic forest's `amr_track.out` carries the regrid work.

**Channels.** A timing verdict comes from an exclusive whole-node batch job. The
[worker queue](../run/reference/worker-queue.md), a shared partial-node allocation, carries
screening probes, kernel harnesses and the byte-gate arms of an A/B; a harness contention
arm, which must fill the node, rides the exclusive job. Where heavy work may run:
AGENTS.md, *Compute and workspace safety*.

## Step 2 — Baseline and attribute

Seconds per step come from the `prof.out` `step` row (`mean`, whole-run seconds per rank,
over `count`, the steps profiled) or the final `Run time =` line over the step count
(`history.out` holds no wall clock). The metric is wall time per simulated time; seconds
per step stand for it only while `dt` is equal across arms
([catalog class 0](reference/bottleneck-catalog.md#0--step-count-and-stiffness)). Read the
rows in cost order:

- **Split a bracket until each row names one mechanism**: a row holding two comparable
  terms is an ambiguity, and every estimate keyed on it inherits it. Rows nest,
  communication rows contain the arrival wait, never sum rows.
- **Write the bottleneck hypothesis as a falsifiable number before building anything**,
  then measure that number (premises refuted this way: issues #137, #138, #139).
- **Instrument, do not theorize**: when competing explanations survive reading, a short
  temporary probe emitting the discriminating scalars settles it in one run; it stays in
  the campaign rig and is reverted before the real edit.

## Step 3 — Classify and screen

Classify each dominant row against the [bottleneck catalog](reference/bottleneck-catalog.md),
then screen every candidate lever before designing it:

1. **Multiplicity**: how often per step the work executes; duplicated companion or
   reference passes hide in coarse brackets and can double a row.
2. **Memory feasibility**: retention in GB per rank
   ([`estimate_mem`](../../warmx/reference/executables.md)) and bytes moved per step; a
   reuse that is an obvious flop win is often infeasible on memory at production size.
3. **Correctness class**: bit-identical by construction, re-baseline, or a physics trade;
   it sets the gate (Step 5).
4. **The ledger**: read the
   [measured-negative ledger](reference/measured-baselines.md#the-measured-negative-ledger)
   first; do not re-attempt a recorded negative without new evidence. A verdict holds for
   the stack it was measured on; a lever interaction can revive one.

## Step 4 — Measure the candidate

Register the acceptance bar and the predicted gain on the issue before the paired run (a
bar set afterwards, inside the envelope, is not a verdict), then use the cheapest
measurement that discriminates:

1. **Analysis**: bytes-and-flops arithmetic or an explicit inequality against production
   numbers ([design-space triage](reference/bottleneck-catalog.md#design-space-triage-build-vs-measure-economics)).
2. **A temporary probe** emitting the discriminating scalars.
3. **A standalone serial kernel harness** at production geometry and flags, bit-checkable
   against the verbatim kernel, on a compute node; its contention arm (N copies at full
   occupancy) runs the candidate as well as the baseline.
4. **The in-situ paired run, the verdict**: two arms on one node in one job, AB and BA near
   the envelope, adjudicated on the row the change touches, same-binary anchors across
   binaries, on a developed state (an early state can make a solver measurement vacuous);
   [measurement.md §2](reference/measurement.md#2--comparison-design).

A serial harness over-values a scheduling transformation, whose serial gain can shrink to
parity in situ (issues #139, #143): the in-situ pair decides.

## Step 5 — Land under the correctness contract

- **An optimization that claims to move nothing lands on the solver tier** of
  [develop](../develop/SKILL.md#verification-tiers): the core set reads identical against
  the milestone program, with a timing arm. Prefer transformations bit-identical by
  construction (permutations, reorderings that keep each element's operation sequence,
  exact-zero elimination, one writer per slot). A convergence-policy or cadence lever
  carries its own scoped certification.
- **A lever that cannot be bit-identical moves results by intent** (the tier of that name
  in develop) and ships default-off, byte-inert at its default, and is adopted in the
  production recipe.
- **A measured negative is a result**: remove the code (no wrong-path or unmeasurable
  opt-in stays) and record idea, numbers and mechanism on the issue and in the
  [ledger](reference/measured-baselines.md#the-measured-negative-ledger).
- **A cadence or skip lever is fidelity-gated on a long window**: a short window cannot see
  secular drift (issue #110). Define the acceptance observables first; adoption is the
  owner's.
- **A change that claims bit identity absorbs no defect repair**: each latent defect the
  gates or reviews expose gets its own issue
  ([github](../../github/SKILL.md#2-decide-comment-or-new-issue), procedure 2).
- **An adversarial review before the commit** ([develop](../develop/SKILL.md#review)); on
  performance work it catches, for instance, a stale launch binary that leaves an adopted
  recipe inert.

## Step 6 — Re-profile and record

Savings on the same row do not add, and every landing re-ranks the board: re-profile after
it and re-price the remaining levers. The reading goes on the issue; in
[measured-baselines.md](reference/measured-baselines.md) a landing changes a row of the
ladder, the current baselines, the lever index or the ledger, or nothing, and a superseded
row is replaced, not appended beside.

**Defend the achieved baseline.** The terminal ladder row is the defended number: a
landing that touches the stepping path, performance work or not, reads its whole-step cost
on a cheap tracked-class arm against it, judged against the measured envelope. The byte
gate certifies bits; this reading certifies cost.

## Performance-aware development (new capabilities)

While designing code on the stepping path (physics, a solver stage, I/O, diagnostics):

1. **State the multiplier and the expected cost** (per substep, step, cadence or solver
   iteration; seconds per step at the production rank count) before coding, and the
   constraint the work puts on `dt`: a stiff source or a faster wave that halves `dt`
   doubles everything else ([class 0](reference/bottleneck-catalog.md#0--step-count-and-stiffness)).
2. **Count collectives, not only their size**; a new reduction keeps decomposition
   invariance (canonical fold order under the determinism posture) and fuses with an
   existing message where possible ([class 5](reference/bottleneck-catalog.md#5--communication)).
3. **Price memory first**: retention per rank; a per-call heap allocation on the stepping
   path justified and measured when it matters
   ([class 4](reference/bottleneck-catalog.md#4--memory-traffic-and-footprint)).
4. **Ask what is frozen**: a quantity recomputed inside an iteration but frozen for an outer
   stage is a cache candidate; state and enforce the freeze invariant at the read site
   ([class 2](reference/bottleneck-catalog.md#2--repeated-and-duplicated-work)).
5. **Check the decomposition**: work on a rank subset (a z band, one zone) is floored by
   the partitioner's cost model ([class 6](reference/bottleneck-catalog.md#6--load-imbalance-and-decomposition)).
6. **Measurable on day one**: bracket the work in `i_prof` (`prof_timing.f`;
   [measurement.md §7](reference/measurement.md#7--meter-implementation-notes)), including
   conditional branches, or the row reads zero where it matters; document the row and
   re-document it in the commit that changes it. Give the kernel an entry a standalone
   harness can drive at production geometry where practical: a subsystem reachable only
   from the full time loop can be priced only by a queued production pair.
7. **Inert when off**: byte-inert at its default, gated by the core set of
   [validate](../validate/SKILL.md#the-core-set), with a positive-engagement assertion.
8. **Price new output**: bytes per frame per rank times cadence, writers off the inner
   substeps. Only a writer in the step loop's output region is attributed (`outp`); one
   elsewhere in the loop folds into `step`, one outside the loop is charged to no row, so
   give it a bracket ([class 10](reference/bottleneck-catalog.md#10--output-and-io)).
9. **Fortran the compiler does not check**:
   - `.and.` does not short-circuit: nest a test whose second operand indexes by the first
     (`amr_ghost.f kf_tanw()` read `pg%zc(tc)` out of bounds on z faces only when
     `amr_bx > amr_bz + 1`), and put a non-square patch vehicle (W3-1536 at 16 x 8) in
     every bounds-checked arm set.
   - Never pass a module variable as an actual argument to a routine that updates it,
     directly or through a descendant (`amr_subcycle.f amr_advance_subcycle()` passed the
     module clock `time`, and every substep above level 0 started one coarse step late):
     pass a copy (`t0s = time`).
   - Release an on-need cache only after its last consumer: a leaf-set cache at the
     regrid's tail, after `amr_adapt.f patch_adapt_states()`; a fall-through to another
     source is a located stop, never a silent default.

## Gate and next

- Reading profiles and adjudicating results needs no approval.
- Timing arms in a landing or a delegated campaign are developer work
  ([develop](../develop/SKILL.md)); worker tasks on existing decks are the worker queue's
  diagnostic channel. For a user's case, a production-scale batch timing job is a run
  launch under the gate of [run](../run/SKILL.md), its PLAN
  ([stage-gate.md](../../warmx/reference/stage-gate.md)) stating the node-hours.
- A change to `src/`, the `Makefile` or `compiler.spec` lands through
  [develop](../develop/SKILL.md) with a timing arm; from a user's case session it first
  waits for the user's approval ([debug, Step 3b](../debug/SKILL.md#step-3b--code-level-root-cause-protocol)).
- A launch-recipe adoption (pinning flags, rank counts, recipe deck flags) re-enters the
  gate of [run](../run/SKILL.md); a fidelity-trading lever stops at the evidence (the
  measured cost and fidelity pair with a recommendation).
- A landed optimization's user-facing behaviour is documented through the doc map of
  [develop](../develop/SKILL.md), and the optimization is recorded per Step 6.
