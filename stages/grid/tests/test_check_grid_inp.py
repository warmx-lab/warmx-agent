"""check_grid_inp.py must read grid.inp as grid_generation reads it.

The checker mirrors the program's text prescan (grid_keys.f gkey_prescan()),
its parser (param_reader.f read_params()), the class rule of its key table
(grid_keys.f gkey_check_class()), the box rules of grid_cartesian.f (the count
dispatch of issue #195: an axis count is COMPUTED if and only if its count
keyword is absent, all three axes alike; `sf*_max` is only the stretch ceiling;
a count together with `sf*_max` is a fatal stop; `i_type_<a>` is required
exactly when `<a>_trans1` AND `N<a>` are both present), the range rules of the
topography sources and the cross-deck rules against the solver deck.  The
cases below pin that model from both sides: every shipped grid.inp, and every
shipped solver deck against its grid.inp, must stay clean (any violation raised
on them is an over-refusal), and each documented refusal class must still be
reported.

The checker is invoked as a subprocess, so its exit-status contract (0 = no
errors, 1 = at least one error) is exercised together with its report text.
Every synthetic deck is written to pytest's tmp_path; the corpus arms FAIL
(never skip) when the shipped decks are not found.
"""
import glob
import math
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
EXAMPLES = os.path.join(REPO, "skill", "examples")
CHECKER = os.path.join(SCRIPTS, "check_grid_inp.py")

# a run-verified 2-D layout (the LambLine2D shape): explicit counts on all
# three axes, no transitions, no stretching -- the quiet baseline every
# negative case below perturbs on ONE axis.
BASE = """Nx            512
Ny            1
Nz            120
xL            6.400e+05
yL            5.000e+02
z0            0.0
z1            6.000e+04
"""

TERRAIN = BASE + """i_grid        2
lat_ref       -30.25
lon_ref       -70.74
"""

GAUSS = BASE + """i_grid        2
i_topo        2
gauss_height  500.0
gauss_width_x 10000.0
"""

#: every tracked grid.inp: the examples, the validate assets and the vehicle
#: of the reflect gate
MESHES = sorted(
    glob.glob(os.path.join(EXAMPLES, "**", "grid.inp"), recursive=True)
    + glob.glob(os.path.join(REPO, "skill", "stages", "validate", "assets",
                             "*.grid.inp"))
    + glob.glob(os.path.join(REPO, "skill", "stages", "validate", "scripts",
                             "**", "grid.inp"), recursive=True))


def _mesh_for(deck):
    """The grid.inp a solver deck is built with: its own directory first, then
    the nearest ancestor that carries one, bounded at examples/ (a multi-case
    example keeps one mesh deck at the group root)."""
    d = os.path.dirname(os.path.abspath(deck))
    root = os.path.abspath(EXAMPLES)
    while True:
        cand = os.path.join(d, "grid.inp")
        if os.path.isfile(cand):
            return cand
        if d == root or os.path.dirname(d) == d:
            return None
        d = os.path.dirname(d)


#: every shipped solver deck that a grid.inp serves, with that grid.inp
PAIRS = sorted((deck, _mesh_for(deck)) for deck in glob.glob(
    os.path.join(EXAMPLES, "**", "warmx*.inp"), recursive=True)
    if _mesh_for(deck))


def _rel(p):
    return os.path.relpath(p, REPO)


