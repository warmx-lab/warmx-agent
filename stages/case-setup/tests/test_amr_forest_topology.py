"""The topology the patch forest is built with, and the deck rules that
keep a deck's boundary conditions and y decomposition consistent with it
(issues #257 and #640).

Expectation column = measured solver behaviour (check_inputs.f, the
i_amr == 1 block; amr_driver.f amr_load_forest() builds the forest):

  * amr_load_forest passes the x and y periodicity flags of the deck to
    forest_init_brick (px from iubc_x1, py from iubc_y1) but passes a
    non-periodic z.  A deck stating a periodic z condition would therefore
    run that condition on a forest whose bottom and top base faces carry no
    wrap neighbour, so the deck check refuses the pairing on both z faces.
  * The refusal is scoped to i_amr == 1: a non-AMR deck keeps periodic z.
  * The shipped AMR examples state non-periodic z and are unaffected; the
    example decks themselves are gated by test_examples_valid.py.
  * The forest's y direction is decomposed by n_pencil_y y blocks (issue
    #640), each one replicated x-z tree: one block at Ny = 1, and at Ny > 1
    a block count that divides Ny and leaves at least two planes per block;
    Ny = 2 is refused (one block of two planes would take its periodic y
    ghost planes from its own interior, two blocks would hold one plane
    each).  The rules are mirrored offline with the solver's messages, and
    the solver states them on the root (check_inputs.f), on every rank
    (set_range.f) and honours the stated count under the i_decomp 1 the
    forest resolves to (set_pencil_dims.f); a non-AMR deck is not touched.
"""

import pytest

import build_schema as B
import schema_io
import src_tree
import validate_deck as vd


def _validate(tmp_path, text, name="t.inp"):
    deck = tmp_path / name
    deck.write_text(text)
    return vd.validate(str(deck))


def _rows():
    return [r for r in schema_io.load_schema()["cross_field_constraints"]
            if r.get("when") == "i_amr == 1"
            and "iubc_z1" in r.get("assert", "")]


def test_one_rule_pins_the_forest_z_topology():
    rows = _rows()
    assert len(rows) == 1, rows
    assert rows[0]["assert"] == "iubc_z1 != 5 and iubc_z2 != 5", rows[0]


def test_the_message_states_the_forest_topology():
    m = _rows()[0]["message"]
    for token in ("i_amr=1", "non-periodic z", "iubc_z1/z2=5"):
        assert token in m, (token, m)


@pytest.mark.parametrize("face", ["iubc_z1", "iubc_z2"])
def test_periodic_z_under_amr_is_refused(tmp_path, face):
    fail, _warn = _validate(tmp_path, "i_amr 1\n%s 5\n" % face, "amrz.inp")
    hits = [f for f in fail if "non-periodic z" in f]
    assert len(hits) == 1, fail


def test_periodic_z_without_amr_is_not_refused(tmp_path):
    fail, _warn = _validate(tmp_path, "i_amr 0\niubc_z1 5\niubc_z2 5\n",
                            "noamr.inp")
    assert not [f for f in fail if "non-periodic z" in f], fail


def test_amr_with_non_periodic_z_is_not_refused_on_this_account(tmp_path):
    fail, _warn = _validate(tmp_path, "i_amr 1\niubc_z1 1\niubc_z2 8\n",
                            "amrok.inp")
    assert not [f for f in fail if "non-periodic z" in f], fail


# --- the forest's y blocks (issue #640) ---------------------------------

YB_ONE = "i_amr=1 at Ny=1 holds one y block"
YB_RULE = "i_amr=1 y blocks: n_pencil_y must divide Ny"
YB_NY2 = "i_amr=1 refuses Ny=2"


def _src(name):
    return open(src_tree.path(name, B.SRC), encoding="utf-8",
                errors="replace").read()


def _yrows():
    return [r for r in schema_io.load_schema()["cross_field_constraints"]
            if r.get("when", "").startswith("i_amr == 1")
            and "n_pencil_y" in r.get("assert", "")
            and "k_interface" not in r.get("when", "")]


