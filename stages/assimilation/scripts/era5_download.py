#!/usr/bin/env python3
"""Generalized ERA5 downloader for the WARM-X assimilation skill.

A parametrized CDS-API adapter:
  - explicit bbox / date-range / pressure-level / variable selection
  - server-side area + level + time + variable subsetting via the CDS API
  - per-month chunking, retry with backoff, skip-if-exists, atomic
    `.part` -> final rename
  - `--dry-run` prints the request plan without contacting the CDS

Credentials (~/.cdsapirc, the NEW CDS format; the old /api/v2 is gone):
    url: https://cds.climate.copernicus.eu/api
    key: <personal access token from https://cds.climate.copernicus.eu/profile>
plus a one-time acceptance of the ERA5 dataset licence on the CDS website.

Output `era.<YYYYMM>_<d0>-<d1>.{nc,grib}` is read by convert_assim_data.py
(generic xarray path; grib needs cfgrib + eccodes in the stage's interpreter,
which the site profile names). NetCDF avoids the ecCodes dependency entirely.

Example (small validation subset, Andes box, one day):
    python3 era5_download.py --start 2024-10-01 --end 2024-10-01 \
        --bbox -38 -28 -75 -65 --times 00:00,06:00,12:00,18:00 \
        --levels 1,10,50,100,300,500,850,1000 --format netcdf --outdir .
"""
import argparse
import calendar
import datetime as dt
import os
import sys
import time

# Full ERA5 pressure-level set (hPa), surface up to ~48 km.
DEFAULT_LEVELS = [
    "1", "2", "3", "5", "7", "10", "20", "30", "50", "70", "100", "125",
    "150", "175", "200", "225", "250", "300", "350", "400", "450", "500",
    "550", "600", "650", "700", "750", "775", "800", "825", "850", "875",
    "900", "925", "950", "975", "1000",
]
VAR_MAP = {
    "z": "geopotential",
    "u": "u_component_of_wind",
    "v": "v_component_of_wind",
    "t": "temperature",
}


def months_in_range(start, end):
    """Yield (year, month, [days...]) chunked by calendar month over [start, end]."""
    cur = dt.date(start.year, start.month, 1)
    while cur <= end:
        y, m = cur.year, cur.month
        ndays = calendar.monthrange(y, m)[1]
        d0 = max(start, dt.date(y, m, 1))
        d1 = min(end, dt.date(y, m, ndays))
        days = [f"{dd:02d}" for dd in range(d0.day, d1.day + 1)]
        yield y, m, days
        cur = dt.date(y + (m // 12), (m % 12) + 1, 1)


def build_request(year, month, days, levels, variables, area, fmt, times):
    return {
        "product_type": ["reanalysis"],
        "variable": [VAR_MAP[v] for v in variables],
        "year": [str(year)],
        "month": [f"{month:02d}"],
        "day": days,
        "time": times,
        "pressure_level": levels,
        "area": area,  # CDS convention: [North, West, South, East]
        "data_format": fmt,
        "download_format": "unarchived",
    }


def retrieve(client, dataset, request, target, retries, backoff):
    if os.path.exists(target) and os.path.getsize(target) > 0:
        print(f"SKIP (exists): {target}")
        return target
    part = target + ".part"
    for attempt in range(1, retries + 1):
        try:
            client.retrieve(dataset, request, part)
            os.replace(part, target)
            print(f"OK: {target} ({os.path.getsize(target)} bytes)")
            return target
        except Exception as e:  # noqa: BLE001 - report and retry any CDS failure
            print(f"WARN attempt {attempt}/{retries} for {target}: {e}",
                  file=sys.stderr)
            if os.path.exists(part):
                try:
                    os.remove(part)
                except OSError:
                    pass
            if attempt < retries:
                time.sleep(backoff * attempt)
    raise RuntimeError(f"FAILED after {retries} attempts: {target}")


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Generalized ERA5 downloader (WARM-X assimilation)")
    ap.add_argument("--start", required=True, help="YYYY-MM-DD (inclusive)")
    ap.add_argument("--end", required=True, help="YYYY-MM-DD (inclusive)")
    ap.add_argument("--bbox", required=True, nargs=4, type=float,
                    metavar=("LAT_MIN", "LAT_MAX", "LON_MIN", "LON_MAX"),
                    help="geographic box (degrees)")
    ap.add_argument("--vars", default="z,u,v,t",
                    help="comma list among z,u,v,t (default z,u,v,t)")
    ap.add_argument("--levels", default=None,
                    help="comma list of hPa levels (default: full 1..1000)")
    ap.add_argument("--times", default=None,
                    help="comma list HH:MM (default: all 24 hours)")
    ap.add_argument("--format", choices=["grib", "netcdf"], default="netcdf")
    ap.add_argument("--dataset", default="reanalysis-era5-pressure-levels")
    ap.add_argument("--outdir", default=".")
    ap.add_argument("--prefix", default="era")
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--backoff", type=float, default=20.0)
    ap.add_argument("--dry-run", action="store_true",
                    help="print the plan; do not contact the CDS")
    a = ap.parse_args(argv)

    start = dt.date.fromisoformat(a.start)
    end = dt.date.fromisoformat(a.end)
    if end < start:
        ap.error("--end is before --start")
    lat_min, lat_max, lon_min, lon_max = a.bbox
    if lat_max < lat_min or lon_max < lon_min:
        ap.error("--bbox must be LAT_MIN LAT_MAX LON_MIN LON_MAX (min<=max)")
    area = [lat_max, lon_min, lat_min, lon_max]  # N, W, S, E

    variables = [v.strip().lower() for v in a.vars.split(",") if v.strip()]
    for v in variables:
        if v not in VAR_MAP:
            ap.error(f"unknown var '{v}' (allowed: {','.join(VAR_MAP)})")
    levels = (DEFAULT_LEVELS if not a.levels
              else [s.strip() for s in a.levels.split(",") if s.strip()])
    times = ([f"{h:02d}:00" for h in range(24)] if not a.times
             else [s.strip() for s in a.times.split(",") if s.strip()])
    ext = "nc" if a.format == "netcdf" else "grib"
    os.makedirs(a.outdir, exist_ok=True)

    plan = []
    for y, m, days in months_in_range(start, end):
        target = os.path.join(
            a.outdir, f"{a.prefix}.{y}{m:02d}_{days[0]}-{days[-1]}.{ext}")
        plan.append((target,
                     build_request(y, m, days, levels, variables, area,
                                   a.format, times)))

    print(f"Plan: {len(plan)} file(s); area[N,W,S,E]={area}; "
          f"levels={len(levels)}; times={len(times)}; vars={variables}; "
          f"format={a.format}; dataset={a.dataset}")
    for target, _ in plan:
        print("  ->", target)
    if a.dry_run:
        return [t for t, _ in plan]

    import cdsapi
    client = cdsapi.Client()
    out = []
    for target, request in plan:
        out.append(retrieve(client, a.dataset, request,
                            target, a.retries, a.backoff))
    return out


if __name__ == "__main__":
    main()
