"""grid_generation drapes the lower boundary its grid.inp describes: the Gaussian hill,
the custom raster and the shared chain of steps after the source.

Recurring task served: any edit of grid_topography.f gtop_gauss(), gtop_georef(),
get_custom_data(), interp_gen(), gtop_end_cell(), gtop_chain(), gtop_write_header() or
gtop_waypoints(), or of the driver's writing of a terrain mesh.  The program compiled
from the live source (gridgen_case.program) builds each deck in pytest's tmp_path, and
the expectation is formed here from the documented rules
(doc/source/user/grid_generation.rst, The terrain-following mesh), never from the
program's arithmetic:

  * the Gaussian hill is z0 + h exp(-((x-xc)^2/sx^2 + (y-yc)^2/sy^2)/2) at every node to
    rounding, values below 1e-10 m set to 0; at Ny 1 the two y rows are equal, with
    and without the perimeter smoothing; i_periodic_x 1 sets the two boundary columns
    to their mean; the header is generation 1 and the file has the size the solver's
    check admits;
  * a custom raster written here from an analytic relief f(lon, lat) is sampled
    bilinearly: zb equals the bilinear interpolant of the stored samples at the node's
    georeference to rounding, and departs from f by no more than the interpolation
    bound (h_lon^2 max|f_lon lon| + h_lat^2 max|f_lat lat|)/8 plus the real(4)
    rounding of the samples; a box reaching the last sample builds, and a node on the
    last sample in longitude or latitude takes the interpolant of the last cell at its
    far end (that sample row or column), with and without rotation, and so does a node
    a rounding past the last sample on 0 E and 0 N; n_fit 2 on a data box of two
    samples a side is refused naming the remedy (its fit needs a third sample), and
    n_fit 1 there is the bilinear interpolant;
  * the chain: h_scale scales about z_edge, the (1 2 1) passes act along x then y with
    the boundary nodes kept, i_periodic_x and i_periodic_y give exact lattices from the
    means, i_y_uniform 1 extrudes the row nearest y_ref;
  * the generation-2 header carries the georeference and R_earth of the deck;
    waypoints.out places a name holding a period at its x, y in km;
    grid_params.out tags DEFAULT and RESOLVED values and the data_path row, and the
    build leaves grid.inp unchanged.

Without a Fortran compiler the module skips, naming the reason, except under checks.sh
on a site whose file names WARMX_MODULES, where it fails (gridgen_case.program()).
"""
import math
import os

import numpy as np
import pytest

import gridgen_case as gc


@pytest.fixture(scope="module")
def prog(tmp_path_factory):
    return gc.program(tmp_path_factory)


def box(nx=40, ny=8, nz=8, x=(-16000.0, 16000.0), y=(-4000.0, 4000.0), z0=0.0):
    return {"Nx": nx, "Ny": ny, "Nz": nz, "x0": x[0], "x1": x[1], "y0": y[0],
            "y1": y[1], "z0": z0, "z1": z0 + 8000.0}


def build(prog, d, keys, args=(), files=None, i_grid=2):
    r = gc.run(prog, d, gc.deck(keys), args=args, files=files)
    assert r.rc == 0, r.out[-3000:]
    return r, gc.mesh(r, i_grid=i_grid)


# ------------------------------------------------------------------ the Gaussian hill
GAUSS = {"i_grid": 2, "i_topo": 2, "gauss_height": 600.0, "gauss_width_x": 4000.0,
         "gauss_width_y": 2500.0, "gauss_cent_x": 3000.0, "gauss_cent_y": -1000.0}


def gauss_ref(m, h=600.0, sx=4000.0, sy=2500.0, xc=3000.0, yc=-1000.0):
    ax = ((m.x - xc) / sx) ** 2
    ay = ((m.y - yc) / sy) ** 2 if sy else 0.0 * m.y
    z = m.z[0] + h * np.exp(-0.5 * (ax[None, :] + ay[:, None]))
    return np.where(np.abs(z) < 1e-10, 0.0, z)


