#!/usr/bin/env bash
# gen_batch.sh - emit a ready-to-submit WARM-X batch script FROM the run manifest.
#
# Scriptifies the hand-maintained batch templates in
# stages/run/reference/launch-hpc.md so the batch wiring is generated from one
# source of truth (run.manifest.json) instead of copy-edited by hand. Reads the
# scheduler + resources + paths via the sibling manifest.py and emits the correct
# dialect (slurm #SBATCH | moab/pbs #PBS | lsf #BSUB).
#
# The per-scheduler STATE-QUERY strings (squeue/sacct/showq/...) live in sched.sh
# and are reused by chain_step.sh / hpc_reattach.sh -- they are NOT duplicated
# here. sched.sh does NOT expose the BATCH-EMISSION dialect (directive prefix,
# submit command, submit-dir var, launcher, dependency flag); those are the only
# per-scheduler strings defined below, per the run skill plan.
#
# Usage:
#   gen_batch.sh <run.manifest.json> {single|seg|collect} [-o FILE]
#
#     single   one-shot gated batch job: spec_gate.sh then the launch line
#              redirected to run.log (the gated equivalent of the hand-written
#              single-job templates).
#     seg      one segment of the bounded checkpoint-restart chain: wraps
#              chain_step.sh decide -> spec_gate.sh -> launch -> chain_step.sh post.
#              Each leg's launch is redirected to run.seg<K>.log, recorded as the
#              manifest's outputs.stdout before the launch.
#              The SAME script is reused for every segment K (submit_chain.sh
#              passes K / manifest / previous-job-id positionally on Slurm, or via
#              -v/-env on Moab/PBS/LSF -- the emitted script reads both).
#              This is the only mode that can pass --chain-managed to the gate, and
#              the emitted script decides at RUN TIME whether to: `decide` owns
#              i_restart/nt_restart only for K>1 and n_steps only when the manifest
#              arms managed legs, so the flag is passed when K>1 OR a managed-leg key
#              is present, and segment 1 of an unmanaged chain keeps the strict
#              deck-vs-spec comparison (issue #206 + its review). `single` is always
#              strict, and so is preflight.sh.
#     collect  the chain's terminal validate job: chain_step.sh collect (+ an
#              advisory check_outputs.py run on the manifest's log).
#
#   -o FILE    write to FILE (default, next to the manifest: batch_single.sh /
#              seg_template.sh / collect.sh). Use "-o -" to write to stdout.
#
# THE LAUNCH IS A MANIFEST DECISION, DISTINCT FROM THE ALLOCATION (issue #350).
# resources.nodes x resources.ntasks_per_node size the ALLOCATION (the scheduler
# directives); resources.ranks is the rank count handed to the LAUNCHER, which may
# be smaller -- the production recipe of the NZ2D suite runs 96 core-bound
# ranks on an exclusive 192-core node, so ranks < nodes*ppn is a posture, not an
# inconsistency. Absent, ranks defaults to the whole allocation and the launch line
# is the historical one. Two further optional keys make a site launch expressible:
# resources.launcher (default srun on slurm, mpirun otherwise) and
# resources.launch_flags, both emitted VERBATIM, so they may reference variables a
# top-level `prologue` block sets. A top-level `job_name` names the job (single uses
# it as is, seg appends _seg, collect appends _collect).
# The rank count is checked against the DECK the manifest names, not against the
# allocation: the solver's y-z pencil rule on an unzoned deck, and on a zoned deck
# or under the ion-band cost-model partitioner a note naming the instrument that
# previews that layout (the divisibility rule does not hold there). The verdict is
# split the way the solver splits it: a layout the solver STOPS on is refused,
# while a layout it runs with an uneven split is recorded as a '# WARNING:' line
# in the generated script (plus one line on stderr) and the script is written.
#
# Examples:
#   gen_batch.sh run/run.manifest.json single                 # -> run/batch_single.sh
#   gen_batch.sh run/run.manifest.json seg   -o run/seg.sh
#   gen_batch.sh run/run.manifest.json collect -o -           # to stdout
#
# Behavior: refuses (exit 2, naming the key) on any missing REQUIRED manifest key,
# on a resources.ranks that is not a positive integer or exceeds the allocation, and
# on a rank count the named deck's decomposition rule says the solver stops on. An
# uneven split WARNS (the script is still written), and a fault in the checker
# itself is noted in the script and never blocks it.
# Does NOT submit anything -- it only writes a script you (or submit_chain.sh) run.
# Where the launcher is an mpirun or mpiexec, the single and seg scripts run
# mpi_check.sh after the gate and end with status 1, before the launch, when the
# launcher belongs to another MPI than the one ./warmx links.
set -u

