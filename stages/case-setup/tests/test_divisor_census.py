"""The reciprocal census (issue #319, doc/source/developer/parameters.rst).

A real-valued deck key a consumer DIVIDES by is a key whose zero -- or whose
negative -- is not a setting but an undefined field, a SIGFPE or a silent
sign inversion.  The arming census (``test_arming_census.py``) enumerates the
neighbouring class, keys whose set_labels.f default is zero and which arm
themselves through a zero comparison; this one enumerates the divisors,
whatever their default, and requires each to be either

``refused``
    check_inputs refuses the zero or non-positive value wherever the key is
    consumed (unconditionally, or scoped to the intent that consumes it), or

``guarded``
    every consumer tests the label, or the intent that selects it, before
    dividing -- so the zero is a documented off or identity state rather than
    an undefined one.

The classification lives in ``_enrichment.json`` as the ``divisor`` field of
the key, beside a one-sentence ``divisor_reason`` grounded in the consumer:
the routine that forms the reciprocal, and the refusal (quoting its ERROR
phrase) or the guard that makes the zero safe.

The census is measured, not asserted: the module joins the fixed-form
continuation lines of every solver source (``check_inputs.f`` and
``set_labels.f`` excluded -- the checks and the table are not consumers),
strips single-quoted literals, and finds every real deck label that stands as the WHOLE operand
immediately after a ``/``, or as the whole argument of ``abs()`` there.  Both directions are gated, so a divisor that
loses its refusal, and a classification whose divisor is gone, fail here.

SCOPE AND ITS TWO DELIBERATE EDGES.

1.  The label must be the whole operand after the slash (``1.0/lambda_x``,
    ``dt/t_iono_ramp``, ``dt/zw_damp_wind``), or the whole argument of
    ``abs()`` there (``/abs( vis )``: the magnitude vanishes exactly when the
    label does).  ``lambda_x/x`` is not a match: the census is about what is
    divided BY, not what is divided; nor is ``/abs( vso - vis )``, whose
    argument is a difference.

2.  A division by a DERIVED variable is outside the census by construction.
    ``background_interp.f`` forms ``1.0/deg2dist_y`` with ``deg2dist_y =
    deg2rad*R_earth``, so the sweep sees ``deg2dist_y``, never ``R_earth``;
    that key is audited by hand with the parenthesised group of point 3,
    but it is not a member here through that site.  Likewise
    ``ramp.f ramp()`` divides by ``t_center``, twice ``t_force``, so
    ``t_force`` is no member: ``check_inputs`` refuses it at or below 0
    wherever the wind ramp reads it (``i_damp_wind 1``).  The census therefore
    bounds the class it can see, and the prose is what carries the rest.

3.  A PARENTHESISED denominator is outside it for the same reason: what
    follows the slash is ``(``, not a label, so ``1.0/( z1_fade - z0g )``
    reports nothing.  Twelve real deck labels stand inside such a group
    on this tree -- ``omega``, ``osc_max``, ``R_earth``, ``R_gas``,
    ``R_grav``, ``tau_mean_fac``, ``tau_open_fac``, ``w_kbg``, ``z0``,
    ``z1_fade``, ``z1_kbg`` and ``z2_kbg`` -- and they
    are audited BY HAND rather than classified by this module (the three
    ``_kbg`` members form the normalization of the background eddy-diffusivity
    profile, issue #408, which vanishes only at the height ordering the
    deck check refuses; ``R_gas`` stands in the closure of the derived
    reference density, ``po/(R_gas*To)``, of ``set_bak_prof.f`` and of the
    gas-law rung of ``atmos_verify.f``, and ``R_grav`` in the geopotential
    of the default gravity law, ``set_atmos.f bak_geopot()``, and in its
    closed form in ``atmos_verify.f``, whose zero the deck check refuses
    below 1e6 m under that law).  Two of them (``osc_max``, ``w_kbg``) are
    census members anyway, through a bare-operand site elsewhere, and their
    ``divisor_reason`` covers both forms.  ``z1_fade`` stands only in the three
    ``1.0/(z1_fade - <bottom node>)`` sites, which the grid_metrics
    resolution of the zero default makes safe.
    ``osc_max`` stands in the detector's closed form of the filter rule's
    verify rung (T13, leg (f)), ``min( ab/( osc_max*sc ), 1.0 )`` in
    acoustic_verify.f fr_cl() (the reader av_frule() contains), with sc
    at least 10; that leg reads the deck's value, and the refusal its
    ``divisor_reason`` quotes (check_inputs, outside (0, 1] on every deck)
    keeps the group from vanishing.  The
    membership of the parenthesised form is pinned in
    ``test_the_parenthesised_denominator_members_are_the_pinned_ones``, so a
    thirteenth is a deliberate edit rather than a silent one.

Both DECLARED EDGES are bounds on what the sweep sees, not claims that the
class is empty there.

The sweep reads every solver source except the two excluded files, which
includes the stand-alone verify and tool programs: ``te_inf`` is a member on
the strength of ``iono_verify.f`` alone (its G4 rung normalizes by the value;
the solver folds it as a Dirichlet datum, never a divisor).  That is
deliberate -- a verify program's reciprocal is as undefined at zero as a
solver's -- and where a member's only site is a tool, its
``divisor_reason`` says so.

Fortran writes ``/`` in three declaration constructs where it is a delimiter
rather than an operator: ``include 'file'``, the block name of a ``common``
statement, and the value list of a ``data`` statement.  Those statements are
skipped.  Without the ``common`` exclusion the first label of every common
block in ``globals.f`` -- ``z0`` today -- enters the census as a phantom
divisor that no routine divides by.
"""
import json
import os
import re

