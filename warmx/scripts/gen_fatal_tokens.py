#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_fatal_tokens.py - build every consumer of the solver-fatal token set from
one hand-edited table, and fail on drift.

Source of truth: skill/warmx/reference/fatal-tokens.tsv (issue #217).  Before
this generator the same domain fact -- which run.log strings mean "this run
terminated abnormally" -- was written out independently in five shell literals,
one Python regular expression and two documentation recipes, in three dialects,
with no checker.  They had drifted: the shell sets could not see a SIGSEGV
abort (gfortran capitalizes "Segmentation fault" and the sets matched
"segmentation" case-sensitively), the debug triage script matched "ERROR:"
case-insensitively and reported a lowercase advisory line as a termination, and
the byte-gate preamble carried neither the launcher exit line nor a bare
"STOP <n>".

GENERATED targets (rewritten in place by --write, diffed by --check):
  warmx/scripts/fatal_tokens.sh                 whole file (sourceable fragment)
  stages/check-run/scripts/run_state.py         sentinel-delimited block (the
                                                run-state library, which
                                                check_outputs.py imports)
  stages/run/reference/worker-queue.md          sentinel-delimited block
  examples/IonoAMR/README.md                    sentinel-delimited block

CHECKED consumers (not generated -- asserted free of forked literals and
asserted to reach the set through the generated artifacts):
  stages/run/scripts/worker.sh, stages/debug/scripts/triage.sh,
  stages/validate/scripts/gate_common.sh

DECLARED DELTAS (see EXCEPTIONS below) are consumer greps that deliberately do
NOT equal the shared set.  Each carries the reason the checker prints, and each
is asserted still present, so a declaration cannot rot silently.

Usage:
  gen_fatal_tokens.py --check    build in memory, diff the targets (exit 1 on drift)
  gen_fatal_tokens.py --write    rewrite the targets in place
  gen_fatal_tokens.py --print    show the built patterns and the token-set sha1

Stdlib only; no solver, no run data, no network.
"""
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.normpath(os.path.join(HERE, "..", ".."))    # skill/warmx/scripts -> skill/
TSV_REL = "warmx/reference/fatal-tokens.tsv"
TSV = os.path.join(SKILL, TSV_REL)

FRAGMENT_REL = "warmx/scripts/fatal_tokens.sh"
PY_REL = "stages/check-run/scripts/run_state.py"
WQ_REL = "stages/run/reference/worker-queue.md"
AMR_REL = "examples/IonoAMR/README.md"

# Consumers that must carry NO forked literal of the set.  run_state.py and
# check_outputs.py are deliberately absent: the first hosts the generated block,
# the second imports it and names tokens in prose.
LITERAL_FREE = ("stages/run/scripts/worker.sh",
                "stages/debug/scripts/triage.sh",
                "stages/validate/scripts/gate_common.sh")
# Literals whose presence in a LITERAL_FREE file means a fork was hand-added
# back.  Case-sensitive on purpose: the lowercase prose words ("fatal", "abort")
# in the display greps are not forks of this set.
FORK_MARKERS = ("forrtl", "MPI_ABORT", "BAD TERMINATION", "ERROR STOP",
                "Error termination", "severe \\(", "sigsegv",
                "exited with non-zero status")
# Every LITERAL_FREE consumer must reach the set through the fragment.
SOURCE_MARKER = "fatal_tokens.sh"

# The measured residual narrowing the anchored located-refusal rows introduce
# for the two consumers whose OLD literal matched `ERROR:` unanchored.  It is
# declared here, and asserted present in each consumer's own source comment, so
# the landing cannot be read as pure added coverage.
_ANCHOR_NARROWING = (
    "DECLARED NARROWING, measured.  The shared set anchors its located-refusal "
    "rows (^[^A-Za-z]*ERROR:), so it no longer matches an unanchored mid-line "
    "ERROR: the way this consumer's old literal did.  Replayed over the 910 "
    "archived worker logs the anchoring drops 5: FOUR are battery ledgers "
    "echoing a DELIBERATELY provoked refusal behind a per-arm tag prefix "
    "(20260813a_b189191, _v2, _v3, 20260814p_flipret2) -- false positives the "
    "narrowing removes -- and ONE was a genuine make failure "
    "(20260813u_i58_padding), which the tool_error row restores.  Over the 3906 "
    "archived run.log files the anchoring drops 0, so no byte-gate arm moves.")

# Declared per-consumer deltas: (path, anchor text that must still be present,
# reason printed with any reported delta).
EXCEPTIONS = (
    ("stages/validate/scripts/gate_common.sh",
     "nerr=$(grep -ac 'ERROR' run.log)",
     "DECLARED STRICTER, kept.  The separate bare-ERROR counter is a superset "
     "of the shared set's ERROR: rows and is the only consumer that catches an "
     "AddressSanitizer abort (==<pid>==ERROR:).  Measured over 3873 archived "
     "run.log files it fires without a shared-set match in 3, all 3 genuine.  "
     "Folding it into the shared set would LOOSEN a byte gate."),
    ("stages/check-run/scripts/run_health.sh",
     "grep -in -E 'error|warn|nan'",
     "DECLARED OUT OF SCOPE.  A live-monitoring DISPLAY grep, deliberately "
     "blanket and advisory-only; stages/check-run/SKILL.md records why that "
     "spelling must never be a verdict path.  It is not a fatal-token set."),
) + tuple(
    (rel, "no longer matches an unanchored mid-line", _ANCHOR_NARROWING)
    for rel in ("stages/run/scripts/worker.sh",
                "stages/debug/scripts/triage.sh"))

BEGIN = "BEGIN GENERATED fatal-token"
END = "END GENERATED fatal-token"


# ---------------------------------------------------------------- the table --
def load_rows(path=TSV):
    """[(id, cls, pattern, consumers, note)] in file order, comments dropped."""
    rows = []
    with open(path) as f:
        for ln, raw in enumerate(f, 1):
            line = raw.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            cols = line.split("\t")
            if len(cols) != 5:
                die("%s:%d: expected 5 tab-separated columns, got %d"
                    % (TSV_REL, ln, len(cols)))
            rid, cls, pat, cons, note = cols
            if cls not in ("ci", "cs", "cx", "excl"):
                die("%s:%d: unknown class %r" % (TSV_REL, ln, cls))
            if not pat:
                die("%s:%d: empty pattern" % (TSV_REL, ln))
            if "'" in pat or '"' in pat:
                die("%s:%d: pattern contains a quote; it cannot be emitted into "
                    "a single-quoted shell string" % (TSV_REL, ln))
            if len(pat) - len(pat.rstrip("\\")) & 1:
                die("%s:%d: pattern ends in an odd number of backslashes; it "
                    "would escape the closing quote of the emitted Python raw "
                    "string" % (TSV_REL, ln))
            rows.append((rid, cls, pat, cons, note))
    for cls in ("ci", "cs", "cx", "excl"):
        if not [r for r in rows if r[1] == cls]:
            die("%s: class %r has no rows; every consumer would degrade to a "
                "match-everything pattern" % (TSV_REL, cls))
    return rows


def die(msg):
    sys.stderr.write("gen_fatal_tokens: %s\n" % msg)
    raise SystemExit(2)


def of_class(rows, cls):
    return [r[2] for r in rows if r[1] == cls]


def token_sha1(rows):
    """sha1 over the canonical class+pattern serialization, in row order."""
    blob = "".join("%s\t%s\n" % (r[1], r[2]) for r in rows)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


def shell_pat(p):
    r"""The pattern as POSIX ERE.  The one generator-owned translation: POSIX
    bracket expressions do not interpret \t, so it becomes a literal TAB."""
    return p.replace("\\t", "\t")


def py_pat(p):
    """The pattern as a Python regular expression (raw-string body, verbatim)."""
    return p


def alt(pats, xform):
    return "|".join(xform(p) for p in pats)


# ------------------------------------------------------------- the fragment --
def render_fragment(rows):
    ci = alt(of_class(rows, "ci"), shell_pat)
    cs = alt(of_class(rows, "cs"), shell_pat)
    cx = alt(of_class(rows, "cx"), shell_pat)
    excl = "\n".join(of_class(rows, "excl"))       # grep -F: one per line
    return """\
# fatal_tokens.sh - the solver-fatal token set, as a sourceable shell fragment.
#
# GENERATED from %s by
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
WARMX_FATAL_SHA1='%s'
WARMX_FATAL_CI='%s'
WARMX_FATAL_CS='%s'
WARMX_FATAL_CX='%s'
WARMX_FATAL_EXCL='%s'

# Fail loud rather than silently: an empty ERE makes grep match EVERY line, and
# an undefined warmx_fatal_lines makes every consumer read a log as clean.
if [ -z "${WARMX_FATAL_CI:-}" ] || [ -z "${WARMX_FATAL_CS:-}" ] || \\
   [ -z "${WARMX_FATAL_CX:-}" ] || [ -z "${WARMX_FATAL_EXCL:-}" ]; then
  echo "fatal_tokens.sh: EMPTY token set - regenerate it from %s" >&2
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
    LC_ALL=C grep -aniE "$WARMX_FATAL_CX" "$1" \\
      | LC_ALL=C grep -aviF "$WARMX_FATAL_EXCL"
  } 2>/dev/null | LC_ALL=C sort -t: -k1,1n -u
}
""" % (TSV_REL, token_sha1(rows), ci, cs, cx, excl, TSV_REL)


# ------------------------------------------------------- the Python mirror ---
def _wrap_alt(pats, indent, width=72):
    """Pack alternatives into adjacent raw-string literals, splitting only after
    a '|' so no literal ever ends in a backslash."""
    parts, cur = [], ""
    for i, p in enumerate(pats):
        piece = py_pat(p) + ("|" if i < len(pats) - 1 else "")
        if cur and len(cur) + len(piece) > width:
            parts.append(cur)
            cur = piece
        else:
            cur += piece
    if cur:
        parts.append(cur)
    return ("\n" + indent).join('r"%s"' % p for p in parts)


def render_py_block(rows):
    ci = _wrap_alt(of_class(rows, "ci"), " " * 4)
    cs = _wrap_alt(of_class(rows, "cs"), " " * 4)
    cx = _wrap_alt(of_class(rows, "cx"), " " * 4)
    excl = "".join('\n    "%s",' % p for p in of_class(rows, "excl"))
    return """\
