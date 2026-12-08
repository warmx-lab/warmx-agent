#!/usr/bin/env bash
#
# triage.sh - one-shot evidence bundle for debugging a WARM-X run.
#
# Usage:
#   triage.sh <run_dir> [-t <worker_base>/done/<name>.log]
#   triage.sh -h | --help
#
# Reads a run directory and prints, in order:
#   RUN STATE       - which key files are present/absent, the run log, the exit
#                     marker and the run state of check-run/scripts/run_state.py
#                     (the one rule: which log, a fatal line first, the engine's
#                     completion line, the in-flight age)
#   PROGRESS        - last history.out records + the binding (largest-CFL) direction
#   STABILITY       - history.out maxima monotonic-growth heuristic (divergence sniff)
#   LOG SCAN        - the run log's error/warning tail
#   EFFECTIVE PARAMS- params.out values that DIFFER from what warmx.inp sets,
#                     plus a DECK-NOT-READ heuristic (mass-DEFAULT => deck ignored)
#   DECOMPOSITION   - dims.out against the deck's layout regime, judged by
#                     run/scripts/launch_check.py (the one decomposition rule)
#   NODE/PLACEMENT  - THIS host's load average / cores / other-user CPU, plus
#                     PBS placement (qstat -n1) when available - the Class-5
#                     environmental-fault signals (co-scheduling, orphan load)
#   INVARIANTS      - check_dims.py (always) + check_outputs.py (only if complete)
#   CHECKPOINT FRAMES - header.<ext>/vel.<ext> pairing + declared-vs-actual
#                     payload size (only if the run wrote any)
#   IONO/AMR        - the ion history / transport-CFL columns of history.out and
#                     the amr_track.out regrid log (only when the run wrote them)
#   WORKER TASK     - only with -t: two-signal verdict on a worker done/<name>.log
#                     (PASS, FAIL, or WITHHELD or SKIP for a clean task whose last
#                     verdict word is that word, the worker client's exit 5)
#   CLASSIFICATION  - suggested case-level vs code-level + the recommended next step
#
# -t <log> points at a worker-queue result log (done/<name>.log); triage derives its
#   .rc/.done/.sh siblings and applies the two-signal rule (see the worker-queue
#   reference under run/reference/). Feature outputs (the ion columns of
#   history.out, amr_track.out) are reported only when the run wrote them.
#
# STRICTLY READ-ONLY: it never creates, edits, or deletes anything in the run dir.
# It reuses the sibling tools (case-setup/check_dims.py, check-run/run_state.py,
# check-run/check_outputs.py) by invocation rather than re-implementing their
# rules; for the live tail see check-run/scripts/run_health.sh -f.
#
# Examples:
#   bash skill/stages/debug/scripts/triage.sh <run_dir>
#   bash skill/stages/debug/scripts/triage.sh <run_dir> -t <worker_base>/done/<name>.log
#
# Exit: 0 = report produced; 2 = usage / not a directory. Coreutils + awk +
# python3 (standard library, 3.6 or later; without it the run state reads
# "not determined"); ps/qstat are optional (NODE/PLACEMENT prints '?' / a
# fallback line without them).

set -u

# Print the leading comment block (line 2 onward) as help.
usage() { awk 'NR>=2 && /^#/ {print; next} NR>=2 {exit}' "$0"; }

RUN=""; WLOG=""
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    -t) shift; WLOG="${1-}"
        [ -n "$WLOG" ] || { echo "triage.sh: -t needs a path to done/<name>.log" >&2; exit 2; } ;;
    -*) echo "triage.sh: unknown flag: $1" >&2; usage >&2; exit 2 ;;
    *) if [ -z "$RUN" ]; then RUN="$1"
       else echo "triage.sh: unexpected extra argument: $1" >&2; exit 2; fi ;;
  esac
  shift
done
if [ -z "$RUN" ]; then
  echo "triage.sh: missing <run_dir>" >&2; usage >&2; exit 2
fi
if [ ! -d "$RUN" ]; then
  echo "triage.sh: not a directory: $RUN" >&2
  exit 2
fi

# Resolve sibling scripts relative to THIS file (stages/debug/scripts/..).
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAGES="$(cd "$SELF_DIR/../.." && pwd)"
SKILL="$(cd "$STAGES/.." && pwd)"
CHECK_DIMS="$STAGES/case-setup/scripts/check_dims.py"
CHECK_OUT="$STAGES/check-run/scripts/check_outputs.py"
RUN_HEALTH="$STAGES/check-run/scripts/run_health.sh"
RUN_STATE="$STAGES/check-run/scripts/run_state.py"

# The solver-fatal token set is one table (skill/warmx/reference/fatal-tokens.tsv),
# generated into this sourced fragment by gen_fatal_tokens.py and never pasted
# inline.  Here it selects the located line quoted under CLASSIFICATION; whether
# a fatal line ends the run is the run state's rule (run_state.py).
# DECLARED NARROWING: the set anchors its located-refusal rows, so it
# no longer matches an unanchored mid-line ERROR: (an earlier inline literal
# did); the reason and its measurement are the EXCEPTIONS table of
# skill/warmx/scripts/gen_fatal_tokens.py.
# shellcheck source=../../../warmx/scripts/fatal_tokens.sh
. "$SKILL/warmx/scripts/fatal_tokens.sh" \
  || { echo "triage.sh: cannot source $SKILL/warmx/scripts/fatal_tokens.sh" >&2; exit 2; }

HIST="$RUN/history.out"
DIMS="$RUN/dims.out"; PARAMS="$RUN/params.out"; INP="$RUN/warmx.inp"

hdr() { echo; echo "=== $1 ==============================================="; }

