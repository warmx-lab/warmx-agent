# Worker queue — persistent batch worker

A worker is one persistent batch allocation per base directory that polls a shared-filesystem
inbox and runs task scripts one at a time, so verification batteries and debug reproductions run
on compute nodes **without a re-queue** between iterations. Two tracked files implement the
protocol: the worker job each base runs, written from
[`worker_job.template.sh`](../scripts/worker_job.template.sh), and the one client,
[`worker.sh`](../scripts/worker.sh). The site's bindings (scheduler commands, queue, limits,
worker root) are data in the site file, read with the environment first (the site profile,
[site-vega.md, *Worker queue — site bindings*](../../../warmx/reference/site-vega.md#worker-queue--site-bindings)).
This page is the operating manual, written against a generic `$WORKER_BASE`.

Contents: [Scope](#scope) · [Layout and state machine](#layout-and-state-machine) ·
[Starting a worker](#starting-a-worker) · [Submitting a task](#submitting-a-task) ·
[Task-body contract](#task-body-contract) ·
[Reading results — the two-signal rule](#reading-results--the-two-signal-rule) ·
[Liveness, loss modes, recovery](#liveness-loss-modes-recovery) · [Helpers](#helpers)

## Scope

This channel is for **verification batteries, debug reproductions and screening probes on
existing decks and frames** (the [validate](../../validate/SKILL.md),
[debug](../../debug/SKILL.md) and [perf](../../perf/SKILL.md) loops), and for the long tasks a
login node must not run (stage suites, report builds). It has no spec gate and no confirmation
step of its own: a task body that launches a **case a user requested** runs `preflight.sh` (spec
gate, `launch_check.py`, then `mpirun`), never a bare `mpirun`
([run SKILL.md](../SKILL.md#the-launch-rule-two-audiences)). A worker on a shared partial node
gives no timing verdict, because the scheduler may enforce no cpuset and a co-tenant job
time-slices its cores; a timing needs an exclusive whole-node job
([measurement.md §1](../../perf/reference/measurement.md#1--instrument-posture-before-any-number-is-trusted)),
and a screening sequence that must stay comparable runs on a worker submitted whole-node.

## Layout and state machine

```
$WORKER_BASE/
  worker_job.sh        # the worker itself, written by `worker.sh job`
  worker.status        # one-line liveness heartbeat, replaced by a rename (never read half-written)
  pinned_only          # optional: the base takes a task only when `-w` names it
  inbox/               # drop <name>.sh here; `touch inbox/STOP` = graceful stop
  running/             # the ONE task in flight (script + live log)
  done/                # results: <name>.{sh,log,rc} + <name>.done
```

One task at a time, in lexical order (a 10 s poll of `ls inbox/*.sh | head -1` in the C
collation):

1. `mv inbox/<name>.sh running/<name>.sh`; `worker.status` ← `running <name> since …`
2. `bash running/<name>.sh > running/<name>.log 2>&1`
3. `$?` → `running/<name>.rc`
4. move the `.sh`/`.log`/`.rc` trio to `done/`, then `touch done/<name>.done` (the completion
   marker a wait polls for).

Between tasks the worker rewrites `worker.status` every poll (`worker idle <N>s …`), stops on
`inbox/STOP` (removing it), and exits after the idle limit with no task.

## Starting a worker

A base is written by the tool, never by hand:

```bash
bash skill/stages/run/scripts/worker.sh job [-w BASE] [--submit]
```

It fills the template with the site's directives (dialect, queue, nodes, cores per node,
walltime) and idle limit, writes `BASE/worker_job.sh`, creates `inbox/ running/ done/` and prints
the submit command. The default `BASE` is the next numbered base under the site's worker root
(`WARMX_WORKER_ROOT`/`WARMX_WORKER_PREFIX<n>`); the job's name is the base's directory name, by
which the client finds the job in the scheduler's listing. A base inside the repository is
refused, and so is a base whose worker is live or queued (a second job would share its inbox).
A job is submitted by the user or on explicit approval: the tool prints the command, and
`--submit` runs it. Any binding can be set for one worker from the environment, e.g.
`WARMX_WORKER_PPN=96 WARMX_WORKER_WALLTIME=24:00:00 bash skill/stages/run/scripts/worker.sh job`.
`touch BASE/pinned_only` reserves a base for the tasks that name it with `-w`.

## Submitting a task

**Atomic drop.** The worker globs `inbox/*.sh`, so never write a `.sh` there directly: a
half-written file can be picked up. Write to a name that does not match `*.sh`, then `mv` (a
rename on one filesystem is atomic):

```bash
cp task.sh $WORKER_BASE/inbox/.drop.$$.mytask.tmp
mv $WORKER_BASE/inbox/.drop.$$.mytask.tmp $WORKER_BASE/inbox/<YYYYMMDD>a_mytask.sh
```

**Naming:** `YYYYMMDD<letter>_<tag>.sh`, the letter today's next unused `a`–`z` across `inbox/`,
`running/` and `done/`: lexical order is execution order, so this keeps execution order equal to
submission order. A name is unique across the candidate bases, since a wait or a log finds a task
by name. [`worker.sh submit`](#helpers) does the choice of base, the drop, the naming, the
collision check and a liveness check in one call.

## Task-body contract

The worker provides nothing but `bash` on a compute node: each task body is self-contained.
[`twin_reflect.sh`](../../validate/scripts/reflect_gate/twin_reflect.sh) is the committed
exemplar of the run-directory / launch / verdict skeleton: it stages its arms from one committed
deck through `deck_edit.sh`, runs `validate_deck.py` on each staged deck before launching anything
(an arm built at run time otherwise bypasses all deck validation), and folds the per-arm verdicts
with the two-signal rule. A regression task for a run that once terminated restarts the deck
(for an ion termination, the two-way deck) from a frame before the termination time, runs past
it, and gates on `rc`, the fatal-token set and the relevant `history.out` columns (for the
potential solve, `nkry`).

- **Never edit a script while a worker runs it; snapshot instead.** `bash` reads a script
  incrementally by byte offset, so an edit to a running task body, or to anything it invokes from
  the live tree, shifts every later byte and the shell resumes mid-token. The signature is a
  shredded tail rather than a clean error (`line 180: al: command not found`, then `local: can
  only be used in a function`, then `syntax error near unexpected token 'done'`), after which the
  remaining arms and verdicts silently do not run while the finished arms look valid. A task body
  copies every script it invokes into its own work directory at submit time and runs that copy,
  never the `skill/` tree path (issue #247).
- **Hard-code the MPI and compiler-runtime prefixes the binary was built against** (recover them
  with `ldd <binary> | grep -E 'libmpi|libgfortran'`; this site's values are `OMPI` and `GCCRT`
  in the site file) and export `PATH`/`LD_LIBRARY_PATH` from them. `ulimit -s unlimited` raises the stack only up
  to the job's hard limit; where the limit is lower the command returns 1, so never let its
  status gate a body (a sourced file ending in it returns 1), and write `ulimit -s` into the
  leg's record.
- **Build your own run directory** in the campaign rig (the site file's `WARMX_RIG_ROOT`),
  never inside the source tree or a shared reference directory.
- **Check a node before trusting a timing**: `ssh <node> uptime` (a free node can carry another
  user's load), pin the worker to an idle node, and guard a timing body on `/proc/loadavg`.
- **A byte comparison of an output absent from both arms is not a difference** (a history stream
  below its cadence): absent on both is equal; absent on one side is a failure.
- **Stage the deck through [`deck_edit.sh`](#helpers), never a raw `>>` append.** The parser
  (`param_reader.f`) stops at the first blank or whitespace-only line and drops a final line
  with no newline, so a key appended after a stray blank parses as nothing and shows only as a
  `DEFAULT` tag in `params.out` (a feature that looks inert). `params.out` is the
  effective-parameter echo: `DEFAULT` means the deck did not carry the keyword; `RESOLVED` means
  the solver set the value at run time and the key was seen.
- **Launch with the full `mpirun` path and the flags inline**: an `MPIRUN`-style variable is
  path-only, never `"path --flags"` ([launch-hpc.md](launch-hpc.md#generate-the-batch-script-do-not-hand-edit-templates)).
- **Give every launch that can run beside another on one node its own shared-memory directory**:
  set `OMPI_MCA_btl_sm_backing_directory=$(mktemp -d /dev/shm/warmx_sm.XXXXXX)` in the launch's
  environment and remove the directory after the status is recorded; two concurrent launches
  whose 16-bit Open MPI job families coincide otherwise share segment files and both fail
  (issue #574). The validate runners and `gate_common.sh run_arm()` do it; a body that launches
  concurrent arms itself carries the same three lines.
- **Confine each concurrent part on a shared node by a PRRTE cpu list, never by `taskset`.** Run
  each part under its own `export PRTE_MCA_hwloc_default_cpu_list=<list>` (disjoint lists of
  whole NUMA domains; the site profile gives the node layout) with `--map-by core --bind-to
  core`. Open MPI 5's core binding ignores a `taskset` mask and binds to CPUs 0..n-1 whatever the
  mask (issue #641), and a `--bind-to none` launch is not confined by the list either. Begin the
  task with a probe of every list it uses,
  `PRTE_MCA_hwloc_default_cpu_list=<list> $OMPI/bin/mpirun -np 4 --map-by core --bind-to core bash -c 'taskset -cp $$'`,
  and stop when a printed affinity holds a CPU outside the list. `run_verify.sh` binds to cores
  exactly when that variable is set and launches `--bind-to none` otherwise.
- **A task that stages a part's program directory copies `grid_generation` beside `warmx`**:
  `run_battery.sh` takes the mesh program from the old program's directory, then the new
  program's, then the skill tree's `../src` (`AMR_MESHBIN` overrides the lookup), so a directory
  holding `warmx` alone stages no arm (`clone_base: no grid.dat`) unless the tree's `../src` holds
  a built `grid_generation` (a checkout does, a `git archive` snapshot does not).
- **Always pass the deck as `-i <deck>`**: a bare positional deck is honoured only by a binary
  whose name begins with `warmx` (milestone snapshots included); every other program warns and
  reads `./warmx.inp`.
- **Export `GFORTRAN_UNBUFFERED_PRECONNECTED=y`** in the body (and pass it with `mpirun -x` to
  ranks on another node): gfortran buffers a preconnected unit redirected to a file, so a run
  that terminates on a located `STOP` loses the buffered lines of the ranks the launcher then
  terminates, the stop's own message among them.
- **Grep the run log for the fatal tokens by sourcing the shared set**
  (`skill/warmx/scripts/fatal_tokens.sh`, `warmx_fatal_lines <log>`; the block below), never by
  pasting a regular expression: hand-copied spellings drift and miss terminations such as a
  `SIGSEGV` abort.
- **One `local` per line; never cross-reference variables inside one `local` statement.**
  `local tag=$1 d=$B/$tag` evaluates `$tag` in the outer scope, so `d` silently becomes `$B/`,
  the `cd` lands in the battery root and every arm fails with "The input file that you specified
  on the command line does not exist" plus per-rank `ERROR STOP` lines that read like a crash; an
  enclosing variable of the same name can mask the defect in one battery and not the next. Add a
  `[ -f warmx.inp ]` guard after the `cd`.
- **End with one `<TAG>_RESULT: <word>` line and the exit status of its word**: the one-line
  verdict the two-signal rule reads beside `rc`. One rule holds for every gate and body: PASS
  (every gated statement read and met) exits 0, FAIL (a statement read and not met, a control
  that passed, a staging failure) exits non-zero, and WITHHELD `<reason>` (the vehicle outside
  the gate's declared regime: nothing certified, nothing failed) exits 0 with its word; a gate
  that cannot run exits 2. A body that runs several verdict scripts folds them into its own
  final line by each sub-gate's verdict **word**, never by its status alone (a WITHHELD exits 0,
  so `sub.sh ... || FAIL=1` reads it as a pass): any FAIL, or a non-zero status, gives FAIL,
  else any WITHHELD or SKIP word gives WITHHELD, else PASS. The body ends with
  `gate_common.sh gate_result()` given 1, the word `withheld` with the withheld sub-gates as
  its reason, or 0. A body never folds a WITHHELD into a PASS.

**Optional report epilogue (opt-in).** A body that wants the run's browser report built on the
compute node sources `. skill/stages/report/scripts/report_epilogue.sh <run_dir> [build args]`
after its `_RESULT:` line and before its `exit`, with `export WARMX_REPORT_EPILOGUE=1` earlier
in the body; without that export it returns at once, prints nothing and keeps the entry `$?`.
Enabled, it runs `warmx_report.py build <run_dir> --from-hook worker --deadline 2400` under
`timeout 2700` with the first of `$WARMX_REPORT_PYTHON` and the `python3` on `PATH` that imports
numpy and jinja2 (the body exports the site file's `WARMX_REPORT_PYTHON`; without one it prints
`report: skipped ...`), routes the build's output to `<run_dir>/report/build.log`, prints exactly
one `report: <state> ...` line (never a `_RESULT:` line) and returns the entry `$?`. Under
`set -e` it returns 0, so such a body keeps its verdict in a variable before sourcing
(`rc=...; . report_epilogue.sh RUN; exit $rc`). It adds up to 45 minutes to the task; the chain's
collect job builds the same report without it.

## Reading results — the two-signal rule

`done/<name>.rc` alone proves nothing. Judge every task by **both** signals:

1. **`rc`**: `cat done/<name>.rc` is `0`, **and**
2. the **fatal-token grep** of `done/<name>.log` is empty:

<!-- BEGIN GENERATED fatal-token-grep (warmx/reference/fatal-tokens.tsv) -->
```bash
# canonical - source the ONE maintained set (no paste, no fork).  GUARD BOTH
# steps: a failed `.` does NOT exit a non-interactive bash, and an undefined
# warmx_fatal_lines yields an empty result that reads exactly like a clean log,
# so an unguarded source fails OPEN.
. <skill>/warmx/scripts/fatal_tokens.sh \
  || { echo "cannot source fatal_tokens.sh"; exit 2; }
type warmx_fatal_lines >/dev/null 2>&1 \
  || { echo "fatal_tokens.sh did not define warmx_fatal_lines"; exit 2; }
warmx_fatal_lines done/<name>.log        # prints nothing on a clean log

# literal expansion of the same set, for a standalone paste with no skill tree.
# Regenerate it with gen_fatal_tokens.py --write; never hand-edit it here.
{ LC_ALL=C grep -aniE 'forrtl|severe[ 	]*\(|segmentation|sigsegv|MPI_ABORT|BAD TERMINATION|killed by signal|Fatal error|exited with non-zero status' done/<name>.log
  LC_ALL=C grep -anE  'ERROR STOP|Error termination|^[^A-Za-z]*ERROR:|^[^A-Za-z]*Error:|\*\*\* ERROR:|^[ 	]*STOP[ 	]+[1-9][0-9]*[ 	]*$' done/<name>.log
  LC_ALL=C grep -aniE 'floating[- ]point exception' done/<name>.log | LC_ALL=C grep -aviF 'floating-point exceptions are signalling'
} | LC_ALL=C sort -t: -k1,1n -u
```
<!-- END GENERATED fatal-token-grep -->

**Scope of signal 2: the grep judges a solver `run.log`, not a ledger that quotes one.** Battery
task logs often carry transcripts of deliberately provoked refusals and launcher output (an
old-binary control arm, a refusal arm, a `check_inputs` gate the battery exists to trigger), so a
task whose own arms all passed can still carry lines that match the set (`exited with non-zero
status` and the located-refusal rows are the usual ones), and a tag prefix a battery puts before
each echoed line does not exempt them. For a task, the verdict of record is `rc` plus the task's
own `_RESULT:` line; a fatal-token hit in a ledger-style log is a prompt to read the
transcript. Signal 2 is authoritative over the solver's `run.log` (where `gate_common.sh`'s
`run_arm` and `check_outputs.py` apply it) and over a task log that quotes no other output.

**rc semantics.** Current programs exit nonzero on every solver fatal path and on the tool-local
stops of the mesh generators, wind tools and post-processors. An older milestone program can exit
0 after a fatal error, so there the grep is the only signal; on zoned decks an older program can
hang on a fatal error of one zone. Bound every task with `timeout` and treat `rc=124` as a fatal.

**The verdict line** is the task's last `<TAG>_RESULT: <word>` line; a one-word label between the
tag and the colon is admitted when a verdict word follows the colon (`SEAMGATE_RESULT <label>:
<word>`, the seam gate's form; PASS, FAIL, WITHHELD, INSTRUMENT-ERROR or SKIP). Sub-gate lines
of either form can precede it, so a body prints its own line last. A word FAIL fails the task
whatever `rc` is. A task with `rc` 0, a clean grep and the word WITHHELD reads **WITHHELD**, its
own status and never a PASS: `submit --wait` and `wait` print `VERDICT: WITHHELD` and exit 5, and
`triage.sh -t` prints the same word; with a non-zero `rc` it reads FAIL. The batteries' SKIP word
(rc 0, rows the run could not read; `battery_lib.sh verdict()`) is read the same way: `VERDICT:
SKIP`, exit 5, never a PASS. A script or rig that reads the client's status as pass or fail
treats 5 as not passed and names the withheld or skipped gate in its record.

## Liveness, loss modes, recovery

`worker.status` (one line, overwritten):

- `worker idle Ns…` / `worker up…`: rewritten every 10 s poll, so a stale file (older than about
  90 s) with this text means the worker is **DEAD**.
- `running <name> since …`: written once at task start and not refreshed during the task, so an
  old age is normal; check that `running/<name>.sh` still exists. `running X` with no
  `running/X.sh` is a worker between two tasks while X's result is on its way to `done/`
  (`running/X.rc`, `done/X.sh` or `done/X.done` exists) and the status is younger than the
  stale limit (the worker writes its idle heartbeat before it moves a result
  to `done/`, and a worker of an older job script writes it just after); otherwise the worker
  ended (or reached its walltime) after finishing X: **DEAD**.
- `worker idle-timeout exit …` / `worker stopped by STOP …`: terminal; the worker exited cleanly:
  **DEAD**.

The client adds the scheduler's view for a base written by `worker.sh job`, when the site's
listing (`WARMX_SCHED_LIST`) reads: a job of the base's name that waits is **QUEUED** (a task
dropped now starts when the job starts), and a base whose job the listing lacks or shows ended is
**DEAD** whatever `worker.status` says. That catches the walltime end in the middle of a task,
which leaves `running <name>` and `running/<name>.sh` in place.

Loss modes: the idle self-exit and the walltime end of the worker job (the site file's
`WARMX_WORKER_IDLE_MAX` and `WARMX_WORKER_WALLTIME`); at a walltime end the task in flight stays
incomplete in `running/` (`.log`, no `.rc`) and a new worker never resumes it (the poll scans only
`inbox/`), so drop it again if it is still wanted; the STOP file (a graceful stop after the
current task). A task dropped into a dead worker's inbox waits indefinitely: the client checks
liveness before submitting and refuses a DEAD base with exit 3.

Recovery is run by the user or explicitly approved, never automated; the client only prints it:
`cd $WORKER_BASE; <submit command> worker_job.sh` (a base without a job script gets one from
`worker.sh job -w $WORKER_BASE`). Graceful shutdown: `touch $WORKER_BASE/inbox/STOP`.

## Helpers

```bash
W=skill/stages/run/scripts/worker.sh
bash $W submit [-w BASE] [--name NAME | --tag TAG] [--wait [SECONDS]] [--force] [--dry-run] <task.sh>
bash $W wait   [-w BASE]... NAME [SECONDS]
bash $W log    [-w BASE]... NAME
bash $W status [-w BASE]... [NAME]
bash $W job    [-w BASE] [--submit]
bash $W selftest
bash skill/stages/run/scripts/deck_edit.sh set    <deck> <key> <value> [comment]
bash skill/stages/run/scripts/deck_edit.sh add    <deck> <line> [<line> ...]
bash skill/stages/run/scripts/deck_edit.sh del    <deck> <key>
bash skill/stages/run/scripts/deck_edit.sh verify <params.out> <key> [<key> ...]
bash skill/stages/run/scripts/deck_edit.sh get    <deck> <key>
```

- [`worker.sh`](../scripts/worker.sh): the one client (`--help` gives every option and exit
  code). Candidate bases: every `-w BASE`, else `$WARMX_WORKER_BASES` (space-separated), else
  `$WARMX_WORKER_BASE`, else every base under the site's worker root, newest first. `submit`
  without `-w` takes the live base with the fewest tasks queued and running (ties: the newest),
  else a QUEUED one, never a `pinned_only` one; it refuses a DEAD base with exit 3 and prints the
  resubmit command (`--force` drops anyway, to pre-load an inbox). `submit --wait` and `wait`
  return the two-signal verdict: exit 0 PASS, 1 FAIL, 5 WITHHELD (its own status, never a
  PASS), 4 still pending at the timeout (not a failure). It runs no scheduler command but the
  read-only listing, except `job --submit`.
- `worker_submit.sh` and `worker_status.sh`: the `submit` and `status` operations under the paths
  task bodies and rig scripts call; a rig needs no copy of the client.
- [`deck_edit.sh`](../scripts/deck_edit.sh): trap-safe deck editing. It strips trailing blank
  lines before appending (the blank-line and end-of-file parser trap; `AGENTS.md`, *Input decks*),
  replaces or appends case-insensitively, and **asserts the key is reachable by the solver's
  scan** (nonzero exit when the edit would land after a blank line, or the directory is
  read-only). `verify` fails on any key that is `DEFAULT`-tagged **or absent** in `params.out`;
  it scans every field after the value, so the `RESOLVED` tag passes. `add` appends verbatim lines
  the same safe way; `del` removes every reachable line of a key (exit 1, deck unchanged, when
  none names it); `get` reads a value back as the solver would (case-insensitive,
  comma-aware, the last reachable occurrence, stopping at a blank line); `getarr` does the same
  for array parameters (`k_interface` and the like) in both deck forms the solver accepts
  (per-element `<base>J` lines and the plural `<base>s` list line, last wins per slot). The
  script can be sourced (`deck_set`, `deck_add`, `deck_verify`, `deck_get`, `deck_getarr`);
  `--selftest` round-trips every trap condition. `chain_step.sh` routes its restart-key writes
  and deck reads through it.
- [`fatal_tokens.sh`](../../../warmx/scripts/fatal_tokens.sh): the shared solver-fatal token
  set, generated from [`fatal-tokens.tsv`](../../../warmx/reference/fatal-tokens.tsv) and sourced
  by `worker.sh`, `triage.sh` and `gate_common.sh`. `warmx_fatal_lines <log>` prints one `N:line`
  row per matched line and nothing on a clean log, so a body can count (`| wc -l`), test
  (`[ -n "$(...)" ]`) or show (`| tail -3`) without holding a copy of the pattern. Edit the
  table, then run `skill/warmx/scripts/gen_fatal_tokens.py --write`; its `--check` runs inside
  `check_skillset.py` and the check-run test suite (`tests/test_fatal_tokens.py`).

**Status.** `worker.sh` and the job it writes are exercised on a Moab/Torque site: a worker
written by `worker.sh job` ran a landing's gate, its tasks submitted, awaited and read through
the client. The Slurm directives are rendered and parsed by `worker.sh selftest` and have not
run on a Slurm site: on the first use there, read `status` against the scheduler's listing
before trusting a verdict.
