"""grid_generation builds the Cartesian box its grid.inp describes.

Recurring task served: any edit of grid_cartesian.f (the axis record, the count
dispatch, outline_n(), outline_s(), grid_line(), the i_fac rounding, the listings) or of
the driver's writing of grid.dat.  Each admitted form of an axis is built by the program
compiled from the live source (gridgen_case.program) in pytest's tmp_path, and its
output is held to properties that hold on any compiler, with the expectation formed
here from the documented rules (doc/source/user/grid_generation.rst, The Cartesian box),
never from the program's arithmetic:

  * every node line ends on its stated extent, is strictly increasing and holds the
    stated count, or the computed one: a stretched zone of length L leaving the spacing
    d at its rate ceiling s takes ceil(ln(1 + L(s-1)/d)/ln s) cells (one cell when that
    count would shrink from d and L/d lies within 1 .. s); one shrinking from d at the
    rate 1/s takes floor(ln(1 - L(1-1/s)/d)/ln(1/s)) cells where that many cells of d
    reach L (one cell where none does and d/L lies within 1 .. s), and from
    1 - d/(2L) in place of 1/s (the argument 1/2, the count rounded up) where L is at
    or beyond d/(1-1/s), the length the cells of that rate cannot exceed; the count
    times d is compared with L to 4 eps (L + max|b|), the rounding of the length of two
    coordinates; a zone between two known end spacings dl < dr takes
    ceil(ln(dr/dl)/ln((L-dl)/(L-dr))) + 1 cells, rounded down where dl > dr, that real
    count where it is whole to its rounding, and is refused where that count's cells,
    refit from dl, would shrink (grow); a zone whose length lies at or below the
    larger of its two spacings within the rounding is its one cell; a stretched zone
    reached with both end spacings known (the second half of the bridge between two
    refined zones of five among them) takes its direction from them, uniform where
    they are equal; a uniform zone of spacing d0 from b0 to b1 the whole number
    within 4 eps (q + max|b|/d0) of q = L/d0, else ceil(q); a zone of zero length no cell; and i_fac rounds the total
    down when its remainder is below i_fac/2 (integer division) and up otherwise,
    refitting a stretched zone from the end it was built from;
  * a uniform region holds its spacing (refitted to a whole count of cells) between
    nodes on its two transitions; a stretched region of a given count is geometric, its
    cell next to the transition equal to the uniform spacing (a region of two cells d0
    and L - d0); the split of the stretched cells is the one that makes the two rates
    (i_type 0) or the two end spacings (i_type 1) the closest of the splits whose
    regions of two or more cells are longer than d0; i_type 2 gives the start region
    nint(1 + ln(d0/d1)/ln r) cells, r = (L1 - d1)/(L1 - d0);
  * where the count is computed from sf<a>_max every adjacent-cell ratio of a zone that
    grows or shrinks from its stated spacing stays within it;
  * every mesh opens with the generation-1 header record (n_fit 0, the counts, zero
    georeference), which reads back through grid_io.py with the counts;
    the point listings hold N+1 rows with the coordinate, the spacing and the signed
    ratio (-1/ratio where the ratio is below 0.9999); the report carries the lines
    parse_stretching.py reads;
  * grid_params.out echoes each key with DEFAULT where the deck does not state it and
    RESOLVED where the program computed it, and the build leaves grid.inp unchanged.

Without a Fortran compiler the module skips, naming the reason; under checks.sh on a site
whose file names WARMX_MODULES it fails instead (gridgen_case.program()).
"""
import math
import os
import re

import numpy as np
import pytest

import gridgen_case as gc
import parse_stretching as ps

AXES = "xyz"


@pytest.fixture(scope="module")
def prog(tmp_path_factory):
    return gc.program(tmp_path_factory)


def flat(**axes):
    """A Cartesian deck from per-axis key dicts (absent axes: 1 cell of 1000 m)."""
    keys = {}
    for a in AXES:
        keys.update(axes.get(a, {"N" + a: 1, a + "0": 0.0, a + "1": 1000.0}))
    keys.update(axes.get("extra", {}))
    return gc.deck(keys)


# ------------------------------------------------------------------ the rules here
def rate(L, d, n):
    """The ratio r of a geometric region of n cells d, d r, .., d r^(n-1) summing to L
    (bisection; for two cells d + d r = L, r = L/d - 1); a region of one cell steps by
    L/d."""
    if n == 1:
        return L / d
    if n == 2:
        return L / d - 1.0
    if abs(L - n * d) <= 1e-12 * L:
        return 1.0
    g = lambda r: d * sum(r ** k for k in range(n)) - L
    lo, hi = 1e-6, 10.0
    while g(hi) < 0:
        hi *= 2.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if g(mid) > 0:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


def n_stretch(L, d, s):
    """Cells of a stretched zone of length L leaving the spacing d at the rate s."""
    return int(math.ceil(math.log(1.0 + L * (s - 1.0) / d) / math.log(s)))


def i_fac_round(n, f):
    return n - n % f if n % f < f // 2 else n + (f - n % f)


def node_at(c, v):
    k = int(np.argmin(np.abs(c - v)))
    assert abs(c[k] - v) <= gc.ext_tol(c), "no node at %r (nearest %r)" % (v, c[k])
    return k


def check_line(c, lo, hi, n):
    assert len(c) == n + 1
    assert abs(c[0] - lo) <= gc.ext_tol(c) and abs(c[-1] - hi) <= gc.ext_tol(c), \
        (c[0], c[-1], lo, hi)
    assert np.all(np.isfinite(c)) and np.all(np.diff(c) > 0.0)


def check_uniform(c, k0, k1, d):
    dd = np.diff(c[k0:k1 + 1])
    assert np.allclose(dd, d, rtol=1e-9, atol=0.0), (dd.min(), dd.max(), d)


def check_geometric(cells, d0):
    """cells ordered from the transition outward: d0, d0 r, d0 r^2, ..."""
    assert abs(cells[0] - d0) <= 1e-9 * d0, (cells[0], d0)
    if len(cells) > 2:
        r = cells[1:] / cells[:-1]
        assert np.ptp(r) <= 1e-9 * r.max(), r


def max_ratio(c):
    d = np.diff(c)
    r = d[1:] / d[:-1]
    return float(np.max(np.maximum(r, 1.0 / r))) if len(r) else 1.0


def build(prog, tmp_path, text, name="run"):
    r = gc.run(prog, tmp_path / name, text)
    assert r.rc == 0, r.out[-3000:]
    return r, gc.mesh(r, i_grid=1)


# ------------------------------------------------------------------ forms
def test_one_zone_with_a_count_is_uniform(prog, tmp_path):
    r, m = build(prog, tmp_path, flat(
        x={"Nx": 32, "x0": 0.0, "x1": 32000.0},
        y={"Ny": 8, "y0": -4000.0, "y1": 4000.0},
        z={"Nz": 16, "z0": 0.0, "z1": 16000.0}))
    for c, lo, hi, n in ((m.x, 0, 32000, 32), (m.y, -4000, 4000, 8),
                         (m.z, 0, 16000, 16)):
        check_line(c, lo, hi, n)
        check_uniform(c, 0, n, (hi - lo) / n)


def test_one_zone_with_a_spacing_takes_the_count_that_holds_it(prog, tmp_path):
    """d<a>0 and no count: N = ceil(L/d0), spacing L/N (300 m over 10 km: 34 cells of
    294.1 m; 250 m dividing 10 km: 40 cells of 250 m)."""
    r, m = build(prog, tmp_path, flat(
        x={"x0": 0.0, "x1": 10000.0, "dx0": 300.0},
        y={"yL": 10000.0, "dy0": 250.0},
        z={"Nz": 4, "z0": 0.0, "z1": 4000.0}))
    nx, ny = int(math.ceil(10000 / 300.0)), 40
    check_line(m.x, 0, 10000, nx)
    check_uniform(m.x, 0, nx, 10000.0 / nx)
    check_line(m.y, -5000, 5000, ny)
    check_uniform(m.y, 0, ny, 250.0)


def given_three_zones(c, lo, t1, t2, hi, d0, n):
    """The given-count axis: (n1, nu, n2) after checking the uniform region and the
    geometric stretched regions."""
    check_line(c, lo, hi, n)
    nu = int(round((t2 - t1) / d0))
    d0f = (t2 - t1) / nu
    k1, k2 = node_at(c, t1), node_at(c, t2)
    assert k2 - k1 == nu
    check_uniform(c, k1, k2, d0f)
    if k1 > 1:                # a region of one cell spans it
        check_geometric(-np.diff(c[k1::-1]), d0f)
    if k2 < n - 1:
        check_geometric(np.diff(c[k2:]), d0f)
    return k1, nu, n - k2, d0f


@pytest.mark.parametrize("i_type", [0, 1])
def test_three_zones_with_a_count_balance_the_two_flanks(prog, tmp_path, i_type):
    """Nx 64 over 64 km, uniform 500 m over -8 .. 8 km: the 32 stretched cells split so
    that the rates (0) or the end spacings (1) of the two flanks are the closest of all
    splits; the flanks are unequal (16 and 24 km), so the split is not the middle."""
    lo, t1, t2, hi, d0, n = -24000.0, -8000.0, 8000.0, 32000.0, 500.0, 64
    r, m = build(prog, tmp_path, flat(
        x={"Nx": n, "x0": lo, "x1": hi, "x_trans1": t1, "x_trans2": t2, "dx0": d0,
           "i_type_x": i_type}))
    n1, nu, n2, d0f = given_three_zones(m.x, lo, t1, t2, hi, d0, n)
    L1, L2, ns = t1 - lo, hi - t2, n - nu

    def end(s, k):            # the end spacing over d0; one cell is its own step
        return s if k == 1 else s ** (k - 1)

    def score(k):
        s1, s2 = rate(L1, d0f, k), rate(L2, d0f, ns - k)
        if i_type == 0:
            return abs(s1 - s2)
        return abs(end(s1, k) - end(s2, ns - k))
    best = min(range(1, ns), key=score)
    assert n1 == best, (n1, best)
    assert n1 + n2 == ns