@pytest.mark.parametrize("z0", [0.0, 1500.0])
def test_gaussian_hill_closed_form_at_every_node(prog, tmp_path, z0):
    keys = dict(box(nx=64, ny=16, z0=z0, x=(-40000.0, 40000.0)), **GAUSS)
    r, m = build(prog, tmp_path / "g", keys)
    assert m.z[0] == z0
    ref = gauss_ref(m)
    assert np.max(np.abs(m.zb - ref)) <= 8 * gc.EPS * (z0 + 600.0), \
        np.max(np.abs(m.zb - ref))
    if z0 == 0.0:
        assert np.any(m.zb == 0.0)       # the far field below 1e-10 m is snapped


@pytest.mark.parametrize("smooth", [False, True])
def test_gaussian_ny1_rows_are_equal(prog, tmp_path, smooth):
    keys = dict(box(ny=1, y=(-500.0, 500.0)), **GAUSS)
    keys["gauss_width_y"] = 0.0
    if smooth:
        keys.update({"i_smooth_edge": 1, "n_edge_ring": 1, "n_edge_pass": 2})
    r, m = build(prog, tmp_path / "g", keys)
    assert np.array_equal(m.zb[0], m.zb[1])
    plain = gauss_ref(m, sy=0.0)[0]
    if smooth:
        assert not np.array_equal(m.zb[0], plain)     # the smoothing acted
    else:
        assert np.max(np.abs(m.zb[0] - plain)) <= 8 * gc.EPS * 600.0


def test_gaussian_periodic_x_columns_take_their_mean(prog, tmp_path):
    keys = dict(box(), **GAUSS)
    r0, m0 = build(prog, tmp_path / "plain", keys)
    keys["i_periodic_x"] = 1
    r1, m1 = build(prog, tmp_path / "per", keys)
    assert not np.array_equal(m0.zb[:, 0], m0.zb[:, -1])
    assert np.array_equal(m1.zb[:, 0], m1.zb[:, -1])
    assert np.array_equal(m1.zb[:, 0], 0.5 * (m0.zb[:, 0] + m0.zb[:, -1]))
    assert np.array_equal(m1.zb[:, 1:-1], m0.zb[:, 1:-1])


def test_gaussian_header_is_generation_1_and_the_size_the_solver_admits(prog, tmp_path):
    keys = dict(box(nx=20, ny=6, nz=10), **GAUSS)
    r, m = build(prog, tmp_path / "g", keys)
    p = os.path.join(r.dir, "grid.dat")
    has, hlen, gen, text = gc.grid_io.probe_header(p)
    assert (has, hlen, gen) == (True, gc.grid_io.HEADER_LEN, 1)
    assert gc.grid_io.dims_from_header(text) == (20, 6, 10)
    assert gc.grid_io.geo_from_header(text)["n_fit"] == 0
    n = 21 + 7 + 11 + 21 * 7
    assert os.path.getsize(p) in (hlen + 8 * n, hlen + 8 * n + 1)
    assert gc.grid_io.read_mesh(p).i_grid == 2


# ------------------------------------------------------------------ the custom raster
LON0, LAT0, NXD, NYD, DLON_T, DLAT_T = 169.0, -44.0, 220, 80, 2.2, 0.8
DLON, DLAT = DLON_T / NXD, DLAT_T / NYD
A, PX, PY = 500.0, 0.37, 0.23


def relief(lon, lat):
    return (1200.0 + A * np.sin(2 * np.pi * (lon - LON0) / PX)
            * np.cos(2 * np.pi * (lat - LAT0) / PY)
            + 300.0 * (lon - 170.0) - 200.0 * (lat + 43.6))


BOUND = (DLON ** 2 * A * (2 * np.pi / PX) ** 2
         + DLAT ** 2 * A * (2 * np.pi / PY) ** 2) / 8.0 + 2000.0 * 2.0 ** -24

RASTER = {"i_grid": 2, "lon_ref": 170.1, "lat_ref": -43.6, "i_dat_type": 2,
          "lon_min_dat": LON0, "lat_min_dat": LAT0, "delt_lon_dat": DLON_T,
          "delt_lat_dat": DLAT_T, "Nx_dat": NXD, "Ny_dat": NYD}


@pytest.fixture(scope="module")
def raster(tmp_path_factory):
    a = gc.raster_samples(relief, LON0, LAT0, DLON, DLAT, NXD, NYD)
    p = str(tmp_path_factory.mktemp("raster") / "terrain.dat")
    gc.write_raster(p, a)
    return a, open(p, "rb").read()