# --- %s set (%s) ---
# Generated mirror of the shell fragment warmx/scripts/fatal_tokens.sh; rebuild
# BOTH with `python3 skill/warmx/scripts/gen_fatal_tokens.py --write`.  Every
# pattern is written once, in the syntax POSIX ERE and Python re share exactly
# (no groups of any kind -- a capturing group turns findall into tuples and
# reports the non-participating alternatives as '' -- no lookaround, no \\d/\\s).
# A line is fatal when FATAL_CI_RE (case-insensitive) or FATAL_CS_RE
# (case-sensitive) matches it, or when FATAL_CX_RE matches it and the line does
# NOT also carry a FATAL_EXCL fixed string.  The case-sensitive rows are what
# keeps a lowercase prose "error:" out; the CX exclusion is what keeps
# gfortran's benign exit-time IEEE note out without a lookahead POSIX ERE
# cannot express.
FATAL_SET_SHA1 = "%s"
FATAL_CI_RE = re.compile(
    %s,
    re.I | re.M)
FATAL_CS_RE = re.compile(
    %s,
    re.M)
FATAL_CX_RE = re.compile(
    %s,
    re.I | re.M)
FATAL_EXCL = (%s
)
# --- %s set ---""" % (BEGIN, TSV_REL, token_sha1(rows), ci, cs, cx, excl, END)


