"""parse_stretching.py must read the 2 % rule on the built mesh, not only on the
generator's printed per-zone factors (issue #965).

A ratio of adjacent cells formed where two zones meet is printed in no `sf`
line: an expanding zone whose last cell falls short of the next zone's spacing
(grid_cartesian.f outline_s()) passes a parse of the screen output alone.  The
cases below build no mesh: they write the screen output of the issue's case
(every printed factor within the ceiling), a point listing z_points.out in the
format of grid_cartesian.f gcrt_points() and a grid.dat node ladder, with a
junction ratio above the ceiling and one below, and expect the checker's exit
status and the row it names.  The expected ratios are formed here from the
node coordinates, independently of the checker.
"""
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKER = os.path.normpath(os.path.join(HERE, "..", "scripts", "parse_stretching.py"))
POSTPROCESS = os.path.normpath(os.path.join(HERE, "..", "..", "postprocess", "scripts"))
if POSTPROCESS not in sys.path:
    sys.path.insert(0, POSTPROCESS)

import grid_io                                             # noqa: E402

# the screen output of the issue's case: every printed factor within 2 %
LOG = """   zone  1   n_points =    32   sf = 1.00000
   zone  2   n_points =    34   sf = 1.01996
   zone  3   n_points =   200   sf = 1.00000
Nx =     1     Ny =     1     Nz =   %d
"""


def z_ladder(jump, m=34):
    """A z node line (1-based node i at c[i-1]): 32 cells of 250 m, an expanding ramp
    of m cells from 250 m, then 200 cells of 500 m; the ramp's rate is solved so that
    its last cell is 500 / jump, the ratio at the junction node 33 + m (67 for the
    issue's ramp of 34 cells, which ends at 20 km)."""
    last = 500.0 / jump
    sf = (last / 250.0) ** (1.0 / (m - 1.0))
    c = [250.0 * k for k in range(33)]
    for k in range(m):
        c.append(c[-1] + 250.0 * sf ** k)
    for _ in range(200):
        c.append(c[-1] + 500.0)
    return c, sf


def listing(c):
    """The point listing of grid_cartesian.f gcrt_points(): i, c(i), spacing,
    str_fact (a contracting ratio written as -1/ratio), format (i5,3x,1p,2e12.4,0p,f10.5)."""
    n = len(c) - 1
    out = ["#   k         z        Delta_z     str_fact"]
    for i in range(1, n + 2):
        delt = ((c[1] - c[0]) ** 2 / (c[2] - c[1]) if i == 1
                else c[i - 1] - c[i - 2])
        ii = min(max(i, 2), n)
        r = (c[ii] - c[ii - 1]) / (c[ii - 1] - c[ii - 2])
        if r < 0.9999:
            r = -1.0 / r
        out.append("%5d   %12.4E%12.4E%10.5f" % (i, c[i - 1], delt, r))
    return "\n".join(out) + "\n"


def one_cell(a, lo, hi):
    return ("#   i         %s        Delta_%s     str_fact\n"
            "    1   %12.4E%12.4E%10.5f\n    2   %12.4E%12.4E%10.5f\n"
            % (a, a, lo, hi - lo, 1.0, hi, hi - lo, 1.0))


def stage(tmp_path, c, form):
    """The log of the case and the mesh in `form`: 'points' (three listings) or
    'grid' (a grid.dat of x, y, z node lines after its generation-1 header)."""
    (tmp_path / "mesh.log").write_text(LOG % (len(c) - 1))
    if form == "points":
        (tmp_path / "x_points.out").write_text(one_cell("x", -250.0, 250.0))
        (tmp_path / "y_points.out").write_text(one_cell("y", -250.0, 250.0))
        (tmp_path / "z_points.out").write_text(listing(c))
    else:
        grid_io.write_mesh(str(tmp_path / "grid.dat"), [-250.0, 250.0],
                           [-250.0, 250.0], list(c))
    return str(tmp_path / "mesh.log")


def run(*args):
    p = subprocess.run([sys.executable, CHECKER] + list(args),
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    return p.returncode, p.stdout


WORST = re.compile(r"largest adjacent-cell ratio of the built mesh: (\S+) "
                   r"\((\w) row (\d+) at (\S+) m\)")


def assert_worst(out, ratio, axis, row, coord):
    """The checker's largest-ratio line names the row exactly; its ratio (printed
    with five decimals) and coordinate (%.6g, read from a listing of five
    significant digits) are compared within the precision they are printed at."""
    m = WORST.search(out)
    assert m, out
    assert (m.group(2), int(m.group(3))) == (axis, row), out
    assert float(m.group(1)) == pytest.approx(ratio, abs=5.1e-6), out
    assert float(m.group(4)) == pytest.approx(coord, rel=5e-5), out


@pytest.mark.parametrize("form", ["points", "grid"])
def test_a_junction_above_the_ceiling_fails_and_is_named(tmp_path, form):
    c, sf = z_ladder(1.04177)
    assert sf < 1.02                         # the printed factors all pass
    expect = (c[67] - c[66]) / (c[66] - c[65])
    assert expect == pytest.approx(1.04177, abs=1e-9)
    rc, out = run(stage(tmp_path, c, form))
    assert rc == 1, out
    assert_worst(out, expect, "z", 67, c[66])
    assert "z row 67" in out.split("FAIL:")[-1]


@pytest.mark.parametrize("form", ["points", "grid"])
def test_a_junction_below_the_ceiling_passes(tmp_path, form):
    c, sf = z_ladder(1.015, m=40)
    assert sf < 1.02
    assert (c[73] - c[72]) / (c[72] - c[71]) == pytest.approx(1.015, abs=1e-12)
    rc, out = run(stage(tmp_path, c, form))
    assert rc == 0, out
    assert "largest adjacent-cell ratio of the built mesh: %.5f (z row" % sf in out
    assert "PASS: all stretch factors within the 2% ceiling." in out


def test_a_contracting_junction_is_read_by_its_inverse(tmp_path):
    c, _sf = z_ladder(1.04177)
    c = [c[-1] - v for v in reversed(c)]     # the same mesh top down: rows contract
    rc, out = run(stage(tmp_path, c, "points"))
    assert rc == 1, out
    n = len(c) - 1
    assert "1.04177 (z row %d at" % (n + 2 - 67) in out


def test_a_listing_of_another_build_is_refused(tmp_path):
    c, _sf = z_ladder(1.015, m=40)
    log = stage(tmp_path, c, "points")
    (tmp_path / "mesh.log").write_text(LOG % (len(c) - 2))
    rc, out = run(log)
    assert rc == 2 and "not of this build" in out, out


def test_without_a_built_mesh_the_verdict_says_what_it_did_not_read(tmp_path):
    (tmp_path / "mesh.log").write_text(LOG % 266)
    rc, out = run(str(tmp_path / "mesh.log"))
    assert rc == 0, out
    assert "the ratios where zones meet were not read" in out
    assert "(printed factors only)" in out


def test_mesh_only_reads_a_staged_grid_dat_with_a_header(tmp_path):
    c, _sf = z_ladder(1.04177)
    grid_io.write_mesh(str(tmp_path / "grid.dat"), [-250.0, 250.0], [-250.0, 250.0],
                       list(c))
    rc, out = run("--mesh-only", "--mesh-dir", str(tmp_path))
    assert rc == 1, out
    assert_worst(out, (c[67] - c[66]) / (c[66] - c[65]), "z", 67, c[66])
