"""The internal-tier feedback loop: every internal-tier record a SHIPPED deck
carries must be explained somewhere a reader can find (issue #308).

An internal-tier key is an implementation choice, a calibrated coefficient, a
decomposition detail or a reproducibility instrument whose DEFAULT is the
certified value (doc/source/developer/parameters.rst, audience tiers). A deck
that sets one is therefore departing from a certified default, and until this
landing nothing connected such a record to a recorded reason: two of the ALO2D
suite's internal keys had no stated reason anywhere in the repository.

Two channels, one per authoring path, both gated here:

  * a deck WITH a sibling case-spec -- the case record's top-level
    ``internal_overrides`` block {label: rationale}. ``spec_check.py`` audits it
    both ways at intake and ``gen_deck.py`` refuses a spec that names an
    internal key with no rationale, then emits the rationale as that record's
    inline comment, so the reason lands in the deck where its reader is.
  * a deck WITHOUT a case-spec (a hand-authored example) -- the record's own
    inline comment, which must be an AUTHORED one. The generic alternative is
    computable exactly, by re-running ``gen_template.deck_record`` on the
    schema description, so this arm compares against that rather than against a
    substring and cannot be satisfied by a prose edit in ``_enrichment.json``.

The last test is the guard-the-guard arm: both channels are driven against a
synthetic violating fixture, so a parser regression that stopped finding
internal records could not leave the suite green.
"""
import json
import os
import re
import subprocess
import sys

import pytest

import gen_deck
import gen_template as GT
import schema_io
import validate_deck as vd
from conftest import example_decks

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
SKILL = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
SPEC_CHECK = os.path.join(SKILL, "warmx", "scripts", "spec_check.py")

DECKS = example_decks()
pytestmark = pytest.mark.skipif(not DECKS, reason="the example tree is absent")


def _records(deck):
    """[(keyword, value, comment)] for the plain records of a deck, honouring the
    reader's rules: '#' comments in column 1, a blank line ending the scan."""
    out = []
    with open(deck) as f:
        for raw in f:
            line = raw.rstrip("\n")
            if line.strip() == "":
                break
            if line.startswith("#"):
                continue
            body, _sep, comment = line.partition("#")
            toks = re.split(r"[ \t,\r]+", body.strip())
            if len(toks) >= 2:
                out.append((toks[0], toks[1], comment.strip()))
    return out


def _internal_records(deck):
    P = schema_io.get_parameters()
    return [(k, v, c) for k, v, c in _records(deck)
            if P.get(vd.base_name(k), {}).get("audience") == "internal"]


def _flat(spec):
    """The spec's warmx.inp values, the shape gen_deck.load_spec builds."""
    out = {}
    for k, v in (spec.get("physical_decisions") or {}).items():
        out[k] = v.get("value") if isinstance(v, dict) else v
    for k, v in (spec.get("mechanical_params") or {}).items():
        if k != "provenance":
            out[k] = v
    return out


def _posture_supplied(spec):
    """{flag: package} the case model supplies for this spec's own selection."""
    import model_io
    overlay, _errs = model_io.resolve(spec.get("excitation"),
                                      spec.get("background"), _flat(spec),
                                      packages=spec.get("packages"), notes=[])
    return overlay


def _sibling_spec(deck):
    """The case record a deck is generated from: case-spec_<v>.json beside a
    second deck warmx_<v>.inp of the case (IonoTID's warmx_zonal.inp and
    warmx_2w.inp), case-spec.json beside warmx.inp."""
    d, base = os.path.split(deck)
    m = re.match(r"warmx_(\w+)\.inp$", base)
    if m:
        p = os.path.join(d, "case-spec_%s.json" % m.group(1))
        if os.path.isfile(p):
            return p
    p = os.path.join(d, "case-spec.json")
    return p if os.path.isfile(p) else None


def _case_shaped(spec_path):
    raw = json.load(open(spec_path))
    return "physical_decisions" in raw or "mechanical_params" in raw


