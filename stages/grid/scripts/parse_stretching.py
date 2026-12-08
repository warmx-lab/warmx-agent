#!/usr/bin/env python3
"""Enforce the 2% stretching-rate rule on a built mesh and on grid_generation's screen output.

The rule is read on the BUILT mesh: the ratio of every pair of adjacent cells on each
axis, so a jump where two zones meet (an expanding zone that ends below the spacing of the
next zone, grid_cartesian.f outline_s()) is tested as any other ratio.  The ratios come
from the point listings x_points.out, y_points.out and z_points.out in the mesh directory
(their fourth column, str_fact: (c(i+1) - c(i)) / (c(i) - c(i-1)) at node i, a contracting
ratio written as -1/ratio; grid_cartesian.f gcrt_points()), and, for an axis without a
listing, from the node lines of grid.dat (read through the postprocess reader grid_io.py,
which needs numpy).  The largest is reported with its axis, row (the node index i,
1-based) and coordinate.

The screen output is parsed as a cross-check.  grid_generation reports its computed
stretching in one of two formats:

  * single refined zone / uniform -> a per-direction block:
        z-direction:
           n_stretch1 =   12      n_uniform =   13      n_stretch2 =   29
           sf1 = 1.01443      sf2 = 1.02035
           Delta_end1 =  1.8011E-02      Delta_end2 =  2.7047E-02
  * general zones / max-stretch-rate method -> per-zone lines:
           zone  4   n_points =    65   sf = 1.01602
           In zone  4 n_points and sf changed to    66   1.01540

`sf` is the stretch rate within a zone; it does not see the ratio where two zones meet.
WARM-X is sensitive to mesh smoothness, so the LARGEST deviation from 1 stays within 2%
(ratio in [1/1.02, 1.02]).  A contracting ratio is as large a jump as its inverse, so every
value is normalized to max(r, 1/r) (a negative listed value to -r) before the ceiling test.

Exit status: 0 if every ratio and every printed factor is within the ceiling, 1 if any
exceeds it or a printed factor overflowed its field, 2 on a parse/usage error (no printed
factor and no built mesh found, a listing or grid.dat that cannot be read, a listing whose
node count is not the printed count plus one).  Where neither a point listing nor grid.dat
is found the verdict rests on the printed factors alone, and the report says that the
ratios where zones meet were not read.

Usage:
    ./grid_generation | python3 parse_stretching.py      # stdout via a pipe; mesh in .
    ./grid_generation > mesh.log; python3 parse_stretching.py mesh.log   # mesh beside the log
    python3 parse_stretching.py mesh.log --mesh-dir RUN --max-sf 1.02
    python3 parse_stretching.py --mesh-only --mesh-dir RUN   # a staged mesh without a log

This script does NOT run grid_generation and does NOT invent values; it reads its output.
"""

import argparse
import os
import re
import sys

DIR_RE = re.compile(r"^\s*([xyz])-direction:", re.I)
SF_RE = re.compile(r"sf1\s*=\s*([0-9.eE+*-]+)\s+sf2\s*=\s*([0-9.eE+*-]+)")
ZONE_RE = re.compile(r"zone\s+\d+\s+n_points\s*=\s*\d+\s+sf\s*=\s*([0-9.eE+*-]+)")
CHANGED_RE = re.compile(r"changed to\s+\d+\s+([0-9.eE+*-]+)")
COUNT_RE = re.compile(r"Nx\s*=\s*(\d+)\s+Ny\s*=\s*(\d+)\s+Nz\s*=\s*(\d+)")

AXES = ("x", "y", "z")
# the slack of the ceiling test: a value printed with five decimals at the ceiling passes
SLACK = 1e-9


def _f(tok):
    """Parse a stretch value; return None on a Fortran '********' field overflow."""
    if "*" in tok:
        return None
    try:
        return float(tok)
    except ValueError:
        return None


