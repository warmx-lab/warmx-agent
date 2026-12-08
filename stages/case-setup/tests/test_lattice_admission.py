"""The offline mirror of the sheared lattice's admission in ``check_inputs.f``
(the lattice block of the ion plasma, issue #601), so an author learns
offline which tilted-field decks the deck check refuses.

Expectation column = measured solver behaviour, the lattice block of
``check_inputs.f`` (the tests of the lattice's one predicate, il_pred of module
ion_lattice, mirrored on the deck's computational field before the mesh
exists):

  * an open ion x (``i_iono_bc_x 1``) with ``b_unit_x /= 0`` is refused under
    the ionosphere: the open sheared face needs cut cells (issue #537);
  * the file-driven boundary data (``i_ipot_bc_file 1``, ``i_ipot_topbc``
    2/3, ``i_ipot_fac_file 1``), per-face Cartesian data, are refused on the
    lattice of either shear -- the x shear on a periodic ion x with
    ``b_unit_x*b_unit_z /= 0``, the y shear on a periodic ion y at Ny > 1 with
    ``b_unit_y*b_unit_z /= 0``;
  * an open ion y is not sheared (issue #537) and a deck at Ny = 1 has no y
    shear, so neither meets the y rule;
  * on the forest (``i_amr 1``) a horizontal field (``b_unit_z 0``) is refused
    where its field lines are rows the leaves have no pass along (issue #606):
    ``b_unit_x /= 0`` at every Ny and ``b_unit_y /= 0`` at Ny > 1, while a
    field with ``b_unit_y*b_unit_z /= 0`` is sheared in y as on the zone engine.

Every arm filters the validator's failure list by the rule's own words, so a
fragment deck's unrelated findings neither mask a refusal nor invent one.

The solver forms the class on the components of the one former
``input_processing.f b_field_comp()``; the field-former rung of
``iono_verify -or`` (the table of ``iono_or_family.f``) compares that
former with the rotation and normalization written out in the rung (no
snap) on every shipped ion deck's field keys, so a tracked ion deck whose
keys are not a row of that table is a failure here.
"""
import glob
import os
import re

import pytest

import build_schema as B
import src_tree
import validate_deck as vd


def _fails(tmp_path, text):
    deck = tmp_path / "lat.inp"
    deck.write_text(text)
    fail, _warn = vd.validate(str(deck))
    return fail


def _deck(bx, by, bz, ny, bcx=0, bcy=0, extra=""):
    return ("i_ionosphere 1\n"
            "Ny %d\n"
            "i_iono_bc_x %d\n"
            "i_iono_bc_y %d\n"
            "b_unit_x %s\n"
            "b_unit_y %s\n"
            "b_unit_z %s\n" % (ny, bcx, bcy, bx, by, bz) + extra)


Y_RULE = "by*bz /= 0 with a periodic ion y"
X_RULE = "bx*bz /= 0 with a periodic ion x"
TOP2 = "i_ipot_topbc 2\n"


def _has(fails, words):
    return [f for f in fails if words in f]


def test_the_file_driven_top_is_refused_on_the_y_shear(tmp_path):
    fails = _fails(tmp_path, _deck(0.0, 0.851, 0.525, 24, extra=TOP2))
    assert _has(fails, Y_RULE), fails
    assert not _has(fails, X_RULE), fails


def test_the_file_driven_top_is_refused_on_the_x_shear(tmp_path):
    fails = _fails(tmp_path, _deck(0.8192, 0.0, 0.5736, 1, extra=TOP2))
    assert _has(fails, X_RULE), fails
    assert not _has(fails, Y_RULE), fails


def test_an_open_ion_y_is_not_sheared(tmp_path):
    fails = _fails(tmp_path, _deck(0.0, 0.851, 0.525, 24, bcy=1,
                                   extra=TOP2))
    assert not _has(fails, Y_RULE), fails


def test_a_two_dimensional_deck_has_no_y_shear(tmp_path):
    fails = _fails(tmp_path, _deck(0.0, 0.851, 0.525, 1, extra=TOP2))
    assert not _has(fails, Y_RULE), fails


def test_the_y_shear_admits_the_cartesian_boundary_data(tmp_path):
    fails = _fails(tmp_path, _deck(0.0, 0.851, 0.525, 24))
    assert not _has(fails, Y_RULE), fails


def test_an_open_tilted_ion_x_is_refused(tmp_path):
    fails = _fails(tmp_path, _deck(0.8192, 0.0, 0.5736, 1, bcx=1))
    assert _has(fails, "needs cut cells"), fails


HFIELD = "refuses a horizontal field (b_unit_z = 0"


def _forest(bx, by, ny):
    return _deck(bx, by, 0.0, ny, extra="i_amr 1\n")


