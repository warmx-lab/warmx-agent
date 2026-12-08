#!/usr/bin/env bash
# submit_chain.sh - submit the bounded WARM-X checkpoint-restart chain and DETACH.
#
# Scriptifies the submit-detach flow narrated in stages/run/reference/launch-hpc.md
# (Submit and detach). It: generates the seg/collect batch scripts via gen_batch.sh,
# submits segment 1, pre-queues segments 2..max_segments each `afterany` the
# previous, submits the terminal collect/validate job `afterany` the last segment,
# and records the job ids + dependency edges back into the manifest via manifest.py.
# It then RETURNS -- it never tails, waits, cancels, or deletes anything.
#
# The per-scheduler STATE-QUERY strings live in sched.sh (sourced) and are reused
# by chain_step.sh/hpc_reattach.sh. sched.sh does NOT expose the SUBMIT/DEPENDENCY
# dialect (sbatch/msub/qsub/bsub, --dependency=/-l depend=/-W depend=/-w ended());
# those are the only per-scheduler strings defined below.
#
# APPROVAL GATE (allocation gate). Submitting a multi-day, multi-node chain charges
# allocation the moment it queues, so this refuses to submit unless the user's
# pre-submit approval is on record. The manifest itself has NO dedicated approval
# field, so approval is recognized from EITHER:
#   (a) a user-approved `run` entry in the run-dir stage ledger
#       (<run_dir>/.stage_ledger.json), the real mechanism manifest.py provides
#       (`manifest.py stage_approved <ledger> run`); OR
#   (b) the explicit --i-am-approved flag, which you pass ONLY after completing the
#       human allocation gate in launch-hpc.md (Pre-submit confirmation): the
#       allocation and the LAUNCHED rank count (resources.ranks, which may be
#       smaller; gen_batch.sh checks it against the deck's decomposition rule),
#       per-segment walltime, account/partition,
#       max_segments, cumulative-walltime cap, stop-file, and the WHOLE dependency
#       chain. Do NOT hardcode this flag into any wrapper -- it stands in for a
#       human go-ahead.
# --dry-run needs neither: it PRINTS every command instead of executing it and
# makes no manifest writes, so a plan can be previewed safely.
#
# Usage:
#   submit_chain.sh <run.manifest.json> [--dry-run] [--i-am-approved]
#
# Examples:
#   submit_chain.sh run/run.manifest.json --dry-run          # preview only, no submits
#   submit_chain.sh run/run.manifest.json --i-am-approved    # real submit (after the gate)
#
# WHEN THE CHAIN STOPS EARLY. Every segment 2..max_segments is pre-queued here, so
# the chain always ends through `chain_step.sh decide`, whose first action is to
# HALT (exit 0, no MPI) once the run is finished. Finished means either the step
# target (chain.n_steps_total / chain.milestones) or, on a deck that ends on MODEL
# TIME, the checkpoint's own time reaching t_finish (issue #206) -- so a t_finish
# run does NOT need a fabricated chain.n_steps_total to stop the queued remainder.
# Pre-queueing more segments than the run needs is therefore cheap and safe: the
# surplus jobs start, halt in `decide`, and exit 0 without launching the solver.
#
# Never cancels jobs or deletes files. Destructive ops stay with a human.
set -u

SELF=$(cd "$(dirname "$0")" && pwd)
MPY="$SELF/manifest.py"
GEN="$SELF/gen_batch.sh"
. "$SELF/sched.sh"        # reuse the state-query dialect (not re-hardcoded here); see header

die(){ echo "submit_chain.sh: $*" >&2; exit 2; }
log(){ printf '%s\n' "$*"; }
usage(){ sed -n '2,40p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-2}"; }
# Render an argv array as a copy-pasteable, shell-quoted command line (dry-run).
quote_cmd(){ local a s=""; for a in "$@"; do s+=" $(printf '%q' "$a")"; done; printf '%s' "${s# }"; }

# --- parse args -------------------------------------------------------------
mani=""; DRY=0; APPROVED_FLAG=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1 ;;
    --i-am-approved) APPROVED_FLAG=1 ;;
    -h|--help) usage 0 ;;
    -*) die "unknown option '$1' (usage: submit_chain.sh <manifest> [--dry-run] [--i-am-approved])" ;;
    *) [ -z "$mani" ] || die "unexpected extra argument '$1'"; mani="$1" ;;
  esac
  shift
