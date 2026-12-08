#!/usr/bin/env python3
"""Decomposition / divisibility pre-checks for a WARM-X grid.

Two independent checks, selected by subcommand:

  ranks   MPI rank sizing on the z slab (an unzoned deck at the historical
          layout, i_pencil_ion 0). A count that does not divide Nz RUNS -- the
          solver distributes the remainder one plane per rank -- with an uneven
          split, so a divisor is ADVISED, not required; a count above Nz is
          refused (a rank with no plane). This lists the divisors of Nz and, with
          --np N, reports the split. A zoned deck or the exact ion-band
          partition (i_pencil_ion 1) has no Nz rule (use `zones`); the run
          stage's launch_check.py is the one decomposition rule the gates apply.

  forest  The patch forest's tiling rules (check_inputs.f, the i_amr
          block): amr_bx/amr_bz even and >= 8 dividing Nx/Nz, 2**amr_max_level
          dividing both, the path-key budget, and on a zoned forest every
          k_interface a multiple of amr_bz, Nx a multiple of amr_bx*2**n (n the
          interface count) and, with i_dycore 1, i_ionosphere >= 1 or i_ovmix 1,
          2**(n + amr_max_level) dividing amr_bx.  A failing rule names the
          nearest admissible Nx, interface rows or amr_bx, so a mesh is designed
          for the forest before it is built (a zoned W3 mesh at Nx 1544 with
          interfaces 286/375/403 hosts no forest; 1536 with 288/376/400 does).

  zones   Zonal-refinement interface divisibility (zones.rst). Zonal refinement halves
          the x/y point count at each k_interface to reach ~500 km, so the point count
          must stay divisible (even) through every successive halving (x always; y is
          exempt for strictly-2D Ny=1 decks, which halve x only). Given the x/y point
          counts and the number of interfaces, this checks that each zone's count is an
          integer and reports the per-zone counts.

          For Ny>1 it also reports the legal n_pencil_y MENU: a single global
          n_pencil_y must exactly divide the y count in EVERY zone
          (set_pencil_dims.f), which reduces to dividing the TOP-zone count
          Ny/2^n_interfaces -- and the zoned ionosphere additionally requires
          Ny/2^n_interfaces >= 2*n_pencil_y (check_inputs.f). A prime or
          factor-poor top-zone count silently strands the run on n_pencil_y=1
          (z-only parallelism); this reports that and suggests
          decomposition-friendly Ny neighbors (issue #97). With --np it also
          lists the legal (n_pencil_y, n_pencil_z) factorizations, simulating
          the solver's greedy per-zone z-pencil distribution when
          --k-interfaces and --nz are given.

          --i-pencil-ion 1 (the deck key i_pencil_ion; needs --nx,
          --nz and --k-iono-beg) switches that simulation to the
          ion-band cost model (issues #150/#276/#281): an EXACT
          minimizer of the measured two-block layout objective
          max(cells) + w_pencil_ion*max(band cells) over contiguous z
          partitions, with a hard per-pencil memory bound
          (f_pencil_ncap) and a per-pencil minimum thickness
          (n_pencil_zmin).  i_pencil_ion is the SOLE arming condition:
          all three magnitudes are consulted only when the intent is
          armed, so --w-pencil-ion at --i-pencil-ion 0 leaves the
          historical layout untouched.  f_pencil_ncap and
          n_pencil_zmin carry the certified defaults (those of
          set_labels.f, read from the deck schema).  The BAND WEIGHT is resolved by the run
          in three ways (issue #332): a stated w_pencil_ion pins it --
          and with it the layout -- an absent one is calibrated from
          the measurement record the run's restart header carries and
          replaces the previous layout whenever the layout objective
          gains more than 2%, whatever the deck's determinism posture,
          and the compiled default is the fallback where
          no record exists.  A checkpoint header is a run artifact
          this mirror never reads -- exactly as grid.dat is -- so with
          no weight given the preview is the FALLBACK layout, which is
          what a first leg and a pinned deck take but not necessarily
          what a calibrated chain takes.  To preview a calibrated
          chain, read the weight in force off the run's own layout
          echo and pass it with --w-pencil-ion, or hand the run log
          (or params.out) to --from-echo.
          It reports every pencil's z range and the layout objective,
          exactly as the solver's echo and dims.out show them (the
          parity target), followed by the solver's own reproducing-keys
          lines.  Unzoned decks are first-class: --i-pencil-ion 1 works
          with zero interfaces.  On a patch-AMR deck (i_amr >= 1) the
          same partition cuts the forest's base slab, the host of the
          ion module (issue #347); the layout meter is disarmed there,
          so no calibration record exists and the preview at the stated
          weight, or at the fallback default, IS the slab layout the run
          takes (the leaves keep their own partition, which this tool
          does not model).  The tool lists the exact partition for
          EACH legal factorization; the solver's own choice AMONG
          factorizations (a deck pinning neither pencil count) uses
          the historical ghost metric -- pin n_pencil_y in the deck
          to select a row of this table deterministically.
          zoned_factorizations() and zpart_feasible() state which
          factorizations the solver accepts at all; the run stage's
          launch_check.py applies them to refuse a rank count before
          launch.  A count no factorization takes exits 1 here.

This is a lightweight PRE-check. The authoritative decomposition check is a short
real `warmx` run (a few hundred steps, read by the step rule of check-run) before a
large job. For large cases also set n_pencil_y as the per-processor point limit is
approached.

Examples:
  python3 check_decomp.py forest --nx 1544 --nz 432 --k-interfaces 286,375,403 \
      --amr-bx 16 --amr-bz 8 --amr-max-level 1 --tree-lines 1
  python3 check_decomp.py forest --deck warmx.inp
  python3 check_decomp.py ranks --nz 384
  python3 check_decomp.py ranks --nz 384 --np 8
  python3 check_decomp.py zones --nx 512 --ny 512 --interfaces 2
  python3 check_decomp.py zones --nx 1744 --ny 872 --nz 272 \
      --k-interfaces 96,160,224 --np 48
  python3 check_decomp.py zones --nx 32 --ny 24 --nz 272 \
      --k-interfaces 100 --np 8 --i-pencil-ion 1 --k-iono-beg 82
  python3 check_decomp.py zones --nx 1544 --ny 1 --nz 432 \
      --k-interfaces 286,375,403 --np 96 \
      --i-pencil-ion 1 --k-iono-beg 162
  python3 check_decomp.py zones --nx 32 --ny 1 --nz 272 --interfaces 0 \
      --np 8 --i-pencil-ion 1 --k-iono-beg 82 --w-pencil-ion 4
  python3 check_decomp.py zones --ny 872 --interfaces 3 --suggest
"""

import argparse
import math
import os
import re
import sys

# Deck defaults of the ion-band partitioner controls, read from the deck
# schema (skill/stages/case-setup/warmx_inp_schema.*, through schema_io)
# and never restated here.  set_labels.f is the authority
# (w_pencil_ion, f_pencil_ncap, n_pencil_zmin) and the schema its
# generated mirror; tests/test_pencil_partition.py pins these three values
# against the parsed source, so a solver-side default change is caught
# rather than silently predicting the wrong layout.  All three are
# consulted only at i_pencil_ion 1 (issue #281).  W_PENCIL_ION_DEFAULT is
# the FALLBACK weight since issue #332: a run resolves its own weight from
# the calibration record of its restart header when the deck omits the key,
# and this mirror, which reads no run artifact, previews the fallback.
_CASE_SCRIPTS = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "case-setup",
    "scripts"))
