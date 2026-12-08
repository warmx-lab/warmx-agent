#!/bin/bash
# checks.sh -- the one tracked entry point of the tools gate.
# Recurring task: every landing, and every re-check at a verification tier
# (skill/stages/develop/SKILL.md), runs the structural checks and the stage
# suites through this script, so the list is the tree's and never a rig's.
#
#   checks.sh lint                 every structural check admissible on a login node
#   checks.sh suites [NAME ...]    the stage suites, all when none is named; a
#                                  compute node only, refused on any other host
#                                  and on a tree without a commit
#   checks.sh quick NAME [NAME ...]
#                                  a stage's test files minus its tests/slow.list
#                                  (quick_tests.py run); ONE stage per call on a
#                                  login node, several side by side on a compute node
#   checks.sh measure [--jobs N] [NAME ...]
#                                  each test file of the named stages (all but
#                                  report-js when none is named) alone, N side by side
#                                  (quick_tests.py measure, default 32); a compute
#                                  node only; prints the command that writes the
#                                  slow lists from its table
#   checks.sh affected <base> [--run] [--removal NAME ... --why TEXT]
#                                  what a change since <base> takes (quick_tests.py
#                                  affected): the suite of each stage whose logic
#                                  changed (a file other than its test modules, a
#                                  conftest.py, a helper or fixture data included),
#                                  the changed test modules its slow list names, the
#                                  quick tests of every other stage; a stage whose
#                                  Python changed in comments or docstrings alone (by
#                                  the syntax tree), or whose change --removal
#                                  declares to only remove a retired key, file or
#                                  option (--why states it; both printed with the plan
#                                  and the summary, with each line the change adds
#                                  outside tests/), runs instead its quick tests, its
#                                  changed test modules, those that import or name a
#                                  changed file other than one changed in comments
#                                  alone, its text readers where comments or
#                                  docstrings changed and, declared, its fixture
#                                  holders; --run runs them side by side, on a
#                                  compute node only
#   checks.sh file <test file> [pytest args]
#                                  ONE test file (repository-relative, or a path
#                                  from here; <file>::<test> selects inside it),
#                                  admitted on a login node
#   checks.sh --list               what each verification tier runs
#
# Site bindings (WARMX_PYTHON, WARMX_COMPUTE_HOSTS, WARMX_TEXBIN): the environment
# first, then the site file of this host (skill/warmx/scripts/site_env.sh); the
# interpreter is python3 when neither names one.  lint, suites and file refuse an
# interpreter older than Python 3.9, the floor of the skill tooling
# (skill/warmx/reference/site-template.env), naming it.  WARMX_TEXBIN reaches the tests
# in their environment: the papers and postprocess tests of the posture site TeX
# run where it names the site's TeX and skip naming it where it is empty.
# Suites are discovered at run time: one per skill/stages/*/tests and
# skill/*/tests that exists (a stage, or a skill beside skill/stages: warmx,
# papers), plus report-js (the report stage's Node tests, which need node on
# PATH).  Each runs from its skill directory as
#   $WARMX_PYTHON -I -m pytest -q -rs -p no:cacheprovider tests
# with a private TMPDIR, all in parallel; logs go to $CHECKS_OUT (default: a
# new temporary directory, printed).  quick runs the same pytest words through
# skill/stages/develop/scripts/quick_tests.py run, which leaves out the files of
# the stage's tests/slow.list; measure hands them to quick_tests.py measure, which
# runs each test file with them alone, and the stage's start-up (no test module
# collected); report-js has no quick selection.  The report
# and postprocess suites take their posture from the environment
# (WARMX_REPORT_FIXTURES, WARMX_REPORT_BUNDLES, WARMX_DIAG_RECORDS; unset is the
# plain posture).
# `file` runs its one file the same way from the file's skill directory, in the
# foreground with a private TMPDIR, and refuses a further argument that names a
# path: the login node admits one test file at a time (AGENTS.md).  Off a compute
# node it refuses a test file that a suite's command names (tests/test_report_js.py
# is the suite report-js).
# A compute node is a host inside a batch job (a job id), or one whose name
# matches WARMX_COMPUTE_HOSTS.
# Exit: 0 every check passed; 1 a check failed; 2 a usage error or a refusal.
set -u
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd) || exit 2
OUT=${CHECKS_OUT:-}

