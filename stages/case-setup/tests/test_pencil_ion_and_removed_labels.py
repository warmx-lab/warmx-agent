"""The exact ion-band partition's intent key, and the labels the solver input
table no longer carries.

Expectation column = the CURRENT solver (set_labels.f, check_inputs.f,
set_pencil_dims.f):

  * ``i_pencil_ion`` (default 0) is the intent key of the exact two-block
    ion-band z-pencil partition.  1 requires ``i_ionosphere >= 1``; under
    ``i_amr >= 1`` it cuts the base slab of the patch forest, the host of
    the ion module, with a root NOTE that the weight is the stated one or
    the fallback there (the layout meter is disarmed under ``i_amr``; issue
    #347 lifted the earlier refusal); the three controls ``w_pencil_ion`` (10.0),
    ``f_pencil_ncap`` (2.5) and ``n_pencil_zmin`` (2) are consulted only at 1,
    so an armed deck carries the intent key alone.  The last two default to
    the certified posture; ``w_pencil_ion`` 10.0 is the FALLBACK of the
    run-time resolution added by issue #332 -- absence is the request to
    resolve the weight (from the calibration record of the restart header,
    else the fallback), and a stated value pins it.  The deck contract is
    unchanged by that: absence stays legal and armed, a stated weight is
    still range-checked and still refused at ``i_pencil_ion 0``, and the
    calibration itself rides DYNAMIC labels, which are outside the schema,
    the catalogs and ``_enrichment.json`` altogether (pinned below).
    Setting a POSITIVE weight while the intent key is 0 is refused:
    the weight is an override, never the switch, and a deck carrying it alone
    would run the historical layout while reading as if the partition were
    selected; an explicit 0.0 states the inert posture and stays legal.  At
    ``i_pencil_ion 1`` the weight must be at least 0.001 -- the objective
    carries it in units of 1/1000 -- so all four cells of that pairing are
    pinned here.
  * ``yL2``, ``res_max`` and ``i_stretch_z_bak`` are no longer
    labels: each had no consumer, or only its default was legal.  ``i_body_beg``
    and ``i_body_end`` joined them with the C-mesh branch-cut boundary class
    they addressed (issue #303): a body-in-domain construct with no role in a
    regional whole-atmosphere model, carried by no deck, refused by the region
    streams, and overwritten by input processing on every deck that did not
    select it -- so the velocity code ``15`` leaves the accepted sets of
    ``iubc_z1`` and ``iubc_z2`` with them.  A deck that states one
    is refused by a stepping program as a key that names no parameter, which
    the validator reports as the generic unknown-keyword violation, with no
    per-keyword special case.  ``c_smag`` was removed with them and is
    REINSTATED by issue #380: it is the Smagorinsky constant of the
    Smagorinsky-Lilly closure (``n_les=1``, ``smagorinsky_model.f``), so it
    is a live label again with a consumer, and it is deliberately absent from
    the list below.  Removing ``yL2`` moved the /static/ real
    common's address anchor onto ``z0``, so the first label of each section is
    pinned too.
"""
import json
import os
import re

import pytest

import build_schema as B
import schema_io
import src_tree
import validate_deck as vd

from conftest import example_decks


REMOVED_KEYS = ("yL2", "res_max", "i_stretch_z_bak",
                "i_body_beg", "i_body_end", "i_filt_pt_sync",
                "amr_ion_stat", "z_amr_erow")


def _P():
    return schema_io.get_parameters()


def _defaults():
    return {r["name"]: r["default"] for r in B.parse_set_labels()}


# --------------------------------------------------------------------------
# the labels that are gone
# --------------------------------------------------------------------------
def test_removed_labels_are_absent_from_the_schema():
    P = _P()
    for k in REMOVED_KEYS:
        assert k not in P, k


def test_removed_labels_are_absent_from_the_enrichment():
    enrich = json.load(open(B.ENRICH))["enrichment"]
    for k in REMOVED_KEYS:
        assert k not in enrich, k


def test_removed_labels_are_not_labels():
    for k in REMOVED_KEYS:
        assert not schema_io.is_known_label(k), k


def test_removed_labels_draw_the_generic_unknown_keyword_violation(tmp_path):
    deck = tmp_path / "removed.inp"
    deck.write_text("".join("%s 0\n" % k for k in REMOVED_KEYS))
    fail, _warn = vd.validate(str(deck))
    for k in REMOVED_KEYS:
        assert ("unknown keyword '%s' (not a warmx.inp parameter)" % k) in fail, k


