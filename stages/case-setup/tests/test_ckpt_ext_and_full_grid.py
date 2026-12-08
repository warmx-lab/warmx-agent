"""Two solver refusals the schema layer mirrors: the checkpoint extension
grammar (issue #215) and the full-grid Cartesian class (issue #218).

Expectation column = measured solver behaviour (check_inputs.f):

  * nt_scale is refused outside {1, 100, 1000, 1000000}. The dump extension is
    built from it through a select case with no default arm, so only those four
    values produce a name the restart reader can rebuild (a plain 6-digit field,
    or a 5-digit field plus a c/k/m suffix letter). Any other value leaves the
    suffix byte blank and the trimmed bare 5-digit name is unaddressable by
    nt_restart -- such a run could never be restarted, which is why this is a
    refusal and not an advisory. The two remaining nt_scale hazards (the i6.6
    overflow past step 999999, and the off-multiple dump-cadence collision at
    nt_scale > 1) are solver WARNINGS and are deliberately NOT encoded as
    schema refusals; they live in the parameter's prose.
  * i_full=1 is supported on both grid classes since issue #219
    (restore_hydrostat_r0 and bak_balance_resid cover the metrics0/rhs0 flux
    path over the k_bal_top band; the issue #218 refusal of the i_grid=1
    pairing is lifted).  The remaining refusals: i_amr=1 with i_full=1 (the
    forest mirrors rhs1/rhs3 only -- schema-mirrored as a cross-field rule)
    and i_full=1 on a zoned deck (keys on the k_interface ARRAY, which the
    cross-field DSL cannot test -- enforced at solver deck check and
    hand-mirrored by validate_deck.check_full_grid_zoned).
"""
import re

import pytest

import schema_io
import src_tree
import validate_deck as vd

SUPPORTED_NT_SCALE = [1, 100, 1000, 1000000]


def _writer_grammar_values():
    """The nt_scale values the checkpoint extension grammar actually
    supports: 1 (the i6.6 arm) plus the select-case arms that assign a
    suffix letter.  The grammar is ckpt_ext in fileop_subs.f -- the ONE
    copy in the tree, shared by the writer, the restart reader and every
    offline tool (issue #287) -- and it is read live here so schema drift
    against the writer FAILS instead of passing against a test-local
    literal."""
    src = open(src_tree.path("fileop_subs.f")).read()
    i = src.find("subroutine ckpt_ext")
    assert i >= 0, "fileop_subs.f lost the ckpt_ext extension grammar"
    body = src[i:]
    m = re.search(r"if\( *iscale *\.eq\. *1 *\)", body)
    assert m, "ckpt_ext lost its scale==1 i6.6 arm"
    cases = re.findall(r"case\( *(\d+) *\)", body)
    assert cases, "ckpt_ext lost its magnitude select case"
    return sorted({1} | {int(c) for c in cases})


def _validate(tmp_path, text, name="t.inp"):
    deck = tmp_path / name
    deck.write_text(text)
    return vd.validate(str(deck))


def _record(name):
    return schema_io.get_parameters()[name]


# --------------------------------------------------------------------------
# issue #215 -- the checkpoint extension grammar
# --------------------------------------------------------------------------
def test_nt_scale_enum_is_the_writer_grammar():
    """The schema enum is exactly the writer's select-case arm set --
    read LIVE from ckpt_ext in fileop_subs.f, so a writer-grammar
    change that is not mirrored into the schema fails here."""
    assert _writer_grammar_values() == SUPPORTED_NT_SCALE
    assert _record("nt_scale")["value_checks"]["enum"] == SUPPORTED_NT_SCALE


@pytest.mark.parametrize("value", SUPPORTED_NT_SCALE)
def test_nt_scale_accepts_every_supported_value(tmp_path, value):
    fail, _warn = _validate(tmp_path, "nt_scale %d\n" % value)
    assert not [f for f in fail if "nt_scale" in f], (value, fail)


def test_nt_scale_rejects_an_unsupported_value(tmp_path):
    """nt_scale=2 writes a bare 5-digit name no deck can address."""
    fail, _warn = _validate(tmp_path, "nt_scale 2\n")
    hits = [f for f in fail if "nt_scale" in f]
    assert len(hits) == 1, fail
    for token in ("nt_scale=2", "1, 100, 1000, 1000000"):
        assert token in hits[0], (token, hits[0])


