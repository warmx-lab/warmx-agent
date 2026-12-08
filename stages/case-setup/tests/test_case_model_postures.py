"""The case model: schema consistency, composition rules, and the posture pins.

Three things are gated here, all of which previously ran only when someone typed
`python model_io.py` by hand:

1. `validate_model()` -- every flag the model names is a schema label with a legal
   value, every `packages_excludes` row names real packages and labels, and every
   `only_with` / `requires_all` / `exclusion_group` reference resolves. A dangling
   reference DISABLES a guard rather than failing (an unresolvable exclusion_group
   leaves its member alone in a one-member group and the exclusion never fires), so
   the referential checks are exercised against deliberate mutations below.

2. The composition rules of `model_io.resolve` -- the exclusion groups, the two
   requirement words, the routing-level combos, and the conflict refusal that keeps
   a `fixes` bundle from overwriting a value the case spec states.

3. The POSTURE VALUES, pinned against the certifying record's own deck. The
   (flag, value) pairs the postures fix are quoted numbers, and everywhere else in
   `skill/` a quoted source value carries a machine-checked pin (citation_rules.py
   for a citation by name, test_vis_cap_sponge_mirror.py for the solver constants). The
   pin here is the committed NZ2D W3_20250625 TwoWay deck -- the
   two-way case, the arrangement the certified envelope names: if the certified
   envelope is re-measured and `case_model.yaml` is not
   updated with it, the posture and the deck disagree and this suite fails, instead
   of every posture-generated deck silently carrying a superseded value. The
   postures the W3 deck does not exercise (amr_wave_recipe, amr_ion_vote_recipe,
   breaking_wave_closure_2d) are pinned against the values their documented source
   states instead.

The record-side half of the same guarantee -- the registry against the CERTIFYING
RECORD it names, and against every marked prose copy -- is
tests/test_posture_registry.py (issue #310).
"""
import copy
import json
import os
import re
import subprocess
import sys

import pytest

import model_io
import schema_io
import validate_deck as vd
from conftest import EXAMPLES

# The deck the postures are pinned against: the committed NZ2D W3_20250625
# two-way case on the IMEX core (i_dycore 1).
W3 = os.path.join(EXAMPLES, "NZ2D", "W3_20250625")
PIN_DECK = os.path.join(W3, "TwoWay", "warmx.inp")

# The base selection every posture case resolves under (a two-way ionosphere
# deck): the axes are not what is under test here.
BASE = (["terrain"], {"primary": "lattice"}, {"i_ionosphere": 2})


# The certified envelope is a PAIR: iono_two_way_envelope requires_all the
# core-independent iono_two_way_safeguards, so a selection that names the core
# half names the ion-side half too.  The two fix disjoint key sets since issue
# #386, which retired the potential-solve records both halves used to share.
ENVELOPE = ["ionosphere", "iono_two_way_safeguards", "iono_two_way_envelope"]


def _resolve(packages, flags=None, **kw):
    exc, bg, base_flags = BASE
    f = dict(base_flags)
    f.update(flags or {})
    return model_io.resolve(exc, bg, f, packages=packages, **kw)


def _posture_fixes(name):
    """The {flag: value} a packages sub-option fixes -- unconditional fixes AND
    every guarded group's fixes, read from the model."""
    return model_io.posture_fix_set(name)


def _deck_values(path):
    """{keyword: value_token} from a deck, honouring the reader's rules enough for
    the plain 'keyword value' records the pinned flags use ('#' comments in column
    1, a blank line terminating the scan)."""
    vals = {}
    with open(path) as f:
        for raw in f:
            line = raw.rstrip("\n")
            if line.strip() == "":
                break
            if line.startswith("#"):
                continue
            toks = re.split(r"[ \t,\r]+", line.strip())
            if len(toks) >= 2 and not toks[0].startswith("#"):
                vals.setdefault(toks[0], toks[1])
    return vals


# --------------------------------------------------------------------------
# 1. model-vs-schema consistency and referential integrity
# --------------------------------------------------------------------------
def test_model_validates_against_the_schema():
    assert model_io.validate_model() == []


def _with_mutated_model(monkeypatch, mutate):
    """Run validate_model against a MUTATED copy of the model (the real yaml is
    never touched): load_model is memoized, so patch its cache entry."""
    m = copy.deepcopy(model_io.load_model())
    mutate(m)
    monkeypatch.setitem(model_io._MODEL, model_io.DEFAULT_MODEL, m)
    return model_io.validate_model()


def test_validate_model_catches_a_dangling_exclusion_group(monkeypatch):
    """A renamed/mistyped exclusion_group leaves its package alone in a one-member
    group: the exclusion silently stops firing, and list order then decides the
    dynamical core. Refuse the model instead."""
    def mut(m):
        m["axes"]["packages"]["sub_options"]["iono_two_way_envelope"][
            "exclusion_group"] = "dycore_typo"
    errs = _with_mutated_model(monkeypatch, mut)
    assert any("dycore_typo" in e and "exclusions" in e for e in errs), errs


def test_validate_model_catches_a_dangling_only_with(monkeypatch):
    """A mistyped only_with target makes the sub-option permanently unselectable."""
    def mut(m):
        m["axes"]["packages"]["sub_options"]["iono_open_y"]["only_with"] = ["ionospere"]
    errs = _with_mutated_model(monkeypatch, mut)
    assert any("only_with" in e and "ionospere" in e for e in errs), errs


def test_validate_model_catches_a_dangling_requires_all(monkeypatch):
    def mut(m):
        m["axes"]["packages"]["sub_options"]["iono_two_way_envelope"][
            "requires_all"] = ["ionosphere", "iono_two_way_safeguard"]
    errs = _with_mutated_model(monkeypatch, mut)
    assert any("requires_all" in e and "iono_two_way_safeguard" in e for e in errs), errs


