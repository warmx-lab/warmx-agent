"""pytest configuration of the grid-stage tests.

Recurring task: the tests that read a solver source (the mesh program's key
tables, grid_hdr.h and grid_hdr.f, the lattice and terrain routines) and the
build of grid_generation in gridgen_case.py find each source through the one
locator, skill/warmx/scripts/src_tree.py, which this file puts on sys.path.

Run one test file from the repository root (a suite goes to a compute node):
    bash skill/stages/develop/scripts/checks.sh file skill/stages/grid/tests/<file>
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WARMX_SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "..", "..", "warmx", "scripts"))
if WARMX_SCRIPTS not in sys.path:
    sys.path.insert(0, WARMX_SCRIPTS)
