---
name: run
description: "Use to launch a solver run, chain it across batch jobs or restart it from a checkpoint frame: the rank count (launch_check.py), the gated launch, wallclock chains, restart keys, worker-queue tasks. Not for whether a run is progressing or correct (use check-run), a run that failed (use debug) or a developer's battery arms (use validate)."
---

# run — launch, chain or continue the solver

## When to use

- A case directory holds `grid.dat` from [grid](../grid/SKILL.md), a `warmx.inp` from
  [case-setup](../case-setup/SKILL.md) and a **confirmed** `case-spec.json`: launch it.
- A run stopped or finished and must continue on the same grid: restart mode,
  [reference/restart.md](reference/restart.md).
- A run is longer than one batch job's walltime: a bounded chain,
  [reference/launch-hpc.md](reference/launch-hpc.md) and the chain contract
  [reference/run-manifest.md](reference/run-manifest.md).
- A verification, debug or screening task must run on a compute node without re-queuing:
  [reference/worker-queue.md](reference/worker-queue.md).

## The launch rule (two audiences)

1. **A run directory with a case specification** (`case-spec.json`; every case a user requests)
   launches only after `spec_gate.sh` and `launch_check.py` pass. Locally and inside a worker
   task body the entry point is `preflight.sh` (both checks and `mpi_check.sh`, then `mpirun`); on
   a scheduler it is the `single` or `seg` script `gen_batch.sh` writes (it applies
   `launch_check.py` when it writes the script, which runs `spec_gate.sh` and, on an `mpirun` or
   `mpiexec` launch, `mpi_check.sh` before its launch). A bare `mpirun` on such a
   directory skips the confirmed-spec, deck-versus-spec and grid-approval checks.
2. **A developer's verification arms and batteries** (the [validate](../validate/SKILL.md)
   runners, [debug](../debug/SKILL.md) reproductions, [perf](../perf/SKILL.md) probes on existing
   decks and frames) launch the solver directly on compute nodes. They carry no case
   specification and are outside this gate.

