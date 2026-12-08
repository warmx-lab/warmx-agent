"""validate_deck's parse must agree with the solver's, class by class (issue #32).

The expectation column of every table below is the MEASURED behavior of
param_reader.f (read_params + split_line), taken from the issue #32
investigation: a stand-alone harness built from byte-copies of the production
parser sources was compiled with gfortran and driven with the deck classes
named here. Each test states what the solver does; the assertion is that the
validator reaches the same verdict, so a deck that aborts the run can never
pass validation (FALSE PASS) and a deck the solver accepts is never rejected
(FALSE FAIL).

No fixture data: every deck is written to pytest's tmp_path.
"""
import pytest

import validate_deck as vd


def parse(tmp_path, text, name="warmx.inp"):
    p = tmp_path / name
    p.write_text(text)
    return vd.parse_deck(str(p))


def _write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text)
    return p


def joined(msgs):
    return " | ".join(msgs)


# --------------------------------------------------------------------------
# the token grammar itself (the scalar and the plural path of
# param_reader.f read_params(): an unguarded list-directed internal read)
# --------------------------------------------------------------------------
ACCEPTED = [
    ("1.0d3", 1000.0), ("1.0D3", 1000.0), ("1.0q3", 1000.0), ("1.0Q3", 1000.0),
    ("1.0+3", 1000.0), ("1.0-3", 1e-3), ("+3", 3), ("1.", 1.0), (".5", 0.5),
    ("007", 7), ("2*7", 7), ("2*7.5", 7.5), ("1/2", 1), ("100k", 100000),
    ("3c", 300), ("4m", 4000000),
]

REJECTED = ["1_0", "12abc", "1e5x", "nan1", "3d", "1e", "1e+", "1.0e", "1-",
            "1.2.3", "24K", "100K", "z=44km"]


@pytest.mark.parametrize("tok,val", ACCEPTED)
def test_grammar_accepts(tok, val):
    st, got, _ = vd._solver_token(tok)
    assert st == "ok", "the solver's list read accepts %r" % tok
    assert got == val


@pytest.mark.parametrize("tok", REJECTED)
def test_grammar_rejects(tok):
    st, _, _ = vd._solver_token(tok)
    assert st == "abort", "the solver's list read aborts on %r" % tok


@pytest.mark.parametrize("tok", ["5*", "/9"])
def test_grammar_quirks_leave_the_default(tok):
    """r*<null> and a leading '/' set found() but leave the value untouched."""
    st, val, note = vd._solver_token(tok)
    assert st == "quirk" and val is None and note


def test_digit_guard_is_plural_only():
    """param_reader.f read_params() skips a digit-free token on a LIST line only; the
    scalar path hands every token straight to the list read."""
    assert vd._solver_token("comment")[0] == "skip"
    assert vd._solver_token("comment", digit_guard=False)[0] == "abort"


# --------------------------------------------------------------------------
# deck-level classes
# --------------------------------------------------------------------------
def test_plural_line_clean(tmp_path):
    r = parse(tmp_path, "k_interfaces 24 44\n")
    assert r["present"]["k_interface1"] == 24
    assert r["present"]["k_interface2"] == 44
    assert not r["fails"] and not r["warns"]


def test_plural_trailing_unparseable_token_fails(tmp_path):
    """'z=44km' loses its 'm' to the suffix strip, leaving 'z=44k' -> abort."""
    r = parse(tmp_path, "k_interfaces 24 44 z=44km\n")
    assert len(r["fails"]) == 1 and "z=44km" in joined(r["fails"])
    assert r["present"]["k_interface1"] == 24


def test_plural_midline_hash_is_not_a_comment(tmp_path):
    """'#' opens a comment only at byte 1 (param_reader.f split_line())."""
    r = parse(tmp_path, "k_interfaces 24 44 #44km\n")
    assert len(r["fails"]) == 1 and "#44km" in joined(r["fails"])


def test_plural_alphabetic_comment_is_skipped(tmp_path):
    r = parse(tmp_path, "k_interfaces 24 44 comment\n")
    assert not r["fails"] and not r["warns"]
    assert sorted(r["present"]) == ["k_interface1", "k_interface2"]


def test_plural_uppercase_suffix_fails(tmp_path):
    """The magnitude select case has lowercase arms only (param_reader.f read_params())."""
    r = parse(tmp_path, "k_interfaces 24K 44\n")
    assert len(r["fails"]) == 1 and "24K" in joined(r["fails"])


def test_plural_magnitude_suffixes(tmp_path):
    r = parse(tmp_path, "k_interfaces 1k 2 3c 4m\n")
    assert [r["present"]["k_interface%d" % n] for n in (1, 2, 3, 4)] == \
        [1000, 2, 300, 4000000]


