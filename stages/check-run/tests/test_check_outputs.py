"""Mechanical-checker tests for skill/stages/check-run/scripts/check_outputs.py.

Covers the issue #209 tooling half: the extended solver-fatal token set and its
per-token deduplication, plus the issue #217 arms that unified set added (the
SIGSEGV signal report, the AddressSanitizer PID-prefixed token and its key
normalization, the mixed-case located refusals, the launcher exit line, and the
scoped benign-IEEE-note exclusion); the drift and dialect-agreement assertions
for that set live beside these in test_fatal_tokens.py. Also the checkpoint
CONTAINER rules (the header is the commit record of a frame; its #sec/#rec map
must tile the payload byte for byte), the .vtu product streams and their JSON
ledgers, and the STATION stream checks (including the fixed-for-the-file row
width and both deck spellings of the station arming key). Every fixture is
written under tmp_path; nothing is committed and no binary runs.

    python3 -m pytest skill/stages/check-run/tests/test_check_outputs.py -x -q

The station arithmetic and the container-version-2 parse were also read against
solver-written run directories (a zoned one-way leg with four station probes, a
zoned two-way frame and a patch-AMR frame); the fixtures below pin the same
arithmetic, including the continuation leg, which appends to the same station
header block (issue #289).
"""
import os
import struct
import sys
import time

import pytest

import check_outputs as co
from conftest import (has, mkrun, product_check, region_check, run_check,
                      run_check_out, touch, ts_box_line, write_history,
                      write_pvd, write_series, write_station, zone_blocks,
                      forest_run, trk_row, HIST_CORE, SLAB_DONE, AMR_DONE,
                      TRK_PLAIN, TRK_ZONED)


# The ion history column group (ionospheric_dynamics.f's iono_hist registration)
# in registration order; a deck that runs the ion module registers all of it.
ION_COLS = ["W_drag", "Q_tot", "S_ion", "resid", "D_tot", "tau_min",
            "maxF_rho", "Nexp_x", "Nexp_y", "Eexp", "Nsink", "NmF2", "TEC",
            "chi_deg", "w_day"]


# =============================================================================
# E0 -- history.out, the one per-record scalar table (issue #291)
# =============================================================================

def test_history_table_is_read_by_column_name(tmp_path):
    run = mkrun(tmp_path)
    rc, hard, _, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "history.out: 2 record(s)")


def test_history_nan_names_the_column_that_went_invalid(tmp_path):
    """The NaN scan is column-aware: the verdict says WHICH diagnostic went
    invalid, which a per-file scan of the retired series could not."""
    run = mkrun(tmp_path)
    write_history(run, values={"T_max": "NaN"})
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "NaN/Inf in history.out", "T_max")


def test_history_inf_is_caught_too(tmp_path):
    run = mkrun(tmp_path)
    write_history(run, values={"w_max": "-Inf"})
    rc, hard, _, _ = run_check(run)
    assert rc == 1 and has(hard, "NaN/Inf in history.out", "w_max")


def test_a_torn_history_row_is_hard(tmp_path):
    """A row whose token count is not the one its own header names is a torn
    write, not a column the reader may guess at."""
    run = mkrun(tmp_path)
    p = run / "history.out"
    lines = p.read_text().rstrip("\n").split("\n")
    lines[-1] += "  1.000000E+00"
    p.write_text("\n".join(lines) + "\n")
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "history.out row at nt=200", "token(s) against")


def test_an_unarmed_history_cadence_is_advisory_not_a_missing_output(tmp_path):
    """The table opens at its first record, so a deck whose cadence never
    fires inside the run writes no history.out at all -- reported, never a
    missing-required-output failure."""
    run = mkrun(tmp_path, n_skip_h=1000000000)
    (run / "history.out").unlink()
    rc, hard, adv, _ = run_check(run)
    assert rc == 0, hard
    assert has(adv, "history.out absent", "arms no history record")


def test_a_missing_history_on_an_armed_deck_is_hard(tmp_path):
    run = mkrun(tmp_path, n_skip_h=100)
    (run / "history.out").unlink()
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "required output MISSING: history.out")


def test_a_header_without_records_is_advisory(tmp_path):
    """The table opens at the first record, so a header alone means the
    history cadence never fired -- reported, never a failure."""
    run = mkrun(tmp_path)
    write_history(run, rows=[])
    rc, hard, adv, _ = run_check(run)
    assert rc == 0, hard
    assert has(adv, "header but no record")


def test_a_second_segment_carries_its_own_column_set(tmp_path):
    """A leg whose deck class changes the column set writes a NEW header, so
    the ion group of the later segment must be found against that header and
    not against the first one (an ionosphere switched on at a restart)."""
    core = ["nt", "time"] + HIST_CORE
    run = mkrun(tmp_path, i_ionosphere=2)
    write_history(run, segments=[(core, [(100, 100.0)]),
                                 (core + ION_COLS, [(200, 200.0)])])
    rc, hard, _, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "ion history present", "1 record(s)")
    assert has(ok, "2 segments")


def test_an_ion_run_without_the_ion_columns_is_hard(tmp_path):
    run = mkrun(tmp_path, i_ionosphere=2)
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "carries no ion column group")


def test_the_cfl_advisory_reads_the_named_columns(tmp_path):
    run = mkrun(tmp_path)
    write_history(run, values={"cfl_x": 1.16})
    rc, _, adv, _ = run_check(run)
    assert rc == 0
    assert has(adv, "max cfl_x=1.16", "cfl_x >= 1")


def test_the_step_advisory_is_worded_by_the_stepping_class(tmp_path):
    """A column above 1 reads by the run's stepping class
    (step_cfl_rate.f step_cfl_rate()): nominal under the explicit core's adaptive step, which
    holds the per-cell RSS at sqrt(3)*cfl0 on RK3 (Packet2 at cfl0 0.9 reads
    cfl_x 1.13, cfl_z 1.07), and under the same bound on the IMEX core, whose
    caps only lower the step and whose cfl_vis is outside the rule.  Only the
    wording follows the class: the advisory class and the exit status do not move."""
    two = {"cfl_x": 1.16, "cfl_z": 1.04}
    explicit = mkrun(tmp_path, name="explicit")
    write_history(explicit, values=two)
    rc, hard, adv, _ = run_check(explicit)
    assert rc == 0 and not hard
    assert has(adv, "cfl_x,cfl_z >= 1", "explicit core", "sqrt(3)*cfl0",
               "lower cfl0 only if the maxima grow")
    rk2 = mkrun(tmp_path, name="rk2", nrk_max=2)
    write_history(rk2, values=two)
    _, _, adv, _ = run_check(rk2)
    assert has(adv, "at or below cfl0 (nrk_max 2)")
    imex = mkrun(tmp_path, name="imex", i_dycore=1)
    write_history(imex, values={"cfl_x": 1.22, "cfl_z": 1.0})
    rc, hard, adv, _ = run_check(imex)
    assert rc == 0 and not hard
    assert has(adv, "cfl_x,cfl_z >= 1", "IMEX core", "sqrt(3)*cfl0",
               "cfl_vis is outside the rule")
    assert not has(adv, "explicit core")
    fixed = mkrun(tmp_path, name="fixed", i_cfl=0)
    write_history(fixed, values=two)
    rc, _, adv, _ = run_check(fixed)
    assert rc == 0
    assert has(adv, "fixed step dt0 (i_cfl 0)", "lower dt0")
    # params.out, the value in force, decides over a deck that left the key out
    pout = mkrun(tmp_path, name="pout")
    write_history(pout, values=two)
    (pout / "params.out").write_text(
        "Nx  64\nNy  1\nNz  32\n i_dycore             1.0000000000000000\n")
    _, _, adv, _ = run_check(pout)
    assert has(adv, "IMEX core") and not has(adv, "explicit core")
    # below 1 on every column the reading is an [OK] line, as before
    calm = mkrun(tmp_path, name="calm", i_dycore=1)
    rc, _, adv, ok = run_check(calm)
    assert rc == 0 and has(ok, "(all < 1)") and not has(adv, "max cfl_x")


def test_the_step_advisory_names_no_class_where_no_source_states_one(tmp_path):
    """With no deck and no stepping key in params.out nothing states the run's stepping
    class, so the advisory names none and says what was not read; it read the explicit
    core's defaults before, which stated sqrt(3)*cfl0 for IMEX runs that kept neither
    file.  A deck that leaves the keys out states the solver's defaults, so its wording
    stays the explicit core's, and params.out alone still decides.  The advisory class
    does not move."""
    two = {"cfl_x": 1.16, "cfl_z": 1.04}
    head = "max cfl_x=1.16 cfl_y=0.5 cfl_z=1.04 -- cfl_x,cfl_z >= 1: "
    tail = (", so the stepping class is not known here: read i_dycore, i_cfl and "
            "nrk_max in the deck the run was launched with against the step rule "
            "(check-run SKILL.md), and judge bounded maxima")

    def step_line(run):
        _rc, _hard, adv, ok = run_check(run)
        assert not has(ok, "max cfl_x")
        return [a for a in adv if a.startswith("max cfl_x")]

    bare = mkrun(tmp_path, name="bare")
    write_history(bare, values=two)
    (bare / "params.out").unlink()
    (bare / "warmx.inp").unlink()
    assert step_line(bare) == [head + "the step rule is not read (neither params.out nor "
                               "warmx.inp is in the run directory)" + tail]
    # a params.out that names none of the keys states no class either
    rowless = mkrun(tmp_path, name="rowless")
    write_history(rowless, values=two)
    (rowless / "warmx.inp").unlink()
    assert step_line(rowless) == [head + "the step rule is not read (params.out names "
                                  "none of i_dycore, i_cfl and nrk_max, and no warmx.inp "
                                  "is in the run directory)" + tail]
    # a deck that leaves the keys out: the solver's defaults, the explicit core
    deck = mkrun(tmp_path, name="deck")
    write_history(deck, values=two)
    (deck / "params.out").unlink()
    assert step_line(deck) == [head + "nominal on the explicit core: the adaptive step "
                               "holds the per-cell RSS of these columns at or below "
                               "sqrt(3)*cfl0 (nrk_max 3); judge the binding "
                               "(finest-spacing) direction with bounded maxima, and "
                               "lower cfl0 only if the maxima grow"]
    # params.out without a deck: the value in force decides
    pout = mkrun(tmp_path, name="pout")
    write_history(pout, values=two)
    (pout / "warmx.inp").unlink()
    (pout / "params.out").write_text("Nx  64\n i_dycore             1.0000000000000000\n")
    assert has(step_line(pout), "nominal on the IMEX core (i_dycore 1)")


# =============================================================================
# E1/E2 -- solver-fatal tokens in run.log
# =============================================================================

def _log(tmp_path, text, name="run"):
    run = mkrun(tmp_path, name=name)
    (run / "run.log").write_text(text)
    return run_check(run)


def test_fatal_error_stop(tmp_path):
    rc, hard, _, _ = _log(tmp_path, "Run time  =        1.000\nERROR STOP\n")
    assert rc == 1 and has(hard, "solver-fatal token", "ERROR STOP")


def test_fatal_error_termination_backtrace(tmp_path):
    rc, hard, _, _ = _log(
        tmp_path, "Run time  =        1.000\nError termination. Backtrace:\n  #0  0x1\n")
    assert rc == 1 and has(hard, "solver-fatal token", "Error termination")


