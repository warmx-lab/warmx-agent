"""The i_ionosphere mode numbering and the removed labels, as the CURRENT solver
defines them.

Expectation column = measured solver behaviour (check_inputs.f, set_labels.f):

  * i_ionosphere is 0 off / 1 one-way (ions driven, no neutral feedback) /
    2 two-way (ion drag + heating fed back).  Every two-way refusal keys on 2:
    the implicit Krylov diffusion core the feedback is certified on
    (i_dycore=1), i_iono_floor_lock=0 (a WARNING at 1, an ERROR at 2) and
    n_iono_ref_adv=0 (the companion reference held at its seed, an ERROR
    at 2 alone; issue #1044), plus the AMR forest-IMEX pairing.  A deck that
    arms the ion lateral sponge also refuses n_iono_ref_adv=0, one-way
    included (the sponge relaxes toward the companion; issue #1046).
  * i_iono_3d, eps_filt, res_min, i_mass_consv, i_prob and n_dm_avg_z2 are no
    longer labels, and i_clean_restart / i_interp are not labels either, so all
    eight name no parameter, which a stepping program refuses -- and which the
    validator reports as the generic unknown-keyword violation, with no
    per-keyword special case.  i_ipot_mixed and i_iono_yz_cross joined them at issue #304,
    both under rule R2 (a value that is a function of the mesh is the solver's
    to resolve): ipot_solve now derives its mixed-corner mode from Nyg and the
    computational-frame bx, and the y-z conduction cascade carries the
    reconstruction-based merge cross flux unconditionally, the superseded
    masked assembly having been removed with the key.  Issue #386 removed nine
    more under rule R4: the lagged-Hall Picard outer of the potential solve was
    replaced by ONE flexible-GMRES solve over the full operator, and every key
    that configured that outer -- ipot_pic_relax, ipot_npic_max, ipot_tol_pic,
    ipot_tol_in, ipot_ew_max, i_ipot_anderson, i_ipot_ew, i_ipot_conv_be -- and
    the direct-Hall alternative i_ipot_hall_direct left with it.  Issue #391
    removed two more: i_ipot_spectral, which configured the x-spectral stage
    the multilevel V-cycle replaces, and i_ipot_cthread, because the corner
    threading it selected became the standing arrangement on its unchanged
    admission class.
  * iono_date, the date of the solar position's instant, is checked on an ion
    deck alone (check_inputs.f iono_date range, three schema rules): a year
    outside 1800 to 2100 (the years for which the NOAA Solar Calculator
    states its series very good), a month outside 1 to 12, and a day outside
    its month under the Gregorian leap rule are refused, each by one rule, so
    that a date is never read silently as another day.  The tests below hold
    validate_deck to those verdicts whenever the date rules or their schema
    mirror change.
"""
import os

import pytest

import schema_io
import validate_deck as vd


REMOVED_KEYS = ("i_iono_3d", "eps_filt", "res_min", "i_mass_consv",
                "i_prob", "n_dm_avg_z2", "i_clean_restart", "i_interp",
                "i_ipot_mixed", "i_iono_yz_cross",
                # issue #386: the lagged-Hall Picard outer's whole key family
                "ipot_pic_relax", "ipot_npic_max", "ipot_tol_pic",
                "ipot_tol_in", "ipot_ew_max", "i_ipot_anderson",
                "i_ipot_ew", "i_ipot_conv_be", "i_ipot_hall_direct",
                # issue #391: the retired x-spectral stage's key, and the
                # corner-threading key the multilevel composite made standing
                "i_ipot_spectral", "i_ipot_cthread")


def _cross_field():
    return schema_io.load_schema()["cross_field_constraints"]


def _rows_mentioning(token):
    return [r for r in _cross_field() if token in r.get("when", "")]


def test_two_way_refusals_key_on_value_2():
    """The two global two-way refusals guard i_ionosphere == 2."""
    guarded = {r["assert"] for r in _rows_mentioning("i_ionosphere == 2")}
    assert "i_dycore == 1" in guarded
    assert "i_iono_floor_lock == 1" in guarded
    assert "n_iono_ref_adv >= 1" in guarded


def test_a_zero_companion_cadence_is_refused_at_two_way_alone(tmp_path):
    """n_iono_ref_adv 0 is refused at i_ionosphere 2 (the deck check's
    mirror) and admitted at 1 and 0; a positive cadence is admitted at 2
    (the control of the refusal)."""
    def refused(mode, n):
        deck = tmp_path / ("c%d_%d.inp" % (mode, n))
        deck.write_text("i_ionosphere     %d\nn_iono_ref_adv   %d\n"
                        % (mode, n))
        fail, _ = vd.validate(str(deck))
        return [f for f in fail if "n_iono_ref_adv = 0 with two-way" in f]

    assert len(refused(2, 0)) == 1
    assert refused(2, 1) == [] and refused(2, 3) == []
    assert refused(1, 0) == [] and refused(0, 0) == []


def test_a_zero_companion_cadence_is_refused_on_a_sponge_deck(tmp_path):
    """n_iono_ref_adv 0 is refused where the ion lateral sponge is armed
    (the sponge relaxes toward the companion, issue #1046), one-way and
    two-way, on an x mask and a y mask alike; admitted with the sponge off
    and on a neutral deck (the deck check's iono block); a positive cadence
    on a sponge deck is admitted (the control of the refusal)."""
    def refused(mode, mask, n):
        deck = tmp_path / ("s%d_%s_%d.inp" % (mode, mask, n))
        deck.write_text("i_ionosphere     %d\ni_iono_sponge    %s\n"
                        "n_iono_ref_adv   %d\n" % (mode, mask, n))
        fail, _ = vd.validate(str(deck))
        return [f for f in fail
                if "n_iono_ref_adv = 0 with the ion lateral sponge" in f]

    assert len(refused(1, "0011", 0)) == 1
    assert len(refused(1, "1100", 0)) == 1
    assert len(refused(2, "0011", 0)) == 1
    assert refused(1, "0011", 1) == [] and refused(1, "1100", 4) == []
    assert refused(1, "0000", 0) == [] and refused(0, "0011", 0) == []