def test_i_type_2_exact_start_region(prog, tmp_path):
    """dx1 64 at x0 growing to dx0 125 over 369 m: r = 305/244 = 1.25 and
    m = 1 + ln(125/64)/ln(1.25) = 4 exactly, so the start region is 64, 80, 100, 125
    (reversed from the transition) and the 12 cells left fill the second region."""
    r, m = build(prog, tmp_path, flat(
        x={"Nx": 24, "x0": 0.0, "x1": 3369.0, "x_trans1": 369.0, "x_trans2": 1369.0,
           "dx0": 125.0, "dx1": 64.0, "i_type_x": 2}))
    n1, nu, n2, d0f = given_three_zones(m.x, 0.0, 369.0, 1369.0, 3369.0, 125.0, 24)
    assert (n1, nu, n2) == (4, 8, 12)
    assert np.allclose(np.diff(m.x[:5]), [64.0, 80.0, 100.0, 125.0], rtol=1e-12)


def test_i_type_2_start_count_is_the_nearest_integer(prog, tmp_path):
    """The z axis of the manual example: dz1 0.008 at z0, dz0 0.015 refitted to
    0.2/13 over 0.2 .. 0.4; the start region takes nint(m) cells, m = 17.67."""
    lo, t1, t2, hi, d0, d1, n = 0.0, 0.2, 0.4, 1.0, 0.015, 0.008, 50
    r, m = build(prog, tmp_path, flat(
        z={"Nz": n, "z0": lo, "z1": hi, "z_trans1": t1, "z_trans2": t2, "dz0": d0,
           "dz1": d1, "i_type_z": 2}))
    n1, nu, n2, d0f = given_three_zones(m.z, lo, t1, t2, hi, d0, n)
    rr = (t1 - lo - d1) / (t1 - lo - d0f)
    mm = 1.0 + math.log(d0f / d1) / math.log(rr)
    assert n1 == int(math.floor(mm + 0.5)) == 18
    assert n2 == n - nu - n1


def test_computed_counts_keep_every_ratio_within_sf_max(prog, tmp_path):
    """x: stretched flanks of 40 km leaving 500 m at sfx_max 1.05 (33 cells each) beside
    40 uniform cells; z: z_trans1 = z0, 40 uniform cells of 250 m and a 30 km flank at
    sfz_max 1.04 (45 cells)."""
    r, m = build(prog, tmp_path, flat(
        x={"x0": -50000.0, "x1": 50000.0, "x_trans1": -10000.0, "x_trans2": 10000.0,
           "dx0": 500.0, "sfx_max": 1.05, "i_type_x": 1},
        y={"Ny": 4, "y0": 0.0, "y1": 2000.0},
        z={"z0": 0.0, "z1": 40000.0, "z_trans1": 0.0, "z_trans2": 10000.0,
           "dz0": 250.0, "sfz_max": 1.04}))
    nx = 2 * n_stretch(40000.0, 500.0, 1.05) + 40
    nz = 40 + n_stretch(30000.0, 250.0, 1.04)
    assert gc.counts(r) == (nx, 4, nz)
    check_line(m.x, -50000, 50000, nx)
    check_line(m.z, 0, 40000, nz)
    check_uniform(m.x, node_at(m.x, -10000.0), node_at(m.x, 10000.0), 500.0)
    check_uniform(m.z, 0, node_at(m.z, 10000.0), 250.0)
    assert max_ratio(m.x) <= 1.05 * (1 + 1e-9)
    assert max_ratio(m.z) <= 1.04 * (1 + 1e-9)


def test_five_zones_hold_both_refined_spacings(prog, tmp_path):
    """Two refined zones of 500 m (20 cells each) and a computed count at sfx_max 1.04:
    nodes on the four transitions, both uniform zones at 500 m, every ratio within
    1.04."""
    r, m = build(prog, tmp_path, flat(
        x={"x0": 0.0, "x1": 100000.0, "x_trans1": 20000.0, "x_trans2": 30000.0,
           "x_trans3": 70000.0, "x_trans4": 80000.0, "dx2": 500.0, "dx4": 500.0,
           "sfx_max": 1.04}))
    n = gc.counts(r)[0]
    check_line(m.x, 0, 100000, n)
    k = [node_at(m.x, v) for v in (20000.0, 30000.0, 70000.0, 80000.0)]
    assert (k[1] - k[0], k[3] - k[2]) == (20, 20)
    check_uniform(m.x, k[0], k[1], 500.0)
    check_uniform(m.x, k[2], k[3], 500.0)
    assert k[0] == n_stretch(20000.0, 500.0, 1.04)
    assert n - k[3] == n_stretch(20000.0, 500.0, 1.04)
    assert max_ratio(m.x) <= 1.04 * (1 + 1e-9)


@pytest.mark.parametrize("count", ["computed", "given"])
def test_dx0_core_builds_the_same_with_its_direction_stated(prog, tmp_path, count):
    """dx0 on 0 .. 8 km with its core x_trans1 .. x_trans2 = 2 .. 6 km: i_sdx2 0, the
    direction dx0 requires of the core, stated builds the grid.dat its absence builds,
    the core uniform at dx0 between nodes on the two transitions.  computed: dx0 500 at
    sfx_max 1.02, each 2 km flank n_stretch(2000, 500, 1.02) cells beside 8 core cells;
    given: Nx 40, dx0 125 (32 core cells) at i_type_x 1."""
    if count == "computed":
        x, d0 = {"x0": 0.0, "x1": 8000.0, "x_trans1": 2000.0, "x_trans2": 6000.0,
                 "dx0": 500.0}, 500.0
        n = 2 * n_stretch(2000.0, 500.0, 1.02) + 8
    else:
        x, d0 = {"Nx": 40, "x0": 0.0, "x1": 8000.0, "x_trans1": 2000.0,
                 "x_trans2": 6000.0, "dx0": 125.0, "i_type_x": 1}, 125.0
        n = 40
    grids = []
    for name, extra in (("absent", {}), ("stated", {"i_sdx2": 0})):
        r, m = build(prog, tmp_path, flat(x=dict(x, **extra)), name=name)
        check_line(m.x, 0.0, 8000.0, n)
        k1, k2 = node_at(m.x, 2000.0), node_at(m.x, 6000.0)
        assert k2 - k1 == int(4000.0 / d0)
        check_uniform(m.x, k1, k2, d0)
        with open(os.path.join(r.dir, "grid.dat"), "rb") as f:
            grids.append(f.read())
    assert grids[0] == grids[1]


def _grid_dat(r):
    with open(os.path.join(r.dir, "grid.dat"), "rb") as f:
        return f.read()


@pytest.mark.parametrize("layout", ["three_zones", "five_zones"])
def test_a_uniform_core_takes_its_spacing_from_either_end(prog, tmp_path, layout):
    """A uniform core (the 3- and 5-zone default direction 0) takes its spacing from
    either end, its direction stated at 0 or not: one grid.dat for every form.
    three_zones: 0 .. 8 km, core 2 .. 6 km of 500 m (8 cells between nodes on the
    transitions), each 2 km flank n_stretch(2000, 500, 1.02) cells; five_zones: 0 ..
    60 km at sfx_max 1.04, cores 20 .. 30 km of 500 m (20 cells) and 36 .. 42 km of
    250 m (24 cells)."""
    if layout == "three_zones":
        x = {"x0": 0.0, "x1": 8000.0, "x_trans1": 2000.0, "x_trans2": 6000.0}
        forms = [{"dx2": 500.0}, {"dx3": 500.0}, {"dx2": 500.0, "dx3": 500.0},
                 {"dx3": 500.0, "i_sdx2": 0}]
        cores, n = [(2000.0, 6000.0, 500.0)], 2 * n_stretch(2000.0, 500.0, 1.02) + 8
    else:
        x = {"x0": 0.0, "x1": 60000.0, "x_trans1": 20000.0, "x_trans2": 30000.0,
             "x_trans3": 36000.0, "x_trans4": 42000.0, "sfx_max": 1.04}
        forms = [{"dx2": 500.0, "dx4": 250.0}, {"dx3": 500.0, "dx4": 250.0},
                 {"dx2": 500.0, "dx5": 250.0}, {"dx3": 500.0, "dx5": 250.0, "i_sdx4": 0}]
        cores, n = [(20000.0, 30000.0, 500.0), (36000.0, 42000.0, 250.0)], None
    grids = []
    for j, extra in enumerate(forms):
        r, m = build(prog, tmp_path, flat(x=dict(x, **extra)), name="form%d" % j)
        if n is not None:
            check_line(m.x, x["x0"], x["x1"], n)
        for b0, b1, d in cores:
            k0, k1 = node_at(m.x, b0), node_at(m.x, b1)
            assert k1 - k0 == int((b1 - b0) / d)
            check_uniform(m.x, k0, k1, d)
        grids.append(_grid_dat(r))
    assert all(g == grids[0] for g in grids[1:])


