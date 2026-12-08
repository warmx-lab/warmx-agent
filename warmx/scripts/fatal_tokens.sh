# fatal_tokens.sh - the solver-fatal token set, as a sourceable shell fragment.
#
# GENERATED from warmx/reference/fatal-tokens.tsv by
# skill/warmx/scripts/gen_fatal_tokens.py.  DO NOT EDIT: edit the table and
# rerun `gen_fatal_tokens.py --write`; `--check` fails the skill lint on drift.
#
# Use it instead of pasting a grep into a worker task body or a battery script:
#
#   . <skill>/warmx/scripts/fatal_tokens.sh
#   warmx_fatal_lines run.log            # one "N:line" row per matched line
#
# The one function serves every usage shape the consumers need:
#   count    n=$(warmx_fatal_lines run.log | wc -l)
#   boolean  [ -n "$(warmx_fatal_lines run.log)" ] && echo FATAL
#   tail     warmx_fatal_lines run.log | tail -3
#
# A line is fatal when it matches WARMX_FATAL_CI (case-insensitive) or
# WARMX_FATAL_CS (case-sensitive), or when it matches WARMX_FATAL_CX
# (case-insensitive) and does NOT also carry a WARMX_FATAL_EXCL fixed string.
# The exclusion is scoped to the CX class alone, so a benign note can never
# mask an independent CI/CS alternative that fired on the same line.  -a is
# passed to every grep: archived run.log files do contain NUL bytes.
#
# skill/stages/check-run/scripts/run_state.py (the run-state library every
# reader of a run's state calls) carries the same set as a generated Python
# mirror; the two are asserted to select the same lines by the check-run pytest
# suite (tests/test_fatal_tokens.py, tests/test_run_state.py).
WARMX_FATAL_SHA1='8b8d403a0b4e1fb0744b866e7bce22be51ee0511'
WARMX_FATAL_CI='forrtl|severe[ 	]*\(|segmentation|sigsegv|MPI_ABORT|BAD TERMINATION|killed by signal|Fatal error|exited with non-zero status'
WARMX_FATAL_CS='ERROR STOP|Error termination|^[^A-Za-z]*ERROR:|^[^A-Za-z]*Error:|\*\*\* ERROR:|^[ 	]*STOP[ 	]+[1-9][0-9]*[ 	]*$'
WARMX_FATAL_CX='floating[- ]point exception'
WARMX_FATAL_EXCL='floating-point exceptions are signalling'

# Fail loud rather than silently: an empty ERE makes grep match EVERY line, and
# an undefined warmx_fatal_lines makes every consumer read a log as clean.
if [ -z "${WARMX_FATAL_CI:-}" ] || [ -z "${WARMX_FATAL_CS:-}" ] || \
   [ -z "${WARMX_FATAL_CX:-}" ] || [ -z "${WARMX_FATAL_EXCL:-}" ]; then
  echo "fatal_tokens.sh: EMPTY token set - regenerate it from warmx/reference/fatal-tokens.tsv" >&2
  return 1 2>/dev/null || exit 1
fi

warmx_fatal_lines() {   # warmx_fatal_lines <logfile> -> "N:line" rows, deduped
  # LC_ALL=C is load-bearing, not hygiene.  In a UTF-8 locale (the site default
  # is LANG=en_US.UTF-8) GNU grep resolves [^A-Za-z] by COLLATION and refuses to
  # classify invalid multibyte bytes, so the two anchored located-refusal rows
  # and the bare-STOP row silently stop matching a line preceded by non-ASCII
  # bytes -- while the run_state.py mirror, which decodes the log as UTF-8 with
  # replacement, still matches it.  The set must select the SAME lines in
  # both dialects, so the byte dialect is pinned per command here rather than
  # left to the caller's environment.  The prefixes are per-command on purpose:
  # sourcing this fragment must not reach into the caller's locale.
  { LC_ALL=C grep -aniE "$WARMX_FATAL_CI" "$1"
    LC_ALL=C grep -anE  "$WARMX_FATAL_CS" "$1"
    LC_ALL=C grep -aniE "$WARMX_FATAL_CX" "$1" \
      | LC_ALL=C grep -aviF "$WARMX_FATAL_EXCL"
  } 2>/dev/null | LC_ALL=C sort -t: -k1,1n -u
}
