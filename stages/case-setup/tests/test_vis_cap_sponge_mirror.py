"""The sponge-diffusivity cap (vis_cap_nu) requires the upper z2 sponge.

The clamp region IS the z2 sponge layer, so the solver refuses a deck that
arms the cap without that sponge (check_inputs.f, the vis_cap_nu block).  The
rule was previously enforced only in the solver: validate_deck reported such a
deck VALID and the run terminated at deck check instead, which is what these
tests exist to prevent recurring.

Two things are asserted beyond the refusal itself.

  * The mirror is checked against the SOLVER SOURCE, read live, so a change to
    either conjunct in check_inputs.f that is not mirrored here fails.
  * The rule is proven EVALUABLE.  i_sponge is carried as a raw string because
    the mask is positional and its leading zeros are significant, so an
    arithmetic expression such as ``i_sponge % 10 == 1`` raises inside
    _eval_expr, which reports 'not evaluable' and SILENTLY SKIPS the rule
    rather than failing it.  The rule therefore addresses the face through the
    derived name i_sponge_z2, and a regression back to arithmetic would pass a
    refusal test that only looked at a legal deck -- so evaluability is
    asserted directly.
"""
import re

import schema_io
import src_tree
import validate_deck as vd

WHEN = "vis_cap_nu != 0"
ASSERT = "i_sponge_z2 == 1 and w_spongez2 > 0"

# the two sentinel rules of issue #308: -1 is the derive/auto request and
# every other negative value is refused
SENT_WHEN = "vis_cap_nu < 0"
SENT_ASSERT = "vis_cap_nu == -1"
SZA_WHEN = "w_sza_wrap < 0 and i_ionosphere >= 1"
SZA_ASSERT = "w_sza_wrap == -1"


def _validate(tmp_path, text, name="t.inp"):
    deck = tmp_path / name
    deck.write_text(text)
    return vd.validate(str(deck))


def _rule():
    """The z2-sponge rule specifically.  A sibling rule shares the same
    guard (vis_cap_nu /= 0 is also refused on the full-grid class, issue
    #78), so select on the assertion rather than the guard."""
    rows = [r for r in schema_io.load_schema()["cross_field_constraints"]
            if r.get("when") == WHEN and r.get("assert") == ASSERT]
    assert len(rows) == 1, rows
    return rows[0]


def _solver_guard():
    """The vis_cap_nu/z2-sponge guard as it stands in check_inputs.f, with
    continuations joined, so the conjuncts can be read directly."""
    src = open(src_tree.path("check_inputs.f")).read()
    m = re.search(r"if\(\s*vis_cap_nu \.ne\. 0\.0 \.and\.(.*?)then",
                  src, re.S)
    assert m, "the vis_cap_nu z2-sponge guard is no longer recognizable"
    return re.sub(r"\s*\n\s*&\s*", " ", m.group(1))


# --------------------------------------------------------------------------
# where a refusal SITS in check_inputs.f, read live
# --------------------------------------------------------------------------
_IF_THEN = re.compile(r"^\s*if\s*\(.*\)\s*then\s*$", re.I)
_END_IF = re.compile(r"^\s*end\s*if\s*$", re.I)
_ELSE_IF = re.compile(r"^\s*else\b", re.I)


def _statements(src):
    """[(char offset, joined statement)] for a fixed-form source: comment
    lines dropped, continuation lines folded into the statement they
    continue.  Offsets are into the ORIGINAL text, so a raw-text search hit
    can be located against them."""
    out = []
    pos = 0
    for raw in src.splitlines(True):
        ln = raw.rstrip("\n")
        start = pos
        pos += len(raw)
        if ln[:1] in ("c", "C", "*", "!"):
            continue
        if (out and len(ln) > 5 and ln[:5].strip() == ""
                and ln[5] not in (" ", "0")):
            out[-1] = (out[-1][0], out[-1][1] + " " + ln[6:])
            continue
        out.append((start, ln))
    return out


