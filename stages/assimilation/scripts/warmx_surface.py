#!/usr/bin/env python3
"""warmx_surface.py -- the format authority for boundary.surface (version 1).

Canonical surface-forcing frame file for WARM-X: time-dependent surface
fields on the model's interior horizontal cell centers, imposed at the
lower boundary by iubc_z1=11.  Design record: GitHub issue #41; channel
extension (dz/p): issue #47; terrain grids: issue #45.

Every converter and generator writes THROUGH this module (write_surface),
and every pre-run check reads through it (read_surface / validate).  The
byte layout and validation ladder here are the single Python-side source
of truth, mirrored by the Fortran reader sfc_frames.f.

Channels (the `fields` line, ordered): `w` surface vertical velocity
[m/s]; `dz` surface vertical displacement [m] (mutually exclusive with
`w`; the solver evaluates its exact interval derivative as the imposed
velocity); `p` surface pressure perturbation [Pa].  `u`/`v` remain
reserved.  `endstate hold` (permanent coseismic offset) is legal only
when `dz` is carried and applies to the dz block alone; all other blocks
keep the quiescent (identically zero) bookend rule.

Layout (bytes, 1-based; float64 little-native, no record markers):
  1..1024                  ASCII keyword header, space-padded, byte 1024 = '\\n'
  1025..+8*Nx              x_c(1:Nx)  interior cell-center x [m]
       ..+8*Ny             y_c(1:Ny)  interior cell-center y [m]
       ..+8*Nt             t(1:Nt)    absolute model time [s], strictly increasing
  frame k at 1024 + 8*(Nx+Ny+Nt) + (k-1)*8*nfields*Nx*Ny
      nfields blocks in declared order; each block Nx*Ny float64, i (x) fastest.

Header grammar (strict; '#' lines are unparsed provenance comments):
  warmx-boundary-surface version 1
  fields w | dz | p | w p | dz p
  nx <Nx> ny <Ny> nt <Nt>
  grid cartesian | terrain
  units si
  t_range <t1> <tNt>
  endstate quiescent | hold

`grid cartesian` pairs with i_grid=1 decks and `grid terrain` with
i_grid=2 decks (the fields ride the static zb(i,j) terrain surface; the
horizontal cell centers are the same physical Cartesian centers, so the
coordinate blocks are unchanged).

CLI:
  warmx_surface.py validate <file> --grid <grid.dat> [--nx N --ny N --i-grid 1]
  warmx_surface.py info <file>

Requires numpy (a python3 >= 3.9: the site file's WARMX_PYTHON).
"""

import argparse
import os
import sys

import numpy as np

# The grid.dat header is detected by ONE authority (issue #314); this module
# reads a mesh only to recover its cell centers, so it imports that reader
# rather than carrying a second copy of the record layout.
_PP = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "..", "..", "postprocess", "scripts"))
if _PP not in sys.path:
    sys.path.insert(0, _PP)
import grid_io  # noqa: E402

MAGIC = "warmx-boundary-surface"
VERSION = 1
HEADER_BYTES = 1024
FIELD_VOCABULARY = ("w", "u", "v", "dz", "p")   # registered names
ACTIVE_FIELDS = ("w", "dz", "p")                # carried by an injection arm
RESERVED_FIELDS = ("u", "v")
GRID_CLASSES = ("cartesian", "terrain")         # 'uniform' reserved
COORD_RTOL_FRAC = 1.0e-4    # per-point tolerance, x local cell spacing
TRANGE_RTOL = 1.0e-6


class SurfaceFormatError(ValueError):
    """Any violation of the boundary.surface v1 contract."""


def _check_field_list(fields):
    fields = tuple(fields)
    if not fields:
        raise SurfaceFormatError("empty field list")
    if len(set(fields)) != len(fields):
        raise SurfaceFormatError("duplicate field names in %r" % (fields,))
    for name in fields:
        if name in RESERVED_FIELDS:
            raise SurfaceFormatError(
                "field %r is reserved (not yet carried by any injection arm)"
                % name)
        if name not in ACTIVE_FIELDS:
            raise SurfaceFormatError(
                "unknown field %r (vocabulary: w | dz | p; u/v reserved)"
                % name)
    if "w" in fields and "dz" in fields:
        raise SurfaceFormatError(
            "w and dz are mutually exclusive (two sources for the same "
            "surface motion)")
    return fields


