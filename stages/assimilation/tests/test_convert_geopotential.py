"""Height-datum conversion in the converter (issue #263).

`convert_assim_data.py` writes each source's heights onto the merge lattice,
which is GEOMETRIC altitude, while ERA5 / MERRA-2 / JAWARA / GFS report
GEOPOTENTIAL height. These arms pin the conversion itself (the GLATF radius
and the z = R*h/(R - h) map), the datum resolution from units and from the
source token, and the composed path from an ERA5-shaped dataset through to
the height block written into `grid.<name>`.

No data is committed: every dataset here is built in memory with xarray.

Suites run through skill/stages/develop/scripts/checks.sh suites assimilation
on a compute node; on a login node one file at a time, from the stage directory:
    $WARMX_PYTHON -I -m pytest -q -p no:cacheprovider tests/<file>
($WARMX_PYTHON: the stage's interpreter, named by the site profile).
"""
import array
import os
import sys
import types

import numpy as np
import pytest
import xarray as xr

# convert_assim_data imports the per-run `input_convert` config at module
# scope, so a placeholder must be in place before the import. Every attribute
# it reads is guarded by hasattr(), so an empty module is a complete stub.
sys.modules.setdefault("input_convert", types.ModuleType("input_convert"))

import convert_assim_data as C            # noqa: E402
import runmodel_common as RC              # noqa: E402

# Reference latitude of the ALO 2-D builds, and the pins measured on it.
LAT = -30.25
G0 = 9.793425
REFF = 6345810.36
H40 = 40000.0
Z40 = 40308.437801            # includes the 9.80665/g0(lat) renormalization
                              # (issue #263 adversarial review): 254 m of
                              # curvature + 55 m of gravity renormalization


# ------------------------------------------------------------ pure function
def test_glatf_pair():
    """GLATF surface gravity and effective radius at the reference latitude."""
    g0, reff = RC.glatf_gravity(LAT)
    assert round(float(g0), 6) == G0
    assert round(float(reff), 2) == REFF


def test_geopotential_to_geometric_pin():
    """40 km geopotential -> 40308.437801 m geometric (displacement 308.438 m)."""
    z = RC.geopotential_to_geometric(H40, LAT)
    assert abs(float(z) - Z40) < 1.0e-6
    assert abs(float(z) - H40 - 308.437801) < 1.0e-6


def test_geopotential_to_geometric_inverse():
    """The map inverts h = (g0/9.80665)*R*z/(R + z) -- the WMO geopotential
    metre of the GLATF potential -- exactly over the whole column."""
    g0, reff = RC.glatf_gravity(LAT)
    z = np.linspace(0.0, 300.0e3, 61)
    h = (g0 / RC.G_WMO) * reff * z / (reff + z)
    back = RC.geopotential_to_geometric(h, LAT)
    assert np.allclose(back, z, rtol=0.0, atol=1.0e-6)


def test_geopotential_to_geometric_nan_transparent():
    """Non-finite entries pass through untouched; the finite ones convert."""
    h = np.array([0.0, H40, np.nan, 100.0e3])
    z = RC.geopotential_to_geometric(h, LAT)
    assert np.isnan(z[2])
    assert z[0] == 0.0
    assert abs(z[1] - Z40) < 1.0e-6
    assert 1650.0 < z[3] - h[3] < 1850.0        # ~1.74 km at 100 km


def test_latitude_dependence():
    """The displacement varies with latitude -- dominated by the g0(lat)
    renormalization of the WMO geopotential metre (~215 m equator-to-pole
    at 40 km; the effective-radius term alone is ~1.7 m)."""
    d = [RC.geopotential_to_geometric(H40, lat) - H40 for lat in (0.0, 90.0)]
    assert 180.0 < abs(d[0] - d[1]) < 250.0


# --------------------------------------------------------- source-token table
@pytest.mark.parametrize("source,expect", [
    ("era", True), ("ERA", True), ("merra", True), ("jawara", True),
    ("gfs", True),
    # jawara_t is delivered on CONDOR's geometric heights by build_background
    ("jawara_t", False), ("condor", False), ("navgem", False),
    ("hwm", False), ("msis", False),
])
def test_file_source_datum(source, expect):
    """FileObj resolves the datum from the (lowercased) source token."""
    f = C.FileObj(name="x", source=source, file_name="x.nc", path="")
    assert f.isGeopotential() is expect


