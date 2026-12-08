#!/usr/bin/env python3
"""Check that grid dimensions Nx/Ny/Nz match between grid.inp and warmx.inp.

Nx, Ny, and Nz must be identical in grid.inp and warmx.inp. A mismatch
produces grid-size errors or a silently wrong run, so this invariant is
verified before the grid is generated and before the solver is launched.

The same two files also settle a second invariant the schema cannot: a SLICE
COORDINATE must lie on the mesh. `slice_request.f slc_resolve()` resolves
each `slc_xy_z<n>` / `slc_xz_y<n>` / `slc_yz_x<n>` request to the nearest
interior cell centre and stops the run with `Error: bad value for slc_..` when
the request lies ABOVE the last interior centre of its axis or below its lower
face; a request between that face and the first centre takes the first
interior cell. The schema has no
mesh, so it cannot see this; here the mesh is in hand. `grid_generation`
centres an axis on zero when only its span (`xL`, `yL`, `zL`) is stated, so `slc_xz_y 1.0e4` on a
`yL 2.0e4` mesh is outside the mesh and not at its edge -- the case that cost a
compute-node launch in issue #431.

Usage:
    check_dims.py [grid.inp warmx.inp]

With no arguments, defaults to ./grid.inp and ./warmx.inp.

Input-file format (both files): each line is "keyword value [description]",
whitespace-separated. Keywords begin in column 1 and are case-insensitive.
A line with '#' in column 1 is a comment.

Exit status:
    0  Nx, Ny, and Nz are present in both files, all three match, and every
       slice coordinate lies on the mesh (or could not be placed, which is
       reported as a note, never as a failure).
    1  any dimension is missing, unreadable, or mismatched, or a slice
       coordinate lies off the mesh.
"""

import os
import sys

DIMS = ("Nx", "Ny", "Nz")
AXIS = {"Nx": "x", "Ny": "y", "Nz": "z"}


def dim_from_points(run_dir, d):
    """Authoritative built-grid count for dim d (Nx/Ny/Nz), read from the grid's
    <axis>_points.out (which lists count+1 vertices). Used when grid.inp
    legitimately OMITS the count because grid_generation COMPUTES it.
    Returns int (cells) or None if the file is absent/unreadable."""
    path = os.path.join(run_dir or ".", "%s_points.out" % AXIS[d])
    if not os.path.isfile(path):
        return None
    n = 0
    try:
        with open(path) as fh:
            for line in fh:
                s = line.strip()
                if s and not s.startswith("#") and s.split()[0].lstrip("-").isdigit():
                    n += 1
    except OSError:
        return None
    return n - 1 if n > 1 else None   # vertices -> cells


def parse_inp(path):
    """Read an .inp file and return {lower_keyword: raw_value_string}.

    Comment lines ('#' in column 1) and blank lines are skipped. The first
    whitespace-separated token is the keyword (lower-cased); the second is the
    value. Later occurrences of a keyword overwrite earlier ones.
    """
    values = {}
    with open(path, "r") as fh:
        for line in fh:
            if line.startswith("#"):
                continue
            tokens = line.split()
            if len(tokens) < 2:
                continue
            values[tokens[0].lower()] = tokens[1]
    return values


def read_dims(path, run_dir=None):
    """Return (dims, errors, notes) for one file.

    dims maps each of Nx/Ny/Nz to its integer value or None if missing/bad.
    errors is a list of human-readable problem strings for this file.
    notes records any value recovered from the built grid (*_points.out) because
    the deck omitted it (computed-count mesh) -- not a problem, just provenance.
    """
    dims = {d: None for d in DIMS}
    errors, notes = [], []
    try:
        values = parse_inp(path)
    except OSError as exc:
        return dims, ["cannot read %s: %s" % (path, exc)], notes
    if run_dir is None:
        run_dir = os.path.dirname(os.path.abspath(path))
    for d in DIMS:
        raw = values.get(d.lower())
        if raw is not None:
            try:
                dims[d] = int(raw)
            except ValueError:
                errors.append("%s: %s is not an integer (got %r)" % (path, d, raw))
            continue
        # Not in the deck. grid_generation COMPUTES a count whenever the count keyword
        # is absent (any axis; sf*_max is only the stretch ceiling -- issue #195).
        # The built grid's <axis>_points.out is then authoritative -- use it
        # instead of failing.
        g = dim_from_points(run_dir, d)
        if g is not None:
            dims[d] = g
            notes.append("%s: %s absent from deck (computed-count mesh); using %d from "
                         "%s_points.out" % (path, d, g, AXIS[d]))
        else:
            errors.append("%s: missing %s (and no %s_points.out fallback present)"
                          % (path, d, AXIS[d]))
    return dims, errors, notes


