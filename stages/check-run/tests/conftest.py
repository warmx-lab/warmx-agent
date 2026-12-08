"""pytest fixtures/config for the check-run tests (run_state.py,
check_outputs.py, run_health.sh and the fatal-token dialects).

Recurring task: build solver-format run directories for the tests of the
run-check tools. Adds ../scripts to sys.path so the tests import
check_outputs and run_state directly, and supplies the run-directory builders
every test uses, among them the run-state corpus RUN_STATE_CORPUS that
tests/test_run_state.py holds every reader of the run state to (a new case is
one row there). The suite is entirely self-contained: every fixture is written
under pytest's tmp_path, no run data is committed, and no solver binary is
invoked. The frame and history builders are copies of the validate stage's
conftest builders, which its battery tests keep using; the report's tests load
this file by path (report/tests/conftest.py validate_helpers()).

    python3 -m pytest skill/stages/check-run/tests -x -q
"""
import contextlib
import io
import json
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import check_outputs as co          # noqa: E402  (path set above)


# --- run-directory builders --------------------------------------------------
# Formats are the solver's own: dims.out from write_dims.f, the one per-record
# scalar table history.out from history_io.f, the checkpoint frame from
# checkpoint_io.f and the frame ledgers from vtk_xml.f.

DECK_DEFAULT = {"Nx": 64, "Ny": 1, "Nz": 32, "n_steps": 200}

# history.out column widths: max(kind width, len(name)+1) with kinds es14.6
# (default), es18.10, es22.14 and i8 -- hist_freeze's own arithmetic.  The
# fixtures write the same widths so a header and its rows line up exactly as
# the solver writes them; every consumer reads the tokens by NAME, so the
# widths matter only for fidelity.
HIST_KIND = {"nt": (8, "i"), "time": (18, "w")}

HIST_CORE = ["dt", "cfl_x", "cfl_y", "cfl_z", "cfl_vis", "u_max", "v_max",
             "w_max", "p_max", "rho_max", "T_max", "et_max"]


def _hist_width(name):
    w, _ = HIST_KIND.get(name, (14, "r"))
    return max(w, len(name) + 1)


def hist_header(cols):
    """The '#' header row: every name right-aligned in its own column, with
    the first character replaced by '#' (hist_freeze)."""
    row = "".join("%*s" % (_hist_width(c), c) for c in cols)
    return "#" + row[1:]


def hist_row(cols, values):
    out = []
    for c in cols:
        w = _hist_width(c)
        v = values[c]
        if isinstance(v, str):        # a token written verbatim (NaN, Inf)
            out.append("%*s" % (w, v))
        elif HIST_KIND.get(c, ("", "r"))[1] == "i":
            out.append("%*d" % (w, int(v)))
        elif HIST_KIND.get(c, ("", "r"))[1] == "w":
            out.append("%*.10E" % (w, float(v)))
        else:
            out.append("%*.6E" % (w, float(v)))
    return "".join(out)


def write_history(run, cols=None, rows=None, segments=None, values=None):
    """history.out.  `segments` = [(cols, rows), ...] writes a multi-segment
    file (a leg whose deck class changed the column set); otherwise one segment
    of `cols` (the core columns by default) over `rows` = [(nt, time), ...],
    with `values` overriding the per-column constant a row carries."""
    if segments is None:
        cols = ["nt", "time"] + list(HIST_CORE if cols is None else cols)
        rows = [(100, 100.0), (200, 200.0)] if rows is None else rows
        segments = [(cols, rows)]
    text = []
    for cols, rows in segments:
        text.append(hist_header(cols))
        for r in rows:
            v = dict((c, 0.5) for c in cols)
            v["nt"], v["time"] = r[0], r[1]
            if values:
                v.update(values)
            if len(r) > 2 and isinstance(r[2], dict):
                v.update(r[2])
            text.append(hist_row(cols, v))
    (run / "history.out").write_text("\n".join(text) + "\n")


