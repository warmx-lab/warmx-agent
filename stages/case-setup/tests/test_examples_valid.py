"""Regression gate: every shipped example deck stays VALID with zero warnings.

The parse-parity work of issue #32 tightened validate_deck (comma tokenization,
the separator-only terminator, indented keywords parsed rather than skipped,
the Fortran token grammar on both the scalar and the plural path). These decks
are the run-verified corpus, so any new violation or warning raised on them is
an over-refusal, not a finding.

Every deck is validated against the grid.inp the bounded walk finds; a missing
example tree, or a deck no grid.inp is found for, fails.
"""
import json
import os
import subprocess
import sys

import pytest

from conftest import EXAMPLES, example_decks, example_specs
import validate_deck as vd

DECKS = example_decks()
SPECS = example_specs()
SCRIPTS = os.path.normpath(os.path.join(os.path.dirname(EXAMPLES),
                                        "stages", "case-setup", "scripts"))


def test_every_example_deck_is_checked_against_its_grid_inp():
    """The gate is only as wide as the mesh lookup: every shipped deck must
    resolve the grid.inp of its group, and every shipped grid.inp must be the
    mesh of at least one deck (a grid.inp the walk never reaches leaves its
    cases checked without their slice bounds and georeference)."""
    assert DECKS, "example decks not present at %s" % EXAMPLES
    orphan = [n for n, _d, m in DECKS if m is None]
    assert not orphan, "decks with no grid.inp in reach: %s" % orphan
    for n, d, m in DECKS:
        assert vd._mesh_deck(d) == m, n
    used = set(m for _n, _d, m in DECKS)
    shipped = set()
    for top, _dirs, files in os.walk(EXAMPLES):
        if "grid.inp" in files:
            shipped.add(os.path.join(top, "grid.inp"))
    assert shipped, "no grid.inp under %s" % EXAMPLES
    assert shipped <= used, sorted(shipped - used)


# The ONE warning class the library ships on purpose: a two-way branch deck is
# authored before its trunk's first 2-h frame index is known, so it carries
# i_restart 1 with the placeholder nt_restart 0 until the branch step is
# resolved. validate_deck reports that as a warning (it reads a deck, never a
# run directory); the launch path refuses it outright
# (skill/warmx/scripts/deck_check.py, run by spec_gate.sh), which is what keeps
# a placeholder from reaching mpirun.
SHIPPED_WARN = "the restart step is a PLACEHOLDER"


def _unexpected(warns):
    return [w for w in warns if SHIPPED_WARN not in w]


@pytest.mark.parametrize("name,deck,mesh", DECKS, ids=[d[0] for d in DECKS])
def test_example_deck_is_valid_and_quiet(name, deck, mesh):
    fail, warn = vd.validate(deck, mesh)
    assert not fail, "%s: %s" % (name, fail)
    assert not _unexpected(warn), "%s: %s" % (name, warn)


@pytest.mark.parametrize("name,deck,mesh", DECKS, ids=[d[0] for d in DECKS])
def test_an_unresolved_branch_key_is_warned_about_and_nothing_else_is(
        name, deck, mesh):
    """The placeholder warning fires on exactly the decks that carry the
    placeholder -- a branch deck (i_restart >= 1) whose nt_restart is still 0
    -- and on no other deck. Without it a submit-ready branch deck reads clean
    offline (issue #336 review F08)."""
    present = vd.parse_deck(deck)["present"]
    i_restart = vd._num_or_none(present.get("i_restart")) or 0
    nt_restart = vd._num_or_none(present.get("nt_restart")) or 0
    _fail, warn = vd.validate(deck, mesh)
    got = [w for w in warn if SHIPPED_WARN in w]
    if i_restart >= 1 and nt_restart == 0:
        assert len(got) == 1, "%s: %s" % (name, warn)
        assert "header.000000/vel.000000" in got[0]
    else:
        assert not got, "%s: %s" % (name, warn)


@pytest.mark.skipif(not SPECS, reason="no shipped case-spec to round-trip")
@pytest.mark.parametrize("name,spec", SPECS, ids=[s[0] for s in SPECS])
def test_gen_deck_round_trip(name, spec, tmp_path):
    """gen_deck self-validates what it emits; EVERY shipped case-spec must
    produce a deck the tightened validator accepts.

    Before issue #212 this arm ran on AndesALO alone, whose parameters happen
    to carry short descriptions: the four ALO2D specs exited 1 because the
    emitter pasted full schema prose past the reader's record buffers.
    """
    out = tmp_path / "warmx.inp"
    r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "gen_deck.py"),
                        spec, "-o", str(out)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert r.returncode == 0, r.stderr.decode()
    fail, warn = vd.validate(str(out))
    assert not fail and not _unexpected(warn), (fail, warn)


