"""The patch-size rule of the patch forest (issue #469): 2**amr_max_level
must DIVIDE amr_bx and amr_bz.

A level-l patch spans amr_bx/2**l base cells in x and amr_bz/2**l in z, and
its origin is a multiple of that span, so every level up to amr_max_level
holds whole base cells exactly when 2**amr_max_level divides both block sizes
(amr_bz = 0 meaning amr_bx).  The readers that map a leaf's cells onto base
cells by 2**l blocks -- the composite writers, the patch-slab bridge and the
tau_open gather, whose located stop stays as the in-code invariant -- assume
it.  A bound 2**amr_max_level <= amr_bx would admit amr_bx 10 at level 2 and
amr_bx 12 at level 3.

  * the solver's rule, parsed from check_inputs.f, is the divisibility
    test on both sizes;
  * validate_deck refuses the sizes 2**amr_max_level does not divide and
    admits the ones it does, amr_bz 0 resolving to amr_bx;
  * every RUN row of the AMR battery and every committed-vehicle row of the
    verify battery whose effective deck arms the forest satisfies the rule.
"""
import os
import re
import sys

import pytest

import build_schema as B
import src_tree
import validate_deck as vd

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
EXAMPLES = os.path.join(SKILL, "examples")
BAT = os.path.join(SKILL, "stages", "validate", "amr_battery")
VMAN = os.path.join(SKILL, "stages", "validate", "verify_battery",
                    "verify.tsv")
if BAT not in sys.path:
    sys.path.insert(0, BAT)

import manifest_reader as DM                 # noqa: E402  (path set above)

MSG = "2**amr_max_level must divide amr_bx and amr_bz"


def _hits(tmp_path, text, name="a.inp"):
    deck = tmp_path / name
    deck.write_text(text)
    fail, _warn = vd.validate(str(deck))
    return [f for f in fail if MSG in f]


def _deck(nx, nz, bx, bz, lmax):
    return ("i_amr 1\nNx %d\nNz %d\namr_bx %d\namr_bz %d\n"
            "amr_max_level %d\n" % (nx, nz, bx, bz, lmax))


def test_the_solver_rule_is_divisibility():
    """check_inputs.f's i_amr block tests mod(size, 2**amr_max_level) on both
    effective sizes and prints the restated message."""
    text = open(src_tree.path("check_inputs.f", B.SRC),
                encoding="utf-8", errors="replace").read()
    assert "mod(amr_bx,2**amr_max_level) .ne. 0" in text
    assert "mod(ibz_amr,2**amr_max_level) .ne. 0" in text
    assert "2**amr_max_level must divide amr_bx " in text
    assert not re.search(r"2\*\*amr_max_level \.gt\. amr_bx", text)


@pytest.mark.parametrize("nx,nz,bx,bz,lmax", [
    (160, 160, 10, 0, 2),     # amr_bx 10 at level 2: 2.5 base cells
    (96, 96, 12, 0, 3),       # amr_bx 12 at level 3: 1.5 base cells
    (32, 264, 16, 12, 3),     # amr_bz 12 at level 3
    (40, 272, 10, 16, 2),     # the issue's IonoForest posture
])
def test_a_size_the_level_does_not_divide_is_refused(tmp_path, nx, nz, bx,
                                                     bz, lmax):
    assert _hits(tmp_path, _deck(nx, nz, bx, bz, lmax)), (bx, bz, lmax)


@pytest.mark.parametrize("nx,nz,bx,bz,lmax", [
    (32, 272, 16, 16, 2),     # the shipped forests
    (48, 48, 12, 0, 2),       # 12 at level 2: 3 base cells
    (32, 64, 16, 0, 2),       # amr_bz 0 is amr_bx
    (32, 272, 16, 16, 3),     # 16 at level 3: 2 base cells
    (40, 272, 8, 16, 2),      # the control of the issue's posture
    (32, 272, 16, 136, 0),    # level 0: every size
])
def test_a_size_the_level_divides_is_admitted(tmp_path, nx, nz, bx, bz,
                                              lmax):
    assert not _hits(tmp_path, _deck(nx, nz, bx, bz, lmax)), (bx, bz, lmax)


def _sizes(d):
    def num(key, dflt):
        try:
            return int(float(d.get(key, dflt)))
        except ValueError:
            return dflt
    bx = num("amr_bx", 16)
    bz = num("amr_bz", 0) or bx
    return num("i_amr", 0), bx, bz, num("amr_max_level", 2)


def _ok(bx, bz, lmax):
    return bx % 2 ** lmax == 0 and bz % 2 ** lmax == 0


def test_every_amr_battery_row_satisfies_the_rule():
    decks, bad, n = {}, [], 0
    for arm, veh, extra in DM.run_rows(os.path.join(BAT, "battery.tsv")):
        if veh not in decks:
            decks[veh] = DM.read_deck(os.path.join(EXAMPLES, veh,
                                                    "warmx.inp"))
        iamr, bx, bz, lmax = _sizes(DM.effective(decks[veh], extra))
        if iamr != 1:
            continue
        n += 1
        if not _ok(bx, bz, lmax):
            bad.append((arm, bx, bz, lmax))
    assert n > 100, n
    assert not bad, bad


def test_every_committed_verify_row_satisfies_the_rule():
    bad, n = [], 0
    for line in open(VMAN):
        if line.startswith("#") or not line.strip():
            continue
        c = line.rstrip("\n").split("\t")
        if len(c) < 8 or c[0] == "row" or not c[1].startswith("ex:"):
            continue
        d = DM.read_deck(os.path.join(EXAMPLES, c[1][3:], "warmx.inp"))
        toks = c[6].split() if c[6].strip() not in ("", "-") else []
        for k, v in zip(toks[0::2], toks[1::2]):
            d[k.lower()] = v
        iamr, bx, bz, lmax = _sizes(d)
        if iamr != 1:
            continue
        n += 1
        if not _ok(bx, bz, lmax):
            bad.append((c[0], bx, bz, lmax))
    assert n > 20, n
    assert not bad, bad