WITH_SPEC = [(n, d) for n, d, _m in DECKS if _sibling_spec(d)]
NO_SPEC = [(n, d) for n, d, _m in DECKS if not _sibling_spec(d)]
# The spec-backed case the violating-fixture arms below mutate: a generated
# production deck that states internal-tier keys with their rationales (a
# missing deck fails those arms instead of moving them to another case).
FIXTURE_CASE = os.path.join(SKILL, "examples", "NZ2D", "W3_20250625", "OneWay")


# --------------------------------------------------------------------------
# anti-vacuity: the scan must actually find the corpus it claims to police
# --------------------------------------------------------------------------
def test_the_internal_record_population_is_not_empty():
    """A parser that found nothing would make every arm below vacuous. The
    committed corpus holds internal-tier records on decks of both channels
    (the NZ2D and NZ3D cases with seven to ten each, the zoned and
    ionosphere examples with two); the assertion is a floor, so adding an
    example does not fail it."""
    hits = [(n, k) for n, d, _m in DECKS for k, _v, _c in _internal_records(d)]
    decks = {n for n, _k in hits}
    assert len(hits) >= 25, hits
    assert len(decks) >= 2, decks
    assert WITH_SPEC and NO_SPEC
    # each channel must have at least one deck to police, or its arm is vacuous
    assert any(_internal_records(d) for _n, d in WITH_SPEC)
    assert any(_internal_records(d) for _n, d in NO_SPEC)


# --------------------------------------------------------------------------
# channel 1: a deck with a case spec -- internal_overrides
# --------------------------------------------------------------------------
@pytest.mark.parametrize("name,deck", WITH_SPEC, ids=[n for n, _d in WITH_SPEC])
def test_a_spec_backed_deck_has_a_case_shaped_sibling(name, deck):
    """The partition below keys on the mere EXISTENCE of case-spec.json, while
    the rationale requirement applies to a CASE RECORD only. A flat parameter
    dict carrying that filename would land here, where every internal record is
    exempted for want of a `stated` set, and never reach the spec-less arm --
    both channels silent on one deck. Refuse that shape outright."""
    assert _case_shaped(_sibling_spec(deck)), (
        "%s: case-spec.json is a flat parameter dict, so neither internal-tier "
        "channel polices this deck -- write it as a case record "
        "(physical_decisions / mechanical_params) or drop the sibling" % name)


@pytest.mark.parametrize("name,deck", WITH_SPEC, ids=[n for n, _d in WITH_SPEC])
def test_a_spec_backed_deck_explains_every_internal_record(name, deck):
    spec = json.load(open(_sibling_spec(deck)))
    ov = spec.get("internal_overrides") or {}
    P = schema_io.get_parameters()
    stated = set(spec.get("physical_decisions", {})) | set(
        k for k in spec.get("mechanical_params", {}) if k != "provenance")
    req = gen_deck.required_set(_flat(spec))
    posture = set(_posture_supplied(spec))
    for k, _v, _c in _internal_records(deck):
        bn = vd.base_name(k)
        if bn not in stated:
            # Not an override the case record makes: it is either supplied by a
            # posture the spec names (the posture's certifying record is its
            # reason, and the run gate checks it by that name) or REQUIRED under
            # the deck's own flags (a required record is not an override at all).
            # Both are positive tests, so the exemption cannot quietly widen.
            assert bn in posture or bn in req, (
                "%s: internal record %s is neither stated by the spec, nor "
                "supplied by a posture it names, nor required under its own "
                "flags -- it is an unexplained override" % (name, k))
            continue
        assert bn in ov, "%s: internal record %s has no internal_overrides entry" % (name, k)
        assert ov[bn].strip(), (name, k)


