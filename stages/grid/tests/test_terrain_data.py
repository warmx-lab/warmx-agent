"""The site keys of the grid stage's terrain tools (skill/stages/grid/scripts/
terrain_data.sh and fetch_terrain_tiles.sh).

Every shipped terrain grid.inp (i_grid 2 over an elevation data set) names the
site key `data_path ${WARMX_TERRAIN_GLOBE}`
instead of the tile directory of one site, as the grid-choices file that
generates one of them does.  `terrain_data.sh fill` writes the site's GLOBE tile
directory (the environment, else the site file read through
skill/warmx/scripts/site_env.sh) into a staged copy: the data_path line becomes
`data_path <dir>/` with one trailing '/', no other byte moves, and a second
fill, or a deck naming a directory, leaves the deck untouched.  It refuses,
with the deck unchanged: an unset key, naming it; a value grid_generation cannot
read (relative, above 512 characters); a directory that does not exist; the key
at an i_dat_type other than 0; a deck with no data_path line; a symbolic link;
a tracked deck of the repository.  `terrain_data.sh path` reads
WARMX_TERRAIN_DATA from the site file as well, the environment and --store
first; fetch_terrain_tiles.sh refuses a deck that still names the key, and a
grid.inp that reads no tiles, before it runs grid_generation.  Both tools read
grid.inp as grid_generation does (a tab separator, an upper-case key, i_grid
3.0; a data_path line inside the keyword block refused; the readers' table is
skill/stages/validate/tests/test_grid_inp_readers.py).  The tile
directories are temporary directories under /tmp; no mesh program runs.
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
TD = os.path.join(SCRIPTS, "terrain_data.sh")
FETCH = os.path.join(SCRIPTS, "fetch_terrain_tiles.sh")
KEY_LINE = "data_path ${WARMX_TERRAIN_GLOBE}"

sys.path.insert(0, SCRIPTS)
import check_grid_inp                                      # noqa: E402

ALL_DECKS = sorted(
    glob.glob(os.path.join(REPO, "skill", "examples", "**", "grid.inp"),
              recursive=True)
    + glob.glob(os.path.join(REPO, "skill", "stages", "validate", "assets",
                             "*.grid.inp")))


def _reads_tiles(path):
    """grid.inp selects i_grid 2 over an elevation data set (i_topo 1)."""
    d = check_grid_inp.Deck(path)
    return d.ivalue("i_grid") == 2 and d.ivalue("i_topo") == 1


#: every shipped grid.inp that reads elevation tiles (the converted terrain
#: decks: the example terrain cases and the merged validate assets)
SHIPPED = [p for p in ALL_DECKS if _reads_tiles(p)]
CHOICES = sorted(
    p for p in glob.glob(os.path.join(REPO, "skill", "examples", "**",
                                      "grid-choices.json"), recursive=True)
    if "terrain" in json.load(open(p)))


def _rel(p):
    return os.path.relpath(p, REPO)


@pytest.fixture
def tiles():
    """A GLOBE tile directory."""
    d = tempfile.mkdtemp(prefix="wxg", dir="/tmp")
    t = os.path.join(d, "globe")
    os.mkdir(t)
    yield t
    shutil.rmtree(d, ignore_errors=True)


def _env(tmp_path, site=None, **keys):
    """The environment of one call: no site key inherited, the site file
    `site` (lines) or none, and `keys` exported."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("WARMX_TERRAIN_GLOBE", "WARMX_TERRAIN_DATA",
                        "WARMX_SITE_ENV", "WARMX_SITE_FILE")}
    if site is None:
        env["WARMX_SITE_ENV"] = ""
    else:
        f = tmp_path / "site-test.env"
        f.write_text("".join(l + "\n" for l in site))
        env["WARMX_SITE_ENV"] = str(f)
    env.update(keys)
    return env


def _run(argv, env, cwd):
    r = subprocess.run(["bash"] + argv, env=env, cwd=str(cwd),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True, timeout=60)
    return r.returncode, r.stdout, r.stderr


def _stage(tmp_path, src=None, text=None):
    run = tmp_path / "run"
    run.mkdir(exist_ok=True)
    deck = run / "grid.inp"
    if src is not None:
        shutil.copy(src, str(deck))
    else:
        deck.write_text(text)
    return deck


def _deck(idt=0, path="${WARMX_TERRAIN_GLOBE}"):
    out = ("Nx 8\nNy 1\nNz 8\nxL 8000.0\nyL 1000.0\nz0 0.0\nz1 8000.0\n"
           "i_grid 2\nlat_ref  -30.25\nlon_ref  -70.74\ni_dat_type   %d\n" % idt)
    return out + ("\ndata_path %s\n" % path if path is not None else "")


