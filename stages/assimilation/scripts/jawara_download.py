#!/usr/bin/env python3
"""JAWARA (JAGUAR-DAS whole-atmosphere reanalysis) downloader/extractor for WARM-X.

The NIPR portal (https://jawara.nipr.ac.jp) serves data MONTH BY MONTH as
per-variable global netCDF-3 files (each ~3 GB: time=744 hourly, level=124 hPa,
lat=64, lon=128). Month pages /download/YYYY/M/ publicly list the file URLs:

    /api/jawara/p/stream{X}/{YYYYMM}/{asm|ana|gss}/{VAR}{YYMM}.nc

The 'asm' (reanalysis) group has U, V, T, Z (geopotential height). There is NO
server-side subsetting, but the server supports HTTP Range and the files are
netCDF-3 classic with `time` as the OUTERMOST contiguous dimension, so we
byte-range fetch only the requested day window (a contiguous block) then subset
lat/lon/level locally -- transferring a small fraction of each 3 GB file.

Output: per-month per-variable subset NetCDF (U/V/T/Z named per the source) and
a combined `jawara.{YYYYMM}.nc` (u,v,t + z geopotential height) that
convert_assim_data.py can ingest.

Auth: login required. /login POSTs userid+password to a SolidStart server
action; we replicate it for a session cookie. Credentials from --userid/
--password, env JAWARA_USERID / JAWARA_PASSWORD, or ~/.jawararc ("userid pass").

Examples:
    python3 jawara_download.py --start 2024-10-01 --end 2024-10-03 \
        --bbox -38 -28 -75 -65 --outdir ./jawara
    python3 jawara_download.py --start 2024-10-01 --end 2024-10-03 --dry-run
"""
import argparse
import datetime as dt
import os
import struct
import sys

import numpy as np

BASE = "https://jawara.nipr.ac.jp"
LOGIN_ACTION = ("/_server?id=src_lib_common_lib_actions_ts--login_action&name="
                "%2Fhome%2Fjawara%2Fsrc%2Flib%2Fcommon_lib_actions.ts"
                "%3Ftsr-directive-use-server%3D")
DEFAULT_VARS = ["U", "V", "T", "Z"]
GROUP = "asm"
NCTYPE = {1: ("b", 1), 2: ("c", 1), 3: (">i2", 2), 4: (">i4", 4),
          5: (">f4", 4), 6: (">f8", 8)}     # nc_type -> (numpy dtype, size)


# ----------------------------------------------------------- credentials/login
def get_creds(cli_user, cli_pass):
    if cli_user and cli_pass:
        return cli_user, cli_pass
    u, p = os.environ.get("JAWARA_USERID"), os.environ.get("JAWARA_PASSWORD")
    if u and p:
        return u, p
    rc = os.path.expanduser("~/.jawararc")
    if os.path.isfile(rc):
        parts = open(rc).read().split()
        if len(parts) >= 2:
            return parts[0], parts[1]
    return None, None


def login(session, userid, password):
    session.post(BASE + LOGIN_ACTION,
                 data={"userid": userid, "password": password},
                 headers={"Referer": BASE + "/login"}, timeout=60)


def is_logged_in(session, probe_url):
    try:
        r = session.get(probe_url, headers={"Range": "bytes=0-3"}, timeout=60)
        return r.status_code in (200, 206) and r.content[:3] == b"CDF"
    except Exception:
        return False


# ----------------------------------------------------------- month URL scrape
import re  # noqa: E402


def months_touched(d0, d1):
    y, m = d0.year, d0.month
    while (y, m) <= (d1.year, d1.month):
        yield y, m
        m = 1 if m == 12 else m + 1
        y = y + 1 if m == 1 else y


