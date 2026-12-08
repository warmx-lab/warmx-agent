#!/usr/bin/env python3
"""spec_check.py - validate a WARM-X intake case-spec (provenance audit + physics sanity checks).

Enforces the project's hard intake rule (the DIV-E guardrail): NO physical field
may be silently invented - each must be provenance-tagged
`user-stated` | `defaulted` (+ rationale) | `derived` | `measured` | `corrected`
(the five classes are defined at PROV below). It also enforces the
INTERNAL-TIER rule (issue #308): a key whose audience is `internal` carries a
certified default, so a spec that sets one must explain it in the top-level
`internal_overrides` block {label: rationale}, and every entry there must name a
key the spec actually sets and whose audience is internal.  The POLICY is the
generator's (`gen_deck.internal_override_findings`), imported rather than
re-coded so the intake gate and the generator cannot disagree about one record;
this file renders those findings in its own report vocabulary. It then re-runs the
GROUNDED sanity checks the case-setup authoring guidance already defines:
  - resolution: the target wavelength lambda_x is held by at least the amplitude cut's
    points of the filters the deck arms (N_A_X: i_cleanse read from the resolved image,
    else its schema default); below the propagation cut's (N_P_X) a note says that its
    group speed, hence its arrival, is not within 5 per cent
    (skill/stages/grid/reference/convergence.md section 2)
  - decomposition: the rank count against the deck's layout regime, judged by
    the run stage's launch_check.py (the one decomposition rule: FAIL where the
    solver stops, warn on an uneven split it runs, no Nz rule on a zoned deck
    or under the exact ion-band partitioner)
  - step: cfl0 <= 0.9, a warning only; a run is judged by the step rule of its
    stepping class (skill/stages/check-run/SKILL.md, "Step rule")
  - lower boundary (issue #945): a terrain specification carries the
    `lower_boundary` record (case-spec.md section 3.2), user-stated or defaulted
    with a rationale, its wall statement equal to the deck's iubc_z1; its regime
    is re-derived by skill/stages/case-setup/scripts/orographic_regime.py where
    grid.dat and background.neutral lie beside the specification and compared at
    that tool's tolerance, and its classes read PASS or warn (N h/U above 1 and a
    near-ground Ri below 0.25 are advisories, never a FAIL)
  - plasma mesh (issue #1051): the dipole of a `plasma_mesh` section (case-spec.md
    section 3.2), either the field it states at the mesh centre (`field`, from which
    the generator fits the pole and the moment) or its `pole` and `moment_Am2`, is a
    physical decision, audited as a `physical_decisions` entry is; a section that
    states both, or neither, is refused; its other fields are the generator's
    (skill/stages/grid/scripts/plasma_mesh.py); an advisory row compares its `field`
    with the deck's b_dip, b_decl and b_mag and its box centre with (lat_ref, lon_ref)

Usage: spec_check.py <case-spec.json>
Exit: 0 if provenance is clean AND no sanity check FAILS; 1 otherwise.
Does NOT set `confirmed` - that is the user's approval gate. Stdlib only, but
for the regime's re-derivation, which imports the case-setup tool (numpy); where
it cannot be imported the check states that it could not re-derive.
"""
import json, os, sys

# Legitimate provenance classes for a physical field. Anything else is a SILENT
# physical invention (the DIV-E guardrail).
#   user-stated  the user chose it
#   defaulted    a proposed default the user was shown and could veto (+ rationale)
#   derived      computed from other stated decisions (mesh, scales, an envelope)
#   measured     adopted from a measurement record (a gate/A-B ledger or an issue
#                closure quoting one) -- the value's authority is that record, so
#                it is neither a user choice nor a derivation
#   corrected    a value replaced after a defect was found in how it had been
#                reached; the rationale names the correction
PROV = {"user-stated", "defaulted", "derived", "measured", "corrected"}
# Points per wavelength in x of the two cuts of skill/stages/grid/reference/convergence.md
# section 2, the present solver version's measured values (re-measured once per solver version):
# the amplitude cut n_a (a wave loses at most 0.025 in ln of its energy per wavelength of travel),
# keyed by whether the deck arms the cleanse (i_cleanse 1 or 0), and the propagation cut n_p (its
# group speed is within 5 per cent), which no filter changes.
N_A_X = {1: 16, 0: 8}
N_P_X = 24

