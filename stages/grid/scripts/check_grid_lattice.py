#!/usr/bin/env python3
"""Check the periodic node lattice of a built terrain grid.dat (issue #384).

On a periodic lateral direction the two boundary NODE rows of the terrain array
``zb`` are ONE row of the node lattice -- node ``Nx+1`` is node 1 in x, node
``Ny+1`` is node 1 in y -- and the written ``grid.dat`` IS the geometry the run
integrates: ``grid_metrics.f metrics3()`` applies no correction and carries no
tolerance, so it refuses the mesh on ANY difference there.  The deck checkers
see only the decks; this one reads the BUILT mesh, so an archived ``grid.dat``
can be cleared (or condemned) before a batch job is queued.

What it does:
  * reads the mesh as the solver does (``grid_io.read_mesh`` at ``i_grid 2``:
    ``Nx``/``Ny``/``Nz`` from its header record, of either generation; a file
    without one, or of the Cartesian size, is refused);
  * measures ``max_j |zb(1,j) - zb(Nx+1,j)|`` and ``max_i |zb(i,1) -
    zb(i,Ny+1)|`` with their argmax locations;
  * with a solver deck (``warmx.inp`` beside the mesh, or ``--deck PATH``)
    reports a nonzero residual on a direction the deck wraps (``iubc_x1`` /
    ``iubc_x2`` / ``iubc_y1`` / ``iubc_y2`` = 5) as an ERROR -- the run would
    stop -- and one on a direction the deck does not wrap as an advisory;
  * with no deck, reports both residuals as advisories, stating what a periodic
    wrap in each direction would carry.

The repair is at GENERATION, never at run time: the ``grid.inp`` key
``i_periodic_x 1`` sets the two x boundary node columns to their mean; in y,
``i_periodic_y 1`` sets the two boundary node rows to their mean (a terrain
draped in y) and ``i_y_uniform 1`` extrudes one terrain profile across y (a
y-uniform terrain; elevation data set only).  ``check_grid_inp.py`` requires the
matching key for a wrapped deck (issue #863: the y remediation names both).

Exit status: 0 if no errors (advisories allowed), 1 if any error, 2 on usage or
I/O error.

Usage:
    python3 check_grid_lattice.py [grid.dat] [--deck warmx.inp]
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
POSTPROCESS = os.path.normpath(os.path.join(HERE, "..", "..", "postprocess",
                                            "scripts"))
sys.path.insert(0, POSTPROCESS)

import grid_io                                             # noqa: E402


def deck_value(path, key):
    """The last reachable value of `key` in a warmx.inp (blank line ends it)."""
    out = None
    try:
        fh = open(path, errors="replace")
    except OSError:
        return None
    with fh:
        for line in fh:
            if not line.strip():
                break                      # param_reader.f stops here
            tok = line.split()
            if tok and tok[0].lower() == key.lower() and len(tok) > 1:
                out = tok[1]
    return out


def wraps(deck, keys):
    """The subset of `keys` the deck sets to 5 (the periodic lateral code)."""
    hit = []
    for k in keys:
        v = deck_value(deck, k)
        if v is None:
            continue
        try:
            if int(float(v)) == 5:
                hit.append(k)
        except ValueError:
            pass
    return hit


def boundary_rows(zb):
    """Return (x_pairs, y_pairs) of the boundary rows of zb (zb[j, i] of
    grid_io.Mesh), 1-based as in the Fortran: (j, zb(1,j), zb(Nx+1,j)) and
    (i, zb(i,1), zb(i,Ny+1))."""
    xp = [(j + 1, float(r[0]), float(r[-1])) for j, r in enumerate(zb)]
    yp = [(i + 1, float(a), float(b)) for i, (a, b) in
          enumerate(zip(zb[0], zb[-1]))]
    return xp, yp


def worst(pairs):
    """(argmax index, residual, a, b) over |a - b|, 0 when every pair agrees."""
    best = (pairs[0][0], 0.0, pairs[0][1], pairs[0][2])
    for idx, a, b in pairs:
        d = abs(a - b)
        if d > best[1]:
            best = (idx, d, a, b)
    return best


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("grid", nargs="?", default="grid.dat")
    ap.add_argument("--deck", default=None,
                    help="solver deck (default: warmx.inp beside the mesh)")
    args = ap.parse_args(argv)

    path = args.grid
    if not os.path.isfile(path):
        sys.stderr.write("check_grid_lattice: no such mesh: %s\n" % path)
        return 2
    try:
        mesh = grid_io.read_mesh(path, i_grid=2)
    except grid_io.GridFileError as e:
        sys.stderr.write("check_grid_lattice: %s\n" % e)
        return 2

    xp, yp = boundary_rows(mesh.zb)
    jx, dx, xa, xb = worst(xp)
    iy, dy, ya, yb = worst(yp)

    deck = args.deck
    if deck is None:
        cand = os.path.join(os.path.dirname(os.path.abspath(path)),
                            "warmx.inp")
        deck = cand if os.path.isfile(cand) else None

    errors, infos = [], []
    print("== grid.dat periodic-lattice check: %s ==" % path)
    print("   header generation %d, Nx %d Ny %d Nz %d"
          % (mesh.generation, mesh.nx, mesh.ny, mesh.nz))
    print("   x wrap: max_j |zb(1,j) - zb(Nx+1,j)| = %.6e m at j = %d "
          "(heights %.6e, %.6e)" % (dx, jx, xa, xb))
    print("   y wrap: max_i |zb(i,1) - zb(i,Ny+1)| = %.6e m at i = %d "
          "(heights %.6e, %.6e)" % (dy, iy, ya, yb))

    for ax, res, keys, gen_key in (("x", dx, ("iubc_x1", "iubc_x2"),
                                    "grid.inp i_periodic_x 1"),
                                   ("y", dy, ("iubc_y1", "iubc_y2"),
                                    "grid.inp i_periodic_y 1 (a terrain "
                                    "draped in y) or, over an elevation "
                                    "data set, i_y_uniform 1")):
        wrapped = wraps(deck, keys) if deck else None
        if res == 0.0:
            infos.append("%s: the two boundary node rows are bitwise equal -- "
                         "an exact periodic lattice." % ax)
        elif wrapped:
            errors.append("%s: the mesh carries %.6e m of residual while %s "
                          "wraps %s (%s = 5), so metrics3 REFUSES it -- the "
                          "written grid.dat is the geometry the run "
                          "integrates and no correction is applied (issue "
                          "#384). Regenerate with %s."
                          % (ax, res, deck, ax, "/".join(wrapped), gen_key))
        elif deck:
            infos.append("%s: %.6e m of residual, but %s does not wrap %s, so "
                          "the lattice is not required; the residual is what a "
                          "periodic %s would carry." % (ax, res, deck, ax, ax))
        else:
            infos.append("%s: %.6e m of residual and no solver deck was found "
                         "to cross-check; a deck that wraps %s needs %s."
                         % (ax, res, ax, gen_key))

    for e in errors:
        print("  ERROR  : %s" % e)
    for i in infos:
        print("  INFO   : %s" % i)
    print("result: %s (%d error%s)"
          % ("FAIL" if errors else "PASS", len(errors),
             "" if len(errors) == 1 else "s"))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