def _iono_block_span():
    """(first, last) character offsets of the `if( i_ionosphere .ge. 1 )`
    section of check_inputs.f, found by IF/END IF depth counting rather
    than by a line number, so the span moves with the file."""
    src = open(src_tree.path("check_inputs.f")).read()
    stmts = _statements(src)
    depth = 0
    start = None
    start_depth = None
    for off, st in stmts:
        opens = bool(_IF_THEN.match(st)) and not _ELSE_IF.match(st)
        if _END_IF.match(st):
            depth -= 1
            if start is not None and depth == start_depth:
                return start, off
            continue
        if opens:
            if (start is None
                    and re.match(r"\s*if\(\s*i_ionosphere\s*\.ge\.\s*1\s*\)"
                                 r"\s*then\s*$", st, re.I)):
                start, start_depth = off, depth
            depth += 1
    raise AssertionError("the i_ionosphere >= 1 section of check_inputs.f "
                         "is no longer recognizable")


def _offset_of(pattern):
    src = open(src_tree.path("check_inputs.f")).read()
    m = re.search(pattern, src)
    assert m, "check_inputs.f no longer carries %r" % pattern
    return m.start()


# --------------------------------------------------------------------------
# the mirror tracks the solver
# --------------------------------------------------------------------------
def test_solver_guard_has_both_conjuncts():
    """The solver refuses when the z2 digit is not 1 OR the width is not
    positive.  Both conjuncts must still be there, or this mirror is
    describing a rule that no longer exists."""
    guard = _solver_guard()
    assert "mod(i_sponge,10) .ne. 1" in guard, guard
    assert "w_spongez2 .le. 0.0" in guard, guard


def test_schema_rule_mirrors_the_solver_guard():
    rule = _rule()
    assert rule["assert"] == ASSERT, rule
    # the sibling full-grid refusal must remain a SEPARATE rule, not be
    # folded into this one -- they cite different blocks of check_inputs.f
    siblings = [r for r in schema_io.load_schema()["cross_field_constraints"]
                if r.get("when") == WHEN]
    assert len(siblings) == 2, siblings
    for token in ("z2", "w_spongez2"):
        assert token in rule["message"], rule["message"]


def test_z2_is_the_last_digit_like_the_solver_mod():
    """The solver extracts the z2 face with mod(i_sponge,10), i.e. the LAST
    of the six digits; validate_deck must index the same one."""
    assert vd._SPONGE_DIGIT["z2"] == 5
    assert vd._sponge_digit({"i_sponge": "000001"}, "z2") == 1
    assert vd._sponge_digit({"i_sponge": "110001"}, "z2") == 1
    assert vd._sponge_digit({"i_sponge": "110000"}, "z2") == 0
    assert vd._sponge_digit({"i_sponge": "000000"}, "z2") == 0


# --------------------------------------------------------------------------
# the rule is live, not silently skipped
# --------------------------------------------------------------------------
def test_rule_expressions_are_evaluable():
    """Both clauses must EVALUATE -- an expression that raises is reported
    as not-evaluable and the rule is skipped, which would make this mirror a
    no-op while every refusal test on a legal deck still passed."""
    eff = {"vis_cap_nu": 1.3e8, "i_sponge": "000000", "w_spongez2": 0.0}
    holds, ok = vd._eval_expr(WHEN, eff)
    assert ok and holds, (holds, ok)
    holds, ok = vd._eval_expr(ASSERT, eff)
    assert ok, "the assert clause did not evaluate -- the rule would be skipped"
    assert not holds


def test_arithmetic_on_the_raw_mask_would_not_evaluate():
    """Records why the derived name exists: the natural-looking arithmetic
    form is not evaluable against the raw mask, so it would skip silently."""
    _holds, ok = vd._eval_expr("i_sponge % 10 == 1", {"i_sponge": "000001"})
    assert not ok


# --------------------------------------------------------------------------
# behavior
# --------------------------------------------------------------------------
def test_cap_without_the_z2_sponge_is_refused(tmp_path):
    """The reproduction case: sponges disarmed, the cap left armed."""
    fail, _warn = _validate(
        tmp_path, "vis_cap_nu 1.3e8\ni_sponge 000000\nw_spongez2 46500.0\n")
    hits = [f for f in fail if "vis_cap_nu /= 0 requires the upper (z2)" in f]
    assert len(hits) == 1, fail


