"""Drift and dialect tests for the shared solver-fatal token set (issue #217).

The set is maintained once, in skill/warmx/reference/fatal-tokens.tsv, and
emitted by skill/warmx/scripts/gen_fatal_tokens.py into four generated targets:
the sourceable shell fragment warmx/scripts/fatal_tokens.sh, the block inside
the run-state library run_state.py (which check_outputs.py imports and
re-exports), and the two documentation recipes. Before that table the same
domain fact was written out independently in five shell literals and one Python
regular expression, in three dialects, with no checker -- and they had drifted.

What this module pins, in the order the acceptance criteria list them:
  T1  the generator reports no drift on the committed tree
  T2  no consumer carries a forked literal any more
  T3  the Python mirror equals the table projection exactly
  T4  the shell fragment and the Python mirror select the SAME lines
  T5  each declared per-consumer delta is still real and still declared
  T6  neither compiled pattern has a capturing group
  T7  the two documentation copies equal the generator's projection

T4 is the assertion that actually proves the two dialects agree; it runs the
real fragment through bash with an explicit environment, so an exported shell
function cannot stand in for the site grep the scripts will use.

    python3 -m pytest skill/stages/check-run/tests/test_fatal_tokens.py -x -q
"""
import os
import re
import subprocess
import sys

import pytest

import check_outputs as co        # conftest puts ../scripts on sys.path
import run_state as RS

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.normpath(os.path.join(HERE, "..", "..", ".."))     # skill/
GEN_DIR = os.path.join(SKILL, "warmx", "scripts")
if GEN_DIR not in sys.path:
    sys.path.insert(0, GEN_DIR)

import gen_fatal_tokens as gen    # noqa: E402  (path set above)

FRAGMENT = os.path.join(SKILL, gen.FRAGMENT_REL)
ROWS = gen.load_rows()


# --------------------------------------------------------------- helpers ----
# The consumers run under whatever locale the caller has; the site default is
# LANG=en_US.UTF-8 with LC_ALL unset. GNU grep resolves a bracket expression by
# COLLATION in a UTF-8 locale and refuses to classify invalid multibyte bytes,
# so the anchored rows behave differently there unless the fragment pins the
# byte dialect itself. Every dialect test therefore runs under BOTH.
LOCALES = ["C", "en_US.UTF-8"]


def _locale_available(name):
    if name == "C":
        return True
    p = subprocess.run(["locale", "-a"], stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL)
    have = {l.strip().lower().replace("-", "")
            for l in p.stdout.decode(errors="replace").split("\n")}
    return name.lower().replace("-", "") in have