def test_no_schema_rule_still_names_a_removed_label():
    S = schema_io.load_schema()
    blob = json.dumps({k: v for k, v in S.items() if k != "parameters"})
    for k in REMOVED_KEYS:
        assert k not in blob, k


def test_the_branch_cut_code_left_the_z_face_accepted_sets():
    """Code 15 is no longer a boundary-condition value on any z face --
    velocity or temperature -- and no cross-field pairing rule names it.
    The temperature faces carry their own accepted set (the temperature
    column of the flag table, 0..9 plus the alias 23), so the value the
    deleted pairing rule used to refuse is refused on its own."""
    P = _P()
    assert 15 not in P["iubc_z1"]["value_checks"]["enum"]
    assert 15 not in P["iubc_z2"]["value_checks"]["enum"]
    for k in ("itbc_z1", "itbc_z2"):
        enum = P[k]["value_checks"]["enum"]
        assert 15 not in enum, k
        assert enum == [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 23], (k, enum)
    S = schema_io.load_schema()
    blob = json.dumps({k: v for k, v in S.items() if k != "parameters"})
    assert "branch-cut" not in blob


def test_the_branch_cut_deck_draws_only_the_unknown_keyword_violation(tmp_path):
    """A deck written for the retired class is refused on the value alone --
    no per-keyword retirement message, and the two body keys are unknown."""
    deck = tmp_path / "branch_cut.inp"
    deck.write_text("iubc_z1          15\n"
                    "itbc_z1          15\n"
                    "i_body_beg       2\n"
                    "i_body_end       65\n")
    fail, _warn = vd.validate(str(deck))
    assert [f for f in fail if "iubc_z1" in f and "15" in f], fail
    assert [f for f in fail if "itbc_z1" in f and "15" in f], fail
    for k in ("i_body_beg", "i_body_end"):
        assert ("unknown keyword '%s' (not a warmx.inp parameter)" % k) in fail
    assert not [f for f in fail if "branch" in f.lower()], fail


# --------------------------------------------------------------------------
# the intent key and its three controls
# --------------------------------------------------------------------------
def test_the_intent_key_exists_with_the_documented_defaults():
    d = _defaults()
    assert d["i_pencil_ion"] == "0"
    # 10.0 is the fallback of the issue #332 resolution, and is still the
    # value the label table declares -- the mirror pin in
    # skill/stages/grid/tests/test_pencil_partition.py reads the same row.
    assert float(d["w_pencil_ion"]) == 10.0
    assert float(d["f_pencil_ncap"]) == 2.5
    assert d["n_pencil_zmin"] == "2"


def test_an_absent_weight_is_legal_and_armed():
    # Absence is the resolution request (issue #332), so an armed deck that
    # states no weight must pass with no violation and no warning naming the
    # key -- the shipped coupled decks are exactly that shape.
    deck = ["i_ionosphere 1", "i_pencil_ion 1", "Nx 32", "Ny 24",
            "Nz 272", ""]
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".inp",
                                     delete=False) as fh:
        fh.write("\n".join(deck))
        path = fh.name
    try:
        fail, warn = vd.validate(path)
    finally:
        os.unlink(path)
    assert not [f for f in fail if "w_pencil_ion" in f], fail
    assert not [w for w in warn if "w_pencil_ion" in w], warn


def test_an_absent_weight_draws_the_resolution_note():
    # ... and the offline instruments must SAY that what they predict is the
    # fallback layout: the calibration record lives in a checkpoint header,
    # a run artifact the validator never reads (issue #332).
    deck = ["i_ionosphere 1", "i_pencil_ion 1", "Nx 32", "Ny 24",
            "Nz 272", ""]
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".inp",
                                     delete=False) as fh:
        fh.write("\n".join(deck))
        path = fh.name
    try:
        notes = vd.notes_for(vd.parse_deck(path)["present"])
    finally:
        os.unlink(path)
    hit = [n for n in notes if "w_pencil_ion absent" in n]
    assert len(hit) == 1, notes
    assert "FALLBACK" in hit[0]
    # a stated weight pins it, so the note is silent
    deck2 = ["i_ionosphere 1", "i_pencil_ion 1", "w_pencil_ion 4.0",
             "Nx 32", "Ny 24", "Nz 272", ""]
    with tempfile.NamedTemporaryFile("w", suffix=".inp",
                                     delete=False) as fh:
        fh.write("\n".join(deck2))
        path2 = fh.name
    try:
        notes2 = vd.notes_for(vd.parse_deck(path2)["present"])
    finally:
        os.unlink(path2)
    assert not [n for n in notes2 if "w_pencil_ion absent" in n], notes2


