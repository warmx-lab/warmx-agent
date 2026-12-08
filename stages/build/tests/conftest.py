"""pytest config for the build-stage tests.

Adds <repo>/config to sys.path so the tests import fortran_deps (the engine
behind `make depend` and `call_tree`) directly.  Every synthetic tree is
written under pytest's tmp_path; the one test that reads the real src/ tree
is read-only.  The suite runs on a compute node through
skill/stages/develop/scripts/checks.sh suites build (its interpreter: the
site profile); one file at a time, from skill/stages/build:

    python3 -m pytest -q tests/<file>
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
CONFIG = os.path.join(REPO, "config")
if CONFIG not in sys.path:
    sys.path.insert(0, CONFIG)
