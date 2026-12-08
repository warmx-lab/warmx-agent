#!/usr/bin/env python3
"""One-shot consistent background driver (issue #16): the neutral column, the ion
composition and the matched wind commands at one epoch and one space weather.

Recurring task: a case reads background.neutral and, with the ionosphere,
background.iono; both, and a lattice built from reanalysis, must describe one
NRLMSIS state (the same f107/f107a/ap and epoch, the deck's iono_date/ut0_iono).
This driver runs gen_background_gas.py and gen_background_iono.py with one stamp
and prints the exactly-matched build_background.py command for a lattice.

  background.neutral  the quiet column (column form; gen_background_gas.py), the
                      background of a case at rest
  background.iono     the ion composition (gen_background_iono.py)

A lattice case runs the printed build_background.py command instead of staging
the quiet column: the builder writes its own composition column (column.neutral,
the same MSIS state at the build's reference point, with the gravity law of the
reanalysis height conversion) and the lattice background.neutral beside it, in
the same directory.  With --wind the driver runs that command and writes no quiet
column.  The solver compares the provenance of background.neutral and
background.iono with the deck and warns on a mismatch; rebuild them together.

HISTORICAL F10.7: the pipeline default (and the M6 campaign) baked in
f107 = f107a = 150, but the actual daily F10.7 in Jan 2022 was ~105. For a
publication run at that epoch pass --f107 105 --f107a 105 (with a matching --ap);
the 150 default is a placeholder, not the observed value.

Example (Jan-2022 ALO, historical flux):
    python3 gen_backgrounds.py --when 2022-01-17T12:00 --f107 105 --f107a 105 \
        --ap 6 --lat -30.25 --lon -70.74 --outdir ./alo
"""
import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def run(cmd):
    print("    $", " ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], check=True)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Build background.neutral and background.iono at one epoch and "
                    "print the matched lattice command (issue #16)",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    ap.add_argument("--when", default="2022-01-17T12:00",
                    help="shared epoch YYYY-MM-DDThh:mm (the deck iono_date + ut0_iono)")
    ap.add_argument("--f107", type=float, default=150.0,
                    help="daily F10.7 (Jan-2022 actual ~105; 150 is the placeholder)")
    ap.add_argument("--f107a", type=float, default=150.0, help="81-day averaged F10.7")
    ap.add_argument("--ap", type=float, default=4.0, help="Ap geomagnetic index")
    ap.add_argument("--lat", type=float, default=-30.25, help="profile latitude, deg")
    ap.add_argument("--lon", type=float, default=-70.74, help="profile longitude, deg")
    ap.add_argument("--z-top-gas", type=float, default=None, dest="z_top_gas",
                    help="quiet-column top alt, km (else gen_background_gas.py default)")
    ap.add_argument("--z-top-iono", type=float, default=None, dest="z_top_iono",
                    help="background.iono top alt, km (else gen_background_iono.py default)")
    ap.add_argument("--no-source", default=None, dest="no_source",
                    choices=("msis21", "none"),
                    help="iono NO column (issue #252): passed through to "
                         "gen_background_iono.py. Omitted = that script's "
                         "own default (msis21, a seventh nNO column, which "
                         "switches the solver's NO source from the in-code "
                         "Mitra form to the file); none = the legacy "
                         "six-column layout, which reproduces an archived "
                         "product byte for byte")
    ap.add_argument("--site-gravity", action="store_true",
                    dest="site_gravity",
                    help="state the GLATF gravity law at --lat in the quiet "
                         "column (passed through to gen_background_gas.py); "
                         "omitted = no #gravity line, the solver's default law")
    ap.add_argument("--frames", default=None,
                    help='iono composition frames (issue #133): "t0:t1:dt" '
                         "model-seconds lattice passed through to "
                         "gen_background_iono.py; the composition of "
                         "background.neutral is static, so only the ion "
                         "composition evolves")
    ap.add_argument("--frame-epochs", default=None, dest="frame_epochs",
                    help="iono composition frames: explicit epoch list "
                         "(passed through; see gen_background_iono.py)")
    ap.add_argument("--frame-times", default=None, dest="frame_times",
                    help="with --frame-epochs: explicit #t model seconds "
                         "(passed through)")
    ap.add_argument("--z-top", type=float, default=300.0, dest="z_top",
                    help="wind-product top alt, km (for the printed/run wind commands)")
    ap.add_argument("--bbox", nargs=4, type=float, default=None,
                    help="lat0 lat1 lon0 lon1 for the wind commands "
                         "(default: a +-2 deg box about --lat/--lon)")
    ap.add_argument("--outdir", default=".", help="output directory")
    ap.add_argument("--wind", action="store_true",
                    help="RUN build_background.py for a lattice (needs pymsis/xarray "
                         "+ credentials) in place of the quiet column; by default the "
                         "lattice commands are only printed")
    a = ap.parse_args(argv)

    outdir = os.path.abspath(a.outdir)
    os.makedirs(outdir, exist_ok=True)

    when = a.when
    if "T" not in when:
        when += "T00:00"
    date = when.split("T")[0]

    # every file gets the IDENTICAL stamp -- the whole point of the driver
    stamp = ["--when", when, "--f107", f"{a.f107:g}", "--f107a", f"{a.f107a:g}",
             "--ap", f"{a.ap:g}", "--lat", f"{a.lat:g}", "--lon", f"{a.lon:g}"]

    gas = [PY, os.path.join(HERE, "gen_background_gas.py"), *stamp,
           "--out", os.path.join(outdir, "background.neutral")]
    if a.z_top_gas is not None:
        gas += ["--z-top", f"{a.z_top_gas:g}"]
    if a.site_gravity:
        gas += ["--site-gravity"]
    iono = [PY, os.path.join(HERE, "gen_background_iono.py"), *stamp,
            "--out", os.path.join(outdir, "background.iono")]
    if a.z_top_iono is not None:
        iono += ["--z-top", f"{a.z_top_iono:g}"]
    # NO-column pass-through (issue #252): omitted leaves the underlying
    # script's own default, so this driver's behaviour tracks it.
    if a.no_source is not None:
        iono += ["--no-source", a.no_source]
    # composition-frames pass-through (issue #133): the shared --when stays
    # the single model-time-0 epoch for gas + iono + the wind commands (the
    # issue #16 invariant); only the iono product carries the frames layer.
    if a.frames is not None:
        iono += ["--frames", a.frames]
    if a.frame_epochs is not None:
        iono += ["--frame-epochs", a.frame_epochs]
    if a.frame_times is not None:
        iono += ["--frame-times", a.frame_times]

    build_rc = 0
    try:
        if not a.wind:
            print("=== background.neutral (the quiet column) ===")
            run(gas)
        print("=== background.iono ===")
        run(iono)
    except (subprocess.CalledProcessError, OSError) as ex:
        # report but still print the wind commands, so the driver stays useful
        print(f"\nERROR building the profile files: {ex}", file=sys.stderr)
        build_rc = 1

    # ---- the lattice: exactly-matched command lines ----
    if a.bbox:
        bbox = [f"{x:g}" for x in a.bbox]
    else:
        bbox = [f"{a.lat - 2:g}", f"{a.lat + 2:g}", f"{a.lon - 2:g}", f"{a.lon + 2:g}"]
    grid = ["--z0", "100", "--z1", f"{a.z_top:g}", "--dz", "10",
            "--f107", f"{a.f107:g}", "--f107a", f"{a.f107a:g}", "--ap", f"{a.ap:g}"]
    # single-day placeholder window (--start == --end); widen --end for a time series
    msis_cmd = [PY, os.path.join(HERE, "msis_run.py"), "--start", date, "--end", date,
                "--bbox", *bbox, *grid]
    hwm_cmd = [PY, os.path.join(HERE, "hwm_run.py"), "--start", date, "--end", date,
               "--bbox", *bbox, *grid]
    bb_cmd = [PY, os.path.join(HERE, "build_background.py"), "--start", date, "--end", date,
              "--bbox", *bbox, "--z-top", f"{a.z_top:g}", "--when", when,
              "--f107", f"{a.f107:g}", "--f107a", f"{a.f107a:g}", "--ap", f"{a.ap:g}",
              "--outdir", outdir]

    print("\n=== a lattice background.neutral (matched f107/epoch -- issue #16) ===")
    print("# End-to-end (column.neutral, msis_run/hwm_run -> merge_wind -> stabilize_wind;")
    print("# when=/f107= in the block). Widen --end for a time series:")
    print("   $", " ".join(str(c) for c in bb_cmd))
    print("# or the individual adapters feeding a custom merge_wind.inp:")
    print("   $", " ".join(str(c) for c in msis_cmd))
    print("   $", " ".join(str(c) for c in hwm_cmd))

    if a.wind:
        if build_rc != 0:
            print("\n--wind: skipped (profile build failed above).", file=sys.stderr)
            return build_rc
        try:
            import pymsis  # noqa: F401
        except Exception as ex:
            print(f"\n--wind: build_background deps not importable ({ex}); "
                  f"command printed only.", file=sys.stderr)
            return build_rc
        print("\n=== RUN build_background.py ===")
        run(bb_cmd)

    return build_rc


if __name__ == "__main__":
    sys.exit(main())
