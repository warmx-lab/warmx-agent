"""The audience tier every deck key declares, and the completeness rules that
keep it honest.

Expectation column = the architecture this landing states (issue #281 and the
parameter-architecture page): each label in the solver input table belongs to
exactly ONE tier, declared beside its prose in ``scripts/_enrichment.json``
because ``set_labels.f`` is column-72 saturated and the solver has no consumer
for the tier.  The tier is what the catalog orders by, what the annotated
template sections by, what ``gen_deck`` reports when a case spec names one, and
what ``validate_deck`` notes when a deck sets one:

  * ``user``     -- expresses the case (geometry, physics selection, forcing,
                    scenario, dates, run control, output selection, and the
                    intent switches of the optional subsystems).
  * ``expert``   -- a numerical, solver, stability or cadence control with a
                    defensible default.
  * ``internal`` -- an implementation choice, a calibrated coefficient, a
                    decomposition detail, an instrument, restart mechanics;
                    an explicit override only.

The refusal arms matter as much as the coverage arm: a label that reaches the
generated artifacts untiered would silently take a tier's behaviour it never
declared, so ``build_schema.build()`` raises instead of defaulting.
"""
import json
import os
import re
import shutil

import pytest

import build_schema as B
import gen_template as GT
import schema_io
import validate_deck as vd


TIERS = {"user", "expert", "internal"}


def _P():
    return schema_io.get_parameters()


# --------------------------------------------------------------------------
# coverage
# --------------------------------------------------------------------------
def test_every_parameter_declares_a_valid_audience():
    bad = {n: rec.get("audience") for n, rec in _P().items()
           if rec.get("audience") not in TIERS}
    assert not bad, bad


def test_the_schema_carries_the_three_tier_definitions():
    legend = schema_io.load_schema()["audience_legend"]
    assert set(legend) == TIERS
    for tier, text in legend.items():
        assert text.strip().endswith("."), tier
        assert len(text.split()) >= 12, tier


def test_every_enrichment_entry_declares_a_valid_audience():
    enrich = json.load(open(B.ENRICH))["enrichment"]
    bad = {n: e.get("audience") for n, e in enrich.items()
           if e.get("audience") not in TIERS}
    assert not bad, bad


def test_each_tier_is_populated():
    got = {}
    for rec in _P().values():
        got[rec["audience"]] = got.get(rec["audience"], 0) + 1
    assert set(got) == TIERS
    assert min(got.values()) > 0


# --------------------------------------------------------------------------
# the census pin (issue #308)
# --------------------------------------------------------------------------
# The literal census, written out DELIBERATELY. The artifact comparisons below
# (template and catalog byte-identical to a fresh render) are repaired by
# regeneration, so they cannot report a re-tier to a reviewer; this literal can
# only be repaired by a person editing it, which is the point. Re-tiering a key
# or adding one is legitimate -- update the numbers and the set in the same
# landing that changes _enrichment.json, and say so in the commit message.
EXPECTED_TIER_COUNTS = {"user": 186, "expert": 85, "internal": 27}

EXPECTED_INTERNAL = {
    "f_pencil_ncap",
    "i_amr_budget", "i_amr_ion_hold", "i_amr_static_map",
    "i_hdr_stamp",
    "i_imp_det_sum", "i_iono_anchor_grad", "i_iono_budget",
    "i_iono_ckpt_band",
    "i_pcg_diag",
    "i_iono_ckpt_diag", "i_iono_seed_anchor", "i_iono_wprof",
    "i_ipot_det_sum",
    "i_prof", "i_seam_budget", "iono_toramp_z", "ipot_sig0_min",
    "ipot_sigh_min", "ipot_sigp_min", "n_pencil_zmin", "osc_max", "v_lock_cap",
    "w_amr_ion", "w_pencil_ion", "w_sza_wrap",
    "z_seed_anchor",
}

# The internal tier is pinned by NAME above; user and expert hold the remaining
# keys and were pinned by count alone, which a one-for-one user<->expert swap
# leaves green -- exactly the blindness the census literal was introduced to
# close, since the remaining detectors (the committed catalog and template byte
# comparisons) are repaired by a regeneration. This digest pins the whole
# (name -> audience) map, so any re-tier at all has to be a deliberate edit here.
EXPECTED_AUDIENCE_DIGEST = \
    "5704e29f6204c321a68e9594e1c635e369b810ca53304928290a05a2a43eb742"

