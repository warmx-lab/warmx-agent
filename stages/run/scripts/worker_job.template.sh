#!/bin/bash
@DIRECTIVES@
# worker_job.template.sh - the worker of the WARM-X worker queue: one batch job that takes
# task bodies from <base>/inbox/ one at a time, in lexical order, and writes their results
# to <base>/done/.  Recurring task: every worker base is started from this template, never
# from a hand-written job: `worker.sh job` fills the placeholders (upper-case words between
# at-signs) for the site and writes the job into the base.
# Protocol: skill/stages/run/reference/worker-queue.md.
BASE='@BASE@'
POLL=@POLL@
IDLE_MAX=@IDLE_MAX@
case $BASE in @*) echo "a template: write a job with worker.sh job" >&2; exit 2 ;; esac
cd "$BASE" || exit 1
mkdir -p inbox running done || exit 1
host=$(uname -n)
# the status is replaced by a rename, never rewritten in place: a client that reads it while
# it is being written would otherwise see an empty file and call the worker DEAD
status() { printf '%s\n' "$*" > .worker.status.tmp && mv -f .worker.status.tmp worker.status; }
status "worker up on $host, job ${PBS_JOBID:-${SLURM_JOB_ID:-none}}, $(date)"
idle=0
while :; do
  # STOP: a graceful stop between tasks; the inbox keeps what is queued.
  if [ -f inbox/STOP ]; then
    rm -f inbox/STOP
    status "worker stopped by STOP on $host, $(date)"
    exit 0
  fi
  task=$(LC_ALL=C ls inbox/*.sh 2>/dev/null | head -n 1)
  if [ -z "$task" ]; then
    if [ "$idle" -ge "$IDLE_MAX" ]; then
      status "worker idle-timeout exit after ${idle}s on $host, $(date)"
      exit 0
    fi
    # the heartbeat: rewritten every poll while idle, never during a task
    status "worker idle ${idle}s on $host, $(date)"
    sleep "$POLL"
    idle=$((idle + POLL))
    continue
  fi
  name=$(basename "$task" .sh)
  mv "$task" "running/$name.sh" 2>/dev/null || continue
  status "running $name since $(date) on $host"
  bash "running/$name.sh" > "running/$name.log" 2>&1
  echo $? > "running/$name.rc"
  # the heartbeat first, so that a client that sees the result never reads a status that
  # still names the finished task
  status "worker idle 0s on $host, $(date)"
  mv "running/$name.sh" "running/$name.log" "running/$name.rc" done/
  touch "done/$name.done"
  idle=0
done
