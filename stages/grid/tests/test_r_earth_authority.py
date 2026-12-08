"""The Earth radius is ONE authority across the mesh and the run (issues #295, #299).

`grid.inp` carries an `R_earth` key under `i_grid 2, i_topo 1` (generator
default 6367449.0 m,
the WGS84 rectifying-sphere radius every WARM-X terrain mesh was draped with
before the key existed) that drapes the terrain through the degree-to-distance
map, and the solver deck carries its own `R_earth` that drives plate-carree
wind sampling, the per-column solar zenith angle, the Coriolis sphericity
factor and the ionosphere's Chapman grazing geometry.  The mesh deck's radius
is the authority and the solver deck states the same value; two values would
put the mesh's geography and the run's on different spheres, so:

  * `gen_mesh.py` writes the case's deck radius into `grid.inp` when the
    grid-choices spec carries one, and omits the line otherwise so the
    generator default applies -- never a guessed radius; and
  * `check_grid_inp.py` cross-checks the deck against a `warmx.inp` beside it
    (or a `--deck` path), warning on a disagreement and reporting the default
    that applies when the mesh deck omits the key; and
  * the default itself is a literal in three independent places -- the
    generator's `grid_topography.f`, the checker's `R_EARTH_DEFAULT` and
    the postprocess projection's `geo.R_EARTH` -- so the last arm here reads
    the Fortran entry and holds the two Python copies to it.  Without that
    arm a change to the generator default would leave the checker naming a
    wrong applied default and the projection on a sphere no mesh was draped
    with, silently and with every suite green.

The radius must also survive the write bit for bit: the generator's ordinary
'%g' rendering keeps six significant digits, which would silently turn the
6367449.0 m the shipped terrain examples were draped with into 6367450.0.

No fixture data: every deck is written to pytest's tmp_path.  The arms that
read the Fortran source and the manual skip only when `src/` (or `doc/`)
itself is absent; a missing file inside it fails.
"""
import json
import os
import re
import subprocess
import sys

import pytest

SCRIPTS = os.path.normpath(os.path.join(os.path.dirname(__file__),
                                        "..", "scripts"))
POSTPROCESS = os.path.normpath(os.path.join(SCRIPTS, "..", "..",
                                            "postprocess", "scripts"))
sys.path.insert(0, SCRIPTS)

import check_grid_inp as cgi                               # noqa: E402
import gen_mesh                                            # noqa: E402

GEN = os.path.join(SCRIPTS, "gen_mesh.py")
CHECK = os.path.join(SCRIPTS, "check_grid_inp.py")

SPEC = {
    "Nx": 128, "Ny": 1, "Nz": 96,
    "xL": 1.0e5, "yL": 250.0, "z0": 0.0, "z1": 4.0e4,
    "terrain": {"lat_ref": -30.25, "lon_ref": -70.74,
                "i_dat_type": 0, "n_fit": 1, "rot_coords": 0.0},
}


def _spec(tmp_path, **over):
    s = json.loads(json.dumps(SPEC))
    ter = over.pop("terrain", None)
    if ter:
        s["terrain"].update(ter)
    s.update(over)
    p = tmp_path / "grid-choices.json"
    p.write_text(json.dumps(s))
    return str(p)