def test_fatal_bare_stop_code(tmp_path):
    rc, hard, _, _ = _log(tmp_path, "Run time  =        1.000\n STOP 1\n")
    assert rc == 1 and has(hard, "solver-fatal token", "STOP 1")


def test_fatal_located_error_prefix(tmp_path):
    rc, hard, _, _ = _log(
        tmp_path,
        "Run time  =        1.000\n ERROR: iono_init: interface at k =  120 sits in the "
        "band-bottom margin\n")
    assert rc == 1 and has(hard, "solver-fatal token", "ERROR:")


def test_the_log_is_read_in_one_pass(tmp_path, monkeypatch):
    """The fatal tokens come from the run state's one scan of the log; check_outputs
    reads the log no second time."""
    import run_state as RS
    calls = []
    scan = RS.scan_log
    monkeypatch.setattr(RS, "scan_log", lambda *a: calls.append(a) or scan(*a))
    def second(path):
        raise AssertionError("the log is read a second time: %s" % path)
    monkeypatch.setattr(RS, "read_text", second)
    rc, hard, _, _ = _log(tmp_path, "Run time  =        1.000\n ERROR: x\n ERROR: y\n"
                          "forrtl: severe (174): SIGSEGV\n")
    assert len(calls) == 1
    assert rc == 1 and has(hard, "solver-fatal token", "'ERROR:' (2 line(s))")
    assert has(hard, "solver-fatal token", "forrtl") and has(hard, "solver-fatal token",
                                                              "SIGSEGV")


def test_the_prefilter_admits_every_alternative_of_the_set():
    """Each top-level alternative of the generated patterns holds a run of the
    prefilter, so the cheap test before the patterns drops no fatal line."""
    import run_state as RS
    assert RS.FATAL_PREFILTER
    for rx in (RS.FATAL_CI_RE, RS.FATAL_CS_RE, RS.FATAL_CX_RE):
        for alt in RS._literal_runs(rx):
            assert alt in RS.FATAL_PREFILTER
    for line in ("forrtl: severe (174)", "Program received signal SIGSEGV",
                 "MPI_ABORT was invoked", " ERROR: x", "*** ERROR: y",
                 " STOP 1", "Floating point exception", "ERROR STOP"):
        assert RS.is_fatal(line), line


def test_benign_ieee_note_is_not_fatal(tmp_path):
    """The gfortran exit-time note fires on every clean run of this toolchain."""
    rc, hard, _, _ = _log(
        tmp_path,
        "Run time  =        1.000\nNote: The following floating-point exceptions are "
        "signalling: IEEE_UNDERFLOW_FLAG IEEE_DENORMAL\n")
    assert rc == 0 and not hard


def test_spec_gate_banner_prose_is_not_fatal(tmp_path):
    """The ^ anchor is what keeps mid-sentence prose out of the fatal set."""
    rc, hard, _, _ = _log(
        tmp_path,
        "Run time  =        1.000\n"
        "[spec-gate] audit complete: 0 error(s), 2 warning(s) -- "
        "no ERROR: token is expected to match mid-sentence\n"
        "[spec-gate] the deck did not stop 1 rule from firing\n")
    assert rc == 0, hard
    assert not hard


def test_lowercase_error_prose_wrap_is_not_fatal(tmp_path):
    """The AMR base-grid coupling ADVISORY wraps onto a continuation line that
    begins 'error:' -- measured in two archived run.log files, and the reason the
    ERROR: alternative is matched case-sensitively."""
    rc, hard, _, _ = _log(
        tmp_path,
        "Run time  =        1.000\n"
        "NOTE: two-way feedback returns as a base-cell staircase.  Not an\n"
        "error: the run is valid at base-resolution coupling fidelity.\n")
    assert rc == 0, hard
    assert not hard


def test_clean_stop_zero_is_not_fatal(tmp_path):
    rc, hard, _, _ = _log(tmp_path, "Run time  =        1.000\nSTOP 0\nSTOP\n")
    assert rc == 0 and not hard


def test_fatal_tokens_are_deduplicated_with_a_count(tmp_path):
    """A 96-rank termination prints the token 96 times: ONE entry, count 96."""
    rc, hard, _, _ = _log(tmp_path, "Run time  =        1.000\n" + "ERROR STOP\n" * 96)
    fatal = [h for h in hard if h.startswith("solver-fatal token")]
    assert rc == 1
    assert len(fatal) == 1, fatal
    assert "(96 line(s))" in fatal[0]


def test_fatal_token_report_is_capped(tmp_path):
    text = ("Run time  =        1.000\nERROR STOP\nError termination. Backtrace:\n"
            " STOP 3\n ERROR: a\nforrtl: severe (174)\nsigsegv\n"
            "MPI_ABORT was invoked\n")
    rc, hard, _, _ = _log(tmp_path, text)
    fatal = [h for h in hard if h.startswith("solver-fatal token")]
    assert rc == 1
    assert len(fatal) <= co.FATAL_TOKENS_MAX + 1
    assert has(fatal, "further distinct token(s) not listed")


# --- issue #217: the arms the unified token set added or normalized ----------

def test_fatal_sigsegv_signal_report(tmp_path):
    """gfortran capitalizes 'Segmentation fault', so every case-SENSITIVE shell
    set read the four archived SIGSEGV aborts as clean. The shared set matches
    this class case-insensitively and carries an explicit signal-name row."""
    rc, hard, _, _ = _log(
        tmp_path,
        "Run time  =        1.000\nBacktrace for this error:\n"
        "Program received signal SIGSEGV: Segmentation fault - invalid memory "
        "reference.\n")
    assert rc == 1 and has(hard, "solver-fatal token")


def test_fatal_address_sanitizer_token_key_is_normalized(tmp_path):
    """An AddressSanitizer abort prefixes the token with its PID, so 96 ranks
    would otherwise report 96 distinct tokens. The Counter key strips the
    leading non-alphabetic prefix, collapsing them to one 'ERROR:' entry."""
    rc, hard, _, _ = _log(
        tmp_path,
        "Run time  =        1.000\n"
        + "".join("==%d==ERROR: AddressSanitizer: stack-buffer-overflow\n"
                  % (1817673 + i) for i in range(3)))
    fatal = [h for h in hard if h.startswith("solver-fatal token")]
    assert rc == 1
    assert len(fatal) == 1, fatal
    assert "'ERROR:'" in fatal[0] and "(3 line(s))" in fatal[0]


def test_fatal_mixed_case_located_refusal(tmp_path):
    """run_header_io.f / get_background.f print 'Error: Header file ... does not
    exist' -- one of the mixed-case refusal strings the uppercase-only anchor
    could not see."""
    rc, hard, _, _ = _log(
        tmp_path,
        "Run time  =        1.000\n Error: Header file header.003600 does not exist\n")
    assert rc == 1 and has(hard, "solver-fatal token", "Error:")


def test_fatal_mixed_case_mesh_refusal(tmp_path):
    """The grid_cartesian.f count_or_stretch block: the same mixed-case class from a
    mesh generator."""
    rc, hard, _, _ = _log(
        tmp_path,
        "Run time  =        1.000\n Error: You can only specify one of sfx_max and Nx\n")
    assert rc == 1 and has(hard, "solver-fatal token", "Error:")


def test_benign_ieee_note_cannot_mask_a_token_on_the_same_line(tmp_path):
    """The exclusion is scoped to the floating-point-trap alternative alone, so
    a line carrying BOTH the benign note and an independent fatal token stays
    fatal -- a whole-line exclusion would have suppressed it."""
    rc, hard, _, _ = _log(
        tmp_path,
        "Run time  =        1.000\nERROR STOP -- floating-point exceptions are "
        "signalling: IEEE_OVERFLOW_FLAG\n")
    assert rc == 1 and has(hard, "solver-fatal token", "ERROR STOP")


def test_real_floating_point_trap_is_fatal(tmp_path):
    """The positive half of the same rule: a genuine SIGFPE report has no
    exclusion string and must fire."""
    rc, hard, _, _ = _log(
        tmp_path,
        "Run time  =        1.000\nProgram received signal SIGFPE: Floating-point "
        "exception - erroneous arithmetic operation.\n")
    assert rc == 1 and has(hard, "solver-fatal token")


def test_fatal_launcher_nonzero_exit_line(tmp_path):
    rc, hard, _, _ = _log(
        tmp_path,
        "Run time  =        1.000\nmpirun noticed that process rank 3 with PID 0 exited "
        "with non-zero status 174.\n")
    assert rc == 1 and has(hard, "solver-fatal token", "exited with non-zero status")


# =============================================================================
# E3 -- the .vtu product streams and their JSON ledgers
# =============================================================================

BOX_ARM = dict(n_steps=200, n_skip_s=100)


def _box(run, nts=(100, 200, 300), tag="sub01"):
    names = ["%s_n%07d.vtu" % (tag, nt) for nt in nts]
    write_series(run, tag + ".vtu.series", list(zip(nts, names)))
    touch(run, *names)
    write_pvd(run, tag + ".pvd", names)
    return names


def test_box_stream_healthy(tmp_path):
    run = mkrun(tmp_path)
    _box(run)
    hard, _, ok = product_check(run, **BOX_ARM)
    assert not hard, hard
    assert has(ok, "region box stream sub01", "3 frames")


def test_box_ledger_referenced_frame_missing(tmp_path):
    run = mkrun(tmp_path)
    nts = (100, 200, 300)
    names = ["sub01_n%07d.vtu" % nt for nt in nts]
    write_series(run, "sub01.vtu.series", list(zip(nts, names)))
    touch(run, *names[:2])
    write_pvd(run, "sub01.pvd", names)
    hard, _, _ = product_check(run, **BOX_ARM)
    assert has(hard, "ledger references", "sub01_n0000300.vtu")


def test_box_pvd_desync(tmp_path):
    run = mkrun(tmp_path)
    names = _box(run)
    write_pvd(run, "sub01.pvd", names[:2])
    hard, _, _ = product_check(run, **BOX_ARM)
    assert has(hard, "sub01.pvd has 2 DataSet(s)", "3 rows")


def test_box_nt_not_increasing(tmp_path):
    run = mkrun(tmp_path)
    names = ["sub01_n0000100.vtu", "sub01_n0000300.vtu", "sub01_n0000200.vtu"]
    write_series(run, "sub01.vtu.series", list(zip((100, 300, 200), names)))
    touch(run, *names)
    write_pvd(run, "sub01.pvd", names)
    hard, _, _ = product_check(run, **BOX_ARM)
    assert has(hard, "nt not strictly increasing")


def test_box_more_files_than_rows_is_advisory(tmp_path):
    """The restart-rewind orphan class: a shortened continuation leg."""
    run = mkrun(tmp_path)
    _box(run)
    touch(run, "sub01_n0000400.vtu")           # superseded, never deleted
    hard, adv, _ = product_check(run, **BOX_ARM)
    assert not hard, hard
    assert has(adv, "orphan frame(s)", "restart rewind")


def test_box_fewer_files_than_rows_is_hard(tmp_path):
    run = mkrun(tmp_path)
    nts = (100, 200, 300)
    names = ["sub01_n%07d.vtu" % nt for nt in nts]
    write_series(run, "sub01.vtu.series", list(zip(nts, names)))
    touch(run, *names)
    (run / names[2]).unlink()
    write_pvd(run, "sub01.pvd", names)
    hard, _, _ = product_check(run, **BOX_ARM)
    assert has(hard, "3 ledger rows but only 2")


