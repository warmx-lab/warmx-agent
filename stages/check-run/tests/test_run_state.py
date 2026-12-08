"""Conformance tests of the one rule of the run state,
skill/stages/check-run/scripts/run_state.py.

Recurring task: hold every reader of a run's state to the library on one
planted corpus, RUN_STATE_CORPUS of tests/conftest.py (a new case is one row
there): the library, its command line, check_outputs.py, run_health.sh,
debug's triage.sh and run's chain_step.sh collect.  The report's reader is held
to the same corpus by the report's own tests (test_report_completion.py).  A
reader is read from the one line it prints (`run state: <state>: <words>`;
triage.sh `  run state          : ...`; chain_step.sh `[collect] run state: ...`)
and from its secondary signals (exit status, the manifest's status).

    python3 -m pytest skill/stages/check-run/tests/test_run_state.py -x -q
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time

import pytest

import run_state as RS
from conftest import (CORPUS, RUN_STATE_CORPUS, AMR_DONE, SLAB_DONE, corpus_dir,
                      mkrun, run_check, run_check_out)

HERE = os.path.dirname(os.path.abspath(__file__))
STAGES = os.path.normpath(os.path.join(HERE, "..", ".."))
SKILL = os.path.normpath(os.path.join(STAGES, ".."))
RS_PY = os.path.join(STAGES, "check-run", "scripts", "run_state.py")
CO_PY = os.path.join(STAGES, "check-run", "scripts", "check_outputs.py")
HEALTH = os.path.join(STAGES, "check-run", "scripts", "run_health.sh")
TRIAGE = os.path.join(STAGES, "debug", "scripts", "triage.sh")
CHAIN = os.path.join(STAGES, "run", "scripts", "chain_step.sh")
MANIFEST_PY = os.path.join(STAGES, "run", "scripts", "manifest.py")
OS_PYTHON = "/usr/bin/python3"     # the interpreter compute nodes and the report run
NAMES = [r[0] for r in RUN_STATE_CORPUS]

# the line each shell reader prints, read by its own prefix (a check_outputs.py run
# that triage.sh embeds is indented further and is not triage's line)
OWN_LINE = re.compile(r"^  run state\s*:\s*([A-Za-z_]+)")
COLLECT_LINE = re.compile(r"^\[collect\] run state\s*:\s*([A-Za-z_]+)")


def _run(cmd, env=None, cwd=None):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                       cwd=cwd)
    return (p.returncode, p.stdout.decode("utf-8", "replace"),
            p.stderr.decode("utf-8", "replace"))


def _one(out, rx):
    """(state, note) of the one line of `out` that `rx` matches."""
    hits = [m.group(1) for m in (rx.match(l) for l in out.splitlines()) if m]
    if len(hits) != 1:
        return None, "%d run-state line(s)" % len(hits)
    return hits[0], ""


def _notes(*notes):
    return "; ".join(n for n in notes if n)


def _kv(out):
    return dict(l.split("\t", 1) for l in out.splitlines() if "\t" in l)


def _scratch_env(scratch):
    """PATH with a qstat that exits 1 first, so triage.sh queries no scheduler."""
    d = os.path.join(scratch, "stub")
    os.makedirs(d, exist_ok=True)
    q = os.path.join(d, "qstat")
    with open(q, "w") as f:
        f.write("#!/bin/sh\nexit 1\n")
    os.chmod(q, 0o755)
    env = dict(os.environ)
    env["PATH"] = d + os.pathsep + env.get("PATH", "/usr/bin:/bin")
    return env


# --- the readers: (run, name, scratch, tree) -> (state, note) -----------------
# `tree` is the skill/ directory whose scripts are read (the repository's, or a
# planted copy); a note names a secondary signal that disagrees with the state.

def read_library(run, name, scratch, tree=SKILL):
    return RS.run_state(str(run))["state"], ""


def read_cli(run, name, scratch, tree=SKILL):
    rc, out, err = _run([sys.executable, "-B", RS_PY, "state", str(run)])
    state = _kv(out).get("state")
    note = "" if rc == RS.STATE_EXIT.get(state) and not err else "exit %d %s" % (rc, err)
    return state, note


def read_check_outputs(run, name, scratch, tree=SKILL):
    rc, out = run_check_out(run)
    state, note = _one(out, OWN_LINE)
    want = CORPUS[name][0].get("co_rc", {"complete": 0, "terminated": 1}.get(state, 3))
    return state, _notes(note, "" if rc == want else "exit %d, not %d" % (rc, want))


def read_run_health(run, name, scratch, tree=SKILL):
    rc, out, err = _run(["bash", os.path.join(tree, "stages/check-run/scripts/run_health.sh"),
                         str(run)])
    state, note = _one(out, OWN_LINE)
    return state, _notes(note, "" if rc == 0 else "exit %d" % rc)


def read_triage(run, name, scratch, tree=SKILL):
    rc, out, err = _run(["bash", os.path.join(tree, "stages/debug/scripts/triage.sh"),
                         str(run)], env=_scratch_env(scratch))
    state, note = _one(out, OWN_LINE)
    return state, _notes(note, "" if rc == 0 else "exit %d" % rc)


def read_chain_step(run, name, scratch, tree=SKILL):
    """collect on a manifest whose status is forced to completed: the run's own
    run.manifest.json where it has one, else one beside the corpus."""
    mani = os.path.join(str(run), "run.manifest.json")
    if not os.path.isfile(mani):
        mdir = os.path.join(scratch, "manifest")
        os.makedirs(mdir, exist_ok=True)
        mani = os.path.join(mdir, "run.manifest.json")
        _run([sys.executable, MANIFEST_PY, "init", mani, "run_dir=%s" % run,
              "scheduler=pbs"])
    _run([sys.executable, MANIFEST_PY, "set", mani, "status", "completed"])
    rc, out, err = _run(["bash", os.path.join(tree, "stages/run/scripts/chain_step.sh"),
                         "collect", mani])
    state, note = _one(out, COLLECT_LINE)
    with open(mani) as f:
        status = json.load(f).get("status")
    want = ("done", 0) if state == "complete" else ("failed", 3)
    return state, _notes(note, "" if (status, rc) == want else
                         "status %s exit %d, not %s exit %d" % (status, rc, want[0], want[1]))


READERS = {"library": read_library, "cli": read_cli, "check_outputs": read_check_outputs,
           "run_health": read_run_health, "triage": read_triage,
           "chain_step": read_chain_step}


def disagreements(rows, readers, tmp_path, tree=SKILL):
    """[(reader, row, got, want, note)] of every reader whose state of a corpus
    row is not the row's state, or whose secondary signal disagrees with it."""
    out = []
    for name, _spec, want in rows:
        for rname in sorted(readers):
            base = os.path.join(str(tmp_path), "%s__%s" % (rname, name))
            os.makedirs(base, exist_ok=True)
            run = corpus_dir(pathlib.Path(base), name)
            got, note = readers[rname](run, name, os.path.join(base, "scratch"), tree)
            if got != want or note:
                out.append((rname, name, got, want, note))
    return out


