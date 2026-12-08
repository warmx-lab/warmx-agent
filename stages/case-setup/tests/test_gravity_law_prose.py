"""The gravity law and the gas constants of a run are statements of its
background.neutral, and every generated surface must say so.

Measured solver behaviour (check_inputs.f R_grav block,
check_inputs.f zero_law block): the #gravity line of the file's
preamble states the law -- none the default GM/(R_grav+z)**2, which reads the
deck R_grav and is refused at R_grav <= 1e6 m; g0= and reff= a stated law,
which reads no deck key; g0=0 the zero law, under which the ionosphere is
refused.  The
gas constants R(z) and gamma(z) are the file's #composition table; the deck
R_gas is the closure constant of the derived reference density alone.

gen_deck.py writes `description` verbatim as each deck's inline comment, the
surface a user copies, so these arms pin the prose of the schema records and
of the generated catalog row, not just the constraint strings.
"""
import os

import pytest

import schema_io

P = schema_io.get_parameters()

def _texts(name):
    """description + notes + constraints of one parameter, lowercased."""
    rec = P[name]
    parts = [rec.get("description") or "", rec.get("notes") or ""]
    parts += list(rec.get("constraints") or [])
    return " || ".join(parts).lower()


def test_r_grav_is_the_radius_of_the_default_law_of_the_file():
    text = _texts("R_grav")
    assert "default gravity law" in text and "background.neutral" in text
    assert "#gravity" in text and "1e6" in text


def test_r_gas_is_the_closure_constant_of_the_derived_density():
    text = _texts("R_gas")
    assert "rho_o" in text and "closure" in text
    assert "#composition" in text
    assert not P["R_gas"]["required"]


def test_the_gravity_rules_read_the_file_law():
    """The rules keyed on the law read the file-derived field bg_law, never a
    deck key."""
    S = schema_io.load_schema()
    assert S["background_file"]["fields"]["bg_law"]["values"] == [
        "default", "stated", "zero"]
    whens = [r["when"] for r in S["cross_field_constraints"]]
    assert "bg_law == 'default'" in whens
    assert whens.count("bg_law == 'zero'") == 1


def test_catalog_row_is_self_consistent():
    cat = os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..", "..", "..", "warmx", "reference", "warmx-inp-parameters.md"))
    if not os.path.isfile(cat):
        pytest.skip("catalog not present")
    with open(cat) as f:
        rows = [ln for ln in f if ln.startswith("| `R_grav`")]
    assert len(rows) == 1, len(rows)
    low = rows[0].lower()
    assert "default gravity law" in low