# ELICIT-REQUIRED tier: a field in the required set that is PRESENT in
# physical_decisions with provenance != "user-stated" is an
# `unelicited_required_field` hard-fail. Fires only on a PRESENT field (absence is
# the intake structured round's job). See case-setup's two-axis model
# (case_model.yaml), the 3-tier classification, and case-spec.md.  The source of
# the background atmosphere and wind is the background axis itself (a column or a
# lattice background.neutral, the file staged beside the deck); no deck key carries
# it, so the required set starts empty and the packages below add to it.
IC_EXCITATIONS = {"ic_packet"}                      # the wave source; illegal on a lattice

# The physics-package overlay axis (mirrors case_model.yaml axes.packages --
# options + sub_options). An unknown package name in the spec is an issue; the
# `ionosphere` package promotes i_ionosphere into the ELICIT-REQUIRED audit
# (one-way =1 vs two-way =2 is a physical decision, never defaulted). Package
# LEGALITY (combos, envelopes) is the schema's job -- validate_deck.py.
# The vocabulary is READ from the case model rather than restated here: a name
# this gate rejects but the generator accepts (or the reverse) is a false verdict
# on a valid case record. case_model.json is the generated stdlib-readable mirror
# of case_model.yaml, so the read costs no dependency; the literal below is the
# fallback for a tree where the mirror is absent or unreadable.
_FALLBACK_PACKAGES = {"ionosphere", "iono_open_x", "iono_open_y",
                      "explicit", "imex_krylov",
                      "amr_static_band", "amr_dynamic", "amr_subcycle",
                      # certified postures (generator-side presets, case_model.yaml)
                      "iono_two_way_envelope", "iono_two_way_safeguards",
                      "iono_band_layout", "layout_invariant", "amr_wave_recipe",
                      "amr_ion_vote_recipe", "breaking_wave_closure_2d"}
_CASE_SETUP = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "..", "..", "stages", "case-setup")
_MODEL_JSON = os.path.join(_CASE_SETUP, "case_model.json")
_CASE_SCRIPTS = os.path.join(_CASE_SETUP, "scripts")


def _known_packages():
    """axes.packages options | sub_options from the case model, else the literal."""
    try:
        with open(_MODEL_JSON) as f:
            pk = json.load(f)["axes"]["packages"]
        names = set(pk.get("options") or {}) | set(pk.get("sub_options") or {})
        if names:
            return names
    except Exception:                 # missing / unreadable / reshaped mirror
        pass
    return set(_FALLBACK_PACKAGES)


KNOWN_PACKAGES = _known_packages()


def _known_backgrounds():
    """axes.background options from the case model, else the literal."""
    try:
        with open(_MODEL_JSON) as f:
            names = set(json.load(f)["axes"]["background"].get("options") or {})
        if names:
            return names
    except Exception:                 # missing / unreadable / reshaped mirror
        pass
    return {"column", "lattice"}


KNOWN_BACKGROUNDS = _known_backgrounds()


def _case_setup_tools():
    """The case-setup stage's own authorities, or None when they are not
    importable here: (parameters, base_name, internal_override_findings,
    model_io, unknown_spec_keys).

    Everything this gate needs about a parameter -- its audience tier, its base
    name under indexing, and the internal-tier override POLICY -- belongs to the
    case-setup stage, which is also the generator's authority.  Re-coding any of
    it here would give one artifact two gates that can disagree; the intake gate
    renders the shared findings in its own report vocabulary and nothing more.
    schema_io and model_io fall back to the committed JSON mirrors, so this stays
    stdlib-only.  A tree without those scripts simply SKIPS the audit rather than
    failing the gate on an infrastructure problem."""
    try:
        if _CASE_SCRIPTS not in sys.path:
            sys.path.insert(0, _CASE_SCRIPTS)
        import schema_io
        import validate_deck as vd
        import gen_deck
        import model_io
        return (schema_io.get_parameters(), vd.base_name,
                gen_deck.internal_override_findings, model_io,
                gen_deck.unknown_spec_keys)
    except Exception:
        return None


