#!/usr/bin/env python3
"""Divide two OR MORE krylov_verify test-17 runs into a convergence order.

Test 17 (issues #425, #430, #433) prints, per leg, the maximum and rms local
truncation of the zone-interface closure over disjoint bands -- the rows a
zone interface owns, an interior control band, and since issue #430 each
interface's fine row and coarse row and a control band per zone -- on a
manufactured field whose analytic operator image is known exactly, and the
fine spacings at the interface (`fine dx, dy, dz at the interface =`).  Runs
of the SAME deck family on refined meshes therefore divide into an observed
order,

    order = ln( rms_i / rms_(i+1) ) / ln( h_i / h_(i+1) ),

per band and per leg, with a least-squares order (the slope of ln rms on ln h)
over three or more members.  h is read from the logs' mesh lines: the spacing
of the first of dx, dy, dz refined at every step.  The parser, the refinement
rule and the fit are postprocess/scripts/table_order.py's (the kernel of the
measurement record), so the text table and the record share one arithmetic.

At a 2:1 interface only the TANGENTIAL directions coarsen, so the z difference
across the interface face is the interior two-point statement and the whole
interface effect is the reconstruction of the coarse row at the child's
tangential position.  The closure is exact on linear fields and its quadratic
error cancels identically on a uniform mesh (the coarse centre is the
width-weighted centroid of its children), so its face FLUX is second order and
the interface-ROW TENDENCY, which divides one face's error by dz, is BOUNDED
and does not converge -- measured 0.03 in 2-D and 0.08 in 3-D on the ZoneMS
triples -- while pure injection's grows like 1/h (-0.99 on both).  The
separation is confirmed in the solution: leg D's error at the interface rows
converges at the interior second order with the closure (1.53 / 1.77 in 2-D
and 1.27 / 1.64 in 3-D) and at first order with injection (0.83 / 0.90 and
0.63 / 0.88).  The interior control band converges at 2.00 in both arms.

Since issue #433 the rung prints BOTH arms itself, as the `Ec` (closure) and
`Ei` (injection) rows beside `A`, `B` and `D`, so one log per mesh carries
both and the divider reads all of them: `Ecm`/`Ece` are the closure arm's
momentum and conduction legs and `Eim`/`Eie` the injection arm's.  A log
written before leg E simply lacks those rows and is skipped.  Leg E runs no
second production solve, so leg D's solution error is still reported for the
harness control's arm alone; to divide leg D in the injection arm, run the
member a second time with KV_IFC_INJECT=1, which forces the closure's
tangential weights to injection on legs A, B and D.  KV_MS_MZ pins the z mode
the rung otherwise selects.

The family is identified before anything is divided, because every number
this script prints is a ratio of two logs and is meaningless unless they are
the same deck on refined meshes.  REFUSED: a log with no mesh line or two
different ones; two consecutive logs of one mesh; a step whose refined
directions do not share one ratio, or no direction refined at every step; logs
not given coarsest first; logs that do not share one z mode (the manufactured
fields differ); and interface-row cell counts that do not rise by the spacing
ratio raised to the number of refined tangential directions (x, y) at each
step -- the two- and three-seam wall vehicles, for instance, share mz = 5 and
would otherwise divide with their `control z3` rows belonging to different
zones.  A two-dimensional family (dy unchanged) and a family refined in z
alone (counts unchanged) are admitted.

Usage:
    interface_order.py <coarsest.log> ... <finest.log> [--record --out DIR]

A leg or band that not every log carries is skipped; a log carrying only the
two original bands is named, and those bands are divided as before.  With
--record the table is printed as without it and the measurement record
<DIR>/interface-order.json (warmx-table/1, kernel table_order.order_table) is
written; the logs are bound by their digests, named relative to the longest
common directory of their real paths (<root>).  A refusal prints REFUSED and
exits 2, or 1 with --record (nothing written).
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
POSTPROCESS = os.path.normpath(os.path.join(HERE, "..", "..", "postprocess", "scripts"))
if POSTPROCESS not in sys.path:
    sys.path.insert(0, POSTPROCESS)
import table_order as TO  # noqa: E402

TR, RID = TO.TR, TO.RID


def _parser():
    ap = argparse.ArgumentParser(
        prog="interface_order.py", allow_abbrev=False, description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("logs", nargs="+",
                    help="two or more test-17 logs, COARSEST FIRST")
    ap.add_argument("--record", action="store_true",
                    help="write the measurement record <out>/interface-order.json")
    ap.add_argument("--out", metavar="DIR",
                    help="the output directory of --record")
    return ap


def _table(logs, readings, h, q, axis):
    """Print the text table; the number of bands divided."""
    d = readings
    nif = [x["bands"].get(("A", "interface"), (0.0, 0))[1] for x in d]
    if all(n > 0 for n in nif):
        factors = list(dict.fromkeys("%.3g**%d" % (h[i] / h[i + 1], q[i])
                                     for i in range(len(q))))
        print("family: interface-row cells %s, a factor %s per step"
              % (nif, ", ".join(factors)))
        if not any(q):
            print("NOTE: the interface band does not grow between these logs."
                  " A tangentially refined family's does (by the ratio on a"
                  " two-dimensional member, by its square on a"
                  " three-dimensional one), so these are either one mesh"
                  " twice or a family refined in z alone.")
    older = [p for p, x in zip(logs, d) if not x["banded"]]
    if older and any(x["banded"] for x in d):
        print("NOTE: log(s) written before the banding, carrying the two "
              "original bands alone: %s" % ", ".join(older))
    mzs = sorted(set(x["mz"] for x in d if x["mz"] is not None))
    print("logs (coarsest first): %s" % ", ".join(logs))
    print("spacing h = %s (m): %s   z mode mz = %s   field margin %s"
          % (axis, ", ".join("%.5g" % v for v in h),
             mzs[0] if mzs else "not stated", d[0]["margin"] or "not stated"))
    hdr = "leg  band            " + "".join("%13s" % ("mesh%d" % i)
                                           for i in range(len(d)))
    hdr += "".join("%9s" % ("p%d/%d" % (i, i + 1)) for i in range(len(d) - 1))
    if len(d) > 2:
        hdr += "      lsq"
    print(hdr)
    nrow = 0
    for leg in TO.LEG_ORDER:
        for b in TO.BANDS:
            k = (leg, b)
            if not all(k in x["bands"] for x in d):
                continue
            rms = [x["bands"][k][0] for x in d]
            if d[0]["bands"][k][1] == 0:
                print(" %-4s %-16s empty" % (leg, b))
                continue
            f = TO.order_fit(h, rms)
            line = " %-4s %-16s" % (leg, b) + "".join("%13.5e" % r for r in rms)
            line += "".join("      n/a" if o is None else "%9.3f" % o
                            for o in f["pairs"])
            if len(d) > 2:
                line += "      n/a" if f["fit"] is None else "%9.3f" % f["fit"]
            print(line)
            nrow += 1
    return nrow


def _record(args, argv):
    """Form and write the measurement record; the exit status."""
    root = os.path.commonpath([os.path.dirname(os.path.realpath(p)) for p in args.logs])
    try:
        command = RID.placeholder_words(
            [os.path.basename(__file__)] + list(argv),
            [(TO.ROOT_WORD, root), (RID.OUT_WORD, args.out)], list(args.logs),
            out_value=args.out)
        rec = TO.order_table(args.logs, root, TR.producer_of(__file__), {})
        rec["command"] = command
        path = TR.write_table(rec, args.out)
    except RID.Unrecordable as exc:
        print("ERROR: %s: %s" % (exc.reason, exc.remedy), file=sys.stderr)
        return 1
    except ValueError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1
    _kept, problems = TR.keep(rec, root, args.out)
    for w in rec["withheld"]:
        print("  withholds %s: %s" % (w["what"], w["reason"]))
    print("wrote %s" % path)
    for p in problems:
        print("ERROR: %s" % p, file=sys.stderr)
    return 1 if problems else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    ap = _parser()
    args = ap.parse_args(argv)
    if args.record and not args.out:
        ap.error("--record writes <out>/interface-order.json: name the directory with --out")
    if args.out and not args.record:
        ap.error("--out names the directory of --record: add --record, or omit --out")
    refused = 1 if args.record else 2
    try:
        readings, h, q, axis = TO.read_family(args.logs)
    except ValueError as exc:
        print("REFUSED: %s" % exc)
        return refused
    if _table(args.logs, readings, h, q, axis) == 0:
        print("REFUSED: no band is carried by every log: divide logs of one deck family")
        return refused
    if args.record:
        return _record(args, argv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