def test_dynamic_labels_stay_outside_the_deck_contract():
    # The restart-header (dynamic) labels are run state, not deck keys:
    # build_schema.parse_set_labels stops at the static/dynamic boundary, so
    # a dynamic label has no schema row, no catalog row, no annotated-template
    # record and no _enrichment.json entry -- and MUST NOT acquire one, or an
    # author following the add-a-parameter sequence literally would fail far
    # from the cause.  The pin names the issue #332 calibration family beside
    # the older dynamic instances and the filter-form row of issue #903.
    dynamic = ("pcal_rate_c", "pcal_rate_b", "pcal_nsamp", "pcal_wmil",
               "pcal_np", "i_kry_lie", "i_kry_need", "i_kry_ret",
               "filt_form")
    static = set(_defaults())
    params = _P()
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "scripts", "_enrichment.json")) as fh:
        enr = json.load(fh)["enrichment"]
    for name in dynamic:
        assert name not in static, name
        assert name not in params, name
        assert name not in enr, name
    # and the parse really is the static block alone: every enrichment entry
    # names a static label, so the two sets cannot drift apart silently
    assert set(enr) <= static


def _dynamic_labels():
    """The dynamic (restart-header) label list, in table order.

    ``build_schema.parse_set_labels`` stops at the ``n_inputs = i-1``
    terminator, because everything past it is run state rather than a deck
    key.  This reads the same file with the same entry parse and keeps only
    what lies BEYOND that terminator, which is the half the calibration
    record rides.  Returns [(name, 'real'|'integer'), ...].
    """
    out = []
    block = None
    seen_static_end = False
    for _idx, ln in B._join_entries(open(B.SET_LABELS).read().splitlines()):
        if 'n_inputs = i-1' in ln:
            seen_static_end = True
            block = None
            continue
        if not seen_static_end:
            continue
        if 'List reals first' in ln and block is None:
            block = 'real'
            continue
        if 'Integers below this line' in ln and block == 'real':
            block = 'integer'
            continue
        m = re.search(r"lab\(i\)\s*=\s*'([^']+)'", ln)
        if not m or block is None:
            continue
        out.append((re.sub(r'\(\d+\)', '', m.group(1)), block))
    return out


def test_the_calibration_record_is_six_dynamic_rows_in_order():
    # The issue #332 layout-calibration record is a fixed SIX-row family in
    # the dynamic block, and its order is the documented one: the two
    # wall-clock rates in the real list, then the sampled-step count, the
    # weight the writing leg's layout used, that leg's rank count and the
    # configuration digest in the integer list.  Every surface that
    # describes the header wire format (doc/source/user/input.rst,
    # skill/warmx/reference/file-flow-and-invariants.md,
    # doc/source/user/zones.rst) states the family this way, and
    # run_header_io.f's tolerance arm keys on the shared 'pcal_' prefix, so
    # a row added, dropped or moved between the two lists without those
    # surfaces moving with it is caught here rather than in a restart.
    dyn = _dynamic_labels()
    pcal = [(n, k) for n, k in dyn if n.startswith('pcal_')]
    assert pcal == [('pcal_rate_c', 'real'),
                    ('pcal_rate_b', 'real'),
                    ('pcal_nsamp', 'integer'),
                    ('pcal_wmil', 'integer'),
                    ('pcal_np', 'integer'),
                    ('pcal_cfg', 'integer')], pcal


def test_the_intent_key_is_a_user_key_and_the_controls_are_internal():
    P = _P()
    assert P["i_pencil_ion"]["audience"] == "user"
    for n in ("w_pencil_ion", "f_pencil_ncap", "n_pencil_zmin"):
        assert P[n]["audience"] == "internal", n


def test_the_intent_key_is_a_binary_enum():
    assert _P()["i_pencil_ion"]["value_checks"] == {"enum": [0, 1]}


def _messages(tmp_path, name, body):
    deck = tmp_path / name
    deck.write_text(body)
    fail, warn = vd.validate(str(deck))
    return fail, warn


