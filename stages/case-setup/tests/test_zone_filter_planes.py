"""The deck check's floor of three z planes per zone with a grid-scale
filter armed on the zone engine (check_inputs.f k_interface block), and
its hand-coded mirror validate_deck.check_zone_filter_planes().

Expectation column = the solver's rule: where i_amr is 0 and the cleanse
(i_cleanse 1) or the scrub (i_scrub 1 at Nz > 1) is armed, every zone holds
at least three z planes, because the filters' five-point z stencil takes
three donor planes from the zone beside an interface.  The planes of a zone
follow set_range.f: bottom k_interface1, between interfaces their
difference, top Nz minus the last interface.  The two-plane floor of every
zoned deck is a separate rule and stays prose only.
"""
import re

import pytest

import src_tree
import validate_deck as vd


def _fails(deck):
    present = {k: str(v) for k, v in deck.items()}
    eff = vd.effective(present)
    fail = []
    vd.check_zone_filter_planes(present, eff, fail)
    return fail


def _zoned(*kif, **extra):
    deck = {"Nz": 40, "i_grid": 1}
    for m, k in enumerate(kif, start=1):
        deck["k_interface%d" % m] = k
    deck.update(extra)
    return deck


@pytest.mark.parametrize("kif, where", [
    ((2, 20), "bottom zone holds 2"),
    ((10, 12, 30), "between k_interface1 and k_interface2 holds 2"),
    ((10, 38), "top zone (above k_interface2) holds 2"),
])
def test_two_plane_zone_is_refused_at_the_defaults(kif, where):
    fail = _fails(_zoned(*kif))
    assert len(fail) == 1, fail
    assert where in fail[0]
    assert "at least 3 z planes" in fail[0]


@pytest.mark.parametrize("kif", [(3, 20), (10, 13, 30), (10, 37)])
def test_three_plane_zone_is_admitted(kif):
    assert _fails(_zoned(*kif)) == []


def test_every_thin_zone_is_named():
    fail = _fails(_zoned(2, 4, 38))
    assert len(fail) == 3, fail


@pytest.mark.parametrize("arming", [
    {"i_cleanse": 1, "i_scrub": 0},
    {"i_cleanse": 0, "i_scrub": 1},
])
def test_either_filter_arms_the_floor(arming):
    assert len(_fails(_zoned(2, 20, **arming))) == 1


def test_filters_unarmed_are_admitted():
    assert _fails(_zoned(2, 20, i_cleanse=0, i_scrub=0)) == []


def test_the_forest_is_outside_the_rule():
    assert _fails(_zoned(2, 20, i_amr=1)) == []


def test_unzoned_deck_is_outside_the_rule():
    assert _fails({"Nz": 2, "i_grid": 1}) == []


def test_the_mirror_is_wired_into_validate(tmp_path):
    deck = tmp_path / "thin.inp"
    deck.write_text("Nz 40\ni_grid 1\nk_interface1 10\nk_interface2 12\n")
    fail, _warn = vd.validate(str(deck))
    assert any("holds 2 z planes" in f for f in fail), fail


def test_solver_rule_has_the_same_condition_and_floor():
    src = open(src_tree.path("check_inputs.f")).read()
    i = src.find("every zone must be at least three z planes thick")
    assert i >= 0, "check_inputs.f lost the three-plane floor"
    body = re.sub(r"\n     &", " ", src[i:i + 4000])
    assert re.search(r"i_amr \.eq\. 0 \.and\. \( i_cleanse \.eq\. 1 "
                     r"\.or\.\s+\( i_scrub \.eq\. 1 \.and\. Nz \.gt\. 1 \)",
                     body), "the arming condition changed"
    assert body.count("n_zpl .lt. 3") == 2
