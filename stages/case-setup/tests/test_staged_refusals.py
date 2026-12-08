"""The load's refusals that read a staged input (issue #968).

``validate_deck.py staged_findings()`` applies, where the deck's directory holds
the input or its path is given, the refusals the solver states at the load
against the staged mesh and background.neutral: the two of the wind ramp's mask
(``get_background.f get_background()``, against the highest terrain node zb_top
of grid.dat), the class clauses of the terrain wall forcing that read the
240-byte block of a lattice and its fresh-start refusal on a time-dependent
lattice (``wall_ladder.f wl_load()``), the #records of a column file outside
their class and with u and v under the wind ramp
(``background_frames.f bak_frames_read()``), and on every lattice an isothermal
face at more than one frame (``wind_header.f wind_header()``) and a z0 above
the top node (``background_interp.f interp_background()``).  Without the input each is named in
the could-not-check channel and the deck reads as before.

Each refusal is read on a planted staged directory: the records of a committed
terrain example deck that name a deck parameter, with its grid.inp, a planted
grid.dat and a planted background.neutral (tests/conftest.py plant_neutral(),
through the one Python writer) beside it.  The two mask refusals are read on a
mesh without terrain as well (issue #976), where zb_top is the mesh bottom
zg(1): a copy of a committed Cartesian example deck with the mask armed, on a
planted mesh, on its grid.inp alone, and on neither.  The last test holds each
mirrored sentence to the solver source, so a reworded refusal fails here.
"""
import os
import re
import shutil

import numpy as np
import pytest

import schema_io
import src_tree
import validate_deck as vd
from conftest import plant_neutral

vd._reader_paths()
import grid_io  # noqa: E402  (the postprocess reader and its one mesh writer)

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
CASE = os.path.join(REPO, "skill", "examples", "NZ2D", "W3_1536")
DECK = os.path.join(CASE, "SingleZone", "OneWay", "warmx.inp")
NX, NY, NZ = 1536, 1, 432

pytestmark = pytest.mark.skipif(not os.path.isfile(DECK),
                                reason="the W3_1536 example is not in the tree")


# ------------------------------------------------------------------ planting

def plant_mesh(path, crest, z_top=100000.0):
    """A terrain mesh of the deck's dimensions: a ridge of height `crest` [m]
    over a 2-m floor, so zb_top = crest exactly."""
    x = np.linspace(-768000.0, 768000.0, NX + 1)
    y = np.array([0.0, 1000.0])
    z = np.linspace(0.0, z_top, NZ + 1)
    prof = 2.0 + (crest - 2.0) * 15000.0 ** 2 / (x ** 2 + 15000.0 ** 2)
    zb = np.vstack([prof, prof])
    grid_io.write_mesh(path, x, y, z, zb)


def plant_lattice(directory, grid=-1, nt=1, nx=1, name="background.neutral"):
    """A lattice background.neutral of four levels, `nt` frames and `nx` x nodes
    (one y node), its block stating the grid code `grid`."""
    return plant_neutral(directory, "lattice", nt=nt, i_grid=grid, nx=nx, name=name)


def _deck_records(text):
    """The deck `text` without the records whose key names no deck parameter
    of this tree: the general rule refuses those (test_examples_valid.py holds
    every shipped deck to it), and the refusals here are read on the rest."""
    out = []
    for ln in text.splitlines(True):
        tok = ln.split()
        if (tok and not ln.startswith("#")
                and not schema_io.is_known_label(vd.canon(tok[0]))):
            continue
        out.append(ln)
    return "".join(out)


def stage(tmp_path, deck_edit=None, crest=None, wind=None, name="run"):
    """A run directory: the example deck's records (optionally edited) with
    the case's grid.inp beside it, and the planted inputs asked for (`wind`
    the keywords of plant_lattice())."""
    d = tmp_path / name
    d.mkdir()
    text = _deck_records(open(DECK, encoding="latin-1").read())
    if deck_edit:
        text = deck_edit(text)
    (d / "warmx.inp").write_text(text, encoding="latin-1")
    shutil.copy(os.path.join(CASE, "grid.inp"), str(d / "grid.inp"))
    if crest is not None:
        plant_mesh(str(d / "grid.dat"), crest)
    if wind is not None:
        plant_lattice(str(d), **wind)
    return str(d / "warmx.inp")


