"""Shared helpers for the WARM-X assimilation adapters (HWM14 winds, NRLMSIS2.0 T)
and the height-datum conversion the converter and the builder both apply.

The empirical models HWM14 and NRLMSIS2.0 are not downloaded — they are RUN
locally to produce gridded NetCDF that `convert_assim_data.py` ingests via its
generic xarray path. This module centralizes (a) the lat/lon/alt/time grid
construction and (b) writing a NetCDF in the exact convention convert detects:

  coords   time (datetime64) | height (m) | latitude (deg) | longitude (deg)
  vars     u, v (HWM, m/s) | t (MSIS, K) | p (MSIS, Pa)

convert recognizes: TIME_STRS 'time'; H_STRS 'height' (geometric, so no
pressure translation and no h_vary); LAT 'latitude'; LON 'longitude';
U_STRS 'u'; V_STRS 'v'; T_STRS 't'; P_STRS 'p'. Height carries
units 'm' so convert's h_scale=1 and z passes through in metres (what
merge_wind expects). `p` is the optional pressure written by
`msis_run.py --pressure`; write_warmx_nc is field-generic, so it needs no
per-variable handling here.

These adapters are RUN-MODEL [C1 only after a real run]; the file naming
(HWM14.<yyyy><doy>.nc, NRLMSIS2.0.3D.<yyyy><doy>.nc) is the per-source
convention convert_assim_data.py / build_background.py consume.

Height datum (issue #263). The merge lattice, the solver grid and every
run-model source above are GEOMETRIC altitude, while the reanalysis sources
(ERA5, MERRA-2, JAWARA, GFS) report GEOPOTENTIAL height. glatf_gravity() and
geopotential_to_geometric() below are the one conversion both
convert_assim_data.py (source heights onto the merge lattice) and
build_background.py (the jawara_t regrid onto CONDOR heights) use.

The gravity law of a built file. Every background.neutral the reanalysis chain
newly builds states the law its heights were formed with: the GLATF law
g(z) = g0 (reff/(reff + z))**2 of glatf_gravity() at the build's reference
latitude, written as `#gravity` into the composition column
(gen_background_gas.py --site-gravity, run by build_background.py), which
merge_wind copies into the lattice. A --form 2d build converts every source on
that one latitude (its columns are relabelled to the reference point before
conversion), so the stated law is exactly the law of its heights; a --form 4d
build converts each column on its own latitude, so its edge columns depart from
the stated law by the latitude dependence of glatf_gravity() across the box.
"""
import datetime as dt

import numpy as np


def doy(date):
    """Day-of-year (1-366) for a datetime.date/datetime."""
    return date.timetuple().tm_yday


def glatf_gravity(lat):
    """(g0 [m/s^2], reff [m]) at geodetic latitude(s) `lat` [deg].

    The NRLMSIS GLATF relations: latitude-dependent surface gravity and the
    effective radius of the inverse-square field g(z) = g0*(reff/(reff+z))^2
    that a `#gravity g0=<g0> reff=<reff>` line of background.neutral states
    (gen_background_gas.py --site-gravity writes it). Scalar or array `lat`;
    the return broadcasts with it.
    """
    c2 = np.cos(2.0 * np.deg2rad(np.asarray(lat, dtype="f8")))
    gv = 980.616 * (1.0 - 0.0026373 * c2)          # surface gravity [cm/s^2]
    return gv * 1.0e-2, 2.0 * gv / (3.085462e-6 + 2.27e-9 * c2) * 1.0e-2


G_WMO = 9.80665  # the WMO standard gravity that DEFINES the geopotential metre


def geopotential_to_geometric(h, lat):
    """Geometric altitude [m] from geopotential height `h` [geopotential m].

    The reanalysis sources report geopotential height normalized by the WMO
    standard constant, h = Phi/9.80665, while the GLATF field above gives
    Phi(z) = g0(lat)*R*z/(R + z). The exact inverse therefore renormalizes
    to the local surface gravity first, h' = h*(9.80665/g0(lat)), and then
    inverts the curvature map: z = R*h'/(R - h'). Both parts are real: at
    lat -30.25 the displacement z - h is +308 m at 40 km (254 m curvature
    + 55 m gravity renormalization) and +1.75 km at 100 km -- see issue
    #263 (the renormalization term was added by its adversarial review;
    the curvature-only form ran ~18% short at 40 km).

    `h` and `lat` are combined by ordinary numpy broadcasting (reshape `lat`
    to select the latitude axis of a multi-dimensional `h`). Non-finite
    entries of `h` propagate untouched; no value is edited or masked.
    """
    g0, reff = glatf_gravity(lat)
    hp = h * (G_WMO / g0)
    return reff * hp / (reff - hp)


def build_axes(bbox, dlat, dlon, z0_km, z1_km, dz_km):
    """Return (lats, lons, alts_km) 1-D axes from a bbox and spacings.

    bbox = (lat_min, lat_max, lon_min, lon_max) in degrees; spacings in deg/km.
    Uses round((b-a)/step)+1 + linspace to avoid the np.arange end-point trap.
    """
    lat_min, lat_max, lon_min, lon_max = bbox

    def axis(a, b, step):
        n = int(round((b - a) / step)) + 1
        return np.linspace(a, b, n)

    lats = axis(lat_min, lat_max, dlat)
    lons = axis(lon_min, lon_max, dlon)
    alts = axis(z0_km, z1_km, dz_km)
    return lats, lons, alts


def time_axis(start, end, dt_hours):
    """1-D array of numpy datetime64[s] from start..end (inclusive) every dt_hours."""
    start = np.datetime64(start)
    end = np.datetime64(end)
    step = np.timedelta64(int(dt_hours * 3600), "s")
    n = int((end - start) / step) + 1
    return np.array([start + i * step for i in range(n)], dtype="datetime64[s]")


def write_warmx_nc(path, times, alt_m, lats, lons, data_vars, units=None,
                   extra_attrs=None):
    """Write a NetCDF convert_assim_data.py can ingest.

    data_vars: dict name -> ndarray shaped (ntime, nalt, nlat, nlon).
    times: datetime64 1-D; alt_m: metres; lats/lons: degrees.
    """
    import xarray as xr      # here, so the gravity and datum helpers need numpy alone

    units = units or {}
    nt, nz, ny, nx = len(times), len(alt_m), len(lats), len(lons)
    for name, arr in data_vars.items():
        if arr.shape != (nt, nz, ny, nx):
            raise ValueError(
                f"{name} shape {arr.shape} != (time,height,lat,lon) "
                f"{(nt, nz, ny, nx)}")

    ds = xr.Dataset(
        coords={
            "time": ("time", np.asarray(times)),
            "height": ("height", np.asarray(alt_m, dtype="f4")),
            "latitude": ("latitude", np.asarray(lats, dtype="f4")),
            "longitude": ("longitude", np.asarray(lons, dtype="f4")),
        }
    )
    ds["height"].attrs["units"] = "m"
    ds["latitude"].attrs["units"] = "degrees_north"
    ds["longitude"].attrs["units"] = "degrees_east"
    for name, arr in data_vars.items():
        ds[name] = (("time", "height", "latitude", "longitude"),
                    np.asarray(arr, dtype="f4"))
        ds[name].attrs["units"] = units.get(name, "")
    for k, v in (extra_attrs or {}).items():
        ds.attrs[k] = v
    ds.to_netcdf(path)
    return path
