"""The schema's file-derived fields and the deck rules keyed on them.

The solver reads line 1 and the preamble of background.neutral before the deck
check (neutral_file.f nf_probe()), so its rules on the lattice class, on the
gravity law and on the records read the staged file, not a deck key.  The
schema states those rules over two file-derived fields (its background_file
section): bg_form (column or lattice) and bg_law (default, stated or zero).
validate_deck.background_fields() fills them from the background.neutral staged
beside the deck through the one Python reader
(skill/stages/assimilation/scripts/wind_file.py); where none is staged, a rule
whose verdict depends on them is a could-not-check note, never a verdict.

Every file here is planted through the one Python writer
(conftest.plant_neutral()): a column of each layout, a lattice, each gravity
law, and no file at all.
"""
import re

import pytest

import schema_io
import validate_deck as vd
from conftest import plant_neutral

S = schema_io.load_schema()
FIELDS = S["background_file"]["fields"]

R_GRAV = "the default gravity law of background.neutral"
ZERO_ION = "the ion seed divides by g"
FLUX = "i_backg_flux must be 1 (the background flux removed) on a lattice"


def _run(tmp_path, text, name="d", **plant):
    """(fail, notes, fields) of the deck `text` alone in its directory, with a
    background.neutral planted beside it from `plant` (none when empty)."""
    d = tmp_path / name
    d.mkdir()
    deck = d / "warmx.inp"
    deck.write_text(text)
    if plant:
        plant_neutral(str(d), **plant)
    staged = vd.staged_inputs(str(deck))
    notes = []
    fail, _warn = vd.validate(str(deck), notes=notes, staged=staged)
    return fail, notes, staged.get("fields")


def _has(lines, text):
    return [ln for ln in lines if text in ln]


# --------------------------------------------------------------------------
# the fields, read from each planted file
# --------------------------------------------------------------------------
def test_the_schema_declares_the_two_fields_and_their_values():
    assert set(FIELDS) == {"bg_form", "bg_law"}
    assert FIELDS["bg_form"]["values"] == ["column", "lattice"]
    assert FIELDS["bg_law"]["values"] == ["default", "stated", "zero"]
    assert vd.file_field_domains() == {k: v["values"] for k, v in FIELDS.items()}


@pytest.mark.parametrize("plant, want", [
    ({"form": "column"},
     {"bg_form": "column", "bg_law": "default"}),
    ({"form": "column", "records": "T"},
     {"bg_form": "column", "bg_law": "default"}),
    ({"form": "column", "records": "Tuv"},
     {"bg_form": "column", "bg_law": "default"}),
    ({"form": "column", "law": "stated"},
     {"bg_form": "column", "bg_law": "stated"}),
    ({"form": "column", "law": "zero"},
     {"bg_form": "column", "bg_law": "zero"}),
    ({"form": "lattice"},
     {"bg_form": "lattice", "bg_law": "default"}),
    ({"form": "lattice", "law": "zero", "nt": 3},
     {"bg_form": "lattice", "bg_law": "zero"}),
])
def test_the_fields_are_read_from_line_1_and_the_preamble(tmp_path, plant, want):
    _fail, _notes, fields = _run(tmp_path, "i_grid 1\n", **plant)
    assert fields == want


def test_no_staged_file_fills_no_field(tmp_path):
    _fail, _notes, fields = _run(tmp_path, "i_grid 1\n")
    assert fields is None


def test_a_file_the_reader_stops_on_is_a_load_refusal(tmp_path):
    d = tmp_path / "bad"
    d.mkdir()
    (d / "warmx.inp").write_text("i_grid 1\n")
    (d / "background.neutral").write_text("#neutral columns\n")
    fail, _w = vd.validate(str(d / "warmx.inp"))
    hit = [f for f in fail if f.startswith("load refusal (neutral_file.f nf_read())")]
    assert len(hit) == 1 and "rule line1" in hit[0], fail


# --------------------------------------------------------------------------
# the gravity law
# --------------------------------------------------------------------------
@pytest.mark.parametrize("law, refused", [("default", True), ("stated", False),
                                          ("zero", False)])
def test_r_grav_is_read_under_the_default_law_alone(tmp_path, law, refused):
    fail, _n, _f = _run(tmp_path, "R_grav 1000.0\n", form="column", law=law)
    assert bool(_has(fail, R_GRAV)) == refused, fail