def raster_run(prog, d, raster, extra=None, args=()):
    keys = dict(box(), **RASTER)
    keys.update(extra or {})
    return build(prog, d, keys, args=args, files={"terrain.dat": raster[1]})


def node_geo(keys, m, i, j):
    return gc.geo(m.x[i], m.y[j], keys["lon_ref"], keys["lat_ref"],
                  keys.get("x_ref", 0.0), keys.get("y_ref", 0.0),
                  keys.get("rot_coords", 0.0), keys.get("R_earth", gc.R_EARTH))


@pytest.mark.parametrize("geo", [{}, {"rot_coords": 20.0, "x_ref": 4000.0,
                                      "y_ref": -1000.0, "R_earth": 6371000.0}],
                         ids=["plain", "rotated"])
def test_raster_bilinear_against_the_samples_and_the_relief(prog, tmp_path, raster,
                                                            geo):
    keys = dict(box(), **RASTER)
    keys.update(geo)
    r, m = raster_run(prog, tmp_path / "r", raster, geo)
    exact = err = 0.0
    for j in range(m.ny + 1):
        for i in range(m.nx + 1):
            lon, lat = node_geo(keys, m, i, j)
            z = gc.raster_bilinear(raster[0], LON0, LAT0, DLON, DLAT, lon, lat)
            exact = max(exact, abs(m.zb[j, i] - z))
            err = max(err, abs(m.zb[j, i] - float(relief(lon, lat))))
    assert exact <= 1e-6, exact
    assert err <= BOUND, (err, BOUND)
    assert err > 1e-3                    # the drape is an interpolant, not the relief


def test_raster_box_reaching_the_last_sample_builds(prog, tmp_path, raster):
    """lon_ref 170.98 puts the east edge at 171.179 E, inside the last sample at
    171.19 E (the stated extent ends at 171.20 E)."""
    keys = dict(box(), **RASTER)
    keys["lon_ref"] = 170.98
    r, m = raster_run(prog, tmp_path / "r", raster, {"lon_ref": 170.98})
    lon, lat = node_geo(keys, m, m.nx, m.ny)
    assert 171.17 < lon < LON0 + (NXD - 1) * DLON
    z = gc.raster_bilinear(raster[0], LON0, LAT0, DLON, DLAT, lon, lat)
    assert abs(m.zb[m.ny, m.nx] - z) <= 1e-6


# The raster of the last-sample test: 8 x 8 samples 0.125 degrees apart from 10 E, 40 N
# (binary fractions, so the last sample 10.875 E, 40.875 N is exact), integer values
# that are no plane.
EDGE_N, EDGE_D, EDGE_LON, EDGE_LAT = 8, 0.125, 10.0, 40.0


def edge_samples():
    i, j = np.meshgrid(np.arange(EDGE_N), np.arange(EDGE_N))
    return (1000 + 37 * ((7 * i + 13 * j) % 11) + 5 * i * j).astype(np.float32)


def closed_bilinear(a, lon, lat, lon0=EDGE_LON, lat0=EDGE_LAT):
    """The bilinear interpolant of a[j, i] (first sample at lon0, lat0) on the closed
    sample cells: a position on the last sample lies at the far end of the last cell."""
    fx, fy = (lon - lon0) / EDGE_D, (lat - lat0) / EDGE_D
    ix = min(int(math.floor(fx)), a.shape[1] - 2)
    iy = min(int(math.floor(fy)), a.shape[0] - 2)
    xi, eta = fx - ix, fy - iy
    return (float(a[iy, ix]) * (1 - xi) * (1 - eta) + float(a[iy, ix + 1]) * xi * (1 - eta)
            + float(a[iy + 1, ix]) * (1 - xi) * eta + float(a[iy + 1, ix + 1]) * xi * eta)


@pytest.mark.parametrize("lon_ref,lat_ref,rot", [(10.875, 40.875, 0.0),
                                                 (10.875, 40.5, 20.0),
                                                 (10.5, 40.875, -20.0)],
                         ids=["plain_both", "rotated_lon", "rotated_lat"])
