#!/usr/bin/env python3
"""Write the quiet NRLMSIS 2.0 column of WARM-X: a background.neutral of the column form.

Recurring task: a case needs the composition of a real epoch and site, either as its
whole background (a quiet column: an ionosphere or composition case at rest) or as the
composition column of a lattice build (`column.neutral`, which merge_wind reads by the
key `column` of merge_wind.inp and copies into the lattice's preamble).  The file form
is specified in skill/stages/assimilation/reference/background-neutral.md and written
through wind_file.py's column writer, which reads the text back before it is written.

The file holds, from one NRLMSIS 2.0 profile at (--lat, --lon, --when):

  #provenance  when, f107, f107a, ap, lat, lon: the tokens given on the command line
  #gravity     optional: --g0/--reff as given, or --site-gravity (below)
  #composition z gamma R at every MSIS level: gamma(z) = Cp_mix/Cv_mix and
               R(z) = R_univ/M(z) from the MSIS mole fractions (gamma rises from 1.4
               to 5/3 and R from about 287 to about 700 J/(kg K) as the column turns
               atomic above the turbopause)
  #static      z u v T: the quiet column, u = v = 0 and T the MSIS temperature

The rule of the sub-surface rows: the #static block opens with two rows below the
ground, at SUB_SURFACE_M = -3 km and -1 km, each at rest and at the temperature of the
lowest MSIS level (0 km).  The column ladder's ghost rows below a mesh whose bottom face
lies at or above -3 km then fall between nodes of the block, where the solver
interpolates, instead of below its first node, where it continues the first segment
with a WARNING.  The composition rows start at 0 km: a varying table reaches the
bottom face of every mesh whose bottom face lies at or above 0 km (the coverage rule).

--site-gravity states the law g(z) = g0 (reff/(reff + z))**2 with g0 and reff of the
NRLMSIS GLATF relations at --lat (runmodel_common.glatf_gravity), the law with which
the reanalysis chain converts geopotential to geometric height at that latitude
(runmodel_common.geopotential_to_geometric): build_background.py writes the
composition column of every reanalysis lattice with it, at the build's reference
latitude.  Without a gravity option the file states no law and the solver takes its
default GM/(R_grav + z)**2.

Space-weather indices default to msis_run.py's defaults (--f107 150, --f107a 150,
--ap 4), the values the wind product's empirical upper layer uses; they are a
placeholder, not the observed state of any date.  The altitude grid is fine (--dz-low
km) up to the composition transition at 150 km, then coarser (--dz-high km) up to
--z-top km.

Examples:
    gen_background_gas.py --lat -30.25 --lon -70.74 --when 2022-01-17T16:43 \\
        --out background.neutral
    gen_background_gas.py --lat -43.6 --lon 170.1 --when 2025-06-25T17:00 \\
        --f107 116.9 --f107a 134.4 --ap 27 --site-gravity --out column.neutral
"""
import argparse
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import runmodel_common as rc  # noqa: E402
import wind_file as wf  # noqa: E402

R_UNIV = 8.314462618  # J/mol/K
Z_TRANSITION_KM = 150.0  # composition transition: fine grid below, coarse above
#: the rows of #static below the ground, at the temperature of the 0-km level
SUB_SURFACE_M = (-3000.0, -1000.0)

# species: (pymsis.Variable name, molar mass kg/mol, is_diatomic)
_SPECIES_DEFS = [
    ("N2", 0.0280134, True), ("O2", 0.0319988, True), ("NO", 0.0300061, True),
    ("O", 0.0159994, False), ("HE", 0.0040026, False), ("H", 0.00100794, False),
    ("AR", 0.039948, False), ("N", 0.0140067, False),
    ("ANOMALOUS_OXYGEN", 0.0159994, False),
]


def number(text):
    """A command-line number kept as its token (copied into #provenance and
    #gravity unchanged); refused unless a finite number of the file's syntax."""
    rule = wf.number_rule(text)
    if rule:
        raise argparse.ArgumentTypeError("%r is not a number of background.neutral "
                                         "(rule %s)" % (text, rule))
    return text


def site_gravity(lat):
    """{'g0', 'reff'} of the GLATF law at latitude `lat` [deg] (floats, written as
    the shortest decimal that reads back to each)."""
    g0, reff = rc.glatf_gravity(float(lat))
    return {"g0": float(g0), "reff": float(reff)}