_RUN_SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "..", "..", "stages", "run", "scripts")


def _launch_check():
    """The run stage's decomposition rule (launch_check.py), or None when it
    is not importable here."""
    try:
        if _RUN_SCRIPTS not in sys.path:
            sys.path.insert(0, _RUN_SCRIPTS)
        import launch_check
        return launch_check
    except Exception:
        return None


#: the text fields of the lower-boundary record (case-spec.md section 3.2), each a
#: non-empty statement; `wall` is an object {iubc_z1, statement} and `regime` the
#: record of the case-setup tool orographic_regime.py
LB_TEXT = ("source_wind", "expected_departure", "admits", "delivers")
#: the provenance a lower-boundary record admits: the owner's statement, or a default
#: shown with its rationale (a decision under a delegation); never in the
#: ELICIT-REQUIRED set, or a delegated decision could never pass
LB_PROV = {"user-stated", "defaulted"}


def _regime_tool():
    """The case-setup stage's orographic_regime module, or (None, reason)."""
    try:
        if _CASE_SCRIPTS not in sys.path:
            sys.path.insert(0, _CASE_SCRIPTS)
        import orographic_regime
        return orographic_regime, None
    except Exception as exc:                # numpy absent, a tree without the tool
        return None, "%s: %s" % (type(exc).__name__, exc)


def _placeholder(text, tools):
    """True where `text` is empty or a placeholder (the generator's vocabulary)."""
    if not isinstance(text, str) or not text.strip():
        return True
    try:
        import gen_deck
        return text.strip().lower() in gen_deck.PLACEHOLDER_RATIONALE
    except Exception:
        return False


def plasma_mesh_audit(spec):
    """The physical decisions of a `plasma_mesh` section (issue #1051, case-spec.md section
    3.2): the `field` it states at the mesh centre, or else its `pole` and its
    `moment_Am2`, each {value, provenance, rationale}, counted by the DIV-E audit as a
    `physical_decisions` entry is; a section stating the field and the pole or the moment
    holds two statements of one decision, which the generator refuses (one silent field).
    (issues, n_silent); no section, nothing to audit."""
    pm = spec.get("plasma_mesh")
    if pm is None:
        return [], 0
    if not isinstance(pm, dict):
        return ["plasma_mesh: not an object (case-spec.md section 3.2) -> SILENT physical "
                "fields"], 1
    issues, sil = [], 0
    keys = ("pole", "moment_Am2")
    if "field" in pm:
        keys = ("field",)
        if "pole" in pm or "moment_Am2" in pm:
            issues.append("'plasma_mesh': states the field at the centre and the pole or the "
                          "moment, two statements of one decision, which the generator "
                          "refuses -> SILENT physical field"); sil += 1
    for k in keys:
        d = pm.get(k)
        p = d.get("provenance") if isinstance(d, dict) else None
        if not isinstance(d, dict) or "value" not in d:
            issues.append(f"'plasma_mesh.{k}': absent or without a value -> SILENT physical "
                          "field"); sil += 1
        elif p not in PROV:
            issues.append(f"'plasma_mesh.{k}': provenance '{p}' invalid -> SILENT physical "
                          "field"); sil += 1
        elif p == "defaulted" and not d.get("rationale"):
            issues.append(f"'plasma_mesh.{k}': defaulted with NO rationale -> silent "
                          "default"); sil += 1
    return issues, sil