SELF=$(cd "$(dirname "$0")" && pwd)
MPY="$SELF/manifest.py"
CHAIN="$SELF/chain_step.sh"
GATE="$SELF/spec_gate.sh"
DECK_EDIT="$SELF/deck_edit.sh"
MPI_CHECK="$SELF/mpi_check.sh"
CHECK_OUTPUTS="$(cd "$SELF/../../check-run/scripts" 2>/dev/null && pwd)/check_outputs.py"
REPORT_PY_SCRIPT="$(cd "$SELF/../../report/scripts" 2>/dev/null && pwd)/warmx_report.py"
REPORT_WT="01:00:00"
. "$SELF/sched.sh"        # reuse the state-query dialect (not re-hardcoded here); see header
COLLECT_WT="00:30:00"     # terminal collect job is short and single-core (per template)

die(){ echo "gen_batch.sh: $*" >&2; exit 2; }

# --- site bindings ------------------------------------------------------------
# Read through skill/warmx/scripts/site_env.sh where the tree carries it (a
# copy of the run scripts alone reads none): WARMX_COMPUTE_UNMOUNTED (shell
# patterns of the paths compute nodes do not mount; the environment first)
# and the site file's WARMX_REPORT_PYTHON, the last report-interpreter
# candidate below (the environment's is the one before it).
SITE_ENV="$(cd "$SELF/../../../warmx/scripts" 2>/dev/null && pwd)/site_env.sh"
if [ -f "$SITE_ENV" ]; then
  # shellcheck source=../../../warmx/scripts/site_env.sh
  . "$SITE_ENV" && warmx_site_load WARMX_COMPUTE_UNMOUNTED \
    || die "cannot load the site bindings ($SITE_ENV)"
fi
site_report_py(){ # the site file's WARMX_REPORT_PYTHON, whatever the environment holds
  local f
  type warmx_site_file >/dev/null 2>&1 || return 0
  f=$(warmx_site_file 2>/dev/null) || return 0
  [ -n "$f" ] && warmx_site_value "$f" WARMX_REPORT_PYTHON 2>/dev/null
  return 0
}
unmounted(){ # unmounted <path>: 0 when a pattern of WARMX_COMPUTE_UNMOUNTED matches it
  local p
  local -a pats
  read -r -a pats <<< "${WARMX_COMPUTE_UNMOUNTED:-}"
  for p in ${pats[@]+"${pats[@]}"}; do
    # shellcheck disable=SC2254  # the pattern is matched as a pattern
    case "$1" in $p) return 0 ;; esac
  done
  return 1
}
REPORT_SITE_PY="$(site_report_py)"
usage(){ sed -n '2,69p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-2}"; }
w(){ printf '%s\n' "$1"; }            # emit one line of the generated script
hhmm(){ echo "$1" | awk -F: '{printf "%02d:%02d", $1+0, $2+0}'; }   # HH:MM:SS -> HH:MM (LSF -W)

# --- parse args -------------------------------------------------------------
[ $# -ge 1 ] || usage
case "$1" in -h|--help) usage 0;; esac
mani="${1:-}"; mode="${2:-}"; out=""
[ -n "$mani" ] && [ -n "$mode" ] || usage
shift 2
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="${2:-}"; [ -n "$out" ] || die "-o needs a FILE argument"; shift 2 ;;
    -h|--help) usage 0 ;;
    *) die "unknown argument '$1' (usage: gen_batch.sh <manifest> {single|seg|collect} [-o FILE])" ;;
  esac
done
case "$mode" in single|seg|collect) ;; *) die "mode must be single|seg|collect (got '$mode')";; esac
[ -f "$mani" ] || die "manifest not found: $mani"
mani="$(cd "$(dirname "$mani")" && pwd)/$(basename "$mani")"   # absolutize (baked into scripts)

