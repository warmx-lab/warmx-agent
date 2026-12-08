#!/usr/bin/env python3
"""End-to-end WARM-X background builder: realistic-fused OR idealized-analytic.

Two construction MODES x two FORMS:
  --mode realistic (default)  data-fused: planner -> per-source adapters ->
                              convert_assim_data.py -> merge_wind -> stabilize_wind
  --mode idealized            analytic background via idealized_background.py
                              (skips download/convert/merge)
  --form 4d (default)         full [X,Y,Z,t] field
  --form 2d                   single column [Z,t] (Nxwind=Nywind=1) at a reference
                              point -- the station for meteor builds; every source
                              is aggregated to one column at the common reference
                              lat/lon.
Both forms write background.neutral in its lattice form
(skill/stages/assimilation/reference/background-neutral.md); stabilize_wind writes
background.neutral_stable, the file a run stages as background.neutral.

Realistic 4-D (unchanged behavior):
  build_background.py --bbox -38 -28 -75 -65 --z-top 300 \
      --start 2024-10-01 --end 2024-10-03 --composition default --outdir ./andes

Realistic 2-D with meteor radar (CONDOR) over the MLT (80-100 km):
  build_background.py --form 2d --composition default-meteor --station ALO \
      --bbox -32 -28 -72 -69 --z-top 200 --start 2024-03-20 --end 2024-03-22 \
      --dt-hours 1 --outdir ./alo

Realistic 2-D meteor with JAWARA temperature in the MLT (CONDOR U/V + JAWARA T,
70-110 km) instead of MSIS T:
  build_background.py --form 2d --composition default-meteor-jt --station ALO \
      --bbox -38 -28 -75 -65 --z-top 300 --start 2024-01-01 --end 2024-01-02 \
      --outdir ./alo_jt

Idealized analytic column:
  build_background.py --mode idealized --z-top 200 --outdir ./ideal

Time window (--start/--end/--dt-hours): the window runs from 00:00 on --start
THROUGH (24 - dt_hours):00 on --end (the end date is INCLUSIVE of its whole day),
so --start 2022-01-16 --end 2022-01-19 --dt-hours 3 yields 00Z Jan-16 .. 21Z Jan-19
= 93 h / 32 frames, NOT 72 h / 25 frames. For a strict N-day window ending at 00Z,
set --end to the day BEFORE (or accept the superset; the solver just uses the frames
it needs over its integration). Verify the built header: Time[t0:t1] + Ntwind.

Composition cap: merge_wind has a COMPILE-TIME 4-source limit (#define N_MAX 4), so a
plan needs <=4 merge layers. `default-meteor-jt` already fills all 4 (era / jawara
40-70 / condor+jawara_t 70-110 / hwm+msis 110-z_top) -- it gives JAWARA only 40-70 km
and uses HWM/MSIS for 110-z_top. A 5-band blend (e.g. JAWARA in BOTH 40-70 AND
110-140 km, with CONDOR overlaying winds 70-110) EXCEEDS the cap; it needs either
recompiling merge_wind with a larger N_MAX (unvalidated; a source would also repeat)
or accepting the canned 4-source stack.

Composition and gravity. merge_wind reads the composition table (gamma(z), R(z)),
the gravity law and the provenance of the product from the composition column
`column.neutral` in the build directory, integrates the pressure block against
them and copies them into the lattice's preamble. The realistic path writes that
column itself (gen_background_gas.py: the NRLMSIS 2.0 column at the reference
point, at --when and the --f107/--f107a/--ap of the build) with `#gravity` stating
the GLATF law at the reference latitude, the law with which the chain converts
the reanalysis sources' geopotential heights to geometric height
(runmodel_common.py). The idealized path states its own composition and law
(idealized_background.py).

Blend seams (issue #207). A merge seam hands over from the lower source to
the upper one across the ramp z_blend +/- dz_blend, and merge_wind evaluates
the LOWER source up to z_blend+dz_blend and the UPPER source down to
z_blend-dz_blend -- past the last node on either side the interpolating
spline extrapolates its end cubic with no diagnostic. Four surfaces here:
  * `--z-blend` / `--dz-blend` set the seams explicitly, in KILOMETRES, one
    value per seam, ascending; `--dz-blend` is the HALF-width, so a ramp
    runs z_blend-dz_blend .. z_blend+dz_blend. Omitted, the centres are the
    layer band tops and the half-widths the registry `blend_dz_km` FLOOR, as
    before. A stated seam also sets the generation base of the run-model
    layer above it (see below).
  * `--blend-policy` (default `clamp`) gates the resolved keys against the
    CONVERTED sources, immediately after the convert loop -- the first point
    in the chain where the real per-frame data spans exist. `clamp` keeps the
    stated seams and refuses one whose ramp reaches past a source's measured
    span; `auto` re-places each seam inside its admissible window and sizes
    the half-width from the measured source disagreement; `report` records
    without refusing.
  * `--accept-seam-shortfall` lets an `auto` build proceed when the window
    cannot host the half-width the shear-target rule asks for. Without it
    that shortfall is a refusal, not a log line (issue #363). Since issue
    #365 `auto` first regenerates a run-model layer lower and re-resolves
    (see below), so a shortfall that survives is imposed EITHER by the
    sources -- the lower source's measured data top, a stated `--payload-top`
    floor, or the ramp of the seam below, none of which a lower generation
    base moves -- OR by the iteration bound `--run-model-regen-max`, which
    the refusal distinguishes and names. It accepts a ramp NARROWER than the
    target, never a ramp the sources cannot host: a seam whose admissible
    window is empty is refused whatever the flag says.
  * after the build, `seam_shear_table` prints the |dU/dz| / |dV/dz| and the
    horizontal-vector |dUh/dz| the product actually carries across each ramp
    and its two ambient neighbours (the FLAGGED verdict is computed on
    |dUh/dz|), so a hand-over artifact is visible without a separate
    analysis pass.
The resolved plan is written next to `merge_wind.inp` as `plan.json`;
`merge_wind.inp` remains the reproduction artifact.

Generation base of a run-model layer (issues #363, #365). HWM/MSIS are
computed, not downloaded, so the builder chooses the base of their ladder
before the merge runs -- `run_model_z0`, from the layer band base and the
half-width of the seam under it. Reading the REQUESTED half-width there while
`auto` widened the ramp afterwards made the width its own constraint: the
ramp could never be wider than the headroom reserved before it was sized. The
base follows the seam the plan states (`ramp_lo - blend_margin_km`, whichever
is lower), the ramp window keeps the same clearance at its bottom as at its
top, and the invariant -- the layer's lowest node at or below the foot of its
ramp -- is re-checked against the resolved seams after the gate.

Under `--blend-policy auto` there is no stated seam to follow, so the base is
settled by iteration instead (`resolve_run_model_bases`, issue #365): the
gates run with the shortfall refusal deferred, a seam whose resolved
half-width falls short of the width rule AND whose window floor is the upper
layer's own generated data bottom has the base the wanted ramp needs derived
from the window ceiling and the requested centre, the layer is regenerated
from that base and re-converted, and the gates run again. The loop stops on
its FIXED POINT -- the pass on which no base moves -- and
`--run-model-regen-max` (default 8) is the safety bound for a request that
keeps deepening. A seam whose window is EMPTY, the extreme case of the same
circularity (the generated base plus its clearance above the lower source's
data top less one), is deferred the same way rather than refused, with
the width it asks
for measured on the raw overlap band of the two sources; the final gate still
refuses an empty window regeneration could not open. Every pass, the bound
and the reason the loop stopped are printed and recorded in plan.json under
`blend_report['run_model_iterations']`. A stated seam remains the way to
place the hand-over by hand; it is no longer the way to buy a wider ramp
under `auto`.

Horizontal / time lattice (issue #220). Source 1 of the merge carries the
product's x/y/t lattice and every later source is splined onto it, so a source
whose bounding box or time window is short of source 1's is cubic-extrapolated
over the uncovered nodes. `--lattice-policy` (default `refuse`) measures that
on the converted grid.<layer> files in the same place in the chain as the
blend gate; `report` records the finding instead of refusing. The lattice is
never clamped to the intersection -- it is the delivered product's own grid.

Env: the stage's interpreter (the site profile names it). Credentials per source
(ERA5 ~/.cdsapirc, MERRA-2 ~/.netrc+~/.dodsrc, JAWARA ~/.jawararc; CONDOR
none/public Zenodo). The patched
merge_wind / stabilize_wind are located via WARMX_SRC
(default ~/warmx/src) as BUILT BINARIES -- this script compiles nothing, so
the Fortran it runs is whatever `make` produced from the sources of src/ in that tree.
There is exactly one copy of the Fortran: merge_wind.f in the WARM-X tree
(the stale scripts/merge_wind.f snapshot was deleted with issue #220 -- it had
drifted 597 lines behind and nothing read it). HWM14 data via HWM14_DATA (see
hwm_run.py).
"""
import argparse
import glob
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import planner as P  # noqa: E402