def run_check(tmp_path, deck, warmx=None, name="grid.inp", raw=False):
    """(rc, n_error, n_warn, stdout) for one deck text; `warmx` is written
    beside it as the solver deck of the cross-deck rules."""
    p = tmp_path / name
    if raw:
        p.write_bytes(deck)
    else:
        p.write_text(deck)
    if warmx is not None:
        (tmp_path / "warmx.inp").write_text(warmx)
    r = subprocess.run([sys.executable, CHECKER, str(p)],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = r.stdout.decode()
    m = re.search(r"result: (PASS|FAIL) \((\d+) error, (\d+) warn\)", out)
    assert m, "checker printed no result line:\n" + out
    return r.returncode, int(m.group(2)), int(m.group(3)), out


def drop(deck, key):
    """Remove the record whose first token is `key`."""
    return "".join(l for l in deck.splitlines(True)
                   if l.split()[:1] != [key])


# --------------------------------------------------------------------------
# regression gate: the shipped decks stay clean
# --------------------------------------------------------------------------
def test_the_corpus_is_not_empty():
    """Anti-vacuity: the converted decks are found, terrain ones among them,
    and the example solver decks find their grid.inp."""
    assert len(MESHES) >= 54, MESHES
    assert any("i_grid" in open(m).read() for m in MESHES)
    assert len(PAIRS) >= 35, PAIRS


@pytest.mark.parametrize("mesh", MESHES, ids=[_rel(m) for m in MESHES])
def test_every_shipped_grid_inp_is_clean(tmp_path, mesh):
    r = subprocess.run([sys.executable, CHECKER, mesh],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = r.stdout.decode()
    assert r.returncode == 0 and "result: PASS (0 error, 0 warn)" in out, out


@pytest.mark.parametrize("deck,mesh", PAIRS, ids=[_rel(d) for d, _m in PAIRS])
def test_every_shipped_solver_deck_agrees_with_its_grid_inp(deck, mesh):
    """The cross-deck rules (i_grid, R_earth, the periodic keys) on every
    example case against the grid.inp it is built with."""
    r = subprocess.run([sys.executable, CHECKER, mesh, "--deck", deck],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = r.stdout.decode()
    assert r.returncode == 0 and "result: PASS (0 error, 0 warn)" in out, out


@pytest.mark.parametrize("deck", [BASE, TERRAIN, GAUSS],
                         ids=["cartesian", "dataset", "gaussian"])
def test_the_baselines_are_clean(tmp_path, deck):
    """The synthetic baselines the negative cases perturb must pass."""
    rc, nerr, nwarn, out = run_check(tmp_path, deck)
    assert rc == 0 and nerr == 0 and nwarn == 0, out


# --------------------------------------------------------------------------
# the count dispatch (grid_cartesian.f count_dispatch block)
# --------------------------------------------------------------------------
def test_no_count_and_no_transitions_fails(tmp_path):
    """Nx absent puts the axis on the computed path; a single zone with no
    stretching direction has no rule in outline_s() (i_sdx1 defaults to -9)."""
    rc, nerr, _nw, out = run_check(tmp_path, drop(BASE, "Nx"))
    assert rc == 1 and nerr >= 1
    assert "zone 1 of the x axis has no stretching direction" in out


#: a computed single z zone: z0, z1 from BASE, no Nz and no transitions
ONE_ZONE = drop(BASE, "Nz")


@pytest.mark.parametrize("extra", [
    "dz1          50.0\ni_sdz1       1\n",
    "dz2          500.0\ni_sdz1       -1\n",
    "dz1          500.0\ni_sdz1       0\n",
], ids=["expanding", "contracting", "uniform"])
def test_a_computed_single_zone_passes(tmp_path, extra):
    """outline_s() builds a single computed zone from its stretching direction
    and one end spacing (grid_cartesian.f count_dispatch block); the program
    builds each of these."""
    rc, nerr, nwarn, out = run_check(tmp_path, ONE_ZONE + extra)
    assert rc == 0 and nerr == 0 and nwarn == 0, out


@pytest.mark.parametrize("extra,phrase", [
    ("dz1          50.0\n", "zone 1 of the z axis has no stretching direction"),
    ("i_sdz1       1\n",
     "zone 1 of the z axis is stretched (i_sdz1 = 1) and has no end spacing; "
     "state dz1 or dz2"),
    ("i_sdz1       0\n",
     "zone 1 of the z axis is uniform and neither dz1 nor dz2 is stated; state "
     "dz1, dz2 or dz0"),
], ids=["no-direction", "stretched-no-spacing", "uniform-no-spacing"])
def test_a_computed_single_zone_without_its_inputs_fails(tmp_path, extra,
                                                         phrase):
    rc, _ne, _nw, out = run_check(tmp_path, ONE_ZONE + extra)
    assert rc == 1 and phrase in out, out


@pytest.mark.parametrize("extra,remedy", [
    ("", "state dx2, dx3 or dx0"),
    ("i_sdx1 1\ndx1 100.0\n", "state dx2 or dx3"),
], ids=["dx0-admitted", "dx0-contradicted"])
def test_the_uniform_core_remedy_names_dx0_where_it_is_admitted(tmp_path, extra,
                                                                remedy):
    """grid_cartesian.f gcrt_zones(): a uniform core of three zones without a
    spacing; dx0 is named as a remedy only where no stated direction of the
    three zones contradicts it (a stated i_sdx1 1 would refuse dx0)."""
    deck = ("x0 0.0\nx1 8000.0\nx_trans1 2000.0\nx_trans2 6000.0\n" + extra +
            "Ny 1\ny0 -500.0\ny1 500.0\nNz 4\nz0 0.0\nz1 4000.0\n")
    rc, _ne, _nw, out = run_check(tmp_path, deck)
    assert rc == 1 and ("is uniform and neither dx2 nor dx3 is stated; %s\""
                        % remedy) in out, out


def test_a_direction_its_two_end_spacings_contradict_is_reset(tmp_path):
    """Two stated end spacings set the zone's direction, the last zone's too
    (grid_cartesian.f gcrt_zones()): the program warns, resets i_sdz1 to 1
    and builds the expanding zone."""
    rc, nerr, nwarn, out = run_check(
        tmp_path, ONE_ZONE + "dz1          50.0\ndz2          60.0\ni_sdz1       0\n")
    assert rc == 0 and nerr == 0 and nwarn == 1, out
    assert "i_sdz1 = 0 contradicts dz1, dz2 -- the program resets it to 1" in out


#: a computed single x zone over 10 km (the gate's box-property and refusal
#: forms of issue #1081), y and z given
X_ZONE = ("x0 0.0\nx1 10000.0\nNy 1\ny0 -500.0\ny1 500.0\nNz 4\nz0 0.0\n"
          "z1 4000.0\n")


@pytest.mark.parametrize("extra", [
    "dx1 100.0\ndx2 400.0\n",
    "dx1 200.0\ndx2 200.0\n",
], ids=["two-spacings-expanding", "two-spacings-uniform"])
def test_two_end_spacings_give_a_single_zone_its_direction(tmp_path, extra):
    """Two stated end spacings set the direction of a computed single zone
    with no i_sd<a>1 (grid_cartesian.f gcrt_zones() sd_consistency block);
    the program builds both (forms P11a, P11b)."""
    rc, nerr, nwarn, out = run_check(tmp_path, X_ZONE + extra)
    assert rc == 0 and nerr == 0 and nwarn == 0, out


@pytest.mark.parametrize("deck,phrase", [
    (X_ZONE.replace("x1 10000.0", "x1 300.0") + "dx1 100.0\ndx2 400.0\n",
     "zone 1 of the x axis (length 300) cannot hold its end spacings 100 and 400"),
    (X_ZONE + "x_trans1 9950.0\ndx1 100.0\ndx2 100.0\ndx3 99.5\ni_sdx1 0\n"
     "i_sdx2 1\n",
     "zone 2 of the x axis (length 50) cannot hold its end spacings 99.5 and 99.5"),
    (X_ZONE + "x_trans1 9950.0\ndx1 100.0\ndx2 100.0\ndx3 60.0\ni_sdx1 0\n"
     "i_sdx2 -1\n",
     "zone 2 of the x axis (length 50) cannot hold its end spacings 99.5 and 60"),
    (X_ZONE + "x_trans1 5000.0\ndx1 100.0\ndx2 100.0\ni_sdx1 0\ni_sdx2 4\n",
     "zone 2 of the x axis has no stretching direction (i_sdx2 = 4"),
], ids=["between", "equal-shorter", "short-after-refit", "direction"])
def test_the_zone_refusals_of_outline_s(tmp_path, deck, phrase):
    """grid_cartesian.f seg_ends() refuses a stretched zone whose two end
    spacings its length cannot hold, the spacings as outline_s() holds them
    (a uniform zone refits its spacing to its length before the next zone
    reads it): one shorter than both, also where they are equal; a zone with
    no stretching direction after gcrt_zones() is refused."""
    rc, _ne, _nw, out = run_check(tmp_path, deck)
    assert rc == 1 and phrase in out, out


@pytest.mark.parametrize("spacings", ["dx1 10.0\ndx2 10.0\n", "dx1 10.0\ndx2 20.0\n"],
                         ids=["equal", "expanding"])
def test_two_end_spacings_alone_build_a_short_single_zone(tmp_path, spacings):
    """xL 1000 with dx1 10 and dx2 10 (or 20), no Nx and no i_sdx1: the
    sd_consistency block of gcrt_zones() sets the direction from the two
    spacings and outline_s() builds the zone (100 cells of 10, or through
    seg_ends()); the checker reads the direction as the program sets it."""
    deck = ("x0 0.0\nx1 1000.0\n" + spacings
            + "Ny 1\ny0 -500.0\ny1 500.0\nNz 4\nz0 0.0\nz1 4000.0\n")
    rc, nerr, nwarn, out = run_check(tmp_path, deck)
    assert rc == 0 and nerr == 0 and nwarn == 0, out


#: a 5-zone x axis over 100 km: refined zones 20..30 km (dx2) and from
#: x_trans3 to x_trans4 (dx4); outline_s() inserts a virtual zone at the
#: mid-point of 30 km and x_trans3, so its zone n past it is the deck's n-1
FIVE = ("x0 0.0\nx1 100000.0\nx_trans1 20000.0\nx_trans2 30000.0\n"
        "Ny 1\ny0 -500.0\ny1 500.0\nNz 4\nz0 0.0\nz1 4000.0\ndx2 500.0\n")


@pytest.mark.parametrize("extra,phrase", [
    ("x_trans3 60000.0\nx_trans4 70000.0\ndx4 500.0\ni_sdx5 4\n",
     "zone 5 of the x axis has no stretching direction (i_sdx5 = 4"),
    ("x_trans3 60000.0\nx_trans4 60400.0\ndx4 500.0\ndx5 600.0\ni_sdx4 1\n",
     "zone 4 of the x axis (length 400) cannot hold its end spacings 500 and 600"),
    ("x_trans3 30800.0\nx_trans4 70000.0\ni_sdx3 0\ndx4 500.0\n",
     "zone 3 (past its midpoint) of the x axis (length 400) "
     "cannot hold its end spacings 400 and 500"),
    ("x_trans3 60000.0\nx_trans4 70000.0\ndx4 500.0\ni_sdx3 4\n",
     "zone 3 (up to its midpoint) of the x axis has no stretching direction "
     "(i_sdx3 = 4"),
], ids=["direction", "seg-ends", "past-midpoint", "up-to-midpoint"])
def test_a_five_zone_refusal_names_the_decks_zone(tmp_path, extra, phrase):
    """The zones as grid_cartesian.f zone_name() names them, not as
    outline_s() counts them: its zone 6 is the deck's zone 5 (key i_sdx5),
    and its zones 3 and 4, on either side of the virtual boundary the deck
    does not state, are the two parts of zone 3 (stated uniform, its ends
    dx3 = dx4 = 500: the uniform part of 400 m is one cell of 400, and the
    part past the midpoint, 400 m long, is not longer than 500)."""
    rc, _ne, _nw, out = run_check(tmp_path, FIVE + extra)
    assert rc == 1 and phrase in out, out


@pytest.mark.parametrize("bridge", ["31000.0\ni_sdx3 0", "31000.0", "40000.0",
                                    "31010.0"],
                         ids=["two-cells-uniform", "two-cells", "ten-km",
                              "one-cell-halves"])
def test_the_second_half_of_a_bridge_takes_its_direction_from_its_spacings(
        tmp_path, bridge):
    """The second half of zone 3 of five takes its direction from its two
    end spacings once the first half passes it one
    (grid_cartesian.f outline_s()): two cells of 500 between cores of 500 (stated uniform or
    not) end the first half on 500, so the second half is uniform; a bridge
    of 10 km (its first half stretched, the spacing it passes not mirrored)
    and halves of one cell of 505 m (the second half its one cell) are not
    refused either.  The program builds all four."""
    rc, ne, _nw, out = run_check(
        tmp_path, FIVE + "x_trans3 " + bridge + "\nx_trans4 70000.0\ndx4 500.0\n"
        + "sfx_max 1.04\n")
    assert rc == 0 and ne == 0, out


@pytest.mark.parametrize("deck,phrase", [
    ("x0 0.0\nx1 12000.0\nx_trans1 3000.0\nx_trans2 9000.0\ndx2 1.0e-12\n",
     "dx2 = 1e-12 spaces zone 1 of the x axis at or below the rounding "
     "2.66454e-12 of its coordinates where its cells lie; raise dx2"),
    ("x0 1000000.0\nx1 1000000.000001\ndx1 1.0e-10\ni_sdx1 0\n",
     "dx1 = 1e-10 spaces zone 1 of the x axis at or below the rounding "
     "8.88178e-10 of its coordinates where its cells lie; raise dx1"),
    ("x0 0.0\nx1 12000.0\nx_trans1 3000.0\nx_trans2 9000.0\ndx3 5.0e-12\n",
     "dx3 = 5e-12 spaces zone 2 of the x axis at or below the rounding "
     "7.99361e-12 of its coordinates where its cells lie; raise dx3"),
    ("x0 0.0\nx1 12000.0\nx_trans1 3000.0\nx_trans2 9000.0\ndx0 1.0e-12\n",
     "dx0 = 1e-12 spaces zone 1 of the x axis at or below the rounding "
     "2.66454e-12 of its coordinates where its cells lie; raise dx0"),
    ("x0 1048575.9999999976\nx_trans1 1048576.0\nx1 1048586.0\n"
     "dx1 9.406358003616333e-10\ni_sdx1 0\ni_sdx2 1\nsfx_max 1.5\n",
     "the spacing 8.14907e-10 that zone 1 refits from dx1 spaces zone 1 of "
     "the x axis at or below the rounding 9.31323e-10 of its coordinates where "
     "its cells lie; raise dx1"),
    ("x0 -1048586.0\nx_trans1 -1048576.0\nx1 -1048575.9999999976\n"
     "dx2 9.406358003616333e-10\ni_sdx1 -1\ni_sdx2 0\nsfx_max 1.5\n",
     "the spacing 8.14907e-10 that zone 2 refits from dx2 spaces zone 2 of "
     "the x axis at or below the rounding 9.31323e-10 of its coordinates where "
     "its cells lie; raise dx2"),
    ("x0 1048575.99999998\nx_trans1 1048576.0\nx1 2097152.0\ndx1 1.05e-9\n"
     "i_sdx1 0\ni_sdx2 0\n",
     "the spacing 1.05387e-09 that zone 1 passes on from dx1 spaces zone 2 of "
     "the x axis at or below the rounding 1.86265e-09 of its coordinates where "
     "its cells lie; raise dx1"),
], ids=["stretched", "uniform", "passed-by-a-uniform-zone", "dx0",
        "refit-by-a-uniform-zone", "refit-by-the-last-zone",
        "refit-passed-on"])
def test_a_spacing_its_coordinates_cannot_resolve_is_refused(tmp_path, deck,
                                                             phrase):
    """grid_cartesian.f outline_s(): a spacing with a key at or below 4 eps
    times the coordinates where its cells lie (across a uniform zone: its
    larger end; at the end of a stretched zone it spaces: that end), named
    by its key, d<a>0 for the core it spaces; the refit a uniform zone lays
    is judged so across it and named as the refit of its key: zone 1, 2.6
    dx1 long below 2**20 at dx1 = 1.01*2**-30, is 3 cells of
    2.6*1.01/3*2**-30 = 8.149e-10, at or below 4 eps*2**20 = 2**-30, and so
    is its mirror image, the last zone above -2**20; a refit passed on is
    named as that refit and the zone that passed it on, with the key it
    replaced: 19 cells of 1.0539e-9 below 2**20 (above 2**-30; 19.07 cells
    of dx1, whole to the rounding of the coordinates over the spacing) lie
    in the uniform zone up to 2**21, across 4 eps*2**21 = 1.8626e-9."""
    rc, _ne, _nw, out = run_check(
        tmp_path, deck + "Ny 1\ny0 -500.0\ny1 500.0\nNz 4\nz0 0.0\nz1 4000.0\n")
    assert rc == 1 and phrase in out, out


@pytest.mark.parametrize("deck", [
    X_ZONE + "x_trans1 2000.0\nx_trans2 8000.0\ndx0 100.0\ndx1 100.0\n",
    X_ZONE.replace("x1 10000.0", "x1 12.7") + "x_trans1 2.7\ndx1 0.3\ni_sdx1 0\n"
    "dx3 0.3\ni_sdx2 1\n",
    X_ZONE.replace("x1 10000.0", "x1 1040.0") + "x_trans1 1000.0\ndx1 1000.0\n"
    "dx2 1.0\ni_sdx2 0\n",
    X_ZONE.replace("x0 0.0\nx1 10000.0", "x0 -1040.0\nx1 0.0")
    + "x_trans1 -1000.0\ndx2 1.0\ndx3 1000.0\ni_sdx1 0\n",
], ids=["equal-from-d0", "equal-to-rounding", "one-cell-left", "one-cell-right"])
def test_two_known_spacings_set_the_zone(tmp_path, deck):
    """A stretched zone reached with two equal known end spacings is uniform
    (zone 1 between dx1 and the core's dx0, both 100; zone 2 stated
    expanding between 2.7/9 and 0.3, one ulp apart), and a zone of the
    length of its larger spacing, at either end, is its one cell
    (grid_cartesian.f outline_s(), seg_ends()): the program builds all
    four."""
    rc, ne, _nw, out = run_check(tmp_path, deck)
    assert rc == 0 and ne == 0, out


def test_a_small_spacing_at_the_origin_is_resolved(tmp_path):
    """1.7272e-76 m growing from x0 = 0: the coordinates there resolve it
    (4 eps times 0), and the program builds the axis."""
    rc, ne, _nw, out = run_check(
        tmp_path, "x0 0.0\nx1 1000000.0\ndx1 1.7272e-76\ni_sdx1 1\n"
        "Ny 1\ny0 -500.0\ny1 500.0\nNz 4\nz0 0.0\nz1 4000.0\n")
    assert rc == 0 and ne == 0, out


def test_a_five_zone_stretched_zone_2_needs_its_far_spacing(tmp_path):
    """grid_cartesian.f five_zone block: the spacing at x_trans2 is d<a>3,
    or d<a>2 passed on by a uniform zone 2; a stated i_sdx2 1 leaves it no
    source and the program stops."""
    deck = FIVE + "x_trans3 60000.0\nx_trans4 70000.0\ndx4 500.0\ni_sdx2 1\n"
    rc, _ne, _nw, out = run_check(tmp_path, deck)
    assert rc == 1 and "you must specify dx3 for this case" in out, out
    rc, nerr, _nw, out = run_check(tmp_path, deck + "dx3 600.0\n")
    assert rc == 0 and nerr == 0, out


#: a computed x axis over 5 km whose zone 1 is uniform of the stated dx1
PASS_ON = X_ZONE.replace("x1 10000.0", "x1 5000.0") + "dx1 100.0\ni_sdx1 0\n"


@pytest.mark.parametrize("deck", [
    PASS_ON + "x_trans1 1000.0\ni_sdx2 1\n",
    PASS_ON + "x_trans1 1000.0\nx_trans2 2000.0\n",
    PASS_ON + "x_trans1 1000.0\nx_trans2 2000.0\nx_trans3 3000.0\ni_sdx2 1\n"
    "i_sdx3 0\ndx4 200.0\ni_sdx4 1\n",
    X_ZONE.replace("x1 10000.0", "x1 6000.0") + "x_trans1 1000.0\n"
    "x_trans2 2000.0\nx_trans3 3000.0\nx_trans4 4000.0\ndx2 100.0\n"
    "i_sdx4 0\ndx5 200.0\n",
], ids=["two-zone", "three-zone", "four-zone", "five-zone"])
def test_a_spacing_a_uniform_zone_passes_on_is_given(tmp_path, deck):
    """grid_cartesian.f gcrt_zones() passes the spacing of a uniform zone to
    its unstated end before the layout rules read the spacings: zone 2 of
    the two- and four-zone decks takes dx2 from zone 1 (zone 3 of the four
    gives dx3 from dx4), the three-zone deck its dx2 from zone 1, the
    five-zone deck its dx4 from zone 4.  The program builds each (40, 44,
    32 and 44 cells)."""
    rc, nerr, nwarn, out = run_check(tmp_path, deck)
    assert rc == 0 and nerr == 0 and nwarn == 0, out


def test_a_zone_no_uniform_zone_gives_a_spacing_is_refused(tmp_path):
    """A stretched zone 1 passes nothing on: zone 2 of two has no spacing
    and the program stops ("you must specify dx2 or dx3 for this case")."""
    deck = (X_ZONE.replace("x1 10000.0", "x1 5000.0")
            + "dx1 100.0\ni_sdx1 1\nx_trans1 1000.0\ni_sdx2 1\n")
    rc, _ne, _nw, out = run_check(tmp_path, deck)
    assert rc == 1 and "zone 2 has no spacing (give dx2 or dx3" in out, out


def _checker_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("cgi", CHECKER)
    cgi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cgi)
    return cgi


def test_a_count_from_a_spacing_rounds_within_four_ulp():
    """The count rule of grid_cartesian.f whole_count(): 2.1/0.3 is
    7.000000000000001 in binary64, 7 cells and not 8; a quotient whole to
    within 4 ulp of the quotient plus the coordinates' magnitude over the
    spacing is that whole number, one farther takes the ceiling."""
    cgi = _checker_module()
    eps = sys.float_info.epsilon
    assert 2.1 / 0.3 > 7.0
    assert cgi._zone_count(0.0, 2.1, 0.3) == 7
    assert cgi._zone_count(0.0, 1.1, 0.1) == 11
    assert cgi._zone_count(0.0, 1.0, 0.3) == 4
    assert cgi._zone_count(0.0, 9950.0, 100.0) == 100
    # b0 0, b1 = q, d 1: the band is 4 eps (q + q) = 88 eps about 11
    assert cgi._zone_count(0.0, 11.0 * (1.0 + 8.0 * eps), 1.0) == 11
    assert cgi._zone_count(0.0, 11.0 * (1.0 + 20.0 * eps), 1.0) == 12


def test_a_count_scales_its_rounding_with_the_coordinates():
    """10000.1 .. 10001.2 at 0.1: the difference of the two coordinates
    carries their rounding (about 1.8e-12 m each), so the quotient is
    11.000000000003638, 3.6e-12 from 11, far outside 4 ulp of 11 but
    inside 4 eps (q + 10001.2/0.1) = 8.9e-11: 11 cells, as at the origin."""
    cgi = _checker_module()
    q = (10001.2 - 10000.1) / 0.1
    assert abs(q - 11.0) > 4.0 * sys.float_info.epsilon * q
    assert abs(q - 11.0) <= 4.0 * sys.float_info.epsilon * (q + 10001.2 / 0.1)
    assert cgi._zone_count(10000.1, 10001.2, 0.1) == 11


@pytest.mark.parametrize("deck,phrase", [
    # zone 1 uniform of 2.1 keeps dx1 0.3 (2.1/7); zone 2 (0.28) then
    # cannot hold 0.3 and 0.1 (with 8 cells its 0.2625 would fit)
    ("x0 0.0\nx_trans1 2.1\nx1 2.38\ndx1 0.3\ni_sdx1 0\ndx3 0.1\ni_sdx2 -1\n",
     "zone 2 of the x axis (length 0.28) cannot hold its end spacings 0.3 and 0.1"),
    # zone 1 of zero length passes dx1 100 on; zone 2 (150) cannot hold
    # 100 and 400
    ("x0 0.0\nx_trans1 0.0\nx1 150.0\ndx1 100.0\ni_sdx1 0\ndx3 400.0\ni_sdx2 1\n",
     "zone 2 of the x axis (length 150) cannot hold its end spacings 100 and 400"),
    # a stretched zone 1 of zero length passes dx1 100 on as well; zone 2,
    # stated growing or shrinking, then holds 100 and 100 over 50 m
    ("x0 0.0\nx1 50.0\nx_trans1 0.0\ndx1 100.0\ni_sdx1 1\ndx3 100.0\n"
     "i_sdx2 1\n",
     "zone 2 of the x axis (length 50) cannot hold its end spacings 100 and 100"),
    ("x0 0.0\nx1 50.0\nx_trans1 0.0\ndx1 100.0\ni_sdx1 1\ndx3 100.0\n"
     "i_sdx2 -1\n",
     "zone 2 of the x axis (length 50) cannot hold its end spacings 100 and 100"),
    # zone 1 uniform of 1.1 m at 0.1 m near 10 km: 11 cells (the rounding
    # scaled with the coordinates), so zone 2 (0.095) cannot hold 0.1, 0.05
    ("x0 10000.1\nx_trans1 10001.2\nx1 10001.295\ndx1 0.1\ni_sdx1 0\n"
     "dx3 0.05\ni_sdx2 -1\n",
     "zone 2 of the x axis (length 0.095) cannot hold its end spacings 0.1 and 0.05"),
], ids=["whole-quotient", "zero-length", "zero-length-grows",
        "zero-length-shrinks", "whole-quotient-far"])
def test_the_spacing_a_uniform_zone_passes_on(tmp_path, deck, phrase):
    """outline_s(): the count of a uniform zone by whole_count(), and a
    zone of zero length, uniform or stretched, taking no cell and passing
    its spacing on to an unstated end, as the next zone's seg_ends() reads
    it."""
    rc, _ne, _nw, out = run_check(
        tmp_path, deck + "Ny 1\ny0 -500.0\ny1 500.0\nNz 4\nz0 0.0\nz1 4000.0\n")
    assert rc == 1 and phrase in out, out


@pytest.mark.parametrize("deck", [
    "x_trans2 10000.000000000002\nx1 20000.0\ni_sdx3 0\ni_sdx2 0\n",
    "x1 10000.000000000002\ni_sdx2 0\n",
    "x1 10000.000000000002\ni_sdx2 -1\n",
], ids=["uniform", "uniform-last", "shrinking"])
def test_a_zone_within_the_rounding_of_its_coordinates_is_refused(tmp_path,
                                                                  deck):
    """outline_s(): zone 2 from 1e4 to the next double, 1.8e-12 m, lies within
    the rounding 4 eps (1.8e-12 + 1e4) = 8.9e-12 of its coordinates and is
    refused whatever its direction, before its count is formed."""
    xl = 10000.000000000002 - 10000.0
    tol = 4.0 * sys.float_info.epsilon * (xl + 10000.000000000002)
    assert 0.0 < xl <= tol
    rc, nerr, _nw, out = run_check(
        tmp_path, "x0 0.0\nx_trans1 10000.0\ndx1 100.0\ndx2 100.0\ni_sdx1 0\n"
        + deck + "Ny 1\ny0 -500.0\ny1 500.0\nNz 4\nz0 0.0\nz1 4000.0\n")
    assert rc == 1 and nerr == 1, out
    assert ("zone 2 of the x axis (length %g) lies within the rounding %g of its "
            "coordinates; lengthen the zone or make its two ends equal"
            % (xl, tol)) in out, out


def _reset(d1, d2, stated):
    """The sd_consistency rule of grid_cartesian.f gcrt_zones() on one zone
    with both end spacings, as (direction set, whether the program warns):
    it warns on a stated value of the wrong sign, or other than 0 where the
    two spacings are equal, and resets a value beyond 1 silently."""
    diff = d2 - d1
    if diff < 0.0:
        return -1, stated >= 0
    if diff == 0.0:
        return 0, stated != 0
    return 1, stated <= 0


@pytest.mark.parametrize("d1,d2,stated", [
    (50.0, 60.0, 2), (50.0, 60.0, -2), (50.0, 50.0, 2), (60.0, 50.0, -2),
    (60.0, 50.0, 0), (50.0, 60.0, 1),
], ids=["up-2", "up-minus2", "equal-2", "down-minus2", "down-0", "up-1"])
def test_the_three_reset_warnings_are_the_programs(tmp_path, d1, d2, stated):
    """A stated |i_sd<a>1| >= 2 that the two spacings decide is reset, and
    warned on exactly where the program prints "incorrect value"; the range
    rule of outline_s() reads the direction after the reset."""
    want, warns = _reset(d1, d2, stated)
    deck = ("Nx 4\nxL 1000.0\nNy 1\nyL 100.0\nz0 0.0\nz1 1000.0\n"
            "dz1 %r\ndz2 %r\ni_sdz1 %d\n" % (d1, d2, stated))
    rc, nerr, nwarn, out = run_check(tmp_path, deck)
    assert rc == 0 and nerr == 0 and nwarn == int(warns), out
    if warns:
        assert ("i_sdz1 = %d contradicts dz1, dz2 -- the program resets it "
                "to %d" % (stated, want)) in out, out


def test_a_stated_direction_two_spacings_decide_is_not_refused(tmp_path):
    """gcrt_zones() resets an out-of-range stated i_sd<a>n that two stated
    end spacings decide before outline_s() reads it; it warns only on a
    value of the wrong sign (i_sdx1 5 on an expanding zone is reset to 1
    silently, -1 with a warning), and the program builds the zone."""
    rc, nerr, nwarn, out = run_check(
        tmp_path, X_ZONE + "dx1 100.0\ndx2 400.0\ni_sdx1 5\n")
    assert rc == 0 and nerr == 0 and nwarn == 0, out
    rc, nerr, nwarn, out = run_check(
        tmp_path, X_ZONE + "dx1 100.0\ndx2 400.0\ni_sdx1 -1\n")
    assert rc == 0 and nerr == 0 and nwarn == 1, out
    assert "i_sdx1 = -1 contradicts dx1, dx2 -- the program resets it to 1" in out


@pytest.mark.parametrize("extra", [
    "Nz            120\ndz0          500.0\n",
    "dz0          500.0\n",
    "dz0          500.0\ni_sdz1       0\n",
    "Nz            120\ndz0          500.0\ndz1          500.0\n",
], ids=["count", "computed", "computed-sd0", "count-dz1"])
def test_a_single_zone_d0_is_uniform_with_or_without_a_count(tmp_path, extra):
    """d<a>0 on a single zone makes it uniform of that spacing, both end
    spacings d<a>0 (grid_cartesian.f gcrt_d0(), gcrt_zones()): the program
    builds each of these."""
    rc, nerr, nwarn, out = run_check(tmp_path, ONE_ZONE + extra)
    assert rc == 0 and nerr == 0 and nwarn == 0, out


@pytest.mark.parametrize("extra,phrase", [
    ("dz0          500.0\ni_sdz1       -1\n",
     "Bad input for i_sdz1 when dz0 is also input"),
    ("Nz            100\ndz0          500.0\n", "covers only part of the z"),
    ("Nz            130\ndz0          500.0\n", "dz0 is too large"),
], ids=["stretched", "count-partial", "count-over"])
def test_a_single_zone_d0_refusals(tmp_path, extra, phrase):
    rc, _ne, _nw, out = run_check(tmp_path, ONE_ZONE + extra)
    assert rc == 1 and phrase in out, out


#: z over 0..60 km with x and y given (ONE_ZONE), and its 3-zone form on a
#: count: dz0 500 m between 10 and 40 km
COUNT3 = ONE_ZONE + ("Nz 100\ni_type_z 1\ndz0 500.0\nz_trans1 1.0e4\n"
                     "z_trans2 4.0e4\n")


@pytest.mark.parametrize("extra,unread", [
    ("Nz 100\ndz1 600.0\ndz2 6000.0\ni_sdz1 1\n",
     "Nz = 100 on one z zone builds 100 uniform cells, of spacing 600, so the "
     "program does not read dz2 = 6000, i_sdz1 = 1"),
    ("Nz 100\ndz1 600.0\ni_sdz1 0\n", None),
    ("Nz 100\ndz0 600.0\ndz1 100.0\n",
     "dz0 sets both end spacings of the one z zone, of spacing 600, so the "
     "program does not read dz1 = 100 (grid_cartesian.f gcrt_zones())"),
    ("dz0 600.0\ndz2 100.0\n",
     "dz0 sets both end spacings of the one z zone, of spacing 600, so the "
     "program does not read dz2 = 100 (grid_cartesian.f gcrt_zones())"),
], ids=["count", "count-consistent", "count-d0", "computed-d0"])
def test_a_single_zone_built_uniform_names_what_it_does_not_read(tmp_path, extra,
                                                                 unread):
    """On one zone a given count builds N<a> uniform cells of the extent over
    N<a> (60 km / 100 = 600 m), and d<a>0 sets both end spacings
    (grid_cartesian.f gcrt_d0(), gcrt_zones(), outline_n()): a stated end
    spacing that differs, or a direction other than 0 on the count, is a
    WARN; a stated value equal to the built one is not."""
    rc, nerr, nwarn, out = run_check(tmp_path, ONE_ZONE + extra)
    assert rc == 0 and nerr == 0, out
    if unread is None:
        assert nwarn == 0, out
    else:
        assert nwarn == 1 and unread in out, out


@pytest.mark.parametrize("extra,unread", [
    ("", None),
    ("dz1 20.0\ndz4 300.0\n", "dz1 = 20, dz4 = 300"),
    ("dz1 100.0\ndz4 900.0\n", "dz4 = 900"),
], ids=["plain", "outer-ends", "type-2"])
def test_a_count_reads_d0_and_the_transitions_alone(tmp_path, extra, unread):
    """A given count on the 3-zone layout builds the axis from d<a>0 and the
    transitions (grid_cartesian.f outline_n()), reading d<a>1 only under
    i_type_<a> 2 (outline_n_start()): an outer end spacing is a WARN (a
    core end spacing other than d<a>0 is refused: the core-spacing test
    below)."""
    deck = COUNT3 + extra
    if "900" in extra:
        deck = deck.replace("i_type_z 1", "i_type_z 2").replace("Nz 100", "Nz 140")
    rc, nerr, nwarn, out = run_check(tmp_path, deck)
    assert rc == 0 and nerr == 0, out
    if unread is None:
        assert nwarn == 0, out
    else:
        assert nwarn == 1 and ("so the program does not read %s (grid_cartesian.f "
                               "gcrt_d0(), outline_n(); omit Nz" % unread) in out, out


#: a 3-zone x axis over 10 km, the refined zone 2 from 4 to 6 km
#: (THREE_D0 % x_trans2; 4000.0 gives zone 2 zero length) with dx0 100 m,
#: its count computed unless a row states one
THREE_D0 = ("x0 0.0\nx1 10000.0\nx_trans1 4000.0\nx_trans2 %s\ndx0 100.0\n"
            "Ny 1\ny0 -500.0\ny1 500.0\nNz 4\nz0 0.0\nz1 4000.0\n")


@pytest.mark.parametrize("trans2,extra,refused", [
    ("6000.0", "", None),
    ("6000.0", "dx2 100.0\n", None),
    ("6000.0", "dx2 100.0\ndx3 100.0\ni_sdx2 0\n", None),
    ("6000.0", "dx2 50.0\n", "dx2 = 50"),
    ("6000.0", "dx3 50.0\n", "dx3 = 50"),
    ("6000.0", "dx3 50.0\ni_sdx2 0\n", "dx3 = 50"),
    ("6000.0", "dx2 100.0\ndx3 80.0\n", "dx3 = 80"),
    ("4000.0", "dx2 50.0\n", "dx2 = 50"),
    ("6000.0", "Nx 140\ni_type_x 1\ndx3 50.0\n", "dx3 = 50"),
], ids=["d0", "d2-equal", "d2-d3-equal", "d2", "d3", "d3-sd0", "d2-d3",
        "zero-length", "count"])
def test_the_core_of_three_zones_has_one_spacing(tmp_path, trans2, extra,
                                                 refused):
    """d<a>0 is the one spacing of the core of a 3-zone axis
    (grid_cartesian.f gcrt_zones()): a stated d<a>2 or d<a>3 equal to it
    passes, one that differs is refused with the program's text naming both
    keys, on a computed and a given count and whatever the core's direction
    or length."""
    rc, nerr, nwarn, out = run_check(tmp_path, THREE_D0 % trans2 + extra)
    if refused is None:
        assert rc == 0 and nerr == 0 and nwarn == 0, out
    else:
        assert rc == 1 and ("dx0 = 100 and %s both state the spacing of the "
                            "core of the three x zones" % refused) in out, out


#: i_type_x 2 on a count: the start region 0..369 m from dx1 64 m to dx0
#: 125 m takes 4 cells (ratio 1.25), the uniform zone 8; the second
#: stretched region of 100 m is shorter than dx0
TYPE2 = ("x0 0.0\nx1 1469.0\nx_trans1 369.0\nx_trans2 1369.0\ndx0 125.0\n"
         "dx1 64.0\ni_type_x 2\nNy 1\ny0 -500.0\ny1 500.0\nNz 4\nz0 0.0\n"
         "z1 4000.0\n")


def _type2_counts(L1, dx0, dx1, n_uniform, n):
    """(n1, n2) of outline_n_start() in closed form: the start region of
    length L1 from dx1 to dx0 takes the nearest integer to
    1 + ln(dx0/dx1)/ln((L1 - dx1)/(L1 - dx0)), the second region the rest."""
    m = 1.0 + math.log(dx0 / dx1) / math.log((L1 - dx1) / (L1 - dx0))
    n1 = int(math.floor(m + 0.5))
    return n1, n - n_uniform - n1


@pytest.mark.parametrize("deck,nx", [
    (TYPE2, 14),
    ("x0 0.0\nx1 1000.0\nx_trans1 300.0\nx_trans2 900.0\ndx0 100.0\ndx1 50.0\n"
     "i_type_x 2\nNy 1\ny0 -500.0\ny1 500.0\nNz 4\nz0 0.0\nz1 4000.0\n", 12),
], ids=["type2-125", "type2-100"])
def test_an_i_type_2_count_gives_a_short_second_region_one_cell(tmp_path, deck,
                                                               nx):
    """grid_cartesian.f outline_n_start(): the second stretched region,
    not longer than dx0 (100 m against 125 m and 100 m), has a ratio only
    with one cell (has_ratio()); a count that leaves it two or more is
    refused naming the count that gives it one, and that count builds."""
    t = dict(re.findall(r"(\S+) (\S+)", deck))
    x0, x1, t1, t2 = (float(t[k]) for k in ("x0", "x1", "x_trans1", "x_trans2"))
    dx0, dx1 = float(t["dx0"]), float(t["dx1"])
    n_uni = int(math.floor((t2 - t1) / dx0 + 0.5))
    n1, n2 = _type2_counts(t1 - x0, dx0, dx1, n_uni, nx)
    assert n2 >= 2 and x1 - t2 <= (t2 - t1) / n_uni
    rc, _ne, _nw, out = run_check(tmp_path, "Nx %d\n" % nx + deck)
    assert rc == 1 and ("which leave the second stretched region %d cells" % n2
                        in out and "state Nx = %d (" % (n_uni + n1 + 1) in out), out
    rc, nerr, _nw, out = run_check(tmp_path, "Nx %d\n" % (n_uni + n1 + 1) + deck)
    assert rc == 0 and nerr == 0, out


def test_an_i_type_2_start_spacing_far_below_dx1_counts_its_cells(tmp_path):
    """grid_cartesian.f log_1p(): dx0/dx1 = 1e-17 rounds 1 + (dx0 - dx1)/dx1 to 0,
    so the logarithm of the start region is taken of the quotient; the 3000 m
    region from dx1 1000 m to dx0 1e-14 m takes its closed-form count, and the
    checker reports it without an exception."""
    n1, _n2 = _type2_counts(3000.0, 1.0e-14, 1000.0, 0, 30)
    assert n1 == 98
    rc, _ne, _nw, out = run_check(tmp_path, "Nx 30\nx0 0.0\nx1 12000.0\n"
                                  "x_trans1 3000.0\nx_trans2 3000.0\ndx0 1.0e-14\n"
                                  "dx1 1000.0\ni_type_x 2\nNy 1\ny0 -500.0\n"
                                  "y1 500.0\nNz 4\nz0 0.0\nz1 4000.0\n")
    assert rc == 1 and ("gives the start region %d cell(s) and the uniform zone 0, "
                        "which leave the second stretched region no cell; state "
                        "Nx >= %d" % (n1, n1 + 1)) in out, out


@pytest.mark.parametrize("nx,itype,refused", [
    (4, 0, True), (4, 1, True), (3, 0, False)])
def test_a_count_needs_a_split_with_a_ratio_in_each_region(tmp_path, nx, itype,
                                                           refused):
    """grid_cartesian.f outline_n() under i_type 0 and 1: the uniform zone
    of 1400 m holds nint(1.4) = 1 cell, so has_ratio() reads dx0 refit to
    1400 m, and both flanks of 1350 m, longer than the stated 1000 m, are
    shorter than it: with Nx 4 both splits of the 3 stretched cells, (1, 2)
    and (2, 1), give a flank of two cells no ratio and the program stops
    (outline_n_split_refusal()); with Nx 3 the split (1, 1) builds."""
    deck = ("Nx %d\nx0 0.0\nx_trans1 1350.0\nx_trans2 2750.0\nx1 4100.0\n"
            "dx0 1000.0\ni_type_x %d\nNy 1\ny0 -500.0\ny1 500.0\nNz 4\n"
            "z0 0.0\nz1 4000.0\n" % (nx, itype))
    n_uni = int(math.floor(1400.0 / 1000.0 + 0.5))
    dx0 = 1400.0 / n_uni
    ns = nx - n_uni
    splits = [(k, ns - k) for k in range(1, ns)]
    want = not any(all(c <= 1 or 1350.0 > dx0 for c in s) for s in splits)
    assert want == refused
    rc, nerr, _nw, out = run_check(tmp_path, deck)
    if want:
        assert rc == 1 and ("no split of the %d stretched cell(s) of the x "
                            "axis gives each stretched region of two or more "
                            "cells a length above dx0 (the regions 1350 and "
                            "1350, dx0 1400)" % ns) in out, out
    else:
        assert rc == 0 and nerr == 0, out


@pytest.mark.parametrize("line", ["z0           0.0\n", "z1           6.0e+04\n"],
                         ids=["z0", "z1"])
def test_one_extent_bound_alone_fails(tmp_path, line):
    """<a>0 or <a>1 without a second extent key stops the program
    (grid_cartesian.f x_extent block); <a>L alone centres the axis."""
    deck = drop(drop(BASE, "z0"), "z1") + line
    rc, _ne, _nw, out = run_check(tmp_path, deck)
    a = line.split()[0]
    assert rc == 1 and ("If you specify %s, then you must also specify" % a
                        ) in out, out
    rc, nerr, nwarn, out = run_check(tmp_path, deck + "zL           6.0e+04\n")
    assert rc == 0 and nerr == 0 and nwarn == 0, out


def test_count_with_sfmax_fails(tmp_path):
    """A count together with sfx_max is a fatal stop
    (grid_cartesian.f count_or_stretch block)."""
    rc, _ne, _nw, out = run_check(tmp_path, BASE + "sfx_max      1.02\n")
    assert rc == 1
    assert "only specify one" in out


@pytest.mark.parametrize("sf,refused", [("1.0", True), ("0.98", True),
                                        ("1.05", False)])
def test_the_stretch_ceiling_is_above_one(tmp_path, sf, refused):
    """sf<a>_max is the largest ratio of adjacent cells
    (grid_cartesian.f gcrt_rate_range()): at 1 the count of seg_rate() is
    0/0, below 1 the rate inverts, so the program refuses either; 1.05
    builds."""
    deck = ("x0 0.0\nx1 10000.0\nx_trans1 4000.0\nx_trans2 6000.0\n"
            "dx0 500.0\nsfx_max %s\nNy 1\ny0 -500.0\ny1 500.0\nNz 4\n"
            "z0 0.0\nz1 4000.0\n" % sf)
    rc, nerr, _nw, out = run_check(tmp_path, deck)
    if refused:
        assert rc == 1 and ("sfx_max = %g must be > 1 (the largest ratio of "
                            "adjacent cells)" % float(sf)) in out, out
    else:
        assert rc == 0 and nerr == 0, out


def test_sfmax_without_trans1_fails(tmp_path):
    """sfx_max with no x_trans1 is a fatal stop
    (grid_cartesian.f stretch_trans block)."""
    deck = drop(BASE, "Nx") + "sfx_max      1.02\ndx0          500.0\n"
    rc, _ne, _nw, out = run_check(tmp_path, deck)
    assert rc == 1
    assert "no x_trans1" in out


@pytest.mark.parametrize("deck,phrase", [
    (drop(BASE, "Nx") + "x_trans1     -3.0e+05\ndx0          500.0\n",
     "ERROR: grid.inp: dx0 is stated on 2 x zones; dx0 spaces one zone or the "
     "core of three: omit dx0 and state the spacings of the zones, dx1 .. dx3"),
    (BASE + "i_type_x 1\nx_trans1     -3.0e+05\ndx1 1000.0\ni_sdx1 0\n"
     "i_sdx2 0\n",
     "ERROR: grid.inp: Nx is stated on 2 x zones; a count is stated on one "
     "zone or three, and computed from sfx_max on the others: omit Nx"),
    (BASE + "i_type_x 1\nx_trans1 -3.0e+05\nx_trans2 -1.0e+05\n"
     "x_trans3 1.0e+05\nx_trans4 3.0e+05\ndx0 1000.0\n",
     "ERROR: grid.inp: Nx is stated on 5 x zones; a count is stated on one "
     "zone or three"),
], ids=["dx0-two-zones", "count-two-zones", "count-five-zones"])
def test_a_count_or_d0_on_another_layout_fails(tmp_path, deck, phrase):
    """A count and d<a>0 are stated on one zone or three only, each refused
    on another layout with the text the program prints
    (grid_cartesian.f multizone_count block, d0_layout())."""
    rc, _ne, _nw, out = run_check(tmp_path, deck)
    assert rc == 1 and phrase in out, out


def test_count_with_trans1_but_no_i_type_fails(tmp_path):
    """i_type_<a> is required exactly when <a>_trans1 AND N<a> are both
    present (the promotion in the grid_cartesian.f stretch_type block)."""
    deck = (BASE + "x_trans1     -3.0e+05\nx_trans2     3.0e+05\n"
            "dx0          1000.0\n")
    rc, _ne, _nw, out = run_check(tmp_path, deck)
    assert rc == 1
    assert "i_type_x missing" in out


def test_d0_times_count_over_the_extent_fails(tmp_path):
    """dx0*Nx must fit inside the x extent ("dx0 is too large",
    grid_cartesian.f dx0 block)."""
    rc, _ne, _nw, out = run_check(tmp_path, BASE + "dx0          2000.0\n")
    assert rc == 1
    assert "is too large" in out


def test_d0_times_count_fits_the_extent_to_its_rounding(tmp_path):
    """Nx 10 of dx0 99.97 on x0 100000000.4 .. x1 100001000.1: the product
    999.7 exceeds the extent 999.6999999880791 by 1.2e-8, within the length
    rounding of grid_cartesian.f len_tol() (8.9e-8), so the dx0 block takes the
    axis as one uniform zone and asks for no transition."""
    deck = ("Nx 10\nx0 100000000.4\nx1 100001000.1\ndx0 99.97\n"
            "Ny 1\ny0 -500.0\ny1 500.0\nNz 4\nz0 0.0\nz1 4000.0\n")
    rc, nerr, _nw, out = run_check(tmp_path, deck)
    assert rc == 0 and nerr == 0, out


def test_one_stretched_cell_for_two_stretched_regions_fails(tmp_path):
    """Nx - n_uniform = 1 with a nonzero stretched flank leaves outline_n no
    cell for each stretched region; the program refuses it."""
    deck = (BASE.replace("Nx            512", "Nx            601")
            + "i_type_x     1\nx_trans1     -3.0e+05\nx_trans2     3.0e+05\n"
              "dx0          1000.0\n")
    rc, _ne, _nw, out = run_check(tmp_path, deck)
    assert rc == 1
    assert "has 1 stretched cell(s) for two stretched regions" in out
    rc, nerr, _nw, out = run_check(tmp_path, deck.replace("601", "640"))
    assert rc == 0 and nerr == 0, out


def test_i_sd_contradicting_d0_fails(tmp_path):
    deck = (BASE.replace("Nx            512", "Nx            640")
            + "i_type_x     1\nx_trans1     -3.0e+05\nx_trans2     "
            "3.0e+05\ndx0          1000.0\ni_sdx2       1\n")
    rc, _ne, _nw, out = run_check(tmp_path, deck)
    assert rc == 1
    assert "Bad input for i_sdx2 when dx0 is also input" in out


@pytest.mark.parametrize("count", ["", "Nx 40\ni_type_x 1\n"],
                         ids=["computed", "given"])
def test_the_direction_d0_requires_of_its_core_passes(tmp_path, count):
    """i_sdx2 0, the direction dx0 requires of the three-zone core, stated
    beside dx0 alone: the core takes dx0 at both ends before the uniform-zone
    rule reads them (grid_cartesian.f gcrt_zones()), so the deck passes as it
    does without the line."""
    deck = (X_ZONE.replace("x1 10000.0", "x1 8000.0") + count
            + "x_trans1 2000.0\nx_trans2 6000.0\ndx0 %s\n"
            % ("125.0" if count else "500.0"))
    for extra in ("", "i_sdx2 0\n"):
        rc, nerr, nwarn, out = run_check(tmp_path, deck + extra)
        assert rc == 0 and nerr == 0 and nwarn == 0, out


def test_i_type_takes_0_1_or_2(tmp_path):
    rc, _ne, _nw, out = run_check(tmp_path, BASE + "i_type_z     3\n")
    assert rc == 1
    assert "i_type_z = 3 is invalid" in out and "2 = start spacing dz1" in out


#: i_type 2 on z: the start region 0..10 km from dz1 100 m to dz0 500 m
#: (m = 1 + ln(5)/ln(9900/9500) = 40.02, 40 cells), the uniform zone
#: 10..40 km (60 cells), the second stretched region above it
IT2 = (ONE_ZONE + "i_type_z     2\ndz0          500.0\ndz1          100.0\n"
       "z_trans1     1.0e+04\n")


def test_i_type_2_start_region_count():
    m = 1.0 + math.log(500.0 / 100.0) / math.log((1.0e4 - 100.0) / (1.0e4 - 500.0))
    assert int(m + 0.5) == 40


@pytest.mark.parametrize("extra,phrase", [
    ("Nz            140\nz_trans2     4.0e+04\n", None),
    ("Nz            80\nz_trans2     4.0e+04\n",
     "gives the start region 40 cell(s) and the uniform zone 60, which leave "
     "the second stretched region no cell; state Nz >= 101"),
    ("Nz            140\nz_trans2     6.0e+04\n", None),
    ("Nz            141\nz_trans2     6.0e+04\n",
     "and z_trans2 = z1 leaves no other; state Nz = 140"),
    ("z_trans2     4.0e+04\n", None),
], ids=["builds", "second-region-empty", "top-exact", "top-extra", "computed"])
def test_i_type_2_with_a_count(tmp_path, extra, phrase):
    """The counts of grid_cartesian.f outline_n_start(), each form's verdict
    the program's (gridgen box rules); without a count i_type is not read."""
    rc, nerr, nwarn, out = run_check(tmp_path, IT2 + extra)
    if phrase is None:
        assert rc == 0 and nerr == 0 and nwarn == 0, out
    else:
        assert rc == 1 and phrase in out, out


def test_i_type_2_needs_its_four_keys_and_a_long_start_region(tmp_path):
    rc, nerr, _nw, out = run_check(tmp_path, BASE + "i_type_z     2\n")
    assert rc == 1 and nerr == 4, out
    for k in ("dz0", "dz1", "z_trans1", "z_trans2"):
        assert '"Required input %s is missing"' % k in out, out
    deck = IT2.replace("1.0e+04", "400.0") + "Nz            140\nz_trans2     4.0e+04\n"
    rc, _ne, _nw, out = run_check(tmp_path, deck)
    assert rc == 1 and "i_type_z 2 needs z_trans1 - z0 (400) to exceed dz0" in out, out


@pytest.mark.parametrize("extra,phrase", [
    ("dz0          500.0\nz_trans1     4.0e+04\nz_trans2     1.0e+04\n",
     "z_trans2 (10000) must lie in 40000 .. 60000"),
    ("dz0          500.0\nz_trans1     1.0e+04\nz_trans2     7.0e+04\n",
     "z_trans2 (70000) must lie in 10000 .. 60000"),
    ("dz0          -500.0\n", "dz0 = -500 must be > 0"),
    ("dz1          0.0\ni_sdz1       0\n", "dz1 = 0 must be > 0"),
    ("Nz            120\ni_type_z     1\nz_trans1     1.0e+04\nz_trans2     4.0e+04\n",
     "a given Nz with z_trans1 needs dz0, z_trans1 and z_trans2"),
    ("Nz            120\ni_type_z     1\nz_trans1     1.0e+04\n",
     "Nz is stated on 2 z zones; a count is stated on one zone or three"),
    ("Nz            40\ni_type_z     1\ndz0          1000.0\nz_trans1     1.0e+04\n"
     "z_trans2     5.0e+04\n", "has 0 stretched cell(s) for two stretched regions"),
], ids=["descending", "outside", "d0-negative", "d1-zero", "count-no-d0",
        "count-trans1-no-d0", "no-stretched-cell"])
def test_the_box_refusals_of_the_built_axis_rules(tmp_path, extra, phrase):
    """grid_cartesian.f gcrt_trans_order(), gcrt_spacing_range(), gcrt_d0()
    (a count on three zones without dz0; on two zones the multizone_count
    block refuses the count first) and outline_n_refusal(), each form
    refused by the program."""
    rc, _ne, _nw, out = run_check(tmp_path, ONE_ZONE + extra)
    assert rc == 1 and phrase in out, out


@pytest.mark.parametrize("extra", [
    "dz0          500.0\nz_trans1     0.0\nz_trans2     4.0e+04\n",
    "Nz            61\ni_type_z     1\ndz0          500.0\nz_trans1     3.0e+04\n"
    "z_trans2     6.0e+04\n",
], ids=["zero-length-zone", "one-flank-one-cell"])
def test_a_zone_of_zero_length_is_admitted(tmp_path, extra):
    """A transition at the extent's end leaves a zone of zero length, which
    takes no cell (gcrt_trans_order(), outline_n()); the program builds both."""
    rc, nerr, nwarn, out = run_check(tmp_path, ONE_ZONE + extra)
    assert rc == 0 and nerr == 0 and nwarn == 0, out


# --------------------------------------------------------------------------
# accepted classes: the checker must not over-refuse
# --------------------------------------------------------------------------
@pytest.mark.parametrize("extra,phrase", [
    ("x_trans1     -3.0e+05\nx_trans2     3.0e+05\nx_trans4     3.2e+05\n",
     "ERROR: grid.inp: x_trans4 is stated without x_trans3 (the transitions of "
     "an axis are read in order from x_trans1); state x_trans3 or omit x_trans4"),
    ("x_trans1     -3.0e+05\nx_trans4     3.2e+05\n",
     "x_trans4 is stated without x_trans2 .. x_trans3"),
    ("x_trans1     -9999.0\nx_trans2     3.0e+05\n",
     "x_trans2 is stated without x_trans1"),
], ids=["one-absent", "two-absent", "sentinel-first"])
def test_a_transition_after_an_absent_one_fails(tmp_path, extra, phrase):
    """The program reads the transitions in order and refuses one given after
    an absent one, a transition at the sentinel -9999.0 absent
    (grid_cartesian.f zone_count block)."""
    rc, _ne, _nw, out = run_check(tmp_path, drop(BASE, "Nx") + extra
                                  + "dx0          1000.0\n")
    assert rc == 1 and phrase in out, out


@pytest.mark.parametrize("extra", [
    "x_trans1     -9999.0\n",
    "x_trans1     -3.0e+05\nx_trans2     3.0e+05\nx_trans3     -9999.0\n",
    "Nx 640\nx_trans1     -9999.0\n",
], ids=["one-zone", "three-zones", "count-no-i_type"])
def test_a_transition_at_the_sentinel_is_absent(tmp_path, extra):
    """A transition stated at -9999.0 is absent for the zone count, for the
    stretch_type promotion of i_type_<a> and for sf<a>_max, as the program
    reads it (grid_cartesian.f gcrt_axis_init(), zone_count block): each
    deck passes as it does without the line."""
    deck = drop(BASE, "Nx") + extra + "dx0          1000.0\n"
    for text in (deck, "".join(ln + "\n" for ln in deck.splitlines()
                               if "-9999" not in ln)):
        rc, nerr, nwarn, out = run_check(tmp_path, text)
        assert rc == 0 and nerr == 0 and nwarn == 0, out


@pytest.mark.parametrize("extra", [
    "x_trans1 2000.0\nx_trans2 6000.0\ndx3 500.0\n",
    "x_trans1 2000.0\nx_trans2 6000.0\ndx3 500.0\ni_sdx2 0\n",
    "x_trans1 2000.0\nx_trans2 6000.0\ndx0 500.0\ndx1 500.0\ndx2 500.0\n"
    "i_sdx1 0\n",
], ids=["core-from-d3", "core-from-d3-stated", "d0-outer-zone-uniform"])
def test_a_uniform_zone_takes_either_end(tmp_path, extra):
    """The core of three zones is uniform by default before any rule reads
    its direction and takes its spacing from either end; a direction two
    stated end spacings set (zone 1 uniform, dx1 = dx2) is not checked
    against the directions d<a>0 fixes (grid_cartesian.f gcrt_zones())."""
    deck = X_ZONE.replace("x1 10000.0", "x1 8000.0") + extra
    rc, nerr, nwarn, out = run_check(tmp_path, deck)
    assert rc == 0 and nerr == 0 and nwarn == 0, out


def test_computed_nz_with_dz0_and_transitions_passes(tmp_path):
    """z follows the same dispatch as x and y."""
    deck = (drop(BASE, "Nz")
            + "z_trans1     0.0\nz_trans2     2.0e+04\ndz0          500.0\n")
    rc, nerr, nwarn, out = run_check(tmp_path, deck)
    assert rc == 0 and nerr == 0 and nwarn == 0, out


def test_the_plural_form_fills_the_array(tmp_path):
    """read_params fills <base>1.. from a plural keyword: 'x_transs a b'."""
    deck = (BASE.replace("Nx            512", "Nx            640")
            + "i_type_x     1\nx_transs     -3.0e+05 3.0e+05\n"
            "dx0          1000.0\n")
    rc, nerr, nwarn, out = run_check(tmp_path, deck)
    assert rc == 0 and nerr == 0 and nwarn == 0, out


def test_trailing_comment_words_and_a_restated_default_pass(tmp_path):
    deck = BASE.replace("Nx            512",
                        "Nx            512   cells in x, a comment") + \
        "i_grid 1\n"
    rc, nerr, nwarn, out = run_check(tmp_path, deck)
    assert rc == 0 and nerr == 0 and nwarn == 0, out


def test_an_integer_key_is_judged_on_its_truncated_value(tmp_path):
    """gkey_i() assigns an integer key by truncation toward zero, so the
    program reads n_filt_x -0.5 as 0 and admits it."""
    rc, nerr, nwarn, out = run_check(tmp_path, TERRAIN + "n_filt_x -0.5\n")
    assert rc == 0 and nerr == 0 and nwarn == 0, out


def test_a_site_key_data_path_is_pending_not_an_error(tmp_path):
    rc, nerr, nwarn, out = run_check(
        tmp_path, TERRAIN + "\ndata_path ${WARMX_TERRAIN_GLOBE}\n")
    assert rc == 0 and nerr == 0 and nwarn == 0, out
    assert "PENDING" in out and "terrain_data.sh fill" in out, out


# --------------------------------------------------------------------------
# the text of the deck (grid_keys.f gkey_prescan(), param_reader.f)
# --------------------------------------------------------------------------
@pytest.mark.parametrize("text,phrase", [
    (BASE.rstrip("\n").encode(), "does not end with a newline"),
    ((BASE + "dx0 = 100.0\n").encode(), 'the form "key = value" is not read'),
    ((TERRAIN + "data_path /tmp/x\n").encode(),
     "data_path must follow the blank line"),
    ((BASE + "\nNz 10\n").encode(),
     "Nz follows the blank line that ends the keyword block"),
    ((TERRAIN + "\ndata_path /a/\ndata_path /b/\n").encode(),
     "a second data_path line"),
    ((TERRAIN + "\ndata_path /a/ /b/\n").encode(),
     "data_path takes exactly one path"),
    ((TERRAIN + "\ndata_path /" + "p" * 512 + "\n").encode(),
     "data_path is longer than 512 characters"),
    ((BASE + "x" * 1030 + "\n").encode(), "longer than 1024 characters"),
], ids=["newline", "equals", "dp-in-block", "after-blank", "second-dp",
        "two-paths", "long-path", "long-line"])
def test_the_text_refusals(tmp_path, text, phrase):
    rc, _ne, _nw, out = run_check(tmp_path, text, raw=True)
    assert rc == 1 and phrase in out, out


@pytest.mark.parametrize("line,phrase", [
    ("rot          0.0\n", "the key rot names no parameter of grid_generation"),
    ("  # a comment after a blank\n",
     "the key # names no parameter of grid_generation"),
    ("a_key_longer_than_eighteen 1\n", "names no parameter of grid_generation"),
    ("Nz\n", "Nz carries no value"),
    ("xL 640K\n", "is not a Fortran real"),
    ("sfx_max NaN\n", "sfx_max = NaN is neither 0 nor of a magnitude within"),
    ("dz1 -Infinity\n", "dz1 = -Infinity is neither 0 nor of a magnitude within"),
    ("dz1 5.789604461865811e+76\n",
     "dz1 = 5.789604461865811e+76 is neither 0 nor of a magnitude within"),
    ("dz1 1.7272337110188887e-77\n",
     "dz1 = 1.7272337110188887e-77 is neither 0 nor of a magnitude within"),
    ("dz1 1.2e71m\n", "dz1 = 1.2e71m is neither 0 nor of a magnitude within"),
], ids=["unknown-key", "indented-hash", "long-key", "no-value", "upper-suffix",
        "nan", "infinity", "above-ceiling", "below-floor", "above-ceiling-suffix"])
def test_the_parser_refusals(tmp_path, line, phrase):
    rc, _ne, _nw, out = run_check(tmp_path, BASE + line)
    assert rc == 1 and phrase in out, out


@pytest.mark.parametrize("value", ["5.78960446186581e+76", "1.727233711018889e-77",
                                   "0.0", "-5.78960446186581e+76"])
def test_the_magnitude_bounds_are_admitted(tmp_path, value):
    """The ceiling 2**255, the floor 2**-255 and 0 (grid_keys.f gkey_read())."""
    _rc, _ne, _nw, out = run_check(tmp_path, BASE + "dz7 %s\n" % value)
    assert "magnitude within" not in out, out


YZ = "Ny 1\ny0 -500.0\ny1 500.0\nNz 4\nz0 0.0\nz1 4000.0\n"


@pytest.mark.parametrize("deck,phrase", [
    ("x0 0.0\nx1 8000.0\ndx0 5e-324\n", "dx0 = 5e-324 is neither 0 nor"),
    ("x0 0.0\nx1 12000.0\nx_trans1 3000.0\nx_trans2 9000.0\ndx0 -400.0\n"
     "dx1 100.0\nNx 30\ni_type_x 2\n", "dx0 = -400 must be > 0"),
    ("x0 0.0\nx1 12000.0\nx_trans1 3000.0\nx_trans2 9000.0\ndx0 400.0\n"
     "dx1 0.0\nNx 30\ni_type_x 2\n", "dx1 = 0 must be > 0"),
], ids=["spacing-below-floor", "negative-dx0-type2", "zero-dx1-type2"])
def test_a_refused_key_stops_the_numeric_rules(tmp_path, deck, phrase):
    """The program stops at a value outside the magnitudes (grid_keys.f gkey_read())
    and at a spacing not above 0 (grid_cartesian.f gcrt_spacing_range()) before the
    rules that divide by it or take its logarithm: the checker reports the refusal
    and judges no later rule of the axis."""
    rc, _ne, _nw, out = run_check(tmp_path, deck + YZ)
    assert rc == 1 and phrase in out and "Traceback" not in out \
        and "result: FAIL" in out, out


def test_an_extent_that_rounds_away_is_refused(tmp_path):
    """x0 at the ceiling and xL 8000 m: x1 = x0 + xL rounds to x0, which
    grid_cartesian.f gcrt_extent_order() refuses; the checker tests the resolved
    pair, not the stated length."""
    rc, _ne, _nw, out = run_check(tmp_path, "x0 5.78960446186581e+76\nxL 8000.0\n"
                                  "dx0 500.0\n" + YZ)
    assert rc == 1 and "x1 (5.7896e+76) must exceed x0 (5.7896e+76)" in out, out


@pytest.mark.parametrize("n,refused", [(0, True), (1, False), (999999, False),
                                       (1000000, True)])
def test_a_given_count_lies_within_the_count_limit(tmp_path, n, refused):
    """grid_cartesian.f gcrt_count_range(): 1 .. 999999, the largest count grid.dat
    stores."""
    deck = drop(BASE, "Nx") + "Nx %d\n" % n
    _rc, _ne, _nw, out = run_check(tmp_path, deck)
    phrase = "Nx = %d lies outside 1 .. 999999" % n
    assert (phrase in out) == refused, out


@pytest.mark.parametrize("w,refused", [("1.03e-76", True), ("1.04e-76", False)])
def test_a_gaussian_width_is_zero_or_above_its_floor(tmp_path, w, refused):
    """grid_topography.f gtop_check(): a nonzero width at least six times 2**-255."""
    _rc, _ne, _nw, out = run_check(tmp_path, GAUSS + "gauss_width_y %s\n" % w)
    assert ("must each be 0 or at least 1.0363E-76" in out) == refused, out


# --------------------------------------------------------------------------
# the class rule (grid_keys.f gkey_check_class()) and the value ranges
# --------------------------------------------------------------------------
@pytest.mark.parametrize("deck,phrase", [
    (BASE + "n_filt_x 2\n", "belongs to the topography (i_grid 2)"),
    (BASE + "lat_ref -30.0\n",
     "belongs to the elevation data set (i_grid 2, i_topo 1)"),
    (TERRAIN + "gauss_height 100.0\n",
     "belongs to the Gaussian source (i_grid 2, i_topo 2)"),
    (GAUSS + "h_scale 0.5\n",
     "belongs to the elevation data set (i_grid 2, i_topo 1)"),
    (GAUSS + "\ndata_path /tmp/x/\n",
     "data_path belongs to the elevation data set"),
    (BASE + "\ndata_path /tmp/x/\n",
     "data_path belongs to the elevation data set"),
], ids=["chain-cartesian", "dataset-cartesian", "gauss-dataset",
        "dataset-gauss", "dp-gauss", "dp-cartesian"])
def test_a_key_outside_the_selected_class_fails(tmp_path, deck, phrase):
    rc, _ne, _nw, out = run_check(tmp_path, deck)
    assert rc == 1 and phrase in out, out


# --------------------------------------------------------------------------
# the shell coordinate (i_coord 1): grid_generation.f, the coordinate block,
# ggen_shell_frame() with the frame rules of coord_geometry.f cg_frame_set(), and
# ggen_shell_nodes() judged on the stated extents.  Each refusal here is a row of
# test_gridgen_refusals.py, where the program refuses the same deck.
# --------------------------------------------------------------------------
SHELL = BASE + """i_coord       1
lat_ref       -43.6
lon_ref       170.1
R_earth       6371000.0
"""
SHELL3 = SHELL + "i_pole 3\npole_colat 9.7\npole_lon 287.2\n"


@pytest.mark.parametrize("deck", [
    SHELL, SHELL + "i_pole 2\nrot_coords 20.0\n", SHELL + "i_pole 2\n",
    SHELL3, SHELL3.replace("pole_colat 9.7", "pole_colat 0.0"),
    # the extents just inside the bounds: x at 178.8 deg of frame longitude from
    # the reference (pole 1, cos 43.6 deg), y at 89.84 deg (pole 2)
    SHELL.replace("xL            6.400e+05", "x0 -14.4e6\nx1 14.4e6"),
    SHELL.replace("yL            5.000e+02", "y0 0.0\ny1 9.99e6") + "i_pole 2\n",
    BASE + "i_coord 0\n",
], ids=["pole1", "pole2-rot", "pole2", "pole3", "pole3-colat0", "x-inside",
        "y-inside", "planar-stated"])
def test_a_shell_deck_inside_its_frame_passes(tmp_path, deck):
    rc, ne, _nw, out = run_check(tmp_path, deck)
    assert rc == 0 and ne == 0, out
    if "i_coord       1" in deck:
        assert "the solver refuses the shell kind until the shell kernels of " \
               "issue #779 land" in out, out


@pytest.mark.parametrize("deck,phrase", [
    (BASE + "i_coord 2\n", "i_coord = 2 is invalid (0 = planar, 1 = shell"),
    (GAUSS + "i_coord 1\nlat_ref 0.0\nlon_ref 0.0\nR_earth 6371000.0\n",
     "i_coord 1 (the shell) takes the flat lower boundary of i_grid 1"),
    (TERRAIN + "i_coord 1\n", "i_grid 2 is not carried on the shell"),
    (SHELL + "i_pole 4\n", "i_pole = 4 is invalid (1 = geographic, 2 = rotated"),
    (BASE + "i_pole 1\n",
     "the key i_pole belongs to the shell coordinate (i_coord 1)"),
    (BASE + "pole_colat 9.7\n",
     "the key pole_colat belongs to the dipole-axis pole (i_coord 1, i_pole 3)"),
    (SHELL + "i_pole 2\npole_lon 0.0\n",
     "the key pole_lon belongs to the dipole-axis pole (i_coord 1, i_pole 3)"),
    (BASE + "R_earth 6371000.0\n",
     "the key R_earth belongs to the elevation data set (i_grid 2, i_topo 1) or "
     "the shell coordinate (i_coord 1)"),
    (drop(SHELL3, "pole_lon"), "pole_lon is required under i_coord 1, i_pole 3"),
    (drop(SHELL, "R_earth"), "R_earth is required under i_coord 1"),
    (drop(SHELL, "lat_ref"), "lat_ref is required under i_coord 1"),
    (drop(SHELL, "lon_ref"), "lon_ref is required under i_coord 1"),
    (SHELL.replace("R_earth       6371000.0", "R_earth 0.0"),
     "the radius of the shell must be positive"),
    (SHELL.replace("lat_ref       -43.6", "lat_ref 90.5"),
     "lat_ref = 90.5 lies outside [-90, 90]"),
    (SHELL.replace("lat_ref       -43.6", "lat_ref -90.0"),
     "lies at a pole of the frame of i_pole 1"),
    (SHELL + "rot_coords 5.0\n",
     "rot_coords = 5 at i_pole 1: a nonzero rotation implies the rotated pole 2"),
    (SHELL3 + "rot_coords 5.0\n", "rot_coords = 5 at i_pole 3"),
    (SHELL + "i_pole 2\nrot_coords 46.0\n",
     "rot_coords = 46 exceeds 45 degrees in magnitude"),
    (SHELL3.replace("pole_colat 9.7", "pole_colat -0.5"),
     "lies outside colatitude [0, 180] or east longitude [0, 360)"),
    (SHELL3.replace("pole_lon 287.2", "pole_lon 360.0"),
     "lies outside colatitude [0, 180] or east longitude [0, 360)"),
    (SHELL.replace("z0            0.0", "z0 -6371001.0"),
     "the lowest z node -6.371e+06 lies at the radius R_earth + z = -1 m, which "
     "is not positive"),
    (SHELL.replace("yL            5.000e+02", "y0 0.0\ny1 15.0e6"),
     "lies at the frame latitude 91.2982 deg, at or beyond a pole of the frame"),
    (SHELL.replace("yL            5.000e+02", "y0 -5.2e6\ny1 0.0"),
     "lies at the frame latitude -90.3647 deg"),
    (SHELL3.replace("yL            5.000e+02", "y0 -4763989.0\ny1 0.0"),
     "at or beyond a pole of the frame"),
    (SHELL.replace("xL            6.400e+05", "x0 0.0\nx1 15.0e6"),
     "lies 186.279 deg of frame longitude from the reference, outside the wrap "
     "interval -180 .. 180 deg"),
], ids=["i_coord", "shell-gauss", "shell-dataset", "i_pole", "i_pole-planar",
        "pole_colat-planar", "pole_lon-pole2", "R_earth-planar", "pole_lon-missing",
        "R_earth-missing", "lat_ref-missing", "lon_ref-missing", "R_earth-zero",
        "lat_ref-range", "reference-at-pole", "rot-pole1", "rot-pole3",
        "rot-pole2-46", "pole_colat-range", "pole_lon-360", "lowest-radius",
        "y-north", "y-south", "y-pole3", "x-wrap"])
def test_a_shell_deck_the_program_refuses_fails(tmp_path, deck, phrase):
    rc, _ne, _nw, out = run_check(tmp_path, deck)
    assert rc == 1 and phrase in out, out


def test_the_dipole_frame_latitude_of_the_reference_is_the_axis_component():
    """_frame_phi_c() at pole 3 against an independent form: the frame latitude of
    the reference is 90 degrees less its great-circle distance to the dipole pole
    (spherical law of cosines, used here only away from the poles), and the dipole
    pole itself lies at +90 degrees; pole 1 is the latitude, pole 2 zero."""
    cgi = _checker_module()
    r = math.radians
    for lat, lon, colat, plon in [(-43.6, 170.1, 9.7, 287.2), (30.25, -70.7, 11.0, 72.0),
                                  (60.0, 10.0, 170.0, 359.0), (0.0, 0.0, 90.0, 90.0)]:
        cosd = (math.sin(r(lat)) * math.cos(r(colat))
                + math.cos(r(lat)) * math.sin(r(colat)) * math.cos(r(lon - plon)))
        want = 90.0 - math.degrees(math.acos(cosd))
        got = math.degrees(cgi._frame_phi_c(3, lat, lon, colat, plon))
        assert abs(got - want) < 1e-9, (lat, lon, colat, plon, got, want)
    assert abs(math.degrees(cgi._frame_phi_c(3, 80.3, 287.2, 9.7, 287.2))
               - 90.0) < 1e-9
    assert cgi._frame_phi_c(1, -43.6, 170.1, 0.0, 0.0) == r(-43.6)
    assert cgi._frame_phi_c(2, -43.6, 170.1, 0.0, 0.0) == 0.0


@pytest.mark.parametrize("deck,phrase", [
    (BASE + "i_grid 3\n", "i_grid = 3 is invalid"),
    (BASE + "i_grid 2\ni_topo 3\n", "i_topo = 3 is invalid"),
    (drop(TERRAIN, "lat_ref"), "lat_ref is required"),
    (TERRAIN + "n_fit 4\n", "n_fit = 4 is invalid"),
    (TERRAIN + "i_dat_type 1\nn_fit 2\n", "srtm_fit block"),
    (TERRAIN + "i_dat_type -1\nn_fit 2\n", "unless run with -f"),
    (TERRAIN + "i_dat_type 1\nn_arc 3\n", "n_arc = 3 is invalid under i_dat_type 1"),
    (TERRAIN + "i_dat_type 3\n", "has no elevation reader"),
    (TERRAIN + "rot_coords 50.0\n", "Rotation angle outside expected range"),
    (TERRAIN + "h_scale 0.0\n", "must be > 0"),
    (TERRAIN + "width_x -1.0\n", "width_x = -1 must be >= 0"),
    (TERRAIN + "n_filt_x -1.5\n", "n_filt_x = -1 must be >= 0"),
    (TERRAIN + "i_periodic_x 2\n", "i_periodic_x = 2 is invalid (0 or 1"),
    (TERRAIN + "i_dat_type 2\n", "custom data (i_dat_type 2) requires Nx_dat"),
    (TERRAIN + "i_dat_type 2\nlon_min_dat 169.0\nlat_min_dat -44.0\n"
     "delt_lon_dat 2.2\ndelt_lat_dat 0.8\nNx_dat 1\nNy_dat 80\n",
     "Nx_dat = 1 must be >= 2"),
    (drop(GAUSS, "gauss_height"), "gauss_height is required"),
    (GAUSS + "gauss_width_x 0.0\n", "not both 0"),
    (GAUSS + "gauss_width_y 5000.0\n", "Ny = 1) takes gauss_width_y 0"),
], ids=["i_grid", "i_topo", "lat_ref", "n_fit", "srtm_fit",
        "srtm_fit-m1", "n_arc-nasadem", "i_dat_type", "rot_coords", "h_scale", "width", "n_filt", "switch",
        "custom", "custom-count",
        "gauss_height", "gauss_widths", "gauss_2d"])
def test_the_value_refusals(tmp_path, deck, phrase):
    rc, _ne, _nw, out = run_check(tmp_path, deck)
    assert rc == 1 and phrase in out, out


#: a custom raster of four rows, its column count stated per case
RASTER = (TERRAIN + "i_dat_type 2\nlon_min_dat -71.0\nlat_min_dat -31.0\n"
          "delt_lon_dat 0.5\ndelt_lat_dat 0.5\nNy_dat 4\n")


@pytest.mark.parametrize("deck", [
    TERRAIN + "i_dat_type -1\nn_arc 3\n",
    RASTER + "Nx_dat 2\n",
], ids=["srtm-3-arc", "raster-two-columns"])
def test_the_elevation_reader_admits_what_gtop_check_admits(tmp_path, deck):
    """grid_topography.f gtop_check(): SRTM (-1) takes n_arc 1 or 3, and a
    custom raster two samples a side."""
    rc, nerr, nwarn, out = run_check(tmp_path, deck)
    assert rc == 0 and nerr == 0 and nwarn == 0, out


def test_higher_order_tiles_draw_one_refusal_for_both_products(tmp_path):
    """The srtm_fit block tests abs(i_dat_type) .eq. 1: SRTM and NASADEM at
    n_fit 2 give the same refusal, which -f lifts."""
    msgs = []
    for idt in (-1, 1):
        rc, nerr, _nw, out = run_check(tmp_path, TERRAIN + "i_dat_type %d\nn_fit 2\n" % idt)
        assert rc == 1 and nerr == 1, out
        msgs.append([ln for ln in out.splitlines() if "ERROR" in ln][0]
                    .replace("i_dat_type = %d" % idt, "i_dat_type = X"))
    assert msgs[0] == msgs[1] and "unless run with -f" in msgs[0], msgs


#: a Gaussian mesh with the perimeter smoothed, its counts and rings per case
RINGS = ("Nz 4\nz0 0.0\nz1 4000.0\ni_grid 2\ni_topo 2\ngauss_height 100.0\n"
         "gauss_width_x 1000.0\ni_smooth_edge 1\n")


@pytest.mark.parametrize("nx,ny,ring,passes", [
    (8, 1, 2, 1), (8, 1, 1, 1), (8, 6, 5, 1), (8, 6, 4, 1), (8, 6, 5, 0),
])
def test_the_ring_bound_of_given_counts(tmp_path, nx, ny, ring, passes):
    """grid_topography.f gtop_build(): with the perimeter smoothed (a pass
    or more) n_edge_ring is at most min(Nx, Ny, max(Nx+1, Ny+2)/2)."""
    ring_max = min(nx, ny, max(nx + 1, ny + 2) // 2)
    deck = (RINGS + "Nx %d\nxL %d.0\nNy %d\nyL %d.0\nn_edge_ring %d\n"
            "n_edge_pass %d\n" % (nx, 1000 * nx, ny, 1000 * ny, ring, passes))
    if ny > 1:
        deck += "gauss_width_y 1000.0\n"
    rc, nerr, nwarn, out = run_check(tmp_path, deck)
    if passes > 0 and ring > ring_max:
        assert rc == 1 and nerr == 1, out
        assert ("n_edge_ring = %d exceeds %d, the most perimeter rings of this "
                "mesh" % (ring, ring_max)) in out, out
    else:
        assert rc == 0 and nerr == 0 and nwarn == 0, out


def test_a_key_given_twice_is_one_warning_in_both_tools(tmp_path):
    """read_params keeps the last record of a repeated key, silently (the
    program builds i_topo 2 and Nz 20 from this deck): check_grid_inp.py
    and validate_deck.py each give one WARN naming the key and no error."""
    deck = (GAUSS.replace("Nz            120\n", "Nz 10\nNz 20\n")
            .replace("i_topo        2\n", "i_topo 2\ni_topo 2\n"))
    rc, nerr, nwarn, out = run_check(tmp_path, deck)
    assert rc == 0 and nerr == 0 and nwarn == 2, out
    assert ("duplicate keyword 'Nz' in grid.inp: grid_generation keeps the last "
            "record, line 4") in out, out
    assert "duplicate keyword 'i_topo' in grid.inp" in out, out
    sys.path.insert(0, os.path.join(REPO, "skill", "stages", "case-setup",
                                    "scripts"))
    import validate_deck as vd
    (tmp_path / "warmx.inp").write_text("Nx 512\nNy 1\nNz 20\ni_grid 2\n")
    fail, warn = vd.validate(str(tmp_path / "warmx.inp"), str(tmp_path / "grid.inp"))
    assert not [f for f in fail if "duplicate" in f], fail
    dup = sorted(w for w in warn if w.startswith("duplicate keyword"))
    assert len(dup) == 2 and "grid_generation keeps the last record" in dup[0], warn


# --------------------------------------------------------------------------
# against the solver deck
# --------------------------------------------------------------------------
WARMX = "Nx 512\nNy 4\nNz 120\ni_grid %d\n"


def test_the_two_decks_name_one_i_grid(tmp_path):
    rc, _ne, _nw, out = run_check(tmp_path, BASE, warmx=WARMX % 2)
    assert rc == 1 and "states i_grid 2 but grid.inp builds i_grid 1" in out
    rc, nerr, _nw, out = run_check(tmp_path, TERRAIN, warmx=WARMX % 2)
    assert rc == 0 and nerr == 0, out


@pytest.mark.parametrize("deck,extra,phrase", [
    (TERRAIN, "iubc_x1 5\niubc_x2 5\n", "does not set i_periodic_x 1"),
    (TERRAIN, "iubc_y1 5\niubc_y2 5\n",
     "sets neither i_y_uniform 1 nor i_periodic_y 1"),
    (GAUSS.replace("Ny            1", "Ny            4"),
     "iubc_y1 5\niubc_y2 5\n", "sets no i_periodic_y 1"),
], ids=["x", "y-dataset", "y-gauss"])
def test_a_wrapped_direction_needs_its_periodic_key(tmp_path, deck, extra,
                                                    phrase):
    rc, _ne, _nw, out = run_check(tmp_path, deck, warmx=WARMX % 2 + extra)
    assert rc == 1 and phrase in out, out
    key = ("i_periodic_x 1\n" if "_x1" in extra else "i_periodic_y 1\n")
    rc, nerr, _nw, out = run_check(tmp_path, deck + key,
                                   warmx=WARMX % 2 + extra)
    assert rc == 0 and nerr == 0, out


def test_r_earth_names_one_sphere(tmp_path):
    rc, nerr, nwarn, out = run_check(tmp_path, TERRAIN + "R_earth 6371000.0\n",
                                     warmx=WARMX % 2 + "R_earth 6367449.0\n")
    assert rc == 0 and nerr == 0 and nwarn == 1, out
    assert "R_earth disagrees with the solver deck" in out, out