def month_file_urls(session, y, m, varlist):
    r = session.get(f"{BASE}/download/{y}/{m}/", timeout=60)
    r.raise_for_status()
    yymm = f"{y % 100:02d}{m:02d}"
    out = {}
    for h in re.findall(r'/api/jawara/[^"\']+?\.nc', r.text):
        mo = re.search(rf"/{GROUP}/([A-Za-z]+){yymm}\.nc$", h)
        if mo and mo.group(1) in varlist:
            out[mo.group(1)] = BASE + h
    return out


# ----------------------------------------------------------- netCDF-3 parsing
def _rng(session, url, a, b):
    r = session.get(url, headers={"Range": f"bytes={a}-{b}"}, timeout=300)
    if r.status_code not in (200, 206):
        raise RuntimeError(f"range {a}-{b} HTTP {r.status_code}")
    return r.content


def _name(buf, o):
    n = struct.unpack_from(">i", buf, o)[0]; o += 4
    s = buf[o:o + n].decode("latin1"); o += n + ((4 - n % 4) % 4)
    return s, o


def _read_attrs(buf, o):
    tag = struct.unpack_from(">i", buf, o)[0]; o += 4
    n = struct.unpack_from(">i", buf, o)[0]; o += 4
    attrs = {}
    for _ in range(n):
        nm, o = _name(buf, o)
        nt = struct.unpack_from(">i", buf, o)[0]; o += 4
        ne = struct.unpack_from(">i", buf, o)[0]; o += 4
        dtp, sz = NCTYPE[nt]
        raw = buf[o:o + ne * sz]
        if nt == 2:
            attrs[nm] = raw.decode("latin1").rstrip("\x00")
        else:
            vals = np.frombuffer(raw, dtype=dtp)
            attrs[nm] = float(vals[0]) if vals.size == 1 else vals
        o += ne * sz + ((4 - (ne * sz) % 4) % 4)
    return attrs, o


def parse_nc3_header(buf):
    """Minimal netCDF-3 classic/64-bit header parse -> (dims, vars).
    dims: name->size (record dim size from numrecs). vars: name->{dimids,nc_type,begin}."""
    assert buf[:3] == b"CDF", "not netCDF-3"
    ver = buf[3]
    begin_fmt, begin_sz = (">q", 8) if ver == 2 else (">i", 4)
    o = 4
    numrecs = struct.unpack_from(">i", buf, o)[0]; o += 4
    # dim_list
    tag = struct.unpack_from(">i", buf, o)[0]; o += 4
    nd = struct.unpack_from(">i", buf, o)[0]; o += 4
    dim_names, dim_sizes = [], []
    if tag == 10:
        for _ in range(nd):
            nm, o = _name(buf, o)
            sz = struct.unpack_from(">i", buf, o)[0]; o += 4
            dim_names.append(nm)
            dim_sizes.append(numrecs if sz == 0 else sz)
    _, o = _read_attrs(buf, o)  # global attrs
    # var_list
    tag = struct.unpack_from(">i", buf, o)[0]; o += 4
    nv = struct.unpack_from(">i", buf, o)[0]; o += 4
    variables = {}
    if tag == 11:
        for _ in range(nv):
            nm, o = _name(buf, o)
            nvd = struct.unpack_from(">i", buf, o)[0]; o += 4
            dimids = list(struct.unpack_from(f">{nvd}i", buf, o)); o += 4 * nvd
            vattrs, o = _read_attrs(buf, o)
            nt = struct.unpack_from(">i", buf, o)[0]; o += 4
            o += 4  # vsize
            begin = struct.unpack_from(begin_fmt, buf, o)[0]; o += begin_sz
            variables[nm] = {"dimids": dimids, "nc_type": nt, "begin": begin,
                             "attrs": vattrs}
    dims = dict(zip(dim_names, dim_sizes))
    return dims, variables, dim_names


