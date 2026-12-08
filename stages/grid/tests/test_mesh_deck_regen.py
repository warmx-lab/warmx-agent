"""A shipped grid.inp must still be what its grid-choices.json generates.

`grid-choices.json` is the mesh AUTHORING SOURCE: the example's README names it
as the input `gen_mesh.py` turns into `grid.inp`.  Nothing checked that the
committed deck was still what that spec produces, and they had drifted apart
silently: AndesALO's spec carried a `z_stretch.sfz_max` beside its explicit
`Nz 288`, and `gen_mesh.py`'s issue #195 rule reads an `sf<ax>_max` on a `zone`
method as "grid_generation computes the count", so the regenerated deck
dropped `Nz` and emitted `sfz_max` instead.  That is not a cosmetic difference:
the count dispatch (grid_cartesian.f count_dispatch block) branches on the
presence of `Nz` ALONE, so the regenerated deck would have built the z axis
with the computed-count algorithm (`outline_s`) rather than the explicit-count
one (`outline_n`) -- a different node count and a different vertical ladder,
on a mesh whose `warmx.inp` states `Nz 288`.

The pin is SEMANTIC, not byte-wise, because three classes of difference are
legitimately free:

  * RECORD ORDER -- `read_params` matches each record's first token against the
    whole label list, so order carries no meaning (only the blank line that ends
    the scan does);
  * VALUE RENDERING -- `-1e+06` and `-1000000.0` are the same binary64 to the
    list-directed read, and `gen_mesh.fmt` deliberately moved to the shortest
    round-tripping form so a radius survives the write;
  * COMMENT TEXT -- everything past the value token is ignored by the parser.

What is NOT free is a key appearing on one side only.  Two rules decide that,
and both are read LIVE from the three sources of grid_generation
(`grid_generation.f`, `grid_cartesian.f`, `grid_topography.f`) rather than
restated here:

  * a key of a block closed by `call gkey_mark( i0, i-1, '<c>', T )` is
    PRESENCE-SENSITIVE -- the program consults its presence (`gkey_f`), so its
    absence selects a different code path and it can never be reconciled
    against a default (this is exactly the `Nz`/`sfz_max` class above);
  * any other key is reconciled against the program's own compiled default from
    its `label(i)=...; value(i)=...` table, so a deck that restates a default
    (`n_fit 1`) matches a deck that omits it.

The suite discovers every `grid-choices.json` under `skill/examples/`, so an
example that gains a spec later is pinned without editing this file.  No mesh
program is run: decks are compared, never meshes.
"""
import json
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
EXAMPLES = os.path.join(REPO, "skill", "examples")
GEN = os.path.join(SCRIPTS, "gen_mesh.py")

import src_tree                                           # noqa: E402  (conftest.py)

#: the deck and the sources whose label blocks form its key table, in the
#: order the program fills the table (grid_generation.f ggen_labels(),
#: grid_cartesian.f gcrt_labels(), grid_topography.f gtop_labels())
DECK = "grid.inp"
SOURCES = ("grid_generation.f", "grid_cartesian.f", "grid_topography.f")

# the multiplier suffixes param_reader.f accepts on a numeric token
_MULT = {"c": 100.0, "k": 1000.0, "m": 1000000.0}


# --------------------------------------------------------------- deck parsing

def parse_deck(path):
    """{key_lower: token} for a mesh deck, following read_params.

    A '#' line is a comment, the first BLANK LINE ends the keyword scan, the
    keyword is the first token of a record and matching is case-insensitive, and
    a later record overwrites an earlier one.  `data_path` is the one line
    admitted after the terminating blank line (grid_keys.f gkey_prescan()).
    """
    out = {}
    raw = open(path).read().splitlines()
    for line in raw:
        if line.startswith("data_path "):
            out["data_path"] = line[len("data_path "):].strip()
    for line in raw:
        if not line.strip():
            break                      # the blank line ends the keyword scan
        if line.lstrip().startswith("#"):
            continue
        tok = line.split()
        if len(tok) >= 2 and tok[0] != "data_path":
            out[tok[0].lower()] = tok[1]
    return out