@pytest.mark.parametrize("name,deck", WITH_SPEC, ids=[n for n, _d in WITH_SPEC])
def test_the_rationale_reaches_the_deck_record(name, deck):
    """The reason is emitted as the record's inline comment, so a reader of the
    DECK sees it. Compared through the same clamp-safe emitter the generator
    uses, so a rationale longer than the record budget still matches."""
    spec = json.load(open(_sibling_spec(deck)))
    ov = spec.get("internal_overrides") or {}
    if not ov:
        pytest.skip("this case sets no internal-tier key")
    seen = 0
    for k, v, c in _internal_records(deck):
        bn = vd.base_name(k)
        if bn not in ov:
            continue
        line, _rest = GT.deck_record(k, v, ov[bn], None)
        _kw, _sep, want = line.partition("#")
        assert c == want.strip(), (name, k, c, want.strip())
        seen += 1
    assert seen == len(ov), (name, seen, sorted(ov))


# --------------------------------------------------------------------------
# channel 2: a deck without a case spec -- an AUTHORED inline comment
# --------------------------------------------------------------------------
def _generic_comment(key, value):
    """The comment the generator would emit with no rationale: the schema's own
    purpose statement through the shared clamp-safe emitter."""
    rec = schema_io.get_parameters().get(vd.base_name(key), {})
    line, _rest = GT.deck_record(key, value, rec.get("description", ""),
                                 rec.get("units"))
    _kw, _sep, comment = line.partition("#")
    return comment.strip()


@pytest.mark.parametrize("name,deck", NO_SPEC, ids=[n for n, _d in NO_SPEC])
def test_a_spec_less_deck_carries_an_authored_comment_on_every_internal_record(
        name, deck):
    """No case record exists for these decks, so the record's own comment is the
    reason. It must DIFFER from the generic schema text -- an exact comparison,
    not a substring test, so a prose edit in _enrichment.json can neither satisfy
    nor break the arm by accident."""
    for k, v, c in _internal_records(deck):
        assert c, "%s: internal record %s carries no inline comment" % (name, k)
        generic = _generic_comment(k, v)
        # a [REQ] tag may precede the text; compare the text itself
        text = c[len("[REQ]"):].strip() if c.startswith("[REQ]") else c
        assert text != generic, (
            "%s: internal record %s carries the generic schema purpose; state "
            "why this deck overrides the certified default" % (name, k))