def test_cap_with_zero_sponge_width_is_refused(tmp_path):
    """The rule's second conjunct: the z2 digit is set but the layer has no
    width, so there is no region for the cap to act in."""
    fail, _warn = _validate(
        tmp_path, "vis_cap_nu 1.3e8\ni_sponge 110001\nw_spongez2 0.0\n")
    hits = [f for f in fail if "vis_cap_nu /= 0 requires the upper (z2)" in f]
    assert len(hits) == 1, fail


def test_cap_with_the_z2_sponge_is_accepted(tmp_path):
    fail, _warn = _validate(
        tmp_path, "vis_cap_nu 1.3e8\ni_sponge 110001\nw_spongez2 46500.0\n")
    assert not [f for f in fail if "vis_cap_nu" in f], fail


def test_no_cap_draws_no_refusal(tmp_path):
    """vis_cap_nu=0 disables the cap, so the sponge is irrelevant."""
    fail, _warn = _validate(
        tmp_path, "vis_cap_nu 0.0\ni_sponge 000000\n")
    assert not [f for f in fail if "vis_cap_nu" in f], fail


# --------------------------------------------------------------------------
# the -1 sentinel of vis_cap_nu (issue #308)
# --------------------------------------------------------------------------
def _sent_rule(when, want_assert):
    rows = [r for r in schema_io.load_schema()["cross_field_constraints"]
            if r.get("when") == when and r.get("assert") == want_assert]
    assert len(rows) == 1, rows
    return rows[0]


def test_the_vis_cap_sentinel_rule_is_evaluable():
    """The guard and the assertion of the -1 sentinel must EVALUATE.  A
    clause that raises is reported 'not evaluable' and the rule is SKIPPED
    in silence, so a rule with no evaluability arm can be dead and green."""
    eff = {"vis_cap_nu": -0.5}
    holds, ok = vd._eval_expr(SENT_WHEN, eff)
    assert ok and holds, (holds, ok)
    holds, ok = vd._eval_expr(SENT_ASSERT, eff)
    assert ok, "the assert clause did not evaluate -- the rule would be skipped"
    assert not holds
    holds, ok = vd._eval_expr(SENT_ASSERT, {"vis_cap_nu": -1.0})
    assert ok and holds


def test_the_vis_cap_sentinel_mirrors_the_solver_range_check():
    """Read live: the solver refuses a negative vis_cap_nu that is not -1,
    and it does so UNCONDITIONALLY (outside the i_ionosphere section), which
    is why the schema rule carries no guard."""
    off = _offset_of(r"if\(\s*vis_cap_nu \.lt\. 0\.0 \.and\. "
                     r"vis_cap_nu \.ne\. -1\.0 \)")
    lo, hi = _iono_block_span()
    assert not lo < off < hi, (
        "the vis_cap_nu range check moved inside the i_ionosphere section; "
        "the schema rule %r would now be stricter than the solver"
        % SENT_WHEN)
    rule = _sent_rule(SENT_WHEN, SENT_ASSERT)
    assert "-1" in rule["message"] and "0 (no cap)" in rule["message"], rule


def test_the_derived_cap_is_accepted_with_the_z2_sponge(tmp_path):
    """-1 is the derive request, not an illegal magnitude."""
    fail, _warn = _validate(
        tmp_path, "vis_cap_nu -1\ni_sponge 110001\nw_spongez2 46500.0\n")
    assert not [f for f in fail if "vis_cap_nu" in f], fail


def test_the_derived_cap_still_needs_the_z2_sponge(tmp_path):
    """-1 arms the cap, so the sponge requirement applies to it too."""
    fail, _warn = _validate(
        tmp_path, "vis_cap_nu -1\ni_sponge 000000\nw_spongez2 46500.0\n")
    hits = [f for f in fail if "vis_cap_nu /= 0 requires the upper (z2)" in f]
    assert len(hits) == 1, fail


