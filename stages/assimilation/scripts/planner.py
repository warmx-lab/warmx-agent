#!/usr/bin/env python3
"""WARM-X assimilation planner: IntentSpec -> altitude-layered source stack.

Turns an event description into a concrete merge plan: an ordered, altitude-
layered list of sources, the vertical blend boundaries, the output grid, and
the merge_wind.inp + plan.json the pipeline consumes (dry-plan / stage-gate).
The default rules and all critical constraints are EXECUTABLE here (not prose):

  default stack (by altitude):
    ERA5      0 .. era_top(=40 km)        -- best low-altitude / terrain winds
    JAWARA    40 .. jawara_top(=125 km)   -- surface->mesosphere winds + T
    HWM+MSIS  125 .. z_top                -- empirical upper layer (U/V union T),
                                             combined at CONVERT (combine=True)

Enforced structural checks (raise PlanError):
  * layers ascending & contiguous; blend_count == n_merge_sources - 1
  * each layer provides u,v,t (a layer with HWM must also have MSIS, & vice
    versa) -- the field-union pairing rule
  * z_top <= every used source's altitude ceiling
Soft checks (flagged, non-blocking):
  * date availability (each source's coverage window vs the requested dates)
  * source has no adapter script yet (must be staged manually)
  * a blend ramp that reaches past a source's DECLARED altitude range: the
    merge evaluates the lower source of seam i up to z_blend_i + dz_blend_i
    and the upper source down to z_blend_i - dz_blend_i, so the registry
    ceiling/floor has to clear the ramp edge, not the layer band edge.

Measured blend gate (issue #207).  The registry check above is advisory
because the registry records a nominal range, not what the converted files
hold.  `clamp_blends()` reads the CONVERTED grid.<layer> files -- the same
bytes merge_wind reads -- and refuses (policy 'clamp', the default) a plan
whose ramp reaches past the worst frame's real data span; `policy='auto'`
re-resolves z_blend/dz_blend inside the admissible window instead, and
`policy='report'` only records.  A plan that already satisfies the window
passes through with its z_blend_km / dz_blend_km objects untouched, so the
emitted merge_wind.inp is character-identical to the unclamped one.

Compositions: default (era+jawara+upper) | era-merra-upper | era-upper |
  default-meteor (era+jawara+condor/msis+hwm/msis; 2-D only) |
  default-meteor-jt (as default-meteor but CONDOR U/V + JAWARA T in 70-110 km; 2-D only).

Usage:
  planner.py --bbox -38 -28 -75 -65 --z-top 300 --start 2024-10-01 --end 2024-10-03
  planner.py --nl "Andes mountain-wave case, domain 10x10x300 km, 2024-10-01 to 2024-10-03"
  planner.py ... --composition era-merra-upper --emit ./andes_plan
"""
import argparse
import dataclasses
import functools
import hashlib
import json
import os
import re
import sys
import threading

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

REQUIRED_FIELDS = ("u", "v", "t")
GAZETTEER = {  # named region -> (center_lat, center_lon); extend as needed
    "andes": (-33.0, -70.0),
    "rockies": (40.0, -106.0),
    "himalaya": (28.0, 85.0),
    "antarctic peninsula": (-65.0, -63.0),
    "southern andes": (-45.0, -71.0),
}


class PlanError(Exception):
    pass


@dataclasses.dataclass
class IntentSpec:
    bbox: tuple          # (lat_min, lat_max, lon_min, lon_max)
    z_top_km: float
    t_start: str         # YYYY-MM-DD
    t_end: str
    event_type: str = "unspecified"
    composition: str = "default"
    form: str = "4d"     # "4d" full field, or "2d" single column [Z,t]
    station: str = None  # meteor/2d reference station (e.g. ALO); None -> bbox center


def station_coords(reg, station):
    """(lat, lon) for a CONDOR station from the registry, or None."""
    if not station:
        return None
    st = reg.get("sources", {}).get("condor", {}).get("stations", {})
    rec = st.get(station.upper())
    return (rec["lat"], rec["lon"]) if rec else None


def load_registry(path):
    if yaml is None:
        raise PlanError("PyYAML not available (a python3 with PyYAML: the site file's WARMX_PYTHON)")
    with open(path) as f:
        return yaml.safe_load(f)


# ------------------------------------------------- converted-source geometry
# Everything below reads the CONVERTED files convert_assim_data.py writes and
# merge_wind consumes (info.<layer> / grid.<layer> / background.<layer>).
# numpy is imported inside each function so this module stays importable in a
# bare interpreter (the dry-plan path needs no numeric stack).

# Granularity of an auto-resolved blend key [km].  The admissible window is
# rounded conservatively INWARD onto this ladder before a seam is placed, so
# the resolved keys render as short %g values in merge_wind.inp and a rerun
# reproduces them exactly.  The gate itself compares against the unrounded
# window, so rounding can never turn a satisfying plan into a refusal.
BLEND_PLACE_GRID_KM = 1.0
# Cap on the centre/half-width fixed-point iteration of _resolve_seam.  Three
# passes settle every measured case in the tree; the cap only bounds a
# placement that oscillates across a rounding boundary.
RESOLVE_MAX_PASSES = 8

# ------------------------------------------------------ converted-file cache
# Parsed payloads of the converted files, keyed on the CONTENT of the bytes
# each payload is derived from (issue #227) rather than on the
# (path, st_mtime_ns, st_size) stat triple this cache carried when the blend
# gate introduced it (issue #207).
#
# Why content, and not a cheaper key.  The converted trees live on the site's
# Lustre scratch, whose inode timestamps are stamped at ONE-SECOND granularity
# (measured: five back-to-back same-size rewrites of one file report five
# identical st_mtime_ns values, all with zero sub-second digits), so a
# same-size rewrite is invisible to a stat key for up to a second of wall
# clock -- the cache would serve the previous contents' axes and ladder.  The
# rewriter is convert_assim_data.py, which build_background.py runs as a
# SUBPROCESS between two gate calls inside one interpreter, so neither the
# inode number nor an in-process generation counter would observe it; and a
# digest of the first and last blocks alone would miss a rewrite that changes
# only the interior of a 4-D height block.  The identity is therefore a
# SHA-256 over EXACTLY the byte range the payload is parsed from, plus the
# file size and path -- and the range is read ONCE, with the digest and the
# payload taken from that one buffer, so no rewrite can slip between the
# identity and the parse.
#
# A derived payload additionally carries the identity of every OTHER file it
# was parsed with: the axes and the height ladder are shaped by the counts in
# info.<layer>, and the field block is flipped by the ordering flag of
# grid.<layer>.  Those dependencies were not covered by the stat key at all,
# so an info.<layer> rewritten beside an unchanged grid.<layer> was previously
# served from the superseded counts.
#
# Cost.  A cache hit costs one open, one read of the range and its digest,
# which is what makes the freshness unconditional; what the cache still saves
# is the parse (the float64 upcast, the reshape and the flip), which
# dominates.  Per gate that is a fixed ~75 us per range on the Lustre scratch
# (the open) plus ~0.6 ms per MB read and hashed, so the added cost grows
# LINEARLY with the converted tree: measured against the stat-keyed version,
# +0.40 ms on check_lattice and -1.2 ms on an auto blend resolve for the 0.24
# MB 2-D ALO product, and +0.46 / +0.78 / +2.14 ms (lattice / report / auto)
# for the 4.5 MB andes 4-D tree, whose auto pass hashes the whole tree once.
# Repeated reads of one range INSIDE a gate are removed by the identity
# snapshot below rather than by weakening the key.
#
# Size.  One slot per (payload family, file, byte range) holds the current
# version only: inserting a payload for a new identity replaces the superseded
# one, so iterating a tree in place cannot accumulate versions (each held a
# full parsed payload -- about 6 MB per rewrite of the andes tree).
_SPAN_CACHE = {}            # (kind, realpath, lo, hi) -> ((deps, id), payload)
_REALPATH = {}              # spelling -> resolved path (see _real)
_PIN = threading.local()    # per-thread stack of gate identity snapshots


def _real(path):
    """os.path.realpath(path), memoised.

    Two spellings of one file (a symlinked run directory, `.` against an
    absolute --data-dir) have to land on ONE cache slot, but realpath lstat()s
    every path component and measures 88-131 us per call on the Lustre scratch
    -- at one call per lookup that alone would dominate a gate.  The memo is a
    LABEL only: the content identity is taken from the open file, and a slot
    serves a payload only when the stored identity matches, so a symlink
    retargeted mid-process can at worst make two files share a slot and
    re-parse each other out -- never serve one file's payload for another.
    """
    try:
        return _REALPATH[path]
    except KeyError:
        rp = _REALPATH[path] = os.path.realpath(path)
        return rp


def _pin_stack():
    """This thread's snapshot stack (see span_snapshot)."""
    try:
        return _PIN.stack
    except AttributeError:
        _PIN.stack = []
        return _PIN.stack


def clear_span_cache():
    """Drop every cached converted-source payload.

    Not required for correctness -- the cache is keyed on file content and
    holds one version per range, so a rewritten file is re-read on its own and
    supersedes its predecessor -- but a long-running driver can call this to
    release the parsed arrays of a tree it has finished with.  The resolved-
    path labels go with them, so a retargeted symlink is picked up too.
    """
    _SPAN_CACHE.clear()
    _REALPATH.clear()


class span_snapshot(object):
    """Identify each converted byte range at most once for the enclosed work.

    Without it a gate re-reads and re-digests the same range several times
    (blend_windows reads a layer's ladder for its own seam and again for the
    seam above it; the auto resolver re-measures the seam disagreement once
    per fixed-point pass).  Each range is identified on ITS FIRST read inside
    the snapshot and re-served from the cache afterwards, and the pins are
    dropped on exit, so the next snapshot re-identifies every file from its
    bytes -- which is the freshness the content key exists to provide.

    What this does NOT promise: the pins are taken lazily, one range at a
    time, so a rewrite landing mid-snapshot between two ranges' FIRST reads is
    still picked up by the later one, and a single verdict can span that
    boundary.  The snapshot bounds re-reads; it is not a filesystem snapshot.

    The two gate entry points enter one automatically.  Wrapping a longer
    sequence in an outer `with span_snapshot():` composes: the gates reuse the
    active pins rather than opening their own, so the whole sequence
    identifies each range once.
    """

    def __enter__(self):
        _pin_stack().append({})
        return self

    def __exit__(self, *exc):
        _pin_stack().pop()
        return False


def _snapshot_gate(fn):
    """Run a gate entry point under a span_snapshot, reusing an active one.

    Opening a nested snapshot would shadow the caller's pins and silently
    reduce an enclosing `with span_snapshot():` to a no-op.
    """
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        if _pin_stack():
            return fn(*args, **kwargs)
        with span_snapshot():
            return fn(*args, **kwargs)
    return wrapped


def _read_id(path, lo=0, hi=None):
    """((realpath, size, sha256 of the range), bytes) for [lo, hi) of `path`.

    The range is read once and hashed from the buffer the caller then parses,
    so the identity always describes the very bytes the payload came from: the
    stat-then-parse window in which a rewrite lands between the key and the
    read does not exist here.  `hi` None reads to end of file.

    `size` is the file's size as of the OPEN, which a concurrent truncation
    can leave larger than the buffer actually delivered -- it is provenance
    for a message, never a length: every caller sizes its payload from the
    bytes in hand.  The path is resolved with realpath so two spellings of one
    file (a symlinked run directory) share one cache slot.
    """
    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        if lo:
            f.seek(lo)
        data = f.read() if hi is None else f.read(max(0, hi - lo))
    return (_real(path), size, hashlib.sha256(data).digest()), data


def _cached(kind, path, lo, hi, deps, parse):
    """(identity, payload) of the byte range [lo, hi) of `path`.

    `kind` names the payload family, `deps` carries the identities of the
    other files the payload was parsed WITH (None when there are none), and
    `parse(raw, size)` builds it from the bytes of the range and the file's
    size at open.  A parse that refuses raises through, and nothing is cached.

    One slot per (kind, file, range) holds the current version only, so a
    superseded payload is released as its replacement is parsed.
    """
    stack = _pin_stack()
    pin = stack[-1] if stack else None
    rp = _real(path)
    slot, pk = (kind, rp, lo, hi), (rp, lo, hi)
    fid = pin.get(pk) if pin is not None else None
    raw = None
    if fid is None:
        fid, raw = _read_id(path, lo, hi)
        if pin is not None:
            pin[pk] = fid
    ent = _SPAN_CACHE.get(slot)
    if ent is not None and ent[0] == (deps, fid):
        return fid, ent[1]
    if raw is None:
        # Pinned identity with no payload behind it: an earlier parse of this
        # range refused inside the same snapshot.  Re-read the bytes to parse
        # (and refuse) again; the pinned identity stands for the snapshot.
        raw = _read_id(path, lo, hi)[1]
    payload = parse(raw, fid[1])
    _SPAN_CACHE[slot] = ((deps, fid), payload)
    return fid, payload


def _f4(raw):
    """float32 little-endian view of `raw`, ignoring a trailing partial value
    (np.fromfile's own truncation behaviour, which np.frombuffer refuses)."""
    import numpy as np
    n = len(raw) - len(raw) % 4
    return np.frombuffer(raw[:n] if n != len(raw) else raw, dtype="<f4")


def _info_entry(layer, data_dir="."):
    """(identity, (ns, h_vary, fields)) of info.<layer>.

    The identity travels into the cache key of every payload parsed WITH these
    counts, so a rewritten info.<layer> re-derives them all.
    """
    def parse(raw, size):
        txt = raw.decode("utf-8", "replace")
        tok = txt.split("\n")[0].split()
        if len(tok) < 6:
            raise PlanError(f"info.{layer}: malformed count record "
                            f"'{txt[:60]}'")
        ns = [int(t) for t in tok[:5]]
        h_vary = tok[5].strip() == "True"
        m = re.search(r"^Fields\s+\[(.*)\]", txt, re.M)
        fields = ([s.strip().strip("'\"") for s in m.group(1).split(",")]
                  if m else [])
        return (ns, h_vary, fields)

    return _cached("info", os.path.join(data_dir, "info." + layer),
                   0, None, None, parse)


