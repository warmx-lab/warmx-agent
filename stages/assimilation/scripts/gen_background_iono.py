#!/usr/bin/env python3
"""Generate background.iono (z, nO, nN2, nO2, nH, nN[, nNO]) for WARM-X.

The WARM-X ionosphere module (ionospheric_dynamics.f, i_ionosphere >= 1) reads
this file (iono_read_atmos) and log-density-splines the neutral composition
profiles onto its z levels; at run time each profile is scaled by the local
resolved bulk-density ratio rho/rho_bg(z) (frozen-neutral perturbation rule).

NO COLUMN (issue #252): by default a seventh column nNO is written, sampled
from NRLMSIS 2.1 (whose NO species carries the SNOE/ACE empirical basis --
the climatological level the Mitra (1968) two-term approximation
underestimates by 1.5-2.5 orders near 100-110 km).  The solver sniffs the
column count: a 6-column (5-species) file reproduces the historical
behavior bit-for-bit (NO from the in-code Mitra form off the local neutral
temperature, exactly as GEMINI3D does); a 7-column file supplies NO through
the same log-spline + bulk-density scaling as the other species.  The five
legacy species remain sampled from NRLMSIS 2.0, so regenerating a product
with --no-source msis21 changes ONLY the appended column: the five legacy
species are sampled from version 2.0 in their own call, so their formatted
columns are byte-identical by construction (verified against the archived
ALO2D product).  --no-source none reproduces the legacy 6-column layout exactly.

Columns (one '#' header line, z in METERS, densities in m^-3):
    z  nO  nN2  nO2  nH  nN  [nNO]

MULTI-EPOCH COMPOSITION FRAMES (issue #133): with --frames or --frame-epochs
the file carries the issue #53 frames layer -- a '#frames N' header line and one
'#t <model-seconds>' block per epoch -- which the solver log-interpolates in
time once per ion macro step.  Two mutually exclusive modes:

  --frames "t0:t1:dt"   model-seconds lattice (t0 normally 0); frame f is
                        sampled at UT epoch (--when + t_f seconds).  The
                        physically-anchored mode for production time series.
  --frame-epochs "E1,E2,..."  explicit epoch list; model times default to
                        (E_f - E_1) seconds.  With --frame-times "t1,t2,..."
                        the epoch and model-time axes are decoupled (gate
                        vehicles compress a diurnal swing onto a short leg).

The provenance stamp is always the MODEL-TIME-0 epoch: the solver's
iono_comp_prov_check compares the stamp directly against the deck's
iono_date/ut0_iono with no model-time offset, so --frames requires t0 = 0
(or an explicit --when equal to the deck epoch), and --frame-times with
t_1 /= 0 requires an explicit --when.  A single-frame specification emits
the legacy single-epoch layout byte-identically to the no-frames path.

CONSISTENCY RULE: --when must be the deck's iono_date (+ ut0_iono time of day),
and --f107/--f107a must equal the deck's f107/f107a; pair this file with a
background.neutral whose composition gen_background_gas.py wrote at the SAME
--when/--f107/--f107a/--ap so the neutral thermodynamics and the ion composition
describe one mutually-consistent MSIS state.  The solver checks this at init
beyond the provenance stamps (iono_comp_prov_check + iono_comp_coher_check,
issue #185): the species-implied mean gas constant of this file's columns is
compared against the R(z) of background.neutral's #composition over the ion
band up to 450 km, warning above 5% relative deviation (the check carries the nNO term when the column is
present).  (The 450-km ceiling accounts for this file's He
omission -- the five GEMINI species, plus the optional NO -- whose
mass-4 contribution raises the
full-MSIS R by ~5% at 550 km and 22% at 700 km on a consistent pair.)  (Defaults mirror gen_background_gas.py /
msis_run.py: --f107 150, --f107a 150, --ap 4.)  The composition of
background.neutral is static (one table); a multi-frame background.iono evolves
the ion composition alone, and (two-way) arms the tracked companion reference.

The altitude grid is fine (--dz-low km) through the 150 km composition
transition, then coarser (--dz-high km) up to --z-top km (default 700 km so a
600-km deck's top ghost levels stay inside the table).  Densities are floored
at 1e3 m^-3 (MSIS returns NaN/0 for H and N at low altitude) so the reader's
log-space spline stays smooth.

Example (ALO / 2DAndes defaults; only --out is required):
    python3 gen_background_iono.py --out /path/to/case/background.iono
    python3 gen_background_iono.py --lat -30.25 --lon -70.74 \
        --when 2022-01-17T12:00 --f107 150 --f107a 150 --out ./background.iono
Hourly production series over a 6-h window plus one guard frame:
    python3 gen_background_iono.py --when 2025-05-28T21:00 \
        --frames "0:25200:3600" --out ./background.iono
"""
import argparse

