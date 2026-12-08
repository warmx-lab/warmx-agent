"""grid_generation reads NASADEM, SRTM and GLOBE tiles as their products lay them out,
fills their voids, treats an absent tile as ocean under -o and samples every node of
the box, those on a tile's edge, on the last sample of the data box or a rounding past
it included, across 180 E and across 50 N.

Recurring task served: any edit of grid_topography.f interp_SRTM_data(),
get_SRTM_data(), get_globe_data(), interp_gen(), gtop_preview_load(),
gtop_end_cell(), gtop_srtm_product(), gtop_srtm_grid(), gtop_tile_name(),
gtop_read_tile(), gtop_fill_voids() or gtop_edge_blend().  The site holds no tile of the
SRTM and NASADEM products, so the tiles are written here (gridgen_case.write_tile) from
an analytic relief, at the sizes the readers admit: one NASADEM tile (3601 x 3601
samples, 26 MB), the same tile with planted voids, one SRTM 3 arc-second tile (1201 x
1201), one SRTM 1 arc-second tile beyond 50 N (1801 longitude samples), one SRTM 1
arc-second tile below 50 N holding a plane, four SRTM 3 arc-second tiles around a
common corner, two SRTM 3 arc-second tiles on either side of 180 E under their product
names (e179, w180), the SRTM 1 arc-second pair n49e006 and n50e006 holding a plane, one
SRTM 3 arc-second tile west of 0 E holding a plane, and the GLOBE tiles g10g, k10g, h10g
and e10g as sparse files holding only the rows a box reads.  The program compiled from
the live source (gridgen_case.program) drapes each box, and the expectation is formed
here from the documented rules, never from the program's arithmetic:

  * zb at every node equals the bilinear interpolant of the tile's samples at the
    node's georeference to rounding, and departs from the relief by no more than the
    interpolation bound (h^2/8 times the largest second derivative, per direction)
    plus the half metre of the integer samples;
  * a plane in the sample indices is reproduced exactly by every interpolation rule
    (bilinear, the quadratic and cubic fits of -f), so on the plane tile zb equals the
    plane at the node whichever cell the node falls in: a node in the last cell of a
    tile, on its north or east edge, or on the last sample of the data box;
  * a sample shared by two tiles (their seam) has one value; a tile absent under -o
    supplies elevation 0 only where no tile present holds a sample, so a node on the
    edge of a present tile takes that tile's edge samples;
  * the data-set array of the previews (-v, n_geo_max large enough for every sample,
    -g reading the tiles of the degree range the box does not touch) equals the tile
    samples, edge rows and columns included;
  * a void sample (below -30000) is filled before the drape: a run bounded in its row
    by the linear values over its n+1 intervals rounded to the metre, a run open at a
    row's end by the bounding value, a row void throughout from the rows around it;
  * under -o a tile absent from data_path drapes elevation 0, blended toward z_edge by
    the taper as every other node: z_edge (1 - mx my), and 0 below 1 cm; a node a
    rounding past a present tile's last sample (a few 1e-17 degrees east of 0 E) lies
    on that sample and takes the tile's edge value;
  * a tile is named by its longitude in -180 .. 179 (180 E is w180, 181 W is e179), so
    a box across 180 E stated on either side of it reads the two tiles there, and a box
    stated east of 200 E reads its own tiles alone;
  * a box straddling 50 N is sampled at the 2 arc-second longitude spacing of the tiles
    beyond it, and reproduces a plane;
  * the GLOBE samples lie at the cell centres, half a sample inside the tile edges: a
    box edge within half a sample of a tile edge (0 N) reads the next tile; a box
    reaching beyond -180 .. 270 E (the tiles west of 90 W read again past 180 E) or
    -90 .. 90 N is refused naming the remedy, and the remedy's box across 180 E is
    bilinear in the unwrapped samples.

The module writes about 150 MB of tiles in pytest's tmp_path and runs in about 10 s on
one core.  Without a Fortran compiler it skips, naming the reason, except under
checks.sh on a site whose file names WARMX_MODULES, where it fails
(gridgen_case.program()).
"""
import math
import os
import re
import shutil

import numpy as np
import pytest

import gridgen_case as gc

S = 3600.0
A1, P1 = 900.0, 0.1                  # the smooth relief: amplitude [m], period [deg]
A2, P2X, P2Y = 20.0, 7.3 / S, 5.1 / S   # the structure at a few samples


def relief(lon, lat):
    return (2000.0 + A1 * np.sin(2 * np.pi * lon / P1) * np.cos(2 * np.pi * lat / P1)
            + A2 * np.sin(2 * np.pi * lon / P2X + 0.4)
            * np.cos(2 * np.pi * lat / P2Y - 0.2)
            + 500.0 * (lat - 46.0) + 250.0 * (lon - 7.0))