def write_deck(run, **keys):
    """warmx.inp with the default geometry keys overridden by **keys.
    A value of None removes the key. Decks always end with a trailing newline."""
    vals = dict(DECK_DEFAULT)
    vals.update(keys)
    lines = ["%-16s %s" % (k, v) for k, v in vals.items() if v is not None]
    (run / "warmx.inp").write_text("\n".join(lines) + "\n")


CKPT_VERSION = 2         # checkpoint_io.f: CK_VERSION
MB_NATTR = 4             # mesh_blocks: the length of the #blk attribute vector


def ckpt_frame(run, ext, nt=None, dims=(64, 1, 32), blocks=None, engine=1,
               sections=None, time=100.0, labels=(("nt", None),),
               end_sections=None, end_payload=None, payload_bytes=None,
               container=True, version=CKPT_VERSION, digest=1):
    """One checkpoint frame: header.<ext> + vel.<ext> in the container format
    of checkpoint_io.f (version 2).

    `blocks` = [(gid, level, ncell, org, ext, attr), ...] of table 1 (the zones
    or the patch forest); the default is one whole-domain block.  `attr` is the
    block's ATTRIBUTE VECTOR (issue #293) -- an int is broadcast over the
    MB_NATTR slots the writer emits, a sequence is written as it stands with
    its own count, so a fixture can hand the parser a vector of any length.
    `sections` = [(name, nfld, g, xcol, window)] where `window` is
    [(state, kfirst, klast)] per block (defaulting to the block's full depth,
    state 1); the default is the neutral state section `u` with its one-cell
    ghost ring.  Each `#sec` row carries a payload digest (issue #294) -- a
    residue in GF(2^61-1), which the header checker validates as a column and
    the payload readers recompute; `digest` sets the value every section
    carries.  The layout -- the per-record byte counts, the prefix-sum offsets
    and the payload total -- is computed here exactly as ck_layout computes it,
    and vel.<ext> is written at that exact size, so a healthy fixture satisfies
    every arithmetic rule the checker applies.  The `version`/`end_*`/
    `payload_bytes`/`container` knobs exist so a test can break exactly one of
    them.
    """
    nx, ny, nz = dims
    nt = int(ext.rstrip("ckm")) if nt is None else nt
    if blocks is None:
        blocks = [(1, 0, (nx, ny, nz), (0, 0, 0), (nx, ny, nz), 0)]
    if sections is None:
        sections = [("u", 5, (1, 1, 1), 0, None)]
    rows = []
    for lab, val in labels:
        rows.append(" %-18s %.16E" % (lab, float(nt if val is None else val)))
    if container:
        rows.append("#ckpt %d %d %d %d %d %d"
                    % (version, engine, nx, ny, nz, nt))
        rows.append("#bits time %016X" % struct.unpack("<Q",
                                                       struct.pack("<d", time))[0])
        whole = [(1, 0, (nx, ny, nz), (0, 0, 0), (nx, ny, nz), 0)]
        for tid, tbl in ((0, whole), (1, blocks)):
            rows.append("#tbl %d %d %d %d %d %d %d"
                        % (tid, engine if tid else 1, len(tbl),
                           max(b[1] for b in tbl), nx, ny, nz))
            for gid, lev, nc, org, ex, attr in tbl:
                at = ([attr] * MB_NATTR if isinstance(attr, int)
                      else list(attr))
                rows.append("#blk %d %d %d %s %s %s %d%s"
                            % (tid, gid, lev, " ".join(str(v) for v in nc),
                               " ".join(str(v) for v in org),
                               " ".join(str(v) for v in ex), len(at),
                               "".join(" %d" % a for a in at)))
        pos = 0
        for isec, (nm, nfld, g, xcol, window) in enumerate(sections, start=1):
            win = window or [(1, 0, b[2][2] - 1) for b in blocks]
            off0, recs = pos, []
            for (gid, _lev, nc, _org, _ex, _at), (st, kf, kl) in zip(blocks, win):
                rnx = 1 if xcol else nc[0] + 2 * g[0]
                rny = nc[1] + 2 * g[1]
                rnk = 0 if st == 0 else kl - kf + 1 + 2 * g[2]
                nb = rnx * rny * rnk * nfld * 8
                recs.append((gid, st, kf if st else 1, kl if st else 0, pos, nb))
                pos += nb
            rows.append("#sec %d %s 1 %d %d %d %d %d %d %d %d"
                        % (isec, nm, nfld, g[0], g[1], g[2], xcol, digest,
                           off0, pos - off0))
            for slot in range(1, nfld + 1):
                rows.append("#fld %d %d f%02d" % (isec, slot, slot))
            for gid, st, kf, kl, off, nb in recs:
                rows.append("#rec %d %d %d %d %d %d %d"
                            % (isec, gid, st, kf, kl, off, nb))
        rows.append("#end %d %d"
                    % (len(sections) if end_sections is None else end_sections,
                       pos if end_payload is None else end_payload))
    else:
        pos = 0
    (run / ("header.%s" % ext)).write_text("\n".join(rows) + "\n")
    (run / ("vel.%s" % ext)).write_bytes(
        b"\0" * (pos if payload_bytes is None else payload_bytes))
    return run / ("header.%s" % ext)


