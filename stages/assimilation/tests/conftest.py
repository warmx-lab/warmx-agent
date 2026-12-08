"""pytest configuration of the assimilation stage's tests.

Adds ../scripts to sys.path so the tests import planner / build_background and
the other stage scripts directly, and serves the stage's source registry.

No converted product of a download is read and none is committed: the
measured gates read the converted info./grid./background.<layer> files, and
their tests form those files under the test's temporary directory, with the
planting helpers of test_planner_blend.py or, where the writer's own layout is
what a gate reads, with convert_assim_data.py's writer from analytic
datasets.  Every test therefore runs on a machine that carries the scripts
alone.

Suites run through skill/stages/develop/scripts/checks.sh suites assimilation
on a compute node; on a login node one file at a time, from the stage directory:
    $WARMX_PYTHON -I -m pytest -q -p no:cacheprovider tests/<file>
($WARMX_PYTHON: the stage's interpreter, named by the site profile).
"""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

REGISTRY = os.path.normpath(os.path.join(HERE, "..", "source_registry.yaml"))


@pytest.fixture(scope="session")
def registry():
    import planner as P
    return P.load_registry(REGISTRY)