# ----------------------------------------------------------------------
# grid.dat -> interior cell centers (i_grid=1 and i_grid=2 layouts)
# ----------------------------------------------------------------------

def read_grid_centers(grid_path, nx, ny, i_grid=1):
    """Return (x_c, y_c): interior cell centers from a mesh grid.dat.

    The file opens with its header record, then (Nx+1) + (Ny+1) + (Nz+1)
    float64 node coordinates; i_grid=2 (terrain-following) appends the
    (Nx+1)*(Ny+1) float64 zb terrain-elevation block after the z node
    line, so the centers come from the same x/y lines on either class.
    Centers: x_c(i) = 0.5*(xg(i)+xg(i+1)), interior only.

    The mesh is read through the shared reader grid_io.read_mesh(), as
    check_grid.f check_grid() reads it: the header record is required and
    states the counts; the file holds the size of the stated class or one
    byte more; the payload is read in the host byte order.  Nx, Ny that
    differ from the header's, and an i_grid that names no class, are
    refused.
    """
    try:
        mesh = grid_io.read_mesh(grid_path, i_grid=i_grid)
    except grid_io.GridFileError as ex:
        raise SurfaceFormatError(str(ex))
    if (mesh.nx, mesh.ny) != (nx, ny):
        raise SurfaceFormatError(
            "%s: the header states Nx, Ny = %d, %d, the deck %d, %d"
            % (grid_path, mesh.nx, mesh.ny, nx, ny))
    x_c = 0.5 * (mesh.x[:-1] + mesh.x[1:])
    y_c = 0.5 * (mesh.y[:-1] + mesh.y[1:])
    return np.asarray(x_c, dtype="<f8"), np.asarray(y_c, dtype="<f8")


# ----------------------------------------------------------------------
# writer
# ----------------------------------------------------------------------

def _build_header(nx, ny, nt, t, provenance, fields, grid, endstate):
    lines = [
        "%s version %d" % (MAGIC, VERSION),
        "fields %s" % " ".join(fields),
        "nx %d ny %d nt %d" % (nx, ny, nt),
        "grid %s" % grid,
        "units si",
        "t_range %.17g %.17g" % (t[0], t[-1]),
        "endstate %s" % endstate,
    ]
    for note in provenance or []:
        lines.append("# " + str(note).replace("\n", " "))
    text = "\n".join(lines) + "\n"
    if len(text) > HEADER_BYTES - 1:
        raise SurfaceFormatError(
            "header %d bytes exceeds the fixed %d-byte block "
            "(trim provenance comments)" % (len(text), HEADER_BYTES))
    return text.encode("ascii") + b" " * (HEADER_BYTES - 1 - len(text)) + b"\n"