def run(deck, **given):
    notes = []
    fail, warn = vd.validate(deck, os.path.join(os.path.dirname(deck), "grid.inp"),
                             notes, staged=vd.staged_inputs(deck, **given))
    return fail, warn, notes


def refusals(fail):
    return [f for f in fail if f.startswith("load refusal (")]


def set_line(key, value):
    """A deck edit that sets `key` (replacing its line, or adding it at the top)."""
    def edit(text):
        pat = re.compile(r"^%s\s.*$" % key, re.M)
        line = "%-16s %s" % (key, value)
        if pat.search(text):
            return pat.sub(line, text, count=1)
        return line + "\n" + text
    return edit


def both(*edits):
    def edit(text):
        for e in edits:
            text = e(text)
        return text
    return edit


PAIR = both(set_line("zc_damp_wind", "1500.0"), set_line("zw_damp_wind", "1000.0"))


# ------------------------------------------------------------------ the mask

def test_a_stated_pair_below_the_crest_is_refused(tmp_path):
    fail, _w, _n = run(stage(tmp_path, PAIR, crest=4000.0, wind={}))
    r = refusals(fail)
    assert len(r) == 1, fail
    assert r[0].endswith(vd.MASK_PAIR_BELOW % ("500.000", "4000.000")), r
    assert "zb_top from" in r[0] and "grid.dat" in r[0]


def test_a_stated_pair_above_the_crest_reads_valid(tmp_path):
    fail, _w, _n = run(stage(tmp_path, PAIR, crest=400.0, wind={}))
    assert fail == []


def test_a_derived_pair_with_z1_fade_below_the_crest_is_refused(tmp_path):
    fail, _w, _n = run(stage(tmp_path, set_line("z1_fade", "3000.0"), crest=4000.0,
                             wind={}))
    r = refusals(fail)
    assert len(r) == 1, fail
    assert r[0].endswith(vd.MASK_NO_EXTENT % ("3000.000", "4000.000")), r


def test_a_derived_pair_at_z1_fade_0_reads_the_mesh_top(tmp_path):
    fail, _w, _n = run(stage(tmp_path, set_line("z1_fade", "0.0"), crest=4000.0,
                             wind={}))
    assert refusals(fail) == []


# ------------------------------------------------------------------ the wall forcing

@pytest.mark.parametrize("wind, clause", [
    ({"grid": 2}, vd.WALL_WHY_GRID % 2),
    ({"grid": -3}, vd.WALL_WHY_GRID % -3),
])
def test_a_lattice_block_without_the_wall_column_is_refused(tmp_path, wind, clause):
    fail, _w, _n = run(stage(tmp_path, crest=4000.0, wind=wind))
    r = refusals(fail)
    assert len(r) == 1, fail
    assert r[0].endswith((vd.WALL_CLASS % clause) + " " + vd.WALL_CLASS_REPAIR), r
    assert "wall_ladder.f wl_load()" in r[0]


def test_the_class_chain_states_its_first_clause_alone(tmp_path):
    # i_wind_grid 3 precedes the rotated forest in the chain, which a
    # geographic code alone would meet
    edit = both(set_line("i_amr", "1"), set_line("rot_coords", "30.0"))
    fail, _w, _n = run(stage(tmp_path, edit, crest=4000.0, wind={"grid": -3}))
    r = [f for f in refusals(fail) if "wall_ladder" in f]
    assert len(r) == 1 and (vd.WALL_WHY_GRID % -3) + "." in r[0], r
    assert vd.WALL_WHY_ROT not in r[0], r


