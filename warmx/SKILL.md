---
name: warmx
description: "Use when a user asks for a WARM-X simulation case: set it up, run or continue it, check it, analyse its output or find why it failed. Takes the request to a case specification the user confirms and routes it through the stage skills under the stage gates. Not for changing the repository; use develop."
---

# WARM-X case workflow

WARM-X is a compressible Navier-Stokes finite-volume solver (Fortran, MPI) for atmospheric waves
from the ground to the thermosphere (wave packets, stratified turbulence, mountain waves, surface
forcing), with optional ionosphere coupling and patch AMR. A run reads a mesh
(`grid.dat`, built by `grid_generation` from `grid.inp`) and a deck
(`warmx.inp`), and writes `history.out`, frame products and checkpoint frames
([file-flow-and-invariants.md](reference/file-flow-and-invariants.md)).

## The two axes

A case is two orthogonal choices plus package overlays (model:
[case_model.yaml](../stages/case-setup/case_model.yaml); per-axis sheets:
[intake-axes](../stages/case-setup/reference/intake-axes.md)):

- **Excitation** (multi-select, at least one): `ic_packet` · `surface` · `terrain` · `none`.
- **Background** (single): `column` · `lattice` (the two forms of `background.neutral`).
- **Packages** (overlays): `ionosphere` (+ open lateral boundaries) · dycore `explicit` /
  `imex_krylov` · AMR `amr_static_band` / `amr_dynamic`
  (+ `amr_subcycle`). Overlay legality is checked by the schema (`validate_deck.py`), not the model.
- **The one illegal cell:** `ic_packet` × `lattice` (a lattice refuses
  `i_wave_source 1` at a fresh start); `gen_deck.py`, `validate_deck.py` and `spec_check.py` refuse it.

## Routing categories