mget(){ python3 "$MPY" get "$mani" "$1"; }
# report_on: the advisory report is emitted unless the manifest disables it.
# manifest.py get prints a stored JSON false as "False", so compare case-insensitively.
report_on(){
  [ -f "$REPORT_PY_SCRIPT" ] || return 1
  if unmounted "$REPORT_PY_SCRIPT"; then
    echo "gen_batch.sh: report: not emitted (the skill checkout lies under a path compute nodes do not mount, WARMX_COMPUTE_UNMOUNTED)" >&2
    return 1
  fi
  case "$(mget report.enabled 2>/dev/null)" in
    [Ff][Aa][Ll][Ss][Ee]|0|[Nn][Oo]|[Oo][Ff][Ff]) return 1 ;;
  esac
  return 0
}
# report_py: prints the first candidate that imports numpy and jinja2; notes the choice on stderr.
# It runs here, at generation time on the login node, and the path it prints is
# written into the collect job, which runs it on a compute node, where a site
# may have no module system: a `module load` candidate is therefore never
# offered, only absolute paths (report.python, WARMX_REPORT_PYTHON from the
# environment, then from the site file).  When a site rebuild moves that path,
# set WARMX_REPORT_PYTHON (or report.python) and regenerate the chain.
report_py(){
  local c
  local src
  for src in manifest env site; do
    case "$src" in
      manifest) c=$(mget report.python 2>/dev/null) ;;
      env)      c="${WARMX_REPORT_PYTHON:-}" ;;
      site)     c="$REPORT_SITE_PY" ;;
    esac
    [ -n "$c" ] && [ -x "$c" ] || continue
    unmounted "$c" && continue
    if "$c" -I -c 'import numpy, jinja2' >/dev/null 2>&1; then
      echo "gen_batch.sh: report interpreter $c (from $src)" >&2
      printf '%s\n' "$c"
      return 0
    fi
  done
  echo "gen_batch.sh: report: no interpreter imports numpy and jinja2 (tried report.python, WARMX_REPORT_PYTHON, the site file's ${REPORT_SITE_PY:-none})" >&2
  return 0
}
# Validate all required keys in the MAIN shell (so a failure exits the script, not
# just a $(...) subshell). exit 2, naming the offending key.
require_keys(){
  local k v missing=0
  for k in "$@"; do
    v=$(mget "$k")
    [ -n "$v" ] || { echo "gen_batch.sh: manifest missing required key '$k' (in $mani)" >&2; missing=1; }
  done
  [ "$missing" = 0 ] || exit 2
}

req="scheduler run_dir partition"
case "$mode" in
  single|seg) req="$req resources.nodes resources.ntasks_per_node resources.per_segment_walltime" ;;
esac
require_keys $req

sched=$(mget scheduler); run_dir=$(mget run_dir)
part=$(mget partition);  acct=$(mget account)   # account is optional ("if set")

# --- batch-emission dialect (the strings sched.sh does NOT expose) ----------
case "$sched" in
  slurm) PREFIX="#SBATCH"; SUBMITDIR='$SLURM_SUBMIT_DIR'; DEF_LAUNCHER="srun" ;;
  moab)  PREFIX="#PBS";    SUBMITDIR='$PBS_O_WORKDIR';    DEF_LAUNCHER="mpirun" ;;
  pbs)   PREFIX="#PBS";    SUBMITDIR='$PBS_O_WORKDIR';    DEF_LAUNCHER="mpirun" ;;
  lsf)   PREFIX="#BSUB";   SUBMITDIR='$LS_SUBCWD';        DEF_LAUNCHER="mpirun" ;;
  *) die "unsupported scheduler '$sched' in manifest (expected slurm|moab|pbs|lsf)" ;;
esac

# --- the launch: rank count, launcher and flags (issue #350) ----------------
# The allocation (resources.nodes x resources.ntasks_per_node) and the LAUNCHED
# rank count (resources.ranks) are two decisions, not one. Before this, the
# slurm/moab/pbs arms launched the whole allocation and refused any manifest whose
# ranks key said otherwise, so the sixteen production scripts of the ALO2D/NZ2D
# suites -- 96 core-bound ranks on an exclusive 192-core node -- could not be
# generated and were maintained by hand. resources.ranks is now honoured on every
# dialect; absent, the launch takes the whole allocation exactly as before.
nn=""; pp=""
case "$mode" in
  single|seg) nn=$(mget resources.nodes); pp=$(mget resources.ntasks_per_node) ;;