def fmt(value):
    return "-" if value is None else str(value)


# --- slice coordinates ------------------------------------------------------
# One request family per axis: the deck key base, the count and the mesh
# extent keys.
SLICE = {
    "x": ("slc_yz_x", "Nx", ("x0", "x1", "xL")),
    "y": ("slc_xz_y", "Ny", ("y0", "y1", "yL")),
    "z": ("slc_xy_z", "Nz", ("z0", "z1", "zL")),
}


def zone_keys(axis):
    """The keys of grid.inp that lay out the zones of one axis: the spacings
    d<a>0 .. d<a>7, the transitions <a>_trans1 .. <a>_trans4 and the
    directions i_sd<a>1 .. i_sd<a>6.  An axis whose mesh deck states none of
    them is one uniform zone of its extent; one that states any may be
    stretched (one zone of a computed count with its two end spacings stated
    is), so it is not placed from the extent alone."""
    return (["d%s%d" % (axis, k) for k in range(8)] +
            ["%s_trans%d" % (axis, k) for k in range(1, 5)] +
            ["i_sd%s%d" % (axis, k) for k in range(1, 7)])


def slice_requests(path, base):
    """Every stated value of one request family, as [(key, float)].

    Both deck spellings param_reader.f accepts are read: the per-element
    `<base><n>` records and the plural `<base>s v1 v2 ...` list.  A request of
    -9999 is the unset sentinel and is not a request.
    """
    out = []
    try:
        with open(path, "r") as fh:
            lines = fh.readlines()
    except OSError:
        return out
    for line in lines:
        if line.startswith("#"):
            continue
        tok = line.split()
        if not tok:
            continue
        key = tok[0].lower()
        vals = []
        if key.startswith(base) and key[len(base):].isdigit():
            vals = tok[1:2]
        elif key == base + "s":
            vals = tok[1:]
        for v in vals:
            try:
                f = float(v)
            except ValueError:
                break        # a trailing comment word ends the list
            if f > -99998.0:
                out.append((key, f))
    return out


def vertex_list(run_dir, axis, n):
    """The n+1 vertex coordinates of one axis from the built grid's
    <axis>_points.out, or None when the file is absent, malformed or does not
    describe THIS mesh.

    grid_generation writes four columns under a '#' header --
    `k  z  Delta_z  str_fact` (grid_cartesian.f gcrt_points(): i5,3x,1p,2e12.4,0p,f10.5,
    an index above 99999 extending into the blank columns, a real in es12.4e3 where its field
    cannot show it) -- so the
    COORDINATE is the second field and the last field is the stretch ratio,
    which is 1.00000 on a uniform axis and a ramp on a stretched one.  Reading
    the last field judged every request against a stretch factor of about 1
    and refused every positive slice coordinate in every built run directory.

    Each data row must open with its own integer index, ascending from 1, and
    the row count must be exactly n+1 (the vertex list, one more than the
    cell count); anything else is not this mesh's vertex list and the axis is
    not placed from it.
    """
    pts = os.path.join(run_dir or ".", "%s_points.out" % axis)
    if not os.path.isfile(pts):
        return None
    v = []
    try:
        with open(pts) as fh:
            for line in fh:
                if line.startswith("#"):
                    continue
                s = line.split()
                if not s:
                    continue
                if len(s) < 2:
                    return None
                try:
                    idx = int(s[0])
                    x = float(s[1])
                except ValueError:
                    return None
                if idx != len(v) + 1:
                    return None
                v.append(x)
    except OSError:
        return None
    if n is None or len(v) != int(n) + 1 or len(v) < 3:
        return None
    return v