@pytest.mark.parametrize("sources,expect", [
    (["hwm", "msis"], False),
    (["condor", "msis"], False),
    (["condor", "jawara_t"], False),
    (["era", "era"], True),
])
def test_file_source_datum_combined(sources, expect):
    """A combined (combine=True) list shares one vertical coordinate."""
    n = len(sources)
    f = C.FileObj(name=["x"] * n, source=sources,
                  file_name=["x.nc"] * n, path=[""] * n)
    assert f.isGeopotential() is expect


# ------------------------------------------------------------- datasets
def _coords(nlat=2, nlon=3, nt=2):
    lats = np.array([LAT, LAT + 5.0])[:nlat]
    lons = np.array([289.0, 290.0, 291.0])[:nlon]
    times = np.array(["2024-10-01T00", "2024-10-01T06"],
                     dtype="datetime64[ns]")[:nt]
    return lats, lons, times


def era_like(nlat=2, nlon=3, nt=2):
    """An ERA5-shaped dataset: pressure levels + geopotential z [m**2 s**-2]."""
    lats, lons, times = _coords(nlat, nlon, nt)
    lev = np.array([1000.0, 500.0, 100.0, 10.0])            # hPa, descending
    # geopotential varying with level, latitude and frame, so a wrong
    # broadcast axis shows up as a wrong value rather than a shape error
    gp = 9.80665 * (np.array([100.0, 5000.0, 16000.0, 31000.0])[None, :, None, None]
                    + 10.0 * np.arange(nt)[:, None, None, None]
                    + 1.0 * np.arange(nlat)[None, None, :, None]
                    + 0.1 * np.arange(nlon)[None, None, None, :])
    gpm = gp / 9.80665            # geopotential METRES, as the converter forms them
    dims = ("time", "pressure_level", "latitude", "longitude")
    shape = (nt, lev.size, nlat, nlon)
    ds = xr.Dataset(
        {"z": (dims, gp),
         "u": (dims, np.full(shape, 10.0)),
         "v": (dims, np.full(shape, -5.0)),
         "t": (dims, np.full(shape, 250.0))},
        coords={"time": times, "pressure_level": lev,
                "latitude": lats, "longitude": lons})
    ds["z"].attrs["units"] = "m**2 s**-2"
    ds["pressure_level"].attrs["units"] = "hPa"
    ds["latitude"].attrs["units"] = "degrees_north"
    ds["longitude"].attrs["units"] = "degrees_east"
    for f in ("u", "v", "t"):
        ds[f].attrs["units"] = "m/s"
    return ds, gpm


def msis_like(nlat=2, nlon=3, nt=2):
    """A run-model dataset: geometric `height` [m], no varying height field."""
    lats, lons, times = _coords(nlat, nlon, nt)
    ht = np.array([80.0e3, 90.0e3, 100.0e3, 110.0e3])
    dims = ("time", "height", "latitude", "longitude")
    shape = (nt, ht.size, nlat, nlon)
    ds = xr.Dataset(
        {"u": (dims, np.full(shape, 10.0)),
         "v": (dims, np.full(shape, -5.0)),
         "t": (dims, np.full(shape, 200.0))},
        coords={"time": times, "height": ht,
                "latitude": lats, "longitude": lons})
    ds["height"].attrs["units"] = "m"
    ds["latitude"].attrs["units"] = "degrees_north"
    ds["longitude"].attrs["units"] = "degrees_east"
    for f in ("u", "v", "t"):
        ds[f].attrs["units"] = "m/s"
    return ds, ht


# --------------------------------------------------------- composed converter
def test_era_units_resolve_datum():
    """`m**2 s**-2` names the datum outright and keeps the 9.80665 divisor."""
    ds, _ = era_like()
    d = C.Data(ds)                              # no source token given
    assert d.h_vary is True
    assert d.h_scale == 9.80665
    assert d.geopotential is True