def test_nt_scale_prose_states_the_extension_grammar():
    """The refusal message is a bare value check, so the reason -- the dump
    extension grammar and the restart addressing it permits -- has to be
    carried by the parameter's own constraint/prose surface."""
    rec = _record("nt_scale")
    text = (" ".join(rec.get("constraints", [])) + " " + rec.get("notes", "")).lower()
    for token in ("extension", "6-digit", "5-digit", "c/k/m", "nt_restart",
                  "restarted", "issue #215"):
        assert token in text, token
    assert "no physics effect" not in text   # the retired, and false, claim


def test_nt_scale_advisory_classes_are_not_encoded_as_refusals(tmp_path):
    """The i6.6 overflow and the off-multiple cadence collision are solver
    warnings: a deck that trips either must still validate on that account."""
    over = "nt_scale 1\nnt_restart 999000\nn_steps 5000\n"
    fail, _warn = _validate(tmp_path, over, "overflow.inp")
    assert not [f for f in fail if "nt_scale" in f], fail

    collide = "nt_scale 1000\nn_skip_v 750\n"
    fail, _warn = _validate(tmp_path, collide, "collide.inp")
    assert not [f for f in fail if "nt_scale" in f], fail


# --------------------------------------------------------------------------
# issues #218/#219 -- the full-grid classes
# --------------------------------------------------------------------------
def test_full_grid_on_cartesian_validates_clean(tmp_path):
    """The issue #218 refusal is lifted at issue #219: the class now
    carries both the restore operator and the balance diagnostic."""
    fail, _warn = _validate(tmp_path, "i_full 1\ni_grid 1\n", "cart.inp")
    assert not [f for f in fail if "i_full" in f], fail


def test_full_grid_on_terrain_validates_clean(tmp_path):
    fail, _warn = _validate(tmp_path, "i_full 1\ni_grid 2\n", "terr.inp")
    assert not [f for f in fail if "i_full" in f], fail


def test_full_grid_under_amr_is_refused(tmp_path):
    fail, _warn = _validate(tmp_path, "i_amr 1\ni_full 1\n", "amr.inp")
    hits = [f for f in fail if "i_full=1" in f]
    assert len(hits) == 1, fail
    for token in ("rhs1/rhs3", "issue #219"):
        assert token in hits[0], (token, hits[0])


def test_no_bare_i_full_cross_rule_remains():
    """No cross-field rule keys on i_full == 1 alone; the one
    cross-field rule that constrains i_full is the AMR envelope (the zoned
    refusal keys on the k_interface array -- hand-mirrored, tested below)."""
    rows = [r for r in schema_io.load_schema()["cross_field_constraints"]
            if r.get("when") == "i_full == 1"]
    assert rows == [], rows
    amr = [r for r in schema_io.load_schema()["cross_field_constraints"]
           if r.get("when") == "i_amr == 1" and r.get("assert") == "i_full == 0"]
    assert len(amr) == 1, amr


def test_full_grid_on_a_zoned_deck_is_refused(tmp_path):
    """The hand-coded validate_deck mirror of the solver's zoned full-grid
    refusal (issues #219/#226): the cross-field DSL cannot key on the
    k_interface array, so the rule lives beside the other zoned hand
    mirrors.  The cited reason was rewritten at issue #226, when the rhs3
    interface ghost fill landed and the halo gap stopped being what
    blocks this class -- the mirror must not claim otherwise."""
    fail, _warn = _validate(tmp_path, "i_full 1\ni_grid 2\nk_interface1 40\n",
                            "zoned.inp")
    hits = [f for f in fail if "i_full=1 on a zoned deck" in f]
    assert len(hits) == 1, fail
    assert "issues #219/#226" in hits[0], hits[0]
    assert "lateral metric divergence" in hits[0], hits[0]
    assert "plain z halo" not in hits[0], hits[0]


def test_full_grid_unzoned_draws_no_zoned_refusal(tmp_path):
    fail, _warn = _validate(tmp_path, "i_full 1\ni_grid 2\n", "unz.inp")
    assert not [f for f in fail if "zoned deck" in f], fail
