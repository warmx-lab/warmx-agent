"""The run stage's shell tools carry their own --selftest; this module runs each
one so the stage suite holds them.

  chain_step.sh    decide/post/collect round-trips on mock run directories and
                   manifests (the chain contract, reference/run-manifest.md)
  worker.sh        the worker-queue client and the job it writes, against a stub
                   scheduler: a PASS, a FAIL and an rc=0-with-a-fatal-token task through
                   written jobs run as workers (the two-signal rule), a WITHHELD task
                   (exit 5, in both forms of the verdict line, past a labelled line
                   with no verdict word after its colon; FAIL at a non-zero rc), a
                   SKIP task (exit 5), the base choice
                   (pinned_only, shortest queue), the scheduler states, STOP and the
                   idle exit, and the worker_submit.sh and worker_status.sh paths
  deck_edit.sh     every blank-line / end-of-file deck trap

Each self-test writes only under $TMPDIR (set to the test's tmp_path here) and
needs bash and python3; none runs a scheduler command.  The `python3` the scripts
call is pinned to the interpreter running the tests, so the result does not
depend on which python3 a node puts first on PATH.
"""
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))

# Seconds each self-test may take; measured well under a minute on a login node,
# the limit leaves room for a loaded compute node.
LIMIT = 300

pytestmark = pytest.mark.skipif(shutil.which("bash") is None,
                                reason="bash is not available")


def _env(tmp_path):
    """The environment of one self-test: its own TMPDIR, and a PATH whose
    python3 is this interpreter."""
    pybin = tmp_path / "pybin"
    pybin.mkdir()
    os.symlink(sys.executable, str(pybin / "python3"))
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    env = dict(os.environ)
    env["TMPDIR"] = str(tmp)
    env["PATH"] = str(pybin) + os.pathsep + env.get("PATH", "")
    for var in ("MOCK_VALIDATE_FAIL", "WARMX_WORKER_BASE", "WARMX_WORKER_BASES",
                "WARMX_SITE_ENV"):
        env.pop(var, None)
    return env


@pytest.mark.parametrize("script", ["chain_step.sh", "worker.sh", "deck_edit.sh"])
def test_selftest_passes(script, tmp_path):
    path = os.path.join(SCRIPTS, script)
    assert os.path.isfile(path), path
    p = subprocess.run(["bash", path, "--selftest"], cwd=str(tmp_path),
                       env=_env(tmp_path), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True,
                       timeout=LIMIT)
    tail = "\n".join(p.stdout.splitlines()[-40:])
    assert p.returncode == 0, "%s --selftest exited %d:\n%s" % (
        script, p.returncode, tail)
    assert "SELFTEST PASS" in p.stdout, tail
    assert "SELFTEST FAIL" not in p.stdout, tail