def bound(kind, lat0):
    sx, sy, _, _, _ = gc.product(kind, lat0)
    hx, hy = sx / S, sy / S
    fxx = A1 * (2 * np.pi / P1) ** 2 + A2 * (2 * np.pi / P2X) ** 2
    fyy = A1 * (2 * np.pi / P1) ** 2 + A2 * (2 * np.pi / P2Y) ** 2
    return (hx * hx * fxx + hy * hy * fyy) / 8.0 + 0.5


def plant_voids(a, r0, r1, c0, c1):
    """Voids inside rows r0..r1, columns c0..c1 of a (file order), in place: isolated
    samples, runs bounded in their row, runs open at the row's west and east ends,
    one row and a band of four rows void throughout."""
    rr, cc = np.meshgrid(np.arange(r0, r1 + 1), np.arange(c0, c1 + 1), indexing="ij")
    m = (rr * 13 + cc * 7) % 31 == 0
    a[rr[m], cc[m]] = gc.VOID
    for r in range(r0, r1 + 1, 40):
        a[r, c0 + 5:c1 - 5] = gc.VOID
    w = (c1 - c0) // 3
    for r in range(r0 + 1, r1 + 1, 40):
        a[r, :c0 + w] = gc.VOID
    for r in range(r0 + 2, r1 + 1, 40):
        a[r, c1 - w:] = gc.VOID
    a[r0 + 50, :] = gc.VOID
    mid = (r0 + r1) // 2
    a[mid:mid + 4, :] = gc.VOID


@pytest.fixture(scope="module")
def prog(tmp_path_factory):
    return gc.program(tmp_path_factory)


@pytest.fixture(scope="module")
def tiles(tmp_path_factory):
    """{name: (directory, kind, {(lat0, lon0): samples as the drape reads them})}."""
    out = {}
    for name, kind, lat0, lon0 in (("nasadem", "nasadem", 45, 6),
                                   ("srtm3", "srtm3", 45, 6),
                                   ("srtm1_n50", "srtm1", 50, 6)):
        d = tmp_path_factory.mktemp(name)
        a = gc.tile_array(kind, lat0, lon0, relief)
        gc.write_tile(d, kind, lat0, lon0, a)
        out[name] = (str(d), kind, {(lat0, lon0): a})
    a = out["nasadem"][2][(45, 6)].copy()
    # rows and columns of the box window 45.4 .. 45.6 N, 6.3 .. 6.7 E
    plant_voids(a, 3600 - int(45.6 * S - 45 * S), 3600 - int(45.4 * S - 45 * S),
                int(0.3 * S), int(0.7 * S))
    d = tmp_path_factory.mktemp("nasadem_void")
    gc.write_tile(d, "nasadem", 45, 6, a)
    out["void"] = (str(d), "nasadem", {(45, 6): gc.fill(a)}, a)
    return out


def deck(dtype, lon_ref, lat_ref, extra=None, n_arc=None):
    keys = {"Nx": 40, "Ny": 20, "Nz": 8, "x0": -16000.0, "x1": 16000.0,
            "y0": -8000.0, "y1": 8000.0, "z0": 0.0, "z1": 8000.0, "i_grid": 2,
            "lon_ref": lon_ref, "lat_ref": lat_ref, "x_ref": 2000.0, "y_ref": -1000.0,
            "rot_coords": 20.0, "i_dat_type": dtype}
    if n_arc:
        keys["n_arc"] = n_arc
    keys.update(extra or {})
    return keys


def drape(prog, d, keys, data, args=()):
    r = gc.run(prog, d, gc.deck(keys, data_path=data), args=args)
    assert r.rc == 0, r.out[-3000:]
    return gc.mesh(r, i_grid=2)


def node_geo(keys, m, i, j):
    return gc.geo(m.x[i], m.y[j], keys["lon_ref"], keys["lat_ref"], keys["x_ref"],
                  keys["y_ref"], keys["rot_coords"])


def compare(keys, m, t, mx=None, my=None, z_edge=0.0):
    """(largest departure from the tiles' bilinear interpolant after the blend and the
    1 cm snap, largest departure from the relief, nodes over absent tiles)."""
    exact = err = 0.0
    n_absent = 0
    for j in range(m.ny + 1):
        for i in range(m.nx + 1):
            lon, lat = node_geo(keys, m, i, j)
            z, absent = t.bilinear(lon, lat)
            n_absent += absent
            if mx is not None:
                z = gc.blend(z, mx[i], my[j], z_edge)
            if abs(z) < 1e-2:
                z = 0.0
            exact = max(exact, abs(m.zb[j, i] - z))
            if not absent and mx is None:
                err = max(err, abs(m.zb[j, i] - float(relief(lon, lat))))
    return exact, err, n_absent


@pytest.mark.parametrize("name,dtype,lon_ref,lat_ref,n_arc", [
    ("nasadem", 1, 6.5, 45.5, None),
    ("srtm3", -1, 6.5, 45.5, 3),
    ("srtm1_n50", -1, 6.5, 50.5, None)])