import pytest

import schema_io
import src_tree

HERE = os.path.dirname(os.path.abspath(__file__))
ENRICH = os.path.join(HERE, "..", "scripts", "_enrichment.json")

ALLOWED = ("refused", "guarded")
EXCLUDED_FILES = ("check_inputs.f", "set_labels.f")

# The census as measured on the tree that landed issue #319, written out
# DELIBERATELY.  A new divisor -- a new key, or a new reciprocal formed on an
# existing one -- is a design decision: it needs a refusal in check_inputs or
# a guard at every consumer, a classification in _enrichment.json, and a line
# in this literal, in the same landing.
CENSUS = frozenset({
    "Pr", "amr_ema_tau",
    # issue #407: cl_tke divides the stable-branch rate of the n_les=3
    # closure (tke_state.f, refused at the deck check); ce1_tke is divided
    # by only in tke_verify.f, behind its own ce1_tke > 0 test (guarded)
    "ce1_tke", "cl_tke",
    "iono_toramp_z", "lambda_x", "lambda_y",
    "lambda_z", "osc_max", "packet_width_x", "packet_width_y",
    "packet_width_z", "po", "pr_kbg", "pr_ovmix",
    "pr_smag",
    "ri_smag",
    "t_iono_ramp", "t_iono_spx1",
    "t_iono_spx2", "t_iono_spy1", "t_iono_spy2", "t_spongex1", "t_spongex2",
    "t_spongey1", "t_spongey2", "t_spongez1", "t_spongez2",
    "te_inf",
    "w_iono_spx1", "w_iono_spx2", "w_iono_spy1", "w_iono_spy2", "w_spongex1",
    "w_spongex2", "w_spongey1", "w_spongey2", "w_spongez1", "w_spongez2",
    "w_kbg", "z_noise_width", "zw_damp_wind",
    # atmos_verify.f av_ref_rung() divides by abs( vis ) only where the deck
    # does not state vis, where get_background() has formed it by
    # Sutherland's law at To > 0 (guarded)
    "vis",
})