Place the goal on the axes, read off its row, then invoke its skills in order (linked in
[Stages and ordering](#stages-and-ordering)); first use on a machine prepends build. The anchor is
the nearest shipped example; its validation status is stated only in
[skill/examples/README.md](../examples/README.md). Read it there, steer toward run-verified paths,
and state plainly what a path has not verified.

| Request shape | Cell / mode | Skills in order | Anchor example |
|---|---|---|---|
| Idealized wave packet or plane wave | `ic_packet` × `column` | grid → case-setup → run → check-run → postprocess | Packet2 |
| Surface-forced waves | `surface` × any | the same; `surface` also needs `boundary.surface` from assimilation's tooling | QuakePulse2D |
| Terrain / mountain waves | `terrain` × any | grid (terrain) → case-setup → assimilation → run → check-run → postprocess | suite NZ2D (each case carries the ionosphere overlay; a neutral case omits it) |
| Prescribed real winds | `column`/`lattice` | insert assimilation before run | NZ2D (4-D); IonoQuiet, IonoTID (1-D) |
| Ionosphere-coupled (one/two way, open lateral boundaries) | any legal cell + `ionosphere` (two way needs an IMEX dycore) | the same; overlays and two-leg spin-up in case-setup | IonoQuiet (2-D), IonoOpenY (3-D) |
| Patch AMR (static band, dynamic) | any legal cell + an AMR package | the same; AMR keys in case-setup | IonoTID (dynamic); terrain waves NZ2D/W3_1536 (`doc/source/user/amr_wave_case.rst`) |
| Ionosphere under AMR | `ionosphere` + an AMR package | the same | IonoAMR; IonoForest |
| Continue or extend a run, same grid | mode: restart | run ([restart.md](../stages/run/reference/restart.md)) → check-run | — |
| Is a running or finished run nominal? | mode: check | check-run | — |
| Analysis of existing output | mode: no new solve | postprocess → report | — |
| New machine or HPC account | mode: install | build | — |
| Run fails to start, terminates, diverges, is wrong, or is slow against its baseline | mode: triage | debug → back to grid / case-setup / run | — |
| A correct run costs too much | mode: performance | perf; a code change it leads to follows develop | — |

## Stages and ordering

| Skill | When | Notes |
|---|---|---|
| [build](../stages/build/SKILL.md) | per machine; after a pull or source change | first section: a new machine |
| [grid](../stages/grid/SKILL.md) | required | first authoring stage: run directory, `Nx`/`Ny`/`Nz`, `i_grid`, extents; HARD gate |
| [case-setup](../stages/case-setup/SKILL.md) | required | authors `warmx.inp` from the confirmed spec, reading the grid's dims |
| [assimilation](../stages/assimilation/SKILL.md) | a `background.neutral` to build (no shipped one copied), an ionosphere deck (`background.iono`), `iubc_z1 11`, the ion potential-solve files | external input files, before run |
| [run](../stages/run/SKILL.md) | required, repeatable | gated launch only; restart is its mode |
| [check-run](../stages/check-run/SKILL.md) | required, during and after run | status, completion, output integrity, plausibility |
| [debug](../stages/debug/SKILL.md) | on failure | case-level vs code-level triage |
| [postprocess](../stages/postprocess/SKILL.md) | optional | converts, measures, visualizes |
| [report](../stages/report/SKILL.md) | after collect | advisory browser report; not gated, never changes a verdict |
| [perf](../stages/perf/SKILL.md) | conditional | when cost, not correctness, is the problem |

**Hard ordering:** build → grid → case-setup → [assimilation] → run → check-run. Grid precedes
case-setup because a stretched mesh lets `grid_generation` *compute* the final counts: the deck is derived
from the grid, never the reverse. The confirmed spec feeds both (extent, resolution and stretching
drive grid; the physics drives case-setup, which reads the grid's dims back), so the spec CONFIRM
precedes grid. Invariants: the dims and `i_grid` agree across `grid.inp`, `warmx.inp` and `grid.dat`; the
rank count is one `skill/stages/run/scripts/launch_check.py` accepts.

**Per-stage gates.** Every gated boundary follows one protocol, PLAN → EXECUTE → RESULT → STOP for
the user's explicit approval: [stage-gate.md](reference/stage-gate.md) (scope, gated boundaries,
what each RESULT cites, anti-rationalization clauses, an owner-delegated campaign's approval). Do
not gate micro-steps; fold staging, linking and module loading into the adjacent stage's PLAN. No
stage starts on "looks fine", an imperative, or narration.

## Intake — from request to a confirmed case spec

Before authoring anything, turn the request into a written, checked **case spec** the user has
explicitly confirmed. No build, grid or run begins until the step-6 CONFIRM completes.

### THE HARD RULE — never silently set a physical parameter

Every authoring field is in one of three tiers: **ELICIT-REQUIRED** (never defaulted: domain extent,
the phenomenon's defining scales, the background and wind source: the form and content of
`background.neutral`), **PROPOSE-AND-CONFIRM** (a default is allowed but surfaced as an explicit question with
its physical consequence), **MECHANICAL** (set deterministically, then verified). Membership:
[case-setup's three decision tiers](../stages/case-setup/SKILL.md#the-three-decision-tiers-canonical).
`spec_check.py` enforces it: `silent_physical_inventions` **and** `unelicited_required_fields` must
both be `0`. **Provenance does not exempt the gate:** choosing or running a pre-made deck (an
example, a copied run directory, a previous case) makes every physical decision it encodes, which
the user must still CONFIRM.

### The 6-step flow

1. **Orient** — a vague request: give the capability overview (the axes) and let the user point.
2. **Place on the two axes** — fix the excitation(s) and the one background; reject the illegal
   cell. The cell selects the [routing row](#routing-categories).
3. **Anchor and diff** — present the nearest case of the [example library](../examples/README.md)
   with its status as the baseline and ask *what to change*. The agent authors the deck with
   case-setup's `gen_deck.py`; it never hand-assembles a deck and never copies a deck and runs it.
   That binds the agent, not the solver: validate a hand-written deck (a supported input; manual
   [user/configuring.rst](../../doc/source/user/configuring.rst)), do not replace it.
4. **Tiered elicitation** — start from the
   [user-prompt template](../stages/case-setup/reference/user-prompt-template.md), then the
   per-axis sheets of [intake-axes](../stages/case-setup/reference/intake-axes.md). Always ask
   ELICIT-REQUIRED fields; always surface a PROPOSE-AND-CONFIRM default as an explicit question;
   set MECHANICAL fields and verify them. A bare case type ("a 2-D gravity-wave case") supplies no
   physical field: that is step 1.
5. **Check and surface** — run `skill/warmx/scripts/spec_check.py <case-spec.json>`: grounded
   checks (stratification, Richardson number, resolution, dims, rank count via `launch_check.py`,
   CFL) and both audits, which must read `0`. State any breakage and any path not run-verified.
6. **Converge and CONFIRM** — present the spec, then **stop and wait**. CONFIRM is the user's
   explicit "yes" in a **separate turn**; your narration is not confirmation. The agent writes
   `confirmed: true` only on that yes, or under a recorded owner delegation
   ([stage-gate.md, Scope](reference/stage-gate.md#scope)) with a `confirmed_note` citing it;
   never on its own judgment. Contract: [case-spec.md](../stages/case-setup/reference/case-spec.md).
   This **science** gate is distinct from the HPC pre-submit gate; do not collapse the two.

An imperative ("just run a … case") asks for the *right* run, not for skipped gates, and is not a
delegation. Launch a case **only** through the gated entry point
(`skill/stages/run/scripts/preflight.sh` locally, the gated segment script on HPC;
[run](../stages/run/SKILL.md)); a bare `mpirun ./warmx` is a forbidden bypass of the gate.

After an accepted run (check-run PASS), consider the case for the example library under its
[curation policy](../examples/README.md#curation-policy).
