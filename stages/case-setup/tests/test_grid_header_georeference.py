"""The mesh is a second source for the georeference the deck may omit (#314).

``check_grid.f grid_hdr_adopt()`` runs inside ``input()`` on the root rank
after the deck is parsed and BEFORE ``check_inputs``: on a georeferenced
``grid.dat`` header it compares every georeference field the deck states
(refusing a disagreement) and ADOPTS every field the deck omits into
``values()`` and ``found()``.  Because the adoption precedes the checks, the
presence promotions of ``i_coriolis != 0`` and ``i_iono_sza == 1`` are
satisfied by the mesh as well as by the deck -- so a terrain deck that omits
``R_earth`` is legitimate, and the offline validator refusing it would be an
over-refusal of a deck the solver runs (measured: the then-shipped ALO2D Neutral
deck with its ``R_earth`` line removed runs as gate arm a6 while
``validate_deck`` printed ``[FAIL] required field 'R_earth' is missing`` and
``INVALID``).

The validator cannot read ``grid.dat``: it is a run artifact, not a committed
input.  It therefore mirrors the rule from ``grid.inp``, which IS committed
beside the run deck, and reports the three honest outcomes:

  * the mesh deck selects an elevation data set (``i_grid 2``, ``i_topo 1``)
    and keeps a valid ``n_fit`` (default 1) -- the requirement is SATISFIED
    and a note says which deck supplies it;
  * nothing can supply the key -- a Cartesian run deck, a ``grid.inp`` of
    ``i_grid 1`` or of the Gaussian source ``i_topo 2`` (its header is
    generation 1 with ``n_fit 0``, whose georeference slots are placeholder
    zeros the solver declines), or an ``n_fit`` grid_generation refuses --
    the VIOLATION stands, with the reason appended;
  * no mesh deck is available to read -- the finding is downgraded to the
    could-not-check channel, because the validator cannot tell.

``omega_earth`` is promoted by the same Coriolis rule but is not a header
field, so it stays a hard requirement whatever the mesh carries: that
asymmetry is the point of the ``or_supplied_by`` qualifier being a per-row
intersection with the adoptable set rather than a per-row flag.

No fixture data: every deck is written to pytest's tmp_path.
"""

import pytest

import schema_io
import src_tree
import validate_deck as vd

TERRAIN_MESH = ("i_grid 2\n"
                "lon_ref -70.74\n"
                "lat_ref -30.25\n"
                "R_earth 6367449.0\n"
                "rot_coords 0.0\n"
                "x_ref -81000.0\n"
                "n_fit 1\n"
                "i_dat_type 0\n")
#: The same box with the Gaussian source: grid_generation writes a
#: generation-1 header with n_fit 0 under i_topo 2, which carries no
#: georeference.
GAUSS_MESH = ("i_grid 2\n"
              "i_topo 2\n"
              "gauss_height 500.0\n"
              "gauss_width_x 4000.0\n")

#: The smallest deck that reaches the Coriolis promotion.  It is deliberately
#: not a complete deck -- the other required keys are absent and therefore
#: reported -- because these arms read the georeference findings only.
DECK = "i_grid %d\ni_coriolis 1\nomega_earth 7.292115e-5\n"


def _write(d, name, text):
    p = d / name
    p.write_text(text)
    return str(p)


def _findings(fail, key):
    return [f for f in fail if "'%s'" % key in f]


def _notes(deck, mesh=None):
    notes = []
    vd.validate(deck, mesh, notes)
    return notes


# ---------------------------------------------------------------------------
# the schema carries the qualifier
# ---------------------------------------------------------------------------

def test_the_schema_publishes_the_adoptable_set():
    """validate_deck reads the escape from the schema rather than repeating
    it, so the adoptable set has to be part of the emitted artifact."""
    rl = schema_io.load_schema()["required_logic"]
    assert rl["grid_header_adoptable"] == ["rot_coords", "lon_ref", "lat_ref",
                                           "x_ref", "y_ref", "R_earth"]


def test_the_two_georeference_promotions_carry_the_qualifier():
    rl = schema_io.load_schema()["required_logic"]
    rows = [r for r in rl["promote"]
            if r.get("or_supplied_by") == "grid_header"]
    assert len(rows) == 2, rows
    whens = sorted(r["when"] for r in rows)
    assert whens == ["i_coriolis != 0",
                     "i_iono_sza == 1 and i_ionosphere >= 1"]
    # omega_earth rides the Coriolis row but is NOT adoptable
    cor = [r for r in rows if r["when"] == "i_coriolis != 0"][0]
    assert "omega_earth" in cor["labels"]
    assert "omega_earth" not in rl["grid_header_adoptable"]