def test_amr_forest_imex_pairing_keys_on_value_2():
    rows = [r for r in _cross_field()
            if r.get("when") == "i_amr == 1 and i_ionosphere == 2"]
    assert len(rows) == 1
    assert rows[0]["assert"] == "i_dycore == 1"


def test_no_cross_field_rule_still_keys_two_way_on_value_1():
    """Nothing may guard on the pre-renumbering two-way value."""
    stale = [r for r in _cross_field()
             if "i_ionosphere == 1" in r.get("when", "")]
    assert not stale, stale


def test_the_floor_lock_is_promoted_at_value_2():
    P = schema_io.get_parameters()
    cond = P["i_iono_floor_lock"].get("required_condition") or ""
    assert "i_ionosphere == 2" in cond, cond


def test_i_ionosphere_description_states_the_current_mapping():
    desc = schema_io.get_parameters()["i_ionosphere"]["description"].lower()
    assert "1 one-way" in desc
    assert "2 two-way" in desc


def test_removed_labels_draw_the_generic_unknown_keyword_violation(tmp_path):
    deck = tmp_path / "removed.inp"
    deck.write_text("".join("%s 0\n" % k for k in REMOVED_KEYS))
    fail, _ = vd.validate(str(deck))
    for k in REMOVED_KEYS:
        assert ("unknown keyword '%s' (not a warmx.inp parameter)" % k) in fail, k


def test_removed_labels_are_not_labels():
    """No per-keyword special case survives for any of them."""
    for k in REMOVED_KEYS:
        assert not schema_io.is_known_label(k), k


def test_the_internalized_keys_are_absent_from_the_schema_and_enrichment():
    """The two issue #304 keys leave the parameter table, the enrichment prose
    and every schema rule -- there is no retirement branch anywhere.  Issue
    #391 retires two more the same way: i_ipot_spectral with the x-spectral
    stage it configured, and i_ipot_cthread because corner threading became
    the standing arrangement on its unchanged admission class."""
    import json as _json
    import build_schema as _B
    P = schema_io.get_parameters()
    enrich = _json.load(open(_B.ENRICH))["enrichment"]
    S = schema_io.load_schema()
    blob = _json.dumps({k: v for k, v in S.items() if k != "parameters"})
    for k in ("i_ipot_mixed", "i_iono_yz_cross",
              "ipot_pic_relax", "ipot_npic_max", "ipot_tol_pic",
              "ipot_tol_in", "ipot_ew_max", "i_ipot_anderson",
              "i_ipot_ew", "i_ipot_conv_be", "i_ipot_hall_direct",
              "i_ipot_spectral", "i_ipot_cthread"):
        assert k not in P, k
        assert k not in enrich, k
        assert k not in blob, k


def test_two_way_arms_fire_and_one_way_arms_do_not(tmp_path):
    """A minimal deck exercised at each mode: the validator's verdict for the
    two-way-only rules must follow the value, not merely 'ionosphere on'."""
    base = ("i_dycore         0\n"
            "i_iono_floor_lock 0\n")

    def messages(mode):
        deck = tmp_path / ("m%d.inp" % mode)
        deck.write_text("i_ionosphere     %d\n%s" % (mode, base))
        fail, _ = vd.validate(str(deck))
        return [f for f in fail if "two-way coupling (i_ionosphere=2)" in f]

    assert len(messages(2)) == 2          # IMEX core, floor lock
    assert messages(1) == []
    assert messages(0) == []


def _date_refusals(tmp_path, mode, date):
    """The iono_date cross-field refusals validate_deck reports on a deck
    of i_ionosphere `mode` and iono_date `date`."""
    deck = tmp_path / ("d%d_%d.inp" % (mode, date))
    deck.write_text("i_ionosphere     %d\niono_date        %d\n"
                    % (mode, date))
    fail, _ = vd.validate(str(deck))
    return [f for f in fail if f.startswith("cross-field: iono_date")]


@pytest.mark.parametrize("date, rule", [
    (20230229, "must name a day of its month"),    # 29 Feb, common year
    (20231301, "must have a month from 1 to 12"),  # month 13
    (20220431, "must name a day of its month"),    # 31 April
    (19000229, "must name a day of its month"),    # century, not leap
    (17991231, "must have a year from 1800 to 2100"),
    (21010101, "must have a year from 1800 to 2100"),
])
def test_a_date_that_is_not_an_admitted_gregorian_date_is_refused(
        tmp_path, date, rule):
    """Each defective date draws exactly one refusal, the rule of its
    defect."""
    got = _date_refusals(tmp_path, 1, date)
    assert len(got) == 1, got
    assert rule in got[0], got


@pytest.mark.parametrize("date", [20240229, 20000229, 18000101, 21001231])
def test_a_gregorian_date_of_the_admitted_years_is_accepted(tmp_path, date):
    """Leap days of a leap year (2000 by the 400-year rule) and the two
    ends of the admitted years (the controls of the refusals)."""
    assert _date_refusals(tmp_path, 1, date) == []


@pytest.mark.parametrize("date", [20230229, 20231301, 17991231, 21010101])
def test_the_date_rules_do_not_apply_on_a_neutral_deck(tmp_path, date):
    """At i_ionosphere 0 the key is inert and none of the rules applies."""
    assert _date_refusals(tmp_path, 0, date) == []
