#!/usr/bin/env python3
"""Window bisection of a built grid.dat: the uniform-fine reference mesh of a
refined forest (issue #337's reference U, the zone engine on the mesh the
forest's refined window would be at deck resolution).

A patch forest refines its leaves by midpoint bisection of the base node
ladders (x and z; y is never refined) inside a height window [z_lo, top]
(the deck's ``z_amr_lo``), and its refined leaves carry the terrain at the
new x corners by odd-copy / even-midpoint refinement of the parent corners
(``amr_regen.f regen_zb_fine()``).  This tool writes the mesh a non-AMR run
needs to hold that resolution everywhere the forest may: x bisected over
the whole domain (every zone keeps its own halving of it), z bisected over
the cells whose lower node lies at or above z_lo, up to the top, y
unchanged, and on a terrain mesh (i_grid 2) the surface ``zb`` at every new
x node the midpoint of its two neighbours, applied once per level -- the
forest's representation, so the two arms integrate one terrain.

Below z_lo the ladder grades from the source's row spacing to the window's
refined spacing (the first bisected cell, dz(z_lo)/2**levels) within the
grid stage's stretching rule, every adjacent row ratio dz(k+1)/dz(k) inside
[1/s, s] with s = ``--max-sf`` (default 1.02): the source cells from an old
node z_a up to z_lo are replaced by m cells whose log-spacing holds the
cell below z_a up to a fractional row and then moves at the constant rate
ln(h/db)/nd per row, nd = |ln(h/db)|/ln(s), to the refined spacing h, the
fractional row chosen so that the m cells span [z_a, z_lo] exactly.  The
tool takes the shortest band (the highest z_a) that some m can span, with
the least such m; the ladder below z_a, the node z_lo and the refined
window above it are the source's and the bisection's word for word.  A
one-row step from dz to dz/2 at z_lo is a 2:1 row ratio, which the zone
engine's hydrostatic restoration on the terrain class does not balance at
load (``restore_hydrostat.f restore_hydrostat_r3k()``), so no form without
the band is written.  The graded rows resolve the column a little more
finely than the forest below z_lo (35 rows over 12 to 24.5 km on a 500-m
ladder at one level).

What it does:
  * reads the mesh as the solver does (``grid_io.read_mesh``: Nx/Ny/Nz
    from its header record, of either generation; a file without one is
    refused);
  * bisects ``--levels`` times (default 1), writes DST
    (``grid_io.write_mesh``, the machine's byte order) with the source's
    header record rewritten in place with the new Nx and Nz
    (``grid_io.rewrite_header``: every other byte of the record kept,
    georeference, R_earth, field widths);
  * reads DST back and checks it: the old x, y and z nodes at their mapped
    positions word for word (z below the band and from z_lo up), every new
    x node and every new z node of the window the midpoint of its
    neighbours word for word, the graded band's nodes those of its
    statement, every row ratio from the cell below the band to the second
    refined cell inside the stretching rule, the terrain's old nodes
    identical and its new nodes the midpoints of their neighbours, and the
    file size;
  * prints the new dims, the band (its source cells, its m rows, its end
    spacings and its largest row ratio), the first bisected cell, and with
    ``--k-interface K1,K2,...`` the deck's zone rows mapped to the new
    ladder (a zone row k is the top cell of its zone, so it maps to the
    count of new cells in old cells 1..k; a zone row strictly inside the
    band is refused), with a check that every zone's x count stays even at
    each interface.

Exit status: 0 on success (BISECT_RESULT: PASS), 2 on a usage error, an
unreadable or mis-sized mesh, an empty window, a header field the new
count overflows, no band meeting the stretching rule, or a failed
read-back (BISECT_RESULT: FAIL).  Needs numpy (``grid_io.read_mesh``).

Usage:
    python3 bisect_window.py SRC DST --igrid {1,2} --zlo Z [--levels L]
                             [--k-interface K1,K2,...] [--max-sf S]
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
POSTPROCESS = os.path.normpath(os.path.join(HERE, "..", "..", "postprocess",
                                            "scripts"))
if POSTPROCESS not in sys.path:
    sys.path.insert(0, POSTPROCESS)

import grid_io                                             # noqa: E402


def bisect_all(v):
    """One midpoint bisection of every interval of the node ladder v."""
    out = []
    for i in range(len(v) - 1):
        out.append(v[i])
        out.append(0.5 * (v[i] + v[i + 1]))
    out.append(v[-1])
    return out


def window_start(z, zlo):
    """The 0-based index of the first z interval whose lower node lies at
    or above zlo, or None when no interval does."""
    for k in range(len(z) - 1):
        if z[k] >= zlo:
            return k
    return None


def bisect_zb(zb, nxp1, nyp1):
    """One odd-copy / even-midpoint refinement of the terrain corners zb
    (Fortran order, x fastest: zb[j*nxp1 + i]) in x, every y row; the new
    x count of corners is 2*(nxp1-1)+1."""
    out = []
    for j in range(nyp1):
        out.extend(bisect_all(zb[j * nxp1:(j + 1) * nxp1]))
    return out


def map_rows(k0, levels, krows, band=None):
    """The zone rows krows (1-based top cell of each zone) on the bisected
    ladder: cells 1..ka kept, the source cells ka+1..k0 replaced by the m
    graded cells of band = (ka, m) (no band: ka = k0, m = 0), every cell
    above refined into 2**levels; raises ValueError for a zone row strictly
    inside the band."""
    ka, m = band if band is not None else (k0, 0)
    f = 2 ** levels
    out = []
    for k in krows:
        if k <= ka:
            out.append(k)
        elif k < k0:
            raise ValueError("zone row %d lies inside the graded band "
                             "(source cells %d..%d)" % (k, ka + 1, k0))
        else:
            out.append(ka + m + f * (k - k0))
    return out


def row_ratio_departures(z, smax, lo=0, hi=None):
    """The rows of the node ladder z whose spacing ratio dz(k+1)/dz(k)
    leaves [1/smax, smax], for cells lo..hi (0-based, hi inclusive, the
    ratio of cell k+1 over cell k for k in lo..hi-1): a list of (k, ratio),
    empty when the ladder meets the stretching rule there."""
    n = len(z) - 1
    hi = n - 1 if hi is None else min(hi, n - 1)
    lim = smax * (1.0 + 1.0e-12)
    bad = []
    for k in range(max(lo, 0), hi):
        d0 = z[k + 1] - z[k]
        d1 = z[k + 2] - z[k + 1]
        if d0 <= 0.0 or d1 <= 0.0:
            bad.append((k, float("nan")))
            continue
        r = d1 / d0
        if r > lim or 1.0 / r > lim:
            bad.append((k, r))
    return bad


def _band_cells(db, h, m, c, nd):
    """The m graded spacings of a band: ln(g_i/db) = ln(h/db) times
    min(max((i - c)/nd, 0), 1) for i = 1..m, the spacing db held up to row
    c and moved at the constant log-rate ln(h/db)/nd per row after it."""
    import math
    lr = math.log(h / db)
    return [db * math.exp(lr * min(max((i - c) / nd, 0.0), 1.0))
            for i in range(1, m + 1)]


def graded_band(z, k0, levels, smax=1.02):
    """The graded transition below the window: (ka, cells) with ka the
    0-based index of the old node z_a where the band starts and cells the m
    graded spacings bottom to top, which span [z[ka], z[k0]] and move from
    the cell below z_a, db = z[ka] - z[ka-1], to the first refined cell,
    h = (z[k0+1] - z[k0]) / 2**levels.  The log-spacing of row i is
    ln(h/db) min(max((i - c)/nd, 0), 1): it moves at the constant rate
    ln(h/db)/nd per row with nd = |ln(h/db)| / ln(smax) (a hair more, so
    that every row ratio, both joins included, lies inside [1/smax,
    smax]), from row c on; the band's height grows continuously with c, so
    c is the root that makes the m rows span [z_a, z_lo] exactly.  The
    band taken is the shortest (the highest old node z_a, ka from k0 - 1
    down) whose height some m >= nd - 1 can span, with the least such m.
    Where the source cell below z_lo and h already meet the rule no band is
    needed: (k0, []).  Raises ValueError where no band below the window
    meets the rule."""
    import math
    h = (z[k0 + 1] - z[k0]) / float(2 ** levels)
    lims = math.log(smax)
    if k0 == 0:
        return 0, []
    if k0 >= 1:
        d = z[k0] - z[k0 - 1]
        if d > 0.0 and abs(math.log(h / d)) <= lims:
            return k0, []
    for ka in range(k0 - 1, 0, -1):
        db = z[ka] - z[ka - 1]
        span = z[k0] - z[ka]
        if db <= 0.0 or span <= 0.0:
            continue
        nd = max(abs(math.log(h / db)) / lims * (1.0 + 1.0e-6), 1.0e-9)
        m = max(int(math.ceil(nd)) - 1, 1)
        mmax = int(math.ceil(nd)) + 4 * (k0 - ka) + 8
        while m <= mmax:
            cmax = m + 1 - nd
            if cmax >= 0.0:
                lo = sum(_band_cells(db, h, m, 0.0, nd))
                hi = sum(_band_cells(db, h, m, cmax, nd))
                if min(lo, hi) <= span <= max(lo, hi):
                    a, b = 0.0, cmax
                    up = hi >= lo
                    for _ in range(200):
                        c = 0.5 * (a + b)
                        if (sum(_band_cells(db, h, m, c, nd)) < span) == up:
                            a = c
                        else:
                            b = c
                    return ka, _band_cells(db, h, m, 0.5 * (a + b), nd)
            m += 1
    raise ValueError("no band below z_lo = %.6g m grades dz from the "
                     "source ladder to the refined %.6g m within the "
                     "stretching rule %.4g" % (z[k0], h, smax))


def bisect_mesh(src, dst, igrid, zlo, levels=1, smax=1.02):
    """Write dst as the window bisection of the mesh src with the graded
    band below the window.  Returns a dict (nx, ny, nz, k0 the 0-based
    index of the first bisected z interval on the source ladder, zk0 its
    lower node height, ka and m the band's first old node and its row
    count, the band's end spacings and largest row ratio, header
    generation)."""
    if levels < 1:
        raise ValueError("--levels must be at least 1")
    if not smax > 1.0:
        raise ValueError("--max-sf must exceed 1")
    mesh = grid_io.read_mesh(src, i_grid=igrid)
    nx, ny, nz = mesh.nx, mesh.ny, mesh.nz
    nyp1 = ny + 1
    x, y, z = mesh.x.tolist(), mesh.y.tolist(), mesh.z.tolist()
    zb = mesh.zb.ravel().tolist() if igrid == 2 else []
    k0 = window_start(z, zlo)
    if k0 is None:
        raise ValueError("no z cell has its lower node at or above z_lo = "
                         "%.6g m (top node %.6g m)" % (zlo, z[-1]))
    x2, zb2, nxc = x, zb, nx + 1
    for _ in range(levels):
        x2 = bisect_all(x2)
        if igrid == 2:
            zb2 = bisect_zb(zb2, nxc, nyp1)
        nxc = len(x2)
    ka, cells = graded_band(z, k0, levels, smax)
    z2 = zref(z, k0, levels, (ka, cells))
    nx2, nz2 = len(x2) - 1, len(z2) - 1
    hdr = grid_io.rewrite_header(mesh.header, nx2, nz2).encode("ascii")
    rows = ([zb2[j * (nx2 + 1):(j + 1) * (nx2 + 1)] for j in range(nyp1)]
            if igrid == 2 else None)
    grid_io.write_mesh(dst, x2, y, z2, rows, header=hdr, order="=")
    check_mesh(dst, igrid, (x, y, z, zb), (nx2, ny, nz2), k0, levels,
               mesh.header_len, (ka, cells), smax)
    m = len(cells)
    dz = [z2[k + 1] - z2[k] for k in range(max(ka - 1, 0), ka + m + 2)]
    rats = [dz[i + 1] / dz[i] for i in range(len(dz) - 1)]
    rmax = max(max(r, 1.0 / r) for r in rats)
    return {"nx": nx2, "ny": ny, "nz": nz2, "k0": k0, "zk0": z[k0],
            "ka": ka, "zka": z[ka], "m": m,
            "db": z2[ka] - z2[ka - 1] if ka else 0.0,
            "h": z2[ka + m + 1] - z2[ka + m], "rmax": rmax,
            "gen": mesh.generation, "nx_old": nx, "nz_old": nz}


def check_mesh(dst, igrid, old, dims2, k0, levels, hlen, band, smax=1.02):
    """Read dst back as the solver does (``grid_io.read_mesh``: its header,
    of the source's length, stating dims2, and the size) and check the
    bisection word for word and the graded band's rows against the
    stretching rule; raises ValueError on a departure."""
    x, y, z, zb = old
    nx2, ny, nz2 = dims2
    nxp1 = nx2 + 1
    mesh = grid_io.read_mesh(dst, dims=dims2, i_grid=igrid)
    if mesh.header_len != hlen:
        raise ValueError("the bisected mesh's header is %d bytes, not the "
                         "source's %d" % (mesh.header_len, hlen))
    x2, y2, z2 = mesh.x.tolist(), mesh.y.tolist(), mesh.z.tolist()
    f = 2 ** levels
    bad = []
    if x2[0::f] != x:
        bad.append("old x nodes")
    if y2 != y:
        bad.append("y nodes")
    ka, cells = band
    m = len(cells)
    if z2[:ka + 1] != z[:ka + 1] or z2[ka + m::f] != z[k0:]:
        bad.append("old z nodes")
    if igrid == 2:
        zb2 = mesh.zb.ravel().tolist()
        nxo = len(x)
        for j in range(ny + 1):
            if zb2[j * nxp1:(j + 1) * nxp1][0::f] != \
                    zb[j * nxo:(j + 1) * nxo]:
                bad.append("old terrain nodes (row %d)" % j)
                break
        # every new terrain node the iterated midpoint of the old nodes
        ref = zb
        nxc = nxo
        for _ in range(levels):
            ref = bisect_zb(ref, nxc, ny + 1)
            nxc = 2 * (nxc - 1) + 1
        if zb2 != ref:
            bad.append("new terrain nodes")
    # every new node the iterated midpoint of the old ladder
    rx = x
    for _ in range(levels):
        rx = bisect_all(rx)
    if x2 != rx:
        bad.append("new x nodes")
    if z2 != zref(z, k0, levels, band):
        bad.append("new z nodes")
    dep = row_ratio_departures(z2, smax, ka - 1, ka + m + 1)
    if dep:
        bad.append("the stretching rule %.4g at rows %s"
                   % (smax, ", ".join("%d (%.5f)" % (k + 1, r)
                                       for k, r in dep[:4])))
    if bad:
        raise ValueError("the bisected mesh %s departs in: %s"
                         % (dst, ", ".join(bad)))


def zref(z, k0, levels, band):
    """The reference z ladder: the window above interval k0 bisected
    levels times, the source cells ka+1..k0 replaced by the graded cells of
    band = (ka, cells) (their nodes the running sum from z[ka], the last
    one z[k0] itself), the ladder below kept."""
    ka, cells = band
    v = list(z[k0:])
    for _ in range(levels):
        v = bisect_all(v)
    g = [z[ka]] if cells else []
    for c in cells[:-1]:
        g.append(g[-1] + c)
    return list(z[:ka]) + g + v


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--igrid", type=int, required=True, choices=(1, 2))
    ap.add_argument("--zlo", type=float, required=True,
                    help="lower bound of the z window [m]")
    ap.add_argument("--levels", type=int, default=1)
    ap.add_argument("--k-interface", dest="kif", default=None,
                    help="the deck's zone rows K1,K2,... to map")
    ap.add_argument("--max-sf", dest="smax", type=float, default=1.02,
                    help="the stretching rule's largest row ratio of the "
                    "graded band (default 1.02, the 2%% rule)")
    a = ap.parse_args(argv)
    try:
        if os.path.abspath(a.src) == os.path.abspath(a.dst):
            raise ValueError("DST must not be SRC")
        r = bisect_mesh(a.src, a.dst, a.igrid, a.zlo, a.levels, a.smax)
        kif = []
        if a.kif:
            kif = [int(v) for v in a.kif.split(",") if v.strip()]
            if any(k < 1 or k >= r["nz_old"] for k in kif) or \
                    kif != sorted(set(kif)):
                raise ValueError("--k-interface rows must increase inside "
                                 "1..Nz-1")
            new = map_rows(r["k0"], a.levels, kif, (r["ka"], r["m"]))
            for i in range(1, len(kif) + 1):
                if r["nx"] % (2 ** i):
                    raise ValueError("the new Nx %d is not divisible by "
                                     "2**%d at interface %d"
                                     % (r["nx"], i, i))
    except (OSError, ValueError) as ex:
        print("BISECT_RESULT: FAIL (%s)" % ex)
        return 2
    print("source %s: dims %d %d %d; window from z interval %d (lower "
          "node %.3f m)" % (a.src, r["nx_old"], r["ny"], r["nz_old"],
                            r["k0"] + 1, r["zk0"]))
    print("graded band: source cells %d..%d (%.3f to %.3f m) replaced by "
          "%d rows, dz %.6g -> %.6g m, largest row ratio %.5f (rule %.4g)"
          % (r["ka"] + 1, r["k0"], r["zka"], r["zk0"], r["m"], r["db"],
             r["h"], r["rmax"], a.smax))
    print("bisected %s: dims %d %d %d (Nx Ny Nz for the deck), %d level(s),"
          " header generation %d" % (a.dst, r["nx"], r["ny"], r["nz"],
                                     a.levels, r["gen"]))
    if kif:
        print("k_interface %s -> %s" % (" ".join(str(k) for k in kif),
                                         " ".join(str(k) for k in new)))
    print("BISECT_RESULT: PASS (%s: x bisected over the domain, z over the "
          "cells from %.3f m to the top, %d level(s), graded from %.3f m; "
          "read back word for word)" % (a.dst, r["zk0"], a.levels,
                                        r["zka"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