def test_a_refit_passed_on_is_noted_against_the_stated_spacing(prog, tmp_path):
    """x 0 .. 10000, x_trans1 2050, x_trans2 8000, dx1 100, dx2 100, i_sdx1 0: zone 1
    takes ceil(20.5) = 21 cells of 2050/21 and passes that spacing on to the core,
    which takes ceil(5950/(2050/21)) = 61 cells of 5950/61 where dx2 states 100.
    Each uniform zone's note compares its spacing with the stated 100."""
    d1, dc = 2050.0 / 21, 5950.0 / 61
    assert math.ceil(5950.0 / d1) == 61
    r, m = build(prog, tmp_path, flat(
        x={"x0": 0.0, "x1": 10000.0, "x_trans1": 2050.0, "x_trans2": 8000.0,
           "dx1": 100.0, "dx2": 100.0, "i_sdx1": 0}))
    notes = re.findall(r"dx changed from +(\S+) +to +(\S+) +in x (zone \d)", r.out)
    assert [(float(a), z) for a, _b, z in notes] == [(100.0, "zone 1"), (100.0, "zone 2")]
    assert np.allclose([float(b) for _a, b, _z in notes], [d1, dc], rtol=1e-12)
    check_uniform(m.x, 0, 21, d1)
    check_uniform(m.x, 21, 82, dc)


def test_a_core_between_two_stated_spacings_is_stretched(prog, tmp_path):
    """dx2 400 and dx3 500 at the ends of the core 2 .. 6 km of a 3-zone x axis, no
    direction: the two stated spacings set the core's direction (growing), which the
    3-zone default does not replace, so the core takes ceil(ln(dr/dl)/ln((L-dl)/(L-dr)))
    + 1 cells between nodes on the transitions, each larger than the one before; the
    same grid.dat with i_sdx2 1 stated."""
    x = {"x0": 0.0, "x1": 8000.0, "x_trans1": 2000.0, "x_trans2": 6000.0,
         "dx2": 400.0, "dx3": 500.0}
    L, dl, dr = 4000.0, 400.0, 500.0
    want = int(math.ceil(math.log(dr / dl) / math.log((L - dl) / (L - dr)))) + 1
    grids = []
    for name, extra in (("absent", {}), ("stated", {"i_sdx2": 1})):
        r, m = build(prog, tmp_path, flat(x=dict(x, **extra)), name=name)
        k0, k1 = node_at(m.x, 2000.0), node_at(m.x, 6000.0)
        assert k1 - k0 == want
        assert np.all(np.diff(np.diff(m.x[k0:k1 + 1])) > 0.0)
        grids.append(_grid_dat(r))
    assert grids[0] == grids[1]


def test_i_fac_rounds_a_computed_count_and_leaves_a_given_one(prog, tmp_path):
    """x: 2*33 + 40 = 106 cells rounded by 8 to 104 (remainder 2 < 4), the refined zone
    kept at 500 m; z: uniform 300 m over 10 km, ceil 34 rounded by 16 to 32 cells of
    312.5 m; y: the given Ny 6 is not rounded by i_fac_y 4."""
    r, m = build(prog, tmp_path, flat(
        x={"x0": -50000.0, "x1": 50000.0, "x_trans1": -10000.0, "x_trans2": 10000.0,
           "dx0": 500.0, "sfx_max": 1.05, "i_fac_x": 8},
        y={"Ny": 6, "y0": 0.0, "y1": 3000.0, "i_fac_y": 4},
        z={"z0": 0.0, "z1": 10000.0, "z_trans1": 0.0, "z_trans2": 10000.0,
           "dz0": 300.0, "i_fac_z": 16}))
    nx = i_fac_round(2 * n_stretch(40000.0, 500.0, 1.05) + 40, 8)
    nz = i_fac_round(int(math.ceil(10000 / 300.0)), 16)
    assert gc.counts(r) == (nx, 6, nz) == (104, 6, 32)
    check_line(m.x, -50000, 50000, nx)
    check_uniform(m.x, node_at(m.x, -10000.0), node_at(m.x, 10000.0), 500.0)
    check_line(m.z, 0, 10000, nz)
    check_uniform(m.z, 0, nz, 10000.0 / nz)


def test_centred_extents_nonzero_base_and_one_cell_in_y(prog, tmp_path):
    """xL alone centres x on 0; z0 with zL puts the top at z0 + zL; Ny 1 is one cell
    of two nodes."""
    r, m = build(prog, tmp_path, flat(
        x={"Nx": 20, "xL": 20000.0},
        y={"Ny": 1, "yL": 1000.0},
        z={"Nz": 16, "z0": 1500.0, "zL": 8000.0}))
    check_line(m.x, -10000, 10000, 20)
    check_line(m.y, -500, 500, 1)
    check_line(m.z, 1500, 9500, 16)
    assert m.z[0] == 1500.0
    check_uniform(m.z, 0, 16, 500.0)


# ------------------------------------------------------------------ short regions
def split_order(ns):
    """The splits n1 of ns stretched cells in the order outline_n() visits them: the
    middle ns//2 first, then ns//2 + i before ns//2 - i, each leaving both regions a
    cell."""
    n0, out = ns // 2, []
    for i in range(n0 + 1):
        for k in (n0 + i, n0 - i):
            if 1 <= k <= ns - 1 and k not in out:
                out.append(k)
    return out


def best_split(L1, L2, d0, ns, i_type):
    """The split whose two rates (i_type 0) or end spacings (1) are the closest, among
    those where every region of two or more cells is longer than d0 (it then has a
    positive ratio); a tie goes to the split visited first."""
    def end(s, k):
        return s if k == 1 else s ** (k - 1)
    best, score = None, None
    for k in split_order(ns):
        if (k >= 2 and L1 <= d0) or (ns - k >= 2 and L2 <= d0):
            continue
        s1, s2 = rate(L1, d0, k), rate(L2, d0, ns - k)
        v = abs(s1 - s2) if i_type == 0 else abs(end(s1, k) - end(s2, ns - k))
        if score is None or v < score:
            best, score = k, v
    return best


@pytest.mark.parametrize("case", ["tie_two_cells", "odd_short_flank"])
def test_given_count_regions_of_one_and_two_cells(prog, tmp_path, case):
    """tie_two_cells: Nx 7, 4 uniform cells of 500 over 4 .. 6 km, flanks of 4 km: the
    splits (1, 2) and (2, 1) tie (rates 8 and 7 either way), the first visited wins, and
    the two-cell region is 500 and 3500 (ratio L/d0 - 1 = 7).  odd_short_flank: Nx 9,
    ns = 5, a second flank of 300 m < dx0: only one cell fits it, the split (4, 1) that
    the middle-out visit reaches last."""
    if case == "tie_two_cells":
        lo, t1, t2, hi, d0, n, it = 0.0, 4000.0, 6000.0, 10000.0, 500.0, 7, 0
    else:
        lo, t1, t2, hi, d0, n, it = 0.0, 8000.0, 10000.0, 10300.0, 500.0, 9, 1
    r, m = build(prog, tmp_path, flat(
        x={"Nx": n, "x0": lo, "x1": hi, "x_trans1": t1, "x_trans2": t2, "dx0": d0,
           "i_type_x": it}))
    n1, nu, n2, d0f = given_three_zones(m.x, lo, t1, t2, hi, d0, n)
    assert n1 == best_split(t1 - lo, hi - t2, d0f, n - nu, it)
    if case == "tie_two_cells":
        assert (n1, nu, n2) == (1, 4, 2)
        assert np.allclose(m.x, [0, 4000, 4500, 5000, 5500, 6000, 6500, 10000],
                           rtol=0, atol=1e-9)
    else:
        assert (n1, nu, n2) == (4, 4, 1)
        assert abs((m.x[-1] - m.x[-2]) - 300.0) <= 1e-9


def test_i_type_2_second_region_of_two_cells(prog, tmp_path):
    """The start region of test_i_type_2_exact_start_region (4 cells) with Nx 14: the
    second region of 2000 m takes 2 cells, 125 and 1875 (ratio 2000/125 - 1 = 15)."""
    r, m = build(prog, tmp_path, flat(
        x={"Nx": 14, "x0": 0.0, "x1": 3369.0, "x_trans1": 369.0, "x_trans2": 1369.0,
           "dx0": 125.0, "dx1": 64.0, "i_type_x": 2}))
    n1, nu, n2, d0f = given_three_zones(m.x, 0.0, 369.0, 1369.0, 3369.0, 125.0, 14)
    assert (n1, nu, n2) == (4, 8, 2)
    assert np.allclose(np.diff(m.x[-3:]), [125.0, 1875.0], rtol=1e-12)


def test_i_type_2_start_count_with_dx1_near_dx0(prog, tmp_path):
    """dx1 = 0.1999999999999 against dx0 0.2 over L1 = 3.5: m = 1 + ln(1 + v)/ln(1 + u),
    v = (dx0-dx1)/dx1, u = (dx0-dx1)/(L1-dx0), is 17.5000000000044 (the start region
    18 cells); the quotient ln(dx0/dx1)/ln(r) of the rounded ratios gives 17.44."""
    lo, t1, t2, hi, d0, d1, n = 0.0, 3.5, 5.5, 9.5, 0.2, 0.1999999999999, 48
    v, u = (d0 - d1) / d1, (d0 - d1) / (t1 - lo - d0)
    m_exact = 1.0 + math.log1p(v) / math.log1p(u)
    m_naive = 1.0 + math.log(d0 / d1) / math.log((t1 - lo - d1) / (t1 - lo - d0))
    assert int(math.floor(m_exact + 0.5)) == 18 and int(math.floor(m_naive + 0.5)) == 17
    r, m = build(prog, tmp_path, flat(
        x={"Nx": n, "x0": lo, "x1": hi, "x_trans1": t1, "x_trans2": t2, "dx0": d0,
           "dx1": d1, "i_type_x": 2}))
    n1, nu, n2, d0f = given_three_zones(m.x, lo, t1, t2, hi, d0, n)
    assert (n1, nu, n2) == (18, 10, 20)