die() { echo "checks.sh: $*" >&2; exit 2; }
[ -f "$ROOT/AGENTS.md" ] && [ -d "$ROOT/skill/stages" ] \
  || die "no WARM-X checkout above this script ($ROOT)"
# shellcheck source=../../../warmx/scripts/site_env.sh
. "$ROOT/skill/warmx/scripts/site_env.sh" \
  && warmx_site_load WARMX_PYTHON WARMX_COMPUTE_HOSTS WARMX_TEXBIN \
  || die "cannot load the site bindings"
PY=${WARMX_PYTHON:-python3}
outdir() {
  [ -n "$OUT" ] || OUT=$(mktemp -d "${TMPDIR:-/tmp}/warmx_checks.XXXXXX") \
    || die "cannot create a log directory"
  mkdir -p "$OUT" || die "cannot create $OUT"
}
pyversion() {
  echo "$(command -v "$PY" 2>/dev/null || echo "$PY")" \
    "$("$PY" -c 'import sys; print(sys.version.split()[0])' 2>/dev/null)"
}
# py_floor: refuse an interpreter that does not run or is older than Python 3.9, the
# floor of the skill tooling, before any check runs on it
py_floor() {
  "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' \
    </dev/null >/dev/null 2>&1 \
    || die "the interpreter '$(pyversion)' is not Python 3.9 or later, the floor of the" \
           "skill tooling: name one in WARMX_PYTHON, or in the site file" \
           "(skill/warmx/reference/site-template.env)"
}
line() { printf '%-4s  %-15s %5ss  %s\n' "$1" "$2" "$3" "$4"; } # STATUS NAME SECONDS TEXT

# ---- lint: name|directory (repository-relative)|command ---------------------
# build_schema.py --check runs its --check-citations first (main()), so one
# invocation covers both.
lint_table() {
  local py
  py=$(printf %q "$PY")
  printf '%s\n' \
    "check_skillset|.|$py -I skill/warmx/scripts/check_skillset.py" \
    "check_examples|.|$py -I skill/warmx/scripts/check_examples.py" \
    "fatal_tokens|.|$py -I skill/warmx/scripts/gen_fatal_tokens.py --check" \
    "build_schema|.|$py -I skill/stages/case-setup/scripts/build_schema.py --check" \
    "linelen|src|bash ../config/check_linelen.sh" \
    "papers_data|.|$py -I skill/papers/scripts/venue.py --lint"
}

do_lint() {
  local fails=0 n=0 name dir cmd log t0 rc
  py_floor
  outdir
  echo "lint: $ROOT  python: $(pyversion)"
  while IFS='|' read -r name dir cmd; do
    n=$((n + 1)); log=$OUT/lint_$name.txt; t0=$SECONDS
    ( cd "$ROOT/$dir" && eval "$cmd" ) </dev/null >"$log" 2>&1; rc=$?
    if [ $rc -eq 0 ]; then
      line PASS "$name" $((SECONDS - t0)) ""
    else
      fails=$((fails + 1))
      line FAIL "$name" $((SECONDS - t0)) "exit $rc, log $log"
      grep -m 8 -E 'FAIL|ERROR|DRIFT|TABLE SHAPE|Error' "$log" | cut -c1-200 \
        | sed 's/^/        /'
    fi
  done < <(lint_table)
  echo "lint: $n checks, $fails failed; logs in $OUT"
  [ $fails -eq 0 ]
}