import numpy as np

Z_TRANSITION_KM = 150.0  # composition transition: fine grid below, coarse above
DENS_FLOOR = 1.0e3       # m^-3; degenerate fallback only (see _rows_for)
WHEN_DEFAULT = "2022-01-17T12:00"
FRAME_WARN = 200         # advisory: every rank re-reads the whole file at init

# output species order expected by iono_read_atmos: O, N2, O2, H, N
_SPECIES = ["O", "N2", "O2", "H", "N"]


def _norm_when(w):
    """Normalize an ISO date[ T]time to the full YYYY-MM-DDThh:mm form the
    solver's fixed-offset stamp parser needs (a bare date or an
    hour-precision form parses to sentinels there, silencing the issue
    #16 checks for the wrong reason).  Canonicalized through
    np.datetime64 at minute precision, so space separators and
    hour-precision inputs land on the exact 16-character form."""
    w = w.strip().replace(" ", "T", 1)
    if "T" not in w:
        w += "T00:00"
    try:
        return str(np.datetime64(w, "m"))
    except ValueError:
        raise SystemExit(
            "ERROR: unparseable date/time %r (want YYYY-MM-DD[Thh:mm])" % w)


def _sample(epochs, alts_km, lat, lon, f107, f107a, ap, version=2.0):
    """MSIS profiles for a list of epochs.  Explicit reshape, never
    np.squeeze: squeeze collapses the time axis at N == 1.  version
    2.0 is the pinned source of the five legacy species (byte-exact
    reproduction of archived products); 2.1 supplies NO only."""
    import pymsis

    nt = len(epochs)
    out = pymsis.calculate(np.array(epochs), np.array([lon]),
                           np.array([lat]), alts_km,
                           np.full(nt, f107), np.full(nt, f107a),
                           np.full((nt, 7), ap), version=version)
    return np.asarray(out).reshape(nt, alts_km.size, 11)