# The declared edge of the sweep (docstring point 3): the real deck labels
# that stand inside a PARENTHESISED denominator, '/( ... )'.  They are not
# census members -- the sweep is about a label standing as the whole operand
# -- and they are audited by hand; the set is pinned so its growth is a
# deliberate edit and the audit is redone with it.
PAREN_MEMBERS = frozenset({
    "R_earth", "omega", "tau_mean_fac", "tau_open_fac", "z0", "z1_fade",
    # the closure of the derived reference density rho_o = po/(R_gas*To)
    # (set_bak_prof.f set_bak_prof(), and the gas-law rung of
    # atmos_verify.f); a zero R_gas is no runnable deck (every ideal-gas
    # relation of the solver divides by the R_v_gas column).
    "R_gas",
    # the default gravity law of background.neutral: its geopotential
    # gm_earth*z/( R_grav*( R_grav + z ) ) (set_atmos.f bak_geopot()) and
    # its closed form in atmos_verify.f; check_inputs refuses R_grav at or
    # below 1e6 m under that law.
    "R_grav",
    # issue #408: the normalization of the background eddy-diffusivity
    # profile, /( 2.0*tanh( 0.5*(z2_kbg - z1_kbg)/w_kbg ) ) in
    # background_diffusivity.f, vanishes only at z2_kbg = z1_kbg, which
    # check_inputs refuses with i_kbg=1 (z2_kbg must exceed z1_kbg); w_kbg
    # is a census divisor in its own right and is refused at zero.
    "w_kbg", "z1_kbg", "z2_kbg",
    # issue #903: the detector's closed form of the filter rule's verify
    # rung T13 (leg (f)), min( ab/( osc_max*sc ), 1.0 ) in
    # acoustic_verify.f fr_cl(), the reader av_frule() contains; sc >= 10,
    # and the leg reads the deck's osc_max, which check_inputs refuses
    # outside (0, 1] on every deck (a census divisor, classified refused).
    "osc_max",
})

# A label standing as the whole operand right after a division slash, or as
# the whole argument of abs() there (the name abs itself is no operand).
_DIVISOR = re.compile(r"/\s*(?:[Aa][Bb][Ss]\s*\(\s*([A-Za-z_]\w*)\s*\)"
                      r"|(?![Aa][Bb][Ss]\s*\()([A-Za-z_]\w*)\b)")

# The opening of a parenthesised denominator.
_PAREN_DIVISOR = re.compile(r"/\s*\(")

# Any identifier, used to read the labels out of one such group.
_IDENT = re.compile(r"[A-Za-z_]\w*")

# Single-quoted literals are removed before matching: a diagnostic string that
# spells a ratio ('the period is 2*pi/t_force') is prose, not code.
_QUOTED = re.compile(r"'[^']*'")

# The three declaration constructs in which '/' delimits rather than divides.
_DECLARATION = re.compile(r"\s*(?:include|common|data)\b", re.IGNORECASE)


def divisor_names(text):
    """Every name divided BY in one joined statement (empty on a declaration)."""
    stripped = _QUOTED.sub("''", text)
    if _DECLARATION.match(stripped):
        return []
    return [m.group(1) or m.group(2) for m in _DIVISOR.finditer(stripped)]


def paren_denominators(text):
    """The text of every parenthesised denominator '/( ... )' in one joined
    statement, matched to its closing parenthesis (empty on a declaration).

    Formed exactly as divisor_names() forms its own input -- single-quoted
    literals blanked, the three '/'-as-delimiter declaration constructs
    skipped -- so the two readings see the same statements.
    """
    s = _QUOTED.sub("''", text)
    if _DECLARATION.match(s):
        return []
    out = []
    for m in _PAREN_DIVISOR.finditer(s):
        i = m.end() - 1                      # the '(' itself
        depth = 0
        for j in range(i, len(s)):
            if s[j] == "(":
                depth += 1
            elif s[j] == ")":
                depth -= 1
                if depth == 0:
                    out.append(s[i + 1:j])
                    break
    return out


def _paren_hits():
    """{label: sorted(files)} for every real deck label inside a '/( ... )'."""
    reals = _real_labels()
    hits = {}
    for path in sorted(src_tree.sources()):
        base = os.path.basename(path)
        if base in EXCLUDED_FILES:
            continue
        for stmt in _statements(path):
            for group in paren_denominators(stmt):
                for raw in _IDENT.findall(group):
                    name = reals.get(raw.lower())
                    if name:
                        hits.setdefault(name, set()).add(base)
    return {k: sorted(v) for k, v in hits.items()}


def _statements(path):
    """Fixed-form source joined over continuation lines, comments dropped.

    The joiner of test_arming_census.py, reused verbatim so the two censuses
    read the same statements out of the same tree.
    """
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