if _CASE_SCRIPTS not in sys.path:
    sys.path.append(_CASE_SCRIPTS)
import schema_io  # noqa: E402


def _schema_default(name):
    """The compiled default of a deck key, from its schema record."""
    return float(schema_io.get_parameters()[name]['default'])


W_PENCIL_ION_DEFAULT = _schema_default('w_pencil_ion')
F_PENCIL_NCAP_DEFAULT = _schema_default('f_pencil_ncap')
N_PENCIL_ZMIN_DEFAULT = int(_schema_default('n_pencil_zmin'))


def _schema_range(name):
    """The [min, max] range check_inputs.f applies to a deck key, from its
    schema record's value_checks."""
    vc = schema_io.get_parameters()[name]['value_checks']
    return float(vc['min']), float(vc['max'])


# check_inputs.f refuses a deck whose f_pencil_ncap or n_pencil_zmin lies
# outside these ranges whatever i_pencil_ion is, so the partitioner never
# runs on such a value and this mirror does not model one.
F_PENCIL_NCAP_RANGE = _schema_range('f_pencil_ncap')
N_PENCIL_ZMIN_RANGE = _schema_range('n_pencil_zmin')


def bound_errors(ncap, zmin):
    """The partitioner bounds outside the ranges check_inputs.f admits,
    as 'key value outside [lo, hi]' phrases (empty when both are in
    range)."""
    out = []
    for key, val, (lo, hi) in (("f_pencil_ncap", ncap, F_PENCIL_NCAP_RANGE),
                               ("n_pencil_zmin", zmin, N_PENCIL_ZMIN_RANGE)):
        if not lo <= val <= hi:
            out.append("%s %g outside [%g, %g]" % (key, val, lo, hi))
    return out


def _milli(x):
    """Fortran NINT on 1000*x (round half AWAY from zero; python round()
    is half-to-even and disagrees on every admissible k/16 value)."""
    return int(math.floor(1000.0*x + 0.5))