def test_tile_drape_is_bilinear_in_the_samples(prog, tmp_path, tiles, name, dtype,
                                               lon_ref, lat_ref, n_arc):
    d, kind, arrays = tiles[name][:3]
    keys = deck(dtype, lon_ref, lat_ref, n_arc=n_arc)
    m = drape(prog, tmp_path / "r", keys, d)
    exact, err, n_absent = compare(keys, m, gc.Tiles(kind, arrays))
    assert n_absent == 0
    assert exact <= 1e-6, exact
    assert err <= bound(kind, int(math.floor(lat_ref))), (err, bound(kind, lat_ref))


def test_voids_are_filled_by_the_documented_rule(prog, tmp_path, tiles):
    d, kind, filled, raw = tiles["void"]
    keys = deck(1, 6.5, 45.5)
    m = drape(prog, tmp_path / "r", keys, d)
    exact, _, _ = compare(keys, m, gc.Tiles(kind, filled))
    assert exact <= 1e-6, exact
    # the voids reach the drape: the unfilled relief is departed from somewhere
    clean = gc.Tiles(kind, tiles["nasadem"][2])
    worst = max(abs(m.zb[j, i] - clean.bilinear(*node_geo(keys, m, i, j))[0])
                for j in range(m.ny + 1) for i in range(m.nx + 1))
    assert worst > 1.0, worst


def test_fill_rule_reference_on_a_short_row():
    """The reference rule itself on a hand-checked row: a run of 2 between 10 and 21
    takes 10 + 11 k/3 rounded (14, 17); a run at the west end takes its east value; a
    run at the east end its west value."""
    v = gc.VOID
    a = np.array([[v, 5, 10, v, v, 21, 7, v]], dtype=np.int16)
    a = np.vstack([a, np.full((1, 8), v, np.int16), a + 0])
    a[2, 0] = 3
    f = gc.fill(a)
    assert f[0].tolist() == [5, 5, 10, 14, 17, 21, 7, 7]
    assert f[2].tolist() == [3, 5, 10, 14, 17, 21, 7, 7]
    assert f[1].tolist() == [4, 5, 10, 14, 17, 21, 7, 7]   # nint(3 + 2/2), the others
    with pytest.raises(ValueError):
        gc.fill(np.full((2, 3), v, np.int16))


def test_absent_tile_under_o_is_ocean_blended_by_the_taper(prog, tmp_path, tiles):
    """The box straddles 7 E; n45e007.hgt is not in data_path.  With -o its nodes drape
    0 and take z_edge (1 - mx my) from the taper; the others the blend of the
    bilinear drape."""
    d, kind, arrays = tiles["nasadem"][:3]
    taper = {"width_x": 4000.0, "width_y": 3000.0, "z_edge": 300.0}
    keys = deck(1, 6.9, 45.5, extra=taper)
    keys["rot_coords"] = 0.0
    m = drape(prog, tmp_path / "r", keys, d, args=("-o",))
    mx, my = gc.masks(m.x, m.y, 4000.0, 3000.0)
    exact, _, n_absent = compare(keys, m, gc.Tiles(kind, arrays), mx, my, 300.0)
    assert n_absent > 50
    assert exact <= 1e-6, exact


# ------------------------------------------------------------------ the edges of the data
# The tiles of the edge tests have their SW corner at LAT_E N, LON_E E and their
# neighbours.  On the plane tile z = Z0 + GX I + GY J at the sample (I, J) counted from
# that corner, an integer at every sample of the 1 arc-second product.
LAT_E, LON_E = 35, 10
Z0, GX, GY = 1000.0, 2.0, 3.0


def plane(lon, lat):
    return Z0 + GX * (lon - LON_E) * S + GY * (lat - LAT_E) * S


def corner_relief(lon, lat):
    return (1500.0 + 600.0 * np.sin(2 * np.pi * lon / 0.37) * np.cos(2 * np.pi * lat / 0.29)
            + 300.0 * (lat - 36.0) + 200.0 * (lon - 11.0))