def test_plural_surplus_values_warn_and_are_dropped(tmp_path):
    """param_reader.f read_params() prints an extraneous-value warning and CONTINUES;
    the validator must not invent out-of-range element names."""
    r = parse(tmp_path, "k_interfaces " + " ".join(str(n) for n in range(1, 13)) + "\n")
    assert not r["fails"]
    assert len(r["warns"]) == 3                      # array_size is 9
    assert "k_interface10" not in r["present"]
    assert r["present"]["k_interface9"] == 9


def test_commas_are_separators(tmp_path):
    r = parse(tmp_path, "k_interfaces 24,44\n")
    assert r["present"]["k_interface1"] == 24
    assert r["present"]["k_interface2"] == 44


def test_separator_only_line_terminates_the_scan(tmp_path):
    """split_line returns done when a line yields no token (param_reader.f split_line()),
    so a line holding only a comma hides the whole remainder of the deck."""
    r = parse(tmp_path, "Nx 100\n,\nNy 8\n")
    assert "Nx" in r["present"] and "Ny" not in r["present"]
    assert "IGNORED" in joined(r["warns"])


def test_indented_keyword_is_parsed(tmp_path):
    """Leading whitespace is only a separator: the solver DOES read the line."""
    r = parse(tmp_path, "   k_interfaces 24 44\n   Ny 8\n")
    assert r["present"]["k_interface1"] == 24
    assert r["present"]["Ny"] == 8
    assert not r["fails"]
    assert len(r["warns"]) == 2 and "indented" in joined(r["warns"])


def test_indented_hash_line_is_refused(tmp_path):
    """'#' opens a comment at byte 1 only: an indented '#' line is a record
    whose key '#' names no parameter, which a stepping program refuses
    (input_processing.f input())."""
    r = parse(tmp_path, "Nx 100\n  # note\n")
    assert len(r["fails"]) == 1
    assert "column 1" in joined(r["fails"])
    assert "names no parameter" in joined(r["fails"])


def test_valueless_keyword_fails(tmp_path):
    """A matched keyword with no value token: read_params refuses it; before
    that check the stale i_end(2) made 'ny' adopt the previous line's digits."""
    r = parse(tmp_path, "Nx 100k\nNy\n")
    assert len(r["fails"]) == 1 and "no value" in joined(r["fails"])
    assert "Ny" not in r["present"]


def test_valueless_unknown_token_is_refused(tmp_path):
    """An unmatched lone token names no parameter: a stepping program refuses
    the line."""
    r = parse(tmp_path, "Nx 100\nnot_a_keyword\n")
    assert len(r["fails"]) == 1
    assert "names no parameter" in joined(r["fails"])


@pytest.mark.parametrize("line", ["  # note", "lone", "zL"],
                         ids=["indented-hash", "lone-unknown", "lone-mesh-key"])
def test_mesh_deck_refuses_what_grid_generation_refuses(tmp_path, line):
    """grid_generation reads grid.inp through read_params with its own label
    table and refuses a key that names no parameter and a key with no value
    (grid_keys.f gkey_read()): an indented '#' line (its key is '#') and a
    lone token are failures of the mesh deck, as of the solver deck."""
    r = vd.parse_deck(str(_write(tmp_path, "grid.inp",
                                 "Nx 100\n%s\n" % line)),
                      solver_deck=False)
    assert len(r["fails"]) == 1 and not r["warns"]
    assert "grid_generation refuses" in joined(r["fails"])


def test_mesh_deck_repeated_key_last_record_holds(tmp_path):
    """read_params stores every matched record, so on a repeated key of
    grid.inp the last record holds (matched without regard to case); the key
    is listed as a duplicate and validate() warns of it, naming the record kept,
    as check_grid_inp.py does.  The solver deck keeps its first record."""
    mesh = _write(tmp_path, "grid.inp",
                  "i_grid 2\ni_topo 1\nNx 64\nI_TOPO 2\nnx 32\n")
    r = vd.parse_deck(str(mesh), solver_deck=False)
    assert vd._mesh_value(r["present"], "i_topo") == 2
    assert vd._mesh_value(r["present"], "Nx") == 32
    assert sorted(k.lower() for k in r["dups"]) == ["i_topo", "nx"]
    deck = _write(tmp_path, "warmx.inp", "Nx 64\nNy 1\nNz 64\ni_grid 2\n")
    fail, warn = vd.validate(str(deck), str(mesh))
    assert any("duplicate keyword" in w and "grid.inp" in w and "last record" in w
               and "i_topo" in w.lower() for w in warn)
    assert not [f for f in fail if "duplicate keyword" in f]
    assert parse(tmp_path, "Nx 64\nNx 32\n")["present"]["Nx"] == 64