# ------------------------------------------------------- documentation copies --
def _literal_expansion(rows, log, indent=""):
    ci = alt(of_class(rows, "ci"), shell_pat)
    cs = alt(of_class(rows, "cs"), shell_pat)
    cx = alt(of_class(rows, "cx"), shell_pat)
    excl = "\n".join(of_class(rows, "excl"))
    return ("%s{ LC_ALL=C grep -aniE '%s' %s\n"
            "%s  LC_ALL=C grep -anE  '%s' %s\n"
            "%s  LC_ALL=C grep -aniE '%s' %s | LC_ALL=C grep -aviF '%s'\n"
            "%s} | LC_ALL=C sort -t: -k1,1n -u"
            % (indent, ci, log, indent, cs, log,
               indent, cx, log, excl, indent))


def render_wq_block(rows):
    return """\
<!-- %s-grep (%s) -->
```bash
# canonical - source the ONE maintained set (no paste, no fork).  GUARD BOTH
# steps: a failed `.` does NOT exit a non-interactive bash, and an undefined
# warmx_fatal_lines yields an empty result that reads exactly like a clean log,
# so an unguarded source fails OPEN.
. <skill>/warmx/scripts/fatal_tokens.sh \\
  || { echo "cannot source fatal_tokens.sh"; exit 2; }
type warmx_fatal_lines >/dev/null 2>&1 \\
  || { echo "fatal_tokens.sh did not define warmx_fatal_lines"; exit 2; }
warmx_fatal_lines done/<name>.log        # prints nothing on a clean log

# literal expansion of the same set, for a standalone paste with no skill tree.
# Regenerate it with gen_fatal_tokens.py --write; never hand-edit it here.
%s
```
<!-- %s-grep -->""" % (BEGIN, TSV_REL, _literal_expansion(rows, "done/<name>.log"),
                       END)