def test_era_get_height_composed():
    """getHeight applies the geopotential-metre divisor, then the datum map."""
    ds, gpm = era_like()
    d = C.Data(ds, geopotential=True)
    z = d.getHeight(None, None, None)           # first frame, first column
    want = RC.geopotential_to_geometric(gpm[0, :, 0, 0], LAT)
    assert np.allclose(z, want, rtol=0.0, atol=1.0e-9)
    # and the conversion is a real displacement, not a rounding
    assert np.all(z > gpm[0, :, 0, 0])
    assert abs(z[1] - gpm[0, 1, 0, 0] - 10.71) < 0.05     # ~5 km


def test_geometric_source_is_bit_unchanged():
    """A geometric source returns its own heights, bit for bit."""
    ds, ht = msis_like()
    d = C.Data(ds, geopotential=False)
    assert d.geopotential is False
    z = d.getHeight(None, None, None)
    assert np.array_equal(z, ht)
    arr = np.array([1.0, 2.0, np.nan])
    assert d.toGeometric(arr) is arr             # same object, no arithmetic


def test_jawara_like_metre_units_need_the_token():
    """Units of a bare 'm' carry no datum: the source token decides."""
    ds, gpm = era_like()
    ds["z"] = ds["z"] / 9.80665                  # geopotential METRES, units m
    ds["z"].attrs["units"] = "m"
    assert C.Data(ds, geopotential=False).geopotential is False
    d = C.Data(ds, geopotential=True)
    assert d.h_scale == 1
    assert np.allclose(d.getHeight(None, None, None),
                       RC.geopotential_to_geometric(gpm[0, :, 0, 0], LAT))


def _read_grid(path, nlon, nlat, nt, nz, h_vary):
    """(lons, lats, times, heights) from a written grid.<name> file.

    The height block is the 4-D (lon, lat, level, time) array for an h_vary
    source and the bare column for a source whose heights are a coordinate.
    """
    nh = nlon * nlat * nz * nt if h_vary else nz
    a = array.array("f")
    with open(path, "rb") as f:
        a.fromfile(f, nlon + nlat + nt + nh)
    v = np.array(a, dtype="f4")
    o = nlon + nlat + nt
    z = v[o:].reshape((nlon, nlat, nz, nt), order="F") if h_vary else v[o:]
    return v[:nlon], v[nlon:nlon + nlat], v[nlon + nlat:o], z


def test_write_data_grid_is_geometric(tmp_path, monkeypatch):
    """The height block written for merge_wind carries geometric altitude.

    This is the load-bearing site: `grid.<name>`'s 4-D height array is what
    merge_wind splines every source onto.  Each column must be converted on
    its own latitude, so the check is per (lon, lat, level, frame) node.
    """
    ds, gpm = era_like()
    nt, nz, nlat, nlon = gpm.shape
    d = C.Data(ds, geopotential=True)
    monkeypatch.chdir(tmp_path)
    d.writeData(C.Subset(*([None] * 8)), "era", True)

    lons, lats, times, zz = _read_grid(os.path.join(str(tmp_path), "grid.era"),
                                       nlon, nlat, nt, nz, True)
    lat_b = np.asarray(lats, dtype="f8").reshape((1, nlat, 1, 1))
    want = RC.geopotential_to_geometric(
        np.transpose(gpm, (3, 2, 1, 0)), lat_b).astype("f4")
    assert np.array_equal(zz, want)
    # the same file WITHOUT the conversion would be short by ~250 m at 30 km
    raw = np.transpose(gpm, (3, 2, 1, 0)).astype("f4")
    assert 100.0 < float((zz - raw).max()) < 400.0


def test_write_data_grid_geometric_source_unchanged(tmp_path, monkeypatch):
    """A geometric source writes its own heights unchanged."""
    ds, ht = msis_like()
    nlat, nlon, nt, nz = 2, 3, 2, ht.size
    d = C.Data(ds, geopotential=False)
    monkeypatch.chdir(tmp_path)
    d.writeData(C.Subset(*([None] * 8)), "msis", True)
    _, _, _, zz = _read_grid(os.path.join(str(tmp_path), "grid.msis"),
                             nlon, nlat, nt, nz, False)
    assert np.array_equal(zz, np.asarray(ht, dtype="f4"))
