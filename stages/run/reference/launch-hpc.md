# Launch — batch scheduler (one job or a bounded chain)

Running warmx on a batch-scheduled cluster (Slurm, PBS/Torque, Moab on Torque, LSF). Size the
rank count first ([run SKILL.md](../SKILL.md#the-rank-count)) and bring `N` here. The manifest
fields, the in-job controller and its state machine are the chain contract,
[run-manifest.md](run-manifest.md); this page holds the batch wiring, the pre-submit
confirmation, reattach and the validation status. This site's queues, limits and MPI paths are
in the site profile ([`skill/warmx/reference/site-vega.md`](../../../warmx/reference/site-vega.md)).

Contents: [Why not `mpirun` on a login node](#why-not-mpirun-on-a-login-node) ·
[Allocation, ranks and walltime](#allocation-ranks-and-walltime) ·
[Generate the batch script](#generate-the-batch-script-do-not-hand-edit-templates) ·
[Scheduler dialects](#scheduler-dialects) · [Submit and detach](#submit-and-detach-do-not-wait) ·
[Reattach](#reattach) · [After the chain finishes](#after-the-chain-finishes) ·
[Validation status](#validation-status)

For short verification or debug iterations without a re-queue per iteration, use the worker
queue instead ([worker-queue.md](worker-queue.md)).

## Why not `mpirun` on a login node

On most clusters a login node refuses or terminates MPI launches. Package the run as a batch
script; the scheduler places it on compute nodes. Interactive `mpirun` ([launch-local.md](launch-local.md))
applies only to a workstation or an interactive compute allocation you already hold. Every
generated script runs `spec_gate.sh` before its launch and fails the job when the case
specification is missing, unconfirmed or not audit-clean.

## Allocation, ranks and walltime

| Quantity | Rule |
|---|---|
| `N` (ranks launched, `resources.ranks`) | `launch_check.py`'s verdict on the deck ([run SKILL.md](../SKILL.md#the-rank-count)): `gen_batch.sh` refuses a count the solver stops on and writes an uneven split as a `# WARNING:` line. |
| `nodes` × `ppn` (the allocation) | At least `N`; `ppn` at most the physical cores of a node. `N < nodes × ppn` is a posture (core-bound ranks on part of an exclusively allocated node), expressed by `resources.ranks` on `slurm`/`moab`/`pbs`. On `lsf` the `-n` directive is the allocation, so a smaller `ranks` shrinks the slot request and that posture is not expressible. Leave `resources.ranks` null to launch the whole allocation. |
| walltime | Per-step cost × steps plus margin, within the queue's maximum (`qstat -Qf <queue>` or the dialect's equivalent). Too short ends the job mid-run; too long waits longer in the queue. |

Before a long job, validate the count with a short real run, and confirm the decomposition after
the job starts by reading `dims.out`.

## Generate the batch script (do not hand-edit templates)

`gen_batch.sh` writes a ready-to-submit script **from the run manifest**, in the manifest's
dialect (`#SBATCH`, `#PBS`, `#BSUB`):

```bash
GB=skill/stages/run/scripts/gen_batch.sh
bash "$GB" <run_dir>/run.manifest.json single             # one gated job -> batch_single.sh
bash "$GB" <run_dir>/run.manifest.json seg     -o seg.sh  # one chain segment, reused for every K
bash "$GB" <run_dir>/run.manifest.json collect -o -       # the terminal collect job -> stdout
```

It reads `scheduler`, `resources` and the paths from the manifest, sources `sched.sh`, refuses
(exit 2, naming the key) a missing required key, and only writes the script. An emitted `single`
job (Slurm) reads:

```bash
#!/bin/bash
#SBATCH --job-name=warmx
#SBATCH --partition=PARTITION_NAME    # manifest.partition
#SBATCH --account=YOUR_PROJECT        # manifest.account (omitted if unset)
#SBATCH --nodes=4                     # resources.nodes            \ the allocation
#SBATCH --ntasks-per-node=32          # resources.ntasks_per_node  /
#SBATCH --time=24:00:00               # resources.per_segment_walltime
#SBATCH --output=warmx-%j.out
ulimit -s unlimited 2>/dev/null || true
echo "stack limit (ulimit -s, KiB): soft $(ulimit -s), hard $(ulimit -Hs)"
cd $SLURM_SUBMIT_DIR                   # run dir: warmx.inp, grid.dat, case-spec.json
bash <repo>/skill/stages/run/scripts/spec_gate.sh "$PWD" || exit 1
# Launch: 96 MPI ranks on the 4 x 32 allocation
#   <what the deck's decomposition rule says about that count>
srun -n 96 ./warmx > run.log 2>&1     # resources.ranks; absent -> bare `srun`
```

`ulimit -s unlimited` raises the soft stack limit only up to the job's hard limit; where the
scheduler sets a lower hard limit (the site profile states this site's), the line has no effect
and its `|| true` hides that. The next line writes both limits to the job's log; carry them into
the leg's record. Moab and PBS emit `#PBS` directives, `cd $PBS_O_WORKDIR` and
`mpirun -np <ranks> ./warmx` (`$PBS_NP`, the whole allocation, without `resources.ranks`); LSF
emits `#BSUB -n <ranks>` and `mpirun`.

Where the launch line's command is an `mpirun` or `mpiexec` (by name, or a path ending in one,
such as `$OMPI/bin/mpirun`), the `single` and `seg` scripts run
`bash <repo>/skill/stages/run/scripts/mpi_check.sh <that word> || exit 1` after the gate, with
the modules and the `prologue` in force: the check `preflight.sh` runs
([launch-local.md](launch-local.md#the-command)). A launcher of another MPI installation than the
`libmpi` that `ldd ./warmx` resolves, or with a `--version` banner of another implementation,
ends the job with status 1 and the message before the launch; such a launcher would start each
rank as a run of one rank, all writing the same files (#1120). The command is the first word past
leading `NAME=value` words and a leading `env` with its options and `NAME=value` words, and the
check runs behind the same words, so it resolves the command in the environment the launch does.
`srun`, other schedulers' launchers and a launcher held in a variable (`$MPIRUN`) are not checked.

Optional manifest keys complete a site launch, so a production script needs no hand editing:

| Key | Emitted as |
|---|---|
| `resources.ranks` | the launcher's rank count, or the `#BSUB -n` slot count on `lsf` |
| `resources.launcher` | the launcher, verbatim (default `srun` on Slurm, `mpirun` elsewhere); may reference a `prologue` variable, e.g. `$OMPI/bin/mpirun` |
| `resources.launch_flags` | flags between the rank count and `./warmx`, verbatim, e.g. `--map-by core --bind-to core` |
| `job_name` | the job name (`single` as is, `seg` + `_seg`, `collect` + `_collect`) |
| `modules` | one `module load` per entry |
| `prologue` | shell lines emitted verbatim after the modules and before `ulimit`: the site MPI environment block |

Launch rules:

- **Pin the ranks of a whole-node Open MPI run: `--map-by core --bind-to core`.** Unpinned ranks
  migrate between cores and make the step cost vary by tens of per cent; binding changes no
  arithmetic (issue #152). Pin only whole-node allocations: on a shared node the binding contends
  with co-resident jobs. The recipe is manifest-expressible: `resources.ranks` on an exclusive
  `nodes 1` allocation with `resources.launch_flags "--map-by core --bind-to core"`.
- **No `>` or other shell metacharacters in a `#PBS` line's inline comment**: `qsub`/`msub` parse
  the text after a directive as options and fail (`qsub: invalid option -- '>'`). Put notes on a
  separate `#` line (`gen_batch.sh` does).
- **Keep an `MPIRUN`-style variable path-only; flags go inline.** `MPIRUN="/path/mpirun --flags"`
  then `"$MPIRUN" ...` makes the flags part of the command name (`No such file`). Write
  `"$MPIRUN" -np N --map-by core ./warmx -i deck`.
- **Set the MPI path yourself on a module-managed cluster.** A spack `openmpi` module may not put
  `mpirun` on `PATH`, and a later `module load gcc` can remove it. Find the install the binary
  was built against (`ldd ./warmx | grep libmpi`) and put its prefix in `prologue`:
  `OMPI=<prefix>`, `export PATH=$OMPI/bin:$PATH`, `export LD_LIBRARY_PATH=$OMPI/lib:$LD_LIBRARY_PATH`,
  `command -v mpirun >/dev/null || { echo "ERROR: mpirun not on PATH"; exit 1; }`. The binary's
  RPATH resolves its own libraries.
- **Stripe the run directory on a parallel filesystem before the first submit** of a large 3-D
  run (`lfs setstripe -c -1 <run_dir>` on Lustre): each frame is one file written collectively by
  every rank, and MPI-IO inherits the stripe setting in force when the file is created
  (issue #297).
- **Checkpoints come from the deck's cadence, not from a signal.** WARM-X writes a frame every
  `n_skip_v` steps or every `t_skip_v` seconds of model time (the `check_inputs.f n_skip_v block` refuses a
  deck that sets both) and has no graceful-shutdown handler, so `--signal=B:USR1@<sec>` writes
  nothing. Size the cadence and the walltime together: a job ended at its walltime loses the work
  since its last frame.

The rank-count check inside `gen_batch.sh` is the deck's rule, not an identity between two
resource keys: `launch_check.py` reads the deck the manifest names and states the pencil grid the
run will produce. A fault of the checker itself leaves the note
`(rank count unchecked: launch_check.py failed)` and blocks nothing.

## Scheduler dialects

The helpers dispatch on the manifest's `scheduler` through `sched.sh` (its header has the full
table). Only command names and dependency and mail syntax change between dialects; the chain
logic is identical. Sites that submit with `msub` and query with `showq`/`checkjob` set
`scheduler=moab`.

| Concern | `slurm` | `moab` | `pbs` | `lsf` |
|---|---|---|---|---|
| Submit | `sbatch script` | `msub script` | `qsub script` | `bsub < script` |
| Queue status | `squeue` | `showq` | `qstat` | `bjobs` |
| Job detail | `sacct -j ID` | `checkjob ID` | `qstat -f ID` | `bhist ID` |
| Cancel (the user, never the helpers) | `scancel ID` | `canceljob ID` | `qdel ID` | `bkill ID` |
| Dependency | `--dependency=afterany:ID` | `-l depend=afterany:ID` | `-W depend=afterany:ID` | `-w 'ended(ID)'` |
| Mail | `--mail-type=END,FAIL` | `-m abe -M addr` | `-m abe -M addr` | `-u addr` |

On Moab and Torque a walltime-terminated job reads `Completed`/`Removed`, like a clean finish, and
no dialect's dependency type separates a walltime end from a failure, so the chain judges
completion from the manifest's `status`, never from the scheduler
([run-manifest.md §4](run-manifest.md#4-the-controller-and-the-state-machine)).

## Submit and detach (do not wait)

A multi-day run is a bounded chain of checkpoint-restart segments, each its own job, wired with
`afterany` edges and mail so the scheduler advances it with no session attached. The session
confirms the whole plan, submits, returns the job identifiers and exits.

| Helper (`skill/stages/run/scripts/`) | Role |
|---|---|
| `manifest.py` | Manifest I/O (`init`/`get`/`set`/`append`/`show`) and `inventory <run_dir>`, the read-only survey of frames, products and histories. |
| `gen_batch.sh` | The `single`/`seg`/`collect` scripts from the manifest. |
| `launch_check.py` | The launched rank count against the deck's decomposition (the one authority). |
| `mpi_check.sh` | The launcher against the MPI `./warmx` links, run in the job before an `mpirun`/`mpiexec` launch (and by `preflight.sh`). |
| `submit_chain.sh` | Submits the whole bounded chain and returns. |
| `chain_step.sh` | The in-job controller: `decide`/`post`/`collect`. |
| `sched.sh` | The sourced scheduler-dialect library. |
| `hpc_reattach.sh` | Stateless, read-only status from the manifest, the scheduler and the disk. |

### Pre-submit confirmation (allocation gate)

A chain charges the allocation the moment it queues and re-queues itself, so **before any
submit** confirm the whole plan with the user and get an explicit go-ahead on:

- **nodes / ntasks-per-node / ranks**: the allocation and the launched count
  (`resources.ranks`, which may be smaller), admissible for the deck's decomposition and checked
  by a short real run;
- **per-segment walltime**, within the queue's maximum, with margin over the checkpoint cadence;
- **account / partition**;
- **`max_segments`**, the hard cap on segments;
- **the cumulative-walltime cap**;
- **the stop-file path** (`touch` it to halt at the next segment boundary);
- **the whole dependency chain**: segment 1, segments 2 … `max_segments` each `afterany` the
  previous, and the collect job. The user approves the whole bounded chain, not job 1.

The go-ahead is the user's explicit yes in a separate turn, or a recorded owner delegation that
instructs the runs ([stage-gate.md, Scope](../../../warmx/reference/stage-gate.md#scope)), cited
in the `run` ledger entry `submit_chain.sh` reads (below); never the agent's own judgment, and an
imperative ("just run it") is not a delegation. Never expand a chain (a cap raised, segments
added) without confirming again.

### `submit_chain.sh`

It generates the `seg` and `collect` scripts, submits segment 1, pre-queues segments
2 … `max_segments` each `afterany` the previous and the collect job `afterany` the last,
records the job identifiers and edges in the manifest, and returns; it never tails, waits,
cancels or deletes.

```bash
SC=skill/stages/run/scripts/submit_chain.sh
bash "$SC" <run_dir>/run.manifest.json --dry-run          # print every command; no submit, no manifest write
bash "$SC" <run_dir>/run.manifest.json --i-am-approved    # submit, only after the confirmation above
```

It refuses to submit without a recorded approval: a user-approved `run` entry in
`<run_dir>/.stage_ledger.json` (`manifest.py stage_approved`) or the `--i-am-approved` flag,
which stands in for the user's go-ahead and is never hard-coded into a wrapper. Afterwards give
the user the manifest path, the job identifiers and the reattach command, and **do not wait**: no
`tail -f`, no blocking, no polling loop. The scheduler's mail and `afterany` edges and
`chain_step.sh` carry the chain; nothing else is wired to act on its events.

## Reattach

```bash
bash skill/stages/run/scripts/hpc_reattach.sh <run_dir>/run.manifest.json
```

From a cold session, it reads the manifest, queries the scheduler of the manifest's dialect and
the run directory, and prints the job states, the progress (the last `history.out` row), the
newest committed frame (by `decide`'s rule, with its sections and a payload-size verdict against
`#end`), segment `X/max`, the caps, the stop-file and what runs next; it names any uncommitted
payload and any archived pre-container family, which a terminated leg can leave behind. It is
read-only and discrete: one poll, no waiting, no cancel, no deletion. For a live view of a
running segment, use [check-run](../../check-run/SKILL.md).

## After the chain finishes

- The collect job sets `status` to `done` when the run state
  ([check-run](../../check-run/SKILL.md)) is `complete`, else `failed`; read it with
  `hpc_reattach.sh` or `manifest.py show`. `done` is not an integrity or physics verdict: judge
  the run with [check-run](../../check-run/SKILL.md).
- The collect job then runs `check_outputs.py` and builds the advisory browser report into
  `<run_dir>/report/` ([report](../../report/SKILL.md)); its one `report:` line states the
  report's state, and neither changes the manifest status.
- To continue beyond the planned chain, confirm and bound a new chain ([restart.md](restart.md)).

## Validation status

What a fresh clone can check: `chain_step.sh --selftest` (decide, post and collect round-trips on
mock run directories and manifests) and the emitted scripts of every dialect, both run by
`skill/stages/run/tests/`. On a live queue only the PBS/Torque dialect has been exercised end to
end: one shadow chain ran the generated segment script, `decide`/`post` and the
`qsub -W depend=afterany:` edges against a stub solver, through a real walltime termination and
a restart from the last complete checkpoint (issue #165). Not validated: Slurm and LSF directive
acceptance, the Moab `-l depend=` keyword (some Torque builds want the PBS form
`-W depend=afterany:ID`), a full chain of real WARM-X restarts on a cluster, and `hpc_reattach.sh`
and `sched.sh`, which have no test. **First real use on a cluster:** run one capped two-segment
chain (`max_segments 2`, a short walltime, a short leg) and confirm that the scheduler accepts
both scripts, that the dependency holds segment 2 until segment 1 ends, that segment 2's `decide`
restarts from the newest committed frame (its log and `next_restart` in the manifest), that
`hpc_reattach.sh` reports the scheduler's states, and that `collect` sets `done`; only then queue
a long chain.
