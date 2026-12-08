#!/usr/bin/env python3
"""CONDOR meteor-radar adapter for the WARM-X assimilation skill (MLT U,V).

CONDOR (Chilean Observation Network De Meteor Radars) provides single-column
horizontal winds in the mesosphere/lower-thermosphere (70-110 km), 2 km gates,
hourly. This is a DOWNLOAD-then-read adapter (like jawara_download.py): it pulls
the public per-station-year archives from Zenodo, reads the daily .mat files,
gap-fills the (time, height) field to a NaN-free profile, and writes a NetCDF
that convert_assim_data.py ingests via the runmodel_common contract:

  coords  time (datetime64) | height (m) | latitude(1) | longitude(1)
  vars    u, v  (m/s, eastward/northward +)

It is a U/V-only source (no temperature) -> pair with NRLMSIS2.0 for T at the
same single column and band (combine=True at CONVERT), exactly like HWM14.

Verified data contract (Zenodo record 18166382, CC-BY-4.0; one .mat inspected):
  archive  CONDOR_{STN}_vel_{YEAR}.tar.gz  (STN in ALO/LCO/SCO; 2019-2025)
  daily    YYYYMMDD_{stn}_vel.mat  (MATLAB v5; ~360/yr; tar also has ._* junk)
  arrays   (21 height x 24 hour): U, V (m/s float64, NaN where no meteors ~20%);
           height/HASL = 70..110 km @ 2 km (uint8, constant in time);
           dnum (MATLAB datenum), ut (UT hour 0..23); quality: ErrCode (0/1),
           AccptData (meteor counts, uint16), snr, power, Turb.
  NOTE     the time axis is taken from the filename DATE + the integer `ut` hour
           (exact); `dnum` (a float datenum) is only cross-checked.

Stations (Stober et al. 2021; lat, lon, alt m): ALO (Andes Lidar Obs, Cerro
Pachon) -30.25,-70.74,2520; LCO (Las Campanas) -29.02,-70.69,2339; SCO (Southern
Cross Obs) -31.20,-71.00,1140. ALO is the central TX/RX station and the default.

No credentials needed (public Zenodo).

Example (ALO MLT winds over a few days):
    python3 condor_download.py --start 2024-03-20 --end 2024-03-22 \
        --station ALO --dt-hours 1 --outdir .
"""
import argparse
import datetime as dt
import io
import os
import re
import sys
import tarfile

import numpy as np

import runmodel_common as rc

ZENODO = "https://zenodo.org/records/18166382/files/{name}?download=1"

# station -> (lat, lon, alt_m). These literals are the single source of truth for
# the column location; build_background.py imports STATIONS so the paired MSIS/HWM
# runs use the IDENTICAL float (merge_wind needs bit-identical coords, see SKILL).
STATIONS = {
    "ALO": (-30.25, -70.74, 2520.0),
    "LCO": (-29.02, -70.69, 2339.0),
    "SCO": (-31.20, -71.00, 1140.0),
}
# first year each station has a velocity archive on Zenodo
STATION_FIRST_YEAR = {"ALO": 2019, "LCO": 2020, "SCO": 2019}

# CONDOR native vertical grid (km): 70..110 every 2 km (21 gates). Exposed so the
# paired MSIS run can match this grid exactly (combine=True needs equal heights).
CONDOR_Z0, CONDOR_Z1, CONDOR_DZ = 70.0, 110.0, 2.0


def mat_datenum_to_dt(d):
    """MATLAB datenum (days, proleptic from 0000) -> python datetime (cross-check)."""
    di = int(d)
    return (dt.datetime.fromordinal(di) + dt.timedelta(days=d - di)
            - dt.timedelta(days=366))