# ---- suites -------------------------------------------------------------------
suite_names() {
  local d
  for d in "$ROOT"/skill/stages/*/tests "$ROOT"/skill/*/tests; do
    [ -d "$d" ] && basename "$(dirname "$d")"
  done
  [ -d "$ROOT/skill/stages/report/tests/js" ] && echo report-js
  return 0
}
suite_dir() {
  case $1 in report-js) echo skill/stages/report ;;
    *) if [ -d "$ROOT/skill/$1/tests" ]; then echo "skill/$1"
       else echo "skill/stages/$1"; fi ;; esac
}
# The report suite leaves its Node test to report-js, so neither runs twice.
suite_args() {
  case $1 in
    report) echo "tests --deselect tests/test_report_js.py::test_node_suite" ;;
    report-js) echo "tests/test_report_js.py" ;;
    *) echo "tests" ;;
  esac
}
# the pytest words of a suite: the one place that states them (suites, quick, measure)
PYTEST_OPTS="-q -rs -p no:cacheprovider"
suite_words() { echo "$PYTEST_OPTS $(suite_args "$1")"; }
suite_cmd() { echo "$(printf %q "$PY") -I -m pytest $(suite_words "$1")"; }
QUICK=skill/stages/develop/scripts/quick_tests.py
quick_cmd() { echo "$(printf %q "$PY") -I $(printf %q "$ROOT/$QUICK") run . $(suite_words "$1")"; }
on_compute() {
  [ -n "${PBS_JOBID:-}${SLURM_JOB_ID:-}${LSB_JOBID:-}" ] && return 0
  [ -n "${WARMX_COMPUTE_HOSTS:-}" ] && warmx_site_host_matches "$WARMX_COMPUTE_HOSTS"
}

# run_suite KIND:NAME (suite, quick or file:<test file>) -> $OUT/<kind>_<id>.res
run_suite() {
  local kind=${1%%:*} n=${1#*:} id log res t0=$SECONDS rc sum post cmd dir
  id=${n//\//_}; log=$OUT/${kind}_$id.txt; res=$OUT/${kind}_$id.res; dir=$(suite_dir "$n")
  case $kind in
    quick) cmd=$(quick_cmd "$n") ;;
    file) dir=${n%%/tests/*}; cmd="$(printf %q "$PY") -I -m pytest $PYTEST_OPTS"
          cmd="$cmd ${n#"$dir"/}" ;;
    *) cmd=$(suite_cmd "$n") ;;
  esac
  if [ "$n" = report-js ] && ! command -v node >/dev/null 2>&1 \
     && [ ! -x /usr/bin/node ]; then
    line FAIL "$n" 0 "node not found on PATH (the site profile names a copy)" >"$res"
    return
  fi
  mkdir -p "$OUT/tmp/$kind$id"
  ( cd "$ROOT/$dir" && export TMPDIR="$OUT/tmp/$kind$id" \
    && eval "$cmd" ) </dev/null >"$log" 2>&1; rc=$?
  sum=$(grep -E '(passed|failed|errors?|skipped|no tests ran).* in [0-9.]+s' "$log" \
        | tail -n 1 | sed -E 's/^=+ //; s/ =+$//')
  post=$(grep -m 1 '^postures not run:' "$log")
  if [ $rc -eq 0 ]; then
    line PASS "${n##*/}" $((SECONDS - t0)) "${sum}${post:+; $post}" >"$res"
  else
    line FAIL "${n##*/}" $((SECONDS - t0)) "exit $rc: ${sum:-no summary}, log $log" >"$res"
  fi
  # quick_tests.py's stale entries, bound warning and empty selection, under the line
  grep -E '^quick_tests: (stale|WARNING|.* has no quick test)' "$log" | cut -c1-200 | sed 's/^/        /' >>"$res"
}