def test_validate_model_catches_an_out_of_range_posture_value(monkeypatch):
    """The schema stays the single source of truth for what a value may be."""
    def mut(m):
        m["axes"]["packages"]["sub_options"]["iono_two_way_envelope"][
            "fixes"]["i_dycore"] = 9
    errs = _with_mutated_model(monkeypatch, mut)
    assert any("i_dycore" in e for e in errs), errs


# --------------------------------------------------------------------------
# 2. composition rules (the former model_io.__main__ self-tests)
# --------------------------------------------------------------------------
def test_two_axis_overlay():
    ov, errs = model_io.resolve(["terrain"],
                                {"primary": "lattice", "wind_damping": 1})
    assert errs == []
    assert ov["i_grid"] == 2 and ov["i_backg_flux"] == 1 and ov["i_wave_source"] == 0
    assert ov["i_damp_wind"] == 1


def test_illegal_cell_ic_packet_x_lattice():
    _ov, errs = model_io.resolve(["ic_packet"], "lattice")
    assert any("ILLEGAL cell" in e for e in errs), errs


def test_ic_packet_fixes_the_wave_source():
    ov, errs = model_io.resolve(["ic_packet"], "column")
    assert errs == []
    assert ov["i_wave_source"] == 1
    assert model_io.missing_selectors(["ic_packet"], {}, overlay=ov) == []


def test_ic_packet_and_none_exclude_each_other():
    _ov, errs = model_io.resolve(["ic_packet", "none"], "column")
    assert any("exclusion 'ic'" in e for e in errs), errs


def test_package_options_overlay():
    ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"},
                                {"i_ionosphere": 1},
                                packages=["ionosphere", "imex_krylov",
                                          "amr_static_band"])
    assert errs == []
    for k, v in {"i_dycore": 1, "i_amr": 1,
                 "amr_regrid_int": 0, "i_amr_spinup": 1}.items():
        assert ov[k] == v


def test_dycore_exclusion_group():
    _ov, errs = model_io.resolve(["none"], "column", {},
                                 packages=["explicit", "imex_krylov"])
    assert any("exclusion 'dycore'" in e for e in errs), errs


def test_illegal_two_way_iono_x_amr_x_explicit():
    _ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"},
                                 {"i_ionosphere": 2, "amr_ind": 3},
                                 packages=["ionosphere", "amr_dynamic", "explicit"])
    assert any("ILLEGAL package combo" in e for e in errs), errs


def test_missing_selector_elicitation():
    miss = model_io.missing_selectors([], {}, packages=["ionosphere", "amr_dynamic"])
    assert len(miss) == 2
    assert any("i_ionosphere" in x for x in miss) and any("amr_ind" in x for x in miss)


@pytest.mark.parametrize("name", ["iono_two_way_envelope",
                                  "iono_two_way_safeguards"])
def test_posture_fixes_land_in_the_overlay(name):
    pkgs = list(ENVELOPE)
    if name not in pkgs:
        pkgs.append(name)
    ov, errs = _resolve(pkgs)
    assert errs == []
    for k, v in _posture_fixes(name).items():
        assert ov[k] == v, (name, k, ov.get(k), v)


def test_postures_compose_with_each_other_and_with_a_selector_sub_option():
    ov, errs = _resolve(ENVELOPE + ["iono_band_layout", "iono_open_y"],
                        {"i_iono_bc_y": 1})
    assert errs == []
    want = dict(_posture_fixes("iono_two_way_envelope"))
    want.update(_posture_fixes("iono_two_way_safeguards"))
    want.update(_posture_fixes("iono_band_layout"))
    for k, v in want.items():
        assert ov[k] == v


def test_envelope_is_a_core_selection_and_excludes_another_core():
    """The envelope fixes i_dycore, so it replaces imex_krylov."""
    _ov, errs = _resolve(ENVELOPE + ["imex_krylov"])
    assert any("exclusion 'dycore'" in e for e in errs), errs


def test_envelope_requires_the_ionosphere_package_and_the_safeguards():
    """requires_all (AND) on both: the certified envelope is the Krylov core
    WITH the two ion-side safeguards, and neither half stands alone."""
    _ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"}, {},
                                 packages=["iono_two_way_envelope"])
    assert any("iono_two_way_envelope" in e and "requires" in e
               and "ionosphere" in e for e in errs), errs
    assert any("iono_two_way_safeguards" in e for e in errs), errs
    _ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"}, {},
                                 packages=["ionosphere", "iono_two_way_envelope"])
    assert any("iono_two_way_safeguards" in e for e in errs), errs


def test_the_safeguards_posture_stands_alone_outside_the_envelope():
    """The point of splitting the envelope: the ion-side guards are
    core-independent (the potential solve stays on the base grid under patch
    AMR, and the floor-onset lock is a property of the ion module), so a deck
    outside the certified core -- an explicit-core one-way case -- names them
    WITHOUT the Krylov envelope instead of restating the magnitudes."""
    ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"},
                                {"i_ionosphere": 1},
                                packages=["ionosphere", "explicit",
                                          "iono_two_way_safeguards"])
    assert errs == [], errs
    assert ov["i_dycore"] == 0                    # the explicit core is intact
    for k, v in _posture_fixes("iono_two_way_safeguards").items():
        assert model_io._same_value(ov[k], v), (k, ov.get(k), v)
    # and it is still ionosphere-scoped
    _ov, errs = model_io.resolve(["none"], "column", {},
                                 packages=["iono_two_way_safeguards"])
    assert any("only valid with 'ionosphere'" in e for e in errs), errs


def test_the_safeguards_posture_hosts_the_amr_forest_pairing():
    """The AMR-hosted class names the core package and the safeguards without
    the rest of the envelope (the shipped IonoAMR selection): that pair is legal
    under an AMR package, and the explicit core is refused there by the routing
    row."""
    ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"},
                                {"i_ionosphere": 2, "Ny": 1},
                                packages=["ionosphere", "amr_static_band",
                                          "imex_krylov",
                                          "iono_two_way_safeguards"])
    assert errs == [], errs
    assert ov["i_amr"] == 1 and ov["i_dycore"] == 1
    assert ov["i_iono_floor_lock"] == 1


