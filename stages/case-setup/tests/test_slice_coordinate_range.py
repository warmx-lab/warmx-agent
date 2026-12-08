"""check_dims.py and validate_deck.py refuse a request off the mesh (#431).

`slice_request.f slc_resolve()` resolves every `slc_xy_z<n>` /
`slc_xz_y<n>` / `slc_yz_x<n>` request to the nearest interior cell centre and
stops the run with `Error: bad value for slc_..` when the request lies ABOVE
the last interior centre of its axis or below its lower face, placing one
between that face and the first centre in the first interior cell;
`region_output.f reg_resolve()`
refuses a box or station coordinate outside the interior centre range.
`check_dims.py centre_range()` places the cell centres from the mesh deck
grid.inp and the built vertex list, and `validate_deck.py` judges the slice,
box and station requests on the centres it places (the extent alone where it
places none). The
case that cost a compute-node launch in issue #431 is pinned here:
`grid_generation` CENTRES an axis on zero when only its span (`xL`, `yL`) is
stated, so
`slc_xz_y 1.0e4` on a `yL 2.0e4` mesh is off the mesh by half a box and not at
its edge.

The tests pin both sides: the refusal classes must fire, and the cases the
checker must NOT judge -- a stretched axis, an axis whose extent the mesh deck
does not state, a request below the first centre (which the solver resolves to
the first cell) -- must stay clean, so the check cannot become a source of
false refusals on a deck the solver accepts.

The solver's own rule is pinned at the end: `slice_request.f` is compiled from
the live source with gfortran against stub `globals`, `grid_mod` and
`output_registry` modules, and a small driver resolves one request on a node
line and builds its product (`prq_build()`), as `test_hist_header.py` does for
its module.  It runs on the login node after the site module load and skips
where neither $FC nor gfortran is found.

Every deck is written to pytest's tmp_path and the checker is invoked as a
subprocess, so its exit-status contract is exercised too.  The two
`<axis>_points.out` fixtures below are LITERAL copies of real mesh-generator
output (format 10: a '#' header then `k  z  Delta_z str_fact`, the y and z
listings unchanged by grid_generation), one uniform axis and one stretched one, because the arm they
replaced fabricated a two-column file the generator never writes -- and with
it the checker read the STRETCH-FACTOR column instead of the coordinate,
judged every axis to span 1.0 to 1.0, and refused every positive slice
request in every built run directory while the suite stayed green.  A test
fixture must carry the producer's exact output format.

    bash skill/stages/develop/scripts/checks.sh file skill/stages/case-setup/tests/test_slice_coordinate_range.py
"""
import os
import shutil
import subprocess
import sys

import pytest

import src_tree

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKER = os.path.normpath(os.path.join(HERE, "..", "scripts", "check_dims.py"))

MESH = """Nx            32           Number of points in x
Ny            16           Number of points in y
Nz            128          Number of points in z
xL            4.0e+4      Streamwise box size
yL            2.0e+4      Spanwise box size
z0            0.0         Altitude for bottom of domain
z1            3.2e+4      Altitude for top of domain
"""

DECK = """# a minimal deck: only the records check_dims.py reads
Nx               32
Ny               16
Nz               128
"""


# --- the built grid's vertex lists ------------------------------------------
# Verbatim mesh-generator output.  Y_POINTS is the y axis of the MESH deck below
# (Ny 16 over yL 2.0e4, centred on zero: the vertices run -1.0e4 .. +1.0e4 and
# the interior centres -9375 .. +9375).  Z_POINTS_STRETCHED is the z axis of
# MESH16 (Nz 16 to a 2.0e4 lid, uniform 500 m to 4 km and then stretched at
# 1.38015): its coordinate column and its stretch column differ in every row,
# so a checker reading the wrong one cannot agree with a checker reading the
# right one.  Both carry n+1 vertices, which is what the row count is checked
# against.
Y_POINTS = """#   j         y        Delta_y     str_fact
    1    -1.0000E+04  1.2500E+03   1.00000
    2    -8.7500E+03  1.2500E+03   1.00000
    3    -7.5000E+03  1.2500E+03   1.00000
    4    -6.2500E+03  1.2500E+03   1.00000
    5    -5.0000E+03  1.2500E+03   1.00000
    6    -3.7500E+03  1.2500E+03   1.00000
    7    -2.5000E+03  1.2500E+03   1.00000
    8    -1.2500E+03  1.2500E+03   1.00000
    9     0.0000E+00  1.2500E+03   1.00000
   10     1.2500E+03  1.2500E+03   1.00000
   11     2.5000E+03  1.2500E+03   1.00000
   12     3.7500E+03  1.2500E+03   1.00000
   13     5.0000E+03  1.2500E+03   1.00000
   14     6.2500E+03  1.2500E+03   1.00000
   15     7.5000E+03  1.2500E+03   1.00000
   16     8.7500E+03  1.2500E+03   1.00000
   17     1.0000E+04  1.2500E+03   1.00000
"""