def test_indexed_line_ignores_trailing_text(tmp_path):
    """The scalar path consumes token 2 only -- shipped decks carry bare,
    digit-bearing trailing comments on indexed lines."""
    r = parse(tmp_path, "k_interface1 24 z44km\nk_interface2 44\n")
    assert not r["fails"]
    assert r["present"]["k_interface1"] == 24
    assert r["present"]["k_interface2"] == 44


def test_scalar_uppercase_suffix_fails(tmp_path):
    r = parse(tmp_path, "Nx 100K\n")
    assert len(r["fails"]) == 1 and "LOWERCASE" in joined(r["fails"])


def test_scalar_python_only_form_fails(tmp_path):
    """float('1_0') is 10 in Python; the Fortran list read aborts."""
    r = parse(tmp_path, "Nx 1_0\n")
    assert len(r["fails"]) == 1


def test_scalar_fortran_only_forms_pass(tmp_path):
    r = parse(tmp_path, "cfl0 1.0+3\nvis 1.0q3\n")
    assert not r["fails"]
    assert r["present"]["cfl0"] == 1000.0 and r["present"]["vis"] == 1000.0


def test_nt_restart_multiplier(tmp_path):
    r = parse(tmp_path, "nt_restart 5k\n")
    assert r["present"]["nt_restart"] == 5000


def test_missing_trailing_newline_is_reported(tmp_path):
    """split_line reaches end-of-file before the record ends and drops it."""
    r = parse(tmp_path, "Nx 100\nNy 8")
    assert "Ny" not in r["present"]
    assert len(r["fails"]) == 1 and "trailing newline" in joined(r["fails"])


def test_duplicate_plural_lines_are_detected(tmp_path):
    r = parse(tmp_path, "k_interfaces 24 44\nk_interfaces 30 50\n")
    assert r["dups"]


def test_case_insensitive_keywords(tmp_path):
    r = parse(tmp_path, "NX 100\nK_INTERFACES 24 44\n")
    assert r["present"]["Nx"] == 100 and r["present"]["k_interface1"] == 24


# --------------------------------------------------------------------------
# end-to-end: a bad token must produce a verdict, never a traceback
# --------------------------------------------------------------------------
def test_bounded_array_bad_token_yields_a_verdict(tmp_path):
    """slc_xy_z carries domain-bound checks; a raw token used to reach the
    comparison and raise TypeError instead of reporting a violation."""
    deck = tmp_path / "warmx.inp"
    deck.write_text("Nx 100\nNy 1\nNz 64\ni_grid 1\n"
                    "slc_xy_zs 100k 200k 300km\nn_skip_slc 10\n")
    fail, warn = vd.validate(str(deck))
    assert any("300km" in f for f in fail)


def test_mesh_deck_violations_are_merged(tmp_path):
    """grid.inp is read by the same read_params, so its parse violations
    are the run's violations too. Keys shared with warmx.inp (Nx/Ny/Nz/z0/
    i_grid) are judged against the token grammar here; the mesh-only keys have
    their own label table and are checked by check_grid_inp.py."""
    deck = tmp_path / "warmx.inp"
    deck.write_text("Nx 100\nNy 1\nNz 64\ni_grid 1\n")
    mesh = tmp_path / "grid.inp"
    mesh.write_text("Nx 100K\nxL 200000.0\n")
    fail, warn = vd.validate(str(deck), str(mesh))
    assert any("grid.inp" in f and "100K" in f for f in fail)


def test_mesh_deck_structural_violations_are_merged(tmp_path):
    """A structural defect in the mesh deck (here: no trailing newline, so the
    reader drops the last record) is reported with the mesh basename."""
    deck = tmp_path / "warmx.inp"
    deck.write_text("Nx 100\nNy 1\nNz 64\ni_grid 1\n")
    mesh = tmp_path / "grid.inp"
    mesh.write_text("Nx 100\nxL 200000.0")
    fail, warn = vd.validate(str(deck), str(mesh))
    assert any("grid.inp" in f and "trailing newline" in f for f in fail)


def test_unknown_keyword_bad_token_is_not_a_parse_fail(tmp_path):
    """The solver never matches an unknown keyword, so its value is never read:
    the verdict is the unknown-keyword violation, not a list-read abort."""
    r = parse(tmp_path, "not_a_keyword 24K\n")
    assert not r["fails"]
    deck = tmp_path / "d2.inp"
    deck.write_text("not_a_keyword 24K\n")
    fail, _ = vd.validate(str(deck))
    assert any("unknown keyword" in f for f in fail)
    assert not any("Bad real number" in f for f in fail)


