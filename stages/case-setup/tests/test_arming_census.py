"""Rule R1's arming census (issue #308, doc/source/developer/parameters.rst).

A real-valued deck key whose set_labels.f default is zero and which the
solver consults through a zero comparison on the label itself is arming
itself by its own magnitude.  Rule R1 admits that only when applying the
key at zero is the identity of its own scale (``identity_at_zero``), when
zero is the run-time derive request of rule R2 (``derive_request``), when
the key is a one-sided bound whose identity element sits at the unbounded
end of its scale and whose zero is a documented, refused-outside-its-set
sentinel (``one_sided_bound``), or when an integer intent both promotes the
key to required and makes the consumer divide by it, so that check_inputs
refuses a stated zero and the surviving comparison is a presence or
dispatch test rather than an armed-off state (``required_where_used``).
The classification lives in ``_enrichment.json`` as the ``arming`` field of
the key, beside a one-sentence ``arming_reason`` grounded in the consumer.

This test is the feedback loop the rule would otherwise lack: it joins the
fixed-form continuation lines of every solver source (``check_inputs.f`` and
``set_labels.f`` excluded -- the checks and the table are not consumers),
finds every arming guard on a zero-default real label, and requires each
hit to carry a classification -- and every classification to correspond
to a live guard, so the table cannot outlive the code.  Integer labels
are outside the census by construction: an integer switch or count IS the
intent (rule R1's exempt cadence/count class).  The one-sided-bound set is
pinned as a literal so a new member is a deliberate, reviewed change.

SCOPE (issues #308 and #318).  The census recognizes EVERY spelling of a
zero comparison on the label itself: the six Fortran relational operators
``.gt. .ge. .ne. .eq. .lt. .le.`` against a zero literal written with an
optional decimal tail and an optional exponent (``0``, ``0.0``, ``0.0d0``,
``0.e0``), in BOTH operand orders (``<label> .ne. 0.0`` and
``0.0 .lt. <label>``).  Single-quoted literals are removed before matching,
so a diagnostic string that quotes a guard is not read as one.

The one deliberate exclusion is an EXPRESSION operand: the label must be the
whole operand of the comparison, which is enforced by anchoring it to a
clause boundary (statement start, ``(``, ``,``, ``.and.``, ``.or.``,
``.not.``).  ``( xc(i) - x_min(1) ) - w_iono_spx1 .lt. 0.0`` in
ionospheric_dynamics.f compares a DISTANCE to the sponge edge, not the
magnitude of w_iono_spx1, and the unanchored pattern reports four such
statements (the four ion sponge flanks) as phantom guards -- the count of
18 further labels the issue #308 review filed included them.  Magnitude
arming written as an expression is therefore outside the census by
construction, not by omission.

vis_cap_nu is inside the census through the explicit-versus-derived
discriminator of vis_cap.f as well as through its own ``.eq. 0.0`` early
return.

WHAT THE CENSUS BOUGHT (issue #318).  Widening the spelling surfaced a
DIVIDE-BY-A-STATED-ZERO class the narrow pattern could not see: keys an
integer intent promotes to required and a consumer then divides by, where
presence alone let a stated zero through.  Those keys -- t_force,
the twelve neutral sponge widths and timescales and
z_noise_width -- are now refused by the solver in the
`check_inputs.f value_refusals block`, the
region appended at the end of that file below the generic missing-required
loops.  The class is therefore CLOSED rather than documented: a member that
loses its refusal loses it visibly, because the block's own citation and
the per-rule line ranges in build_schema.py's tables both fail.

RESOLUTION CENSUS (issue #301 review).  The same file also carries the
second, unrelated census the parameter model needs: rule R2 admits a key
whose resolved value lives OUTSIDE its own /static/ common, and such a key
must register that value through ``param_echo_set`` or it is absent from
both params.out and the checkpoint header with nothing failing.  The
``resolved`` field of ``_enrichment.json`` records the class, and the arms
at the end of this module hold the two directions together.
"""
import json
import os
import re

import pytest

import schema_io
import src_tree

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
ENRICH = os.path.join(HERE, "..", "scripts", "_enrichment.json")

ALLOWED = ("identity_at_zero", "derive_request", "one_sided_bound",
           "required_where_used")
EXCLUDED_FILES = ("check_inputs.f", "set_labels.f")

# The keys that fail the identity criterion and are admitted as one-sided
# bounds (parameters.rst, rule R1).  Extending this set is a design
# decision: the new key needs the documented sentinel, the check_inputs
# refusal of every other value, and the visible armed/off state.
ONE_SIDED_BOUND = frozenset({"vis_cap_nu", "amr_rt_tol", "amr_ion_ahi",
                             "z_noise_cent"})

