"""The forest-resident ion plasma at Ny > 1 (issue #640): the deck check's
admission of the plasma on every y block of a periodic ion y, mirrored offline.

Expectation column = measured solver behaviour, the i_amr block of
``check_inputs.f`` (the forest's refusals under the ionosphere):

  * at Ny > 1 on a periodic ion y (``i_iono_bc_y 0``) the forest under the
    ionosphere is admitted -- the plasma on every y block, a field with
    by*bz /= 0 sheared in y as on the zone engine (the IonoAMR vehicle at
    b = (0, 0.8192, 0.5736)); the retired refusal of Ny > 1 is gone;
  * at Ny > 1 an open ion y (``i_iono_bc_y 1``) is refused on the forest
    naming issue #537 (the leaves carry no y-z plane);
  * the slab (``i_amr 0``) and a 2-D forest are not touched by the open-y rule.

Each arm filters the validator's failure list by the rule's own words, so a
fragment deck's unrelated findings neither mask a refusal nor invent one.
"""

import pytest

import build_schema as B
import src_tree
import validate_deck as vd

OPEN_Y = "refuses i_iono_bc_y/=0 at Ny>1"
RETIRED = "refuses Ny>1: the forest-resident ion plasma"


def _src():
    return open(src_tree.path("check_inputs.f", B.SRC),
                encoding="utf-8", errors="replace").read()


def _fails(tmp_path, text):
    deck = tmp_path / "iy.inp"
    deck.write_text(text)
    fail, _warn = vd.validate(str(deck))
    return fail


def _deck(ny=4, npy=1, bcy=0, amr=1):
    return ("i_amr %d\nNx 64\nNy %d\nNz 128\nn_pencil_y %d\n"
            "amr_bx 8\namr_bz 8\niubc_y1 5\niubc_y2 5\n"
            "i_ionosphere 1\ni_iono_bc_y %d\n"
            "b_unit_x 0.0\nb_unit_y 0.8192\nb_unit_z 0.5736\n"
            % (amr, ny, npy, bcy))


def test_the_solver_states_the_open_y_refusal_and_retires_the_old_one():
    text = _src()
    assert "     &                  'Ny>1: the forest-resident', newline," \
        not in text
    assert "'forest is issue #348.', newline" not in text
    assert ("            if( Ny .gt. 1 .and. i_iono_bc_y .ne. 0 ) then\n"
            "               print *, 'ERROR: i_amr=1 with the ionosphere "
            "refuses ',\n"
            "     &                  'i_iono_bc_y/=0 at Ny>1: the', "
            "newline,\n") in text
    assert "'(i_amr=0, issue #537).', newline" in text


@pytest.mark.parametrize("ny,npy", [(4, 1), (4, 2), (24, 1), (24, 2)])
def test_a_periodic_ion_y_forest_is_admitted(tmp_path, ny, npy):
    fail = _fails(tmp_path, _deck(ny, npy))
    assert not [f for f in fail if OPEN_Y in f or RETIRED in f], fail


@pytest.mark.parametrize("npy", [1, 2])
def test_an_open_ion_y_is_refused_on_the_forest(tmp_path, npy):
    fail = _fails(tmp_path, _deck(4, npy, bcy=1))
    hits = [f for f in fail if OPEN_Y in f]
    assert hits and "#537" in hits[0], fail


def test_the_open_y_rule_leaves_the_slab_alone(tmp_path):
    fail = _fails(tmp_path, _deck(24, 1, bcy=1, amr=0))
    assert not [f for f in fail if OPEN_Y in f], fail