# ----------------------------------------------------------- extraction
def extract_var(session, url, y, m, d0, d1, bbox, lev0, lev1):
    """Byte-range extract a JAWARA per-variable file to (var_name, np arrays).
    Returns dict with coords (lon,lat,level,time) and the 4-D data subset."""
    import numpy as np
    hdr = _rng(session, url, 0, 262143)  # 256 KB header
    dims, variables, dim_order = parse_nc3_header(hdr)
    # identify coord (1-D, name==dim) and the 4-D data var
    lonn = next(n for n in dims if n.lower().startswith("lon"))
    latn = next(n for n in dims if n.lower().startswith("lat"))
    levn = next((n for n in dims if n.lower() in ("level", "lev", "plev", "pressure")), None)
    timn = next(n for n in dims if n.lower().startswith("time"))
    datan = next(n for n, v in variables.items()
                 if len(v["dimids"]) == 4)
    nlon, nlat, nlev, ntime = dims[lonn], dims[latn], dims[levn], dims[timn]

    def read_coord(name):
        v = variables[name]
        dt_, sz = NCTYPE[v["nc_type"]]
        n = dims[name]
        raw = _rng(session, url, v["begin"], v["begin"] + n * sz - 1)
        return np.frombuffer(raw, dtype=dt_).astype("f8")

    lons = read_coord(lonn); lats = read_coord(latn); levs = read_coord(levn)

    # time window indices (hourly file for month (y,m))
    mstart = dt.date(y, m, 1)
    i0 = max(0, (d0 - mstart).days * 24)
    i1 = min(ntime, ((d1 - mstart).days + 1) * 24)
    if i1 <= i0:
        return None
    # data var layout [time, level, lat, lon] contiguous, time outer
    v = variables[datan]
    dtp, isz = NCTYPE[v["nc_type"]]
    rec = nlev * nlat * nlon * isz
    a = v["begin"] + i0 * rec
    b = v["begin"] + i1 * rec - 1
    raw = _rng(session, url, a, b)
    arr = np.frombuffer(raw, dtype=dtp).reshape(i1 - i0, nlev, nlat, nlon)

    # spatial subset by index (handle 0-360 vs -180..180 longitude)
    lat_min, lat_max, lon_min, lon_max = bbox
    li = np.where((lats >= lat_min) & (lats <= lat_max))[0]
    if lons.max() > 180.0:                       # file uses 0-360
        lmin, lmax = lon_min % 360, lon_max % 360
    else:
        lmin, lmax = lon_min, lon_max
    if lmin <= lmax:
        oi = np.where((lons >= lmin) & (lons <= lmax))[0]
    else:                                        # box crosses the 0/360 seam
        oi = np.where((lons >= lmin) | (lons <= lmax))[0]
    if li.size == 0 or oi.size == 0:
        raise RuntimeError(f"bbox selects no grid points (lat {li.size}, lon {oi.size}); "
                           f"file lon range [{lons.min():.1f},{lons.max():.1f}]")
    ki = slice((lev0 or 1) - 1, lev1) if (lev0 or lev1) else slice(None)
    la0, la1 = int(li.min()), int(li.max()) + 1
    sub = arr[:, ki, la0:la1, :][:, :, :, oi].astype("f4")
    # mask the fill value (JAWARA uses -999 for underground/missing) -> NaN,
    # so convert_assim_data.py drops those levels (as it does for ERA5).
    fill = float(v["attrs"].get("_FillValue", v["attrs"].get("missing_value", -999.0)))
    if fill < -100:
        sub = np.where(sub <= fill + 1.0, np.nan, sub).astype("f4")
    elif fill > 100:
        sub = np.where(sub >= fill - 1.0, np.nan, sub).astype("f4")
    else:
        sub = np.where(np.isclose(sub, fill), np.nan, sub).astype("f4")
    out_lon = lons[oi]
    out_lon = np.where(out_lon > 180.0, out_lon - 360.0, out_lon)   # -> -180..180
    times = np.array([np.datetime64(f"{y:04d}-{m:02d}-01T00") + np.timedelta64(i0 + k, "h")
                      for k in range(i1 - i0)], dtype="datetime64[ns]")
    return {"name": datan.lower(), "data": sub, "time": times,
            "level": levs[ki], "lat": lats[la0:la1], "lon": out_lon,
            "units": v["attrs"].get("units", "")}