# The keys admitted as required-where-used (parameters.rst, rule R1, issue
# #318): an integer intent selects the behaviour, check_inputs promotes the
# key to required under that intent, the consumer divides by it, and a
# stated zero is refused there -- so the zero comparison that survives in
# the source is a presence or dispatch test, never an armed-off state.
# Extending this set is a design decision too: the new key needs the
# promotion, the divisor and the refusal, all three.  The three packet
# widths are not members: at the wave source a zero width leaves its
# direction unwindowed, the identity of that window factor
# (identity_at_zero), and neutral_ic_formers.f nic_gw_setup() forms each
# reciprocal only behind its own `.ne. 0.0` test.  The class has no member
# on the live tree: its vocabulary stays with rule R1.
REQUIRED_WHERE_USED = frozenset()

# A zero literal as fixed-form Fortran writes it: 0, 0.0, 0.00, 0.0d0, 0.e0.
_ZERO = r"0(?:\.\d*)?(?:[dDeE][+-]?\d+)?"
# The six relational operators.  Symbolic forms (>, ==) are deliberately not
# accepted: these fixed-form sources use the dot spellings throughout, and
# admitting '>' would read every '>' inside a diagnostic string as an
# operator.
_REL = r"gt|ge|ne|eq|lt|le"
# A clause boundary.  The label must be the WHOLE operand of the
# comparison, so it is anchored to the start of the statement or to one of
# the tokens that can only open a new operand.  Without this a distance
# test -- `( xc(i) - x_min(1) ) - w_iono_spx1 .lt. 0.0` -- reads as an
# arming guard on w_iono_spx1 (see SCOPE above).
_BOUND_L = r"(?:^|[(,=]|\.and\.|\.or\.|\.not\.|\.eqv\.|\.neqv\.)"
_BOUND_R = r"(?:$|[),]|\.and\.|\.or\.)"

# After the zero literal a word character or a '.' that is not the start of a
# chained `.and.`/`.or.` is refused, so `key.gt.0.and.other.gt.0` matches its
# first operand while `key .gt. 0.5` does not.
_GUARD = re.compile(
    r"%s\s*([A-Za-z_]\w*)\s*\.(?:%s)\.\s*%s(?!\w)(?!\.(?!(?:and|or)\.))"
    % (_BOUND_L, _REL, _ZERO), re.IGNORECASE)
_GUARD_REVERSED = re.compile(
    r"%s\s*%s\s*\.(?:%s)\.\s*([A-Za-z_]\w*)\s*%s"
    % (_BOUND_L, _ZERO, _REL, _BOUND_R), re.IGNORECASE)
_GUARDS = (_GUARD, _GUARD_REVERSED)

# Single-quoted literals are removed before matching: a diagnostic string
# that quotes a guard is prose, not code.
_QUOTED = re.compile(r"'[^']*'")


def guard_names(text):
    """Every label compared against a zero literal in `text`, either order."""
    stripped = _QUOTED.sub("''", text)
    return [m.group(1) for pat in _GUARDS for m in pat.finditer(stripped)]


def _statements(path):
    """Fixed-form source joined over continuation lines, comments dropped."""
    out = []
    cur = None
    with open(path, errors="replace") as fh:
        for raw in fh:
            ln = raw.rstrip("\n")
            if ln[:1] in ("c", "C", "*", "!"):
                continue
            if (cur is not None and len(ln) > 5 and ln[:5].strip() == ""
                    and ln[5] not in (" ", "0")):
                cur = cur + " " + ln[6:]
                continue
            if cur is not None:
                out.append(cur)
            cur = ln
    if cur is not None:
        out.append(cur)
    return out


def _zero_default_reals():
    P = schema_io.get_parameters()
    out = {}
    for name, rec in P.items():
        if str(rec.get("kind", "")).lower() != "real":
            continue
        try:
            if float(rec.get("default")) == 0.0:
                out[name.lower()] = name
        except (TypeError, ValueError):
            continue
    return out


def _guard_hits():
    """{label: sorted(files)} for every arming guard on a zero-default real."""
    zero = _zero_default_reals()
    hits = {}
    for path in sorted(src_tree.sources()):
        base = os.path.basename(path)
        if base in EXCLUDED_FILES:
            continue
        for stmt in _statements(path):
            for raw in guard_names(stmt):
                name = zero.get(raw.lower())
                if name:
                    hits.setdefault(name, set()).add(base)
    return {k: sorted(v) for k, v in hits.items()}


def _classifications():
    with open(ENRICH) as fh:
        enr = json.load(fh)["enrichment"]
    return {k: v["arming"] for k, v in enr.items() if "arming" in v}


def _arming_reasons():
    """{label: arming_reason} over every entry that carries the field."""
    with open(ENRICH) as fh:
        enr = json.load(fh)["enrichment"]
    return {k: v.get("arming_reason") for k, v in enr.items()
            if "arming" in v}