def write_surface(path, x_c, y_c, t, w, grid_path=None, provenance=None,
                  bookend=True, fields=("w",), grid="cartesian",
                  endstate="quiescent", i_grid=None):
    """Write a v1 boundary.surface file and round-trip re-validate it.

    x_c, y_c : interior cell centers [m]; if grid_path is given they are
               cross-checked against (or, when None, derived from) grid.dat.
    t        : absolute model times [s], strictly increasing, shape (Nt,)
    w        : the field frames.  Either a single (Nt, Ny, Nx) array (the
               sole declared field) or a dict {name: (Nt, Ny, Nx)} covering
               exactly the declared `fields`.
    fields   : ordered field declaration, a subset of (w | dz) and p.
    grid     : 'cartesian' (i_grid=1 decks) or 'terrain' (i_grid=2 decks).
    endstate : 'quiescent', or 'hold' (dz files only -- the terminal dz
               frame is the permanent offset).
    bookend  : prepend/append bookend frames when the terminal frames do
               not already satisfy the endstate rule (zero frames; under
               'hold' the appended frame repeats the final dz block).
    i_grid   : grid.dat layout for grid_path (defaults to 1 for
               'cartesian', 2 for 'terrain').
    """
    fields = _check_field_list(fields)
    if grid not in GRID_CLASSES:
        raise SurfaceFormatError(
            "grid must be one of %r ('uniform' is a reserved later arm)"
            % (GRID_CLASSES,))
    if endstate not in ("quiescent", "hold"):
        raise SurfaceFormatError("endstate must be 'quiescent' or 'hold'")
    if endstate == "hold" and "dz" not in fields:
        raise SurfaceFormatError("'endstate hold' is legal only with dz")

    t = np.asarray(t, dtype="<f8").ravel()
    if isinstance(w, dict):
        data = {k: np.asarray(v, dtype="<f8") for k, v in w.items()}
        if set(data) != set(fields):
            raise SurfaceFormatError(
                "field dict keys %r do not match declared fields %r"
                % (sorted(data), fields))
    else:
        if len(fields) != 1:
            raise SurfaceFormatError(
                "a plain frame array declares exactly one field; pass a "
                "dict for multi-field files")
        data = {fields[0]: np.asarray(w, dtype="<f8")}
    shape = None
    for name in fields:
        a = data[name]
        if a.ndim != 3 or a.shape[0] != t.size:
            raise SurfaceFormatError(
                "%s must have shape (Nt, Ny, Nx) with Nt=len(t); got %r "
                "vs Nt=%d" % (name, a.shape, t.size))
        if shape is None:
            shape = a.shape
        elif a.shape != shape:
            raise SurfaceFormatError(
                "field shapes disagree: %r vs %r" % (a.shape, shape))
    ny, nx = shape[1], shape[2]

    if grid_path is not None:
        gi = i_grid if i_grid is not None else (2 if grid == "terrain" else 1)
        gx, gy = read_grid_centers(grid_path, nx, ny, i_grid=gi)
        if x_c is None:
            x_c, y_c = gx, gy
        else:
            _check_coords(np.asarray(x_c), gx, "x (writer vs grid.dat)")
            _check_coords(np.asarray(y_c), gy, "y (writer vs grid.dat)")
    if x_c is None or y_c is None:
        raise SurfaceFormatError("need x_c/y_c or grid_path")
    x_c = np.asarray(x_c, dtype="<f8").ravel()
    y_c = np.asarray(y_c, dtype="<f8").ravel()
    if x_c.size != nx or y_c.size != ny:
        raise SurfaceFormatError(
            "coordinate sizes (%d,%d) do not match the frames (%d,%d)"
            % (x_c.size, y_c.size, nx, ny))

    if bookend:
        t, data = _apply_bookends(t, data, fields, endstate)
    if t.size < 2:
        raise SurfaceFormatError("nt must be >= 2 after bookending")
    if np.any(np.diff(t) <= 0.0):
        raise SurfaceFormatError("frame times must be strictly increasing")
    for name in fields:
        a = data[name]
        if not np.all(np.isfinite(a)):
            raise SurfaceFormatError("non-finite values in %s frames" % name)
        if np.any(a[0] != 0.0):
            raise SurfaceFormatError(
                "bookend rule: the first %s frame must be identically zero "
                "(pass bookend=True to add bookends)" % name)
        if np.any(a[-1] != 0.0) and not (endstate == "hold" and name == "dz"):
            raise SurfaceFormatError(
                "bookend rule: the last %s frame must be identically zero "
                "under 'endstate %s'" % (name, endstate))

    header = _build_header(nx, ny, t.size, t, provenance, fields, grid,
                           endstate)
    with open(path, "wb") as fh:
        fh.write(header)
        fh.write(x_c.tobytes())
        fh.write(y_c.tobytes())
        fh.write(t.tobytes())
        # frame-major, declared block order, i fastest == C order of (Ny, Nx)
        for k in range(t.size):
            for name in fields:
                fh.write(np.ascontiguousarray(data[name][k],
                                              dtype="<f8").tobytes())

    # round-trip self-check: the writer never declares success unvalidated
    read_surface(path, expect_nx=nx, expect_ny=ny,
                 grid_centers=(x_c, y_c))
    return path


def _apply_bookends(t, data, fields, endstate):
    pre = any(np.any(data[n][0] != 0.0) for n in fields)
    post = any(np.any(data[n][-1] != 0.0)
               and not (endstate == "hold" and n == "dz") for n in fields)
    if not (pre or post):
        return t, data
    ts = [t]
    out = {n: [data[n]] for n in fields}
    if pre:
        dt0 = t[1] - t[0] if t.size > 1 else 1.0
        ts.insert(0, np.array([t[0] - dt0]))
        for n in fields:
            out[n].insert(0, np.zeros_like(data[n][0])[None, :, :])
    if post:
        dt1 = t[-1] - t[-2] if t.size > 1 else 1.0
        ts.append(np.array([t[-1] + dt1]))
        for n in fields:
            if endstate == "hold" and n == "dz":
                out[n].append(data[n][-1][None, :, :].copy())
            else:
                out[n].append(np.zeros_like(data[n][0])[None, :, :])
    t2 = np.concatenate(ts)
    return t2, {n: np.concatenate(out[n], axis=0) for n in fields}