def shell_fatal_lines(path, locale="C"):
    """Line numbers warmx_fatal_lines() selects, via the real fragment.

    The environment is replaced wholesale so an exported shell function cannot
    shadow grep/sort, and --noprofile --norc keeps the login shell's wrappers
    out: what runs here is what runs in a worker task body on a compute node.
    `locale` sets the AMBIENT locale only -- the fragment is expected to pin its
    own byte dialect per command, so the result must not depend on it.
    """
    script = '. "%s"\nwarmx_fatal_lines "%s"\n' % (FRAGMENT, path)
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
           "HOME": os.environ.get("HOME", "/tmp"),
           "LANG": locale, "LC_ALL": locale}
    p = subprocess.run(["bash", "--noprofile", "--norc", "-c", script],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    assert p.returncode == 0, p.stderr.decode(errors="replace")
    out = p.stdout.decode(errors="replace")
    return [int(l.split(":", 1)[0]) for l in out.split("\n") if l.strip()]


def py_fatal_lines(text):
    """Line numbers the generated Python mirror selects (run_state.fatal_lines():
    a line is fatal on a CI or CS match, or on a CX match with no EXCL string)."""
    return [n for n, _line in RS.fatal_lines(text)]


# --------------------------------------------------------- T1 / T2 -- drift --
def test_t1_generator_reports_no_drift():
    """The umbrella assertion: --check fails if ANY generated target or any
    checked consumer was hand-edited away from the table."""
    p = subprocess.run([sys.executable,
                        os.path.join(GEN_DIR, "gen_fatal_tokens.py"), "--check"],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    assert p.returncode == 0, p.stdout.decode(errors="replace")


@pytest.mark.parametrize("rel", gen.LITERAL_FREE)
def test_t2_no_consumer_carries_a_forked_literal(rel):
    """The regression that catches a future hand-added fork: the consumers reach
    the set through the sourced fragment and hold no copy of it."""
    text = open(os.path.join(SKILL, rel), errors="replace").read()
    for mark in gen.FORK_MARKERS:
        assert mark not in text, "%s still carries the literal %r" % (rel, mark)
    assert gen.SOURCE_MARKER in text, "%s does not source the fragment" % rel


# ------------------------------------------------------- T3 -- round trip ----
def test_t3_python_mirror_equals_the_table_projection():
    ci = gen.alt(gen.of_class(ROWS, "ci"), gen.py_pat)
    cs = gen.alt(gen.of_class(ROWS, "cs"), gen.py_pat)
    cx = gen.alt(gen.of_class(ROWS, "cx"), gen.py_pat)
    assert RS.FATAL_CI_RE.pattern == ci
    assert RS.FATAL_CS_RE.pattern == cs
    assert RS.FATAL_CX_RE.pattern == cx
    assert list(RS.FATAL_EXCL) == gen.of_class(ROWS, "excl")
    assert RS.FATAL_SET_SHA1 == gen.token_sha1(ROWS)


def test_t3_check_outputs_reexports_the_library_set():
    """The report's build test and this suite read the set as check_outputs'
    attributes; they are the library's own objects, never a second copy."""
    for n in ("FATAL_SET_SHA1", "FATAL_CI_RE", "FATAL_CS_RE", "FATAL_CX_RE",
              "FATAL_EXCL"):
        assert getattr(co, n) is getattr(RS, n), n
    assert gen.PY_REL == "stages/check-run/scripts/run_state.py"


def test_t3_case_flags_are_what_the_classes_declare():
    """A case-insensitive CS pattern would re-open the lowercase-'error:' prose
    class the split exists to close."""
    assert RS.FATAL_CI_RE.flags & re.I
    assert RS.FATAL_CX_RE.flags & re.I
    assert not (RS.FATAL_CS_RE.flags & re.I)
    for r in (RS.FATAL_CI_RE, RS.FATAL_CS_RE, RS.FATAL_CX_RE):
        assert r.flags & re.M


def test_t3_shell_projection_expands_tab_escapes():
    r"""POSIX bracket expressions do not interpret \t, so the shell projection
    carries a literal TAB where the Python mirror carries the escape."""
    frag = open(FRAGMENT).read()
    assert "[ \t]" in frag              # literal tab inside the bracket
    assert "[ \\t]" not in frag         # never the two-character escape


# ------------------------------------------ T4 -- the two dialects agree -----
FIXTURES = [
    # --- genuine terminations the shell sets used to miss -------------------
    ("segv", "Program received signal SIGSEGV: Segmentation fault - invalid "
             "memory reference.\n"),
    ("segv_backtrace", "Backtrace for this error:\n"
                       "Program received signal SIGSEGV: Segmentation fault\n"
                       "#0  0x7f2a in ???\n"),
    ("asan", "==1817673==ERROR: AddressSanitizer: stack-buffer-overflow on "
             "address 0x7f2a\n"),
    ("asan_many", "".join("==%d==ERROR: AddressSanitizer: heap-use-after-free\n"
                          % (1000 + i) for i in range(4))),
    ("launcher_exit", "mpirun noticed that process rank 3 with PID 0 exited "
                      "with non-zero status 174.\n"),
    ("bare_stop", "Run time = 1.0\n STOP 1\n"),
    ("bare_stop_tabs", "\tSTOP\t3\t\n"),
    ("bare_stop_big", "STOP 174\n"),
    ("err_term_only", "Error termination. Backtrace:\n  #0  0x1\n"),
    ("killed", "Killed by signal 9.\n"),
    # --- the mixed-case refusal class ---------------------------------------
    ("mixed_header", " Error: Header file header.003600 does not exist\n"),
    ("mixed_cart", " Error: You can only specify one of sfx_max and Nx\n"),
    ("upper_located", " ERROR: iono_init: interface at k =  120 sits in the "
                      "band-bottom margin\n"),
    # --- verbatim runtime strings -------------------------------------------
    ("forrtl", "forrtl: severe (174): SIGSEGV, segmentation fault occurred\n"),
    ("severe_nospace", "forrtl: severe(41): insufficient virtual memory\n"),
    ("severe_tab", "forrtl: severe\t(24): end-of-file during read\n"),
    ("mpi_abort", "MPI_ABORT was invoked on rank 0 in communicator "
                  "MPI_COMM_WORLD\n"),
    ("bad_termination", "BAD TERMINATION OF ONE OF YOUR APPLICATION "
                        "PROCESSES\n"),
    ("error_stop", "Run time = 1.0\nERROR STOP\n"),
    ("error_stop_96", "Run time = 1.0\n" + "ERROR STOP\n" * 8),
    ("fatal_error", "Fatal error: cannot open module file\n"),
    ("fpe_trap", "Program received signal SIGFPE: Floating-point exception - "
                 "erroneous arithmetic operation.\n"),
    # --- the benign / prose classes that must NOT fire ----------------------
    ("ieee_note", "Run time = 1.0\nNote: The following floating-point "
                  "exceptions are signalling: IEEE_UNDERFLOW_FLAG "
                  "IEEE_DENORMAL\n"),
    ("ieee_note_caps", "NOTE: THE FOLLOWING FLOATING-POINT EXCEPTIONS ARE "
                       "SIGNALLING: IEEE_INVALID_FLAG\n"),
    ("amr_advisory", "NOTE: two-way feedback returns as a base-cell "
                     "staircase.  Not an\nerror: the run is valid at "
                     "base-resolution coupling fidelity.\n"),
    ("spec_gate", "[spec-gate] audit complete: 0 error(s), 2 warning(s)\n"
                  "[spec-gate] the deck did not stop 1 rule from firing\n"),
    ("clean_stop", "STOP 0\nSTOP\n"),
    ("stop_word_in_prose", "the sponge did not stop 1 mode from reflecting\n"),
    ("lower_error_prefix", "error: this is prose, not a located refusal\n"),
    ("warn_lines", "WARNING: k_interface sits in the band-bottom margin\n"
                   " advisory: nothing fatal here\n"),
    ("clean_run", "WARM-X\n dt =  0.5\n Run time =   12.5 seconds\n"),
    ("empty", ""),
    ("blank_lines", "\n\n\n"),
    ("no_trailing_newline", "ERROR STOP"),
    # --- adversarial mixtures ------------------------------------------------
    ("excl_cannot_mask_cs", "ERROR STOP -- floating-point exceptions are "
                            "signalling: IEEE_OVERFLOW\n"),
    ("excl_and_trap_separate", "Note: The following floating-point exceptions "
                              "are signalling: IEEE_DENORMAL\n"
                              "Program received signal SIGFPE: Floating-point "
                              "exception\n"),
    ("asan_midsentence", "the report said ERROR: nothing, mid-sentence\n"),
    ("error_colon_midline", "check reported ERROR: only after column 12\n"),
    ("numeric_prefix", "  12345 ERROR: located refusal after a numeric field\n"),
    ("many_lines", "line one\n STOP 7\nline three\nforrtl: severe (11)\n"
                   "line five\n"),
    ("crlf_ish", "Run time = 1.0\r\n ERROR STOP\r\n"),
    # One line matched by TWO different classes (CS located-refusal + CI
    # launcher exit).  It is the only fixture that reaches the `sort -u` step:
    # without deduplication the shell emits row 1 twice while the per-line
    # Python mirror still reports [1], so T4 fails.  Same-class overlaps
    # (SIGSEGV hitting both `segmentation` and `sigsegv`) cannot exercise it --
    # one grep invocation emits the line once regardless.
    ("cs_ci_same_line", " ERROR: rank 3 exited with non-zero status 174\n"),
    # The tool-prefixed class the anchored rows would otherwise drop
    # (Makefile:NN: *** ERROR: ...) -- letters precede ERROR:, so only the
    # tool_error row can match it.
    ("make_tool_error", "Makefile:14: *** ERROR: Config out of date! USE 'cd "
                        "../config; git pull'.  Stop.\n"),
    # --- non-ASCII bytes: the locale-dialect class -------------------------
    # Written as BYTES: invalid UTF-8 cannot be carried by write_text, and this
    # is exactly the input class that made GNU grep's collation-resolved
    # [^A-Za-z] disagree with the Python mirror (which reads errors="replace").
    ("invalid_utf8_located", b"\xff\xfe ERROR: refusal\n"),
    ("nonascii_letter_located", " \xe9 ERROR: x\n"),
    ("invalid_utf8_bare_stop", b"\xff STOP 3\n"),
]


def _as_bytes(text):
    return text if isinstance(text, bytes) else text.encode()


def _as_text(text):
    """Mirror the library's read of a log: bytes decoded as UTF-8 with
    replacement (run_state.read_text(), run_state.scan_log())."""
    return _as_bytes(text).decode("utf-8", "replace")


@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize("name,text", FIXTURES, ids=[f[0] for f in FIXTURES])
def test_t4_shell_and_python_select_the_same_lines(tmp_path, name, text, locale):
    if not _locale_available(locale):
        pytest.skip("locale %s not installed here" % locale)
    p = tmp_path / ("%s.%s.log" % (name, locale))
    p.write_bytes(_as_bytes(text))
    assert shell_fatal_lines(str(p), locale) == py_fatal_lines(_as_text(text))


def test_t4_corpus_exercises_both_verdicts():
    """A corpus that never fires (or always fires) would pass T4 vacuously."""
    fired = [n for n, t in FIXTURES if py_fatal_lines(_as_text(t))]
    quiet = [n for n, t in FIXTURES if not py_fatal_lines(_as_text(t))]
    assert len(fired) >= 15 and len(quiet) >= 8


def test_t4_corpus_reaches_the_deduplication_step():
    """`sort -u` is only reachable across the THREE grep invocations, so the
    corpus must contain a line matched by two different classes -- otherwise no
    fixture can fail when the deduplication is removed."""
    cross = [n for n, t in FIXTURES
             for line in _as_text(t).split("\n")
             if bool(RS.FATAL_CS_RE.search(line))
             and bool(RS.FATAL_CI_RE.search(line))]
    assert cross, "no fixture line matches both the CI and the CS class"


@pytest.mark.parametrize("locale", LOCALES)
def test_t4_cross_class_line_is_emitted_once(tmp_path, locale):
    """The regression `sort -t: -k1,1n -u` exists for: one line matched by the
    CS located-refusal row AND the CI launcher-exit row is emitted by two
    separate greps, so without -u it appears twice and inflates the ledger's
    recorded fatal=N."""
    if not _locale_available(locale):
        pytest.skip("locale %s not installed here" % locale)
    p = tmp_path / "cross.log"
    p.write_text(" ERROR: rank 3 exited with non-zero status 174\n")
    lines = shell_fatal_lines(str(p), locale)
    assert lines == [1]
    assert len(lines) == len(set(lines))


def test_t4_same_class_line_is_emitted_once(tmp_path):
    """Control for the test above: a SIGSEGV line matches BOTH the
    `segmentation` and the `sigsegv` rows, but both are `ci`, so the single CI
    grep already emits it once and `sort -u` has nothing to collapse."""
    p = tmp_path / "dup.log"
    p.write_text("Program received signal SIGSEGV: Segmentation fault\n")
    assert shell_fatal_lines(str(p)) == [1]


# ------------------------------------------------ T5 -- declared deltas ------
def test_t5_declared_deltas_are_still_real_and_still_declared():
    hosts = {rel for rel, _a, _r in gen.EXCEPTIONS}
    assert "stages/validate/scripts/gate_common.sh" in hosts
    assert "stages/check-run/scripts/run_health.sh" in hosts
    for rel, anchor, reason in gen.EXCEPTIONS:
        text = open(os.path.join(SKILL, rel), errors="replace").read()
        assert anchor in text, "%s: declared delta %r is gone" % (rel, anchor)
        assert len(reason) > 40, "%s: declared delta carries no reason" % rel
    assert not gen.consumer_problems()


def test_t5_gate_common_keeps_its_bare_error_counter():
    """Strictly stricter than the shared set, and the only consumer that catches
    an AddressSanitizer abort -- removing it would loosen a byte gate."""
    text = open(os.path.join(SKILL, "stages/validate/scripts/gate_common.sh")).read()
    assert "nerr=$(grep -ac 'ERROR' run.log)" in text
    assert "nfat=$(warmx_fatal_lines run.log | wc -l)" in text


def test_t5_gate_common_stamps_the_token_set_into_the_ledger():
    """Recorded ledgers must self-identify which token set produced fatal=N."""
    text = open(os.path.join(SKILL, "stages/validate/scripts/gate_common.sh")).read()
    assert "FATAL-SET $WARMX_FATAL_SHA1" in text
    assert "WARMX_FATAL_SHA1='%s'" % gen.token_sha1(ROWS) in open(FRAGMENT).read()


# ------------------------------------------------- T6 -- capture guard -------
def test_t6_patterns_have_no_capturing_group():
    """A capturing group turns findall into tuples and reports every other
    alternative as '' -- and POSIX ERE has no non-capturing group at all, so
    the shared spelling must contain no group of any kind."""
    for r in (RS.FATAL_CI_RE, RS.FATAL_CS_RE, RS.FATAL_CX_RE):
        assert r.groups == 0, r.pattern
    for _id, _cls, pat, _c, _n in ROWS:
        assert "(" not in pat.replace("\\(", ""), pat


# --------------------------------------------- T7 -- documentation copies ----
@pytest.mark.parametrize("rel", [gen.PY_REL, gen.WQ_REL, gen.AMR_REL,
                                 gen.FRAGMENT_REL])
def test_t7_generated_targets_match_the_projection(rel):
    built = gen.build(ROWS)
    assert open(os.path.join(SKILL, rel)).read() == built[rel]


@pytest.mark.parametrize("rel", [gen.WQ_REL, gen.AMR_REL])
def test_t7_documentation_recipes_offer_the_fragment_first(rel):
    """The paste-source copies must show sourcing the fragment BEFORE the
    literal expansion -- 148 archived worker task bodies carry nine distinct
    forks of the old literal, and the paste source is why."""
    text = open(os.path.join(SKILL, rel)).read()
    i_src = text.index("fatal_tokens.sh")
    i_lit = text.index("forrtl")
    assert i_src < i_lit


@pytest.mark.parametrize("rel", [gen.WQ_REL, gen.AMR_REL])
def test_t7_documentation_recipes_guard_the_source(rel):
    """An unguarded source fails OPEN: a failed `.` does not exit a
    non-interactive bash, `set -u` does not fire on an unknown COMMAND, and the
    empty result of an undefined warmx_fatal_lines is indistinguishable from a
    clean log.  Both the source and the function definition must be guarded, and
    regeneration must not be able to drop either."""
    block = _generated_block(open(os.path.join(SKILL, rel)).read())
    src = [l for l in block if "fatal_tokens.sh" in l and l.lstrip().startswith(".")]
    assert src, "no source line in the generated block of %s" % rel
    assert any("||" in l or l.rstrip().endswith("\\") for l in src), \
        "%s: the source line is unguarded" % rel
    joined = "\n".join(block)
    assert "type warmx_fatal_lines" in joined, \
        "%s: no guard that the fragment actually defined the function" % rel
    assert joined.count("exit 2") >= 2, \
        "%s: both guards must refuse, not continue" % rel


def _generated_block(text):
    """The lines between the BEGIN and END sentinels, exclusive."""
    lines = text.split("\n")
    b = next(i for i, l in enumerate(lines) if gen.BEGIN in l)
    e = next(i for i, l in enumerate(lines) if gen.END in l)
    return lines[b + 1:e]


def test_t7_fragment_pins_the_byte_dialect_per_command():
    """LC_ALL=C is load-bearing (the anchored rows are bracket expressions GNU
    grep resolves by collation in a UTF-8 locale), and it must be a per-command
    prefix: sourcing the fragment must not reach into the caller's locale."""
    frag = open(FRAGMENT).read()
    body = frag[frag.index("warmx_fatal_lines()"):]
    for tool in ("grep -aniE", "grep -anE", "grep -aviF", "sort -t:"):
        for line in body.split("\n"):
            if tool in line:
                assert "LC_ALL=C " + tool.split()[0] in line, \
                    "unpinned %r in the fragment: %s" % (tool, line)
    assert "export LC_ALL" not in frag
    assert "\nLC_ALL=" not in frag         # never a bare assignment at top level