def as_number(token):
    """The token as read_params would read it, or None if it is not numeric."""
    t = token.strip()
    mult = 1.0
    if t and t[-1].lower() in _MULT:
        mult = _MULT[t[-1].lower()]
        t = t[:-1]
    try:
        return float(t) * mult
    except ValueError:
        return None


# ------------------------------------------------- the live generator sources

_ENTRY = re.compile(r"label\(i\)\s*=\s*'([^']+)'.*?value\(i\)\s*=\s*"
                    r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[dDeE][-+]?\d+)?)")
_MARK = re.compile(r"call\s+gkey_mark\(\s*i0\s*,\s*i-1\s*,\s*'([A-Z])'"
                   r"\s*,\s*([TF])\s*\)")
_ARRAY = re.compile(r"^(.*)\((\d+)\)$")


def _code_lines(fname):
    """The non-comment lines of a fixed-form source (column-1 c/C/*/! dropped)."""
    p = src_tree.path(fname)
    return [ln for ln in open(p, errors="replace").read().splitlines()
            if ln[:1] not in ("c", "C", "*", "!")]


def key_table(fnames=SOURCES):
    """{label_lower: (default, class, presence_sensitive)} read from the label
    idiom of the sources: each `label(i)='<k>' ... value(i)=<v>` line adds a
    slot to the open block, and the `call gkey_mark( i0, i-1, '<c>', <T|F> )`
    that closes the block gives its class and presence.  An array base
    (`label(i)='dx(7)'`) is expanded to dx1..dx7, as gkey_expand() does."""
    out, block = {}, []
    for fname in fnames:
        for ln in _code_lines(fname):
            m = _ENTRY.search(ln)
            if m:
                lab = m.group(1).strip().lower()
                v = float(m.group(2).replace("d", "e").replace("D", "E"))
                a = _ARRAY.match(lab)
                if a:
                    block += [("%s%d" % (a.group(1), k), v)
                              for k in range(1, int(a.group(2)) + 1)]
                else:
                    block.append((lab, v))
                continue
            m = _MARK.search(ln)
            if m:
                for lab, v in block:
                    out[lab] = (v, m.group(1), m.group(2) == "T")
                block = []
        assert not block, ("%s: label(s) %s are not closed by a gkey_mark "
                           "call" % (fname, [b[0] for b in block]))
    return out


def defaults_of(fnames=SOURCES):
    """{label_lower: default value} from the program's own key table."""
    return {k: v[0] for k, v in key_table(fnames).items()}


def presence_sensitive(fnames=SOURCES):
    """Labels of the blocks marked presence-sensitive (gkey_mark ..., T)."""
    return {k for k, v in key_table(fnames).items() if v[2]}


# ------------------------------------------------------- the comparison itself

def semantic_diff(shipped, regen, defaults, presence):
    """Human-readable differences between two parsed decks; [] when equivalent."""
    diffs = []
    for key in sorted(set(shipped) | set(regen)):
        a, b = shipped.get(key), regen.get(key)
        if a is not None and b is not None:
            na, nb = as_number(a), as_number(b)
            if na is not None and nb is not None:
                if na != nb:
                    diffs.append("%s: shipped %s (%r) != regenerated %s (%r)"
                                 % (key, a, na, b, nb))
            elif a.strip() != b.strip():
                diffs.append("%s: shipped %r != regenerated %r" % (key, a, b))
            continue
        side, val = ("shipped", a) if a is not None else ("regenerated", b)
        other = "regenerated" if side == "shipped" else "shipped"
        if key in presence:
            diffs.append(
                "%s is in the %s deck only, and the generator consults it "
                "through gkey_f(): its presence SELECTS a code path, so the two "
                "decks build different meshes" % (key, side))
            continue
        if key not in defaults:
            diffs.append("%s is in the %s deck only and has no entry in the "
                         "generator's input table" % (key, side))
            continue
        num = as_number(val) if val is not None else None
        if num is None or num != defaults[key]:
            diffs.append("%s is in the %s deck only with value %s, which is not "
                         "the compiled default %r the %s deck would use"
                         % (key, side, val, defaults[key], other))
    return diffs