# history.out (issue #291) is ONE step-indexed table: a '#' header row names
# every column, its data rows follow, and a leg whose deck class changes the
# column set opens a new segment with its own header.  Every read below
# addresses columns BY NAME against the header that governs the row.
# A header row is the '#' row whose first two names are `nt` and `time` (the
# signature hist_table.py reads): every table row carries those two columns, so
# any other '#' row is a plain comment and leaves the governing header in place.
hist_has() { # hist_has <file> <name>: rc 0 when some header names the column
  awk -v want="$2" '
    /^[ \t]*#/ { line=$0; sub(/^[ \t]*#/, "", line); n=split(line, h, " ")
                 if (n < 2 || h[1] != "nt" || h[2] != "time") next
                 for (i=1; i<=n; i++) if (h[i] == want) { found=1; exit } }
    END { exit found ? 0 : 1 }' "$1" 2>/dev/null
}
hist_pick() { # hist_pick <file> <ntail> <col,col,...>: the named columns of the
              # last <ntail> rows whose own segment carries every one of them
  awk -v want="$3" -v ntail="$2" '
    BEGIN { nw = split(want, w, ",") }
    /^[ \t]*#/ {
      line = $0; sub(/^[ \t]*#/, "", line); nh = split(line, h, " ")
      if (nh < 2 || h[1] != "nt" || h[2] != "time") next
      for (k in cidx) delete cidx[k]
      for (i = 1; i <= nh; i++) cidx[h[i]] = i
      ok = 1
      for (k = 1; k <= nw; k++) if (!(w[k] in cidx)) ok = 0
      next
    }
    NF == 0 { next }
    ok { s = ""
         for (k = 1; k <= nw; k++) s = s "  " sprintf("%12s", $cidx[w[k]])
         buf[++nr] = s }
    END { i = nr - ntail + 1; if (i < 1) i = 1
          for (; i <= nr; i++) print buf[i] }' "$1" 2>/dev/null
}

# The run state is one rule, check-run/scripts/run_state.py (which log, the
# engine, the engine's completion line, a fatal line first, the in-flight age),
# read here once through its `state` lines and worded; this script decides no
# state itself.  Without the library (no python3, the file absent, an error)
# the state is "not determined", nothing is classified by it, and every
# display below still runs on run.log where one exists.
RS_OUT=""; RS_WHY=""
if [ ! -f "$RUN_STATE" ]; then
  RS_WHY="$RUN_STATE not found"
elif ! command -v python3 >/dev/null 2>&1; then
  RS_WHY="no python3 on PATH"
else
  RS_OUT=$(python3 "$RUN_STATE" state "$RUN" 2>&1)
fi
rs_get() { printf '%s\n' "$RS_OUT" | awk -F'\t' -v k="$1" '$1==k{v=$2; exit} END{if (v != "-") print v}'; }
# STATE is the state every branch below acts on and the RUN STATE line prints,
# so a reader that acted on another state than the library's would say so.
RS_STATE=$(rs_get state)
STATE=$RS_STATE
case "$STATE" in
  complete|terminated|in_flight|stopped|no_log) ;;
  *) STATE=""
     [ -n "$RS_WHY" ] || RS_WHY=$(printf '%s\n' "$RS_OUT" | grep -v "$(printf '\t')" | grep -v '^$' | tail -1)
     RS_WHY=${RS_WHY:-run_state.py printed no state line} ;;
esac
ENGINE=""; LOG=""; LOG_SRC=""; LOG_AGE_S=""; LOG_EMPTY=""; COMPL=""; COMPL_NO=""; WORDS=""
if [ -n "$STATE" ]; then
  ENGINE=$(rs_get engine); LOG=$(rs_get log); LOG_SRC=$(rs_get log_source)
  LOG_AGE_S=$(rs_get log_age_s); LOG_AGE_S=${LOG_AGE_S%%.*}
  LOG_EMPTY=$(rs_get log_empty)
  COMPL=$(rs_get completion); COMPL_NO=$(rs_get completion_line_no)
  WORDS=$(rs_get words); WORDS=${WORDS#"$RS_STATE: "}
elif [ -f "$RUN/run.log" ]; then
  LOG="$RUN/run.log"          # the displays' log only; no state is read from it
fi
LOGN="run log"; [ -n "$LOG" ] && LOGN=$(basename "$LOG")
# ---------------------------------------------------------------- RUN STATE ---
hdr "RUN STATE  ($RUN)"
MESH=""; [ -f "$RUN/grid.inp" ] && MESH="$RUN/grid.inp"
for f in warmx.inp grid.dat grid.inp history.out \
         dims.out params.out run.log cpu_time.out; do
  if [ -f "$RUN/$f" ]; then
    printf '  [present] %-14s %8s bytes\n' "$f" "$(wc -c < "$RUN/$f" | tr -d ' ')"
  elif [ "$f" = cpu_time.out ] && [ "$ENGINE" = patch ]; then
    printf '  [not written] %s (the patch engine, i_amr=1, writes none)\n' "$f"
  else
    printf '  [MISSING] %s\n' "$f"
  fi
done
# Feature outputs: list only when present (no [MISSING] noise for off features).
# The per-record scalar diagnostics are columns of history.out; these are the
# files that stay separate because they are not one scalar row per record --
# event logs, per-level profiles and the regrid telemetry.
for f in amr_track.out ipot_cap.out ipot_resid.out iono_wprof.out; do
  [ -f "$RUN/$f" ] && printf '  [present] %-14s %8s bytes\n' "$f" "$(wc -c < "$RUN/$f" | tr -d ' ')"
done
NROWS=0
# grep -c prints "0" but EXITS 1 on no match; capture the count, ignore the status.
[ -f "$HIST" ] && NROWS=$(grep -cvE '^\s*(#|$)' "$HIST" 2>/dev/null)
NROWS=${NROWS:-0}
# The exit marker words the library's state; it reads no line to decide one.
case "$STATE" in
  complete)
    if [ "$COMPL" = "AMR run complete." ]; then
      EXIT_MARK="COMPLETED - AMR run complete. (the patch engine's completion line; it writes no cpu_time.out)"
    else
      EXIT_MARK="COMPLETED - $(awk -v n="$COMPL_NO" 'NR == n { print; exit }' "$LOG" 2>/dev/null | tr -s ' ')"
    fi ;;
  terminated)
    EXIT_MARK="TERMINATED - solver-fatal line(s) in $LOGN (see LOG SCAN)" ;;
  stopped)
    # an empty log infers no external stop: the run state's own reading
    if [ "$LOG_EMPTY" = 1 ]; then
      EXIT_MARK="STOPPED - no completion and no fatal line; $LOGN is empty (the solver's output went to another file, or the run stopped before any reached $LOGN)"
    else
      EXIT_MARK="STOPPED - no completion and no fatal line; $LOGN last written $(( ${LOG_AGE_S:-0} / 3600 )) h $(( ${LOG_AGE_S:-0} % 3600 / 60 )) min ago (a wall-clock limit or a stop by hand)"
    fi ;;
  in_flight)
    if [ "$ENGINE" = patch ]; then
      EXIT_MARK="no completion marker: the patch engine (i_amr=1) ends with 'AMR run complete.' (still running, or terminated before finishing)"
    else
      EXIT_MARK="no completion marker (still running, or terminated before finishing)"
    fi ;;
  no_log)
    EXIT_MARK="no run log (the manifest's outputs.stdout, run.log or a scheduler segment log)" ;;
  *)
    EXIT_MARK="not determined (the run state below)" ;;