PY = sys.executable

# Single source of truth for the patched WARM-X build (merge_wind / stabilize_wind):
# the WARMX_SRC env var, else one documented default. Relocate via export WARMX_SRC=<tree>/src.
WARMX_SRC = os.environ.get("WARMX_SRC") or os.path.expanduser("~/warmx/src")

# DEFAULT bound on the adapter-iteration loop of resolve_run_model_bases
# (issue #365); `--run-model-regen-max` restates it per build.
#
# The loop's normal termination is its FIXED POINT -- the pass on which no
# generation base moves -- and the count is only the safety bound for a
# request that keeps deepening.  A pass reveals the source disagreement below
# the layer's previous base (the width rule cannot be evaluated where the
# layer does not yet hold data), so the request deepens while that
# disagreement grows downward, with contracting steps: measured on the
# 2023-01 ALO window, 115 -> 96 -> 90 -> 86 km (19, 6, 4 km) with the width
# rule satisfied at the third pass, and in ONE pass on each of the three NZ2D
# windows of the same suite.  The flagship therefore consumed the historical
# bound of 3 exactly, which left no headroom for a window whose disagreement
# grows a little faster downward; the default is 8.  Each pass costs one
# HWM14 + NRLMSIS run and one convert of the layer (no download), so the
# count stays finite, and a plan that has not reached its width by the bound
# is refused by the final gate with the iterations and the bound named.
RUN_MODEL_REGEN_MAX = 8