def assert_agree(diss):
    """Raise naming every disagreement by reader and row."""
    if diss:
        raise AssertionError("readers disagree with the run state:\n" + "\n".join(
            "  %s on %s: %s, the row's state %s%s" % (r, n, g, w, (" (%s)" % note)
                                                      if note else "")
            for r, n, g, w, note in diss))


# --- the rule ------------------------------------------------------------------

@pytest.mark.parametrize("args,want", [
    ((False, 0, None, None), "no_log"),
    ((False, 3, ("Run time",), 5.0), "no_log"),
    ((True, 1, ("Run time",), 5.0), "terminated"),
    ((True, 2, None, 1e6), "terminated"),
    ((True, 0, ("Run time",), 1e6), "complete"),
    ((True, 0, None, 599.999), "in_flight"),
    ((True, 0, None, 600.0), "stopped"),
    ((True, 0, None, -5.0), "in_flight"),
    ((True, 0, None, None), "stopped"),
])
def test_decide_is_the_table(args, want):
    assert RS.decide(*args) == want


def test_age_words_steps():
    assert [RS.age_words(a) for a in (-3, 45, 119.9, 120, 7199, 11520)] == [
        "0 s", "45 s", "119 s", "2 min", "119 min", "3 h 12 min"]


def test_completion_line_forms():
    """The solver's two lines, at the start of a line; one blank, a mid-line
    occurrence, lowercase, a missing number and prose are no completion line; an
    engine rejects the other engine's line; an unreadable engine takes either."""
    rt, amr = "Run time  =       12.500", "AMR run complete."
    assert RS.completion_of(rt, "slab") == ("Run time", "slab")
    assert RS.completion_of("  Run time  =    10712.521", "slab") == ("Run time", "slab")
    assert RS.completion_of("Run time  =   1.0D+01", "slab") == ("Run time", "slab")
    assert RS.completion_of(amr, "patch") == ("AMR run complete.", "patch")
    assert RS.completion_of("  AMR run complete.  ", "patch") is not None
    for line in ("Run time = 12.5", " Run time =   12.5 seconds", "the Run time  = 12.5",
                 "run time  = 12.5", "RUN TIME  = 12.5", " estimated run time 3 h",
                 "Run time  = seconds", "AMR run complete. (leg 2)", "AMR run complete",
                 "the AMR run complete."):
        for eng in ("slab", "patch", None):
            assert RS.completion_of(line, eng) is None, (line, eng)
    assert RS.completion_of(rt, "patch") is None
    assert RS.completion_of(amr, "slab") is None
    assert RS.completion_of(rt, None) == ("Run time", "slab")
    assert RS.completion_of(amr, None) == ("AMR run complete.", "patch")


