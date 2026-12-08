"""validate_deck.py refuses a deck whose grid class is not its mesh deck's.

grid_generation builds the class its grid.inp states (``i_grid``, absent reads
1; the deck's ``i_grid`` is required), and ``check_grid.f check_grid()`` derives the class of grid.dat from its
size at load and stops a run whose deck states the other class, printing the
remedy ``build the deck's class with grid_generation, or state the mesh's class
in the deck``.  The validator compares the two decks in both directions, with
the solver's remedy; without a mesh deck there is no comparison, and without the
deck's ``i_grid`` the required-field rule refuses the deck in its place.

Every deck is written to pytest's tmp_path; the remedy is read from the solver
source, so a reworded refusal there fails here.

    bash skill/stages/develop/scripts/checks.sh file skill/stages/case-setup/tests/test_grid_class.py
"""
import re

import src_tree
import validate_deck as vd

BOX = ("Nx 8\nNy 1\nNz 8\nxL 8000.0\nyL 500.0\nz0 0.0\nz1 8000.0\n")
TERRAIN = BOX + "i_grid 2\ni_topo 2\ngauss_height 100.0\ngauss_width_x 1000.0\n"


def _class_findings(tmp_path, deck_grid, mesh, named=True):
    """The class refusals of validate() on a minimal deck (i_grid stated when
    deck_grid is not None) beside the mesh deck text `mesh` (None: no mesh)."""
    deck = tmp_path / "warmx.inp"
    deck.write_text("Nx 8\nNy 1\nNz 8\n" +
                    ("" if deck_grid is None else "i_grid %d\n" % deck_grid))
    mesh_path = None
    if mesh is not None:
        (tmp_path / "grid.inp").write_text(mesh)
        mesh_path = str(tmp_path / "grid.inp")
    if not named:
        mesh_path = vd._mesh_deck(str(deck))
    fail, _ = vd.validate(str(deck), mesh_path)
    return [f for f in fail if "check_grid.f check_grid()" in f]


def _solver_remedy():
    """The second line of check_grid()'s class refusal, as the run prints it."""
    src = open(src_tree.path("check_grid.f")).read()
    m = re.search(r"print \*, '(build the deck''s class with grid_generation, "
                  r"or )',\s*\n\s*&\s*'(state the mesh''s class in the deck)'",
                  src)
    assert m, "check_grid.f check_grid() no longer prints the class remedy"
    return (m.group(1) + m.group(2)).replace("''", "'")


def test_a_cartesian_deck_beside_a_terrain_mesh_deck_is_refused(tmp_path):
    got = _class_findings(tmp_path, 1, TERRAIN)
    assert len(got) == 1, got
    assert "the deck states i_grid 1 (Cartesian)" in got[0]
    assert "grid.inp builds i_grid 2 (terrain-following)" in got[0]
    assert got[0].endswith(_solver_remedy())


def test_a_terrain_deck_beside_a_cartesian_mesh_deck_is_refused(tmp_path):
    """The mesh deck states no i_grid: it builds the Cartesian class."""
    got = _class_findings(tmp_path, 2, BOX)
    assert len(got) == 1, got
    assert "the deck states i_grid 2 (terrain-following)" in got[0]
    assert "grid.inp builds i_grid 1 (Cartesian)" in got[0]


def test_a_deck_without_i_grid_is_refused_as_missing_not_by_class(tmp_path):
    """i_grid is a required key of the deck (no default): its absence is the
    required-field refusal, and no class is read for it."""
    for mesh in (TERRAIN, BOX):
        assert _class_findings(tmp_path, None, mesh) == []
        fail, _ = vd.validate(str(tmp_path / "warmx.inp"), str(tmp_path / "grid.inp"))
        assert any("i_grid" in f and "missing" in f for f in fail), fail


def test_one_class_in_both_decks_is_not_refused(tmp_path):
    assert _class_findings(tmp_path, 2, TERRAIN) == []
    assert _class_findings(tmp_path, 1, BOX + "i_grid 1\n") == []


def test_the_mesh_deck_found_beside_the_deck_is_compared(tmp_path):
    assert len(_class_findings(tmp_path, 1, TERRAIN, named=False)) == 1


def test_without_a_mesh_deck_there_is_no_comparison(tmp_path):
    assert _class_findings(tmp_path, 2, None) == []
    notes = []
    vd.validate(str(tmp_path / "warmx.inp"), None, notes)
    assert any("the grid class and the slice and region requests were not "
               "checked" in n for n in notes), notes