`spec_gate.sh <run_dir>` refuses the launch unless (1) `case-spec.json` is present and valid
JSON, (2) `spec_check.py` exits 0 (provenance, the ELICIT-REQUIRED audit, sanity), (3) it says
`confirmed:true`, and (4) `deck_check.py` matches the deck to the spec **and**
`<run_dir>/.stage_ledger.json` holds an approved `grid` entry. A chain segment the controller
edits runs it with `--chain-managed`, which exempts only `i_restart`, `nt_restart` and `n_steps`
from (4) ([run-manifest.md §3](reference/run-manifest.md#3-the-segment-wrapper-and-its-gate)).

The launch is a HARD boundary of the
[stage-gate protocol](../../warmx/reference/stage-gate.md) and, on a scheduler, the allocation
confirmation: the PLAN states the rank count, the expected outputs and the cost (on a chain, also
that the collect job runs `check_outputs.py` and builds the advisory report, at most 45 minutes,
into `<run_dir>/report/`); the RESULT is the gate's own `RUN GATE OK` output, then the run is
judged with [check-run](../check-run/SKILL.md).

## Where runs execute

- Never launch the solver, or any long task, on a login node: use a workstation, an interactive
  compute node, a batch job or a worker task. The queues, node sizes, MPI prefixes and worker
  bases of this site are in the site profile
  ([`skill/warmx/reference/site-vega.md`](../../warmx/reference/site-vega.md)).
- Run in a copy of the case directory outside the source tree: the solver writes its outputs
  into the working directory.
- The grid stage links only `grid_generation` and `warmx` into the run directory; `convert_filt`
  and `vel2slice` are not, so put the built `<repo>/src` on `PATH`
  (`export PATH=<repo>/src:$PATH`) or call them by full path
  ([file-flow invariant #9](../../warmx/reference/file-flow-and-invariants.md#3-invariants-must-hold)).

## The rank count

`python3 skill/stages/run/scripts/launch_check.py <run_dir> warmx.inp <N>` is the one authority
on whether `N` fits the deck's decomposition. It applies the grid stage's mirror of the solver's
placement and states the regime the deck is in. It **refuses** (exit 3) a count the solver stops
on: above the z slab's `Nz` planes, below the zone count, not equal to a pinned
`n_pencil_y × n_pencil_z`, a pencil count that leaves a rank no plane or no interior y row, or
below the ion floor `Ny >= 2 × n_pencil_y`. It **warns** (exit 4) on an uneven split, which the
solver runs load-imbalanced without any message. With neither pencil count pinned it reproduces
the solver's own selection and judges that pair. `gen_batch.sh` refuses to write a script on a
refusal and records a warning as a `# WARNING:` line; `preflight.sh` prints both verdicts.
Whether the deck itself is legal is case-setup's `validate_deck.py`, not this check.

- **Unzoned deck:** take the largest divisor of `Nz` not above the cores available;
  `python3 skill/stages/run/scripts/recommend_ranks.py <run_dir>/warmx.inp [--cores N]` prints it
  with the divisor list (it covers this layout only).
- **Zoned deck, or `i_pencil_ion 1` on an ionosphere deck:** the solver's per-zone greedy split or
  the ion-band partitioner places non-uniform z pencils, with no divisibility rule; preview the
  layout with `python3 skill/stages/grid/scripts/check_decomp.py zones ...` (options: `--help`).
  Each zone needs at least one rank. At `Ny = 1`, or on a thin quasi-2-D slab whose `Ny` halves
  toward 1 aloft, set `n_pencil_y 1` (z-only decomposition; the useful count is about `Nz/2`).
- **Before a long job**, run a short real `warmx` run at the chosen count (a few hundred steps):
  no NaN, the step columns read by the step rule of the stepping class
  ([check-run, Step rule](../check-run/SKILL.md#step-rule)), and `dims.out` showing the split
  you intended.

The invariants behind these rules:
[file-flow §3](../../warmx/reference/file-flow-and-invariants.md#3-invariants-must-hold)
(invariants #1–2).

## Launch

| Where | Guide | How |
|---|---|---|
| Workstation or an interactive compute node | [reference/launch-local.md](reference/launch-local.md) | `preflight.sh -np N` |
| Batch scheduler (one job, or a bounded chain) | [reference/launch-hpc.md](reference/launch-hpc.md) | `gen_batch.sh` from `run.manifest.json`; `submit_chain.sh` for a chain |
| Worker queue (verification, debug, screening) | [reference/worker-queue.md](reference/worker-queue.md) | an atomic drop of a self-contained task body |

From the run directory, with `<repo>` the checkout:

```bash
bash <repo>/skill/stages/run/scripts/preflight.sh -np N > run.log 2>&1             # warmx.inp
bash <repo>/skill/stages/run/scripts/preflight.sh -np N -- case.inp > run.log 2>&1 # another deck
```

- Always capture the solver's stdout (`> run.log 2>&1`): the solver writes no `warmx.out`, and
  the patch engine's completion line `AMR run complete.` exists only there.
- A `preflight: note - internal-tier keys set explicitly: ...` line is information, not a
  failure: it names the internal-tier keys the deck states outright (`validate_deck`'s NOTES
  channel); confirm each is intended (the launch does not wait for it).
- A deck with a `case-spec.json` beside it is changed through the spec and regenerated, its
  restart keys included ([case-setup, Changing a deck](../case-setup/SKILL.md#changing-a-deck)).
  `skill/stages/run/scripts/deck_edit.sh set <deck> <key> <value>` is the editor of every other
  deck (hand-written, battery, verify and task-body decks) and of the keys the chain controller
  manages on a managed segment; never a raw `>>` append:
  a key after a blank line or a missing final newline is never parsed and reads `DEFAULT` in
  `params.out`. After a run, `deck_edit.sh verify params.out <key>...` fails on any key the
  solver did not see.

## Restart (a mode of this skill)

Pick a committed frame (`python3 skill/stages/run/scripts/manifest.py inventory <run_dir>`), set
`i_restart 1` and the `nt_restart` token that names it (`nt_restart 12k` for `vel.00012k`) in the
spec's `mechanical_params` and regenerate the deck (with `deck_edit.sh` on a deck without a
spec), and launch through the gate on the same grid; the rank count may change. Frame rules, the
plain-restart steps, the extension table, AMR native and carve restarts and header
compatibility: [reference/restart.md](reference/restart.md).

## Chains

A run longer than one job is a bounded chain of checkpoint-restart segments that the scheduler
advances with no session attached: `submit_chain.sh` queues every segment and the collect job
after the user confirms the whole chain, `chain_step.sh` decides inside each segment, and
`skill/stages/run/scripts/hpc_reattach.sh <manifest>` reads the state from a cold session. The
batch wiring and the pre-submit confirmation are in
[reference/launch-hpc.md](reference/launch-hpc.md); the manifest fields, the controller and its
state machine in [reference/run-manifest.md](reference/run-manifest.md), the one statement of
the chain contract. On a deck that ends on `t_finish`, leave `chain.n_steps_total` unset.

## After the launch

Live progress, the post-launch checkpoint, completion, output integrity and physical
plausibility (`history.out` by column name, the step rule, the frames and products):
[check-run](../check-run/SKILL.md). The output catalog is
[file-flow §2](../../warmx/reference/file-flow-and-invariants.md#2-key-files).