def test_a_ledger_without_the_series_version_key_is_hard(tmp_path):
    """A ledger whose rows still parse but whose JSON envelope is gone is a
    torn document, not an empty stream -- the two must not read the same."""
    run = mkrun(tmp_path)
    write_series(run, "sub01.vtu.series", [(100, "sub01_n0000100.vtu")],
                 envelope=False)
    touch(run, "sub01_n0000100.vtu")
    hard, _, _ = product_check(run, **BOX_ARM)
    assert has(hard, "file-series-version", "not a ParaView JSON series ledger")


def test_box_armed_but_absent_is_advisory(tmp_path):
    run = mkrun(tmp_path)
    hard, adv, _ = product_check(run, **BOX_ARM)
    assert not hard
    assert has(adv, "arms the subvolume box stream", "no sub<NN>.vtu.series")


def test_box_unarmed_and_absent_is_silent(tmp_path):
    run = mkrun(tmp_path)
    hard, adv, ok = product_check(run, n_steps=200)
    assert not hard and not adv and not ok


def test_slice_stream_armed_but_absent_is_advisory(tmp_path):
    run = mkrun(tmp_path)
    hard, adv, _ = product_check(run, n_steps=200, n_skip_slc=100)
    assert not hard
    assert has(adv, "arms the slice stream", "no slc_<tag>.vtu.series")


def test_whole_domain_product_armed_but_absent_is_advisory(tmp_path):
    """i_slc_vol=1 asks for slc_vol_n<step>.vtu on the slice cadence."""
    run = mkrun(tmp_path)
    hard, adv, _ = product_check(run, n_steps=200, i_slc_vol=1)
    assert not hard
    assert has(adv, "i_slc_vol=1", "no slc_vol.vtu.series")


def test_the_whole_domain_product_is_checked_like_any_other(tmp_path):
    run = mkrun(tmp_path)
    write_series(run, "slc_vol.vtu.series", [(100, "slc_vol_n0000100.vtu")])
    touch(run, "slc_vol_n0000100.vtu")
    write_pvd(run, "slc_vol.pvd", ["slc_vol_n0000100.vtu"])
    hard, _, ok = product_check(run, n_steps=200, i_slc_vol=1)
    assert not hard, hard
    assert has(ok, "whole-domain product slc_vol", "1 frames")


# =============================================================================
# E3 -- region STATION stream
# =============================================================================

TS_ARM = dict(n_steps=200, n_skip_t=100, i_dir_ts1=3)


def test_station_healthy(tmp_path):
    run = mkrun(tmp_path)
    write_station(run)
    hard, _, ok = region_check(run, **TS_ARM)
    assert not hard, hard
    assert has(ok, "time_ser1.out", "2 row(s)")


def test_station_row_width_mismatch(tmp_path):
    run = mkrun(tmp_path)
    write_station(run, bad_extra=1)
    hard, _, _ = region_check(run, **TS_ARM)
    assert has(hard, "token(s), expected 2 + cells*fields")


def test_station_nan_row(tmp_path):
    run = mkrun(tmp_path)
    write_station(run, nan_row=200)
    hard, _, _ = region_check(run, **TS_ARM)
    assert has(hard, "NaN/Inf in time_ser1.out")


def test_station_units_field_count_mismatch(tmp_path):
    run = mkrun(tmp_path)
    write_station(run, unit_fields=5)
    hard, _, _ = region_check(run, **TS_ARM)
    assert has(hard, "6 field(s) but 5 unit group(s)")


def test_station_probe_gap(tmp_path):
    run = mkrun(tmp_path)
    write_station(run, probe=1)
    write_station(run, probe=3)
    hard, _, _ = region_check(run, **TS_ARM)
    assert has(hard, "probe index(es) [2] have no file")


def test_station_restart_leg_is_a_plain_continued_row_sequence(tmp_path):
    """A restart leg writes NO marker row and no header block of its own
    (issue #289): the probe opens through hist_open, which writes the '#' block
    only into an empty file and prunes the rows beyond the restored step before
    it appends, so the file is one continued sequence under one header."""
    run = mkrun(tmp_path)
    write_station(run, rows=(100, 200, 300), tail_rows=(400, 500))
    hard, _, ok = region_check(run, **TS_ARM)
    assert not hard, hard
    assert has(ok, "time_ser1.out", "5 row(s)")


def test_station_leg_that_reresolved_the_probe_geometry_is_hard(tmp_path):
    """The probe keys are restart-changeable in principle (fix=F for pos_ts/
    i_dir_ts/i_sub_scale), but the header block that records the resolve is
    written once, so rows of another width cannot be addressed against it: the
    row width is FIXED FOR THE FILE and a leg that changed it is a hard
    failure naming the geometry, not an advisory."""
    run = mkrun(tmp_path)
    write_station(run, cells=2, fields=2, rows=(100, 200),
                  tail_rows=(300, 400), tail_cells=4)
    hard, _, _ = region_check(run, **TS_ARM)
    assert has(hard, "expected 2 + cells*fields = 2 + 2*2 = 6",
               "RE-RESOLVED the probe geometry")


def test_station_torn_row_in_a_continuation_leg_still_hard_fails(tmp_path):
    """The fixed width must not weaken the torn-row rule: a leg row carrying
    one extra cell is named the same way."""
    run = mkrun(tmp_path)
    write_station(run, cells=2, fields=2, rows=(100, 200),
                  tail_rows=(300, 400), tail_bad_extra=2)
    hard, _, _ = region_check(run, **TS_ARM)
    assert has(hard, "token(s), expected 2 + cells*fields = 2 + 2*2 = 6")


def test_station_header_box_disagreeing_with_cells_per_row_is_advisory(tmp_path):
    """reg_ts_header builds the index box and the 'cells per row' line from the
    same ts_lo/ts_hi, so a disagreement is a torn header -- reported, with the
    'cells per row' value used.  (Silent on every solver-written file: the four
    real probes in the module docstring's evidence draw no such advisory.)"""
    run = mkrun(tmp_path)
    write_station(run, cells=4, fields=2)
    p = run / "time_ser1.out"
    p.write_text(p.read_text().replace(ts_box_line(4), ts_box_line(3), 1))
    hard, adv, _ = region_check(run, **TS_ARM)
    assert not hard, hard
    assert has(adv, "implies 3 cell(s) per row", "says 4")


def test_station_degenerate_index_box_is_hard(tmp_path):
    """An index box whose hi precedes its lo would make every row look torn;
    name the geometry line instead."""
    run = mkrun(tmp_path)
    write_station(run, cells=4, fields=2)
    bad = ("# resolved index box (i j k lo/hi): "
           + "".join("%7d" % v for v in (5, 2, 2, 2, 40, 40)))
    p = run / "time_ser1.out"
    p.write_text(p.read_text().replace(ts_box_line(4), bad, 1))
    hard, _, _ = region_check(run, **TS_ARM)
    assert has(hard, "non-positive extent")


def test_station_nt_must_increase_over_the_whole_file(tmp_path):
    """nt increases strictly over the file, leg boundaries included: the
    restart prune removes the rows a leg is about to rewrite, so nothing ever
    repeats a step."""
    run = mkrun(tmp_path)
    write_station(run, rows=(100, 300, 200))
    hard, _, _ = region_check(run, **TS_ARM)
    assert has(hard, "nt increases strictly over the file")


def test_station_leg_repeating_a_step_is_hard(tmp_path):
    """A leg whose rows re-enter the range the file already carries -- the
    class the prune exists to prevent."""
    run = mkrun(tmp_path)
    write_station(run, rows=(100, 200, 300), tail_rows=(250, 400))
    hard, _, _ = region_check(run, **TS_ARM)
    assert has(hard, "has nt=250 after nt=300")


def test_station_header_probe_index_disagrees_with_filename(tmp_path):
    run = mkrun(tmp_path)
    write_station(run, probe=1, header_probe=2)
    hard, _, _ = region_check(run, **TS_ARM)
    assert has(hard, "header names probe 2", "filename is probe 1")


def test_station_owning_zone_reported_not_failed(tmp_path):
    run = mkrun(tmp_path)
    write_station(run, zone=1)
    hard, _, ok = region_check(run, **TS_ARM)
    assert not hard, hard
    assert has(ok, "owning-zone line present")


def test_station_armed_but_absent_is_advisory(tmp_path):
    run = mkrun(tmp_path)
    hard, adv, _ = region_check(run, **TS_ARM)
    assert not hard
    assert has(adv, "arms the station stream", "no time_ser<n>.out")


def test_station_armed_by_the_plural_deck_form(tmp_path):
    """param_reader.f accepts `i_dir_tss 3 3` for the i_dir_ts array exactly as
    it accepts i_dir_ts1, so the arming advisory must see both spellings (the
    both-forms rule k_interface_count already applies)."""
    run = mkrun(tmp_path, n_skip_t=100)
    (run / "warmx.inp").write_text(
        (run / "warmx.inp").read_text() + "i_dir_tss  3 3\n")
    assert co.station_dir1(str(run / "warmx.inp")) == 3
    rc, hard, adv, _ = run_check(run)
    assert rc == 0, hard
    assert has(adv, "arms the station stream", "no time_ser<n>.out")


def test_station_plural_deck_form_zero_stays_unarmed(tmp_path):
    run = mkrun(tmp_path, n_skip_t=100)
    (run / "warmx.inp").write_text(
        (run / "warmx.inp").read_text() + "i_dir_tss  0 0\n")
    assert co.station_dir1(str(run / "warmx.inp")) == 0
    rc, hard, adv, _ = run_check(run)
    assert rc == 0, hard
    assert not has(adv, "arms the station stream")


def test_station_indexed_deck_form_still_arms(tmp_path):
    run = mkrun(tmp_path, n_skip_t=100, i_dir_ts1=3)
    assert co.station_dir1(str(run / "warmx.inp")) == 3
    rc, hard, adv, _ = run_check(run)
    assert rc == 0, hard
    assert has(adv, "arms the station stream", "no time_ser<n>.out")


def test_station_header_only_is_advisory(tmp_path):
    run = mkrun(tmp_path)
    write_station(run, rows=())
    hard, adv, _ = region_check(run, **TS_ARM)
    assert not hard, hard
    assert has(adv, "header but no data row")


# =============================================================================
# E3 -- the directional frame-count rule reaches the slice products too
# =============================================================================

def test_slice_orphan_frames_are_advisory(tmp_path):
    run = mkrun(tmp_path)
    nts = (100, 200)
    names = ["slc_xz01_n%07d.vtu" % nt for nt in nts]
    write_series(run, "slc_xz01.vtu.series", list(zip(nts, names)))
    touch(run, *names)
    touch(run, "slc_xz01_n0000300.vtu")
    write_pvd(run, "slc_xz01.pvd", names)
    hard, adv, _ = product_check(run, n_steps=200)
    assert not hard, hard
    assert has(adv, "orphan frame(s)", "restart rewind")


def test_slice_missing_frame_still_hard_fails(tmp_path):
    run = mkrun(tmp_path)
    nts = (100, 200, 300)
    names = ["slc_xz01_n%07d.vtu" % nt for nt in nts]
    write_series(run, "slc_xz01.vtu.series", list(zip(nts, names)))
    touch(run, *names[:2])
    write_pvd(run, "slc_xz01.pvd", names)
    hard, _, _ = product_check(run, n_steps=200)
    assert has(hard, "3 ledger rows but only 2")