do_suites() {
  local want=() all a n fails=0
  for a in "$@"; do
    case $a in
      -*) die "unknown option '$a'" ;;
      *) want+=("$a") ;;
    esac
  done
  all=$(suite_names)
  [ ${#want[@]} -gt 0 ] || want=($all)
  for n in "${want[@]}"; do
    grep -qx -- "$n" <<<"$all" || die "no suite '$n' (suites: $(echo $all))"
  done
  on_compute \
    || die "refusing suites on '$(hostname)', not a compute node (no batch job" \
           "id, no host name matching WARMX_COMPUTE_HOSTS): run them in a job, a" \
           "worker task or a held node's idle socket (the site profile); on this" \
           "host run one test file with 'checks.sh file <test file>'"
  commit_or_die suites
  py_floor
  outdir
  echo "suites: $ROOT  python: $(pyversion)  host: $(hostname)"
  run_side_by_side suites "${want[@]/#/suite:}"; fails=$?
  [ $fails -eq 0 ]
}

# ---- measure: each test file alone, for the slow lists -------------------------------
do_measure() {
  local want=() all a n jobs=32 margs=() rc
  while [ $# -gt 0 ]; do
    case $1 in
      --jobs) [ $# -ge 2 ] || die "--jobs needs a value"; jobs=$2; shift ;;
      -*) die "unknown option '$1'" ;;
      *) want+=("$1") ;;
    esac
    shift
  done
  case $jobs in ''|*[!0-9]*|0) die "--jobs needs a positive integer" ;; esac
  all=$(suite_names)
  for n in "${want[@]}"; do
    grep -qx -- "$n" <<<"$all" || die "no suite '$n' (suites: $(echo $all))"
    [ "$n" != report-js ] || die "report-js has no quick selection (one Node test)"
  done
  [ ${#want[@]} -gt 0 ] || want=($(grep -vx report-js <<<"$all"))
  on_compute \
    || die "refusing measure on '$(hostname)', not a compute node: it runs test files" \
           "side by side; run it in a job, a worker task or a held node's idle socket"
  commit_or_die measure
  py_floor
  outdir
  for n in "${want[@]}"; do margs+=(--args "$n" "$(suite_words "$n")"); done
  echo "measure: $ROOT  python: $(pyversion)  host: $(hostname)  jobs: $jobs"
  "$PY" -I "$ROOT/$QUICK" measure "$OUT" --root "$ROOT" --jobs "$jobs" "${margs[@]}" \
    "${want[@]}" </dev/null; rc=$?
  echo "measure: the slow lists from this table: python3 -I $QUICK write $OUT"
  return $rc
}

# run_side_by_side LABEL KIND:NAME... -> prints each result line; returns the failure count
run_side_by_side() {
  local label=$1 it res fails=0
  shift
  trap 'kill $(jobs -p) 2>/dev/null; exit 130' INT TERM
  for it in "$@"; do run_suite "$it" & done
  wait
  for it in "$@"; do
    res=${it#*:}; res=$OUT/${it%%:*}_${res//\//_}.res
    cat "$res"
    grep -q '^PASS' "$res" || fails=$((fails + 1))
  done
  echo "$label: $# run, $fails failed; logs in $OUT"
  return $fails
}

# commit_or_die WHAT: the suites read the commit of the tree under test
commit_or_die() {
  git -C "$ROOT" rev-parse -q --verify 'HEAD^{commit}' >/dev/null 2>&1 \
    || die "refusing $1 on a tree without a commit ($ROOT): tests of the" \
           "papers, postprocess and report suites read the commit of the tree" \
           "under test; run them in a checkout, e.g. a git worktree at the commit"
}

# ---- quick: a stage's suite minus its slow list ----------------------------------
do_quick() {
  local want=() all a n
  [ $# -ge 1 ] || die "quick needs a stage: checks.sh quick <stage> (one per call on a" \
                      "login node)"
  all=$(suite_names)
  for a in "$@"; do
    case $a in -*) die "unknown option '$a'" ;; esac
    grep -qx -- "$a" <<<"$all" || die "no suite '$a' (suites: $(echo $all))"
    [ "$a" != report-js ] || die "report-js has no quick selection (one Node test): run" \
                                 "'checks.sh suites report-js' on a compute node"
    case " ${want[*]} " in *" $a "*) ;; *) want+=("$a") ;; esac
  done
  [ ${#want[@]} -eq 1 ] || on_compute \
    || die "quick runs ONE stage per call on '$(hostname)', not a compute node:" \
           "'checks.sh quick <stage>', one call at a time; several side by side on a" \
           "compute node"
  commit_or_die quick
  py_floor
  outdir
  echo "quick: $ROOT  python: $(pyversion)  host: $(hostname)"
  run_side_by_side quick "${want[@]/#/quick:}"
  [ $? -eq 0 ]
}

# ---- affected: what a change takes ------------------------------------------------
# quick_tests.py affected prints "<stage> <form> <reason>": suite (a file of the stage
# other than its test modules, its tests/slow.list and the Node tests changed: a
# conftest.py, a helper or fixture data under tests/ included; report-js where the Node
# tests are reached), tests (only those; the changed test modules its slow list names
# follow), targeted (comments or docstrings alone, or a declared removal; the modules
# it selects follow) or quick (every other stage); under a declaration, a line
# "+ <path>:<line>: <text>" per line added outside tests/.  A stage in the tests or
# targeted form takes its quick tests plus each named module as one file: a selected
# module outside the slow list runs in the quick tests, so no test runs twice.
do_affected() {
  local base="" run=0 a out u form rest w items=() suites=() files=() quick=()
  local removal=() why="" whyset=0 decl="" rc
  while [ $# -gt 0 ]; do
    case $1 in
      --run) run=1 ;;
      --removal) [ $# -ge 2 ] && [ -n "$2" ] || die "--removal needs a stage name"
                 removal+=("$2"); shift ;;
      --why) [ $# -ge 2 ] || die "--why needs a text"; why=$2; whyset=1; shift ;;
      -*) die "unknown option '$1'" ;;
      *) [ -z "$base" ] || die "affected takes one base commit"; base=$1 ;;
    esac
    shift
  done
  [ -n "$base" ] || die "affected needs a base commit: checks.sh affected <base> [--run]" \
                        "[--removal NAME ... --why TEXT]"
  [ ${#removal[@]} -eq 0 ] || [ -n "${why//[[:space:]]/}" ] \
    || die "--removal needs --why <what the change removes>"
  [ $whyset -eq 0 ] || [ ${#removal[@]} -gt 0 ] \
    || die "--why states a declared removal: it needs --removal <stage>"
  [ $run -eq 0 ] || on_compute \
    || die "refusing affected --run on '$(hostname)', not a compute node: run" \
           "'checks.sh affected <base> --run' in a job or as a worker task (the tier of" \
           "the head that folds runs on a compute node); while developing, without" \
           "--run it prints the per-stage forms for this host"
  py_floor
  if [ ${#removal[@]} -gt 0 ]; then
    local dargs=()
    for a in "${removal[@]}"; do dargs+=(--removal "$a"); done
    out=$("$PY" -I "$ROOT/$QUICK" affected --root "$ROOT" "$base" "${dargs[@]}" \
            --why "$why") || exit 2
    decl="removal declared for ${removal[*]}: $why"
    echo "$decl"
  else
    out=$("$PY" -I "$ROOT/$QUICK" affected --root "$ROOT" "$base") || exit 2
  fi
  echo "affected since $base:"
  [ -z "$out" ] || printf '%s\n' "$out" | sed 's/^/  /'
  while read -r u form rest; do
    case $form in
      suite) suites+=("$u") ;;
      tests|targeted) quick+=("$u")
             for w in $rest; do
               case $w in skill/*/tests/*.py) files+=("$w") ;; esac
             done ;;
      quick) quick+=("$u") ;;
    esac
  done <<<"$out"
  local cs=skill/stages/develop/scripts/checks.sh
  [ ${#suites[@]} -eq 0 ] || echo "on a compute node: $cs suites ${suites[*]}"
  for w in "${files[@]}"; do echo "$cs file $w"; done
  if [ ${#quick[@]} -gt 0 ]; then
    if on_compute; then echo "$cs quick ${quick[*]}"
    else echo "$cs quick <stage>, one stage per call on this login node, for: ${quick[*]}"
    fi
  fi
  items=("${suites[@]/#/suite:}" "${files[@]/#/file:}" "${quick[@]/#/quick:}")
  [ ${#items[@]} -gt 0 ] || { echo "affected: no stage with tests"; return 0; }
  [ $run -eq 1 ] || return 0
  commit_or_die affected
  outdir
  echo "affected: $ROOT  python: $(pyversion)  host: $(hostname)"
  run_side_by_side affected "${items[@]}"; rc=$?
  if [ -n "$decl" ]; then
    echo "affected: $decl"
    grep '^+ ' <<<"$out" | sed 's/^/affected: /'
  fi
  [ $rc -eq 0 ]
}

# ---- one test file ------------------------------------------------------------
# file_target SPEC -> "SKILL_DIR|PATH_IN_SKILL" of a test file under a skill's
# tests/ directory (SPEC repository-relative, or a path from the current
# directory; a ::selector is kept on the path).
file_target() {
  local spec=$1 path sel="" abs rel dir sub
  case $spec in *::*) path=${spec%%::*}; sel=::${spec#*::} ;; *) path=$spec ;; esac
  if [ -f "$ROOT/$path" ]; then abs=$ROOT/$path
  elif [ -f "$path" ]; then abs=$(cd "$(dirname "$path")" && pwd)/$(basename "$path")
  else die "no test file '$path' (repository-relative, e.g. skill/warmx/tests/test_lints.py)"
  fi
  case $abs in "$ROOT"/*) rel=${abs#"$ROOT"/} ;; *) die "'$path' is not inside $ROOT" ;; esac
  case $rel in
    skill/*/tests/*) dir=${rel%%/tests/*} ;;
    *) die "'$rel' is not under a skill's tests/ directory" ;;
  esac
  sub=${rel#"$dir"/}
  case ${sub##*/} in test_*.py) ;; *) die "'$rel' is not a test file (test_*.py)" ;; esac
  on_compute || for n in $(suite_names); do
    [ "$(suite_dir "$n")" = "$dir" ] || continue
    case "$(suite_cmd "$n") " in
      *" $sub "*) die "'$rel' is the whole suite $n: run 'checks.sh suites $n' on a" \
                      "compute node" ;;
    esac
  done
  echo "$dir|$sub$sel"
}