def test_armed_partition_on_a_neutral_deck_is_refused(tmp_path):
    fail, _warn = _messages(tmp_path, "neutral.inp",
                            "i_pencil_ion     1\n"
                            "i_ionosphere     0\n")
    hit = [f for f in fail if "requires an ionosphere deck" in f]
    assert len(hit) == 1, fail


def test_armed_partition_under_patch_amr_is_admitted_with_a_note(tmp_path):
    """Issue #347 lifted the refusal: under i_amr >= 1 the partition cuts
    the forest's base slab, the host of the ion module.  No violation names
    the pairing; the offline twin of the solver's forest NOTE replaces the
    calibration note, since the layout meter is disarmed under i_amr."""
    deck = tmp_path / "amr.inp"
    deck.write_text("i_pencil_ion     1\n"
                    "i_ionosphere     1\n"
                    "i_amr            1\n")
    fail, _warn = vd.validate(str(deck))
    assert not [f for f in fail if "i_amr" in f and "pencil" in f], fail
    notes = vd.notes_for(vd.parse_deck(str(deck))["present"])
    hit = [n for n in notes if "under i_amr >= 1" in n]
    assert len(hit) == 1, notes
    assert "compiled default 10.0" in hit[0] and "base slab" in hit[0], hit
    assert not [n for n in notes if "calibration record" in n], notes


def test_the_unzoned_2d_class_draws_an_informational_note(tmp_path):
    """The offline twin of the solver's own NOTE (issue #305). On the one class
    where the exact partition measured NEUTRAL, a HAND-WRITTEN deck learns of it
    from the validator instead of at run time. Informational only: it is on the
    NOTES channel, changes no verdict, and states the measured numbers."""
    deck = tmp_path / "unzoned2d.inp"
    deck.write_text("i_pencil_ion     1\n"
                    "i_ionosphere     1\n"
                    "Ny               1\n")
    fail, warn = vd.validate(str(deck))
    notes = vd.notes_for(vd.parse_deck(str(deck))["present"])
    hit = [n for n in notes if "unzoned 2-D ionosphere deck" in n]
    assert len(hit) == 1, notes
    assert "+1.9%" in hit[0] and "one small one-way" in hit[0], hit
    assert "not measured at production size" in hit[0], hit
    # the note states the vehicle and recommends no layout (issue #887)
    assert "recommendation" not in hit[0], hit
    # the note is not a violation and not a warning
    assert not [f for f in fail if "unzoned 2-D" in f]
    assert not [w for w in warn if "unzoned 2-D" in w]


@pytest.mark.parametrize("body", [
    # zoned 2-D: a measured-gain class
    "i_pencil_ion     1\ni_ionosphere     1\nNy               1\n"
    "k_interface1     286\n",
    # 3-D: a measured-gain class
    "i_pencil_ion     1\ni_ionosphere     1\nNy               64\n",
    # the historical layout on the same 2-D class
    "i_pencil_ion     0\ni_ionosphere     1\nNy               1\n",
    # the patch forest: the slab's layout measurement does not apply
    "i_pencil_ion     1\ni_ionosphere     1\nNy               1\n"
    "i_amr            1\n",
])
def test_the_note_is_silent_off_the_neutral_class(tmp_path, body):
    deck = tmp_path / "other.inp"
    deck.write_text(body)
    notes = vd.notes_for(vd.parse_deck(str(deck))["present"])
    assert not [n for n in notes if "unzoned 2-D ionosphere deck" in n], notes


def test_effective_carries_a_present_array_element(tmp_path):
    """A rule naming an array ELEMENT must see the deck's own value. The record
    loop places base names only, so an unstated element used to bind to the
    unknown-name 0 of _eval_expr -- a silent wrong answer: `k_interface1 > 0`
    read FALSE on every zoned deck."""
    eff = vd.effective({"k_interface1": 286, "Ny": 1})
    assert eff.get("k_interface1") == 286
    assert vd._eval_expr("k_interface1 > 0", eff) == (True, True)
    # an element the deck does not state is not invented: presence is what the
    # array rules test, and the base record already carries the default
    assert "k_interface2" not in vd.effective({"k_interface1": 286})


def test_the_weight_without_the_intent_key_is_refused(tmp_path):
    """The silent-disarm guard: a deck written for the old arming semantics."""
    fail, _warn = _messages(tmp_path, "weight.inp",
                            "i_ionosphere     1\n"
                            "w_pencil_ion     10\n")
    hit = [f for f in fail if "w_pencil_ion" in f and "i_pencil_ion=1" in f]
    assert len(hit) == 1, fail