def test_an_unreadable_engine_is_the_engine_of_the_line(tmp_path):
    run = mkrun(tmp_path)
    (run / "warmx.inp").unlink()
    st = RS.run_state(str(run))
    assert (st["engine"], st["engine_used"], st["state"]) == (None, "slab", "complete")
    (run / "run.log").write_text(" step 1\n" + AMR_DONE + SLAB_DONE)
    st = RS.run_state(str(run))
    assert st["engine_used"] == "slab" and st["completion_line_no"] == 5
    (run / "run.log").write_text(" step 1\n" + SLAB_DONE + AMR_DONE)
    st = RS.run_state(str(run))
    assert st["engine_used"] == "patch" and st["completion_line_no"] == 4
    assert RS.engine_of(str(run)) is None


def test_the_engine_reads_params_out_then_the_deck(tmp_path):
    run = tmp_path / "e"
    run.mkdir()
    assert RS.engine_of(str(run)) is None
    (run / "warmx.inp").write_text("Nx 64\n")
    assert RS.engine_of(str(run)) == "slab"
    (run / "warmx.inp").write_text("# i_amr 1\n  i_amr   2   # indented\n")
    assert RS.engine_of(str(run)) == "patch"
    (run / "params.out").write_text(" i_amr                0.0000000000000000\n")
    assert RS.engine_of(str(run)) == "slab"
    (run / "params.out").write_text(" i_amr                1.0000000000000000D+00\n")
    assert RS.engine_of(str(run)) == "patch"
    (run / "params.out").write_text(" Nx 64\n")
    (run / "warmx.inp").write_text("i_amr 0\n")
    assert RS.engine_of(str(run)) == "slab"
    (run / "deck.inp").write_text("i_amr 1\n")
    assert RS.engine_of(str(run), deck="deck.inp") == "patch"