esac
# the first located line of a stop: a forest's own refusal or engine-defect line
# (amr_stop.f, amr_driver.f guards, 'AMR BUG'), else the first fatal line
LOCATED=""
if [ "$STATE" = terminated ] && [ -f "$LOG" ]; then
  LOCATED=$(grep -a -m1 -E 'AMR BUG|^[^A-Za-z]*ERROR:' "$LOG" 2>/dev/null | tr -s ' ')
  [ -z "$LOCATED" ] && LOCATED=$(warmx_fatal_lines "$LOG" | head -1)
fi
echo "  ---"
printf '  history.out records: %s\n' "$NROWS"
if [ -n "$LOG" ]; then
  printf '  run log            : %s (%s)\n' "$LOG" "${LOG_SRC:-not read by the run state}"
else
  printf '  run log            : none found\n'
fi
printf '  exit marker        : %s\n' "$EXIT_MARK"
if [ -n "$STATE" ]; then
  printf '  run state          : %s: %s\n' "$STATE" "$WORDS"
else
  printf '  run state          : not determined (%s)\n' "$RS_WHY"
fi

# ----------------------------------------------------------------- PROGRESS ---
hdr "PROGRESS"
if [ "$NROWS" -eq 0 ]; then
  echo "  no history.out records -> the solver did not advance a single step."
  echo "  (won't-start class: gate refusal / missing grid.dat|warmx.inp / dims / MPI)"
else
  echo "  last history.out records (nt time dt cfl_x cfl_y cfl_z cfl_vis):"
  hist_pick "$HIST" 6 nt,time,dt,cfl_x,cfl_y,cfl_z,cfl_vis | sed 's/^/    /'
  hist_pick "$HIST" 1000000 cfl_x,cfl_y,cfl_z |
    awk '{ n++; cx=$1+0; cy=$2+0; cz=$3+0;
           if(cx>mx)mx=cx; if(cy>my)my=cy; if(cz>mz)mz=cz; }
         END{ if(n==0) exit;
           d="cfl_x"; v=mx; if(my>v){d="cfl_y";v=my} if(mz>v){d="cfl_z";v=mz}
           printf "  max over run: cfl_x=%.3g cfl_y=%.3g cfl_z=%.3g\n", mx,my,mz;
           printf "  largest column: %s (=%.3g); read the step columns by the step rule of the stepping class (check-run SKILL.md, Step rule)\n", d,v; }'
fi

# ---------------------------------------------------------------- STABILITY ---
hdr "STABILITY  (monotonic-growth over last ~10 samples)"
# The maxima are named columns of the one history table, so the scan is given
# the group it should read and reports the column NAME that is growing.
growth_scan() {
  local f="$1" lbl="$2" cols="$3"
  if [ ! -f "$f" ]; then echo "  $lbl: not found"; return; fi
  hist_pick "$f" 1000000 "$cols" | awk -v W=10 -v lbl="$lbl" -v want="$cols" '
    BEGIN{ nw=split(want, w, ",") }
    tolower($0) ~ /nan|inf/ { nan=1 }
    { nr++; for(j=1;j<=nw;j++) v[nr,j]=$j+0 }
    END{
      if(nr==0){ printf "  %s: no data rows\n", lbl; exit }
      s=nr-W+1; if(s<1)s=1; win=nr-s+1; flag="";
      for(j=1;j<=nw;j++){
        inc=0; tot=0; a=v[s,j]; b=v[nr,j];
        for(i=s+1;i<=nr;i++){ tot++; if(v[i,j]>v[i-1,j]) inc++ }
        aa=(a<0?-a:a); bb=(b<0?-b:b);
        fac=(aa>0? bb/aa : (bb>0?1e9:1));
        if((tot>0 && inc>=tot-1 && fac>2) || fac>10)
          flag=flag sprintf(" %s(x%.2g)", w[j], fac);
      }
      pre=(nan? "NaN/Inf SEEN; " : "");
      if(flag!="") printf "  %s: %sGROWING over last %d samples ->%s  [divergence suspect]\n", lbl, pre, win, flag;
      else         printf "  %s: %sbounded / decaying over last %d samples (no unbounded growth)\n", lbl, pre, win;
    }'
}
growth_scan "$HIST" "velocity/pressure maxima" u_max,v_max,w_max,p_max
growth_scan "$HIST" "thermodynamic maxima" rho_max,T_max,et_max