def _gen(tmp_path, spec_path):
    out = tmp_path / "run"
    out.mkdir(exist_ok=True)
    r = subprocess.run([sys.executable, GEN, spec_path, "-o", str(out)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert r.returncode == 0, r.stderr.decode()
    return out


def _terrain_keys(path):
    keys = {}
    for line in open(path).read().splitlines():
        s = line.strip()
        if not s:
            break                        # the blank line ends the keyword block
        if s.startswith("#"):
            continue
        tok = s.split()
        keys[tok[0]] = tok[1] if len(tok) > 1 else ""
    return keys


# ------------------------------------------------------------ gen_mesh

def test_no_radius_in_the_spec_omits_the_line(tmp_path):
    """With no radius given the generator writes none, so grid_generation's own
    default governs the drape -- the generator never guesses a sphere."""
    out = _gen(tmp_path, _spec(tmp_path))
    assert "R_earth" not in _terrain_keys(out / "grid.inp")


def test_terrain_radius_reaches_the_mesh_deck_exactly(tmp_path):
    """The case's deck radius is written verbatim: 6367449.0, not the
    six-digit 6.36745e+06 (= 6367450.0) a '%g' rendering would produce."""
    out = _gen(tmp_path, _spec(tmp_path, terrain={"R_earth": 6367449.0}))
    assert _terrain_keys(out / "grid.inp")["R_earth"] == "6367449.0"


def test_a_top_level_radius_reaches_the_terrain_deck(tmp_path):
    """A spec-level R_earth (the case's deck value) is carried into the
    topography section too, so the two decks cannot drift apart by
    omission."""
    out = _gen(tmp_path, _spec(tmp_path, R_earth=6371000.0))
    assert _terrain_keys(out / "grid.inp")["R_earth"] == "6371000.0"


def test_the_terrain_block_wins_over_the_top_level_radius(tmp_path):
    """An explicit terrain.R_earth is the mesh's own authority."""
    out = _gen(tmp_path, _spec(tmp_path, R_earth=6371000.0,
                               terrain={"R_earth": 6367449.0}))
    assert _terrain_keys(out / "grid.inp")["R_earth"] == "6367449.0"


# ------------------------------------------------- check_grid_inp.py

def _stage(tmp_path, mesh_radius=None, deck_radius=None, deck_name="warmx.inp"):
    d = tmp_path / "case"
    d.mkdir(exist_ok=True)
    lines = ["Nx 128", "Ny 1", "Nz 96", "xL 1.0e5", "yL 250.0", "z0 0.0",
             "z1 4.0e4", "i_grid 2", "lat_ref -30.25", "lon_ref -70.74"]
    if mesh_radius is not None:
        lines.append("R_earth %s" % mesh_radius)
    (d / "grid.inp").write_text("\n".join(lines) + "\n")
    if deck_radius is not None:
        (d / deck_name).write_text("Nx 128\ni_grid 2\nR_earth %s\n"
                                   % deck_radius)
    return d


def _run_check(mesh, extra=()):
    r = subprocess.run([sys.executable, CHECK, str(mesh)] + list(extra),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode, r.stdout.decode()


def test_equal_radii_pass(tmp_path):
    """The positive control: one sphere for the drape and the run."""
    d = _stage(tmp_path, "6367449.0", "6367449.0")
    rc, out = _run_check(d / "grid.inp")
    assert rc == 0, out
    assert "R_earth 6367449.0 matches" in out


def test_disagreeing_radii_warn_with_both_values(tmp_path):
    """A disagreement is a WARN that names both values -- a warning rather than
    an error because only the operator can decide which deck moves (the mesh
    cannot be re-draped from the checker) -- so the reader does not need a
    second run to find the other number."""
    d = _stage(tmp_path, "6367449.0", "6375428.0")
    rc, out = _run_check(d / "grid.inp")
    assert rc == 0, out
    assert "WARN" in out
    assert "R_earth disagrees with the solver deck" in out
    assert "6367449.0" in out and "6375428.0" in out


def test_an_omitted_mesh_radius_reports_the_generator_default(tmp_path):
    """With no mesh radius the checker states which value drapes the mesh,
    and warns when the deck asks for a different sphere.

    The warning must carry the same run-time consequence the stated-pair
    branch carries: the generation-2 header holds the GENERATOR DEFAULT, and
    the solver refuses a deck that disagrees with it.
    Without that sentence the branch still reads as the pre-#314 rule, where a
    mismatch merely put the mesh and the run on different spheres.
    """
    d = _stage(tmp_path, None, "6375428.0")
    rc, out = _run_check(d / "grid.inp")
    assert rc == 0, out
    assert "gives no R_earth" in out and "6367449.0" in out
    assert "WARN" in out
    assert "REFUSES" in out, out
    assert "does not start" in out, out


def test_no_deck_beside_the_mesh_raises_nothing(tmp_path):
    """The rule is cross-file: with no deck to compare against, a mesh radius
    is simply reported, never faulted."""
    d = _stage(tmp_path, "6367449.0", None)
    rc, out = _run_check(d / "grid.inp")
    assert rc == 0, out
    assert "disagrees" not in out


def test_an_explicit_deck_path_is_honored(tmp_path):
    """--deck reaches a deck that does not sit beside the mesh deck."""
    d = _stage(tmp_path, "6367449.0", "6375428.0", deck_name="other.inp")
    rc, out = _run_check(d / "grid.inp",
                         ["--deck", str(d / "other.inp")])
    assert rc == 0 and "disagrees" in out
    rc, out = _run_check(d / "grid.inp")     # no warmx.inp alongside
    assert rc == 0, out


def test_a_missing_deck_path_is_refused(tmp_path):
    """An explicit --deck that does not exist is an error, not a silent skip:
    the operator asked for the cross-check."""
    d = _stage(tmp_path, "6367449.0", None)
    rc, out = _run_check(d / "grid.inp",
                         ["--deck", str(tmp_path / "absent.inp")])
    assert rc == 1 and "does not exist" in out


# ----------------------------------------------------- the deck reader

def test_the_deck_reader_mirrors_param_reader(tmp_path):
    """deck_value follows param_reader.f: '#' comments skipped, a BLANK LINE
    ends the entire scan, matching is case-insensitive, a trailing k/c/m is a
    1e3/1e2/1e6 multiplier, and a later record overwrites an earlier one."""
    p = tmp_path / "deck.inp"
    p.write_text("# a comment\nNx 128\nr_earth 6371k\nNy 1\n")
    assert cgi.deck_value(str(p), "R_earth") == 6371000.0
    p.write_text("Nx 128\nR_earth 6367449.0\nR_earth 6375428.0\n")
    assert cgi.deck_value(str(p), "R_earth") == 6375428.0
    p.write_text("Nx 128\n\nR_earth 6367449.0\n")
    assert cgi.deck_value(str(p), "R_earth") is None
    p.write_text("Nx 128\n")
    assert cgi.deck_value(str(p), "R_earth") is None


def test_the_formatter_round_trips_every_float(tmp_path):
    """fmt renders every float as the shortest decimal that reads back as the
    same binary64, so the shipped examples' radius (and any extent above
    1e6 m) survives the trip through the mesh deck."""
    for v in (6367449.0, 6375428.0, 1234567.891, 2.5e-05, 1000000.0):
        assert float(gen_mesh.fmt(v)) == v
    assert gen_mesh.fmt(6367449.0) == "6367449.0"

# ------------------------------------- the Python mirrors vs the Fortran

import src_tree                                           # noqa: E402  (conftest.py)

# skip only where no source tree lies beside this skill/ copy; a tree without
# grid_topography.f fails
NO_SRC = not src_tree.present()
TOPOGRAPHY_F = None                   # _solver_default() reads src_tree's path

# The generator's own default, as grid_topography.f states it.  The entry is one
# fixed-form line carrying the label, the required flag and the value:
#     label(i)='R_earth'      ; required(i)=F ; value(i)=6367449.0
_R_EARTH_ENTRY = re.compile(
    r"label\(i\)\s*=\s*'R_earth'.*?value\(i\)\s*=\s*"
    r"([-+]?\d*\.?\d+(?:[dDeE][-+]?\d+)?)")


def _solver_default():
    """grid_topography.f's compiled R_earth default (a missing file fails)."""
    for line in open(TOPOGRAPHY_F or src_tree.path("grid_topography.f"), errors="replace"):
        if line[:1] in ("c", "C", "*", "!"):
            continue
        m = _R_EARTH_ENTRY.search(line)
        if m:
            return float(m.group(1).replace("d", "e").replace("D", "E"))
    raise AssertionError(
        "grid_topography.f no longer carries a one-line R_earth entry of the "
        "form label(i)='R_earth' ... value(i)=<v>; re-point this parser")


@pytest.mark.skipif(NO_SRC, reason="no src/ beside this skill/ copy")
def test_the_python_mirrors_equal_the_generator_default():
    """One authority, mechanized: the value exists as a literal in three
    places -- the solver's own default, the offline checker's
    R_EARTH_DEFAULT (which names 'the generator default that applies') and
    the postprocess projection's R_EARTH (the sphere a run whose mesh deck
    is unavailable is projected on).  Nothing else compares them, so a
    change to grid_topography.f alone would leave the checker reporting a
    wrong applied default and the projection on a sphere no mesh was
    draped with, both silently and with every suite green."""
    want = _solver_default()
    assert want is not None
    sys.path.insert(0, POSTPROCESS)
    try:
        import geo
    finally:
        sys.path.pop(0)
    assert cgi.R_EARTH_DEFAULT == want, (
        "check_grid_inp.R_EARTH_DEFAULT is %r but grid_topography.f "
        "defaults R_earth to %r" % (cgi.R_EARTH_DEFAULT, want))
    assert cgi.DEFAULT["r_earth"] == want, cgi.DEFAULT["r_earth"]
    assert geo.R_EARTH == want, (
        "geo.R_EARTH is %r but grid_topography.f defaults R_earth to %r"
        % (geo.R_EARTH, want))


@pytest.mark.skipif(NO_SRC, reason="no src/ beside this skill/ copy")
def test_the_entry_parser_is_not_vacuous(tmp_path):
    """Guard-the-guard: the parser reads a value out of the real entry
    shape and is not satisfied by a comment line mentioning the key."""
    p = tmp_path / "x.f"
    p.write_text("c     label(i)='R_earth' ; value(i)=1.0\n"
                 "      label(i)='R_earth'      ; required(i)=F ;"
                 " value(i)=1234567.0\n")
    saved = globals()["TOPOGRAPHY_F"]
    globals()["TOPOGRAPHY_F"] = str(p)
    try:
        assert _solver_default() == 1234567.0
    finally:
        globals()["TOPOGRAPHY_F"] = saved


CATALOG = os.path.normpath(os.path.join(SCRIPTS, "..", "..", "..", "warmx",
                                        "reference",
                                        "mesh-inp-parameters.md"))


@pytest.mark.skipif(NO_SRC, reason="no src/ beside this skill/ copy")
def test_the_catalog_row_states_the_generator_default():
    """The fourth copy: mesh-inp-parameters.md is hand-maintained (it is not
    one of the generated artifacts), and its Default column is what a reader
    consults before writing a mesh deck."""
    want = _solver_default()
    row = [ln for ln in open(CATALOG).read().splitlines()
           if ln.startswith("| `R_earth` |")]
    assert len(row) == 1, row
    m = re.match(r"\| `R_earth` \| `([^`]+)` \|", row[0])
    assert m, row[0]
    assert float(m.group(1)) == want, (
        "mesh-inp-parameters.md states R_earth default %s but grid_topography.f "
        "defaults it to %r" % (m.group(1), want))


# ---------------------------------------------- the mesh itself as a carrier
#
# Issue #314 added a FIFTH place the radius lives, and the only one that is
# not a copy: the mesh file.  A generation-2 grid.dat header states the sphere
# grid_generation drew the terrain from, the solver compares it with the deck to
# 1e-6 m and refuses a disagreement, and adopts it when the deck omits the key
# -- so the "one authority" of this module's docstring is now enforced at run
# time rather than only advised offline.  The arms below hold the statements
# that a reader and a checker make about that rule.

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_grid_header as tgh                             # noqa: E402


def test_geo_refs_takes_the_radius_from_the_mesh_before_the_mesh_deck(tmp_path):
    """The projection follows the same order the solver does: the mesh's own
    header first.  Without this, a run whose deck omits R_earth would be
    projected on grid.inp's value (or the module default) while the
    solver ran on the header's -- two spheres again, silently."""
    sys.path.insert(0, POSTPROCESS)
    try:
        import geo
    finally:
        sys.path.pop(0)
    d = tmp_path / "run"
    d.mkdir()
    tgh.write_grid(d / "grid.dat", tgh.gen2_record(r_earth=6367449.0),
                   i_grid=2)
    (d / "grid.inp").write_text(
        "i_grid 2\nlon_ref -70.74\nlat_ref -30.25\nR_earth 6375428.0\n")
    assert geo.geo_refs(str(d))["R"] == 6367449.0


@pytest.mark.skipif(NO_SRC, reason="no src/ beside this skill/ copy")
def test_the_catalog_row_states_the_header_carries_the_radius():
    """The catalog's R_earth row used to end 'grid.dat carries no radius field
    ...', which issue #314 made false.  The row must now state the mechanical
    rule instead, because it is what a reader consults before deciding whether
    to repeat the radius in the solver deck."""
    row = [ln for ln in open(CATALOG).read().splitlines()
           if ln.startswith("| `R_earth` |")]
    assert len(row) == 1, row
    text = row[0]
    assert "carries no radius field" not in text, (
        "the R_earth catalog row still says grid.dat carries no radius field; "
        "issue #314 put it on the generation-2 header's third line")
    for want in ("generation-2", "adopt", "refus"):
        assert want in text.lower(), (
            "the R_earth catalog row no longer states %r: the adoption and "
            "refusal rule is what makes the mesh the authority" % want)


DOC = os.path.normpath(os.path.join(SCRIPTS, "..", "..", "..", "..", "doc"))
MANUAL_RST = os.path.join(DOC, "source", "user", "grid_generation.rst")


@pytest.mark.skipif(not os.path.isdir(DOC), reason="doc/ absent")
def test_the_manual_entry_states_the_header_carries_the_radius():
    """The manual's :R_earth: entry is the user-facing copy of the catalog row
    above, and it said outright that 'grid.dat carries no radius field' -- the
    one statement issue #314 falsified.  It must state the mechanical rule the
    run now enforces, or a reader is told the opposite of what the solver
    does."""
    text = open(MANUAL_RST).read()
    i = text.index(":R_earth:")
    entry = text[i:text.index("\n:n_fit:", i)]
    assert "carries\n               no radius field" not in entry
    assert "no radius field" not in " ".join(entry.split()), entry
    flat = " ".join(entry.split()).lower()
    for want in ("generation-2", "1e-6 m", "refuses", "adopts"):
        assert want in flat, (
            "grid_generation.rst's R_earth entry no longer states %r" % want)


def test_the_checker_states_the_run_time_rule_on_a_disagreement(tmp_path):
    """The offline WARN must tell the operator what happens at run time now:
    a disagreeing deck does not start."""
    d = _stage(tmp_path, "6367449.0", "6375428.0")
    rc, out = _run_check(d / "grid.inp")
    assert rc == 0, out
    assert "REFUSES" in out, out


def test_the_checker_states_the_adoption_when_the_deck_omits_the_key(tmp_path):
    """The other half of the rule: a deck that omits R_earth inherits the
    mesh's, so the checker reports adoption rather than an unpinned run."""
    d = _stage(tmp_path, "6367449.0", None)
    (d / "warmx.inp").write_text("Nx 128\n")
    rc, out = _run_check(d / "grid.inp")
    assert rc == 0, out
    assert "ADOPTS" in out, out