def test_envelope_is_legal_on_the_one_way_spin_up_leg():
    """The two-way recipe is a one-way spin-up leg followed by a restart at 2, and
    both legs run the same core envelope -- so the posture carries no i_ionosphere
    condition and the spin-up spec may name it (the committed W3 OneWay case
    does exactly that)."""
    ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"},
                                {"i_ionosphere": 1}, packages=ENVELOPE)
    assert errs == []
    assert ov["i_dycore"] == 1


def test_level_subcycling_composes_with_every_admitted_core():
    """Subcycling is wired for the explicit core and for the forest's one IMEX
    arrangement (the level-coupled implicit diffusion solve runs once per coarse
    step in the level-0 tail after the descents), so no routing row may refuse
    the pairing -- whichever selection supplies the core."""
    flags = {"i_ionosphere": 2, "amr_ind": 3, "i_amr_subcycle": 1}
    for core in ("imex_krylov", "iono_two_way_envelope"):
        pkgs = ["ionosphere", "iono_two_way_safeguards", core, "amr_dynamic",
                "amr_subcycle"]
        _ov, errs = _resolve(pkgs, flags)
        assert errs == [], (core, errs)
    _ov, errs = model_io.resolve(["none"], "column",
                                 {"amr_ind": 3, "i_amr_subcycle": 1},
                                 packages=["explicit", "amr_dynamic", "amr_subcycle"])
    assert errs == []


def test_a_fix_that_contradicts_a_stated_value_is_refused():
    """A posture must not overwrite a value the case record states: the two records
    would then disagree permanently, and the departure would surface only later as
    an unattributed deck_check MISMATCH."""
    _ov, errs = _resolve(ENVELOPE, {"theta_imp": 0.9})
    assert len(errs) == 1, errs
    e = errs[0]
    for token in ("iono_two_way_envelope", "theta_imp", "1.0", "0.9",
                  "drop the posture or the explicit value"):
        assert token in e, (token, e)


def test_an_agreeing_restatement_passes_silently():
    """Restating a fixed flag at the SAME value is redundant, not a contradiction --
    including the spellings the deck grammar accepts for the same number."""
    for stated in (1.0, "1.0", "1.0d0"):
        _ov, errs = _resolve(ENVELOPE, {"theta_imp": stated})
        assert errs == [], (stated, errs)
    _ov, errs = _resolve(ENVELOPE + ["iono_band_layout"],
                         {"i_pencil_ion": "1"})
    assert errs == [], errs


def test_the_conflict_check_covers_option_fixes_too():
    """The refusal is on the shared `fixes` path, not a posture special case."""
    _ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"},
                                 {"i_backg_flux": 0})
    assert any("i_backg_flux" in e and "background 'lattice'" in e
               for e in errs), errs


def test_a_duplicated_package_name_is_counted_once_and_noted():
    """A name repeated in `packages` is one selection: it must not present itself
    to the exclusion groups as two members ('pick at most one of [X, X]')."""
    notes = []
    _ov, errs = _resolve(ENVELOPE + ["iono_two_way_envelope"], notes=notes)
    assert errs == [], errs
    assert any("iono_two_way_envelope" in n for n in notes), notes


# --------------------------------------------------------------------------
# 3. the posture values, pinned against the certifying record's deck
# --------------------------------------------------------------------------
# The postures the certified W3 deck exercises -- pinned against that deck.
DECK_PINNED = ("iono_two_way_envelope", "iono_two_way_safeguards",
               "iono_band_layout", "layout_invariant")
POSTURE_PAIRS = sorted(
    (name, flag, value)
    for name in DECK_PINNED
    for flag, value in _posture_fixes(name).items())

# Every posture value is pinned to something. A posture no shipped deck runs
# cannot be pinned to a deck, so it is pinned to the values its own certifying
# record states -- written out here deliberately, exactly as the deck pin above
# is a second, independent statement of the envelope.
#   amr_wave_recipe: doc/source/user/amr.rst 'Recommended configurations' (the
#   dynamic curvature recipe and the amr_rt_tol / amr_cf_ramp entries of 'Input
#   Options').
#   breaking_wave_closure_2d: doc/source/theory/viscous.rst 'Prognostic
#   turbulent-kinetic-energy closure (n_les=3)' (the 'Recommended
#   configuration' record block; issue #407).
#   amr_ion_vote_recipe: doc/source/user/amr.rst 'Recommended configurations'
#   (the ion-vote record block: the wave recipe's records with amr_ind 4,
#   the threshold of the selection reading of issue #483 and the initial
#   hierarchy i_amr_spinup 2 of issue #506).
DOC_PINNED = {
    "amr_wave_recipe": {"amr_ind": 3, "amr_rho_exp": 0.25, "amr_ahi": 0.05,
                        "amr_alo": 1.0e-9, "amr_rt_tol": 1.0e-9,
                        "amr_cf_ramp": 8},
    "amr_ion_vote_recipe": {"amr_ind": 4, "amr_rho_exp": 0.25,
                            "amr_ahi": 0.05, "amr_alo": 1.0e-9,
                            "amr_rt_tol": 1.0e-9, "amr_cf_ramp": 8,
                            "amr_ion_ahi": 2.4e-3, "i_amr_spinup": 2},
    "breaking_wave_closure_2d": {"n_les": 3, "i_ovmix": 1, "c_ovmix": 0.3},
}


def test_the_pinned_deck_is_present():
    assert os.path.isfile(PIN_DECK), PIN_DECK


@pytest.mark.parametrize("name,flag,value", POSTURE_PAIRS,
                         ids=["%s.%s" % (n, f) for n, f, _v in POSTURE_PAIRS])