def test_given_count_region_of_a_large_ratio(prog, tmp_path):
    """Five cells over 5000 km from dx0 500 (L/dx0 = 1e4, ratio 9.73): the ratio is the
    root of 500 (s^5 - 1)/(s - 1) = 5e6, and the line ends on x1."""
    r, m = build(prog, tmp_path, flat(
        x={"Nx": 9, "x0": 0.0, "x1": 5002000.0, "x_trans1": 0.0, "x_trans2": 2000.0,
           "dx0": 500.0, "i_type_x": 1}))
    assert "did not converge" not in r.out
    n1, nu, n2, d0f = given_three_zones(m.x, 0.0, 0.0, 2000.0, 5002000.0, 500.0, 9)
    assert (n1, nu, n2) == (0, 4, 5)
    s = rate(5.0e6, 500.0, 5)
    assert np.allclose(np.diff(m.x[4:]), 500.0 * s ** np.arange(5), rtol=1e-9)


def test_two_cell_zone_from_both_end_spacings(prog, tmp_path):
    """dx1 = dx2 = 500 on 0 .. 4 km (8 cells), then 4 .. 8 km between 500 and 3900:
    ceil(ln(3900/500)/ln(3500/100)) + 1 = 2 cells, 500 and 3500 (ratio L/d - 1 = 7)."""
    q = math.log(3900.0 / 500.0) / math.log(3500.0 / 100.0)
    assert int(math.ceil(q)) + 1 == 2
    r, m = build(prog, tmp_path, flat(
        x={"x0": 0.0, "x1": 8000.0, "x_trans1": 4000.0, "dx1": 500.0, "dx2": 500.0,
           "dx3": 3900.0, "i_sdx1": 0, "i_sdx2": 1}))
    check_line(m.x, 0, 8000, 10)
    assert np.allclose(np.diff(m.x), [500.0] * 9 + [3500.0], rtol=1e-12)


def test_i_fac_leaves_a_zone_two_cells(prog, tmp_path):
    """Zone 1 of 310 m contracting to dx0 100 at sfx_max 1.1 (3 cells), 80 uniform
    cells, x_trans2 = x1: 83 cells rounded by i_fac_x 41 to 82, zone 1 refitted to 2
    cells from its fine end, 100 and 210 (ratio 310/100 - 1)."""
    assert n_stretch(310.0, 100.0, 1.1) == 3 and i_fac_round(83, 41) == 82
    r, m = build(prog, tmp_path, flat(
        x={"x0": -310.0, "x1": 8000.0, "x_trans1": 0.0, "x_trans2": 8000.0,
           "dx0": 100.0, "sfx_max": 1.1, "i_fac_x": 41}))
    check_line(m.x, -310, 8000, 82)
    assert np.allclose(np.diff(m.x[:3]), [210.0, 100.0], rtol=1e-12)
    check_uniform(m.x, 2, 82, 100.0)


@pytest.mark.parametrize("layout", ["three_zones", "five_zones"])
def test_zero_length_zone_takes_no_cell(prog, tmp_path, layout):
    """three_zones: x_trans1 = x_trans2 = 5000 with dx0 500 at sfx_max 1.05: the two
    flanks meet at 5000, each ceil(ln(1 + 0.05*10)/ln 1.05) = 9 cells from 500.
    five_zones: x_trans2 = x_trans3 = 30000 (zone 3 of length 0) between two refined
    zones of 500: the line is the two uniform zones of 20 cells and the two flanks."""
    if layout == "three_zones":
        x = {"x0": 0.0, "x1": 10000.0, "x_trans1": 5000.0, "x_trans2": 5000.0,
             "dx0": 500.0, "sfx_max": 1.05}
        flanks, joints, sfm = (5000.0, 5000.0), (5000.0, 5000.0), 1.05
    else:
        x = {"x0": 0.0, "x1": 100000.0, "x_trans1": 20000.0, "x_trans2": 30000.0,
             "x_trans3": 30000.0, "x_trans4": 40000.0, "dx2": 500.0, "dx4": 500.0,
             "sfx_max": 1.04}
        flanks, joints, sfm = (20000.0, 60000.0), (20000.0, 40000.0), 1.04
    r, m = build(prog, tmp_path, flat(x=x))
    n1, n3 = (n_stretch(L, 500.0, sfm) for L in flanks)
    nu = 0 if layout == "three_zones" else 40
    check_line(m.x, x["x0"], x["x1"], n1 + nu + n3)
    k1, k2 = node_at(m.x, joints[0]), node_at(m.x, joints[1])
    assert (k1, k2) == (n1, n1 + nu)
    check_uniform(m.x, k1, k2, 500.0)
    s1, s3 = rate(flanks[0], 500.0, n1), rate(flanks[1], 500.0, n3)
    assert np.allclose(-np.diff(m.x[k1::-1]), 500.0 * s1 ** np.arange(n1), rtol=1e-9)
    assert np.allclose(np.diff(m.x[k2:]), 500.0 * s3 ** np.arange(n3), rtol=1e-9)


def test_whole_quotient_within_4_ulp_is_that_count(prog, tmp_path):
    """2.7/0.3 rounds to 9.000000000000002 (1 ulp above 9): the uniform zone takes 9
    cells of 0.3, not 10; a quotient 3.3e-8 above 9 takes the next count, 10."""
    assert 2.7 / 0.3 > 9.0 and (2.7 / 0.3 - 9.0) / 9.0 <= 4 * gc.EPS
    r, m = build(prog, tmp_path, flat(x={"x0": 0.0, "x1": 2.7, "dx0": 0.3}))
    check_line(m.x, 0, 2.7, 9)
    check_uniform(m.x, 0, 9, 0.3)
    r, m = build(prog, tmp_path, flat(x={"x0": 0.0, "x1": 2.7000001, "dx0": 0.3}),
                 name="above")
    check_line(m.x, 0, 2.7000001, 10)


def test_one_cell_zone_within_the_rate_passes_its_length_on(prog, tmp_path):
    """99 cells of 100 to x_trans1 9900, then a zone of 101 m expanding from 100 at
    sfx_max 1.02: the least count within the rate, ceil(ln(1 + 0.02*1.01)/ln 1.02) =
    2, would shrink from 100 (2*100 > 101), and one cell of 101 steps by 1.01 <= 1.02:
    the zone is that cell, and its right spacing is reported as 101."""
    assert n_stretch(101.0, 100.0, 1.02) == 2
    r, m = build(prog, tmp_path, flat(
        x={"x0": 0.0, "x1": 10001.0, "x_trans1": 9900.0, "dx1": 100.0, "dx2": 100.0,
           "i_sdx1": 0, "i_sdx2": 1}))
    check_line(m.x, 0, 10001, 100)
    assert np.allclose(np.diff(m.x), [100.0] * 99 + [101.0], rtol=1e-12)
    rep = r.out[r.out.index("zone  2"):]
    assert re.search(r"delta_right = +1\.0100E\+02", rep), rep[:300]


# ------------------------------------------------------------------ computed-count limits
def shrink_count(L, d, sf):
    """Cells of a zone of length L shrinking from d at the rate 1/sf (the zone shorter
    than d/(1 - 1/sf), the sum of every cell of that rate): the largest whole count at
    or below the real count ln(1 - L(1-1/sf)/d)/ln(1/sf) whose cells of d reach L; one
    cell where none does and d/L lies within 1 .. sf; None (refused) otherwise.  A real
    count within 1e-9 of a whole number (a length at the rate exactly) is that number."""
    s = 1.0 / sf
    q = math.log(1.0 - L * (1.0 - s) / d) / math.log(s)
    n = round(q) if abs(q - round(q)) <= 1e-9 else int(math.floor(q))
    if n >= 1 and n * d >= L * (1.0 - 1e-12):
        return n
    if L * (1.0 - 1e-12) <= d <= sf * L * (1.0 + 1e-12):
        return 1
    return None


def lowered_count(L, d):
    """Cells of a zone of length L at or beyond that sum: the rate 1 - d/(2L), whose
    n cells from d would sum to L when 1/2 = (1 - d/(2L))**n."""
    return int(math.ceil(math.log(0.5) / math.log(1.0 - d / (2.0 * L))))


def ends_count(L, dl, dr):
    """Cells of a zone of length L between the known end spacings dl and dr: the real
    count 1 + ln(dr/dl)/ln((L-dl)/(L-dr)), up where the cells grow, down where they
    shrink; None (the zone is refused) where n cells of dl would reverse that (n*dl
    above L growing, below it shrinking)."""
    q = math.log(dr / dl) / math.log((L - dl) / (L - dr))
    grow = dl < dr
    n = (math.ceil(q) if grow else math.floor(q)) + 1
    if (n * dl > L) if grow else (n * dl < L):
        return None
    return n


def test_two_end_spacings_refuse_a_count_that_reverses(prog, tmp_path):
    """100 to 100.5 over 995 m: the real count 1 + ln(1.005)/ln(895/894.5) = 9.93 rounds
    up to 10 where the cells grow, but 10 cells of 100 exceed 995 (they would shrink);
    the zone is refused (9 cells, refit from 100, would end above 100.5)."""
    q = 1.0 + math.log(1.005) / math.log(895.0 / 894.5)
    assert 9.0 < q < 10.0 and ends_count(995.0, 100.0, 100.5) is None
    r = gc.run(prog, tmp_path / "run", flat(x={"x0": 0.0, "x1": 995.0, "dx1": 100.0,
                                               "dx2": 100.5}))
    assert r.rc == 1 and re.search(
        r"zone 1 of the x axis \(length +9\.9500E\+02\) cannot grow from its end "
        r"spacing +1\.0000E\+02 to +1\.0050E\+02 in a whole number of cells: its count "
        r"10 makes the cells shrink from the first", r.out), r.out[-2000:]