# The sweep reads every solver source through src_tree, which refuses an
# empty tree; it skips only where no source tree exists (a copy of skill/).
needs_src = pytest.mark.skipif(not src_tree.present(),
                               reason="no solver source tree")


@needs_src
def test_the_census_is_not_vacuous():
    """The widened spelling raised the floor: 26 labels were measured on the
    tree of issue #318 and the census reads 15 on the live tree, the floor
    below, so a pattern that silently stopped matching -- a bad escape, a
    lost operand order -- fails here rather than passing an empty census.
    No live guard is written in the reversed operand order alone; that
    spelling is held by the planted statement of
    test_the_scan_recognizes_a_guard_and_a_continuation."""
    hits = _guard_hits()
    assert len(hits) >= 15, hits
    assert "vis_cap_nu" in hits, hits
    for k in ("packet_width_z", "rot_coords"):
        assert k in hits, (k, sorted(hits))


@needs_src
def test_every_arming_guard_carries_a_classification():
    hits = _guard_hits()
    cls = _classifications()
    missing = sorted(k for k in hits if k not in cls)
    assert not missing, (
        "arming guards on zero-default real labels with no 'arming' "
        "classification in _enrichment.json: %s (guards in %s)"
        % (missing, {k: hits[k] for k in missing}))
    bad = sorted(k for k in hits if cls[k] not in ALLOWED)
    assert not bad, bad


def test_every_classification_names_a_live_guard():
    cls = _classifications()
    assert cls, "no arming classifications at all"
    bad = sorted(k for k, v in cls.items() if v not in ALLOWED)
    assert not bad, bad
    if not src_tree.present():
        pytest.skip("no solver source tree")
    hits = _guard_hits()
    stale = sorted(k for k in cls if k not in hits)
    assert not stale, (
        "arming classifications whose label no longer carries an arming "
        "guard in a solver source (drop the field or restore the guard): %s"
        % stale)


@needs_src
def test_the_one_sided_bound_set_is_the_documented_one():
    cls = _classifications()
    found = frozenset(k for k, v in cls.items() if v == "one_sided_bound")
    assert found == ONE_SIDED_BOUND, (
        "the one-sided-bound set changed: %s; update parameters.rst rule R1 "
        "and this literal deliberately" % sorted(found ^ ONE_SIDED_BOUND))


@needs_src
def test_the_required_where_used_set_is_the_documented_one():
    """The fourth classification is pinned the same way as the third: a key
    joins it only with the promotion, the divisor and the stated-zero
    refusal, so moving a label in or out is a reviewed edit of this literal
    and of parameters.rst rule R1 together."""
    cls = _classifications()
    found = frozenset(k for k, v in cls.items() if v == "required_where_used")
    assert found == REQUIRED_WHERE_USED, (
        "the required-where-used set changed: %s; update parameters.rst rule "
        "R1 and this literal deliberately"
        % sorted(found ^ REQUIRED_WHERE_USED))


def test_every_classification_states_a_reason():
    """Rule R1's classification is a claim about the consumer, so it carries
    the claim: every classified key states a one-sentence arming_reason
    beside its arming field.  Without this the table degenerates into a set
    of bare labels that no reviewer can check against the code."""
    reasons = _arming_reasons()
    assert reasons, "no arming classifications at all"
    missing = sorted(k for k, v in reasons.items()
                     if not (isinstance(v, str) and v.strip()))
    assert not missing, (
        "keys with an 'arming' classification and no non-empty "
        "'arming_reason' in _enrichment.json: %s" % missing)


def test_the_scan_recognizes_a_guard_and_a_continuation(tmp_path):
    """Guard-the-guard: the statement joiner and every spelling the widened
    pattern claims, plus the two it must refuse.

    Each line of the fixture stands for one property of the scan:
    the comment is dropped; the guard split over a continuation is joined;
    a bare ``0`` with no decimal point counts; the reversed operand order
    counts; a ``0.0d0`` literal counts; an EXPRESSION operand (the ion
    sponge distance test of ionospheric_dynamics.f) does not; a guard
    quoted inside a diagnostic string does not; a guard written as a logical
    assignment counts; and the space-free chained spelling counts for BOTH
    operands.
    """
    src = tmp_path / "x.f"
    src.write_text(
        "c     comment vis_cap_nu .gt. 0.0 must not count\n"
        "      if( foo .eq. 1 .and.\n"
        "     &    amr_rt_tol .gt. 0.0 ) then\n"
        "      if( z_noise_cent.gt.0 ) y = 1\n"
        "      if( 0.0 .lt. tau_mean_fac ) z = 2\n"
        "      if( packet_width_z .ne. 0.0d0 ) w = 3\n"
        "      if( ( xc(i) - x_min(1) ) - w_iono_spx1 .lt. 0.0 )\n"
        "     &   mask = 0\n"
        "      print *, 'state vis_cap_nu .gt. 0.0 to arm the cap'\n"
        "      larm = amr_ion_ahi .gt. 0.0\n"
        "      if( vis_cap_nu.gt.0.and.ipot_fac_tol.gt.0 ) q = 4\n")
    stmts = _statements(str(src))
    names = set()
    for stmt in stmts:
        names.update(guard_names(stmt))
    assert names == {"amr_rt_tol", "z_noise_cent", "tau_mean_fac",
                     "packet_width_z", "amr_ion_ahi", "vis_cap_nu",
                     "ipot_fac_tol"}, (stmts, sorted(names))