@pytest.mark.skipif(not SPECS, reason="no shipped case-spec to round-trip")
def test_a_report_block_is_intake_structure_not_a_deck_key(tmp_path):
    """The case specification's ``report`` block (the run report's purpose field and the
    run's identifier ``case``, case-spec.md section 3.1, decision 1 of #838) is read by
    the run report alone: a shipped spec that carries it generates the same deck byte for
    byte, and the flat spec shape does not read it as a parameter (gen_deck._NON_PARAM)."""
    import gen_deck
    block = {"lead_field": "ne", "reason": "the ion response to the neutral wave",
             "case": "NZ2D/W3_20250625/TwoWay"}
    raw = json.load(open(SPECS[0][1]))
    decks = []
    for d, spec in (("plain", raw), ("with", dict(raw, report=block))):
        (tmp_path / d).mkdir()
        path = tmp_path / d / "case-spec.json"
        path.write_text(json.dumps(spec))
        out = tmp_path / d / "warmx.inp"
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "gen_deck.py"),
                            str(path), "-o", str(out)],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert r.returncode == 0, r.stderr.decode()
        decks.append(out.read_bytes())
    assert decks[0] == decks[1]
    flat = tmp_path / "flat.json"
    flat.write_text(json.dumps({"Nx": 64, "report": block}))
    params, _model = gen_deck.load_spec(str(flat))
    assert params == {"Nx": 64}


@pytest.mark.skipif(not SPECS, reason="no shipped case-spec to round-trip")
def test_gen_deck_stdout_is_validated(tmp_path):
    """The stdout path self-validates too (issue #212): before the fix it
    printed an unvalidated deck at rc 0, which is how an over-clamp deck left
    the generator in the first place."""
    name, spec = SPECS[0]
    r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "gen_deck.py"), spec],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.startswith(b"#"), name

    # the same spec with one out-of-enum value the case model does not override:
    # gen_deck must refuse WITHOUT printing anything on stdout.
    raw = json.load(open(spec))
    holder = raw.get("physical_decisions")
    if holder is None:
        holder = raw
    prev = holder.get("i_cfl")
    holder["i_cfl"] = {"value": 7} if isinstance(prev, dict) else 7
    bad = tmp_path / "bad-spec.json"
    bad.write_text(json.dumps(raw))
    r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "gen_deck.py"), str(bad)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert r.returncode == 1, r.stdout.decode()[:400]
    assert r.stdout == b"", "an invalid deck must never reach stdout"
    assert b"[FAIL] value check: i_cfl=7" in r.stderr, r.stderr.decode()[:400]


@pytest.mark.skipif(not SPECS, reason="no shipped case-spec to round-trip")
def test_gen_deck_stdout_selfcheck_resolves_no_mesh(tmp_path, monkeypatch):
    """The stdout path validates inside a throwaway mkdtemp directory whose
    PARENT is the system temp root, so a sibling-mesh probe there adopts any
    grid.inp another user left in /tmp as this deck's mesh. The mesh must
    be resolved as None, explicitly, and never from outside the deck's tree."""
    import tempfile
    import gen_deck
    fake_tmp = tmp_path / "systmp"
    fake_tmp.mkdir()
    decoy = fake_tmp / "grid.inp"
    decoy.write_text("Nx 8\nNy 1\nNz 8\n")
    monkeypatch.setenv("TMPDIR", str(fake_tmp))
    monkeypatch.setattr(tempfile, "tempdir", None)     # re-read TMPDIR
    # the decoy really is what a sibling probe would find from a mkdtemp path
    probe = tempfile.mkdtemp(prefix="gen_deck.")
    assert os.path.dirname(probe) == str(fake_tmp)
    assert gen_deck._sibling_mesh(os.path.join(probe, "warmx.inp")) == str(decoy)

    seen = []
    real = gen_deck.vd.validate

    def spy(path, mesh=None):
        seen.append(mesh)
        return real(path, mesh)

    monkeypatch.setattr(gen_deck.vd, "validate", spy)
    monkeypatch.setattr(sys, "argv", ["gen_deck.py", SPECS[0][1]])
    assert gen_deck.main() == 0
    assert seen == [None], seen


@pytest.mark.skipif(not SPECS, reason="no shipped case-spec to round-trip")
def test_gen_deck_finds_a_shared_mesh_deck_up_the_tree(tmp_path):
    """A multi-case example keeps ONE grid.inp at the group root, however
    deep the case directories are nested below it: one level for a flat group,
    two for NZ2D/W3_1536/<variant>/<direction>, three for
    NZ2D/<window>/<direction>/<posture>. The self-check resolves the mesh from
    the nearest ancestor that carries one -- otherwise the mesh-dependent
    slice-bound checks silently do not run on the deeper decks, which is exactly
    how a fixed one-level probe under-covered the nested groups.

    The deck's own directory still wins over every ancestor, and the walk stops
    at a directory named 'examples' so it cannot adopt a mesh from outside the
    example tree."""
    import gen_deck
    root = tmp_path / "examples" / "Group"
    lvl1 = root / "L1"
    lvl2 = lvl1 / "L2"
    lvl3 = lvl2 / "L3"
    lvl3.mkdir(parents=True)
    mesh = root / "grid.inp"
    mesh.write_text("Nx 8\n")
    for d in (lvl1, lvl2, lvl3):
        assert gen_deck._sibling_mesh(str(d / "warmx.inp")) == str(mesh), d
    # the deck's own directory wins over every ancestor
    own = lvl2 / "grid.inp"
    own.write_text("Nx 8\n")
    assert gen_deck._sibling_mesh(str(lvl2 / "warmx.inp")) == str(own)
    assert gen_deck._sibling_mesh(str(lvl3 / "warmx.inp")) == str(own)
    # and the walk stops at examples/: a mesh above it is never adopted
    stray = tmp_path / "grid.inp"
    stray.write_text("Nx 8\n")
    mesh.unlink()
    own.unlink()
    assert gen_deck._sibling_mesh(str(lvl3 / "warmx.inp")) is None