# =============================================================================
# E4 -- the checkpoint container (header.<ext> + vel.<ext>)
# =============================================================================

def _hdr_lines(run, ext="000100"):
    return (run / ("header.%s" % ext)).read_text().rstrip("\n").split("\n")


def _write_hdr(run, lines, ext="000100"):
    (run / ("header.%s" % ext)).write_text("\n".join(lines) + "\n")


def test_a_healthy_frame_reports_its_engine_blocks_and_sections(tmp_path):
    run = mkrun(tmp_path)
    rc, hard, _, ok = run_check(run)
    assert rc == 0, hard
    # one block on a deck with no zone interface is the slab, named so (finding O-F11
    # of the W3 AMR campaign: the single-zone C1 trunk read "the zone engine over 1 block")
    assert has(ok, "checkpoint frames: 1 complete container pair(s)",
               "is the slab (one block, no zone interface)", "u(5 fld)",
               "payload byte(s) matching #end")
    assert not has(ok, "zone engine over 1 block(s)")


def test_a_payload_without_its_header_is_an_incomplete_frame(tmp_path):
    run = mkrun(tmp_path)
    (run / "header.000100").unlink()
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "vel.000100 has NO header.000100", "commit record")


def test_a_header_without_its_payload_is_an_incomplete_frame(tmp_path):
    run = mkrun(tmp_path)
    (run / "vel.000100").unlink()
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "header.000100 has NO vel.000100")


def test_a_legacy_pair_is_not_a_container(tmp_path):
    """The container reuses the two single-zone FILE NAMES, so the pair alone
    proves nothing: a header with no #ckpt/#end rows is refused by name."""
    run = mkrun(tmp_path, frame=dict(container=False, payload_bytes=16))
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "carries no #ckpt/#end row pair",
               "not a checkpoint container")


def test_a_version_1_frame_is_refused_by_version(tmp_path):
    """The grammar of the structured rows is version-specific (the #blk
    attribute vector and the #sec digest are version 2), so a frame from an
    earlier generation is refused BY VERSION rather than misread row by row --
    the refusal every reader of a container makes."""
    run = mkrun(tmp_path, frame=dict(version=1))
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "declares container version 1", "container format is "
               "version 2")
    assert not has(hard, "unreadable")


def test_the_block_attribute_vector_is_read_to_its_own_count(tmp_path):
    """The AMR ramp counters ride the #blk attribute vector (issue #293).  The
    count is taken FROM THE ROW -- it is 4 today, and a reader that assumed it
    would misread the row the day the engine registers another slot."""
    run = mkrun(tmp_path, frame=dict(
        blocks=[(1, 0, (64, 1, 32), (0, 0, 0), (64, 1, 32), (3, 2, 1, 0))]))
    h = co.CkptHeader(str(run / "header.000100"))
    assert not h.errors, h.errors
    assert h.tables[1]["blocks"][1]["attr"] == (3, 2, 1, 0)
    run6 = mkrun(tmp_path, name="run6", frame=dict(
        blocks=[(1, 0, (64, 1, 32), (0, 0, 0), (64, 1, 32),
                 (1, 2, 3, 4, 5, 6))]))
    h6 = co.CkptHeader(str(run6 / "header.000100"))
    assert not h6.errors, h6.errors
    assert h6.tables[1]["blocks"][1]["attr"] == (1, 2, 3, 4, 5, 6)


def test_a_blk_row_shorter_than_its_attribute_count_is_located(tmp_path):
    """A row declaring 4 attributes and carrying 2 is torn, not a shorter
    vector: the count and the values must agree."""
    run = mkrun(tmp_path)
    lines = [" ".join(l.split()[:-2]) if l.startswith("#blk 1 ") else l
             for l in _hdr_lines(run)]
    _write_hdr(run, lines)
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "unreadable #blk row")


def test_the_sec_digest_column_does_not_shift_the_offsets(tmp_path):
    """The digest (issue #294) sits between xcol and off0; off0/nbytes are read
    as the row's LAST TWO tokens, so the section map is unmoved by it."""
    run = mkrun(tmp_path, frame=dict(digest=2305843009213693950))
    h = co.CkptHeader(str(run / "header.000100"))
    assert not h.errors, h.errors
    assert h.sections["u"].digest == 2305843009213693950
    assert h.sections["u"].off0 == 0
    assert h.sections["u"].nbytes == h.end[1]


def test_a_negative_sec_digest_is_located(tmp_path):
    """The digest is a residue in GF(2^61-1) and is never negative.  The
    checker validates the COLUMN and leaves the fold itself to the readers that
    touch the payload (the solver on restart, vel2slice)."""
    run = mkrun(tmp_path, frame=dict(digest=-1))
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "carries the digest -1", "never negative")
    assert len(hard) == 1, hard    # the row is kept: the payload map still
                                   # checks, so one complaint, not a cascade


def test_a_non_numeric_sec_digest_is_located_not_a_traceback(tmp_path):
    run = mkrun(tmp_path)
    lines = []
    for l in _hdr_lines(run):
        if l.startswith("#sec 1 "):
            t = l.split(); t[9] = "nonsense"; l = " ".join(t)
        lines.append(l)
    _write_hdr(run, lines)
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "unreadable #sec row")


def test_a_payload_that_disagrees_with_end_is_hard(tmp_path):
    """#end's byte count IS the payload size (the writer sizes the file
    exactly), so a short vel.<ext> is a truncated frame."""
    run = mkrun(tmp_path)
    p = run / "vel.000100"
    p.write_bytes(p.read_bytes()[:-8])
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "#end promises", "truncated")


def test_a_record_byte_count_that_does_not_add_up_is_hard(tmp_path):
    run = mkrun(tmp_path)
    lines = [(l[:l.rindex(" ")] + " 8") if l.startswith("#rec 1 1 ") else l
             for l in _hdr_lines(run)]
    _write_hdr(run, lines)
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "records total", "its #sec row declares")


def test_a_section_that_does_not_tile_the_payload_is_hard(tmp_path):
    """The payload is the sections in #sec order, without gap or overlap."""
    run = mkrun(tmp_path, frame=dict(
        sections=[("u", 5, (1, 1, 1), 0, None), ("ema", 2, (0, 0, 0), 1, None)]))
    lines = _hdr_lines(run)
    for i, l in enumerate(lines):
        if l.startswith("#sec 2 "):
            t = l.split()
            t[-2] = str(int(t[-2]) + 8)
            lines[i] = " ".join(t)
    _write_hdr(run, lines)
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "starts at payload byte", "without gap or overlap")


def test_an_unreadable_structured_row_is_located_not_a_traceback(tmp_path):
    run = mkrun(tmp_path)
    lines = ["#rec 1 1 1 0 nonsense 0 8" if l.startswith("#rec 1 1 ") else l
             for l in _hdr_lines(run)]
    _write_hdr(run, lines)
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "unreadable #rec row")


def test_a_zoned_frame_is_one_container_with_a_block_per_zone(tmp_path):
    """Zoned decks no longer write a per-zone file family: the zones are the
    blocks of table 1 inside the one frame."""
    run = mkrun(tmp_path, k_interface1=16,
                frame=dict(blocks=zone_blocks([16, 16])))
    rc, hard, _, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "zone engine over 2 block(s)")


def test_a_block_count_disagreeing_with_the_deck_is_advisory(tmp_path):
    """An i_restart=2 leg legitimately adds zones the source frame lacks."""
    run = mkrun(tmp_path, k_interface1=16, k_interface2=24,
                frame=dict(blocks=zone_blocks([16, 16])))
    rc, hard, adv, _ = run_check(run)
    assert rc == 0, hard
    assert has(adv, "2 zone block(s) against the deck's 3")


def test_an_out_of_scope_record_is_not_a_cold_start(tmp_path):
    """A zone wholly below the ion band window carries a state-0 record; it is
    reported as out of scope, never as a missing ion state."""
    run = mkrun(tmp_path, i_ionosphere=2, k_interface1=16,
                frame=dict(blocks=zone_blocks([16, 16]),
                           sections=[("u", 5, (1, 1, 1), 0, None),
                                     ("ion", 53, (0, 0, 0), 0,
                                      [(0, 0, 0), (1, 0, 15)])]))
    write_history(run, cols=HIST_CORE + ION_COLS)
    rc, hard, _, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "ion state present", "53 field(s) over 1 of 2 block(s)",
               "not a cold start")


def test_a_frame_without_an_ion_section_is_advisory(tmp_path):
    run = mkrun(tmp_path, i_ionosphere=2)
    write_history(run, cols=HIST_CORE + ION_COLS)
    rc, hard, adv, _ = run_check(run)
    assert rc == 0, hard
    assert has(adv, "NO `ion` section", "cannot be restarted")


# The frame of the forest-resident ion plasma (every forest ion deck, issues
# #460, #601): the ion state rides the patch section `ionleaf` (on a two-way deck
# src01..04 beside ns/vs/ts per species; a state-0 record on
# a leaf outside the ion set) beside the slab potential `ionphi`, in place of the
# base-grid `ion` section.
def _leaf_frame(with_phi=True):
    blocks = [(g, 0, (16, 1, 8), (16 * ((g - 1) % 4), 0, 8 * ((g - 1) // 4)),
               (16, 1, 8), 0) for g in range(1, 9)]
    secs = [("u", 5, (1, 1, 1), 0, None),
            ("ionleaf", 29, (0, 0, 0), 0,
             [(0, 0, 0)] * 2 + [(1, 0, 7)] * 6)]
    if with_phi:
        secs.append(("ionphi", 1, (0, 0, 0), 0, None))
    return dict(engine=2, blocks=blocks, sections=secs)


def _key_on_run(tmp_path, with_phi=True, **deck):
    keys = dict(i_ionosphere=2, i_amr=1, amr_regrid_int=0, amr_max_level=0)
    keys.update(deck)
    run = mkrun(tmp_path, frame=_leaf_frame(with_phi), **keys)
    write_history(run, cols=HIST_CORE + ION_COLS)
    return run


def test_a_forest_resident_frame_carries_the_ion_state(tmp_path):
    """A forest frame carries `ionleaf` + `ionphi` and no `ion` section: it is
    the restartable ion state of its class, never the advisory that the ion
    state cannot be restarted (the checker read it so before issue #460)."""
    run = _key_on_run(tmp_path)
    rc, hard, adv, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "forest-resident ion state present", "`ionleaf`",
               "29 field(s) over 6 of 8 leaves in the ion set")
    assert not has(adv, "NO `ion` section")
    assert not has(adv, "is not a forest deck")
    assert not has(adv, "enters the leaves")


def test_a_leaf_frame_without_the_potential_section_is_hard(tmp_path):
    """The restart reader refuses a class-2 frame without `ionphi`."""
    run = _key_on_run(tmp_path, with_phi=False)
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "`ionleaf` without the potential section `ionphi`",
               "refuses such a frame")


def test_a_leaf_frame_off_the_forest_is_advisory(tmp_path):
    """A deck off the forest (i_amr 0) refuses a frame that carries
    `ionleaf`."""
    run = _key_on_run(tmp_path, i_amr=0)
    rc, hard, adv, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "forest-resident ion state present")
    assert has(adv, "is not a forest deck", "refused")


