"""The worker-task verdict of triage.sh (its -t section).

Recurring task: triage.sh -t <base>/done/<name>.log reads a worker-queue task
by the two-signal rule of skill/stages/run/reference/worker-queue.md, the same
reading as the worker client (skill/stages/run/scripts/worker.sh verdict()):
rc 0, no line of the shared fatal-token set, and the task's last verdict line
(`<TAG>_RESULT: <word>`, or `<TAG>_RESULT <label>: <word>`) not FAIL.  A task
that passes those with the word WITHHELD or SKIP reads that word, never PASS (the
verdict rule of skill/stages/validate/scripts/gate_common.sh gate_result()).

Each case plants a run directory and a worker base under tmp_path; nothing is
launched and no scheduler is read.

    bash skill/stages/develop/scripts/checks.sh file skill/stages/debug/tests/test_triage.py
"""
import os
import shutil
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
TRIAGE = os.path.normpath(os.path.join(HERE, "..", "scripts", "triage.sh"))

pytestmark = pytest.mark.skipif(shutil.which("bash") is None,
                                reason="bash is not available")


def _verdict(tmp_path, name, log, rc):
    """The two-signal verdict line triage.sh prints for one planted task."""
    run = tmp_path / "run"
    run.mkdir(exist_ok=True)
    done = tmp_path / "base" / "done"
    done.mkdir(parents=True, exist_ok=True)
    (done / (name + ".log")).write_text(log)
    (done / (name + ".rc")).write_text("%d\n" % rc)
    (done / (name + ".done")).write_text("")
    p = subprocess.run(["bash", TRIAGE, str(run), "-t",
                        str(done / (name + ".log"))],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, timeout=120)
    assert p.returncode == 0, p.stdout
    hits = [l.strip() for l in p.stdout.splitlines()
            if l.strip().startswith("two-signal verdict:")]
    assert len(hits) == 1, p.stdout
    return hits[0][len("two-signal verdict:"):].strip()


@pytest.mark.parametrize("log,rc,word", [
    ("arm\nG_RESULT: PASS\n", 0, "PASS"),
    # a planted FAIL: the word fails the task whatever rc is
    ("arm\nG_RESULT: FAIL\n", 0, "FAIL"),
    ("arm\nG_RESULT: PASS\n", 1, "FAIL"),
    # WITHHELD with rc 0 is its own reading, in either form of the line
    ("arm\nG_RESULT: WITHHELD out of regime\n", 0, "WITHHELD"),
    ("G_RESULT: PASS\nSEAMGATE_RESULT leg: WITHHELD (out of regime)\n", 0,
     "WITHHELD"),
    # the word decides, not a FAIL inside the reason (worker.sh res_word())
    ("arm\nG_RESULT: WITHHELD (no FAIL branch on this leg)\n", 0,
     "WITHHELD"),
    # a later labelled line whose word sits before the colon is no verdict line
    ("G_RESULT: WITHHELD out of regime\nQNULL_RESULT qnull4 PASS: W=1e-05\n", 0,
     "WITHHELD"),
    # the batteries' SKIP word is its own reading, never PASS
    ("arm\nAMRBAT_RESULT: SKIP (2 rows not read)\n", 0, "SKIP"),
    # WITHHELD with a non-zero rc fails
    ("arm\nG_RESULT: WITHHELD out of regime\n", 1, "FAIL"),
    # the last verdict line decides, a labelled one included
    ("G_RESULT: PASS\nSEAMGATE_RESULT leg: FAIL (bar)\n", 0, "FAIL"),
])
def test_the_worker_task_verdict(tmp_path, log, rc, word):
    got = _verdict(tmp_path, "t", log, rc)
    assert got.split()[0] == word, got


# --- the mesh deck of a run directory ---------------------------------------

def _run_state(tmp_path, names):
    run = tmp_path / "run"
    run.mkdir()
    (run / "warmx.inp").write_text("Nx 8\nNy 1\nNz 8\n")
    for n in names:
        (run / n).write_text("Nx 8\nNy 1\nNz 8\n")
    p = subprocess.run(["bash", TRIAGE, str(run)], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True,
                       timeout=120)
    assert p.returncode == 0, p.stdout
    return p.stdout


@pytest.mark.parametrize("names,listed", [
    (("grid.inp",), "[present] grid.inp"),
    ((), "[MISSING] grid.inp"),
])
def test_the_run_state_lists_the_mesh_deck_it_reads(tmp_path, names, listed):
    out = _run_state(tmp_path, names)
    assert listed in out, out
    if names:
        assert "check_dims.py" in out and "skipped (need a mesh deck" not in out, out