def test_the_corpus_is_not_empty():
    """Anti-vacuity: the glob finds the converted decks and the filter keeps
    the terrain ones (a deck-name change would otherwise leave every
    parametrized arm below without a case, reported as a skip)."""
    examples = [p for p in ALL_DECKS
                if os.sep + "examples" + os.sep in p]
    assert len(examples) >= 20, examples           # the example cases
    assert len(ALL_DECKS) - len(examples) >= 32, ALL_DECKS  # validate assets
    assert len(SHIPPED) >= 8, SHIPPED
    assert len(CHOICES) >= 1, CHOICES


@pytest.mark.parametrize("deck", SHIPPED, ids=[_rel(p) for p in SHIPPED])
def test_every_shipped_terrain_deck_names_the_site_key(deck):
    lines = open(deck).read().split("\n")
    dp = [l for l in lines if l.startswith("data_path ")]
    assert dp == [KEY_LINE], (_rel(deck), dp)


@pytest.mark.parametrize("spec", CHOICES, ids=[_rel(p) for p in CHOICES])
def test_every_terrain_grid_choice_names_the_site_key(spec):
    t = json.load(open(spec))["terrain"]
    assert t.get("data_path") == "${WARMX_TERRAIN_GLOBE}", (_rel(spec), t)


@pytest.mark.parametrize("deck", SHIPPED, ids=[_rel(p) for p in SHIPPED])
def test_fill_writes_the_site_directory_and_no_other_byte(deck, tmp_path,
                                                          tiles):
    staged = _stage(tmp_path, src=deck)
    env = _env(tmp_path, WARMX_TERRAIN_GLOBE=tiles)
    rc, out, err = _run([TD, "fill"], env, staged.parent)
    assert rc == 0, out + err
    want = open(deck).read().replace(KEY_LINE + "\n",
                                     "data_path %s/\n" % tiles)
    assert staged.read_text() == want
    rc, out, err = _run([TD, "fill", str(staged)], env, tmp_path)
    assert rc == 0 and "left untouched" in out and "WARN" not in out, out
    assert staged.read_text() == want


def test_fill_takes_the_key_from_the_site_file_and_the_environment_first(
        tmp_path, tiles):
    other = os.path.join(os.path.dirname(tiles), "other")
    os.mkdir(other)
    staged = _stage(tmp_path, text=_deck())
    site = ["WARMX_TERRAIN_GLOBE=%s/" % tiles]
    rc, out, err = _run([TD, "fill", str(staged)], _env(tmp_path, site),
                        tmp_path)
    assert rc == 0, out + err
    assert "\ndata_path %s/\n" % tiles in staged.read_text()
    staged.write_text(_deck())
    rc, out, err = _run([TD, "fill", str(staged)],
                        _env(tmp_path, site, WARMX_TERRAIN_GLOBE=other),
                        tmp_path)
    assert rc == 0, out + err
    assert "\ndata_path %s/\n" % other in staged.read_text()


def test_fill_refuses_an_unset_key_by_name(tmp_path):
    staged = _stage(tmp_path, text=_deck())
    rc, out, err = _run([TD, "fill", str(staged)], _env(tmp_path), tmp_path)
    assert rc == 1, out + err
    assert "WARMX_TERRAIN_GLOBE is unset" in err, err
    assert staged.read_text() == _deck()


@pytest.mark.parametrize("case", ["relative", "long", "absent", "nasadem",
                                  "no_line"])
def test_fill_refuses_what_grid_generation_cannot_read(case, tmp_path, tiles):
    key, text, why = tiles, _deck(), None
    if case == "relative":
        key, why = "globe", "not an absolute path of at most 512"
    elif case == "long":
        key, why = "/" + "t" * 512, "not an absolute path of at most 512"
    elif case == "absent":
        key, why = tiles + "_none", "names no directory"
    elif case == "nasadem":
        text, why = _deck(idt=1), "at i_dat_type 1"
    else:
        text, why = _deck(path=None), "carries no data_path line"
    staged = _stage(tmp_path, text=text)
    rc, out, err = _run([TD, "fill", str(staged)],
                        _env(tmp_path, WARMX_TERRAIN_GLOBE=key), tmp_path)
    assert rc == 1, out + err
    assert why in err, err
    assert staged.read_text() == text


def test_fill_leaves_a_deck_naming_a_directory_untouched(tmp_path, tiles):
    for path, warn in ((tiles + "/", False), ("/tmp/wxg-absent-dir/", True)):
        text = _deck(path=path)
        staged = _stage(tmp_path, text=text)
        rc, out, err = _run([TD, "fill", str(staged)],
                            _env(tmp_path, WARMX_TERRAIN_GLOBE=tiles),
                            tmp_path)
        assert rc == 0 and "left untouched" in out, out + err
        assert ("WARN" in out) == warn, out
        assert staged.read_text() == text


