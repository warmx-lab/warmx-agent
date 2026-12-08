#!/usr/bin/env python3
"""MERRA-2 adapter for the WARM-X assimilation skill (GES DISC OPeNDAP subset).

Fetches NASA MERRA-2 3-hourly 3-D assimilated fields (collection M2I3NVASM,
inst3_3d_asm_Nv: U, V, T, H on 72 model levels) with SERVER-SIDE spatial/level/
time subsetting over OPeNDAP, and writes one NetCDF per day that
convert_assim_data.py ingests (vertical coord `lev`; `H` = mid-layer geopotential
height in m -> convert treats it as the spatially varying height; vars u,v,t).

Auth: Earthdata Login. Either
  ~/.netrc  ->  machine urs.earthdata.nasa.gov login <user> password <pass>
or env EARTHDATA_USERNAME / EARTHDATA_PASSWORD. The account must authorize the
"NASA GESDISC DATA ARCHIVE" application once (https://urs.earthdata.nasa.gov ->
Applications -> Authorized Apps). MERRA-2 covers 1980-present (real 2024 data).

Example (Andes box, 2024-10-01):
    python3 merra2_download.py --start 2024-10-01 --end 2024-10-01 \
        --bbox -38 -28 -75 -65 --outdir .
"""
import argparse
import datetime as dt
import netrc
import os
import sys

HOST = "https://goldsmr5.gesdisc.eosdis.nasa.gov"
COLL = "M2I3NVASM.5.12.4"
VARS = ["U", "V", "T", "H"]
URS = "urs.earthdata.nasa.gov"


def stream(year):
    return ("MERRA2_100" if year < 1992 else "MERRA2_200" if year < 2001
            else "MERRA2_300" if year < 2011 else "MERRA2_400")


def opendap_url(d):
    pfx = f"{stream(d.year)}.inst3_3d_asm_Nv"
    return f"{HOST}/opendap/MERRA2/{COLL}/{d:%Y}/{d:%m}/{pfx}.{d:%Y%m%d}.nc4"


def out_name(d):
    return f"{stream(d.year)}.inst3_3d_asm_Nv.{d:%Y%m%d}.nc4"


def get_creds():
    u = os.environ.get("EARTHDATA_USERNAME")
    p = os.environ.get("EARTHDATA_PASSWORD")
    if u and p:
        return u, p
    try:
        a = netrc.netrc().authenticators(URS)
        if a:
            return a[0], a[2]
    except Exception:
        pass
    return None, None


def days(start, end):
    d = start
    while d <= end:
        yield d
        d += dt.timedelta(days=1)


def main(argv=None):
    ap = argparse.ArgumentParser(description="MERRA-2 -> WARM-X NetCDF (OPeNDAP subset)")
    ap.add_argument("--start", required=True, help="YYYY-MM-DD")
    ap.add_argument("--end", required=True, help="YYYY-MM-DD")
    ap.add_argument("--bbox", required=True, nargs=4, type=float,
                    metavar=("LAT_MIN", "LAT_MAX", "LON_MIN", "LON_MAX"))
    ap.add_argument("--lev0", type=int, default=None, help="first model level (1=top)")
    ap.add_argument("--lev1", type=int, default=None, help="last model level (72=surface)")
    ap.add_argument("--outdir", default=".")
    ap.add_argument("--dry-run", action="store_true", help="print OPeNDAP URLs; no auth/fetch")
    a = ap.parse_args(argv)

    start = dt.date.fromisoformat(a.start)
    end = dt.date.fromisoformat(a.end)
    if end < start:
        ap.error("--end before --start")
    lat_min, lat_max, lon_min, lon_max = a.bbox
    os.makedirs(a.outdir, exist_ok=True)
    plan = [(d, opendap_url(d), os.path.join(a.outdir, out_name(d)))
            for d in days(start, end)]

    print(f"Plan: {len(plan)} day(s); bbox lat[{lat_min},{lat_max}] lon[{lon_min},{lon_max}]; "
          f"vars {VARS}; collection {COLL}")
    for d, url, out in plan:
        print(f"  {d}  ->  {out}")
        print(f"        {url}")
    if a.dry_run:
        return [out for _, _, out in plan]

    user, pw = get_creds()
    if not user:
        sys.exit("ERROR: no Earthdata credentials (set ~/.netrc for "
                 f"{URS} or EARTHDATA_USERNAME/PASSWORD)")
    # Auth is handled by libnetcdf's OPeNDAP client via ~/.netrc + ~/.dodsrc
    # (HTTP.NETRC/HTTP.COOKIEJAR). The account must authorize the
    # "NASA GESDISC DATA ARCHIVE" application once, or data requests redirect.
    if not os.path.exists(os.path.expanduser("~/.dodsrc")):
        print("WARN: ~/.dodsrc not found — libnetcdf OPeNDAP auth may fail",
              file=sys.stderr)
    import xarray as xr

    results = []
    for d, url, out in plan:
        if os.path.exists(out) and os.path.getsize(out) > 0:
            print(f"SKIP (exists): {out}")
            results.append(out)
            continue
        ds = xr.open_dataset(url, engine="netcdf4")
        sub = ds[VARS].sel(lat=slice(lat_min, lat_max), lon=slice(lon_min, lon_max))
        if a.lev0 is not None or a.lev1 is not None:
            sub = sub.isel(lev=slice((a.lev0 or 1) - 1, a.lev1 or sub.sizes["lev"]))
        part = out + ".part"
        sub.to_netcdf(part)
        os.replace(part, out)
        ny = sub.sizes.get("lat"); nx = sub.sizes.get("lon")
        nz = sub.sizes.get("lev"); nt = sub.sizes.get("time")
        print(f"OK: {out}  (t={nt}, lev={nz}, lat={ny}, lon={nx}, {os.path.getsize(out)} B)")
        results.append(out)
    return results


if __name__ == "__main__":
    main()