esac
ranks=$(mget resources.ranks)
launcher=$(mget resources.launcher); [ -n "$launcher" ] || launcher="$DEF_LAUNCHER"
lflags=$(mget resources.launch_flags)
case "$ranks" in
  "") ;;
  *[!0-9]*) die "resources.ranks='$ranks' is not a positive integer" ;;
  *) [ "$ranks" -ge 1 ] || die "resources.ranks=$ranks must be at least 1"
     if [ -n "$nn" ] && [ -n "$pp" ] && [ "$ranks" -gt $(( nn * pp )) ]; then
       die "resources.ranks=$ranks exceeds the allocation nodes*ntasks_per_node=$(( nn * pp )); raise the allocation or lower the rank count"
     fi ;;
esac
# The rank word: the stated count, else the dialect's "whole allocation" form
# (slurm omits -n entirely; $PBS_NP is what the scheduler actually granted).
case "$sched" in
  slurm)    LAUNCH="$launcher${ranks:+ -n $ranks}${lflags:+ $lflags} ./warmx" ;;
  moab|pbs) rkw='$PBS_NP'; [ -n "$ranks" ] && rkw="$ranks"
            LAUNCH="$launcher -np $rkw${lflags:+ $lflags} ./warmx" ;;
  lsf)      LAUNCH="$launcher${lflags:+ $lflags} ./warmx" ;;   # -n is the #BSUB directive
esac
# The launcher must belong to the MPI ./warmx links: an mpirun of another MPI
# (another installation first on PATH after the prologue) starts each rank as a
# run of one rank.  Where the launch line's command is an mpirun or mpiexec (by
# name, or a path ending in one, such as $OMPI/bin/mpirun), the script runs
# mpi_check.sh, the check preflight.sh runs, on that word, verbatim, after the
# job's environment is set and before the launch; a refusal ends the job with
# status 1.  The command is the first word past leading NAME=value words and a
# leading env with its options and NAME=value words; the check runs behind the
# same words, so it resolves the command in the environment the launch does.
# srun, other schedulers' launchers and a launcher held in a variable ($MPIRUN)
# are not checked.
MPI_CHECK_LINE=""
read -r -a lwords <<< "$launcher"
lassign='^[A-Za-z_][A-Za-z0-9_]*='
li=0
while [ "$li" -lt "${#lwords[@]}" ] && [[ ${lwords[$li]} =~ $lassign ]]; do li=$((li + 1)); done
if [ "$li" -lt "${#lwords[@]}" ] && [ "${lwords[$li]##*/}" = env ]; then
  li=$((li + 1))
  while [ "$li" -lt "${#lwords[@]}" ]; do
    case "${lwords[$li]}" in
      -u|-C|--unset|--chdir) li=$((li + 2)) ;;
      -*) li=$((li + 1)) ;;
      *) [[ ${lwords[$li]} =~ $lassign ]] || break; li=$((li + 1)) ;;
    esac
  done
fi
lword=${lwords[$li]:-}
lpre="${lwords[*]:0:$li}"
case "${lword##*/}" in
  mpirun*|mpiexec*) MPI_CHECK_LINE="${lpre:+$lpre }bash \"$MPI_CHECK\" $lword || exit 1" ;;
esac