def test_the_weight_at_an_explicit_zero_intent_key_is_refused(tmp_path):
    fail, _warn = _messages(tmp_path, "weight0.inp",
                            "i_ionosphere     1\n"
                            "i_pencil_ion     0\n"
                            "w_pencil_ion     10\n")
    assert [f for f in fail if "w_pencil_ion" in f], fail


def test_the_weight_beside_the_armed_intent_key_is_accepted(tmp_path):
    fail, _warn = _messages(tmp_path, "armed.inp",
                            "i_ionosphere     1\n"
                            "i_pencil_ion     1\n"
                            "w_pencil_ion     10\n")
    assert not [f for f in fail if "w_pencil_ion" in f], fail


def test_the_memory_bound_and_thickness_floor_are_not_presence_gated(tmp_path):
    """Only the WEIGHT is refused at i_pencil_ion 0; the other two are inert
    (the solver prints a NOTE), so the validator must not refuse them."""
    fail, _warn = _messages(tmp_path, "inert.inp",
                            "i_pencil_ion     0\n"
                            "f_pencil_ncap    2.5\n"
                            "n_pencil_zmin    2\n")
    assert not [f for f in fail
                if "f_pencil_ncap" in f or "n_pencil_zmin" in f], fail


def test_no_rule_still_arms_the_partition_on_the_weight():
    """The weight is not the switch anywhere in the schema."""
    S = schema_io.load_schema()
    armed = [r for r in S["cross_field_constraints"]
             if "w_pencil_ion" in r.get("when", "")]
    assert not armed, armed


def test_the_partition_cross_rules_key_on_the_intent_key():
    S = schema_io.load_schema()
    rows = [r for r in S["cross_field_constraints"]
            if r.get("when") == "i_pencil_ion == 1"]
    asserts = {r["assert"] for r in rows}
    assert "i_ionosphere >= 1" in asserts
    # the refusal under i_amr >= 1 is lifted (issue #347)
    assert "i_amr == 0" not in asserts


def test_the_weight_presence_rule_is_a_forbidden_when_row():
    S = schema_io.load_schema()
    rows = [r for r in S["forbidden_when"]
            if r.get("when") == "i_pencil_ion == 0"]
    assert len(rows) == 1
    assert rows[0]["forbid"] == ["w_pencil_ion"]


# --------------------------------------------------------------------------
# the shipped decks that carry the intent key
# --------------------------------------------------------------------------
# The two coupled decks of the NZ2D W3 window (one-way and two-way), both on
# the NZ2D mesh.
_W3 = [(n, d, m) for n, d, m in example_decks()
       if n.startswith("NZ2D/W3_20250625/")]
_W3_NAMES = ["NZ2D/W3_20250625/%s" % c for c in ("OneWay", "TwoWay")]


def test_the_w3_window_decks_are_collected():
    """A missing maintained deck fails here instead of emptying the two
    tests below."""
    assert sorted(n for n, _d, _m in _W3) == _W3_NAMES, [n for n, _d, _m in _W3]


@pytest.mark.parametrize("name,deck,mesh", _W3, ids=[d[0] for d in _W3])
def test_shipped_w3_decks_validate_quietly(name, deck, mesh):
    fail, warn = vd.validate(deck, mesh)
    assert not fail, "%s: %s" % (name, fail)
    # The one warning the library ships on purpose: a two-way branch deck
    # authored before its trunk's first 2-h frame index is known carries
    # i_restart 1 with the placeholder nt_restart 0 (test_examples_valid.py
    # pins that warning to exactly those decks; the launch gate refuses it).
    warn = [w for w in warn if "the restart step is a PLACEHOLDER" not in w]
    assert not warn, "%s: %s" % (name, warn)


def test_the_coupled_w3_decks_carry_the_intent_key_and_not_the_weight():
    for name, deck, _mesh in _W3:
        text = open(deck).read()
        assert "i_pencil_ion" in text, name
        assert "w_pencil_ion" not in text, name