def test_a_base_grid_frame_on_a_forest_ion_deck_is_the_entry(tmp_path):
    """A forest ion deck's frame that carries the base-grid `ion` section (a
    frame of the slab, or of a program before the key's removal) is an entry
    for a restart, never a continuation (issue #601)."""
    blocks = [(g, 0, (16, 1, 8), (16 * ((g - 1) % 4), 0, 8 * ((g - 1) // 4)),
               (16, 1, 8), 0) for g in range(1, 9)]
    frame = dict(engine=2, blocks=blocks,
                 sections=[("u", 5, (1, 1, 1), 0, None),
                           ("ion", 29, (0, 0, 0), 0, [(1, 0, 7)] * 8)])
    run = mkrun(tmp_path, frame=frame, i_ionosphere=2, i_amr=1,
                amr_regrid_int=0, amr_max_level=0)
    write_history(run, cols=HIST_CORE + ION_COLS)
    rc, hard, adv, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "ion state present")
    assert has(adv, "base-grid `ion` section", "enters the leaves")


def test_an_amr_run_wants_patch_engine_frames(tmp_path):
    run = mkrun(tmp_path, i_amr=1, amr_regrid_int=0, amr_max_level=0)
    rc, hard, adv, _ = run_check(run)
    assert rc == 0, hard
    assert has(adv, "non-patch #ckpt engine", "carves from")


def test_a_patch_engine_frame_is_the_native_amr_restart(tmp_path):
    run = mkrun(tmp_path, i_amr=1, amr_regrid_int=0, amr_max_level=0,
                frame=dict(engine=2))
    rc, hard, _, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "frame(s) on the patch engine")


def test_the_magnitude_suffix_extension_family_pairs_too(tmp_path):
    """ckpt_ext writes 5 digits + c/k/m on an nt_scale/=1 deck (issue #215)."""
    run = mkrun(tmp_path, steps=("00012k",))
    rc, hard, _, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "at step(s) 00012k")


# =============================================================================
# Regression -- the historical verdicts are unchanged
# =============================================================================

def test_healthy_run_still_passes(tmp_path):
    run = mkrun(tmp_path)
    rc, hard, _, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "checkpoint frames")


def test_full_run_with_healthy_region_streams_passes(tmp_path):
    run = mkrun(tmp_path, n_skip_s=100, n_skip_t=100, i_dir_ts1=3)
    _box(run)
    write_station(run)
    rc, hard, _, _ = run_check(run)
    assert rc == 0, hard


def _frec(words):
    import struct
    body = struct.pack("<%dd" % len(words), *words)
    return struct.pack("<i", len(body)) + body + struct.pack("<i", len(body))


def _v1(n=2, lu=5):
    """n version-1 records of the form of record (12 Lu + 1 words each)."""
    return b"".join(_frec([float(k)] + [0.01] * (12 * lu)) for k in range(n))


def _v2(n=3, nlv=1, n_var=5, scrub=False):
    """A version-2 filt.dat of the rule (the programs between issues #903
    and #948): the cleanse armed, 3 steps per interval, k + 1 sweeps at a
    largest dose 0.4 (k + 1); the scrub armed at one sweep or off."""
    import struct
    head = b"WXFILT02" + struct.pack("<3d", 2.0, float(n_var), float(nlv))
    out = struct.pack("<i", len(head)) + head + struct.pack("<i", len(head))
    for k in range(n):
        w = [10.0 * (k + 1), 5.0 * (k + 1), 1.0, 3.0]
        w += [float(k + 1), 1e-3, 0.4 * (k + 1)] * nlv
        w += ([1.0, 3.0] + [1.0, 0.01, 0.2] * nlv) if scrub else \
            ([0.0, 0.0] + [0.0, 1.0e300, 0.0] * nlv)
        w += [100.0, 10.0, 1.0] * (3 * n_var)
        out += _frec(w)
    return out


def test_the_filter_log_is_seen_under_its_per_zone_name(tmp_path):
    """filt_<z>.dat is the one output family the container did not absorb; the
    flat-name-only check was silently vacuous on every zoned deck (a run of the form
    of record, whose params.out states no switch of the rule)."""
    run = mkrun(tmp_path, k_interface1=16, frame=dict(blocks=zone_blocks([16, 16])))
    (run / "filt_0.dat").write_bytes(_v1())
    (run / "filt_1.dat").write_bytes(_v1(3))
    rc, hard, _, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "filter record filt_0.dat: version 1 (the filter form of record), 2 record(s)")
    assert has(ok, "filter record filt_1.dat: version 1", "3 record(s)")


def _rule_run(tmp_path, name="rule"):
    run = mkrun(tmp_path, name)
    with open(str(run / "params.out"), "a") as f:
        f.write("i_cleanse  1\ni_scrub  1\n")
    return run


def test_the_filter_record_of_the_rule_states_each_filter(tmp_path):
    """filt.dat version 2 of the grid-scale filter rule (issue #903): its records and
    steps, and per filter its steps, sweeps per step and largest dose, read through the
    postprocess reader filt_record.py; the files a restart kept and the per-zone record
    of the form of record beside it named."""
    run = _rule_run(tmp_path)
    (run / "filt.dat").write_bytes(_v2())
    (run / "filt.dat.leg100").write_bytes(_v2(2, scrub=True))
    (run / "filt_0.dat").write_bytes(_v1())
    rc, hard, adv, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "filter record filt.dat: version 2 (the grid-scale filter rule), "
                   "3 record(s), nt 5 to 15; cleanse: 9 steps, at most 3 sweep(s) per step, "
                   "largest per-cell dose 1.2, more than one sweep in the intervals of 2 of "
                   "3 records; full-field scrub: off")
    assert has(ok, "filter record filt.dat.leg100 (an earlier leg kept by a restart): "
                   "version 2", "full-field scrub: 6 steps, at most 1 sweep(s) per step")
    assert has(ok, "filter record filt_0.dat (the per-zone record of the form of record, "
                   "not continued by the rule): version 1")
    assert not has(adv, "filt")


FIX3 = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                                     "..", "postprocess", "tests", "fixtures", "filt_v3"))


def test_the_filter_record_of_the_conservative_form_states_its_books(tmp_path):
    """filt.dat version 3 of the conservative form (issue #948), the record of a
    zone-engine run kept as a postprocess fixture: per filter its steps, sweeps and dose
    and, for the cleanse whose books were formed, the heat it returned with its negative
    part and the largest net over gross of the conserved words; the scrub forms no book.
    A version-2 file a restart kept aside beside it is still read; a version-3 head with
    no record is an advisory."""
    run = _rule_run(tmp_path)
    with open(os.path.join(FIX3, "zone_engine.dat"), "rb") as f:
        (run / "filt.dat").write_bytes(f.read())
    (run / "filt.dat.leg20").write_bytes(_v2(2, scrub=True))
    rc, hard, adv, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "filter record filt.dat: version 3 (the conservative form of issue "
                   "#948), 4 record(s), nt 10 to 40; cleanse: 40 steps, at most 1 sweep(s) "
                   "per step, largest per-cell dose 0.0136, books formed on 40 sweep(s): "
                   "heat returned 4.984e+06 J (negative part -1.482e+06 J), largest net "
                   "over gross 3.4e-17; full-field scrub: 40 steps, at most 1 sweep(s) per "
                   "step, largest per-cell dose 0.798")
    assert has(ok, "filter record filt.dat.leg20 (an earlier leg kept by a restart): "
                   "version 2 (the grid-scale filter rule)")
    assert not has(adv, "filt")
    head = b"WXFILT03" + struct.pack("<3d", 3.0, 5.0, 1.0)
    (run / "filt.dat").write_bytes(struct.pack("<i", 32) + head + struct.pack("<i", 32))
    rc, hard, adv, _ok = run_check(run)
    assert rc == 0 and has(adv, "filter record filt.dat: version 3 with its head and no "
                                "record")


def _v4_books(net3, slot):
    """A version-4 filt.dat (issue #970) of one record and one level from the layout of
    solution_filter.f filt_record(): the filter of `slot` (0 the cleanse, 1 the scrub)
    armed on 2 steps of one sweep, its books formed on 2 sweeps with the net `net3` and the
    gross 1 of Mz (every other book word 0), Q 4 and Q- -1 on 2 sweeps, the other filter
    off; the 9 + 12 n_var detector words (n_var 5) 0."""
    import struct
    head = b"WXFILT04" + struct.pack("<3d", 4.0, 5.0, 1.0)
    off = [0.0, 0.0, 0.0, 1.0e300, 0.0, 0.0] + [0.0] * 16
    on = [1.0, 2.0, 1.0, 0.01, 0.5, 0.6, 2.0]
    on += [0.0, 0.0, net3, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 4.0, -1.0, 2.0]
    w = [10.0, 5.0] + (on + off if slot == 0 else off + on) + [0.0] * (9 + 12 * 5)
    return struct.pack("<i", len(head)) + head + struct.pack("<i", len(head)) + _frec(w)


def test_the_filter_record_states_the_k0_reading_of_the_scrub(tmp_path):
    """Where the conservative scrub formed books (filt.dat version 4) the line carries the
    K0 reading of issue #970 per record (filt_record.k0(): 16 u over a gross of 1 reads 0.5
    of 32 u) with its step; a reading above 1 is an advisory naming the step."""
    run = _rule_run(tmp_path)
    (run / "filt.dat").write_bytes(_v4_books(16.0 * 2.0 ** -53, 1))
    rc, hard, adv, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "filter record filt.dat: version 4 (the conservative scrub of issue #970), "
                   "1 record(s), nt 5 to 5; cleanse: off; "
                   "full-field scrub: 2 steps, at most 1 sweep(s) per step, largest per-cell "
                   "dose 0.5, books formed on 2 sweep(s): heat returned 4 J (negative part "
                   "-1 J), largest net over gross 1.8e-15; K0 0.5 of 32 u of the record's "
                   "gross (the largest record's net z momentum of either filter, nt 5)")
    assert not has(adv, "filt")
    (run / "filt.dat").write_bytes(_v4_books(1.0e-3, 1))
    rc, hard, adv, ok = run_check(run)
    assert rc == 0, hard
    assert has(adv, "filter record filt.dat: K0 reads 2.8e+11 at nt 5, above its bar of 1")


def test_the_filter_record_states_the_k0_reading_of_the_cleanse(tmp_path):
    """The cleanse's book takes the scrub's bound (issue #970), so K0 is read where only
    the cleanse formed books: 8 u over a gross of 1 reads 0.25 of 32 u; a net of 1e-3 of
    the gross is an advisory naming the step."""
    run = _rule_run(tmp_path)
    (run / "filt.dat").write_bytes(_v4_books(8.0 * 2.0 ** -53, 0))
    rc, hard, adv, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "full-field scrub: off; K0 0.25 of 32 u of the record's gross (the "
                   "largest record's net z momentum of either filter, nt 5)")
    assert not has(adv, "filt")
    (run / "filt.dat").write_bytes(_v4_books(1.0e-3, 0))
    rc, hard, adv, ok = run_check(run)
    assert rc == 0, hard
    assert has(adv, "filter record filt.dat: K0 reads 2.8e+11 at nt 5, above its bar of 1")


def test_a_filter_record_that_cannot_be_read_is_an_advisory(tmp_path):
    """A torn record (a run stopped while writing it) or a program of the rule that left
    no filt.dat is reported, never a hard-fail: the record is a diagnostic no later leg
    or stage continues."""
    run = _rule_run(tmp_path)
    (run / "filt.dat").write_bytes(_v2()[:-3])
    rc, hard, adv, _ok = run_check(run)
    assert rc == 0, hard
    assert has(adv, "filter record filt.dat is not readable: filt.dat: a torn record "
                    "(record 3)")
    run = _rule_run(tmp_path, "none")
    rc, hard, adv, _ok = run_check(run)
    assert rc == 0 and has(adv, "no filt.dat: a program of the grid-scale filter rule")


