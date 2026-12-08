#!/usr/bin/env bash
# worker.sh - the one client of the WARM-X worker queue and the writer of its worker job.
# Recurring task: every task body run on a compute node through a persistent worker
# (battery arms, debug reproductions, stage suites, report builds) is submitted, awaited
# and read here, and every worker base is written here.
# Protocol and task-body contract: ../reference/worker-queue.md.  Bindings (bases,
# scheduler, queue, limits): the environment first, then the site file
# (skill/warmx/scripts/site_env.sh; keys: skill/warmx/reference/site-template.env).
#
# Usage:
#   worker.sh submit [-w BASE] [--name NAME | --tag TAG] [--wait [SECONDS]]
#                    [--force] [--dry-run] <task.sh>
#   worker.sh wait   [-w BASE]... NAME [SECONDS]
#   worker.sh log    [-w BASE]... NAME
#   worker.sh status [-w BASE]... [NAME]
#   worker.sh job    [-w BASE] [--submit]
#   worker.sh selftest
#
# Bases: every -w BASE; else $WARMX_WORKER_BASES (space-separated); else $WARMX_WORKER_BASE;
# else each WARMX_WORKER_ROOT/WARMX_WORKER_PREFIX<n> holding inbox/, highest <n> first.
#   submit   drops <task.sh> atomically into a base's inbox as <name>.sh.  Without -w: the
#            live base with the fewest tasks queued and running (ties: the first listed),
#            else a QUEUED one; never a base holding a file pinned_only, which takes a task
#            only when -w names it.  <name>: --name, else YYYYMMDD<letter>_<TAG> (TAG: the
#            task's basename by default; the letter: the day's next unused a-z in the base,
#            so lexical order is submission order).  Advisories on stderr: no _RESULT:
#            line, a launcher variable that embeds flags, a positional deck after a
#            non-warmx binary.  --wait [T]: wait as below (default 1800 s); --force: drop
#            into a DEAD base (pre-load an inbox); --dry-run: print the choice, drop nothing.
#   wait     polls done/<name>.done (default 1800 s), then judges the two-signal rule: rc 0,
#            no line of the shared fatal-token set in the log, and the task's last verdict
#            line (`<TAG>_RESULT: <word>`, or `<TAG>_RESULT <label>: <word>`) not FAIL; a
#            task that passes those reads WITHHELD when that word is WITHHELD (out of the
#            gate's regime: nothing certified, nothing failed), and SKIP when it is SKIP
#            (a battery's rows not read), never PASS.
#   log      prints the task's log from done/, else from running/.
#   status   read-only report of each base (liveness, queue, running task, last five
#            results), or where NAME is.
#   job      writes worker_job.sh (worker_job.template.sh filled from the WARMX_WORKER_*
#            and WARMX_SCHED_* bindings; job name = the base's name) into BASE, outside the
#            repository; default BASE: the next WARMX_WORKER_PREFIX<n> under
#            WARMX_WORKER_ROOT.  Prints the submit command; runs it only with --submit.
#   selftest the client and a written job against a stub scheduler under ${TMPDIR:-/tmp}.
#
# Liveness, from worker.status (worker-queue.md): ALIVE-IDLE, ALIVE-BUSY or DEAD.  For a
# base holding worker_job.sh, when WARMX_SCHED_LIST reads, the job named after the base
# counts too: a waiting job is QUEUED, an absent or ended one DEAD.
# Exit: 0 done (submit: dropped; with a wait: two-signal PASS); 1 two-signal FAIL;
#       2 usage or precondition; 3 no live worker (nothing dropped) or NAME not found;
#       4 wait timeout (the task is pending, not failed); 5 two-signal WITHHELD or SKIP
#       (rc 0, a clean log, the last verdict word WITHHELD or SKIP: neither a PASS nor a
#       failure).
# Runs no scheduler command but the read-only WARMX_SCHED_LIST, except `job --submit`.
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd) || exit 2
SELF=$HERE/worker.sh
REPO=$(cd "$HERE/../../../.." && pwd -P) || exit 2
TEMPLATE=$HERE/worker_job.template.sh
JOB=worker_job.sh
STALE=90    # s: an idle heartbeat older than this is DEAD (the worker rewrites it each poll)
KEYS="WARMX_WORKER_ROOT WARMX_WORKER_PREFIX WARMX_WORKER_QUEUE WARMX_WORKER_NODES
      WARMX_WORKER_PPN WARMX_WORKER_WALLTIME WARMX_WORKER_IDLE_MAX WARMX_SCHED_DIALECT
      WARMX_SCHED_SUBMIT WARMX_SCHED_LIST WARMX_SCHED_NAME_COL WARMX_SCHED_STATE_COL
      WARMX_SCHED_RUNNING WARMX_SCHED_QUEUED"

usage() { sed -n '2,/^# Runs no scheduler/s/^# \{0,1\}//p' "$SELF"; }
die() { echo "worker.sh: $*" >&2; exit 2; }

# The solver-fatal token set is maintained in one place and sourced, never pasted:
# skill/warmx/reference/fatal-tokens.tsv -> skill/warmx/scripts/fatal_tokens.sh.  A failed
# source stops the client: an undefined warmx_fatal_lines would read every log as clean.
# The shared set anchors its located-refusal rows, so it
# no longer matches an unanchored mid-line ERROR: as a pasted pattern did (the reason of
# record: EXCEPTIONS in skill/warmx/scripts/gen_fatal_tokens.py).
_WARMX_FTPATH="$REPO/skill/warmx/scripts/fatal_tokens.sh"
# shellcheck source=../../../warmx/scripts/fatal_tokens.sh
. "$_WARMX_FTPATH" || { echo "worker.sh: cannot source $_WARMX_FTPATH" >&2; exit 2; }
type warmx_fatal_lines >/dev/null 2>&1 \
  || { echo "worker.sh: $_WARMX_FTPATH defines no warmx_fatal_lines" >&2; exit 2; }
# shellcheck source=../../../warmx/scripts/site_env.sh
. "$REPO/skill/warmx/scripts/site_env.sh" || die "cannot source site_env.sh"

need() {
  local k
  for k; do
    [ -n "${!k:-}" ] || die "$k is not set: export it or set it in the site file" \
      "(${WARMX_SITE_FILE:-none selected for this host}; keys:" \
      "skill/warmx/reference/site-template.env)"
  done
}
in_words() { case " $2 " in *" $1 "*) return 0 ;; esac; return 1; }