#: the bridge between two refined zones of 500 m: the first core 10 .. 20 km, the
#: bridge 20 km .. 20 km + L (zone 3, held as two halves cut at its midpoint), the
#: second core 20 km + L .. 30 km + L, at sfx_max 1.04
def bridge(L):
    return {"x0": 0.0, "x1": 40000.0 + L, "x_trans1": 10000.0, "x_trans2": 20000.0,
            "x_trans3": 20000.0 + L, "x_trans4": 30000.0 + L, "dx2": 500.0,
            "dx4": 500.0, "sfx_max": 1.04}


def half_admitted(H, d, s):
    """Whether cells growing from d at a ratio within s span the half H: one cell with
    H/d within 1 .. s, or n >= 2 cells with n*d <= H <= d (s^n - 1)/(s - 1) (n cells of
    d at least, at the ratio s at most), each within 1e-12 of H."""
    t = 1e-12 * H
    if d - t <= H <= s * d + t:
        return True
    n = 2
    while n * d <= H + t:
        if H <= d * (s ** n - 1.0) / (s - 1.0) + t:
            return True
        n += 1
    return False


def bridge_cells(m, L):
    k0, km, k1 = (node_at(m.x, v) for v in (20000.0, 20000.0 + L / 2.0, 20000.0 + L))
    dd = np.diff(m.x)
    return dd[k0:km], dd[km:k1]


@pytest.mark.parametrize("k", range(2, 41))
def test_bridge_builds_for_every_length_its_halves_admit(prog, tmp_path, k):
    """A bridge of k cells of 500 m between two refined zones of 500 m with the default
    directions: where cells growing from 500 at most at 1.04 span its half, the axis
    builds with a node at the midpoint, the bridge symmetric about it (the second half
    the first reversed, to 1e-9), the cells of the first half not shrinking and those of
    the second not growing, and every ratio of the axis within 1.04.  Elsewhere the
    first half is refused by its rate rule, a limit of the design: the bridge is built
    as two halves that meet at its midpoint (the virtual boundary), so a half that no
    whole count of cells growing from 500 within 1.04 spans is refused, an odd count of
    cells of 500 among them."""
    L = 500.0 * k
    text = flat(x=bridge(L))
    if not half_admitted(L / 2.0, 500.0, 1.04):
        r = gc.run(prog, tmp_path / "run", text)
        assert r.rc == 1 and re.search(
            r"zone 3 \(up to its midpoint\) of the x axis \(length +[0-9.E+]+\) cannot "
            r"grow from its spacing +5\.0000E\+02 at a rate of at most sfx_max", r.out), \
            r.out[-2000:]
        return
    r, m = build(prog, tmp_path, text)
    first, second = bridge_cells(m, L)
    assert np.allclose(second, first[::-1], rtol=1e-9, atol=0.0), (first, second)
    assert np.all(np.diff(first) >= -1e-9 * first.max()), first
    assert np.all(np.diff(second) <= 1e-9 * second.max()), second
    assert max_ratio(m.x) <= 1.04 * (1.0 + 1e-9), max_ratio(m.x)


def test_bridge_whose_real_count_is_whole_takes_that_count(prog, tmp_path):
    """A bridge of 29 cells of 500 m at sfx_max 1.02: its first half, 7250 m, grows from
    500 in 13 cells of the ratio r of a geometric sum of 7250, and the second half,
    from that last cell back to 500 over 7250 m, has the real count
    1 + ln(500/c)/ln((7250 - c)/(7250 - 500)) = 13 exactly in exact arithmetic (the
    first half reversed): to its rounding it takes 13, not 12, so the bridge is
    symmetric and every ratio stays within 1.02."""
    L, d, s = 14500.0, 500.0, 1.02
    n = n_stretch(L / 2.0, d, s)
    c = d * rate(L / 2.0, d, n) ** (n - 1)
    q = 1.0 + math.log(d / c) / math.log((L / 2.0 - c) / (L / 2.0 - d))
    assert n == 13 and abs(q - 13.0) < 1e-9, (n, q)
    deck = dict(bridge(L), sfx_max=s)
    r, m = build(prog, tmp_path, flat(x=deck))
    first, second = bridge_cells(m, L)
    assert len(first) == len(second) == 13, (len(first), len(second))
    assert np.allclose(second, first[::-1], rtol=1e-9, atol=0.0), (first, second)
    assert max_ratio(m.x) <= s * (1.0 + 1e-9), max_ratio(m.x)


@pytest.mark.parametrize("side", ["left", "right"])
def test_a_zone_the_length_of_its_larger_spacing_is_one_cell_either_way(prog, tmp_path,
                                                                     side):
    """A zone of 1000 m between the spacings 1000 and 1 builds one cell of 1000 m
    whichever end holds the larger: x 0 .. 1040 with the zone first (dx1 1000, dx2 1)
    and its reflection, x -1040 .. 0 with the zone last (dx2 1, dx3 1000); the other
    zone is uniform at 1."""
    if side == "left":
        x = {"x0": 0.0, "x1": 1040.0, "x_trans1": 1000.0, "dx1": 1000.0, "dx2": 1.0,
             "i_sdx2": 0}
        k0, k1 = 0.0, 1000.0
    else:
        x = {"x0": -1040.0, "x1": 0.0, "x_trans1": -1000.0, "dx2": 1.0, "dx3": 1000.0,
             "i_sdx1": 0}
        k0, k1 = -1000.0, 0.0
    r, m = build(prog, tmp_path, flat(x=x))
    check_line(m.x, x["x0"], x["x1"], 41)
    assert node_at(m.x, k1) - node_at(m.x, k0) == 1


def test_a_zone_longer_than_its_larger_spacing_by_its_rounding_keeps_its_count(
        prog, tmp_path):
    """A zone of 1000 m from dx1 = 1000 - 1.5e-12 to dx2 = 1e-12 is longer than dx1 by
    less than its rounding, 4 eps (1000 + 1000) = 1.8e-12: it is not the one-cell zone
    (that zone lies at or below its larger spacing), and its real count
    1 + ln(dr/dl)/ln((L - dl)/(L - dr)) = 2.27, rounded down where the cells shrink,
    gives 2 cells, the first of dx1."""
    dl, dr = 999.9999999999985, 1.0e-12
    q = 1.0 + math.log(dr / dl) / math.log((1000.0 - dl) / (1000.0 - dr))
    assert 2.0 < q < 3.0, q
    r, m = build(prog, tmp_path, flat(x={"x0": 0.0, "x_trans1": 1000.0, "x1": 2000.0,
                                         "dx1": dl, "dx2": dr, "i_sdx2": 1,
                                         "sfx_max": 1.5}))
    assert node_at(m.x, 1000.0) == 2
    assert abs(m.x[1] - dl) <= 1e-9, m.x[:3]


@pytest.mark.parametrize("case", ["from_d0", "from_a_refit", "stated_direction"])
def test_a_stretched_zone_with_two_equal_known_spacings_is_uniform(prog, tmp_path, case):
    """A stretched zone reached with two equal known end spacings takes the direction
    0 from them, whatever its direction states or the layout defaults, and builds as a
    uniform zone: its length over the spacing, the nearest whole number within the
    rounding, else rounded up.  Zone 1 of three (default -1) between dx1 100 and the
    core's dx0 100 over 2000 m: 20 cells of 100.  Zone 2 stated expanding after a zone
    1 of 2.7 m at 0.3 that passes on 2.7/9 = 0.30000000000000004, one ulp from dx3 0.3
    ((10 - dl)/(10 - dr) is exactly 1): ceil(10/0.30000000000000004) = 34 cells.  Zone 5
    of five stated expanding (i_sdx5 1) between the spacing that the stretch solve of
    zone 4 sets (2000 m growing from dx4 400 at most at 1.05 takes
    ceil(ln 1.25/ln 1.05) = 5 cells, of ratio 1: 400) and dx6 400 over 2000 m: 5
    cells of 400."""
    if case == "from_d0":
        x = {"x0": 0.0, "x1": 10000.0, "x_trans1": 2000.0, "x_trans2": 8000.0,
             "dx0": 100.0, "dx1": 100.0}
        k0, k1, n = 0.0, 2000.0, 20
    elif case == "from_a_refit":
        x = {"x0": 0.0, "x_trans1": 2.7, "x1": 12.7, "dx1": 0.3, "i_sdx1": 0,
             "dx3": 0.3, "i_sdx2": 1}
        k0, k1, n = 2.7, 12.7, int(math.ceil(10.0 / (2.7 / 9.0)))
    else:
        assert n_stretch(2000.0, 400.0, 1.05) == 5
        x = {"x0": 0.0, "x1": 12000.0, "x_trans1": 2000.0, "x_trans2": 4000.0,
             "x_trans3": 8000.0, "x_trans4": 10000.0, "dx3": 400.0, "dx4": 400.0,
             "dx6": 400.0, "i_sdx4": 1, "i_sdx5": 1, "sfx_max": 1.05}
        k0, k1, n = 10000.0, 12000.0, 5
    r, m = build(prog, tmp_path, flat(x=x))
    a, b = node_at(m.x, k0), node_at(m.x, k1)
    assert b - a == n, (b - a, n)
    check_uniform(m.x, a, b, (k1 - k0) / n)