# --- deck consistency of the launched rank count ----------------------------
# The check this replaces compared resources.ranks with nodes*ntasks_per_node,
# which says nothing about whether the run will decompose. The invariant that
# matters is the solver's own y-z pencil rule, read from the DECK the manifest
# names -- and on a zoned deck or under the ion-band cost-model partitioner
# there is no divisibility rule to assert at all. That rule has one authority,
# the sibling launch_check.py, which gen_batch.sh consults here: it prints the
# comment lines the script carries, or the reason the count is refused (exit 3,
# a layout the solver stops on) or warned about (exit 4, an uneven split, which
# preflight.sh reports the same way). Any other nonzero exit is a fault in the
# advisory itself: it is noted in the script and generation proceeds, because a
# checker fault is not a statement about the rank count.
LAUNCH_NOTE=""
if [ "$mode" != collect ]; then
  rkeff="$ranks"; [ -n "$rkeff" ] || rkeff=$(( nn * pp ))
  # The note is dialect-aware: on lsf resources.ranks is the -n directive, so it
  # sizes the SLOT ALLOCATION itself and there is no smaller launch inside a
  # larger allocation to state (launch-hpc.md's coupling table carries the same
  # clause).
  if [ "$sched" = lsf ]; then
    LAUNCH_NOTE="# Launch: $rkeff MPI ranks from a $rkeff-slot LSF allocation (span[ptile=$pp]); on lsf resources.ranks sizes the -n slot allocation"
  else
    LAUNCH_NOTE="# Launch: $rkeff MPI ranks on the $nn x $pp allocation"
  fi
  deck_note=$(python3 "$SELF/launch_check.py" "$run_dir" \
                      "$(mget inputs.warmx_inp)" "$rkeff" 2>&1)
  lc_rc=$?
  case "$lc_rc" in
    0) [ -n "$deck_note" ] && LAUNCH_NOTE="$LAUNCH_NOTE
$deck_note" ;;
    3) die "$deck_note" ;;                 # the solver stops on this count
    4) echo "gen_batch.sh: WARNING - $deck_note" >&2
       LAUNCH_NOTE="$LAUNCH_NOTE
# WARNING: $deck_note" ;;                  # uneven split: recorded, not refused
    *) LAUNCH_NOTE="$LAUNCH_NOTE
#   (rank count unchecked: launch_check.py failed)" ;;
  esac
fi

# --- directive header -------------------------------------------------------
# emit_directives <jobname> <nodes> <ppn> <walltime> <mail:0|1> <alloc:0|1>
emit_directives(){
  local jn="$1" nn="$2" pp="$3" wt="$4" mail="$5" alloc="$6" nslot
  case "$sched" in
    slurm)
      w "$PREFIX --job-name=$jn"
      w "$PREFIX --partition=$part"
      [ -n "$acct" ] && w "$PREFIX --account=$acct"
      if [ "$alloc" = 1 ]; then w "$PREFIX --nodes=$nn"; w "$PREFIX --ntasks-per-node=$pp"; fi
      w "$PREFIX --time=$wt"
      [ "$mail" = 1 ] && w "$PREFIX --mail-type=END,FAIL"
      w "$PREFIX --output=$jn-%j.out"
      ;;
    moab|pbs)
      w "$PREFIX -S /bin/bash"
      w "$PREFIX -N $jn"
      w "$PREFIX -q $part"
      [ -n "$acct" ] && w "$PREFIX -A $acct"
      if [ "$alloc" = 1 ]; then w "$PREFIX -l nodes=$nn:ppn=$pp"; else w "$PREFIX -l nodes=1:ppn=1"; fi
      w "$PREFIX -l walltime=$wt"
      if [ "$mail" = 1 ]; then
        w "# add '$PREFIX -M <you@site>' below so -m abe mail is actually delivered"
        w "$PREFIX -m abe"
      fi
      w "$PREFIX -j oe"
      # No -o: rely on the scheduler's per-job unique naming (<jobname>.o<jobid>) so
      # chained segments never overwrite one shared stdout file.
      ;;
    lsf)
      # LSF sizes the allocation in SLOTS, and its mpirun takes the rank count
      # from them -- so resources.ranks is the -n directive here, not a launcher
      # flag, and the launch line carries no -np.
      nslot="$ranks"; [ -n "$nslot" ] || nslot=$(( nn * pp ))
      w "$PREFIX -J $jn"
      w "$PREFIX -q $part"
      [ -n "$acct" ] && w "$PREFIX -P $acct"
      if [ "$alloc" = 1 ]; then w "$PREFIX -n $nslot"; w "$PREFIX -R \"span[ptile=$pp]\""; else w "$PREFIX -n 1"; fi
      w "$PREFIX -W $(hhmm "$wt")"
      [ "$mail" = 1 ] && w "$PREFIX -N"
      w "$PREFIX -o $jn.%J.out"
      w "$PREFIX -e $jn.%J.err"
      ;;
  esac
}