def zone_blocks(nz_per_zone, nx=64, ny=1):
    """Table-1 blocks of a zoned deck: zone z coarsens x (and y) by 2**z, so
    its box in the finest index space is the full width and its own cell counts
    are that width divided by the ratio -- the mesh_blocks contract."""
    out, k0 = [], 0
    for z, nzz in enumerate(nz_per_zone):
        r = 2 ** z
        out.append((z + 1, z, (nx // r, max(ny // r, 1), nzz),
                    (0, 0, k0), (nx, ny, nzz * 1), 0))
        k0 += nzz
    return out


# the solver's completion lines: warmx.f writes ('Run time  = ',f12.3) at the end of
# a slab or zone-engine run, amr_driver.f amr_main_loop() writes
# format(/,'AMR run complete.',/) at the end of a forest
SLAB_DONE = "Run time  =       12.500\n"
AMR_DONE = "\nAMR run complete.\n\n"


def mkrun(tmp_path, name="run", steps=("000100",), frame=None, **deck):
    """A mechanically HEALTHY run directory: the four required statistics files,
    a completed run.log, a deck, and one complete checkpoint frame per step.
    `frame` passes keyword overrides through to ckpt_frame (a zoned block
    table, an ion section, a deliberately broken row).  Returns the path."""
    run = tmp_path / name
    run.mkdir(parents=True, exist_ok=True)
    write_history(run)
    n_cores = 4
    (run / "dims.out").write_text(
        "     Nx     Ny     Nz    cores  nodes   n_pencil_y    n_pencil_z\n"
        "%7d%7d%7d%7d%7d%11d   %11d\n"
        % (DECK_DEFAULT["Nx"] if "Nx" not in deck else deck["Nx"],
           DECK_DEFAULT["Ny"] if "Ny" not in deck else deck["Ny"],
           DECK_DEFAULT["Nz"] if "Nz" not in deck else deck["Nz"],
           n_cores, 1, 1, n_cores))
    (run / "params.out").write_text("Nx  64\nNy  1\nNz  32\n")
    (run / "cpu_time.out").write_text("   myid    time used\n      0    12.5\n")
    # the completion line of the deck's engine: the patch engine's own line on a forest
    # deck (amr_driver.f amr_main_loop()), the epilogue's Run time line otherwise
    (run / "run.log").write_text("WARM-X\n" + (AMR_DONE if deck.get("i_amr")
                                               else SLAB_DONE))
    write_deck(run, **deck)
    for s in steps:
        ckpt_frame(run, s, dims=(deck.get("Nx", DECK_DEFAULT["Nx"]),
                                 deck.get("Ny", DECK_DEFAULT["Ny"]),
                                 deck.get("Nz", DECK_DEFAULT["Nz"])),
                   **(frame or {}))
    return run


def series_row(nt, fname, time=None, comma=True):
    """One object row of vtkx_row_write's JSON ledger."""
    t = float(nt) if time is None else time
    return ('    { "name" : "%s", "time" : %.16E, "nt" : %d }%s'
            % (fname, t, nt, "," if comma else ""))


def write_series(run, name, rows, envelope=True):
    """rows = [(nt, filename), ...] -> a <tag>.vtu.series ParaView JSON ledger
    (vtk_xml.f).  envelope=False drops the version key, the torn-document
    class."""
    body = [series_row(nt, fn, comma=(i < len(rows) - 1))
            for i, (nt, fn) in enumerate(rows)]
    head = ['{', '  "file-series-version" : "1.0",'] if envelope else ['{']
    (run / name).write_text("\n".join(head + ['  "files" : ['] + body
                                       + ['  ]', '}']) + "\n")


def write_pvd(run, name, files):
    body = "".join('    <DataSet timestep="%d" file="%s"/>\n' % (i, f)
                   for i, f in enumerate(files))
    (run / name).write_text(
        '<?xml version="1.0"?>\n<VTKFile type="Collection">\n'
        '  <Collection>\n%s  </Collection>\n</VTKFile>\n' % body)


def touch(run, *names):
    for n in names:
        (run / n).write_text("frame\n")


# --- station-stream builder --------------------------------------------------

def ts_box_line(cells):
    """reg_ts_geom's '# resolved index box (i j k lo/hi)' line (format a,6i7)
    for a `cells`-wide probe box: i spans 2..1+cells, j and k are single cells,
    so the product of the three extents -- region_ts_write's own ncel -- is
    exactly `cells`."""
    return "# resolved index box (i j k lo/hi): " + "".join(
        "%7d" % v for v in (2, 1 + cells, 2, 2, 40, 40))


def ts_header(probe=1, cells=4, fields=6, zone=None):
    """The '#' block reg_ts_header/reg_ts_geom write (field/unit counts and the
    index box kept consistent with `cells` unless a test deliberately breaks
    one)."""
    ln = ["# WARM-X station time series: probe%3d  i_dir_ts = 3"
          "  pos_ts =  1.00000000E+04" % probe,
          ts_box_line(cells)]
    if zone is not None:
        ln.append("# owning zone =%3d   (i/j are the zone's own interior indices)"
                  % zone)
    ln += ["# coordinate extent (x y z):   1.00000000E+03  2.00000000E+03"
           "  0.00000000E+00  0.00000000E+00  4.00000000E+04  4.00000000E+04",
           "# i_sub_scale = -2   cells per row =%6d" % cells,
           "# row: nt  time  then, cell-major (i fastest, then j, then k),"
           " the fields per cell:",
           "# fields:" + "".join(" f%d" % f for f in range(1, fields + 1)),
           "# units:" + " [m/s]" * fields]
    return "\n".join(ln) + "\n"


def ts_row(nt, nval, bad_extra=0, nan=False):
    vals = ["%18.10E" % (1.0e-3 * (i + 1)) for i in range(nval + bad_extra)]
    if nan:
        vals[0] = "%18s" % "NaN"
    return "%9d%18.10E%s\n" % (nt, float(nt), "".join(vals))


def write_station(run, probe=1, cells=4, fields=6, zone=None, rows=(100, 200),
                  header_probe=None, unit_fields=None, bad_extra=0, nan_row=None,
                  tail_rows=(), tail_cells=None, tail_bad_extra=0):
    """time_ser<probe>.out; the knobs exist so a test can break exactly one rule.

    `tail_rows` appends a restart leg.  A leg carries NO marker row and NO
    header block of its own (issue #289): hist_open writes the '#' block only
    into an empty file and prunes the rows beyond the restored step before it
    appends, so the file is one continued row sequence under one header.
    `tail_cells` gives that leg rows of another width -- a leg that re-resolved
    the probe geometry, which the fixed-width rule refuses."""
    hdr = ts_header(probe=probe if header_probe is None else header_probe,
                    cells=cells, fields=fields, zone=zone)
    if unit_fields is not None:
        hdr = "\n".join(
            ("# units:" + " [m/s]" * unit_fields) if l.startswith("# units:") else l
            for l in hdr.rstrip("\n").split("\n")) + "\n"
    body = "".join(ts_row(nt, cells * fields,
                          bad_extra=(bad_extra if i == len(rows) - 1 else 0),
                          nan=(nan_row == nt))
                   for i, nt in enumerate(rows))
    if tail_rows:
        tcells = cells if tail_cells is None else tail_cells
        body += "".join(
            ts_row(nt, tcells * fields,
                   bad_extra=(tail_bad_extra if i == len(tail_rows) - 1 else 0))
            for i, nt in enumerate(tail_rows))
    (run / ("time_ser%d.out" % probe)).write_text(hdr + body)


# --- invocation helpers ------------------------------------------------------

def run_check_out(run, *args):
    """(rc, stdout) of check_outputs.main() over `run` with further arguments."""
    argv = sys.argv
    sys.argv = ["check_outputs.py", str(run)] + [str(x) for x in args]
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = co.main()
    finally:
        sys.argv = argv
    return rc, buf.getvalue()


def run_check(run):
    """(rc, hard, adv, ok) from a full check_outputs.main() over `run`."""
    rc, out = run_check_out(run)
    pick = lambda tag: [l.split(tag, 1)[1].strip()          # noqa: E731
                        for l in out.splitlines() if tag in l]
    return rc, pick("[HARD-FAIL]"), pick("[CHECK]"), pick("[OK]")


def region_check(run, **inp):
    """(hard, adv, ok) from check_region_streams alone, on an explicit deck dict."""
    hard, adv, ok = [], [], []
    co.check_region_streams(str(run), inp, hard, adv, ok)
    return hard, adv, ok


def product_check(run, **inp):
    """(hard, adv, ok) from check_product_streams alone, on an explicit deck."""
    hard, adv, ok = [], [], []
    co.check_product_streams(str(run), inp, hard, adv, ok)
    return hard, adv, ok


def has(entries, *needles):
    """True when some entry contains every needle."""
    return any(all(n in e for n in needles) for e in entries)


# --- the patch forest and its regrid table -----------------------------------

# the header the zoned ion forest writes (amr_driver.f, the ion group and the
# co-tag group armed, three interfaces)
TRK_ZONED = ("#   nt  nblk_old nblk_new  ntag_r  ntag_c frac_cap   t_tag     "
             "t_adapt   t_xfer     crc   npmax   npmin   nmigr      imb   "
             "nionr     cov0  ncreat    nrel   nbmax   nbmean    wmil           "
             "jobj  nvetoi   ncapi  cotag_n  shd_ion  shd_neu      dw_rgx    "
             "zcov0    zcov1    zcov2    zcov3")
TRK_PLAIN = ("#   nt  nblk_old nblk_new  ntag_r  ntag_c frac_cap   t_tag     "
             "t_adapt   t_xfer     crc   npmax   npmin   nmigr      imb   "
             "nionr     cov0  ncreat    nrel")


def trk_row(nt, old, new, tr=0, tc=0, fc=0.25, ncr=0, nrel=0, zcov=None):
    """One amr_track.out row in the solver's format 10/11 (i7,2i9,2i8,f9.4,
    three e11.3, z16.16, ...); `zcov` appends the per-zone columns."""
    row = ("%7d%9d%9d%8d%8d%9.4f%11.3E%11.3E%11.3E %016X%8d%8d%8d%9.4f%8d"
           "%9.4f%8d%8d" % (nt, old, new, tr, tc, fc, 1e-2, 1e-2, 1e-2,
                            0xAB, 3, 2, 0, 0.1, 0, 0.2, ncr, nrel))
    if zcov is not None:
        row += ("%8d%9.3f%8d%15d%8d%8d%9d%9d%9d%12.4E"
                % (97, 77.5, 4800, 602600, 0, 0, 0, 0, 0, 0.0))
        row += "".join("%9.4f" % z for z in zcov)
    return row


def forest_run(tmp_path, name="forest", log="AMR run complete.\n",
               track=None, deck_name="warmx.inp", **deck):
    """A completed (by default) regridding patch forest: params.out states
    i_amr 1, frames on the patch engine, no cpu_time.out, the forest's
    completion line in run.log."""
    keys = dict(i_amr=1, amr_regrid_int=8, amr_max_level=1)
    keys.update(deck)
    run = mkrun(tmp_path, name=name, frame=dict(engine=2), **keys)
    (run / "cpu_time.out").unlink()
    (run / "params.out").write_text(
        " Nx 64\n Ny 1\n Nz 32\n i_amr                1.0000000000000000\n"
        " amr_regrid_int       8.0000000000000000\n"
        " amr_max_level        1.0000000000000000\n"
        " amr_patch_cap        20000.000000000000      DEFAULT\n")
    (run / "run.log").write_text(" WARM-X\n step 1\n\n" + log)
    if deck_name != "warmx.inp":
        (run / "warmx.inp").rename(run / deck_name)
    if track is None:
        track = [TRK_PLAIN] + [
            trk_row(8 * i, 100, 100, tr=1, tc=1) for i in range(1, 13)]
    (run / "amr_track.out").write_text("\n".join(track) + "\n")
    return run


# --- the run-state corpus (tests/test_run_state.py) ---------------------------
# One planted run directory per row (name, spec, state): `state` is the one state
# every reader of the run state must give (run_state.py's rule).  A row is built by
# corpus_dir() from a mechanically healthy directory (mkrun() or forest_run()) and
# its spec:
#   engine    "slab", "zone" (k_interface1 16), "patch" (forest_run()) or None (no
#             i_amr row in params.out and no deck)
#   log       the log's text or bytes; None writes no log
#   log_name  the log's name ("run.log"; a scheduler segment name, or the
#             manifest's outputs.stdout)
#   age       "fresh" (written 30 s ago) or "old" (3 h ago, the default)
#   cpu       "full", "empty" or None (no cpu_time.out, the default)
#   manifest  the outputs.stdout a run.manifest.json in the run directory names
#   extra     {name: text} further files written beside the log, with its age
#   track     a TRACK_FORMS key: the forest's amr_track.out (forest_run()'s table
#             by default); every row read as the patch engine carries one, so the
#             integrity rules of check_outputs.py never mask its state
#   co_rc     check_outputs.py's exit status where an integrity hard-fail sets it
#             apart from the state (row 12's empty cpu_time.out)
# The rows 01-27 are the planted states the readers were compared on;
# 28-31 add the zone engine, the slurm and lsf segment logs and a named stdout;
# 32-35 hold the amr_track.out reading on the forms of run_health.sh --selftest
# and a restart leg of another width; 36 a chain's leg logs beside the wrapper's job
# file with no manifest in the run directory.
AGES = {"fresh": 30.0, "old": 3 * 3600.0}
CUT = " step 40\n"
SLAB_FATAL = " step 40\n ERROR: iono_advance: substep fell below 1e-6 s\nERROR STOP\n"


def _track_selftest9():
    head = ("#   nt  nblk_old nblk_new  ntag_r  ntag_c frac_cap   t_tag     t_adapt   "
            "t_xfer     crc   npmax   npmin   nmigr      imb   nionr     cov0  ncreat    "
            "nrel    zcov0    zcov1")
    rows = ["%7d%9d%9d%8d%8d%9.4f 1.0E-02 1.0E-02 1.0E-02 00000000000000AB%8d%8d%8d%9.4f"
            "%8d%9.4f%8d%8d%9.4f%9.4f" % (8 * i, 100 + 5 * (i - 1) ** 2, 100 + 5 * i * i,
                                         2, 0, 0.25, 3, 2, 0, 0.1, 0, 0.2, 5, 0, 0.5, 0.75)
            for i in range(1, 13)]
    return [head] + rows + ["  torn"]


def _track_release():
    head = "#   nt  nblk_old nblk_new  ntag_r  ntag_c frac_cap"
    rows = ["%7d%9d%9d%8d%8d%9.4f" % (8, 11304, 4104, 0, 9600, 1.0)]
    rows += ["%7d%9d%9d%8d%8d%9.4f" % (8 * i, 4104, 4104, 0, 0, 1.0) for i in range(2, 12)]
    return [head] + rows


def _track_cap_hit():
    head = "#   nt  nblk_old nblk_new  ntag_r  ntag_c frac_cap     cap_hit"
    return [head] + ["%7d%9d%9d%8d%8d%9.4f%12d" % r for r in (
        (8, 100, 116, 16, 0, 1.0, 0), (16, 116, 116, 0, 0, 0.25, 40),
        (24, 116, 116, 16, 0, 1.0, 0))]


def _track_wide():
    rows = [trk_row(8 * i, 100 + i - 1, 100 + i, tr=1, ncr=2, nrel=1)
            for i in range(1, 10)]
    rows += [trk_row(8 * i, 109, 108, tc=2, ncr=0, nrel=2) + "%12.4E" % 1e-3
             for i in range(10, 12)]
    return [TRK_PLAIN] + rows


TRACK_FORMS = {"growth_torn": _track_selftest9, "release": _track_release,
               "cap_hit": _track_cap_hit, "wide": _track_wide}

RUN_STATE_CORPUS = (
    ("01_slab_done", dict(engine="slab", log=CUT + SLAB_DONE, cpu="full"), "complete"),
    ("02_forest_done", dict(engine="patch", log=CUT + AMR_DONE), "complete"),
    ("03_slab_fatal_fresh", dict(engine="slab", log=SLAB_FATAL, age="fresh"), "terminated"),
    ("04_slab_fatal_old", dict(engine="slab", log=SLAB_FATAL), "terminated"),
    ("05_slab_done_then_segv",
     dict(engine="slab", cpu="full", log=CUT + SLAB_DONE
          + "forrtl: severe (174): SIGSEGV, segmentation fault occurred\n"), "terminated"),
    ("06_forest_done_then_abort",
     dict(engine="patch", log=CUT + AMR_DONE + "MPI_ABORT was invoked on rank 0 in "
          "communicator MPI_COMM_WORLD\n"), "terminated"),
    ("07_slab_cut_fresh", dict(engine="slab", log=CUT, age="fresh"), "in_flight"),
    ("08_slab_cut_old", dict(engine="slab", log=CUT), "stopped"),
    ("09_forest_cut_fresh", dict(engine="patch", log=CUT, age="fresh"), "in_flight"),
    ("10_forest_cut_old", dict(engine="patch", log=CUT), "stopped"),
    ("11_slab_nolog_cpu", dict(engine="slab", log=None, cpu="full"), "no_log"),
    ("12_slab_nolog_cpu_empty", dict(engine="slab", log=None, cpu="empty", co_rc=1),
     "no_log"),
    ("13_slab_nolog_nocpu", dict(engine="slab", log=None), "no_log"),
    ("14_slab_cut_old_stale_cpu", dict(engine="slab", log=CUT, cpu="full"), "stopped"),
    ("15_slab_one_blank_old", dict(engine="slab", log="WARM-X\n Run time = 12.5\n"),
     "stopped"),
    ("16_slab_prose_old", dict(engine="slab", log=" estimated run time 3 h\n" + CUT),
     "stopped"),
    ("17_forest_runtime_line_old", dict(engine="patch", log="WARM-X\n" + SLAB_DONE),
     "stopped"),
    ("18_slab_amr_line_old", dict(engine="slab", log=CUT + AMR_DONE), "stopped"),
    ("19_unreadable_amr_line_old", dict(engine=None, log=CUT + AMR_DONE, track="release"),
     "complete"),
    ("20_unreadable_nolog_cpu", dict(engine=None, log=None, cpu="full"), "no_log"),
    ("21_chain_forest_pbs", dict(engine="patch", log=CUT + AMR_DONE,
                                 log_name="warmx_seg.o12345", manifest="run.log"),
     "complete"),
    ("22_chain_slab_pbs", dict(engine="slab", log=CUT + SLAB_DONE, cpu="full",
                               log_name="warmx_seg.o12346"), "complete"),
    ("23_slab_ieee_note", dict(engine="slab", cpu="full", log=CUT + SLAB_DONE
                               + "Note: The following floating-point exceptions are "
                               "signalling: IEEE_UNDERFLOW_FLAG IEEE_DENORMAL\n"),
     "complete"),
    ("24_asan_fresh", dict(engine="slab", age="fresh", log=CUT
                           + "==4711==ERROR: AddressSanitizer: heap-use-after-free on "
                           "address 0x602000000010\n"), "terminated"),
    ("25_empty_log_fresh", dict(engine="slab", log="", age="fresh"), "in_flight"),
    ("26_empty_log_old", dict(engine="slab", log=""), "stopped"),
    ("27_binary_error_fresh", dict(engine="slab", age="fresh",
                                   log=b" step 40\n\x00\xff ERROR: refusal\n"),
     "terminated"),
    ("28_zone_done", dict(engine="zone", log=CUT + SLAB_DONE, cpu="full"), "complete"),
    ("29_chain_forest_slurm", dict(engine="patch", log=CUT + AMR_DONE,
                                   log_name="warmx_seg-777.out"), "complete"),
    ("30_chain_slab_lsf", dict(engine="slab", log=CUT + SLAB_DONE, cpu="full",
                               log_name="warmx_seg.778.out"), "complete"),
    ("31_stdout_named", dict(engine="slab", log=CUT + SLAB_DONE, cpu="full",
                             log_name="leg.out", manifest="leg.out"), "complete"),
    ("32_track_growth_torn", dict(engine="patch", log=CUT + AMR_DONE,
                                  track="growth_torn"), "complete"),
    ("33_track_release", dict(engine="patch", log=CUT + AMR_DONE, track="release"),
     "complete"),
    ("34_track_cap_hit", dict(engine="patch", log=CUT + AMR_DONE, track="cap_hit"),
     "complete"),
    ("35_track_wide", dict(engine="patch", log=CUT + AMR_DONE, track="wide"),
     "complete"),
    ("36_chain_leg_log_fatal", dict(engine="slab", log=SLAB_FATAL, log_name="run.seg10.log",
                                    extra={"run.seg9.log": CUT + SLAB_DONE,
                                           "warmx_seg.o1001": "segment 10: rc=1\n"}),
     "terminated"),
)
CORPUS = dict((name, (spec, state)) for name, spec, state in RUN_STATE_CORPUS)


def corpus_dir(tmp_path, name):
    """The run directory of corpus row `name` under tmp_path (see the table)."""
    spec, _state = CORPUS[name]
    engine = spec.get("engine", "slab")
    if engine == "patch":
        form = spec.get("track")
        run = forest_run(tmp_path, name=name,
                         track=TRACK_FORMS[form]() if form else None)
    elif engine == "zone":
        run = mkrun(tmp_path, name=name, k_interface1=16,
                    frame=dict(blocks=zone_blocks([16, 16])))
    else:
        run = mkrun(tmp_path, name=name)
        if engine is None:
            (run / "warmx.inp").unlink()          # params.out holds no i_amr row
            if spec.get("track"):
                (run / "amr_track.out").write_text(
                    "\n".join(TRACK_FORMS[spec["track"]]()) + "\n")
    (run / "run.log").unlink()
    cpu = run / "cpu_time.out"
    if cpu.exists():
        cpu.unlink()
    if spec.get("cpu") == "full":
        cpu.write_text("   myid    time used\n      0    12.5\n")
    elif spec.get("cpu") == "empty":
        cpu.write_bytes(b"")
    log = spec.get("log")
    if log is not None:
        p = run / spec.get("log_name", "run.log")
        p.write_bytes(log if isinstance(log, bytes) else log.encode())
        t = time.time() - AGES[spec.get("age", "old")]
        os.utime(str(p), (t, t))
    for extra, text in sorted(spec.get("extra", {}).items()):
        p = run / extra
        p.write_text(text)
        t = time.time() - AGES[spec.get("age", "old")]
        os.utime(str(p), (t, t))
    if spec.get("manifest"):
        (run / "run.manifest.json").write_text(json.dumps(
            {"schema_version": 1, "run_dir": str(run), "status": "running",
             "outputs": {"stdout": spec["manifest"]}}, indent=2) + "\n")
    return run