def plasma_mesh_field_check(spec):
    """The advisory row (case-spec.md section 3.2) that compares the `field` a
    `plasma_mesh` section states with the deck's b_dip, b_decl and b_mag, and a box
    footprint's centre with (lat_ref, lon_ref): [(name, ok, detail, "warn")], or [] when
    the section states no field or the deck none of the three (``(name, True, detail)``
    when they agree).  Both state the case's field; a difference is reported, not judged
    (the height of the deck's statement is not a field of the specification)."""
    pm = spec.get("plasma_mesh")
    fd = pm.get("field") if isinstance(pm, dict) else None
    fv = fd.get("value") if isinstance(fd, dict) else None
    if not isinstance(fv, dict):
        return []
    pd, mp = spec.get("physical_decisions") or {}, spec.get("mechanical_params") or {}

    def deck(k):
        v = pd.get(k, mp.get(k))
        return num(v.get("value") if isinstance(v, dict) else v)
    pairs = (("dip_deg", "b_dip"), ("decl_deg", "b_decl"), ("mag_T", "b_mag"))
    if all(deck(d) is None for _, d in pairs):
        return []
    diff = ["%s %s, %s %s" % (k, fv.get(k), d, deck(d)) for k, d in pairs
            if num(fv.get(k)) != deck(d)]
    fp = pm.get("footprint")
    box = fp.get("box") if isinstance(fp, dict) else None
    if isinstance(box, dict):
        c = (num(box.get("ctr_lat_deg")), num(box.get("ctr_lon_deg")))
        ref = (deck("lat_ref"), deck("lon_ref"))
        if None not in c + ref and (c[0] != ref[0] or (c[1] - ref[1]) % 360.0 != 0.0):
            diff.append("box centre (%s, %s), (lat_ref, lon_ref) (%s, %s)" % (c + ref))
    name = ("plasma_mesh.field states the deck's b_dip, b_decl, b_mag at (lat_ref, lon_ref) "
            "(an advisory: one field, two statements)")
    if not diff:
        return [(name, True, "the same numbers at the same site")]
    return [(name, False, "; ".join(diff) + ": restate the deck's numbers in field over a box "
             "centred on (lat_ref, lon_ref), or give the reason they differ in "
             "field.rationale", "warn")]