# ----------------------------------------------------------------------
# reader / validator
# ----------------------------------------------------------------------

def _check_coords(got, ref, label):
    got = np.asarray(got, dtype=float).ravel()
    ref = np.asarray(ref, dtype=float).ravel()
    if got.size != ref.size:
        raise SurfaceFormatError(
            "%s: %d points vs %d expected" % (label, got.size, ref.size))
    if ref.size == 1:
        spacing = np.array([max(abs(ref[0]), 1.0)])
    else:
        d = np.abs(np.diff(ref))
        spacing = np.concatenate([d[:1], np.maximum(d[:-1], d[1:]), d[-1:]]) \
            if ref.size > 2 else np.repeat(d[:1], 2)
    bad = np.abs(got - ref) > COORD_RTOL_FRAC * spacing
    if np.any(bad):
        i = int(np.argmax(bad))
        raise SurfaceFormatError(
            "%s mismatch at index %d: file %.10g vs model %.10g "
            "(tol %.3g)" % (label, i + 1, got[i], ref[i],
                            COORD_RTOL_FRAC * spacing[i]))


def _parse_header(block, path):
    if len(block) != HEADER_BYTES:
        raise SurfaceFormatError("%s: truncated header" % path)
    if block[-1:] != b"\n":
        raise SurfaceFormatError("%s: header byte 1024 must be newline" % path)
    try:
        text = block.decode("ascii")
    except UnicodeDecodeError:
        raise SurfaceFormatError("%s: header is not ASCII" % path)
    kv = {}
    for ln, line in enumerate(text.split("\n"), start=1):
        line = line.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        tok = line.split()
        if ln == 1 or not kv:
            if tok[0] != MAGIC or len(tok) != 3 or tok[1] != "version":
                raise SurfaceFormatError(
                    "%s: line 1 is not '%s version N'" % (path, MAGIC))
            kv["version"] = tok[2]
            continue
        key = tok[0]
        if key == "nx":
            if "nx" in kv:
                raise SurfaceFormatError("%s: duplicate dims line" % path)
            if len(tok) != 6 or tok[2] != "ny" or tok[4] != "nt":
                raise SurfaceFormatError(
                    "%s: dims line must be 'nx N ny N nt N'" % path)
            kv["nx"], kv["ny"], kv["nt"] = tok[1], tok[3], tok[5]
        elif key in ("fields", "grid", "units", "endstate", "t_range"):
            if key in kv:
                raise SurfaceFormatError("%s: duplicate '%s'" % (path, key))
            kv[key] = tok[1:]
        else:
            raise SurfaceFormatError(
                "%s: unknown header keyword '%s' (strict v1 grammar)"
                % (path, key))
    return kv