@pytest.mark.parametrize("L,n", [(1000.0, 1), (1010.0, 1), (3000.0, 3), (10000.0, 9)])
def test_bridge_mirrors_its_first_half(prog, tmp_path, L, n):
    """Bridges whose second half was refused before its direction came from its end
    spacings: two cells of 500 (each half one cell of 500, the second uniform), halves
    of one cell of 505 (the second half the length of its first spacing), three cells a
    half (500 m cells, the second half uniform), and 10 km (9 cells growing from 500,
    their real count back 9 to rounding, floored to 8 before): the second half is the
    first reversed, to 1e-9, and every ratio of the axis lies within 1.04."""
    r, m = build(prog, tmp_path, flat(x=bridge(L)))
    first, second = bridge_cells(m, L)
    assert len(first) == len(second) == n, (first, second)
    assert np.allclose(second, first[::-1], rtol=1e-9, atol=0.0), (first, second)
    assert max_ratio(m.x) <= 1.04 * (1.0 + 1e-9), max_ratio(m.x)


@pytest.mark.parametrize("case", ["one_zone_5100", "one_zone_51", "two_zones_sf_1_25"])
def test_shrinking_zone_at_its_limit_length_takes_the_lowered_rate(prog, tmp_path, case):
    """A zone shrinking from its stated top spacing d whose length L equals d/(1 - 1/sf),
    the sum of every cell of the rate 1/sf (5100 from 100 and 51 from 1 at the default
    1.02; 5 from 1 at 1.25, a zone 1 of two): 1/sf and 1 - d/L round to one double, so
    the zone holds no count at that rate; it takes the lowered rate 1 - d/(2L) with
    its warning, ceil(ln(1/2)/ln(1 - d/(2L))) cells (71, 71, 7), the cell at its top d
    and the cells geometric."""
    if case == "two_zones_sf_1_25":
        L, d, n_up = 5.0, 1.0, 5
        z = {"z0": 0.0, "z_trans1": 5.0, "z1": 10.0, "dz2": 1.0, "i_sdz1": 1,
             "i_sdz2": 0, "sfz_max": 1.25}
    else:
        L, d, n_up = (5100.0, 100.0, 0) if case == "one_zone_5100" else (51.0, 1.0, 0)
        z = {"z0": 0.0, "z1": L, "dz2": d, "i_sdz1": 1}
    sf = z.get("sfz_max", 1.02)
    assert 1.0 / sf == (L / d - 1.0) / (L / d)          # the limit length, in double
    r, m = build(prog, tmp_path, flat(z=z))
    assert "stretching rate reduced" in r.out, r.out[-2000:]
    n = lowered_count(L, d)
    assert n == {"one_zone_5100": 71, "one_zone_51": 71, "two_zones_sf_1_25": 7}[case]
    check_line(m.z, 0.0, z["z1"], n + n_up)
    cells = np.diff(m.z[:n + 1])[::-1]                 # from the top of the zone down
    check_geometric(cells, d)
    assert np.allclose(cells, d * rate(L, d, n) ** np.arange(n), rtol=1e-9)
    if n_up:
        check_uniform(m.z, n, n + n_up, d)


@pytest.mark.parametrize("i_fac", [0, 8])
def test_shrinking_zone_keeps_its_stated_spacing_through_i_fac(prog, tmp_path, i_fac):
    """z: zone 1 of 490 m shrinking down from dz2 100 at sfz_max 1.25 (shorter than its
    limit 500: floor(ln(0.02)/ln(0.8)) = 17 cells), 10 uniform cells, zone 3 of 1510 m
    growing from 100 (8 cells): 35 cells; i_fac_z 8 takes three away, one from zone 1
    and two from zone 3, the last stretched zone, which takes the remainder (32).  Each
    stretched zone keeps the spacing it was built from, 100 at z_trans1 and z_trans2,
    its cells geometric away from it."""
    n1, n3 = shrink_count(490.0, 100.0, 1.25), n_stretch(1510.0, 100.0, 1.25)
    assert (n1, n3) == (17, 8)
    if i_fac:
        assert i_fac_round(n1 + 10 + n3, i_fac) == 32
        n1, n3 = n1 - 1, n3 - 2
    z = {"z0": 0.0, "z_trans1": 490.0, "z_trans2": 1490.0, "z1": 3000.0, "dz2": 100.0,
         "i_sdz1": 1, "sfz_max": 1.25}
    if i_fac:
        z["i_fac_z"] = i_fac
    r, m = build(prog, tmp_path, flat(z=z))
    check_line(m.z, 0.0, 3000.0, n1 + 10 + n3)
    k1, k2 = node_at(m.z, 490.0), node_at(m.z, 1490.0)
    assert (k1, k2) == (n1, n1 + 10)
    check_uniform(m.z, k1, k2, 100.0)
    down = np.diff(m.z[:k1 + 1])[::-1]
    check_geometric(down, 100.0)
    assert np.allclose(down, 100.0 * rate(490.0, 100.0, n1) ** np.arange(n1), rtol=1e-9)
    up = np.diff(m.z[k2:])
    check_geometric(up, 100.0)
    assert np.allclose(up, 100.0 * rate(1510.0, 100.0, n3) ** np.arange(n3), rtol=1e-9)


@pytest.mark.parametrize("L,sf,n", [(200.0, 1.02, 2), (300.0, 1.02, 3),
                                    (490.0, 1.25, 17), (250.0, 1.25, 3),
                                    (244.0, 1.25, 3), (100.0, 1.02, 1), (99.0, 1.02, 1),
                                    (50.0, 2.0, 1)])
def test_shrinking_zone_takes_the_largest_count_within_the_rate(prog, tmp_path, L, sf,
                                                                 n):
    """z: zone 1 of length L shrinking down to z0 from dz2 100 at z_trans1 (shorter than
    its limit 100/(1 - 1/sf)), then 10 uniform cells of 100.  The zone takes the
    largest count at or below its real count whose cells of 100 reach L (200 at 1.02:
    2.02, two cells of 100; 490 at 1.25: 17.5, 17 cells; 250 at 1.25: 3.1, three;
    244 at 1.25, 100 + 80 + 64, the three cells of the rate exactly, its real count 3
    to the rounding of its logarithms), or
    one cell where none does and 100/L lies within 1 .. sf (100 and 99 at 1.02, 50 at
    2); its top cell is 100 and every adjacent ratio stays within sf."""
    assert shrink_count(L, 100.0, sf) == n
    r, m = build(prog, tmp_path, flat(
        z={"z0": 0.0, "z_trans1": L, "z1": L + 1000.0, "dz2": 100.0, "i_sdz1": 1,
           "i_sdz2": 0, "sfz_max": sf}))
    check_line(m.z, 0.0, L + 1000.0, n + 10)
    assert node_at(m.z, L) == n
    check_uniform(m.z, n, n + 10, 100.0)
    down = np.diff(m.z[:n + 1])[::-1]                  # from the top of the zone down
    if n == 1:
        assert abs(down[0] - L) <= 1e-9 * L
    else:
        check_geometric(down, 100.0)
        assert np.allclose(down, 100.0 * rate(L, 100.0, n) ** np.arange(n), rtol=1e-9)
    assert max_ratio(m.z) <= sf * (1 + 1e-9)


def test_direction_holds_to_the_rounding_of_far_coordinates(prog, tmp_path):
    """x0 10000.1, x_trans1 10000.2, x1 10000.4, dx1 0.1: zone 1 is one cell and passes
    its length on, d = 0.1000000000003638; zone 2, of length L = 0.1999999999989086,
    grows from it at 1.02 in ceil(1.98) = 2 cells, and 2 d exceeds L by 1.8e-12, the
    rounding of two coordinates near 1e4: within 4 eps (L + max|b|) = 8.9e-12, though
    not within 4 eps L, so the zone is 2 cells of d to that rounding."""
    b0, t1, b1 = 10000.1, 10000.2, 10000.4
    d, L = t1 - b0, b1 - t1
    assert n_stretch(L, d, 1.02) == 2
    assert 4 * gc.EPS * L < 2 * d - L <= 4 * gc.EPS * (L + b1)
    r, m = build(prog, tmp_path, flat(
        x={"x0": b0, "x1": b1, "x_trans1": t1, "dx1": 0.1, "i_sdx1": 0,
           "i_sdx2": 1}))
    check_line(m.x, b0, b1, 3)
    assert np.allclose(np.diff(m.x), 0.1, rtol=1e-9), np.diff(m.x)


def test_whole_quotient_far_from_zero_is_that_count(prog, tmp_path):
    """x0 10000.1, x1 10001.2, dx0 0.1: the length 1.1 of two coordinates near 1e4
    carries their rounding, eps 1e4, so q = 11.0000000000036; 4 eps (q + max|b|/d0)
    = 8.9e-11 holds it, and the zone is 11 cells, not 12."""
    lo, hi, d = 10000.1, 10001.2, 0.1
    q = (hi - lo) / d
    assert abs(q - 11.0) > 4 * gc.EPS * q
    assert abs(q - 11.0) <= 4 * gc.EPS * (q + max(abs(lo), abs(hi)) / d)
    r, m = build(prog, tmp_path, flat(x={"x0": lo, "x1": hi, "dx0": d}))
    assert "dx changed" not in r.out
    check_line(m.x, lo, hi, 11)
    check_uniform(m.x, 0, 11, (hi - lo) / 11)


def test_count_times_d0_fits_the_extent_to_the_rounding_of_far_coordinates(prog, tmp_path):
    """Nx 10, x0 100000000.4, x1 100001000.1, dx0 99.97: 10 cells of 99.97 make
    999.7, the extent of the two coordinates near 1e8 999.6999999880791; they differ
    by 1.2e-8, within 4 eps (L + max|b|) = 8.9e-8, so the axis is the one uniform
    zone of 10 cells, not refused as d<a>0 too large."""
    lo, hi, d0, n = 100000000.4, 100001000.1, 99.97, 10
    assert d0 * n - 1.0e-8 > hi - lo
    assert abs((hi - lo) - d0 * n) <= 4 * gc.EPS * ((hi - lo) + hi)
    r, m = build(prog, tmp_path, flat(x={"Nx": n, "x0": lo, "x1": hi, "dx0": d0}))
    check_line(m.x, lo, hi, n)
    check_uniform(m.x, 0, n, (hi - lo) / n)