# ---- deck value grammar (issue #215): the c/k/m magnitude suffix ----

def test_read_inp_scalars_magnitude_suffix(tmp_path):
    """`nt_restart 12k` is legal deck grammar (param_reader.f's c/k/m
    multiplier) and is what chain_step.sh writes on an nt_scale/=1 deck;
    a digits-only reader silently dropped it, mis-keying the box-mosaic
    cross-leg cut at issue #215."""
    p = tmp_path / "warmx.inp"
    p.write_text("i_restart 1\nnt_restart 12k\nn_steps 100k\n"
                 "n_skip_s 2c\nNx 64\nbad_key 12kk\n")
    out = co.read_inp_scalars(
        str(p), {"i_restart", "nt_restart", "n_steps", "n_skip_s", "Nx",
                 "bad_key"})
    assert out["nt_restart"] == 12000
    assert out["n_steps"] == 100000
    assert out["n_skip_s"] == 200
    assert out["Nx"] == 64
    assert out["i_restart"] == 1
    assert "bad_key" not in out


def test_a_missing_regrid_ledger_names_where_the_stream_opens(tmp_path):
    """A regridding forest without amr_track.out stopped before the stream
    opened, which since issue #462 is after the arm of the ion group inside
    amr_setup; the message points at the log's ERROR line rather than at
    amr_setup alone."""
    run = mkrun(tmp_path, i_amr=1, amr_regrid_int=8, amr_max_level=2)
    rc, hard, _, _ = run_check(run)
    assert rc == 1
    assert has(hard, "amr_track.out MISSING",
               "before or inside amr_setup, at or before the ion-group arm",
               "ERROR line")


# =============================================================================
# Completion per engine, the forest's regrid table, and the decomposition rule.
# The run state is run_state.py's (tests/test_run_state.py holds every reader to
# it on the corpus); these tests hold how check_outputs.py words it and which
# integrity rules follow from it.  The slab and the zone engine end with
# `Run time  =` and cpu_time.out (warmx.f epilogue); the patch engine ends with
# `AMR run complete.` (amr_driver.f amr_main_loop()) and writes no cpu_time.out.
# =============================================================================

import subprocess              # noqa: E402

STAGES = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
TRIAGE = os.path.join(STAGES, "debug", "scripts", "triage.sh")
HEALTH = os.path.join(STAGES, "check-run", "scripts", "run_health.sh")


def _state(out):
    """The run state line check_outputs.py prints under its header."""
    return [l.split("run state:", 1)[1].strip() for l in out.splitlines()
            if l.startswith("  run state:")][0]


def test_a_completed_forest_reads_complete(tmp_path):
    """The patch engine's completion line is the forest's completion; its
    missing cpu_time.out is the engine's statement, not an advisory."""
    run = forest_run(tmp_path)
    rc, hard, adv, ok = run_check(run)
    assert rc == 0, hard
    assert _state(run_check_out(run)[1]) == (
        "complete: run.log carries the patch engine's completion line "
        "'AMR run complete.' (line 4)")
    assert has(ok, "cpu_time.out not written: the patch engine")
    assert not has(adv, "completion not confirmed")
    assert not has(adv, "cpu_time.out")


def test_a_forest_launched_on_another_deck_name_is_read_from_params_out(
        tmp_path):
    """The engine comes from params.out (the effective value) when the deck
    file is not warmx.inp: a forest run as `mpirun ./warmx case.inp`."""
    run = forest_run(tmp_path, deck_name="case.inp")
    rc, out = run_check_out(run)
    assert _state(out).startswith("complete: run.log carries the patch engine's")
    assert "completion not confirmed" not in out


def test_a_forest_stopped_mid_run_is_not_complete(tmp_path):
    rc, hard, adv, ok = run_check(forest_run(tmp_path, log=" step 40\n"))
    assert rc == 3, hard
    assert has(adv, "completion not confirmed: run.log carries no completion line "
               "of the patch engine ('AMR run complete.')")


def _result(run, *args):
    """(rc, the RESULT line) of check_outputs.main() over `run`."""
    rc, out = run_check_out(run, *args)
    return rc, [l.split(">>> RESULT:", 1)[1].strip() for l in out.splitlines()
                if ">>> RESULT:" in l][0]


@pytest.mark.parametrize("engine", ["slab", "zone", "patch"])
def test_a_stopped_run_reads_one_incomplete_verdict_on_every_engine(tmp_path, engine):
    """A run stopped externally (a wall-clock limit, by hand) or still in flight carries no
    completion line: every engine reads the one verdict INCOMPLETE at exit 3 with the run
    state's words, never MECHANICAL CHECKS PASS and never an integrity HARD-FAIL on the
    missing cpu_time.out, which the epilogue writes at completion."""
    if engine == "patch":
        run = forest_run(tmp_path, log=" step 40\n")
    else:
        run = mkrun(tmp_path, **({"k_interface1": 16} if engine == "zone" else {}))
        (run / "cpu_time.out").unlink()
        (run / "run.log").write_text("WARM-X\n step 40\n")
    old = time.time() - 3 * 3600 - 12 * 60
    os.utime(run / "run.log", (old, old))
    rc, res = _result(run)
    assert rc == 3, res
    assert res.startswith("INCOMPLETE (stopped: no completion line and no fatal line; "
                          "run.log was last written 3 h 12 min ago, beyond 600 s (a "
                          "wall-clock limit or a stop by hand)) -- "), res
    _rc, hard, adv, _ok = run_check(run)
    assert not has(hard, "cpu_time.out")


def test_an_incomplete_verdict_names_each_state(tmp_path):
    """The RESULT clause is the run state's: in flight, stopped (above) or no run log,
    whose label the report's sentence table keys on ('INCOMPLETE (no run log')."""
    run = mkrun(tmp_path, name="fresh")
    (run / "cpu_time.out").unlink()
    (run / "run.log").write_text("WARM-X\n step 40\n")
    rc, res = _result(run)
    assert rc == 3 and res.startswith("INCOMPLETE (in flight: no completion line and no "
                                      "fatal line; run.log was last written "), res
    assert "within 600 s) -- " in res
    run = mkrun(tmp_path, name="nolog")
    (run / "run.log").unlink()
    rc, res = _result(run)
    assert rc == 3 and res.startswith("INCOMPLETE (no run log: no run log found (the "
                                      "manifest's outputs.stdout, run.log or a scheduler "
                                      "segment log); name one with --log PATH) -- "), res
    assert res.endswith("name the run log with --log PATH")


def test_an_empty_log_points_to_the_solvers_output(tmp_path):
    """A solver run under a debugger wrapper or a redirect leaves run.log empty while its
    output, completion line included, lies in another file: the stopped verdict of an
    empty log says so and names --log, inferring no wall-clock limit or stop by hand,
    and the run read through --log is complete."""
    run = mkrun(tmp_path)
    (run / "run.log").write_bytes(b"")
    (run / "gdb.0.txt").write_text("WARM-X\n" + SLAB_DONE)
    old = time.time() - 3 * 3600 - 12 * 60
    os.utime(run / "run.log", (old, old))
    rc, res = _result(run)
    assert rc == 3, res
    assert res.startswith("INCOMPLETE (stopped: no completion line and no fatal line; "
                          "run.log is empty (no non-blank line) and was last written 3 h "
                          "12 min ago, beyond 600 s: the solver's output went to another "
                          "file (name it with --log PATH), or the run stopped before any "
                          "reached run.log) -- "), res
    assert "wall-clock" not in res
    rc, res = _result(run, "--log", run / "gdb.0.txt")
    assert rc == 0 and res.startswith("MECHANICAL CHECKS PASS"), res


def test_a_stale_cpu_time_is_no_evidence_of_completion(tmp_path):
    """cpu_time.out stays in place from an earlier leg, so a log without the completion
    line reads incomplete whatever cpu_time.out holds (it read PASS before)."""
    run = mkrun(tmp_path)
    (run / "run.log").write_text("WARM-X\n step 40\n")
    old = time.time() - 3 * 3600
    os.utime(run / "run.log", (old, old))
    rc, res = _result(run)
    assert rc == 3 and res.startswith("INCOMPLETE (stopped: "), res


def test_only_the_solvers_run_time_line_completes_a_slab(tmp_path):
    """The line warmx.f writes is `Run time  =` (two blanks) and a number at the start of
    a line; a one-blank form or prose naming a run time completes nothing."""
    for name, log in (("one_blank", "WARM-X\n Run time = 12.5\n"),
                      ("prose", " estimated run time 3 h\n step 40\n")):
        run = mkrun(tmp_path, name=name)
        (run / "run.log").write_text(log)
        rc, res = _result(run)
        assert rc == 3 and res.startswith("INCOMPLETE (in flight: "), (name, res)
    rc, res = _result(mkrun(tmp_path, name="solver"))
    assert rc == 0 and res.startswith("MECHANICAL CHECKS PASS"), res


def test_the_log_is_named_by_argument_or_the_manifest(tmp_path):
    """--log names the run log and --manifest the manifest whose outputs.stdout names
    it; with neither, a scheduler segment log stands for an absent run.log (a chain's
    segment job writes its stdout to the scheduler's job file)."""
    run = mkrun(tmp_path)
    (run / "run.log").rename(tmp_path / "elsewhere.log")
    rc, res = _result(run)
    assert rc == 3 and res.startswith("INCOMPLETE (no run log: "), res
    rc, out = run_check_out(run, "--log", tmp_path / "elsewhere.log")
    assert rc == 0 and _state(out).startswith("complete: elsewhere.log carries"), out
    (tmp_path / "elsewhere.log").rename(run / "leg.out")
    mani = tmp_path / "m.json"
    mani.write_text('{"outputs": {"stdout": "leg.out"}}\n')
    rc, out = run_check_out(run, "--manifest", mani)
    assert rc == 0 and _state(out).startswith("complete: leg.out carries"), out
    (run / "leg.out").rename(run / "warmx_seg.o4242")
    rc, out = run_check_out(run)
    assert rc == 0 and _state(out).startswith("complete: warmx_seg.o4242 carries"), out
    assert run_check_out(run, "--log", tmp_path / "absent.log")[0] == 2


def test_an_unreadable_engine_is_taken_from_the_completion_line(tmp_path):
    """With no i_amr row in params.out and no deck, the forest's line completes the run
    and the forest's integrity rules apply (no cpu_time.out owed, amr_track.out read)."""
    run = forest_run(tmp_path)
    (run / "warmx.inp").unlink()
    (run / "params.out").write_text(" Nx 64\n Ny 1\n Nz 32\n")
    rc, hard, adv, ok = run_check(run)
    assert rc == 0, hard
    assert has(ok, "engine not readable here", "read as the patch engine")
    assert has(ok, "cpu_time.out not written: the patch engine")
    assert has(ok, "amr_track.out: 12 regrid row(s)")