def render_amr_block(rows):
    return """\
# --- %s-grep (%s) ---
# Both steps are GUARDED: a failed `.` does not exit a non-interactive bash, and
# an undefined warmx_fatal_lines returns nothing -- indistinguishable from a
# clean log -- so an unguarded source would fail OPEN.  The fragment is reached
# from the example directory $EX (skill/examples/IonoAMR of the checkout).
. "$EX/../../warmx/scripts/fatal_tokens.sh" \\
  || { echo "FAIL cannot source fatal_tokens.sh"; exit 2; }   # the ONE set
type warmx_fatal_lines >/dev/null 2>&1 \\
  || { echo "FAIL fatal_tokens.sh did not define warmx_fatal_lines"; exit 2; }
[ -n "$(warmx_fatal_lines $RUN/run.log)" ] && { echo "FAIL fatal token"; exit 1; }
# Literal expansion of the same set, if no skill tree is reachable:
%s
# --- %s-grep ---""" % (BEGIN, TSV_REL,
                        "\n".join("#   " + l for l in
                                  _literal_expansion(rows, "$RUN/run.log").split("\n")),
                        END)


# ------------------------------------------------------------ block splicing --
def splice(text, block, path_rel):
    """Replace the BEGIN..END region of `text` with `block`."""
    lines = text.split("\n")
    b = [i for i, l in enumerate(lines) if BEGIN in l]
    e = [i for i, l in enumerate(lines) if END in l]
    if len(b) != 1 or len(e) != 1 or e[0] < b[0]:
        die("%s: expected exactly one '%s' line and one following '%s' line "
            "(got %d/%d)" % (path_rel, BEGIN, END, len(b), len(e)))
    return "\n".join(lines[:b[0]] + block.split("\n") + lines[e[0] + 1:])