# --------------------------------------------------------------------------
# The resolution census (rule R2, issue #301): keys resolved OFF their own
# common must register the value in force with param_echo_set.
# --------------------------------------------------------------------------
OFF_COMMON = "off_common"

# `call param_echo_set( 'key', ... )` -- the one registration site shape.
_ECHO_SET = re.compile(r"param_echo_set\(\s*'([A-Za-z_]\w*)'")


def _echo_registered():
    """{label: sorted(files)} for every param_echo_set registration."""
    out = {}
    for path in sorted(src_tree.sources()):
        base = os.path.basename(path)
        if base == "param_echo.f":          # the register itself, not a site
            continue
        for stmt in _statements(path):
            for m in _ECHO_SET.finditer(stmt):
                out.setdefault(m.group(1), set()).add(base)
    return {k: sorted(v) for k, v in out.items()}


def _resolution_classes():
    with open(ENRICH) as fh:
        enr = json.load(fh)["enrichment"]
    return {k: v["resolved"] for k, v in enr.items() if "resolved" in v}


@needs_src
def test_the_resolution_census_is_not_vacuous():
    reg = _echo_registered()
    assert reg, "no param_echo_set registration in any solver source"
    assert "vis_cap_nu" in reg, reg


@needs_src
def test_every_off_common_key_registers_its_resolved_value():
    """Direction 1: a key declared resolved off its own common must appear
    at a param_echo_set site, or its value in force reaches neither
    params.out nor the checkpoint header."""
    cls = _resolution_classes()
    reg = _echo_registered()
    missing = sorted(k for k, v in cls.items()
                     if v == OFF_COMMON and k not in reg)
    assert not missing, (
        "keys classified %r with no param_echo_set( '<key>' registration in "
        "a solver source: %s" % (OFF_COMMON, missing))


@needs_src
def test_every_registered_key_is_classified_off_common():
    """Direction 2: a new param_echo_set site is a new member of the class,
    so it must be declared -- which is what makes the class countable
    instead of a prose list that a landing can silently extend."""
    cls = _resolution_classes()
    reg = _echo_registered()
    undeclared = sorted(k for k in reg if cls.get(k) != OFF_COMMON)
    assert not undeclared, (
        "param_echo_set registers %s, which carry no \"resolved\": %r field "
        "in _enrichment.json (add it, with the reason the value cannot live "
        "in the key's own common): %s"
        % (undeclared, OFF_COMMON, {k: reg[k] for k in undeclared}))


def test_the_resolution_classes_are_known_values():
    cls = _resolution_classes()
    assert cls, "no resolution classifications at all"
    bad = sorted(k for k, v in cls.items() if v != OFF_COMMON)
    assert not bad, bad


def test_the_registration_scan_reads_a_real_call(tmp_path):
    """Guard-the-guard: the pattern matches the call as written and not a
    mention of the routine name in prose or a use statement."""
    src = tmp_path / "y.f"
    src.write_text(
        "      use param_echo, only : param_echo_set\n"
        "c     call param_echo_set( 'not_a_site', x )\n"
        "         call param_echo_set( 'w_sza_wrap', sza_wrap_w )\n"
        "      call param_echo_set(\n"
        "     &     'vis_cap_nu', vis_cap_eff )\n")
    names = set()
    for stmt in _statements(str(src)):
        names.update(m.group(1) for m in _ECHO_SET.finditer(stmt))
    assert names == {"w_sza_wrap", "vis_cap_nu"}, names


def test_the_rule_of_record_names_every_classification():
    """parameters.rst (rule R1) must list every classification the census
    accepts, so the rule and the gate cannot disagree on the vocabulary."""
    p = os.path.join(ROOT, "doc", "source", "developer", "parameters.rst")
    if not os.path.isfile(p):
        pytest.skip("doc/ absent")
    text = open(p).read()
    missing = [c for c in ALLOWED if "``%s``" % c not in text]
    assert not missing, "parameters.rst does not name: %s" % missing
