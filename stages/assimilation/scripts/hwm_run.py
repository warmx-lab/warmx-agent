#!/usr/bin/env python3
"""HWM14 run-model adapter for the WARM-X assimilation skill (U,V winds).

HWM14 is an empirical model, not a download: this RUNS the NRL HWM14 Fortran
(via pyhwm2014) on a lat/lon/alt/time grid and writes `HWM14.<yyyy><doy>.nc`
with variables `u,v(time,height,lat,lon)`, which convert_assim_data.py ingests
(U/V-only source; merge_wind unions it with NRLMSIS2.0 T at the same band).

The HWM14 Fortran reads its data files (hwm123114.bin, dwm07b104i.dat,
gd2qd.dat) from the CWD, so this chdir's into --datadir for the compute and
writes the .nc to --outdir. Space-weather (f107, f107a, ap) are PARAMETERS.

HWM14 sign convention (per NRL): returned w[0] = meridional (+north),
w[1] = zonal (+east) -> v = w[0], u = w[1].

Example (>140 km layer over the Andes):
    python3 hwm_run.py --start 2024-10-01 --end 2024-10-01 \
        --bbox -38 -28 -75 -65 --z0 140 --z1 300 --dz 10 --dt-hours 6 \
        --datadir <HWM14 data dir> --outdir .   # or set $HWM14_DATA
"""
import argparse
import datetime as dt
import os

import numpy as np

import runmodel_common as rc

# The HWM14 coefficient data dir: --datadir, else the HWM14_DATA env var (the
# stage's prerequisites); no site default.
DEFAULT_DATADIR = os.environ.get("HWM14_DATA") or None


def main(argv=None):
    ap = argparse.ArgumentParser(description="HWM14 -> WARM-X NetCDF (U,V)")
    ap.add_argument("--start", required=True, help="YYYY-MM-DD[THH]")
    ap.add_argument("--end", required=True, help="YYYY-MM-DD[THH]")
    ap.add_argument("--bbox", required=True, nargs=4, type=float,
                    metavar=("LAT_MIN", "LAT_MAX", "LON_MIN", "LON_MAX"))
    ap.add_argument("--dlat", type=float, default=5.0)
    ap.add_argument("--dlon", type=float, default=5.0)
    ap.add_argument("--z0", type=float, default=100.0, help="bottom alt (km)")
    ap.add_argument("--z1", type=float, default=300.0, help="top alt (km)")
    ap.add_argument("--dz", type=float, default=10.0, help="alt step (km)")
    ap.add_argument("--dt-hours", type=float, default=3.0, dest="dt_hours")
    ap.add_argument("--f107", type=float, default=150.0)
    ap.add_argument("--f107a", type=float, default=150.0)
    ap.add_argument("--ap", type=float, default=4.0, help="3-hourly ap index")
    ap.add_argument("--datadir", default=DEFAULT_DATADIR,
                    help="dir with hwm123114.bin / dwm07b104i.dat / gd2qd.dat")
    ap.add_argument("--outdir", default=".")
    ap.add_argument("--name", default=None)
    a = ap.parse_args(argv)
    if not a.datadir:
        ap.error("no HWM14 data dir: give --datadir or set HWM14_DATA (the directory "
                 "of hwm123114.bin, dwm07b104i.dat and gd2qd.dat)")

    for f in ("hwm123114.bin", "dwm07b104i.dat", "gd2qd.dat"):
        if not os.path.isfile(os.path.join(a.datadir, f)):
            ap.error(f"missing HWM14 data file {f} in --datadir {a.datadir}")

    import pyhwm2014.hwm14 as H

    start = dt.datetime.fromisoformat(a.start)
    lats, lons, alts = rc.build_axes(tuple(a.bbox), a.dlat, a.dlon,
                                     a.z0, a.z1, a.dz)
    times = rc.time_axis(a.start, a.end, a.dt_hours)
    nt, nz, ny, nx = len(times), len(alts), len(lats), len(lons)
    U = np.empty((nt, nz, ny, nx), dtype="f4")
    V = np.empty_like(U)
    apv = np.array([-1.0, a.ap], dtype=np.float32)

    outdir = os.path.abspath(a.outdir)
    os.makedirs(outdir, exist_ok=True)
    cwd = os.getcwd()
    os.chdir(a.datadir)  # HWM14 Fortran finds its data files in CWD
    try:
        for it, t64 in enumerate(times):
            tt = t64.astype("datetime64[s]").astype(dt.datetime)
            d = tt.date()
            iyd = (d.year % 100) * 1000 + rc.doy(d)
            sec = tt.hour * 3600.0 + tt.minute * 60.0 + tt.second
            for iz, alt in enumerate(alts):
                for iy, glat in enumerate(lats):
                    for ix, glon in enumerate(lons):
                        stl = (sec / 3600.0 + glon / 15.0) % 24.0
                        w = H.hwm14(iyd, sec, float(alt), float(glat),
                                    float(glon), stl, a.f107a, a.f107, apv)
                        V[it, iz, iy, ix] = w[0]   # meridional (+N)
                        U[it, iz, iy, ix] = w[1]   # zonal (+E)
    finally:
        os.chdir(cwd)

    name = a.name or f"HWM14.{start.year}{rc.doy(start.date()):03d}.nc"
    path = os.path.join(outdir, name)
    rc.write_warmx_nc(path, times, alts * 1000.0, lats, lons,
                      {"u": U, "v": V}, units={"u": "m/s", "v": "m/s"},
                      extra_attrs={"source": "HWM14 via pyhwm2014", "ap": a.ap})
    print(f"OK: {path}  u {U.min():.1f}..{U.max():.1f}  v {V.min():.1f}..{V.max():.1f} m/s")
    return path


if __name__ == "__main__":
    main()