# ---------------------------------------------------------------- bases --
bases() { # fills BASES from the -w arguments, else from the bindings
  local d
  BASES=()
  if [ $# -gt 0 ]; then
    for d; do BASES+=("${d%/}"); done
  elif [ -n "${WARMX_WORKER_BASES:-}" ]; then
    read -r -a BASES <<< "$WARMX_WORKER_BASES"
  elif [ -n "${WARMX_WORKER_BASE:-}" ]; then
    BASES=("${WARMX_WORKER_BASE%/}")
  elif [ -n "${WARMX_WORKER_ROOT:-}" ] && [ -n "${WARMX_WORKER_PREFIX:-}" ]; then
    while IFS= read -r d; do [ -n "$d" ] && BASES+=("$d"); done < <(
      for d in "$WARMX_WORKER_ROOT/$WARMX_WORKER_PREFIX"*; do
        [ -d "$d/inbox" ] && printf '%s\n' "$d"
      done | sort -rV)
  fi
}
need_bases() {
  [ ${#BASES[@]} -gt 0 ] && return 0
  [ -n "${WARMX_WORKER_ROOT:-}" ] && [ -n "${WARMX_WORKER_PREFIX:-}" ] \
    && die "no worker base $WARMX_WORKER_ROOT/$WARMX_WORKER_PREFIX<n> holds inbox/:" \
           "write one with 'worker.sh job', or pass -w BASE"
  die "no worker base: pass -w BASE, or set WARMX_WORKER_ROOT and WARMX_WORKER_PREFIX" \
      "(the site file)"
}

# ------------------------------------------------------------ liveness --
SCHED_LOADED=0; SCHED_OK=1; SCHED_TEXT=
sched_load() { # reads the job listing once, in this shell
  [ $SCHED_LOADED -eq 0 ] || return 0
  SCHED_LOADED=1
  [ -n "${WARMX_SCHED_LIST:-}" ] || return 0
  case ${WARMX_SCHED_NAME_COL:-}:${WARMX_SCHED_STATE_COL:-} in
    *[!0-9:]*|:*|*:|0:*|*:0) return 0 ;;   # columns unknown: the listing is not read
  esac
  # the site's command is word-split and run without a shell, never evaluated
  # shellcheck disable=SC2086
  if SCHED_TEXT=$(timeout 60 $WARMX_SCHED_LIST 2>/dev/null); then SCHED_OK=0; fi
}
sched_state() { # <base> -> the state word of the job named after the base (a running
                # one first, then a waiting one, then any), "-" when the listing holds
                # none; status 1 when the scheduler is not read for it
  local b=$1
  [ -f "$b/$JOB" ] && [ $SCHED_OK -eq 0 ] || return 1
  printf '%s\n' "$SCHED_TEXT" | awk -v n="${b##*/}" -v nc="$WARMX_SCHED_NAME_COL" \
    -v sc="$WARMX_SCHED_STATE_COL" -v run="${WARMX_SCHED_RUNNING:-}" \
    -v que="${WARMX_SCHED_QUEUED:-}" '
    BEGIN { nr = split(run, R, " "); nq = split(que, Q, " ") }
    $nc == n {
      for (i = 1; i <= nr; i++) if ($sc == R[i]) { r = $sc; exit }
      for (i = 1; i <= nq; i++) if ($sc == Q[i]) q = $sc
      if (o == "") o = $sc
    }
    END { print (r != "" ? r : (q != "" ? q : (o != "" ? o : "-"))) }'
}

# liveness <base> -> "<VERDICT>\t<detail>", VERDICT in ALIVE-IDLE ALIVE-BUSY QUEUED DEAD.
# worker.status: an idle or up heartbeat is rewritten every poll, so one older than
# STALE is DEAD; "running X" is written once per task, so it is alive while running/X.sh
# exists, and between tasks while X's files move to done/ (running/X.rc, done/X.sh or
# done/X.done present, the status fresh); an idle-timeout exit or a STOP is DEAD.
liveness() {
  local base=$1 st txt age task v d s
  st=$base/worker.status
  if [ ! -f "$st" ]; then
    v=DEAD; d="no worker.status (worker never started here?)"
  else
    txt=$(cat "$st" 2>/dev/null)
    # a job written before the status was replaced by a rename rewrites it in place: an
    # empty read is taken again once
    [ -n "$txt" ] || { sleep 1; txt=$(cat "$st" 2>/dev/null); }
    age=$(( $(date +%s) - $(stat -c %Y "$st" 2>/dev/null || echo 0) ))
    case $txt in
      *"idle-timeout exit"*|*"stopped by STOP"*) v=DEAD; d=$txt ;;
      "running "*)
        task=$(printf '%s\n' "$txt" | awk '{print $2}')
        if [ -f "$base/running/$task.sh" ]; then v=ALIVE-BUSY; d=$txt
        elif { [ -f "$base/running/$task.rc" ] || [ -f "$base/done/$task.sh" ] \
               || [ -f "$base/done/$task.done" ]; } && [ "$age" -le $STALE ]; then
          # between tasks: the result is in done/ and the next heartbeat is not written yet
          v=ALIVE-IDLE; d="finished $task, next heartbeat pending (${age}s): $txt"
        else v=DEAD; d="STALE status (claims running $task but running/$task.sh is gone; ${age}s old): $txt"
        fi ;;
      "worker idle"*|"worker up"*)
        if [ "$age" -gt $STALE ]; then
          v=DEAD; d="status ${age}s old (idle heartbeat rewrites every poll): $txt"
        else v=ALIVE-IDLE; d=$txt
        fi ;;
      *) v=DEAD; d="unrecognized status (${age}s old): $txt" ;;
    esac
  fi
  if s=$(sched_state "$base"); then
    if [ "$s" = - ]; then
      v=DEAD; d="the scheduler lists no job ${base##*/}; $d"
    elif in_words "$s" "${WARMX_SCHED_QUEUED:-}"; then
      v=QUEUED; d="job ${base##*/} waits (scheduler state $s): tasks start when it starts"
    elif in_words "$s" "${WARMX_SCHED_RUNNING:-}"; then
      if [ ! -f "$st" ]; then v=ALIVE-IDLE; d="job running, worker.status not yet written"; fi
      d="$d [scheduler: $s]"
    else
      v=DEAD; d="job ${base##*/} in scheduler state $s; $d"
    fi
  fi
  printf '%s\t%s\n' "$v" "$d"
}