Z_POINTS_STRETCHED = """#   k         z        Delta_z     str_fact
    1     0.0000E+00  5.0000E+02   1.00000
    2     5.0000E+02  5.0000E+02   1.00000
    3     1.0000E+03  5.0000E+02   1.00000
    4     1.5000E+03  5.0000E+02   1.00000
    5     2.0000E+03  5.0000E+02   1.00000
    6     2.5000E+03  5.0000E+02   1.00000
    7     3.0000E+03  5.0000E+02   1.00000
    8     3.5000E+03  5.0000E+02   1.00000
    9     4.0000E+03  5.0000E+02   1.00000
   10     4.5000E+03  5.0000E+02   1.38015
   11     5.1901E+03  6.9008E+02   1.38015
   12     6.1425E+03  9.5241E+02   1.38015
   13     7.4570E+03  1.3145E+03   1.38015
   14     9.2711E+03  1.8142E+03   1.38015
   15     1.1775E+04  2.5038E+03   1.38015
   16     1.5231E+04  3.4557E+03   1.38015
   17     2.0000E+04  4.7694E+03   1.38015
"""

# the mesh MESH16 describes -- the deck Z_POINTS_STRETCHED was generated from
MESH16 = """Nx            8            Number of points in x
Ny            16           Number of points in y
Nz            16           Number of points in z
xL            8.0e+3      Streamwise box size
yL            2.0e+4      Spanwise box size
z0            0.0         Altitude for bottom of domain
z1            2.0e+4      Altitude for top of domain
i_type_z      1            stretch type (match spacings)
dz0           5.0e+2      fine spacing in the refined z zone
z_trans1      0.0          refined-zone lower limit
z_trans2      4.0e+3       refined-zone upper limit
"""

DECK16 = """# a minimal deck: only the records check_dims.py reads
Nx               8
Ny               16
Nz               16
"""


def run(tmp_path, mesh=MESH, deck=DECK, slices=()):
    (tmp_path / "grid.inp").write_text(mesh)
    body = deck + "".join("%-16s %s\n" % kv for kv in slices)
    (tmp_path / "warmx.inp").write_text(body)
    p = subprocess.run([sys.executable, CHECKER, "grid.inp", "warmx.inp"],
                       cwd=str(tmp_path), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT)
    return p.returncode, p.stdout.decode("utf-8", "replace")


# --- the refusals -----------------------------------------------------------

def test_the_issue_431_case_is_refused(tmp_path):
    # yL 2.0e4 is centred on zero, so the y cell centres run -9375 .. +9375
    rc, out = run(tmp_path, slices=[("slc_xz_y1", "1.0e4")])
    assert rc == 1, out
    assert "slc_xz_y1" in out and "off the mesh" in out
    assert "9375" in out


def test_the_centred_x_axis_is_placed_the_same_way(tmp_path):
    rc, out = run(tmp_path, slices=[("slc_yz_x1", "2.0e4")])
    assert rc == 1, out
    assert "slc_yz_x1" in out and "off the mesh" in out


def test_a_z_request_above_the_lid_is_refused(tmp_path):
    # z is stated as z0/z1, so it is NOT centred: the centres run 125 .. 31875
    rc, out = run(tmp_path, slices=[("slc_xy_z1", "3.2e4")])
    assert rc == 1, out
    assert "slc_xy_z1" in out and "31875" in out


def test_the_plural_list_form_is_read(tmp_path):
    rc, out = run(tmp_path, slices=[("slc_xy_zs", "1.0e4 3.2e4")])
    assert rc == 1, out
    assert "slc_xy_zs" in out and "off the mesh" in out


# --- what must stay clean ---------------------------------------------------

def test_requests_on_the_mesh_pass(tmp_path):
    rc, out = run(tmp_path, slices=[("slc_xz_y1", "0.0"),
                                    ("slc_yz_x1", "1.0e4"),
                                    ("slc_xy_z1", "2.0e4")])
    assert rc == 0, out
    assert "off the mesh" not in out


def test_a_deck_with_no_slice_request_is_untouched(tmp_path):
    rc, out = run(tmp_path)
    assert rc == 0, out
    assert "slc_" not in out


