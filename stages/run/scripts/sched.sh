#!/usr/bin/env bash
# sched.sh - batch-scheduler dialect abstraction for the WARM-X HPC helpers.
# SOURCED (not executed): `chain_step.sh` and `hpc_reattach.sh` source this so
# neither contains any scheduler-specific command string.
#
# WARM-X's submit-detach / wallclock-chaining must work across batch systems that
# use different submit/query/cancel commands. This library maps the manifest's
# `scheduler` field to a NORMALIZED job state and an in-queue probe.
#
#   dialect   submit   queue/history          cancel      depend            launch
#   -------   ------   --------------------   ---------   ---------------   ---------------------
#   slurm     sbatch   squeue / sacct         scancel     --dependency=     srun
#   moab      msub     showq  / checkjob      canceljob   -l depend=        mpirun -np $PBS_NP   (Torque + Moab)
#   pbs       qsub     qstat  / qstat -x      qdel        -W depend=        mpirun -np $PBS_NP   (Torque / PBS Pro)
#   lsf       bsub     bjobs  / bhist         bkill       -w 'ended(ID)'    mpirun
#
# NORMALIZED states are the only thing the callers branch on:
#   COMPLETED | RUNNING | PENDING | TIMEOUT | FAILED | CANCELLED | UNKNOWN
# Per-dialect raw states are mapped to those words here and ONLY here.
#
# IMPORTANT (Moab/Torque honesty): a job stopped at its walltime limit is reported by checkjob
# as Completed/Removed - INDISTINGUISHABLE from a clean finish at the scheduler
# level (the Moab analogue of Slurm's TIMEOUT-vs-FAILED ambiguity). So chain
# control judges completion/failure from the MANIFEST status (set by each
# segment's `post` from the solver's own exit code), NEVER from the scheduler
# state. sched_job_state here is used only for display and to catch a predecessor
# terminated OUTSIDE the solver (canceljob / node failure) that never ran `post`.
#
# Read-only: issues no submit/cancel. Standard POSIX shell utilities only.

sched_self_jobid(){ # this job's ID, from whichever scheduler launched it
  echo "${SLURM_JOB_ID:-${PBS_JOBID:-${LSB_JOBID:-${MOCK_JOB_ID:-}}}}"
}

sched_job_state(){ # <scheduler> <jobid> -> one NORMALIZED state word
  local s="$1" id="$2" raw=""
  [ -z "$id" ] && { echo UNKNOWN; return; }
  case "$s" in
    slurm)
      raw=$(sacct -j "$id" 2>/dev/null | tail -1 | awk '{print $2}')
      case "$raw" in
        COMPLETED) echo COMPLETED ;; RUNNING) echo RUNNING ;; PENDING) echo PENDING ;;
        TIMEOUT)   echo TIMEOUT   ;; FAILED)  echo FAILED  ;;
        CANCELLED|CANCELLED+|CANCELLED+*) echo CANCELLED ;;
        *) echo "${raw:-UNKNOWN}" ;;
      esac ;;
    moab)
      # Moab `checkjob <id>` prints a "State: <Word>" line.
      raw=$(checkjob "$id" 2>/dev/null | sed -n 's/^[[:space:]]*State:[[:space:]]*//p' | head -1)
      case "$raw" in
        Running)                       echo RUNNING ;;
        Idle|Deferred|Blocked|Starting|Staged|Staging) echo PENDING ;;
        Completed)                     echo COMPLETED ;;   # AMBIGUOUS: clean finish OR wall-clock termination
        Removed|Vacated)               echo TIMEOUT ;;     # preempted / wall-clock termination
        Canceled|Cancelled)            echo CANCELLED ;;
        *) echo "${raw:-UNKNOWN}" ;;
      esac ;;
    pbs)
      # Torque / PBS Pro: job_state letter R/Q/H/E/C/F.
      raw=$(qstat -x "$id" 2>/dev/null | sed -n 's/.*<job_state>\([A-Z]\).*/\1/p' | head -1)
      [ -z "$raw" ] && raw=$(qstat "$id" 2>/dev/null | awk -v j="$id" 'index($0,j){print $5}' | head -1)
      case "$raw" in
        R|E) echo RUNNING ;; Q|H|W|S) echo PENDING ;; C|F) echo COMPLETED ;;
        *) echo "${raw:-UNKNOWN}" ;;
      esac ;;
    lsf)
      raw=$(bjobs -o stat "$id" 2>/dev/null | tail -1)
      case "$raw" in
        RUN) echo RUNNING ;; PEND) echo PENDING ;; DONE) echo COMPLETED ;; EXIT) echo FAILED ;;
        *) echo "${raw:-UNKNOWN}" ;;
      esac ;;
    *) echo UNKNOWN ;;
  esac
}

sched_in_queue(){ # <scheduler> <jobid> -> a short human string if still queued/running, else empty
  local s="$1" id="$2"
  [ -z "$id" ] && return
  case "$s" in
    slurm) squeue -j "$id" 2>/dev/null | tail -n +2 ;;
    moab)  showq 2>/dev/null | grep -E "(^|[[:space:]])$id([[:space:]]|\$)" ;;
    pbs)   qstat "$id" 2>/dev/null | awk -v j="$id" 'index($0,j)' ;;
    lsf)   bjobs "$id" 2>/dev/null | tail -n +2 ;;
  esac
}
