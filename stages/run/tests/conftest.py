"""pytest config for the run-stage tests.

Adds ../scripts to sys.path so the tests import the run stage's Python tools
(launch_check, manifest) directly.  Every fixture is written under pytest's
tmp_path; no solver binary and no scheduler is invoked.  Run from the
repository root on a compute node (one test file on its own may run anywhere):

    python3 -m pytest skill/stages/run/tests -x -q
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