def test_raster_node_on_the_last_sample(prog, tmp_path, lon_ref, lat_ref, rot):
    """The NE corner node at the reference point (x_ref = x1, y_ref = y1) lies on the
    last sample: in both directions unrotated, in longitude at rot 20 and in latitude
    at rot -20 (every other node inside the samples)."""
    a = edge_samples()
    keys = dict(box(nx=12, ny=12, x=(-6000.0, 0.0), y=(-6000.0, 0.0)),
                i_grid=2, i_dat_type=2, lon_ref=lon_ref, lat_ref=lat_ref,
                rot_coords=rot, lon_min_dat=EDGE_LON, lat_min_dat=EDGE_LAT,
                delt_lon_dat=EDGE_N * EDGE_D, delt_lat_dat=EDGE_N * EDGE_D,
                Nx_dat=EDGE_N, Ny_dat=EDGE_N)
    r, m = build(prog, tmp_path / "r", keys,
                 files={"terrain.dat": np.ascontiguousarray(a).tobytes()})
    assert node_geo(keys, m, m.nx, m.ny) == (lon_ref, lat_ref)
    worst = max(abs(m.zb[j, i] - closed_bilinear(a, *node_geo(keys, m, i, j)))
                for j in range(m.ny + 1) for i in range(m.nx + 1))
    assert worst <= 1e-6, worst


# The same samples shifted to end on 0 E and 0 N.  The stretched axes put the end nodes
# a rounding past x1 = x_ref and y1 = y_ref, so the NE corner node lies a few 1e-17
# degrees east of 0 E and north of 0 N: past the last sample by a fraction of a cell far
# below any resolved position, on it.
STRETCH = {"i_type_x": 1, "dx0": 250.0, "x_trans1": -4000.0, "x_trans2": 4000.0,
           "i_type_y": 1, "dy0": 250.0, "y_trans1": -4000.0, "y_trans2": 4000.0}


def test_raster_node_a_rounding_past_the_last_sample_on_0E_0N(prog, tmp_path):
    a = edge_samples()
    lon0 = lat0 = -(EDGE_N - 1) * EDGE_D
    keys = dict(box(nx=64, ny=64, nz=4, x=(-16000.0, 16000.0), y=(-16000.0, 16000.0)),
                i_grid=2, i_dat_type=2, lon_ref=0.0, lat_ref=0.0, x_ref=16000.0,
                y_ref=16000.0, lon_min_dat=lon0, lat_min_dat=lat0,
                delt_lon_dat=EDGE_N * EDGE_D, delt_lat_dat=EDGE_N * EDGE_D,
                Nx_dat=EDGE_N, Ny_dat=EDGE_N, **STRETCH)
    r, m = build(prog, tmp_path / "r", keys,
                 files={"terrain.dat": np.ascontiguousarray(a).tobytes()})
    assert m.x[-1] > 16000.0 and m.y[-1] > 16000.0, (m.x[-1], m.y[-1])
    lon, lat = node_geo(keys, m, m.nx, m.ny)
    assert 0.0 < lon < 1e-15 and 0.0 < lat < 1e-15, (lon, lat)
    worst = max(abs(m.zb[j, i] - closed_bilinear(a, *node_geo(keys, m, i, j), lon0=lon0,
                                                 lat0=lat0))
                for j in range(m.ny + 1) for i in range(m.nx + 1))
    assert worst <= 1e-6, worst


def two_sample_raster(n_fit):
    """A raster of 2 x 2 samples 0.125 degrees apart from 10 E, 40 N, and a box inside
    its one cell."""
    a = np.array([[1000.0, 1100.0], [1300.0, 1700.0]], dtype=np.float32)
    keys = dict(box(nx=8, ny=8, nz=4, x=(-3000.0, 3000.0), y=(-3000.0, 3000.0)),
                i_grid=2, i_dat_type=2, lon_ref=10.0625, lat_ref=40.0625,
                lon_min_dat=10.0, lat_min_dat=40.0, delt_lon_dat=0.25,
                delt_lat_dat=0.25, Nx_dat=2, Ny_dat=2, n_fit=n_fit)
    return a, keys