def test_the_y_block_rules_are_mirrored():
    rows = {r["when"]: r for r in _yrows()}
    assert set(rows) == {"i_amr == 1 and Ny == 1", "i_amr == 1 and Ny > 1"}
    assert rows["i_amr == 1 and Ny == 1"]["assert"] == "n_pencil_y == 1"
    a = rows["i_amr == 1 and Ny > 1"]["assert"]
    for tok in ("Ny % n_pencil_y == 0", "Ny >= 2*n_pencil_y"):
        assert tok in a, a
    assert rows["i_amr == 1 and Ny == 1"]["message"].startswith(YB_ONE)
    assert rows["i_amr == 1 and Ny > 1"]["message"].startswith(YB_RULE)


def _yfail(tmp_path, text, token):
    fail, _warn = _validate(tmp_path, text, "yb.inp")
    return [f for f in fail if token in f]


@pytest.mark.parametrize("ny,npy", [(4, 1), (4, 2), (8, 4), (9, 3), (3, 1)])
def test_y_blocks_with_two_planes_or_more_are_admitted(tmp_path, ny, npy):
    deck = ("i_amr 1\nNy %d\nn_pencil_y %d\niubc_y1 5\niubc_y2 5\n"
            % (ny, npy))
    for tok in (YB_ONE, YB_RULE, YB_NY2):
        assert not _yfail(tmp_path, deck, tok), (ny, npy, tok)


@pytest.mark.parametrize("ny,npy", [(9, 2), (4, 4), (6, 4), (8, 3)])
def test_a_block_count_off_the_rule_is_refused(tmp_path, ny, npy):
    deck = ("i_amr 1\nNy %d\nn_pencil_y %d\niubc_y1 5\niubc_y2 5\n"
            % (ny, npy))
    assert len(_yfail(tmp_path, deck, YB_RULE)) == 1


def test_a_two_dimensional_forest_holds_one_block(tmp_path):
    assert len(_yfail(tmp_path, "i_amr 1\nNy 1\nn_pencil_y 2\n",
                      YB_ONE)) == 1
    assert not _yfail(tmp_path, "i_amr 1\nNy 1\nn_pencil_y 1\n", YB_ONE)


def test_ny_two_is_refused_at_every_block_count(tmp_path):
    for npy in (1, 2):
        deck = "i_amr 1\nNy 2\nn_pencil_y %d\niubc_y1 5\niubc_y2 5\n" % npy
        assert len(_yfail(tmp_path, deck, YB_NY2)) == 1, npy


def test_a_slab_deck_is_not_touched_by_the_y_block_rules(tmp_path):
    deck = "i_amr 0\nNy 9\nn_pencil_y 2\niubc_y1 5\niubc_y2 5\n"
    for tok in (YB_ONE, YB_RULE, YB_NY2):
        assert not _yfail(tmp_path, deck, tok), tok


def test_the_solver_states_the_y_block_rule():
    ci = _src("check_inputs.f")
    assert "'ERROR: i_amr=1 at Ny=1 holds one y block '," in ci
    assert "'ERROR: i_amr=1 y blocks: n_pencil_y must '," in ci
    assert "'ERROR: i_amr=1 refuses Ny=2: one y block''s '," in ci
    assert "requires n_pencil_y=1: patches" not in ci
    # the forest's one decomposition form: i_decomp 2 resolved to 1
    assert ("if( i_decomp .eq. 2 .and. i_amr .ge. 1 .and. Ny .gt. 1 ) then"
            in ci)
    assert "amr_setup passes pz = 0" not in ci
    sr = _src("set_range.f")
    assert "'ERROR: i_amr >= 1 y blocks: the resolved '," in sr
    assert "requires the z-slab" not in sr
    sp = _src("set_pencil_dims.f")
    assert "l_amry = i_amr .ge. 1 .and. Ny .gt. 1 .and. found(iny)" in sp
    assert "if( .not. l_amry ) n_pencil_y = 1" in sp