def test_posture_value_matches_the_certified_deck(name, flag, value):
    """Every value a posture fixes equals the value the certified W3
    TwoWay deck carries. A re-certification of the envelope that updates the manuals and
    the deck but misses case_model.yaml fails here rather than shipping superseded
    values into every posture-generated deck."""
    deck = _deck_values(PIN_DECK)
    assert flag in deck, "%s fixes %s, which the pinned deck does not set" % (name, flag)
    assert model_io._same_value(deck[flag], value), \
        "%s fixes %s %s but %s carries %s" % (name, flag, value, PIN_DECK, deck[flag])


def test_the_posture_flag_set_is_exactly_what_the_specs_stopped_restating():
    """The eight distinct flags the four deck-pinned postures supply. Pinned so
    that adding a flag to a posture without revisiting the migrated specs (which
    no longer state these) is a deliberate, visible change.  Splitting one
    posture into two does NOT move this set -- the keys change owner, not
    existence -- which is exactly the invariant the migration needs."""
    flags = set()
    for name in DECK_PINNED:
        flags |= set(_posture_fixes(name))
    assert flags == {"i_dycore", "theta_imp",
                     "i_iono_floor_lock",
                     "i_pencil_ion", "i_ipot_det_sum", "i_imp_det_sum"}


def test_every_posture_is_pinned_to_a_value_source():
    """Anti-vacuity for the two pin tables: every posture in the REGISTRY is
    covered by one of them, so a new posture cannot be added with its values
    unpinned."""
    assert set(model_io.postures()) == set(DECK_PINNED) | set(DOC_PINNED)
    assert not (set(DECK_PINNED) & set(DOC_PINNED))


DOC_PAIRS = sorted((n, f, v) for n, d in DOC_PINNED.items() for f, v in d.items())


@pytest.mark.parametrize("name,flag,value", DOC_PAIRS,
                         ids=["%s.%s" % (n, f) for n, f, _v in DOC_PAIRS])
def test_doc_pinned_posture_value_matches_its_documented_source(name, flag, value):
    """A posture no shipped deck runs still may not drift from the record it
    cites: the registry value must equal the value written here from that record.
    The record-side comparison (the marked block in the certifying record itself)
    is tests/test_posture_registry.py."""
    fixes = _posture_fixes(name)
    assert flag in fixes, "%s no longer fixes %s" % (name, flag)
    assert model_io._same_value(fixes[flag], value), \
        "%s fixes %s %s; the documented source states %s" % (name, flag,
                                                             fixes[flag], value)


@pytest.mark.parametrize("name", sorted(DOC_PINNED))
def test_doc_pinned_posture_fixes_exactly_the_pinned_flag_set(name):
    assert set(_posture_fixes(name)) == set(DOC_PINNED[name])


@pytest.mark.parametrize("name,flag,value", POSTURE_PAIRS,
                         ids=["%s.%s" % (n, f) for n, f, _v in POSTURE_PAIRS])
def test_posture_value_is_a_schema_label_with_a_legal_value(name, flag, value):
    assert schema_io.is_known_label(flag), "%s: %r is not a schema label" % (name, flag)
    params = schema_io.get_parameters()
    err = vd.check_value(flag, value, model_io._checks_for(params.get(flag, {})))
    assert not err, "%s: %s" % (name, err)


# --------------------------------------------------------------------------
# 4. gen_deck: the postures produce the certified decks, and refuse a
#    contradiction rather than overwriting the case record
# --------------------------------------------------------------------------
SCRIPTS = os.path.normpath(os.path.join(os.path.dirname(EXAMPLES),
                                        "stages", "case-setup", "scripts"))
GEN_DECK = os.path.join(SCRIPTS, "gen_deck.py")
# The W3 cases whose spec NAMES every DECK_PINNED posture: one per coupling
# direction.
MIGRATED = [("OneWay",), ("TwoWay",)]


def _shipped_specs():
    """Every shipped case-spec.json with its committed deck, at ANY example
    nesting depth. The regeneration comparison below covers all of them: a
    generator change that perturbed a spec outside the posture-migrated set
    (AndesALO at the time, and every case of a nested group) used to ship green, because
    those were only checked for validity, never against the committed deck."""
    out = []
    if not os.path.isdir(EXAMPLES):
        return out
    for dirpath, dirnames, _fn in os.walk(EXAMPLES):
        dirnames[:] = sorted(d for d in dirnames
                             if not d.startswith(".") and d != "__pycache__")
        if os.path.isfile(os.path.join(dirpath, "case-spec.json")) and \
                os.path.isfile(os.path.join(dirpath, "warmx.inp")):
            out.append((os.path.relpath(dirpath, EXAMPLES).replace(os.sep, "/"),
                        dirpath))
    return sorted(out)


SHIPPED = _shipped_specs()