# ------------------------------------------------------------------ LOG SCAN ---
hdr "LOG SCAN  ($LOGN error/warning tail)"
if [ -n "$LOG" ] && [ -f "$LOG" ]; then
  hits=$(grep -inE 'error|warn|nan|abort|fatal|fail|not found|signal' "$LOG" 2>/dev/null | tail -12)
  if [ -n "$hits" ]; then echo "$hits" | sed 's/^/  /'
  else echo "  no error/warn/nan lines in $LOGN."; fi
else
  echo "  no run log found (the manifest's outputs.stdout, run.log or a scheduler segment log; or the run never launched)."
fi

# ----------------------------------------------------------- EFFECTIVE PARAMS ---
DECK_NOT_READ=0; DNR_N=0; DNR_M=0
hdr "EFFECTIVE PARAMS  (params.out differs from warmx.inp)"
if [ -f "$PARAMS" ] && [ -f "$INP" ]; then
  # params.out line: ' <name>  <value>  [DEFAULT] [RESOLVED]' (issue #301: DEFAULT = the
  # deck did not carry the keyword; RESOLVED = the solver set the value in force at run
  # time; independent tags).  warmx.inp line: '<name> <val> # ...'.
  awk '
    FNR==NR {                                   # first file: params.out
      if($0 ~ /^[[:space:]]*#/ || NF<2) next;
      val=$2; gsub(/[dD]/,"e",val);
      tag=""; for(f=3;f<=NF;f++){ if($f=="DEFAULT") tag=tag" DEFAULT"; if($f=="RESOLVED") tag=tag" RESOLVED" }
      pv[$1]=val+0; praw[$1]=$2; pdef[$1]=tag; next
    }
    {                                           # second file: warmx.inp
      if($0 ~ /^[[:space:]]*#/ || NF<2) next;
      k=$1; w=$2;
      if(w !~ /^[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eEdD][+-]?[0-9]+)?$/) next;
      if(!(k in pv)) next;
      wc=w; gsub(/[dD]/,"e",wc); wv=wc+0;
      d=pv[k]-wv; if(d<0)d=-d; sc=(pv[k]<0?-pv[k]:pv[k]); if(sc<1)sc=1;
      if(d/sc > 1e-6){
        printf "  %-16s warmx.inp=%-14s params.out=%s%s   <-- OVERRIDDEN\n", k, w, praw[k], pdef[k];
        any=1;
      }
    }
    END{ if(!any) print "  (no overrides: every numeric warmx.inp key matches params.out)"; }' \
    "$PARAMS" "$INP"
  echo "  interpret: a row tagged RESOLVED is a value the solver derived at run time"
  echo "             (normalized, snapped to a node, or taken from the mesh) - expected;"
  echo "             an untagged override = a silent default overwrite (case-level);"
  echo "             a legal keyword ignored/mis-parsed = code-level (check_inputs.f)."
  # DECK-NOT-READ heuristic: of the keys the deck actually sets, how many came out
  # DEFAULT? A deck that was read leaves its own keys non-DEFAULT; mass-DEFAULT means
  # the deck was ignored (positional arg w/ a non-'warmx' binary, blank-line scan
  # truncation, or wrong cwd).
  read -r DNR_N DNR_M < <(awk '
    FNR==NR {                                   # params.out
      if($0 ~ /^[[:space:]]*#/ || NF<2) next;
      seen[$1]=1; isdef[$1]=0; for(f=3;f<=NF;f++) if($f=="DEFAULT") isdef[$1]=1; next
    }
    {                                           # warmx.inp
      if($0 ~ /^[[:space:]]*#/ || NF<2) next;
      k=$1; if(k in counted) next; counted[k]=1;
      if(k in seen){ m++; if(isdef[k]) n++ }
    }
    END{ printf "%d %d\n", n+0, m+0 }' "$PARAMS" "$INP")
  DNR_N=${DNR_N:-0}; DNR_M=${DNR_M:-0}
  if [ "$DNR_M" -ge 5 ] && [ $(( DNR_N * 100 )) -ge $(( DNR_M * 80 )) ]; then
    DECK_NOT_READ=1
    echo "  ---"
    echo "  DECK NOT READ?  $DNR_N/$DNR_M deck keys came out DEFAULT - classic causes:"
    echo "    positional deck with a binary not named 'warmx' (always -i <deck>);"
    echo "    a blank line terminating the deck scan; wrong cwd."
  fi
else
  echo "  need BOTH params.out and warmx.inp; one is missing - skipped."
fi

# ------------------------------------------------------------- DECOMPOSITION ---
hdr "DECOMPOSITION  (dims.out; the deck's layout regime, run/scripts/launch_check.py)"
if [ -f "$DIMS" ]; then
  read -r dNx dNy dNz dCores < <(awk 'p ~ /Nx/ && p ~ /cores/ {print $1,$2,$3,$4; exit} {p=$0}' "$DIMS")
  if [ -n "${dCores:-}" ]; then
    printf '  Nx=%s Ny=%s Nz=%s cores=%s\n' "$dNx" "$dNy" "$dNz" "$dCores"
    # launch_check.py is the one decomposition rule: the z slab advises a
    # divisor of Nz, a zoned deck or the exact ion-band partitioner has no Nz
    # rule; exit 3 = a layout the solver stops on, 4 = an uneven split it runs
    LAUNCH_CHECK="$STAGES/run/scripts/launch_check.py"
    if [ -f "$LAUNCH_CHECK" ] && [ -f "$INP" ] && [ "$dCores" -gt 0 ] 2>/dev/null; then
      lc_out=$(python3 "$LAUNCH_CHECK" "$RUN" warmx.inp "$dCores" 2>&1); lc_rc=$?
      case "$lc_rc" in
        0) echo "  balanced or no Nz rule (launch_check.py):" ;;
        4) echo "  IMBALANCED (launch_check.py, advisory: the run proceeds, unevenly):"
           echo "  (slow/imbalanced class only where this is the z slab)" ;;
        3) echo "  launch_check.py REFUSES this layout (the solver stops on it):" ;;
        *) echo "  launch_check.py exit $lc_rc:" ;;
      esac
      printf '%s\n' "$lc_out" | sed 's/^#*/    /'
    elif [ "$dCores" -gt 0 ] 2>/dev/null && [ $(( dNz % dCores )) -eq 0 ]; then
      echo "  balanced: cores divides Nz."
    else
      echo "  IMBALANCED: cores does NOT divide Nz (z-slab rule; launch_check.py or the deck not readable here)."
    fi
  else
    echo "  dims.out present but decomposition header not parseable."
  fi
