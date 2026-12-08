"""The intake gates (spec_check.py) and the run gate (deck_check.py) under postures.

Two contracts are pinned here, both of them CLI contracts (exit code + report
lines), which is how spec_gate.sh consumes these scripts:

1. Every shipped case-spec passes its own intake gate. A reference case that fails
   the reference gate teaches the reader to ignore the gate, and the shipped specs
   are what an agent following the intake stage reads first.

2. A flag supplied by a POSTURE the spec names is checked against the deck exactly
   as a user-stated field is. Without this, expressing a case through a certified
   posture would remove those flags from the comparison, and the certified envelope
   would become the one part of the deck the run gate does not police -- the
   opposite of the direction the postures exist to move in.

Self-contained: every fixture is built under tmp_path from the shipped
NZ2D/W3_20250625/TwoWay example and the NZ2D mesh -- the two-way case, which
NAMES the certified envelope and recovery postures -- so no fixture data is
committed and the shipped decks
are never modified. A missing example deck fails the fixture.

Run from the repository root:
    bash skill/stages/develop/scripts/checks.sh file skill/stages/case-setup/tests/test_spec_tooling_postures.py
"""
import json
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
SPEC_CHECK = os.path.join(SKILL, "warmx", "scripts", "spec_check.py")
DECK_CHECK = os.path.join(SKILL, "warmx", "scripts", "deck_check.py")
EXAMPLES = os.path.join(SKILL, "examples")
NZ2D = os.path.join(EXAMPLES, "NZ2D")
SRC = os.path.join(NZ2D, "W3_20250625", "TwoWay")


def _specs():
    """Every shipped case-spec.json, at ANY example nesting depth.

    The depth is a property of the example group: a nested group carries its
    cases two levels below its mesh deck (NZ2D/W3_1536/<variant>/<direction>
    under W3_1536/, NZ2D/<window>/<direction>/<posture> under NZ2D/), and a
    fixed-depth scan silently leaves them out of this gate."""
    out = []
    if not os.path.isdir(EXAMPLES):
        return out
    for dirpath, dirnames, _fn in os.walk(EXAMPLES):
        dirnames[:] = sorted(d for d in dirnames
                             if not d.startswith(".") and d != "__pycache__")
        p = os.path.join(dirpath, "case-spec.json")
        if os.path.isfile(p):
            out.append((os.path.relpath(p, EXAMPLES).replace(os.sep, "/"), p))
    return sorted(out)


SPECS = _specs()