def download(url, dest, retries=3, backoff=10.0):
    """Stream a Zenodo file to dest with skip-if-exists + atomic .part + retry."""
    import requests
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        print(f"  SKIP (cached): {os.path.basename(dest)}")
        return dest
    part = dest + ".part"
    import time
    for attempt in range(1, retries + 1):
        try:
            with requests.get(url, stream=True, timeout=180) as r:
                if r.status_code == 404:
                    raise FileNotFoundError(url)
                r.raise_for_status()
                with open(part, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            os.replace(part, dest)
            print(f"  OK: {os.path.basename(dest)} ({os.path.getsize(dest)} B)")
            return dest
        except FileNotFoundError:
            raise
        except Exception as e:  # noqa: BLE001 - report and retry any transfer failure
            print(f"  WARN attempt {attempt}/{retries}: {e}", file=sys.stderr)
            if os.path.exists(part):
                try:
                    os.remove(part)
                except OSError:
                    pass
            if attempt < retries:
                time.sleep(backoff * attempt)
    raise RuntimeError(f"FAILED to download {url}")


def read_day_mats(tar_path, stn, d0, d1):
    """Read the daily .mat members in [d0,d1] from one station-year tar.gz.

    Returns dict date(datetime.date) -> {U,V,height,ut} (each numpy). Skips the
    AppleDouble (._*) siblings. Reads each member into memory (loadmat needs a
    seekable object)."""
    import scipy.io as sio
    pat = re.compile(rf"(\d{{8}})_{stn}_vel\.mat$", re.IGNORECASE)  # tolerate case
    out = {}
    n_vel, n_match = 0, 0
    with tarfile.open(tar_path, "r:gz") as tf:
        for member in tf.getmembers():
            base = os.path.basename(member.name)
            if base.startswith("._"):
                continue
            if base.endswith("_vel.mat"):
                n_vel += 1
            mo = pat.match(base)
            if not mo:
                continue
            n_match += 1
            day = dt.datetime.strptime(mo.group(1), "%Y%m%d").date()
            if day < d0 or day > d1:
                continue
            buf = tf.extractfile(member).read()
            m = sio.loadmat(io.BytesIO(buf))
            out[day] = {
                "U": np.asarray(m["U"], dtype="f8"),          # (21,24)
                "V": np.asarray(m["V"], dtype="f8"),
                "height": np.asarray(m["height"]).astype("f8"),
                "ut": np.asarray(m["ut"]).ravel().astype(int),
                "AccptData": np.asarray(m["AccptData"]).astype("f8"),
                "ErrCode": np.asarray(m["ErrCode"]).astype("f8"),
                "dnum": np.asarray(m["dnum"]).ravel().astype("f8"),
            }
    if n_vel and not n_match:
        print(f"  WARN {os.path.basename(tar_path)}: {n_vel} *_vel.mat members but "
              f"0 matched station '{stn}' -- check filename station token", file=sys.stderr)
    return out


def assemble_native(days, z_km, min_counts, use_errcode):
    """Stack daily (z,hour) panels into native [n_time, nz] U,V with absolute
    hourly timestamps (datetime64[s]) built from the file DATE + integer ut hour.

    Applies the optional quality mask (NaN where AccptData<min_counts, or
    ErrCode!=0). Returns (times64, U_native, V_native, init_nan_frac)."""
    times, Us, Vs = [], [], []
    nz = len(z_km)
    z_index = {int(round(z)): i for i, z in enumerate(z_km)}
    n_bad_dn = 0
    for day in sorted(days):
        rec = days[day]
        dn = rec.get("dnum")
        hh = rec["height"][:, 0]                              # (21,)
        # map this file's height rows onto the requested z grid
        row_for = {}
        for r, zh in enumerate(hh):
            zi = z_index.get(int(round(zh)))
            if zi is not None:
                row_for[r] = zi
        U = rec["U"]; V = rec["V"]
        mask = np.zeros_like(U, dtype=bool)
        if min_counts > 0:
            mask |= rec["AccptData"] < min_counts
        if use_errcode:
            mask |= rec["ErrCode"] != 0
        U = np.where(mask, np.nan, U)
        V = np.where(mask, np.nan, V)
        for c, hour in enumerate(rec["ut"]):
            t = np.datetime64(day.isoformat(), "s") + np.timedelta64(int(hour), "h")
            # cross-check the filename-date+ut timestamp against the MATLAB datenum
            if dn is not None and c < len(dn) and np.isfinite(dn[c]):
                tref = np.datetime64(mat_datenum_to_dt(dn[c]).replace(microsecond=0), "s")
                if abs((t - tref) / np.timedelta64(1, "s")) > 1800:
                    n_bad_dn += 1
            colu = np.full(nz, np.nan); colv = np.full(nz, np.nan)
            for r, zi in row_for.items():
                colu[zi] = U[r, c]; colv[zi] = V[r, c]
            times.append(t); Us.append(colu); Vs.append(colv)
    if not times:
        raise RuntimeError("CONDOR: no daily files found in the requested window")
    if n_bad_dn:
        print(f"  WARN: {n_bad_dn} timestamps disagree (>30 min) with the MATLAB "
              f"datenum -- filename/ut may be mislabeled", file=sys.stderr)
    order = np.argsort(np.asarray(times))
    times64 = np.asarray(times)[order]
    U_native = np.asarray(Us)[order]
    V_native = np.asarray(Vs)[order]
    init_nan = float(np.isnan(U_native).mean())
    return times64, U_native, V_native, init_nan


def fill_and_resample(vals, native_sec, target_sec, z_km):
    """Gap-fill a NaN-ridden native [n_native, nz] field and resample onto the
    regular target time grid -> NaN-free [n_target, nz].

    (1) per height level, linear-interp/edge-extrapolate over time from the finite
    samples directly onto target_sec; (2) per target time, linear-interp over
    height across any still-empty levels; (3) global-mean fallback. This makes the
    profile complete so convert's dropna(how='any') keeps every level and merge's
    z-spline has enough nodes."""
    nt, nz = len(target_sec), len(z_km)
    out = np.full((nt, nz), np.nan, dtype="f8")
    for k in range(nz):
        col = vals[:, k]
        fin = np.isfinite(col)
        n = int(fin.sum())
        if n >= 2:
            out[:, k] = np.interp(target_sec, native_sec[fin], col[fin])
        elif n == 1:
            out[:, k] = col[fin][0]
    for j in range(nt):
        row = out[j, :]
        fin = np.isfinite(row)
        n = int(fin.sum())
        if n >= 2:
            out[j, :] = np.interp(z_km, z_km[fin], row[fin])
        elif n == 1:
            out[j, :] = row[fin][0]
    if np.isnan(out).any():
        g = np.nanmean(out)
        out = np.where(np.isfinite(out), out, 0.0 if not np.isfinite(g) else g)
    return out.astype("f4")


def main(argv=None):
    ap = argparse.ArgumentParser(description="CONDOR meteor radar -> WARM-X NetCDF (U,V)")
    ap.add_argument("--start", required=True, help="YYYY-MM-DD")
    ap.add_argument("--end", required=True, help="YYYY-MM-DD[THH]")
    ap.add_argument("--station", default="ALO", choices=sorted(STATIONS))
    ap.add_argument("--dt-hours", type=float, default=1.0, dest="dt_hours")
    ap.add_argument("--z0", type=float, default=CONDOR_Z0, help="bottom alt (km)")
    ap.add_argument("--z1", type=float, default=CONDOR_Z1, help="top alt (km)")
    ap.add_argument("--min-counts", type=int, default=0, dest="min_counts",
                    help="mask samples with AccptData below this (0=off)")
    ap.add_argument("--use-errcode", action="store_true",
                    help="also mask samples with ErrCode != 0")
    ap.add_argument("--cache", default=None, help="dir for the .tar.gz (default outdir)")
    ap.add_argument("--outdir", default=".")
    ap.add_argument("--name", default=None)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    stn = a.station.upper()
    lat, lon, _ = STATIONS[stn]
    d0 = dt.date.fromisoformat(a.start[:10])
    d1 = dt.date.fromisoformat(a.end[:10])
    if d1 < d0:
        ap.error("--end before --start")
    outdir = os.path.abspath(a.outdir)
    cache = os.path.abspath(a.cache) if a.cache else outdir
    os.makedirs(outdir, exist_ok=True)
    os.makedirs(cache, exist_ok=True)

    years = list(range(d0.year, d1.year + 1))
    archives = [f"CONDOR_{stn}_vel_{y}.tar.gz" for y in years]
    print(f"CONDOR {stn} ({lat},{lon}) {d0}..{d1}: archives {archives}")
    if a.dry_run:
        for y, name in zip(years, archives):
            if y < STATION_FIRST_YEAR[stn]:
                print(f"  ! {name}: before {stn} first year {STATION_FIRST_YEAR[stn]}")
            print(f"  {ZENODO.format(name=name)}")
        return 0

    # requested z grid (native CONDOR grid clipped to [z0,z1])
    z_km = rc.build_axes((0, 0, 0, 0), 1, 1, a.z0, a.z1, CONDOR_DZ)[2]

    # download + read all needed station-year archives
    days = {}
    for y, name in zip(years, archives):
        if y < STATION_FIRST_YEAR[stn]:
            print(f"  WARN {name}: before {stn} first year; skipping")
            continue
        tar_path = os.path.join(cache, name)
        try:
            download(ZENODO.format(name=name), tar_path)
        except FileNotFoundError:
            print(f"  WARN {name}: not on Zenodo; skipping", file=sys.stderr)
            continue
        days.update(read_day_mats(tar_path, stn, d0, d1))
    if not days:
        sys.exit(f"ERROR: no CONDOR {stn} daily files for {d0}..{d1}")

    times64, U_nat, V_nat, init_nan = assemble_native(
        days, z_km, a.min_counts, a.use_errcode)

    # regular target hourly grid (identical convention to MSIS time_axis so the
    # condor+msis union aligns timestamp-for-timestamp at CONVERT)
    target = rc.time_axis(a.start, a.end, a.dt_hours)
    native_sec = times64.astype("datetime64[s]").astype("int64").astype("f8")
    target_sec = target.astype("datetime64[s]").astype("int64").astype("f8")

    U = fill_and_resample(U_nat, native_sec, target_sec, z_km)
    V = fill_and_resample(V_nat, native_sec, target_sec, z_km)
    print(f"  {len(days)} day(s), native NaN {init_nan*100:.0f}% -> gap-filled; "
          f"grid {len(z_km)}z x {len(target)}t")

    U4 = U[:, :, None, None]; V4 = V[:, :, None, None]
    name = a.name or f"condor.{stn}.{d0:%Y%m%d}-{d1:%Y%m%d}.nc"
    path = os.path.join(outdir, name)
    rc.write_warmx_nc(path, target, z_km * 1000.0, [lat], [lon],
                      {"u": U4, "v": V4}, units={"u": "m/s", "v": "m/s"},
                      extra_attrs={"source": f"CONDOR meteor radar {stn} (Zenodo 18166382)",
                                   "station": stn, "station_lat": lat,
                                   "station_lon": lon, "native_nan_frac": init_nan})
    print(f"OK: {path}  u {np.nanmin(U):.1f}..{np.nanmax(U):.1f}  "
          f"v {np.nanmin(V):.1f}..{np.nanmax(V):.1f} m/s")
    return path


if __name__ == "__main__":
    main()