do_file() {
  [ $# -ge 1 ] || die "file needs a test file: checks.sh file <test file> [pytest args]"
  local tgt dir sub a prev="" tmp rc
  tgt=$(file_target "$1") || exit 2
  shift
  dir=${tgt%%|*}; sub=${tgt#*|}
  # pytest takes every bare word as a further file or directory to collect, so
  # a bare word is admitted only as the value of an option that takes one
  for a in "$@"; do
    case $prev in
      -k|-m|-o|-p|-r|-W|-c|--deselect|--ignore|--ignore-glob|--tb|--maxfail \
      |--durations|--basetemp|--rootdir|--confcutdir|--log-level|--junitxml) ;;
      *) case $a in
           -?*) ;;
           *) die "file runs ONE test file: '$a' would be collected beside it" \
                  "(several files or a suite: 'checks.sh suites', on a compute node)" ;;
         esac ;;
    esac
    prev=$a
  done
  py_floor
  tmp=$(mktemp -d "${TMPDIR:-/tmp}/warmx_file.XXXXXX") \
    || die "cannot create a temporary directory"
  echo "file: $dir/$sub  python: $(pyversion)  host: $(hostname)"
  # shellcheck disable=SC2086 # PYTEST_OPTS is a list of words
  ( cd "$ROOT/$dir" && TMPDIR=$tmp exec "$PY" -I -m pytest $PYTEST_OPTS "$sub" "$@" ) \
    </dev/null; rc=$?
  rm -rf "$tmp"
  case $rc in 0) return 0 ;; 4) return 2 ;; *) return 1 ;; esac
}