def test_fill_refuses_a_link_and_a_tracked_deck(tmp_path, tiles):
    target = tmp_path / "shared.inp"
    target.write_text(_deck())
    run = tmp_path / "run"
    run.mkdir()
    os.symlink(str(target), str(run / "grid.inp"))
    env = _env(tmp_path, WARMX_TERRAIN_GLOBE=tiles)
    rc, out, err = _run([TD, "fill"], env, run)
    assert rc == 1 and "symbolic link" in err, out + err
    assert target.read_text() == _deck()
    if subprocess.run(["git", "-C", REPO, "rev-parse"], stdout=subprocess.PIPE,
                      stderr=subprocess.PIPE).returncode != 0:
        pytest.skip("no git checkout to read the tracked deck from")
    deck = os.path.join(REPO, "skill", "examples", "NZ2D", "grid.inp")
    before = open(deck, "rb").read()
    try:
        rc, out, err = _run([TD, "fill", deck], env, tmp_path)
        after = open(deck, "rb").read()
    finally:
        if open(deck, "rb").read() != before:
            open(deck, "wb").write(before)
    assert rc == 1 and "tracked file of the repository" in err, out + err
    assert after == before


def test_path_takes_the_store_from_the_site_file(tmp_path):
    site = ["WARMX_TERRAIN_DATA=/x/store"]
    rc, out, err = _run([TD, "path", "0"], _env(tmp_path, site), tmp_path)
    assert (rc, out.strip()) == (0, "/x/store/globe"), out + err
    rc, out, err = _run([TD, "path", "1"],
                        _env(tmp_path, site, WARMX_TERRAIN_DATA="/y"),
                        tmp_path)
    assert (rc, out.strip()) == (0, "/y/nasadem"), out + err
    rc, out, err = _run([TD, "path", "2", "--store", "/z"],
                        _env(tmp_path, site), tmp_path)
    assert (rc, out.strip()) == (0, "/z/custom"), out + err


def test_fetch_refuses_a_deck_that_still_names_the_key(tmp_path):
    staged = _stage(tmp_path, text=_deck())
    rc, out, err = _run([FETCH], _env(tmp_path), staged.parent)
    assert rc == 1, out + err
    assert "terrain_data.sh fill grid.inp" in out, out
    assert "Discovering required tiles" not in out, out


@pytest.mark.parametrize("head", ["", "i_grid 2\ni_topo 2\ngauss_height 100.0\n"])
def test_fetch_refuses_a_grid_inp_that_reads_no_tiles(head, tmp_path):
    """A Cartesian grid.inp and a Gaussian one read no elevation tiles."""
    text = "Nx 8\nNy 1\nNz 8\nxL 8000.0\nyL 1000.0\nz0 0.0\nz1 8000.0\n" + head
    staged = _stage(tmp_path, text=text)
    rc, out, err = _run([FETCH], _env(tmp_path), staged.parent)
    assert rc == 1, out + err
    assert "it reads no elevation tiles" in out, out
    assert "Discovering required tiles" not in out, out


@pytest.mark.parametrize("line", ["data_path\t${WARMX_TERRAIN_GLOBE}",
                                  "DATA_PATH ${WARMX_TERRAIN_GLOBE}"])
def test_fill_reads_the_deck_as_grid_generation(line, tmp_path, tiles):
    """A tab separator, an upper-case key and an i_dat_type written 0.0 are
    the program's reading: the line is filled, no other byte changes."""
    head = ("Nx 8\nNy 1\nNz 8\nxL 8000.0\nyL 1000.0\nz0 0.0\nz1 8000.0\n"
            "I_GRID\t2.0\nI_DAT_TYPE 0.0\n\n# data_path is filled below\n")
    staged = _stage(tmp_path, text=head + line + "\n")
    rc, out, err = _run([TD, "fill", str(staged)],
                        _env(tmp_path, WARMX_TERRAIN_GLOBE=tiles), tmp_path)
    assert rc == 0, out + err
    assert staged.read_text() == head + "data_path %s/\n" % tiles


def test_fill_refuses_a_data_path_inside_the_keyword_block(tmp_path, tiles):
    text = _deck(path=None) + KEY_LINE + "\n"
    staged = _stage(tmp_path, text=text)
    rc, out, err = _run([TD, "fill", str(staged)],
                        _env(tmp_path, WARMX_TERRAIN_GLOBE=tiles), tmp_path)
    assert rc == 1, out + err
    assert "line 12: data_path must follow the blank line" in err, err
    assert staged.read_text() == text


@pytest.mark.parametrize("head", ["i_grid 2.0\n", "I_GRID\t2\ni_topo 1.0\n"])
def test_fetch_reads_the_class_as_grid_generation(head, tmp_path):
    """i_grid 2.0, a tab and an upper-case key read the elevation data set:
    the deck is refused for the site key it still names, not for its
    class."""
    text = ("Nx 8\nNy 1\nNz 8\nxL 8000.0\nyL 1000.0\nz0 0.0\nz1 8000.0\n"
            + head + "\nDATA_PATH\t${WARMX_TERRAIN_GLOBE}\n")
    staged = _stage(tmp_path, text=text)
    rc, out, err = _run([FETCH], _env(tmp_path), staged.parent)
    assert rc == 1, out + err
    assert "terrain_data.sh fill grid.inp" in out, out
    assert "reads no elevation tiles" not in out, out