def lower_boundary_audit(spec, spec_path, res, tools):
    """The lower-boundary findings of a terrain specification (issue #945):
    (issues, n_unelicited, n_silent, checks, notes).  `res` is the resolved image."""
    issues, checks, notes = [], [], []
    une = sil = 0
    lb = spec.get("lower_boundary")
    if not isinstance(lb, dict):
        issues.append("terrain excitation with no `lower_boundary` record (case-spec.md "
                      "section 3.2): the modelled lower boundary, its source wind and its "
                      "orographic regime are not stated")
        return issues, 1, 0, checks, notes
    p = lb.get("provenance")
    if p not in LB_PROV:
        issues.append("lower_boundary: provenance %r; the record admits user-stated, or "
                      "defaulted with a rationale" % (p,)); une += 1
    elif p == "defaulted" and _placeholder(lb.get("rationale"), tools):
        issues.append("lower_boundary: defaulted with NO rationale -> silent default"); sil += 1
    wall = lb.get("wall")
    if not isinstance(wall, dict) or _placeholder(wall.get("statement"), tools) \
            or "iubc_z1" not in wall:
        issues.append("lower_boundary: `wall` must be an object {iubc_z1, statement}"); une += 1
        wall = None
    for f in LB_TEXT:
        if _placeholder(lb.get(f), tools):
            issues.append("lower_boundary: `%s` is missing or empty" % f); une += 1
    reg = lb.get("regime")
    if not isinstance(reg, dict) or "classes" not in reg or "form" not in reg:
        issues.append("lower_boundary: `regime` is not a record of "
                      "skill/stages/case-setup/scripts/orographic_regime.py"); une += 1
        reg = None
    if wall is not None:
        deck_v = res.get("iubc_z1")
        if deck_v is None and tools:
            deck_v = tools[0].get("iubc_z1", {}).get("default")
        ok = num(deck_v) == num(wall.get("iubc_z1"))
        checks.append(("lower_boundary wall equals the deck's iubc_z1", ok,
                       "record %s, deck %s" % (wall.get("iubc_z1"), deck_v)))
    if reg is None:
        return issues, une, sil, checks, notes
    base = os.path.dirname(os.path.abspath(spec_path))
    have = all(os.path.isfile(os.path.join(base, n)) for n in ("grid.dat", "background.neutral"))
    shown = reg
    if have:
        mod, why = _regime_tool()
        if mod is None:
            notes.append("lower_boundary regime: grid.dat and background.neutral lie beside "
                         "the specification but the tool cannot be imported here (%s): "
                         "the recorded values are kept, not re-derived" % why)
        else:
            dv = mod.deck_values(res)
            t0 = (reg.get("inputs") or {}).get("t_start_s")
            if t0 is not None and int(dv.get("i_restart", 0)) != 0:
                dv["t_start"] = t0       # a restart's start time is an input of the record
            try:
                derived = mod.regime_of_dir(base, dv)
            except mod.RegimeError as exc:
                checks.append(("lower_boundary regime re-derived from grid.dat and "
                               "background.neutral", False, str(exc)))
                return issues, une, sil, checks, notes
            diff = mod.compare(reg, derived)
            name = ("lower_boundary regime re-derived from grid.dat and background.neutral "
                    "(relative tolerance %g)" % mod.RTOL)
            if diff:
                checks.append((name, False, "%d values differ: %s" % (len(diff), "; ".join(
                    "%s recorded %s, derived %s" % d for d in diff[:4]))))
            else:
                checks.append((name, True, "every recorded value agrees"))
            shown = derived
    else:
        notes.append("lower_boundary regime: grid.dat and background.neutral are not beside "
                     "the specification, so the recorded values are kept, not re-derived")
    cls = shown.get("classes") or {}
    adv, con = shown.get("advisory") or {}, shown.get("continuum") or {}
    start = (adv.get("at_start") or {}).get("Nh_U")
    nh = "advisory %s at the start, %s over the window; crest %s; layer %s" % (
        start, adv.get("Nh_U"), con.get("Nh_U_crest"), con.get("Nh_U_layer"))
    for key, name, detail in (
            ("Nh_U", "orographic regime N h/U <= 1 in every convention and frame "
                     "(supercritical is admitted; an advisory)", nh),
            ("richardson", "near-ground gradient Richardson number >= 0.25 (an advisory)",
             "Ri min %s at z = %s m, frame %s" % tuple(
                 (shown.get("richardson") or {}).get(k) for k in ("min", "z_m", "frame")))):
        c = cls.get(key)
        if c is None:
            notes.append("lower_boundary regime: %s is withheld (%s)" % (
                key, "; ".join("%s: %s" % kv for kv in sorted(
                    (shown.get("withheld") or {}).items())) or "no reason recorded"))
        elif c == "PASS":
            checks.append((name, True, detail))
        else:
            checks.append((name, False, detail, "warn"))
    return issues, une, sil, checks, notes


def flat_params(spec):
    """The spec's warmx.inp values as one flat {label: value} dict -- the same
    shape gen_deck.load_spec builds, so both gates read one image of the case."""
    out = {}
    for k, v in (spec.get("physical_decisions") or {}).items():
        out[k] = v.get("value") if isinstance(v, dict) else v
    for k, v in (spec.get("mechanical_params") or {}).items():
        if k != "provenance":
            out[k] = v
    return out


def num(x, default=None):
    try:
        return float(x) if x is not None else default
    except (TypeError, ValueError):
        return default


def val(spec, key):
    pd = spec.get("physical_decisions", {})
    if key in pd:
        return pd[key].get("value")
    return spec.get("mechanical_params", {}).get(key)


