"""The window bisection of a built grid.dat (skill/stages/grid/scripts/
bisect_window.py), the uniform-fine reference mesh of a refined forest.

A uniform Cartesian box bisected over a z window reproduces the analytic
nodes (x at half the spacing over the domain, z at half the spacing from the
window's lower node to the top, the cells below the graded band kept, y
unchanged), at one and at two levels, and its graded band below the window
spans from an old node to z_lo with every row ratio inside the 2 per cent
rule at both joins and inside (about 35 rows over 12 to 24.5 km on a 500-m
ladder at one level); a planted one-row step from dz to dz/2 at z_lo, the
retired form, is refused by the rule; a terrain mesh keeps every old node of
x, y and of the surface zb word for word and its z nodes below the band and
from z_lo up, its new surface nodes are the midpoints of their x neighbours
(the forest's odd-copy / even-midpoint corner refinement), and a periodic x
wrap of zb survives and passes check_grid_lattice.py; a source ladder whose
cell below z_lo already meets the rule against the refined spacing takes no
band; the header record keeps its length and every byte but the Nx and Nz
fields; the zone rows map to the new ladder and a zone row inside the band
is refused; an empty window, a ladder too short to hold the band, a mesh
without the header record, a mis-sized mesh and a count that overflows its
header field are refused with exit 2.  Every fixture is synthesized in
tmp_path through grid_io.write_mesh; no mesh program runs."""
import math
import os
import struct
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
POSTPROCESS = os.path.normpath(os.path.join(HERE, "..", "..", "postprocess",
                                            "scripts"))