# Optional module block: an OPTIONAL top-level `modules` manifest key (JSON array
# or space-separated string). Absent from the SKELETON, so nothing is emitted for
# the common case. Uses stdlib json (same idiom as spec_gate.sh).
emit_modules(){
  local m
  m=$(python3 - "$mani" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
mods = d.get("modules")
if isinstance(mods, str): mods = mods.split()
if isinstance(mods, list):
    for x in mods:
        if x: print("module load %s" % x)
PY
)
  if [ -n "$m" ]; then
    w "# modules recorded in the manifest ('modules'):"
    printf '%s\n' "$m"
  fi
}

# Optional site environment block: an OPTIONAL top-level `prologue` manifest key
# (JSON array of shell lines, or one string), emitted VERBATIM after the module
# block and before ulimit -- the same idiom as `modules`. This is where a site's
# MPI environment lives (the OMPI/GCCRT paths and the PATH/LD_LIBRARY_PATH
# exports of the production suites), so resources.launcher may reference the
# variables it sets.
emit_prologue(){
  local p
  p=$(python3 - "$mani" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
pro = d.get("prologue")
if isinstance(pro, str): pro = [pro]
if isinstance(pro, list):
    for x in pro:
        if x is not None: print(x)
PY
)
  [ -n "$p" ] && printf '%s\n' "$p"
  return 0
}

# The job name: an OPTIONAL top-level `job_name`, per mode (single uses it as
# is, seg and collect suffix it), defaulting to the historical warmx names.
job_name(){                 # <suffix>
  local jb
  jb=$(mget job_name); [ -n "$jb" ] || jb="warmx"
  printf '%s%s' "$jb" "$1"
}

# The stack limit: the attempt to raise it, then the limits the job holds,
# written to the job's log. A batch job may hold a hard limit (a site profile
# states its own), so the attempt can fail and the `|| true` alone would hide
# it; the echoed soft and hard limits record the stack the ranks run under.
emit_stack(){
  w 'ulimit -s unlimited 2>/dev/null || true'
  w 'echo "stack limit (ulimit -s, KiB): soft $(ulimit -s), hard $(ulimit -Hs)"'
}

# The MPI check of an mpirun/mpiexec launch (MPI_CHECK_LINE above), after the gate.
emit_mpi_check(){
  [ -n "$MPI_CHECK_LINE" ] || return 0
  w '# MPI: refuse a launcher of another MPI than the one ./warmx links (mpi_check.sh).'
  w "$MPI_CHECK_LINE"
}

# --- per-mode bodies (faithful scriptifications of launch-hpc.md) -----------
emit_single(){
  local wt stdout
  wt=$(mget resources.per_segment_walltime)
  stdout=$(mget outputs.stdout); [ -n "$stdout" ] || stdout="run.log"
  w '#!/bin/bash'
  emit_directives "$(job_name '')" "$nn" "$pp" "$wt" 0 1
  w ''
  emit_modules
  emit_prologue
  emit_stack
  w "cd $SUBMITDIR"
  w ''
  w '# GATE: refuse to launch without a CONFIRMED, audit-clean case-spec.json'
  w '# (the intake CONFIRM gate, enforced in code). See warmx/SKILL.md.'
  w "bash \"$GATE\" \"\$PWD\" || exit 1"
  emit_mpi_check
  w ''
  w "$LAUNCH_NOTE"
  w "$LAUNCH > $stdout 2>&1"
}