def test_the_solver_states_the_forest_horizontal_field_in_y():
    text = open(src_tree.path("check_inputs.f", B.SRC),
                encoding="utf-8", errors="replace").read()
    assert ("         if( bz_chk .eq. 0.0 .and. i_amr .eq. 1 .and.\n"
            "     &       ( bx_chk .ne. 0.0 .or.\n"
            "     &         ( Ny .gt. 1 .and. by_chk .ne. 0.0 ) ) ) then\n"
            ) in text
    assert "'with computational bx /= 0, or by /= 0 at '," in text


@pytest.mark.parametrize("bx,by,ny,want", [
    (0.9397, 0.3420, 1, True),     # bx /= 0: refused at every Ny
    (0.0, 1.0, 4, True),           # by /= 0 at Ny > 1: the y rows
    (0.0, 1.0, 1, False),          # Ny = 1: by lies out of the plane
    (0.0, 0.0, 4, False),          # no horizontal component
])
def test_a_horizontal_field_on_the_forest(tmp_path, bx, by, ny, want):
    fails = _fails(tmp_path, _forest(bx, by, ny))
    assert bool(_has(fails, HFIELD)) == want, fails


def test_a_y_tilted_field_with_bz_is_admitted_on_the_forest(tmp_path):
    fails = _fails(tmp_path, _deck(0.0, 0.8192, 0.5736, 4,
                                   extra="i_amr 1\n"))
    assert not _has(fails, HFIELD), fails


_FIELD_KEYS = ("b_unit_x", "b_unit_y", "b_unit_z", "b_dip", "b_decl",
               "rot_coords")


def _or_table(text):
    """The rows of the data statements of iono_or_family.f's table: each
    (bty, bp1, bp2, bp3, brt) as floats, the label and mask dropped."""
    rows = []
    for m in re.finditer(r"data \(bty\(ir\).*?\n(.*?)/\s*\n", text, re.S):
        body = re.sub(r"\n     &", " ", m.group(1))
        body = body[body.index("/") + 1:]
        toks = re.findall(r"'[^']*'|[-+0-9.eEdD]+", body)
        assert len(toks) % 7 == 0, toks
        for k in range(0, len(toks), 7):
            t = toks[k:k + 7]
            assert t[6].startswith("'"), t
            rows.append((int(t[0]),) + tuple(float(v) for v in t[1:5]))
    return rows


def _deck_field(path):
    """The field keys a deck states (the parser stops at a blank line)."""
    got = {}
    for line in open(path, encoding="utf-8", errors="replace"):
        if not line.strip():
            break
        w = line.split()
        if len(w) >= 2 and w[0] in _FIELD_KEYS + ("i_ionosphere",):
            got[w[0]] = float(w[1])
    return got


def _row_of(rows, f):
    rot = f.get("rot_coords", 0.0)
    if "b_dip" in f or "b_decl" in f:
        want = (2, f.get("b_dip", 0.0), f.get("b_decl", 0.0), 0.0, rot)
    else:
        want = (1, f["b_unit_x"], f["b_unit_y"], f["b_unit_z"], rot)
    return want in rows


def test_the_table_reader_reads_a_split_row():
    text = ("      data (bty(ir), bp1(ir), bp2(ir), bp3(ir), brt(ir), bmz(ir),\n"
            "     &         blab(ir), ir=1, 2)\n"
            "     &   / 2, -31.7, 5.0, 0.0, 5.0, 1, 'rot = decl',\n"
            "     &     1, 0.0, 0.8192, 0.5736, 0.0, 1,\n"
            "     &     'a b c' /\n")
    rows = _or_table(text)
    assert rows == [(2, -31.7, 5.0, 0.0, 5.0), (1, 0.0, 0.8192, 0.5736, 0.0)]
    assert _row_of(rows, {"b_dip": -31.7, "b_decl": 5.0, "rot_coords": 5.0})
    assert not _row_of(rows, {"b_dip": -31.7, "b_decl": 5.0})
    assert not _row_of(rows, {"b_unit_x": 0.0, "b_unit_y": 0.5736,
                              "b_unit_z": 0.8192})


def test_every_tracked_ion_deck_is_a_row_of_the_field_former_table():
    rows = _or_table(open(src_tree.path("iono_or_family.f", B.SRC),
                          encoding="utf-8", errors="replace").read())
    assert rows
    skill = os.path.normpath(os.path.join(B.SRC, "..", "skill"))
    decks = [p for p in glob.glob(os.path.join(skill, "**", "*.inp"),
                                  recursive=True)
             if "__pycache__" not in p]
    seen = 0
    for p in decks:
        f = _deck_field(p)
        if f.get("i_ionosphere", 0.0) < 1:
            continue
        seen += 1
        assert ("b_dip" in f or "b_decl" in f or
                all(k in f for k in _FIELD_KEYS[:3])), p
        assert _row_of(rows, f), (p, f)
    assert seen