def test_check_outputs_without_the_library_exits_2(tmp_path):
    """The checker takes the run state from run_state.py beside it; a copy without the
    library refuses at exit 2 naming the file, never a verdict of its own."""
    import shutil
    import subprocess
    lone = tmp_path / "lone" / "check_outputs.py"
    lone.parent.mkdir()
    shutil.copy(co.__file__, str(lone))
    p = subprocess.run([sys.executable, "-I", "-B", str(lone), str(mkrun(tmp_path))],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True)
    assert p.returncode == 2, p.stdout + p.stderr
    assert "run_state.py" in p.stderr and "RESULT" not in p.stdout


def test_a_completed_slab_without_cpu_time_still_fails_integrity(tmp_path):
    """cpu_time.out stays required of a slab or zone-engine run whose state is complete
    (its Run time line present), and a completed run reads PASS at exit 0."""
    run = mkrun(tmp_path)
    assert _result(run)[0] == 0
    (run / "cpu_time.out").unlink()
    rc, res = _result(run)
    assert rc == 1 and res.startswith("HARD-FAIL")
    assert has(run_check(run)[1], "required output MISSING: cpu_time.out")


def test_a_forest_with_a_fatal_line_is_hard(tmp_path):
    run = forest_run(tmp_path, log=" ERROR: amr_fade_guard (regrid, nt=9): "
                     "leaf gid 4 reaches deck row 3\n")
    rc, out = run_check_out(run)
    assert rc == 1
    assert "[HARD-FAIL] solver-fatal token in run.log: 'ERROR:' (1 line(s))" in out
    assert _state(out).startswith("terminated: 1 solver-fatal line(s) in run.log")


def test_a_slab_does_not_take_the_forest_line_nor_the_reverse(tmp_path):
    """One statement per engine: the slab's completion is its `Run time  =` line,
    and a forest's log carrying a Run time line without its own completion line is
    not complete, nor a slab's carrying the forest's line."""
    rc, out = run_check_out(mkrun(tmp_path))
    assert _state(out).startswith("complete: run.log carries the slab and zone "
                                  "engine's completion line 'Run time'")
    run = forest_run(tmp_path, name="f2", log=SLAB_DONE)
    rc, hard, adv, ok = run_check(run)
    assert rc == 3 and has(adv, "completion not confirmed: run.log carries no "
                           "completion line of the patch engine")
    run = mkrun(tmp_path, name="s2")
    (run / "run.log").write_text("WARM-X\n" + AMR_DONE)
    rc, hard, adv, ok = run_check(run)
    assert rc == 3 and has(adv, "completion not confirmed: run.log carries no "
                           "completion line of the slab or zone engine ('Run time')")


def _trk(tmp_path, rows, header=TRK_ZONED, name="trk", cap=None):
    run = forest_run(tmp_path, name=name, track=[header] + rows)
    if cap is not None:
        p = run / "params.out"
        p.write_text(p.read_text().replace("20000.000000000000", "%d.0" % cap))
    return run_check(run)


def test_the_regrid_table_is_read(tmp_path):
    """Regrid count, leaves over time, tag totals, churn and the zones'
    coverage columns named by the header."""
    rows = [trk_row(8 * i, 100 + i - 1, 100 + i, tr=1, ncr=4, nrel=3,
                    zcov=(0.5, 0.25, 0.125, 0.0)) for i in range(1, 21)]
    rows[3] = trk_row(32, 103, 103, tr=0, tc=2, zcov=(0.5, 0.25, 0.125, 0.0))
    rc, hard, adv, ok = _trk(tmp_path, rows)
    assert rc == 0, hard
    assert has(ok, "amr_track.out: 20 regrid row(s) from nt=8 to nt=160",
               "leaves (nblk_new) 101 -> 120 (100 entering the first regrid), largest "
               "120 at nt=160")
    assert has(ok, "refine (ntag_r) 19, coarsen (ntag_c) 2",
               "leaves created (ncreat) 76, removed (nrel) 57",
               "a release by coarsening only where ntag_c > 0")
    assert has(ok, "zcov0=0.5000 zcov1=0.2500 zcov2=0.1250 zcov3=0.0000")
    assert has(ok, "growth over the last fifth (rows 17-20, nt=136..160): "
               "nblk_new 117 -> 120 (+2.6%) (threshold 10%)")
    assert not has(adv, "no coarsen tag")


def test_a_forest_released_at_its_first_regrid_states_its_entering_leaves(
        tmp_path):
    """A forest refined at setup (i_amr_spinup 1) whose first regrid releases
    the band (the W3 ramp arm: 11 304 -> 4 104 at nt 8) states the leaves
    entering that regrid; a first row that changes nothing adds no clause."""
    rows = [trk_row(8, 11304, 4104, tc=9600, ncr=2400, nrel=9600)] + [
        trk_row(8 * i, 4104, 4104) for i in range(2, 12)]
    rc, hard, adv, ok = _trk(tmp_path, rows, header=TRK_PLAIN)
    assert has(ok, "leaves (nblk_new) 4104 -> 4104 (11304 entering the first "
               "regrid)")
    rows = [trk_row(8 * i, 4104, 4104) for i in range(1, 12)]
    rc, hard, adv, ok = _trk(tmp_path, rows, header=TRK_PLAIN, name="flat")
    assert has(ok, "leaves (nblk_new) 4104 -> 4104, largest")