done
[ -n "$mani" ] || usage
[ -f "$mani" ] || die "manifest not found: $mani"
mani="$(cd "$(dirname "$mani")" && pwd)/$(basename "$mani")"
[ -f "$GEN" ] || die "gen_batch.sh not found next to this script ($GEN)"

mget(){ python3 "$MPY" get "$mani" "$1"; }
mset(){ python3 "$MPY" set "$mani" "$1" "$2"; }
mappend(){ python3 "$MPY" append "$mani" "$1" "$2"; }

# --- required keys (main shell, so a miss exits) ----------------------------
for k in scheduler run_dir chain.max_segments; do
  v=$(mget "$k"); [ -n "$v" ] || die "manifest missing required key '$k' (in $mani)"
done
sched=$(mget scheduler); run_dir=$(mget run_dir); maxseg=$(mget chain.max_segments)
case "$sched" in slurm|moab|pbs|lsf) ;; *) die "unsupported scheduler '$sched' (expected slurm|moab|pbs|lsf)";; esac
case "$maxseg" in *[!0-9]*|'') die "chain.max_segments must be a positive integer (got '$maxseg')";; esac
[ "$maxseg" -ge 1 ] || die "chain.max_segments must be >= 1 (got '$maxseg')"

# --- approval gate ----------------------------------------------------------
LEDGER="$run_dir/.stage_ledger.json"
approval=""
if python3 "$MPY" stage_approved "$LEDGER" run 2>/dev/null; then
  approval="stage ledger ($LEDGER: 'run' user-approved)"
fi
if [ "$APPROVED_FLAG" = 1 ]; then
  approval="${approval:+$approval + }--i-am-approved flag"
fi
if [ "$DRY" != 1 ] && [ -z "$approval" ]; then
  echo "submit_chain.sh: REFUSING to submit -- no recorded allocation-gate approval." >&2
  echo "  A chain charges allocation the moment it queues. Approve it FIRST via the" >&2
  echo "  human allocation gate in launch-hpc.md (Pre-submit confirmation), then either:" >&2
  echo "    - record a user-approved 'run' stage in $LEDGER" >&2
  echo "      (manifest.py stage_record ... run ... true), or" >&2
  echo "    - re-run with --i-am-approved (set ONLY after that gate)." >&2
  echo "  To preview the plan without submitting, use --dry-run." >&2
  exit 2
fi
[ -n "$approval" ] || approval="(none -- dry-run preview)"

# --- scheduler submit / dependency dialect (not exposed by sched.sh) --------
# parse_jobid <raw-submit-output> -> the bare job id for this dialect.
parse_jobid(){
  case "$sched" in
    slurm) printf '%s' "${1%%;*}" | tr -d '[:space:]' ;;                    # sbatch --parsable: "id" | "id;cluster"
    moab)  printf '%s' "$1" | tr -d '[:space:]' ;;                           # msub: bare numeric id
    pbs)   printf '%s' "$1" | awk 'NF{print $1; exit}' ;;                     # qsub: "id.server"
    lsf)   printf '%s' "$1" | sed -n 's/.*Job <\([0-9][0-9]*\)>.*/\1/p' | head -1 ;;  # bsub: "Job <id> is submitted"
  esac
}