def test_geographic_winds_on_a_rotated_patch_forest_are_refused(tmp_path):
    edit = both(set_line("i_amr", "1"), set_line("rot_coords", "30.0"))
    fail, _w, _n = run(stage(tmp_path, edit, crest=4000.0, wind={"grid": -1}))
    r = [f for f in refusals(fail) if vd.WALL_WHY_ROT in f]
    assert len(r) == 1, fail
    assert r[0].endswith((vd.WALL_CLASS % vd.WALL_WHY_ROT) + " " + vd.WALL_CLASS_REPAIR)


def test_a_fresh_start_inside_a_time_dependent_lattice_is_admitted(tmp_path):
    fail, _w, _n = run(stage(tmp_path, set_line("t_initial", "3600.0"), crest=4000.0,
                             wind={"nt": 3}))
    assert not [f for f in refusals(fail) if "wall_ladder" in f], fail


def test_the_lattice_refusals_are_confined_to_the_wall_live_class(tmp_path):
    fail, _w, _n = run(stage(tmp_path, set_line("iubc_z1", "8"), crest=4000.0,
                             wind={"grid": 2}))
    assert not [f for f in refusals(fail) if "wall_ladder" in f], fail


# ------------------------------------------------------------------ every lattice

@pytest.mark.parametrize("nt, refused", [(3, True), (1, False)])
def test_an_isothermal_face_on_a_time_dependent_lattice_is_refused(tmp_path, nt,
                                                                  refused):
    fail, _w, _n = run(stage(tmp_path, set_line("itbc_z1", "1"), crest=4000.0,
                             wind={"nt": nt}))
    r = [f for f in refusals(fail) if "wind_header.f wind_header()" in f]
    assert bool(r) == refused, fail
    if refused:
        assert len(r) == 1 and r[0].endswith(vd.LATTICE_ISOTHERMAL + " (itbc_z1 1)")


@pytest.mark.parametrize("z0, refused", [("5000.0", True), ("3000.0", False)])
def test_a_z0_above_the_top_node_of_the_lattice_is_refused(tmp_path, z0, refused):
    """The planted lattice's z axis ends at 3 km (z_range 0..3 km)."""
    fail, _w, _n = run(stage(tmp_path, set_line("z0", z0), crest=4000.0,
                             wind={"nt": 1}))
    r = [f for f in refusals(fail) if vd.LATTICE_Z0_ABOVE in f]
    assert bool(r) == refused, fail
    if refused:
        assert len(r) == 1 and "background_interp.f interp_background()" in r[0]
        assert r[0].endswith("(z0 5000.000 m, top node 3000.000 m)")


def test_the_lattice_refusals_are_noted_without_a_staged_file(tmp_path):
    edit = both(set_line("itbc_z1", "1"), set_line("z0", "5000.0"))
    fail, _w, notes = run(stage(tmp_path, edit))
    assert not [f for f in refusals(fail) if "wind_header" in f
                or vd.LATTICE_Z0_ABOVE in f], fail
    assert any("wind_header.f wind_header()" in n for n in notes), notes
    assert any("background_interp.f interp_background()" in n for n in notes), notes


@pytest.mark.parametrize("grid, nx, r_earth, refused", [
    (-1, 3, "1.0", True), (-1, 3, "6367449.0", False), (-1, 1, "1.0", False),
    (1, 3, "1.0", False)])
def test_a_lat_lon_lattice_under_a_placeholder_radius_is_refused(tmp_path, grid, nx,
                                                                 r_earth, refused):
    """init.f init(): a lattice on a lat-lon grid (its block's i_grid < 0) with more
    than one horizontal node under an R_earth of at most 1.0e6 m."""
    fail, _w, _n = run(stage(tmp_path, both(set_line("R_earth", r_earth),
                                            set_line("iubc_z1", "8")),
                             crest=400.0, wind={"grid": grid, "nx": nx}))
    r = [f for f in refusals(fail) if vd.LATTICE_LATLON_REARTH in f]
    assert bool(r) == refused, fail
    if refused:
        assert len(r) == 1 and "init.f init()" in r[0] and r[0].endswith(
            "(R_earth 1.000 m)")