def specs():
    """Every shipped grid-choices.json, as (example_name, path)."""
    out = []
    for name in sorted(os.listdir(EXAMPLES)):
        p = os.path.join(EXAMPLES, name, "grid-choices.json")
        if os.path.isfile(p):
            out.append((name, p))
    return out


SPECS = specs()


def _regenerate(spec_path, tmp_path):
    out = tmp_path / "regen"
    out.mkdir(exist_ok=True)
    r = subprocess.run([sys.executable, GEN, spec_path, "-o", str(out)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert r.returncode == 0, (r.stdout.decode() + r.stderr.decode())
    return out


# ------------------------------------------------------------------- the arms

def test_the_suite_has_a_corpus():
    """Anti-vacuity: a green run must mean decks were actually compared."""
    assert SPECS, ("no skill/examples/*/grid-choices.json found; this suite "
                   "would pass without pinning anything")


@pytest.mark.parametrize("name,spec", SPECS, ids=[s[0] for s in SPECS])
def test_the_shipped_mesh_decks_equal_their_regeneration(name, spec, tmp_path):
    """The pin: every committed mesh deck is still what its spec generates."""
    out = _regenerate(spec, tmp_path)
    case = os.path.dirname(spec)
    checked = 0
    for deck in (DECK,):
        shipped_p = os.path.join(case, deck)
        regen_p = str(out / deck)
        assert os.path.isfile(shipped_p) == os.path.isfile(regen_p), (
            "%s: %s exists on only one side (shipped=%s, regenerated=%s)"
            % (name, deck, os.path.isfile(shipped_p), os.path.isfile(regen_p)))
        if not os.path.isfile(shipped_p):
            continue
        checked += 1
        diffs = semantic_diff(parse_deck(shipped_p), parse_deck(regen_p),
                              defaults_of(), presence_sensitive())
        assert not diffs, (
            "%s/%s has drifted from its grid-choices.json:\n  %s\n"
            "Regenerate it with gen_mesh.py, or correct the spec -- but check "
            "which mesh the shipped deck was certified with first."
            % (name, deck, "\n  ".join(diffs)))
    assert checked, "%s regenerated no deck at all" % name


def count_mismatches(name, s, run):
    """The counts of grid-choices `s` that differ from the parsed run deck `run`,
    each as a message naming the role the count plays; [] when all agree."""
    out = []
    for ax in ("x", "y", "z"):
        key = "N" + ax
        if key not in s or key.lower() not in run:
            continue
        st = s.get("%s_stretch" % ax) or {}
        role = ("recorded (grid_generation computes it: %s_stretch.sf%s_max is set)"
                % (ax, ax)) if ("sf%s_max" % ax) in st else "written into the mesh deck"
        if float(s[key]) != as_number(run[key.lower()]):
            out.append(
                "%s: grid-choices.json %s = %s, %s = %s in warmx.inp -- the count "
                "is %s, and the run deck states what the mesh actually holds"
                % (name, key, s[key], key, run[key.lower()], role))
    return out


@pytest.mark.parametrize("name,spec", SPECS, ids=[s[0] for s in SPECS])
def test_every_count_the_spec_records_equals_the_run_decks(name, spec):
    """A count in grid-choices.json plays one of two roles, and BOTH oblige it
    to equal the run deck's.

    Where the axis has no `sf<ax>_max`, `gen_mesh` writes `N<ax>` into
    grid.inp and grid_generation builds exactly that count (its presence
    selects the explicit-count path).  Where the axis HAS one, the count is
    omitted from the deck and grid_generation computes it -- the spec's `N<ax>` is
    then a RECORD of the value it computed, inert for generation and invisible
    to every other check.  That inert case is how AndesALO came to record
    Nx=2330 against a mesh of 2308.  `warmx.inp` is the authority either way:
    the solver refuses a deck whose dims do not match its grid.dat."""
    s = json.loads(open(spec).read())
    deck = os.path.join(os.path.dirname(spec), "warmx.inp")
    if not os.path.isfile(deck):
        pytest.skip("%s ships no warmx.inp to compare against" % name)
    bad = count_mismatches(name, s, parse_deck(deck))
    assert not bad, "\n".join(bad)


def test_a_recorded_count_is_held_to_the_run_deck_as_a_written_one_is():
    """Planted: no shipped grid-choices.json records a count that
    grid_generation computes, so both roles are exercised here.  A stretched x with sfx_max
    records Nx; a z without sfz_max writes Nz."""
    s = {"Nx": 2330, "Nz": 288, "x_stretch": {"method": "zone", "sfx_max": 1.02},
         "z_stretch": {"method": "zone", "dz0": 500.0}}
    run = {"nx": "2308", "nz": "288"}
    bad = count_mismatches("planted", s, run)
    assert len(bad) == 1 and bad[0].startswith("planted: grid-choices.json Nx = 2330"), bad
    assert "recorded (grid_generation computes it: x_stretch.sfx_max is set)" in bad[0], bad
    assert count_mismatches("planted", dict(s, Nx=2308), run) == []
    bad = count_mismatches("planted", dict(s, Nx=2308, Nz=282), run)
    assert len(bad) == 1 and "written into the mesh deck" in bad[0], bad
    assert count_mismatches("planted", dict(s, Nx=2308), {"nz": "288"}) == []


# ------------------------------------------------- guard the guard (mutations)

def test_a_changed_value_is_reported():
    a = {"nz": "288", "x0": "-1e+06"}
    b = {"nz": "282", "x0": "-1000000.0"}
    d = semantic_diff(a, b, defaults_of(), presence_sensitive())
    assert len(d) == 1 and d[0].startswith("nz:"), d


def test_rendering_and_order_are_not_reported():
    a = {"x0": "-1e+06", "x1": "1e+06", "nz": "288"}
    b = {"nz": "288", "x1": "1000000.0", "x0": "-1000000.0"}
    assert semantic_diff(a, b, defaults_of(), presence_sensitive()) == []


def test_a_dropped_presence_sensitive_key_is_reported():
    """The AndesALO defect itself: Nz on one side, sfz_max on the other."""
    a = {"nz": "288"}
    b = {"sfz_max": "1.02"}
    d = semantic_diff(a, b, defaults_of(), presence_sensitive())
    assert len(d) == 2, d
    assert all("gkey_f()" in x for x in d), d


def test_a_restated_default_is_reconciled_but_a_changed_one_is_not():
    """grid_generation consults n_fit by VALUE, so restating its default is
    equivalent to omitting it -- and stating anything else is not."""
    dft, pres = defaults_of(), presence_sensitive()
    assert dft["n_fit"] == 1
    assert "n_fit" not in pres
    assert semantic_diff({}, {"n_fit": "1"}, dft, pres) == []
    d = semantic_diff({}, {"n_fit": "2"}, dft, pres)
    assert len(d) == 1 and "compiled default" in d[0], d


def test_the_width_keys_are_presence_sensitive():
    """The reader is derived, not restated: x_damp0/1 are resolved from
    width_x only when width_x was stated, so an omitted width_x is not the same
    as width_x 0.0 even though 0.0 is its default."""
    pres = presence_sensitive()
    for key in ("width_x", "width_y", "x_damp0", "x_damp1"):
        assert key in pres, (key, sorted(pres))


def test_the_source_reader_is_not_vacuous():
    """The live reader must find every class in the three sources, the
    expanded arrays, and the defaults the documentation states."""
    tab = key_table()
    for key, cls in (("i_grid", "A"), ("nx", "A"), ("nz", "A"),
                     ("sfz_max", "A"), ("dx7", "A"), ("x_trans4", "A"),
                     ("i_sdz6", "A"), ("i_topo", "T"), ("i_periodic_y", "T"),
                     ("lon_ref", "R"), ("r_earth", "R"), ("rot_coords", "R"),
                     ("h_scale", "D"), ("i_coord", "A"), ("i_pole", "S"),
                     ("pole_colat", "P"),
                     ("gauss_height", "G"), ("gauss_cent_y", "G")):
        assert key in tab and tab[key][1] == cls, (key, tab.get(key))
    assert tab["r_earth"][0] == 6367449.0
    assert tab["sfx_max"][0] == 1.02 and tab["x_trans1"][0] == -9999.0
    assert "nz" in presence_sensitive()
    assert "i_type_z" not in presence_sensitive()
    assert len(presence_sensitive()) >= 20


def test_a_forest_block_refuses_a_mesh_no_forest_can_tile(tmp_path):
    """gen_mesh's optional forest block: a uniform W3-shaped mesh at Nx 1544
    with the zoned forest's interfaces is refused with the nearest admissible
    Nx and rows named; at Nx 1536 with 288/376/400 it is written."""
    base = {"Nx": 1544, "Ny": 1, "Nz": 432, "x0": -9.7e5, "x1": 9.7e5,
            "yL": 500.0, "z0": 0.0, "z1": 5.5e5, "i_grid": 1,
            "forest": {"amr_bx": 16, "amr_bz": 8, "amr_max_level": 1,
                       "k_interfaces": [286, 375, 403], "tree_lines": 1}}
    p = tmp_path / "gc.json"
    p.write_text(json.dumps(base))
    r = subprocess.run([sys.executable, GEN, str(p), "-o", str(tmp_path / "a")],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True)
    assert r.returncode == 1, r.stderr
    assert "nearest admissible Nx: 1536 or 1664" in r.stderr, r.stderr
    assert "nearest admissible rows: 288,376,400" in r.stderr, r.stderr
    assert not (tmp_path / "a" / "grid.inp").exists()
    base["Nx"] = 1536
    base["forest"]["k_interfaces"] = [288, 376, 400]
    p.write_text(json.dumps(base))
    r = subprocess.run([sys.executable, GEN, str(p), "-o", str(tmp_path / "b")],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True)
    assert r.returncode == 0, r.stderr


def _gen(tmp_path, spec, name):
    p = tmp_path / ("%s.json" % name)
    p.write_text(json.dumps(spec))
    out = tmp_path / name
    out.mkdir()
    r = subprocess.run([sys.executable, GEN, str(p), "-o", str(out)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True)
    return r, out / "grid.inp"


BOX = {"Nx": 64, "Ny": 1, "Nz": 32, "xL": 6.4e4, "yL": 500.0, "z0": 0.0,
       "z1": 3.2e4}


def test_a_gaussian_terrain_is_one_clean_grid_inp(tmp_path):
    """The Gaussian source: i_grid 2, i_topo 2, the gauss keys, no data_path,
    and a deck the checker passes."""
    spec = dict(BOX, terrain={"i_topo": 2, "gauss_height": 500.0,
                              "gauss_width_x": 4000.0, "periodic_x": True})
    r, deck = _gen(tmp_path, spec, "g")
    assert r.returncode == 0, r.stderr
    keys = parse_deck(str(deck))
    assert keys["i_grid"] == "2" and keys["i_topo"] == "2", keys
    assert keys["gauss_height"] == "500.0" and keys["i_periodic_x"] == "1"
    assert "data_path" not in keys and "\n\n" not in deck.read_text()


def test_a_data_set_terrain_puts_data_path_after_one_blank_line(tmp_path):
    spec = dict(BOX, terrain={"lat_ref": -30.25, "lon_ref": -70.74,
                              "data_path": "${WARMX_TERRAIN_GLOBE}"})
    r, deck = _gen(tmp_path, spec, "d")
    assert r.returncode == 0, r.stderr
    text = deck.read_text()
    assert text.count("\n\n") == 1, text
    assert text.endswith("\n\ndata_path ${WARMX_TERRAIN_GLOBE}\n"), text
    assert parse_deck(str(deck))["i_grid"] == "2"


@pytest.mark.parametrize("change,phrase", [
    ({"i_grid": 1, "terrain": {"lat_ref": 1.0, "lon_ref": 2.0}},
     "i_grid=1 contradicts the 'terrain' block"),
    ({"i_grid": 2}, "i_grid=2 needs a 'terrain' block"),
    ({"i_grid": 3}, "i_grid=3 invalid (1 Cartesian, 2 terrain-following)"),
    ({"terrain": {"lat_ref": 1.0, "lon_ref": 2.0, "rot": 0.0}},
     "terrain.rot names no grid choice"),
    ({"terrain": {"i_topo": 2, "gauss_height": 1.0, "gauss_width_x": 1.0,
                  "lat_ref": 1.0}},
     "terrain.lat_ref belongs to the elevation data set (i_topo 1)"),
    ({"terrain": {"lat_ref": 1.0, "lon_ref": 2.0, "gauss_height": 1.0}},
     "terrain.gauss_height belongs to the Gaussian source (i_topo 2)"),
    ({"terrain": {"i_topo": 2, "gauss_width_x": 1.0}},
     "terrain.gauss_height (required"),
    ({"z_stretch": {"method": "surface", "dz1": 10.0}},
     "z_stretch.method 'surface' unknown"),
    ({"z_stretch": {"method": "general", "dz1": 50.0, "i_sdz1": 1,
                    "z_trans1": 1.0e4}},
     "z_stretch.z_trans1 is not written for method=general"),
    ({"terrain": {"lat_ref": 1.0, "lon_ref": 2.0, "i_dat_type": 0,
                  "Nx_dat": 100}},
     "terrain.Nx_dat is a descriptor of the custom raster"),
    ({"R_earth": 6371000.0},
     "R_earth is written for an elevation data set only"),
    ({"zL": 4.0e4},
     "z extent over-determined"),
    ({"terrain": {"lat_ref": 1.0, "lon_ref": 2.0, "i_dat_type": 1,
                  "n_fit": 2}},
     "terrain.n_fit>1 with NASADEM/SRTM (i_dat_type=1) needs grid_generation "
     "-f; this generator writes n_fit 1 for tile products"),
], ids=["i_grid-1", "i_grid-2", "i_grid-3", "unknown", "dataset-in-gauss",
        "gauss-in-dataset", "gauss_height", "surface", "general-trans",
        "raster-off-type-2", "radius-cartesian", "z-over-determined",
        "tile-fit"])
def test_a_choice_the_program_would_refuse_is_elicited(tmp_path, change,
                                                       phrase):
    r, deck = _gen(tmp_path, dict(BOX, **change), "e")
    assert r.returncode == 3, r.stderr
    assert phrase in r.stderr, r.stderr
    assert not deck.exists()


#: method general on BOX's z: one zone growing from dz1 50 m at z0
GENERAL = {"method": "general", "dz1": 50.0, "i_sdz1": 1}


def test_the_general_method_builds_one_zone_of_a_computed_count(tmp_path):
    """A given count on one zone builds uniform cells and reads no stated
    spacing or direction (grid_cartesian.f gcrt_d0(), outline_n()), so the
    general method leaves the count to grid_generation and writes its
    spacings and direction as given."""
    box = {k: v for k, v in BOX.items() if k != "Nz"}
    r, deck = _gen(tmp_path, dict(box, z_stretch=GENERAL), "g")
    assert r.returncode == 0, r.stderr
    keys = parse_deck(str(deck))
    assert "nz" not in keys, keys
    assert keys["dz1"] == "50.0" and keys["i_sdz1"] == "1", keys


@pytest.mark.parametrize("stretch,phrase", [
    (GENERAL, "Nz with z_stretch method=general: on one zone a given count "
              "builds Nz uniform cells"),
    (dict(GENERAL, dz3=100.0), "z_stretch.dz3 is not written for method=general"),
    (dict(GENERAL, i_sdz2=0), "z_stretch.i_sdz2 is not written for method=general"),
    (dict(GENERAL, sfz_max=1.05), "z_stretch.sfz_max is not written for method=general"),
], ids=["count", "third-spacing", "second-direction", "rate"])
def test_a_general_choice_the_program_would_not_read_is_elicited(tmp_path, stretch,
                                                                 phrase):
    box = BOX if stretch is GENERAL else {k: v for k, v in BOX.items() if k != "Nz"}
    r, deck = _gen(tmp_path, dict(box, z_stretch=stretch), "e")
    assert r.returncode == 3 and phrase in r.stderr, r.stderr
    assert not deck.exists()


def test_a_uniform_axis_stated_by_its_spacing_leaves_the_count_computed(tmp_path):
    """method uniform with d<a>0 and no count: one zone of that spacing whose
    count grid_generation computes from the extent
    (grid_cartesian.f gcrt_d0()); with the count, both are written."""
    box = {k: v for k, v in BOX.items() if k != "Nz"}
    r, deck = _gen(tmp_path, dict(box, z_stretch={"method": "uniform", "dz0": 1000.0}), "u")
    assert r.returncode == 0, r.stderr
    keys = parse_deck(str(deck))
    assert keys["dz0"] == "1000.0" and "nz" not in keys, keys
    r, deck = _gen(tmp_path, dict(BOX, z_stretch={"method": "uniform", "dz0": 1000.0}), "n")
    assert r.returncode == 0, r.stderr
    keys = parse_deck(str(deck))
    assert keys["dz0"] == "1000.0" and keys["nz"] == "32", keys


#: i_type_z 2 on BOX's z: dz1 100 m at z0 grows to dz0 500 m at 10 km (40
#: cells), the uniform zone 10..20 km (20 cells), 20 cells above it
IT2 = {"method": "zone", "i_type_z": 2, "dz0": 500.0, "dz1": 100.0,
       "z_trans1": 1.0e4, "z_trans2": 2.0e4}


def test_i_type_2_writes_its_start_spacing(tmp_path):
    r, deck = _gen(tmp_path, dict(BOX, Nz=80, z_stretch=IT2), "t")
    assert r.returncode == 0, r.stderr
    keys = parse_deck(str(deck))
    assert keys["i_type_z"] == "2" and keys["dz1"] == "100.0" and keys["nz"] == "80", keys


@pytest.mark.parametrize("stretch,phrase", [
    ({k: v for k, v in IT2.items() if k != "dz1"}, "z_stretch needs dz1 (method=zone)"),
    (dict(IT2, i_type_z=1), "z_stretch.dz1 is the start spacing of i_type_z 2"),
    (dict(IT2, sfz_max=1.02), "i_type_z 2 shapes a given count"),
], ids=["no-dz1", "dz1-without-type-2", "type-2-with-sfmax"])
def test_an_i_type_2_choice_the_program_would_not_read_is_elicited(tmp_path, stretch,
                                                                   phrase):
    box = dict(BOX, Nz=80)
    if "sfz_max" in stretch:
        box.pop("Nz")
    r, deck = _gen(tmp_path, dict(box, z_stretch=stretch), "e")
    assert r.returncode == 3 and phrase in r.stderr, r.stderr
    assert not deck.exists()


def test_a_count_the_i_type_2_rule_refuses_is_not_written(tmp_path):
    """Nz 60 leaves the region above z_trans2 no cell (outline_n_start()):
    the checker refuses the deck, so gen_mesh writes none."""
    r, deck = _gen(tmp_path, dict(BOX, Nz=60, z_stretch=IT2), "c")
    assert r.returncode != 0 and not deck.exists(), r.stderr
    assert "state Nz >= 61" in r.stdout + r.stderr


@pytest.mark.parametrize("ext,keys", [
    ({"z0": 0.0, "zL": 4.0e4}, {"z0": "0.0", "zl": "40000.0"}),
    ({"z1": 4.0e4, "zL": 4.0e4}, {"z1": "40000.0", "zl": "40000.0"}),
    ({"z0": 0.0, "z1": 4.0e4, "zL": 4.0e4},
     {"z0": "0.0", "z1": "40000.0", "zl": "40000.0"}),
], ids=["z0-zL", "z1-zL", "consistent-triple"])
def test_the_extent_is_written_as_the_choices_give_it(tmp_path, ext, keys):
    """A stated <a>0 or <a>1 is written beside <a>L: with <a>L alone
    grid_generation centres the axis on zero (grid_cartesian.f x_extent
    block), so z0 0 with zL 40 km would otherwise build -20 to 20 km."""
    box = {k: v for k, v in BOX.items() if k not in ("z0", "z1")}
    r, deck = _gen(tmp_path, dict(box, **ext), "x")
    assert r.returncode == 0, r.stderr
    got = parse_deck(str(deck))
    assert {k: got[k] for k in got if k in ("z0", "z1", "zl")} == keys, got
