# Run manifest — the chain contract (`run.manifest.json`)

`run.manifest.json` is the one durable record of a detached, wallclock-chained run: written once
at submit time into the run directory, then updated in place by the jobs as they execute, so a
session with no prior context reconstructs what was requested, what has happened and what runs
next from this file alone. This page is the one statement of the chain contract. The scripts
under `skill/stages/run/scripts/` implement it — `manifest.py` (I/O and the skeleton),
`gen_batch.sh` (the batch scripts), `submit_chain.sh` (submission), `chain_step.sh` (the in-job
controller), `sched.sh` (the scheduler dialects) and `hpc_reattach.sh` (read-only status) — and a
change to one of them changes this page in the same commit. Batch wiring, the pre-submit
confirmation and the validation status are in [launch-hpc.md](launch-hpc.md); restart semantics
in [restart.md](restart.md).

## Contents

1. [Lifecycle](#1-lifecycle)
2. [Fields](#2-fields): [identity](#21-identity-and-environment), [inputs](#22-inputs),
   [outputs](#23-outputs), [resources](#24-resources), [chain caps](#25-chain--the-caps),
   [managed legs](#26-chain--managed-legs-optional), [latest_checkpoint](#27-latest_checkpoint),
   [next_restart](#28-next_restart), [jobs](#29-jobs-and-dependency_edges),
   [status and provenance](#210-status-stage-provenance-report), [status values](#211-status-values)
3. [The segment wrapper and its gate](#3-the-segment-wrapper-and-its-gate)
4. [The controller and the state machine](#4-the-controller-and-the-state-machine)
5. [Frame discovery](#5-frame-discovery)
6. [Managed legs: sizing, rate, flip](#6-managed-legs-sizing-rate-flip)
7. [Model-time horizon and off-cadence terminal writes](#7-model-time-horizon-and-off-cadence-terminal-writes)
8. [Guardrails](#8-guardrails)
9. [The `manifest.py` helper](#9-the-manifestpy-helper)
10. [Example](#10-example)

---

## 1. Lifecycle

- **Where:** `<run_dir>/run.manifest.json`, on a filesystem the compute nodes see (the directory
  that holds `warmx.inp`, `grid.dat` and the frames). `run_dir` stores the absolute path; every
  helper resolves other paths against it.
- **When written:** at submit time, by the launching session (`manifest.py init`), after the
  user has confirmed the parameters and the whole chain and before the first submit. Nothing is
  queued until the manifest exists.
- **Who updates it:** `chain_step.sh` inside the jobs (`decide` before each segment, `post`
  after it, `collect` at the end). No human and no agent edits it while the chain runs.
- **Who only reads it:** `hpc_reattach.sh`.
- It is **append-or-update only** during a run: jobs never rewrite it from scratch, and the
  launching session need not stay alive for the chain to progress.

Field-access roles in the tables: **run** = the launching session (`manifest.py init/set`);
**decide / post / collect** = the `chain_step.sh` subcommands; **reattach** = `hpc_reattach.sh`.
The key names are those of `SKELETON` in `manifest.py`.

## 2. Fields

### 2.1 Identity and environment

| Field | Type | Meaning | Written by | Read by |
|---|---|---|---|---|
| `schema_version` | int | Manifest format version (`1`); bumped only on a breaking change. | run | consumers |
| `scheduler` | `slurm`\|`moab`\|`pbs`\|`lsf` | Selects the dialect every helper issues (via `sched.sh`): `moab` = `msub`/`showq`/`checkjob` (Moab on Torque), `pbs` = `qsub`/`qstat` (Torque, PBS Pro). | run | all |
| `account` | string\|null | Allocation charged (Slurm `--account`, PBS `-A`, LSF `-P`). | run | gen_batch |
| `partition` | string\|null | Queue the segments are submitted to. | run | gen_batch |
| `run_dir` | path\|null | Absolute path of the run directory. | run | decide, post, collect, reattach |
| `job_name` | string\|null | Directive job name: `single` uses it as is, `seg` appends `_seg`, `collect` appends `_collect`; `null` = `warmx` / `warmx_seg` / `warmx_collect`. | run | gen_batch |
| `modules` | list\|string\|absent | Site modules; one `module load` per entry, ahead of `prologue`. Absent from the skeleton. | run | gen_batch |
| `prologue` | list\|string\|null | Shell lines emitted verbatim after the module block and before `ulimit`: the site MPI environment block (the MPI and compiler-runtime prefixes, `PATH`/`LD_LIBRARY_PATH`). A `resources.launcher` may reference a variable it sets. | run | gen_batch |

### 2.2 `inputs`

Paths relative to `run_dir`.

| Field | Type | Meaning | Written by | Read by |
|---|---|---|---|---|
| `inputs.warmx_inp` | path | Solver deck (default `warmx.inp`); `decide` writes the restart keys (and, on a managed chain, `n_steps`) into it for every segment it edits. | run | decide |
| `inputs.grid_inp` | path | Mesh definition (default `grid.inp`). | run | run (pre-flight) |
| `inputs.grid_dat` | path | The grid stage's output (default `grid.dat`); must exist before any segment runs. | run | run (pre-flight) |

### 2.3 `outputs`

| Field | Type | Meaning | Written by | Read by |
|---|---|---|---|---|
| `outputs.history` | path | The step-indexed history table (default `history.out`); its last data row is the progress line on reattach, its first token the step. | run | reattach |
| `outputs.stdout` | path | The leg's captured stdout (default `run.log`): the first run log the run state reads ([check-run](../../check-run/SKILL.md)). | run, seg wrapper | collect, triage, report |
| `outputs.cpu_time` | path | Default `cpu_time.out`, written at run end by the slab and the zone engine after their `Run time  =` line; the patch engine (`i_amr 1`) writes none. An output of a completed run, never evidence of completion. | run | reattach |

The glob fields (`headers_glob`, `dumps_glob`, `planes_glob`) are **descriptive metadata, never
the live discovery**: `decide`, `post` and `hpc_reattach.sh` glob the run directory themselves.
They describe the three output families, which are the same on every deck class:

- **Checkpoint frames** — one `header.<ext>` + `vel.<ext>` pair per frame, zoned and AMR
  included. The header's `#ckpt` row states the engine (1 = zones, 2 = patches), its `#sec` rows
  the sections (`u`, `ion`, `iondiag`, `ema`, and the patch engine's `visc` and `bak`),
  its `#end` row the payload byte count. A per-zone `vel_<z>` / `header_<z>` glob or an ion,
  sponge, `topen` or AMR sidecar family describes a run this program cannot have written.
- **VTK products** — one `.vtu` mosaic per product per frame (`slc_<tag>_n<step>.vtu`,
  `sub<NN>_n<step>.vtu` per box request with `<NN>` = 01..08, `slc_vol_n<step>.vtu`), each with a
  `<tag>.vtu.series` ledger and the `<tag>.pvd` rebuilt from it; there are no `.vtr`/`.vts`/`.vtm`
  products.
- **Histories** — `history.out` (named columns, addressed by its header row) and the streams that
  are not one scalar per row (`ipot_cap.out`, `ipot_resid.out`, `iono_wprof.out`,
  `amr_track.out`, `time_ser<n>.out`, the `i_e_stats` files). All open through one
  restart-healing path: a fresh run replaces, a restart leg prunes the rows beyond the restored
  step and appends, an empty file receives a header row, and `history.out` starts a new segment
  when its column set changes. A run directory or manifest naming `tstep.out`, `umax.out`,
  `Tmax.out`, `Ri.out`, `iono.out`, `times.out` or another retired per-quantity stream
  describes an older program (the full list:
  [file-flow §2](../../../warmx/reference/file-flow-and-invariants.md#2-key-files);
  `manifest.py inventory` reports any it finds as stale debris).

### 2.4 `resources`

The allocation and the launch are two decisions: `nodes` × `ntasks_per_node` size what the
scheduler grants; `ranks` is the count handed to the launcher and may be smaller (a whole node
allocated exclusively with core-bound ranks on half its cores is a posture, not an error).
`gen_batch.sh` honours `ranks` as the launcher's count on `slurm`/`moab`/`pbs` and as the
`#BSUB -n` slot count on `lsf`, where it therefore also sizes the allocation, so the
exclusive-node posture is not expressible there (the emitted launch comment says so). It
refuses `ranks` that is not a positive integer, exceeds `nodes × ntasks_per_node`, or is a count
the solver stops on (`launch_check.py`); an uneven split becomes a `# WARNING:` comment in the
script, and a fault of the checker itself is noted and blocks nothing.

| Field | Type | Meaning | Written by | Read by |
|---|---|---|---|---|
| `resources.nodes` | int\|null | Compute nodes per segment job (the allocation). | run | gen_batch |
| `resources.ntasks_per_node` | int\|null | Ranks per node the allocation requests. | run | gen_batch |
| `resources.ranks` | int\|null | Ranks launched (`srun -n`, `mpirun -np`, the LSF `-n` slot count); `null` = the whole allocation (bare `srun`, `mpirun -np $PBS_NP`). Judged against the deck's decomposition by `launch_check.py`, the one authority (the rule: [run SKILL.md](../SKILL.md#the-rank-count)). | run | gen_batch |
| `resources.launcher` | string\|null | Launcher, verbatim; may reference a `prologue` variable (e.g. `$OMPI/bin/mpirun`). `null` = `srun` on Slurm, `mpirun` elsewhere. An `mpirun` or `mpiexec` command (by name or path, past leading `NAME=value` and `env` words; not one held in a variable) is checked against the MPI `./warmx` links by `mpi_check.sh` in the job, before the launch ([launch-hpc.md](launch-hpc.md#generate-the-batch-script-do-not-hand-edit-templates)). | run | gen_batch |
| `resources.launch_flags` | string\|null | Flags emitted verbatim between the rank count and `./warmx` (e.g. `--map-by core --bind-to core`). | run | gen_batch |
| `resources.per_segment_walltime` | `HH:MM:SS` | Walltime of one segment: the `--time` directive and the per-segment increment of the cumulative cap. | run | gen_batch, decide, post |

### 2.5 `chain` — the caps

| Field | Type | Meaning | Written by | Read by |
|---|---|---|---|---|
| `chain.segment_index` | int | The active segment (1-based). | decide | reattach |
| `chain.max_segments` | int | **Hard cap** on segments; `decide` HALTs when `seg > max_segments`. | run | decide, reattach |
| `chain.cumulative_walltime_cap` | `HH:MM:SS`\|null | **Hard cap** on total walltime; `decide` HALTs when the projected use reaches it. `null` = rely on `max_segments`. | run | decide, reattach |
| `chain.cumulative_walltime_used` | `HH:MM:SS` | Advanced by `post` as `seg × per_segment_walltime`, starting `00:00:00`. Nominal: it charges a whole segment walltime per finished segment, so on a managed chain (legs exit early at their targets) it overstates the use, and the cap test is conservative; the measured wall per leg is `segment_history[].wall_s`. | post | reattach |
| `chain.stop_file` | path\|null | **Stop switch**: when this file exists, `decide` HALTs before the next segment. `touch` it to stop a chain cleanly without cancelling a job. | run | decide, reattach |
| `chain.n_steps_total` | int\|null | Total steps of a **step-target** run: the fallback leg target when `chain.milestones` is unset, and the completion test of `post`. On a deck that ends on model time leave it `null`: `t_finish` is the authority there ([§7](#7-model-time-horizon-and-off-cadence-terminal-writes)), and a wrong total stops the chain early or never. | run | decide, post, reattach |
| `chain.n_steps_per_segment` | int\|null | Informational; read by no tool. Leave it `null` on a managed chain, whose leg length is derived per segment. | run | — |

### 2.6 `chain` — managed legs (optional)

Every key is optional; with none present, `decide` and `post` behave as in [§4](#4-the-controller-and-the-state-machine)
alone (`chain_step.sh --selftest` case 25 holds that an unconfigured manifest gains no managed,
horizon or extension field). Their use is in [§6](#6-managed-legs-sizing-rate-flip).

| Field | Type | Meaning | Written by | Read by |
|---|---|---|---|---|
| `chain.milestones` | string\|list | Steps a leg must land on exactly, e.g. `"10800,43200"` (a spin-up point, the run target); `decide` targets the smallest one above the restart point. | run | decide |
| `chain.rate.seed.<mode>` | float | Seed s/step per mode, `<mode>` = the deck's current `i_ionosphere` (`0` neutral, `1` one-way, `2` two-way), from a soak of the same class. A manifest written before the `i_ionosphere` renumbering keys its seeds `1` = two-way, `2` = one-way: re-key it before reuse (issue #199). | run | decide |
| `chain.rate.measured.<mode>` | float | The last leg's own wall/steps for that mode. | post | decide |
| `chain.rate_margin` | float | Safety factor on the rate (default `1.15`). | run | decide |
| `chain.leg_reserve_seconds` | int | Seconds deducted from the segment walltime for start-up, the restart read, the final dump and queue slop (default `3600`). | run | decide |
| `chain.min_steps_per_segment` | int | Refusal floor: a derived leg below it HALTs. | run | decide |
| `chain.flip.{at_nt,deck_key,from,to}` | int/string | One mid-chain deck change, applied when the **restart point** reaches `at_nt` and the deck still holds `from`; a deck value that is neither `from` nor `to` HALTs. | run | decide |
| `chain.flip.{spec_path,spec_key}` | string | Also apply the change to that `case-spec.json` entry, rewriting only `value` and `sanity` so its `provenance` survives `spec_check.py`. The flip runs before the segment's spec gate, so the gate checks the pair that runs. | run | decide |
| `chain.binary` | string | Launch binary to assert against, relative to `run_dir` or absolute (default `warmx`). | run | decide |
| `chain.binary_requires` | string\|list | Tokens the binary must contain: a snapshot that does not hold a recipe key stops on the deck at its launch, so this refuses the leg before it is submitted. | run | decide |
| `chain.binary_md5` | string | Pinned md5 of the binary; a mismatch HALTs. | run | decide |
| `chain.leg_target` / `chain.leg_rate_used` / `chain.leg_mode` | int/float/int | What `decide` derived for the current leg; their presence arms `post`'s managed-leg branches. | decide | post, reattach |
| `chain.finish_reason` / `chain.finish_time` | string/float | Written when the deck's model-time horizon ended the run (`t_finish`, the checkpoint's model time). | decide, post | reattach |
| `chain.skipped_steps` | string | Comma-joined steps that discovery disqualified as incomplete ([§5](#5-frame-discovery)), accumulated across segments: a staging signal, not a failure. | decide | reattach |

### 2.7 `latest_checkpoint`

The newest complete frame on disk, the restart source of the next segment.

| Field | Type | Meaning | Written by | Read by |
|---|---|---|---|---|
| `latest_checkpoint.dump_step` | int | Step of the newest complete frame (0 = none yet). On the suffixed extension family the extension is a floor of `nt`, so the step is read from the header's exact `nt` row. | decide, post | reattach |
| `latest_checkpoint.dump_ext` | string\|absent | The extension when it carries an `nt_scale` suffix (e.g. `00012k`); written on the suffixed family only. The extension, not the step, keys the two file names. | post | reattach |
| `latest_checkpoint.header` / `.vel` | filename | The frame's `header.<ext>` and `vel.<ext>`: one name each, on every deck class. | post | reattach |
| `latest_checkpoint.sections` | string\|absent | The frame's `#sec` names, comma-joined in header order (e.g. `u,ion,ema`); descriptive, written only when the header declares `#sec` rows. | post | — |
| `latest_checkpoint.payload_bytes` | int\|absent | The `#end` payload byte count discovery checks `vel.<ext>` against; unset when the header declares no `#end`. | post | — |

The ion state (with the companion reference where the leg advances it), the `tau_open` mean and the
patch forest are sections of the frame, not files beside it, so nothing else is recorded or staged
beside the pair. `iondiag` is a
pure diagnostic the solver never reads back: never gate a restart on it.

### 2.8 `next_restart`

What `decide` writes into the deck for the next segment.

| Field | Type | Meaning | Written by | Read by |
|---|---|---|---|---|
| `next_restart.i_restart` | int | `0` = fresh start (segment 1); `1` = restart from a frame. | decide | reattach |
| `next_restart.nt_restart` | int | The frame's step, always the plain integer. | decide | reattach |
| `next_restart.nt_restart_token` | string\|absent | The deck token `decide` wrote when the frame carries an `nt_scale` suffix (e.g. `12k` for `vel.00012k`); the reader takes the magnitude from the token, so `nt_restart 12000` would name no file. Written on the suffixed family only. | decide | reattach |

### 2.9 `jobs` and `dependency_edges`

| Field | Type | Meaning | Written by | Read by |
|---|---|---|---|---|
| `jobs.current` | string | Job of the running segment (`decide`, from `$SLURM_JOB_ID` / `$PBS_JOBID` / `$LSB_JOBID`). | decide | reattach |
| `jobs.collect` | string | Job of the terminal collect job, pre-queued at submit. | run | reattach |
| `jobs.segments` | string[] | The pre-queued segment jobs in order. | run | reattach |
| `dependency_edges` | `[from, to, type]`[] | The whole bounded chain approved at submit, the terminal collect edge included (e.g. `["1001","1002","afterany"]`). | run | reattach |

### 2.10 Status, stage, provenance, report

| Field | Type | Meaning | Written by | Read by |
|---|---|---|---|---|
| `current_stage` | string | Phase label: `submitted` → `running` → `chaining`/`segment_complete` → `validating` → `done`, or `halted`/`failed`. | run, decide, post, collect | reattach |
| `status` | enum | The state-machine value ([§2.11](#211-status-values)). | run, decide, post, collect | decide, reattach |
| `submit_time` | ISO-8601\|null | When the chain was submitted. | run | reattach |
| `segment_history` | object[] | Append-only, one entry per finished segment: `{index, dump_step, rc}`, plus `solver_rc`, `wall_s`, `steps` and `s_per_step` on a managed leg. | post | reattach |
| `report` | object\|absent | The advisory browser report the collect job builds after its `check_outputs.py` line: `{enabled, python, args}`. `enabled` defaults to true (`false`, `0`, `no`, `off` disable it); `python` is an absolute interpreter tried first, then `$WARMX_REPORT_PYTHON`, then the site default `gen_batch.sh` carries (site profile); each must import numpy and jinja2, else the job prints `report: skipped`. `args` are extra `warmx_report.py build` words. With the report the collect walltime is `01:00:00` (else `00:30:00`); the build runs under `timeout 2700 ... --deadline 2400 \|\| true`, writes only `<run_dir>/report/` and never changes `status`. | run | gen_batch (collect) |

### 2.11 Status values

| Value | Set by | Meaning |
|---|---|---|
| `pending` | run (`init`) | Written, not started. |
| `running` | decide | A segment is executing. |
| `timeout` | post (rc 124) | The segment ended with a valid frame and the run unfinished, so the next segment may PROCEED: it hit its walltime, or (managed legs) finished its leg cleanly short of `chain.n_steps_total` or of the deck's `t_finish`. |
| `completed` | post (rc 0); decide | A segment finished the full run; also set by `decide` when the restart point already reached `t_finish` ([§7](#7-model-time-horizon-and-off-cadence-terminal-writes)). Hands off to `collect`. |
| `done` | collect | The run state is `complete`. Terminal. **Not** an output-integrity verdict: judge the run with [check-run](../../check-run/SKILL.md). |
| `failed` | post, decide, collect | A segment failed (rc not 0 or 124), `collect` read any run state but `complete`, or a guard tripped on a failed predecessor. Terminal; never advanced. |
| `halted` | decide | A guard stopped the chain cleanly (stop-file, cap reached, predecessor already completed). Terminal. |

## 3. The segment wrapper and its gate

`gen_batch.sh seg` emits one script reused for every segment K:

```bash
cd $SLURM_SUBMIT_DIR
chain_step.sh decide <manifest> K PREV || exit 0                   # guard + leg policy
<spec_gate.sh, with --chain-managed where the table below says>     # the launch gate
t0=$SECONDS; srun ./warmx > run.seg$K.log 2>&1; rc=$?               # the solver, its own log
chain_step.sh post <manifest> K $rc $((SECONDS-t0)) $steps          # record + classify
exit $rc
```

Each leg writes its solver output to `run.seg<K>.log` and records it as `outputs.stdout` before the
launch, so the run state reads the leg that ran; a later segment that HALTs launches nothing and
leaves the record in place.

`$steps` comes from the last data row of `history.out`, counted only when its step lies beyond
this leg's restart point (the restart prune keeps earlier rows). The two trailing `post`
arguments are ignored unless managed legs are armed. The wrapper decides **at run time** whether
the gate runs with `--chain-managed`, which turns a deck-vs-spec mismatch on `i_restart`,
`nt_restart` and `n_steps` (the keys the controller owns) into a could-not-check line; every
other key and every other gate condition stay strict:

| Segment | Manifest | Gate |
|---|---|---|
| `K > 1` | any | `--chain-managed` (`decide` wrote the restart keys from the frame on disk) |
| `K = 1` | carries `chain.milestones`, `chain.n_steps_total`, `chain.rate.seed.*` or `chain.leg_mode` | `--chain-managed` (`decide` derives this leg's `n_steps`) |
| `K = 1` | none of those | **strict**: `decide` edited nothing |

The strict first segment is load-bearing: a run directory seeded with a deck copied from a
finished campaign can carry `i_restart 1` / `nt_restart <step>` while the confirmed spec records
the run's origin as `0`/`0`, and the gate is the last check before the job charges the
allocation. `gen_batch.sh single` and `preflight.sh` are always strict. On a deck that ends on
`t_finish` with a `t_skip_v` cadence, state in the launch PLAN that no leg boundary can be
snapped to the cadence ([§7](#7-model-time-horizon-and-off-cadence-terminal-writes)).

## 4. The controller and the state machine

- **`decide <manifest> K [PREV]`** — the guard, the segment's first action. It HALTs (exit 3,
  no MPI, the wrapper then exits 0) on the stop-file, a cap reached, a predecessor
  `COMPLETED`/`FAILED`/`CANCELLED`, `status=failed`, a frame refused by [§5](#5-frame-discovery),
  the horizon already reached ([§7](#7-model-time-horizon-and-off-cadence-terminal-writes)) or a
  managed-leg refusal; otherwise it PROCEEDs (exit 0): for K > 1 it selects the newest complete
  frame, writes `i_restart 1` and the `nt_restart` token through `deck_edit.sh`, and updates
  `latest_checkpoint`, `next_restart`, `chain.segment_index` and `jobs.current`; with managed
  legs armed it then applies the flip, sizes the leg and asserts the binary ([§6](#6-managed-legs-sizing-rate-flip)).
- **`post <manifest> K rc [wall steps]`** — records `latest_checkpoint`, advances
  `chain.cumulative_walltime_used`, appends to `segment_history` and sets `status` from the
  solver's exit code: `0 → completed`, `124 → timeout`, anything else `→ failed`. With managed
  legs armed it first records the leg's rate, warns when the reached step fell short of
  `chain.leg_target` (the signature of a walltime termination or a node failure), and classifies
  a clean leg of an unfinished run as `timeout` (chaining): unfinished against `t_finish` when the
  deck has one, else against `chain.n_steps_total`; a clean leg that left no frame is chaining
  too, so the next `decide` refuses on the missing source instead of reporting a completion.
- **`collect <manifest>`** — acts only when `status == completed`; reads the run state with
  `skill/stages/check-run/scripts/run_state.py state <run_dir> --manifest <manifest>` (the one
  rule, including which log it reads: [check-run](../../check-run/SKILL.md)), prints it, and sets
  `done` when it is `complete`, else `failed` (exit 3). When no state is read (the library absent
  or an IO error) it leaves `status` at `completed`, with `current_stage` `validating`, and exits
  2, so it can be run again. The generated collect job then runs `check_outputs.py` and the report
  as advisory lines that never change `status`.
- `MOCK_VALIDATE_FAIL=1` in the environment forces `post` and `collect` to fail (a test hook of
  the self-test).

```
SUBMITTED ─submit→ QUEUED ─scheduler→ RUNNING
  RUNNING ─segment ends─┬─ rc=0   → COMPLETED → collect → done | failed   (terminal)
                        ├─ rc=124 → TIMEOUT   → next decide PROCEEDs*     (restart from the newest frame)
                        └─ other  → FAILED    → next decide HALTs         (terminal)
  * only if seg <= max_segments, cumulative < cap, no stop-file, predecessor not FAILED
    and status != failed -- otherwise HALT.
```

**Why `afterany` plus an in-job guard, not a declarative DAG.** No scheduler dependency type
separates a clean walltime termination from a failure (Slurm reports both `notok`), and Moab on
Torque reports a walltime-terminated job as `Completed`/`Removed`, like a clean finish. So every
segment K > 1 is queued `afterany:PREV`, its first action is `decide`, and completion is judged
from this manifest's `status` (set by `post` from the solver's exit code), never from the
scheduler state; the scheduler is queried only for display and to catch a predecessor cancelled
outside the solver (a cancel or a node failure) that never ran `post`.

**Checkpoint cadence, not signals.** The resume point is the newest cadence frame written before
the segment ended: WARM-X has no graceful-checkpoint signal handler, so `--signal=B:USR1` (or a
`SIGTERM` trap) writes nothing. Size `n_skip_v` (or `t_skip_v`) and the walltime together, or use
managed legs so a leg never reaches the wall; if a segment ends with no new frame, `decide` halts
rather than restart from nothing.

## 5. Frame discovery

The container writes the payload `vel.<ext>` first and `header.<ext>` only after the payload is
closed and every rank's MPI-IO return code is clean, through a temporary name and a rename; the
writer also deletes any stale header at the extension before it opens the payload. So:

- **Discovery walks `header.<ext>`, newest first**, on both extension families (`header.NNNNNN`
  and `header.NNNNNc/k/m`). A frame whose header exists is complete by construction, its ion,
  companion and forest content included.
- **A `vel.<ext>` with no header** is an interrupted write, never a candidate: `decide` names it,
  so the operator sees why the newest file on disk is not the restart point.
- **The only size check is the header's own `#end` row**: a `vel.<ext>` whose size differs from
  the declared payload disqualifies its step (recorded in `chain.skipped_steps`) and discovery
  walks back to an older complete frame instead of halting. A header with no `#end` row is
  accepted with a note. A matching size does not prove every byte landed (MPI-IO can extend a
  file to its top offset first); it rules out the common truncation class. Do not reintroduce
  consumer-side byte-count formulas: the frame states its own total and the per-record offsets
  live in its `#rec` rows.
- **A header that does not parse** disqualifies its step; the solver applies the same rule
  (version, dimension and engine mismatches are fatal when it reads the header).
- The controller reads only the trailing columns of `#end`, the name column of `#sec` and the
  version and engine columns of `#ckpt`, so a widened row does not affect it (the row grammar:
  [file-flow §2.1](../../../warmx/reference/file-flow-and-invariants.md#21-the-checkpoint-container-headerext--velext)).
- **Guards on the selected frame:** HALT when `i_ionosphere >= 1` and the frame declares no `ion`
  section (the solver would cold-start the ion state with only a warning); WARN when the `ema`
  continuation section is absent; NOTE when the frame is a carve (a zone-engine frame
  under an `i_amr 1` deck, [restart.md](restart.md#amr-restart-native-and-carve)); HALT (status
  failed) on a later segment when the frame's filter form differs from the launch binary's (the
  header row `filt_form`, absent on a frame of a program before issue #903, against the label text
  `filt_form` in `chain.binary`; inert where the binary is not on disk): a chain does not straddle
  the programs before and after issue #903. Archived pre-container sets are refused rather than
  half-read.
- **Extensions:** the step is decoded from the extension and, on the suffixed family, read from
  the header's exact `nt` row; the token written back is the reader's own grammar
  (`nt_restart 200`, `nt_restart 12k`). A deck whose `nt_scale` is not 1, 100, 1000 or 1000000 is
  refused (its frames cannot be named by any token), and a run directory carrying two extension
  families is refused as ambiguous.

## 6. Managed legs: sizing, rate, flip

A segment that rides into the walltime termination discards every step since its last cadence
frame and never runs `post`, leaving the manifest stale; a recipe change keyed to the segment
index advances the physics even when the previous segment fell short. Managed legs move both into
the controller, so a regenerated segment script cannot lose them.

`decide` applies, in order:

1. **Flip** (`chain.flip`), so the mode is current. A recipe change belongs here, keyed to the
   reached step, never to the segment index.
2. **Size**: milestone → budget = walltime − `leg_reserve_seconds` → cap = budget / rate → the
   fewest equal legs that fit, then snapped down to a whole number of `n_skip_v` intervals when
   the cadence divides the remaining distance and one whole interval fits under the cap, so the
   leg ends on a cadence frame rather than the off-cadence end-of-run write. With no step target
   but a `t_finish` in the deck, the leg is the walltime cap, snapped whenever one whole interval
   fits under it. The result is written into the deck as `n_steps`, which on a restart leg means
   additional steps.
3. **Binary assertion** (`chain.binary`, `binary_requires`, `binary_md5`).

The rate is conservative only: `decide` uses `max(measured, seed) × rate_margin`, so a fast leg
never shrinks the safety factor and a slow leg shortens the next one. `post` records the last
leg's wall/steps, except for a leg that ended at the horizon or advanced fewer than 10 steps:
both price a whole job's start-up, restart read and final dump over a few steps, so they are
refused as samples (their wall and steps still enter `segment_history`).

Planning rules:

- **Price the segment before you size it.** A leg length is a physics choice (a spin-up point,
  the run target); the walltime that pays for it is `steps × s/step` from a soak of the same
  class. A milestone priced at a rate faster than the class runs is terminated at the wall on
  every segment, losing the work since its last frame, with `post` never running.
- **The segment walltime is a budget.** Read the queue's maximum first
  (`qstat -Qf <queue> | grep resources_max.walltime`, or the dialect's equivalent); fewer, longer
  legs have fewer restart seams but a larger exposure to a node failure, which the cadence bounds
  (`n_skip_v × s/step` is the work at risk).

## 7. Model-time horizon and off-cadence terminal writes

**Horizon.** A deck may end on model time (`t_finish`) instead of a step count. The solver tests
the horizon at the end of each step and once before the step loop (the `l_hzn` guard in
`warmx.f`, mirrored in `amr_driver.f`), so a leg restarted at or past `t_finish` takes no
step, writes no frame, prints one root `NOTE` naming both times and exits cleanly, leaving the
frame it restarted from untouched; such a leg still spends a whole job's allocation. No battery
row restarts a forest leg at its horizon, so the forest's copy of the guard is uncertified.
Both classifications therefore read the checkpoint's own model time (the header's `time` row)
against the deck's `t_finish`, parsed with the solver's grammar (`t_finish 172.8k` = 172800):

- `decide` HALTs with `status=completed` when the restart point is already at the horizon,
  recording `chain.finish_reason=t_finish` and `chain.finish_time`. This is the load-bearing arm:
  it stops the pre-queued segments even when the previous `post` never ran.
- `post` records a horizon-reaching leg as completed and a clean leg short of it as chaining,
  without `chain.n_steps_total`. A deck carrying both a step total and a horizon completes on
  whichever is reached first, as the solver does.
- Both are inert on a deck without `t_finish` and whenever the header's `time` row cannot be
  read: the controller never classifies on a guess.

**Off-cadence terminal write.** The solver's volume-dump test is `mod(nt-nt_start,n_skip_v)==0`
(`warmx.f`), counted from this leg's restart point, so a leg's last step writes a cadence
frame only when its `n_steps` is a whole multiple of `n_skip_v`. `decide` prints one note per leg
when it is not, in three classes:

- a **time-cadence** deck (`t_skip_v`, which the `check_inputs.f n_skip_v block` refuses to combine with
  `n_skip_v`): no step snap is possible against an adaptive dt, so the terminal frame is the
  off-cadence `i_write_vel_end` dump unless the final step crosses a `t_skip_v` multiple;
- a deck that sets **neither** cadence key (both default to 1e9): the leg's only frame is the
  terminal one;
- a **step-cadence** leg the snap could not place (the remaining distance is off cadence, or one
  interval does not fit under the walltime cap).

An off-cadence seam leaves the byte-comparable restart class only when `i_pcg_warm >= 1`,
`i_ipot_extrap 1` or `i_ipot_precon 2` is armed, and `decide` WARNs for each (`i_ipot_precon`
defaults to 1, so only the value 2 is in this class); `i_write_vel_end 0` on an unsnapped leg
raises its own WARN, because the leg's tail work is then discarded at every seam. A restart leg
already at or past `t_finish` writes no terminal dump at all, so the epilogue cannot rewrite the
frame it restarted from; the zero-step probe (`n_steps 0`) still writes its round-trip dump.

## 8. Guardrails

- The whole bounded chain — nodes, ranks, per-segment walltime, account/partition,
  `max_segments`, the cumulative cap, the stop-file and every dependency edge — is approved by
  the user once, before any submit ([launch-hpc.md](launch-hpc.md#pre-submit-confirmation-allocation-gate));
  expanding it (a cap raised, segments added) needs a new confirmation.
- `decide` bounds the chain three independent ways at the top of every segment
  (`max_segments`, the cumulative cap, the stop-file), and a failed segment or collect halts the
  chain; it never advances past a failure.
- **Never wire a per-turn user-approval stop into `chain_step.sh decide`**: it runs with no human
  present, and a blocking prompt would deadlock the detached chain.
- The helpers never cancel a job, delete scratch or purge frames, never type credentials and
  never edit shell profiles; those actions belong to a session with the user present.

## 9. The `manifest.py` helper

Standard-library Python. **Dotted keys** index nested dicts and lists (`chain.segment_index`,
`jobs.segments.0`); values are coerced (`int`, `float`, `true`, `false`, `null`), otherwise kept
as strings.

| Subcommand | Form | Effect |
|---|---|---|
| `init` | `manifest.py init <manifest> [key=value ...]` | Write the skeleton with overrides; prints the path. |
| `get` | `manifest.py get <manifest> <key>` | Print one field (blank line if unset). |
| `set` | `manifest.py set <manifest> <key> <value>` | Update one field in place. |
| `append` | `manifest.py append <manifest> <key> <json>` | Append to a list field (created if absent). |
| `show` | `manifest.py show <manifest>` | Pretty-print the manifest. |
| `inventory` | `manifest.py inventory <run_dir> [--json]` | Read-only survey of a run directory: every frame (step, engine, block count, per-section field count and k window, payload size against `#end`), uncommitted payloads, the `.vtu` products with their ledgers, the history streams with their row counts. |

The same script keeps the per-stage approval ledger `<run_dir>/.stage_ledger.json`
(`stage_record`, `stage_approved`, `require_prior_approved`; the protocol is
[stage-gate.md](../../../warmx/reference/stage-gate.md)); `submit_chain.sh` reads it.

```bash
MPY=skill/stages/run/scripts/manifest.py
python3 "$MPY" init "$RUN/run.manifest.json" \
  scheduler=slurm account=ABC123 partition=normal run_dir="$RUN" \
  resources.nodes=4 resources.ntasks_per_node=32 resources.ranks=128 \
  resources.per_segment_walltime=24:00:00 \
  chain.max_segments=5 chain.cumulative_walltime_cap=120:00:00 \
  chain.stop_file="$RUN/STOP" chain.n_steps_total=200000
python3 "$MPY" get "$RUN/run.manifest.json" chain.segment_index
python3 "$MPY" set "$RUN/run.manifest.json" jobs.collect 1006
python3 "$MPY" append "$RUN/run.manifest.json" dependency_edges '["1001","1002","afterany"]'
python3 "$MPY" show "$RUN/run.manifest.json"
```

`chain_step.sh` and `hpc_reattach.sh` call `manifest.py` themselves; once the chain runs, the
controller owns the live fields and a hand edit is rarely needed (a stop is the stop-file, an
extension a re-confirmed chain).

## 10. Example

A five-segment Slurm chain with a 120 h cumulative cap, as it reads while segment 1 is the last
finished segment (it hit its walltime with a valid frame). `//` comments are annotations, not
JSON.

```jsonc
{
  "schema_version": 1,
  "scheduler": "slurm",                      // squeue/sacct in the helpers
  "account": "ABC123",
  "partition": "normal",
  "run_dir": "/work/storm5/run",             // anchor for every relative path
  "job_name": "storm5",                      // storm5 / storm5_seg / storm5_collect
  "prologue": ["OMPI=/opt/openmpi", "export PATH=$OMPI/bin:$PATH"],
  "inputs": {"warmx_inp": "warmx.inp", "grid_inp": "grid.inp", "grid_dat": "grid.dat"},
  "outputs": {"history": "history.out", "stdout": "run.log", "cpu_time": "cpu_time.out",
              "headers_glob": "header.*", "dumps_glob": "vel.*",
              "planes_glob": "slc_*_n*.vtu"},  // descriptive only; discovery globs headers
  "resources": {
    "nodes": 4, "ntasks_per_node": 32,       // the allocation: 128 slots
    "ranks": 96,                             // ranks launched (<= 128)
    "launcher": "$OMPI/bin/mpirun",
    "launch_flags": "--map-by core --bind-to core",
    "per_segment_walltime": "24:00:00"
  },
  "chain": {
    "segment_index": 1, "max_segments": 5,
    "cumulative_walltime_cap": "120:00:00",
    "cumulative_walltime_used": "24:00:00",  // advanced by post
    "stop_file": "/work/storm5/run/STOP",    // touch to halt at the next boundary
    "n_steps_total": 200000,                 // omit on a t_finish deck
    "n_steps_per_segment": null
  },
  "latest_checkpoint": {"dump_step": 39850, "header": "header.039850", "vel": "vel.039850",
                        "sections": "u,ion,ema", "payload_bytes": 17412864},
  "next_restart": {"i_restart": 1, "nt_restart": 39850},   // what decide writes for segment 2
  "jobs": {"current": "1001", "collect": "1006",
           "segments": ["1001", "1002", "1003", "1004", "1005"]},
  "dependency_edges": [["1001", "1002", "afterany"], ["1002", "1003", "afterany"],
                       ["1003", "1004", "afterany"], ["1004", "1005", "afterany"],
                       ["1005", "1006", "afterany"]],   // the whole approved chain
  "current_stage": "chaining",
  "status": "timeout",                       // segment 1 ended at its walltime with a frame
  "submit_time": "2026-06-16T09:00:00",
  "segment_history": [{"index": 1, "dump_step": 39850, "rc": 124}]
}
```

Read cold: segment 1 of 5 ended at its walltime with a complete frame at step 39850, 24 h of the
120 h cap is used, segments 1002–1005 and collect 1006 are queued, no stop-file is set, and
segment 2 restarts from step 39850. `hpc_reattach.sh <manifest>` cross-checks that picture
against the scheduler and the disk.