def read_surface(path, expect_nx=None, expect_ny=None, grid_centers=None,
                 frames="all", expect_grid=None):
    """Read + fully validate a boundary.surface file.

    Returns dict: fields, grid, endstate, nx, ny, nt, x_c, y_c, t, and one
    (Nt,Ny,Nx) float64 array per declared field under its name (omitted
    when frames='none').  Runs the full validation ladder; raises
    SurfaceFormatError.
    """
    with open(path, "rb") as fh:
        head = fh.read(HEADER_BYTES)
        kv = _parse_header(head, path)

        if kv.get("version") != str(VERSION):
            raise SurfaceFormatError(
                "%s: unsupported version %r" % (path, kv.get("version")))
        for key in ("fields", "grid", "units", "endstate", "t_range",
                    "nx", "ny", "nt"):
            if key not in kv:
                raise SurfaceFormatError("%s: missing '%s'" % (path, key))
        try:
            fields = _check_field_list(kv["fields"])
        except SurfaceFormatError as exc:
            raise SurfaceFormatError("%s: %s" % (path, exc))
        if len(kv["grid"]) != 1 or kv["grid"][0] not in GRID_CLASSES:
            raise SurfaceFormatError(
                "%s: grid must be 'cartesian' or 'terrain' ('uniform' is "
                "a reserved later arm)" % path)
        grid = kv["grid"][0]
        if expect_grid is not None and grid != expect_grid:
            raise SurfaceFormatError(
                "%s: grid '%s' but the deck class needs '%s'"
                % (path, grid, expect_grid))
        if kv["units"] != ["si"]:
            raise SurfaceFormatError("%s: units must be 'si'" % path)
        if kv["endstate"] not in (["quiescent"], ["hold"]):
            raise SurfaceFormatError(
                "%s: endstate must be 'quiescent' or 'hold'" % path)
        endstate = kv["endstate"][0]
        if endstate == "hold" and "dz" not in fields:
            raise SurfaceFormatError(
                "%s: 'endstate hold' is legal only when dz is carried"
                % path)
        try:
            nx, ny, nt = int(kv["nx"]), int(kv["ny"]), int(kv["nt"])
            tr = [float(v) for v in kv["t_range"]]
        except ValueError:
            raise SurfaceFormatError("%s: malformed numeric header field" % path)
        if nx < 1 or ny < 1 or nt < 2 or len(tr) != 2:
            raise SurfaceFormatError(
                "%s: bad dims nx=%d ny=%d nt=%d (nt>=2 required)"
                % (path, nx, ny, nt))
        if expect_nx is not None and nx != expect_nx:
            raise SurfaceFormatError(
                "%s: nx=%d but deck Nx=%d" % (path, nx, expect_nx))
        if expect_ny is not None and ny != expect_ny:
            raise SurfaceFormatError(
                "%s: ny=%d but deck Ny=%d" % (path, ny, expect_ny))

        nfields = len(fields)
        expected = (HEADER_BYTES + 8 * (nx + ny + nt)
                    + nt * nfields * 8 * nx * ny)
        fh.seek(0, 2)
        size = fh.tell()
        if size not in (expected, expected + 1):
            raise SurfaceFormatError(
                "%s: size %d != expected %d (nx=%d ny=%d nt=%d nfields=%d)"
                % (path, size, expected, nx, ny, nt, nfields))

        fh.seek(HEADER_BYTES)
        x_c = np.frombuffer(fh.read(8 * nx), dtype="<f8")
        y_c = np.frombuffer(fh.read(8 * ny), dtype="<f8")
        t = np.frombuffer(fh.read(8 * nt), dtype="<f8")
        if not (np.all(np.isfinite(x_c)) and np.all(np.isfinite(y_c))
                and np.all(np.isfinite(t))):
            raise SurfaceFormatError(
                "%s: non-finite coordinate/time block values" % path)
        if np.any(np.diff(t) <= 0.0):
            k = int(np.argmax(np.diff(t) <= 0.0))
            raise SurfaceFormatError(
                "%s: frame times not strictly increasing at frame %d"
                % (path, k + 2))
        if (abs(tr[0] - t[0]) > TRANGE_RTOL * max(1.0, abs(t[0]))
                or abs(tr[1] - t[-1]) > TRANGE_RTOL * max(1.0, abs(t[-1]))):
            raise SurfaceFormatError(
                "%s: t_range (%g, %g) disagrees with time block (%g, %g)"
                % (path, tr[0], tr[1], t[0], t[-1]))
        if grid_centers is not None:
            _check_coords(x_c, grid_centers[0], "%s x" % path)
            _check_coords(y_c, grid_centers[1], "%s y" % path)

        out = dict(fields=fields, grid=grid, endstate=endstate,
                   nx=nx, ny=ny, nt=nt,
                   x_c=x_c.copy(), y_c=y_c.copy(), t=t.copy())

        def _bookend_ok(name, frame, which):
            if np.any(frame != 0.0):
                if which == "last" and endstate == "hold" and name == "dz":
                    return
                raise SurfaceFormatError(
                    "%s: bookend rule violated -- the %s %s frame has "
                    "nonzero values" % (path, which, name))

        frame0 = HEADER_BYTES + 8 * (nx + ny + nt)
        if frames == "none":
            for k, which in ((0, "first"), (nt - 1, "last")):
                fh.seek(frame0 + k * nfields * 8 * nx * ny)
                raw = np.frombuffer(fh.read(8 * nx * ny * nfields),
                                    dtype="<f8")
                for nb, name in enumerate(fields):
                    _bookend_ok(name, raw[nb * nx * ny:(nb + 1) * nx * ny],
                                which)
            return out

        arrs = {name: np.empty((nt, ny, nx), dtype="<f8") for name in fields}
        fh.seek(frame0)
        for k in range(nt):
            raw = np.frombuffer(fh.read(8 * nx * ny * nfields), dtype="<f8")
            for nb, name in enumerate(fields):
                arrs[name][k] = raw[nb * nx * ny:(nb + 1) * nx * ny] \
                    .reshape(ny, nx)
        for name in fields:
            a = arrs[name]
            if not np.all(np.isfinite(a)):
                raise SurfaceFormatError(
                    "%s: non-finite %s frame values" % (path, name))
            _bookend_ok(name, a[0], "first")
            _bookend_ok(name, a[-1], "last")
            # advisory (stderr warning, not refusal): missing lateral taper
            peak = np.max(np.abs(a))
            if peak > 0.0 and ny * nx > 1:
                edge = max(np.max(np.abs(a[:, :, 0])),
                           np.max(np.abs(a[:, :, -1])))
                if ny > 1:
                    edge = max(edge, np.max(np.abs(a[:, 0, :])),
                               np.max(np.abs(a[:, -1, :])))
                if edge > 0.01 * peak:
                    sys.stderr.write(
                        "warmx_surface: ADVISORY %s: boundary-adjacent %s "
                        "values reach %.3g of frame peak -- is the lateral "
                        "taper missing?\n" % (path, name, edge / peak))
            out[name] = a
        return out