def test_passed_on_spacing_rounds_by_the_spacings(prog, tmp_path):
    """Five zones, dx2 100 and dx4 150 at sfx_max 1.5: zone 3 (15000 .. 15400) is cut
    at 15200; its first half grows from 100 in ceil(ln 2/ln 1.5) = 2 cells of 100, and
    the second, from that 100 to 150 over 200 m, grows, so its count is rounded up:
    ceil(ln 1.5/ln 2) + 1 = 2 cells of 100 (one cell of 200 would step by 2 from 100).
    Every adjacent ratio of the line stays within 1.5."""
    sfm, d2, d4 = 1.5, 100.0, 150.0
    n3a = n_stretch(200.0, d2, sfm)
    n3b = ends_count(200.0, d2 * rate(200.0, d2, n3a) ** (n3a - 1), d4)
    assert (n3a, n3b) == (2, 2)
    n1, n4 = n_stretch(10000.0, d2, sfm), int(math.ceil(4600.0 / d4))
    d4f = 4600.0 / n4
    n5 = n_stretch(10000.0, d4f, sfm)
    r, m = build(prog, tmp_path, flat(
        x={"x0": 0.0, "x_trans1": 10000.0, "x_trans2": 15000.0, "x_trans3": 15400.0,
           "x_trans4": 20000.0, "x1": 30000.0, "dx2": d2, "dx4": d4, "sfx_max": sfm}))
    n = n1 + 50 + n3a + n3b + n4 + n5
    check_line(m.x, 0.0, 30000.0, n)
    k = node_at(m.x, 15000.0)
    assert k == n1 + 50
    assert np.allclose(m.x[k:k + 5], [15000.0, 15100.0, 15200.0, 15300.0, 15400.0],
                       rtol=0, atol=1e-9)
    check_uniform(m.x, k + 4, k + 4 + n4, d4f)
    assert max_ratio(m.x) <= sfm * (1 + 1e-9)


# ------------------------------------------------------------------ the files
FORMS = {
    "computed": dict(
        x={"x0": -50000.0, "x1": 50000.0, "x_trans1": -10000.0, "x_trans2": 10000.0,
           "dx0": 500.0, "sfx_max": 1.05},
        y={"Ny": 4, "y0": 0.0, "y1": 2000.0},
        z={"z0": 0.0, "z1": 40000.0, "z_trans1": 0.0, "z_trans2": 10000.0,
           "dz0": 250.0, "sfz_max": 1.04}),
    "given": dict(
        x={"Nx": 64, "x0": -24000.0, "x1": 32000.0, "x_trans1": -8000.0,
           "x_trans2": 8000.0, "dx0": 500.0, "i_type_x": 0},
        y={"Ny": 1, "y0": -500.0, "y1": 500.0},
        z={"Nz": 48, "z0": 0.0, "z1": 28000.0, "z_trans1": 8000.0,
           "z_trans2": 16000.0, "dz0": 250.0, "i_type_z": 1}),
    "zones": dict(
        x={"x0": 0.0, "x1": 40000.0, "x_trans1": 10000.0, "dx1": 500.0, "dx2": 500.0,
           "i_sdx1": 0, "i_sdx2": 1, "sfx_max": 1.05},
        z={"Nz": 8, "z0": 0.0, "z1": 4000.0}),
}


@pytest.mark.parametrize("form", sorted(FORMS))
def test_point_listings_hold_every_node_and_its_signed_ratio(prog, tmp_path, form):
    r, m = build(prog, tmp_path, flat(**FORMS[form]))
    for a, c in zip(AXES, (m.x, m.y, m.z)):
        rows = gc.listing(os.path.join(r.dir, a + "_points.out"))
        assert [row[0] for row in rows] == list(range(1, len(c) + 1))
        got = np.array([row[1] for row in rows])
        assert np.allclose(got, c, rtol=6e-5, atol=6e-5 * abs(c[-1] - c[0]))
        d = np.diff(c)
        assert np.allclose([row[2] for row in rows[1:]], d, rtol=6e-5)
        n = len(d)
        for i, row in enumerate(rows):
            if n == 1:
                assert row[3] == 1.0
                continue
            ii = min(max(i, 1), n - 1)
            ratio = d[ii] / d[ii - 1]
            want = ratio if ratio >= 0.9999 else -1.0 / ratio
            assert abs(row[3] - want) <= 6e-6, (a, i + 1, row[3], want)
            assert abs(row[3]) >= 0.9999


@pytest.mark.parametrize("form", sorted(FORMS))
def test_report_carries_what_parse_stretching_reads(prog, tmp_path, form):
    r, m = build(prog, tmp_path, flat(**FORMS[form]))
    lines = r.out.splitlines()
    seen = {}
    axis = None
    for ln in lines:
        mm = ps.DIR_RE.match(ln)
        if mm:
            axis = mm.group(1)
            seen[axis] = 0
        elif axis and (ps.SF_RE.search(ln) or ps.ZONE_RE.search(ln)):
            seen[axis] += 1
    assert sorted(seen) == list(AXES) and all(seen.values()), seen
    mm = ps.COUNT_RE.search(r.out)
    assert mm and tuple(int(v) for v in mm.groups()) == (m.nx, m.ny, m.nz)
    assert (m.nx, m.ny, m.nz) == (len(m.x) - 1, len(m.y) - 1, len(m.z) - 1)


def test_header_record_reads_back_with_the_counts(prog, tmp_path):
    """A Cartesian mesh opens with the generation-1 record (159 bytes, n_fit 0,
    zero georeference), the node lines after it."""
    r = gc.run(prog, tmp_path / "hdr", flat(
        x={"Nx": 24, "x0": 0.0, "x1": 24000.0},
        y={"Ny": 1, "y0": -500.0, "y1": 500.0},
        z={"Nz": 12, "z0": 0.0, "z1": 12000.0}))
    assert r.rc == 0, r.out
    assert re.search(r"grid\.dat header: generation 1 \(\s*159\s*bytes; no "
                     r"georeference, n_fit 0\)", r.out), r.out[-2000:]
    p = os.path.join(r.dir, "grid.dat")
    with open(p, "rb") as f:                        # the record the writers compose
        assert f.read(gc.grid_io.HEADER_LEN) == gc.grid_io.header_record(24, 1, 12)
    m = gc.grid_io.read_mesh(p)                     # the counts from the header alone
    assert (m.nx, m.ny, m.nz, m.generation) == (24, 1, 12, 1)
    assert m.header_len == gc.grid_io.HEADER_LEN
    assert os.path.getsize(p) == m.header_len + 8 * (25 + 2 + 13)
    geo = gc.grid_io.geo_from_header(m.header)
    assert geo["n_fit"] == 0 and "R_earth" not in geo, geo
    assert all(geo[k] == 0 for k in ("lon_ref", "lat_ref", "x_ref", "y_ref")), geo
    assert np.array_equal(m.x, np.linspace(0.0, 24000.0, 25))


def test_grid_params_echo_and_the_input_is_unchanged(prog, tmp_path):
    text = flat(**FORMS["computed"])
    r = gc.run(prog, tmp_path / "run", text)
    assert r.rc == 0, r.out
    with open(os.path.join(r.dir, "grid.inp")) as f:
        assert f.read() == text
    p = gc.params(os.path.join(r.dir, "grid_params.out"))
    nx, ny, nz = gc.counts(r)
    stated = {"x0": -50000.0, "x1": 50000.0, "dx0": 500.0, "sfx_max": 1.05,
              "Ny": 4, "z_trans1": 0.0, "dz0": 250.0}
    for k, v in stated.items():
        assert p[k][1] == () and float(p[k][0]) == v, (k, p[k])
    assert p["Nx"] == (p["Nx"][0], ("DEFAULT", "RESOLVED")) and float(p["Nx"][0]) == nx
    assert p["Nz"][1] == ("DEFAULT", "RESOLVED") and float(p["Nz"][0]) == nz
    assert p["sfy_max"][1] == ("DEFAULT",) and float(p["sfy_max"][0]) == 1.02
    assert p["i_grid"][1] == ("DEFAULT",) and float(p["i_grid"][0]) == 1
    for k in ("lon_ref", "gauss_height", "n_filt_x", "data_path"):
        assert k not in p, k


# ------------------------------------------------------------------ the magnitudes
# A stated value is 0 or of a magnitude within 2**-255 .. 2**255, the fourth root of
# the largest real over 16 and its reciprocal (grid_keys.f gkey_read()); a count of an
# axis is at most 999999, the largest the header of grid.dat stores in its wide form
# (grid_hdr.f grid_hdr_write()).  The refusals of the values outside are rows of
# test_gridgen_refusals.py.
CEIL = 2.0 ** 255
FLOOR = 2.0 ** -255
N_MAX = 999999


def test_stated_magnitudes_at_the_ceiling_are_admitted(prog, tmp_path):
    r, m = build(prog, tmp_path, flat(
        x={"Nx": 4, "x0": -CEIL, "x1": CEIL},
        y={"Ny": 1, "y0": -500.0, "y1": 500.0},
        z={"Nz": 4, "z0": 0.0, "z1": 4000.0}))
    check_line(m.x, -CEIL, CEIL, 4)
    check_uniform(m.x, 0, 4, CEIL / 2.0)
    assert "IEEE" not in r.out, r.out[-2000:]


