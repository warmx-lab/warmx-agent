# Launch — workstation or interactive compute node

Run the solver with `mpirun` on one machine you hold: a workstation, a laptop, or an interactive
compute allocation. For a batch scheduler use [launch-hpc.md](launch-hpc.md). Size the rank count
first ([run SKILL.md](../SKILL.md#the-rank-count)) and bring `N` here.

## Prerequisites

`grid.dat` in the run directory, a `warmx.inp` whose dimensions match `grid.inp` and
`grid.dat`, the `warmx` executable reachable, a **confirmed**, audit-clean `case-spec.json`, and
an approved `grid` entry in the stage ledger; the gate below re-checks the specification and the
ledger in code. The dimension and decomposition invariants are in
[file-flow-and-invariants.md §3](../../../warmx/reference/file-flow-and-invariants.md#3-invariants-must-hold).

Never run inside the source tree: a run writes large outputs (histories, frames, products) into
the working directory. Copy the case directory to a working location and run there (file-flow
invariant #3).

## Make the executable reachable

```bash
ln -s <repo>/src/warmx .        # or put <repo>/src on PATH
```

## The command

Launch through the gated entry point `preflight.sh` (the rule and its two audiences:
[run SKILL.md](../SKILL.md#the-launch-rule-two-audiences)). It runs `spec_gate.sh` first, prints
the internal-tier keys the deck states (information) and `launch_check.py`'s verdict on `-np N`,
and only then `exec`s `mpirun -np N ./warmx`. An uneven split is a printed `WARNING` and the run
proceeds (an intentionally imbalanced `-np` is a legitimate local probe); a layout the solver
stops on is refused before MPI starts. From the run directory:

```bash
bash <repo>/skill/stages/run/scripts/preflight.sh -np N > run.log 2>&1              # warmx.inp
bash <repo>/skill/stages/run/scripts/preflight.sh -np N -- case.inp > run.log 2>&1  # words after -- go to warmx
```

Example: Packet2 (`Nz = 384`) on an 8-core machine runs `preflight.sh -np 8`. `preflight.sh`
calls the `mpirun` on `PATH` and stops with a message when there is none. It also stops, naming
both, when that `mpirun` belongs to another MPI than the `libmpi` that `ldd ./warmx` resolves
(another installation's tree, or a `--version` banner of another implementation, such as the
MPICH launcher a Python distribution carries in its `bin`): such a launcher starts each rank as
a run of one rank. A symbolic link or a wrapper to the linked installation's launcher passes, as
does a launcher tree whose `libmpi` links to or copies the linked library under any name, and a
program with no dynamic `libmpi` is not checked. The check is `mpi_check.sh` beside
`preflight.sh`, which the generated batch scripts run before an `mpirun` or `mpiexec` launch as
well ([launch-hpc.md](launch-hpc.md#generate-the-batch-script-do-not-hand-edit-templates)). On a
system with another launcher, adjust its `exec` line.

## Open MPI notes

When `N` exceeds the physical cores Open MPI refuses to start; `--oversubscribe` (passed through
`preflight.sh`) allows it at a loss of speed, so keep `N` at or below the core count for any
timing:

```bash
bash <repo>/skill/stages/run/scripts/preflight.sh --oversubscribe -np N > run.log 2>&1
```

## A long run in the background

```bash
nohup bash <repo>/skill/stages/run/scripts/preflight.sh -np N > run.log 2>&1 &
```

`nohup` keeps the run alive after logout. The gate runs first: if it blocks, the solver never
starts and the reason is in `run.log`. Note the printed PID.

## Confirming it started

`run.log` grows at once; `dims.out` and `params.out` are written early (check that `dims.out`
shows the split you intended, and that no key you set reads `DEFAULT` in `params.out`);
`history.out` appears at the first history record and gains one row per record. The solver
writes no `warmx.out`.

```bash
ls -l history.out dims.out run.log
tail -f history.out
```

Progress, completion and output checks: [check-run](../../check-run/SKILL.md).