def interp(data, tt, field=None):
    """Reference stage-time interpolant (the bak_frames_interp bracket/clamp
    logic) -- the values sfc_frames.f must reproduce for the interpolated
    channels (w, p); used by sfc_verify-side tooling.  For dz use
    interp_dz_rate."""
    if field is None:
        field = data["fields"][0]
    t, w = data["t"], data[field]
    if tt <= t[0]:
        return w[0].copy()
    if tt >= t[-1]:
        return w[-1].copy()
    fb = int(np.searchsorted(t, tt, side="right"))
    fa = fb - 1
    wb = (tt - t[fa]) / (t[fb] - t[fa])
    return w[fa] + wb * (w[fb] - w[fa])


def interp_dz_rate(data, tt):
    """Reference dz-channel evaluation: the exact interval derivative of
    the piecewise-linear displacement record (constant within each
    bracket, zero outside it) -- the velocity sfc_frames.f imposes for a
    dz file."""
    t, dz = data["t"], data["dz"]
    if tt <= t[0] or tt >= t[-1]:
        return np.zeros_like(dz[0])
    fb = int(np.searchsorted(t, tt, side="right"))
    fa = fb - 1
    return (dz[fb] - dz[fa]) * (1.0 / (t[fb] - t[fa]))


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate", help="full validation ladder; rc!=0 on FAIL")
    v.add_argument("file")
    v.add_argument("--grid", help="grid.dat to cross-check coordinates")
    v.add_argument("--nx", type=int, help="deck Nx")
    v.add_argument("--ny", type=int, help="deck Ny")
    v.add_argument("--i-grid", type=int, default=1)
    i = sub.add_parser("info", help="print header summary")
    i.add_argument("file")
    args = ap.parse_args(argv)

    try:
        if args.cmd == "validate":
            centers = None
            if args.grid:
                if not (args.nx and args.ny):
                    ap.error("--grid needs --nx and --ny")
                centers = read_grid_centers(args.grid, args.nx, args.ny,
                                            args.i_grid)
            data = read_surface(args.file, expect_nx=args.nx,
                                expect_ny=args.ny, grid_centers=centers,
                                expect_grid=("terrain" if args.i_grid == 2
                                             else "cartesian"))
            peaks = "  ".join("|%s|max=%.6g" % (n, np.max(np.abs(data[n])))
                              for n in data["fields"])
            print("PASS: %s  fields=%s grid=%s endstate=%s nx=%d ny=%d "
                  "nt=%d  t=[%g, %g]  %s"
                  % (args.file, " ".join(data["fields"]), data["grid"],
                     data["endstate"], data["nx"], data["ny"], data["nt"],
                     data["t"][0], data["t"][-1], peaks))
        elif args.cmd == "info":
            data = read_surface(args.file, frames="none")
            print("%s: fields=%s grid=%s endstate=%s nx=%d ny=%d nt=%d "
                  "t=[%g, %g]"
                  % (args.file, " ".join(data["fields"]), data["grid"],
                     data["endstate"], data["nx"], data["ny"], data["nt"],
                     data["t"][0], data["t"][-1]))
    except (SurfaceFormatError, OSError) as exc:
        print("FAIL: %s" % exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