_CENSUS_HINT = ("update EXPECTED_TIER_COUNTS / EXPECTED_INTERNAL / "
                "EXPECTED_AUDIENCE_DIGEST in this file deliberately, in the "
                "same landing that edits _enrichment.json, and state the new "
                "census in the commit message")


def _audience_digest():
    import hashlib
    data = ";".join("%s=%s" % (n, r["audience"]) for n, r in sorted(_P().items()))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def test_the_tier_census_matches_the_pinned_literal():
    got = {}
    for rec in _P().values():
        got[rec["audience"]] = got.get(rec["audience"], 0) + 1
    assert got == EXPECTED_TIER_COUNTS, \
        "audience-tier census moved (%s): %s" % (got, _CENSUS_HINT)
    assert sum(got.values()) == len(_P())


def test_the_whole_audience_map_matches_the_pinned_digest():
    """The by-name half for the other keys: a user<->expert swap that leaves
    both totals unchanged moves this digest."""
    got = _audience_digest()
    assert got == EXPECTED_AUDIENCE_DIGEST, (
        "the (label -> audience) map moved (digest %s): %s" % (got, _CENSUS_HINT))


def test_the_audience_digest_moves_on_a_swap(monkeypatch):
    """Guard the guard: the digest is sensitive to a swap that both totals miss."""
    P = dict((n, dict(r)) for n, r in _P().items())
    a = next(n for n, r in sorted(P.items()) if r["audience"] == "user")
    b = next(n for n, r in sorted(P.items()) if r["audience"] == "expert")
    P[a]["audience"], P[b]["audience"] = "expert", "user"
    counts = {}
    for r in P.values():
        counts[r["audience"]] = counts.get(r["audience"], 0) + 1
    assert counts == EXPECTED_TIER_COUNTS          # the totals do NOT notice
    import hashlib
    data = ";".join("%s=%s" % (n, r["audience"]) for n, r in sorted(P.items()))
    assert hashlib.sha256(data.encode("utf-8")).hexdigest() != \
        EXPECTED_AUDIENCE_DIGEST                   # the digest does


def test_the_internal_tier_key_set_matches_the_pinned_literal():
    got = set(n for n, rec in _P().items() if rec["audience"] == "internal")
    added, removed = sorted(got - EXPECTED_INTERNAL), sorted(EXPECTED_INTERNAL - got)
    assert got == EXPECTED_INTERNAL, \
        "internal tier moved (added %s, removed %s): %s" % (added, removed,
                                                            _CENSUS_HINT)
    assert len(EXPECTED_INTERNAL) == EXPECTED_TIER_COUNTS["internal"]


# --------------------------------------------------------------------------
# refusal: an untiered or mis-tiered label must not reach the artifacts
# --------------------------------------------------------------------------
def _enrichment_with(tmp_path, name, mutate):
    doc = json.load(open(B.ENRICH))
    mutate(doc["enrichment"][name])
    path = tmp_path / "_enrichment.json"
    path.write_text(json.dumps(doc))
    return str(path)


def _build_with_enrichment(monkeypatch, path):
    monkeypatch.setattr(B, "ENRICH", path)
    return B.build()


def test_build_refuses_a_label_with_no_audience(tmp_path, monkeypatch):
    path = _enrichment_with(tmp_path, "Nx", lambda e: e.pop("audience"))
    with pytest.raises(SystemExit) as exc:
        _build_with_enrichment(monkeypatch, path)
    assert "Nx" in str(exc.value)


def test_build_refuses_an_unknown_audience_value(tmp_path, monkeypatch):
    path = _enrichment_with(tmp_path, "Nz",
                            lambda e: e.__setitem__("audience", "operator"))
    with pytest.raises(SystemExit) as exc:
        _build_with_enrichment(monkeypatch, path)
    msg = str(exc.value)
    assert "Nz" in msg and "operator" in msg


def test_build_is_green_on_the_committed_enrichment():
    schema, _missing = B.build()
    assert len(schema["parameters"]) == schema["meta"]["label_count"]


# --------------------------------------------------------------------------
# families: no parameter may fall outside the presentation grouping
# --------------------------------------------------------------------------
def test_families_cover_every_parameter():
    assert GT.uncategorized(_P()) == []


def test_no_parameter_is_listed_by_two_families():
    seen, dup = {}, []
    for title, names in GT.FAMILIES:
        for n in names:
            if n in seen:
                dup.append((n, seen[n], title))
            seen[n] = title
    assert not dup, dup