@pytest.mark.parametrize("iubc, flux, nx, refused", [
    ("0", "1", 3, True), ("11", "1", 3, True), ("8", "1", 3, False),
    ("0", "0", 3, False), ("0", "1", 1, False)])
def test_a_structured_lattice_over_a_wall_bottom_is_refused(tmp_path, iubc, flux, nx,
                                                            refused):
    """init.f init(): a horizontally structured lattice on the terrain mesh with the
    background-flux register live over a wall bottom whose advective flux is masked
    with no characteristic replacement (face_bc_kill.f face_bc_kill())."""
    edit = both(set_line("iubc_z1", iubc), set_line("i_backg_flux", flux))
    fail, _w, _n = run(stage(tmp_path, edit, crest=400.0, wind={"nx": nx}))
    r = [f for f in refusals(fail) if "is horizontally structured" in f]
    assert bool(r) == refused, fail
    if refused:
        assert len(r) == 1 and "init.f init()" in r[0]
        assert r[0].endswith("(iubc_z1 %s)" % iubc)
        assert vd.LATTICE_STRUCTURED_WALL % (3, 1) in r[0]


def test_the_init_refusals_are_noted_without_a_staged_file(tmp_path):
    fail, _w, notes = run(stage(tmp_path, set_line("R_earth", "1.0")))
    assert not [f for f in refusals(fail) if "init.f init()" in f], fail
    assert any("placeholder R_earth" in n and "init.f init()" in n for n in notes), notes
    assert any("wall bottom of the terrain mesh" in n for n in notes), notes


def test_an_unimportable_reader_leaves_the_file_unread(tmp_path, monkeypatch):
    """Without numpy the reader wind_file.py does not import: the staged file is
    named as not read, and no rule or refusal that reads it is decided."""
    import builtins
    real = builtins.__import__

    def no_reader(name, *a, **k):
        if name == "wind_file":
            raise ImportError("No module named 'numpy'")
        return real(name, *a, **k)
    deck = stage(tmp_path, set_line("itbc_z1", "1"), crest=4000.0, wind={"nt": 3})
    monkeypatch.setattr(builtins, "__import__", no_reader)
    fail, _w, notes = run(deck)
    assert not [f for f in refusals(fail) if "wind_header" in f], fail
    assert any("was not read: the reader wind_file.py needs numpy" in n
               for n in notes), notes


# ------------------------------------------------------------------ the records

def _records_deck(tmp_path, text, records, name):
    d = tmp_path / name
    d.mkdir()
    deck = d / "warmx.inp"
    deck.write_text(text)
    if records is not False:
        plant_neutral(str(d), "column", records=records)
    return str(deck)


def test_records_on_a_terrain_deck_are_refused(tmp_path):
    deck = _records_deck(tmp_path, "i_grid 2\n", "T", "t")
    r = refusals(vd.validate(deck)[0])
    assert len(r) == 1 and r[0].endswith(vd.FRAMES_ENVELOPE), r
    assert "background_frames.f bak_frames_read()" in r[0], r
    deck = _records_deck(tmp_path, "i_grid 2\n", None, "s")
    assert refusals(vd.validate(deck)[0]) == []


@pytest.mark.parametrize("deck, refused", [
    ("i_grid 1\n", False), ("i_grid 1\ni_full 1\n", True),
    ("i_grid 1\nk_interface1 64\n", True),
    ("i_grid 1\ni_restart 2\n", True)])
def test_records_outside_the_plain_cartesian_single_zone_class(tmp_path, deck,
                                                               refused):
    r = refusals(vd.validate(_records_deck(tmp_path, deck, "T", "c"))[0])
    assert bool([f for f in r if f.endswith(vd.FRAMES_ENVELOPE)]) == refused, r


@pytest.mark.parametrize("records, refused", [("Tuv", True), ("T", False),
                                              (None, False)])