TERRAIN_GRID = ("i_grid 2\nn_fit 1\nlat_ref -30.25\nlon_ref -70.74\n"
                "R_earth 6367449.0\n")
TERRAIN_DECK = "i_grid 2\ni_coriolis 1\nomega_earth 7.292115e-5\n"


def _r_earth_notes(deck):
    notes = []
    vd.validate(deck, None, notes)
    return [n for n in notes if "'R_earth'" in n]


def test_the_shared_mesh_walk_stops_at_the_example_library_boundary(tmp_path):
    """The upward walk is a convention of the EXAMPLE LIBRARY, not of the
    filesystem. Inside examples/ a group nests its cases arbitrarily deep below
    the one mesh deck it shares, so the walk climbs; anywhere else a deck must
    read no further than one level up, or a deck staged in a scratch directory
    is validated -- and, on a terrain deck, GEOREFERENCED -- against an
    unrelated suite's mesh several levels above it (an NZ2D deck under
    <tmp>/a/b/c/d adopting another site's lat_ref/lon_ref from <tmp>/a).

    gen_deck._sibling_mesh and validate_deck._mesh_deck are the same rule and
    are asserted together, and the georeference follows the same lookup."""
    import gen_deck
    # (a) outside the library: a mesh four levels up is NOT adopted, by either
    # entry point, for the bounds or for the georeference.
    deep = tmp_path / "a" / "b" / "c" / "d"
    deep.mkdir(parents=True)
    (tmp_path / "a" / "grid.inp").write_text(TERRAIN_GRID)
    stranger = deep / "warmx.inp"
    stranger.write_text(TERRAIN_DECK)
    assert vd._mesh_deck(str(stranger)) is None
    assert gen_deck._sibling_mesh(str(stranger)) is None
    note = _r_earth_notes(str(stranger))
    assert len(note) == 1 and "no grid.inp was found" in note[0], note
    # (b) outside the library, one level up is still read -- the historical
    # behaviour a run directory staged beside its mesh deck depends on.
    near = tmp_path / "a" / "case"
    near.mkdir()
    (near / "warmx.inp").write_text(TERRAIN_DECK)
    want = str(tmp_path / "a" / "grid.inp")
    assert vd._mesh_deck(str(near / "warmx.inp")) == want
    assert gen_deck._sibling_mesh(str(near / "warmx.inp")) == want
    note = _r_earth_notes(str(near / "warmx.inp"))
    assert len(note) == 1 and "supplied by the mesh" in note[0], note


def test_the_georeference_follows_the_shared_mesh_walk(tmp_path):
    """The georeference the solver would adopt is read from the group's shared
    grid.inp, through the one lookup that also gives the slice bounds, at every
    nesting depth the library uses (issue #336 review F7)."""
    import gen_deck
    root = tmp_path / "examples" / "Group"
    for rel in ("L1", "L1/L2", "L1/L2/L3"):
        (root / rel).mkdir(parents=True, exist_ok=True)
    (root / "grid.inp").write_text(TERRAIN_GRID.replace("-30.25", "-43.60"))
    for rel in ("L1", "L1/L2", "L1/L2/L3"):
        deck = root / rel / "warmx.inp"
        deck.write_text(TERRAIN_DECK)
        assert vd._mesh_deck(str(deck)) == str(root / "grid.inp"), rel
        assert gen_deck._sibling_mesh(str(deck)) == str(root / "grid.inp"), rel
        note = _r_earth_notes(str(deck))
        assert len(note) == 1 and "supplied by the mesh" in note[0], (rel, note)
        assert "grid.inp" in note[0], rel


@pytest.mark.parametrize(
    "rel",
    [os.path.join("NZ2D", "W3_1536", "Zoned", "OneWay"),
     os.path.join("NZ2D", "W3_20250625", "OneWay")])
def test_a_shipped_terrain_case_resolves_its_shared_grid_inp(rel):
    """On the shipped nested groups the lookup finds the group's terrain
    grid.inp with NO mesh argument -- which is how validate_deck.py is invoked
    by the gates -- and that deck selects the elevation data set."""
    deck = os.path.join(EXAMPLES, rel, "warmx.inp")
    assert os.path.isfile(deck), "%s is not present" % rel
    path = vd._mesh_deck(deck)
    assert path is not None and os.path.basename(path) == "grid.inp"
    mesh = vd.parse_deck(path, solver_deck=False)["present"]
    assert vd._num_or_none(vd._mesh_value(mesh, "i_grid")) == 2
    assert vd._num_or_none(vd._mesh_value(mesh, "i_topo")) in (None, 1)