def divisors(n):
    ds = []
    i = 1
    while i * i <= n:
        if n % i == 0:
            ds.append(i)
            if i != n // i:
                ds.append(n // i)
        i += 1
    return sorted(ds)


def cmd_ranks(args):
    nz = args.nz
    ds = divisors(nz)
    print("Nz = %d" % nz)
    print("rank counts that evenly divide Nz (valid -np): %s"
          % " ".join(map(str, ds)))
    rc = 0
    if args.np is not None:
        if args.np > nz:
            print("FAIL: -np %d exceeds Nz=%d: a rank owns no plane and the "
                  "solver stops (set_range.f)." % (args.np, nz))
            rc = 1
        elif nz % args.np == 0:
            print("OK: -np %d evenly divides Nz=%d (%d planes/rank)."
                  % (args.np, nz, nz // args.np))
        else:
            r = nz % args.np
            print("WARN: -np %d does not divide Nz=%d: the run proceeds with an "
                  "uneven z slab (%d rank(s) of %d planes, %d of %d) and "
                  "load-imbalances silently; a divisor above is advised, not "
                  "required (no Nz rule holds on a zoned deck or under "
                  "i_pencil_ion 1)." % (args.np, nz, r, nz // args.np + 1,
                                         args.np - r, nz // args.np))
    print("\nAuthoritative check: a short real warmx run (a few hundred steps, "
          "read by the step rule of check-run) before a large job.")
    return rc


# --------------------------------------------------------------------------
# forest: the patch forest's tiling rules (check_inputs.f, the i_amr
# block; validate_deck mirrors them through the schema's cross-field rows)
# --------------------------------------------------------------------------

def _bitlen(m):
    n = 0
    while (m >> n) > 0:
        n += 1
    return n


def _near_mult(v, m):
    """The multiples of m nearest v: (below-or-equal, above)."""
    lo = (v // m) * m
    return lo, lo + m


def forest_tiling(nx, nz, k_list, bx, bz, lmax, tree=False, ny=1, npy=1):
    """The tiling rules a patch forest places on a mesh, as check_inputs.f
    states them (the i_amr block): [(ok, rule, detail)], each detail naming
    the nearest admissible value where the rule fails.  `tree` is the
    zoned forest's tree-line rule's predicate (i_dycore 1, i_ionosphere >= 1
    or i_ovmix 1).  amr_bz 0 means amr_bx."""
    bz = bz or bx
    n = len(k_list)
    out = []
    ok = bx >= 8 and bz >= 8 and bx % 2 == 0 and bz % 2 == 0
    out.append((ok, "amr_bx, amr_bz even and >= 8",
                "amr_bx=%d amr_bz=%d" % (bx, bz)))
    if ok:
        good = nx % bx == 0 and nz % bz == 0
        bxs = [d for d in divisors(nx) if d >= 8 and d % 2 == 0]
        out.append((good, "Nx a multiple of amr_bx, Nz of amr_bz (the level-0 "
                    "tiling)", "Nx=%d amr_bx=%d, Nz=%d amr_bz=%d%s"
                    % (nx, bx, nz, bz, "" if good else
                       "; admissible amr_bx for this Nx: %s; nearest Nx at "
                       "amr_bx %d: %d or %d" % (
                           " ".join(map(str, bxs)) or "none", bx,
                           *_near_mult(nx, bx)))))
        if not 0 <= lmax <= 8:
            out.append((False, "amr_max_level in [0, 8]", "%d" % lmax))
        else:
            kb = 2 * _bitlen(max(nx // (bx * 2 ** n), nz // bz) - 1) \
                + n + 2 * lmax
            out.append((kb <= 42, "the path-key budget (<= 42 bits)",
                        "%d bits at amr_max_level %d" % (kb, lmax)))
            div = bx % 2 ** lmax == 0 and bz % 2 ** lmax == 0
            out.append((div, "2**amr_max_level divides amr_bx and amr_bz",
                        "2**%d = %d against amr_bx %d, amr_bz %d"
                        % (lmax, 2 ** lmax, bx, bz)))
    if n:
        bad = [k for k in k_list if k % bz]
        near = []
        for k in k_list:
            lo, hi = _near_mult(k, bz)
            near.append(lo if k - lo <= hi - k else hi)
        out.append((not bad, "every k_interface a multiple of amr_bz (the "
                    "patch rows tile each zone)", "k_interface %s, amr_bz %d%s"
                    % (",".join(map(str, k_list)), bz, "" if not bad else
                       "; nearest admissible rows: %s"
                       % ",".join(map(str, near)))))
        m = bx * 2 ** n
        good = nx % m == 0
        bxs = [b for b in range(8, nx // 2 ** n + 1, 2)
               if nx % (b * 2 ** n) == 0
               and (not tree or b % 2 ** (n + lmax) == 0)]
        out.append((good, "Nx a multiple of amr_bx*2**n (n = %d interfaces: "
                    "the coarsest zone's x count Nx/2**n tiled by whole "
                    "patches)" % n, "Nx=%d, amr_bx*2**n=%d%s"
                    % (nx, m, "" if good else
                       "; nearest admissible Nx: %d or %d; amr_bx admissible "
                       "at this Nx: %s" % (_near_mult(nx, m) + (
                           " ".join(map(str, bxs)) or "none",)))))
        if tree:
            t = 2 ** (n + lmax)
            good = bx % t == 0
            out.append((good, "2**(n + amr_max_level) divides amr_bx (the tree "
                        "lines of the implicit solve, the leaf ion conduction "
                        "and the closure's layer scan, rooted at the coarsest "
                        "zone)", "2**(%d + %d) = %d against amr_bx %d%s"
                        % (n, lmax, t, bx, "" if good else
                           "; the smallest admissible amr_bx is %d, or "
                           "amr_max_level at most %d at amr_bx %d"
                           % (t, max(-1, _pow2_of(bx) - n), bx))))
        if ny > 1:
            nyz = ny // 2 ** n
            good = nyz * 2 ** n == ny and nyz % max(npy, 1) == 0 and \
                nyz >= max(3, 2 * max(npy, 1))
            out.append((good, "the zone y rule: Ny/2**n a multiple of "
                        "n_pencil_y, >= 2 planes a block, >= 3 at one block",
                        "Ny=%d, n=%d, n_pencil_y=%d" % (ny, n, npy)))
    return out


def _pow2_of(b):
    """The exponent of the largest power of two dividing b."""
    e = 0
    while b > 0 and b % 2 == 0:
        b //= 2
        e += 1
    return e


def _deck_ints(path):
    """{lower-cased label: int} of a deck (first occurrence; '#' lines and
    the blank-line terminator honoured as param_reader does)."""
    out = {}
    with open(path) as f:
        for raw in f:
            if not raw.strip():
                break
            if raw[:1] == "#":
                continue
            t = raw.split()
            if len(t) >= 2 and t[0].lower() not in out:
                try:
                    out[t[0].lower()] = int(float(t[1].replace("d", "e")
                                                  .replace("D", "e")))
                except ValueError:
                    pass
    return out


def cmd_forest(args):
    d = _deck_ints(args.deck) if args.deck else {}
    pick = lambda a, k, dflt=None: (a if a is not None  # noqa: E731
                                    else d.get(k, dflt))
    nx, nz, ny = pick(args.nx, "nx"), pick(args.nz, "nz"), pick(args.ny, "ny", 1)
    if nx is None or nz is None:
        print("forest: pass --nx and --nz (or --deck)")
        return 2
    if args.k_interfaces:
        k_list = _parse_k_list(args.k_interfaces)
    else:
        k_list = []
        for i in range(1, 10):
            k = d.get("k_interface%d" % i, 0)
            if k <= 0:
                break
            k_list.append(k)
    bx = pick(args.amr_bx, "amr_bx", int(_schema_default("amr_bx")))
    bz = pick(args.amr_bz, "amr_bz", int(_schema_default("amr_bz")))
    lmax = pick(args.amr_max_level, "amr_max_level",
                int(_schema_default("amr_max_level")))
    tree = args.tree_lines
    if tree is None:
        tree = (d.get("i_dycore", 0) == 1 or d.get("i_ionosphere", 0) >= 1
                or d.get("i_ovmix", 0) == 1)
    print("Patch forest tiling (check_inputs.f, the i_amr block): Nx=%d Nz=%d "
          "Ny=%d, %d interface(s)%s, amr_bx=%d amr_bz=%d amr_max_level=%d%s"
          % (nx, nz, ny, len(k_list),
             (" at k " + ",".join(map(str, k_list))) if k_list else "",
             bx, bz or bx, lmax,
             ", tree-line users armed" if tree and k_list else ""))
    rc = 0
    for ok, rule, detail in forest_tiling(nx, nz, k_list, bx, bz, lmax, tree,
                                          ny, d.get("n_pencil_y", 1)):
        print("  %-4s %s: %s" % ("OK" if ok else "FAIL", rule, detail))
        rc = rc or (0 if ok else 1)
    print("\nThe solver refuses a deck that fails any rule above at start-up; "
          "validate_deck.py states the same rules on the deck.")
    return rc


def _parse_k_list(s):
    """Parse a comma/space-separated list of interface k-indices into [int]."""
    return [int(x) for x in s.replace(",", " ").split()]


def npy_menu(ny, m):
    """Legal n_pencil_y values for a zoned Ny>1 deck with m interfaces.

    The set_pencil_dims.f y_divide block accepts a factorization only when n_pencil_y
    divides Ny/2^(n-1) for EVERY zone n=1..m+1; since each lower zone count
    is the top-zone count times a power of two, that reduces to dividing the
    TOP-zone count ny_top = Ny/2^m. Returns (ny_top, menu, iono_menu) where
    iono_menu additionally applies the zoned-iono floor ny_top >= 2*p
    (check_inputs.f "every rank owns at least 2 interior rows in the topmost
    zone"). Assumes the 2^m divisibility chain already holds.
    """
    ny_top = ny // (2 ** m)
    menu = divisors(ny_top)
    iono = [p for p in menu if 2 * p <= ny_top]
    return ny_top, menu, iono


def suggest_ny(ny, m, count=6, span=None):
    """Decomposition-friendly Ny candidates near ny for m interfaces.

    Candidates are multiples of 2^m (so the halving chain holds) whose
    top-zone count j is >= 3 (the zoned-iono top-zone floor, check_inputs.f).
    Scored by the largest iono-legal n_pencil_y (max divisor p of j with
    2p <= j), tie-broken by distance from ny. Returns a list of
    (candidate_ny, top_count, best_p, iono_menu) sorted best-first.
    """
    step = 2 ** m
    j0 = max(3, int(round(ny / float(step))))
    if span is None:
        span = max(8, j0 // 20)  # ~+/-5%, at least +/-8 top-zone counts
    cands = []
    for j in range(max(3, j0 - span), j0 + span + 1):
        _, _, iono = npy_menu(j * step, m)
        best = max(iono) if iono else 1
        cands.append((j * step, j, best, iono))
    cands.sort(key=lambda c: (-c[2], abs(c[0] - ny)))
    return cands[:count]


def _zpart_feas(lev, bs, lmin, lmax, p, ml, mb):
    """Greedy feasibility of a split-zone partition (set_pencil_dims.f
    zpart_feas): lev levels (first bs sub-band), p pencils, each
    lmin..min(lmax, ml) levels and at most mb band levels; pencils
    taken longest-first from the bottom with a reserve for the
    remaining minima."""
    pos = 0
    for q in range(1, p + 1):
        lrem = lev - pos
        if lrem < (p - q + 1)*lmin:
            return False
        lcap = min(ml, lmax)
        if pos >= bs:
            lcap = min(lcap, mb)
        else:
            lcap = min(lcap, bs - pos + mb)
        ltake = min(lcap, lrem - (p - q)*lmin)
        if ltake < lmin:
            return False
        pos += ltake
    return pos == lev


def _zpart_frontier(lev, bs, lmin, lmax, p):
    """Pareto frontier of (max levels, max band levels) for the split
    zone at p pencils (set_pencil_dims.f zpart_frontier)."""
    out = []
    mlprev = -1
    if p*lmin > lev or p*lmax < lev:
        return out
    for mb in range(0, lev - bs + 1):
        if not _zpart_feas(lev, bs, lmin, lmax, p, lmax, mb):
            continue
        lo, hi = lmin, lmax
        while lo < hi:
            mid = (lo + hi)//2
            if _zpart_feas(lev, bs, lmin, lmax, p, mid, mb):
                hi = mid
            else:
                lo = mid + 1
        if mlprev < 0 or lo < mlprev:
            out.append((lo, mb))
            mlprev = lo
        if lo <= lmin:
            break
    return out


def _zpart_cuts(lev, bs, lmin, lmax, p, ml, mb, kofs):
    """Cut reconstruction at a feasible frontier point
    (set_pencil_dims.f zpart_cuts)."""
    cuts = []
    pos = 0
    for q in range(1, p + 1):
        lrem = lev - pos
        lcap = min(ml, lmax)
        if pos >= bs:
            lcap = min(lcap, mb)
        else:
            lcap = min(lcap, bs - pos + mb)
        ltake = min(lcap, lrem - (p - q)*lmin)
        cuts.append((kofs + pos, kofs + pos + ltake - 1))
        pos += ltake
    return cuts


def pencil_zpart(nx, ny, nz, k_list, n_pz, kbeg, w_ion, ncap, zmin):
    """Mirror of the solver's exact z-pencil partitioner
    (set_pencil_dims.f pencil_zpart, issue #276).

    Minimizes max(cells) + w_ion*max(band cells) over contiguous
    partitions of the internal z chain (2..nz+1) into n_pz pencils:
    mandatory cut at every zone interface, at least
    min(zmin, zone levels) levels per pencil, and the hard
    per-pencil bound cells <= ncap*cells_tot/n_pz.  All scoring is
    integer (the weight in units of 1/1000), ties break toward the
    smaller band maximum, then the smaller cell maximum, then the
    lexicographically smallest per-zone pencil vector -- the same
    canonical order as the solver, so the returned cut list is the
    solver's dims.out layout.

    The band bottom is a MANDATORY cut on the primary attempt (no
    pencil straddles it -- the #276 screening measured straddling as
    a net cost: the potential solve's per-iteration loops run over a
    pencil's full slab); when the cut chain cannot host n_pz the
    partition retries once with the straddling chain, mirroring the
    solver's fallback.

    Returns (ok, [(klo, khi), ...], max_cells, max_band_cells).  A bound
    outside check_inputs.f's range (bound_errors()) raises ValueError: the
    solver refuses such a deck before it partitions."""
    bad = bound_errors(ncap, zmin)
    if bad:
        raise ValueError("check_inputs.f refuses %s" % "; ".join(bad))
    kb = kbeg if (kbeg is not None and kbeg > 0) else 0
    for bcut in (True, False):
        r = _zpart_attempt(nx, ny, nz, k_list, n_pz, kb, w_ion,
                           ncap, zmin, bcut)
        if r[0]:
            return r
    return False, None, 0, 0


def _zpart_attempt(nx, ny, nz, k_list, n_pz, kb, w_ion, ncap, zmin,
                   bcut):
    """One chain attempt of pencil_zpart (bcut = the mandatory
    band-bottom cut is applied)."""
    nzreal = len(k_list) + 1
    zlo, zhi, zlen, zpl, ztyp = [], [], [], [], []
    for n in range(1, nzreal + 1):
        lo = 2 if n == 1 else k_list[n - 2] + 2
        hi = (k_list[n - 1] + 1) if n <= nzreal - 1 else nz + 1
        if hi - lo + 1 < 1:
            return False, None, 0, 0
        nxt = nx // 2**(n - 1)
        nyt = max(ny // 2**(n - 1), 1)
        pl = nxt*nyt
        if (bcut and kb > lo and kb <= hi and kb > 2
                and kb - lo >= zmin and hi - kb + 1 >= zmin):
            zlo.append(lo); zhi.append(kb - 1)
            zlen.append(kb - 1 - lo + 1); zpl.append(pl)
            ztyp.append(0)
            zlo.append(kb); zhi.append(hi)
            zlen.append(hi - kb + 1); zpl.append(pl)
            ztyp.append(1)
        else:
            zlo.append(lo); zhi.append(hi)
            zlen.append(hi - lo + 1); zpl.append(pl)
            if kb <= 0 or kb > hi:
                ztyp.append(0)
            elif kb <= lo:
                ztyp.append(1)
            else:
                ztyp.append(2)
    nzone = len(zlo)
    if n_pz < nzone:
        return False, None, 0, 0
    cells_tot = sum(zpl[n]*zlen[n] for n in range(nzone))
    cap_c = _milli(ncap)*cells_tot
    zmin_z, zlmax, pmax_z = [], [], []
    for n in range(nzone):
        zm = min(zmin, zlen[n])
        zl = 0
        while zl < zlen[n] and (zl + 1)*zpl[n]*n_pz*1000 <= cap_c:
            zl += 1
        if zl < zm:
            return False, None, 0, 0
        zmin_z.append(zm); zlmax.append(zl)
        pmax_z.append(zlen[n]//zm)
    izsplit = 0
    for n in range(nzone):
        if ztyp[n] == 2:
            izsplit = n + 1
    fronts = {}
    if izsplit > 0:
        n = izsplit - 1
        for p in range(1, pmax_z[n] + 1):
            fronts[p] = _zpart_frontier(zlen[n], kb - zlo[n],
                                        zmin_z[n], zlmax[n], p)
    state = {0: [(0, 0, tuple([0]*nzone), 0)]}
    for n in range(nzone):
        nstate = {}

        def push(ip, cc, bb, pzt, ifr):
            lst = nstate.setdefault(ip, [])
            for mi, (c2, b2, pz2, if2) in enumerate(lst):
                if c2 == cc and b2 == bb:
                    # canonical tie: lexicographically smallest pencil
                    # vector, then frontier index (the solver's rule)
                    if (pzt, ifr) < (pz2, if2):
                        lst[mi] = (cc, bb, pzt, ifr)
                    return
            for (c2, b2, _, _) in lst:
                if c2 <= cc and b2 <= bb:
                    return
            lst[:] = [e for e in lst
                      if not (cc <= e[0] and bb <= e[1])]
            lst.append((cc, bb, pzt, ifr))

        for ip, entries in state.items():
            for (cc, bb, pzt, ifr0) in entries:
                for p in range(1, min(pmax_z[n], n_pz - ip) + 1):
                    if ip + p > n_pz - (nzone - (n + 1)):
                        break
                    if ztyp[n] != 2:
                        lmaxa = (zlen[n] + p - 1)//p
                        if lmaxa > zlmax[n]:
                            continue
                        if p*zmin_z[n] > zlen[n]:
                            continue
                        npz2 = list(pzt); npz2[n] = p
                        push(ip + p, max(cc, zpl[n]*lmaxa),
                             max(bb, zpl[n]*lmaxa*ztyp[n]),
                             tuple(npz2), ifr0)
                    else:
                        for fi, (ml, mb) in enumerate(fronts[p], 1):
                            npz2 = list(pzt); npz2[n] = p
                            push(ip + p, max(cc, zpl[n]*ml),
                                 max(bb, zpl[n]*mb),
                                 tuple(npz2), fi)
        state = nstate
    if n_pz not in state or not state[n_pz]:
        return False, None, 0, 0
    w_milli = _milli(w_ion)
    best = None
    for (cc, bb, pzt, ifr) in state[n_pz]:
        key = (1000*cc + w_milli*bb, bb, cc)
        if best is None or key < best[0]:
            best = (key, cc, bb, pzt, ifr)
    _, obj_c, obj_b, pzt, ifr = best
    cuts = []
    for n in range(nzone):
        p = pzt[n]
        if ztyp[n] != 2:
            lused, lrem = divmod(zlen[n], p)
            kk = zlo[n]
            for q in range(1, p + 1):
                lt = lused + (1 if q <= lrem else 0)
                cuts.append((kk, kk + lt - 1))
                kk += lt
        else:
            ml, mb = fronts[p][ifr - 1]
            cuts.extend(_zpart_cuts(zlen[n], kb - zlo[n], zmin_z[n],
                                    zlmax[n], p, ml, mb, zlo[n]))
    return True, cuts, obj_c, obj_b


def armed_partition(k_list, nz, n_pz, ny_is_1, nx, ny=None,
                    w_ion=W_PENCIL_ION_DEFAULT,
                    ncap=F_PENCIL_NCAP_DEFAULT,
                    zmin=N_PENCIL_ZMIN_DEFAULT, kbeg=None):
    """The exact ion-band partition for one (n_pencil_y, n_pencil_z)
    factorization, with its objective (set_pencil_dims.f pencil_zpart
    at i_pencil_ion 1).

    Returns (ok, [(klo, khi), ...], max_cells, max_band_cells) -- the
    per-pencil z ranges in the internal z convention (2..nz+1) and the
    two objective terms the solver's echo prints.  Strictly-2D decks
    carry one y row in every zone."""
    if nx is None:
        raise ValueError("the exact ion-band partition needs nx")
    nyv = 1 if ny_is_1 else ny
    return pencil_zpart(nx, nyv, nz, k_list, n_pz, kbeg, w_ion, ncap,
                        zmin)


def simulate_z_pencils(k_list, nz, n_pz, ny_is_1, nx=None, ny=None,
                       armed=False, w_ion=W_PENCIL_ION_DEFAULT,
                       ncap=F_PENCIL_NCAP_DEFAULT,
                       zmin=N_PENCIL_ZMIN_DEFAULT, kbeg=None):
    """Mirror the solver's z-pencil selection (set_pencil_dims.f).

    Default (armed false, i.e. deck key i_pencil_ion 0) -- the
    historical per-ZONE greedy: each of
    the m+1 zones starts with one z-pencil (n_pz < m+1 is infeasible); the
    remaining pencils go one at a time to the zone with the largest load
    point_fac/n_pzs, capped at the zone's k-thickness.  The load is the
    zone's cell-count share for every grid type: the historical zone-1
    multiplier of i_grid was removed by issue #144 (no recorded rationale;
    it skewed terrain zoned decks), so the split does not depend on
    i_grid.  Returns the per-zone pencil
    counts, or None if n_pz cannot be placed.

    Ion-band cost model (issues #150/#276/#281; armed true, i.e. deck
    key i_pencil_ion 1, which needs nx, nz and kbeg) -- the exact
    partitioner: pencil_zpart above, the term-for-term mirror of the
    solver's.  Returns the per-pencil (klo, khi) list in the internal
    z convention (2..nz+1), or None.  `armed` is the SOLE arming
    condition, as i_pencil_ion is in the solver: w_ion, ncap and zmin
    are magnitudes consulted only inside the exact partition, so a
    positive w_ion at armed false leaves the historical greedy
    untouched (set_pencil_dims.f pencil_zpart, whose arming predicate
    is l_cost = l_pencil_ion, the derived logical i_pencil_ion 1 on an
    ionosphere deck).
    """
    m = len(k_list)
    if armed:
        ok, cuts, _, _ = armed_partition(k_list, nz, n_pz, ny_is_1,
                                         nx, ny, w_ion, ncap, zmin,
                                         kbeg)
        return cuts if ok else None
    # zone bounds in the solver's internal z index convention (2 .. nz+1)
    zb, lo = [], 2
    for n in range(1, m + 2):
        hi = k_list[n - 1] + 1 if n <= m else nz + 1
        zb.append((n, lo, hi))
        lo = hi + 1
    if n_pz < m + 1:
        return None
    thick = [hi - lo + 1 for _, lo, hi in zb]
    # point_fac: per-zone point share; strictly-2D decks halve x only.
    fac = []
    for n in range(1, m + 2):
        halve = 2 ** (n - 1) if ny_is_1 else 2 ** (2 * (n - 1))
        fac.append(float(thick[n - 1]) / halve)
    pzs = [1] * (m + 1)
    for _ in range(n_pz - (m + 1)):
        best, best_n = 0.0, -1
        for n in range(m + 1):
            w = fac[n] / pzs[n]
            if w > best and pzs[n] < thick[n]:
                best, best_n = w, n
        if best_n < 0:
            return None  # every zone at its thickness cap
        pzs[best_n] += 1
    return pzs


def zpart_feasible(nx, ny, nz, k_list, n_pz, ncap=F_PENCIL_NCAP_DEFAULT,
                   zmin=N_PENCIL_ZMIN_DEFAULT):
    """Whether the exact partitioner places n_pz z pencils at all (the l_ok
    of set_pencil_dims.f pencil_zpart(); the solver refuses the rank count
    when no accepted factorization has it).

    The verdict needs neither the band weight nor the band's first level:
    the weight enters pencil_zpart only in the final argmin over the
    states the zone dynamic program reached, never in which states are
    reached, and every partition of the primary chain (cut at the band
    bottom, both pieces at least zmin levels, the same plane count) is a
    partition of the straddling chain the solver retries, which carries
    the band-free bounds alone.  So the band-free chain (kbeg None)
    decides it, and the layout, not the admissibility, is what depends on
    the weight in force and on k_iono_beg."""
    return pencil_zpart(nx, ny, nz, k_list, n_pz, None,
                        W_PENCIL_ION_DEFAULT, ncap, zmin)[0]


def zoned_factorizations(nx, ny, nz, k_list, ranks, armed, npy=None,
                         npz=None, y_split=True, ncap=F_PENCIL_NCAP_DEFAULT,
                         zmin=N_PENCIL_ZMIN_DEFAULT):
    """The (n_pencil_y, n_pencil_z) pairs the zoned branch of
    set_pencil_dims.f set_pencil_dims() accepts for `ranks` ranks, and
    whether a pinned count leaves fewer z pencils than zones (the branch
    sets ierr there and the run stops).

    The candidates are the divisors n_py of the rank count (n_py = 1 alone
    at Ny = 1), filtered as the solver filters them: a stated n_pencil_y
    or n_pencil_z must match; n_py > 1 only where the y split is allowed
    (y_split false under i_decomp 1, unless a forest at Ny > 1 states its
    y block count); n_py dividing every zone's y count Ny/2**(n-1); then
    the z placement: the exact partitioner at i_pencil_ion 1
    (zpart_feasible()) or the per-zone greedy split at i_pencil_ion 0
    (simulate_z_pencils()).  The solver's choice among several accepted
    pairs (its ghost metric) is not modelled here.  Returns (pairs,
    pinned_short)."""
    zones = len(k_list) + 1
    ny = max(ny or 1, 1)
    pairs, short = [], False
    for py in range(1, (1 if ny == 1 else ranks) + 1):
        if ranks % py:
            continue
        pz = ranks // py
        if (npy is not None and py != npy) or \
                (npz is not None and pz != npz):
            continue
        if py != 1 and not y_split:
            continue
        if (npy is not None or npz is not None) and pz < zones:
            short = True
        if any((ny // 2**n) % py for n in range(zones)):
            continue
        if armed:
            ok = zpart_feasible(nx, ny, nz, k_list, pz, ncap, zmin)
        else:
            ok = simulate_z_pencils(k_list, nz, pz, ny == 1, nx=nx,
                                    ny=ny) is not None
        if ok:
            pairs.append((py, pz))
    return pairs, short


def armed_echo(args, mc, mb, npy, npz, indent="    "):
    """The solver's armed layout echo for one factorization
    (set_pencil_dims.f pencil_zpart_echo).

    The two reproducing-keys lines carry the same tokens and the same
    field widths the solver writes, so the keys can be read off this
    preview and pasted into a deck; only the leading indent differs
    (here the block sits under its factorization row).  The third line
    is the mirror's own: it names where the band weight came from, so
    a preview taken at the fallback is not mistaken for the layout a
    calibrated chain will take (issue #332)."""
    return [
        indent + "layout objective (per z pencil): max cells %d   "
        "max band cells %d" % (mc, mb),
        indent + "reproducing keys: i_pencil_ion 1  w_pencil_ion%8.3f"
        "  f_pencil_ncap%8.3f" % (args.w_pencil_ion,
                                  args.f_pencil_ncap),
        indent + " " * 18 + "n_pencil_zmin%3d  n_pencil_y%5d  "
        "n_pencil_z%5d" % (args.n_pencil_zmin, npy, npz),
        indent + "weight source: %s" % weight_source(args),
    ]


def weight_source(args):
    """Where this preview's band weight came from.

    Three cases, mirroring the solver's own three (issue #332) as far as
    an offline instrument can: a weight given on the command line, a
    weight read out of a run's layout echo with --from-echo, and the
    compiled fallback.  The mirror can never report 'calibrated': the
    calibration record lives in a checkpoint header, a run artifact this
    tool does not read."""
    src = getattr(args, "w_source", None)
    if src:
        return src
    return ("fallback default %.3f -- this mirror reads no calibration "
            "record, so a chain that has calibrated may run a different "
            "weight (read it off the run's layout echo)"
            % W_PENCIL_ION_DEFAULT)


def weight_from_echo(path):
    """The effective w_pencil_ion out of a solver run log or params.out.

    Two accepted shapes, both written by the run itself: the armed
    layout echo's 'reproducing keys: i_pencil_ion 1  w_pencil_ion ...'
    line (set_pencil_dims.f pencil_zpart_echo), and the params.out row
    ' w_pencil_ion  <value>  [DEFAULT] [RESOLVED]'.  The LAST match in
    the file wins, so a log holding several legs reports the most recent
    one.  Returns (weight, label); raises ValueError when the file
    carries no such line."""
    pat_echo = re.compile(r"reproducing keys:.*?w_pencil_ion\s*"
                          r"([-+0-9.eEdD]+)")
    pat_out = re.compile(r"^\s*w_pencil_ion\s+([-+0-9.eEdD]+)\s*$")
    val, how = None, None
    with open(path) as fh:
        for ln in fh:
            m = pat_echo.search(ln)
            if m:
                val, how = m.group(1), "layout echo"
                continue
            m = pat_out.match(ln.split('DEFAULT')[0].split('RESOLVED')[0])
            if m:
                val, how = m.group(1), "params.out row"
    if val is None:
        raise ValueError(
            "%s carries no w_pencil_ion line: expected the armed layout "
            "echo's 'reproducing keys:' line or a params.out "
            "'w_pencil_ion <value>' row" % path)
    return float(val.replace('D', 'E').replace('d', 'e')), how


def cmd_zones(args):
    rc = 0
    # Two modes: explicit interface k-indices (--k-interfaces) OR a bare count
    # (legacy --interfaces). Indices enable the fade-region + range placement checks.
    k_list = _parse_k_list(args.k_interfaces) if args.k_interfaces else None
    if k_list is not None:
        m = len(k_list)
        print("Zonal refinement: interfaces at k = %s" % " ".join(map(str, k_list)))
        # index placement: strictly ascending + unique, >= 1, within Nz, and ABOVE
        # the terrain fade level (the solver aborts "Interface cannot be placed in
        # fade region!" otherwise -- metrics3.f).
        if k_list != sorted(k_list) or len(set(k_list)) != len(k_list):
            print("FAIL: k_interfaces must be strictly ascending and unique."); rc = 1
        if any(k < 1 for k in k_list):
            print("FAIL: every k_interface must be >= 1."); rc = 1
        if args.nz is not None and any(k > args.nz for k in k_list):
            print("FAIL: a k_interface exceeds Nz=%d (each must be in 1..Nz)." % args.nz); rc = 1
        if args.k_fade is not None:
            bad = [k for k in k_list if k <= args.k_fade]
            if bad:
                print("FAIL: interface(s) %s are in/below the terrain fade region "
                      "(k_fade=%d) -- the solver aborts \"Interface cannot be placed in "
                      "fade region!\". Place every k_interface ABOVE k_fade." % (bad, args.k_fade))
                rc = 1
        else:
            print("note: pass --k-fade <K> to check the terrain fade-region rule "
                  "(every k_interface must be > k_fade); skipped here.")
    else:
        m = args.interfaces
        print("Zonal refinement: %d interface(s); x/y point count halves at each "
              "(x-only when Ny=1)." % m)
    # x/y divisibility through every successive halving (both modes).
    # Strictly-2D decks are exempt in y: the solver halves x only and
    # y stays one cell in every zone.
    ny_chain_ok = False
    for name, n in (("Nx", args.nx), ("Ny", args.ny)):
        if n is None:
            continue
        if name == "Ny" and n == 1:
            print("Ny = 1  ->  per-zone counts %s  : OK (strictly-2D: "
                  "x-only halving; y stays 1 in every zone)"
                  % " -> ".join(["1"] * (m + 1)))
            continue
        counts = [n]
        ok = True
        cur = n
        for _ in range(m):
            if cur % 2 != 0:
                ok = False
                break
            cur //= 2
            counts.append(cur)
        if ok:
            print("%s = %d  ->  per-zone counts %s  : OK (divisible at every interface)"
                  % (name, n, " -> ".join(map(str, counts))))
            if name == "Ny":
                ny_chain_ok = True
        else:
            print("%s = %d  : FAIL -- not divisible by 2 at interface %d (reached %s). "
                  "Adjust %s (e.g. make it divisible by 2^%d = %d)."
                  % (name, n, len(counts), counts[-1], name, m, 2 ** m))
            rc = 1
    rc = _report_npy(args, m, k_list, ny_chain_ok) or rc
    print("\nConstraints (zones.rst): interfaces must be ABOVE the fade region for "
          "terrain cases (use --k-fade); points-per-processor must be > 1 (set n_pencil_y "
          "near the processor limit). Confirm the full decomposition with a short real "
          "warmx run (read by the step rule of check-run).")
    return rc


def _report_npy(args, m, k_list, ny_chain_ok):
    """n_pencil_y menu, factor-poor steering, and --np factorizations (issue #97)."""
    ny = args.ny
    rc = 0
    stranded = False
    armed = (args.i_pencil_ion == 1)
    if armed and m > 0 and k_list is None:
        print("\nFAIL: --i-pencil-ion 1 needs the explicit interface "
              "indices (--k-interfaces K1,K2,...); the bare --interfaces "
              "count does not fix the zone ranges the exact partition "
              "cuts on.")
        rc = 1
    if m == 0:
        # zero interfaces -> set_pencil_dims takes the NON-zoned branch
        # (i_decomp=2 ghost minimization), where n_pencil_y need not divide
        # Ny at all (non-divisors just carry a load-imbalance penalty) --
        # the strict top-zone menu below would be FALSE here.
        print("\nnote: 0 interfaces = non-zoned decomposition "
              "(set_pencil_dims.f i_decomp branch): n_pencil_y is chosen by "
              "ghost minimization,\n      divisibility of Ny is preferred but "
              "NOT required -- the zoned n_pencil_y menu does not apply.")
        if armed and args.np is None:
            print("\nnote: --i-pencil-ion 1 previews a layout per "
                  "(n_pencil_y, n_pencil_z) factorization -- pass --np "
                  "<ranks> to see it.")
        if armed and args.np is not None:
            # issue #276: unzoned decks are first-class for the exact
            # band-aware partitioner -- report the z cuts per candidate
            # z-pencil count (the solver applies the partition after
            # its ghost-metric factorization choice)
            print("\nexact ion-band partition (unzoned, i_pencil_ion 1; "
                  "issues #276/#281), z cuts per factorization of "
                  "-np %d:" % args.np)
            ny_is_1 = (ny is None or ny == 1)
            pys = [1] if ny_is_1 else divisors(args.np)
            any_ok = False
            for py in pys:
                pz = args.np // py
                if py * pz != args.np:
                    continue
                ok, cuts, mc, mb = armed_partition(
                    [], args.nz, pz, ny_is_1, args.nx, ny,
                    args.w_pencil_ion, args.f_pencil_ncap,
                    args.n_pencil_zmin, args.k_iono_beg)
                if not ok:
                    print("  n_pencil_y=%-4d n_pencil_z=%-4d : FAIL -- "
                          "the cost-model bounds cannot place the ranks."
                          % (py, pz))
                else:
                    any_ok = True
                    print("  n_pencil_y=%-4d n_pencil_z=%-4d : "
                          "z-pencils: %s" % (py, pz, " ".join(
                              "%d-%d" % c for c in cuts)))
                    for line in armed_echo(args, mc, mb, py, pz):
                        print(line)
            # the exit code follows the zoned branch: a rank count the
            # bounds cannot place on any factorization is a FAIL the
            # solver would repeat at setup (set_pencil_dims refuses).
            if not any_ok:
                print("FAIL: the cost-model bounds cannot place %d ranks "
                      "on any factorization." % args.np)
                return 1
        return 0
    if ny is not None and ny > 1 and ny_chain_ok:
        ny_top, menu, iono = npy_menu(ny, m)
        print("\nn_pencil_y menu (must divide the TOP-zone y count %d = Ny/2^%d;"
              % (ny_top, m))
        print("  set_pencil_dims.f silently falls back to n_pencil_y=1 for any "
              "other value):")
        print("  legal n_pencil_y: %s" % " ".join(map(str, menu)))
        if ny_top < 3:
            # the zoned iono refuses the whole configuration (top-zone Ny>=3),
            # so no n_pencil_y is iono-legal regardless of the 2p<=ny_top rule
            iono = []
        print("  zoned-iono legal (top-zone Ny >= 3 and rows/rank >= 2): %s"
              % (" ".join(map(str, iono)) if iono else "NONE"))
        if ny_top < 3:
            print("  note: top-zone Ny = %d < 3 -- legal for NEUTRAL decks (quasi-2D "
                  "slab) but the whole configuration is REFUSED for the zoned "
                  "ionosphere (check_inputs.f: Ny/2^n_interfaces >= 3)." % ny_top)
        best = max(iono) if iono else 1
        if best == 1 and ny_top >= 3:
            stranded = True
            print("  WARNING: factor-poor top-zone count (%d%s) -- n_pencil_y=1 is the "
                  "only usable choice; a large 3-D run would be limited to z-only "
                  "parallelism." % (ny_top, " is prime" if len(menu) == 2 else ""))
    if ny is not None and ny > 1 and (stranded or not ny_chain_ok or args.suggest):
        print("\nDecomposition-friendly Ny near %d (multiples of 2^%d, scored by the "
              "largest zoned-iono-legal n_pencil_y):" % (ny, m))
        for cand, top, best_p, iono_c in suggest_ny(ny, m):
            marker = " <-- current" if cand == ny else ""
            print("  Ny = %5d = 2^%d x %-5d  top-zone %-5d  n_pencil_y menu: %s "
                  "(max %d)%s"
                  % (cand, m, top, top,
                     " ".join(map(str, iono_c)) if iono_c else "1", best_p, marker))
        print("  (pin the computed count via i_fac_y in grid.inp -- see "
              "mesh-inp-parameters.md 'Zonal refinement' for the exact-target trick.)")
    if armed and args.np is None:
        print("\nnote: --i-pencil-ion 1 previews a layout per "
              "(n_pencil_y, n_pencil_z) factorization -- pass --np "
              "<ranks> to see it.")
    if args.np is not None:
        print("\nRank factorizations of -np %d (n_pencil_y x n_pencil_z), zoned rules "
              "(set_pencil_dims.f):" % args.np)
        ny_is_1 = (ny is None or ny == 1)
        if ny is None:
            print("  note: --ny not given; showing z-only splits (n_pencil_y=1).")
        if ny_is_1:
            pys = [1]  # strictly-2D forces a slab decomposition (i_proc_max=1)
        elif ny_chain_ok:
            pys = [p for p in divisors(args.np) if npy_menu(ny, m)[0] % p == 0]
        else:
            pys = []
        any_ok = False
        for py in pys:
            pz = args.np // py
            if pz < m + 1:
                print("  n_pencil_y=%-4d n_pencil_z=%-4d : FAIL -- n_pencil_z < "
                      "n_zones=%d (every zone needs a z-pencil)." % (py, pz, m + 1))
                continue
            detail = ""
            echo = []
            if k_list is not None and args.nz is not None:
                if armed:
                    # i_pencil_ion 1: explicit per-pencil z ranges
                    # (internal k), the solver's dims.out layout
                    ok, cuts, mc, mb = armed_partition(
                        k_list, args.nz, pz, ny_is_1, args.nx, args.ny,
                        args.w_pencil_ion, args.f_pencil_ncap,
                        args.n_pencil_zmin, args.k_iono_beg)
                    if not ok:
                        print("  n_pencil_y=%-4d n_pencil_z=%-4d : FAIL -- "
                              "no legal z placement (a zone would exceed "
                              "its k-thickness, or the cost-model bounds "
                              "cannot place the ranks)." % (py, pz))
                        continue
                    detail = "  z-pencils: %s" % " ".join(
                        "%d-%d" % c for c in cuts)
                    echo = armed_echo(args, mc, mb, py, pz)
                else:
                    pzs = simulate_z_pencils(
                        k_list, args.nz, pz, ny_is_1, nx=args.nx,
                        ny=args.ny)
                    if pzs is None:
                        print("  n_pencil_y=%-4d n_pencil_z=%-4d : FAIL -- no "
                              "legal z placement (a zone would exceed its "
                              "k-thickness)." % (py, pz))
                        continue
                    detail = "  z-pencils/zone: %s" % "/".join(
                        map(str, pzs))
            if not ny_is_1:
                top = npy_menu(ny, m)[0]
                iono_ok = 2 * py <= top
                detail += "  rows/rank(top)=%d%s" % (
                    top // py, "" if iono_ok else "  [REFUSED for zoned iono: <2]")
            print("  n_pencil_y=%-4d n_pencil_z=%-4d : OK%s" % (py, pz, detail))
            for line in echo:
                print(line)
            any_ok = True
        if not pys and not ny_is_1:
            print("  (Ny halving chain failed above -- fix Ny first.)")
        elif not any_ok:
            print("  FAIL: no legal (n_pencil_y, n_pencil_z) split of %d ranks."
                  % args.np)
            rc = 1
    return rc


def main(argv=None):
    p = argparse.ArgumentParser(
        description="Decomposition / divisibility pre-checks for a WARM-X grid.",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = p.add_subparsers(dest="cmd")
    sub.required = True  # set as attribute for Python 3.6 compatibility

    pr = sub.add_parser("ranks", help="MPI rank sizing vs Nz")
    pr.add_argument("--nz", type=int, required=True, help="Nz (number of z cells)")
    pr.add_argument("--np", type=int, help="proposed MPI rank count to test")
    pr.set_defaults(func=cmd_ranks)

    pf = sub.add_parser("forest",
                        help="patch-forest tiling rules (amr_bx/amr_bz/"
                             "k_interface/Nx) with the nearest admissible "
                             "values")
    pf.add_argument("--deck", help="read Nx/Ny/Nz, k_interface*, amr_bx, "
                    "amr_bz, amr_max_level, n_pencil_y and the tree-line "
                    "users (i_dycore, i_ionosphere, i_ovmix) from a deck; "
                    "the flags below override it")
    pf.add_argument("--nx", type=int)
    pf.add_argument("--ny", type=int)
    pf.add_argument("--nz", type=int)
    pf.add_argument("--k-interfaces", dest="k_interfaces",
                    help="interface rows K1,K2,... (zoned forest)")
    pf.add_argument("--amr-bx", dest="amr_bx", type=int)
    pf.add_argument("--amr-bz", dest="amr_bz", type=int)
    pf.add_argument("--amr-max-level", dest="amr_max_level", type=int)
    pf.add_argument("--tree-lines", dest="tree_lines", type=int,
                    choices=(0, 1), default=None,
                    help="1 when the deck arms i_dycore 1, i_ionosphere >= 1 "
                         "or i_ovmix 1 (read from --deck when omitted)")
    pf.set_defaults(func=cmd_forest)

    pz = sub.add_parser("zones",
                        help="zonal-refinement interface divisibility + fade-region placement")
    pz.add_argument("--nx", type=int, help="x point count")
    pz.add_argument("--ny", type=int, help="y point count")
    pz.add_argument("--nz", type=int, help="z point count (to range-check interface indices)")
    pz.add_argument("--interfaces", type=int,
                    help="NUMBER of k_interface refinements (legacy count mode)")
    pz.add_argument("--k-interfaces", dest="k_interfaces",
                    help="explicit interface k-indices (comma/space list), e.g. 64,96 -- "
                         "enables the fade-region + range placement checks")
    pz.add_argument("--k-fade", dest="k_fade", type=int,
                    help="terrain fade k-level; every k_interface must be ABOVE it")
    pz.add_argument("--np", type=int,
                    help="proposed TOTAL MPI rank count; lists the legal "
                         "(n_pencil_y, n_pencil_z) factorizations under the zoned rules")
    pz.add_argument("--suggest", action="store_true",
                    help="always print decomposition-friendly Ny neighbors "
                         "(auto-printed when the top-zone count is factor-poor)")
    pz.add_argument("--i-pencil-ion", dest="i_pencil_ion", type=int,
                    choices=(0, 1), default=0,
                    help="deck i_pencil_ion (issue #281): 0 = the historical "
                         "neutral-cell z-pencil layout, 1 = the exact "
                         "ion-band partition of issue #276. This is the SOLE "
                         "arming condition; --i-pencil-ion 1 needs --nx, --nz "
                         "and --k-iono-beg")
    pz.add_argument("--w-pencil-ion", dest="w_pencil_ion", type=float,
                    default=None,
                    help="deck w_pencil_ion: partitioner cost of an ion band "
                         "cell in units of a neutral cell (issue #150). "
                         "Consulted only at --i-pencil-ion 1. The value here "
                         "is the FALLBACK weight (%.1f); a run continuing a "
                         "calibrated chain may resolve a different one "
                         "(issue #332) -- read it off the run's own layout "
                         "echo and pass it here, or use --from-echo "
                         "(default: %.1f)"
                         % (W_PENCIL_ION_DEFAULT, W_PENCIL_ION_DEFAULT))
    pz.add_argument("--from-echo", dest="from_echo", metavar="FILE",
                    help="take w_pencil_ion from a run's own record: a "
                         "run.log carrying the armed layout echo's "
                         "'reproducing keys:' line, or a params.out carrying "
                         "the 'w_pencil_ion' row. The last match in the file "
                         "wins. This is how a calibrated chain's weight "
                         "reaches the mirror, which cannot read the "
                         "checkpoint header the calibration lives in "
                         "(issue #332)")
    pz.add_argument("--f-pencil-ncap", dest="f_pencil_ncap", type=float,
                    default=F_PENCIL_NCAP_DEFAULT,
                    help="deck f_pencil_ncap: cap on the peak per-rank neutral "
                         "cell count as a multiple of the balanced count. "
                         "Consulted only at --i-pencil-ion 1 "
                         "(default: %(default)s)")
    pz.add_argument("--n-pencil-zmin", dest="n_pencil_zmin", type=int,
                    default=N_PENCIL_ZMIN_DEFAULT,
                    help="deck n_pencil_zmin: minimum z levels per z pencil "
                         "requested of the cost model. Consulted only at "
                         "--i-pencil-ion 1 (default: %(default)s)")
    pz.add_argument("--k-iono-beg", dest="k_iono_beg", type=int,
                    help="ion band bottom in the solver's internal z index "
                         "convention (2..Nz+1) -- the lowest cell center at or "
                         "above z_iono_bot, as iono_init reports it. Required "
                         "at --i-pencil-ion 1 for the band term and its "
                         "segment split")
    pz.set_defaults(func=cmd_zones)

    args = p.parse_args(argv)
    if args.cmd == "zones":
        # The band weight, and where it came from (issue #332).  An
        # explicit --w-pencil-ion wins over --from-echo; with neither,
        # the preview is the fallback layout and says so.
        args.w_source = None
        if args.w_pencil_ion is not None:
            args.w_source = ("stated on the command line "
                             "(--w-pencil-ion %.3f)" % args.w_pencil_ion)
            if args.from_echo:
                print("NOTE: --w-pencil-ion overrides --from-echo %s"
                      % args.from_echo)
        elif args.from_echo:
            try:
                args.w_pencil_ion, how = weight_from_echo(args.from_echo)
            except (IOError, OSError, ValueError) as exc:
                p.error("--from-echo: %s" % exc)
            args.w_source = ("read from %s (%s): w_pencil_ion %.3f"
                             % (args.from_echo, how, args.w_pencil_ion))
        else:
            args.w_pencil_ion = W_PENCIL_ION_DEFAULT
        if args.nx is None and args.ny is None:
            p.error("zones: pass at least one of --nx / --ny")
        if args.interfaces is None and not args.k_interfaces:
            p.error("zones: pass --interfaces N (count) or --k-interfaces K1,K2,... (indices)")
        bad = bound_errors(args.f_pencil_ncap, args.n_pencil_zmin)
        if bad:
            p.error("zones: %s (check_inputs.f's ranges; the solver "
                    "refuses such a deck)" % "; ".join(bad))
        if args.i_pencil_ion == 1:
            missing = [nm for nm, v in (("--nx", args.nx),
                                        ("--nz", args.nz),
                                        ("--k-iono-beg", args.k_iono_beg))
                       if v is None]
            if missing:
                p.error("zones --i-pencil-ion 1: the exact ion-band "
                        "partition is computed from the mesh and the band "
                        "bottom -- pass %s. (There is no fallback to the "
                        "historical layout here: pass --i-pencil-ion 0 for "
                        "that.)" % ", ".join(missing))
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