def test_the_adoptable_set_is_the_solver_s(tmp_path):
    """The set is the header's own real fields, read from the routine that
    adopts them: check_grid_header names them in vname and passes only
    the real fields to i_check_var (the counts are compared before it)."""
    if not src_tree.present():
        pytest.skip("no solver source tree")
    src = open(src_tree.path("check_grid.f"), errors="replace").read()
    assert "subroutine grid_hdr_adopt(" in src
    rl = schema_io.load_schema()["required_logic"]
    for name in rl["grid_header_adoptable"]:
        assert '"%s"' % name in src, (
            "check_grid.f no longer names %s among the header fields it "
            "compares and adopts" % name)
    assert '"omega_earth"' not in src


# ---------------------------------------------------------------------------
# satisfied by the mesh deck
# ---------------------------------------------------------------------------

def test_a_terrain_deck_omitting_r_earth_is_valid_beside_its_mesh(tmp_path):
    """The measured over-refusal, as an arm."""
    deck = _write(tmp_path, "warmx.inp", DECK % 2)
    _write(tmp_path, "grid.inp", TERRAIN_MESH)
    fail, _warn = vd.validate(deck)
    assert not _findings(fail, "R_earth"), fail
    assert not _findings(fail, "lat_ref"), fail
    note = [n for n in _notes(deck) if "'R_earth'" in n]
    assert len(note) == 1, note
    assert "supplied by the mesh" in note[0]
    assert "grid.inp" in note[0]


def test_the_mesh_deck_is_found_one_level_up(tmp_path):
    """A multi-case example keeps ONE mesh deck for its cases
    (NZ2D/W3_1536/ZonedWholeStep/warmx.inp beside NZ2D/W3_1536/grid.inp), so
    the search has to climb one level as the deck generator's own sibling search does."""
    _write(tmp_path, "grid.inp", TERRAIN_MESH)
    sub = tmp_path / "Neutral"
    sub.mkdir()
    deck = _write(sub, "warmx.inp", DECK % 2)
    fail, _warn = vd.validate(deck)
    assert not _findings(fail, "R_earth"), fail


def test_the_mesh_deck_may_be_named_as_the_second_argument(tmp_path):
    """The CLI's mesh argument reaches the georeference rule as well as the
    slice rules, so an operator can point at a mesh deck that does not sit in
    either searched directory."""
    other = tmp_path / "mesh"
    other.mkdir()
    mesh = _write(other, "grid.inp", TERRAIN_MESH)
    run = tmp_path / "run"
    run.mkdir()
    deck = _write(run, "warmx.inp", DECK % 2)
    assert _findings(vd.validate(deck)[0], "R_earth") == []      # unknowable
    assert "no grid.inp was found" in " ".join(_notes(deck))
    assert "supplied by the mesh" in " ".join(_notes(deck, mesh))


def test_the_data_path_trailer_of_grid_inp_is_admitted(tmp_path):
    """A terrain grid.inp names data_path AFTER the blank line that ends its
    keyword block -- the one trailer grid_generation reads there -- so the
    mesh deck's parse must not warn about it; any other content after the
    blank line is still reported as never read."""
    deck = _write(tmp_path, "warmx.inp", DECK % 2)
    mesh = _write(tmp_path, "grid.inp",
                  TERRAIN_MESH + "\ndata_path /some/where/\n")
    fail, warn = vd.validate(deck, mesh)
    assert not [w for w in warn if "blank line" in w], warn
    assert not _findings(fail, "R_earth"), fail
    assert "supplied by the mesh" in " ".join(_notes(deck, mesh))
    _write(tmp_path, "grid.inp", TERRAIN_MESH + "\ndata_path /a/\nn_fit 2\n")
    _fail, warn = vd.validate(deck, mesh)
    assert [w for w in warn if "blank line is IGNORED" in w], warn


def test_the_table_default_of_n_fit_supplies_it(tmp_path):
    """grid.inp's key table: n_fit defaults to 1, so a terrain grid.inp
    that does not state it georeferences the mesh."""
    deck = _write(tmp_path, "warmx.inp", DECK % 2)
    _write(tmp_path, "grid.inp", TERRAIN_MESH.replace("n_fit 1\n", ""))
    fail, _warn = vd.validate(deck)
    assert not _findings(fail, "R_earth"), fail
    note = [n for n in _notes(deck) if "'R_earth'" in n]
    assert len(note) == 1 and "n_fit default 1" in note[0], note


def test_the_sza_promotion_takes_the_same_escape(tmp_path):
    """The second row: i_iono_sza promotes lon_ref/lat_ref/x_ref/y_ref, and a
    header supplies all four."""
    deck = _write(tmp_path, "warmx.inp",
                  "i_grid 2\ni_ionosphere 1\ni_iono_sza 1\n")
    _write(tmp_path, "grid.inp", TERRAIN_MESH)
    fail, _warn = vd.validate(deck)
    for key in ("lon_ref", "lat_ref", "x_ref", "y_ref"):
        assert not _findings(fail, key), (key, fail)


