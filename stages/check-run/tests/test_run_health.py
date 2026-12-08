"""Tests of the live status view skill/stages/check-run/scripts/run_health.sh.

Recurring task: keep the live view's displays and its reading of the run
state right.  The state is run_state.py's (`run state: <words>`): a
solver-fatal line marks the run terminated whatever the log's age; else the
engine's completion line; else the log's age (in flight within 600 s, stopped
beyond).  tests/test_run_state.py holds the view to the library on the whole
corpus; the planted directories below hold the fatal-first order and the
displays beside it, each beside a control the assertion must discriminate.

The script's own --selftest (built-in fixtures, no solver, no scheduler) runs
here so the suite carries it.

    python3 -m pytest skill/stages/check-run/tests/test_run_health.py -x -q
"""
import os
import shutil
import subprocess
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HEALTH = os.path.normpath(os.path.join(HERE, "..", "scripts", "run_health.sh"))

FATAL_LOG = (" step 100\n"
             " ERROR: iono_advance: substep fell below 1e-6 s\n"
             "ERROR STOP\n")
QUIET_LOG = " step 100\n step 200\n"


def _run(*args, env=None):
    p = subprocess.run(["bash", HEALTH] + list(args), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True,
                       env=env)
    return p.returncode, p.stdout


def _slab(tmp_path, name, log, age_s=0):
    run = tmp_path / name
    run.mkdir()
    (run / "params.out").write_text(" i_amr                0.0000000000000000\n")
    (run / "run.log").write_text(log)
    if age_s:
        t = time.time() - age_s
        os.utime(str(run / "run.log"), (t, t))
    return run


def test_selftest_passes(tmp_path):
    env = dict(os.environ, TMPDIR=str(tmp_path))
    rc, out = _run("--selftest", env=env)
    assert rc == 0, out
    assert "SELFTEST PASS" in out


def test_a_fresh_fatal_termination_is_terminated_not_in_flight(tmp_path):
    rc, out = _run(str(_slab(tmp_path, "fatal", FATAL_LOG)))
    assert rc == 0, out
    assert "run state: terminated: 2 solver-fatal line(s) in run.log, the first at " \
           "line 2" in out
    assert "    3:ERROR STOP" in out
    assert "run state: in_flight" not in out
    # control: the same fresh log without its fatal lines is in flight
    rc, out = _run(str(_slab(tmp_path, "quiet", QUIET_LOG)))
    assert rc == 0, out
    assert "run state: in_flight: no completion line and no fatal line; run.log " \
           "was last written" in out
    assert "run state: terminated" not in out


def test_an_old_fatal_termination_is_terminated_not_stopped(tmp_path):
    rc, out = _run(str(_slab(tmp_path, "fatal_old", FATAL_LOG, age_s=3 * 3600)))
    assert rc == 0, out
    assert "run state: terminated: 2 solver-fatal line(s) in run.log" in out
    assert "run state: stopped" not in out
    # control: an old log without a fatal line is a run stopped externally
    rc, out = _run(str(_slab(tmp_path, "quiet_old", QUIET_LOG, age_s=3 * 3600)))
    assert "run state: stopped: no completion line and no fatal line; run.log was " \
           "last written 3 h 0 min ago, beyond 600 s (a wall-clock limit or a stop by " \
           "hand)" in out
    assert "run state: terminated" not in out


def test_a_fatal_line_takes_precedence_over_the_completion_line(tmp_path):
    log = " step 100\nRun time  =       12.500\n STOP 3\n"
    rc, out = _run(str(_slab(tmp_path, "both", log)))
    assert rc == 0, out
    assert "run state: terminated: 1 solver-fatal line(s) in run.log, the first at " \
           "line 3; the completion line is present too, and the fatal line decides" in out
    assert "    3: STOP 3" in out
    # control: a clean completed log shows its completion line alone
    rc, out = _run(str(_slab(tmp_path, "done", " step 100\nRun time  =       12.500\n")))
    assert "run state: complete: run.log carries the slab and zone engine's " \
           "completion line 'Run time' (line 2)" in out
    assert "completion line 2: Run time  =       12.500" in out
    assert "run state: terminated" not in out
    assert "solver-fatal lines" not in out


def test_a_prose_run_time_is_no_completion(tmp_path):
    """Only the solver's line completes a run: a line that names a run time in prose
    read complete under the view's former case-insensitive 'Run time' match."""
    rc, out = _run(str(_slab(tmp_path, "prose", " estimated run time 3 h\n step 40\n",
                             age_s=3 * 3600)))
    assert "run state: stopped:" in out and "run state: complete" not in out, out


def test_the_view_reads_the_log_the_library_finds(tmp_path):
    """A chain's segment job writes no run.log; its scheduler segment log is the run
    log, read for the state and named in the block heading (the view printed no
    state for such a run before)."""
    run = tmp_path / "chain"
    run.mkdir()
    (run / "params.out").write_text(" i_amr                1.0000000000000000\n")
    (run / "warmx_seg.o4242").write_text(" step 40\n\nAMR run complete.\n\n")
    rc, out = _run(str(run))
    assert "--- run state and run log (%s) ---" % (run / "warmx_seg.o4242") in out, out
    assert "run state: complete: warmx_seg.o4242 carries the patch engine's " \
           "completion line" in out
    # control: with no log at all the state is no_log, never a state of its own
    (run / "warmx_seg.o4242").unlink()
    rc, out = _run(str(run))
    assert "--- run state (no run log found)" in out
    assert "run state: no_log: no run log found" in out


def test_the_fatal_set_is_sourced_from_the_tree_or_the_script_refuses(tmp_path):
    """An unguarded source fails open (every log would read clean), so a copy
    of the script outside the tree refuses with exit 2 instead of reading the
    state without the fatal set."""
    lone = tmp_path / "a" / "b" / "c" / "run_health.sh"
    lone.parent.mkdir(parents=True)
    shutil.copy(HEALTH, str(lone))
    run = _slab(tmp_path, "fatal", FATAL_LOG)
    p = subprocess.run(["bash", str(lone), str(run)], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    assert p.returncode == 2, p.stdout
    assert "cannot source" in p.stdout
    assert "in flight" not in p.stdout