def _run_gen_deck(spec, out):
    p = subprocess.run([sys.executable, GEN_DECK, str(spec), "-o", str(out)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True)
    return p.returncode, p.stdout, p.stderr


@pytest.mark.skipif(not SHIPPED, reason="the example tree is absent")
@pytest.mark.parametrize("name,src", SHIPPED, ids=[n for n, _s in SHIPPED])
def test_a_shipped_spec_regenerates_the_committed_deck(name, src, tmp_path):
    """The migration's acceptance condition, over EVERY shipped case-spec: the
    migrated specs now name the postures instead of restating the eight flags,
    and each spec still regenerates its committed, run-verified deck key for key.
    Values are compared as NUMBERS through the deck grammar (a committed deck
    may write 1.0e-6 where the generator writes 1e-06 -- the same number)."""
    spec = os.path.join(src, "case-spec.json")
    out = tmp_path / "warmx.inp"
    rc, _so, se = _run_gen_deck(spec, out)
    assert rc == 0, se
    got = _deck_values(str(out))
    want = _deck_values(os.path.join(src, "warmx.inp"))
    assert set(got) == set(want), (sorted(set(got) ^ set(want)))
    bad = [(k, got[k], want[k]) for k in want
           if not model_io._same_value(got[k], want[k])]
    assert not bad, bad


@pytest.mark.parametrize("case", MIGRATED, ids=["/".join(c) for c in MIGRATED])
def test_the_migrated_specs_name_the_postures_instead_of_the_flags(case):
    """Every DECK_PINNED posture is named, and none of the flags they supply is
    restated in the case record (an agreeing restatement would pass the
    resolver, but the posture name is the provenance the migration exists to
    record).

    The COUNT is deliberately not written out in this prose: it is
    len(DECK_PINNED), and the assertion below reports it, so adding a posture to
    that tuple cannot leave a stale number behind here."""
    spec = json.load(open(os.path.join(W3, *case, "case-spec.json")))
    missing = set(DECK_PINNED) - set(spec["packages"])
    assert not missing, (
        "the spec names %d of the %d DECK_PINNED postures; missing %s"
        % (len(DECK_PINNED) - len(missing), len(DECK_PINNED), sorted(missing)))
    stated = set(spec.get("physical_decisions", {})) | set(
        spec.get("mechanical_params", {}))
    supplied = set()
    for n in DECK_PINNED:
        supplied |= set(_posture_fixes(n))
    assert not (stated & supplied), sorted(stated & supplied)


def test_gen_deck_stops_on_a_spec_that_contradicts_its_posture(tmp_path):
    """rc 3 (the model rejected the selection), with no deck written."""
    spec = json.load(open(os.path.join(W3, "TwoWay", "case-spec.json")))
    spec["physical_decisions"]["theta_imp"] = {"value": 0.9,
                                               "provenance": "user-stated",
                                               "rationale": "deliberate departure"}
    p = tmp_path / "spec.json"
    p.write_text(json.dumps(spec))
    out = tmp_path / "warmx.inp"
    rc, _so, se = _run_gen_deck(p, out)
    assert rc == 3, se
    assert "theta_imp" in se and "iono_two_way_envelope" in se, se
    assert not out.exists()


def test_the_internal_tier_notes_separate_spec_keys_from_model_keys(tmp_path):
    """The NOTE exists so an internal-tier override is a deliberate line in the
    case record, and BOTH halves of that accounting are reported: the keys the
    CASE SPEC names (computed from its own key set, snapshotted before the model
    overlay merges in) and the keys the CASE MODEL supplies, attributed to the
    posture that supplies them. Without the second line a migration that moved a
    key from the spec into a posture would read as the key disappearing from the
    record. Driven here with one further model-supplied internal key."""
    spec = os.path.join(W3, "TwoWay", "case-spec.json")
    named = json.load(open(spec))
    own_internal = {k for k in (set(named["physical_decisions"])
                                | set(named["mechanical_params"]))
                    if schema_io.get_parameters().get(k, {}).get("audience")
                    == "internal"}
    assert own_internal and "i_seam_budget" not in own_internal
    out = tmp_path / "warmx.inp"
    code = (
        "import sys\n"
        "sys.path.insert(0, %r)\n"
        "import model_io\n"
        # load_model is memoized: mutating the returned dict mutates the cache
        "model_io.load_model()['axes']['packages']['sub_options']"
        "['iono_band_layout']['fixes']['i_seam_budget'] = 1\n"
        "import gen_deck\n"
        "sys.argv = ['gen_deck.py', %r, '-o', %r]\n"
        "sys.exit(gen_deck.main())\n" % (SCRIPTS, spec, str(out)))
    p = subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, universal_newlines=True)
    assert p.returncode == 0, p.stderr
    spec_note = [l for l in p.stderr.splitlines() if "the case spec names" in l]
    assert len(spec_note) == 1, p.stderr
    assert "i_seam_budget" not in spec_note[0], spec_note[0]   # supplied by the model
    assert "%d internal-tier" % len(own_internal) in spec_note[0], spec_note[0]
    model_notes = [l for l in p.stderr.splitlines() if "the case model supplies" in l]
    assert any("iono_band_layout" in l and "i_seam_budget" in l
               for l in model_notes), p.stderr
    # the two det-sum keys are attributed to the posture that supplies them
    assert any("layout_invariant" in l and "i_imp_det_sum" in l
               and "i_ipot_det_sum" in l for l in model_notes), p.stderr
    # the model-supplied key still reaches the deck, as an ordinary record
    assert _deck_values(str(out)).get("i_seam_budget") == "1"


# --------------------------------------------------------------------------
# 5. guarded fixes (`fixes_when`) and the default-aware `when` comparison
# --------------------------------------------------------------------------
def test_a_guarded_fix_lands_only_under_its_own_core():
    """layout_invariant supplies i_imp_det_sum ONLY on the IMEX Krylov core,
    because check_inputs refuses that key on any other core -- an unconditional
    two-key posture would author an illegal deck on an explicit-core case."""
    ov, errs = _resolve(ENVELOPE + ["layout_invariant"])
    assert errs == []
    assert ov["i_ipot_det_sum"] == 1 and ov["i_imp_det_sum"] == 1
    # a ONE-WAY case off the Krylov core: two-way refuses everything but
    # i_dycore 1, and the routing model mirrors that refusal, so the explicit
    # core is only a legal selection at i_ionosphere 1
    ov, errs = _resolve(["ionosphere", "explicit", "layout_invariant"],
                        {"i_ionosphere": 1})
    assert errs == []
    assert ov["i_ipot_det_sum"] == 1 and "i_imp_det_sum" not in ov