def test_families_name_no_parameter_the_solver_does_not_carry():
    P = _P()
    stray = [n for title, names in GT.FAMILIES for n in names if n not in P]
    assert not stray, stray


def test_the_ionosphere_family_intro_renders():
    """The intro key and the family title must be the same string, or the
    catalog silently drops the block (it was orphaned before this landing)."""
    S = schema_io.load_schema()
    titles = {t for t, _n in GT.FAMILIES}
    for key in S["family_intros"]:
        assert key in titles, key
    assert "IONOSPHERE MODULE (optional; requires i_ionosphere>=1)" in titles


TIER_RANK = {"user": 0, "expert": 1, "internal": 2}


def test_the_families_literal_is_tier_ordered():
    """The FAMILIES literal itself must list a family's names in tier order.

    ``by_tier`` regroups whatever names it is given, so an assertion on its
    return value cannot fail -- the predecessor test compared that return
    value with its own sorted copy, and passed even on a deliberately
    scrambled family.  The literal is the ONE place the record order is
    authored: the template, the catalog and every generated deck render a
    family through ``by_tier``, so a literal that only becomes tier-ordered
    after the regrouping shows its own reader an order no artifact carries,
    and a new key filed "after" a neighbour can land in a different place
    than the author intended.  Asserting the literal keeps the authored
    order and the rendered order the same one.
    """
    P = _P()
    bad = []
    for title, names in GT.FAMILIES:
        ranks = [TIER_RANK[P[n]["audience"]] for n in names if n in P]
        if ranks != sorted(ranks):
            bad.append((title, [(n, P[n]["audience"])
                                for n in names if n in P]))
    assert not bad, bad


def test_by_tier_preserves_the_family_order_inside_each_tier():
    """The regrouping is a stable partition, not a re-sort: with the literal
    tier-ordered, ``by_tier`` must return the names in exactly the literal's
    own sequence, so the template cannot drift from the deck."""
    P = _P()
    for title, names in GT.FAMILIES:
        emitted = [n for _t, _h, group in GT.by_tier(P, names) for n in group]
        assert emitted == [n for n in names if n in P], title


# --------------------------------------------------------------------------
# the informational note channel
# --------------------------------------------------------------------------
def test_notes_for_lists_the_internal_keys_a_deck_sets():
    notes = vd.notes_for({"Nx": "10", "i_prof": "1", "w_pencil_ion": "10",
                          "n_steps": "5"})
    assert len(notes) == 1
    assert "internal-tier keys set explicitly" in notes[0]
    assert "i_prof" in notes[0] and "w_pencil_ion" in notes[0]
    assert "Nx" not in notes[0] and "n_steps" not in notes[0]


def test_notes_for_is_silent_on_a_deck_of_user_keys_only():
    assert vd.notes_for({"Nx": "10", "Ny": "1", "n_steps": "5"}) == []


def test_notes_never_change_the_verdict(tmp_path):
    """A deck that sets an internal key is not thereby invalid or warned."""
    deck = tmp_path / "warmx.inp"
    deck.write_text("i_prof           1\n")
    fail, warn = vd.validate(str(deck))
    assert not [f for f in fail if "i_prof" in f]
    assert not [w for w in warn if "i_prof" in w]
    assert vd.notes_for({"i_prof": "1"})


# --------------------------------------------------------------------------
# the generated artifacts carry the tier structure
# --------------------------------------------------------------------------
CASE_DIR = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
TEMPLATE = os.path.join(CASE_DIR, "warmx_inp.template.annotated")
CATALOG = os.path.normpath(os.path.join(CASE_DIR, "..", "..", "warmx",
                                        "reference",
                                        "warmx-inp-parameters.md"))


@pytest.mark.skipif(not os.path.isfile(TEMPLATE), reason="template absent")
def test_template_carries_the_tier_sections():
    text = open(TEMPLATE).read()
    assert "# expert controls:" in text
    assert "# internal controls (override only):" in text
    assert "audience tiers" in text
    assert "OTHER (uncategorized)" not in text


_TIER_OF_HEAD = {"# expert controls:": "expert",
                 "# internal controls (override only):": "internal"}