class Lattice:
    """The samples of tiles {(lat0, lon0): file-order array} of one product below 50
    degrees, by their index (I, J) counted from (LON_E, LAT_E): a sample on a seam is
    held by every tile it bounds and has one value; a sample no tile present holds
    (an absent tile under -o) is 0."""

    def __init__(self, kind, tiles):
        self.tiles = tiles
        self.sx, self.sy = gc.product(kind, LAT_E)[:2]
        self.nx, self.ny = 3600 // self.sx, 3600 // self.sy       # cells a side

    def value(self, I, J):
        vals = set()
        for ti in {I // self.nx, (I - 1) // self.nx}:
            for tj in {J // self.ny, (J - 1) // self.ny}:
                a = self.tiles.get((LAT_E + tj, LON_E + ti))
                i, j = I - ti * self.nx, J - tj * self.ny
                if a is not None and 0 <= i <= self.nx and 0 <= j <= self.ny:
                    vals.add(int(a[self.ny - j, i]))
        assert len(vals) <= 1, (I, J, vals)
        return float(vals.pop()) if vals else 0.0

    def bilinear(self, lon, lat):
        fx = (lon - LON_E) * S / self.sx
        fy = (lat - LAT_E) * S / self.sy
        ix, iy = int(math.floor(fx)), int(math.floor(fy))
        xi, eta = fx - ix, fy - iy
        z = 0.0
        for di, wx in ((0, 1.0 - xi), (1, xi)):
            for dj, wy in ((0, 1.0 - eta), (1, eta)):
                if wx * wy != 0.0:
                    z += wx * wy * self.value(ix + di, iy + dj)
        return z


@pytest.fixture(scope="module")
def edge_tiles(tmp_path_factory):
    """{name: (directory, kind, {(lat0, lon0): samples})}: 'plane', the SRTM 1
    arc-second tile n35e010 alone (its east and north neighbours absent); 'corner', a
    relief on the four SRTM 3 arc-second tiles around 36 N 11 E; 'corner_gap', the
    same without n35e010."""
    out = {}
    d = tmp_path_factory.mktemp("plane")
    a = gc.tile_array("srtm1", LAT_E, LON_E, plane)
    gc.write_tile(d, "srtm1", LAT_E, LON_E, a)
    out["plane"] = (str(d), "srtm1", {(LAT_E, LON_E): a})
    d = tmp_path_factory.mktemp("corner")
    d_gap = tmp_path_factory.mktemp("corner_gap")
    arrays = {}
    for lat0 in (LAT_E, LAT_E + 1):
        for lon0 in (LON_E, LON_E + 1):
            arrays[(lat0, lon0)] = gc.tile_array("srtm3", lat0, lon0, corner_relief)
            p = gc.write_tile(d, "srtm3", lat0, lon0, arrays[(lat0, lon0)])
            if (lat0, lon0) != (LAT_E, LON_E):
                shutil.copy(p, str(d_gap))
    out["corner"] = (str(d), "srtm3", arrays)
    out["corner_gap"] = (str(d_gap), "srtm3",
                         {k: v for k, v in arrays.items() if k != (LAT_E, LON_E)})
    return out


def edge_deck(lon_ref, lat_ref, x=(-8000.0, 0.0), y=(-6000.0, 0.0), nx=16, ny=12,
              rot=0.0, extra=None):
    """An SRTM box with its reference point at x = y = 0: with the default extents its
    NE corner node lies at (lon_ref, lat_ref) exactly."""
    keys = {"Nx": nx, "Ny": ny, "Nz": 4, "x0": x[0], "x1": x[1], "y0": y[0],
            "y1": y[1], "z0": 0.0, "z1": 8000.0, "i_grid": 2, "lon_ref": lon_ref,
            "lat_ref": lat_ref, "x_ref": 0.0, "y_ref": 0.0, "rot_coords": rot,
            "i_dat_type": -1}
    keys.update(extra or {})
    return keys


def departure(keys, m, lattice):
    return max(abs(m.zb[j, i] - lattice.bilinear(*node_geo(keys, m, i, j)))
               for j in range(m.ny + 1) for i in range(m.nx + 1))


def preview(run_dir):
    """(lon, lat, z[j, i]) of the data-set array in geo_lat_lon.vtk."""
    raw = open(os.path.join(run_dir, "geo_lat_lon.vtk"), "rb").read()
    nx, ny = (int(v) for v in re.search(rb"DIMENSIONS\s*(\d+)\s+(\d+)", raw).groups())

    def floats(tag, n):
        k = raw.index(b"float\n", raw.index(tag)) + 6
        return np.frombuffer(raw[k:k + 4 * n], dtype=">f4").astype(float)
    k = raw.index(b"LOOKUP_TABLE default\n") + len(b"LOOKUP_TABLE default\n")
    z = np.frombuffer(raw[k:k + 4 * nx * ny], dtype=">f4").reshape((ny, nx))
    return floats(b"X_COORDINATES", nx), floats(b"Y_COORDINATES", ny), z.astype(float)


def preview_mismatch(lattice, lon, lat, z):
    """Samples of the data-set array that differ from the lattice; (I, J) of the
    last column and row."""
    I = [int(round((v - LON_E) * S / lattice.sx)) for v in lon]
    J = [int(round((v - LAT_E) * S / lattice.sy)) for v in lat]
    bad = sum(z[jj, ii] != lattice.value(I[ii], J[jj])
              for jj in range(len(J)) for ii in range(len(I)))
    return bad, I[-1], J[-1]


@pytest.mark.parametrize("n_fit", [2, 3])
def test_fit_reads_the_north_row_and_east_column_of_a_tile(prog, tmp_path, edge_tiles,
                                                           n_fit):
    """-f: the NE corner node (10.9999 E, 35.9999 N) lies in the last sample cell of
    tile n35e010 in both directions and no neighbour exists, so the data-set array
    needs the tile's north row and east column: zb is the plane at every node."""
    d, kind, arrays = edge_tiles["plane"]
    keys = edge_deck(10.9999, 35.9999, extra={"n_fit": n_fit})
    m = drape(prog, tmp_path / "r", keys, d, args=("-f",))
    lon, lat = node_geo(keys, m, m.nx, m.ny)
    assert (lon, lat) == (10.9999, 35.9999)
    assert math.floor((lon - LON_E) * S) == 3599 and math.floor((lat - LAT_E) * S) == 3599
    worst = departure(keys, m, Lattice(kind, arrays))
    assert worst <= 1e-6, worst


@pytest.mark.parametrize("fit", [1, 2], ids=["n_fit1", "n_fit2_f"])
@pytest.mark.parametrize("edge", ["east", "north"])
def test_node_on_a_tile_edge_with_its_neighbour_absent_takes_the_edge_samples(
        prog, tmp_path, edge_tiles, edge, fit):
    """-o: the box's east edge on 11 E (north edge on 36 N) is the edge of tile n35e010,
    whose neighbour there is absent.  The edge nodes take the tile's edge samples (the
    plane), not the elevation 0 of the absent tile; under -f the edge node lies on the
    last sample of the data-set array or on its seam with the absent tile."""
    d, kind, arrays = edge_tiles["plane"]
    if edge == "east":
        keys = edge_deck(11.0, 35.5, y=(-6000.0, 6000.0), extra={"n_fit": fit})
    else:
        keys = edge_deck(10.5, 36.0, x=(-8000.0, 8000.0), extra={"n_fit": fit})
    args = ("-o",) if fit == 1 else ("-o", "-f")
    m = drape(prog, tmp_path / "r", keys, d, args=args)
    edge_z = m.zb[:, -1] if edge == "east" else m.zb[-1, :]
    assert edge_z.min() > Z0, edge_z
    worst = departure(keys, m, Lattice(kind, arrays))
    assert worst <= 1e-6, worst


def test_preview_holds_the_north_row_and_east_column_of_a_tile(prog, tmp_path,
                                                               edge_tiles):
    """-v: the data box of the box whose NE corner is at 10.9999 E, 35.9999 N ends on
    the north row and east column of tile n35e010; the preview holds them."""
    d, kind, arrays = edge_tiles["plane"]
    keys = edge_deck(10.9999, 35.9999, extra={"n_geo_max": 100000})
    r = gc.run(prog, tmp_path / "r", gc.deck(keys, data_path=d), args=("-v",))
    assert r.rc == 0, r.out[-3000:]
    bad, i_last, j_last = preview_mismatch(Lattice(kind, arrays), *preview(r.dir))
    assert (i_last, j_last) == (3600, 3600)
    assert bad == 0, bad


@pytest.mark.parametrize("rot", [0.0, 20.0])
def test_box_straddling_four_tiles_is_bilinear_across_the_seams(prog, tmp_path,
                                                                edge_tiles, rot):
    """The box centred on the common corner of four SRTM 3 arc-second tiles; at rot 0
    a node column lies on the 11 E seam and a node row on the 36 N seam."""
    d, kind, arrays = edge_tiles["corner"]
    keys = edge_deck(11.0, 36.0, x=(-16000.0, 16000.0), y=(-12000.0, 12000.0), nx=20,
                     rot=rot, extra={"n_arc": 3})
    m = drape(prog, tmp_path / "r", keys, d)
    if rot == 0.0:
        assert node_geo(keys, m, m.nx // 2, m.ny // 2) == (11.0, 36.0)
    worst = departure(keys, m, Lattice(kind, arrays))
    assert worst <= 1e-6, worst
    err = max(abs(m.zb[j, i] - float(corner_relief(*node_geo(keys, m, i, j))))
              for j in range(m.ny + 1) for i in range(m.nx + 1))
    h = 3.0 / S                          # the sample spacing [deg], both directions
    assert err <= h * h * 600.0 * ((2 * np.pi / 0.37) ** 2
                                   + (2 * np.pi / 0.29) ** 2) / 8.0 + 0.5, err


@pytest.mark.parametrize("gap", [False, True], ids=["all_present", "absent_under_o"])
def test_g_reads_the_tile_the_box_does_not_touch_into_the_preview(prog, tmp_path,
                                                                  edge_tiles, gap):
    """-g -v: a rotated strip across the corner of the four tiles crosses three of
    them; -g reads the fourth (n35e010) into the preview, which then equals the tile
    samples everywhere (without -g it holds 0 there).  With n35e010 absent under -o its
    samples are 0 and the seams it shares with the tiles present keep their samples."""
    name = "corner_gap" if gap else "corner"
    d, kind, arrays = edge_tiles[name]
    keys = edge_deck(11.03, 36.03, x=(-30000.0, 30000.0), y=(-2000.0, 2000.0), nx=30,
                     ny=4, rot=40.0, extra={"n_arc": 3, "n_geo_max": 100000})
    o = ("-o",) if gap else ()
    lattice = Lattice(kind, arrays)
    r = gc.run(prog, tmp_path / "g", gc.deck(keys, data_path=d), args=("-g", "-v") + o)
    assert r.rc == 0, r.out[-3000:]
    lon, lat, z = preview(r.dir)
    assert lon[0] < LON_E + 1 and lat[0] < LAT_E + 1          # the preview reaches it
    bad, _, _ = preview_mismatch(lattice, lon, lat, z)
    assert bad == 0, bad
    assert departure(keys, gc.mesh(r, i_grid=2), lattice) <= 1e-6
    if not gap:
        r0 = gc.run(prog, tmp_path / "v", gc.deck(keys, data_path=d), args=("-v",))
        assert r0.rc == 0, r0.out[-3000:]
        assert preview_mismatch(lattice, *preview(r0.dir))[0] > 0


# ------------------------------------------------------------------ GLOBE
# The GLOBE tiles span 90 degrees in longitude and 50 (40 beyond 50 degrees) in latitude
# in 30 arc-second cells, the samples at the cell centres, one record a row from the
# north, native integer(2).  A sample is counted here from 0 E, 0 N: (I, J) lies at
# ((I + 1/2)/120 E, (J + 1/2)/120 N), longitudes unwrapped past 180 E.  The sparse files
# hold the rows GLOBE_ROWS of g10g (0..90 E, 0..50 N) and k10g (0..90 E, 50 S..0) and
# of h10g (90..180 E, 0..50 N) and e10g (180 W..90 W, 0..50 N, read past 180 E as
# 180..270 E); every other row reads 0.
GLOBE_NX, GLOBE_NY = 10800, 6000
GLOBE_TILES = {"g10g": (0, 0), "k10g": (0, -50), "h10g": (90, 0), "e10g": (180, 0)}
GLOBE_ROWS = set(range(-20, 13)) | set(range(1990, 2111))


def globe_value(I, J):
    return 200 + 11 * ((7 * I + 13 * J) % 23) + (I % 5) * (J % 7)


@pytest.fixture(scope="module")
def globe(tmp_path_factory):
    d = tmp_path_factory.mktemp("globe")
    for name, (lon0, lat0) in GLOBE_TILES.items():
        I = np.arange(GLOBE_NX) + 120 * lon0
        with open(os.path.join(str(d), name), "wb") as f:
            f.truncate(2 * GLOBE_NX * GLOBE_NY)
            for J in sorted(GLOBE_ROWS):
                j = J - 120 * lat0                  # the row from the tile's south edge
                if 0 <= j < GLOBE_NY:
                    f.seek(2 * GLOBE_NX * (GLOBE_NY - 1 - j))
                    f.write(globe_value(I, J).astype("<i2").tobytes())
    return str(d)


def globe_bilinear(lon, lat):
    fx, fy = lon * 120.0 - 0.5, lat * 120.0 - 0.5
    ix, iy = int(math.floor(fx)), int(math.floor(fy))
    xi, eta = fx - ix, fy - iy
    assert iy in GLOBE_ROWS and iy + 1 in GLOBE_ROWS, (lon, lat)
    z = 0.0
    for di, wx in ((0, 1.0 - xi), (1, xi)):
        for dj, wy in ((0, 1.0 - eta), (1, eta)):
            z += wx * wy * float(globe_value(ix + di, iy + dj))
    return z


def globe_departure(keys, m):
    return max(abs(m.zb[j, i] - globe_bilinear(*node_geo(keys, m, i, j)))
               for j in range(m.ny + 1) for i in range(m.nx + 1))


def data_box(r):
    """(lat_min_dat, lat_max_dat) of the GLOBE reader's report."""
    t = re.search(r"lat_min_dat, lat_max_dat after  readjustment =\s*(\S+)\s+(\S+)", r.out)
    assert t, r.out[-2000:]
    return float(t.group(1)), float(t.group(2))


@pytest.mark.parametrize("j_edge", [2005, 2006, 2050, 2051, 2101])
def test_globe_node_on_the_last_sample_row(prog, tmp_path, globe, j_edge):
    """The north node row on the GLOBE sample row j_edge (lat_ref (j_edge + 1/2)/120,
    y_ref = y1): the data box ends on that row or the next as the rounding of its snap
    falls (on that row for j_edge 2005, 2050 and 2101), and zb is the bilinear
    interpolant of the samples at every node."""
    keys = edge_deck(10.3, (j_edge + 0.5) / 120.0, x=(-8000.0, 8000.0),
                     extra={"i_dat_type": 0})
    r = gc.run(prog, tmp_path / "r", gc.deck(keys, data_path=globe))
    m = gc.mesh(r, i_grid=2)
    past = data_box(r)[1] * 120.0 - 0.5 - j_edge      # rows past j_edge
    if j_edge in (2005, 2050, 2101):
        assert abs(past) <= 1e-9, past
    else:
        assert min(abs(past), abs(past - 1.0)) <= 1e-9, past
    assert globe_departure(keys, m) <= 1e-6


@pytest.mark.parametrize("edge", ["north_on_0N", "south_past_0N"])
def test_globe_edge_within_half_a_sample_of_a_tile_edge(prog, tmp_path, globe, edge):
    """The last sample of k10g lies half a sample south of 0 N, the first of g10g half
    a sample north of it.  A box whose north edge is on 0 N, or whose south edge lies
    at 0.002 N (inside the half sample), needs the samples of both tiles: zb is the
    bilinear interpolant across the equator at every node."""
    if edge == "north_on_0N":
        keys = edge_deck(10.3, 0.0, x=(-8000.0, 8000.0), extra={"i_dat_type": 0})
    else:
        keys = edge_deck(10.3, 0.002, x=(-8000.0, 8000.0), y=(0.0, 6000.0),
                         extra={"i_dat_type": 0})
    m = drape(prog, tmp_path / "r", keys, globe)
    lat_edge = node_geo(keys, m, 0, m.ny if edge == "north_on_0N" else 0)[1]
    assert abs(lat_edge) < 0.5 / 120.0, lat_edge
    assert globe_departure(keys, m) <= 1e-6


@pytest.mark.parametrize("lon_ref,lat_ref,words", [
    (-179.95, 0.0, "longitudes -180.0"),
    (269.95, 0.0, "state lon_ref - 360"),
    (89.97, 89.97, "spans latitudes")],
    ids=["west_of_180W", "east_of_270E", "north_of_90N"])
def test_globe_footprint_beyond_the_tiles_is_refused(prog, tmp_path, globe, lon_ref,
                                                     lat_ref, words):
    """The GLOBE samples lie half a sample inside -180 .. 270 E (the tiles west of 90 W
    read again past 180 E) and -90 .. 90 N: a box reaching beyond them is refused with
    the remedy, before any tile is read."""
    keys = edge_deck(lon_ref, lat_ref, x=(-16000.0, 16000.0), y=(-8000.0, 8000.0),
                     extra={"i_dat_type": 0})
    r = gc.run(prog, tmp_path / "r", gc.deck(keys, data_path=globe))
    assert r.rc == 1, r.out[-2000:]
    assert "ERROR: grid.inp: the box spans " in r.out and words in r.out, r.out[-2000:]
    if lon_ref < 0:
        assert "state lon_ref + 360 in grid.inp and warmx.inp" in r.out


def test_globe_box_across_180E_reads_the_tiles_past_it(prog, tmp_path, globe):
    """The remedy of the refusal west of 180 W: the box stated at lon_ref 180.05 spans
    179.9 .. 180.2 E and reads h10g and, past 180 E, e10g: zb is the bilinear
    interpolant of the unwrapped samples at every node."""
    keys = edge_deck(180.05, 17.0, x=(-16000.0, 16000.0), y=(-8000.0, 8000.0),
                     extra={"i_dat_type": 0})
    m = drape(prog, tmp_path / "r", keys, globe)
    lon = [node_geo(keys, m, i, 0)[0] for i in (0, m.nx)]
    assert lon[0] < 180.0 < lon[1]
    assert globe_departure(keys, m) <= 1e-6


# ------------------------------------------------------------------ across 180 E
# Tiles are named in -180 .. 179 (180 E is w180, 181 W is e179); the readers count the
# longitudes on from the box.  Two SRTM 3 arc-second tiles at 17 S on either side of
# 180 E, written under their product names, serve a box across 180 E stated east of it
# (lon_ref 179.95) and one stated west of it (lon_ref -179.95).
def antimeridian_relief(lon, lat):
    return (1500.0 + 400.0 * np.sin(2 * np.pi * lon / 0.37) * np.cos(2 * np.pi * lat / 0.29)
            + 200.0 * (lat + 17.0))


@pytest.fixture(scope="module")
def antimeridian(tmp_path_factory):
    d = tmp_path_factory.mktemp("antimeridian")
    arrays = {}
    for lon0, name in ((179, "s17_e179_3arc_v2.bil"), (180, "s17_w180_3arc_v2.bil")):
        arrays[lon0] = gc.tile_array("srtm3", -17, lon0, antimeridian_relief)
        p = gc.write_tile(d, "srtm3", -17, lon0, arrays[lon0])
        os.rename(p, os.path.join(str(d), name))
    return str(d), arrays


@pytest.mark.parametrize("lon_ref", [179.95, -179.95], ids=["east_of_180", "west_of_180"])
def test_box_across_180E_reads_the_tiles_by_their_product_names(prog, tmp_path,
                                                                antimeridian, lon_ref):
    d, arrays = antimeridian
    keys = deck(-1, lon_ref, -16.8, n_arc=3)
    m = drape(prog, tmp_path / "r", keys, d)
    west = 179 if lon_ref > 0 else -181
    lon = [node_geo(keys, m, i, j)[0] for i in (0, m.nx) for j in (0, m.ny)]
    assert min(lon) < west + 1 < max(lon)
    exact, _, n_absent = compare(keys, m, gc.Tiles("srtm3", {(-17, west): arrays[179],
                                                             (-17, west + 1): arrays[180]}))
    assert n_absent == 0
    assert exact <= 1e-6, exact


def test_box_east_of_200E_reads_only_its_tile(prog, tmp_path):
    """A box stated at lon_ref 205.5 (17 S) lies in the one tile from 205 E, named
    w155: only that tile is in data_path, and the box drapes its bilinear interpolant;
    no tile west of 205 E is read or asked for."""
    d = tmp_path / "tiles"
    d.mkdir()
    a = gc.tile_array("srtm3", -17, 205, antimeridian_relief)
    os.rename(gc.write_tile(d, "srtm3", -17, 205, a),
              os.path.join(str(d), "s17_w155_3arc_v2.bil"))
    keys = deck(-1, 205.5, -16.5, n_arc=3)
    r = gc.run(prog, tmp_path / "r", gc.deck(keys, data_path=str(d)))
    assert r.rc == 0, r.out[-3000:]
    assert "Missing SRTM" not in r.out
    m = gc.mesh(r, i_grid=2)
    lon = [node_geo(keys, m, i, j)[0] for i in (0, m.nx) for j in (0, m.ny)]
    assert 205.0 < min(lon) < max(lon) < 206.0
    exact, _, n_absent = compare(keys, m, gc.Tiles("srtm3", {(-17, 205): a}))
    assert n_absent == 0
    assert exact <= 1e-6, exact


# ------------------------------------------------------------------ the 50 N straddle
# The SRTM 1 arc-second product is sampled at 2 arc-seconds in longitude at and beyond
# 50 degrees; a box straddling 50 N takes that sampling for the data-set array (-f).  The
# tiles n49e006 (1 arc-second) and n50e006 (2 arc-seconds in longitude) hold the plane
# Z0 + GX I + GY J of the 1 arc-second index (I, J) from 6 E, 49 N, an integer at every
# sample, which every interpolation rule reproduces.
def straddle_plane(lon, lat):
    return Z0 + GX * (lon - 6.0) * S + GY * (lat - 49.0) * S


@pytest.fixture(scope="module")
def straddle(tmp_path_factory):
    d = tmp_path_factory.mktemp("straddle")
    for lat0 in (49, 50):
        gc.write_tile(d, "srtm1", lat0, 6, gc.tile_array("srtm1", lat0, 6, straddle_plane))
    return str(d)


@pytest.mark.parametrize("n_fit", [1, 2])
def test_box_straddling_50N_is_the_plane(prog, tmp_path, straddle, n_fit):
    """The box 49.95 .. 50.05 N, its east edge on 6.9999 E in the last cell of both
    tiles (the last longitude sample of n50e006 is its column 1801)."""
    keys = edge_deck(6.9999, 50.0, x=(-12000.0, 0.0), y=(-5000.0, 5000.0),
                     extra={"n_fit": n_fit})
    m = drape(prog, tmp_path / "r", keys, straddle, args=("-f",))
    lat = [node_geo(keys, m, 0, j)[1] for j in (0, m.ny)]
    assert lat[0] < 50.0 < lat[1]
    worst = max(abs(m.zb[j, i] - straddle_plane(*node_geo(keys, m, i, j)))
                for j in range(m.ny + 1) for i in range(m.nx + 1))
    assert worst <= 1e-6, worst


# ------------------------------------------------------------------ the seam on 0 E
def seam_plane(lon, lat):
    return Z0 + GX * (lon + 1.0) * S / 3.0 + GY * (lat - 45.0) * S / 3.0


@pytest.fixture(scope="module")
def seam(tmp_path_factory):
    d = tmp_path_factory.mktemp("seam")
    gc.write_tile(d, "srtm3", 45, -1, gc.tile_array("srtm3", 45, -1, seam_plane))
    return str(d)


@pytest.mark.parametrize("fit", [1, 2], ids=["n_fit1", "n_fit2_f"])
def test_node_a_rounding_past_the_last_sample_on_0E_under_o(prog, tmp_path, seam, fit):
    """-o: the box's east edge on 0 E, the edge of n45w001, whose neighbour n45e000 is
    absent.  The stretched x axis puts the end node a rounding past x1 = x_ref, so its
    longitude is a few 1e-17 degrees east of 0 E: it lies on the tile's last sample and
    takes the tile's edge samples (the plane), not the elevation 0 of the absent tile."""
    keys = edge_deck(0.0, 45.5, x=(-16000.0, 16000.0), y=(-8000.0, 8000.0), nx=64,
                     extra={"x_ref": 16000.0, "n_fit": fit, "n_arc": 3, "i_type_x": 1,
                            "dx0": 250.0, "x_trans1": -4000.0, "x_trans2": 4000.0})
    args = ("-o",) if fit == 1 else ("-o", "-f")
    m = drape(prog, tmp_path / "r", keys, seam, args=args)
    assert m.x[-1] > 16000.0 and node_geo(keys, m, m.nx, 0)[0] > 0.0
    worst = max(abs(m.zb[j, i] - seam_plane(min(node_geo(keys, m, i, j)[0], 0.0),
                                            node_geo(keys, m, i, j)[1]))
                for j in range(m.ny + 1) for i in range(m.nx + 1))
    assert worst <= 1e-6, worst