def _rows_for(sources, alts_km):
    """Rows (z_m, n_1..n_N) for one frame; sources is a list of
    (frame_2d, varid) pairs, so columns may come from different MSIS
    versions (the NO column samples 2.1 while the legacy five stay
    on 2.0 -- see the module docstring).

    Below the lowest level where MSIS returns a positive density for a
    species (atomic O, H and N are zeroed below their production
    regions) the column is filled by a per-species LOG-LINEAR
    (exponential) downward continuation of that species' own profile:
    the scale is taken from the two lowest valid levels and applied to
    every level beneath them.  A constant floor there would meet the
    physical profile at a corner in log space, and the solver resamples
    this table with a natural log-spline over the whole 0-700 km range
    (iono_read_atmos), which rings across such a corner -- measured at
    3.07x on atomic N at z = 92.25 km and 0.66x on atomic H at
    z = 80.25 km, i.e. inside the ion band.  A continuation has no
    slope discontinuity, so the spline has nothing to ring against.
    N2 and O2 are positive at every level and are untouched; the
    continued values far below a species' valid range are a smooth
    mathematical continuation, not a physical density claim.  The
    constant DENS_FLOOR survives only as the degenerate fallback for a
    species with no valid level at all.
    """
    z_m = np.asarray(alts_km, dtype=float) * 1000.0
    cols = []
    for frame, v in sources:
        n = np.array([float(np.nan_to_num(frame[k, v], nan=0.0))
                      for k in range(z_m.size)])
        good = np.nonzero(n > 0.0)[0]
        if good.size == 0:
            n[:] = DENS_FLOOR
        elif good[0] > 0:
            k0 = good[0]
            k1 = good[1] if good.size > 1 else k0
            if k1 > k0 and z_m[k1] > z_m[k0]:
                slope = ((np.log(n[k1]) - np.log(n[k0]))
                         / (z_m[k1] - z_m[k0]))
            else:
                slope = 0.0
            # Clip the continuation so a short two-point scale
            # height cannot overflow float64 (an "INF" token would
            # reach the file); the bounds sit far outside any
            # physical density, so the clip is inert for real
            # profiles and the arithmetic is unchanged from the
            # deployed products wherever the result was in bounds.
            with np.errstate(over="ignore"):
                n[:k0] = np.clip(
                    n[k0] * np.exp(slope * (z_m[:k0] - z_m[k0])),
                    1.0e-30, 1.0e30)
        # An interior zero (or NaN -> 0) ABOVE the onset level would
        # reach the solver's natural log-spline (iono_read_atmos) as
        # log(0): restore the constant floor for any remaining
        # non-positive entry.  Byte-inert for well-formed MSIS
        # columns, which are strictly positive above their onset.
        n = np.where(n > 0.0, n, DENS_FLOOR)
        if not np.isfinite(n).all():
            raise SystemExit("gen_background_iono: non-finite density "
                             "in a converted column (varid %r)" % (v,))
        cols.append(n)
    return [(z_m[k], *(c[k] for c in cols)) for k in range(z_m.size)]


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="NRLMSIS -> WARM-X background.iono "
                    "(z, nO, nN2, nO2, nH, nN from 2.0; optional nNO from 2.1)",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    ap.add_argument("--lat", type=float, default=-30.25,
                    help="profile latitude, deg (default = ALO)")
    ap.add_argument("--lon", type=float, default=-70.74,
                    help="profile longitude, deg (default = ALO)")
    ap.add_argument("--when", default=None,
                    help="ISO date/datetime of MODEL TIME 0; MUST match the "
                         "deck iono_date/ut0_iono (default: %s)" % WHEN_DEFAULT)
    ap.add_argument("--frames", default=None,
                    help='multi-epoch mode: "t0:t1:dt" model-seconds lattice; '
                         "frame f sampled at (--when + t_f)")
    ap.add_argument("--frame-epochs", default=None, dest="frame_epochs",
                    help='multi-epoch mode: comma-separated ISO epoch list; '
                         "model times default to (E_f - E_1) seconds")
    ap.add_argument("--frame-times", default=None, dest="frame_times",
                    help='with --frame-epochs: comma-separated model seconds '
                         "for the #t axis (decouples the two axes)")
    ap.add_argument("--z-top", type=float, default=700.0, dest="z_top",
                    help="top altitude, km (keep above the deck domain top)")
    ap.add_argument("--dz-low", type=float, default=2.0, dest="dz_low",
                    help="altitude step, km, below the 150 km composition transition")
    ap.add_argument("--dz-high", type=float, default=10.0, dest="dz_high",
                    help="altitude step, km, above the 150 km transition")
    ap.add_argument("--f107", type=float, default=150.0,
                    help="daily F10.7; MUST match the deck f107")
    ap.add_argument("--f107a", type=float, default=150.0,
                    help="81-day averaged F10.7; MUST match the deck f107a")
    ap.add_argument("--ap", type=float, default=4.0,
                    help="Ap geomagnetic index (matches the neutral column's run)")
    ap.add_argument("--no-source", default="msis21", dest="no_source",
                    choices=("msis21", "none"),
                    help="NO column source: msis21 = append an nNO column "
                         "from NRLMSIS 2.1 (default; the solver then uses "
                         "it instead of the in-code Mitra form); none = "
                         "legacy 6-column layout (solver falls back to "
                         "Mitra)")
    ap.add_argument("--out", required=True,
                    help="output background.iono path (REQUIRED)")
    a = ap.parse_args(argv)

    if a.dz_low <= 0.0 or a.dz_high <= 0.0:
        ap.error("--dz-low and --dz-high must be positive")
    if a.z_top <= Z_TRANSITION_KM:
        ap.error("--z-top (%.3g km) must exceed the %.0f km composition transition"
                 % (a.z_top, Z_TRANSITION_KM))
    if a.frames is not None and a.frame_epochs is not None:
        ap.error("--frames and --frame-epochs are mutually exclusive")
    if a.frame_times is not None and a.frame_epochs is None:
        ap.error("--frame-times needs --frame-epochs")

    when = _norm_when(a.when) if a.when is not None else None

    # ---- resolve the (epoch, model-time) frame axes -------------------
    if a.frames is not None:
        parts = a.frames.split(":")
        if len(parts) != 3:
            ap.error('--frames must be "t0:t1:dt"')
        try:
            t0, t1, dt = (float(p) for p in parts)
        except ValueError:
            ap.error("--frames fields must be numbers")
        if dt <= 0.0:
            ap.error("--frames dt must be positive")
        if t1 < t0:
            ap.error("--frames t1 must be >= t0")
        if t0 != 0.0 and when is None:
            ap.error("--frames with t0 /= 0 needs an explicit --when "
                     "(the provenance stamp is the model-time-0 epoch)")
        times = []
        t = t0
        while t <= t1 + 1e-9:
            times.append(t)
            t += dt
        if when is None:
            when = WHEN_DEFAULT
        base = np.datetime64(when)
        epochs = [base + np.timedelta64(int(round(tv * 1000)), "ms")
                  for tv in times]
    elif a.frame_epochs is not None:
        epochs = [np.datetime64(_norm_when(e))
                  for e in a.frame_epochs.split(",") if e.strip()]
        if len(epochs) < 1:
            ap.error("--frame-epochs is empty")
        if a.frame_times is not None:
            try:
                times = [float(t) for t in a.frame_times.split(",")]
            except ValueError:
                ap.error("--frame-times fields must be numbers")
            if len(times) != len(epochs):
                ap.error("--frame-times length must match --frame-epochs")
        else:
            times = [float((e - epochs[0]) / np.timedelta64(1, "s"))
                     for e in epochs]
        if times[0] != 0.0 and when is None:
            ap.error("--frame-times with t_1 /= 0 needs an explicit --when "
                     "(the provenance stamp is the model-time-0 epoch)")
        if when is None:
            # t_1 == 0: the first frame IS the model-time-0 state
            when = str(epochs[0].astype("datetime64[m]"))
    else:
        if when is None:
            when = WHEN_DEFAULT
        epochs = [np.datetime64(when)]
        times = [0.0]

    if len(times) > 1:
        for f in range(1, len(times)):
            if times[f] <= times[f - 1]:
                ap.error("frame model times must be strictly increasing "
                         "(the solver refuses equal or decreasing #t values)")
    if len(times) > FRAME_WARN:
        print("WARNING: %d frames; every rank re-reads and re-splines the "
              "whole file at init" % len(times))

    alts_km = np.unique(np.concatenate([
        np.arange(0.0, Z_TRANSITION_KM, a.dz_low),
        np.arange(Z_TRANSITION_KM, a.z_top + 1e-6, a.dz_high),
    ]))

    import pymsis
    V = pymsis.Variable
    varids = [int(getattr(V, nm)) for nm in _SPECIES]

    out = _sample(epochs, alts_km, a.lat, a.lon, a.f107, a.f107a, a.ap)
    with_no = (a.no_source == "msis21")
    if with_no:
        out21 = _sample(epochs, alts_km, a.lat, a.lon, a.f107, a.f107a,
                        a.ap, version=2.1)
        v_no = int(V.NO)

    def _srcs(fr):
        srcs = [(out[fr], v) for v in varids]
        if with_no:
            srcs.append((out21[fr], v_no))
        return srcs

    nfr = len(times)
    with open(a.out, "w") as f:
        # provenance stamp: parsed (warn-only) by iono_read_atmos and
        # cross-checked against the deck's iono_date/ut0_iono/f107.
        # It must precede the first '#t' block (the header-scan contract)
        # and always carries the MODEL-TIME-0 epoch.
        # NOTE: binaries older than the 2026-07 debt campaign parse a
        # second '#' line as data and abort -- regenerate, don't mix;
        # binaries older than 6a8ba26 have no '#frames' layer at all.
        prov = ("# provenance when=%s f107=%g f107a=%g ap=%g "
                "lat=%g lon=%g"
                % (when, a.f107, a.f107a, a.ap, a.lat, a.lon))
        if with_no:
            prov += " nosrc=msis2.1"
        f.write(prov + "\n")
        if nfr > 1:
            f.write("#frames %d\n" % nfr)
        hdr = ("#     z          nO           nN2          nO2"
               "          nH           nN")
        if with_no:
            hdr += "          nNO"
        f.write(hdr + "\n")
        for fr in range(nfr):
            if nfr > 1:
                f.write("#t %.6f\n" % times[fr])
                # annotation only: must not contain the word provenance
                # and must not open like a '#t <number>' frame line
                f.write("# frame %d of %d  epoch %s\n"
                        % (fr + 1, nfr,
                           str(epochs[fr].astype("datetime64[s]"))))
            fmt = "  %.4E" * (6 + (1 if with_no else 0)) + "\n"
            for r in _rows_for(_srcs(fr), alts_km):
                f.write(fmt % r)

    # sanity summary
    def at(fr, zkm):
        i = int(np.argmin(np.abs(alts_km - zkm)))
        rows = _rows_for(_srcs(fr), alts_km)
        z, nO, nN2, nO2, nH, nN = rows[i][:6]
        line = (f"z={z/1e3:6.0f}km  nO={nO:.2e}  nN2={nN2:.2e}  "
                f"nO2={nO2:.2e}  nH={nH:.2e}  nN={nN:.2e}")
        if with_no:
            line += f"  nNO={rows[i][6]:.2e}"
        return line

    if nfr == 1:
        print("wrote", a.out, f"({alts_km.size} levels, 0..{alts_km[-1]:.0f} km)")
    else:
        print("wrote", a.out,
              f"({nfr} frames, {alts_km.size} levels, "
              f"t = [{times[0]:g}, {times[-1]:g}] s, "
              f"epochs {epochs[0].astype('datetime64[s]')} .. "
              f"{epochs[-1].astype('datetime64[s]')})")
    for zq in (0, 100, 150, 250, 300, 400, 600):
        if zq <= alts_km[-1]:
            print("  " + at(0, zq))
    if nfr > 1:
        print("  last frame:")
        for zq in (250, 300):
            if zq <= alts_km[-1]:
                print("  " + at(nfr - 1, zq))


if __name__ == "__main__":
    main()