def test_the_derived_cap_is_refused_on_the_full_grid(tmp_path):
    """The sibling full-grid refusal (issue #78) also reads -1 as armed."""
    fail, _warn = _validate(
        tmp_path,
        "vis_cap_nu -1\ni_sponge 110001\nw_spongez2 46500.0\ni_full 1\n")
    hits = [f for f in fail if "not supported on the" in f]
    assert len(hits) == 1, fail


def test_another_negative_cap_draws_the_sentinel(tmp_path):
    fail, _warn = _validate(
        tmp_path, "vis_cap_nu -0.5\ni_sponge 110001\nw_spongez2 46500.0\n")
    hits = [f for f in fail if "vis_cap_nu must be -1" in f]
    assert len(hits) == 1, fail


def test_a_negative_cap_below_the_minimum_draws_both_checks(tmp_path):
    """-2 is below the value check's minimum AND fails the sentinel; both
    are reported, so neither shadows the other."""
    fail, _warn = _validate(
        tmp_path, "vis_cap_nu -2\ni_sponge 110001\nw_spongez2 46500.0\n")
    assert [f for f in fail if "vis_cap_nu must be -1" in f], fail
    assert [f for f in fail if "vis_cap_nu" in f and "-1" in f
            and "must be -1" not in f], fail


# --------------------------------------------------------------------------
# the -1 sentinel of w_sza_wrap (issue #228), guarded like the solver
# --------------------------------------------------------------------------
def test_the_sza_wrap_sentinel_rule_is_evaluable():
    eff = {"w_sza_wrap": -0.5, "i_ionosphere": 1}
    holds, ok = vd._eval_expr(SZA_WHEN, eff)
    assert ok and holds, (holds, ok)
    holds, ok = vd._eval_expr(SZA_ASSERT, eff)
    assert ok, "the assert clause did not evaluate -- the rule would be skipped"
    assert not holds
    # the guard's second conjunct: a neutral deck does not enter the rule
    holds, ok = vd._eval_expr(SZA_WHEN, {"w_sza_wrap": -0.5,
                                         "i_ionosphere": 0})
    assert ok and not holds


def test_the_sza_wrap_sentinel_carries_the_solver_s_own_guard():
    """Read live: the solver's w_sza_wrap refusal sits INSIDE the
    `if( i_ionosphere .ge. 1 )` section, so the key is inert on a neutral
    deck and the run accepts it.  The schema rule therefore carries the
    same guard -- an unguarded mirror would report INVALID a deck the
    solver runs.  If the refusal is ever hoisted out of that section, this
    arm fails and the guard should be dropped from the rule."""
    off = _offset_of(r"if\(\s*w_sza_wrap \.lt\. 0\.0 \.and\. "
                     r"w_sza_wrap \.ne\. -1\.0 \)")
    lo, hi = _iono_block_span()
    assert lo < off < hi, (
        "the w_sza_wrap range check is no longer inside the i_ionosphere "
        "section; drop the 'and i_ionosphere >= 1' conjunct from the "
        "schema rule so the mirror is not weaker than the solver")
    rule = _sent_rule(SZA_WHEN, SZA_ASSERT)
    assert "i_ionosphere >= 1" in rule["when"], rule


def test_a_neutral_deck_with_an_illegal_wrap_width_is_not_refused(tmp_path):
    """The divergence this guard closes: on a deck with no ionosphere the
    key is inert and the solver accepts it, so the offline reader must
    accept it too."""
    fail, _warn = _validate(tmp_path, "w_sza_wrap -0.5\ni_ionosphere 0\n")
    assert not [f for f in fail if "w_sza_wrap must be -1" in f], fail


def test_an_ionosphere_deck_with_an_illegal_wrap_width_is_refused(tmp_path):
    fail, _warn = _validate(tmp_path, "w_sza_wrap -0.5\ni_ionosphere 1\n")
    hits = [f for f in fail if "w_sza_wrap must be -1" in f]
    assert len(hits) == 1, fail


def test_the_auto_wrap_width_is_accepted(tmp_path):
    fail, _warn = _validate(tmp_path, "w_sza_wrap -1\ni_ionosphere 1\n")
    assert not [f for f in fail if "w_sza_wrap must be -1" in f], fail