def norm(sf):
    """Symmetric factor >= 1 (compression sf<1 is as bad as expansion 1/sf)."""
    if sf is None or sf <= 0:
        return None
    return max(sf, 1.0 / sf)


def listed_factor(v):
    """The factor >= 1 of a str_fact value: a contracting row is listed as -1/ratio."""
    if v is None or v == 0.0:
        return None
    return -v if v < 0.0 else max(v, 1.0 / v)


def parse(text):
    """Return (dirs, zone_factors, counts, overflow).
    dirs: per-direction {dir, sf1, sf2}; zone_factors: list of per-zone sf; overflow: bool."""
    dirs, zone_factors = [], []
    counts = None
    overflow = False
    cur = None
    for line in text.splitlines():
        m = DIR_RE.match(line)
        if m:
            if cur:
                dirs.append(cur)
            cur = {"dir": m.group(1).lower()}
            continue
        if cur is not None:
            m = SF_RE.search(line)
            if m:
                cur["sf1"], cur["sf2"] = _f(m.group(1)), _f(m.group(2))
                if cur["sf1"] is None or cur["sf2"] is None:
                    overflow = True
                continue
        m = ZONE_RE.search(line)
        if m:
            v = _f(m.group(1))
            if v is None:
                overflow = True
            else:
                zone_factors.append(v)
            continue
        m = CHANGED_RE.search(line)
        if m:
            v = _f(m.group(1))
            if v is None:
                overflow = True
            else:
                zone_factors.append(v)
            continue
        m = COUNT_RE.search(line)
        if m:
            counts = tuple(map(int, m.groups()))
    if cur:
        dirs.append(cur)
    return dirs, zone_factors, counts, overflow


# --------------------------------------------------------------------------- #
# The adjacent-cell ratios of the built mesh                                  #
# --------------------------------------------------------------------------- #

class MeshReadError(ValueError):
    """A point listing or grid.dat that cannot be read; the message names it."""


def read_points(path):
    """(node count, rows) of a point listing <a>_points.out, rows as (node i,
    coordinate, listed ratio); an overflowed ratio field reads None.

    A listing of n cells has n + 1 rows; its first and last rows repeat the ratios of
    rows 2 and n (gcrt_points() clamps the end nodes), so the interior rows 2..n are
    returned, or the single row 1 of a one-cell axis."""
    rows = []
    with open(path) as fh:
        for ln, line in enumerate(fh, 1):
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            f = s.split()
            try:
                if len(f) < 4:
                    raise ValueError
                i, c = int(f[0]), float(f[1])
            except ValueError:
                raise MeshReadError("%s line %d: %r is not 'i  coordinate  spacing  "
                                    "str_fact'" % (path, ln, s))
            rows.append((i, c, _f(f[3])))
    if not rows:
        raise MeshReadError("%s lists no node" % path)
    return len(rows), (rows[1:-1] if len(rows) > 2 else rows[:1])


def ladder_rows(c):
    """The rows (node i, coordinate, ratio) of a node line c (c[0] is node 1): the ratio
    (c(i+1) - c(i)) / (c(i) - c(i-1)) at the interior nodes i = 2..n, as gcrt_points()
    forms it; a one-cell line has the one row (1, c(1), 1.0)."""
    n = len(c) - 1
    if n < 2:
        return [(1, float(c[0]), 1.0)]
    return [(i, float(c[i - 1]), float((c[i] - c[i - 1]) / (c[i - 1] - c[i - 2])))
            for i in range(2, n + 1)]


def read_grid_lines(path, counts=None):
    """The node lines (x, y, z) of grid.dat through grid_io.read_mesh(), at the counts
    its header states (compared with `counts`, the printed Nx, Ny, Nz, when given)."""
    pp = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                       "..", "..", "postprocess", "scripts"))
    if pp not in sys.path:
        sys.path.insert(0, pp)
    try:
        import grid_io
        mesh = grid_io.read_mesh(path, dims=counts)
    except ImportError as ex:
        raise MeshReadError("%s: grid.dat is read through grid_io.py, which needs "
                            "numpy (%s)" % (path, ex))
    except ValueError as ex:
        raise MeshReadError(str(ex))
    return {"x": mesh.x, "y": mesh.y, "z": mesh.z}