def _template_records():
    """[(family, tier, keyword)] read out of the RENDERED template.

    The heading a record sits under is what a deck author actually reads, so
    the tier grouping is asserted on the emitted file rather than on the
    emitter's own intermediate.  A family block opens at its '# --- TITLE ---'
    line in the user tier and switches tier at each heading line; a record
    emitted as a comment (the schema-forbidden class) is still a record.  The
    legend and the '#   ' continuation lines are not records: their first
    field is never a schema label.
    """
    P = _P()
    out, fam, tier = [], None, "user"
    for line in open(TEMPLATE).read().split("\n"):
        if line.startswith("# --- "):
            fam, tier = line[6:].rsplit(" ---", 1)[0], "user"
            continue
        if fam is None:
            continue
        if line in _TIER_OF_HEAD:
            tier = _TIER_OF_HEAD[line]
            continue
        body = line[2:] if line.startswith("# ") else line
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s+\S", body)
        if m and m.group(1) in P:
            out.append((fam, tier, m.group(1)))
    return out


@pytest.mark.skipif(not os.path.isfile(TEMPLATE), reason="template absent")
def test_the_rendered_template_files_every_record_under_its_own_tier():
    """Each record of the rendered template must sit under the heading its
    own declared tier names: the user records before the first heading, the
    expert records under '# expert controls:', the internal ones under
    '# internal controls (override only):'.

    The scan is guarded against reading nothing -- it must recover every
    schema label exactly once -- so a parser that stopped matching would fail
    rather than pass vacuously.
    """
    P = _P()
    recs = _template_records()
    assert len(recs) == len(P), (len(recs), len(P))
    assert len({n for _f, _t, n in recs}) == len(P)
    assert {t for _f, t, _n in recs} == TIERS
    bad = [(fam, name, tier, P[name]["audience"])
           for fam, tier, name in recs if tier != P[name]["audience"]]
    assert not bad, bad


@pytest.mark.skipif(not os.path.isfile(TEMPLATE), reason="template absent")
def test_each_rendered_family_block_runs_the_tiers_in_reading_order():
    """One block per family, its records in the tier reading order -- a second
    '# expert controls:' inside a family, or an internal heading before the
    expert one, would break the copy-from-the-top reading the block invites."""
    seq = {}
    for fam, tier, _n in _template_records():
        seq.setdefault(fam, []).append(TIER_RANK[tier])
    assert len(seq) == len(GT.FAMILIES), sorted(seq)
    for fam, ranks in seq.items():
        assert ranks == sorted(ranks), fam
    text = open(TEMPLATE).read().split("\n")
    for head in _TIER_OF_HEAD:
        per_fam = {}
        cur = None
        for line in text:
            if line.startswith("# --- "):
                cur = line
            elif line == head and cur is not None:
                per_fam[cur] = per_fam.get(cur, 0) + 1
        assert not [f for f, c in per_fam.items() if c > 1], (head, per_fam)


@pytest.mark.skipif(not os.path.isfile(CATALOG), reason="catalog absent")
def test_catalog_carries_the_tier_legend_and_the_internal_index():
    text = open(CATALOG).read()
    assert "## Audience tiers" in text
    assert "## Internal controls (override only)" in text
    assert "| parameter | type | default | req | audience |" in text
    assert "\n### Other\n" not in text
    internal = sorted(n for n, rec in _P().items()
                      if rec["audience"] == "internal")
    index = text.split("## Internal controls (override only)", 1)[1]
    for n in internal:
        assert "| `%s` |" % n in index, n


# --------------------------------------------------------------------------
# tier consistency: a rule that binds two keys together must tier them alike
# --------------------------------------------------------------------------
def _rule_groups():
    """Every required_logic group whose members are alternative spellings of
    one decision: the mutually exclusive pairs and the one-of families."""
    rl = schema_io.load_schema()["required_logic"]
    out = []
    for key in ("mutually_exclusive", "at_least_one_of", "exactly_one_of"):
        for grp in rl.get(key, []):
            labels = grp.get("group", grp) if isinstance(grp, dict) else grp
            if isinstance(labels, (list, tuple)) and len(labels) > 1:
                out.append((key, list(labels)))
    return out


def test_the_rule_group_scan_is_not_vacuous():
    """Guard the guard: the scan reads required_logic's own key name, so a
    schema rename would silently empty it and the homogeneity arm below would
    pass on nothing."""
    groups = _rule_groups()
    assert len(groups) >= 10, groups
    assert ["n_skip_b", "t_skip_b"] in [g for _k, g in groups]