# submit <script> <kind:1|2|...|collect> <prev-job-id-or-empty>  -> sets global JOBID.
# Builds the dialect command, then (dry-run) prints it or (real) runs+parses it.
JOBID=""
submit(){
  local script="$1" kind="$2" prev="$3" vspec="" from_stdin=0
  local -a cmd=()
  case "$sched" in
    slurm)
      cmd=(sbatch --parsable)
      [ -n "$prev" ] && cmd+=("--dependency=afterany:$prev")
      cmd+=("$script")
      if [ "$kind" = collect ]; then cmd+=("$mani")
      else cmd+=("$kind" "$mani"); [ -n "$prev" ] && cmd+=("$prev"); fi
      ;;
    moab|pbs)
      if [ "$kind" = collect ]; then vspec="MANI=$mani"
      else vspec="K=$kind,MANI=$mani"; [ -n "$prev" ] && vspec="$vspec,PREV=$prev"; fi
      if [ "$sched" = moab ]; then cmd=(msub); [ -n "$prev" ] && cmd+=(-l "depend=afterany:$prev")
      else cmd=(qsub); [ -n "$prev" ] && cmd+=(-W "depend=afterany:$prev"); fi
      cmd+=(-v "$vspec" "$script")
      ;;
    lsf)
      from_stdin=1
      if [ "$kind" = collect ]; then vspec="MANI=$mani"
      else vspec="K=$kind,MANI=$mani"; [ -n "$prev" ] && vspec="$vspec,PREV=$prev"; fi
      cmd=(bsub)
      [ -n "$prev" ] && cmd+=(-w "ended($prev)")
      cmd+=(-env "$vspec")
      ;;
  esac
  if [ "$DRY" = 1 ]; then
    if [ "$from_stdin" = 1 ]; then log "    $(quote_cmd "${cmd[@]}") < $script"
    else log "    $(quote_cmd "${cmd[@]}")"; fi
    JOBID="DRYRUN_${kind}"
    return 0
  fi
  local raw
  if [ "$from_stdin" = 1 ]; then log "    $(quote_cmd "${cmd[@]}") < $script"; raw=$("${cmd[@]}" < "$script") || die "submit failed: ${cmd[*]} < $script"
  else log "    $(quote_cmd "${cmd[@]}")"; raw=$("${cmd[@]}") || die "submit failed: ${cmd[*]}"; fi
  JOBID=$(parse_jobid "$raw")
  [ -n "$JOBID" ] || die "could not parse a job id from submit output: $raw"
}

# --- go ---------------------------------------------------------------------
seg="$run_dir/seg_template.sh"; collect="$run_dir/collect.sh"
log "submit_chain.sh: scheduler=$sched  run_dir=$run_dir  max_segments=$maxseg"
log "  approval : $approval"
log "  dry-run  : $([ "$DRY" = 1 ] && echo yes || echo no)"

log "[1] generate the seg + collect batch scripts (gen_batch.sh):"
if [ "$DRY" = 1 ]; then
  log "    bash $GEN $mani seg -o $seg"
  log "    bash $GEN $mani collect -o $collect"
else
  bash "$GEN" "$mani" seg     -o "$seg"     >/dev/null || die "gen_batch.sh seg failed"
  bash "$GEN" "$mani" collect -o "$collect" >/dev/null || die "gen_batch.sh collect failed"
  log "    wrote $seg"
  log "    wrote $collect"
fi

log "[2] submit segment 1 (no dependency):"
submit "$seg" 1 ""; J1="$JOBID"
log "    -> segment 1 job id: $J1"
if [ "$DRY" != 1 ]; then
  mset jobs.current "$J1"
  mappend jobs.segments "\"$J1\""
fi

PREV="$J1"
log "[3] pre-queue segments 2..$maxseg (each afterany the previous):"
for K in $(seq 2 "$maxseg"); do
  submit "$seg" "$K" "$PREV"; JK="$JOBID"
  log "    -> segment $K job id: $JK   (afterany:$PREV)"
  if [ "$DRY" != 1 ]; then
    mappend jobs.segments "\"$JK\""
    mappend dependency_edges "[\"$PREV\",\"$JK\",\"afterany\"]"
  fi
  PREV="$JK"
done

log "[4] submit the terminal collect/validate job (afterany:$PREV):"
submit "$collect" collect "$PREV"; JC="$JOBID"
log "    -> collect job id: $JC   (afterany:$PREV)"
if [ "$DRY" != 1 ]; then
  mset jobs.collect "$JC"
  mappend dependency_edges "[\"$PREV\",\"$JC\",\"afterany\"]"
  mset current_stage submitted
  mset submit_time "$(date -Is 2>/dev/null || date)"
fi

log ""
if [ "$DRY" = 1 ]; then
  log "DRY-RUN complete: no jobs submitted, no manifest writes. Re-run with --i-am-approved"
  log "  (after the allocation gate) to submit for real."
else
  log "Chain queued: segments 1..$maxseg + collect. Job ids recorded in the manifest."
  log "  Reattach any time (read-only, stateless):"
  log "    bash $SELF/hpc_reattach.sh $mani"
  log "  DETACH now -- do NOT wait/tail. The scheduler + chain_step.sh carry it from here."
fi
