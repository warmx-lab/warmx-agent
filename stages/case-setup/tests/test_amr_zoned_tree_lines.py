"""The tree-line rule of a zoned patch forest under the implicit diffusion,
the leaf ion conduction and the overturning closure (issue #347):
2**(n + amr_max_level) must DIVIDE amr_bx, n the number of zone interfaces.

The tree lines of the forest's implicit solve (amr_tree_lines.f tl_build():
the composite z lines and the periodic x lines) are rooted at the coarsest
zone's depth, so a leaf at the deepest depth the deck admits, n +
amr_max_level, spans whole root columns only when 2**(n + amr_max_level)
divides amr_bx.  The rule binds the users of the tree lines on a zoned
forest -- the implicit diffusion (i_dycore=1), the ion heat conduction
on the leaves (i_ionosphere>=1, the forest-resident plasma, plan slots 3
and 4 of the same tree lines) and the overturning closure (i_ovmix=1, whose layer scan runs on
their z plan) -- and reads the budget
amr_max_level, as the patch-size rule of issue #469 does; on an unzoned
forest it is that rule.

  * the solver's rule, parsed from check_inputs.f, is the divisibility
    test on amr_bx with the interface count, under i_dycore=1,
    i_ionosphere>=1 or i_ovmix=1, and its message names the three users;
  * validate_deck refuses the zoned IMEX sizes the rule does not admit and
    admits the ones it does; the explicit core and an unzoned forest are
    not touched by it;
  * every RUN row of the AMR battery whose effective deck is a zoned
    forest on the tree lines (the IMEX core or the ionosphere) satisfies
    the rule.
"""
import os
import sys

import pytest

import build_schema as B
import src_tree
import validate_deck as vd

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
EXAMPLES = os.path.join(SKILL, "examples")
BAT = os.path.join(SKILL, "stages", "validate", "amr_battery")
if BAT not in sys.path:
    sys.path.insert(0, BAT)

import manifest_reader as DM                 # noqa: E402  (path set above)

MSG = ("i_amr=1 on a zoned deck with the implicit diffusion (i_dycore=1), "
       "the leaf ion conduction (i_ionosphere>=1) or the overturning closure "
       "(i_ovmix=1) requires 2**(n + amr_max_level) to divide amr_bx")


def _hits(tmp_path, text, name="a.inp"):
    deck = tmp_path / name
    deck.write_text(text)
    fail, _warn = vd.validate(str(deck))
    return [f for f in fail if MSG in f]


def _deck(nx, nz, bx, bz, lmax, kif, dycore=1):
    s = ("i_amr 1\nNx %d\nNy 1\nNz %d\namr_bx %d\namr_bz %d\n"
         "amr_max_level %d\namr_regrid_int 0\ni_dycore %d\n"
         % (nx, nz, bx, bz, lmax, dycore))
    if dycore == 1:
        s += "theta_imp 1.0\n"
    for m, k in enumerate(kif, 1):
        s += "k_interface%d %d\n" % (m, k)
    return s


def test_the_solver_rule_is_divisibility_with_the_interfaces():
    """check_inputs.f's zoned-forest block tests mod(amr_bx,
    2**(nif_amr + amr_max_level)) under i_dycore=1, i_ionosphere>=1 or
    i_ovmix=1 and prints the message."""
    text = open(src_tree.path("check_inputs.f", B.SRC),
                encoding="utf-8", errors="replace").read()
    assert "mod( amr_bx, 2**(nif_amr + amr_max_level) ) .ne. 0" in text
    assert ("if( ( i_dycore .eq. 1 .or. i_ionosphere .ge. 1 .or.\n"
            "     &          i_ovmix .eq. 1 ) .and. amr_bx .gt. 0 .and."
            in text)
    assert "'implicit diffusion (i_dycore=1),', newline," in text
    assert "'the leaf ion conduction (i_ionosphere>=1)'," in text
    assert "' or the overturning closure (i_ovmix=1)'," in text
    assert "'of the implicit solve, of the leaf ion '," in text
    assert "'conduction and of the', newline," in text
    assert "'closure''s layer scan are rooted at the '," in text
    assert "'conduction are', newline, 'rooted at the '," not in text
    assert "'of the implicit solve are rooted at the '," not in text


@pytest.mark.parametrize("nx,nz,bx,bz,lmax,kif", [
    (64, 128, 8, 8, 3, [64]),           # 2**4 = 16 does not divide 8
    (128, 128, 16, 8, 2, [32, 64, 96]),  # 2**5 = 32 does not divide 16
    (64, 128, 8, 8, 1, [32, 64, 96]),   # 2**4 = 16 does not divide 8
])
def test_a_zoned_imex_size_the_depth_does_not_divide_is_refused(
        tmp_path, nx, nz, bx, bz, lmax, kif):
    assert _hits(tmp_path, _deck(nx, nz, bx, bz, lmax, kif)), (bx, lmax, kif)