def test_records_of_u_and_v_under_the_wind_ramp_are_refused(tmp_path, records,
                                                            refused):
    text = "i_grid 1\ni_damp_wind 1\nt_force 600.0\n"
    r = refusals(vd.validate(_records_deck(tmp_path, text, records, "r"))[0])
    hit = [f for f in r if f.endswith(vd.RAMP_RECORDS % "background.neutral")]
    assert bool(hit) == refused, r


def test_the_records_refusals_are_noted_without_a_staged_file(tmp_path):
    notes = []
    deck = _records_deck(tmp_path, "i_grid 2\ni_damp_wind 1\nt_force 600.0\n",
                         False, "n")
    fail, _w = vd.validate(deck, notes=notes)
    assert refusals(fail) == [], fail
    got = [n for n in notes if "background_frames.f bak_frames_read()" in n]
    assert len(got) == 2, notes


# ------------------------------------------------------------------ the boundaries

def test_a_stated_pair_whose_lower_edge_is_the_crest_reads_valid(tmp_path):
    # the solver refuses zc_damp_wind - zw_damp_wind .lt. zb_top: equality passes
    fail, _w, _n = run(stage(tmp_path, PAIR, crest=500.0, wind={}))
    assert refusals(fail) == [], fail


def test_a_derived_pair_whose_upper_edge_is_the_crest_is_refused(tmp_path):
    # the solver refuses z_hi .le. zb_top: equality is refused
    fail, _w, _n = run(stage(tmp_path, set_line("z1_fade", "4000.0"), crest=4000.0,
                             wind={}))
    r = refusals(fail)
    assert len(r) == 1 and r[0].endswith(vd.MASK_NO_EXTENT % ("4000.000", "4000.000")), r


def test_a_derived_pair_at_z1_fade_0_takes_the_top_node_not_the_last_row(tmp_path):
    # the crest between zg(Nz) and zg(Nz+1): the upper edge is zg(Nz+1), above it
    deck = stage(tmp_path, set_line("z1_fade", "0.0"), wind={})
    plant_mesh(os.path.join(os.path.dirname(deck), "grid.dat"), 4095.0, z_top=4100.0)
    fail, _w, _n = run(deck)
    assert not [f for f in refusals(fail) if "get_background" in f], fail


def test_the_wall_live_class_includes_iubc_z1_11(tmp_path):
    fail, _w, _n = run(stage(tmp_path, set_line("iubc_z1", "11"), crest=4000.0,
                             wind={"grid": 2}))
    r = [f for f in refusals(fail) if "wall_ladder" in f]
    assert len(r) == 1 and r[0].endswith((vd.WALL_CLASS % (vd.WALL_WHY_GRID % 2)) + " "
                                         + vd.WALL_CLASS_REPAIR), fail


def test_a_domain_aligned_file_on_a_rotated_patch_forest_is_admitted(tmp_path):
    edit = both(set_line("i_amr", "1"), set_line("rot_coords", "30.0"))
    fail, _w, _n = run(stage(tmp_path, edit, crest=4000.0, wind={"grid": 1}))
    assert not [f for f in refusals(fail) if vd.WALL_WHY_ROT in f], fail


# ------------------------------------------------------------------ without the inputs

def test_the_deck_without_its_staged_inputs_reads_valid_naming_each_refusal(tmp_path):
    fail, _w, notes = run(stage(tmp_path))
    assert fail == [], fail
    unchecked = [n for n in notes if n.startswith("could not check the load's refusal")]
    assert any("zb_top of grid.dat" in n and "get_background.f get_background()" in n
               for n in unchecked), notes
    assert any("the block of a lattice background.neutral" in n
               for n in unchecked), notes
    assert any("composition ladder" in n for n in unchecked), notes
    fail, _w, notes = run(stage(tmp_path, PAIR, name="pair"))
    assert fail == [] and any("a stated wind-ramp mask below" in n for n in notes)


def test_paths_given_beside_a_bare_deck_are_read(tmp_path):
    deck = stage(tmp_path, PAIR)
    plant_mesh(str(tmp_path / "mesh.dat"), 4000.0)
    plant_lattice(str(tmp_path), grid=2, name="w.bin")
    fail, _w, _n = run(deck, grid=str(tmp_path / "mesh.dat"),
                       neutral=str(tmp_path / "w.bin"))
    assert len(refusals(fail)) == 2, fail