else
  echo "  dims.out not found (run has not started / wrong dir)."
fi

# -------------------------------------------------------------- NODE/PLACEMENT ---
# Environmental-fault signals (symptom-catalog Class 5): co-scheduled work,
# orphan load, and unpinned placement present as per-step cost far above the
# run's own baseline with payloads unchanged.  All read-only; every probe
# degrades gracefully when the tool or file is absent.
hdr "NODE/PLACEMENT  (environment of THIS host)"
HOSTN=$(hostname 2>/dev/null || echo '?')
# node-wide core count (the loadavg numerator is node-wide, so the
# denominator must be too; plain nproc reports only this process's
# CPU-affinity share inside a partial-node allocation)
NCPU=$(nproc --all 2>/dev/null || nproc 2>/dev/null || echo 0)
L1=?; L5=?; L15=?
[ -r /proc/loadavg ] && read -r L1 L5 L15 _REST < /proc/loadavg
printf '  host=%s  cores(node)=%s  loadavg(1/5/15m)=%s %s %s\n' \
       "$HOSTN" "$NCPU" "$L1" "$L5" "$L15"
LOADFLAG=0
if [ "$NCPU" -gt 0 ] 2>/dev/null && [ "$L1" != "?" ]; then
  LOADFLAG=$(awk -v l="$L1" -v n="$NCPU" \
             'BEGIN{print (l > 1.15*n) ? 1 : 0}') || LOADFLAG=0