def test_regrid_table_growth_caps_and_refine_only_are_advisories(tmp_path):
    rows = [trk_row(8 * i, 90 * i, 100 * i * i // 4 + 100, tr=5, fc=0.95)
            for i in range(1, 11)]
    rc, hard, adv, ok = _trk(tmp_path, rows, header=TRK_PLAIN, cap=2500)
    assert rc == 0, hard
    assert has(adv, "(rows 9-10, nt=72..80): nblk_new 2125 -> 2600 (+22.4%)",
               "above the 10% threshold",
               "growing without bound")
    assert has(adv, "nblk_new 2600 of amr_patch_cap 2500 (1.040)",
               "near the patch cap")
    assert has(adv, "frac_cap", "0.9500", "the refinement depth binds")
    assert has(adv, "no coarsen tag on any of the 10 regrid row(s)",
               "refine-only")


def test_frac_cap_one_on_a_row_without_a_refinement_tag_is_no_binding_depth(tmp_path):
    """amr_driver.f amr_regrid() writes frac_cap 1 unless a cell lies above amr_ahi, so the
    smoke/c3ramp_d table (1.0000 on every row, nothing flagged after the release of the
    spin-up band) read 'the refinement depth binds' (finding O-F4): a row with no
    refinement tag states the value and its two readings without an advisory; the level
    cap is advised on only from the last row with a refinement tag; the release at the first
    regrid is counted among the regrids at which the leaf count fell (finding O-F6)."""
    rows = [trk_row(8, 11304, 4104, tc=9600, fc=1.0, ncr=2400, nrel=9600)] + [
        trk_row(8 * i, 4104, 4104, fc=1.0) for i in range(2, 12)]
    rc, hard, adv, ok = _trk(tmp_path, rows, header=TRK_PLAIN)
    assert not has(adv, "the refinement depth binds")
    assert has(ok, "frac_cap on the last row (nt=88): 1.0000 on a row with no refinement "
               "tag", "not read as a binding depth")
    assert has(ok, "the leaf count rose at 0 and fell at 1 of the 11 regrids")
    # a flagged row earlier binds; a later quiet row with the sentinel does not hide it
    rows = [trk_row(8 * i, 100 + i, 101 + i, tr=3, fc=0.95) for i in range(1, 6)] + [
        trk_row(8 * i, 106, 106, fc=1.0) for i in range(6, 12)]
    rc, hard, adv, ok = _trk(tmp_path, rows, header=TRK_PLAIN, name="flag")
    assert has(adv, "on the last row with a refinement tag (nt=40, ntag_r 3): 0.9500",
               "the refinement depth binds")
    assert has(ok, "the leaf count rose at 5 and fell at 0 of the 11 regrids")


def test_frac_cap_is_read_by_cap_hit_where_the_header_names_it(tmp_path):
    """From issue #887 every amr_track.out row ends with cap_hit, the leaf cells whose raw
    indicator exceeds amr_ahi, frac_cap's denominator (amr_driver.f amr_regrid()): frac_cap
    is read only where cap_hit > 0, whatever the row's refinement tags.  A row tagged by the
    ion vote alone (ntag_r 16, cap_hit 0, frac_cap 1: a gate arm at nt 8) read 'the
    refinement depth binds', and a row with cap_hit > 0 and no refinement tag was not read;
    a table without cap_hit (the program before issue #887) keeps the refinement-tag rule."""
    capped = TRK_PLAIN + "     cap_hit"
    rows = [trk_row(8, 100, 116, tr=16, fc=1.0) + "%12d" % 0] + [
        trk_row(8 * i, 116, 116, fc=1.0) + "%12d" % 0 for i in range(2, 6)]
    rc, hard, adv, ok = _trk(tmp_path, rows, header=capped)
    assert not has(adv, "the refinement depth binds")
    assert has(ok, "frac_cap on the last row (nt=40): 1.0000 with cap_hit 0",
               "no leaf cell's raw indicator exceeds amr_ahi")
    h = _sh(HEALTH, str(tmp_path / "trk"))
    assert "  amr_track.out level-cap fraction (frac_cap): cap_hit 0 on every row that " \
           "names it" in h and "depth binds" not in h, h
    assert has(ok, "cap_hit 0 on every row that names it")
    assert not has(ok, "cannot separate")
    # a row with no refinement tag and cells above amr_ahi carries a valid share
    rows = [trk_row(8, 100, 116, tr=16, fc=1.0) + "%12d" % 0,
            trk_row(16, 116, 116, fc=0.95) + "%12d" % 40,
            trk_row(24, 116, 116, fc=1.0) + "%12d" % 0]
    rc, hard, adv, ok = _trk(tmp_path, rows, header=capped, name="hit")
    assert has(adv, "on the last row with cap_hit > 0 (nt=16, cap_hit 40): 0.9500",
               "the refinement depth binds on the cells above amr_ahi")
    h = _sh(HEALTH, str(tmp_path / "hit"))
    assert ("  [CHECK] amr_track.out level-cap fraction (frac_cap, the share of the "
            "cap_hit leaf cells whose raw indicator exceeds amr_ahi that already lie at "
            "amr_max_level) on the last row with cap_hit > 0 (nt=16, cap_hit 40): "
            "0.9500, above 0.9 -- the refinement depth binds" in h), h
    assert "  amr_track.out frac_cap on the last row (nt=24): 1.0000 with cap_hit 0" in h, h
    rows[1] = trk_row(16, 116, 116, fc=0.5) + "%12d" % 40
    rc, hard, adv, ok = _trk(tmp_path, rows, header=capped, name="low")
    assert not has(adv, "the refinement depth binds")
    assert has(ok, "on the last row with cap_hit > 0 (nt=16, cap_hit 40): 0.5000")
    # the same rows under the header of the program before issue #887 keep the old rule
    rows = [trk_row(8, 100, 116, tr=16, fc=0.95)] + [
        trk_row(8 * i, 116, 116, fc=1.0) for i in range(2, 4)]
    rc, hard, adv, ok = _trk(tmp_path, rows, header=TRK_PLAIN, name="old")
    assert has(adv, "on the last row with a refinement tag (nt=8, ntag_r 16): 0.9500")
    assert has(ok, "cannot separate", "the program before issue #887")


def test_regrid_table_rows_it_cannot_read_are_counted(tmp_path):
    """A torn row is counted and left out; a row of another width (a
    restart leg of another column set under the older header) is counted
    and read by its shared columns -- nothing is dropped silently."""
    rows = [trk_row(8 * i, 100, 100, tr=1, tc=1) for i in range(1, 4)]
    rows += ["  torn", "   32  10x 100 1 1", trk_row(40, 100, 101)[:-9]]
    rc, hard, adv, ok = _trk(tmp_path, rows, header=TRK_PLAIN)
    assert has(adv, "2 row(s) could not be read")
    assert has(adv, "1 row(s) carry a token count other than their header's")
    assert has(ok, "amr_track.out: 4 regrid row(s)")
    assert has(ok, "4 row(s), below the 10 the growth trend is read over")


def test_a_static_forest_reads_no_regrid_table(tmp_path):
    run = forest_run(tmp_path, amr_regrid_int=0)
    (run / "params.out").write_text(
        (run / "params.out").read_text().replace(
            " amr_regrid_int       8.0", " amr_regrid_int       0.0"))
    rc, hard, adv, ok = run_check(run)
    assert has(adv, "amr_track.out not required (static forest")
    assert not has(ok, "regrid row(s)")


def _dims(run, nz, cores):
    (run / "dims.out").write_text(
        "     Nx     Ny     Nz    cores  nodes   n_pencil_y    n_pencil_z\n"
        "%7d%7d%7d%7d%7d%11d   %11d\n" % (64, 1, nz, cores, 1, 1, cores))


def test_decomposition_defers_to_launch_check(tmp_path):
    """A zoned deck and the exact ion-band partitioner have no Nz rule (the
    solver places the z pencils; the W3 runs of record ran np 96 on Nz 432),
    so no IMBALANCED advisory there; the plain slab keeps its statement."""
    run = mkrun(tmp_path, name="zoned", Nz=432, k_interface1=288,
                k_interface2=376, k_interface3=400)
    _dims(run, 432, 96)
    rc, hard, adv, ok = run_check(run)
    assert not has(adv, "IMBALANCED")
    assert has(ok, "decomposition (partitioner, launch_check.py)",
               "no Nz divisibility rule applies")
    run = mkrun(tmp_path, name="sz_ion", Nz=432, i_ionosphere=1,
                i_pencil_ion=1)
    _dims(run, 432, 96)
    rc, hard, adv, ok = run_check(run)
    assert not has(adv, "IMBALANCED")
    assert has(ok, "decomposition (partitioner", "i_pencil_ion 1")
    run = mkrun(tmp_path, name="slab", Nz=432)
    _dims(run, 432, 96)
    rc, hard, adv, ok = run_check(run)
    assert has(adv, "decomposition IMBALANCED: cores=96 does NOT divide "
               "Nz=432")
    run = forest_run(tmp_path, name="fslab", Nz=432)
    _dims(run, 432, 96)
    rc, hard, adv, ok = run_check(run)
    assert has(adv, "decomposition (slab, launch_check.py)",
               "the patch forest's base slab", "the leaves keep their own "
               "partition")


def _sh(script, *args):
    r = subprocess.run(["bash", script] + list(args), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    return r.stdout


def test_triage_classes_and_checks_a_forest_by_its_state(tmp_path):
    """triage.sh beyond the state (which tests/test_run_state.py holds on the corpus):
    a forest whose log holds the completion line and a solver-fatal line is classed
    by the fatal line and quoted, never as completed; a completed forest runs the
    mechanical check and states the regrid reading and its unwritten cpu_time.out; a
    forest stopped mid-run skips the check; a completed slab states its line."""
    done = forest_run(tmp_path, name="done")
    cut = forest_run(tmp_path, name="cut", log=" step 40\n")
    slab = mkrun(tmp_path, name="slab")
    both = forest_run(tmp_path, name="both", log=(
        "AMR run complete.\nMPI_ABORT was invoked on rank 0 in communicator "
        "MPI_COMM_WORLD\n"))
    rc, hard, adv, ok = run_check(both)
    assert rc == 1 and has(hard, "solver-fatal token in run.log")
    t = _sh(TRIAGE, str(both))
    assert "exit marker        : TERMINATED" in t
    assert "class 3s (stopped by a located line after step 0)" in t
    assert "MPI_ABORT was invoked on rank 0" in t
    assert "completion line is present too" in t
    assert "class 4 (completed)" not in t
    t = _sh(TRIAGE, str(done))
    assert "exit marker        : COMPLETED - AMR run complete." in t
    assert "[not written] cpu_time.out" in t
    assert "MECHANICAL CHECKS PASS" in t
    assert "regrid row(s)" in t
    t = _sh(TRIAGE, str(cut))
    assert "no completion marker: the patch engine" in t
    assert "skipped: run not complete yet" in t
    t = _sh(TRIAGE, str(slab))
    assert "exit marker        : COMPLETED -" in t and "Run time" in t


STOP_LINES = {
    "cap": (" ERROR: amr_regrid: the forest adaptation would raise the leaf count from 8604 "
            "to 20044, above the patch cap amr_patch_cap = 20000; it is refused and the run "
            "stops on every rank.  Raise amr_patch_cap to at least 20044, or raise amr_ahi.\n"
            "ERROR STOP\n", "CASE-LEVEL: the patch cap"),
    "fade": ("ERROR: amr_fade_guard (amr_regrid, nt=400): leaf gid 77 at level 1 reaches deck "
             "row 12, at or below the band bottom k_bal_bot = 14 of the frame restore; a "
             "refined leaf on a time-dependent lattice background.neutral must lie above the "
             "terrain fade band "
             "(raise z_amr_lo)\nERROR STOP\n", "CASE-LEVEL: the terrain fade guard"),
    "top": ("ERROR: amr_top_row_guard (amr_regrid, nt=40): the domain-top ion row holds "
            "leaves at levels 0 1 (leaf gid 3 at level 1, base x cells 1-8)\nERROR STOP\n",
            "CASE-LEVEL: the top-row guard"),
    "bug": (" AMR BUG: rank      0: amr_wind_ramp: the ramp moved the background temperature "
            "of leaf gid 5\nMPI_ABORT was invoked on rank 0 in communicator MPI_COMM_WORLD\n",
            "CODE-LEVEL: a defect of the patch forest's engine")}


@pytest.mark.parametrize("kind", sorted(STOP_LINES))
@pytest.mark.parametrize("grow", [False, True])
def test_triage_routes_a_forest_stopped_by_a_located_line(tmp_path, kind, grow):
    """A forest stopped after step 0 by its own located line (the patch cap, the fade and
    top-row guards: deck conditions; an AMR BUG abort: an engine defect) is classed by
    that line and quoted, whether or not its maxima grew, never 'in progress' nor the
    blow-up class (the calib/H patch-cap fixture read 'TERMINATED' beside 'in progress /
    inconclusive: no fatal line', findings O-F2 and O-F3)."""
    text, route = STOP_LINES[kind]
    run = forest_run(tmp_path, name="%s_%s" % (kind, grow), log=" step 40\n" + text)
    if grow:
        write_history(run, rows=[(100 * i, 100.0 * i, {"w_max": 0.1 * 1.3 ** i})
                                 for i in range(1, 13)])
    t = _sh(TRIAGE, str(run))
    assert "exit marker        : TERMINATED" in t
    assert "class 3s (stopped by a located line after step 0)" in t
    first = [l for l in text.splitlines() if "ERROR:" in l or "AMR BUG" in l][0]
    assert " ".join(first.split()) in " ".join(t.split())
    assert route in t
    assert "in progress / inconclusive" not in t and "class 3 (blows up" not in t


def test_triage_states_a_run_stopped_without_a_fatal_line(tmp_path):
    """A run whose log carries neither a completion nor a fatal line and was last written
    hours ago (calib/H, stopped by the wall clock) is classed stopped and pointed to its
    restart; the same log written seconds ago stays in progress (the report's 600-s rule,
    finding O-F2)."""
    run = forest_run(tmp_path, log=" step 40\n")
    t = _sh(TRIAGE, str(run))
    assert "in progress / inconclusive" in t and "keep watching" in t
    old = time.time() - 2 * 3600
    os.utime(run / "run.log", (old, old))
    t = _sh(TRIAGE, str(run))
    assert "exit marker        : STOPPED - no completion and no fatal line; run.log last " \
           "written 2 h 0 min ago" in t
    assert "stopped without a fatal line" in t and "restart from the newest checkpoint" in t
    assert "keep watching" not in t


def test_triage_classes_a_completed_run_with_growing_maxima_as_completed(
        tmp_path):
    """Growing maxima on a run that wrote its completion line (a spin-up's
    developing wave, as on the W3 smoke arms) are a completed run with a
    growth note, not the blow-up class; the same history on a run without
    its completion line keeps class 3."""
    rows = [(100 * i, 100.0 * i, {"w_max": 0.1 * 1.3 ** i}) for i in range(1, 13)]
    done = mkrun(tmp_path, name="grow_done")
    write_history(done, rows=rows)
    t = _sh(TRIAGE, str(done))
    assert "GROWING over last 10 samples" in t
    assert "class 4 (completed)" in t and "class 3" not in t
    assert "growing maxima on a run that completed: not a blow-up" in t
    cut = mkrun(tmp_path, name="grow_cut")
    write_history(cut, rows=rows)
    (cut / "run.log").write_text("WARM-X\n step 1200\n")
    (cut / "cpu_time.out").unlink()
    t = _sh(TRIAGE, str(cut))
    assert "class 3 (blows up mid-run)" in t


def test_triage_classes_by_the_run_state_before_the_history_count(tmp_path):
    """triage.sh classes a run by the run state of run_state.py before its history
    count: a run that wrote its completion line but no history row is completed
    (class 4), not 'won't start'; a fatal line and no history row is class 2; no
    run log and no history row is class 1 with the missing log stated; and with
    the library absent no state is printed and nothing is classified."""
    done = mkrun(tmp_path, name="done_nohist")
    (done / "history.out").unlink()
    t = _sh(TRIAGE, str(done))
    assert "run state          : complete:" in t
    assert "class 4 (completed)" in t and "class 1 (won't start)" not in t
    err = mkrun(tmp_path, name="err_nohist")
    (err / "history.out").unlink()
    (err / "run.log").write_text(" ERROR: the deck refuses\nERROR STOP\n")
    t = _sh(TRIAGE, str(err))
    assert "class 2 (NaN/terminates at step ~1)" in t
    nolog = mkrun(tmp_path, name="nolog_nohist")
    (nolog / "history.out").unlink()
    (nolog / "run.log").unlink()
    t = _sh(TRIAGE, str(nolog))
    assert "run state          : no_log:" in t
    assert "class 1 (won't start)" in t and "no run log was found either" in t
    # a copy of the readers without the library states no run state
    import re
    import shutil
    skill = os.path.normpath(os.path.join(STAGES, ".."))
    cp = tmp_path / "skill"
    for rel in ("stages/debug/scripts", "stages/check-run/scripts",
                "stages/case-setup/scripts", "stages/run/scripts", "warmx/scripts"):
        shutil.copytree(os.path.join(skill, rel), str(cp / rel))
    (cp / "stages/check-run/scripts/run_state.py").unlink()
    t = _sh(str(cp / "stages/debug/scripts/triage.sh"), str(done))
    assert re.search(r"run state\s*:\s*not determined", t)
    assert not re.search(r"run state\s*:\s*(complete|terminated|in_flight|stopped|no_log)\b", t)
    assert "not classified: the run state is not determined" in t
