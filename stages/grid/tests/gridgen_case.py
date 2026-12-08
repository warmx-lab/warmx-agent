"""gridgen_case.py - build grid_generation from the live source, run it on a grid.inp in a
temporary directory, and write the synthetic elevation data its readers take.

Recurring task: a test of the mesh program asserts what the program writes for an input
(grid.dat, the point listings, grid_params.out, its messages and exit status), so it
needs the program of the source in the tree, a run directory holding only what the test
wrote, and, for the elevation data set, data files in the readers' formats without the
site's data store:

  program(tmp_path_factory) -> path   grid_generation compiled from src/ (the objects of
                                      its line in src/dependencies.make, modules first);
                                      when no Fortran compiler is found ($FC, else
                                      gfortran on PATH): a failure under checks.sh on a
                                      site whose file names WARMX_MODULES, else a skip
                                      naming the reason
  run(prog, d, deck, args, files) -> Run
                                      the program in directory d on the deck text
  mesh(run) / listing(path) / params(path)
                                      grid.dat through the postprocess reader grid_io.py
                                      at the reported counts; a point listing; the
                                      grid_params.out echo
  write_raster(path, f, ...)          a custom raster terrain.dat (i_dat_type 2)
  write_tile(dir, kind, lat0, lon0, f, voids=...)
                                      one NASADEM or SRTM tile in its file layout
  fill(a), bilinear(...), geo(...), masks(...), blend(...)
                                      the intended rules, written here from the
                                      documented contract and never from the Fortran:
                                      the void fill, bilinear sampling, the georeference
                                      of a node, the taper masks and the edge blend

The program is compiled once per test module (about two seconds, one core) from the
sources the Makefile links, so a test reads the source in the tree, never a stale build;
the compile runs with bounds checking, so an index outside an array stops the run
instead of passing unseen.  Tile layouts (grid_topography.f gtop_srtm_product(),
gtop_read_tile()): integer(2) samples, longitude fastest, the first file row the north
edge; NASADEM '<n|s>NN<e|w>EEE.hgt' big-endian 3601 x 3601; SRTM
'<n|s>NN_<e|w>EEE_1arc_v3.bil' little-endian 3601 x 3601 (1801 columns at and beyond 50
degrees), '_3arc_v2.bil' 1201 x 1201; a sample below -30000 is a void.  The custom
raster is Nx_dat x Ny_dat native real(4) samples, longitude fastest from the south-west
sample (lon_min_dat, lat_min_dat) at the spacing delt_lon_dat/Nx_dat, delt_lat_dat/Ny_dat.
"""
import math
import os
import re
import shutil
import subprocess
import sys
from collections import namedtuple

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
SRC = os.path.join(REPO, "src")
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
POSTPROCESS = os.path.join(REPO, "skill", "stages", "postprocess", "scripts")
for _p in (POSTPROCESS, SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import grid_io                                            # noqa: E402
import src_tree                                           # noqa: E402  (conftest.py)

FFLAGS = ["-fdefault-real-8", "-O1", "-fcray-pointer", "-cpp", "-fcheck=bounds"]
EPS = np.finfo(float).eps
VOID = -32768
DEG2RAD = math.pi / 180.0
R_EARTH = 6367449.0                      # the default of the key R_earth


# ------------------------------------------------------------------ the program
def _objects():
    """The objects of the grid_generation line of src/dependencies.make, ordered so
    that every module object precedes the objects that use it."""
    text = open(os.path.join(SRC, "dependencies.make")).read()
    objs, deps = None, {}
    for line in text.splitlines():
        if ":" not in line or ":=" in line or line.startswith("#"):
            continue
        left, right = line.split(":", 1)
        targets, prereq = left.split(), right.split()
        if targets == ["grid_generation"]:
            objs = prereq
        elif targets and all(t.endswith(".o") for t in targets):
            for t in targets:
                deps.setdefault(t, set()).update(p for p in prereq if p.endswith(".o"))
    if not objs:
        raise RuntimeError("src/dependencies.make holds no grid_generation line")
    order, seen = [], set()

    def visit(o):
        if o in seen:
            return
        seen.add(o)
        for p in sorted(deps.get(o, ())):
            if p in objs:
                visit(p)
        order.append(o)
    for o in objs:
        visit(o)
    return order


def _site_modules():
    """(site file, WARMX_MODULES) of the site file checks.sh selected (it exports
    WARMX_SITE_FILE), or None outside checks.sh or where the file names no modules."""
    f = os.environ.get("WARMX_SITE_FILE")
    if not f or not os.path.isfile(f):
        return None
    mods = ""
    for line in open(f):
        if line.startswith("WARMX_MODULES="):
            mods = line.split("=", 1)[1].strip().strip("'\"")
    return (f, mods) if mods else None


def program(tmp_path_factory):
    """grid_generation compiled from the live source.  Without a compiler: a
    failure under checks.sh on a site whose file names the compiler modules (the
    tests of the mesh program would otherwise not run behind a passing suite),
    else a skip naming the reason (pytest -rs prints it in the summary)."""
    fc = os.environ.get("FC") or shutil.which("gfortran")
    if not fc:
        site = _site_modules()
        if site:
            pytest.fail("no Fortran compiler on the PATH, while the site file %s names "
                        "WARMX_MODULES='%s': load them ('module load %s') before "
                        "checks.sh, or set FC" % (site[0], site[1], site[1]),
                        pytrace=False)
        pytest.skip("no Fortran compiler: grid_generation is compiled from src/ "
                    "with $FC or gfortran on the PATH (the site module load)")
    d = str(tmp_path_factory.mktemp("gridgen_build"))
    srcs = [src_tree.path(o[:-2] + ".f") for o in _objects()]
    incs = ["-I" + p for p in src_tree.include_dirs()]
    r = subprocess.run([fc] + FFLAGS + incs + ["-J" + d, "-o",
                                               os.path.join(d, "grid_generation")] + srcs,
                       cwd=d, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-4000:]
    return os.path.join(d, "grid_generation")


# ------------------------------------------------------------------ a run
Run = namedtuple("Run", "dir rc out")


def deck(*parts, data_path=None):
    """grid.inp text: the records of each part (a string of 'key value' lines or a
    dict), one trailing newline; a data_path line after one blank line."""
    lines = []
    for p in parts:
        if isinstance(p, dict):
            lines += ["%s %s" % (k, v) for k, v in p.items()]
        else:
            lines += [ln for ln in p.splitlines() if ln.strip()]
    text = "\n".join(lines) + "\n"
    if data_path is not None:
        text += "\ndata_path %s\n" % data_path
    return text


def run(prog, d, text=None, args=(), files=None, timeout=120):
    """Run the program in directory d (created) on the deck text (None: no grid.inp);
    files: {name: bytes or str} written beside it first."""
    d = str(d)
    os.makedirs(d, exist_ok=True)
    if text is not None:
        with open(os.path.join(d, "grid.inp"), "w") as f:
            f.write(text)
    for name, body in (files or {}).items():
        mode = "wb" if isinstance(body, bytes) else "w"
        with open(os.path.join(d, name), mode) as f:
            f.write(body)
    r = subprocess.run([prog] + list(args), cwd=d, capture_output=True, text=True,
                       errors="replace", timeout=timeout)
    return Run(d, r.returncode, r.stdout + r.stderr)


COUNT_RE = re.compile(r"Nx =\s*(\d+)\s+Ny =\s*(\d+)\s+Nz =\s*(\d+)")


def counts(r):
    m = COUNT_RE.search(r.out)
    assert m, "no 'Nx = .. Ny = .. Nz = ..' line in the report:\n" + r.out[-2000:]
    return tuple(int(v) for v in m.groups())


def mesh(r, i_grid=None):
    """grid.dat of the run, read as the solver reads it at the reported counts."""
    assert r.rc == 0, r.out[-3000:]
    return grid_io.read_mesh(os.path.join(r.dir, "grid.dat"), dims=counts(r),
                             i_grid=i_grid)


def listing(path):
    """The rows of a point listing: [(index, coordinate, spacing, str_fact)]."""
    rows = []
    for line in open(path):
        if line.startswith("#"):
            continue
        t = line.split()
        rows.append((int(t[0]), float(t[1]), float(t[2]), float(t[3])))
    return rows


def params(path):
    """grid_params.out: {key: (value string, tags)}, the data_path row as its value."""
    out = {}
    for line in open(path):
        t = line.split()
        if not t:
            continue
        out[t[0]] = (t[1] if len(t) > 1 else "", tuple(t[2:]))
    return out


def ext_tol(c):
    """The round-off admitted on a node coordinate of the axis c."""
    return 64.0 * EPS * max(abs(c[0]), abs(c[-1]), c[-1] - c[0])


# ------------------------------------------------------------------ the custom raster
def raster_samples(f, lon_min, lat_min, dlon, dlat, nx, ny):
    """The float32 samples [j, i] (j from the south) of f(lon, lat)."""
    lon = lon_min + dlon * np.arange(nx)
    lat = lat_min + dlat * np.arange(ny)
    return f(lon[None, :], lat[:, None]).astype(np.float32)


def write_raster(path, a):
    with open(path, "wb") as fh:
        fh.write(np.ascontiguousarray(a, dtype=np.float32).tobytes())


# ------------------------------------------------------------------ the tiles
def product(kind, lat0):
    """(step_lon, step_lat [arc-seconds], extension, separator, byte order)."""
    if kind == "nasadem":
        return 1, 1, ".hgt", "", ">"
    if kind == "srtm1":
        return (2 if (lat0 >= 50 or lat0 < -50) else 1), 1, "_1arc_v3.bil", "_", "<"
    if kind == "srtm3":
        return 3, 3, "_3arc_v2.bil", "_", "<"
    raise ValueError(kind)


def tile_name(kind, lat0, lon0):
    _, _, ext, sep, _ = product(kind, lat0)
    return "%s%02d%s%s%03d%s" % ("n" if lat0 >= 0 else "s", abs(lat0), sep,
                                 "e" if lon0 >= 0 else "w", abs(lon0), ext)


def tile_shape(kind, lat0):
    sx, sy, _, _, _ = product(kind, lat0)
    return 3600 // sy + 1, 3600 // sx + 1            # (rows, columns)


def nint(a):
    """Fortran nint: half away from zero."""
    a = np.asarray(a, dtype=np.float64)
    return np.where(a >= 0.0, np.floor(a + 0.5), -np.floor(-a + 0.5))


def tile_array(kind, lat0, lon0, f):
    """int16 samples [row, column] in file order (row 0 the north edge) of
    f(lon, lat) rounded to the integer metre."""
    sx, sy, _, _, _ = product(kind, lat0)
    nrow, ncol = tile_shape(kind, lat0)
    lon = lon0 + sx * np.arange(ncol) / 3600.0
    lat = lat0 + sy * (nrow - 1 - np.arange(nrow)) / 3600.0
    return nint(f(lon[None, :], lat[:, None])).astype(np.int16)


def write_tile(d, kind, lat0, lon0, a):
    """Write the samples a (file order) as the tile of SW corner (lat0, lon0)."""
    p = os.path.join(str(d), tile_name(kind, lat0, lon0))
    with open(p, "wb") as fh:
        fh.write(a.astype(product(kind, lat0)[4] + "i2").tobytes(order="C"))
    return p


def _fill_line(v, ok):
    n = len(v)
    if not ok.any():
        return False
    i = 0
    while i < n:
        if ok[i]:
            i += 1
            continue
        s = i
        while i < n and not ok[i]:
            i += 1
        t = i - 1
        if s == 0:
            v[s:t + 1] = v[t + 1]
        elif t == n - 1:
            v[s:t + 1] = v[s - 1]
        else:
            a, b, m = int(v[s - 1]), int(v[t + 1]), t - s + 1
            for k in range(1, m + 1):
                x = float(a) + float(b - a) * float(k) / float(m + 1)
                v[s + k - 1] = math.floor(x + 0.5) if x >= 0 else -math.floor(-x + 0.5)
    return True


def fill(a):
    """The documented void fill of a tile in file order [row, column]: in each row a
    void run bounded on both sides takes a + (b-a)k/(n+1), rounded half away from zero;
    a run open at a row's end takes the bounding value; a row void throughout is then
    filled the same way along the column from the other rows.  ValueError when the
    tile holds no valid sample."""
    a = np.array(a, dtype=np.int64)
    nrow, ncol = a.shape
    full = np.zeros(nrow, dtype=bool)
    for r in range(nrow):
        ok = a[r] >= -30000
        if not ok.all() and not _fill_line(a[r], ok):
            full[r] = True
    if full.all():
        raise ValueError("the tile holds no valid sample")
    if full.any():
        for c in range(ncol):
            col = a[:, c].copy()
            _fill_line(col, ~full)
            a[:, c] = col
    return a.astype(np.int16)


class Tiles:
    """Samples of tiles {(lat0, lon0): file-order array or None (absent: 0)}."""

    def __init__(self, kind, tiles):
        self.kind, self.tiles = kind, tiles

    def bilinear(self, lon, lat):
        """(value, absent) of the bilinear interpolant of the tile holding (lon, lat)."""
        lat0, lon0 = int(math.floor(lat)), int(math.floor(lon))
        a = self.tiles.get((lat0, lon0))
        if a is None:
            return 0.0, True
        sx, sy, _, _, _ = product(self.kind, lat0)
        fx, fy = (lon - lon0) * 3600.0 / sx, (lat - lat0) * 3600.0 / sy
        ix, iy = int(math.floor(fx)), int(math.floor(fy))
        xi, eta = fx - ix, fy - iy
        nrow = a.shape[0]
        r0, r1 = nrow - 1 - iy, nrow - 2 - iy
        z00, z10 = float(a[r0, ix]), float(a[r0, ix + 1])
        z01, z11 = float(a[r1, ix]), float(a[r1, ix + 1])
        return (z00 * (1 - xi) * (1 - eta) + z10 * xi * (1 - eta)
                + z01 * (1 - xi) * eta + z11 * xi * eta), False


def raster_bilinear(a, lon_min, lat_min, dlon, dlat, lon, lat):
    """The bilinear interpolant of raster samples a[j, i] at (lon, lat)."""
    fx, fy = (lon - lon_min) / dlon, (lat - lat_min) / dlat
    ix, iy = int(math.floor(fx)), int(math.floor(fy))
    xi, eta = fx - ix, fy - iy
    z00, z10 = float(a[iy, ix]), float(a[iy, ix + 1])
    z01, z11 = float(a[iy + 1, ix]), float(a[iy + 1, ix + 1])
    return (z00 * (1 - xi) * (1 - eta) + z10 * xi * (1 - eta)
            + z01 * (1 - xi) * eta + z11 * xi * eta)


# ------------------------------------------------------------------ the georeference
def geo(x, y, lon_ref, lat_ref, x_ref=0.0, y_ref=0.0, rot=0.0, R=R_EARTH):
    """(lon, lat) of the mesh point (x, y): the box rotated by rot degrees (positive
    clockwise) about the reference point, then the plate-carree map of radius R with
    the longitude scale of the point's own latitude."""
    c, s = math.cos(rot * DEG2RAD), math.sin(rot * DEG2RAD)
    xr = x_ref + (x - x_ref) * c + (y - y_ref) * s
    yr = y_ref + (y - y_ref) * c - (x - x_ref) * s
    lat = lat_ref + (yr - y_ref) / (DEG2RAD * R)
    lon = lon_ref + (xr - x_ref) / (DEG2RAD * R * math.cos(lat * DEG2RAD))
    return lon, lat


def masks(xg, yg, width_x=0.0, width_y=0.0, x_damp=None, y_damp=None):
    """The taper masks: 0.5 (tanh(6 (v - (d0 - w/2))/w) - tanh(6 (v - (d1 + w/2))/w)),
    tanh taken as its sign where |argument| >= 12; 1 where the width is 0.  The damp
    positions default to the box edges moved in by the width."""
    def one(v, w, d):
        if w <= 0.0:
            return np.ones_like(v)
        d0, d1 = d if d is not None else (v[0] + w, v[-1] - w)
        a0 = 6.0 * (v - (d0 - 0.5 * w)) / w
        a1 = 6.0 * (v - (d1 + 0.5 * w)) / w
        t0 = np.where(np.abs(a0) < 12.0, np.tanh(a0), np.sign(a0))
        t1 = np.where(np.abs(a1) < 12.0, np.tanh(a1), np.sign(a1))
        return 0.5 * (t0 - t1)
    return one(np.asarray(xg), width_x, x_damp), one(np.asarray(yg), width_y, y_damp)


def blend(z, mx, my, z_edge):
    """The draped value blended toward z_edge: z mx my + z_edge (1 - mx my)."""
    return z * mx * my + (1 - mx) * z_edge + (1 - my) * z_edge \
        - (1 - mx) * (1 - my) * z_edge