def centre_range(mesh_vals, run_dir, axis, n):
    """(first, last, tol): the first and last interior cell-centre coordinates
    of one axis and the rounding to which the files determine them, or None
    when the mesh cannot be placed from what is on disk.

    An axis whose mesh deck states none of its zone keys (zone_keys()) is one
    uniform zone of its extent: it is placed from the extent keys, to the
    rounding of its coordinates, 4*eps*(span + max(|lo|, |hi|)), the rule of
    every length comparison of grid_generation.  Any other axis is placed from
    the built grid's <axis>_points.out when that is this mesh's vertex list
    (vertex_list()), to the rounding of the listing's five significant
    digits, 5e-5 of its largest coordinate magnitude.  A request within `tol`
    beyond an end is left to slc_resolve() and reg_resolve(), which see the
    exact node lines of grid.dat.
    """
    if n is None or n < 1:
        return None
    _, _, ext = SLICE[axis]
    if not any(k in mesh_vals for k in zone_keys(axis)):
        a = {k: mesh_vals.get(k.lower()) for k in ext}
        try:
            lo, hi, span = (None if a[k] is None else float(a[k]) for k in ext)
        except ValueError:
            lo = hi = span = None
        if lo is None and hi is None and span is not None:
            lo = -0.5 * span                  # grid_generation centres the axis
        if lo is not None and hi is None and span is not None:
            hi = lo + span
        if lo is None and hi is not None and span is not None:
            lo = hi - span
        if lo is not None and hi is not None:
            d = (hi - lo) / float(n)
            tol = 4.0 * sys.float_info.epsilon * (hi - lo + max(abs(lo), abs(hi)))
            return lo + 0.5 * d, hi - 0.5 * d, tol
    v = vertex_list(run_dir, axis, n)
    if v is None:
        return None
    tol = 5e-5 * max(abs(x) for x in (v[0], v[1], v[-2], v[-1]))
    return 0.5 * (v[0] + v[1]), 0.5 * (v[-2] + v[-1]), tol


def check_slices(mesh_path, warmx_path, dims):
    """(errors, notes) for every slice request of warmx.inp against the mesh."""
    errors, notes = [], []
    try:
        mesh_vals = parse_inp(mesh_path)
    except OSError:
        return errors, notes
    run_dir = os.path.dirname(os.path.abspath(mesh_path))
    for axis, (base, dim, _ext) in sorted(SLICE.items()):
        req = slice_requests(warmx_path, base)
        if not req:
            continue
        rng = centre_range(mesh_vals, run_dir, axis, dims.get(dim))
        if rng is None:
            notes.append("%s: %s not checked -- the %s axis may be stretched "
                         "(grid.inp states a zone key of it) or its extent is "
                         "not stated, and no USABLE %s_points.out "
                         "is here (the built vertex list: a '#' header then "
                         "%d rows of `index coordinate spacing stretch`)"
                         % (warmx_path, base, axis, axis,
                            (dims.get(dim) or 0) + 1))
            continue
        first, last, tol = rng
        for key, val in req:
            if val > last + tol:
                errors.append(
                    "%s: %s = %g is off the mesh -- the last interior %s cell "
                    "centre is %g (the axis spans %g to %g); the solver refuses "
                    "it with 'Error: bad value for %s'"
                    % (warmx_path, key, val, axis, last, first, last, base))
            elif val < first:
                notes.append(
                    "%s: %s = %g is below the first interior %s cell centre %g; "
                    "slice_request.f slc_resolve() places a request at or "
                    "above the axis's lower face in the first interior cell "
                    "and refuses one below it ('Error: bad value for %s'); "
                    "validate_deck.py holds the request to the axis's extent"
                    % (warmx_path, key, val, axis, first, base))
    return errors, notes


def main():
    args = sys.argv[1:]
    if args in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    if len(args) == 0:
        mesh_path, warmx_path = "grid.inp", "warmx.inp"
    elif len(args) == 2:
        mesh_path, warmx_path = args
    else:
        print("usage: check_dims.py [grid.inp warmx.inp]", file=sys.stderr)
        return 1

    mesh_dims, mesh_errs, mesh_notes = read_dims(mesh_path)
    warmx_dims, warmx_errs, warmx_notes = read_dims(warmx_path)
    errors = mesh_errs + warmx_errs
    for note in mesh_notes + warmx_notes:
        print("note: %s" % note)

    # Build the comparison table.
    header = "%-6s %14s %14s %8s" % ("dim", mesh_path, warmx_path, "match")
    print(header)
    print("-" * len(header))
    for d in DIMS:
        m, c = mesh_dims[d], warmx_dims[d]
        if m is None or c is None:
            match = "?"
        elif m == c:
            match = "yes"
        else:
            match = "NO"
            errors.append(
                "%s mismatch: %s=%d vs %s=%d" % (d, mesh_path, m, warmx_path, c)
            )
        print("%-6s %14s %14s %8s" % (d, fmt(m), fmt(c), match))

    slc_errs, slc_notes = check_slices(mesh_path, warmx_path, warmx_dims)
    for note in slc_notes:
        print("note: %s" % note)
    errors += slc_errs

    if errors:
        print("", file=sys.stderr)
        print("FAIL: Nx/Ny/Nz must match between the two files, and every "
              "slice coordinate must lie on the mesh.", file=sys.stderr)
        for err in errors:
            print("  - %s" % err, file=sys.stderr)
        return 1

    print("\nOK: Nx/Ny/Nz match in both files; every slice coordinate is on "
          "the mesh.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