def _real_labels():
    """{lowercased label: label} over every real deck key, ANY default."""
    P = schema_io.get_parameters()
    return {name.lower(): name
            for name, rec in P.items()
            if str(rec.get("kind", "")).lower() == "real"}


def _divisor_hits():
    """{label: sorted(files)} for every real deck label a solver source
    divides by."""
    reals = _real_labels()
    hits = {}
    for path in sorted(src_tree.sources()):
        base = os.path.basename(path)
        if base in EXCLUDED_FILES:
            continue
        for stmt in _statements(path):
            for raw in divisor_names(stmt):
                name = reals.get(raw.lower())
                if name:
                    hits.setdefault(name, set()).add(base)
    return {k: sorted(v) for k, v in hits.items()}


def _classifications():
    with open(ENRICH) as fh:
        enr = json.load(fh)["enrichment"]
    return {k: v["divisor"] for k, v in enr.items() if "divisor" in v}


def _divisor_reasons():
    with open(ENRICH) as fh:
        enr = json.load(fh)["enrichment"]
    return {k: v.get("divisor_reason") for k, v in enr.items()
            if "divisor" in v}


# The sweep reads every solver source through src_tree, which refuses an
# empty tree; it skips only where no source tree exists (a copy of skill/).
needs_src = pytest.mark.skipif(not src_tree.present(),
                               reason="no solver source tree")


@needs_src
def test_the_census_is_the_pinned_one():
    """The measured population and the literal above must agree, in both
    directions: a new reciprocal on a deck key, or a lost one, is a reviewed
    edit of this file rather than a silent change of the class."""
    hits = frozenset(_divisor_hits())
    assert hits == CENSUS, (
        "the divisor census changed: %s; classify the new member in "
        "_enrichment.json (with its refusal or its guard) and update this "
        "literal deliberately" % sorted(hits ^ CENSUS))


@needs_src
def test_every_divisor_carries_a_classification():
    hits = _divisor_hits()
    cls = _classifications()
    missing = sorted(k for k in hits if k not in cls)
    assert not missing, (
        "real deck labels a consumer divides by with no 'divisor' "
        "classification in _enrichment.json: %s (divisions in %s)"
        % (missing, {k: hits[k] for k in missing}))
    bad = sorted(k for k in hits if cls[k] not in ALLOWED)
    assert not bad, bad


def test_every_classification_names_a_live_divisor():
    cls = _classifications()
    assert cls, "no divisor classifications at all"
    bad = sorted(k for k, v in cls.items() if v not in ALLOWED)
    assert not bad, bad
    if not src_tree.present():
        pytest.skip("no solver source tree")
    hits = _divisor_hits()
    stale = sorted(k for k in cls if k not in hits)
    assert not stale, (
        "divisor classifications whose label is no longer divided by in "
        "a solver source (drop the field or restore the consumer): %s" % stale)


def test_every_classification_states_a_reason():
    """The classification is a claim about the consumer, so it carries the
    claim: a reviewer reads the routine that forms the reciprocal and the
    refusal or guard that makes the zero safe, not a bare label."""
    reasons = _divisor_reasons()
    assert reasons, "no divisor classifications at all"
    missing = sorted(k for k, v in reasons.items()
                     if not (isinstance(v, str) and v.strip()))
    assert not missing, (
        "keys with a 'divisor' classification and no non-empty "
        "'divisor_reason' in _enrichment.json: %s" % missing)


@needs_src
def test_both_classes_are_populated():
    """Neither class may empty out unnoticed: 'refused' is the closure the
    issue #319 landing bought, 'guarded' the documented remainder."""
    cls = _classifications()
    counts = {c: sum(1 for v in cls.values() if v == c) for c in ALLOWED}
    assert min(counts.values()) > 0, counts
    # keys the landing left to their consumers' own guards
    for k in ("amr_ema_tau", "t_iono_ramp"):
        assert cls.get(k) == "guarded", (k, cls.get(k))