def run(cmd, cwd=None):
    print("    $", " ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], cwd=cwd, check=True)


def sh(script, args, cwd=None):
    run([PY, os.path.join(HERE, script)] + [str(a) for a in args], cwd=cwd)


def find_exe(name):
    p = os.path.join(WARMX_SRC, name)
    if os.path.isfile(p) and os.access(p, os.X_OK):
        return p
    sys.exit(f"ERROR: {name} not found/executable in {WARMX_SRC} "
             f"(set WARMX_SRC to the WARM-X src dir with the patched merge_wind/stabilize_wind).")


def times_csv(dt_hours):
    return ",".join(f"{h:02d}:00" for h in range(0, 24, int(dt_hours)))


def run_model_z0(band_lo_km, dz_below_km=0.0, margin_km=2.0, ramp_lo_km=None):
    """Base altitude of a run-model source's generated grid [km].

    A run-model layer (HWM/MSIS) is generated only where the plan needs it,
    but merge_wind splines it down to the base of the ramp under it,
    z_blend - dz_blend, which is dz_below BELOW the layer band base.  The
    historical fixed 10 km of headroom therefore left the source
    extrapolating below its own lowest node for any half-width past 10 km.
    The headroom is now max(10, dz_below + margin), so the generated grid
    always reaches under the ramp; at the registry default half-width the
    expression returns 10 and reproduces the historical base exactly.

    That expression measures the headroom from the layer BAND base, which
    coincides with the ramp base only while the seam centre sits at the band
    edge -- the default placement.  A seam the plan states lower (an explicit
    --z-blend, or a centre a previous resolve moved down) puts the ramp base
    below band_lo - dz_below, and the layer would again be splined under its
    own lowest node (issue #363).  `ramp_lo_km` is the RESOLVED ramp base
    z_blend - dz_blend: given, the generated base is additionally held at or
    below ramp_lo - margin, so the layer's lowest node always sits at least
    one margin under the foot of the ramp it hands over across.  Omitted, or
    equal to the default placement band_lo - dz_below, the returned value is
    unchanged, so the registry-default path reproduces the historical base.
    """
    base = max(float(band_lo_km) - max(10.0, float(dz_below_km)
                                       + float(margin_km)), 0.0)
    if ramp_lo_km is not None:
        base = min(base, float(ramp_lo_km) - float(margin_km))
    return max(base, 0.0)


def read_wind_file(path):
    """(header, body, z_km) of a lattice background.neutral; any other file is
    refused naming what it is.

    body is a read-only float32 memory map of shape (Nt, nvar, Nz, Ny, Nx) --
    a full 4-D product is never materialised in memory, so a caller reduces
    frame by frame.  z_km is the real vertical ladder: the explicit
    coordinate array when the file carries one, else the header range.  The
    file is read by wind_file.read_lattice, the stage's one reader of the
    format (every rule of the specification, the size a header describes
    included), so the readers of the stage cannot drift apart.
    """
    import wind_file
    W = wind_file.read_lattice(path)
    return W.header, W.body, W.z_m / 1000.0


def seam_shear_table(path, plan, out=None, target=3.0):
    """Report the vertical wind shear a merged product carries at each seam.

    For every blend seam the table gives mean and maximum |dU/dz|, |dV/dz|
    and |dUh/dz| -- the magnitude of the HORIZONTAL shear vector,
    hypot(|dU/dz|, |dV/dz|), which is the quantity the FLAGGED verdict below
    is computed on, and not a shear of the vertical velocity -- over three
    bands: [zb-3dz, zb-dz) below the ramp, [zb-dz, zb+dz) the ramp itself,
    [zb+dz, zb+3dz) above it, plus a whole-column maximum row.  Reductions
    run over every column and frame.
    Gradients are formed as diff(U)/diff(z) on the file's real ladder, so a
    stretched vertical grid is handled, and each difference is attributed to
    the midpoint of its interval.

    A seam is flagged when the ramp band's maximum |dUh/dz| exceeds both
    `target` and twice the larger of its two neighbouring bands: an artifact
    of the hand-over stands out against the ambient shear on both sides,
    while a seam placed inside a genuinely sheared layer does not.
    `out` defaults to the CURRENT sys.stdout (resolved per call, not frozen
    at import) so the table follows a redirected stream.  The file is reduced
    one frame at a time, so peak memory is one frame's gradient field rather
    than the whole product.  Returns the rows as dicts.
    """
    import numpy as np
    out = sys.stdout if out is None else out
    H, body, z = read_wind_file(path)
    rows = []
    if z.size < 2 or body.shape[1] < 2:
        print(f"seam shear table: {os.path.basename(path)} carries no U/V "
              f"pair on a multi-level grid; skipped", file=out)
        return rows
    dz = np.diff(z)
    zc = 0.5 * (z[:-1] + z[1:])

    # One pass over the frames accumulating per-band sums, counts and maxima.
    # Bands are registered first so a frame is read exactly once.
    specs, masks = [], []

    def register(lo, hi, seam, name):
        m = (zc >= lo) & (zc < hi)
        if not m.any():
            return None
        r = {"seam": seam, "band": name, "lo_km": float(lo),
             "hi_km": float(hi), "n_levels": int(m.sum())}
        specs.append(r)
        masks.append(m)
        return r

    print(f"seam shear table: {os.path.basename(path)}  "
          f"(target {target:g} m/s/km)", file=out)
    zb = plan.get("z_blend_km", []) if plan else []
    dzb = plan.get("dz_blend_km", []) if plan else []
    trios = []
    for i, (b, d) in enumerate(zip(zb, dzb), 1):
        b, d = float(b), float(d)
        trios.append((i, b, d,
                      [register(b - 3 * d, b - d, i, "below"),
                       register(b - d, b + d, i, "ramp"),
                       register(b + d, b + 3 * d, i, "above")]))
    whole = {"seam": 0, "band": "column", "lo_km": float(zc[0]),
             "hi_km": float(zc[-1]), "n_levels": int(zc.size)}
    specs.append(whole)
    masks.append(np.ones(zc.size, dtype=bool))

    acc = [{k: 0.0 for k in ("du_sum", "dv_sum", "tot_sum")} for _ in specs]
    for a in acc:
        a["n"] = 0
        a["du_max"] = a["dv_max"] = a["tot_max"] = 0.0
    for it in range(body.shape[0]):
        du = np.abs(np.diff(body[it, 0].astype("f8"), axis=0)) / dz[:, None, None]
        dv = np.abs(np.diff(body[it, 1].astype("f8"), axis=0)) / dz[:, None, None]
        tt = np.hypot(du, dv)
        for a, m in zip(acc, masks):
            for key, arr in (("du", du), ("dv", dv), ("tot", tt)):
                sub = arr[m]
                a[key + "_sum"] += float(sub.sum())
                a[key + "_max"] = max(a[key + "_max"], float(sub.max()))
            a["n"] += du[m].size
    for r, a in zip(specs, acc):
        for key in ("du", "dv", "tot"):
            r[key + "_mean"] = a[key + "_sum"] / a["n"] if a["n"] else 0.0
            r[key + "_max"] = a[key + "_max"]

    for i, b, d, trio in trios:
        ramp = trio[1]
        amb = [r["tot_max"] for r in (trio[0], trio[2]) if r]
        flag = bool(ramp and amb and ramp["tot_max"] > target
                    and ramp["tot_max"] > 2.0 * max(amb))
        if ramp:
            ramp["flag"] = flag
        print(f"  seam {i}  z_blend {b:g} +/- {d:g} km"
              + ("   FLAGGED: ramp shear stands out against both "
                 "neighbouring bands" if flag else ""), file=out)
        for r in trio:
            if r is None:
                continue
            rows.append(r)
            print(f"    {r['band']:<5s} {r['lo_km']:7.2f}-{r['hi_km']:<7.2f} km  "
                  f"|dU/dz| {r['du_mean']:6.2f}/{r['du_max']:6.2f}  "
                  f"|dV/dz| {r['dv_mean']:6.2f}/{r['dv_max']:6.2f}  "
                  f"|dUh/dz| {r['tot_mean']:6.2f}/{r['tot_max']:6.2f}  "
                  f"(mean/max, {r['n_levels']} levels)", file=out)
    rows.append(whole)
    print(f"    {'column':<5s} {whole['lo_km']:7.2f}-{whole['hi_km']:<7.2f} km  "
          f"|dU/dz| {whole['du_mean']:6.2f}/{whole['du_max']:6.2f}  "
          f"|dV/dz| {whole['dv_mean']:6.2f}/{whole['dv_max']:6.2f}  "
          f"|dUh/dz| {whole['tot_mean']:6.2f}/{whole['tot_max']:6.2f}  "
          f"(whole column)", file=out)
    return rows


def job_files(src, layer_name, outdir):
    """Files for (source, layer). HWM/MSIS are named per layer so MSIS used in two
    layers (meteor + upper) does not collide; others appear once."""
    pat = {"era": "era.*.nc", "merra": "MERRA2_*.nc4", "jawara": "jawara.*.nc",
           "jawara_t": f"jawaraT.{layer_name}.nc",
           "condor": "condor.*.nc", "hwm": f"HWM14.{layer_name}.nc",
           "msis": f"NRLMSIS2.0.3D.{layer_name}.nc"}[src]
    return sorted(glob.glob(os.path.join(outdir, pat)))


def collapse_to_column(path, ref_lat, ref_lon):
    """In 2-D form, reduce a source NetCDF to one column at the common reference:
    pick the nearest grid column, then RELABEL lat/lon to the identical reference
    float so every source carries bit-identical coords (merge_wind's interp then
    returns early instead of splining on 1 point). Overwrites the file."""
    import xarray as xr
    ds = xr.open_dataset(path)
    ds.load()
    ds.close()
    latn = next(n for n in ("latitude", "lat", "y") if n in ds.coords or n in ds.dims)
    lonn = next(n for n in ("longitude", "lon", "x") if n in ds.coords or n in ds.dims)
    for n in (latn, lonn):                       # promote scalar coords to size-1 dims
        if n not in ds.dims:
            ds = ds.expand_dims(n)
    ds = ds.sel({latn: [ref_lat], lonn: [ref_lon]}, method="nearest")
    ds = ds.assign_coords({latn: [float(ref_lat)], lonn: [float(ref_lon)]})
    tmp = path + ".col"
    ds.to_netcdf(tmp)
    ds.close()
    os.replace(tmp, path)


def run_adapter(src, spec, job, outdir, dt_hours, ref, station,
                dz_below_km=0.0, margin_km=2.0, ramp_lo_km=None):
    band, sources, layer = job["band_km"], job["sources"], job["name"]
    s, e = spec.t_start, spec.t_end
    two_d = spec.form == "2d"
    # field sources use the (user) bbox and are aggregated later; run-model and
    # meteor sources are produced AT the reference point in 2-D.
    fbb = [f"{x:g}" for x in spec.bbox]
    pbb = ([f"{ref[0]:g}", f"{ref[0]:g}", f"{ref[1]:g}", f"{ref[1]:g}"] if two_d else fbb)
    end_hr = f"{e}T{24 - int(dt_hours):02d}"
    if src == "era":
        sh("era5_download.py", ["--start", s, "--end", e, "--bbox", *fbb,
                                "--times", times_csv(dt_hours),
                                "--format", "netcdf", "--outdir", outdir])
    elif src == "merra":
        sh("merra2_download.py", ["--start", s, "--end", e, "--bbox", *fbb, "--outdir", outdir])
    elif src == "jawara":
        sh("jawara_download.py", ["--start", s, "--end", e, "--bbox", *fbb, "--outdir", outdir])
    elif src == "jawara_t":
        # Derive a T-only NetCDF that the MLT layer unions with CONDOR (U/V).
        # combine=True merges via xr.merge, which needs ONE shared vertical+time
        # grid -- so JAWARA T must be pre-aligned onto CONDOR's (time, height)
        # grid (the same trick the builder uses to put MSIS on CONDOR's grid),
        # not left on JAWARA's native pressure levels. JAWARA carries a per-time
        # GEOPOTENTIAL-height field z(m) while CONDOR's heights are GEOMETRIC,
        # so the two datums are reconciled first (issue #263) and T is then
        # interpolated over z onto CONDOR's heights per time, then subset to
        # CONDOR's (coarser) times. The jawara layer and the condor adapter
        # both ran already, so both files exist here.
        import numpy as np
        import xarray as xr
        import runmodel_common as RC
        jf = sorted(glob.glob(os.path.join(outdir, "jawara.*.nc")))
        cf = sorted(glob.glob(os.path.join(outdir, "condor.*.nc")))
        if not jf or not cf:
            sys.exit("ERROR: jawara_t needs both jawara.*.nc and condor.*.nc first")
        j = xr.open_dataset(jf[0]); j.load(); j.close()
        c = xr.open_dataset(cf[0]); c.load(); c.close()
        jt = j["t"].squeeze(drop=True)            # (time, level) [K]
        jz = j["z"].squeeze(drop=True)            # (time, level) geopotential height [m]
        htgt = np.asarray(c["height"].values, float)   # CONDOR heights (geometric) [m]
        th = np.empty((jt.sizes["time"], htgt.size), float)
        for it in range(jt.sizes["time"]):        # interp T(z) -> CONDOR heights per time
            zc = np.asarray(jz.isel(time=it).values, float)
            # issue #263: onto CONDOR's datum before the interpolation, on the
            # reference latitude -- the single column every source of a 2-D
            # build is aggregated to, and jawara_t exists only in that form
            # (CONDOR is single-column, refused by the planner in --form 4d).
            zc = RC.geopotential_to_geometric(zc, ref[0])
            tc = np.asarray(jt.isel(time=it).values, float)
            m = np.isfinite(zc) & np.isfinite(tc)  # JAWARA masks fill (-999) to NaN;
            zc, tc = zc[m], tc[m]                   # NaN xp breaks np.interp's monotone rule
            if zc.size < 2:
                sys.exit(f"ERROR: jawara_t time {it}: <2 finite (z,T) levels; cannot regrid")
            o = np.argsort(zc)
            if htgt.min() < zc[o][0] or htgt.max() > zc[o][-1]:
                print(f"WARN jawara_t it={it}: CONDOR heights exceed JAWARA finite z "
                      f"[{zc[o][0]:.0f},{zc[o][-1]:.0f}] m; np.interp flat-extrapolates",
                      file=sys.stderr)
            th[it] = np.interp(htgt, zc[o], tc[o])
        da = xr.DataArray(th, dims=("time", "height"),
                          coords={"time": j["time"].values, "height": htgt})
        ct, jtimes = np.asarray(c["time"].values), np.asarray(j["time"].values)
        if ct.min() < jtimes.min() or ct.max() > jtimes.max():   # else interp -> NaN T
            sys.exit("ERROR: jawara_t: CONDOR times fall outside JAWARA's time range "
                     "(check --dt-hours / date window)")
        da = da.interp(time=ct)                    # CONDOR times subset jawara hourly -> exact
        da = da.expand_dims({"latitude": np.asarray(c["latitude"].values),
                             "longitude": np.asarray(c["longitude"].values)})
        da = da.transpose("time", "height", "latitude", "longitude")
        da.name = "t"; da.attrs["units"] = "K"
        da["height"].attrs["units"] = "m"
        out = os.path.join(outdir, f"jawaraT.{layer}.nc")
        dso = da.to_dataset(); dso.to_netcdf(out); dso.close()
    elif src == "condor":
        sh("condor_download.py", ["--start", s, "--end", end_hr,
                                  "--station", station or "ALO", "--dt-hours", dt_hours,
                                  "--outdir", outdir])
    elif src in ("hwm", "msis"):
        script = "hwm_run.py" if src == "hwm" else "msis_run.py"
        if "condor" in sources:                 # match CONDOR's grid so the union aligns
            # imported here, not at module scope: condor_download pulls in the
            # numeric stack, and the plan/gate surfaces must stay importable
            # without it.
            from condor_download import CONDOR_Z0, CONDOR_Z1, CONDOR_DZ
            z0g, z1g, dzg = CONDOR_Z0, CONDOR_Z1, CONDOR_DZ
        else:                                   # headroom below the ramp base
            z0g = run_model_z0(band[0], dz_below_km, margin_km, ramp_lo_km)
            z1g, dzg = band[1], 10
        nm = ("HWM14" if src == "hwm" else "NRLMSIS2.0.3D") + f".{layer}.nc"
        # issue #16: pass the requested space-weather to the adapter (defaults
        # equal the adapter defaults, so a default run is byte-identical).
        args = ["--start", s, "--end", end_hr, "--dt-hours", dt_hours,
                "--bbox", *pbb, "--z0", f"{z0g:g}", "--z1", f"{z1g:g}",
                "--dz", f"{dzg:g}", "--name", nm, "--outdir", outdir,
                "--f107", f"{getattr(spec, 'f107', 150.0):g}",
                "--f107a", f"{getattr(spec, 'f107a', 150.0):g}",
                "--ap", f"{getattr(spec, 'ap', 4.0):g}"]
        sh(script, args)
    else:
        sys.exit(f"ERROR: no adapter for source '{src}'")


def generate_layer(job, spec, outdir, dt_hours, ref, margin_km, dz_below_km,
                   ramp_lo_km, gen_base_km):
    """Run every adapter of one merge layer and convert it.

    `gen_base_km` is updated with the base a run-model layer was generated
    from (the layers whose base the builder chooses: a layer paired with
    CONDOR takes CONDOR's own fixed ladder instead).  Both the first
    generation in main() and a regeneration under
    resolve_run_model_bases() go through here, so the two cannot drift.
    """
    for src in job["sources"]:
        run_adapter(src, spec, job, outdir, dt_hours, ref, spec.station,
                    dz_below_km=dz_below_km, margin_km=margin_km,
                    ramp_lo_km=ramp_lo_km)
    if job["run_model"] and "condor" not in job["sources"]:
        gen_base_km[job["name"]] = run_model_z0(job["band_km"][0], dz_below_km,
                                                margin_km, ramp_lo_km)
    convert_layer(job, spec, outdir, ref)


def resolve_run_model_bases(plan, spec, reg, outdir, a, ref, gen_base_km,
                            requested, margin_km, payload_top, regen):
    """Lower a run-model layer's generation base until the `auto` resolve can
    reach the half-width the width rule asks for (issue #365).

    A run-model layer (HWM14/NRLMSIS) is COMPUTED, so the base of its ladder
    is a builder decision taken before the seam above it is resolved -- from
    the requested half-width, which under `auto` is the registry floor.  The
    converted layer's data bottom then became the floor of that seam's
    admissible window, and the resolved half-width could never exceed the
    headroom reserved before the width was known: measured on the paired
    suites, 12.5-13.5 km against the 16-24 km the shear-target rule asked
    for.  The width was its own constraint.

    The loop breaks that circularity where it is created rather than working
    around it: the gates run with the shortfall refusal DEFERRED, and every
    seam whose shortfall the upper layer's own generated base imposes carries
    the base it needs on its report row (`regen_base_km`: the ramp the width
    rule just asked for, laid inside the window with the generated base
    removed from the floor, one margin above the base).  The layer is
    regenerated from that base -- HWM14 and NRLMSIS are computed, so this is
    a local re-run and no download -- re-converted, and both gates run again
    on the data that then exists, which is what makes this an iteration: the
    width rule reads the source disagreement AT the seam, the regenerated
    layer is the first data there is below the old base, and where that
    disagreement grows downward the next pass asks for more (see
    RUN_MODEL_REGEN_MAX).  Each pass therefore checks the previous one.  A
    shortfall the sources impose -- the LOWER source's measured data top, a
    stated payload floor, or the ramp of the seam below -- moves no base (the
    request is None) and is refused by the final gate in main() as before.

    A seam whose admissible window is EMPTY is the extreme case of the same
    circularity: the floor, the upper layer's generated data bottom plus the
    clearance, sits above the ceiling, the lower source's data top less the
    same clearance, so no ramp can be placed and the resolver measures no
    width at all.  The gate is therefore called with `defer_empty`, its own
    flag and no operator's, which records such a seam as a shortfall carrying
    the width measured on the RAW overlap band and the base that width needs,
    so this loop reaches the case rather than refusing before its first pass
    (issue #365).  The final gate in main() runs without that flag, so an
    empty window the regeneration could not open is still a refusal -- and
    `--accept-seam-shortfall`, which accepts a ramp narrower than the target,
    never accepts one the sources cannot host.

    The requested seams are restored before every pass, so a pass resolves
    from the plan's own statement of the science rather than from the
    placement the previous pass settled on: the loop is then a fixed-point
    iteration on the generation bases alone, and its outcome does not depend
    on how many passes it took.  Its normal termination is that fixed point,
    the pass on which no base moves; `regen['regen_max']`
    (`--run-model-regen-max`) is the safety bound for a request that keeps
    deepening, and `regen['exit']` records which of the two stopped it --
    only a bound exit leaves a request no pass acted on.  `regen` is the
    caller's record, appended to as the loop runs, so a refusal raised part
    way through still names the regenerations that were performed; main()
    stores it in plan['blend_report'].
    """
    jobs = {j["name"]: j for j in plan["convert_jobs"]}
    iters = regen["passes"]
    regen["exit"] = "bound"
    for _ in range(int(regen["regen_max"])):
        plan["z_blend_km"] = list(requested[0])
        plan["dz_blend_km"] = list(requested[1])
        # Coverage before the seams, and on the files as they now stand: a
        # layer that does not cover the merge lattice is being extrapolated
        # horizontally, and the seam arithmetic this loop acts on would then
        # be quoted against data the merge is not reading there.  main() runs
        # the same call again on the final files, and prints it.
        P.check_lattice(plan, outdir, policy=a.lattice_policy)
        P.clamp_blends(plan, outdir, reg=reg, policy="auto",
                       shear_target=a.blend_shear_target,
                       payload_top_km=payload_top, margin_km=a.blend_margin,
                       accept_shortfall=True, defer_empty=True)
        rep = plan["blend_report"]
        if rep["source"] != "measured":
            regen["exit"] = "unmeasured"
            break          # nothing was measured: no base can be justified
        moved = []
        for r in rep["seams"]:
            job = jobs.get(r["layer_hi"])
            base = gen_base_km.get(r["layer_hi"])
            new_base = r.get("regen_base_km")
            if job is None or base is None or new_base is None:
                continue
            # A floor the sources own does not move when the layer is
            # generated lower, and the gate's request keeps every such floor,
            # so a seam bound by one asks for no change.
            if new_base > base - 1e-9:
                continue
            moved.append((job, r, base, float(new_base)))
        if not moved:
            # The fixed point: every seam is either satisfied or bound by a
            # floor the sources own, so no further pass changes anything.
            # This, not the count, is the loop's normal termination.
            regen["exit"] = "fixed-point"
            break
        if not iters:
            print("=== RUN-MODEL REGENERATION ===")
        for job, r, base, new_base in moved:
            got = ("this pass could place no ramp at all: its admissible "
                   f"window [{r['z_lo']:.3f}, {r['z_hi']:.3f}] km is empty"
                   if r.get("window_empty") else
                   f"this pass resolved {r['dz_blend_km']:g} km at z_blend "
                   f"{r['z_blend_km']:g} km")
            print(f"  {job['name']}: generation base {base:g} -> "
                  f"{new_base:g} km, so seam {r['seam']} can host the "
                  f"{r['want_dz_km']:.2f} km half-width the "
                  f"{rep['shear_target']:g} m/s/km width rule asks for "
                  f"({got}; the ramp the base is taken from "
                  f"is {r['regen_z_blend_km']:g} +/- "
                  f"{r['regen_dz_blend_km']:g} km)")
            # run_model_z0 takes the foot of the ramp and reserves one margin
            # under it, so the base asked for here is stated that way.
            generate_layer(job, spec, outdir, a.dt_hours, ref, margin_km,
                           float(requested[1][r["seam"] - 1]),
                           new_base + margin_km, gen_base_km)
            iters.append({"layer": job["name"],
                          "base_before_km": float(base),
                          "base_after_km": float(gen_base_km[job["name"]]),
                          "want_dz_km": float(r["want_dz_km"]),
                          "resolved_dz_km": float(r["dz_blend_km"]),
                          "z_blend_km": float(r["z_blend_km"]),
                          "target_z_blend_km": float(r["regen_z_blend_km"]),
                          "target_dz_blend_km": float(r["regen_dz_blend_km"])})
    plan["z_blend_km"] = list(requested[0])
    plan["dz_blend_km"] = list(requested[1])
    return regen


def convert_layer(job, spec, outdir, ref):
    name, sources = job["name"], job["sources"]
    files, names, srcs = [], [], []
    for src in sources:
        fs = job_files(src, name, outdir)
        if not fs:
            sys.exit(f"ERROR: layer {name}: no {src} files produced")
        for f in fs:
            if spec.form == "2d":
                collapse_to_column(f, ref[0], ref[1])
            files.append(os.path.basename(f)); names.append(name); srcs.append(src)
    with open(os.path.join(outdir, "input_convert.py"), "w") as f:
        f.write("import numpy as np\n")
        f.write(f"NAME={names!r}\nSOURCE={srcs!r}\nFILE_NAME={files!r}\n")
        f.write(f"PATH={['.'] * len(files)!r}\ncombine=True\n")
        f.write(f"date=np.datetime64('{spec.t_start}')\n")
        f.write("t0=None;t1=None;lat0=None;lat1=None;lon0=None;lon1=None;z0=None;z1=None\n")
        f.write("write_data=True; write_prof=False\n")
    sh("convert_assim_data.py", [], cwd=outdir)
    if not os.path.exists(os.path.join(outdir, f"background.{name}")):
        sys.exit(f"ERROR: convert produced no background.{name}")


def print_block(path):
    """Print the 240-byte block of the lattice at `path` (its three lines)."""
    import wind_file
    for line in wind_file.probe_neutral(path)["block_lines"]:
        print(line)


def stabilize(outdir):
    """Run stabilize_wind on outdir/background.neutral; the path of the
    background.neutral_stable it writes."""
    run([find_exe("stabilize_wind")], cwd=outdir)
    bw = os.path.join(outdir, "background.neutral_stable")
    if not os.path.exists(bw):
        sys.exit("ERROR: background.neutral_stable not produced")
    return bw


def build_column(a, outdir, ref, when):
    """Write outdir/column.neutral, the composition column merge_wind reads: the
    NRLMSIS 2.0 column at the reference point `ref` (lat, lon), at the epoch
    `when` and the build's space weather, stating the GLATF law at the
    reference latitude (the law of the chain's height conversion)."""
    path = os.path.join(outdir, "column.neutral")
    sh("gen_background_gas.py", ["--lat", repr(float(ref[0])),
                                 "--lon", repr(float(ref[1])), "--when", when,
                                 "--f107", f"{a.f107:g}", "--f107a", f"{a.f107a:g}",
                                 "--ap", f"{a.ap:g}", "--site-gravity",
                                 "--out", path])
    if not os.path.exists(path):
        sys.exit("ERROR: gen_background_gas.py produced no column.neutral")
    return path


def build_idealized_mode(a, outdir):
    import idealized_background as IB
    out = os.path.join(outdir, "background.neutral")
    # issue #16: stamp the same f107 (and, if a start date is given, the
    # frame-1 epoch) the realistic path uses, so idealized winds carry a
    # consistent provenance too.
    when = f"{a.start}T00:00" if a.start else None
    IB.build_idealized(outpath=out, casename=a.casename,
                       z1=(a.z_top or 200.0), dz=a.dz, dt=a.dt_hours,
                       when=when, f107=a.f107)
    print("=== STABILIZE ===")
    bw = stabilize(outdir)
    print(f"\nOK -> {bw} ({os.path.getsize(bw)} B)")
    print_block(out)
    print("=== DIAGNOSTIC PLOT ===")
    try:
        sh("plot_wind.py", [bw, "--navg", "0", "--dt-hours", a.dt_hours])
    except Exception as ex:                                   # plotting is advisory
        print(f"  (plot_wind.py failed: {ex})", file=sys.stderr)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="End-to-end WARM-X background builder")
    ap.add_argument("--mode", default="realistic", choices=["realistic", "idealized"])
    ap.add_argument("--form", default="4d", choices=["4d", "2d"])
    ap.add_argument("--station", default=None, help="meteor/2d reference (ALO|LCO|SCO)")
    ap.add_argument("--nl")
    ap.add_argument("--bbox", nargs=4, type=float)
    ap.add_argument("--z-top", type=float, dest="z_top")
    ap.add_argument("--start"); ap.add_argument("--end")
    ap.add_argument("--composition", default="default",
                    choices=["default", "era-merra-upper", "era-upper",
                             "default-meteor", "default-meteor-jt"])
    ap.add_argument("--dz", type=float, default=2.0, help="output vertical dz (km)")
    ap.add_argument("--dt-hours", type=float, default=6.0)
    # issue #16: space-weather passed to the MSIS/HWM adapters, to the
    # composition column and into the lattice's block; defaults equal
    # msis_run.py's. Jan-2022 actual F10.7 was ~105; the pipeline default 150
    # is a placeholder.
    ap.add_argument("--f107", type=float, default=150.0,
                    help="daily F10.7 (matches msis_run.py default 150)")
    ap.add_argument("--f107a", type=float, default=150.0,
                    help="81-day averaged F10.7 (matches msis_run.py default)")
    ap.add_argument("--ap", type=float, default=4.0,
                    help="Ap geomagnetic index (matches msis_run.py default)")
    ap.add_argument("--when", default=None,
                    help="(realistic mode) UTC epoch YYYY-MM-DDThh:mm of the "
                         "composition column (#provenance when=), the deck's "
                         "iono_date and ut0_iono; default <start>T00:00")
    ap.add_argument("--casename", default="MW-TIDE", help="(idealized mode) header case name")
    ap.add_argument("--outdir", default="./background")
    ap.add_argument("--registry", default=os.path.join(HERE, "..", "source_registry.yaml"))
    P.add_blend_args(ap)                        # issue #207 blend surface
    # The builder's own key: only this script runs the regeneration loop, so
    # planner.py's plan-gate CLI does not grow an inert argument (issue #365).
    ap.add_argument("--run-model-regen-max", type=int,
                    default=RUN_MODEL_REGEN_MAX, dest="run_model_regen_max",
                    metavar="N",
                    help="safety bound on the `auto` run-model regeneration "
                         f"loop (default {RUN_MODEL_REGEN_MAX}); the loop "
                         "normally stops earlier, on the pass where no "
                         "generation base moves")
    a = ap.parse_args(argv)

    outdir = os.path.abspath(a.outdir)
    os.makedirs(outdir, exist_ok=True)

    if a.mode == "idealized":
        return build_idealized_mode(a, outdir)

    # ----- realistic-fused -----
    # realistic builds assume an integer hourly cadence dividing 24 (times_csv's
    # per-day ERA hours and the model adapters' 24-int(dt) end-hour offset).
    if a.dt_hours != int(a.dt_hours) or int(a.dt_hours) < 1 or 24 % int(a.dt_hours) != 0:
        ap.error("--dt-hours must be a positive integer dividing 24 (1,2,3,4,6,8,12,24)")
    if a.composition in ("default-meteor", "default-meteor-jt") and not a.station:
        a.station = "ALO"                       # meteor default station = ref column

    reg = P.load_registry(a.registry)
    if a.nl:
        spec = P.parse_nl(a.nl)
        spec.composition = a.composition
        if a.z_top:
            spec.z_top_km = a.z_top
    else:
        if not (a.bbox and a.z_top and a.start and a.end):
            ap.error("give --nl OR (--bbox --z-top --start --end)")
        spec = P.IntentSpec(bbox=tuple(a.bbox), z_top_km=a.z_top, t_start=a.start,
                            t_end=a.end, composition=a.composition)
    spec.form = a.form
    spec.station = a.station
    spec.f107 = a.f107          # issue #16: forwarded to adapters + header
    spec.f107a = a.f107a
    spec.ap = a.ap

    # raises PlanError on a bad composition or a mis-sized --z-blend/--dz-blend
    plan = P.build_plan(spec, reg, z_blend=a.z_blend, dz_blend=a.dz_blend)
    # The seams AS REQUESTED -- the plan's own statement of where the stack
    # hands over.  The `auto` gate re-places them from the converted sources,
    # and the adapter-iteration loop below resolves from this statement on
    # every pass rather than from the previous pass's placement (issue #365).
    requested = (list(plan["z_blend_km"]), list(plan["dz_blend_km"]))
    payload_top = P.parse_payload_top(a.payload_top)
    margin_km = (a.blend_margin if a.blend_margin is not None
                 else float(reg["defaults"].get("blend_margin_km", 2.0)))
    ref = (plan["ref_lat"], plan["ref_lon"])
    print("=== PLAN ===")
    print(f"  mode realistic  form {spec.form}  "
          f"ref ({ref[0]:g}, {ref[1]:g})" + (f"  station {spec.station}" if spec.station else ""))
    for L in plan["layers"]:
        print(f"  {L['band'][0]:.0f}-{L['band'][1]:.0f} km  {L['name']} <- {'+'.join(L['sources'])}")
    for w in plan["warnings"]:
        print("  ! " + w)

    gen_base_km = {}          # run-model layer -> base of its generated grid
    for j, job in enumerate(plan["convert_jobs"]):
        print(f"=== LAYER {job['name']} ({'+'.join(job['sources'])}) ===")
        # A run-model layer must be generated down to the base of the ramp
        # under it (z_blend - dz_blend), not just to its band base -- and,
        # issue #363, to the base of the ramp THE PLAN STATES, which is below
        # band_lo - dz_blend whenever an explicit --z-blend moves the centre
        # down.  Both are the same expression under the default placement.
        dz_below = float(plan["dz_blend_km"][j - 1]) if j >= 1 else 0.0
        ramp_lo = (float(plan["z_blend_km"][j - 1]) - dz_below
                   if j >= 1 else None)
        generate_layer(job, spec, outdir, a.dt_hours, ref, margin_km,
                       dz_below, ramp_lo, gen_base_km)

    # The converted files exist only now, so this is the first point in the
    # chain where the blend keys can be gated against the real per-frame data
    # spans -- and the last point before merge_wind.inp is written from them.
    # Both measured gates run here, in this order: the converted files exist
    # only now, and merge_wind.inp is written next.  Coverage precedes the
    # seams -- merge_wind evaluates every later source on source 1's x/y/t
    # lattice, so a layer that does not cover that lattice is being
    # extrapolated horizontally and the seam arithmetic below would be quoted
    # against data the merge is not actually reading there.  A refusal from
    # either is printed and returned as rc 2, not raised as a traceback.
    #
    # The loop's record: the passes it performed, the bound in force and the
    # reason it stopped (issue #365).  A refusal quotes all three.
    regen = {"regen_max": int(a.run_model_regen_max), "exit": "none",
             "passes": []}
    try:
        # issue #365: under `auto` the generation base of a run-model layer is
        # settled against the resolved seams BEFORE the gates are reported,
        # so the reported plan is the one the final files support.  Every
        # other policy reaches the gates with the layers exactly as the layer
        # loop generated them.
        if a.blend_policy == "auto":
            resolve_run_model_bases(plan, spec, reg, outdir, a, ref,
                                    gen_base_km, requested, margin_km,
                                    payload_top, regen)
        print("=== LATTICE GATE ===")
        P.check_lattice(plan, outdir, policy=a.lattice_policy)
        print(P.format_lattice_report(plan["lattice_report"]))

        print("=== BLEND GATE ===")
        # The final gate runs with the operator's real --accept-seam-shortfall
        # and WITHOUT defer_empty, so an empty window the loop could not open
        # is still a refusal; `regen_context` makes its refusal state what the
        # loop did rather than invite the operator to run it (issue #365).
        P.clamp_blends(plan, outdir, reg=reg, policy=a.blend_policy,
                       shear_target=a.blend_shear_target,
                       payload_top_km=payload_top, margin_km=a.blend_margin,
                       accept_shortfall=a.accept_seam_shortfall,
                       regen_context=(regen if a.blend_policy == "auto"
                                      else None))
        if a.blend_policy == "auto":
            plan["blend_report"]["run_model_iterations"] = regen
        print(P.format_blend_report(plan["blend_report"]))
    except P.PlanError as e:
        msg = str(e)
        line = P.format_run_model_iterations(regen)
        if line and line not in msg:       # the shortfall text carries it
            msg += "\n" + line
        print(msg, file=sys.stderr)
        return 2

    # issue #363: certify, on the CONVERTED files rather than on the model of
    # them, the invariant the generation base was chosen for -- a run-model
    # layer's lowest node sits at or below the foot of the ramp it hands over
    # across, by the same clearance the window keeps below the lower source's
    # data top.  Under `clamp` and `auto` the window floor is that measured
    # data bottom plus the margin, so neither can leave the invariant broken;
    # the check states the guarantee for every policy, `report` included, and
    # covers an adapter that did not deliver the base it was asked for.
    for r in plan["blend_report"]["seams"]:
        base, bot = gen_base_km.get(r["layer_hi"]), r.get("bot_km")
        if base is None or bot is None:
            continue
        need = float(r["ramp_lo_km"]) - float(plan["blend_report"]["margin_km"])
        if float(bot) > need + 1e-9:
            print(f"ERROR: layer {r['layer_hi']} was generated from "
                  f"{base:g} km and its converted data bottom is "
                  f"{float(bot):g} km, but seam {r['seam']} ends at a ramp "
                  f"base of {r['ramp_lo_km']:g} km, which needs a data bottom "
                  f"at or below {need:g} km -- merge_wind would spline that "
                  f"source below its own lowest node.  State the seam with "
                  f"--z-blend / --dz-blend so the layer is generated under "
                  f"it (issue #363).", file=sys.stderr)
            return 2

    print("=== COMPOSITION COLUMN ===")
    when = a.when or f"{spec.t_start}T00:00"
    if "T" not in when:
        when += "T00:00"
    build_column(a, outdir, ref, when)

    print("=== MERGE + STABILIZE ===")
    with open(os.path.join(outdir, "merge_wind.inp"), "w") as f:
        f.write(P.merge_inp_text(plan, dz_km=a.dz, casename=f"{spec.t_start} 00Z"))
        # issue #16: forward the frame-1 epoch (t_start at 00Z, matching the
        # casename) and f107 to get_wind_header via merge_wind's spec parser,
        # so the lattice's 240-byte block carries when=/f107= tokens.
        # read_params warns "extraneous variable" for these (harmless);
        # read_dat_names reads them.
        f.write(f"prov_when {spec.t_start}T00:00\n")
        f.write(f"prov_f107 {a.f107:g}\n")
    # The RESOLVED plan, recorded beside the deck it produced. merge_wind.inp
    # stays the reproduction artifact -- a rebuild reads it, not this file --
    # but plan.json now records the blend keys the build actually used and the
    # measured spans they were gated against, which a later planner or
    # registry change cannot silently rewrite.
    with open(os.path.join(outdir, "plan.json"), "w") as f:
        json.dump(plan, f, indent=2)
    run([find_exe("merge_wind")], cwd=outdir)

    bw = stabilize(outdir)
    print(f"\nOK -> {bw} ({os.path.getsize(bw)} B)")
    print_block(os.path.join(outdir, "background.neutral"))

    print("=== SEAM SHEAR ===")
    try:
        seam_shear_table(bw, plan,
                         target=plan["blend_report"]["shear_target"])
    except Exception as ex:                       # reporting is advisory
        print(f"  (seam_shear_table failed: {ex})", file=sys.stderr)

    print("=== DIAGNOSTIC PLOT ===")
    try:
        sh("plot_wind.py", [bw, "--navg", "0" if spec.form == "2d" else "1",
                            "--dt-hours", a.dt_hours])
    except Exception as ex:                                   # plotting is advisory
        print(f"  (plot_wind.py failed: {ex})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