# ---------------------------------------------------------------------------
# the finding stands
# ---------------------------------------------------------------------------

def test_a_cartesian_deck_is_still_refused(tmp_path):
    """The solver adopts a header georeference only on a terrain run, so
    nothing can supply the key on an i_grid 1 deck, whatever grid.inp holds,
    and the requirement is unchanged."""
    deck = _write(tmp_path, "warmx.inp", DECK % 1)
    _write(tmp_path, "grid.inp", TERRAIN_MESH)
    fail, _warn = vd.validate(deck)
    assert _findings(fail, "R_earth"), fail
    assert _findings(fail, "lat_ref"), fail
    assert not [n for n in _notes(deck) if "'R_earth'" in n]


def test_an_n_fit_the_generator_refuses_is_refused_by_name(tmp_path):
    """n_fit 0 is the generation-1 discriminator and grid_generation refuses
    it on an elevation data set: such a mesh carries no georeference."""
    deck = _write(tmp_path, "warmx.inp", DECK % 2)
    _write(tmp_path, "grid.inp",
           TERRAIN_MESH.replace("n_fit 1", "n_fit 0"))
    fail, _warn = vd.validate(deck)
    got = _findings(fail, "R_earth")
    assert got, fail
    assert "no georeference" in got[0] and "n_fit 0" in got[0]


def test_a_gaussian_grid_inp_supplies_no_georeference(tmp_path):
    """Under i_topo 2 the header is generation 1 with n_fit 0: the mesh
    carries no georeference, so the terrain deck must state the key."""
    deck = _write(tmp_path, "warmx.inp", DECK % 2)
    _write(tmp_path, "grid.inp", GAUSS_MESH)
    fail, _warn = vd.validate(deck)
    got = _findings(fail, "R_earth")
    assert got, fail
    assert "i_topo 2" in got[0] and "no georeference" in got[0], got
    assert not [n for n in _notes(deck) if "'R_earth'" in n]


def test_a_cartesian_grid_inp_supplies_no_georeference(tmp_path):
    """A grid.inp with no i_grid line is Cartesian (i_grid 1): its header is
    generation 1, so nothing is adopted even beside a terrain deck, and a
    georeference key it states is not read by the generator either."""
    deck = _write(tmp_path, "warmx.inp", DECK % 2)
    _write(tmp_path, "grid.inp", "Nx 8\nNy 1\nNz 8\nxL 1000.0\n")
    fail, _warn = vd.validate(deck)
    got = _findings(fail, "R_earth")
    assert got, fail
    assert "i_grid 1" in got[0] and "no georeference" in got[0], got


def test_omega_earth_stays_a_hard_requirement(tmp_path):
    """It rides the Coriolis promotion but is not a header field."""
    deck = _write(tmp_path, "warmx.inp", "i_grid 2\ni_coriolis 1\n")
    _write(tmp_path, "grid.inp", TERRAIN_MESH)
    fail, _warn = vd.validate(deck)
    assert _findings(fail, "omega_earth"), fail
    assert not _findings(fail, "R_earth"), fail


# ---------------------------------------------------------------------------
# could not check
# ---------------------------------------------------------------------------

def test_no_mesh_deck_downgrades_to_the_notes_channel(tmp_path):
    """A deck validated on its own -- the common case for a deck under review
    away from its mesh -- cannot be judged either way, so the finding moves to
    the informational channel with what would have to be true."""
    deck = _write(tmp_path, "warmx.inp", DECK % 2)
    fail, _warn = vd.validate(deck)
    assert not _findings(fail, "R_earth"), fail
    note = [n for n in _notes(deck) if "'R_earth'" in n]
    assert len(note) == 1, note
    assert "no grid.inp was found" in note[0]
    assert "params.out" in note[0]


def test_the_notes_never_move_the_verdict(tmp_path):
    """The channel contract: validate() keeps its (fail, warn) return and a
    caller that ignores the notes list sees the same verdict."""
    deck = _write(tmp_path, "warmx.inp", DECK % 2)
    _write(tmp_path, "grid.inp", TERRAIN_MESH)
    a = vd.validate(deck)
    notes = []
    b = vd.validate(deck, None, notes)
    assert a == b
    assert notes


# ---------------------------------------------------------------------------
# the catalogs read as the rule reads
# ---------------------------------------------------------------------------

def test_the_catalog_condition_states_the_escape():
    """gen_catalog's 'When required' prose is built from required_condition,
    so the qualifier has to be in that string or the catalogs keep telling a
    reader the deck must state the key."""
    P = schema_io.get_parameters()
    for name in ("R_earth", "lat_ref", "lon_ref", "x_ref", "y_ref"):
        cond = P[name]["required_condition"]
        assert "or supplied by the mesh" in cond, (name, cond)
        assert "params.out" in cond, (name, cond)
    assert "or supplied by the mesh" not in P["omega_earth"]["required_condition"]