for _p in (SCRIPTS, POSTPROCESS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bisect_window as BW                                 # noqa: E402
import grid_io                                             # noqa: E402


def gen1(nx, ny, nz, wide=False):
    """A generation-1 header record (grid_hdr.f formats 110 and 111)."""
    if wide:
        l1 = ("# i_dat_type=%3d n_fit=%2d rot=%10.4f Nx=%6d Ny=%6d Nz=%6d "
              % (1, 1, 0.0, nx, ny, nz))
        l2 = ("# lon_ref=%12.6f lat_ref=%12.6f x_ref=%12.3f y_ref=%12.3f"
              % (170.1, -43.5, -81000.0, 0.0))
    else:
        l1 = ("# i_dat_type= %1d     n_fit= %1d    rot=%8.4f"
              "   Nx=%5d   Ny=%5d   Nz=%5d " % (0, 1, 0.0, nx, ny, nz))
        l2 = ("# lon_ref=%9.4f    lat_ref=%9.4f    x_ref=%9.4f    "
              "y_ref=%9.4f" % (-70.74, -30.25, 0.0, 0.0))
    rec = (l1 + "\n" + l2).ljust(grid_io.HEADER_LEN - 1) + "\n"
    assert len(rec) == grid_io.HEADER_LEN
    return rec.encode("ascii")


def gen2(nx, ny, nz):
    l3 = ("# R_earth=%16.6f" % 6367449.0).ljust(grid_io.HEADER_EXT_LEN - 1)
    return gen1(nx, ny, nz, wide=True) + (l3 + "\n").encode("ascii")


def write(path, header, x, y, z, zb=None):
    """grid.dat through the one writer of a synthetic mesh: `header` (bytes),
    then x, y, z and zb (flat, x fastest)."""
    import numpy as np
    zb = (np.asarray(zb, dtype=np.float64).reshape((len(y), len(x)))
          if zb else None)
    grid_io.write_mesh(path, x, y, z, zb=zb, header=header)


def read(path, nx, ny, nz, igrid):
    has, hlen, _g, _t = grid_io.probe_header(path)
    n = (nx + 1) + (ny + 1) + (nz + 1) + \
        ((nx + 1) * (ny + 1) if igrid == 2 else 0)
    with open(path, "rb") as fh:
        fh.seek(hlen if has else 0)
        v = list(struct.unpack("<%dd" % n, fh.read(8 * n)))
    x = v[:nx + 1]
    y = v[nx + 1:nx + ny + 2]
    z = v[nx + ny + 2:nx + ny + nz + 3]
    zb = v[nx + ny + nz + 3:]
    return x, y, z, zb


def uniform(nz, dz):
    return [dz * k for k in range(nz + 1)]


def assert_rule(z2, lo, hi, smax=1.02):
    """Every row ratio of z2 from cell lo to cell hi inside the rule."""
    assert BW.row_ratio_departures(z2, smax, lo, hi) == []
    for k in range(lo, hi):
        r = (z2[k + 2] - z2[k + 1]) / (z2[k + 1] - z2[k])
        assert 1.0 / 1.02 <= r * (1 + 1e-12) and r <= 1.02 * (1 + 1e-12)


@pytest.mark.parametrize("levels", [1, 2])
def test_a_uniform_box_reproduces_the_analytic_nodes(tmp_path, levels):
    nx, ny, nz = 8, 2, 80
    dx, dz = 1000.0, 500.0
    x = [-4000.0 + dx * i for i in range(nx + 1)]
    y = [0.0, 500.0, 1000.0]
    z = uniform(nz, dz)
    k0 = 60                              # the node z_lo = 30 km
    src, dst = str(tmp_path / "g.dat"), str(tmp_path / "b.dat")
    write(src, gen1(nx, ny, nz), x, y, z)
    code = BW.main([src, dst, "--igrid", "1", "--zlo", "29900",
                    "--levels", str(levels), "--k-interface", "6,70"])
    assert code == 0
    f = 2 ** levels
    ka, cells = BW.graded_band(z, k0, levels)
    m = len(cells)
    nx2, nz2 = nx * f, ka + m + (nz - k0) * f
    x2, y2, z2, _ = read(dst, nx2, ny, nz2, 1)
    # analytic: x at dx/f over the domain; z kept below the band's old
    # node, at dz/f from 30 km to the top
    assert x2 == [-4000.0 + dx / f * i for i in range(nx2 + 1)]
    assert y2 == y
    assert z2[:ka + 1] == z[:ka + 1]
    assert z2[ka + m:] == [30000.0 + dz / f * i
                           for i in range((nz - k0) * f + 1)]
    # the band: dz from 500 m to dz/f within the rule, about
    # ln(f)/ln(1.02) rows, the shortest band that fits
    assert abs(m - math.log(f) / math.log(1.02)) <= 2
    assert all(z2[k + 1] > z2[k] for k in range(nz2))
    assert_rule(z2, ka - 1, ka + m + 1)
    assert BW.row_ratio_departures(z2, 1.02) == []
    if levels == 1:
        # 35 rows over the 25 source cells from 17.5 km to z_lo
        assert (k0 - ka, m) == (25, 35)
    has, hlen, gen, text = grid_io.probe_header(dst)
    assert (has, hlen, gen) == (True, grid_io.HEADER_LEN, 1)
    assert grid_io.dims_from_header(text) == (nx2, ny, nz2)
    # every byte of the record but the two count fields kept
    assert text == gen1(nx2, ny, nz2).decode()
    # the zone rows: 6 below the band kept, 70 inside the window mapped
    assert BW.map_rows(k0, levels, [6, 70], (ka, m)) == \
        [6, ka + m + 10 * f]
    with pytest.raises(ValueError):
        BW.map_rows(k0, levels, [ka + 1], (ka, m))


def test_a_one_row_step_at_z_lo_is_refused_by_the_rule(tmp_path):
    nz, dz = 80, 500.0
    z = uniform(nz, dz)
    k0 = 49
    ka, cells = BW.graded_band(z, k0, 1)
    graded = BW.zref(z, k0, 1, (ka, cells))
    assert BW.row_ratio_departures(graded, 1.02) == []
    # the retired form: the window bisected with no band below it
    step = BW.zref(z, k0, 1, (k0, []))
    bad = BW.row_ratio_departures(step, 1.02)
    assert [k for k, _r in bad] == [k0 - 1]
    assert abs(bad[0][1] - 0.5) < 1e-12
    # the read-back refuses a written mesh whose band rows are the step's
    src, dst = str(tmp_path / "s.dat"), str(tmp_path / "sb.dat")
    x = [0.0, 1.0, 2.0]
    y = [0.0, 1.0]
    write(src, gen1(2, 1, nz), x, y, z)
    assert BW.main([src, dst, "--igrid", "1", "--zlo", "24500"]) == 0
    nz2 = len(step) - 1
    write(dst, gen1(4, 1, nz2), BW.bisect_all(x), y, step)
    with pytest.raises(ValueError):
        BW.check_mesh(dst, 1, (x, y, z, []), (4, 1, nz2), k0, 1,
                      grid_io.HEADER_LEN, (k0, []))


def test_a_terrain_following_mesh_keeps_its_old_nodes(tmp_path, capsys):
    nx, ny, nz = 6, 3, 70
    # a stretched x and z, a terrain surface with a periodic x wrap
    x = [-3.0e3, -1.9e3, -0.95e3, 0.0, 1.05e3, 2.1e3, 3.3e3]
    y = [0.0, 700.0, 1400.0, 2100.0]
    z = [0.0]
    for k in range(nz):
        z.append(z[-1] + 400.0 * 1.004 ** k)
    zb = []
    for j in range(ny + 1):
        row = [350.0 + 120.0 * ((i * 7 + j * 3) % 5) + 0.1 * j
               for i in range(nx + 1)]
        row[-1] = row[0]
        zb.extend(row)
    src, dst = str(tmp_path / "t.dat"), str(tmp_path / "tb.dat")
    write(src, gen2(nx, ny, nz), x, y, z, zb)
    k0 = 60
    zlo = z[k0]
    code = BW.main([src, dst, "--igrid", "2", "--zlo", repr(zlo),
                    "--k-interface", "5,64"])
    out = capsys.readouterr().out
    assert code == 0, out
    ka, cells = BW.graded_band(z, k0, 1)
    m = len(cells)
    assert "k_interface 5 64 -> 5 %d" % (ka + m + 8) in out
    assert "graded band: source cells %d..%d" % (ka + 1, k0) in out
    nx2, nz2 = 2 * nx, ka + m + 2 * (nz - k0)
    x2, y2, z2, zb2 = read(dst, nx2, ny, nz2, 2)
    assert x2[0::2] == x and y2 == y
    assert z2[:ka + 1] == z[:ka + 1] and z2[ka + m::2] == z[k0:]
    for i in range(nx):
        assert x2[2 * i + 1] == 0.5 * (x[i] + x[i + 1])
    for k in range(k0, nz):
        assert z2[ka + m + 2 * (k - k0) + 1] == 0.5 * (z[k] + z[k + 1])
    assert_rule(z2, ka - 1, ka + m + 1)
    w = nx2 + 1
    for j in range(ny + 1):
        r2 = zb2[j * w:(j + 1) * w]
        r = zb[j * (nx + 1):(j + 1) * (nx + 1)]
        assert r2[0::2] == r
        for i in range(nx):
            assert r2[2 * i + 1] == 0.5 * (r[i] + r[i + 1])
        assert r2[0] == r2[-1]
    has, hlen, gen, text = grid_io.probe_header(dst)
    assert (has, hlen, gen) == (True, grid_io.HEADER_LEN_G2, 2)
    assert grid_io.dims_from_header(text) == (nx2, ny, nz2)
    assert text.encode("ascii") == gen2(nx2, ny, nz2)
    # the x wrap of zb passes the lattice check of the built mesh
    (tmp_path / "warmx.inp").write_text("Nx %d\niubc_x1 5\niubc_x2 5\n"
                                        % nx2)
    r = subprocess.run([sys.executable,
                        os.path.join(SCRIPTS, "check_grid_lattice.py"),
                        dst], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE)
    assert r.returncode == 0, r.stdout.decode() + r.stderr.decode()


@pytest.mark.parametrize("ny", [1, 3])
@pytest.mark.parametrize("igrid", [1, 2])
def test_the_written_bytes_are_the_record_then_the_lines_x_fastest(tmp_path,
                                                                  igrid, ny):
    """DST is the rewritten record, then x, y, z and (i_grid 2) zb(i, j) with i
    fastest, float64 in the machine's byte order, nothing after them: formed
    here from the tool's node statements and packed by struct.  The terrain
    is asymmetric in i and j, so a block written transposed fails."""
    nx, nz = 4, 80
    x = [0.0, 1.0, 2.5, 3.0, 4.0]
    y = [100.0 * j + 3.0 * j * j for j in range(ny + 1)]
    z = uniform(nz, 500.0)
    zb = ([[10.0 * i + 0.25 * j + (5.0 if (i, j) == (1, 0) else 0.0)
            for i in range(nx + 1)] for j in range(ny + 1)]
          if igrid == 2 else None)
    src, dst = str(tmp_path / "s.dat"), str(tmp_path / "d.dat")
    flat = [v for row in zb for v in row] if zb else None
    write(src, gen2(nx, ny, nz) if igrid == 2 else gen1(nx, ny, nz), x, y,
          z, flat)
    zlo = z[60]
    r = BW.bisect_mesh(src, dst, igrid, zlo)
    k0 = BW.window_start(z, zlo)
    x2 = BW.bisect_all(x)
    z2 = BW.zref(z, k0, 1, BW.graded_band(z, k0, 1))
    zb2 = BW.bisect_zb(flat, nx + 1, ny + 1) if igrid == 2 else []
    with open(src, "rb") as fh:
        rec = fh.read(grid_io.HEADER_LEN_G2 if igrid == 2
                      else grid_io.HEADER_LEN).decode("ascii")
    vals = x2 + y + z2 + zb2
    want = (grid_io.rewrite_header(rec, 2 * nx, len(z2) - 1).encode("ascii")
            + struct.pack("=%dd" % len(vals), *vals))
    with open(dst, "rb") as fh:
        assert fh.read() == want
    assert (r["nx"], r["ny"], r["nz"]) == (2 * nx, ny, len(z2) - 1)
    if igrid == 2:
        assert zb2[1 * 2] == zb[0][1] and zb2[0] == zb[0][0]
        swapped = [zb[j][i] for i in range(nx + 1) for j in range(ny + 1)]
        assert swapped != flat


def test_a_class_code_of_no_class_is_refused(tmp_path, capsys):
    """The reader's own class check (grid_io.read_mesh()) refuses a code that
    names no class; the CLI's choices refuse it before."""
    src, dst = str(tmp_path / "c.dat"), str(tmp_path / "cb.dat")
    write(src, gen1(4, 1, 4), [0.0, 1.0, 2.0, 3.0, 4.0], [0.0, 1.0],
          uniform(4, 1.0))
    with pytest.raises(ValueError, match="i_grid 3; a grid.dat is read at "
                                         "i_grid 1 or 2"):
        BW.bisect_mesh(src, dst, 3, 1.0)
    with pytest.raises(SystemExit):
        BW.main([src, dst, "--igrid", "3", "--zlo", "1.0"])
    capsys.readouterr()


def test_a_ladder_meeting_the_rule_takes_no_band(tmp_path):
    x = [0.0, 1.0, 2.0, 3.0, 4.0]
    y = [0.0, 1.0]
    # the cell below z_lo is already the refined spacing (0.5)
    z = [0.0, 0.5, 1.0, 2.0, 3.0]
    assert BW.graded_band(z, 2, 1) == (2, [])
    src, dst = str(tmp_path / "h.dat"), str(tmp_path / "hb.dat")
    write(src, gen1(4, 1, 4), x, y, z)
    assert BW.main([src, dst, "--igrid", "1", "--zlo", "1.0"]) == 0
    assert os.path.getsize(dst) == grid_io.HEADER_LEN + 8 * (9 + 2 + 7)
    x2, _y2, z2, _ = read(dst, 8, 1, 6, 1)
    assert z2 == [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0]
    # a mis-sized mesh (its header states Nz 5) is refused
    write(src, gen1(4, 1, 5), x, y, z)
    assert BW.main([src, dst, "--igrid", "1", "--zlo", "1.0"]) == 2


def test_refusals_exit_2(tmp_path, capsys):
    nx, ny, nz = 4, 1, 4
    x = [0.0, 1.0, 2.0, 3.0, 4.0]
    y = [0.0, 1.0]
    z = [0.0, 1.0, 2.0, 3.0, 4.0]
    src, dst = str(tmp_path / "r.dat"), str(tmp_path / "rb.dat")
    write(src, gen1(nx, ny, nz), x, y, z)
    # an empty window: no cell has its lower node at or above 4.0
    assert BW.main([src, dst, "--igrid", "1", "--zlo", "4.0"]) == 2
    assert "BISECT_RESULT: FAIL" in capsys.readouterr().out
    # a ladder too short to hold a band within the rule below z_lo: the
    # one-row halving is not written
    assert BW.main([src, dst, "--igrid", "1", "--zlo", "2.0"]) == 2
    assert "stretching rule" in capsys.readouterr().out
    assert not os.path.exists(dst)
    # a mesh without the header record, as the solver refuses it
    nohdr = str(tmp_path / "n.dat")
    write(nohdr, b"", x, y, z)
    assert BW.main([nohdr, dst, "--igrid", "1", "--zlo", "1.0"]) == 2
    assert "no header record" in capsys.readouterr().out
    # the source as its own destination
    assert BW.main([src, src, "--igrid", "1", "--zlo", "1.0"]) == 2
    # a count that overflows the legacy i5 field
    with pytest.raises(ValueError):
        grid_io.rewrite_header(gen1(nx, ny, nz).decode(), 123456, 4)
    capsys.readouterr()
    # a zone row inside the band, and rows outside 1..Nz-1
    zz = uniform(80, 500.0)
    src2, dst2 = str(tmp_path / "k.dat"), str(tmp_path / "kb.dat")
    write(src2, gen1(nx, ny, 80), x, y, zz)
    assert BW.main([src2, dst2, "--igrid", "1", "--zlo", "24500",
                    "--k-interface", "40"]) == 2
    assert "inside the graded band" in capsys.readouterr().out
    assert BW.main([src2, dst2, "--igrid", "1", "--zlo", "24500",
                    "--k-interface", "80"]) == 2