def _info_counts(layer, data_dir="."):
    """(ns, h_vary, fields) from info.<layer>.

    Line 1 is `n_lon n_lat n_h n_fields n_time h_vary reversehs` -- the same
    record merge_wind's get_range parses.  The field order comes from the
    `Fields [...]` row, matched anywhere in the file: the `hs (...) = [...]`
    row wraps over many lines on a 100+-level source, so a line index would
    not locate it.
    """
    return _info_entry(layer, data_dir)[1]


def _grid_z_flag(layer, data_dir="."):
    """(height array, flipped) of a converted layer, shaped
    (n_time, n_h, n_lat, n_lon), in km.  grid.<layer> is float32
    little-endian: x(n1), y(n2), t(n5), then
    z -- n3 values when the vertical grid is uniform in space/time, else
    n1*n2*n3*n5 with n1 fastest, then n2, n3, n5 (merge_wind's read_dat).
    Heights are metres on disk.

    A descending vertical axis is flipped to ascending on the same test
    read_dat applies (the first column of the first frame), so callers see
    the ladder in the order the merge splines it; the second return value
    says whether the flip happened, so a caller reading the paired field
    data can apply the same flip.

    Only the height block is read and digested; the axis prefix ahead of it is
    _grid_xyt's payload and carries its own identity, so each cache entry is
    keyed on exactly the bytes it serves.
    """
    iid, (ns, h_vary, _) = _info_entry(layer, data_dir)
    n1, n2, n3, n4, n5 = ns
    off = n1 + n2 + n5
    cnt = n1 * n2 * n3 * n5 if h_vary else n3
    need = off + cnt

    def parse(raw, size):
        import numpy as np
        # Sized from the BYTES DELIVERED, never from the stat: a truncation
        # landing between the open and the read leaves `size` describing a
        # file that is no longer there, and the reshape below would raise a
        # bare ValueError on the short buffer instead of refusing here.
        got = min(size // 4, off + len(raw) // 4)
        if got < need:
            raise PlanError(f"grid.{layer}: {got} float32 values, "
                            f"expected at least {need} for ns={ns} "
                            f"h_vary={h_vary}")
        a = _f4(raw)
        if h_vary:
            z = a[:cnt].reshape((n5, n3, n2, n1))
        else:
            z = np.broadcast_to(a[:n3].reshape((1, n3, 1, 1)),
                                (n5, n3, n2, n1))
        z = z.astype("f8") / 1000.0
        flipped = bool(n3 > 1 and z[0, 0, 0, 0] > z[0, -1, 0, 0])
        if flipped:
            z = z[:, ::-1].copy()
        z.flags.writeable = False
        return (z, flipped)

    return _cached("gridz", os.path.join(data_dir, "grid." + layer),
                   4 * off, 4 * need, iid, parse)[1]


def _grid_z_km(layer, data_dir="."):
    """Ascending height array of a converted layer, in km."""
    return _grid_z_flag(layer, data_dir)[0]


def _grid_xyt(layer, data_dir="."):
    """(x, y, t) coordinate axes of a converted layer, as float64 arrays.

    grid.<layer> opens with the three separable axes merge_wind's read_dat
    reads before the heights: x(n1) in degrees, y(n2) in degrees, t(n5) in
    seconds (relative on a current build; the legacy archived trees carry
    absolute epoch seconds).  The arrays are returned AS STORED -- a
    descending axis stays descending, and no longitude unwrap is applied
    here; lattice_spans() owns that arithmetic so the merge semantics live
    in exactly one place.

    A missing or short grid.<layer> is a located PlanError, never a bare
    OSError: the caller is a plan-time gate, not a file utility.

    Only the axis prefix is read and digested -- on a 4-D source that is a few
    hundred bytes of a file whose height block runs to megabytes.
    """
    iid, (ns, _, _) = _info_entry(layer, data_dir)
    n1, n2, n3, n4, n5 = ns
    path = os.path.join(data_dir, "grid." + layer)
    if not os.path.exists(path):
        raise PlanError(f"grid.{layer}: no such file under {data_dir} -- the "
                        f"lattice gate reads the CONVERTED grid files; run "
                        f"the conversion for layer '{layer}' first")
    need = n1 + n2 + n5

    def parse(raw, size):
        # Sized from the BYTES DELIVERED (see _grid_z_flag): a truncation
        # between the open and the read would otherwise pass the stat test and
        # hand back short axes with no diagnostic at all.
        got = min(size // 4, len(raw) // 4)
        if got < need:
            raise PlanError(f"grid.{layer}: {got} float32 values, "
                            f"expected at least {need} for the x/y/t axes of "
                            f"ns={ns}")
        a = _f4(raw)
        x = a[:n1].astype("f8")
        y = a[n1:n1 + n2].astype("f8")
        t = a[n1 + n2:need].astype("f8")
        for v in (x, y, t):
            v.flags.writeable = False
        return (x, y, t)

    return _cached("gridxyt", path, 0, 4 * need, iid, parse)[1]


def source_span_km(layer, data_dir="."):
    """Per-frame (top_km, bot_km) of a CONVERTED layer, worst case over columns.

    Returns the per-frame MINIMUM over columns of the column top and the
    per-frame MAXIMUM over columns of the column bottom -- the worst case each
    per-column spline in merge_wind's blend() has to meet.  The vertical axis
    may be stored descending (read_dat flips it at load), so the column top and
    bottom are taken as max/min over the level axis, never as the first and
    last element.
    """
    z = _grid_z_km(layer, data_dir)
    top = z.max(axis=1).min(axis=(1, 2))
    bot = z.min(axis=1).max(axis=(1, 2))
    return top, bot


def source_node_spacing_km(layer, z_km, data_dir="."):
    """(mean, max) width of the source node interval that brackets z_km, over
    every column and frame; (None, None) when no column brackets it.

    The blended field inside a ramp is a cubic interpolant of the source
    nodes, so a ramp narrower than the local node spacing blends toward an
    interpolated value rather than toward data (the JAWARA 12.8-17.5 km top
    interval of the 2023-01 product).
    """
    z = _grid_z_km(layer, data_dir)     # numpy arrives with the height array
    lo, hi = z[:, :-1], z[:, 1:]
    m = (lo <= z_km) & (hi > z_km)
    if not m.any():
        return (None, None)
    d = (hi - lo)[m]
    return (float(d.mean()), float(d.max()))


def _layer_field_index(layer, name, data_dir="."):
    _, _, fields = _info_counts(layer, data_dir)
    lf = [f.lower() for f in fields]
    return lf.index(name) if name in lf else None


def _layer_uv(layer, data_dir="."):
    """(U, V, heights) of a converted layer, each shaped (n5, n3, n2, n1), or
    None when it declares no u/v pair or carries no background file.

    background.<layer> is float32 with n1 fastest, then n2, n3, n4, n5
    (merge_wind's read_dat), i.e. shape (n5, n4, n3, n2, n1).  A layer stored
    on a descending vertical axis is flipped WITH its ladder, so the returned
    fields stay paired with the heights _grid_z_flag returns.  U and V are
    VIEWS on the cached payload, so a repeated call copies nothing.
    """
    iid, (ns, _, _) = _info_entry(layer, data_dir)
    n1, n2, n3, n4, n5 = ns
    iu = _layer_field_index(layer, "u", data_dir)
    iv = _layer_field_index(layer, "v", data_dir)
    if iu is None or iv is None:
        return None
    path = os.path.join(data_dir, "background." + layer)
    if not os.path.exists(path):
        return None
    z, flipped = _grid_z_flag(layer, data_dir)

    def parse(raw, size):
        a = _f4(raw)
        if a.size != n1 * n2 * n3 * n4 * n5:
            raise PlanError(f"background.{layer}: {a.size} values, "
                            f"expected {n1 * n2 * n3 * n4 * n5}")
        out = a.reshape((n5, n4, n3, n2, n1)).astype("f8")
        if flipped:                  # keep the field paired with its ladder
            out = out[:, :, ::-1].copy()
        out.flags.writeable = False
        return out

    # `flipped` comes from grid.<layer>: the field block is stored in lockstep
    # with the ladder, so a re-ordered ladder re-orders this payload too.
    hit = _cached("dat", path, 0, None, (iid, flipped), parse)[1]
    return hit[:, iu], hit[:, iv], z


def _layer_column_means(layer, z_km, data_dir="."):
    """(per-frame mean U, per-frame mean V, per-frame column count) at z_km,
    reduced on the layer's OWN horizontal and vertical grid; None when the
    layer has no u/v pair or no background file.

    Every column is interpolated linearly onto z_km along its own vertical
    ladder; a column whose ladder does not bracket z_km contributes nothing
    and is not counted (a frame with no bracketing column carries count 0 and
    a mean of 0.0, which the caller discards on the count).
    """
    import numpy as np
    got = _layer_uv(layer, data_dir)
    if got is None:
        return None
    u, v, z = got
    n3 = z.shape[1]
    inside = (z.min(axis=1) <= z_km) & (z.max(axis=1) >= z_km)   # (n5,n2,n1)
    # Bracketing node index per column, ascending ladder; a one-level layer
    # degenerates to that single level (w = 0 below).
    k0 = np.clip((z <= z_km).sum(axis=1) - 1, 0, max(n3 - 2, 0))[:, None]
    k1 = np.minimum(k0 + 1, n3 - 1)
    z0 = np.take_along_axis(z, k0, axis=1)[:, 0]
    z1 = np.take_along_axis(z, k1, axis=1)[:, 0]
    dzc = z1 - z0
    w = np.where(dzc > 0.0, (z_km - z0) / np.where(dzc > 0.0, dzc, 1.0), 0.0)
    cnt = inside.sum(axis=(1, 2))
    safe = np.where(cnt > 0, cnt, 1)
    means = []
    for f in (u, v):
        f0 = np.take_along_axis(f, k0, axis=1)[:, 0]
        f1 = np.take_along_axis(f, k1, axis=1)[:, 0]
        val = f0 + w * (f1 - f0)
        means.append(np.where(inside, val, 0.0).sum(axis=(1, 2)) / safe)
    return (means[0], means[1], cnt)


def seam_disagreement(lower, upper, z_km, data_dir="."):
    """(mean |dU|, mean |dV|, n_frames) between two converted layers at z_km.

    Each layer is reduced to a per-frame value ON ITS OWN GRID first -- every
    column that brackets z_km is interpolated onto z_km along that column's
    own vertical ladder and averaged over the layer's columns -- and only then
    are the two frame means differenced.  The two layers therefore need not
    share a horizontal grid, which converted layers generally do not on a
    multi-column build (ERA5 0.25 deg, JAWARA ~2.8 deg, HWM/MSIS 5 deg by
    default).  A frame counts only when BOTH layers have at least one
    bracketing column; on a single-column product the statistic reduces
    exactly to the per-frame column-to-column difference.

    The returned value is the mean magnitude of the frame-mean vector jump,
    so on a multi-column build a jump that reverses sign across the domain
    partially cancels: this is a ramp-sizing statistic (the width rule feeds
    on the systematic hand-over offset), not a per-column error norm.
    Returns (None, None, 0) when either layer lacks u/v or no frame brackets
    z_km.  Both layer files are cached and the reduction is vectorised, so
    this runs once per seam over the whole product.
    """
    import numpy as np
    lo_s = _layer_column_means(lower, z_km, data_dir)
    up_s = _layer_column_means(upper, z_km, data_dir)
    if lo_s is None or up_s is None:
        return (None, None, 0)
    (ul, vl, cl), (uu, vu, cu) = lo_s, up_s
    nt = min(cl.size, cu.size)
    m = (cl[:nt] > 0) & (cu[:nt] > 0)
    n = int(m.sum())
    if n == 0:
        return (None, None, 0)
    du = float(np.abs(uu[:nt][m] - ul[:nt][m]).mean())
    dv = float(np.abs(vu[:nt][m] - vl[:nt][m]).mean())
    return (du, dv, n)


def blend_width_km(du_mean, shear_target=3.0, floor_km=5.0):
    """Blend half-width that keeps the transition-attributable shear at the
    target [m/s/km].

    merge_wind's blend weight is the rational S=2.5 curve
    0.5*(1 + s*(5 + s^2)/(2 + 4 s^2)) with s = (z - z_c)/dz, whose peak slope
    is 1.25/dz, so a source-to-source wind difference |dU| handed over across
    a half-width dz induces a shear of 1.25*|dU|/dz at the ramp centre.
    Validated on the 2023-01 ALO product: |dU| 44 m/s over dz 5 km predicts
    11.0 m/s/km against a measured 10.70 at the seam-centre level.

    `du_mean` is a MAGNITUDE of the source-to-source disagreement, and the
    resolver feeds it the horizontal vector hypot(|dU|, |dV|): that is the
    quantity `blend_shear_target` is stated against and the one
    `seam_shear_table`'s FLAGGED verdict is computed on, and sizing on the
    zonal component alone understated the requirement by ~45 % on the
    campaign products (issue #363).  `floor_km` is the effective floor the
    caller resolved -- the registry `blend_dz_km` raised, where the sources
    are measured, by half the local node spacing of the coarser side.
    """
    if du_mean is None:
        return float(floor_km)
    return max(float(floor_km), 1.25 * float(du_mean) / float(shear_target))


def _grid_up(v, g=BLEND_PLACE_GRID_KM):
    import math
    return math.ceil(v / g - 1e-9) * g


def _grid_dn(v, g=BLEND_PLACE_GRID_KM):
    import math
    return math.floor(v / g + 1e-9) * g


def spans_available(plan, data_dir):
    """True when every layer of `plan` has a converted info.<layer> under
    `data_dir` -- the condition for measured (rather than registry) mode."""
    if data_dir is None:
        return False
    return all(os.path.exists(os.path.join(data_dir, "info." + L["name"]))
               for L in plan["layers"])


def blend_windows(plan, data_dir, reg, margin_km=None, payload_top_km=None):
    """Per-seam admissible ramp window from the measured (or, without a data
    directory, the declared) source spans.

    For seam i (0-based) between layers i and i+1 the merge evaluates the
    LOWER layer up to z_blend + dz_blend and the UPPER layer down to
    z_blend - dz_blend, so the admissible ramp window is

      z_hi = min over frames of top(layer i) - margin
      z_lo = max( z_lo_data,                      # data + payload floor
                  z_blend[i-1] + dz_blend[i-1] )  # ramps must not overlap
      z_lo_data = max( max over frames of bot(layer i+1) + margin,
                       payload_top_km[i+1] )      # science payload floor

    The margin is the same clearance at both ends of the window (issue #363).
    It used to be subtracted from the lower layer's data top only, so a ramp
    could be placed with its base exactly on the upper source's lowest node:
    no extrapolation results -- splint at xa(1) returns ya(1) -- but the
    natural-spline end condition y''=0 is then imposed at the level where the
    upper source's weight starts to rise, and the ramp's lowest node interval
    blends toward a curvature-free end segment.  The payload floor is a
    stated science limit and takes no clearance.

    The two floors are recorded separately: `z_lo` gates the plan AS
    REQUESTED (its own seams must not overlap), while `z_lo_data` is the part
    that belongs to the sources and survives a re-placement of the seam below
    it -- a resolver rebuilds the floor from `z_lo_data` and the ramp top the
    previous seam actually RESOLVED to, never from the requested one.

    `payload_top_km` is keyed by the 1-based seam number, matching the
    merge_wind.inp z_blend<n> keys.  Returns one dict per seam with the
    window, the measured spans, the local node spacing of both sides at the
    requested centre, and the frame counts the refusal message quotes.
    """
    d = reg.get("defaults", {}) if reg else {}
    if margin_km is None:
        margin_km = float(d.get("blend_margin_km", 2.0))
    payload_top_km = payload_top_km or {}
    layers = plan["layers"]
    zb, dzb = plan["z_blend_km"], plan["dz_blend_km"]
    measured = spans_available(plan, data_dir)

    def span(L):
        """(top_min, top_mean, top_max, bot_min, bot_mean, bot_max, nframes,
        per-frame tops, per-frame bottoms)."""
        if measured:
            top, bot = source_span_km(L["name"], data_dir)
            return (float(top.min()), float(top.mean()), float(top.max()),
                    float(bot.min()), float(bot.mean()), float(bot.max()),
                    int(top.size), top, bot)
        srcs = reg["sources"]
        alt = [srcs[s]["altitude_km"] for s in L["sources"] if s in srcs]
        if not alt:
            return (None,) * 6 + (0, None, None)
        t = float(min(a[1] for a in alt))
        b = float(max(a[0] for a in alt))
        return (t, t, t, b, b, b, 0, None, None)

    rows, prev_top = [], None
    for i in range(len(layers) - 1):
        lo_L, hi_L = layers[i], layers[i + 1]
        sl, su = span(lo_L), span(hi_L)
        # The data-top margin applies to a MEASURED span only: a registry
        # altitude_km entry is already a nominal, rounded declaration.
        marg = margin_km if measured else 0.0
        z_hi = None if sl[0] is None else sl[0] - marg
        floors = []
        if su[5] is not None:
            floors.append(su[5] + marg)      # same clearance as the top (#363)
        pay = payload_top_km.get(i + 1)
        if pay is not None:
            floors.append(float(pay))
        z_lo_data = max(floors) if floors else None
        if prev_top is not None:
            floors.append(prev_top)
        z_lo = max(floors) if floors else None
        sp_lo = (source_node_spacing_km(lo_L["name"], zb[i], data_dir)
                 if measured else (None, None))
        sp_hi = (source_node_spacing_km(hi_L["name"], zb[i], data_dir)
                 if measured else (None, None))
        row = {
            "seam": i + 1,
            "layer_lo": lo_L["name"], "layer_hi": hi_L["name"],
            "z_blend_km": float(zb[i]), "dz_blend_km": float(dzb[i]),
            "ramp_lo_km": float(zb[i]) - float(dzb[i]),
            "ramp_hi_km": float(zb[i]) + float(dzb[i]),
            "top_km": sl[0], "top_mean_km": sl[1], "top_max_km": sl[2],
            "bot_km": su[5], "bot_min_km": su[3], "bot_mean_km": su[4],
            "n_frames": max(sl[6], su[6]),
            "margin_km": float(marg),
            "payload_top_km": None if pay is None else float(pay),
            "z_lo": z_lo, "z_hi": z_hi, "z_lo_data": z_lo_data,
            "prev_ramp_top_km": prev_top,
            "node_dz_lo_km": sp_lo[1], "node_dz_hi_km": sp_hi[1],
            "frames_top_short": None, "frames_bot_short": None,
        }
        if measured:
            tops, bots = sl[7], su[8]
            row["frames_top_short"] = int((tops < row["ramp_hi_km"]).sum())
            row["frames_bot_short"] = int((bots > row["ramp_lo_km"]).sum())
        rows.append(row)
        prev_top = row["ramp_hi_km"]
    return rows


def _endpoint_notes(plan, data_dir, rows):
    """INFO rows for the two ramp-free ends of the stack.

    merge_wind sets z_beg(1) = -1e7 and z_end(n_files) = +1e7, so the
    bottom-most source is splined down to zo0 and the top-most up to zo1
    with no ramp.  Reaching a little below the lowest node is by design (the
    ERA5 column is splined 92-122 m below its lowest level to reach z = 0);
    the reach is reported so the amount is visible, never refused.
    """
    layers = plan["layers"]
    if not layers or data_dir is None:
        return []
    out = []
    first, last = layers[0]["name"], layers[-1]["name"]
    zo0 = float(plan.get("zo0_km", 0.0))
    zo1 = float(plan.get("zo1_km", 0.0))
    try:
        bot = float(source_span_km(first, data_dir)[1].max())
        out.append({"end": "bottom", "layer": first, "data_km": bot,
                    "target_km": zo0, "reach_km": max(0.0, bot - zo0)})
        top = float(source_span_km(last, data_dir)[0].min())
        out.append({"end": "top", "layer": last, "data_km": top,
                    "target_km": zo1, "reach_km": max(0.0, zo1 - top)})
    except (OSError, PlanError):
        return []
    return out


def _grid_near(v, g=BLEND_PLACE_GRID_KM):
    return round(v / g) * g


def _resolved_floor(row, prev_ramp_top):
    """Ramp floor to place a seam against: the seam's own data/payload floor
    raised, when the seam below it has already been placed, by the ramp top
    that seam RESOLVED to.

    The row's `z_lo` carries the requested plan's no-overlap floor instead,
    which a resolver must not inherit -- the requested ramp below may have
    moved, and quoting its top would constrain (or refuse) the seam against a
    window that exists neither in the data nor in the resolved plan.
    """
    cand = [v for v in (row.get("z_lo_data"), prev_ramp_top) if v is not None]
    return max(cand) if cand else None


def _resolve_seam(row, data_dir, shear_target, floor_km):
    """(z_blend, dz_blend, note, info) placed inside a seam's admissible
    window.  `info` carries the width the rule asked for and the floors that
    produced it: {want_dz_km, floor_eff_km, node_floor_km, shortfall}.

    The planned centre encodes the science (a layer band top is where the
    stack is meant to hand over), so it is kept whenever the window can host
    the ramp around it; only a centre the window cannot host is moved, and
    then by the least amount.  The half-width comes from the measured
    disagreement through blend_width_km, capped at half the window.  Both
    keys land on the BLEND_PLACE_GRID_KM ladder so the emitted deck values
    stay short.

    Two floors bind the width, both documented in `source_registry.yaml` and
    `assim.rst` and, since issue #363, both enforced: the registry
    `blend_dz_km`, and half the local node spacing of the coarser side at the
    seam, so the full ramp is at least one source node interval wide and the
    hand-over reaches a real node of that side rather than only its
    interpolant.  The disagreement is taken as the horizontal VECTOR
    magnitude hypot(|dU|, |dV|), the quantity the shear target and the
    seam-shear verdict are stated on.

    The width and the placement are coupled -- the disagreement is a function
    of altitude, and a centre the window has to move changes the altitude the
    width should be measured at -- so the pair is iterated to a fixed point:
    the returned half-width is the one measured at the returned centre.  That
    is what makes a re-resolution of an already-resolved plan reproduce it
    (the plan.json build_background.py writes is a valid input to another
    `--blend-policy auto` run).  The iteration is capped at
    RESOLVE_MAX_PASSES and stops early on a repeated (centre, half-width)
    pair; a placement that has not reached a fixed point keeps its last
    iterate and says so in the note.
    """
    import math
    nil = {"want_dz_km": None, "floor_eff_km": float(floor_km),
           "node_floor_km": None, "shortfall": False}
    z_lo, z_hi = row["z_lo"], row["z_hi"]
    if z_lo is None or z_hi is None:
        return (row["z_blend_km"], row["dz_blend_km"], "window unknown", nil)
    lo_r, hi_r = _grid_up(z_lo), _grid_dn(z_hi)
    if hi_r < lo_r:
        return (None, None, "window empty", nil)
    half = 0.5 * (hi_r - lo_r)
    want_c = _grid_near(row["z_blend_km"])
    probe, seen, settled = want_c, [], False
    for _ in range(RESOLVE_MAX_PASSES):
        duh = None
        nodes = []
        if data_dir is not None:
            du, dv = seam_disagreement(row["layer_lo"], row["layer_hi"],
                                       probe, data_dir)[:2]
            if du is not None:
                duh = math.hypot(du, dv)
            for lay in (row["layer_lo"], row["layer_hi"]):
                nd = source_node_spacing_km(lay, probe, data_dir)[1]
                if nd is not None:
                    nodes.append(nd)
        # The ramp must span at least one node interval of the coarser side,
        # i.e. 2*dz >= node spacing (issue #363, previously reported only).
        node_floor = 0.5 * max(nodes) if nodes else None
        floor_eff = max(float(floor_km), node_floor or 0.0)
        want = blend_width_km(duh, shear_target, floor_eff)
        dz = min(_grid_up(want), half)
        z = min(max(want_c, lo_r + dz), hi_r - dz)
        if abs(z - probe) < 1e-9:   # width measured where the seam lands
            settled = True
            break
        if (z, dz) in seen:         # cycle across a rounding boundary
            break
        seen.append((z, dz))
        probe = z
    note = ""
    if dz < floor_eff - 1e-9:
        which = (f"the registry floor {floor_km:g} km"
                 if floor_eff <= float(floor_km) + 1e-9 else
                 f"the {floor_eff:g} km floor set by the {2 * floor_eff:g} km "
                 f"source node spacing at the seam")
        note = (f"window is only {2 * half:g} km wide: half-width {dz:g} km "
                f"is below {which}")
    elif dz < want - 1e-9:
        note = (f"half-width capped at {dz:g} km by the window; the "
                f"{shear_target:g} m/s/km width rule wants {want:.2f} km")
    if not settled:
        note = ((note + "; ") if note else "") + (
            "centre and half-width did not reach a fixed point: the "
            f"half-width is the one measured at {probe:g} km, not at the "
            f"{z:g} km centre")
    info = {"want_dz_km": float(want), "floor_eff_km": float(floor_eff),
            "node_floor_km": None if node_floor is None else float(node_floor),
            "shortfall": bool(dz < want - 1e-9)}
    return (z, dz, note, info)


def _raw_overlap_want(row, data_dir, shear_target, floor_km, want_c):
    """Width the rule asks for at a seam whose admissible window is EMPTY,
    measured on the RAW overlap band of the two sources (issue #365).

    An empty window (its floor above its ceiling) offers the resolver no
    altitude to measure the source disagreement at, so `_resolve_seam`
    returns no width -- and a regeneration request with no width asks for
    nothing, which is how the loop used to be unreachable on this case.  The
    raw overlap band `bot_km .. top_km`, without the clearance the window
    keeps at both of its ends, is still non-empty in this regime (that
    clearance is what closed the window), so the width is measured there: at
    the requested centre clamped into the band.  The request the loop then
    acts on is a MEASURED width, which is what its convergence argument rests
    on -- each pass reads the disagreement at the seam and the next pass
    checks it.

    When the raw bands do not overlap at all, or nothing can be read there,
    no disagreement was measured and none is invented: the effective floor
    (the registry `blend_dz_km` raised by half the local node spacing where
    that is known) stands in for the width, and the row records which of the
    two the request came from in `want_dz_source`.  The next pass, which then
    has data below the old base, corrects it.

    Returns {want_dz_km, floor_eff_km, node_floor_km, want_probe_km,
    want_dz_source}.
    """
    import math
    bot, top = row.get("bot_km"), row.get("top_km")
    probe, duh, nodes = None, None, []
    if (data_dir is not None and bot is not None and top is not None
            and float(bot) <= float(top) + 1e-9):
        probe = min(max(_grid_near(float(want_c)), float(bot)), float(top))
        du, dv = seam_disagreement(row["layer_lo"], row["layer_hi"],
                                   probe, data_dir)[:2]
        if du is not None:
            duh = math.hypot(du, dv)
        for lay in (row["layer_lo"], row["layer_hi"]):
            nd = source_node_spacing_km(lay, probe, data_dir)[1]
            if nd is not None:
                nodes.append(nd)
    node_floor = 0.5 * max(nodes) if nodes else None
    floor_eff = max(float(floor_km), node_floor or 0.0)
    return {"want_dz_km": float(blend_width_km(duh, shear_target, floor_eff)),
            "floor_eff_km": float(floor_eff),
            "node_floor_km": None if node_floor is None else float(node_floor),
            "want_probe_km": None if probe is None else float(probe),
            "want_dz_source": "raw-overlap" if duh is not None else "floor"}


def _regenerable_floor(layer, reg):
    """Lowest altitude a layer's sources are VALID at, or None when the
    layer's data bottom is not the builder's to move.

    A run-model source (HWM14, NRLMSIS) is computed where the builder asks
    for it, so the converted layer's data bottom is a pipeline decision and
    the registry `altitude_km` floor is the real limit.  Every other adapter
    delivers what the archive holds, and a layer that mixes the two is bound
    by its downloaded partner, so only an all-run-model layer qualifies.
    """
    srcs = (reg or {}).get("sources", {})
    names = layer.get("sources") or []
    if not names:
        return None
    if not all(srcs.get(s, {}).get("adapter") == "run-model" for s in names):
        return None
    return max(float(srcs[s]["altitude_km"][0]) for s in names)


def _regen_base_request(row, want_c, prev_top, valid_floor):
    """(z_blend, dz_blend, generation base) a shortfall seam asks the builder
    for, or (None, None, None) when no base can widen it (issue #365).

    A run-model layer (HWM14/NRLMSIS) is COMPUTED, so the converted layer's
    data bottom is a base the builder chose, and when it is the window floor
    the width rule is capped by a pipeline decision rather than by the
    sources.  The request is the ramp the rule asked for, `want_dz_km`, laid
    inside the window as the resolver would lay it -- the requested centre
    kept where it fits, the ramp top at the window ceiling otherwise -- but
    with the layer's generated base removed from the floor and only the
    floors the sources own left in place: their registry validity floor plus
    the same clearance the window keeps at its top, a stated payload floor,
    and the ramp top the seam below resolved to.  The base then sits one
    margin under that ramp, so the layer's lowest node is one clearance below
    the foot of the hand-over exactly as issue #363 requires.  Every term is
    taken on the BLEND_PLACE_GRID_KM ladder the resolver places on, so the
    base hosts the half-width the resolver will then ask for rather than
    missing it by a rounding step.  A wanted ramp that does not fit even with
    the generated base removed returns None: that shortfall is the sources'
    and no regeneration touches it.

    The request is the shallowest base that admits the width just measured,
    and the builder's loop is what makes it converge.  The width rule reads
    the source disagreement AT the seam, and that disagreement exists only
    where both layers hold data, so it cannot be measured below the layer's
    current base: each regeneration is the first data there is down there,
    and where the sources disagree more the lower the comparison is taken the
    next pass asks for more width and a deeper base.  Measured on the 2023-01
    ALO window the request contracts, 115 -> 96 -> 90 -> 86 km (19, 6, 4 km),
    with the rule satisfied at the third pass; the three NZ2D windows of the
    same suite each settle in one pass.  A build can still end with its base
    below what its final ramp needs, because the width measured at the first
    probe can exceed the one the settled placement uses (32.8 against 27 km
    on NZ2D W1, leaving the base at 74 km under an 88 km ramp base).  That
    direction is harmless: it only moves the upper source's spline end
    condition further from the ramp.

    Re-resolving the seam against a window whose floor is only the validity
    floor was tried instead -- it would put the request and the placement in
    one function -- and rejected on measurement: the resolver's own
    fixed-point iteration then probes centres below the layer's data, where
    the disagreement is not defined and the width rule collapses to its
    floor, so the iterate it returns is arbitrary -- on a seam whose overlap
    band is thin it asked for 5 km of relief against an 84 km request, which
    is the direction that leaves the defect in place.  This expression reads
    only widths that were measured.
    """
    want, z_hi = row.get("want_dz_km"), row.get("z_hi")
    if want is None or z_hi is None:
        return (None, None, None)
    marg = float(row["margin_km"])
    dz = _grid_up(float(want))
    hi_r = _grid_dn(float(z_hi))
    floors = [float(valid_floor) + marg]
    if row.get("payload_top_km") is not None:
        floors.append(float(row["payload_top_km"]))
    if prev_top is not None:
        floors.append(float(prev_top))
    # the requested centre where the ceiling leaves room for it, the ramp top
    # on the ceiling otherwise, and never below a floor the sources own
    ramp_lo = max(min(_grid_near(float(want_c)), hi_r - dz) - dz, max(floors))
    if ramp_lo + 2.0 * dz > hi_r + 1e-9:
        return (None, None, None)
    return (ramp_lo + dz, dz, max(float(valid_floor), ramp_lo - marg))


def regen_passes(regen):
    """The list of regeneration passes in a builder record, which is either
    the record dict or (historically) the list of passes itself."""
    if isinstance(regen, dict):
        return regen.get("passes") or []
    return regen or []


def format_run_model_iterations(regen):
    """One line naming the run-model regenerations a build performed, and how
    the loop stopped.

    `regen` is build_background.py's record: the passes, the bound in force
    (`--run-model-regen-max`) and the reason the loop exited -- `fixed-point`
    when no base moved on the last pass, `bound` when the count stopped it,
    `unmeasured` when nothing was measured.  The reason matters to an
    operator reading a refusal: only `bound` leaves a request the loop never
    acted on, and only then does a larger bound change anything.
    """
    iters = regen_passes(regen)
    if not iters:
        return ""
    by = {}
    for it in iters:
        by.setdefault(it["layer"], []).append(it)
    parts = []
    for layer, seq in by.items():
        chain = " -> ".join([f"{seq[0]['base_before_km']:g}"]
                            + [f"{r['base_after_km']:g}" for r in seq])
        parts.append(f"{layer} generated from {chain} km")
    how = ""
    if isinstance(regen, dict):
        if regen.get("exit") == "bound":
            how = (f" (stopped at the --run-model-regen-max bound of "
                   f"{regen.get('regen_max')} pass(es))")
        elif regen.get("exit") == "fixed-point":
            how = " (stopped where no base moved: the loop's fixed point)"
        elif regen.get("exit") == "unmeasured":
            how = " (stopped: the gate measured no source spans)"
    return (f"  run-model regeneration: {len(iters)} iteration(s) -- "
            + "; ".join(parts) + how)


@_snapshot_gate
def clamp_blends(plan, data_dir=None, reg=None, policy="clamp",
                 shear_target=None, payload_top_km=None, margin_km=None,
                 accept_shortfall=False, defer_empty=False,
                 regen_context=None):
    """Gate or resolve a plan's blend keys against the source spans.

    policy 'clamp' (default)  raise PlanError when a seam's ramp reaches past
                              its window; a satisfying plan keeps its
                              z_blend_km / dz_blend_km objects untouched, so
                              merge_inp_text renders character-identically.
    policy 'auto'             re-place every seam inside its window
                              (_resolve_seam); entries whose resolved value
                              equals the requested one are left as they are.
                              A half-width the window cannot host at the
                              shear target is a REFUSAL unless
                              `accept_shortfall` (issue #363): a capped ramp
                              is a delivered artifact, and the shortfall used
                              to be a note in the report.  It says nothing
                              about a width the OPERATOR states through
                              --dz-blend, which is not resolved here.
    policy 'report'           record only, never raise.

    `data_dir` None, or a directory missing any info.<layer>, selects registry
    mode: the declared altitude_km ranges stand in for the measured spans, the
    findings are advisory, and report['source'] is 'registry'.  Always sets
    plan['blend_report'] and returns the plan.

    Under 'auto' a shortfall row additionally carries `regen_base_km` and the
    `regen_z_blend_km` / `regen_dz_blend_km` ramp that goes with it (issue
    #365): the generation base the upper layer needs for the width the rule
    just asked for to fit its window, when that layer is one the builder
    generates (HWM14/NRLMSIS).  It is a measurement, not an action --
    `build_background.py` is what regenerates the layer and re-runs this
    gate, and the next pass of that loop is what checks this one.

    `defer_empty` is that loop's own flag and no operator's: a seam whose
    admissible window is EMPTY -- its floor, the upper layer's generated data
    bottom plus the clearance, above its ceiling -- is recorded as a
    shortfall row carrying the same `regen_*` request instead of refusing, so
    the loop regenerates the layer lower and the next pass re-resolves inside
    a window that exists.  Every other caller, the builder's own final gate
    included, still refuses such a window: `accept_shortfall` accepts a ramp
    NARROWER than the shear target asks for, never one the sources cannot
    host.

    `regen_context` is that loop's record (passes, bound, exit reason).  It
    only changes the text of the shortfall refusal: on the builder's path the
    refusal states what the loop did instead of inviting the operator to run
    it.
    """
    if policy not in ("clamp", "auto", "report"):
        raise PlanError(f"unknown blend policy '{policy}' "
                        "(clamp | auto | report)")
    d = (reg or {}).get("defaults", {})
    if shear_target is None:
        shear_target = float(d.get("blend_shear_target", 3.0))
    floor_km = float(d.get("blend_dz_km", 5.0))
    rows = blend_windows(plan, data_dir, reg or {"defaults": {}, "sources": {}},
                         margin_km=margin_km, payload_top_km=payload_top_km)
    measured = spans_available(plan, data_dir)
    data_dir_eff = data_dir if measured else None

    violations = []
    for r in rows:
        bad = []
        if r["z_hi"] is not None and r["ramp_hi_km"] > r["z_hi"] + 1e-9:
            bad.append("top")
        if r["z_lo"] is not None and r["ramp_lo_km"] < r["z_lo"] - 1e-9:
            bad.append("bottom")
        r["verdict"] = "ok" if not bad else "violation:" + "+".join(bad)
        if bad:
            violations.append(r)

    if policy == "auto":
        # The centres AS REQUESTED: the loop below overwrites them on the
        # plan and on the rows, and the base request of issue #365 is stated
        # against the request like every other placement.
        want_c0 = [float(v) for v in plan["z_blend_km"]]
        prev_top = None
        for r in rows:
            # Re-place against the sources and the seam BELOW as resolved --
            # the requested plan's own no-overlap floor is discarded here, so
            # a second auto pass over an already-resolved plan reproduces it.
            r["z_lo"] = _resolved_floor(r, prev_top)
            i = r["seam"] - 1
            # The layer above the seam, when its data bottom is one the
            # builder generates and can therefore move (issue #365).
            vf = _regenerable_floor(plan["layers"][i + 1], reg)
            z, dz, note, info = _resolve_seam(r, data_dir_eff, shear_target,
                                              floor_km)
            empty = z is None
            if empty and not (defer_empty and vf is not None):
                raise PlanError(_refusal_text(plan, rows, data_dir, measured,
                                              shear_target, floor_km,
                                              policy=policy))
            if empty:
                # The extreme case of the circularity issue #365 removes: the
                # window's floor is the upper layer's own GENERATED data
                # bottom plus the clearance and it sits above the ceiling, so
                # no ramp can be placed at all and the resolver measures no
                # width.  Inside the builder's regeneration loop the row
                # becomes a shortfall carrying the width measured on the raw
                # overlap band, so the loop lowers the base and the next pass
                # re-resolves inside a window that exists; the nominal
                # centre and half-width stay AS REQUESTED (nothing was
                # resolved), and the plan's keys are therefore untouched.
                z, dz = float(r["z_blend_km"]), float(r["dz_blend_km"])
                w = _raw_overlap_want(r, data_dir_eff, shear_target,
                                      floor_km, want_c0[i])
                info = {"want_dz_km": w["want_dz_km"],
                        "floor_eff_km": w["floor_eff_km"],
                        "node_floor_km": w["node_floor_km"],
                        "shortfall": True}
                r["want_probe_km"] = w["want_probe_km"]
                r["want_dz_source"] = w["want_dz_source"]
                lo_t = "-inf" if r["z_lo"] is None else f"{r['z_lo']:.3f}"
                hi_t = "+inf" if r["z_hi"] is None else f"{r['z_hi']:.3f}"
                src = ("measured on the raw overlap band at "
                       f"{w['want_probe_km']:g} km"
                       if w["want_dz_source"] == "raw-overlap" else
                       f"the {w['floor_eff_km']:g} km floor, no disagreement "
                       "being measurable")
                note = (f"admissible ramp window [{lo_t}, {hi_t}] km is "
                        "EMPTY: no ramp can be placed, and the floor is the "
                        f"generated data bottom of {r['layer_hi']}; the "
                        f"{w['want_dz_km']:.2f} km width the rule asks for "
                        f"here is {src}")
            r["window_empty"] = empty
            # Both keys carry a value only on an empty window, where the
            # width could not be measured at the seam: they say where the
            # request's width came from instead.
            r.setdefault("want_probe_km", None)
            r.setdefault("want_dz_source", None)
            r["resolved_z_blend_km"], r["resolved_dz_blend_km"] = z, dz
            r["resolve_note"] = note
            r["want_dz_km"] = info["want_dz_km"]
            r["node_floor_km"] = info["node_floor_km"]
            r["floor_eff_km"] = info["floor_eff_km"]
            r["shortfall"] = info["shortfall"]
            if abs(float(plan["z_blend_km"][i]) - z) > 1e-12:
                plan["z_blend_km"][i] = z
            if abs(float(plan["dz_blend_km"][i]) - dz) > 1e-12:
                plan["dz_blend_km"][i] = dz
            r["z_blend_km"], r["dz_blend_km"] = z, dz
            r["ramp_lo_km"], r["ramp_hi_km"] = z - dz, z + dz
            r["verdict"] = "violation:window-empty" if empty else "resolved"
            if data_dir_eff is not None:      # spacing at the NEW centre
                r["node_dz_lo_km"] = source_node_spacing_km(
                    r["layer_lo"], z, data_dir_eff)[1]
                r["node_dz_hi_km"] = source_node_spacing_km(
                    r["layer_hi"], z, data_dir_eff)[1]
            # issue #365: when the width falls short, record the ramp the
            # rule asked for laid inside the window with the upper layer's
            # GENERATED base removed from the floor, and the base that ramp
            # needs.  A run-model layer is computed, so that base is the
            # builder's to move; this module only measures and records it,
            # because it writes no files and runs no adapter.  The three keys
            # are None when the layer's data bottom is not the builder's or
            # when the wanted ramp does not fit even without it.
            r["regen_z_blend_km"] = None
            r["regen_dz_blend_km"] = None
            r["regen_base_km"] = None
            if r["shortfall"]:
                if vf is not None:
                    fz, fdz, fbase = _regen_base_request(
                        r, want_c0[i], prev_top, vf)
                    r["regen_z_blend_km"] = fz
                    r["regen_dz_blend_km"] = fdz
                    r["regen_base_km"] = fbase
            prev_top = z + dz
        violations = []

    missing = ([L["name"] for L in plan["layers"]
                if not os.path.exists(os.path.join(data_dir,
                                                   "info." + L["name"]))]
               if data_dir is not None and not measured else [])
    report = {
        "source": "measured" if measured else "registry",
        "policy": policy,
        "data_dir": data_dir,
        "missing_layers": missing,
        "margin_km": (rows[0]["margin_km"] if rows else
                      float(d.get("blend_margin_km", 2.0))),
        "shear_target": float(shear_target),
        "floor_km": floor_km,
        "accept_shortfall": bool(accept_shortfall),
        "seams": rows,
        "endpoints": _endpoint_notes(plan, data_dir_eff, rows),
        "violations": [r["seam"] for r in violations],
        "shortfalls": [r["seam"] for r in rows if r.get("shortfall")],
    }
    plan["blend_report"] = report
    # Registry mode is advisory by construction: the declared altitude_km
    # ranges are nominal, and check_plan already flags a ramp that reaches
    # past one.  Only a MEASURED violation refuses.
    if violations and policy == "clamp" and measured:
        raise PlanError(_refusal_text(plan, rows, data_dir, measured,
                                      shear_target, floor_km, policy=policy))
    # A resolved half-width the window cannot grow to is a property of the
    # DELIVERED product, not a note about the plan: the hand-over shear it
    # leaves is above the stated target everywhere in the ramp (issue #363).
    if report["shortfalls"] and not accept_shortfall:
        raise PlanError(_shortfall_text(rows, shear_target,
                                        regen=regen_context))
    return plan


def _shortfall_text(rows, shear_target, regen=None):
    """Located refusal for an auto resolve the window could not widen to.

    `regen` is the caller's context: None on planner.py's own plan gate,
    where `--blend-policy auto` has not run and naming it is the remedy, and
    build_background.py's regeneration record on the builder's final gate,
    where it HAS run -- there the refusal states the passes performed, how
    the loop stopped and the base a further pass would ask for, because
    telling an operator to re-run `auto` after the builder just ran it three
    times sends them back to the same refusal (issue #365).
    """
    out = ["BLEND WIDTH SHORTFALL: the resolved ramp is narrower than the "
           f"{shear_target:g} m/s/km shear target needs."]
    for r in rows:
        if not r.get("shortfall"):
            continue
        if r.get("window_empty"):
            out.append(
                f"  - seam {r['seam']} ({r['layer_lo']} -> "
                f"{r['layer_hi']}): its admissible window is EMPTY, so no "
                f"ramp can be placed at all; the width rule wants "
                f"{r['want_dz_km']:.2f} km "
                + ("measured on the raw overlap band at "
                   f"{r['want_probe_km']:g} km"
                   if r.get("want_dz_source") == "raw-overlap" else
                   "from the width floor, no disagreement being measurable "
                   "in an empty window"))
        else:
            out.append(
                f"  - seam {r['seam']} ({r['layer_lo']} -> {r['layer_hi']}): "
                f"resolved z_blend {r['z_blend_km']:g} +/- "
                f"{r['dz_blend_km']:g} km; the width rule wants "
                f"{r['want_dz_km']:.2f} km "
                "(disagreement measured as the horizontal vector |dUh|)")
        lo = "-inf" if r["z_lo"] is None else f"{r['z_lo']:.3f}"
        hi = "+inf" if r["z_hi"] is None else f"{r['z_hi']:.3f}"
        out.append(f"      admissible ramp window [{lo}, {hi}] km: floor "
                   + ("the upper source's data bottom "
                      f"{r['bot_km']:.3f} km + margin {r['margin_km']:g} km"
                      if r.get("bot_km") is not None else "unknown")
                   + (f", payload floor {r['payload_top_km']:g} km"
                      if r.get("payload_top_km") is not None else "")
                   + (f", ceiling the lower source's data top "
                      f"{r['top_km']:.3f} km - margin {r['margin_km']:g} km"
                      if r.get("top_km") is not None else ""))
        if r.get("node_floor_km"):
            out.append(f"      node-spacing floor {r['node_floor_km']:.2f} km "
                       f"(half the coarser side's local node interval)")
    out.append("  A run-model (HWM/MSIS) layer's data bottom is a GENERATED "
               "base, not a validity limit: state the seam you want with "
               "--z-blend / --dz-blend and the layer is generated under it.")
    pend = [r for r in rows if r.get("regen_base_km") is not None]
    asked = ", ".join(f"seam {r['seam']} would need {r['layer_hi']} "
                      f"generated from {r['regen_base_km']:g} km"
                      for r in pend)
    # the same requests as a list, for a sentence that already says who asks
    pending = ", ".join(f"seam {r['seam']}: {r['layer_hi']} from "
                        f"{r['regen_base_km']:g} km" for r in pend)
    if regen is None:
        # planner.py's own plan gate: the builder has not run, so the base
        # the width needs is a request nobody has acted on yet.
        if asked:
            out.append("  build_background.py --blend-policy auto does that "
                       "itself -- it regenerates such a layer from the base "
                       "the width needs and re-resolves (issue #365) -- so "
                       "this refusal is a plan gate, not a build: " + asked)
    else:
        # The builder's final gate: state what its loop actually did.  Only
        # an exit on the count leaves a request the loop never acted on, so
        # only then is a larger bound the remedy named first.
        line = format_run_model_iterations(regen)
        if line:
            # Verbatim, so build_background.py does not print the chain a
            # second time under the refusal.
            out.append(line)
        else:
            out.append("  the builder's run-model regeneration moved no "
                       "generation base on this build"
                       + (" (the gate measured no source spans)"
                          if isinstance(regen, dict)
                          and regen.get("exit") == "unmeasured" else ""))
        bound = isinstance(regen, dict) and regen.get("exit") == "bound"
        if pending:
            out.append(("  a further pass would ask for " + pending)
                       + ("; the bound is what stopped it, so a larger "
                          "--run-model-regen-max continues the iteration"
                          if bound else
                          ", which this build's own iteration did not "
                          "reach: no further pass of it widens this seam"))
        elif bound:
            out.append("  the bound is what stopped the loop; a larger "
                       "--run-model-regen-max continues the iteration")
    out.append("  --accept-seam-shortfall builds anyway and records the "
               "shortfall in plan.json; --blend-shear-target restates the "
               "target the width is sized against.")
    return "\n".join(out)


def _suggest(plan, rows, data_dir, shear_target, floor_km):
    """(z_blend list, dz_blend list) a `--blend-policy auto` run would emit."""
    zs, dzs, prev_top = [], [], None
    for r in rows:
        rr = dict(r)
        rr["z_lo"] = _resolved_floor(rr, prev_top)
        z, dz = _resolve_seam(rr, data_dir, shear_target, floor_km)[:2]
        if z is None:
            return (None, None)
        zs.append(z)
        dzs.append(dz)
        prev_top = z + dz
    return (zs, dzs)


def _refusal_text(plan, rows, data_dir, measured, shear_target, floor_km,
                  policy="clamp"):
    """Located refusal for a plan the sources cannot support.

    `policy` is the policy in force: under 'auto' the seam could not be
    placed at all, so the "re-resolve automatically" line is suppressed --
    that is the run that just failed.
    """
    src = "measured source spans" if measured else "declared source ranges"
    out = [f"BLEND CLAMP REJECTED ({src}"
           + (f" in {data_dir}" if data_dir else "") + "):"]
    for r in rows:
        if not str(r.get("verdict", "")).startswith("violation"):
            continue
        out.append(
            f"  - seam {r['seam']} ({r['layer_lo']} -> {r['layer_hi']}): "
            f"requested z_blend {r['z_blend_km']:g} +/- {r['dz_blend_km']:g} km")
        if "top" in r["verdict"]:
            out.append(
                f"      evaluates {r['layer_lo']} up to {r['ramp_hi_km']:.3f} km; "
                f"worst-frame data top {r['top_km']:.3f} km"
                + (f", {r['frames_top_short']} of {r['n_frames']} frames stop "
                   f"below {r['ramp_hi_km']:.3f} km"
                   if r["frames_top_short"] is not None else ""))
        if "bottom" in r["verdict"]:
            out.append(
                f"      evaluates {r['layer_hi']} down to {r['ramp_lo_km']:.3f} km; "
                f"worst-frame data bottom {r['bot_km']:.3f} km"
                + (f", {r['frames_bot_short']} of {r['n_frames']} frames start "
                   f"above {r['ramp_lo_km']:.3f} km"
                   if r["frames_bot_short"] is not None else ""))
        lo = "-inf" if r["z_lo"] is None else f"{r['z_lo']:.3f}"
        hi = "+inf" if r["z_hi"] is None else f"{r['z_hi']:.3f}"
        # Name the floor's origin when it is the plan's own previous ramp
        # rather than the sources: that floor moves when the seam below is
        # re-placed, and the suggestion below is computed against the data.
        prev, dat = r.get("prev_ramp_top_km"), r.get("z_lo_data")
        why = ""
        if (prev is not None and r["z_lo"] is not None
                and abs(r["z_lo"] - prev) < 1e-9
                and (dat is None or prev > dat + 1e-9)):
            why = (f"; the floor is seam {r['seam'] - 1}'s REQUESTED ramp "
                   "top, not the sources' "
                   + ("floor" if dat is None else f"{dat:.3f} km"))
        out.append(f"      admissible ramp window [{lo}, {hi}] km "
                   f"(data-top margin {r['margin_km']:g} km{why})")
    zs, dzs = _suggest(plan, rows, data_dir if measured else None,
                       shear_target, floor_km)
    if zs:
        out.append("  satisfy with:  --z-blend "
                   + " ".join(f"{v:g}" for v in zs)
                   + "  --dz-blend " + " ".join(f"{v:g}" for v in dzs))
    if policy != "auto":
        out.append("  or re-resolve automatically with:  --blend-policy auto")
    out.append("  (--blend-policy report records the finding without "
               "refusing; --payload-top <seam>:<km> raises a ramp base)")
    return "\n".join(out)


def format_blend_report(report):
    """Human-readable table of a clamp_blends() report."""
    if not report:
        return ""
    L = [f"blend report ({report['source']} spans, policy {report['policy']}, "
         f"margin {report['margin_km']:g} km, shear target "
         f"{report['shear_target']:g} m/s/km)"]
    if report.get("missing_layers"):
        L.append(f"  ADVISORY ONLY: {report['data_dir']} has no converted "
                 f"info.<layer> for "
                 f"{', '.join(report['missing_layers'])}; the declared "
                 f"registry ranges stand in for the measured spans")
    if not report["seams"]:
        L.append("  (single-layer plan: no blend seam)")
    for r in report["seams"]:
        top = "n/a" if r["top_km"] is None else f"{r['top_km']:.2f}"
        bot = "n/a" if r["bot_km"] is None else f"{r['bot_km']:.2f}"
        lo = "-inf" if r["z_lo"] is None else f"{r['z_lo']:.2f}"
        hi = "+inf" if r["z_hi"] is None else f"{r['z_hi']:.2f}"
        L.append(f"  seam {r['seam']} {r['layer_lo']:>8s} -> "
                 f"{r['layer_hi']:<8s} ramp {r['ramp_lo_km']:g}..."
                 f"{r['ramp_hi_km']:g} km "
                 f"(z_blend {r['z_blend_km']:g} +/- {r['dz_blend_km']:g})  "
                 f"[{r['verdict']}]")
        L.append(f"      {r['layer_lo']} data top {top} km, "
                 f"{r['layer_hi']} data bottom {bot} km, "
                 f"window [{lo}, {hi}] km")
        if r.get("resolve_note"):
            L.append(f"      note: {r['resolve_note']}")
        if r.get("shortfall") and report.get("accept_shortfall"):
            L.append("      ACCEPTED SHORTFALL (--accept-seam-shortfall): the "
                     "hand-over shear across this ramp exceeds the "
                     f"{report['shear_target']:g} m/s/km target")
        # The ramp should be at least as wide as the coarser side's local
        # node spacing; inside a narrower ramp the hand-over never reaches a
        # source node of that side.
        cand = [(r.get("node_dz_lo_km"), r["layer_lo"]),
                (r.get("node_dz_hi_km"), r["layer_hi"])]
        cand = [c for c in cand if c[0] is not None]
        if cand:
            nd, who = max(cand)
            if nd > 2.0 * r["dz_blend_km"] + 1e-9:
                L.append(f"      note: {who} node spacing at the seam is "
                         f"{nd:.2f} km, wider than the "
                         f"{2 * r['dz_blend_km']:g} km ramp -- the ramp blends "
                         f"toward an interpolant, not toward data")
    for e in report.get("endpoints", []):
        if e["reach_km"] > 1e-9:
            L.append(f"  {e['end']:>6s} end: {e['layer']} splined "
                     f"{1000.0 * e['reach_km']:.0f} m past its data "
                     f"({e['data_km']:.3f} km) to reach "
                     f"{e['target_km']:g} km  [by design, no ramp]")
    return "\n".join(L)


# ------------------------------------------------------- lattice gate (#220)
# The horizontal/time twin of the vertical blend gate above.  merge_wind
# evaluates EVERY later source on source 1's x/y/t lattice, and splint
# extrapolates its end cubic past a source's data with no bound and (before
# issue #216) no diagnostic, so a source whose bounding box or time window is
# smaller than source 1's silently contributes extrapolated values over the
# uncovered part of the product.  merge_wind now reports that at merge time;
# the gate here is the PLAN-time statement of the same rule, run as soon as
# the converted files exist and before merge_wind.inp is written.
#
# Measured only.  source_registry.yaml records no structured bbox or time
# coverage per source, so there is no registry fallback: without converted
# files the gate reports that it could not run rather than guessing.
#
# No intersection-clamp policy is offered, deliberately.  Which lattice the
# product carries is a plan decision -- source 1's lattice IS the product
# lattice and the range of the lattice's block (doc/source/user/assim.rst,
# "The horizontal and time lattice") -- so silently narrowing it after
# conversion would change the delivered product's grid without the plan
# saying so.  The repair belongs upstream: widen the under-covering source's
# request at CONVERT, or narrow the requested domain/window.


def lattice_spans(plan, data_dir):
    """Per-layer x/y/t lattice in merge_wind's own coordinates.

    Mirrors the COORDINATE HANDLING of read_dat()/lon_branch() in
    merge_wind.f -- KEEP THE TWO IN LOCKSTEP (merge_wind.f's lon_branch
    carries the reciprocal note).  What is mirrored, in the order the merge
    applies it:

      1. the SIGNED date-line unwrap of x (a step above +180 deg is a
         westward wrap and loses 360, a step below -180 gains 360),
         accumulating along the axis, the stored values already lying in
         (-180, 180] as read_dat's first loop leaves them;
      2. the endpoint flip: an axis whose first node exceeds its last is
         reversed, on x, y and t alike;
      3. the wind-header branch normalisation of x (a first node below -180
         gains a whole turn), which only the descending-crossing repair in
         (1) can trigger;
      4. the strict-monotonicity refusal (the plan-time twin of merge_wind's
         axis_mono): a repeated or inverted interior node is a located
         PlanError here, exactly as it is a located stop there.  This module
         must NOT quietly sort what the merge refuses;
      5. the branch anchoring of layers 2..N: a rigid shift by 360*k, k in
         {-1, 0, 1} chosen to minimise the distance between the layer's axis
         MIDPOINT and layer 1's, a tie keeping k = 0.  Layer 1 keeps its own
         branch: it is the merge lattice.

    What is NOT mirrored: the height ladder, the field data and the read
    order that carries them (read_dat reverses the data in lockstep with a
    flipped axis), the interpolation itself, and merge_wind's own vertical
    checks.  This function measures axes only.

    Returns one dict per layer, in plan order:
      {"name", "x": axis, "y": axis, "t": axis} with each axis
      {"lo", "hi", "n", "d_lo", "d_hi", "nodes", "shift_deg"} -- `nodes` the
    processed ascending values, `d_lo`/`d_hi` the axis's own end intervals
    (the tolerance basis), `shift_deg` the branch shift applied (x only).
    """
    import numpy as np

    def unwrap(v):
        """Signed longitude unwrap of a stored axis (merge_wind read_dat)."""
        w = np.array(v, dtype="f8")
        w[w > 180.0] -= 360.0
        for i in range(1, w.size):
            d = w[i] - w[i - 1]
            if d > 180.0:
                w[i] -= 360.0
            elif d < -180.0:
                w[i] += 360.0
        return w

    def flip(v):
        """merge_wind's endpoint ordering test: reverse a descending axis."""
        return v[::-1].copy() if v.size > 1 and v[0] > v[-1] else v

    def mono(v, layer, ax):
        """merge_wind's axis_mono, at plan time."""
        for i in range(1, v.size):
            if v[i] <= v[i - 1]:
                same = ("; the two nodes are IDENTICAL at the float32 "
                        "storage precision of the grid file (a time axis "
                        "written as ABSOLUTE epoch seconds cannot resolve a "
                        "cadence below about 128 s -- convert the source "
                        "with a RELATIVE time axis)"
                        if v[i] == v[i - 1] else "")
                raise PlanError(
                    f"LATTICE GATE REJECTED: layer {layer} carries a "
                    f"non-monotone {ax} axis in grid.{layer}: node {i + 1} "
                    f"value {v[i]:g} does not exceed node {i} value "
                    f"{v[i - 1]:g} (tested after the date-line unwrap and "
                    f"the ascending flip, exactly as merge_wind's read_dat "
                    f"does){same}.  The spline bracket search requires a "
                    f"strictly ascending axis: supply the source with a "
                    f"monotone coordinate axis.")

    def axis(v, shift=0.0):
        s = np.asarray(v, dtype="f8") + shift
        d_lo = float(s[1] - s[0]) if s.size > 1 else None
        d_hi = float(s[-1] - s[-2]) if s.size > 1 else None
        return {"lo": float(s[0]), "hi": float(s[-1]), "n": int(s.size),
                "d_lo": d_lo, "d_hi": d_hi, "nodes": s,
                "shift_deg": float(shift)}

    out = []
    mid_1 = None
    for L in plan["layers"]:
        name = L["name"]
        x, y, t = _grid_xyt(name, data_dir)
        xu = flip(unwrap(x))
        if xu.size and xu[0] < -180.0:      # the wind-header branch (x0>=-180)
            xu = xu + 360.0
        yu, tu = flip(y), flip(t)
        mono(xu, name, "x")
        mono(yu, name, "y")
        mono(tu, name, "t")
        mid = 0.5 * (float(xu[0]) + float(xu[-1]))
        shift = 0.0
        if mid_1 is None:
            mid_1 = mid
        else:
            best = abs(mid - mid_1)
            for k in (-1, 1):
                d = abs(mid + 360.0 * k - mid_1)
                if d < best:                      # strict: a tie keeps k = 0
                    best, shift = d, 360.0 * k
        out.append({"name": name, "x": axis(xu, shift),
                    "y": axis(yu), "t": axis(tu)})
    return out


# Axis label -> (unit, the merge_wind.inp / convert surface that sets it).
_LATTICE_AXES = (("x", "deg", "longitude"), ("y", "deg", "latitude"),
                 ("t", "s", "time window"))


def _axis_coverage(src, tgt):
    """(n_lo, n_hi, ov_lo, ov_hi, tol_lo, tol_hi) of a target lattice against
    one source axis.

    The multi-node tolerance is span_probe's: 1/1000 of the SOURCE's own end
    interval, the amount by which a shared grid may differ at its endpoints
    through round-off.  A one-node axis has no interval, and span_probe has
    no tolerance for that case at all (it refuses a one-node axis outright),
    so the degenerate branch here mirrors ax_tol's instead -- magnitude-
    relative, 1e-6 of the value floored at 1e-6 -- which is the constant
    interp() uses to decide that two collapsed reference columns are the
    same column.

    Two deliberate wording differences from merge_wind, both because this
    gate speaks before the merge rather than during it: a one-node source
    axis against a multi-node lattice is refused HERE from the node counts
    alone (merge_wind refuses it inside interp(), i.e. only once the axis is
    actually interpolated), and a one-node source against a one-node lattice
    is ACCEPTED through the tolerance above rather than reaching any
    span_probe message at all -- that is the 2-D collapsed-column class.
    """
    if src["n"] > 1:
        tol_lo = 1.0e-3 * abs(src["d_lo"])
        tol_hi = 1.0e-3 * abs(src["d_hi"])
    else:
        tol_lo = tol_hi = 1.0e-6 * max(1.0, abs(src["lo"]))
    n_lo = n_hi = 0
    ov_lo = ov_hi = 0.0
    for v in tgt["nodes"]:
        if v < src["lo"] - tol_lo:
            n_lo += 1
            ov_lo = max(ov_lo, src["lo"] - float(v))
        if v > src["hi"] + tol_hi:
            n_hi += 1
            ov_hi = max(ov_hi, float(v) - src["hi"])
    return (n_lo, n_hi, ov_lo, ov_hi, tol_lo, tol_hi)


@_snapshot_gate
def check_lattice(plan, data_dir, policy="refuse"):
    """Gate layers 2..N against layer 1's x/y/t lattice on the CONVERTED files.

    policy 'refuse' (default)  raise PlanError when a later layer's axis does
                               not cover the merge lattice
    policy 'report'            print WARNING lines and return the report

    `data_dir` None, or a directory with no converted info.<layer>, disables
    the gate: the registry carries no bbox/time coverage, so there is nothing
    to fall back to.  Always sets plan['lattice_report'] and returns the plan.
    """
    if policy not in ("refuse", "report"):
        raise PlanError(f"unknown lattice policy '{policy}' (refuse | report)")
    layers = plan["layers"]
    report = {"source": "measured", "policy": policy, "data_dir": data_dir,
              "target": layers[0]["name"] if layers else None,
              "layers": [], "violations": [], "notes": []}
    plan["lattice_report"] = report
    if not layers:
        # A plan with no layers is malformed upstream (check_plan's business,
        # and _layers_for never produces one); the gate has nothing to
        # measure and says so rather than raising IndexError on layers[0].
        report["source"] = "unavailable"
        report["notes"].append("the plan carries no layers: there is no "
                               "merge lattice to measure against")
        return plan
    if not spans_available(plan, data_dir):
        report["source"] = "unavailable"
        report["notes"].append(
            "no converted info.<layer> under "
            f"{data_dir if data_dir else '(no --data-dir)'}: the lattice gate "
            "is measured-only (source_registry.yaml carries no bbox or time "
            "coverage), so it did not run")
        return plan

    # Under 'report' the gate never raises -- including on an unreadable or
    # non-monotone axis, which lattice_spans refuses before any policy branch
    # is reached.  The finding is printed and recorded instead, so a
    # reporting run surveys a whole tree rather than stopping at its first
    # defective layer.
    try:
        spans = lattice_spans(plan, data_dir)
    except PlanError as e:
        if policy != "report":
            raise
        report["source"] = "unreadable"
        report["notes"].append(str(e))
        report["violations"].append(("(axes unreadable)", "-"))
        print("WARNING: " + str(e))
        return plan
    report["spans"] = [{"name": s["name"],
                        "x": [s["x"]["lo"], s["x"]["hi"], s["x"]["n"]],
                        "y": [s["y"]["lo"], s["y"]["hi"], s["y"]["n"]],
                        "t": [s["t"]["lo"], s["t"]["hi"], s["t"]["n"]],
                        "x_shift_deg": s["x"]["shift_deg"]}
                       for s in spans]
    tgt = spans[0]
    for s in spans[1:]:
        row = {"name": s["name"], "axes": {}}
        for ax, unit, what in _LATTICE_AXES:
            a_s, a_t = s[ax], tgt[ax]
            if a_s["n"] < 2 <= a_t["n"]:
                # merge_wind's own one-node refusal (span_probe): a
                # one-point spline onto a multi-node lattice is undefined.
                e = {"verdict": "one-node", "n_lo": a_t["n"], "n_hi": 0,
                     "ov_lo": None, "ov_hi": None, "tol": None,
                     "src": [a_s["lo"], a_s["hi"], a_s["n"]],
                     "tgt": [a_t["lo"], a_t["hi"], a_t["n"]], "unit": unit,
                     "what": what}
            else:
                n_lo, n_hi, ov_lo, ov_hi, t_lo, t_hi = _axis_coverage(a_s, a_t)
                e = {"verdict": "ok" if not (n_lo or n_hi) else "short",
                     "n_lo": n_lo, "n_hi": n_hi, "ov_lo": ov_lo,
                     "ov_hi": ov_hi, "tol": max(t_lo, t_hi),
                     "src": [a_s["lo"], a_s["hi"], a_s["n"]],
                     "tgt": [a_t["lo"], a_t["hi"], a_t["n"]], "unit": unit,
                     "what": what}
            row["axes"][ax] = e
            if e["verdict"] != "ok":
                report["violations"].append((s["name"], ax))
        report["layers"].append(row)

    if report["violations"]:
        txt = _lattice_refusal_text(report)
        if policy == "refuse":
            raise PlanError(txt)
        for line in txt.split("\n"):
            print(("WARNING: " + line) if line.strip() else line)
    return plan


def _lattice_refusal_text(report):
    """Located refusal (or, under policy 'report', warning text) for a plan
    whose later sources do not cover the merge lattice."""
    tgt = report["target"]
    out = [f"LATTICE GATE REJECTED (measured source lattices in "
           f"{report['data_dir']}; source 1 = {tgt} is the merge lattice):"]
    for row in report["layers"]:
        for ax, unit, what in _LATTICE_AXES:
            e = row["axes"][ax]
            if e["verdict"] == "ok":
                continue
            s_lo, s_hi, s_n = e["src"]
            t_lo, t_hi, t_n = e["tgt"]
            out.append(f"  - layer {row['name']}, {ax} axis ({what}): source "
                       f"span [{s_lo:g}, {s_hi:g}] {unit} on {s_n} node(s) "
                       f"against the {tgt} lattice [{t_lo:g}, {t_hi:g}] "
                       f"{unit} on {t_n} node(s)")
            if e["verdict"] == "one-node":
                out.append("      the source carries a SINGLE node on this "
                           "axis but the lattice has many: a one-point "
                           "spline is undefined (merge_wind refuses it at "
                           "interp time).  Collapse every source to the same "
                           "reference column, or supply this source on the "
                           "merge lattice")
                continue
            if e["n_lo"]:
                out.append(f"      {e['n_lo']} lattice node(s) BELOW the "
                           f"source, by up to {e['ov_lo']:g} {unit}")
            if e["n_hi"]:
                out.append(f"      {e['n_hi']} lattice node(s) ABOVE the "
                           f"source, by up to {e['ov_hi']:g} {unit}")
            out.append(f"      coverage tolerance {e['tol']:g} {unit} "
                       f"(1/1000 of the source's own end interval)")
    out.append(f"  merge_wind splines every later source ONTO {tgt}'s "
               "lattice, and splint extrapolates its end cubic past the "
               "source's data without bound, so the uncovered nodes would "
               "carry extrapolated values.")
    out.append("  Repair upstream: widen the under-covering source's "
               "requested domain/window at CONVERT (its adapter arguments), "
               f"or narrow the request so {tgt}'s lattice sits inside every "
               "source's coverage.  The merge lattice is NOT clamped to the "
               "intersection: it is the product's own grid, and moving it "
               "here would change the delivered product silently.")
    out.append("  (--lattice-policy report records the finding without "
               "refusing.  The gate is measured-only: it reads the converted "
               "grid.<layer> files, since the registry records no bbox or "
               "time coverage.)")
    return "\n".join(out)


def format_lattice_report(report):
    """Human-readable table of a check_lattice() report."""
    if not report:
        return ""
    if report["source"] != "measured":
        return "lattice report: " + "; ".join(report["notes"])
    L = [f"lattice report (measured axes, policy {report['policy']}, merge "
         f"lattice = {report['target']})"]
    for s in report.get("spans", []):
        sh = ("" if not s["x_shift_deg"]
              else f"  [x branch shifted {s['x_shift_deg']:+g} deg]")
        L.append(f"  {s['name']:>8s}  x [{s['x'][0]:g}, {s['x'][1]:g}] on "
                 f"{s['x'][2]}  y [{s['y'][0]:g}, {s['y'][1]:g}] on "
                 f"{s['y'][2]}  t [{s['t'][0]:g}, {s['t'][1]:g}] on "
                 f"{s['t'][2]}{sh}")
    for row in report["layers"]:
        for ax, unit, _what in _LATTICE_AXES:
            e = row["axes"][ax]
            if e["verdict"] == "ok":
                continue
            L.append(f"  ! {row['name']} {ax}: {e['verdict']} "
                     f"({e['n_lo']} node(s) below, {e['n_hi']} above)")
    if not report["violations"]:
        L.append("  every later source covers the merge lattice on x, y "
                 "and t")
    return "\n".join(L)


# ---------------------------------------------------------------- NL parsing
def parse_nl(text):
    """Best-effort NL -> IntentSpec. Needs a derivable bbox (named region in the
    gazetteer + NxN extent, an explicit center, or explicit lat/lon ranges)."""
    t = text.lower()

    # dates: YYYY-MM-DD (to|..|-|through) YYYY-MM-DD ; or a single date
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", t)
    if not dates:
        raise PlanError("no YYYY-MM-DD date(s) found in NL text")
    t_start, t_end = dates[0], dates[-1]

    # vertical: take the km value attached to 'x'/'×'/'top'/'altitude', else max km
    kms = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*km", t)]
    z_top = max(kms) if kms else 300.0

    # extent NxN (degrees)
    ext = re.search(r"(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)", t)
    dlat = dlon = None
    if ext:
        dlat, dlon = float(ext.group(1)), float(ext.group(2))

    # explicit lat/lon ranges
    latr = re.search(r"lat[a-z ]*?(-?\d+(?:\.\d+)?)\s*(?:\.\.|to|-)\s*(-?\d+(?:\.\d+)?)", t)
    lonr = re.search(r"lon[a-z ]*?(-?\d+(?:\.\d+)?)\s*(?:\.\.|to|-)\s*(-?\d+(?:\.\d+)?)", t)
    bbox = None
    if latr and lonr:
        la = sorted([float(latr.group(1)), float(latr.group(2))])
        lo = sorted([float(lonr.group(1)), float(lonr.group(2))])
        bbox = (la[0], la[1], lo[0], lo[1])
    else:
        # center from "centered at LAT, LON" or a gazetteer region + NxN extent
        cen = re.search(r"cent(?:er|re)d?\s*(?:at|on)?\s*(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)", t)
        center = None
        if cen:
            center = (float(cen.group(1)), float(cen.group(2)))
        else:
            for name, c in GAZETTEER.items():
                if name in t:
                    center = c
                    break
        if center and dlat and dlon:
            cl, co = center
            bbox = (cl - dlat / 2, cl + dlat / 2, co - dlon / 2, co + dlon / 2)
    if bbox is None:
        raise PlanError(
            "could not derive bbox from NL — give an explicit --bbox, or a "
            "known region + NxN extent, or 'centered at LAT, LON'")

    event = "unspecified"
    for kw, ev in [("mountain", "mountain-wave"), ("terrain", "mountain-wave"),
                   ("thunder", "convective"), ("convect", "convective"),
                   ("storm", "convective")]:
        if kw in t:
            event = ev
            break
    return IntentSpec(bbox=bbox, z_top_km=z_top, t_start=t_start, t_end=t_end,
                      event_type=event)


# ------------------------------------------------------------- availability
def _avail_years(s):
    """Loosely parse a registry availability string -> (year_lo, year_hi)."""
    s = (s or "").lower()
    if "present" in s:
        yrs = re.findall(r"\d{4}", s)
        return (int(yrs[0]) if yrs else 0, 9999)
    if "any" in s:
        return (0, 9999)
    yrs = [int(y) for y in re.findall(r"\d{4}", s)]
    if len(yrs) >= 2:
        return (min(yrs), max(yrs))
    if len(yrs) == 1:
        return (yrs[0], yrs[0])
    return (0, 9999)  # unknown -> don't block


# ----------------------------------------------------------------- planning
def _layers_for(spec, reg):
    """Return ordered layers [{name, sources, band:[lo,hi]}] for the composition."""
    d = reg["defaults"]
    z_top = spec.z_top_km
    comp = spec.composition

    def band(lo, hi):
        return [float(lo), float(min(hi, z_top))]

    if comp == "default":
        layers = [{"name": "era", "sources": ["era"], "band": band(0, d["era_top_km"])}]
        if z_top > d["era_top_km"]:
            layers.append({"name": "jawara", "sources": ["jawara"],
                           "band": band(d["era_top_km"], d["jawara_top_km"])})
        if z_top > d["jawara_top_km"]:
            layers.append({"name": "upper", "sources": list(d["upper_pair"]),
                           "band": band(d["jawara_top_km"], z_top)})
    elif comp == "era-upper":   # ERA5 + HWM/MSIS union (no JAWARA)
        layers = [{"name": "era", "sources": ["era"], "band": band(0, d["era_top_km"])}]
        if z_top > d["era_top_km"]:
            layers.append({"name": "upper", "sources": list(d["upper_pair"]),
                           "band": band(d["era_top_km"], z_top)})
    elif comp == "era-merra-upper":   # real 2024 reanalysis 0-76 km, empirical above
        mt = d.get("merra_top_km", 76)
        layers = [{"name": "era", "sources": ["era"], "band": band(0, d["era_top_km"])}]
        if z_top > d["era_top_km"]:
            layers.append({"name": "merra", "sources": ["merra"],
                           "band": band(d["era_top_km"], mt)})
        if z_top > mt:
            layers.append({"name": "upper", "sources": list(d["upper_pair"]),
                           "band": band(mt, z_top)})
    elif comp == "default-meteor":   # era + jawara + CONDOR meteor (MLT) + HWM/MSIS
        mb = d.get("meteor_bot_km", 80)
        mt = d.get("meteor_top_km", 100)
        meteor_pair = list(d.get("meteor_pair", ["condor", "msis"]))
        layers = [{"name": "era", "sources": ["era"], "band": band(0, d["era_top_km"])}]
        if z_top > d["era_top_km"]:
            layers.append({"name": "jawara", "sources": ["jawara"],
                           "band": band(d["era_top_km"], mb)})
        if z_top > mb:
            layers.append({"name": "condor", "sources": meteor_pair,
                           "band": band(mb, mt)})
        if z_top > mt:
            layers.append({"name": "upper", "sources": list(d["upper_pair"]),
                           "band": band(mt, z_top)})
    elif comp == "default-meteor-jt":   # era + jawara + CONDOR(U/V)+JAWARA(T) + HWM/MSIS
        # Like default-meteor but the MLT layer takes T from JAWARA (jawara_t)
        # instead of MSIS, and uses the user's bands: jawara 40-70, meteor
        # (CONDOR+JAWARA T) 70-110, HWM+MSIS 110-z_top.
        jb = d.get("jt_jawara_top_km", 70)
        mt = d.get("jt_meteor_top_km", 110)
        layers = [{"name": "era", "sources": ["era"], "band": band(0, d["era_top_km"])}]
        if z_top > d["era_top_km"]:
            layers.append({"name": "jawara", "sources": ["jawara"],
                           "band": band(d["era_top_km"], jb)})
        if z_top > jb:
            layers.append({"name": "condor", "sources": ["condor", "jawara_t"],
                           "band": band(jb, mt)})
        if z_top > mt:
            layers.append({"name": "upper", "sources": list(d["upper_pair"]),
                           "band": band(mt, z_top)})
    else:
        raise PlanError(f"unknown composition '{comp}'")
    return layers


def check_plan(layers, spec, reg, z_blend=None, dz_blend=None):
    """Run enforced (errors) and soft (warnings) checks. Raise PlanError on
    any structural violation; return the warnings list.

    `z_blend`/`dz_blend` are the seam centres and half-widths the plan will
    carry (one entry per interior interface).  When given, the source-range
    checks are applied to the RAMP edges rather than the layer band edges:
    the merge evaluates the lower source of seam i up to z_blend_i+dz_blend_i
    and the upper source down to z_blend_i-dz_blend_i, both measured from the
    SEAM CENTRE (issue #366), so a seam stated below a band top reduces the
    reach the check quotes instead of leaving it at the band edge.  Omitted,
    the band edges stand in for the unresolved seams.  The ramp overshoot is
    a warning, not an error -- the registry range is a nominal declaration
    and the authoritative gate is clamp_blends() on the converted files.

    Registry-only by construction: this runs before any file is converted, so
    it cannot measure anything.  The horizontal/time counterpart of the
    vertical span rule is check_lattice(), which reads the converted
    grid.<layer> files (the registry records no bbox or time coverage).
    """
    errors, warnings = [], []
    srcs = reg["sources"]
    y0 = int(spec.t_start[:4])
    y1 = int(spec.t_end[:4])

    # 1. ascending, contiguous bands
    for i in range(len(layers) - 1):
        hi, lo_next = layers[i]["band"][1], layers[i + 1]["band"][0]
        if layers[i + 1]["band"][0] < layers[i]["band"][0]:
            errors.append(f"layers not ascending: {layers[i]['name']} then {layers[i+1]['name']}")
        if abs(hi - lo_next) > 1e-6:
            errors.append(f"non-contiguous bands: {layers[i]['name']} top {hi} != "
                          f"{layers[i+1]['name']} base {lo_next}")
    # 2. each layer provides u,v,t (-> HWM<->MSIS pairing)
    for L in layers:
        have = set()
        for s in L["sources"]:
            if s not in srcs:
                errors.append(f"layer {L['name']}: unknown source '{s}'")
                continue
            have |= set(srcs[s]["fields"])
        missing = [f for f in REQUIRED_FIELDS if f not in have]
        if missing:
            errors.append(f"layer {L['name']} ({'+'.join(L['sources'])}) missing "
                          f"{missing} -- needs field-union partner (e.g. HWM+MSIS)")
    # 3. z_top within each source's ceiling -- tested at the RAMP edge, which
    #    is where the merge actually evaluates the source (merge_wind sets
    #    z_end(n-1) = z_blend(n-1) + dz_blend(n-1) and
    #    z_beg(n) = z_blend(n-1) - dz_blend(n-1)).  A band edge past the
    #    ceiling is an error as before; the extra reach the ramp adds is a
    #    warning, because the registry range is nominal and the measured gate
    #    is clamp_blends().
    #
    #    The ramp edge is built from the SEAM the plan carries, not from the
    #    band edge plus the half-width (issue #366): those two coincide only
    #    while the seam centre sits at the band edge, which is the default
    #    placement, and a seam the plan states (or a resolve moved) lower
    #    hands over below the band edge.  Reading the band edge there
    #    overstated the reach by the offset between the two -- the production
    #    120 +/- 20 km hand-over against a 125 km band top drew a ceiling
    #    warning for a 145 km reach where merge_wind evaluates JAWARA to
    #    140 km, exactly its declared ceiling.  The band-edge form is kept
    #    for a call that resolves no seam (z_blend None), where the band edge
    #    is the only statement of where the hand-over sits.
    def seam(j):
        """(centre, half-width) of interior seam j, or None when the plan
        resolves no seam there."""
        if (z_blend is None or dz_blend is None or j < 0
                or j >= len(z_blend) or j >= len(dz_blend)):
            return None
        return (float(z_blend[j]), float(dz_blend[j]))

    for i, L in enumerate(layers):
        s_up, s_dn = seam(i), seam(i - 1)       # the seams on the two sides
        if s_up is None:
            dz_up = (float(dz_blend[i]) if dz_blend and i < len(dz_blend)
                     else 0.0)
            top_eval = L["band"][1] + dz_up
            top_why = f"band top {L['band'][1]:g} + dz_blend {dz_up:g}"
        else:
            top_eval = s_up[0] + s_up[1]
            top_why = f"z_blend {s_up[0]:g} + dz_blend {s_up[1]:g}"
        if s_dn is None:
            dz_dn = (float(dz_blend[i - 1]) if dz_blend and i >= 1
                     and i - 1 < len(dz_blend) else 0.0)
            bot_eval = L["band"][0] - dz_dn
            bot_why = f"band base {L['band'][0]:g} - dz_blend {dz_dn:g}"
        else:
            bot_eval = s_dn[0] - s_dn[1]
            bot_why = f"z_blend {s_dn[0]:g} - dz_blend {s_dn[1]:g}"
        for s in L["sources"]:
            if s not in srcs:
                continue
            floor_km_s, ceil_km = srcs[s]["altitude_km"]
            if L["band"][1] > ceil_km + 1e-6:
                errors.append(f"layer {L['name']}: band top {L['band'][1]} km exceeds "
                              f"{s} ceiling {ceil_km} km")
            elif top_eval > ceil_km + 1e-6:
                warnings.append(
                    f"layer {L['name']}: the blend ramp evaluates {s} up to "
                    f"{top_eval:g} km ({top_why}), past its declared ceiling "
                    f"{ceil_km} km")
            if bot_eval < floor_km_s - 1e-6:
                warnings.append(
                    f"layer {L['name']}: the blend ramp evaluates {s} down to "
                    f"{bot_eval:g} km ({bot_why}), below its declared floor "
                    f"{floor_km_s} km")
    # 4. blend count == n_sources - 1 (structural identity for merge_wind.inp)
    n_blend = max(len(layers) - 1, 0)
    if n_blend != len(layers) - 1:
        errors.append("internal: blend count mismatch")
    # 5. merge_wind compile-time cap: at most 4 merge sources (#define N_MAX 4)
    if len(layers) > 4:
        errors.append(f"{len(layers)} merge layers exceed merge_wind N_MAX=4 "
                      f"(would need a merge_wind.f recompile + new datN/interp blocks)")
    # 6. single-column sources (CONDOR meteor) need the 2-D form AND a reference
    #    station: merge interpolates every source onto source #1's horizontal grid
    #    (a 1-point spline breaks), and the column must sit at the station, not the
    #    bbox center. The meteor composition is 2-D-only by name even when z_top
    #    dropped the condor layer.
    comp = getattr(spec, "composition", "")
    form = getattr(spec, "form", "4d")
    has_condor = any("condor" in set(L["sources"]) for L in layers)
    if comp in ("default-meteor", "default-meteor-jt") and form != "2d":
        errors.append(f"composition {comp} requires --form 2d "
                      "(CONDOR is a single-column source)")
    if has_condor:
        if form != "2d":
            errors.append("a CONDOR (single-column) layer requires --form 2d")
        if not getattr(spec, "station", None):
            errors.append("a CONDOR layer requires --station (ALO|LCO|SCO) as the "
                          "reference column -- the bbox center is not the meteor column")

    if errors:
        raise PlanError("PLAN REJECTED:\n  - " + "\n  - ".join(errors))

    # soft: date availability + wiring
    for L in layers:
        for s in L["sources"]:
            a0, a1 = _avail_years(srcs[s].get("availability"))
            if y0 < a0 or y1 > a1:
                warnings.append(f"{s}: requested {spec.t_start}..{spec.t_end} outside "
                                f"coverage {srcs[s].get('availability')}")
            if srcs[s].get("adapter_script") in (None, "null") and \
               srcs[s].get("adapter") in ("api-download", "open-download", "run-model"):
                warnings.append(f"{s}: adapter '{srcs[s]['adapter']}' has no script yet "
                                f"(data must be staged manually)")
            if srcs[s].get("adapter") == "manual" and s != "jawara_t":
                # jawara_t is derived automatically by build_background.py from the
                # jawara download (regridded onto CONDOR's grid), not staged by hand.
                warnings.append(f"{s}: manual source — stage files (e.g. on NCAR HPC)")
    if comp in ("default-meteor", "default-meteor-jt") and not has_condor:
        warnings.append(f"{comp}: z_top below the meteor band base -> no CONDOR layer "
                        "built (era/jawara only)")
    return warnings


def _override(base, given, what):
    """Apply an explicit per-seam override list to the derived defaults."""
    if not given:
        return base
    if len(given) != len(base):
        raise PlanError(f"{what}: {len(given)} value(s) given for "
                        f"{len(base)} blend seam(s)")
    return [float(v) for v in given]


def build_plan(spec, reg, z_blend=None, dz_blend=None):
    """Resolve an IntentSpec into a merge plan.

    `z_blend` / `dz_blend` override the derived seam centres and half-widths
    (one value per interior interface, ascending).  Omitted, the centres are
    the layer band tops and the half-widths the registry `blend_dz_km` FLOOR,
    which is the historical behavior.  The values are checked against the
    declared source ranges here and against the converted files by
    clamp_blends().
    """
    layers = _layers_for(spec, reg)

    # blend boundaries = interior layer interfaces
    z_blend = _override([layers[i]["band"][1] for i in range(len(layers) - 1)],
                        z_blend, "--z-blend")
    dz_blend = _override([reg["defaults"]["blend_dz_km"]] * len(z_blend),
                         dz_blend, "--dz-blend")
    warnings = check_plan(layers, spec, reg, z_blend=z_blend,
                          dz_blend=dz_blend)

    merge_sources = [L["name"] for L in layers]
    convert_jobs = []
    for L in layers:
        convert_jobs.append({
            "name": L["name"],
            "sources": L["sources"],
            "combine": len(L["sources"]) > 1,
            "band_km": L["band"],
            "run_model": [s for s in L["sources"]
                          if reg["sources"][s]["adapter"] == "run-model"],
        })

    # 2-D / meteor reference column: the station coords if given, else bbox center.
    ref = station_coords(reg, spec.station)
    if ref is None:
        ref = ((spec.bbox[0] + spec.bbox[1]) / 2, (spec.bbox[2] + spec.bbox[3]) / 2)
    ref_lat, ref_lon = ref

    return {
        "intent": dataclasses.asdict(spec),
        "layers": layers,
        "merge_sources": merge_sources,
        "convert_jobs": convert_jobs,
        "z_blend_km": z_blend,
        "dz_blend_km": dz_blend,
        "zo0_km": 0.0,
        "zo1_km": spec.z_top_km,
        "form": spec.form,
        "station": spec.station,
        "ref_lat": ref_lat,
        "ref_lon": ref_lon,
        "warnings": warnings,
    }


# --------------------------------------------------------------- emitters
#: the composition column merge_wind reads when merge_wind.inp names none
MERGE_COLUMN = "column.neutral"


def merge_inp_text(plan, dz_km=1.0, ref_lat=None, ref_lon=None,
                   ref_p=55000, ref_k=15, casename="case", column=MERGE_COLUMN):
    """merge_wind.inp of a plan.  merge_wind reads the composition table, the
    gravity law and the provenance of the product from a column-form
    background.neutral, `column` (key `column`, written only when the name is
    not merge_wind's default column.neutral), and integrates the hydrostatic
    pressure block against them from its anchor, `ref_p` Pa at the height of
    source-1 level `ref_k`."""
    bb = plan["intent"]["bbox"]
    rl = ref_lat if ref_lat is not None else plan.get("ref_lat", (bb[0] + bb[1]) / 2)
    ro = ref_lon if ref_lon is not None else plan.get("ref_lon", (bb[2] + bb[3]) / 2)
    lines = [f"zo0 {plan['zo0_km']:g}k", f"zo1 {plan['zo1_km']:g}k", f"dz0 {dz_km:g}k",
             f"ref_lon {ro:g}", f"ref_lat {rl:g}", "ref_itime 0",
             "n_smooth_x 0", "n_smooth_y 0", "n_smooth_z 1"]
    for i, (zb, dzb) in enumerate(zip(plan["z_blend_km"], plan["dz_blend_km"]), 1):
        lines.append(f"z_blend{i} {zb:g}k")
        lines.append(f"dz_blend{i} {dzb:g}k")
    lines += ["i_hydrostatic 1", f"ref_p {ref_p:g}", f"ref_k {ref_k}"]
    if column != MERGE_COLUMN:
        lines.append(f"column {column}")
    lines.append("dat_names " + " ".join(plan["merge_sources"]))
    lines.append(f"casename {casename}")
    return "\n".join(lines) + "\n"


def add_blend_args(ap):
    """The shared measured-gate surface of planner.py and build_background.py:
    the vertical blend keys and their policy, plus the horizontal/time
    lattice policy (issue #220)."""
    ap.add_argument("--z-blend", nargs="*", type=float, dest="z_blend",
                    metavar="KM",
                    help="explicit seam centre per blend seam, ascending "
                         "(default: the layer band tops)")
    ap.add_argument("--dz-blend", nargs="*", type=float, dest="dz_blend",
                    metavar="KM",
                    help="explicit seam half-width per blend seam (default: "
                         "the registry blend_dz_km floor)")
    ap.add_argument("--blend-policy", default="clamp",
                    choices=["clamp", "auto", "report"], dest="blend_policy",
                    help="clamp: refuse a ramp that reaches past a source's "
                         "measured data span; auto: re-place the seams inside "
                         "their admissible windows; report: record only")
    ap.add_argument("--blend-shear-target", type=float, default=None,
                    dest="blend_shear_target", metavar="M_S_KM",
                    help="target transition-attributable shear used to size "
                         "an auto half-width (default: registry "
                         "blend_shear_target)")
    ap.add_argument("--blend-margin", type=float, default=None,
                    dest="blend_margin", metavar="KM",
                    help="clearance kept inside a source's measured data "
                         "span at BOTH ends of a ramp window (default: "
                         "registry blend_margin_km)")
    ap.add_argument("--accept-seam-shortfall", action="store_true",
                    dest="accept_seam_shortfall",
                    help="build even when an auto-resolved half-width is "
                         "below what the shear target asks for; without it "
                         "that shortfall is a refusal (issue #363), and the "
                         "remedy is normally an explicit --z-blend / "
                         "--dz-blend, which also lowers the generation base "
                         "of a run-model layer above the seam")
    ap.add_argument("--payload-top", nargs="*", default=None,
                    dest="payload_top", metavar="SEAM:KM",
                    help="science payload floor for a seam's ramp base, as "
                         "<seam>:<km> with the seam numbered like the "
                         "merge_wind.inp z_blend<n> keys")
    ap.add_argument("--lattice-policy", default="refuse",
                    choices=["refuse", "report"], dest="lattice_policy",
                    help="refuse: reject a plan whose later sources do not "
                         "cover source 1's measured x/y/t lattice; report: "
                         "record the finding as warnings only")


def parse_payload_top(items):
    """['2:105'] -> {2: 105.0}; the seam number matches z_blend<n>."""
    out = {}
    for it in items or []:
        if ":" not in it:
            raise PlanError(f"--payload-top '{it}': expected <seam>:<km>")
        a, b = it.split(":", 1)
        try:
            out[int(a)] = float(b)
        except ValueError:
            raise PlanError(f"--payload-top '{it}': expected <seam>:<km>")
    return out


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="WARM-X assimilation planner")
    ap.add_argument("--nl", help="natural-language event description")
    ap.add_argument("--bbox", nargs=4, type=float,
                    metavar=("LAT_MIN", "LAT_MAX", "LON_MIN", "LON_MAX"))
    ap.add_argument("--z-top", type=float, dest="z_top")
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--event", default="unspecified")
    ap.add_argument("--composition", default="default",
                    choices=["default", "era-upper", "era-merra-upper",
                             "default-meteor", "default-meteor-jt"])
    ap.add_argument("--form", default="4d", choices=["4d", "2d"],
                    help="4d full field, or 2d single column [Z,t]")
    ap.add_argument("--station", default=None,
                    help="meteor/2d reference station (ALO|LCO|SCO); default bbox center")
    ap.add_argument("--dz", type=float, default=1.0, help="output dz (km)")
    add_blend_args(ap)
    ap.add_argument("--data-dir", default=None,
                    help="directory of CONVERTED sources (info./grid./"
                         "background.<layer>) to gate the blend keys against; "
                         "omitted, the check falls back to the registry ranges")
    ap.add_argument("--registry",
                    default=os.path.join(here, "..", "source_registry.yaml"))
    ap.add_argument("--emit", help="write merge_wind.inp + plan.json here")
    ap.add_argument("--json", action="store_true", help="print plan as JSON")
    a = ap.parse_args(argv)

    reg = load_registry(a.registry)
    if a.nl:
        spec = parse_nl(a.nl)
        if a.composition != "default":
            spec.composition = a.composition
        if a.z_top:
            spec.z_top_km = a.z_top
    else:
        if not (a.bbox and a.z_top and a.start and a.end):
            ap.error("give --nl OR (--bbox --z-top --start --end)")
        spec = IntentSpec(bbox=tuple(a.bbox), z_top_km=a.z_top, t_start=a.start,
                          t_end=a.end, event_type=a.event, composition=a.composition)
    spec.form = a.form
    spec.station = a.station

    try:
        plan = build_plan(spec, reg, z_blend=a.z_blend, dz_blend=a.dz_blend)
        # Coverage first, then the seams.  The horizontal/time gate rides the
        # same --data-dir (with converted files present it measures, without
        # them it records that it could not run: the registry has no bbox or
        # time coverage to fall back on), and it runs BEFORE clamp_blends
        # because a layer that does not cover the merge lattice makes the
        # seam arithmetic meaningless -- the blend report's data tops would
        # be quoted for a source the merge is extrapolating horizontally.
        check_lattice(plan, a.data_dir, policy=a.lattice_policy)
        clamp_blends(plan, data_dir=a.data_dir, reg=reg,
                     policy=a.blend_policy,
                     shear_target=a.blend_shear_target,
                     payload_top_km=parse_payload_top(a.payload_top),
                     margin_km=a.blend_margin,
                     accept_shortfall=a.accept_seam_shortfall)
    except PlanError as e:
        print(str(e), file=sys.stderr)
        return 2

    if a.json:
        print(json.dumps(plan, indent=2))
    else:
        print("=== WARM-X assimilation plan ===")
        print(f"event   : {spec.event_type}")
        print(f"bbox    : lat[{spec.bbox[0]}, {spec.bbox[1]}] lon[{spec.bbox[2]}, {spec.bbox[3]}]")
        print(f"window  : {spec.t_start} .. {spec.t_end}   z_top {spec.z_top_km:g} km")
        print(f"comp    : {spec.composition}")
        print("layers (ascending):")
        for L in plan["layers"]:
            print(f"  {L['band'][0]:6.0f}-{L['band'][1]:<6.0f} km  {L['name']:8s}  "
                  f"<- {'+'.join(L['sources'])}")
        print(f"merge dat_names : {' '.join(plan['merge_sources'])}")
        print(f"z_blend (km)    : {plan['z_blend_km']}  dz_blend {plan['dz_blend_km']}")
        print(f"output grid     : 0..{plan['zo1_km']:g} km")
        print(format_lattice_report(plan.get("lattice_report")))
        print(format_blend_report(plan.get("blend_report")))
        if plan["warnings"]:
            print("FLAGS:")
            for w in plan["warnings"]:
                print(f"  ! {w}")
        else:
            print("FLAGS: none")

    if a.emit:
        os.makedirs(a.emit, exist_ok=True)
        cn = f"{spec.t_start} 00Z"
        with open(os.path.join(a.emit, "merge_wind.inp"), "w") as f:
            f.write(merge_inp_text(plan, dz_km=a.dz, casename=cn))
        with open(os.path.join(a.emit, "plan.json"), "w") as f:
            json.dump(plan, f, indent=2)
        print(f"\nemitted: {a.emit}/{{merge_wind.inp, plan.json}}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