def test_an_unreadable_staged_mesh_is_a_note_not_a_refusal(tmp_path):
    deck = stage(tmp_path, PAIR, wind={})
    with open(os.path.join(os.path.dirname(deck), "grid.dat"), "wb") as f:
        f.write(b"\0" * 1000)
    fail, _w, notes = run(deck)
    assert fail == [], fail
    assert any("could not be read" in n and "grid.dat" in n for n in notes), notes


def test_the_cli_names_the_staged_inputs_it_read(tmp_path, capsys, monkeypatch):
    deck = stage(tmp_path, crest=400.0, wind={})
    monkeypatch.setattr("sys.argv", ["validate_deck.py", deck])
    assert vd.main() == 0
    out = capsys.readouterr().out
    assert ("the load refusals that read the staged background.neutral and "
            "grid.dat") in out
    monkeypatch.setattr("sys.argv", ["validate_deck.py", deck, "--grid"])
    assert vd.main() == 2


# ------------------------------------------------------------------ a mesh without terrain

# At i_grid 1 zb_top is the bottom of the vertical mesh, zg(1)
# (grid_metrics.f metrics1(); metrics3() is not called), and the two mask
# refusals of get_background() apply to it (issue #976).  The vehicle is the
# committed Packet2 deck with the ramp's mask armed, on a mesh whose bottom
# lies at 1500 m.
FLAT = os.path.join(REPO, "skill", "examples", "Packet2")
FNX, FNY, FNZ = 800, 1, 384
Z_BOT, Z_TOP = 1500.0, 97500.0
ARM = both(set_line("i_damp_wind", "1"), set_line("t_force", "600.0"))


def plant_flat_mesh(path, z_bot=Z_BOT):
    """An i_grid 1 grid.dat of the deck's dimensions, its bottom at z_bot."""
    x = np.linspace(-100000.0, 100000.0, FNX + 1)
    y = np.array([-125.0, 125.0])
    z = np.linspace(z_bot, Z_TOP, FNZ + 1)
    grid_io.write_mesh(path, x, y, z)


def stage_flat(tmp_path, deck_edit=None, mesh=True, mesh_deck=True, name="flat"):
    """A run directory of the flat vehicle: the deck with the mask armed (and
    `deck_edit`), its grid.inp with the raised bottom, and the planted grid.dat."""
    d = tmp_path / name
    d.mkdir()
    text = ARM(_deck_records(open(os.path.join(FLAT, "warmx.inp"),
                                  encoding="latin-1").read()))
    if deck_edit:
        text = deck_edit(text)
    (d / "warmx.inp").write_text(text, encoding="latin-1")
    if mesh_deck:
        g = open(os.path.join(FLAT, "grid.inp"), encoding="latin-1").read()
        g = re.sub(r"^z0\s.*$", "z0            %.1f" % Z_BOT, g, count=1, flags=re.M)
        g = re.sub(r"^z1\s.*$", "z1            %.1f" % Z_TOP, g, count=1, flags=re.M)
        (d / "grid.inp").write_text(g, encoding="latin-1")
    if mesh:
        plant_flat_mesh(str(d / "grid.dat"))
    return str(d / "warmx.inp")


def run_flat(deck):
    notes = []
    g = os.path.join(os.path.dirname(deck), "grid.inp")
    fail, warn = vd.validate(deck, g if os.path.isfile(g) else None, notes,
                             staged=vd.staged_inputs(deck))
    return fail, warn, notes


FLAT_PAIR = both(set_line("zc_damp_wind", "1200.0"), set_line("zw_damp_wind", "500.0"))


def test_the_flat_vehicle_reads_valid():
    fail, _w, _n = run_flat(os.path.join(FLAT, "warmx.inp"))
    assert fail == [], fail