def build(rows):
    """{relative path: full expected file text}."""
    out = {FRAGMENT_REL: render_fragment(rows)}
    for rel, block in ((PY_REL, render_py_block(rows)),
                       (WQ_REL, render_wq_block(rows)),
                       (AMR_REL, render_amr_block(rows))):
        with open(os.path.join(SKILL, rel)) as f:
            out[rel] = splice(f.read(), block, rel)
    return out


# ---------------------------------------------------------- consumer checks --
def consumer_problems():
    probs = []
    for rel in LITERAL_FREE:
        path = os.path.join(SKILL, rel)
        with open(path, errors="replace") as f:
            lines = f.read().split("\n")
        for i, line in enumerate(lines, 1):
            for mark in FORK_MARKERS:
                if mark in line:
                    probs.append("%s:%d: forked fatal-token literal %r - use "
                                 "the sourced fragment" % (rel, i, mark))
        if SOURCE_MARKER not in "\n".join(lines):
            probs.append("%s: does not source %s" % (rel, FRAGMENT_REL))
    for rel, anchor, reason in EXCEPTIONS:
        path = os.path.join(SKILL, rel)
        if not os.path.isfile(path):
            probs.append("%s: declared-delta host is missing" % rel)
            continue
        with open(path, errors="replace") as f:
            if anchor not in f.read():
                probs.append("%s: declared delta %r is gone - re-adjudicate it "
                             "and update EXCEPTIONS.  Recorded reason: %s"
                             % (rel, anchor, reason))
    return probs


# ----------------------------------------------------------------- entry pt --
def main(argv):
    mode = "check"
    for a in argv[1:]:
        if a in ("--check", "--write", "--print"):
            mode = a[2:]
        elif a in ("-h", "--help"):
            print(__doc__)
            return 0
        else:
            die("unknown argument %r (see --help)" % a)

    rows = load_rows()
    sha = token_sha1(rows)
    built = build(rows)

    if mode == "print":
        print("FATAL-SET %s  (%d rows from %s)" % (sha, len(rows), TSV_REL))
        for cls in ("ci", "cs", "cx"):
            print("  %-4s %s" % (cls, alt(of_class(rows, cls), py_pat)))
        print("  excl %s" % " | ".join(of_class(rows, "excl")))
        return 0

    if mode == "write":
        n = 0
        for rel, text in sorted(built.items()):
            path = os.path.join(SKILL, rel)
            old = open(path).read() if os.path.isfile(path) else None
            if old != text:
                with open(path, "w") as f:
                    f.write(text)
                n += 1
                print("  rewrote %s" % rel)
        print("FATAL-TOKEN GEN: %s  targets rewritten=%d/%d" % (sha, n, len(built)))
        probs = consumer_problems()
        for p in probs:
            print("    [FAIL] %s" % p)
        print("  >>> RESULT:", "CLEAN" if not probs else "PROBLEMS (resolve the above)")
        return 0 if not probs else 1

    drift = []
    for rel, text in sorted(built.items()):
        path = os.path.join(SKILL, rel)
        if not os.path.isfile(path):
            drift.append("%s: MISSING (run --write)" % rel)
            continue
        if open(path).read() != text:
            drift.append("%s: differs from the table projection (run --write)" % rel)
    probs = drift + consumer_problems()
    print("FATAL-TOKEN CHECK: %s" % TSV_REL)
    print("  token-set sha1=%s  rows=%d  generated targets=%d  consumers=%d"
          % (sha, len(rows), len(built), len(LITERAL_FREE)))
    print("  declared deltas: %d" % len(EXCEPTIONS))
    for rel, anchor, reason in EXCEPTIONS:
        print("    %s -- %s" % (rel, reason.split(".")[0]))
    for p in probs:
        print("    [FAIL] %s" % p)
    print("  >>> RESULT:", "CLEAN" if not probs else "DRIFT (run --write / fix the consumer)")
    return 0 if not probs else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
