"""The patch forest's deck NOTEs and their offline twins (issue #887).

Recurring task served: any edit of the i_amr or z_tmean blocks of
check_inputs.f or of validate_deck.notes_amr().  Expectation column =
the current solver:

  * a z_tmean band on a forest deck (i_amr >= 1): the forest does not reach
    neutral_tmean.f and writes none of the T_dom, Tb_dom, T_band and Tb_band
    columns, so check_inputs.f states the band inert instead of announcing
    'Tmean band: z = ...';
  * the hysteresis band of the curvature indicators: amr_ind 3 and 4 read
    undivided second differences (amr_indicator.f ind_d2()), which a (2,2)
    bisection divides by four on a resolved feature, so with
    amr_alo >= amr_ahi/4 (and amr_regrid_int > 0) a NOTE says that a feature
    between amr_ahi and 4*amr_alo is refined and released on alternate
    checks: the calibration's pair (0.05, 0.02) draws it, the production
    pair (0.05, 0.005) and the catalog default (0.10, 0.02) do not;
  * the fade band of the frames class: the deck check cannot read the mesh
    or the frame count, so on a lattice background.neutral (and where no
    file is staged) it notes a window reaching below z1_fade and says the
    exact rule is checked at load (amr_driver.f amr_fade_admit()); a column
    file draws none;
  * the unzoned 2-D i_pencil_ion NOTE is the slab's layout measurement and
    is not printed on a forest deck.

Each twin is informational: no verdict moves.  The shipped example decks
draw neither threshold NOTE, and the z_tmean NOTE exactly where a forest deck
states a band.
"""
import glob
import os

import pytest

import src_tree
import validate_deck as vd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))

HYST = "amr_alo >= amr_ahi/4"
TBAND = "writes no T_dom, Tb_dom, T_band or Tb_band column"
FADE = "starts below the terrain fade top"


def _notes(tmp_path, body, name="d.inp", bg_form=None):
    deck = tmp_path / name
    deck.write_text(body)
    fail, warn = vd.validate(str(deck))
    notes = vd.notes_for(vd.parse_deck(str(deck))["present"], bg_form)
    return fail, warn, notes


def _amr(extra):
    return ("i_amr            1\n"
            "amr_regrid_int   8\n"
            "amr_max_level    1\n" + extra)


@pytest.mark.parametrize("ind, ahi, alo, nreg, hit", [
    (3, 0.05, 0.02, 8, True),       # the calibration's pair
    (4, 0.05, 0.0125, 8, True),     # exactly amr_ahi/4
    (3, 0.05, 0.005, 8, False),     # the production pair
    (3, 0.10, 0.02, 8, False),      # the catalog default pair
    (1, 0.05, 0.02, 8, False),      # not a curvature indicator
    (3, 0.05, 0.02, 0, False),      # a static forest releases nothing
])
def test_the_hysteresis_note(tmp_path, ind, ahi, alo, nreg, hit):
    body = ("i_amr            1\n"
            "amr_max_level    1\n"
            "amr_regrid_int   %d\n"
            "i_amr_spinup     1\n"
            "amr_ind          %d\n"
            "amr_ahi          %g\n"
            "amr_alo          %g\n" % (nreg, ind, ahi, alo))
    fail, warn, notes = _notes(tmp_path, body)
    got = [n for n in notes if HYST in n]
    assert bool(got) == hit, notes
    if hit:
        assert "%g" % (0.25 * ahi) in got[0], got
    assert not [m for m in fail + warn if HYST in m]


@pytest.mark.parametrize("amr, hit", [(1, True), (0, False)])
def test_the_z_tmean_band_is_stated_inert_on_a_forest(tmp_path, amr, hit):
    body = ("i_amr            %d\n"
            "z_tmean1         80000.0\n"
            "z_tmean2         120000.0\n" % amr)
    if amr:
        body += "amr_max_level    0\namr_regrid_int   0\n"
    _fail, _warn, notes = _notes(tmp_path, body)
    assert bool([n for n in notes if TBAND in n]) == hit, notes


@pytest.mark.parametrize("zlo, form, hit", [
    (0.0, "lattice", True), (19999.0, "lattice", True),
    (24250.0, "lattice", False), (0.0, None, True), (0.0, "column", False)])
def test_the_fade_note_on_the_frames_class(tmp_path, zlo, form, hit):
    body = _amr("i_grid           2\n"
                "z1_fade          20000.0\n"
                "z_amr_lo         %.1f\n" % zlo)
    _fail, _warn, notes = _notes(tmp_path, body, bg_form=form)
    got = [n for n in notes if FADE in n]
    assert bool(got) == hit, notes
    if hit:
        assert "checks the exact rule at load" in got[0]


def test_the_unzoned_pencil_note_is_silent_on_a_forest(tmp_path):
    body = ("i_pencil_ion     1\ni_ionosphere     1\nNy               1\n"
            "i_amr            1\n")
    _fail, _warn, notes = _notes(tmp_path, body)
    assert not [n for n in notes if "unzoned 2-D ionosphere deck" in n]
    # the forest's own i_pencil_ion NOTE stays
    assert [n for n in notes if "under i_amr >= 1" in n], notes


def test_the_solver_prints_the_statements_the_twins_mirror():
    text = open(src_tree.path("check_inputs.f")).read()
    assert "'NOTE: amr_alo >= amr_ahi/4 on the curvature '," in text
    assert "amr_alo .ge. 0.25*amr_ahi" in text
    assert "'NOTE: the patch forest writes no T_dom, Tb_dom,'," in text
    assert "'z_amr_lo must lie above the top of the'" in text
    # the unzoned 2-D pencil NOTE is the slab's alone
    assert ("i_ionosphere .ge. 1 .and. i_amr .eq. 0 .and." in text)


def _example_decks():
    out = []
    for p in sorted(glob.glob(os.path.join(REPO, "skill", "examples", "**",
                                           "*.inp"), recursive=True)):
        b = os.path.basename(p)
        if "mesh" in b:
            continue
        with open(p) as fh:
            head = fh.read(20000)
        if "i_amr" in head:
            out.append(p)
    return out


def test_the_shipped_forest_examples_draw_no_threshold_or_fade_note():
    decks = _example_decks()
    assert decks, "no shipped forest deck found"
    for p in decks:
        present = vd.parse_deck(p)["present"]
        notes = vd.notes_for(present)
        hits = [n for n in notes if HYST in n or FADE in n]
        assert not hits, (p, hits)
        # the z_tmean NOTE is drawn exactly where a forest deck states a band
        # (IonoForest states one, read by the battery's slab twin rows)
        eff = vd.effective(present)
        band = (float(eff.get("z_tmean2", 0) or 0)
                > float(eff.get("z_tmean1", 0) or 0)
                and int(float(eff.get("i_amr", 0) or 0)) >= 1)
        assert bool([n for n in notes if TBAND in n]) == band, (p, notes)
