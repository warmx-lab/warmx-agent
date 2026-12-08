#!/usr/bin/env python3
"""NRLMSIS2.0 run-model adapter for the WARM-X assimilation skill (T [,p]).

NRLMSIS2.0 is an empirical model, not a download: this RUNS pymsis on a
lat/lon/alt/time grid and writes `NRLMSIS2.0.3D.<yyyy><doy>.nc` with variable
`t(time,height,lat,lon)`, which convert_assim_data.py ingests (T-only source;
merge_wind unions it with HWM14 winds at the same blend band).

`--pressure` adds `p = (sum_s n_s) kB T` [Pa], summed over the eight bulk
neutrals MSIS reports (N2, O2, O, He, H, Ar, N and NO; the hot, non-thermalized
ANOMALOUS_O population is excluded, and a species a given MSIS version leaves
undefined, NaN, contributes nothing). The composition of a lattice (gamma(z),
R(z)) is not a field of this adapter: it is the #composition table of the
column file merge_wind reads (gen_background_gas.py).

Space-weather indices (f107, f107a, ap) are PARAMETERS, never auto-fetched
(no network) — pass the values for your event or accept defaults.

Example (>140 km layer over the Andes):
    python3 msis_run.py --start 2024-10-01 --end 2024-10-01 \
        --bbox -38 -28 -75 -65 --z0 140 --z1 300 --dz 10 --dt-hours 6 \
        --outdir .
"""
import argparse
import datetime as dt
import os

import numpy as np

import runmodel_common as rc

# Boltzmann constant [J/K] and Avogadro number [1/mol] (CODATA/SI-2019 exact).
K_BOLTZ = 1.380649e-23
N_AVOGADRO = 6.02214076e23

# Bulk neutral species summed for the pressure, with their molar
# masses [g/mol]. Keys are pymsis.Variable member names. ANOMALOUS_O is
# excluded on purpose (see the module docstring); MASS_DENSITY and
# TEMPERATURE are not species.
SPECIES_MOLAR_MASS = {"N2": 28.0134, "O2": 31.9988, "O": 15.9994,
                      "HE": 4.002602, "H": 1.00794, "AR": 39.948,
                      "N": 14.0067, "NO": 30.0061}


def species_sums(out, pymsis):
    """(total number density [1/m^3], mass density [kg/m^3]) over SPECIES_MOLAR_MASS.

    out: the array pymsis.calculate returns, last axis = pymsis.Variable.
    Species a given MSIS version leaves undefined (NaN) contribute nothing.
    """
    n_tot = np.zeros(out.shape[:-1])
    rho = np.zeros(out.shape[:-1])
    for name, molar_mass in SPECIES_MOLAR_MASS.items():
        n_s = out[..., int(pymsis.Variable[name])]
        n_s = np.where(np.isfinite(n_s), n_s, 0.0)
        n_tot += n_s
        rho += n_s * (molar_mass * 1.0e-3 / N_AVOGADRO)
    return n_tot, rho


def main(argv=None):
    ap = argparse.ArgumentParser(description="NRLMSIS2.0 -> WARM-X NetCDF (T[,p])")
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
    ap.add_argument("--ap", type=float, default=4.0)
    ap.add_argument("--msis-version", type=float, default=2.0, dest="msis_version",
                    help="NRLMSIS version: 0 (MSISE-00), 2.0, 2.1")
    ap.add_argument("--pressure", action="store_true",
                    help="also export p = n_tot*kB*T [Pa] over the bulk species")
    ap.add_argument("--outdir", default=".")
    ap.add_argument("--name", default=None)
    a = ap.parse_args(argv)

    import pymsis

    start = dt.date.fromisoformat(a.start[:10])
    lats, lons, alts = rc.build_axes(tuple(a.bbox), a.dlat, a.dlon,
                                     a.z0, a.z1, a.dz)
    times = rc.time_axis(a.start, a.end, a.dt_hours)
    nt = len(times)

    f107s = np.full(nt, a.f107)
    f107as = np.full(nt, a.f107a)
    aps = np.full((nt, 7), a.ap)

    out = pymsis.calculate(times, lons, lats, alts, f107s, f107as, aps,
                           version=a.msis_version)  # (nt,nlon,nlat,nalt,11)
    T = out[..., int(pymsis.Variable.TEMPERATURE)]   # (nt,nlon,nlat,nalt)
    T = np.transpose(T, (0, 3, 2, 1))                # -> (time,height,lat,lon)

    data_vars = {"t": T}
    var_units = {"t": "K"}
    attrs = {"source": f"NRLMSIS{a.msis_version} via pymsis",
             "f107": a.f107, "f107a": a.f107a, "ap": a.ap}
    Pr = None
    if a.pressure:
        n_tot, _ = species_sums(out, pymsis)
        Pr = K_BOLTZ * n_tot * out[..., int(pymsis.Variable.TEMPERATURE)]
        Pr = np.transpose(Pr, (0, 3, 2, 1))   # -> (time,height,lat,lon)
        data_vars["p"] = Pr
        var_units["p"] = "Pa"
    os.makedirs(a.outdir, exist_ok=True)
    name = a.name or f"NRLMSIS2.0.3D.{start.year}{rc.doy(start):03d}.nc"
    path = os.path.join(a.outdir, name)
    rc.write_warmx_nc(path, times, alts * 1000.0, lats, lons, data_vars,
                      units=var_units, extra_attrs=attrs)
    print(f"OK: {path}  t{T.shape}  T[K] {float(np.nanmin(T)):.1f}..{float(np.nanmax(T)):.1f}")
    if Pr is not None:
        print(f"  p{Pr.shape}  p[Pa] {float(np.nanmin(Pr)):.3e}..{float(np.nanmax(Pr)):.3e}")
    return path


if __name__ == "__main__":
    main()