fi
ME=$(id -un 2>/dev/null || echo "${USER:-?}")
# full usernames (user=), and emit NOTHING when ps produced no input,
# so an absent/incompatible ps reads '?', not a measured 0%.
OUCPU=$(ps -eo user=,pcpu= 2>/dev/null \
        | awk -v me="$ME" '{nl++} $1!=me{s+=$2}
                           END{if(nl) printf "%.0f", s+0}')
printf '  other-user CPU on this host: %s%% (lifetime average per process;\n' \
       "${OUCPU:-?}"
echo   '  the 1-min load above is the instantaneous signal)'
if [ -n "${PBS_JOBID:-}" ]; then
  echo "  inside PBS job $PBS_JOBID - placement (qstat -n1 tail):"
  QOUT=$(qstat -n1 "$PBS_JOBID" 2>/dev/null | tail -3)
  if [ -n "$QOUT" ]; then printf '%s\n' "$QOUT" | sed 's/^/    /'
  else echo "    (qstat unavailable, or the job id is not known here)"; fi
else
  echo "  not inside a PBS job: the numbers above describe THIS host (likely a"
  echo "  login node), NOT the run's compute node.  Locate the job's node with"
  echo "  qstat -n1 -u $ME, then check that node's load."
  QOUT=$(qstat -n1 -u "$ME" 2>/dev/null | tail -6)
  if [ -n "$QOUT" ]; then
    echo "  active jobs of $ME (qstat -n1 tail):"
    printf '%s\n' "$QOUT" | sed 's/^/    /'
  else
    echo "  (qstat unavailable or no active jobs - placement not queryable here)"
  fi
fi
ENVFLAG=0
if [ "${LOADFLAG:-0}" -eq 1 ]; then
  echo "  ELEVATED LOAD: 1-min load exceeds ~1.15x the node's cores.  If the"
  echo "  run executes here, rule out co-scheduling / orphan load BEFORE any"
  echo "  code-level reading (the Class-5 environmental-fault row in"
  echo "  reference/symptom-catalog.md; threshold rule of thumb + incident"
  echo "  record in perf/reference/measurement.md section 1)."
  # the classification verdict consumes this only when THIS host is the
  # run's node (inside a PBS allocation); a login node's load says
  # nothing about the run.
  [ -n "${PBS_JOBID:-}" ] && ENVFLAG=1
fi

# ----------------------------------------------------------------- INVARIANTS ---
hdr "INVARIANTS"
echo "--- check_dims.py (Nx/Ny/Nz: mesh deck vs warmx.inp) ---"
if [ -f "$CHECK_DIMS" ] && [ -n "$MESH" ] && [ -f "$INP" ]; then
  python3 "$CHECK_DIMS" "$MESH" "$INP" 2>&1 | sed 's/^/  /'
else
  echo "  skipped (need a mesh deck + warmx.inp + check_dims.py)."
fi
echo "--- check_outputs.py (mechanical output integrity) ---"
if [ "$STATE" = complete ] && [ -f "$CHECK_OUT" ]; then
  python3 "$CHECK_OUT" "$RUN" --log "$LOG" 2>&1 | sed 's/^/  /'
elif [ -z "$STATE" ]; then
  echo "  skipped: the run state is not determined (RUN STATE above)."
else
  echo "  skipped: run not complete yet (RUN STATE above); run check-run once the run state is complete."
fi

# ------------------------------------------------------- CHECKPOINT FRAMES ---
# The checkpoint container (issue #287) writes exactly TWO files per frame on
# every deck class -- single zone, zoned (k_interface) and patch AMR alike:
# vel.<ext> (the binary payload) and header.<ext> (ASCII).  The header is
# written LAST, after the payload is closed and every rank's MPI-IO verdict is
# clean, so it is the frame's COMMIT RECORD, and its `#end <nsec>
# <payload_bytes>` row states exactly how large vel.<ext> must be.  Two failure
# classes follow, and both are visible from the pair alone:
#   - vel.<ext> with no header.<ext>  -> the write was interrupted;
#   - vel.<ext> not the declared size -> a truncated (or stale, over-long) payload.
if ls "$RUN"/header.[0-9]* >/dev/null 2>&1 || ls "$RUN"/vel.[0-9]* >/dev/null 2>&1; then
  hdr "CHECKPOINT FRAMES  (header.<ext> + vel.<ext>; the header is the commit record)"
  nck=0; norph=0; ntrunc=0; nunk=0; newest=""
  for h in "$RUN"/header.[0-9]*; do
    [ -e "$h" ] || continue
    ext=${h##*/header.}
    case "$ext" in *.tmp) continue ;; esac
    if [ ! -f "$RUN/vel.$ext" ]; then
      echo "    INCOMPLETE: header.$ext has no vel.$ext (payload removed or never written)"
      continue
    fi
    nck=$((nck+1)); newest="$h"
    want=$(awk '$1=="#end" && NF>=3 { v=$3 } END{ if (v!="") print v }' "$h" 2>/dev/null)
    if [ -z "$want" ]; then
      nunk=$((nunk+1)); continue
    fi
    got=$(wc -c < "$RUN/vel.$ext" 2>/dev/null | tr -d ' ')
    if [ "${got:-0}" != "$want" ]; then
      ntrunc=$((ntrunc+1))
      echo "    TRUNCATED PAYLOAD: vel.$ext is ${got:-unreadable} bytes, header.$ext declares $want"
    fi
  done
  for v in "$RUN"/vel.[0-9]*; do
    [ -e "$v" ] || continue
    ext=${v##*/vel.}
    [ -f "$RUN/header.$ext" ] || { norph=$((norph+1))
      echo "    UNCOMMITTED: vel.$ext has no header.$ext - the frame's write was interrupted"; }
  done
  printf '    committed frames: %s   uncommitted payloads: %s   truncated payloads: %s\n' \
         "$nck" "$norph" "$ntrunc"
  [ "$nunk" -gt 0 ] &&
    printf '    (%s header(s) carry no #end row - payload size not evaluated)\n' "$nunk"
  [ "$nck" -eq 0 ] && [ "$norph" -gt 0 ] &&
    echo "    -> no committed frame: the run cannot be restarted from this directory."
  # The sections the newest COMMITTED frame declares.  The ion state, its sponge
  # reference, the tau_open profile and, under the patch engine, the per-patch
  # records are SECTIONS of the payload (issue #287; a frame has no sidecar
  # files), so the section list is how a reader sees which of them this frame
  # carries.  `newest` is the last
  # committed header the loop above saw: the lexically newest one that has its
  # payload, which is monotone in the step inside one extension family -- all a
  # rundir may carry (chain_step.sh decide refuses a mixed-encoding directory).
  if [ -n "${newest:-}" ] && [ -f "$newest" ]; then
    secs=$(awk '$1=="#sec" && NF>=3 { printf "%s%s", (n++ ? " " : ""), $3 }' "$newest" 2>/dev/null)
    eng=$(awk '$1=="#ckpt" && NF>=3 { v=$3 } END{ if (v!="") print v }' "$newest" 2>/dev/null)
    [ -n "$secs" ] && printf '    newest frame %s: engine %s, sections: %s\n' \
      "$(basename "$newest")" "${eng:-?}" "$secs"
  fi
fi

# ------------------------------------------------------------ IONO/AMR ARTIFACTS ---
# The ion history and the transport-CFL argmax record are COLUMN GROUPS of
# history.out (issue #291), so their presence is a column test, not a file test;
# amr_track.out keeps its own file (one row per regrid event, not per record).
AMRTRK="$RUN/amr_track.out"
HAS_ICFL=0; HAS_ION=0
[ -f "$HIST" ] && hist_has "$HIST" icfl_rate && HAS_ICFL=1
[ -f "$HIST" ] && hist_has "$HIST" W_drag    && HAS_ION=1
if [ "$HAS_ICFL" -eq 1 ] || [ "$HAS_ION" -eq 1 ] || [ -f "$AMRTRK" ]; then
  hdr "IONO/AMR ARTIFACTS  (feature outputs; shown only when the run wrote them)"
  if [ "$HAS_ICFL" -eq 1 ]; then
    echo "  transport-CFL argmax, last record (nkry=potential-solve Krylov iterations; nierr=non-converged solves):"
    hist_pick "$HIST" 1 nt,time,icfl_rate,icfl_dt,Te_max,v23_max,nkry,nierr |
      sed 's/^/    /'
    hist_pick "$HIST" 1000000 nkry,nierr |
      awk '{ n++; if($1+0>mx) mx=$1+0; le=$2 }
           END{ if(n) printf "    max Krylov iterations (nkry)=%s   last nierr=%s\n", mx, le;
                else  print  "    (the nkry/nierr columns are registered but no record carries them yet)" }'
    if [ -n "$LOG" ] && [ -f "$LOG" ]; then
      nd=$(grep -icE 'run away|unbounded growth|giving up|terminating|not finite|did not' "$LOG" 2>/dev/null); nd=${nd:-0}
      printf "    %s instability/termination hits: %s\n" "$LOGN" "$nd"
    fi
  fi
  if [ "$HAS_ION" -eq 1 ]; then
    echo "  ion history, last record (the closure watch is resid + tau_min):"
    hist_pick "$HIST" 1 nt,time,W_drag,Q_tot,S_ion,resid,D_tot,tau_min |
      sed 's/^/    /'
  fi
  if [ -f "$AMRTRK" ]; then
    # the columns named by the file's own header (a zoned forest appends one
    # zcov<L> per zone), the last row, then the library's reading, the one
    # check_outputs.py prints (regrid count, growth over the last fifth, cap
    # fractions, tags)
    echo "  amr_track.out header and last row:"
    grep -E '^[[:space:]]*#[[:space:]]*nt[[:space:]]+nblk_old' "$AMRTRK" 2>/dev/null | tail -1 | sed 's/^/    /'
    grep -vE '^\s*#' "$AMRTRK" 2>/dev/null | tail -1 | sed 's/^/    /'
    if [ "$STATE" = complete ] && [ -f "$CHECK_OUT" ]; then
      echo "    (the amr_track.out reading of check_outputs.py is under INVARIANTS above)"
    elif [ -f "$RUN_STATE" ]; then
      python3 "$RUN_STATE" track "$RUN" 2>/dev/null |
        awk -F'\t' '$1 == "OK" { print "    " $2 } $1 == "CHECK" { print "    [CHECK] " $2 }'
    fi
  fi
fi

# ----------------------------------------------------------------- WORKER TASK ---
if [ -n "$WLOG" ]; then
  hdr "WORKER TASK  (-t $WLOG)"
  WDIR=$(dirname "$WLOG"); WBASE=$(dirname "$WDIR")
  WNAME=$(basename "$WLOG"); WNAME=${WNAME%.log}
  WRC="$WDIR/$WNAME.rc"; WDONE="$WDIR/$WNAME.done"; WSH="$WDIR/$WNAME.sh"
  WSTATUS="$WBASE/worker.status"
  for pl in "$WLOG:.log" "$WRC:.rc" "$WDONE:.done" "$WSH:.sh"; do
    p="${pl%%:*}"; lbl="${pl##*:}"
    if [ -f "$p" ]; then printf '  [present] %-5s %s\n' "$lbl" "$p"
    else                 printf '  [MISSING] %-5s %s\n' "$lbl" "$p"; fi
  done
  RCV=""; [ -f "$WRC" ] && RCV=$(tr -d ' \t\n' < "$WRC" 2>/dev/null)
  printf '  rc = %s\n' "${RCV:-<none>}"
  WFATAL=""; WRES=""
  if [ -f "$WLOG" ]; then
    WFATAL=$(warmx_fatal_lines "$WLOG" | tail -3)
    # the last verdict line, `<TAG>_RESULT: <word>` or `<TAG>_RESULT <label>: <word>` with a
    # verdict word after the colon (worker.sh RES_RE, the one reading of the worker client)
    WRES=$(grep -aE '_RESULT(:| [^ :]+: *(PASS|FAIL|WITHHELD|INSTRUMENT-ERROR|SKIP)([^A-Z-]|$))' \
      "$WLOG" 2>/dev/null | tail -1 | sed 's/^[[:space:]]*//')
  fi
  [ -n "$WRES" ] && printf '  task verdict line : %s\n' "$WRES"
  if [ -n "$WFATAL" ]; then echo "  fatal token(s) in .log:"; echo "$WFATAL" | sed 's/^/    /'; fi
  WWORD=$(printf '%s\n' "$WRES" | sed -nE 's/^.*_RESULT( [^ :]+)?: *([^ ]*).*$/\2/p')
  # two-signal rule: rc==0 AND no fatal tokens AND the task's own _RESULT word is not FAIL;
  # a task that passes those with the word WITHHELD reads WITHHELD (out of the gate's
  # regime: nothing certified, nothing failed), and with SKIP reads SKIP, never PASS
  # (worker.sh exit 5).
  if [ ! -f "$WLOG" ]; then
    SIG="NO LOG (task never ran / remains unprocessed)"
  elif [ ! -f "$WDONE" ]; then
    SIG="PENDING/UNPROCESSED (no .done marker)"
  elif [ "${RCV:-1}" = "0" ] && [ -z "$WFATAL" ] && [ "${WWORD#FAIL}" = "$WWORD" ]; then
    if [ "$WWORD" = WITHHELD ]; then
      SIG="WITHHELD (rc=0, no fatal tokens, verdict WITHHELD: outside the gate's regime, not a pass)"
    elif [ "$WWORD" = SKIP ]; then
      SIG="SKIP (rc=0, no fatal tokens, verdict SKIP: rows the run could not read, not a pass)"
    else
      SIG="PASS (rc=0, no fatal tokens, verdict not FAIL)"
    fi
  else
    SIG="FAIL (rc!=0, fatal token, or _RESULT: FAIL)"
  fi
  printf '  two-signal verdict: %s\n' "$SIG"
  if [ ! -f "$WDONE" ]; then
    echo "  --- no .done: the task did not complete. Check:"
    if [ -f "$WSTATUS" ]; then
      age=$(( $(date +%s) - $(stat -c %Y "$WSTATUS" 2>/dev/null || echo 0) ))
      printf '    worker.status: %s   (age %ss; idle/up text stale >~90s => worker DEAD)\n' \
             "$(tr -d '\n' < "$WSTATUS" 2>/dev/null)" "$age"
    else
      printf '    worker.status: MISSING (base %s)\n' "$WBASE"
    fi
    [ -f "$WBASE/inbox/$WNAME.sh" ]   && echo "    still queued in inbox/ (worker idle/DEAD? verify liveness before waiting)"
    [ -f "$WBASE/running/$WNAME.sh" ] && echo "    still in running/ (in flight, or the worker terminated mid-task)"
    echo "    resubmit (user-run, verify liveness first):  bash skill/stages/run/scripts/worker.sh submit -w $WBASE --tag <tag> $WSH   # if still wanted"
    echo "    locate/liveness:  bash skill/stages/run/scripts/worker.sh status $WNAME"
  fi
fi

# --------------------------------------------------------------- CLASSIFICATION ---
hdr "CLASSIFICATION  (suggested; confirm with Step 2 discriminator)"
if [ "${DECK_NOT_READ:-0}" -eq 1 ]; then
  echo "  ops-pitfall suspect (deck not read) - resolve it BEFORE classifying;"
  echo "  see reference/symptom-catalog.md 'ops pitfalls'.  ($DNR_N/$DNR_M deck keys DEFAULT)"
fi
if [ "${ENVFLAG:-0}" -eq 1 ]; then
  echo "  environmental suspect (elevated load INSIDE this run's allocation -"
  echo "  see NODE/PLACEMENT): rule out the Class-5 environmental-fault row"
  echo "  before a code-level reading."
fi
GROW=0
if [ -f "$HIST" ]; then
  for cols in u_max,v_max,w_max,p_max rho_max,T_max,et_max; do
    growth_scan "$HIST" x "$cols" | grep -q 'GROWING' && GROW=1
  done
fi
# The classification branches on the run state above (terminated before
# complete before the history count), never on a line it reads itself; a state
# that is not determined is not classified.
if [ -z "$STATE" ]; then
  echo "  not classified: the run state is not determined ($RS_WHY)."
  echo "  -> read RUN STATE, LOG SCAN and PROGRESS above by hand, or restore check-run's run_state.py."
elif [ "$STATE" = terminated ] && [ "$NROWS" -eq 0 ]; then
  echo "  class 2 (NaN/terminates at step ~1): a startup ERROR aborted the run."
  echo "  -> read LOG SCAN + reference/symptom-catalog.md; likely CASE-LEVEL (deck/stiffness)."
elif [ "$STATE" = terminated ]; then
  echo "  class 3s (stopped by a located line after step 0): the first located line reads"
  echo "    $LOCATED"
  if [ -n "$COMPL" ]; then
    echo "  the engine's completion line is present too: the fatal line decides."
  fi
  case "$LOCATED" in
    *"AMR BUG"*|*"forest engine invariant"*)
      echo "  -> CODE-LEVEL: a defect of the patch forest's engine (reference/symptom-catalog.md,"
      echo "     'AMR BUG'); keep the run's frames and its run log for the issue, do not retune the deck." ;;
    *"above the patch cap"*)
      echo "  -> CASE-LEVEL: the patch cap (amr_stop.f amr_adapt_stop()), a deck condition: raise"
      echo "     amr_patch_cap or amr_ahi as the line states and restart from the newest checkpoint frame." ;;
    *amr_fade_guard*)
      echo "  -> CASE-LEVEL: the terrain fade guard, a deck condition: a refined leaf reached the"
      echo "     fade band of a time-dependent lattice background.neutral; raise z_amr_lo above it and restart." ;;
    *amr_top_row_guard*)
      echo "  -> CASE-LEVEL: the top-row guard, a deck condition: the domain-top ion row holds leaves"
      echo "     of several levels under the field's x component; keep refinement off the top row." ;;
    *)
      echo "  -> read LOG SCAN + reference/symptom-catalog.md for the located line." ;;
  esac
  if [ "$GROW" -eq 1 ]; then
    echo "  STABILITY flagged growing maxima before the stop: read them with the located line."
  fi