def column_rows(alts_km, out, species, V):
    """(composition rows, static rows) of the MSIS profile `out` (nalt, nvar) at
    the levels alts_km: composition (z, gamma, R) per level; static (z, 0, 0, T)
    with the two sub-surface rows first."""
    comp, temp = [], []
    for k, zkm in enumerate(alts_km):
        n = np.array([np.nan_to_num(out[k, int(var)], nan=0.0)
                      for (var, _, _) in species])
        x = n / n.sum()
        M = float((x * np.array([m for (_, m, _) in species])).sum())          # kg/mol
        cv = float((x * np.array([2.5 if di else 1.5 for (_, _, di) in species])).sum())
        cp = float((x * np.array([3.5 if di else 2.5 for (_, _, di) in species])).sum())
        z = float(zkm) * 1000.0
        comp.append((z, cp / cv, R_UNIV / M))
        temp.append((z, float(out[k, int(V.TEMPERATURE)])))
    t0 = temp[0][1]
    static = [(z, 0.0, 0.0, t0) for z in SUB_SURFACE_M]
    static += [(z, 0.0, 0.0, T) for z, T in temp]
    return comp, static


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="NRLMSIS 2.0 -> the quiet column of background.neutral (column form)",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    ap.add_argument("--lat", type=number, default="-30.25",
                    help="profile latitude, deg (default = ALO)")
    ap.add_argument("--lon", type=number, default="-70.74",
                    help="profile longitude, deg (default = ALO)")
    ap.add_argument("--when", default="2022-01-17T12:00",
                    help="UTC epoch YYYY-MM-DDThh:mm of the profile (a date alone "
                         "takes T00:00)")
    ap.add_argument("--z-top", type=float, default=1000.0, dest="z_top",
                    help="top altitude, km")
    ap.add_argument("--dz-low", type=float, default=2.0, dest="dz_low",
                    help="altitude step, km, below the 150 km composition transition")
    ap.add_argument("--dz-high", type=float, default=10.0, dest="dz_high",
                    help="altitude step, km, above the 150 km transition")
    ap.add_argument("--f107", type=number, default="150",
                    help="daily F10.7 (matches msis_run.py default)")
    ap.add_argument("--f107a", type=number, default="150",
                    help="81-day averaged F10.7 (matches msis_run.py default)")
    ap.add_argument("--ap", type=number, default="4",
                    help="Ap geomagnetic index (matches msis_run.py default)")
    ap.add_argument("--out", required=True,
                    help="output path: background.neutral for a quiet-column case, "
                         "column.neutral for the composition of a lattice build")
    ap.add_argument("--g0", type=number, default=None,
                    help="#gravity g0= token [m/s^2], copied unchanged; 0 states the "
                         "zero law (no --reff), any other value needs --reff")
    ap.add_argument("--reff", type=number, default=None,
                    help="#gravity reff= token [m], copied unchanged (with --g0)")
    ap.add_argument("--site-gravity", action="store_true",
                    help="state the GLATF law at --lat: the law of the reanalysis "
                         "chain's geopotential-to-geometric conversion there")
    a = ap.parse_args(argv)

    gravity = None
    if a.site_gravity:
        if a.g0 is not None or a.reff is not None:
            ap.error("--site-gravity replaces --g0/--reff; give one or the other")
        gravity = site_gravity(a.lat)
    elif a.g0 is not None:
        if float(a.g0) == 0.0:
            if a.reff is not None:
                ap.error("--g0 0 states the zero law, which takes no --reff")
            gravity = {"g0": a.g0}
        elif a.reff is None:
            ap.error("--g0 other than 0 needs --reff")
        else:
            gravity = {"g0": a.g0, "reff": a.reff}
    elif a.reff is not None:
        ap.error("--reff needs --g0")

    if a.dz_low <= 0.0 or a.dz_high <= 0.0:
        ap.error("--dz-low and --dz-high must be positive")
    if a.z_top <= Z_TRANSITION_KM:
        ap.error("--z-top (%.3g km) must exceed the %.0f km composition transition"
                 % (a.z_top, Z_TRANSITION_KM))
    when = a.when if "T" in a.when else a.when + "T00:00"

    import pymsis

    alts_km = np.unique(np.concatenate([
        np.arange(0.0, Z_TRANSITION_KM, a.dz_low),
        np.arange(Z_TRANSITION_KM, a.z_top + 1e-6, a.dz_high),
    ]))
    V = pymsis.Variable
    species = [(getattr(V, nm), M, di)
               for (nm, M, di) in _SPECIES_DEFS if hasattr(V, nm)]
    out = pymsis.calculate(np.array([np.datetime64(when)]), np.array([float(a.lon)]),
                           np.array([float(a.lat)]), alts_km,
                           np.full(1, float(a.f107)), np.full(1, float(a.f107a)),
                           np.full((1, 7), float(a.ap)), version=2.0)
    out = np.squeeze(out)  # (nalt, nvar)
    comp, static = column_rows(alts_km, out, species, V)

    prov = {"when": when, "f107": a.f107, "f107a": a.f107a, "ap": a.ap,
            "lat": a.lat, "lon": a.lon}
    wf.write_column(a.out, comp, static=(("z", "u", "v", "T"), static),
                    provenance=prov, gravity=gravity)

    print("wrote", a.out, "(%d composition rows, %d static rows, 0..%.0f km)"
          % (len(comp), len(static), alts_km[-1]))
    if gravity is not None:
        print("  #gravity", " ".join("%s=%s" % (k, wf.fmt(v)) for k, v in gravity.items()))
    for zq in (0, 50, 100, 150, 300, 500, 800, 1000):
        if zq <= alts_km[-1]:
            i = int(np.argmin(np.abs(alts_km - zq)))
            z, g, R = comp[i]
            T = static[i + len(SUB_SURFACE_M)][3]
            print(f"  z={z/1e3:6.0f}km  T={T:6.1f}K  gamma={g:.4f}  R={R:6.1f}")


if __name__ == "__main__":
    main()