def run(script, *args):
    p = subprocess.run([sys.executable, script, *[str(a) for a in args]],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    return p.returncode, p.stdout


def counts(out):
    m = re.search(r"matched=(\d+)\s+hard-fail=(\d+)\s+placeholder=(\d+)\s+"
                  r"could-not-check=(\d+)", out)
    assert m, "no summary line in:\n%s" % out
    return {"matched": int(m.group(1)), "hard": int(m.group(2)),
            "ph": int(m.group(3)), "cnc": int(m.group(4))}


# --------------------------------------------------------------------------
# spec_check: the shipped reference cases pass the reference gate
# --------------------------------------------------------------------------
@pytest.mark.skipif(not SPECS, reason="no shipped case-spec")
@pytest.mark.parametrize("name,path", SPECS, ids=[n for n, _p in SPECS])
def test_shipped_spec_passes_its_own_intake_gate(name, path):
    rc, out = run(SPEC_CHECK, path)
    assert rc == 0, out
    assert "READY for user confirm" in out, out


def test_spec_check_package_vocabulary_comes_from_the_case_model():
    """spec_check rejects unknown package names, so its vocabulary must be the
    resolver's -- a name the generator accepts but this gate rejects is a false
    rejection of a valid case record. Read from case_model.json, not restated."""
    sys.path.insert(0, os.path.join(SKILL, "warmx", "scripts"))
    import spec_check
    model = os.path.join(SKILL, "stages", "case-setup", "case_model.json")
    pk = json.load(open(model))["axes"]["packages"]
    assert spec_check.KNOWN_PACKAGES == (set(pk["options"]) | set(pk["sub_options"]))


def test_spec_check_accepts_the_measurement_provenance_classes():
    """`measured` (a value adopted from a measurement record) and `corrected` (a
    value replaced after a defect in how it had been reached) are legitimate ways
    to reach a physical value, distinct from a user choice or a derivation."""
    sys.path.insert(0, os.path.join(SKILL, "warmx", "scripts"))
    import spec_check
    assert {"measured", "corrected"} <= spec_check.PROV


# --------------------------------------------------------------------------
# deck_check: a posture's flags are policed like user-stated ones
# --------------------------------------------------------------------------
POSTURE_KEYS = ("i_dycore", "theta_imp",
                "i_iono_floor_lock",
                "i_pencil_ion", "i_ipot_det_sum",
                # GUARDED: layout_invariant supplies it only under the IMEX
                # Krylov core, which the W3 deck runs. It is in this list
                # because a guarded key must stay inside the run gate exactly
                # like an unconditional one.
                "i_imp_det_sum")


@pytest.fixture()
def rundir(tmp_path):
    """A run dir carrying the shipped W3_20250625/TwoWay spec (the two-way
    case, which names the two certified postures) and its decks."""
    d = tmp_path / "run"
    d.mkdir()
    for src, name in ((SRC, "warmx.inp"), (SRC, "case-spec.json"),
                      (NZ2D, "grid.inp")):
        p = os.path.join(src, name)
        assert os.path.isfile(p), "the fixture input %s is missing" % p
        (d / name).write_text(open(p).read())
    # This case is a BRANCH: it restarts from its one-way trunk's first 2-h
    # frame, and deck_check refuses a run directory that cannot serve the
    # restart the deck names, so the fixture stages that committed pair
    # (header.<ext> is the container's commit record, written after the
    # payload) exactly as the operator stages it beside the trunk.
    nt = None
    for line in (d / "warmx.inp").read_text().splitlines():
        toks = re.split(r"[ \t,\r]+", line.strip())
        if len(toks) > 1 and toks[0] == "nt_restart":
            nt = int(float(toks[1]))
    if nt:
        (d / ("vel.%06d" % nt)).write_bytes(b"payload")
        (d / ("header.%06d" % nt)).write_text("#ckpt 2 x 1 1 1 %d\n" % nt)
    return d


def edit_deck(rundir, key, value):
    """Rewrite one keyword's value in the run dir's warmx.inp."""
    path = rundir / "warmx.inp"
    lines, hit = [], 0
    for line in path.read_text().splitlines():
        toks = re.split(r"[ \t,\r]+", line.strip())
        if toks and toks[0] == key and not line.startswith("#"):
            hit += 1
            line = "%s %s" % (key, value)
        lines.append(line)
    assert hit == 1, "%s appears %d times in the deck" % (key, hit)
    path.write_text("\n".join(lines) + "\n")


def drop_key(rundir, key):
    path = rundir / "warmx.inp"
    out, hit = [], 0
    for line in path.read_text().splitlines():
        toks = re.split(r"[ \t,\r]+", line.strip())
        if toks and toks[0] == key and not line.startswith("#"):
            hit += 1
            continue
        out.append(line)
    assert hit == 1, key
    path.write_text("\n".join(out) + "\n")


def test_the_shipped_case_passes_and_the_posture_flags_are_checked(rundir):
    rc, out = run(DECK_CHECK, rundir)
    assert rc == 0, out
    spec = json.load(open(rundir / "case-spec.json"))
    assert "iono_two_way_envelope" in spec["packages"]
    # every posture flag reports as matched, tagged with the posture that supplies it
    for key in POSTURE_KEYS:
        assert re.search(r"\[OK\]\s+%s \[posture:\w+\]" % key, out), (key, out)


@pytest.mark.parametrize("key,bad", [("theta_imp", "0.7"), ("i_dycore", "0"),
                                     ("i_iono_floor_lock", "0")])
def test_a_deck_that_departs_from_the_posture_hard_fails(rundir, key, bad):
    edit_deck(rundir, key, bad)
    rc, out = run(DECK_CHECK, rundir)
    assert rc == 1, out
    assert re.search(r"\[HARD-FAIL\] MISMATCH %s \[posture:" % key, out), out
    assert "drop the posture and state the flag" in out


def test_a_posture_flag_missing_from_the_deck_hard_fails(rundir):
    drop_key(rundir, "i_iono_floor_lock")
    rc, out = run(DECK_CHECK, rundir)
    assert rc == 1, out
    assert "user-stated field 'i_iono_floor_lock' ABSENT from deck" in out, out
    assert "supplied by the posture 'iono_two_way_safeguards'" in out, out


def test_dropping_the_posture_name_removes_its_flags_from_the_checked_set(rundir):
    """The control that shows the check is driven by the posture NAME: with the
    name removed and the flags not restated, the same tampered deck is no longer
    compared on them (and the report says so through its could-not-check count)."""
    with_posture = counts(run(DECK_CHECK, rundir)[1])
    spec = json.load(open(rundir / "case-spec.json"))
    spec["packages"] = [p for p in spec["packages"]
                        if p not in ("iono_two_way_envelope",
                                     "iono_two_way_safeguards",
                                     "iono_band_layout", "layout_invariant")]
    (rundir / "case-spec.json").write_text(json.dumps(spec, indent=2))
    without = counts(run(DECK_CHECK, rundir)[1])
    assert without["matched"] == with_posture["matched"] - len(POSTURE_KEYS)
    edit_deck(rundir, "theta_imp", "0.7")
    rc, out = run(DECK_CHECK, rundir)
    assert rc == 0, out                       # the drift is now outside the gate
    assert "theta_imp" not in out, out


@pytest.mark.parametrize("key,bad", [("i_pencil_ion", "0"),
                                     ("i_ipot_det_sum", "0"),
                                     ("i_imp_det_sum", "0")])
def test_the_layout_posture_keys_are_policed_like_the_envelope(rundir, key, bad):
    """The #305 migration moved three keys out of mechanical_params and into two
    postures. They must stay inside the run gate: a deck that departs from them
    hard-fails naming the supplying posture, exactly as before the migration,
    when the spec stated them outright."""
    edit_deck(rundir, key, bad)
    rc, out = run(DECK_CHECK, rundir)
    assert rc == 1, out
    assert re.search(r"\[HARD-FAIL\] MISMATCH %s \[posture:" % key, out), out


def test_the_guarded_key_leaves_the_gate_when_its_guard_does_not_hold(rundir):
    """The control for the guard itself: with the core moved off IMEX Krylov the
    posture no longer supplies i_imp_det_sum (check_inputs refuses that key
    there), so the gate must stop comparing it rather than demand a key the
    posture does not supply."""
    spec = json.load(open(rundir / "case-spec.json"))
    spec["packages"] = [p for p in spec["packages"]
                        if p not in ("iono_two_way_envelope",)]
    spec["packages"].append("explicit")
    # the fixture is a TWO-WAY spec, and check_inputs refuses two-way unless the
    # core is i_dycore=1, so the arm moves the case to one-way
    # first: iono_two_way_safeguards stays because it is core-independent, and a
    # one-way case outside the Krylov core is exactly the shape it exists for
    spec["physical_decisions"]["i_ionosphere"]["value"] = 1
    (rundir / "case-spec.json").write_text(json.dumps(spec, indent=2))
    _rc, out = run(DECK_CHECK, rundir)
    assert not re.search(r"i_imp_det_sum \[posture:", out), out
    assert re.search(r"i_ipot_det_sum \[posture:layout_invariant\]", out), out


# --------------------------------------------------------------------------
# spec_check: the internal-tier rationale channel and the layout advisory
# --------------------------------------------------------------------------
def _spec_copy(tmp_path, mutate=None):
    spec = json.load(open(os.path.join(SRC, "case-spec.json")))
    if mutate:
        mutate(spec)
    p = tmp_path / "case-spec.json"
    p.write_text(json.dumps(spec, indent=2))
    return p


def test_an_internal_key_without_a_rationale_is_a_hard_fail(tmp_path):
    """The tier feedback loop: an internal-tier key carries a certified default,
    so a case that sets one must say why."""
    p = _spec_copy(tmp_path, lambda s: s["internal_overrides"].pop("i_hdr_stamp"))
    rc, out = run(SPEC_CHECK, p)
    assert rc == 1, out
    assert "i_hdr_stamp" in out and "internal_overrides" in out, out
    assert "NOT READY" in out, out


def test_a_placeholder_rationale_is_a_hard_fail(tmp_path):
    p = _spec_copy(tmp_path,
                   lambda s: s["internal_overrides"].update({"i_hdr_stamp": "TBD"}))
    rc, out = run(SPEC_CHECK, p)
    assert rc == 1, out
    assert "placeholder" in out, out


def test_a_stale_internal_override_entry_is_a_hard_fail(tmp_path):
    """Both directions: an entry naming a key the spec does not set, and one
    naming a key that is not internal-tier.

    i_seam_budget is the stale-entry vehicle because it is internal-tier and the
    shipped spec does not state it (the spec DOES state i_prof, the per-phase
    profiler)."""
    p = _spec_copy(tmp_path,
                   lambda s: s["internal_overrides"].update(
                       {"i_seam_budget": "unused"}))
    rc, out = run(SPEC_CHECK, p)
    assert rc == 1, out
    assert "i_seam_budget" in out and "not set by this spec" in out, out
    p = _spec_copy(tmp_path,
                   lambda s: s["internal_overrides"].update({"cfl0": "not internal"}))
    rc, out = run(SPEC_CHECK, p)
    assert rc == 1, out
    assert "cfl0" in out and "not an internal-tier key" in out, out


def test_the_layout_posture_advisory_is_a_note_not_a_fail(tmp_path):
    """A zoned ionosphere spec that does not name iono_band_layout is a
    measured-gain class: the gate names the measurement and the posture, and
    still reports READY (the historical layout is legal and bit-identical)."""
    p = _spec_copy(tmp_path,
                   lambda s: s.__setitem__("packages",
                                           [x for x in s["packages"]
                                            if x != "iono_band_layout"]))
    rc, out = run(SPEC_CHECK, p)
    assert rc == 0, out
    assert "iono_band_layout" in out and "measured-gain class" in out, out
    assert "READY for user confirm" in out, out
    # and it stays silent on the shipped spec, which names the posture
    rc, out = run(SPEC_CHECK, os.path.join(SRC, "case-spec.json"))
    assert rc == 0 and "measured-gain class" not in out, out


@pytest.mark.parametrize("cleanse,pts,rc,fail,note", [
    # the cleanse off: amplitude cut 8, propagation cut 24
    (0, 4, 1, True, False), (0, 12, 0, False, True), (0, 30, 0, False, False),
    # the cleanse armed, stated or left to its default: amplitude cut 16
    (1, 12, 1, True, False), (1, 20, 0, False, True), (1, 30, 0, False, False),
    (None, 12, 1, True, False), (None, 20, 0, False, True), (None, 30, 0, False, False)])
def test_lambda_x_is_read_against_the_two_cuts(tmp_path, cleanse, pts, rc, fail, note):
    """lambda_x below the amplitude cut of the filters the deck arms is a hard fail (16
    points with the cleanse armed, its default, 8 with it off); between the two cuts the
    spec is READY with a note that the wave's group speed is not within 5 per cent; at
    or above the propagation cut there is no note (convergence.md section 2)."""
    def mutate(s):
        dx = s["mechanical_params"]["xL"] / s["mechanical_params"]["Nx"]
        s["physical_decisions"]["lambda_x"] = {"value": pts * dx, "provenance": "user-stated"}
        s["physical_decisions"].pop("i_cleanse", None)
        s["mechanical_params"].pop("i_cleanse", None)
        if cleanse is not None:
            s["physical_decisions"]["i_cleanse"] = {"value": cleanse, "provenance": "user-stated"}
    rc_out, out = run(SPEC_CHECK, _spec_copy(tmp_path, mutate))
    assert rc_out == rc, out
    cut = "(>= %d pts/wave, cleanse %s)" % ((8, "off") if cleanse == 0 else (16, "armed"))
    assert cut in out, out
    assert ("i_cleanse %d (%s)" % (0 if cleanse == 0 else 1,
                                   "the default" if cleanse is None else "stated")) in out, out
    assert ("[FAIL] resolves lambda_x at the amplitude cut" in out) == fail, out
    assert ("below the propagation cut" in out) == note, out


def test_a_spec_that_contradicts_its_own_posture_is_reported(rundir):
    """A spec naming a posture AND restating one of its flags at a different value
    contradicts itself; gen_deck refuses the pairing, and the run gate names it
    rather than silently preferring one side."""
    spec = json.load(open(rundir / "case-spec.json"))
    spec["physical_decisions"]["theta_imp"] = {"value": 0.9,
                                              "provenance": "user-stated"}
    (rundir / "case-spec.json").write_text(json.dumps(spec, indent=2))
    rc, out = run(DECK_CHECK, rundir)
    assert rc == 1, out
    assert "the case record contradicts itself" in out, out


def test_the_fallback_package_vocabulary_matches_the_registry():
    """`_known_packages()` reads case_model.json and falls back to a literal set
    when the mirror is missing or reshaped. Only the READ half was pinned, so a
    package present in the model but absent from the literal would be accepted by
    the generator and rejected as an unknown name by this gate in any tree
    without the mirror. Pin the literal too."""
    sys.path.insert(0, os.path.join(SKILL, "warmx", "scripts"))
    import spec_check
    model = os.path.join(SKILL, "stages", "case-setup", "case_model.json")
    pk = json.load(open(model))["axes"]["packages"]
    want = set(pk["options"]) | set(pk["sub_options"])
    assert spec_check._FALLBACK_PACKAGES == want, (
        "the offline fallback vocabulary drifted from the registry: missing %s, "
        "extra %s" % (sorted(want - spec_check._FALLBACK_PACKAGES),
                      sorted(spec_check._FALLBACK_PACKAGES - want)))


def test_the_layout_advisory_reads_the_resolved_selection(tmp_path):
    """The advisory's class predicate must see a flag a PACKAGE supplies, not
    only one the spec states. `i_amr` normally arrives from amr_static_band /
    amr_dynamic `fixes`, so a raw read makes every package-expressed AMR case
    look unrefined and recommends iono_band_layout -- which the routing rows
    refuse under AMR. The gate must not name a selection the generator rejects."""
    spec = json.load(open(os.path.join(SRC, "case-spec.json")))
    spec["packages"] = [p for p in spec["packages"] if p != "iono_band_layout"]
    spec["packages"].append("amr_dynamic")
    spec["mechanical_params"]["Ny"] = 64
    spec["mechanical_params"]["amr_ind"] = 3
    p = tmp_path / "case-spec.json"
    p.write_text(json.dumps(spec, indent=2))
    _rc, out = run(SPEC_CHECK, p)
    assert "measured-gain class" not in out, out
    # the control: with no AMR package the same spec IS a measured-gain class
    spec["packages"] = [x for x in spec["packages"] if x != "amr_dynamic"]
    p.write_text(json.dumps(spec, indent=2))
    _rc, out = run(SPEC_CHECK, p)
    assert "measured-gain class" in out, out


def test_a_posture_the_run_gate_cannot_expand_is_reported_not_dropped(rundir):
    """deck_check widens its checked set through the case model, so every path
    on which the expansion degrades NARROWS the gate. Those paths deliberately
    do not hard-fail (an infrastructure problem is not a deck defect), but they
    must reach the could-not-check channel the file already documents, or a
    reshaped mirror silently turns the run gate into a weaker gate that still
    prints PASS."""
    spec = json.load(open(rundir / "case-spec.json"))
    spec["packages"] = list(spec["packages"]) + ["not_a_package"]
    (rundir / "case-spec.json").write_text(json.dumps(spec, indent=2))
    rc, out = run(DECK_CHECK, rundir)
    assert rc == 0, out
    assert "not_a_package" in out and "case_model.json" in out, out
    assert counts(out)["cnc"] >= 1, out


def test_posture_fixes_reports_each_degradation(monkeypatch, tmp_path):
    """The three degradation paths of deck_check.posture_fixes, driven directly:
    an unreadable mirror, an unimportable model_io, and a guard that raises."""
    sys.path.insert(0, os.path.join(SKILL, "warmx", "scripts"))
    import deck_check

    notes = []
    monkeypatch.setattr(deck_check, "_MODEL_JSON", str(tmp_path / "absent.json"))
    assert deck_check.posture_fixes(["iono_two_way_envelope"], {}, notes) == {}
    assert any("case_model.json unreadable" in n for n in notes), notes

    monkeypatch.undo()
    notes = []
    monkeypatch.setitem(sys.modules, "model_io", None)   # import model_io -> raises
    got = deck_check.posture_fixes(["layout_invariant"], {}, notes)
    assert "i_ipot_det_sum" in got and "i_imp_det_sum" not in got
    assert any("model_io unavailable" in n and "i_imp_det_sum" in n
               for n in notes), notes


# --------------------------------------------------------------------------
# spec_check: the decomposition is launch_check.py's rule (one authority)
# --------------------------------------------------------------------------
W3_OW = os.path.join(EXAMPLES, "NZ2D", "W3_20250625", "OneWay",
                     "case-spec.json")


@pytest.mark.parametrize("band,ranks,rc,want", [
    # single-zone, the exact ion-band partition armed by the posture: no Nz
    # rule (the W3 runs of record ran np 96 on Nz 432); before the repair a
    # hard FAIL 'Nz % ranks == 0' blocked spec_gate at np 96
    (True, 96, 0, "[PASS] decomposition at ranks=96"),
    # the historical slab layout: an uneven split the solver runs is advised
    # against, never required
    (False, 96, 0, "(advised, not required: the solver runs this layout)"),
    # a layout the solver stops on stays a FAIL
    (False, 500, 1, "(required: the solver stops on this layout)"),
])
def test_spec_check_decomposition_defers_to_launch_check(tmp_path, band, ranks,
                                                          rc, want):
    def mutate(s):
        for k in ("k_interface1", "k_interface2", "k_interface3"):
            s["mechanical_params"].pop(k, None)
        s["mechanical_params"]["ranks"] = ranks
        if not band:
            s["packages"] = [p for p in s["packages"] if p != "iono_band_layout"]
    spec = json.load(open(W3_OW))
    mutate(spec)
    p = tmp_path / "case-spec.json"
    p.write_text(json.dumps(spec, indent=2))
    got, out = run(SPEC_CHECK, p)
    assert got == rc, out
    assert want in out, out
    assert "Nz % ranks == 0" not in out, out


@pytest.mark.skipif(not os.path.isfile(W3_OW), reason="no W3 OneWay spec")
@pytest.mark.parametrize("where,mutate,want", [
    ("background", lambda s: s.update({"background": {"primary": "analytic"}}),
     "unknown background 'analytic' (valid: column, lattice)"),
    ("mechanical_params", lambda s: s["mechanical_params"].update({"i_read_w": 2}),
     "unknown keyword(s): i_read_w"),
    ("physical_decisions",
     lambda s: s["physical_decisions"].update({"grav": {"value": 9.81}}),
     "unknown keyword(s): grav"),
])
def test_spec_check_refuses_a_name_the_model_does_not_hold(tmp_path, where, mutate,
                                                           want):
    """A background the case model does not list, and a key that names no solver
    label (the generator's own rule, gen_deck.unknown_spec_keys()), leave the
    spec NOT READY."""
    spec = json.load(open(W3_OW))
    mutate(spec)
    p = tmp_path / "case-spec.json"
    p.write_text(json.dumps(spec, indent=2))
    got, out = run(SPEC_CHECK, p)
    assert got == 1, out
    assert want in out and "NOT READY" in out, out


def test_spec_check_background_vocabulary_comes_from_the_case_model():
    sys.path.insert(0, os.path.join(SKILL, "warmx", "scripts"))
    import spec_check
    model = os.path.join(SKILL, "stages", "case-setup", "case_model.json")
    bg = json.load(open(model))["axes"]["background"]
    assert spec_check.KNOWN_BACKGROUNDS == set(bg["options"]) == {"column", "lattice"}


@pytest.mark.skipif(not os.path.isfile(W3_OW), reason="no W3 OneWay spec")
@pytest.mark.parametrize("ranks,why", [(3, "num_procs >= zones"),
                                       (4, "cannot place 4 ranks"),
                                       (5, None)])
def test_spec_check_refuses_fewer_ranks_than_zones(tmp_path, ranks, why):
    """The W3 spec's four zones need at least one rank each (check_inputs.f,
    num_procs >= zones): three ranks FAIL as a layout the solver stops on;
    four FAIL too, since the exact ion-band partitioner cannot hold the
    286-level zone 1 on one pencil within f_pencil_ncap (the solver's
    refusal); five pass to the partitioner's note."""
    spec = json.load(open(W3_OW))
    spec["mechanical_params"]["ranks"] = ranks
    p = tmp_path / "case-spec.json"
    p.write_text(json.dumps(spec, indent=2))
    got, out = run(SPEC_CHECK, p)
    assert ("num_procs >= zones" in out) == (ranks == 3), out
    if why:
        assert got == 1, out
        assert why in out, out
        assert "(required: the solver stops on this layout)" in out, out
    else:
        assert "[PASS] decomposition at ranks=%d" % ranks in out, out


# --------------------------------------------------------------------------
# deck_check: i_grid of warmx.inp and grid.inp, one code table
# --------------------------------------------------------------------------

def _set_mesh_i_grid(rundir, line):
    """Replace grid.inp's i_grid line by `line` (None drops it)."""
    path = rundir / "grid.inp"
    out, hit = [], 0
    for raw in path.read_text().splitlines():
        toks = re.split(r"[ \t,\r]+", raw.strip())
        if toks and toks[0].lower() == "i_grid" and not raw.startswith("#"):
            hit += 1
            if line is not None:
                out.append(line)
            continue
        out.append(raw)
    assert hit == 1, "grid.inp states i_grid %d times" % hit
    path.write_text("\n".join(out) + "\n")


def test_the_terrain_grid_inp_matches_the_deck_class_and_its_trailer_is_quiet(
        rundir):
    """The shipped terrain pair states i_grid 2 in both decks; grid.inp's
    data_path line after its blank line is the one trailer grid_generation
    reads, so it is not reported as ignored content."""
    assert "data_path" in (rundir / "grid.inp").read_text()
    rc, out = run(DECK_CHECK, rundir)
    assert rc == 0, out
    assert "i_grid MISMATCH" not in out
    assert "grid.inp" not in " ".join(l for l in out.splitlines()
                                       if "IGNORED" in l), out


def test_a_grid_inp_of_another_class_hard_fails(rundir):
    _set_mesh_i_grid(rundir, "i_grid 1")
    rc, out = run(DECK_CHECK, rundir)
    assert rc == 1, out
    assert re.search(r"i_grid MISMATCH: warmx.inp states 2 \(terrain-following\) "
                     r"but grid.inp builds 1 \(Cartesian\)", out), out


def test_an_absent_grid_inp_i_grid_is_the_cartesian_default(rundir):
    """grid.inp's i_grid defaults to 1, so a terrain deck beside a grid.inp
    with no i_grid line is a class mismatch, named as the default."""
    _set_mesh_i_grid(rundir, None)
    rc, out = run(DECK_CHECK, rundir)
    assert rc == 1, out
    assert "builds 1 (Cartesian, its default)" in out, out


def test_a_code_outside_the_table_is_named(rundir):
    _set_mesh_i_grid(rundir, "i_grid 3")
    rc, out = run(DECK_CHECK, rundir)
    assert rc == 1, out
    assert "i_grid 3 in grid.inp is no class of the code table" in out, out