def _touch(p, mtime=None, text="log\n"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    if mtime is not None:
        os.utime(str(p), (mtime, mtime))
    return p


def test_find_log_order(tmp_path):
    """(a) --log; (b) the manifest's outputs.stdout; (c) run.log; (d) the chain leg
    log of the highest K, then the newest scheduler segment log of the run directory
    under its three names; (e) the same in the manifest's submit_dir, else the
    manifest file's directory."""
    run = tmp_path / "run"
    run.mkdir()
    sub = tmp_path / "submit"
    assert RS.find_log(str(run)) == (None, None)
    _touch(sub / "w_seg.o100", 1000)
    _touch(sub / "w_seg.o200", 2000)
    man = {"submit_dir": str(sub), "outputs": {"stdout": "custom.log"}}
    assert RS.find_log(str(run), man) == (str(sub / "w_seg.o200"), "seg.o")
    mdir = tmp_path / "mdir"
    _touch(mdir / "x_seg.o7")
    assert RS.find_log(str(run), {}, str(mdir / "run.manifest.json")) == (
        str(mdir / "x_seg.o7"), "seg.o")
    # the three scheduler names in the run directory, the newest first; files that
    # are no segment log are never taken
    _touch(run / "a_seg.o4", 400)
    _touch(run / "a_seg-5.out", 500)
    _touch(run / "a_seg.out", 900)
    _touch(run / "notes_seg.txt", 900)
    assert RS.find_log(str(run), man) == (str(run / "a_seg-5.out"), "seg.o")
    _touch(run / "a_seg.6.out", 600)
    assert RS.find_log(str(run), man)[0] == str(run / "a_seg.6.out")
    _touch(run / "a_seg.o9", 600)
    assert RS.find_log(str(run), man)[0] == str(run / "a_seg.o9")   # equal mtime: name
    # a chain's leg log before a job file, the highest K whatever the times
    _touch(run / "run.seg9.log", 300)
    _touch(run / "run.seg10.log", 100)
    _touch(run / "run.seg.log", 900)
    assert RS.find_log(str(run), man) == (str(run / "run.seg10.log"), "seg.o")
    # run.log before a segment log; outputs.stdout first, relative or absolute
    _touch(run / "run.log")
    assert RS.find_log(str(run), man) == (str(run / "run.log"), "run.log")
    _touch(run / "custom.log")
    assert RS.find_log(str(run), man) == (str(run / "custom.log"), "outputs.stdout")
    absl = _touch(tmp_path / "elsewhere" / "job.out")
    assert RS.find_log(str(run), {"outputs": {"stdout": str(absl)}}) == (
        str(absl), "outputs.stdout")
    # the run directory's own manifest where none is passed; an unreadable one is none
    (run / "custom.log").unlink()
    _touch(run / "leg.out")
    (run / "run.manifest.json").write_text('{"outputs": {"stdout": "leg.out"}}\n')
    assert RS.find_log(str(run)) == (str(run / "leg.out"), "outputs.stdout")
    (run / "run.manifest.json").write_text("{not json\n")
    assert RS.find_log(str(run)) == (str(run / "run.log"), "run.log")
    assert RS.find_log(str(run), log=str(absl)) == (str(absl), "argument")


def test_fatal_lines_select_what_the_shell_selects(tmp_path):
    """The library reads the log from disk in binary and selects the lines the shell
    fragment selects, on the dialect logs of test_fatal_tokens.py."""
    from test_fatal_tokens import FIXTURES, shell_fatal_lines, _as_bytes
    for name, text in FIXTURES:
        p = tmp_path / ("%s.log" % name)
        p.write_bytes(_as_bytes(text))
        got = [n for n, _l in RS.scan_log(str(p), None)["fatal"]]
        assert got == shell_fatal_lines(str(p)), name


# --- the command line ----------------------------------------------------------

@pytest.mark.skipif(not os.path.exists(OS_PYTHON), reason="no %s here" % OS_PYTHON)
def test_the_cli_under_the_os_interpreter(tmp_path):
    """The library holds to Python 3.6: the command line and check_outputs.py run
    under the OS interpreter in isolated mode, as the report and the collect job
    run them."""
    env = dict(os.environ, LANG="C", LC_ALL="C")    # an ASCII stdout under 3.6
    for name, rc_want in (("01_slab_done", 0), ("03_slab_fatal_fresh", 1),
                          ("08_slab_cut_old", 3), ("13_slab_nolog_nocpu", 3),
                          ("27_binary_error_fresh", 1)):
        run = corpus_dir(tmp_path, name)
        rc, out, err = _run([OS_PYTHON, "-I", "-B", RS_PY, "state", str(run)], env=env)
        assert (rc, err) == (rc_want, ""), (name, rc, err)
        lines = out.splitlines()
        assert tuple(l.split("\t", 1)[0] for l in lines) == RS.STATE_KEYS
        assert all(l.count("\t") == 1 for l in lines)
        assert _kv(out)["state"] == CORPUS[name][1]
    rc, out, err = _run([OS_PYTHON, "-I", "-B", CO_PY, str(tmp_path / "01_slab_done")])
    assert rc == 0, out + err
    assert "MECHANICAL CHECKS PASS" in out


def test_the_cli_states_one_line_per_key(tmp_path):
    """The `state` output is the fixed key order with `-` for an absent value, a tab
    or control character inside a value read as one blank."""
    run = mkrun(tmp_path)
    (run / "run.log").write_text(" step 4\n\tSTOP\t3\t\n")
    rc, out, err = _run([sys.executable, "-B", RS_PY, "state", str(run)])
    assert rc == 1 and err == ""
    kv = _kv(out)
    assert [l.split("\t")[0] for l in out.splitlines()] == list(RS.STATE_KEYS)
    assert all(l.count("\t") == 1 for l in out.splitlines())
    assert kv["fatal_first"] == "2: STOP 3 " and kv["fatal_count"] == "1"
    assert kv["completion"] == "-" and kv["completion_line_no"] == "-"
    assert kv["engine"] == "slab" and kv["log_source"] == "run.log"
    assert kv["log"] == str(run / "run.log")
    old = int(time.time()) - 11520
    os.utime(str(run / "run.log"), (old, old))
    rc, out, err = _run([sys.executable, "-B", RS_PY, "state", str(run),
                         "--now", "%.1f" % (old + 11520.5)])
    assert _kv(out)["log_age_s"] == "11520"
    rc, out, err = _run([sys.executable, "-B", RS_PY, "state", str(run), "--log",
                         str(run / "run.log")])
    assert _kv(out)["log_source"] == "argument"
    mani = tmp_path / "m.json"
    mani.write_text('{"outputs": {"stdout": "%s"}}\n' % (run / "run.log"))
    rc, out, err = _run([sys.executable, "-B", RS_PY, "state", str(run), "--manifest",
                         str(mani)])
    assert _kv(out)["log_source"] == "outputs.stdout"


@pytest.mark.parametrize("argv", [
    ["state", "/nonexistent/run"], ["state"], ["state", ".", "--now", "soon"],
    ["state", ".", "--log", "/nonexistent/log"], ["state", ".", "--bogus"],
    ["bogus", "."], [], ["track", "/nonexistent/run"]])
def test_the_cli_refuses_with_one_line_and_no_traceback(argv):
    rc, out, err = _run([sys.executable, "-B", RS_PY] + argv)
    assert rc == 2
    assert len(err.splitlines()) == 1 and "Traceback" not in err, err
    if argv[:1] == ["state"]:
        assert out == "state\tunknown\n"
    else:
        assert out == ""


def test_track_prints_nothing_without_a_table(tmp_path):
    rc, out, err = _run([sys.executable, "-B", RS_PY, "track", str(mkrun(tmp_path))])
    assert (rc, out, err) == (0, "", "")


def test_the_words_name_the_log_and_the_evidence(tmp_path):
    w = lambda name: RS.run_state(str(corpus_dir(tmp_path, name)))["words"]  # noqa: E731
    assert w("01_slab_done") == ("complete: run.log carries the slab and zone engine's "
                                 "completion line 'Run time' (line 2)")
    assert w("21_chain_forest_pbs") == ("complete: warmx_seg.o12345 carries the patch "
                                        "engine's completion line 'AMR run complete.' "
                                        "(line 3)")
    assert w("05_slab_done_then_segv") == (
        "terminated: 1 solver-fatal line(s) in run.log, the first at line 3; the "
        "completion line is present too, and the fatal line decides")
    assert w("03_slab_fatal_fresh") == ("terminated: 2 solver-fatal line(s) in run.log, "
                                        "the first at line 2")
    assert w("07_slab_cut_fresh").startswith(
        "in_flight: no completion line and no fatal line; run.log was last written 3")
    assert w("07_slab_cut_fresh").endswith(" s ago, within 600 s")
    assert w("08_slab_cut_old") == (
        "stopped: no completion line and no fatal line; run.log was last written 3 h "
        "0 min ago, beyond 600 s (a wall-clock limit or a stop by hand)")
    # an empty log infers no external stop: a debugger wrapper or a redirect leaves it
    # empty, so the words point to --log; a fresh empty log stays in flight
    assert w("26_empty_log_old") == (
        "stopped: no completion line and no fatal line; run.log is empty (no non-blank "
        "line) and was last written 3 h 0 min ago, beyond 600 s: the solver's output "
        "went to another file (name it with --log PATH), or the run stopped before any "
        "reached run.log")
    assert w("25_empty_log_fresh").startswith(
        "in_flight: no completion line and no fatal line; run.log was last written ")
    assert w("13_slab_nolog_nocpu") == (
        "no_log: no run log found (the manifest's outputs.stdout, run.log or a "
        "scheduler segment log); name one with --log PATH")


def test_an_empty_log_is_read_alike_by_the_cli_and_triage(tmp_path):
    """The state command states log_empty, and triage.sh's exit marker and stopped
    class read it: a stopped log with no non-blank line names the empty log and
    infers no external stop, while a stopped log with lines keeps that reading."""
    def kv(name):
        rc, out, err = _run([sys.executable, "-B", RS_PY, "state",
                             str(corpus_dir(tmp_path, name))])
        return _kv(out)

    def triage(name):
        rc, out, err = _run(["bash", TRIAGE, str(corpus_dir(tmp_path, name))],
                            env=_scratch_env(str(tmp_path / "s")))
        mark = [l for l in out.splitlines() if l.startswith("  exit marker")]
        return mark, out
    assert kv("26_empty_log_old")["log_empty"] == "1"
    assert kv("08_slab_cut_old")["log_empty"] == "0"
    assert kv("13_slab_nolog_nocpu")["log_empty"] == "-"
    mark, out = triage("26_empty_log_old")
    assert mark == ["  exit marker        : STOPPED - no completion and no fatal line; "
                    "run.log is empty (the solver's output went to another file, or the "
                    "run stopped before any reached run.log)"], mark
    assert "wall-clock" not in out and "stopped externally" not in out, out
    mark, out = triage("08_slab_cut_old")
    assert len(mark) == 1 and mark[0].endswith("(a wall-clock limit or a stop by hand)")
    assert "the run was stopped externally" in out, out


# --- every reader gives the one state ----------------------------------------

@pytest.mark.parametrize("reader", sorted(READERS))
@pytest.mark.parametrize("name", NAMES)
def test_every_reader_gives_one_state(tmp_path, name, reader):
    rows = [r for r in RUN_STATE_CORPUS if r[0] == name]
    assert_agree(disagreements(rows, {reader: READERS[reader]}, tmp_path))


def test_the_corpus_covers_every_state_and_engine():
    """A corpus that misses a state or an engine would pass the readers vacuously."""
    assert {s for _n, _sp, s in RUN_STATE_CORPUS} == set(RS.STATES)
    assert {sp.get("engine", "slab") for _n, sp, _s in RUN_STATE_CORPUS} == {
        "slab", "zone", "patch", None}
    assert len(NAMES) == len(set(NAMES)) == len(CORPUS)


# --- the regrid table is read once ---------------------------------------------

TRACK_ROWS = ["32_track_growth_torn", "33_track_release", "34_track_cap_hit",
              "35_track_wide"]


@pytest.mark.parametrize("name", TRACK_ROWS)
def test_the_track_reading_is_one(tmp_path, name):
    """check_outputs.py's amr_track.out lines, run_health.sh's regrid block and the
    command line's `track` lines are the library's reading, line for line."""
    run = corpus_dir(tmp_path, name)
    ok, adv = RS.track_reading(str(run / "amr_track.out"), RS.patch_cap_of(str(run)))
    assert ok and ok[0].startswith("amr_track.out: ")
    _rc, _hard, co_adv, co_ok = run_check(run)
    assert [l for l in co_ok if l.startswith("amr_track.out")
            and not l.startswith("amr_track.out present,")] == ok
    assert [l for l in co_adv if l.startswith("amr_track.out")] == adv
    rc, out, err = _run([sys.executable, "-B", RS_PY, "track", str(run)])
    assert rc == 0 and err == ""
    assert out.splitlines() == ["OK\t" + l for l in ok] + ["CHECK\t" + l for l in adv]
    rc, out, err = _run(["bash", HEALTH, str(run)])
    lines = out.splitlines()
    i = [k for k, l in enumerate(lines) if l.startswith("--- amr_track.out")][0] + 1
    block = []
    while i < len(lines) and lines[i].strip():
        block.append(lines[i])
        i += 1
    assert block == ["  " + l for l in ok] + ["  [CHECK] " + l for l in adv]


def test_track_facts_count_the_rows(tmp_path):
    """The counts the report's census is held to (test_report_runinfo.py): regrids,
    refined and coarsen-tagged rows, rises, falls, created and removed, None where a
    row lacks the churn columns."""
    def facts(name):
        run = corpus_dir(tmp_path, name)
        rows, hdr, nmal, nwide = RS.read_amr_track(str(run / "amr_track.out"))
        return RS.track_facts(rows, hdr, RS.patch_cap_of(str(run))), nmal, nwide
    keys = ("regrids", "refined", "coarsen_tagged", "rose", "fell", "created", "removed")
    t, nmal, nwide = facts("32_track_growth_torn")
    assert [t[k] for k in keys] == [12, 12, 0, 12, 0, 60, 0] and (nmal, nwide) == (1, 0)
    assert t["growth"]["frac"] > RS.TRK_GROWTH_FRAC and t["patch_cap_frac"] == 820 / 20000.0
    t, nmal, nwide = facts("33_track_release")
    assert [t[k] for k in keys] == [11, 0, 1, 0, 1, None, None]
    assert (t["nblk_entry"], t["nblk_first"]) == (11304, 4104)
    t, nmal, nwide = facts("34_track_cap_hit")
    assert [t[k] for k in keys] == [3, 2, 0, 1, 0, None, None] and t["growth"] is None
    t, nmal, nwide = facts("35_track_wide")
    assert [t[k] for k in keys] == [11, 9, 2, 9, 2, 18, 13] and (nmal, nwide) == (0, 2)
    assert RS.track_facts([], None, None) == {}


# --- the comparison discriminates ------------------------------------------------

def test_a_planted_disagreement_fails_the_comparison(tmp_path):
    """(a) a reader that states complete everywhere is reported on every row whose
    state is not complete, by reader and row, and the assertion names them."""
    fake = {"fake": lambda run, name, scratch, tree: ("complete", "")}
    diss = disagreements(RUN_STATE_CORPUS, fake, tmp_path)
    assert {d[1] for d in diss} == {n for n, _sp, s in RUN_STATE_CORPUS if s != "complete"}
    assert {d[0] for d in diss} == {"fake"}
    with pytest.raises(AssertionError) as e:
        assert_agree(diss)
    assert "fake on 08_slab_cut_old: complete, the row's state stopped" in str(e.value)
    assert_agree(disagreements(RUN_STATE_CORPUS[:2], fake, tmp_path / "ok"))


def _skill_copy(tmp_path, library=True):
    """The scripts the shell readers run, copied to tmp_path/skill in their layout
    (without run_state.py where library is False)."""
    root = tmp_path / "skill"
    for rel in ("stages/check-run/scripts", "stages/debug/scripts", "stages/run/scripts",
                "warmx/scripts"):
        shutil.copytree(os.path.join(SKILL, rel), str(root / rel),
                        ignore=shutil.ignore_patterns("__pycache__"))
    (root / "stages/case-setup/scripts").mkdir(parents=True)
    shutil.copy(os.path.join(SKILL, "stages/case-setup/scripts/check_dims.py"),
                str(root / "stages/case-setup/scripts"))
    if not library:
        (root / "stages/check-run/scripts/run_state.py").unlink()
    return root


# a reader that maps the library's stopped to complete.  run_health.sh prints the
# library's words, so its plant is a shell function standing for python3 inside the
# copied script, rewriting the `state` call's output; triage.sh and chain_step.sh
# act on a state of their own and print it, so their plant maps that state at the
# line that sets it (the plant point must exist exactly once, or the test fails).
PLANT = ("python3() { if [ \"${2:-}\" = state ]; then command python3 \"$@\" | "
         "sed -e 's/^state\\tstopped$/state\\tcomplete/' "
         "-e 's/^words\\tstopped:/words\\tcomplete:/'; else command python3 \"$@\"; fi; }\n")
SHELL_READERS = {"run_health": "stages/check-run/scripts/run_health.sh",
                 "triage": "stages/debug/scripts/triage.sh"}
PLANTS = {
    "run_health": (SHELL_READERS["run_health"], None, PLANT),
    "triage": (SHELL_READERS["triage"], "STATE=$RS_STATE\n",
               'STATE=$RS_STATE; if [ "$STATE" = stopped ]; then STATE=complete; fi\n'),
    "chain_step": ("stages/run/scripts/chain_step.sh",
                   "rs_state=$(rs_get state); state=$rs_state   # the state acted on and printed\n",
                   'rs_state=$(rs_get state); state=$rs_state; '
                   'if [ "$state" = stopped ]; then state=complete; fi\n')}


def _plant(script, old, new):
    text = script.read_text()
    if old is None:
        first, rest = text.split("\n", 1)
        script.write_text(first + "\n" + new + rest)
        return
    assert text.count(old) == 1, "plant point %r of %s" % (old, script.name)
    script.write_text(text.replace(old, new))


@pytest.mark.parametrize("reader", sorted(PLANTS))
def test_a_planted_reader_is_reported(tmp_path, reader):
    """(b) a copy of the shell reader that maps stopped to complete is reported as a
    disagreement on the stopped rows 08 and 10, where the unmodified copy agrees."""
    rows = [r for r in RUN_STATE_CORPUS if r[0] in ("08_slab_cut_old", "10_forest_cut_old")]
    root = _skill_copy(tmp_path / "copy")
    readers = {reader: READERS[reader]}
    assert_agree(disagreements(rows, readers, tmp_path / "clean", tree=str(root)))
    rel, old, new = PLANTS[reader]
    _plant(root / rel, old, new)
    diss = disagreements(rows, readers, tmp_path / "planted", tree=str(root))
    assert [(d[0], d[1], d[2]) for d in diss] == [
        (reader, "08_slab_cut_old", "complete"), (reader, "10_forest_cut_old", "complete")]


@pytest.mark.parametrize("reader", sorted(SHELL_READERS))
def test_a_reader_without_the_library_states_none(tmp_path, reader):
    """Without run_state.py a shell reader prints `run state: not determined (...)`,
    never a state of its own, and keeps its exit status."""
    root = _skill_copy(tmp_path / "copy", library=False)
    for name in ("01_slab_done", "08_slab_cut_old"):
        run = corpus_dir(tmp_path / "runs", name)
        env = _scratch_env(str(tmp_path / "scratch"))
        rc, out, err = _run(["bash", str(root / SHELL_READERS[reader]), str(run)], env=env)
        assert rc == 0, out + err
        own = [l for l in out.splitlines() if OWN_LINE.match(l)]
        assert len(own) == 1 and re.match(r"^  run state\s*:\s*not determined \(", own[0]), \
            (name, own)