qcount() { # tasks queued and running in a base
  local n=0 f
  for f in "$1"/inbox/*.sh "$1"/running/*.sh; do [ -f "$f" ] && n=$((n + 1)); done
  echo $n
}

pick() { # the base a task goes to without -w; status 1 when none is live or queued
  local want b v q best= bq=
  for want in ALIVE QUEUED; do
    for b in ${BASES[@]+"${BASES[@]}"}; do
      [ -d "$b/inbox" ] && [ ! -f "$b/pinned_only" ] || continue
      v=$(liveness "$b"); v=${v%%$'\t'*}
      case $want:$v in ALIVE:ALIVE-*|QUEUED:QUEUED) ;; *) continue ;; esac
      q=$(qcount "$b")
      if [ -z "$best" ] || [ "$q" -lt "$bq" ]; then best=$b; bq=$q; fi
    done
    [ -n "$best" ] && { printf '%s\n' "$best"; return 0; }
  done
  return 1
}

resubmit_hint() { # print-only: a job is submitted by the user or on explicit approval
  local b=$1 f=
  if [ -f "$b/$JOB" ]; then f=$JOB
  else f=$(cd "$b" 2>/dev/null && ls ./*.pbs 2>/dev/null | head -n 1); f=${f#./}
  fi
  if [ -n "$f" ]; then
    echo "  resubmit (user-run or explicitly approved): cd $b; ${WARMX_SCHED_SUBMIT:-<submit command>} $f"
  else
    echo "  no job script in $b: write one with skill/stages/run/scripts/worker.sh job -w $b"
  fi
}

# --------------------------------------------------------- task results --
# A task's verdict line is its last `<TAG>_RESULT: <word>` line; a one-word label between
# the tag and the colon is admitted (`SEAMGATE_RESULT <label>: <word>`, the seam gate's
# form).  The verdict rule of the gates (validate/scripts/gate_common.sh gate_result()):
# PASS exits 0, FAIL non-zero, WITHHELD 0 with its word, which this client reports as its
# own status (exit 5), never as PASS.  debug/scripts/triage.sh reads the same line.
# The labelled form counts only with a verdict word after the colon, so a line such as
# `QNULL_RESULT <row> PASS: W=...` is not taken for the verdict; a body prints its own
# verdict line last.  SKIP (battery_lib.sh verdict(): rows the run could not read) is read
# like WITHHELD: rc 0, its own status, never PASS.
RES_RE='_RESULT(:| [^ :]+: *(PASS|FAIL|WITHHELD|INSTRUMENT-ERROR|SKIP)([^A-Z-]|$))'
res_line() { grep -aE "$RES_RE" "$1" 2>/dev/null | tail -n 1; }   # <log>
res_word() { printf '%s\n' "$1" | sed -nE 's/^.*_RESULT( [^ :]+)?: *([^ ]*).*$/\2/p'; }

signals() { # <done-dir> <name> -> "rc=N clean|FATAL <_RESULT line>"
  local dd=$1 n=$2 rc fatal res
  rc=$(cat "$dd/$n.rc" 2>/dev/null || echo '?')
  if [ -n "$(warmx_fatal_lines "$dd/$n.log")" ]; then fatal=FATAL; else fatal=clean; fi
  res=$(res_line "$dd/$n.log")
  echo "rc=$rc $fatal ${res:-(no _RESULT line)}"
}

verdict() { # <base> <name>: the two-signal reading; status 0 PASS, 1 FAIL, 5 WITHHELD
  local b=$1 n=$2 rc log res word fatal bad=0
  rc=$(cat "$b/done/$n.rc" 2>/dev/null || echo '?')
  log=$b/done/$n.log
  res=$(res_line "$log")
  word=$(res_word "$res")
  fatal=$(warmx_fatal_lines "$log" | head -n 3)
  [ "$rc" = 0 ] || bad=1
  [ -z "$fatal" ] || bad=1
  case $word in FAIL*) bad=1 ;; esac
  echo "done: $n  rc=$rc  fatal-grep=$([ -z "$fatal" ] && echo clean || echo FATAL)  ${res:-(no _RESULT line)}"
  [ -n "$fatal" ] && printf '%s\n' "$fatal" | sed 's/^/  fatal: /'
  echo "  log tail ($log):"
  tail -n 15 "$log" 2>/dev/null | sed 's/^/    /'
  if [ $bad -ne 0 ]; then echo "VERDICT: FAIL"; return 1; fi
  if [ "$word" = WITHHELD ]; then
    echo "VERDICT: WITHHELD (out of the gate's regime: nothing certified, nothing failed)"
    return 5
  fi
  if [ "$word" = SKIP ]; then
    echo "VERDICT: SKIP (rows the run could not read: nothing failed, not a pass)"
    return 5
  fi
  echo "VERDICT: PASS"
  return 0
}

locate() { # <name>: where the task is among BASES; status 1 when nowhere
  local n=$1 b found=1 pos tot
  for b in ${BASES[@]+"${BASES[@]}"}; do
    [ -d "$b/inbox" ] || continue
    if [ -f "$b/inbox/$n.sh" ]; then
      pos=$(LC_ALL=C ls "$b"/inbox/*.sh 2>/dev/null | awk -v f="$b/inbox/$n.sh" '$0 == f { print NR }')
      tot=$(ls "$b"/inbox/*.sh 2>/dev/null | wc -l)
      echo "$n: QUEUED in $b/inbox at position ${pos:-?} of $tot"; found=0
    fi
    if [ -f "$b/running/$n.sh" ]; then
      echo "$n: RUNNING in $b since $(stat -c %y "$b/running/$n.sh" 2>/dev/null | cut -d. -f1)"
      echo "  log tail:"; tail -n 5 "$b/running/$n.log" 2>/dev/null | sed 's/^/    /'; found=0
    fi
    if [ -f "$b/done/$n.done" ] || [ -f "$b/done/$n.rc" ]; then
      echo "$n: DONE in $b -- $(signals "$b/done" "$n")"; found=0
    fi
  done
  return $found
}

wait_task() { # <timeout> <name>: the two-signal verdict (0, 1, 5), or 4 at the timeout
  local to=$1 n=$2 start=$SECONDS b
  while :; do
    for b in ${BASES[@]+"${BASES[@]}"}; do
      if [ -f "$b/done/$n.done" ]; then echo "  base: $b"; verdict "$b" "$n"; return $?; fi
    done
    [ $((SECONDS - start)) -ge "$to" ] && break
    sleep "$POLL"
  done
  echo "TIMEOUT after ${to}s - task still pending (exit 4 = pending, not failed):"
  if b=$(locate "$n"); then printf '%s\n' "$b" | sed 's/^/  /'
  else echo "  $n: not in inbox/, running/ or done/ of ${BASES[*]}; check the worker"
  fi
  return 4
}

report() { # <base>: the read-only status block of one base
  local b=$1 lv v d age nq run rn dn s
  echo "== $b"
  if [ ! -d "$b/inbox" ]; then echo "   NOT A WORKER BASE (no inbox/)"; return; fi
  lv=$(liveness "$b"); v=${lv%%$'\t'*}; d=${lv#*$'\t'}
  if [ -f "$b/worker.status" ]; then
    age="$(( $(date +%s) - $(stat -c %Y "$b/worker.status") ))s"
  else age=-
  fi
  echo "   status ($age old): $d"
  echo "   verdict: $v"
  if s=$(sched_state "$b"); then
    [ "$s" = - ] && s="not listed"
    echo "   scheduler: job ${b##*/} $s"
  fi
  [ -f "$b/pinned_only" ] && echo "   pinned_only: takes a task only when -w names this base"
  nq=$(ls "$b"/inbox/*.sh 2>/dev/null | wc -l)
  echo "   inbox ($nq queued):"
  LC_ALL=C ls "$b"/inbox/*.sh 2>/dev/null | awk '{ printf "     %d. %s\n", NR, $0 }'
  run=$(ls "$b"/running/*.sh 2>/dev/null | head -n 1)
  if [ -n "$run" ]; then
    rn=$(basename "$run" .sh)
    echo "   running: $rn (log tail:)"
    tail -n 3 "$b/running/$rn.log" 2>/dev/null | sed 's/^/     /'
  else
    echo "   running: (none)"
  fi
  echo "   done (last 5):"
  for dn in $(ls -t "$b"/done/*.done 2>/dev/null | head -n 5); do
    rn=$(basename "$dn" .done)
    echo "     $rn  $(signals "$b/done" "$rn")"
  done
  if [ "$v" = DEAD ] && [ "$nq" -gt 0 ]; then
    echo "   *** $nq task(s) remain queued in a DEAD worker's inbox ***"
    resubmit_hint "$b" | sed 's/^ /  /'
  fi
}

# ----------------------------------------------------------- operations --
do_submit() {
  local wb= name= tag= wait=-1 force=0 dry=0 task= base= all b f lv verdict detail day L letter
  while [ $# -gt 0 ]; do
    case $1 in
      -w)        [ $# -ge 2 ] || die "submit: -w needs a base"; wb=$2; shift 2 ;;
      --name)    [ $# -ge 2 ] || die "submit: --name needs a value"; name=$2; shift 2 ;;
      --tag)     [ $# -ge 2 ] || die "submit: --tag needs a value"; tag=$2; shift 2 ;;
      --wait)    wait=1800
                 if [ $# -gt 1 ]; then case $2 in ''|*[!0-9]*) ;; *) wait=$2; shift ;; esac; fi
                 shift ;;
      --force)   force=1; shift ;;
      --dry-run) dry=1; shift ;;
      --selftest) selftest ;;
      -h|--help) usage; exit 0 ;;
      -*)        die "submit: unknown option $1" ;;
      *)         [ -z "$task" ] || die "submit: one task file only"; task=$1; shift ;;
    esac
  done
  [ -n "$task" ] || die "submit: no task file (see --help)"
  [ -s "$task" ] || die "submit: task file missing or empty: $task"
  [ -n "$name" ] && [ -n "$tag" ] && die "submit: --name and --tag are exclusive"
  sched_load
  bases
  all=(${BASES[@]+"${BASES[@]}"})
  if [ -n "$wb" ]; then
    base=${wb%/}
  else
    need_bases
    if base=$(pick); then :
    elif [ $force -eq 1 ] && [ ${#BASES[@]} -eq 1 ]; then base=${BASES[0]}
    else
      echo "worker.sh: no live or queued worker among the candidate bases - nothing submitted."
      for b in "${BASES[@]}"; do
        lv=$(liveness "$b")
        echo "  $b: ${lv%%$'\t'*}$([ -f "$b/pinned_only" ] && echo ' (pinned_only)') - ${lv#*$'\t'}"
      done
      echo "  start a worker (user-run or explicitly approved): skill/stages/run/scripts/worker.sh job"
      [ $force -eq 1 ] && echo "  --force names its base with -w when several bases are candidates"
      [ $dry -eq 1 ] && exit 0
      exit 3
    fi
  fi
  for f in inbox running done; do
    [ -d "$base/$f" ] || die "bad base (no $f/): $base"
  done

  # Task-body advisories (stderr, non-fatal); the contract is in worker-queue.md.
  grep -Eq "$RES_RE" "$task" || echo "ADVISORY: no '<TAG>_RESULT: <word>' line" \
    "(PASS, FAIL or WITHHELD) in $task - add one so the verdict is greppable" >&2
  grep -Eq '=["'\''][^"'\'']*mpirun[^"'\'']*[[:space:]]-' "$task" && echo "ADVISORY:" \
    "launcher variable assignment embeds flags (\"path --flags\") - keep it path-only," \
    "flags inline at the call" >&2
  grep -Eq 'warmx\.[[:alnum:]_]+[[:space:]]+[^-[:space:]][^[:space:]]*\.inp' "$task" && \
    echo "ADVISORY: positional deck after a non-'warmx' binary is silently ignored" \
      "- use -i <deck>" >&2

  if [ -n "$name" ]; then
    name=${name%.sh}
  else
    [ -n "$tag" ] || tag=$(basename "$task" .sh)
    day=$(date +%Y%m%d); letter=
    # a letter is used when any of the three directories holds it (one listing of the
    # three globs fails whenever one of them matches nothing, and would reuse the letter)
    for L in a b c d e f g h i j k l m n o p q r s t u v w x y z; do
      if ! compgen -G "$base/inbox/${day}${L}_*" >/dev/null \
         && ! compgen -G "$base/running/${day}${L}_*" >/dev/null \
         && ! compgen -G "$base/done/${day}${L}_*" >/dev/null; then
        letter=$L; break
      fi
    done
    [ -n "$letter" ] || die "all 26 letters of today are used in $base; pass --name"
    name=${day}${letter}_$tag
  fi
  case $name in ''|*/*|*[[:space:]]*) die "submit: unusable task name '$name'" ;; esac
  for b in "$base" ${all[@]+"${all[@]}"}; do
    for f in "inbox/$name.sh" "running/$name.sh" "done/$name.sh" "done/$name.done"; do
      [ -e "$b/$f" ] && die "name collision: $b/$f exists"
    done
  done

  lv=$(liveness "$base"); verdict=${lv%%$'\t'*}; detail=${lv#*$'\t'}
  if [ $dry -eq 1 ]; then
    echo "DRY-RUN (nothing dropped)"
    echo "  base    : $base"
    echo "  name    : $name"
    echo "  task    : $task"
    echo "  liveness: $verdict - $detail"
    [ "$verdict" = DEAD ] && resubmit_hint "$base"
    echo "  would run:"
    echo "    cp $task $base/inbox/.drop.$$.$name.tmp"
    echo "    mv $base/inbox/.drop.$$.$name.tmp $base/inbox/$name.sh"
    exit 0
  fi
  if [ "$verdict" = DEAD ] && [ $force -ne 1 ]; then
    echo "worker.sh: worker DEAD at $base - nothing submitted (a task placed now remains" \
         "queued indefinitely)."
    echo "  status: $detail"
    resubmit_hint "$base"
    exit 3
  fi

  # The atomic drop: the temporary name never matches the worker's inbox/*.sh, and mv
  # within one file system is an atomic rename.
  f=$base/inbox/.drop.$$.$name.tmp
  cp "$task" "$f" || die "cp into the inbox failed"
  mv "$f" "$base/inbox/$name.sh" || die "mv rename failed"
  echo "submitted: $base/inbox/$name.sh (worker: $verdict)"
  [ "$verdict" = QUEUED ] && echo "  the worker's job is waiting: the task starts when it starts"
  [ "$wait" -lt 0 ] && exit 0
  BASES=("$base")
  wait_task "$wait" "$name"
  exit $?
}