def test_quadratic_fit_on_two_samples_a_side_is_refused(prog, tmp_path):
    """n_fit 2 averages the parabolas through a cell and the sample after or before it;
    a data box of two samples a side holds neither, and the deck is refused with the
    remedy."""
    a, keys = two_sample_raster(2)
    r = gc.run(prog, tmp_path / "r", gc.deck(keys),
               files={"terrain.dat": np.ascontiguousarray(a).tobytes()})
    assert r.rc == 1, r.out[-2000:]
    assert ("ERROR: grid.inp n_fit = 2 needs three data samples a side of the box; it "
            "spans 2 x 2: set n_fit 1 or 3") in r.out, r.out[-2000:]


@pytest.mark.parametrize("n_fit", [1, 3])
def test_remedies_on_two_samples_a_side_are_the_bilinear_interpolant(prog, tmp_path,
                                                                    n_fit):
    """The remedies the refusal names: n_fit 1, and n_fit 3, whose natural cubic spline
    through two samples is the line between them."""
    a, keys = two_sample_raster(n_fit)
    r, m = build(prog, tmp_path / "r", keys,
                 files={"terrain.dat": np.ascontiguousarray(a).tobytes()})
    worst = max(abs(m.zb[j, i] - closed_bilinear(a, *node_geo(keys, m, i, j), lon0=10.0,
                                                 lat0=40.0))
                for j in range(m.ny + 1) for i in range(m.nx + 1))
    assert worst <= 1e-6, worst


def test_h_scale_scales_about_z_edge(prog, tmp_path, raster):
    r0, m0 = raster_run(prog, tmp_path / "a", raster, {"z_edge": 300.0})
    r1, m1 = raster_run(prog, tmp_path / "b", raster, {"z_edge": 300.0,
                                                       "h_scale": 0.5})
    assert np.max(np.abs(m1.zb - (300.0 + 0.5 * (m0.zb - 300.0)))) <= 1e-9


def test_filter_passes_against_a_1_2_1_reference(prog, tmp_path, raster):
    r0, m0 = raster_run(prog, tmp_path / "a", raster)
    r1, m1 = raster_run(prog, tmp_path / "b", raster, {"n_filt_x": 2,
                                                       "n_filt_y": 1})
    z = m0.zb.copy()
    for _ in range(2):
        z[:, 1:-1] = 0.25 * (z[:, :-2] + 2.0 * z[:, 1:-1] + z[:, 2:])
    z[1:-1, :] = 0.25 * (z[:-2, :] + 2.0 * z[1:-1, :] + z[2:, :])
    assert np.max(np.abs(m1.zb - z)) <= 1e-9
    assert np.max(np.abs(m1.zb - m0.zb)) > 1.0


def test_periodic_keys_give_exact_lattices(prog, tmp_path, raster):
    r0, m0 = raster_run(prog, tmp_path / "a", raster)
    r1, m1 = raster_run(prog, tmp_path / "b", raster, {"i_periodic_x": 1,
                                                       "i_periodic_y": 1})
    z = m0.zb.copy()
    z[:, 0] = z[:, -1] = 0.5 * (z[:, 0] + z[:, -1])
    z[0, :] = z[-1, :] = 0.5 * (z[0, :] + z[-1, :])
    assert np.array_equal(m1.zb, z)
    assert np.array_equal(m1.zb[:, 0], m1.zb[:, -1])
    assert np.array_equal(m1.zb[0, :], m1.zb[-1, :])
    assert np.max(np.abs(m0.zb[:, 0] - m0.zb[:, -1])) > 1.0


def test_i_y_uniform_extrudes_the_row_nearest_y_ref(prog, tmp_path, raster):
    r0, m0 = raster_run(prog, tmp_path / "a", raster, {"y_ref": 1300.0})
    r1, m1 = raster_run(prog, tmp_path / "b", raster, {"y_ref": 1300.0,
                                                       "i_y_uniform": 1})
    ja = int(np.argmin(np.abs(m0.y - 1300.0)))
    assert ja not in (0, m0.ny)
    for j in range(m1.ny + 1):
        assert np.array_equal(m1.zb[j], m0.zb[ja])