def main():
    if len(sys.argv) != 2:
        sys.stderr.write(__doc__); return 2
    spec = json.load(open(sys.argv[1]))
    issues = []; checks = []; silent = 0; unelicited = 0  # checks: (name, ok, detail, [level])
    notes = []

    # --- determine the case structure: the two axes ---
    exc = spec.get("excitation")
    bg = spec.get("background")
    bg_primary = bg.get("primary") if isinstance(bg, dict) else bg
    label = ""
    if exc is not None or bg is not None:
        label = "excitation=%s  background=%s" % (exc, bg_primary)
        required = set()
        if not exc:
            issues.append("excitation axis not stated -> case structure unelicited"); unelicited += 1
        if not bg_primary:
            issues.append("background axis not stated -> case structure unelicited"); unelicited += 1
        elif bg_primary not in KNOWN_BACKGROUNDS:
            issues.append("unknown background '%s' (valid: %s)"
                          % (bg_primary, ", ".join(sorted(KNOWN_BACKGROUNDS)))); unelicited += 1
        if bg_primary == "lattice" and any(e in IC_EXCITATIONS for e in (exc or [])):
            issues.append("ILLEGAL cell: IC excitation x lattice (a fresh start on a lattice "
                          "background.neutral forms no wave source) -> excite via "
                          "terrain/forcing instead"); unelicited += 1
    else:
        label = "(no case axes)"
        required = set()
        issues.append("no case structure: the excitation/background axes were not "
                      "provided"); unelicited += 1

    # --- packages overlay axis (orthogonal toggles; legality lives in the schema) ---
    pkgs = spec.get("packages") or []
    required = set(required)
    if pkgs:
        label += "  packages=%s" % pkgs
        unknown_pk = sorted(p for p in pkgs if p not in KNOWN_PACKAGES)
        if unknown_pk:
            issues.append("unknown package(s): %s (valid: %s)"
                          % (", ".join(unknown_pk), ", ".join(sorted(KNOWN_PACKAGES)))); unelicited += 1
        if "ionosphere" in pkgs:
            required |= {"i_ionosphere"}   # one-way (1) vs two-way (2): a physical decision

    # --- INTERNAL-TIER OVERRIDE AUDIT (issue #308) ---
    # An internal-tier key is an implementation choice, a calibrated coefficient
    # or a reproducibility instrument whose DEFAULT is the certified value, so a
    # case that sets one is departing from a certified default and the record has
    # to say why. `internal_overrides` is that channel, audited in BOTH
    # directions: a set key with no rationale, and a rationale naming a key the
    # spec does not set (or one that is not internal-tier) -- a stale entry is as
    # misleading as a missing one. mechanical_params is covered as well as
    # physical_decisions: four of the five internal keys of the NZ2D W3 specs live there, which is
    # exactly the section the DIV-E provenance loop below never audits.
    tools = _case_setup_tools()
    overrides = spec.get("internal_overrides") or {}
    flat = flat_params(spec)
    if not isinstance(overrides, dict):
        issues.append("internal_overrides must be an object {key: rationale}")
        unelicited += 1
        overrides = {}
    if tools:
        P, base_name, findings, model_io, unknown_keys = tools
        unknown = unknown_keys(flat)
        if unknown:
            issues.append("unknown keyword(s): %s (no solver label; the generator "
                          "refuses them)" % ", ".join(sorted(unknown)))
            unelicited += 1
        set_keys = set(spec.get("physical_decisions", {})) | set(
            k for k in spec.get("mechanical_params", {}) if k != "provenance")
        internal_set = sorted(
            k for k in set_keys
            if P.get(base_name(k), {}).get("audience") == "internal")
        # ONE policy (gen_deck.internal_override_findings), rendered here in the
        # intake gate's own vocabulary.
        phrase = {"restates": "restatement of a certified default",
                  "overrides": "override of a certified default",
                  "states": "setting of a certified default"}
        for kind, k, rel, detail in findings(internal_set, overrides, P, True, flat):
            if kind == "missing":
                issues.append(f"'{k}': internal-tier key set with no "
                              f"`internal_overrides` rationale -> unexplained "
                              f"{phrase[rel]}")
            elif kind == "placeholder":
                issues.append(f"'{k}': internal_overrides rationale is empty or a "
                              f"placeholder ({detail!r})")
            else:
                why = ("is not an internal-tier key" if kind == "not_internal"
                       else "is not set by this spec")
                issues.append(f"internal_overrides names '{k}', which {why} -> stale entry")
            unelicited += 1
        if internal_set:
            notes.append("internal-tier overrides explained in the case record: "
                         + ", ".join(internal_set))
    elif overrides:
        notes.append("internal_overrides present but the case-setup scripts are not "
                     "readable here -- the audience-tier audit was skipped")

    # --- LAYOUT-POSTURE ADVISORY (issue #305; warn-level, never a fail) ---
    # The exact ion-band partition measured a whole-step reduction on every
    # ionosphere class except the unzoned 2-D one, and the intent is expressed by
    # naming the iono_band_layout posture. A spec on a gain class that does not
    # name it is not wrong -- the historical layout is legal and bit-identical --
    # so this names the measurement and the posture and moves on.
    # The class predicate is evaluated on the RESOLVED image, not on the raw
    # spec: i_amr is normally supplied by the amr_static_band / amr_dynamic
    # package `fixes` rather than stated, so a raw read would see _amr == 0 on
    # every package-expressed AMR case and recommend a posture the model refuses.
    _res = dict(flat)
    if tools:
        try:
            _overlay, _ = tools[3].resolve(exc, bg, flat, packages=pkgs, notes=[])
            _res.update(_overlay)
        except Exception:                 # legality is gen_deck's verdict, not this gate's
            pass
    _ion = num(_res.get("i_ionosphere"), 0) or 0
    _amr = num(_res.get("i_amr"), 0) or 0
    _ny = num(_res.get("Ny"), 1) or 1
    _zoned_spec = bool((spec.get("mesh_design") or {}).get("k_interfaces")) or \
        (num(_res.get("k_interface1"), 0) or 0) > 0
    if _ion >= 1 and _amr == 0 and (_ny > 1 or _zoned_spec) and \
            "iono_band_layout" not in pkgs:
        notes.append("this is a measured-gain class for the exact ion-band "
                     "partition (-27% zoned 3-D, -7.0% unzoned 3-D, -4.1% zoned "
                     "2-D np96; issue #276) but `packages` does not name the "
                     "iono_band_layout posture -- consider adding it")

    # --- DIV-E provenance audit (+ ELICIT-REQUIRED tier check) ---
    for k, d in spec.get("physical_decisions", {}).items():
        p = d.get("provenance")
        if p not in PROV:
            issues.append(f"'{k}': provenance '{p}' invalid -> SILENT physical field"); silent += 1
        elif p == "defaulted" and not d.get("rationale"):
            issues.append(f"'{k}': defaulted with NO rationale -> silent default"); silent += 1
        # ELICIT-REQUIRED tier: a background/wind SOURCE field for this family must
        # be a user decision, never defaulted/derived. Fires only on a PRESENT
        # field (absence is the intake structured round's responsibility).
        if k in required and p != "user-stated":
            issues.append(f"'{k}': ELICIT-REQUIRED (source/package enum) but provenance is '{p}', not user-stated -> unelicited_required_field"); unelicited += 1
    pm_i, pm_s = plasma_mesh_audit(spec)
    issues.extend(pm_i); silent += pm_s
    checks.extend(plasma_mesh_field_check(spec))

    # --- grounded sanity checks ---
    lam = num(val(spec, "lambda_x")); Nx = num(val(spec, "Nx")); xL = num(val(spec, "xL"))
    if lam and Nx and xL:
        dx = xL / Nx; pts = lam / dx
        # The amplitude cut of the filters the deck arms: i_cleanse from the resolved image,
        # else the schema's default (set_labels.f through build_schema.py). Where neither
        # is readable, the larger cut, the armed one, is applied and the detail says so.
        cl, how = num(_res.get("i_cleanse")), "stated"
        if cl is None and tools:
            cl, how = num(tools[0].get("i_cleanse", {}).get("default")), "the default"
        if cl is None:
            cl, how = 1.0, "its default unreadable here: the armed cut applied"
        n_a = N_A_X[1 if cl else 0]
        checks.append((f"resolves lambda_x at the amplitude cut (>= {n_a} pts/wave, cleanse "
                       f"{'armed' if cl else 'off'})", pts >= n_a,
                       f"{pts:.0f} pts/wave (dx={dx:.0f} m); i_cleanse {cl:g} ({how})"))
        if n_a <= pts < N_P_X:
            notes.append(f"lambda_x holds {pts:.0f} points, below the propagation cut ({N_P_X}): the "
                         "group speed of that wave, hence its arrival, is not within 5 per cent "
                         "(convergence.md section 2)")

    # Decomposition: the run stage's launch_check.py is the one rule (its
    # check_values() on the spec's resolved image, the mesh_design interfaces
    # folded in), so the intake gate, the launch and the post-run reading judge
    # a rank count alike.  What the solver stops on FAILs here; an uneven split
    # the solver runs is a warn; a zoned deck or the exact ion-band partitioner
    # has no Nz rule (launch_check's note).
    ranks = val(spec, "ranks")
    lc = _launch_check()
    if ranks is not None and lc is not None:
        try:
            r_i = int(ranks)
            img = dict(_res)
            for i, k in enumerate((spec.get("mesh_design") or {})
                                  .get("k_interfaces") or [], 1):
                img.setdefault("k_interface%d" % i, k)
            lines, verdict = lc.check_values(lc.values_of(img), r_i,
                                             "the spec")
            name = "decomposition at ranks=%d (run/scripts/launch_check.py)" % r_i
            if verdict is None:
                checks.append((name, True, " ".join(
                    l.lstrip("#").strip() for l in lines)))
            elif verdict.status == lc.WARN:
                checks.append((name, False, verdict.text + " (advised, not "
                               "required: the solver runs this layout)",
                               "warn"))
            else:
                checks.append((name, False, verdict.text + " (required: the "
                               "solver stops on this layout)"))
        except (TypeError, ValueError):
            pass
    elif ranks is not None:
        notes.append("the run stage's launch_check.py is not importable here: "
                     "the rank count was not judged against the decomposition "
                     "rule")

    # Lower boundary of a terrain case (issue #945): the record's presence and
    # provenance count toward the two audit counters, its wall and regime are
    # grounded checks; it is not part of the ELICIT-REQUIRED set.
    if "terrain" in (exc or []):
        lb_i, lb_u, lb_s, lb_c, lb_n = lower_boundary_audit(spec, sys.argv[1], _res, tools)
        issues.extend(lb_i); unelicited += lb_u; silent += lb_s
        checks.extend(lb_c); notes.extend(lb_n)

    cfl0 = num(val(spec, "cfl0"))
    if cfl0 is not None:
        checks.append(("cfl0 <= 0.9 (a warning; the run is judged by its step rule, check-run)", cfl0 <= 0.9, f"cfl0={cfl0:g}", "warn"))

    # --- verdict ---
    fails = [c for c in checks if not c[1] and (len(c) < 4 or c[3] != "warn")]
    print(f"CASE-SPEC CHECK: {sys.argv[1]}")
    print(f"  {label}  anchor={spec.get('anchor_example')}  confirmed={spec.get('confirmed')}")
    for n in notes:
        print(f"    (i) {n}")
    print(f"  PROVENANCE AUDIT: silent_physical_inventions = {silent}")
    print(f"  ELICIT-REQUIRED AUDIT: unelicited_required_fields = {unelicited}"
          + (f"  (source/package enums must be user-stated: {', '.join(sorted(required))})" if required else ""))
    for i in issues:
        print(f"    - {i}")
    print("  SANITY CHECKS:")
    for c in checks:
        tag = "warn" if (len(c) >= 4 and c[3] == "warn") else ("PASS" if c[1] else "FAIL")
        print(f"    [{tag}] {c[0]}: {c[2]}")
    ready = (silent == 0 and unelicited == 0 and not fails)
    print("  >>> RESULT:", "READY for user confirm" if ready else "NOT READY (resolve the above)")
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main())