# --------------------------------------------------------------------------
# the /static/ common-block address anchors
# --------------------------------------------------------------------------
def test_the_common_block_anchors_are_the_first_labels_of_each_section():
    """``yL2`` is gone, so the base address of the static REAL common is now
    the live parameter ``z0``.

    Six solver routines derive that base from ``loc(z0)`` and index ``rdat(i)``
    by the set_labels position (the integer section is anchored the same way at
    ``loc(Nx)``), so a real inserted ABOVE z0 -- the natural placement for a new
    geometry key, and one the documented procedure permits -- would shift every
    static real by one slot and write past the end of the section.  Nothing in
    the build, syncHeader or the citation gate observes that, because Cray
    pointers are unchecked; this arm does, at the one place the ordering is
    declared.
    """
    rows = B.parse_set_labels()
    reals = [r for r in rows if r["kind"] == "real"]
    ints = [r for r in rows if r["kind"] == "integer"]
    assert rows[0]["name"] == "z0", (
        "z0 must remain the FIRST static real: it is the loc(z0) base of the "
        "static real common (check_grid.f, input_p.f, input_processing.f, "
        "iono_verify.f, run_header_io.f, write_header.f); got %r"
        % rows[0]["name"])
    assert reals[0]["name"] == "z0"
    assert ints[0]["name"] == "Nx", (
        "Nx must remain the FIRST static integer: it is the loc(Nx) base of "
        "the static integer common; got %r" % ints[0]["name"])


# --------------------------------------------------------------------------
# the armed weight floor and the value-aware presence rule -- all four cells
# --------------------------------------------------------------------------
def test_a_positive_weight_at_the_disarmed_intent_key_is_refused(tmp_path):
    fail, _warn = _messages(tmp_path, "w_pos_off.inp",
                            "i_ionosphere     1\n"
                            "i_pencil_ion     0\n"
                            "w_pencil_ion     10.0\n")
    hit = [f for f in fail if f.startswith("forbidden:") and "w_pencil_ion" in f]
    assert len(hit) == 1, fail


def test_an_explicit_zero_weight_at_the_disarmed_intent_key_is_accepted(tmp_path):
    """The solver refuses only a POSITIVE weight there; an explicit 0.0 states
    the inert posture and draws its inertness NOTE, so the validator must not
    refuse it (the internal-tier note is the whole report a deck gets)."""
    fail, _warn = _messages(tmp_path, "w_zero_off.inp",
                            "i_ionosphere     1\n"
                            "i_pencil_ion     0\n"
                            "w_pencil_ion     0.0\n")
    assert not [f for f in fail if "w_pencil_ion" in f], fail
    notes = vd.notes_for(vd.parse_deck(str(tmp_path / "w_zero_off.inp"))["present"])
    assert any("w_pencil_ion" in n for n in notes), notes


def test_the_certified_weight_at_the_armed_intent_key_is_accepted(tmp_path):
    fail, _warn = _messages(tmp_path, "w_on_ok.inp",
                            "i_ionosphere     1\n"
                            "i_pencil_ion     1\n"
                            "w_pencil_ion     0.001\n")
    assert not [f for f in fail if "w_pencil_ion" in f], fail


def test_a_sub_milli_weight_at_the_armed_intent_key_is_refused(tmp_path):
    """The gate arm the landing pre-registered: `i_pencil_ion 1` with the
    weight spelled 'off'.  The objective carries the weight in units of 1/1000,
    so the solver refuses anything below that resolution -- and the validator
    must refuse it too, or it green-lights a deck the run cannot start."""
    for spelling in ("0.0", "0.0005"):
        fail, _warn = _messages(tmp_path, "w_on_bad.inp",
                                "i_ionosphere     1\n"
                                "i_pencil_ion     1\n"
                                "w_pencil_ion     %s\n" % spelling)
        hit = [f for f in fail
               if f.startswith("cross-field:") and ">= 0.001" in f]
        assert len(hit) == 1, (spelling, fail)


def test_the_weight_floor_is_a_machine_rule_not_only_prose():
    S = schema_io.load_schema()
    rows = [r for r in S["cross_field_constraints"]
            if r.get("when") == "i_pencil_ion == 1"
            and r.get("assert") == "w_pencil_ion >= 0.001"]
    assert len(rows) == 1, rows


def test_the_presence_rule_is_value_aware():
    S = schema_io.load_schema()
    rows = [r for r in S["forbidden_when"]
            if r.get("when") == "i_pencil_ion == 0"]
    assert len(rows) == 1
    assert rows[0].get("unless_value") == "value <= 0.0", rows[0]