def test_removed_keyword_bad_token_is_not_a_parse_fail(tmp_path):
    """A removed key is not a solver label either -- same reasoning."""
    r = parse(tmp_path, "i_les 1_0\n")
    assert not r["fails"]


# --------------------------------------------------------------------------
# the key forms: the solver matches a key exactly (case-insensitively) to a
# label of set_labels.f, whose arrays are expanded to the elements
# <base>1..<base>N with no leading zero, or takes the plural <base>s of a list
# line (param_reader.f read_params()); a stepping program refuses every other
# key (input_processing.f input()).  The validator agrees, form by form.
# --------------------------------------------------------------------------
KEY_FORMS = [
    ("Nx 100\n", True),                    # exact
    ("nX 100\n", True),                    # other case
    ("k_interfaces 24 44\n", True),        # plural of an array
    ("k_interface9 24\n", True),           # element in range
    ("slc_xz_y 0.0\n", False),             # bare array base
    ("k_interface0 24\n", False),          # element 0
    ("k_interface01 24\n", False),         # element with a leading zero
    ("k_interface10 24\n", False),         # element past the end (size 9)
    ("a_key_of_19_charsxx 1\n", False),    # longer than the 18-character field
    ("time 0.0\n", False),                 # a dynamic header label
    ("44 48\n", False),                    # a list continued on a second line
]


@pytest.mark.parametrize("text,known", KEY_FORMS)
def test_key_forms_agree_with_the_solver(tmp_path, text, known):
    deck = _write(tmp_path, "warmx.inp", text)
    fail, _ = vd.validate(str(deck))
    unknown = [f for f in fail if "unknown keyword" in f]
    assert bool(unknown) != known, (text, fail)


def test_label_predicates_agree_with_the_solver():
    import schema_io
    for key, known in [("slc_xy_z3", True), ("SLC_XY_Z16", True),
                       ("slc_xy_z", False), ("slc_xy_z03", False),
                       ("slc_xy_z17", False), ("slc_xy_z0", False),
                       ("cfl0", True)]:
        assert schema_io.is_known_label(key) is known, key
        assert (schema_io.type_of(key) is not None) is known, key
    assert vd.canon("SLC_XY_Z3") == "slc_xy_z3"
    assert vd.canon("slc_xy_z") == "slc_xy_z"
    assert vd.base_name("slc_xy_z3") == "slc_xy_z"
    assert vd.base_name("slc_xy_z03") == "slc_xy_z03"
    assert vd.base_name("slc_xy_z17") == "slc_xy_z17"


def test_plural_surplus_unreadable_token_warns_not_fails(tmp_path):
    """The solver tests surplus BEFORE the list read (warn + cycle), so an
    unreadable token in a surplus slot is never read and must not FAIL."""
    r = parse(tmp_path, "k_interfaces " +
              " ".join(str(n) for n in range(1, 10)) + " z=44km\n")
    assert not r["fails"]
    assert any("extraneous value" in w for w in r["warns"])


def test_plural_valueless_keyword_fails(tmp_path):
    """read_params refuses a matched keyword (scalar or plural) carrying no
    value token."""
    r = parse(tmp_path, "k_interfaces\n")
    assert any("no value" in f for f in r["fails"])


def test_record_element_clamp_is_mirrored(tmp_path):
    """split_line stores at most 30 elements per record; later tokens are
    scanned but never stored, so their values do not reach the solver."""
    r = parse(tmp_path, "slc_xy_zs " +
              " ".join(str(n) for n in range(1, 33)) + "\n")
    assert any("30-element" in f for f in r["fails"])
    assert "slc_xy_z16" in r["present"]


# --------------------------------------------------------------------------
# what an over-clamp record actually costs, class by class (issue #212)
# --------------------------------------------------------------------------
def test_scalar_over_clamp_annotation_is_inert(tmp_path):
    """A scalar record's trailing annotation is never examined: read_params
    reads field 2 and jumps to the next record (param_reader.f read_params()). The
    lost fields are inert, so the verdict is a warning, not a failure."""
    r = parse(tmp_path, "Nx 800 " + " ".join("note%d" % n for n in range(40)) + "\n")
    assert r["present"]["Nx"] == 800
    assert not r["fails"]
    assert any("30-element" in w and "annotation" in w for w in r["warns"])