def test_on_a_flat_mesh_a_stated_pair_below_its_bottom_is_refused(tmp_path):
    fail, _w, _n = run_flat(stage_flat(tmp_path, FLAT_PAIR))
    r = refusals(fail)
    assert len(r) == 1, fail
    assert r[0].endswith(vd.MASK_PAIR_BELOW % ("700.000", "1500.000")), r
    assert "zb_top = zg(1) from" in r[0] and "grid.dat" in r[0], r


def test_on_a_flat_mesh_a_stated_pair_at_its_bottom_reads_valid(tmp_path):
    fail, _w, _n = run_flat(stage_flat(tmp_path, both(
        set_line("zc_damp_wind", "2000.0"), set_line("zw_damp_wind", "500.0"))))
    assert fail == [], fail


def test_on_a_flat_mesh_a_derived_pair_at_or_below_its_bottom_is_refused(tmp_path):
    for z1, name in (("1000.0", "below"), ("1500.0", "at")):
        fail, _w, _n = run_flat(stage_flat(tmp_path, set_line("z1_fade", z1), name=name))
        r = refusals(fail)
        assert len(r) == 1, fail
        assert r[0].endswith(vd.MASK_NO_EXTENT % ("%.3f" % float(z1), "1500.000")), r
    fail, _w, _n = run_flat(stage_flat(tmp_path, set_line("z1_fade", "0.0"), name="top"))
    assert fail == [], fail


def test_on_a_flat_mesh_the_mesh_deck_gives_the_bottom_where_no_mesh_is_staged(tmp_path):
    fail, _w, _n = run_flat(stage_flat(tmp_path, FLAT_PAIR, mesh=False))
    r = refusals(fail)
    assert len(r) == 1 and r[0].endswith(vd.MASK_PAIR_BELOW % ("700.000", "1500.000")), r
    assert "z0 of" in r[0] and "grid.inp" in r[0], r


def test_on_a_flat_mesh_without_a_mesh_each_refusal_is_named_unchecked(tmp_path):
    for edit, what in ((FLAT_PAIR, "a stated wind-ramp mask below zb_top"),
                       (set_line("z1_fade", "1000.0"),
                        "a derived wind-ramp mask with no extent above zb_top")):
        deck = stage_flat(tmp_path, edit, mesh=False, mesh_deck=False, name=what[:9])
        fail, _w, notes = run_flat(deck)
        assert fail == [], fail
        hit = [n for n in notes if n.startswith("could not check the load's refusal of %s" % what)]
        assert len(hit) == 1, notes
        assert "get_background.f get_background()" in hit[0]
        assert "zg(1) of grid.dat, or the z extent of grid.inp" in hit[0]


@pytest.mark.parametrize("mesh", [False, True], ids=["no-mesh", "mesh"])
def test_on_a_flat_mesh_the_mask_unarmed_reads_nothing(tmp_path, mesh):
    """get_background() refuses the mask only at i_damp_wind 1: at 0 a
    pair below the bottom of the mesh is neither refused (with the mesh
    staged) nor named unchecked (without).  The deck check refuses such a
    stated pair itself (the forbidden-when row), which is no load refusal."""
    fail, _w, notes = run_flat(stage_flat(tmp_path, both(
        FLAT_PAIR, set_line("i_damp_wind", "0")), mesh=mesh, mesh_deck=mesh))
    assert not refusals(fail), fail
    assert not [n for n in notes if "wind-ramp mask" in n], notes


# ------------------------------------------------------------------ the sentences

def _statement(lines, i):
    """The fixed-form statement holding line `i`, its continuations joined
    (columns 7 on)."""
    def cont(s):
        return len(s) > 5 and s[0] not in "cC!*" and s[5] not in " 0"
    a = i
    while cont(lines[a]):
        a -= 1
    b = i + 1
    while b < len(lines) and cont(lines[b]):
        b += 1
    return "".join(ln.rstrip("\n")[6:] for ln in lines[a:b])


