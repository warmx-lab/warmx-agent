"""Deck rules of the patch forest: two the issue #462 review repaired and
the disarm key of the release hold of issue #464.

Expectation column = measured solver behaviour (check_inputs.f, the
i_amr block):

  * The leaf ion vote of the forest-resident plasma is armed by
    i_amr = 1 with i_ionosphere >= 1, amr_ind = 4 AND amr_ion_ahi > 0 -- its own
    threshold, whose default 0 leaves the vote inert (amr_ind 4 then
    degenerates to amr_ind 3).  Its two mechanism controls, the level cap
    amr_ion_lmax and the amplitude gate amr_ion_nmin, are refused when
    STATED on a deck that does not arm the vote, since each would bound or
    gate a vote that does not run.  The review found the refusal tested the
    key and the indicator but not the threshold, so a deck stating the cap
    with amr_ion_ahi unstated passed and the cap did nothing.
  * The release hold of the leaf ion vote (issue #464) is disarmed by the
    internal-tier key i_amr_ion_hold = 0 (default 1, range 0..1), the
    control posture of the certificate's armed-disarmed pair; like the cap
    and the gate it is refused when STATED on a deck that does not arm the
    vote.
  * The energy-budget statistics (i_e_stats = 1, Cartesian only; every
    other grid class resets it to 0 with a warning) are refused under
    i_amr = 1: rhs1 reduces them over the zone communicator at each
    first-stage call, and the forest calls rhs1 once per local patch, a
    rank-dependent count.

Every arm filters the validator's failure list by the message under test,
so a fragment deck's unrelated findings neither mask a refusal nor invent
one.
"""
import pytest

import schema_io
import validate_deck as vd


VOTE = ("i_amr 1\ni_ionosphere 1\namr_ind 4\n"
        "amr_max_level 2\n")


def _validate(tmp_path, text, name="t.inp"):
    deck = tmp_path / name
    deck.write_text(text)
    return vd.validate(str(deck))


def _hits(tmp_path, text, token, name="t.inp"):
    fail, _warn = _validate(tmp_path, text, name)
    return [f for f in fail if token in f]


def _forbid_rows(key):
    return [r for r in schema_io.load_schema()["forbidden_when"]
            if key in r.get("forbid", [])]


# --------------------------------------------------------------------------
# amr_ion_lmax / amr_ion_nmin -- stated while the leaf ion vote is disarmed
# --------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["amr_ion_lmax", "amr_ion_nmin",
                                 "i_amr_ion_hold"])
def test_the_rule_names_the_vote_threshold(key):
    rows = _forbid_rows(key)
    assert len(rows) == 1, rows
    assert "amr_ion_ahi <= 0" in rows[0]["when"], rows[0]
    assert "amr_ion_ahi > 0" in rows[0]["message"], rows[0]


@pytest.mark.parametrize("key,value", [("amr_ion_lmax", "1"),
                                       ("amr_ion_nmin", "1.0e+10"),
                                       ("i_amr_ion_hold", "0")])
def test_a_stated_control_without_the_vote_threshold_is_refused(
        tmp_path, key, value):
    hits = _hits(tmp_path, VOTE + "%s %s\n" % (key, value),
                 "a stated %s requires" % key, "noahi.inp")
    assert len(hits) == 1, hits


@pytest.mark.parametrize("key,value", [("amr_ion_lmax", "1"),
                                       ("amr_ion_nmin", "1.0e+10"),
                                       ("i_amr_ion_hold", "0")])
def test_a_stated_control_at_a_zero_threshold_is_refused(
        tmp_path, key, value):
    hits = _hits(tmp_path, VOTE + "amr_ion_ahi 0.0\n%s %s\n" % (key, value),
                 "a stated %s requires" % key, "zeroahi.inp")
    assert len(hits) == 1, hits


@pytest.mark.parametrize("key,value", [("amr_ion_lmax", "1"),
                                       ("amr_ion_nmin", "1.0e+10"),
                                       ("i_amr_ion_hold", "0")])
def test_a_stated_control_with_the_vote_armed_is_accepted(
        tmp_path, key, value):
    hits = _hits(tmp_path,
                 VOTE + "amr_ion_ahi 1.0e-2\n%s %s\n" % (key, value),
                 "a stated %s requires" % key, "ahi.inp")
    assert not hits, hits


@pytest.mark.parametrize("key,value", [("amr_ion_lmax", "1"),
                                       ("amr_ion_nmin", "1.0e+10"),
                                       ("i_amr_ion_hold", "0")])
def test_a_stated_control_on_a_neutral_forest_stays_refused(
        tmp_path, key, value):
    text = VOTE.replace("i_ionosphere 1", "i_ionosphere 0")
    hits = _hits(tmp_path, text + "amr_ion_ahi 1.0e-2\n%s %s\n" % (key, value),
                 "a stated %s requires" % key, "neutral.inp")
    assert len(hits) == 1, hits


@pytest.mark.parametrize("value", ["0", "1"])
def test_the_hold_key_at_either_value_on_an_armed_deck_is_accepted(
        tmp_path, value):
    fail, _warn = _validate(
        tmp_path, VOTE + "amr_ion_ahi 1.0e-2\ni_amr_ion_hold %s\n" % value,
        "holdok.inp")
    assert not [f for f in fail if "i_amr_ion_hold" in f], fail


def test_the_hold_key_outside_its_range_is_refused(tmp_path):
    hits = _hits(tmp_path, VOTE + "amr_ion_ahi 1.0e-2\ni_amr_ion_hold 2\n",
                 "i_amr_ion_hold=2 not in allowed values", "hold2.inp")
    assert len(hits) == 1, hits


# --------------------------------------------------------------------------
# i_e_stats -- the energy-budget statistics on the forest
# --------------------------------------------------------------------------
def _stats_rows():
    return [r for r in schema_io.load_schema()["cross_field_constraints"]
            if "i_e_stats" in r.get("assert", "")]


def test_one_rule_refuses_the_statistics_on_the_forest():
    rows = _stats_rows()
    assert len(rows) == 1, rows
    assert rows[0]["when"] == "i_amr == 1 and i_grid == 1", rows[0]
    assert rows[0]["assert"] == "i_e_stats != 1", rows[0]
    for token in ("i_amr=1", "i_e_stats=1", "once per local patch"):
        assert token in rows[0]["message"], (token, rows[0])


def test_the_statistics_under_amr_are_refused(tmp_path):
    hits = _hits(tmp_path, "i_amr 1\ni_grid 1\ni_e_stats 1\n",
                 "energy-budget statistics (i_e_stats=1)", "amrst.inp")
    assert len(hits) == 1, hits


def test_the_statistics_without_amr_are_not_refused(tmp_path):
    hits = _hits(tmp_path, "i_amr 0\ni_grid 1\ni_e_stats 1\n",
                 "energy-budget statistics (i_e_stats=1)", "slabst.inp")
    assert not hits, hits


def test_a_forest_without_the_statistics_is_not_refused(tmp_path):
    hits = _hits(tmp_path, "i_amr 1\ni_grid 1\ni_e_stats 0\n",
                 "energy-budget statistics (i_e_stats=1)", "amrnost.inp")
    assert not hits, hits