# parse_named <op> "$@": -w bases into WS, the positional words into ARGS
parse_named() {
  local op=$1; shift
  WS=(); ARGS=()
  while [ $# -gt 0 ]; do
    case $1 in
      -w)        [ $# -ge 2 ] || die "$op: -w needs a base"; WS+=("$2"); shift 2 ;;
      -h|--help) usage; exit 0 ;;
      -*)        die "$op: unknown option $1" ;;
      *)         ARGS+=("$1"); shift ;;
    esac
  done
  bases ${WS[@]+"${WS[@]}"}
}

do_wait() {
  local n to
  parse_named wait "$@"
  [ ${#ARGS[@]} -ge 1 ] && [ ${#ARGS[@]} -le 2 ] || die "wait: NAME [SECONDS]"
  n=${ARGS[0]%.sh}; to=${ARGS[1]:-1800}
  case $to in ''|*[!0-9]*) die "wait: SECONDS is a whole number" ;; esac
  need_bases
  wait_task "$to" "$n"
  exit $?
}

do_log() {
  local n b
  parse_named log "$@"
  [ ${#ARGS[@]} -eq 1 ] || die "log: NAME"
  n=${ARGS[0]%.sh}
  need_bases
  for b in "${BASES[@]}"; do
    [ -f "$b/done/$n.log" ] && { cat "$b/done/$n.log"; exit 0; }
  done
  for b in "${BASES[@]}"; do
    [ -f "$b/running/$n.log" ] && { echo "($n is running in $b)" >&2; cat "$b/running/$n.log"; exit 0; }
  done
  echo "worker.sh: no log of task '$n' in: ${BASES[*]}" >&2
  exit 3
}

do_status() {
  local b
  parse_named status "$@"
  [ ${#ARGS[@]} -le 1 ] || die "status: one NAME only"
  need_bases
  sched_load
  if [ ${#ARGS[@]} -eq 1 ]; then
    locate "${ARGS[0]%.sh}" && exit 0
    echo "worker.sh: task '${ARGS[0]%.sh}' not found in: ${BASES[*]}" >&2
    exit 3
  fi
  for b in "${BASES[@]}"; do report "$b"; done
  exit 0
}

do_job() {
  local wb= submit=0 base abs d n max=0 lv text dirs name k rc
  while [ $# -gt 0 ]; do
    case $1 in
      -w)        [ $# -ge 2 ] || die "job: -w needs a base"; wb=$2; shift 2 ;;
      --submit)  submit=1; shift ;;
      -h|--help) usage; exit 0 ;;
      *)         die "job: unknown argument $1" ;;
    esac
  done
  need WARMX_SCHED_DIALECT WARMX_WORKER_QUEUE WARMX_WORKER_NODES WARMX_WORKER_PPN \
       WARMX_WORKER_WALLTIME WARMX_WORKER_IDLE_MAX
  [ $submit -eq 1 ] && need WARMX_SCHED_SUBMIT
  for k in WARMX_WORKER_NODES WARMX_WORKER_PPN WARMX_WORKER_IDLE_MAX; do
    case ${!k} in *[!0-9]*) die "job: $k is not a whole number: ${!k}" ;; esac
  done
  for k in WARMX_WORKER_QUEUE WARMX_WORKER_WALLTIME; do
    case ${!k} in *[!A-Za-z0-9_.:-]*) die "job: $k holds a character a directive cannot carry: ${!k}" ;; esac
  done
  if [ -n "$wb" ]; then
    base=${wb%/}
  else
    need WARMX_WORKER_ROOT WARMX_WORKER_PREFIX
    for d in "$WARMX_WORKER_ROOT/$WARMX_WORKER_PREFIX"*; do
      n=${d##*/"$WARMX_WORKER_PREFIX"}
      case $n in ''|*[!0-9]*) continue ;; esac
      [ $((10#$n)) -gt $max ] && max=$((10#$n))
    done
    base=$WARMX_WORKER_ROOT/$WARMX_WORKER_PREFIX$((max + 1))
  fi
  abs=$(realpath -m -- "$base") || die "job: cannot resolve $base"
  case $abs in
    *[\'\"\\#[:space:]]*) die "job: a base path holds no quote, backslash, # or space: $abs" ;;
  esac
  case $abs/ in
    "$REPO"/*) die "job: $base lies inside the repository ($REPO); a worker base is task" \
                   "work and lives outside it (WARMX_WORKER_ROOT)" ;;
  esac
  if [ -d "$abs/inbox" ]; then
    sched_load
    lv=$(liveness "$abs")
    [ "${lv%%$'\t'*}" = DEAD ] || die "job: $abs holds a ${lv%%$'\t'*} worker" \
      "(${lv#*$'\t'}); a second job would share its inbox"
  fi
  name=${abs##*/}
  case $WARMX_SCHED_DIALECT in
    pbs|moab)
      dirs=$(printf '%s\n' "#PBS -S /bin/bash" "#PBS -N $name" "#PBS -q $WARMX_WORKER_QUEUE" \
        "#PBS -l nodes=$WARMX_WORKER_NODES:ppn=$WARMX_WORKER_PPN" \
        "#PBS -l walltime=$WARMX_WORKER_WALLTIME" "#PBS -j oe" "#PBS -o $abs/worker_job.out") ;;
    slurm)
      dirs=$(printf '%s\n' "#SBATCH --job-name=$name" "#SBATCH --partition=$WARMX_WORKER_QUEUE" \
        "#SBATCH --nodes=$WARMX_WORKER_NODES" "#SBATCH --ntasks-per-node=$WARMX_WORKER_PPN" \
        "#SBATCH --time=$WARMX_WORKER_WALLTIME" "#SBATCH --output=$abs/worker_job.out") ;;
    *) die "job: no worker directives for the dialect '$WARMX_SCHED_DIALECT' (pbs, moab, slurm)" ;;
  esac
  text=$(cat "$TEMPLATE") || die "job: cannot read $TEMPLATE"
  text=${text//@DIRECTIVES@/"$dirs"}
  text=${text//@BASE@/"$abs"}
  text=${text//@POLL@/"$POLL"}
  text=${text//@IDLE_MAX@/"$WARMX_WORKER_IDLE_MAX"}
  if grep -qE '@[A-Z_]+@' <<< "$text"; then
    die "job: the template holds a placeholder this writer does not fill:" \
        "$(grep -oE '@[A-Z_]+@' <<< "$text" | sort -u | tr '\n' ' ')"
  fi
  mkdir -p "$abs/inbox" "$abs/running" "$abs/done" || die "job: cannot create $abs"
  printf '%s\n' "$text" > "$abs/.$JOB.tmp" && mv "$abs/.$JOB.tmp" "$abs/$JOB" \
    && chmod +x "$abs/$JOB" || die "job: cannot write $abs/$JOB"
  echo "wrote $abs/$JOB (job $name: queue $WARMX_WORKER_QUEUE, nodes $WARMX_WORKER_NODES," \
       "ppn $WARMX_WORKER_PPN, walltime $WARMX_WORKER_WALLTIME, idle exit" \
       "${WARMX_WORKER_IDLE_MAX}s)"
  if [ $submit -eq 0 ]; then
    echo "submit (user-run or explicitly approved): cd $abs; ${WARMX_SCHED_SUBMIT:-<submit command>} $JOB"
    exit 0
  fi
  echo "submitting: cd $abs; $WARMX_SCHED_SUBMIT $JOB"
  # shellcheck disable=SC2086
  ( cd "$abs" && $WARMX_SCHED_SUBMIT "$JOB" ); rc=$?
  [ $rc -eq 0 ] && exit 0
  die "job: the submit command exited $rc"
}

# ------------------------------------------------------------- selftest --
# Writes jobs with the tracked template into a temporary root, runs three of them as the
# workers (a 1 s poll), and reads every operation against a stub scheduler: a listing
# file and a submit stub that records its call.  No queue command runs.  Every wait on a
# worker polls until its event or one shared deadline, ST_LIMIT seconds after the start,
# so a loaded node slows the selftest without failing it; the stub workers' idle limit
# lies beyond that deadline, except wk6's, whose idle exit is a case.
ST_PIDS=(); ST_DIR=; ST_LIMIT=240
st_cleanup() {
  local p
  for p in ${ST_PIDS[@]+"${ST_PIDS[@]}"}; do kill "$p" 2>/dev/null; done
  [ -n "$ST_DIR" ] && rm -rf "$ST_DIR"
}
selftest() {
  local T R fail=0 n day deadline=$((SECONDS + ST_LIMIT))
  T=$(mktemp -d "${TMPDIR:-/tmp}/worker_selftest.XXXXXX") \
    || { echo "SELFTEST FAIL (no temporary directory)"; exit 1; }
  ST_DIR=$T; R=$T/root
  trap st_cleanup EXIT
  mkdir -p "$T/bin" "$R"
  : > "$T/jobs.txt"
  printf '#!/bin/bash\ncat %q\n' "$T/jobs.txt" > "$T/bin/stub_jobs"
  printf '#!/bin/bash\necho "$PWD $*" >> %q\necho 4242.stub\n' "$T/submitted.txt" \
    > "$T/bin/stub_submit"
  chmod +x "$T/bin/stub_jobs" "$T/bin/stub_submit"
  printf '%s\n' "# the stub site of worker.sh selftest" "WARMX_SITE_HOSTS=" \
    "WARMX_SCHED_DIALECT=pbs" "WARMX_SCHED_SUBMIT=$T/bin/stub_submit" \
    "WARMX_SCHED_LIST=$T/bin/stub_jobs" "WARMX_SCHED_NAME_COL=1" "WARMX_SCHED_STATE_COL=2" \
    "WARMX_SCHED_RUNNING=R" "WARMX_SCHED_QUEUED='Q H'" "WARMX_WORKER_ROOT=$R" \
    "WARMX_WORKER_PREFIX=wk" "WARMX_WORKER_QUEUE=stubq" "WARMX_WORKER_NODES=1" \
    "WARMX_WORKER_PPN=2" "WARMX_WORKER_WALLTIME=00:10:00" \
    "WARMX_WORKER_IDLE_MAX=$((2 * ST_LIMIT + 120))" > "$T/site-stub.env"
  # the stub site alone: no binding of the caller's environment reaches the arms
  for n in $KEYS WARMX_WORKER_BASE WARMX_WORKER_BASES WARMX_SITE_FILE; do unset "$n"; done
  export WARMX_SITE_ENV=$T/site-stub.env WARMX_WORKER_POLL=1
  printf '%s\n' '#!/bin/bash' 'echo "mock pass arm"' 'echo "ST_RESULT: PASS"' 'exit 0' > "$T/pass.sh"
  printf '%s\n' '#!/bin/bash' 'echo "mock fail arm"' 'echo "ST_RESULT: FAIL"' 'exit 3' > "$T/fail.sh"
  # the verdict rule's third word: WITHHELD with rc 0 is its own status (5), in either
  # form of the verdict line; with a non-zero rc the task fails
  # (a later labelled line whose word sits before the colon is not a verdict line)
  printf '%s\n' '#!/bin/bash' 'echo "mock withheld arm"' \
    'echo "ST_RESULT: WITHHELD out of regime"' 'echo "QNULL_RESULT qnull4 PASS: W=1e-05"' \
    'exit 0' > "$T/held.sh"
  # the batteries' SKIP word (battery_lib.sh verdict()) is read like WITHHELD
  printf '%s\n' '#!/bin/bash' 'echo "ST_RESULT: SKIP (2 rows not read)"' 'exit 0' \
    > "$T/skip.sh"
  printf '%s\n' '#!/bin/bash' 'echo "ST_RESULT: PASS"' \
    'echo "SEAMGATE_RESULT leg: WITHHELD (out of regime)"' 'exit 0' > "$T/held_label.sh"
  printf '%s\n' '#!/bin/bash' 'echo "ST_RESULT: WITHHELD out of regime"' 'exit 1' \
    > "$T/held_rc.sh"
  # rc 0 and a PASS line, the only failure evidence a bare "STOP 1": it fails only when
  # the sourced fatal-token set is live in the two-signal read
  printf '%s\n' '#!/bin/bash' 'echo "mock stop arm"' 'echo "STOP 1"' 'echo "ST_RESULT: PASS"' \
    'exit 0' > "$T/stop.sh"
  expect() { [ "$3" -eq "$2" ] || { echo "SELFTEST: $1 exited $3 (want $2)"; fail=1; }; }
  has() { grep -qF -- "$2" "$3" 2>/dev/null || { echo "SELFTEST: $1 (no '$2' in $3)"; fail=1; }; }
  hasnt() { [ ! -e "$2" ] || { echo "SELFTEST: $1 ($2 exists)"; fail=1; }; }
  # the seconds left before the deadline (at least 1), and a poll of a condition to it
  st_left() { local l=$((deadline - SECONDS)); [ "$l" -gt 1 ] && echo "$l" || echo 1; }
  st_until() { # <what> <command ...>
    local what=$1; shift
    until "$@"; do
      [ "$SECONDS" -lt "$deadline" ] \
        || { echo "SELFTEST: $what (not within the selftest's ${ST_LIMIT} s)"; fail=1; return 1; }
      sleep 0.2
    done
  }
  st_started() { [ -f "$R/wk1/worker.status" ] && [ -f "$R/wk2/worker.status" ] \
    && [ -f "$R/wk6/worker.status" ]; }
  st_in() { grep -qF -- "$1" "$2" 2>/dev/null; }
  st_exited() {
    local p
    for p in ${ST_PIDS[@]+"${ST_PIDS[@]}"}; do kill -0 "$p" 2>/dev/null && return 1; done
    return 0
  }

  # the site loader: host patterns
  warmx_site_host_matches "$(uname -n)" || { echo "SELFTEST: this host's name does not match itself"; fail=1; }
  warmx_site_host_matches "no-such-host-*.invalid" && { echo "SELFTEST: a foreign pattern matches"; fail=1; }

  # the job writer: the next base, no submit without --submit, directives, refusals
  bash "$SELF" job > "$T/job1.out" 2>&1; expect "job (first base)" 0 $?
  has "job prints the submit command" "stub_submit $JOB" "$T/job1.out"
  hasnt "job submitted without --submit" "$T/submitted.txt"
  has "pbs directives" "#PBS -N wk1" "$R/wk1/$JOB"
  if grep -qE '@[A-Z_]+@' "$R/wk1/$JOB"; then echo "SELFTEST: a placeholder is left"; fail=1; fi
  bash -n "$R/wk1/$JOB" || { echo "SELFTEST: the written job does not parse"; fail=1; }
  if grep -qE '>[[:space:]]*worker\.status' "$R/wk1/$JOB"; then
    echo "SELFTEST: the job rewrites worker.status in place (a reader can see it empty)"; fail=1
  fi
  bash "$SELF" job --submit > "$T/job2.out" 2>&1; expect "job --submit (second base)" 0 $?
  has "the stub received the submit" "$R/wk2 $JOB" "$T/submitted.txt"
  WARMX_WORKER_IDLE_MAX=2 bash "$SELF" job -w "$R/wk6" > "$T/job3.out" 2>&1
  expect "job -w (idle limit from the environment)" 0 $?
  touch "$R/wk6/pinned_only"    # never chosen: it ends on its idle limit during the arms
  WARMX_SCHED_DIALECT=slurm bash "$SELF" job -w "$T/slurm1" > "$T/job4.out" 2>&1
  expect "job (slurm directives)" 0 $?
  has "slurm directives" "#SBATCH --job-name=slurm1" "$T/slurm1/$JOB"
  bash "$SELF" job -w "$REPO/skill/.worker_selftest_base" > "$T/job5.out" 2>&1
  expect "job inside the repository" 2 $?
  hasnt "a base was created inside the repository" "$REPO/skill/.worker_selftest_base"

  # two written jobs run as the workers; the scheduler lists them running
  printf '%s\n' 'wk1 R' 'wk2 R' 'wk6 R' > "$T/jobs.txt"
  for n in wk1 wk2 wk6; do bash "$R/$n/$JOB" > "$T/$n.out" 2>&1 & ST_PIDS+=($!); done
  st_until "the three workers start" st_started

  # the two-signal arms, the first through the worker_submit.sh path
  bash "$HERE/worker_submit.sh" -w "$R/wk1" --name st_a_pass --wait "$(st_left)" \
    "$T/pass.sh" > "$T/a.out" 2>&1; expect "PASS arm (worker_submit.sh)" 0 $?
  bash "$SELF" submit -w "$R/wk1" --name st_b_fail --wait "$(st_left)" "$T/fail.sh" \
    > "$T/b.out" 2>&1; expect "FAIL arm" 1 $?
  bash "$SELF" submit -w "$R/wk1" --name st_c_stop --wait "$(st_left)" "$T/stop.sh" \
    > "$T/c.out" 2>&1; expect "STOP-token arm (the sourced fatal-token set is not live)" 1 $?
  has "the STOP-token arm reads FATAL" "fatal-grep=FATAL" "$T/c.out"
  bash "$SELF" submit -w "$R/wk1" --name st_w_held --wait "$(st_left)" "$T/held.sh" \
    > "$T/w1.out" 2>&1; expect "WITHHELD arm" 5 $?
  has "the WITHHELD arm reads its own word" "VERDICT: WITHHELD" "$T/w1.out"
  bash "$SELF" submit -w "$R/wk1" --name st_w_label --wait "$(st_left)" \
    "$T/held_label.sh" > "$T/w2.out" 2>&1; expect "WITHHELD arm, labelled line last" 5 $?
  bash "$SELF" submit -w "$R/wk1" --name st_w_rc --wait "$(st_left)" "$T/held_rc.sh" \
    > "$T/w3.out" 2>&1; expect "WITHHELD arm with a non-zero rc" 1 $?
  has "a WITHHELD word with a non-zero rc reads FAIL" "VERDICT: FAIL" "$T/w3.out"
  bash "$SELF" submit -w "$R/wk1" --name st_w_skip --wait "$(st_left)" "$T/skip.sh" \
    > "$T/w4.out" 2>&1; expect "SKIP arm" 5 $?
  has "the SKIP arm reads its own word" "VERDICT: SKIP" "$T/w4.out"

  # the default choice: never a pinned_only base; the shortest queue before the newest
  touch "$R/wk1/pinned_only"
  bash "$SELF" submit --tag st_d --wait "$(st_left)" "$T/pass.sh" > "$T/d.out" 2>&1
  expect "default choice past a pinned_only base" 0 $?
  n=$(cd "$R/wk2/done" && ls ./*_st_d.done 2>/dev/null | head -n 1); n=${n#./}; n=${n%.done}
  [ -n "$n" ] || { echo "SELFTEST: the task did not go to wk2 (wk1 is pinned_only)"; fail=1; }
  day=${n:0:8}
  rm -f "$R/wk1/pinned_only"
  mkdir -p "$R/wk3/inbox" "$R/wk3/running" "$R/wk3/done"
  cp "$R/wk1/$JOB" "$R/wk3/$JOB"
  echo "worker idle 0s on stub, $(date)" > "$R/wk3/worker.status"
  cp "$T/pass.sh" "$R/wk3/inbox/q1.sh"; cp "$T/pass.sh" "$R/wk3/inbox/q2.sh"
  printf '%s\n' 'wk1 R' 'wk2 R' 'wk3 R' 'wk6 R' > "$T/jobs.txt"
  bash "$SELF" submit --dry-run --tag st_e "$T/pass.sh" > "$T/e.out" 2>&1
  expect "dry run of the default choice" 0 $?
  has "the shortest queue before the newest base" "base    : $R/wk2" "$T/e.out"
  # st_d took letter a of its day and lies in done/ alone; read where both name one day
  if st_in "name    : ${day:-none}" "$T/e.out"; then
    has "a day letter used in done/ alone is not given again" "name    : ${day}b_st_e" \
      "$T/e.out"
  else
    echo "SELFTEST: note: the day changed between two submissions; the day-letter case is not read"
  fi

  # scheduler states: a waiting job is QUEUED (before an ended one of the same name) and
  # takes a task when none is live; a job the listing lacks is DEAD whatever worker.status
  # says; without the listing, the file decides
  mkdir -p "$R/wk4/inbox" "$R/wk4/running" "$R/wk4/done" "$R/wk5/inbox" "$R/wk5/running" \
    "$R/wk5/done"
  cp "$R/wk1/$JOB" "$R/wk4/$JOB"; cp "$R/wk1/$JOB" "$R/wk5/$JOB"
  printf '%s\n' 'wk1 R' 'wk2 R' 'wk3 R' 'wk4 C' 'wk4 Q' 'wk6 R' > "$T/jobs.txt"
  bash "$SELF" status -w "$R/wk4" > "$T/f.out" 2>&1; expect "status of a waiting job" 0 $?
  has "a waiting job reads QUEUED" "verdict: QUEUED" "$T/f.out"
  WARMX_WORKER_BASES="$R/wk4" bash "$SELF" submit --dry-run --tag st_f "$T/pass.sh" \
    > "$T/f2.out" 2>&1; expect "dry run into the only, queued base" 0 $?
  has "a queued base takes a task when none is live" "liveness: QUEUED" "$T/f2.out"
  # between tasks: a status that still names a task whose result is in done/ is live while
  # it is fresh, and stale once it is older than the heartbeat limit or has no result
  mkdir -p "$R/wk7/inbox" "$R/wk7/running" "$R/wk7/done"
  echo "running yy since $(date) on stub" > "$R/wk7/worker.status"; : > "$R/wk7/done/yy.done"
  WARMX_SCHED_LIST= bash "$SELF" status -w "$R/wk7" > "$T/m.out" 2>&1
  has "a worker between two tasks is live" "verdict: ALIVE-IDLE" "$T/m.out"
  # the result moves to done/ before done/X.done is written: live through the move
  rm -f "$R/wk7/done/yy.done"; : > "$R/wk7/running/yy.rc"
  WARMX_SCHED_LIST= bash "$SELF" status -w "$R/wk7" > "$T/m4.out" 2>&1
  has "a worker moving its result is live" "verdict: ALIVE-IDLE" "$T/m4.out"
  mv "$R/wk7/running/yy.rc" "$R/wk7/done/"; : > "$R/wk7/done/yy.sh"
  WARMX_SCHED_LIST= bash "$SELF" status -w "$R/wk7" > "$T/m5.out" 2>&1
  has "a worker whose result is moved, not yet marked, is live" "verdict: ALIVE-IDLE" \
    "$T/m5.out"
  touch -d '-200 seconds' "$R/wk7/worker.status"
  WARMX_SCHED_LIST= bash "$SELF" status -w "$R/wk7" > "$T/m2.out" 2>&1
  has "an old status that names a finished task is stale" "verdict: DEAD" "$T/m2.out"
  echo "running xx since $(date) on stub" > "$R/wk7/worker.status"
  WARMX_SCHED_LIST= bash "$SELF" status -w "$R/wk7" > "$T/m3.out" 2>&1
  has "a status that names a task with no result is stale" "verdict: DEAD" "$T/m3.out"
  rm -rf "$R/wk7"
  echo "running zz since $(date) on stub" > "$R/wk5/worker.status"; : > "$R/wk5/running/zz.sh"
  bash "$SELF" submit -w "$R/wk5" --name st_g "$T/pass.sh" > "$T/g.out" 2>&1
  expect "submit to a base whose job is gone" 3 $?
  hasnt "a task was dropped into a DEAD base" "$R/wk5/inbox/st_g.sh"
  has "the refusal prints the resubmit command" "stub_submit $JOB" "$T/g.out"
  WARMX_SCHED_LIST= bash "$SELF" status -w "$R/wk5" > "$T/g2.out" 2>&1
  has "without the listing the status file alone reads" "verdict: ALIVE-BUSY" "$T/g2.out"

  # locate, log, wait, the report, the timeout, through both entry points
  bash "$HERE/worker_status.sh" st_b_fail > "$T/h.out" 2>&1
  expect "locate (worker_status.sh)" 0 $?
  has "the located FAIL arm" "rc=3" "$T/h.out"
  bash "$SELF" status st_missing > /dev/null 2>&1; expect "locate a missing task" 3 $?
  bash "$SELF" log st_a_pass > "$T/i.out" 2>&1; expect "log" 0 $?
  has "the log of the PASS arm" "mock pass arm" "$T/i.out"
  bash "$SELF" wait "${n:-none}" 5 > "$T/j.out" 2>&1; expect "wait on a finished task" 0 $?
  bash "$SELF" wait q1 1 > "$T/j2.out" 2>&1; expect "wait on a task no worker takes" 4 $?
  has "the timeout states the queue position" "QUEUED in $R/wk3/inbox at position 1" "$T/j2.out"
  bash "$SELF" status > "$T/k.out" 2>&1; expect "status of every base" 0 $?
  has "the report covers each base" "== $R/wk1" "$T/k.out"
  has "the report reads the scheduler" "scheduler: job wk2 R" "$T/k.out"

  # the worker's own exits: STOP between tasks, and the idle limit
  touch "$R/wk1/inbox/STOP"
  st_until "STOP ends the worker" st_in "stopped by STOP" "$R/wk1/worker.status"
  st_until "the idle limit ends the worker" st_in "idle-timeout exit" "$R/wk6/worker.status"
  bash "$SELF" status -w "$R/wk1" > "$T/l.out" 2>&1
  has "a stopped worker reads DEAD" "verdict: DEAD" "$T/l.out"

  touch "$R/wk2/inbox/STOP"
  st_until "every worker exits" st_exited
  if [ $fail -eq 0 ]; then echo "SELFTEST PASS"; else echo "SELFTEST FAIL"; fi
  exit $fail
}

# ------------------------------------------------------------- dispatch --
case ${1:-} in
  selftest|--selftest) selftest ;;
  -h|--help|help) usage; exit 0 ;;
esac
warmx_site_load $KEYS || exit 2
POLL=${WARMX_WORKER_POLL:-10}
case $POLL in ''|*[!0-9]*|0) die "WARMX_WORKER_POLL is a positive whole number: $POLL" ;; esac
op=${1:-}
[ $# -gt 0 ] && shift
case $op in
  submit) do_submit "$@" ;;
  wait)   do_wait "$@" ;;
  log)    do_log "$@" ;;
  status) do_status "$@" ;;
  job)    do_job "$@" ;;
  *)      usage >&2; exit 2 ;;
esac