def main(argv=None):
    ap = argparse.ArgumentParser(description="JAWARA byte-range extractor (WARM-X)")
    ap.add_argument("--start", required=True, help="YYYY-MM-DD")
    ap.add_argument("--end", required=True, help="YYYY-MM-DD")
    ap.add_argument("--bbox", nargs=4, type=float, default=[-90, 90, -180, 180],
                    metavar=("LAT_MIN", "LAT_MAX", "LON_MIN", "LON_MAX"))
    ap.add_argument("--vars", default=",".join(DEFAULT_VARS))
    ap.add_argument("--lev0", type=int, default=None)
    ap.add_argument("--lev1", type=int, default=None)
    ap.add_argument("--outdir", default="./jawara")
    ap.add_argument("--userid", default=None)
    ap.add_argument("--password", default=None)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    d0 = dt.date.fromisoformat(a.start); d1 = dt.date.fromisoformat(a.end)
    varlist = [v.strip() for v in a.vars.split(",") if v.strip()]
    os.makedirs(a.outdir, exist_ok=True)
    import requests
    import xarray as xr
    session = requests.Session()
    session.headers["User-Agent"] = "warmx-jawara/1.0"

    if a.dry_run:
        for y, m in months_touched(d0, d1):
            urls = month_file_urls(session, y, m, varlist)
            print(f"{y}-{m:02d}: " + ", ".join(f"{v}->{os.path.basename(u)}"
                                                for v, u in sorted(urls.items())))
        return 0

    userid, password = get_creds(a.userid, a.password)
    if not userid:
        sys.exit("ERROR: no JAWARA credentials (--userid/--password, env, or ~/.jawararc)")
    login(session, userid, password)

    for y, m in months_touched(d0, d1):
        print(f"== {y}-{m:02d} ==")
        # Idempotent re-runs: a month whose product file already exists is
        # not re-downloaded (the JAWARA endpoint can stall for minutes per
        # request, and pipeline restarts should reuse completed months).
        out = os.path.join(a.outdir, f"jawara.{y}{m:02d}.nc")
        if os.path.isfile(out) and os.path.getsize(out) > 0:
            print(f"  exists, skipping download: {out}")
            continue
        urls = month_file_urls(session, y, m, varlist)
        if not urls:
            print("  no files"); continue
        if not is_logged_in(session, next(iter(urls.values()))):
            sys.exit("ERROR: login failed (gated files return error). Check credentials.")
        ds = xr.Dataset()
        for v in varlist:
            if v not in urls:
                print(f"  WARN missing {v}"); continue
            ex = extract_var(session, urls[v], y, m, d0, d1, a.bbox, a.lev0, a.lev1)
            if ex is None:
                print(f"  {v}: no times in window"); continue
            da = xr.DataArray(ex["data"], dims=("time", "level", "latitude", "longitude"),
                              coords={"time": ex["time"], "level": ex["level"],
                                      "latitude": ex["lat"], "longitude": ex["lon"]})
            da["level"].attrs["units"] = "hPa"
            da["latitude"].attrs["units"] = "degrees_north"
            da["longitude"].attrs["units"] = "degrees_east"
            fallback = {"u": "m/s", "v": "m/s", "t": "K", "z": "m"}
            da.attrs["units"] = ex["units"] or fallback.get(ex["name"], "")
            ds[ex["name"]] = da
            print(f"  {v} -> var '{ex['name']}' shape {ex['data'].shape}  "
                  f"[{float(ex['data'].min()):.1f}, {float(ex['data'].max()):.1f}]")
        if not ds.data_vars:
            continue
        out = os.path.join(a.outdir, f"jawara.{y}{m:02d}.nc")
        ds.to_netcdf(out)
        print(f"  wrote {out} ({os.path.getsize(out)} B; vars {list(ds.data_vars)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