def test_generation_2_header_carries_the_georeference(prog, tmp_path, raster):
    geo = {"rot_coords": 12.5, "x_ref": 1000.0, "y_ref": -2000.0,
           "R_earth": 6371000.0}
    r, m = raster_run(prog, tmp_path / "r", raster, geo)
    p = os.path.join(r.dir, "grid.dat")
    has, hlen, gen, text = gc.grid_io.probe_header(p)
    assert (has, hlen, gen) == (True, gc.grid_io.HEADER_LEN_G2, 2)
    g = gc.grid_io.geo_from_header(text)
    want = {"i_dat_type": 2, "n_fit": 1, "rot": 12.5, "lon_ref": 170.1,
            "lat_ref": -43.6, "x_ref": 1000.0, "y_ref": -2000.0,
            "R_earth": 6371000.0}
    for k, v in want.items():
        assert abs(g[k] - v) <= 1e-4, (k, g.get(k), v)
    assert gc.grid_io.dims_from_header(text) == (m.nx, m.ny, m.nz)
    n = (m.nx + 1) + (m.ny + 1) + (m.nz + 1) + (m.nx + 1) * (m.ny + 1)
    assert os.path.getsize(p) in (hlen + 8 * n, hlen + 8 * n + 1)


def test_waypoints_name_with_a_period(prog, tmp_path, raster):
    geo = {"rot_coords": 10.0, "x_ref": 500.0, "y_ref": 0.0}
    wp = ("# name lat lon\nMT.COOK -43.59 170.12\n\nAORAKI -43.62 170.05\n")
    keys = dict(box(), **RASTER)
    keys.update(geo)
    r = gc.run(prog, tmp_path / "r", gc.deck(keys),
               files={"terrain.dat": raster[1], "waypoints.inp": wp})
    assert r.rc == 0, r.out[-2000:]
    rows = [ln.split() for ln in open(os.path.join(r.dir, "waypoints.out"))
            if not ln.startswith("#")]
    assert [row[0] for row in rows] == ["MT.COOK", "AORAKI"]
    d2r, c, s = gc.DEG2RAD, math.cos(10.0 * gc.DEG2RAD), math.sin(10.0 * gc.DEG2RAD)
    for row, (lat, lon) in zip(rows, ((-43.59, 170.12), (-43.62, 170.05))):
        y = (lat + 43.6) * d2r * gc.R_EARTH
        x = 500.0 + (lon - 170.1) * d2r * gc.R_EARTH * math.cos(lat * d2r)
        xr = 500.0 + (x - 500.0) * c - y * s
        yr = y * c + (x - 500.0) * s
        got = [float(v) for v in row[1:7]]
        assert abs(got[0] - lat) <= 5e-5 and abs(got[1] - lon) <= 5e-5
        for g, w in zip(got[2:], (x, y, xr, yr)):
            assert abs(g - 0.001 * w) <= 0.05 + 1e-9, (row, w)


def test_grid_params_echo_of_a_terrain_deck_and_the_input_is_unchanged(prog, tmp_path,
                                                                        raster):
    keys = dict(box(), **RASTER)
    keys.update({"width_x": 3000.0, "x_damp1": 12000.0})
    text = gc.deck(keys, data_path="rasterdir")
    d = tmp_path / "r"
    (d / "rasterdir").mkdir(parents=True)
    (d / "rasterdir" / "terrain.dat").write_bytes(raster[1])
    r = gc.run(prog, d, text)
    assert r.rc == 0, r.out[-2000:]
    assert (d / "grid.inp").read_text() == text
    p = gc.params(os.path.join(r.dir, "grid_params.out"))
    assert p["x_damp0"][1] == ("DEFAULT", "RESOLVED")
    assert float(p["x_damp0"][0]) == -16000.0 + 3000.0
    assert p["x_damp1"][1] == () and float(p["x_damp1"][0]) == 12000.0
    assert p["y_damp0"][1] == ("DEFAULT",)
    assert p["R_earth"][1] == ("DEFAULT",) and float(p["R_earth"][0]) == gc.R_EARTH
    assert p["lon_ref"][1] == () and float(p["lon_ref"][0]) == 170.1
    assert p["data_path"][0] == "rasterdir/"
    last = [ln for ln in open(os.path.join(r.dir, "grid_params.out")) if ln.strip()][-1]
    assert last.split()[0] == "data_path"
    assert "gauss_height" not in p