# --------------------------------------------------------------------------
# guard the guard: the arms above fail on a deliberately violating fixture
# --------------------------------------------------------------------------
def _run(script, *args):
    p = subprocess.run([sys.executable, script] + [str(a) for a in args],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    return p.returncode, p.stdout


def test_the_rationale_gates_fail_on_a_violating_fixture(tmp_path):
    """A synthetic spec whose internal key has no rationale must be refused by
    BOTH gates -- the intake gate (spec_check) and the generator -- and the
    spec-less arm must reject a generic comment. Without this the three arms
    above could pass because the parser found nothing to check."""
    src = FIXTURE_CASE
    spec = json.load(open(os.path.join(src, "case-spec.json")))
    victim = sorted(spec.get("internal_overrides") or {})
    assert victim, "the fixture case sets no internal-tier key"
    spec["internal_overrides"].pop(victim[0])
    p = tmp_path / "case-spec.json"
    p.write_text(json.dumps(spec, indent=2))

    rc, out = _run(SPEC_CHECK, p)
    assert rc == 1 and victim[0] in out and "NOT READY" in out, out

    out_deck = tmp_path / "warmx.inp"
    rc, gen = _run(os.path.join(SCRIPTS, "gen_deck.py"), p, "-o", out_deck)
    assert rc == 3, gen
    assert victim[0] in gen and "internal_overrides" in gen, gen
    assert not out_deck.exists()

    # and the spec-less arm rejects a record carrying the generic schema text
    key, value = "i_hdr_stamp", "2"
    assert _generic_comment(key, value) != ""
    fixture = tmp_path / "generic.inp"
    fixture.write_text("%s %s # %s\n" % (key, value, _generic_comment(key, value)))
    recs = _internal_records(str(fixture))
    assert recs and recs[0][2] == _generic_comment(key, value)


def test_the_stale_entry_direction_is_gated(tmp_path):
    """Direction (b): an internal_overrides entry naming a key the spec does not
    set, or one that is not internal-tier, is refused by the generator too."""
    src = FIXTURE_CASE
    spec = json.load(open(os.path.join(src, "case-spec.json")))
    # i_seam_budget is internal-tier and no shipped spec sets it, which is what
    # makes it the stale-entry vehicle (the W3 window specs DO set i_prof, the
    # per-phase profiler).
    spec["internal_overrides"]["i_seam_budget"] = "not set by this case"
    p = tmp_path / "case-spec.json"
    p.write_text(json.dumps(spec, indent=2))
    rc, gen = _run(os.path.join(SCRIPTS, "gen_deck.py"), p, "-o", tmp_path / "w.inp")
    assert rc == 3, gen
    assert "i_seam_budget" in gen, gen


def test_the_audit_helper_accepts_the_shipped_records():
    """The helper the generator and the intake gate share -- spec_check imports
    gen_deck.internal_override_findings rather than re-coding the policy --
    reports NO error on every shipped spec: the positive control for the refusal
    arms above."""
    P = schema_io.get_parameters()
    for _name, deck in WITH_SPEC:
        spec = json.load(open(_sibling_spec(deck)))
        named = set(spec.get("physical_decisions", {})) | set(
            k for k in spec.get("mechanical_params", {}) if k != "provenance")
        internal = sorted(k for k in named
                          if P.get(vd.base_name(k), {}).get("audience") == "internal")
        errs = gen_deck.internal_override_errors(
            internal, spec.get("internal_overrides") or {}, P, True)
        assert errs == [], (deck, errs)


# --------------------------------------------------------------------------
# ONE implementation of the audit, two renderings (issue #308 review)
# --------------------------------------------------------------------------
def _spec_check_module():
    sys.path.insert(0, os.path.join(SKILL, "warmx", "scripts"))
    import spec_check
    return spec_check


def test_the_intake_gate_imports_the_audit_instead_of_re_coding_it():
    """The generator and the intake gate police one rule on one artifact, so a
    second copy of the placeholder vocabulary, the key-normalization rule or
    either direction is a disagreement waiting to happen. spec_check renders
    gen_deck's findings in its own report words and holds no policy of its own."""
    spec_check = _spec_check_module()
    assert not hasattr(spec_check, "PLACEHOLDER_RATIONALE"), (
        "spec_check carries its own placeholder vocabulary again")
    tools = spec_check._case_setup_tools()
    assert tools, "the case-setup scripts must be importable from the intake gate"
    assert tools[2] is gen_deck.internal_override_findings


def test_both_gates_flag_the_same_keys_on_a_fixture_matrix(tmp_path):
    """The behavioural half of the arm above: every violation shape is reported
    by BOTH gates, naming the same key."""
    src = FIXTURE_CASE
    base = json.load(open(os.path.join(src, "case-spec.json")))
    victim = sorted(base["internal_overrides"])[0]
    matrix = [
        ("missing", lambda s: s["internal_overrides"].pop(victim), victim),
        ("placeholder", lambda s: s["internal_overrides"].update({victim: "TBD"}),
         victim),
        ("not_set",
         lambda s: s["internal_overrides"].update({"i_seam_budget": "x"}),
         "i_seam_budget"),
        ("not_internal", lambda s: s["internal_overrides"].update({"cfl0": "x"}),
         "cfl0"),
    ]
    P = schema_io.get_parameters()
    for label, mutate, key in matrix:
        spec = json.loads(json.dumps(base))
        mutate(spec)
        p = tmp_path / ("case-spec-%s.json" % label)
        p.write_text(json.dumps(spec, indent=2))
        rc, out = _run(_spec_check_module().__file__.replace(".pyc", ".py"), p)
        assert rc == 1 and key in out, (label, out)
        named = sorted(k for k in (set(spec.get("physical_decisions", {}))
                                   | set(k for k in spec.get("mechanical_params", {})
                                         if k != "provenance"))
                       if P.get(vd.base_name(k), {}).get("audience") == "internal")
        errs = gen_deck.internal_override_errors(
            named, spec["internal_overrides"], P, True, _flat(spec))
        assert any(key in e for e in errs), (label, errs)


def test_the_audit_classifies_an_indexed_key_through_its_base_record():
    """Both gates normalize with vd.base_name, so `slc_field1` classifies exactly
    as `slc_field` does. A raw-key lookup would make the generator demand a
    rationale the intake gate never asks for (and the reverse) the day an
    internal-tier key becomes an array."""
    assert vd.base_name("slc_field1") == "slc_field"
    fake = {"slc_field": {"audience": "internal"}}
    got = gen_deck.internal_override_findings([], {"slc_field1": "why"}, fake)
    assert [(k, n) for k, n, _r, _d in got] == [("not_set", "slc_field1")], got


# --------------------------------------------------------------------------
# the rationale is per CASE, and it is never truncated
# --------------------------------------------------------------------------
def _deck_flag(deck, name):
    for k, v, _c in _records(deck):
        if k == name:
            return v
    return None


def test_no_rationale_is_shared_across_cases_whose_key_arming_differs():
    """A copied rationale reproduces the failure the channel was built against:
    it describes at most one of the cases it is pasted into. The discriminator
    used here is the ionosphere: a key that is INERT on a neutral deck and live
    on a coupled one cannot carry one reason on both."""
    rows = []
    for name, deck in WITH_SPEC:
        spec = json.load(open(_sibling_spec(deck)))
        live = float(_deck_flag(deck, "i_ionosphere") or 0) >= 1
        for k, r in (spec.get("internal_overrides") or {}).items():
            rows.append((k, live, r.strip(), name))
    assert rows, "no shipped spec carries an internal_overrides block"
    bad = [(k, a, b) for i, (k, l1, r1, a) in enumerate(rows)
           for _k2, l2, r2, b in rows[i + 1:]
           if _k2 == k and r1 == r2 and l1 != l2]
    assert not bad, (
        "identical internal_overrides rationale on cases whose ionosphere "
        "differs (the key is inert on one of them): %s" % bad)


def test_an_over_budget_rationale_is_carried_on_a_continuation_line(tmp_path):
    """A rationale is AUTHOR text: when it does not fit the reader's record
    buffers the remainder goes on the following column-1 '#' line, exactly as
    deck_annotate does for an author comment. Without this the operative clause
    is dropped at a clause boundary and no gate sees it."""
    import deck_annotate
    assert gen_deck.CONT_MARK == deck_annotate.CONT_MARK

    src = FIXTURE_CASE
    spec = json.load(open(os.path.join(src, "case-spec.json")))
    key = sorted(spec["internal_overrides"])[0]
    long_reason = (
        "Pinned for this case because the certified default was measured on a "
        "different vehicle class, and the operative clause of the reason is "
        "written at the very end so that a clamp that dropped it would be "
        "visible: the branch leg must reproduce its trunk byte for byte.")
    line, rest = GT.deck_record(key, "1", long_reason, None)
    assert rest and line.endswith(GT.CUT_MARK), (line, rest)
    spec["internal_overrides"][key] = long_reason

    d = tmp_path / "case"
    d.mkdir()
    p = os.path.join(os.path.dirname(src), "grid.inp")
    if os.path.isfile(p):
        (d / "grid.inp").write_text(open(p).read())
    (d / "case-spec.json").write_text(json.dumps(spec, indent=2))
    rc, out = _run(os.path.join(SCRIPTS, "gen_deck.py"),
                   d / "case-spec.json", "-o", d / "warmx.inp")
    assert rc == 0, out
    text = (d / "warmx.inp").read_text()
    assert (gen_deck.CONT_MARK + long_reason) in text, text[:400]
    assert long_reason.split()[-1] in text