elif [ "$STATE" = complete ]; then
  echo "  class 4 (completed): see the INVARIANTS check_outputs.py verdict above."
  echo "  -> if HARD-FAIL, CASE-LEVEL (cadence/frames/dims); if clean, do the physical-plausibility checks of check-run."
  if [ "$GROW" -eq 1 ]; then
    echo "  STABILITY flagged growing maxima on a run that completed: not a blow-up; read the"
    echo "  growth physically (a spin-up or a growing wave) before continuing the run."
  fi
elif [ "$NROWS" -eq 0 ]; then
  echo "  class 1 (won't start): zero steps and no fatal line."
  [ "$STATE" = no_log ] &&
    echo "  no run log was found either: the job may have stopped before the launch, or its log lies elsewhere."
  echo "  -> check RUN STATE inventory + INVARIANTS (missing grid.dat/warmx.inp, dims, gate); CASE-LEVEL."
elif [ "$STATE" = stopped ] && [ "$LOG_EMPTY" = 1 ]; then
  echo "  stopped without a fatal line: the run log holds no non-blank line and was last"
  echo "  written beyond the in-flight window (RUN STATE above) - the solver's output went to"
  echo "  another file (a debugger wrapper, a redirect), or the run stopped before any reached it."
  echo "  -> name that file: python3 $RUN_STATE state $RUN --log <path>, and read the state"
  echo "     it gives before a restart."