def test_a_guarded_fix_is_evaluated_after_the_whole_packages_list():
    """The guard reads flags another package supplies, so naming the posture
    BEFORE the core must give the same answer as naming it after -- otherwise the
    list order would silently decide whether the instrument is complete."""
    first, errs_a = _resolve(["layout_invariant"] + ENVELOPE)
    last, errs_b = _resolve(ENVELOPE + ["layout_invariant"])
    assert errs_a == [] and errs_b == []
    assert first == last


def test_a_guarded_fix_that_contradicts_a_stated_value_is_refused():
    """A guarded fix is still the model's decision for that flag: the same
    contradiction refusal a plain fix takes, naming the guard that armed it."""
    _ov, errs = _resolve(ENVELOPE + ["layout_invariant"], {"i_imp_det_sum": 0})
    assert len(errs) == 1, errs
    assert "layout_invariant" in errs[0] and "i_imp_det_sum" in errs[0], errs
    assert "when" in errs[0], errs[0]


def test_a_routing_row_fires_on_a_flag_the_spec_omits():
    """The `when` comparison is DEFAULT-AWARE: an absent key compares as its
    schema default, i.e. the value the run would use. The unzoned 2-D class is
    exactly the class whose specs state neither Ny nor k_interface1, so an
    absent-means-no-match comparison would let every deck the row describes
    through. (Ny carries no schema default -- it is unconditionally required, so
    every spec states it; k_interface1 defaults to 0 and is the omitted half.)
    The iono_band_layout row on that class is ADVISORY (`advise: true`): the
    solver admits i_pencil_ion 1 there with a NOTE and no schema rule refuses
    it, so the row adds its measurement to the notes and refuses nothing (a
    refusal there stated a performance reading of one small vehicle as a
    legality rule)."""
    for flags in ({"i_ionosphere": 1, "Ny": 1},                 # k_interface1 omitted
                  {"i_ionosphere": 1, "Ny": 1, "k_interface1": 0}):
        notes = []
        ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"},
                                    flags, notes=notes,
                                    packages=["ionosphere", "iono_band_layout"])
        assert not any("iono_band_layout" in e for e in errs), (flags, errs)
        assert ov["i_pencil_ion"] == 1
        assert any("iono_band_layout" in n and "NEUTRAL" in n
                   and "unmeasured" in n for n in notes), (flags, notes)
    # the control: the same row does NOT fire when the omitted key's default is
    # not the row's value (a zoned deck states k_interface1 > 0)
    notes = []
    _ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"},
                                 {"i_ionosphere": 1, "Ny": 1, "k_interface1": 286},
                                 packages=["ionosphere", "iono_band_layout"],
                                 notes=notes)
    assert errs == [] and not any("NEUTRAL" in n for n in notes), (errs, notes)


def test_an_advisory_routing_row_refuses_nothing_and_a_refusal_row_still_does(
        monkeypatch):
    """`advise: true` is the row's whole switch: the same row without it
    refuses (the refusal rows of the model keep their meaning)."""
    m = copy.deepcopy(model_io.load_model())
    for r in m["packages_excludes"]:
        if r.get("package") == "iono_band_layout":
            r.pop("advise", None)
    monkeypatch.setitem(model_io._MODEL, model_io.DEFAULT_MODEL, m)
    _ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"},
                                 {"i_ionosphere": 1, "Ny": 1},
                                 packages=["ionosphere", "iono_band_layout"])
    assert any("ILLEGAL package combo" in e and "iono_band_layout" in e
               for e in errs), errs


def test_the_band_layout_posture_is_accepted_on_the_classes_that_measured_a_gain():
    """The row must not over-refuse: a zoned 2-D deck and a 3-D deck are the
    measured-gain classes and keep the posture."""
    for flags in ({"i_ionosphere": 1, "Ny": 1, "k_interface1": 286},   # zoned 2-D
                  {"i_ionosphere": 2, "Ny": 64}):                      # unzoned 3-D
        ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"}, flags,
                                    packages=["ionosphere", "iono_band_layout"])
        assert errs == [], (flags, errs)
        assert ov["i_pencil_ion"] == 1


def test_the_band_layout_posture_is_accepted_under_amr():
    """Issue #347 lifted the refusal of i_pencil_ion 1 at i_amr >= 1: the
    partition cuts the base slab of the forest, the host of the ion module,
    so the posture keeps no AMR exclusion row."""
    for amr in ("amr_static_band", "amr_dynamic"):
        ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"},
                                    {"i_ionosphere": 1, "amr_ind": 3, "Ny": 64},
                                    packages=["ionosphere", amr, "iono_band_layout"])
        assert not any("iono_band_layout" in e for e in errs), (amr, errs)
        assert ov["i_pencil_ion"] == 1


def test_the_band_layout_posture_requires_the_ionosphere_package():
    _ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"},
                                 {"Ny": 64}, packages=["iono_band_layout"])
    assert any("only valid with 'ionosphere'" in e for e in errs), errs


def test_the_wave_recipe_posture_needs_the_dynamic_amr_package():
    """requires_all (AND): the recipe IS the dynamic-regrid class, so it cannot
    be named on a static/refine-only band deck."""
    ov, errs = model_io.resolve(["none"], "column",
                                {"amr_ind": 3},
                                packages=["amr_dynamic", "amr_wave_recipe"])
    assert errs == [], errs
    for k, v in _posture_fixes("amr_wave_recipe").items():
        assert model_io._same_value(ov[k], v), (k, ov.get(k), v)
    _ov, errs = model_io.resolve(["none"], "column", {},
                                 packages=["amr_static_band", "amr_wave_recipe"])
    assert any("amr_wave_recipe" in e and "requires" in e for e in errs), errs