@pytest.mark.parametrize("d", [1.0e-3, FLOOR])
def test_stretched_zone_from_a_small_spacing_builds_without_overflow(prog, tmp_path, d):
    """1000 km growing from d at 1.02 (849 cells from 1 mm; 9426 from the floor): the
    stretch solve leaves its iteration before a power of its ratio overflows
    (st_fact.f st_fact()), so the build signals no floating-point exception.  The last node
    carries the rounding of the solved ratio raised to the count, to 1e-9 here."""
    L = 1.0e6
    r, m = build(prog, tmp_path, flat(
        x={"x0": 0.0, "x1": L, "dx1": d, "i_sdx1": 1},
        y={"Ny": 1, "y0": -500.0, "y1": 500.0},
        z={"Nz": 4, "z0": 0.0, "z1": 4000.0}))
    n = n_stretch(L, d, 1.02)
    assert len(m.x) == n + 1 and m.x[0] == 0.0 and abs(m.x[-1] - L) <= 1e-9 * L
    assert np.all(np.diff(m.x) > 0.0)
    assert abs((m.x[1] - m.x[0]) - d) <= 1e-9 * d, (m.x[1] - m.x[0], d)
    assert max_ratio(m.x) <= 1.02 * (1.0 + 1e-9), max_ratio(m.x)
    assert "IEEE" not in r.out, r.out[-2000:]


def milestone_listing(a, ci, c):
    """The point listing of node line c in the milestone's form: its header line, then one
    row per node in (i5,3x,1p,2e12.4,0p,f10.5): index, coordinate, spacing (row 1 the
    spacing extrapolated back, (c2 - c1)**2/(c3 - c2)) and the ratio of the next spacing to
    the previous one at the clamped node, -1/ratio below 0.9999; a one-cell line its one
    spacing and ratio 1."""
    n = len(c) - 1
    out = ["#   %s         %s        Delta_%s     str_fact" % (ci, a, a)]
    for i in range(1, n + 2):
        if n == 1:
            d, q = c[1] - c[0], 1.0
        else:
            d = (c[1] - c[0]) ** 2 / (c[2] - c[1]) if i == 1 else c[i - 1] - c[i - 2]
            k = min(max(i, 2), n)
            q = (c[k] - c[k - 1]) / (c[k - 1] - c[k - 2])
            if q < 0.9999:
                q = -1.0 / q
        out.append("%5d   %12.4E%12.4E%10.5f" % (i, c[i - 1], d, q))
    return "\n".join(out) + "\n"


def test_point_listings_keep_the_milestones_fields(prog, tmp_path):
    """The three listings of a stretched x axis (growing, uniform and shrinking zones) and of
    y and z of one cell, byte for byte in the milestone's form, formed here from the node
    lines of grid.dat (grid_cartesian.f gcrt_points())."""
    r, m = build(prog, tmp_path, flat(
        x={"x0": 0.0, "x1": 12000.0, "x_trans1": 3000.0, "x_trans2": 9000.0, "dx2": 500.0,
           "sfx_max": 1.1}))
    for a, ci, c in (("x", "i", m.x), ("y", "j", m.y), ("z", "k", m.z)):
        with open(os.path.join(r.dir, a + "_points.out")) as f:
            assert f.read() == milestone_listing(a, ci, list(c)), a


def test_a_node_index_above_five_digits_stays_one_token(prog, tmp_path):
    """100000 cells of 1 m in x, y and z of one cell: the index of nodes 100000 and 100001
    fills the columns of i5 and extends into the three blank columns after it, leaving one
    blank before the coordinate, so every row reads as four tokens; node 99999 keeps the
    milestone's bytes."""
    r, _m = build(prog, tmp_path, flat(x={"x0": 0.0, "x1": 100000.0, "dx0": 1.0}))
    with open(os.path.join(r.dir, "x_points.out")) as f:
        rows = f.read().splitlines()[1:]
    assert len(rows) == 100001
    assert rows[99998] == "99999   %12.4E%12.4E%10.5f" % (99998.0, 1.0, 1.0), rows[99998]
    for i in (100000, 100001):
        assert rows[i - 1].startswith("%d  %12.4E" % (i, i - 1.0)), rows[i - 1]
    assert all(len(t.split()) == 4 for t in rows)
    assert [int(t.split(None, 1)[0]) for t in rows[-3:]] == [99999, 100000, 100001]
    os.remove(os.path.join(r.dir, "x_points.out"))
    os.remove(os.path.join(r.dir, "grid.dat"))


def test_count_at_the_limit_builds_and_prints_in_full(prog, tmp_path):
    """999999 cells of 1 m, the count limit: the count line, the zone line and the
    listing's last node index hold it, and grid.dat reads back with it."""
    r, m = build(prog, tmp_path, flat(
        x={"x0": 0.0, "x1": float(N_MAX), "dx0": 1.0},
        y={"Ny": 1, "y0": -500.0, "y1": 500.0},
        z={"Nz": 4, "z0": 0.0, "z1": 4000.0}))
    assert (m.nx, m.ny, m.nz) == (N_MAX, 1, 4)
    assert re.search(r"(?m)^Nx = %d     Ny =     1     Nz =     4$" % N_MAX, r.out)
    zl = [ln for ln in r.out.splitlines() if ps.ZONE_RE.search(ln)]
    assert len(zl) == 1 and "n_points = %d " % N_MAX in zl[0], zl
    with open(os.path.join(r.dir, "x_points.out"), "rb") as f:
        f.seek(-200, os.SEEK_END)
        last = f.read().decode().splitlines()[-1].split()
    assert int(last[0]) == N_MAX + 1 and abs(float(last[1]) - N_MAX) <= 1e-4 * N_MAX, last
    os.remove(os.path.join(r.dir, "x_points.out"))
    os.remove(os.path.join(r.dir, "grid.dat"))


def test_given_count_of_six_digits_prints_its_regions(prog, tmp_path):
    """A given count of 150000 with a uniform zone of 146000 cells of 1 m and two
    flanks of 7 km: the region line of the report holds each count (an earlier
    five-column field printed asterisks)."""
    r, m = build(prog, tmp_path, flat(
        x={"Nx": 150000, "x0": 0.0, "x_trans1": 7000.0, "x_trans2": 153000.0,
           "x1": 160000.0, "dx0": 1.0, "i_type_x": 1},
        y={"Ny": 1, "y0": -500.0, "y1": 500.0},
        z={"Nz": 4, "z0": 0.0, "z1": 4000.0}))
    mm = re.search(r"n_stretch1 =\s*(\d+)\s+n_uniform =\s*(\d+)\s+n_stretch2 =\s*(\d+)",
                   r.out)
    assert mm, r.out[-2000:]
    n1, nu, n2 = (int(v) for v in mm.groups())
    assert nu == 146000 and n1 + nu + n2 == 150000, (n1, nu, n2)
    assert "*" not in r.out, r.out[-2000:]


def test_a_large_admitted_rate_prints_in_full(prog, tmp_path):
    """Zone 3 of x on 2 m .. 1e9 m growing from 1 m at sfx_max 1e6 takes 3 cells of
    ratio r, 1 + r + r**2 = (1e9 - 2)/1: r = 31622.3, beyond the fixed-point fields of
    the console (f8.5) and the listing (f10.5).  Both print it in exponent form
    (grid_cartesian.f real_field()), so the console line and every listing row read
    back as numbers."""
    r, _m = build(prog, tmp_path, flat(
        x={"x0": 0.0, "x1": 1.0e9, "x_trans1": 1.0, "x_trans2": 2.0, "dx2": 1.0,
           "sfx_max": 1.0e6},
        y={"Ny": 1, "y0": -500.0, "y1": 500.0},
        z={"Nz": 4, "z0": 0.0, "z1": 4000.0}))
    want = (-1.0 + math.sqrt(1.0 + 4.0 * (1.0e9 - 3.0))) / 2.0
    assert "*" not in r.out, r.out[-2000:]
    zl = [float(ps.ZONE_RE.search(ln).group(1)) for ln in r.out.splitlines()
          if ps.ZONE_RE.search(ln)]
    assert len(zl) == 3 and abs(zl[2] - want) <= 1e-4 * want, zl
    with open(os.path.join(r.dir, "x_points.out")) as f:
        rows = [ln.split() for ln in f.read().splitlines()[1:]]
    assert [len(t) for t in rows] == [4] * 6, rows
    ratio = [float(t[3]) for t in rows]
    assert all(abs(v - want) <= 1e-4 * want for v in ratio[3:]), ratio


def test_point_listings_follow_the_node_line_rule(prog, tmp_path):
    """A zone of 5100 m less 1e-6 at 1e9 m shrinking from 100 at 1/1.02, just short of
    the length d/(1 - 1/1.02) = 5100 its cells cannot exceed: its last cells, set by the
    stretch solve (no key names them), fall to about 100*(1 - L/5100) = 2e-8, below the
    rounding of the coordinates there (1.2e-7), so the node-line rule refuses the line
    (grid_generation.f ggen_node_line()) before any listing is written, and no listing
    divides by a cell of zero length."""
    r = gc.run(prog, tmp_path / "run", flat(
        x={"x0": 1.0e9, "x1": 1000005099.999999, "dx1": 100.0, "i_sdx1": -1},
        y={"Ny": 1, "y0": -500.0, "y1": 500.0},
        z={"Nz": 4, "z0": 0.0, "z1": 4000.0}))
    assert r.rc == 1, r.out[-2000:]
    assert re.search(r"ERROR: grid_generation: the x node line is not strictly "
                     r"increasing at node \d+", r.out), r.out[-2000:]
    for a in AXES:
        assert not os.path.exists(os.path.join(r.dir, a + "_points.out")), a
    assert "IEEE" not in r.out, r.out[-2000:]