elif [ "$STATE" = stopped ]; then
  echo "  stopped without a fatal line: no completion line, no fatal line, and the run log last"
  echo "  written beyond the in-flight window (RUN STATE above) - the run was stopped externally"
  echo "  (a wall-clock limit, by hand)."
  echo "  -> restart from the newest checkpoint frame (CHECKPOINT FRAMES above) with the chain's"
  echo "     restart step; nothing in the log locates a fault."
  if [ "$GROW" -eq 1 ]; then
    echo "  STABILITY flagged growing maxima before the stop: read the growth physically (a"
    echo "  developing wave) before the restart."
  fi
elif [ "$GROW" -eq 1 ]; then
  echo "  class 3 (blows up mid-run): maxima growing -> STABILITY flagged unbounded growth."
  echo "  -> CASE-LEVEL (CFL/stretching/sponge/shear). Confirm code-level by re-running the"
  echo "     verified example (Packet2) on the SAME build; if it also diverges, go to Step 3b."
elif [ "$STATE" = no_log ]; then
  echo "  not classified: no run log (history.out has records, so the run advanced; its log lies"
  echo "  elsewhere). -> name it: python3 $RUN_STATE state $RUN --log <path>"
else
  echo "  in progress / inconclusive: no fatal line, not yet complete, maxima bounded; the run"
  echo "  log was written within the in-flight window (RUN STATE above)."
  echo "  -> keep watching with: bash $RUN_HEALTH -f $RUN"
fi
echo
echo "  Reminders: (1) the discriminator is re-running a run-verified example on the"
echo "  same build - verified case misbehaves => code-level, only yours => case-level."
echo "  (2) Second signal = EFFECTIVE PARAMS above. Full map: reference/symptom-catalog.md."

exit 0