@pytest.mark.parametrize("nx,nz,bx,bz,lmax,kif", [
    (64, 128, 8, 8, 0, [64]),           # zi1's posture: 2 divides 8
    (64, 128, 8, 8, 2, [64]),           # 8 divides 8
    (128, 128, 16, 8, 1, [32, 64, 96]),  # the W3 16 x 8 posture at level 1
    (128, 128, 16, 16, 2, [64]),        # 8 divides 16
])
def test_a_zoned_imex_size_the_depth_divides_is_admitted(
        tmp_path, nx, nz, bx, bz, lmax, kif):
    assert not _hits(tmp_path, _deck(nx, nz, bx, bz, lmax, kif)), (bx, lmax)


def test_the_explicit_core_and_an_unzoned_forest_are_not_bound(tmp_path):
    assert not _hits(tmp_path, _deck(64, 128, 8, 8, 3, [64], dycore=0),
                     "e.inp")
    assert not _hits(tmp_path, _deck(64, 128, 8, 8, 3, []), "u.inp")


def test_the_leaf_ion_conduction_binds_the_explicit_core(tmp_path):
    """On the explicit core the rule binds a zoned deck under the
    ionosphere, whose ion plasma lives on the leaves, and not a neutral
    one."""
    key = "i_ionosphere 1\n"
    assert _hits(tmp_path, _deck(64, 128, 8, 8, 3, [64], dycore=0) + key,
                 "k.inp")
    assert not _hits(tmp_path, _deck(64, 128, 8, 8, 0, [64], dycore=0)
                     + key, "k0.inp")
    assert not _hits(tmp_path, _deck(64, 128, 8, 8, 3, [64], dycore=0)
                     + "i_ionosphere 0\n", "h.inp")


def test_the_overturning_closure_binds_the_explicit_core(tmp_path):
    """The layer scan of i_ovmix=1 runs on the tree lines' z plan, so the
    rule binds a zoned explicit-core deck with the closure (at
    amr_max_level 0, the class it is admitted on: 2**n must divide
    amr_bx)."""
    ov = "i_ovmix 1\n"
    assert _hits(tmp_path, _deck(64, 128, 4, 8, 0, [32, 64, 96], dycore=0)
                 + ov, "o.inp")
    assert not _hits(tmp_path, _deck(64, 128, 8, 8, 0, [32, 64, 96],
                                     dycore=0) + ov, "o8.inp")
    assert not _hits(tmp_path, _deck(64, 128, 4, 8, 0, [32, 64, 96],
                                     dycore=0), "n.inp")


def _num(d, key, dflt):
    try:
        return int(float(d.get(key, dflt)))
    except ValueError:
        return dflt


def test_every_zoned_tree_line_battery_row_satisfies_the_rule():
    decks, bad = {}, []
    for arm, veh, extra in DM.run_rows(os.path.join(BAT, "battery.tsv")):
        if veh not in decks:
            decks[veh] = DM.read_deck(os.path.join(EXAMPLES, veh,
                                                    "warmx.inp"))
        d = DM.effective(decks[veh], extra)
        if _num(d, "i_amr", 0) != 1:
            continue
        if _num(d, "i_dycore", 0) != 1 and _num(d, "i_ionosphere", 0) < 1:
            continue
        if DM.records(extra).get("expect_fail"):
            continue          # a refusal row (zfnn18 breaks the rule by design)
        nif = 0
        while _num(d, "k_interface%d" % (nif + 1), 0) > 0:
            nif += 1
        if nif == 0:
            continue
        bx, lmax = _num(d, "amr_bx", 16), _num(d, "amr_max_level", 2)
        if bx % 2 ** (nif + lmax) != 0:
            bad.append((arm, bx, nif, lmax))
    assert not bad, bad


ZONE_DS2 = ("i_imp_det_sum=2 is a single-zone mode: the zones of a zoned "
            "deck carry different x extents")


def test_the_imex_core_is_admitted_on_a_zoned_forest(tmp_path):
    """The zoned-forest block no longer refuses i_dycore=1: the solver's
    refusal is gone, and a zoned IMEX forest that keeps the tree-line rule
    draws no zone refusal in validate_deck."""
    text = open(src_tree.path("check_inputs.f", B.SRC),
                encoding="utf-8", errors="replace").read()
    assert "'explicit core only (i_dycore=0);'" not in text
    for lie in (0, 1):
        deck = tmp_path / ("z%d.inp" % lie)
        deck.write_text(_deck(64, 128, 8, 8, 0, [64])
                        + "i_imp_lie %d\n" % lie)
        fail, _warn = vd.validate(str(deck))
        assert not [f for f in fail if "zoned deck" in f
                    or "zoned forest" in f], fail


def test_the_ordered_block_fold_stays_single_zone(tmp_path):
    """i_imp_det_sum=2 stays refused on a zoned forest (the single-zone rule
    of the base, read before the forest's resolution of 2 to 1)."""
    text = open(src_tree.path("check_inputs.f", B.SRC),
                encoding="utf-8", errors="replace").read()
    assert "'ERROR: i_imp_det_sum=2 is a single-zone '," in text
    deck = tmp_path / "ds2.inp"
    deck.write_text(_deck(64, 128, 8, 8, 0, [64]) + "i_imp_det_sum 2\n")
    fail, _warn = vd.validate(str(deck))
    assert [f for f in fail if ZONE_DS2 in f], fail