def test_the_unset_sentinel_is_not_a_request(tmp_path):
    rc, out = run(tmp_path, slices=[("slc_xz_y1", "-9999.0")])
    assert rc == 0, out


def test_below_the_first_centre_is_a_note_not_a_failure(tmp_path):
    # slc_resolve() places a request between the lower face and the first
    # centre in the first interior cell, so the checker must not refuse it --
    # and the note must say what the solver does at that end
    rc, out = run(tmp_path, slices=[("slc_xy_z1", "0.0")])
    assert rc == 0, out
    assert "below the first interior z cell centre" in out
    assert "in the first interior cell" in out
    assert "refuses one below it ('Error: bad value for slc_xy_z')" in out


def test_a_stretched_axis_is_reported_and_not_judged(tmp_path):
    mesh = MESH + "dz0           1.0e+2      first z spacing\n"
    rc, out = run(tmp_path, mesh=mesh, slices=[("slc_xy_z1", "3.2e4")])
    assert rc == 0, out
    assert "not checked" in out and "stretched" in out


def test_an_axis_with_no_stated_extent_is_reported_and_not_judged(tmp_path):
    mesh = "\n".join(l for l in MESH.split("\n") if not l.startswith("yL"))
    rc, out = run(tmp_path, mesh=mesh, slices=[("slc_xz_y1", "1.0e4")])
    assert rc == 0, out
    assert "not checked" in out


# --- the built grid's vertex list -------------------------------------------

def test_the_built_vertex_list_is_read_from_the_COORDINATE_column(tmp_path):
    """The regression that shipped: `s[-1]` is `str_fact`, not the coordinate.

    With the real four-column file present, a request ON the mesh must stay
    clean.  Reading the last column places the whole axis at 1.0, so this
    legal request was refused 'off the mesh -- the last interior y cell centre
    is 1 (the axis spans 1 to 1)' in every built run directory."""
    (tmp_path / "y_points.out").write_text(Y_POINTS)
    rc, out = run(tmp_path, slices=[("slc_xz_y1", "9.0e3")])
    assert rc == 0, out
    assert "off the mesh" not in out


def test_the_built_vertex_list_refuses_a_request_past_the_last_centre(tmp_path):
    # the same file: the last interior y centre is 0.5*(8750 + 10000) = 9375
    (tmp_path / "y_points.out").write_text(Y_POINTS)
    rc, out = run(tmp_path, slices=[("slc_xz_y1", "1.0e4")])
    assert rc == 1, out
    assert "off the mesh" in out and "9375" in out


def test_a_stretched_axis_IS_judged_when_its_vertex_list_is_on_disk(tmp_path):
    """The case the branch exists for.  Without the file the stretched axis is
    reported and not judged; with it the axis is placed exactly, and the last
    interior centre 0.5*(15231 + 20000) = 17615.5 lies well below the stated
    lid z1 = 2.0e4 -- so a request the extent path would accept is refused,
    and the refusal quotes a coordinate, not a stretch ratio near 1.38."""
    (tmp_path / "z_points.out").write_text(Z_POINTS_STRETCHED)
    rc, out = run(tmp_path, mesh=MESH16, deck=DECK16,
                  slices=[("slc_xy_z1", "1.9e4")])
    assert rc == 1, out
    assert "not checked" not in out
    assert "off the mesh" in out and "17615.5" in out
    # and a request inside the mesh stays clean
    rc, out = run(tmp_path, mesh=MESH16, deck=DECK16,
                  slices=[("slc_xy_z1", "1.7e4")])
    assert rc == 0, out
    assert "off the mesh" not in out and "not checked" not in out


def test_a_vertex_list_that_is_not_this_mesh_is_not_trusted(tmp_path):
    """The cross-check: the file must carry exactly Nz+1 vertices.  A stale
    <axis>_points.out from another mesh (here the 17-vertex stretched column
    beside a deck stating Nz 128) is ignored and the axis is placed from the
    extent keys, so a stale file cannot refuse a legal request."""
    (tmp_path / "z_points.out").write_text(Z_POINTS_STRETCHED)
    rc, out = run(tmp_path, slices=[("slc_xy_z1", "3.0e4")])
    assert rc == 0, out
    assert "off the mesh" not in out


def test_a_two_column_file_is_not_read_as_a_vertex_list(tmp_path):
    """The format the replaced fixture invented.  The generator writes four
    columns under a header; a file that is not that format is refused as a
    vertex list rather than parsed into one, so the checker falls back to the
    extent keys."""
    (tmp_path / "y_points.out").write_text(
        "\n".join("%d" % i for i in range(17)) + "\n")
    rc, out = run(tmp_path, slices=[("slc_xz_y1", "9.0e3")])
    assert rc == 0, out
    assert "off the mesh" not in out