def test_the_ion_vote_recipe_needs_the_dynamic_forest_and_the_ionosphere():
    """requires_all (AND) over amr_dynamic and ionosphere, and the exclusion
    beside amr_wave_recipe: the two recipes fix amr_ind to different values, so
    naming both is refused rather than resolved by list order."""
    flags = {"i_ionosphere": 1}
    ov, errs = model_io.resolve(["none"], "column", flags,
                                packages=["ionosphere", "amr_dynamic",
                                          "amr_ion_vote_recipe"])
    assert errs == [], errs
    for k, v in _posture_fixes("amr_ion_vote_recipe").items():
        assert model_io._same_value(ov[k], v), (k, ov.get(k), v)
    _ov, errs = model_io.resolve(["none"], "column", flags,
                                 packages=["amr_dynamic",
                                           "amr_ion_vote_recipe"])
    assert any("amr_ion_vote_recipe" in e and "requires" in e
               and "ionosphere" in e for e in errs), errs
    _ov, errs = model_io.resolve(["none"], "column", flags,
                                 packages=["ionosphere", "amr_static_band",
                                           "amr_ion_vote_recipe"])
    assert any("amr_ion_vote_recipe" in e and "amr_dynamic" in e
               for e in errs), errs
    _ov, errs = model_io.resolve(["none"], "column", flags,
                                 packages=["ionosphere", "amr_dynamic",
                                           "amr_wave_recipe",
                                           "amr_ion_vote_recipe"])
    assert any("ILLEGAL package combo" in e and "amr_ion_vote_recipe" in e
               for e in errs), errs


# --------------------------------------------------------------------------
# 6. the posture registry contract: every posture names its certifying record
# --------------------------------------------------------------------------
REPO = os.path.normpath(os.path.join(EXAMPLES, "..", ".."))


@pytest.mark.parametrize("name", sorted(model_io.postures()))
def test_every_posture_declares_an_existing_certifying_record(name):
    cr = model_io.postures()[name].get("certifying_record")
    assert isinstance(cr, dict), "%s declares no certifying_record" % name
    assert os.path.isfile(os.path.join(REPO, cr["file"])), (name, cr["file"])
    assert str(cr.get("section", "")).strip(), name
    # the named section must actually occur in the record it names
    text = open(os.path.join(REPO, cr["file"]), encoding="utf-8").read()
    assert cr["section"] in text, (name, cr["file"], cr["section"])


def test_validate_model_refuses_a_posture_without_a_certifying_record(monkeypatch):
    """The registry contract is enforced, not merely conventional: a posture whose
    pointer to its measurement record is missing or stale is refused."""
    def drop(m):
        m["axes"]["packages"]["sub_options"]["layout_invariant"].pop(
            "certifying_record", None)
    errs = _with_mutated_model(monkeypatch, drop)
    assert any("layout_invariant" in e and "certifying_record" in e
               for e in errs), errs

    def stale(m):
        m["axes"]["packages"]["sub_options"]["iono_two_way_safeguards"][
            "certifying_record"] = {"file": "doc/source/theory/no_such_file.rst",
                                    "section": "x"}
    errs = _with_mutated_model(monkeypatch, stale)
    assert any("iono_two_way_safeguards" in e and "does not exist" in e
               for e in errs), errs

    def empty(m):
        m["axes"]["packages"]["sub_options"]["iono_band_layout"][
            "certifying_record"]["section"] = "   "
    errs = _with_mutated_model(monkeypatch, empty)
    assert any("iono_band_layout" in e and "section" in e for e in errs), errs


def test_validate_model_checks_a_guarded_group(monkeypatch):
    """A `fixes_when` group is schema-checked exactly like a plain fix, and its
    `when` keys must be schema labels -- an unknown name would make the guard
    permanently false and silently disable the group."""
    def bad_value(m):
        m["axes"]["packages"]["sub_options"]["layout_invariant"][
            "fixes_when"][0]["fixes"]["i_imp_det_sum"] = 7
    errs = _with_mutated_model(monkeypatch, bad_value)
    assert any("i_imp_det_sum" in e for e in errs), errs

    def bad_guard(m):
        m["axes"]["packages"]["sub_options"]["layout_invariant"][
            "fixes_when"][0]["when"] = {"i_dycor": 1}
    errs = _with_mutated_model(monkeypatch, bad_guard)
    assert any("i_dycor" in e and "schema label" in e for e in errs), errs


# --------------------------------------------------------------------------
# 7. the resolver's remaining conditions (issue #305 review)
# --------------------------------------------------------------------------
def test_a_posture_supplied_selector_is_not_a_missing_selector():
    """`amr_wave_recipe` FIXES amr_ind 3 and requires its selector-carrying
    partner amr_dynamic, so a spec naming both supplies the selector by naming
    the posture. Evaluating the selector check against the pre-overlay spec made
    the one posture that fixes a partner's selector unusable the way the posture
    contract prescribes -- the value had to be written in two places."""
    pkgs = ["amr_dynamic", "amr_wave_recipe"]
    flags = {}
    overlay, errs = model_io.resolve(["none"], "column", flags, packages=pkgs)
    assert errs == [], errs
    assert model_io._same_value(overlay["amr_ind"], 3), overlay
    assert model_io.missing_selectors(["none"], flags, packages=pkgs,
                                      overlay=overlay) == []
    # the selector is still elicited when nothing supplies it
    assert model_io.missing_selectors(["none"], flags, packages=["amr_dynamic"],
                                      overlay={}) != []


def test_no_amr_row_refuses_the_band_layout():
    """Issue #347 lifted the refusal of i_pencil_ion 1 under i_amr >= 1 (the
    partition cuts the forest's base slab, the host of the ion module), so
    the AMR exclusion row of the posture left with it: neither a spec that
    states i_amr 1 in mechanical_params nor one that names an AMR package is
    refused, and the non-AMR selection stays silent."""
    stated = {"i_ionosphere": 1, "Ny": 64, "i_amr": 1, "amr_ind": 3}
    ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"},
                                stated, packages=["ionosphere",
                                                  "iono_band_layout"])
    assert not any("iono_band_layout" in e for e in errs), errs
    assert ov["i_pencil_ion"] == 1
    named = {"i_ionosphere": 1, "Ny": 64, "amr_ind": 3}
    _ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"},
                                 named, packages=["ionosphere", "amr_dynamic",
                                                  "iono_band_layout"])
    assert not any("iono_band_layout" in e for e in errs), errs
    _ov, errs = model_io.resolve(["terrain"], {"primary": "lattice"},
                                 {"i_ionosphere": 1, "Ny": 64},
                                 packages=["ionosphere", "iono_band_layout"])
    assert errs == [], errs
    rows = [r for r in model_io.load_model()["packages_excludes"]
            if r.get("package") == "iono_band_layout"]
    assert all("i_amr" not in r.get("when", {}) for r in rows), rows