emit_seg(){
  local wt
  wt=$(mget resources.per_segment_walltime)
  w '#!/bin/bash'
  emit_directives "$(job_name _seg)" "$nn" "$pp" "$wt" 1 1
  w ''
  w '# Segment index K, manifest path, previous job id. Slurm forwards these as'
  w '# positional args; Moab/PBS/LSF inject them via -v/-env -- so read positional'
  w '# first, environment second, with the manifest path baked in as the default.'
  w 'K="${1:-${K:-}}"'
  w "MANI=\"\${2:-\${MANI:-$mani}}\""
  w 'PREV="${3:-${PREV:-}}"'
  w '[ -n "$K" ] || { echo "seg script: missing segment index K (positional \$1 or -v K=)" >&2; exit 2; }'
  w "CS=\"$CHAIN\""
  w "GATE=\"$GATE\""
  w "DE=\"$DECK_EDIT\""
  w "MPY=\"$MPY\""
  w ''
  emit_modules
  emit_prologue
  emit_stack
  w "cd $SUBMITDIR"
  w ''
  w '# GUARD: caps, stop-file, prev-state; for K>1 set i_restart/nt_restart from the'
  w '# latest dump. exit 0 here = HALT cleanly (no allocation consumed on MPI).'
  w '# All leg POLICY lives in chain_step.sh, driven by the manifest: the bounded-leg'
  w '# n_steps derivation, the nt-keyed recipe flip (before the gate below, so the'
  w '# gate sees the pair that runs), and the launch-binary capability assertion'
  w '# (chain.binary_requires / chain.binary_md5). This script stays a thin wrapper,'
  w '# so regenerating it can never drop the semantics.'
  w 'bash "$CS" decide "$MANI" "$K" "$PREV" || exit 0'
  w ''
  w '# GATE: refuse to launch without a CONFIRMED, audit-clean case-spec.json.'
  w '# --chain-managed exempts ONLY i_restart/nt_restart/n_steps from the deck-vs-spec'
  w '# comparison: `decide` above owns those three on a managed leg, so comparing them'
  w '# against the confirmed spec would block every segment (issue #206). Every other'
  w '# key, and the spec audit / confirm / grid-review gates, stay strict.'
  w '#'
  w '# The flag is computed here rather than baked in, because `decide` does NOT own'
  w '# those keys on every segment: it writes i_restart/nt_restart only for K>1, and'
  w '# n_steps only when the manifest arms managed legs. Passing the flag anyway would'
  w '# waive a real MISMATCH on segment 1 of an unmanaged chain -- e.g. a rundir seeded'
  w '# from a finished campaign whose deck still carries i_restart 1 / nt_restart <step>'
  w '# while the confirmed spec records the origin 0/0. So: K>1 OR a managed-leg key in'
  w '# the manifest (chain.milestones / chain.n_steps_total / chain.rate.seed.* /'
  w '# chain.leg_mode) -> exempt; otherwise the STRICT comparison stands.'
  w 'MG=""'
  w 'case "$K" in ""|*[!0-9]*) ;; *) [ "$K" -gt 1 ] && MG="--chain-managed" ;; esac'
  w 'if [ -z "$MG" ]; then'
  w '  for mkey in chain.milestones chain.n_steps_total chain.rate.seed chain.leg_mode; do'
  w '    mval=$(python3 "$MPY" get "$MANI" "$mkey" 2>/dev/null)'
  w '    # an empty container is not an armed key (manifest.py prints {} / [] for one)'
  w '    case "$mval" in ""|"{}"|"[]"|null) ;; *) MG="--chain-managed"; break ;; esac'
  w '  done'
  w 'fi'
  w 'echo "spec_gate: ${MG:-strict deck-vs-spec comparison (segment 1 of an unmanaged chain)}"'
  w 'bash "$GATE" "$PWD" ${MG:+"$MG"} || { echo "spec_gate: launch blocked (no confirmed, audit-clean case-spec.json)" >&2; exit 1; }'
  emit_mpi_check
  w ''
  w '# Restart point this leg starts from (decide just wrote it into the deck).'
  w 'ntr=$(bash "$DE" get warmx.inp nt_restart 2>/dev/null)'
  w '# param_reader.f read_params() magnitude grammar: `decide` writes the SUFFIXED token'
  w '# (nt_restart 12k) on an nt_scale/=1 deck, which a plain digit test reads as 0.'
  w 'case "$ntr" in'
  w '  *[0-9]c) ntr=$(( ${ntr%c} * 100 )) ;;'
  w '  *[0-9]k) ntr=$(( ${ntr%k} * 1000 )) ;;'
  w '  *[0-9]m) ntr=$(( ${ntr%m} * 1000000 )) ;;'
  w 'esac'
  w 'case "$ntr" in ""|*[!0-9]*) ntr=0 ;; esac'
  w '# The leg'"'"'s solver output goes to a log of its own, recorded as the manifest'"'"'s'
  w '# outputs.stdout, the first log the run state reads: a later segment that HALTs'
  w '# launches nothing, so the record stays on the leg that ran.'
  w 'LEGLOG="run.seg$K.log"'
  w 'python3 "$MPY" set "$MANI" outputs.stdout "$LEGLOG" >/dev/null'
  w 't0=$SECONDS'
  w "$LAUNCH_NOTE"
  w "$LAUNCH > \"\$LEGLOG\" 2>&1"
  w 'rc=$?'
  w 'wall=$(( SECONDS - t0 ))'
  w '# Steps this leg actually advanced, for the rate feedback. history.out is'
  w '# APPENDED across legs (the restart prune keeps the rows up to the restored'
  w "# step), so a leg that ended before writing any record leaves the PREVIOUS"
  w "# leg's last record in place: the record counts only when its step is beyond"
  w "# this leg's restart point.  The step is the first token of a data row."
  w "lastnt=\$(grep -vE '^[[:space:]]*#' history.out 2>/dev/null | tail -1 | awk '{print \$1}')"
  w 'case "$lastnt" in ""|*[!0-9]*) lastnt=0 ;; esac'
  w 'steps=0'
  w '[ "$lastnt" -gt "$ntr" ] && steps=$(( lastnt - ntr ))'
  w 'echo "segment $K: rc=$rc wall=${wall}s last_nt=$lastnt ($steps steps from nt=$ntr)"'
  w ''
  w '# POST: record latest checkpoint, advance cumulative walltime, feed the measured'
  w '# rate back into the manifest, and set status from rc (0=completed, 124=leg done'
  w '# / chain continues, else FAILED). The two trailing arguments are ignored unless'
  w '# the manifest arms the managed-leg policy.'
  w 'bash "$CS" post "$MANI" "$K" "$rc" "$wall" "$steps"'
  w 'exit $rc'
}