def test_with_no_arguments_the_run_directory_grid_inp_is_read(tmp_path):
    """The default pair is ./grid.inp and ./warmx.inp."""
    run(tmp_path, slices=[("slc_xz_y1", "1.0e4")])
    p = subprocess.run([sys.executable, CHECKER], cwd=str(tmp_path),
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = p.stdout.decode("utf-8", "replace")
    assert p.returncode == 1, out
    assert "grid.inp" in out and "off the mesh" in out


# --- validate_deck.py's domain bounds follow the same centred axis ----------

def _vd_fail(tmp_path, mesh, slices):
    sys.path.insert(0, os.path.dirname(CHECKER))
    import validate_deck as vd
    (tmp_path / "grid.inp").write_text(mesh)
    deck = tmp_path / "warmx.inp"
    deck.write_text(DECK + "n_skip_slc 10\n" +
                    "".join("%-16s %s\n" % kv for kv in slices))
    fail, _warn = vd.validate(str(deck), str(tmp_path / "grid.inp"))
    return [f for f in fail if "outside the domain" in f]


def test_validate_deck_bounds_a_span_only_axis_on_the_centred_box(tmp_path):
    """xL 4.0e4 alone spans -2.0e4 .. 2.0e4: a request at -1.5e4 lies inside,
    one at 3.0e4 outside (a bound of [0, xL] judged both the other way)."""
    assert _vd_fail(tmp_path, MESH, [("slc_yz_x1", "-1.5e4")]) == []
    got = _vd_fail(tmp_path, MESH, [("slc_yz_x1", "3.0e4")])
    assert len(got) == 1 and "[-20000.0, 20000.0]" in got[0], got


def test_validate_deck_bounds_follow_the_stated_pair_and_the_span(tmp_path):
    """x0 with xL gives [x0, x0 + xL]; x1 with xL gives [x1 - xL, x1]."""
    m0 = MESH.replace("xL            4.0e+4", "x0  1.0e+4\nxL  4.0e+4")
    assert _vd_fail(tmp_path, m0, [("slc_yz_x1", "4.5e4")]) == []
    assert _vd_fail(tmp_path, m0, [("slc_yz_x1", "5.5e4")])
    m1 = MESH.replace("xL            4.0e+4", "x1  1.0e+4\nxL  4.0e+4")
    assert _vd_fail(tmp_path, m1, [("slc_yz_x1", "-2.5e4")]) == []
    assert _vd_fail(tmp_path, m1, [("slc_yz_x1", "1.5e4")])


# --- one zone of a computed count between two stated end spacings ------------
# grid_generation builds it stretched: MESH_ENDS (xL 1000, dx1 50, dx2 150, no
# count) gives the eleven cells of X_POINTS_ENDS, the program's own listing,
# whose last interior centre is 0.5*(352.72 + 500) = 426.36, where the uniform
# reading of the extent would place it at 500 - 1000/22 = 454.5.
MESH_ENDS = """xL            1000.0
dx1           50.0
dx2           150.0
Ny            1
yL            100.0
Nz            4
z0            0.0
z1            400.0
"""

DECK_ENDS = """# a minimal deck: only the records check_dims.py reads
Nx               11
Ny               1
Nz               4
"""

X_POINTS_ENDS = """#   i         x        Delta_x     str_fact
    1    -5.0000E+02  4.4880E+01   1.11408
    2    -4.5000E+02  5.0000E+01   1.11408
    3    -3.9430E+02  5.5704E+01   1.11408
    4    -3.3224E+02  6.2059E+01   1.11408
    5    -2.6310E+02  6.9139E+01   1.11408
    6    -1.8607E+02  7.7027E+01   1.11408
    7    -1.0026E+02  8.5814E+01   1.11408
    8    -4.6531E+00  9.5604E+01   1.11408
    9     1.0186E+02  1.0651E+02   1.11408
   10     2.2052E+02  1.1866E+02   1.11408
   11     3.5272E+02  1.3220E+02   1.11408
   12     5.0000E+02  1.4728E+02   1.11408
"""


def test_one_zone_between_two_end_spacings_is_not_placed_from_its_extent(
        tmp_path):
    """440 lies below the uniform reading's last centre and above the built
    one: the extent cannot place this axis, so it is reported, not passed."""
    rc, out = run(tmp_path, mesh=MESH_ENDS, deck=DECK_ENDS,
                  slices=[("slc_yz_x1", "440.0")])
    # rc 1 for the count alone: grid.inp states no Nx and no x_points.out
    # is here to supply it
    assert "missing Nx" in out, out
    assert "slc_yz_x not checked" in out and "off the mesh" not in out


def test_one_zone_between_two_end_spacings_is_judged_from_its_vertex_list(
        tmp_path):
    (tmp_path / "x_points.out").write_text(X_POINTS_ENDS)
    rc, out = run(tmp_path, mesh=MESH_ENDS, deck=DECK_ENDS,
                  slices=[("slc_yz_x1", "440.0")])
    assert rc == 1, out
    assert "off the mesh" in out and "426.36" in out


def test_a_uniform_axis_is_placed_from_its_extent_before_a_listing(tmp_path):
    """A y listing of 17 vertices over -5000 .. 5000 (another mesh of the same
    count) beside MESH, whose y axis states no zone key: the extent places the
    axis (last centre 9375), so the stale listing cannot refuse 9000."""
    stale = "#   j         y        Delta_y     str_fact\n" + "".join(
        "%5d    %11.4E  6.2500E+02   1.00000\n" % (j + 1, -5000.0 + 625.0 * j)
        for j in range(17))
    (tmp_path / "y_points.out").write_text(stale)
    rc, out = run(tmp_path, slices=[("slc_xz_y1", "9.0e3")])
    assert rc == 0, out
    assert "off the mesh" not in out


def test_a_listing_places_its_centres_to_its_printed_rounding(tmp_path):
    """The listing prints five significant digits: the last centre 17615.5 of
    Z_POINTS_STRETCHED is known to 5e-5 of 2.0e4, 1.0, so 17616 is left to
    the solver and 17617 is refused."""
    (tmp_path / "z_points.out").write_text(Z_POINTS_STRETCHED)
    rc, out = run(tmp_path, mesh=MESH16, deck=DECK16,
                  slices=[("slc_xy_z1", "17616.0")])
    assert rc == 0, out
    rc, out = run(tmp_path, mesh=MESH16, deck=DECK16,
                  slices=[("slc_xy_z1", "17617.0")])
    assert rc == 1 and "17615.5" in out, out


# --- validate_deck.py: the last half cell and the region requests ------------
# The centres are those of slc_resolve() and reg_resolve(): the midpoints of
# the node lines.  On MESH they run x -19375 .. 19375, y -9375 .. 9375 and
# z 125 .. 31875 (uniform cells of 1250, 1250 and 250).

def _vd(tmp_path, mesh, records, deck=DECK, files=()):
    """validate()'s findings on the deck plus `records` beside `mesh`."""
    sys.path.insert(0, os.path.dirname(CHECKER))
    import validate_deck as vd
    (tmp_path / "grid.inp").write_text(mesh)
    for name, text in files:
        (tmp_path / name).write_text(text)
    path = tmp_path / "warmx.inp"
    path.write_text(deck + "".join("%-16s %s\n" % kv for kv in records))
    fail, _warn = vd.validate(str(path), str(tmp_path / "grid.inp"))
    return fail


def _at(fail, key):
    return [f for f in fail if f.startswith(key + "=")]


SLICE_BAND = [("slc_xy_z1", "31950.0", "31875"),
              ("slc_xz_y1", "9800.0", "9375"),
              ("slc_yz_x1", "19800.0", "19375")]


def test_validate_deck_refuses_a_slice_in_the_last_half_cell(tmp_path):
    for key, band, last in SLICE_BAND:
        got = _at(_vd(tmp_path, MESH, [("n_skip_slc", "10"), (key, band)]),
                  key)
        assert len(got) == 1, (key, got)
        assert "above the last interior" in got[0] and last in got[0], got
        assert "Error: bad value for %s" % key[:-1] in got[0], got


def test_validate_deck_admits_a_slice_at_the_last_centre(tmp_path):
    for key, _band, last in SLICE_BAND:
        assert _at(_vd(tmp_path, MESH, [("n_skip_slc", "10"),
                                        (key, last + ".0")]), key) == []


def test_validate_deck_judges_a_zoned_deck_on_the_same_ladders(tmp_path):
    """The root rank resolves a slice on the finest node lines of grid.dat
    on a zoned deck too, so the band is the same."""
    fail = _vd(tmp_path, MESH, [("n_skip_slc", "10"), ("k_interface1", "64"),
                                ("slc_yz_x1", "19800.0")])
    assert len(_at(fail, "slc_yz_x1")) == 1, fail


def test_validate_deck_keeps_the_extent_test_where_the_axis_is_unplaced(
        tmp_path):
    """MESH16's z axis is stretched: without its vertex list a request in its
    last cell is held to the extent alone; with it, it is refused."""
    rec = [("n_skip_slc", "10"), ("slc_xy_z1", "1.9e4")]
    assert _at(_vd(tmp_path, MESH16, rec, deck=DECK16), "slc_xy_z1") == []
    fail = _vd(tmp_path, MESH16, rec, deck=DECK16,
               files=[("z_points.out", Z_POINTS_STRETCHED)])
    got = _at(fail, "slc_xy_z1")
    assert len(got) == 1 and "17615.5" in got[0], got


BOX = [("n_skip_s", "10"), ("y_beg_sub1", "0.0"), ("y_end_sub1", "0.0")]


def test_validate_deck_refuses_a_box_coordinate_outside_the_centre_range(
        tmp_path):
    """reg_resolve() snaps a box on the finest ladder and refuses a position
    below the first interior centre or above the last, at either end."""
    fail = _vd(tmp_path, MESH, BOX + [("x_beg_sub1", "-19400.0"),
                                      ("x_end_sub1", "19800.0"),
                                      ("z_beg_sub1", "100.0"),
                                      ("z_end_sub1", "31950.0")])
    for key in ("x_beg_sub1", "x_end_sub1", "z_beg_sub1", "z_end_sub1"):
        got = _at(fail, key)
        assert len(got) == 1 and "cell-centre range" in got[0], (key, fail)
        assert "reg_resolve()" in got[0]


def test_validate_deck_admits_a_box_at_the_centre_range_ends(tmp_path):
    fail = _vd(tmp_path, MESH, BOX + [("x_beg_sub1", "-19375.0"),
                                      ("x_end_sub1", "19375.0"),
                                      ("z_beg_sub1", "125.0"),
                                      ("z_end_sub1", "31875.0")])
    assert [f for f in fail if "_sub1=" in f] == [], fail


def test_validate_deck_holds_a_box_on_one_cell_to_its_extent(tmp_path):
    """On an axis of one cell reg_resolve() admits the cell's edges: MESH_ENDS
    has Ny 1 over yL 100, so -50 .. 50."""
    rec = [("n_skip_s", "10"), ("y_beg_sub1", "-50.0"), ("y_end_sub1", "60.0")]
    fail = _vd(tmp_path, MESH_ENDS, rec, deck=DECK_ENDS)
    assert _at(fail, "y_beg_sub1") == []
    got = _at(fail, "y_end_sub1")
    assert len(got) == 1 and "[-50, 50]" in got[0], fail


STATION = [("n_steps", "10"), ("n_skip_t", "1"), ("i_dir_ts1", "3"),
           ("i_beg_ts1", "2"), ("i_end_ts1", "2"), ("j_beg_ts1", "2"),
           ("j_end_ts1", "2")]


def test_validate_deck_refuses_a_station_position_past_the_last_centre(
        tmp_path):
    got = _at(_vd(tmp_path, MESH, STATION + [("pos_ts1", "31950.0")]),
              "pos_ts1")
    assert len(got) == 1 and "31875" in got[0], got
    assert _at(_vd(tmp_path, MESH, STATION + [("pos_ts1", "31875.0")]),
               "pos_ts1") == []


def test_validate_deck_leaves_an_upper_zone_station_to_the_solver(tmp_path):
    """A station at i_dir_ts 1 above the first interface resolves on its
    zone's strided ladder, which the files read here do not give; in the
    bottom zone it resolves on the finest ladder and is judged."""
    rec = [("n_steps", "10"), ("n_skip_t", "1"), ("k_interface1", "64"),
           ("i_dir_ts1", "1"), ("j_beg_ts1", "2"), ("j_end_ts1", "2"),
           ("pos_ts1", "19800.0")]
    upper = rec + [("k_beg_ts1", "70"), ("k_end_ts1", "70")]
    assert _at(_vd(tmp_path, MESH, upper), "pos_ts1") == []
    lower = rec + [("k_beg_ts1", "10"), ("k_end_ts1", "10")]
    assert len(_at(_vd(tmp_path, MESH, lower), "pos_ts1")) == 1


# --- the solver's rule: slice_request.f slc_resolve() -----------------------

SLC_STUBS = """\
module globals
  implicit none
  integer :: Nxp1 = 0, Nyp1 = 0, Nzp1 = 0, Nxp2 = 0, Nyp2 = 0, Nzp2 = 0
  integer :: i_ionosphere = 0, i_slc_scale = 0, i_sub_scale = 0
  real :: slc_xy_z(16) = -99999.0, slc_xz_y(10) = -99999.0
  real :: slc_yz_x(10) = -99999.0
  integer :: slc_field(32) = 0
end module globals
module grid_mod
  implicit none
  real, allocatable, dimension(:) :: xg, yg, zg, xc, yc, zc
end module grid_mod
module output_registry
  implicit none
contains
  subroutine of_expand_default( iono_on, list, nmax, nout )
    integer, intent(in)  :: iono_on, nmax
    integer, intent(out) :: list(nmax), nout
    list = 0
    nout = 0
  end subroutine of_expand_default
end module output_registry
"""

# drv <orientation 1|2|3> <coordinate> <ratio>, the node line of n cells on
# stdin (n, then the n+1 nodes), set on all three axes.  The centres are the
# metrics1 form of a non-periodic axis of at least three cells: interior
# midpoints and the cubic extrapolation of the end centres.  Prints REFUSED,
# or the orientation, slq_loc, the product's plane on its normal axis
# (prq_lo, prq_hi) and slq_pos.
SLC_DRIVER = """\
program drv
  use globals
  use grid_mod
  use slice_request
  implicit none
  character(32) :: arg
  integer :: n, k, ior, ierr, rfin(3), idx(3), bx(3,1)
  real, allocatable :: g(:), c(:)
  real :: p
  read(*,*) n
  allocate( g(n+1), c(n+2) )
  read(*,*) g
  do k=2, n+1
    c(k) = 0.5*( g(k) + g(k-1) )
  end do
  c(1) = 3.0*c(2) - 3.0*c(3) + c(4)
  c(n+2) = 3.0*c(n+1) - 3.0*c(n) + c(n-1)
  Nxp1 = n + 1
  Nyp1 = n + 1
  Nzp1 = n + 1
  Nxp2 = n + 2
  Nyp2 = n + 2
  Nzp2 = n + 2
  xg = g
  yg = g
  zg = g
  xc = c
  yc = c
  zc = c
  call get_command_argument( 1, arg )
  read(arg,*) ior
  call get_command_argument( 2, arg )
  read(arg,*) p
  call get_command_argument( 3, arg )
  read(arg,*) rfin(1)
  rfin = rfin(1)
  select case( ior )
  case( 3 )
    slc_xy_z(1) = p
  case( 2 )
    slc_xz_y(1) = p
  case default
    slc_yz_x(1) = p
  end select
  ierr = 0
  call slc_resolve( ierr )
  if( ierr .ne. 0 ) then
    write(*,'(a)') 'REFUSED'
    stop
  end if
  idx = n*rfin
  bx = 0
  call prq_build( idx, rfin, 0, bx, bx, bx, .false. )
  write(*,'(a,4(1x,i0),1x,es24.16)') 'SLICE', slq_or(1), slq_loc(1), &
    prq_lo(ior,1), prq_hi(ior,1), slq_pos(1)
end program drv
"""

# Spacings 100, 150, 225, 337.5 from the face 0 (growing away from it by 1.5):
# centres 50, 175, 362.5, 643.75; the cubic ghost centre is 3*50 - 3*175 +
# 362.5 = -12.5, so the midpoint of the ghost and the first centre, 18.75, lies
# above the face and a request in [0, 18.75] is nearer the ghost centre.
GROWING = "4\n0 100 250 475 812.5\n"
# Spacings 100, 80, 64, 51.2 (shrinking away from the face): centres 50, 140,
# 212, 269.6; the ghost centre is 150 - 420 + 212 = -58, the midpoint -4
# lies below the face.
SHRINKING = "4\n0 100 180 244 295.2\n"


@pytest.fixture(scope="module")
def slc_drv(tmp_path_factory):
    fc = os.environ.get("FC") or shutil.which("gfortran")
    if not fc:
        pytest.skip("no gfortran on the PATH (and FC unset)")
    d = tmp_path_factory.mktemp("slc")
    (d / "stubs.f90").write_text(SLC_STUBS)
    (d / "drv.f90").write_text(SLC_DRIVER)
    shutil.copy(src_tree.path("slice_request.f"), d / "slice_request.f")
    r = subprocess.run([fc, "-fdefault-real-8", "-o", "drv", "stubs.f90",
                        "slice_request.f", "drv.f90"],
                       cwd=str(d), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return str(d / "drv")


def _resolve(drv, line, orient, p, ratio=1):
    r = subprocess.run([drv, str(orient), repr(p), str(ratio)], input=line,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    last = r.stdout.strip().splitlines()[-1]
    if last == "REFUSED":
        return r.stdout
    f = last.split()
    return int(f[2]), int(f[3]), int(f[4]), float(f[5])


@pytest.mark.parametrize("orient", [1, 2, 3])
@pytest.mark.parametrize("p", [0.0, 10.0, 18.0])
def test_slc_resolve_places_the_first_half_cell_on_the_first_cell(
        slc_drv, orient, p):
    """At or above the lower face and nearer the ghost centre than the first
    interior one: the first interior cell (index 2, plane 0, centre 50), on
    each of the three orientations."""
    assert _resolve(slc_drv, GROWING, orient, p) == (2, 0, 0, 50.0)


@pytest.mark.parametrize("orient", [1, 2, 3])
def test_slc_resolve_refuses_a_request_below_the_lower_face(slc_drv, orient):
    key = {1: "slc_yz_x", 2: "slc_xz_y", 3: "slc_xy_z"}[orient]
    out = _resolve(slc_drv, GROWING, orient, -5.0)
    assert isinstance(out, str) and "Error: bad value for " + key in out, out


def test_slc_resolve_refuses_below_the_face_where_the_snap_is_interior(
        slc_drv):
    """On SHRINKING the request -2 lies below the face but nearer the first
    interior centre than the ghost one: the face decides, not the snap."""
    out = _resolve(slc_drv, SHRINKING, 3, -2.0)
    assert isinstance(out, str) and "Error: bad value for slc_xy_z" in out
    assert _resolve(slc_drv, SHRINKING, 3, 0.0) == (2, 0, 0, 50.0)


@pytest.mark.parametrize("p, loc, pos", [(18.75, 2, 50.0), (60.0, 2, 50.0),
                                         (112.0, 2, 50.0), (112.5, 3, 175.0),
                                         (200.0, 3, 175.0),
                                         (643.75, 5, 643.75)])
def test_slc_resolve_keeps_the_nearest_interior_centre(slc_drv, p, loc, pos):
    """The nearer centre, the upper one on a tie (18.75 is the tie of the
    ghost and the first interior centre, 112.5 that of the first two
    interior ones), as before the lower-end rule."""
    assert _resolve(slc_drv, GROWING, 3, p) == (loc, loc - 2, loc - 2, pos)


def test_slc_resolve_refuses_above_the_last_centre(slc_drv):
    out = _resolve(slc_drv, GROWING, 3, 700.0)
    assert isinstance(out, str) and "Error: bad value for slc_xy_z" in out


def test_the_first_cell_is_plane_ratio_half_on_a_refined_engine(slc_drv):
    """prq_build(): base cell 0 at the ratio 2 is the finest plane 1, the
    upper of the two cells at its centre."""
    assert _resolve(slc_drv, GROWING, 3, 10.0, ratio=2) == (2, 1, 1, 50.0)


# The z node line grid_generation writes for z0 0, z1 16000, Nz 16, i_type_z
# 2, dz0 1200, dz1 300, z_trans1 5000, z_trans2 16000 (read from its grid.dat
# in double precision): the start region is formed downward from z_trans1, so
# the first node lies 9.1e-13 above the stated face z0 0.
ROUNDED_FACE = ("16\n9.094947017729282e-13 352.6387395476322 786.4492264292712 "
                "1320.1158870176669 1976.6240011271188 2784.249689073126 "
                "3777.777777777778 5000.0 6222.222222222223 7444.444444444444 "
                "8666.666666666666 9888.888888888889 11111.111111111111 "
                "12333.333333333332 13555.555555555555 14777.777777777777 "
                "16000.0\n")


@pytest.mark.parametrize("orient", [1, 2, 3])
def test_slc_resolve_takes_the_stated_face_where_the_first_node_rounds_above(
        slc_drv, orient):
    """A request at the face grid.inp states (0.0, which validate_deck.py
    admits) lies below g(1) by the line's rounding only: the first interior
    cell, not a refusal."""
    loc, lo, hi, _pos = _resolve(slc_drv, ROUNDED_FACE, orient, 0.0)
    assert (loc, lo, hi) == (2, 0, 0)


def test_slc_resolve_admits_the_rounding_of_the_face_and_no_more(slc_drv):
    """The allowance is np1*eps*max(|g(1)|, |g(np1)|): 5*eps*812.5 = 9.0e-13
    on GROWING, 17*eps*16000 = 6.0e-11 on ROUNDED_FACE."""
    assert _resolve(slc_drv, GROWING, 3, -4.0e-13) == (2, 0, 0, 50.0)
    out = _resolve(slc_drv, GROWING, 3, -2.0e-12)
    assert isinstance(out, str) and "Error: bad value for slc_xy_z" in out
    out = _resolve(slc_drv, ROUNDED_FACE, 3, -1.0e-10)
    assert isinstance(out, str) and "Error: bad value for slc_xy_z" in out