# ---- list -------------------------------------------------------------------
do_list() {
  local name dir cmd n
  cat <<'EOF'
Verification tiers (skill/stages/develop/SKILL.md, Verification tiers), by changed paths:
  lint                every change: checks.sh lint; Sphinx on a compute node if doc/
                      changed
  tool                a script, test, generator or format under skill/: checks.sh file
                      <file> or checks.sh quick <stage> while developing; on the head
                      that folds, on compute, checks.sh affected <base> --run: the
                      suite of each stage whose logic changed, the changed test
                      modules its slow list names, the quick tests of every other
                      stage (also for a src/, config/ or doc/ change other than
                      pages); comments or docstrings alone, or --removal <stage>
                      --why <text> for a change that only removes: the quick tests,
                      the changed test modules, those that import or name a changed
                      file other than one changed in comments alone, the text
                      readers where comments or docstrings changed and, declared,
                      the fixture holders; a reading of the changed behaviour
  programs unchanged  src/ or config/ altering no program: both builds; each program
                      compared with the milestone (checksum or fn_identity.py); no runs
  solver              other src/ or config/: both builds; first execution of new code;
                      the AMR core list whole against the milestone snapshot (each
                      arm from its own tree where a deck key is renamed or removed),
                      the verify core list whole on the candidate; rows flagged d
                      under the debug build (30 min of one node); a shared-core
                      change adds, before the fold, the short restart of the
                      maintained decks, the milestone against the candidate
                      (about 15 min; 45 where a trunk is written)
  results moved       the solver tier, a mechanism statement, a discriminating
  by intent           certificate, moved core rows listed (AMR_REBASE), the extended
                      rows of the edited directories; where a production path is
                      reached, one NZ2D W3 window (about 2 node-hours more)
  extended reading    due weekly on solver folds and on the commit from which
                      results are published: all four lists as a one-program reading
                      (AMR_NEW_ROWS='.*'); physics gates; the debug subset and the
                      pattern-filled passes; the short restart of the maintained
                      decks; a cost reading (skill/stages/perf)
EOF
  echo "lint (from the repository root unless a directory is named):"
  while IFS='|' read -r name dir cmd; do
    printf '  %-15s %s%s\n' "$name" "$([ "$dir" = . ] || echo "[in $dir] ")" "$cmd"
  done < <(lint_table)
  echo "suites (found in this tree; each from its directory, in parallel; a compute node only):"
  for n in $(suite_names); do
    printf '  %-15s [in %s] %s\n' "$n" "$(suite_dir "$n")" "$(suite_cmd "$n")"
  done
  echo "file (one test file, admitted on a login node; from its skill directory):"
  printf '  %-15s [in <skill>] %s -I -m pytest %s' "file" "$(printf %q "$PY")" "$PYTEST_OPTS"
  echo " tests/<file> [pytest args]"
  echo "quick (a stage's test files minus its tests/slow.list; one per call on a login node):"
  printf '  %-15s [in <skill>] %s\n' "quick" "$(quick_cmd "<stage>")"
  echo "measure (each test file of a stage alone, side by side; a compute node only):"
  printf '  %-15s %s -I %s measure <out> --jobs 32 --args <stage> "<suite words>" <stage>\n' \
    "measure" "$(printf %q "$PY")" "$QUICK"
}

case ${1:-} in
  lint) shift; [ $# -eq 0 ] || die "lint takes no argument"; do_lint ;;
  suites) shift; do_suites "$@" ;;
  measure) shift; do_measure "$@" ;;
  quick) shift; do_quick "$@" ;;
  affected) shift; do_affected "$@" ;;
  file) shift; do_file "$@" ;;
  --list|list) do_list ;;
  -h|--help) sed -n '2,/^# Exit/s/^# \{0,1\}//p' "$0" ;;
  *) sed -n '2,/^# Exit/s/^# \{0,1\}//p' "$0" >&2; exit 2 ;;
esac