def test_validate_model_refuses_two_co_nameable_packages_that_disagree(monkeypatch):
    """resolve() applies plain fixes in list order and guarded groups afterwards,
    so two entries assigning one flag different values would resolve by a rule
    rather than by the author's intent. The model may express a real conflict
    only through an exclusion, so a nameable-together disagreement is refused."""
    def conflict(m):
        m["axes"]["packages"]["sub_options"]["iono_band_layout"]["fixes"][
            "i_ipot_det_sum"] = 0
    errs = _with_mutated_model(monkeypatch, conflict)
    assert any("iono_band_layout" in e and "layout_invariant" in e
               and "i_ipot_det_sum" in e for e in errs), errs

    def agree(m):
        m["axes"]["packages"]["sub_options"]["iono_band_layout"]["fixes"][
            "i_ipot_det_sum"] = 1
    errs = _with_mutated_model(monkeypatch, agree)
    assert not any("i_ipot_det_sum" in e for e in errs), errs

    def excluded(m):
        # the same disagreement between two packages that CANNOT be named
        # together is not a conflict
        m["axes"]["packages"]["options"]["explicit"]["fixes"][
            "theta_imp"] = 0.6
    errs = _with_mutated_model(monkeypatch, excluded)
    assert not any("theta_imp" in e and "can be named together" in e
                   for e in errs), errs


def test_validate_model_refuses_a_when_key_it_cannot_compare(monkeypatch):
    """`_when_holds` compares an absent flag against its SCHEMA DEFAULT, so a
    `when` key with no default makes the whole clause fail as soon as a selection
    omits it -- fail-OPEN for a refusal row, which then never fires and no test
    notices. Require every `when` key to be comparable."""
    def no_default(m):
        m["packages_excludes"][0]["when"] = {"vis": 1}
    errs = _with_mutated_model(monkeypatch, no_default)
    assert any("vis" in e and "silently inert" in e for e in errs), errs

    def guarded(m):
        m["axes"]["packages"]["sub_options"]["layout_invariant"][
            "fixes_when"][0]["when"] = {"vis": 1}
    errs = _with_mutated_model(monkeypatch, guarded)
    assert any("vis" in e and "silently inert" in e for e in errs), errs

    # a key the schema requires unconditionally IS comparable: no deck reaches
    # the resolver without it (the shipped iono_band_layout row keys on Ny)
    assert not any("'Ny'" in e for e in model_io.validate_model()), \
        model_io.validate_model()


# --------------------------------------------------------------------------
# 8. a posture is what an entry DOES, not where it is written
# --------------------------------------------------------------------------
def test_the_posture_classification_is_semantic_not_positional():
    """postures() reads options AND sub-options; a fixes-only, selector-less
    entry is a posture wherever it sits, unless its fixes DEFINE the package name
    (`kind: structural`). The registry is therefore authoritative for every such
    bundle, not only for the ones written under sub_options."""
    cands = model_io.posture_candidates()
    reg = model_io.postures()
    structural = sorted(n for n, r in cands.items() if r.get("kind") == "structural")
    assert structural == ["amr_static_band", "explicit",
                          "imex_krylov"], structural
    assert set(cands) == set(reg) | set(structural)
    assert not (set(reg) & set(structural))
    for n in structural:
        assert "certifying_record" not in cands[n], n


def test_validate_model_refuses_an_unclassified_fixes_only_option(monkeypatch):
    """A future fixes-only `options` entry carrying calibrated magnitudes must
    name a certifying record or declare itself structural; the boundary cannot be
    'which YAML key it was written under'."""
    def unclassified(m):
        m["axes"]["packages"]["options"]["imex_krylov"].pop("kind")
    errs = _with_mutated_model(monkeypatch, unclassified)
    assert any("imex_krylov" in e and "certifying_record" in e
               for e in errs), errs

    def both(m):
        m["axes"]["packages"]["options"]["imex_krylov"]["kind"] = "structural"
        m["axes"]["packages"]["options"]["imex_krylov"]["certifying_record"] = {
            "file": "doc/source/user/amr.rst", "section": "Recommended configurations"}
    errs = _with_mutated_model(monkeypatch, both)
    assert any("imex_krylov" in e and "structural" in e for e in errs), errs

    def bad_kind(m):
        m["axes"]["packages"]["options"]["explicit"]["kind"] = "definitional"
    errs = _with_mutated_model(monkeypatch, bad_kind)
    assert any("explicit" in e and "kind" in e for e in errs), errs


def test_a_certifying_section_must_resolve_to_a_heading(monkeypatch):
    """The section is the pointer a re-certifier follows: a stale one sends the
    edit to the wrong place, which is the failure the registry exists to close."""
    # every SHIPPED declaration resolves, in both markup languages (before any
    # mutation is installed in the model cache)
    for name, rec in model_io.postures().items():
        cr = rec["certifying_record"]
        assert model_io.section_span(cr["file"], cr["section"]), (name, cr)

    def not_a_heading(m):
        m["axes"]["packages"]["sub_options"]["layout_invariant"][
            "certifying_record"]["section"] = "Comparison design and other things"
    errs = _with_mutated_model(monkeypatch, not_a_heading)
    assert any("layout_invariant" in e and "not a heading" in e for e in errs), errs