emit_collect(){
  local wt
  local rpy
  local rargs
  local ron
  wt="$COLLECT_WT"; rpy=""; rargs=""; ron=0
  report_on && ron=1
  if [ "$ron" = 1 ]; then
    rpy=$(report_py)
    [ -n "$rpy" ] && wt="$REPORT_WT"
    rargs=$(python3 -c 'import json,sys,shlex; v=json.loads(sys.argv[1] or "[]"); print(" ".join(shlex.quote(str(a)) for a in v))' "$(mget report.args 2>/dev/null)" 2>/dev/null)
  fi
  w '#!/bin/bash'
  emit_directives "$(job_name _collect)" 1 1 "$wt" 1 0
  w ''
  w "cd $SUBMITDIR"
  w "MANI=\"\${1:-\${MANI:-$mani}}\""
  w '# Run the on-complete validate ONLY if the run actually completed (chain_step'
  w '# judges completion from the manifest status, never the scheduler state).'
  w "bash \"$CHAIN\" collect \"\$MANI\""
  if [ -f "$CHECK_OUTPUTS" ]; then
    w '# Advisory mechanical output check (non-fatal; does not override collect status).'
    w "python3 \"$CHECK_OUTPUTS\" \"\$PWD\" --manifest \"\$MANI\" || true"
  fi
  if [ "$ron" = 1 ]; then
    w '# Advisory browser run report (non-fatal; never alters the manifest status).'
    if [ -n "$rpy" ]; then
      w "if [ -x \"$rpy\" ]; then"
      w "  timeout 2700 \"$rpy\" -I \"$REPORT_PY_SCRIPT\" build --manifest \"\$MANI\" --from-hook collect --deadline 2400 $rargs || true"
      w 'else'
      w '  echo "report: skipped (interpreter not found at run time)"'
      w 'fi'
    else
      w 'echo "report: skipped (no interpreter at generation time)"'
    fi
  fi
}

gen(){ case "$mode" in single) emit_single ;; seg) emit_seg ;; collect) emit_collect ;; esac; }

# --- output -----------------------------------------------------------------
if [ -z "$out" ]; then
  case "$mode" in single) out="batch_single.sh";; seg) out="seg_template.sh";; collect) out="collect.sh";; esac
  out="$(dirname "$mani")/$out"
fi
if [ "$out" = "-" ]; then
  gen
else
  gen > "$out" && chmod +x "$out" && echo "$out"
fi