def mesh_ratios(mesh_dir, counts=None):
    """Per axis: (source, rows) of the built mesh in mesh_dir, rows as (i, coord, value)
    where value is a listed str_fact (signed) for a point listing and the plain ratio
    for a grid.dat line.  An axis with neither source is absent.  A listing whose node
    count is not the printed count plus one is refused (it is not of this build).
    Raises MeshReadError."""
    out = {}
    lines = None
    for k, a in enumerate(AXES):
        p = os.path.join(mesh_dir, "%s_points.out" % a)
        if os.path.isfile(p):
            nodes, rows = read_points(p)
            if counts is not None and nodes != counts[k] + 1:
                raise MeshReadError(
                    "%s lists %d nodes, the screen output N%s = %d: the listing is not of "
                    "this build" % (p, nodes, a, counts[k]))
            out[a] = (os.path.basename(p), rows)
            continue
        g = os.path.join(mesh_dir, "grid.dat")
        if not os.path.isfile(g):
            continue
        if lines is None:
            lines = read_grid_lines(g, counts)
        out[a] = ("grid.dat", ladder_rows(lines[a]))
    return out


def worst_row(rows, listed):
    """(factor, i, coordinate, overflowed) of the largest factor of the rows; the first
    row of the largest factor where several tie."""
    best, overflow = None, False
    for i, c, v in rows:
        fac = listed_factor(v) if listed else norm(v)
        if fac is None:
            overflow = True
            continue
        if best is None or fac > best[0]:
            best = (fac, i, c)
    if best is None:
        return None, None, None, overflow
    return best + (overflow,)