def test_every_rule_group_is_tier_homogeneous():
    """Two spellings of ONE decision must carry ONE tier.

    A split group renders its halves in different sections of the template and
    different row groups of the catalog, so a reader is told that the time form
    of a cadence is an expert control while its exclusive twin is a user key.
    The scan is the only feedback loop the tier has: it has no run-time
    consumer, so nothing else can observe the drift."""
    P = _P()
    bad = []
    for key, labels in _rule_groups():
        tiers = {P[n]["audience"] for n in labels if n in P}
        if len(tiers) > 1:
            bad.append((key, labels, sorted(tiers)))
    assert not bad, bad


def test_the_output_cadence_pairs_share_a_family_and_a_tier():
    """The six n_skip_*/t_skip_* pairs are one decision each, spelled in steps
    or in seconds."""
    P = _P()
    for stem in ("h", "v", "s", "t", "b"):
        n, t = "n_skip_%s" % stem, "t_skip_%s" % stem
        assert GT.family_of(n) == GT.family_of(t), stem
        assert P[n]["audience"] == P[t]["audience"] == "user", stem


def test_the_layout_pins_share_a_tier():
    """n_pencil_y, n_pencil_z and i_decomp express the SAME decomposition
    decision (set_pencil_dims filters the factorization on the two pin keys
    symmetrically), so the tier must not depend on which one a deck spells."""
    P = _P()
    tiers = {n: P[n]["audience"]
             for n in ("n_pencil_y", "n_pencil_z", "i_decomp")}
    assert len(set(tiers.values())) == 1, tiers


# --------------------------------------------------------------------------
# the ionosphere sub-families state their gate and carry an intro
# --------------------------------------------------------------------------
def test_every_ionosphere_family_states_its_gate_and_renders_an_intro():
    intros = schema_io.load_schema()["family_intros"]
    iono = [t for t, _n in GT.FAMILIES if t.startswith("IONOSPHERE")]
    assert len(iono) == 4, iono
    for title in iono:
        assert "requires i_ionosphere>=1" in title, title
        assert title in intros, title


# --------------------------------------------------------------------------
# the two hand-run artifacts must match a fresh render
# --------------------------------------------------------------------------
def _render(monkeypatch, tmp_path, module, name):
    out = tmp_path / name
    monkeypatch.setattr(module, "OUT", str(out))
    module.main()
    return out.read_text()


@pytest.mark.skipif(not os.path.isfile(TEMPLATE), reason="template absent")
def test_the_committed_template_matches_a_fresh_render(tmp_path, monkeypatch):
    """`build_schema.py --check` covers the schema and its JSON mirrors but
    neither generated artifact, so an audience or family edit could leave both
    stale while the gate stayed green (the template has been missed twice).
    This is the same byte contract, for the two files a human regenerates."""
    import gen_template
    got = _render(monkeypatch, tmp_path, gen_template, "template.out")
    assert got == open(TEMPLATE).read(), (
        "warmx_inp.template.annotated is stale -- re-run "
        "scripts/gen_template.py")


@pytest.mark.skipif(not os.path.isfile(CATALOG), reason="catalog absent")
def test_the_committed_catalog_matches_a_fresh_render(tmp_path, monkeypatch):
    import gen_catalog
    got = _render(monkeypatch, tmp_path, gen_catalog, "catalog.out")
    assert got == open(CATALOG).read(), (
        "warmx-inp-parameters.md is stale -- re-run scripts/gen_catalog.py")


# --------------------------------------------------------------------------
# a generated reference must not print a record its own validator refuses
# --------------------------------------------------------------------------
@pytest.mark.skipif(not os.path.isfile(TEMPLATE), reason="template absent")
def test_the_template_prints_no_record_the_schema_forbids():
    """The template is a reference, but it is also the per-family record source
    a deck author copies from.  A presence rule whose guard holds at the shown
    defaults makes its record a trap, so gen_template renders such a record
    COMMENTED -- and the validator's own fail list is the check."""
    fail, _warn = vd.validate(TEMPLATE)
    assert not [f for f in fail if f.startswith("forbidden:")], fail


@pytest.mark.skipif(not os.path.isfile(TEMPLATE), reason="template absent")
def test_the_guarded_record_is_present_but_commented():
    text = open(TEMPLATE).read()
    guarded = GT.forbidden_at_defaults(schema_io.load_schema(), _P())
    assert "w_pencil_ion" in guarded, sorted(guarded)
    for n in guarded:
        assert "\n# %-16s" % n in text, n          # rendered, as a comment
        assert "\n%s " % n not in text, n          # and never as a live record