def test_the_scan_reads_a_division_and_not_a_declaration(tmp_path):
    """Guard-the-guard: every property the sweep claims, and the three
    constructs it must refuse.

    Each line stands for one property: the comment is dropped; a plain
    ``1.0/label`` counts; an array element ``s/label(m)`` counts; a division
    split over a continuation line is joined and counts; a magnitude
    ``1.0/abs( lambda_y )`` counts, and ``1.0/abs( a - te_inf )``, whose
    argument is not the label alone, reports nothing; ``lambda_x/x``
    reports the DIVISOR ``x`` and not ``lambda_x``, so a label that is
    divided rather than divided by never enters the census; and an
    ``include`` path, a ``common`` block name and a ratio quoted inside a
    diagnostic string report nothing at all.
    """
    src = tmp_path / "x.f"
    src.write_text(
        "c     comment 1.0/te_inf must not count\n"
        "      w_inv = 1.0/w_kbg\n"
        "      fac = s/w_spongex1(m)\n"
        "      h_inv = 2.0/\n"
        "     &        z_noise_width\n"
        "      ratio = lambda_x/x\n"
        "      l_w = 1.0/abs( lambda_y )\n"
        "      d = 1.0/abs( a - te_inf )\n"
        "      include 'mpif.h'\n"
        "      common/static/ z0, z1_fade, dt0\n"
        "      print *, 'the period is 2*pi/t_force'\n")
    names = set()
    for stmt in _statements(str(src)):
        names.update(divisor_names(stmt))
    assert names == {"w_kbg", "w_spongex1", "z_noise_width", "x",
                     "lambda_y"}, (
        sorted(names))


def test_the_derived_divisor_limitation_is_stated():
    """The one thing the sweep cannot see is named in the docstring, so the
    census is read as a bound on a class and not as the whole of it."""
    assert "deg2dist_y" in __doc__
    assert "outside the census by construction" in __doc__


# --------------------------------------------------------------------------
# the declared edge: the parenthesised denominator (docstring point 3)
# --------------------------------------------------------------------------
@needs_src
def test_the_parenthesised_denominator_members_are_the_pinned_ones():
    """The second declared edge is pinned, not merely described.

    The sweep above cannot see a label inside '/( ... )', so those keys are
    audited by hand.  An audit is only worth its literal if the population it
    covered is fixed: this arm measures the population and holds it to
    PAREN_MEMBERS, so a thirteenth member is a deliberate edit that carries
    the audit with it.
    """
    hits = frozenset(_paren_hits())
    assert hits == PAREN_MEMBERS, (
        "the parenthesised-denominator population changed: %s; audit the new "
        "member (does its zero make the denominator vanish, and what refuses "
        "or resolves it?), state the finding in its _enrichment.json entry, "
        "and update PAREN_MEMBERS and the docstring deliberately"
        % sorted(hits ^ PAREN_MEMBERS))


@needs_src
def test_the_two_edges_do_not_overlap_silently():
    """A key can be in BOTH populations -- a bare-operand site somewhere and a
    parenthesised one elsewhere -- and then its classification must cover the
    reciprocal the census found.  The two that are, are named in the
    docstring, so the overlap cannot grow without the prose following it."""
    overlap = frozenset(_divisor_hits()) & PAREN_MEMBERS
    assert overlap == frozenset({"osc_max", "w_kbg"}), sorted(overlap)
    for k in sorted(overlap):
        assert k in __doc__, k


def test_the_paren_reader_matches_its_group_and_not_a_declaration(tmp_path):
    """Guard-the-guard for the second reader: the group is closed at the
    MATCHING parenthesis (a nested call inside it does not end it early), a
    plain '/label' is not one of these, and the same three declaration
    constructs and quoted literals report nothing."""
    src = tmp_path / "y.f"
    src.write_text(
        "      a = 1.0/( z1_fade - z0g )\n"
        "      b = 6.0/( max( z1_kbg, one ) + z0 )\n"
        "      c = 1.0/w_kbg\n"
        "      common/static/ z0, z1_fade, dt0\n"
        "      include 'mpif.h'\n"
        "      print *, 'the ratio is 1.0/( omega - f )'\n")
    groups = []
    for stmt in _statements(str(src)):
        groups.extend(paren_denominators(stmt))
    assert groups == [" z1_fade - z0g ", " max( z1_kbg, one ) + z0 "], groups