def test_over_clamp_value_token_still_fails(tmp_path):
    """When the clamp bites into the keyword or the VALUE field itself, the
    value that reaches the solver is not the one written -- a hard failure."""
    r = parse(tmp_path, "Nx " + "9" * 210 + "\n")
    assert any("30-element" in f and "value field itself" in f
               for f in r["fails"])


# prose padding with NO digit in any token: the plural fill's guard
# (param_reader.f read_params() scans each field for '0123456789') skips these entirely.
_PROSE = " ".join(["chosen", "so", "the", "ion", "band", "sits", "inside",
                   "the", "top", "zone"] * 6)


def test_plural_over_clamp_of_trailing_prose_is_inert(tmp_path):
    """A plural line's overflow is judged by WHAT is lost, not by the keyword
    class. The solver's plural fill reads only digit-bearing fields, so an
    over-long comment on a zoned deck's interface line loses nothing: all three
    interfaces reach the solver and the verdict is the annotation warning."""
    r = parse(tmp_path, "k_interfaces 286 375 403 # z indices %s\n" % _PROSE)
    assert not r["fails"], r["fails"]
    assert r["present"]["k_interface1"] == 286
    assert r["present"]["k_interface2"] == 375
    assert r["present"]["k_interface3"] == 403
    assert any("30-element" in w and "annotation" in w and "plural fill" in w
               for w in r["warns"])


def test_plural_over_clamp_that_loses_a_digit_field_still_fails(tmp_path):
    """The other direction: the same line with one digit-bearing field pushed
    past the buffers IS a lost array element, so the refusal stands."""
    r = parse(tmp_path, "k_interfaces 286 375 403 # z indices %s 512\n" % _PROSE)
    assert any("30-element" in f and "digit-bearing" in f and "512" in f
               for f in r["fails"]), r["fails"]


def test_column1_comment_line_of_any_length_is_ignored(tmp_path):
    """'#' at byte 1 makes split_line consume the record WITHOUT storing and
    restart the scan (param_reader.f split_line()), so a column-1 comment line
    is exempt from the record buffers at any length."""
    r = parse(tmp_path, "# " + "x " * 2000 + "\nNx 800\n")
    assert r["present"]["Nx"] == 800
    assert not r["fails"] and not r["warns"]


def test_label_record_is_the_one_label_rule_on_every_zc_key():
    """Rows 1-4 of the warmx-table/1 specification: schema_io.label_record(params, name) is
    the one statement of the label rule on a schema's parameters: on every key of the zc
    fixture run's params.out (a real solver echo) it gives the record _label_record() gives
    on the checkout's schema, an element its array base's record (pos_ts1,
    slc_xy_z3) and an echo row of no schema record none (the derived rows rho_o, To);
    every key the run's deck states is echoed and has a record (a key of the program's
    echo alone, or of the schema alone, is no finding here: build_schema.py --check holds
    the schema to set_labels.f); on planted
    parameters it matches a scalar by its name before an element of an array (a scalar ab1 beside an array ab of
    two), without regard to case, and no bare base, element 0, element with a leading zero
    or element past the end."""
    import os
    import schema_io
    zc = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "report",
                      "tests", "fixtures", "runs", "zc")
    params = schema_io.get_parameters()
    keys = [ln.split()[0] for ln in open(os.path.join(zc, "params.out"))
            if ln.split() and ln.split()[0] != "BUILD_FFLAGS"]
    for k in keys:
        assert schema_io.label_record(params, k) is schema_io._label_record(k), k
    assert schema_io.label_record(params, "pos_ts1") is params["pos_ts"]
    assert schema_io.label_record(params, "slc_xy_z3") is params["slc_xy_z"]
    assert {"rho_o", "To"} <= set(keys)
    assert schema_io.label_record(params, "rho_o") is None
    assert schema_io.label_record(params, "To") is None
    deck = []
    for ln in open(os.path.join(zc, "warmx.inp")):
        if not ln.strip():
            break
        if not ln.startswith("#"):
            deck.append(ln.split()[0])
    echoed = {k.lower() for k in keys}
    assert deck and [k for k in deck if k.lower() not in echoed] == []
    assert [k for k in deck if schema_io.label_record(params, k) is None] == []
    planted = {"ab": {"kind": "real", "array_size": 2}, "ab1": {"kind": "integer"},
               "cd": {"kind": "real", "array_size": 3}}
    assert schema_io.label_record(planted, "AB1") is planted["ab1"]
    assert schema_io.label_record(planted, "ab2") is planted["ab"]
    for name in ("ab", "ab0", "ab02", "ab3", "cd4", "cd03"):
        assert schema_io.label_record(planted, name) is None, name
    assert schema_io.label_record(planted, "Cd3") is planted["cd"]