def main(argv=None):
    p = argparse.ArgumentParser(
        description="Enforce the 2% stretching rule on a built mesh and on grid_generation's "
                    "screen output.",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("logfile", nargs="?",
                   help="file with grid_generation output (default: read stdin)")
    p.add_argument("--max-sf", type=float, default=1.02,
                   help="stretching-rate ceiling (default 1.02 = 2%% rule)")
    p.add_argument("--mesh-dir", default=None,
                   help="directory of the built mesh (x/y/z_points.out, grid.dat); default "
                        "the directory of the log, or . when the log is read from stdin")
    p.add_argument("--mesh-only", action="store_true",
                   help="read the built mesh alone (no screen output)")
    args = p.parse_args(argv)

    if args.mesh_only:
        text = ""
    else:
        text = open(args.logfile).read() if args.logfile else sys.stdin.read()
    mesh_dir = args.mesh_dir
    if mesh_dir is None:
        mesh_dir = (os.path.dirname(os.path.abspath(args.logfile))
                    if args.logfile and not args.mesh_only else ".")
    dirs, zone_factors, counts, overflow = parse(text)

    try:
        built = mesh_ratios(mesh_dir, counts)
    except (OSError, MeshReadError) as ex:
        print("ERROR: the built mesh could not be read: %s" % ex, file=sys.stderr)
        return 2

    has_sf = any("sf1" in d for d in dirs) or bool(zone_factors)
    if not has_sf and not overflow and not built:
        if args.mesh_only:
            print("ERROR: no x/y/z_points.out or grid.dat in %s." % mesh_dir, file=sys.stderr)
        else:
            print("ERROR: no sf1/sf2 blocks or 'zone .. sf=' lines found in input, and no "
                  "x/y/z_points.out or grid.dat in %s." % mesh_dir, file=sys.stderr)
        return 2

    worst = 1.0
    failed = []

    if any("sf1" in d for d in dirs):
        print("direction   sf1        sf2        larger     verdict (ceiling %.3f)" % args.max_sf)
        print("-" * 64)
        for d in dirs:
            if "sf1" not in d:
                continue
            vals = [norm(d["sf1"]), norm(d["sf2"])]
            vals = [v for v in vals if v is not None]
            larger = max(vals) if vals else float("nan")
            if vals:
                worst = max(worst, larger)
                if larger > args.max_sf + SLACK:
                    failed.append(d["dir"])
            print("%-9s   %-9.5f  %-9.5f  %-9.5f  %s"
                  % (d["dir"], d["sf1"] if d["sf1"] is not None else float("nan"),
                     d["sf2"] if d["sf2"] is not None else float("nan"), larger,
                     "PASS" if vals and larger <= args.max_sf + SLACK else "FAIL <-- raise N"))
        print("-" * 64)

    if zone_factors:
        zmax = max(norm(v) for v in zone_factors)
        worst = max(worst, zmax)
        n_over = sum(1 for v in zone_factors if norm(v) > args.max_sf + SLACK)
        print("zone-method (two-refined-zone / max-stretch): %d zone sf value(s), "
              "max factor %.5f%s  [direction labels not printed in this mode]"
              % (len(zone_factors), zmax, "" if zmax <= args.max_sf + SLACK
                 else "  <-- %d over ceiling" % n_over))
        if zmax > args.max_sf + SLACK:
            failed.append("zone")

    if has_sf:
        print("worst stretching factor across all directions/zones: %.5f" % worst)
    if counts:
        print("computed counts (copy into warmx.inp): Nx=%d  Ny=%d  Nz=%d" % counts)

    # the built mesh: every adjacent-cell ratio
    mesh_worst = None
    if built:
        print("\nbuilt mesh (%s): the ratio of adjacent cells, every row" % mesh_dir)
        print("axis  source          rows   largest   row    coordinate   verdict")
        print("-" * 70)
        for a in AXES:
            if a not in built:
                print("%-4s  (no %s_points.out and no grid.dat)" % (a, a))
                continue
            src, rows = built[a]
            fac, i, c, ovf = worst_row(rows, src != "grid.dat")
            if ovf:
                overflow = True
            if fac is None:
                print("%-4s  %-14s  %5d   (every ratio field overflowed)" % (a, src, len(rows)))
                continue
            bad = fac > args.max_sf + SLACK
            if bad:
                failed.append("%s row %d" % (a, i))
            if mesh_worst is None or fac > mesh_worst[0]:
                mesh_worst = (fac, a, i, c)
            print("%-4s  %-14s  %5d   %-8.5f  %5d   %11.4E   %s"
                  % (a, src, len(rows), fac, i, c, "FAIL" if bad else "PASS"))
        print("-" * 70)
        if mesh_worst is not None:
            print("largest adjacent-cell ratio of the built mesh: %.5f (%s row %d at %.6g m)"
                  % mesh_worst)
            if has_sf:
                print("cross-check: the printed factors reach %.5f, the built mesh %.5f"
                      % (worst, mesh_worst[0]))
    else:
        print("\nNOTE: no x/y/z_points.out and no grid.dat in %s: the ratios where zones meet "
              "were not read; the verdict rests on the printed factors alone." % mesh_dir)

    rc = 0
    if overflow:
        print("\nWARNING: a stretch field printed as '********' (Fortran field overflow) -- the "
              "most-stretched region could not be read; treat as FAIL and raise the point count.")
        rc = 1
    if failed:
        print("\nFAIL: %s exceed %.3f. Increase the point count (or lower sf*_max) and re-run "
              "grid_generation." % (failed, args.max_sf))
        if has_sf and all(" row " in f for f in failed):
            # every printed factor passes: the excess lies where two zones meet
            print("Every printed factor is within the ceiling, so the excess lies where two "
                  "zones meet; that ratio is set by the zones' boundaries and end spacings "
                  "(a stretched zone whose end cell differs from the next zone's), not by "
                  "the count alone: move a boundary or a spacing.")
        return 1
    if rc:
        return rc
    print("\nPASS: all stretch factors within the %.0f%% ceiling%s."
          % ((args.max_sf - 1.0) * 100, "" if built else " (printed factors only)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