def _split(text, sep):
    """`text` split at `sep` outside quotes and parentheses."""
    out, cur, depth, q, k = [], "", 0, False, 0
    while k < len(text):
        ch = text[k]
        if q:
            cur += ch
            if ch == "'":
                if text[k + 1:k + 2] == "'":
                    cur += "'"
                    k += 1
                else:
                    q = False
        elif ch == "'":
            q, cur = True, cur + ch
        elif ch == "(":
            depth, cur = depth + 1, cur + ch
        elif ch == ")":
            depth, cur = depth - 1, cur + ch
        elif depth == 0 and text.startswith(sep, k):
            out.append(cur)
            cur = ""
            k += len(sep)
            continue
        else:
            cur += ch
        k += 1
    out.append(cur)
    return out


def _render(items):
    """An output list as text: literals verbatim, every expression as %s."""
    s = ""
    for item in items:
        for part in _split(item.strip(), "//"):
            p = part.strip()
            if len(p) >= 2 and p[0] == "'" and p[-1] == "'":
                s += p[1:-1].replace("''", "'")
            else:
                s += "%s"
    return s


def solver_message(fname, anchor):
    """The text a write or print statement of the source `fname` holding the literal
    `anchor` puts out, expressions as %s, leading blanks and 'ERROR: ' removed."""
    lines = open(src_tree.path(fname), encoding="latin-1").readlines()
    hits = [i for i, ln in enumerate(lines)
            if anchor in ln and ln[:1] not in "cC!*"]
    assert len(hits) == 1, (fname, anchor, hits)
    st = _statement(lines, hits[0])
    m = re.search(r"\bprint\s*\*\s*,", st)
    if m:
        rest = st[m.end():]
    else:
        k = re.search(r"\bwrite\s*\(", st).end()
        depth, q = 1, False
        while depth:
            ch = st[k]
            if q:
                q = ch != "'"
            elif ch == "'":
                q = True
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            k += 1
        rest = st[k:]
    text = _render(_split(rest, ",")).strip()
    return text[len("ERROR: "):] if text.startswith("ERROR: ") else text


@pytest.mark.parametrize("fname, anchor, mirror", [
    ("get_background.f", "mask starts at", vd.MASK_PAIR_BELOW),
    ("get_background.f", "mask has no extent above", vd.MASK_NO_EXTENT),
    ("wall_ladder.f", "evaluates the background''s own", vd.WALL_CLASS),
    ("wall_ladder.f", "Supply a single-column", vd.WALL_CLASS_REPAIR),
    ("wall_ladder.f", "'i_wind_grid '", vd.WALL_WHY_GRID),
    ("background_frames.f", "the #records of background.neutral are",
     vd.FRAMES_ENVELOPE),
    ("background_frames.f", "states u and v in ", vd.RAMP_RECORDS),
    ("wind_header.f", "Isothermal boundary conditions do not",
     vd.LATTICE_ISOTHERMAL),
    ("background_interp.f", "z0 lies above the top node", vd.LATTICE_Z0_ABOVE),
])
def test_each_mirrored_sentence_is_the_solvers(fname, anchor, mirror):
    assert solver_message(fname, anchor) == mirror.replace("%d", "%s")


@pytest.mark.parametrize("anchors, mirror", [
    (("is a lattice on a '", "so R_earth scales the plate-carree",
      "supply the physical radius in metres"), vd.LATTICE_LATLON_REARTH),
    (("is horizontally '", "on the terrain mesh with a wall '",
      "is the wall ladder of one column '", "that differ at one height.  Supply '"),
     vd.LATTICE_STRUCTURED_WALL),
])
def test_each_mirrored_refusal_of_init_is_the_solvers(anchors, mirror):
    """init.f init() prints each refusal as consecutive lines; the mirror is
    their text joined by one blank."""
    got = " ".join(solver_message("init.f", a) for a in anchors)
    assert got == mirror.replace("%d", "%s")


def test_the_rotated_forest_clause_is_the_solvers():
    src = open(src_tree.path("wall_ladder.f"), encoding="latin-1").read()
    assert "why = '%s'" % vd.WALL_WHY_ROT in src