@pytest.mark.parametrize("law", ["default", "stated", "zero"])
def test_a_physical_r_grav_is_accepted_under_every_law(tmp_path, law):
    fail, _n, _f = _run(tmp_path, "i_grid 1\n", form="column", law=law)
    assert not _has(fail, R_GRAV), fail


@pytest.mark.parametrize("law, refused", [("zero", True), ("stated", False)])
def test_the_ionosphere_is_refused_under_the_zero_law(tmp_path, law, refused):
    fail, _n, _f = _run(tmp_path, "i_ionosphere 1\n", form="column", law=law)
    assert bool(_has(fail, ZERO_ION)) == refused, fail


def test_the_law_rules_are_noted_without_a_staged_file(tmp_path):
    text = "R_grav 1000.0\ni_ionosphere 1\n"
    fail, notes, _f = _run(tmp_path, text)
    for msg in (R_GRAV, ZERO_ION):
        assert not _has(fail, msg), (msg, fail)
        hit = _has(notes, msg)
        assert len(hit) == 1 and hit[0].startswith("could not check the rule keyed "
                                                   "on background.neutral"), (msg, notes)


# --------------------------------------------------------------------------
# the form
# --------------------------------------------------------------------------
@pytest.mark.parametrize("form, refused", [("lattice", True), ("column", False)])
def test_the_fresh_lattice_rules_read_the_form(tmp_path, form, refused):
    fail, _n, _f = _run(tmp_path, "i_backg_flux 0\n", form=form)
    assert bool(_has(fail, FLUX)) == refused, fail


def test_a_restart_on_a_lattice_lifts_the_flux_rule(tmp_path):
    fail, _n, _f = _run(tmp_path, "i_backg_flux 0\ni_restart 1\nnt_restart 10\n",
                        form="lattice")
    assert not _has(fail, FLUX), fail


def test_a_rule_whose_verdict_the_deck_decides_alone_is_applied_without_a_file(tmp_path):
    """i_amr=1 on a zoned terrain deck requires a lattice: off the forest the
    rule holds whatever the form, so no note is stated for it."""
    _fail, notes, _f = _run(tmp_path, "i_grid 2\ni_amr 0\n")
    assert not _has(notes, "on a zoned terrain deck"), notes


# --------------------------------------------------------------------------
# the three-valued evaluation and the rule tables
# --------------------------------------------------------------------------
@pytest.mark.parametrize("expr, eff, want", [
    ("bg_form == 'lattice' and i_restart == 0", {"i_restart": 1}, (False, True)),
    ("bg_form == 'lattice' and i_restart == 0", {"i_restart": 0}, (None, True)),
    ("bg_form == 'lattice' or bg_form == 'column'", {}, (True, True)),
    ("bg_law == 'zero' and i_ionosphere >= 1", {"i_ionosphere": 0}, (False, True)),
    ("bg_form == 'column' and bg_law == 'stated'", {}, (None, True)),
    ("bg_form ==", {}, (False, False)),
])
def test_the_verdict_is_decided_only_where_every_file_value_agrees(expr, eff, want):
    assert vd._file_verdict(expr, eff, vd.file_field_domains()) == want


def test_every_field_a_rule_names_is_declared():
    """A rule may name a file-derived field only if the schema declares it,
    so the validator can enumerate its values; a misspelled field would bind
    to 0 and decide the rule silently."""
    exprs = []
    for row in S["cross_field_constraints"]:
        exprs += [row["when"], row["assert"]]
    for row in S["forbidden_when"]:
        exprs.append(row["when"])
    for row in S["required_logic"]["promote"]:
        exprs.append(row["when"])
    names = {n for e in exprs for n in re.findall(r"\bbg_\w+", e)}
    assert names, "no rule reads a file-derived field"
    assert names <= set(FIELDS), sorted(names - set(FIELDS))
    # and no promotion reads one: eval_when has no could-not-check channel
    assert not [r for r in S["required_logic"]["promote"] if "bg_" in r["when"]]


def test_no_deck_key_is_named_like_a_field():
    assert not [k for k in schema_io.get_parameters() if k in FIELDS]
