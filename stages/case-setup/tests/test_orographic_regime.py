"""The orographic regime of a terrain case (orographic_regime.py) and the lower-boundary
record of its specification (spec_check.py), issue #945.

Every input is planted under tmp_path: a ridge h a^2/(x^2 + a^2) across x on a mesh of one
cell in y (a grid.dat with its generation-1 header record) and a one-column lattice
background.neutral of three hourly frames (one composition row, gamma 1.4 and R 287,
written by assimilation/scripts/wind_file.py), whose wind and temperature profiles are chosen so
that the expected regime follows from the profile itself: a subcritical ridge reads PASS,
a supercritical one warn, a frame set in which one frame alone reverses the wind states that
frame's reversal and no other, and a sheared near-ground column reads a Richardson warn.
The specification tests copy one shipped terrain specification (skipped where the example
tree is absent), keep its records that name a deck parameter, and plant the record and the
files beside it.  One test reads the committed terrain-box fixtures of the validate stage
against the advisory the solver printed for them.

Run from the repository root:
    bash skill/stages/develop/scripts/checks.sh file skill/stages/case-setup/tests/test_orographic_regime.py
"""
import copy
import json
import math
import os
import subprocess
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
TOOL = os.path.join(SKILL, "stages", "case-setup", "scripts", "orographic_regime.py")
SPEC_CHECK = os.path.join(SKILL, "warmx", "scripts", "spec_check.py")
ASSETS = os.path.join(SKILL, "stages", "validate", "assets")
TERRAIN_SPEC = os.path.join(SKILL, "examples", "NZ2D", "W3_1536", "SingleZone", "OneWay",
                            "case-spec.json")

import orographic_regime as OR  # noqa: E402  (conftest puts the scripts on the path)
import src_tree  # noqa: E402
import grid_io  # noqa: E402  (orographic_regime puts the postprocess scripts on the path)

NX, NY, NZ = 80, 1, 60
A_RIDGE = 5000.0
Z_LEVELS = np.linspace(0.0, 40000.0, 161)       # the file's levels, 250 m apart


def plant_mesh(d, h):
    """The ridge h a^2/(x^2 + a^2) across x (1-km nodes over -/+40 km), one cell in y,
    500-m rows to 30 km, written with its header record."""
    x = np.linspace(-40000.0, 40000.0, NX + 1)
    y = np.array([0.0, 1000.0])
    z = np.linspace(0.0, 30000.0, NZ + 1)
    prof = h * A_RIDGE ** 2 / (x ** 2 + A_RIDGE ** 2)
    zb = np.vstack([prof, prof])
    return grid_io.write_mesh(os.path.join(d, "grid.dat"), x, y, z, zb)


def temperature(z):
    """A standard troposphere: 288 K less 6.5 K/km to 11 km, isothermal above."""
    return np.where(z < 11000.0, 288.0 - 0.0065 * z, 288.0 - 0.0065 * 11000.0)


def plant_wind(d, frames, form="lattice"):
    """A one-column lattice background.neutral of len(frames) hourly frames; frames[n]
    is the function z -> U of frame n + 1 (V = 0), or z -> (U, V), T of temperature(), p
    hydrostatic; with `form` 'column', a static column background.neutral of frame 1."""
    import wind_file
    nt, nz = len(frames), Z_LEVELS.size
    T = temperature(Z_LEVELS)
    q = 9.81 / (287.0 * T)
    lnp = np.concatenate([[0.0], np.cumsum(0.5 * (q[1:] + q[:-1]) * np.diff(Z_LEVELS))])
    P = 1.0e5 * np.exp(-lnp)
    body = np.zeros((nt, 4, nz, 1, 1))
    for n, fn in enumerate(frames):
        uv = fn(Z_LEVELS)
        u, v = uv if isinstance(uv, tuple) else (uv, np.zeros(nz))
        body[n, :, :, 0, 0] = [u, v * np.ones(nz), T, P]
    p = os.path.join(d, "background.neutral")
    comp = [(0.0, 1.4, 287.0)]
    if form == "column":
        rows = [(z, body[0, 0, k, 0, 0], body[0, 1, k, 0, 0], T[k])
                for k, z in enumerate(Z_LEVELS)]
        wind_file.write_column(p, comp, static=(("z", "u", "v", "T"), rows))
        return p
    blk = wind_file.lattice_block("PLANT", -1, (0.0, float(nt - 1)), (1, 1, nz, nt),
                                  ((170.1, 170.1), (-43.6, -43.6), (0.0, 40.0)))
    wind_file.write_lattice(p, wind_file.lattice_text(blk, comp), [], body)
    return p


def deck(**over):
    vals = {"Nx": NX, "Ny": NY, "Nz": NZ, "i_grid": 2, "z1_fade": 15000.0,
            "n_frame0_w": 1, "t_finish": 7200.0, "i_coriolis": 0}
    vals.update(over)
    return OR.deck_values(vals)


def case(tmp_path, h, frames, form="lattice", **over):
    d = str(tmp_path)
    plant_mesh(d, h)
    plant_wind(d, frames, form)
    return OR.regime_of_dir(d, deck(**over))


def sheared(u0, s):
    return lambda z: u0 + s * z


# ------------------------------------------------------------------ the regime

def test_a_subcritical_ridge_reads_pass_and_its_advisory_is_the_columns(tmp_path):
    rec = case(tmp_path, 100.0, [sheared(10.0, 1e-3)] * 3)
    assert rec["classes"] == {"Nh_U": "PASS", "richardson": "PASS"}
    assert rec["terrain"]["h_m"] == pytest.approx(100.0 * (1 - A_RIDGE ** 2 /
                                                           (40000.0 ** 2 + A_RIDGE ** 2)))
    assert rec["terrain"]["half_width_m"] == pytest.approx(A_RIDGE, rel=2e-2)
    adv = rec["advisory"]["at_start"]
    # U of the first row centre at or above zc_max2 on the corner column, N of the
    # troposphere's lapse rate: (g/T)(dT/dz + g/c_p) with c_p = 1.4 * 287 / 0.4
    n_trop = math.sqrt(9.81 / 285.0 * (-0.0065 + 9.81 / 1004.5))
    assert adv["N_per_s"] == pytest.approx(n_trop, rel=2e-2)
    assert 10.0 < adv["U_m_per_s"] < 11.0
    assert adv["Nh_U"] == pytest.approx(adv["N_per_s"] * adv["h_m"] / adv["U_m_per_s"],
                                        rel=1e-5)
    assert rec["inputs"]["frames"] == [1, 3]
    assert rec["withheld"]["rossby"].startswith("rotation is not armed")


def test_a_supercritical_ridge_reads_warn_and_never_a_refusal(tmp_path):
    rec = case(tmp_path, 2000.0, [sheared(5.0, 1e-3)] * 3)
    assert rec["classes"]["Nh_U"] == "warn"
    assert rec["advisory"]["Nh_U"][0] > 1.0
    # the three conventions see the wind at three heights of a sheared column: the ratio
    # between them is the largest over the smallest U
    con = rec["continuum"]
    assert con["U_layer_m_per_s"][0] < con["U_crest_m_per_s"][0]
    assert rec["u_convention_ratio"] >= \
        con["U_crest_m_per_s"][0] / con["U_layer_m_per_s"][0] * (1 - 1e-6)
    assert OR.main([str(tmp_path), "--deck", os.devnull]) == 1     # an empty deck
    with open(os.path.join(str(tmp_path), "warmx.inp"), "w") as f:
        f.write("".join("%s %s\n" % kv for kv in (
            ("Nx", NX), ("Ny", NY), ("Nz", NZ), ("i_grid", 2), ("z1_fade", 15000.0),
            ("t_finish", 7200.0))))
    assert OR.main([str(tmp_path)]) == 0


def test_a_reversal_in_one_frame_alone_is_stated_with_its_one_frame(tmp_path):
    rec = case(tmp_path, 500.0, [sheared(10.0, 1e-3), sheared(10.0, -1e-3),
                                 sheared(10.0, 1e-3)])
    rev = rec["reversals"]
    assert len(rev) == 1, rev
    assert rev[0]["component"] == "U_n" and rev[0]["frames"] == 1
    assert rev[0]["z_lo_m"] == pytest.approx(10000.0, abs=1.0)
    # the advisory over the window covers the reversing frame, the advisory at the start
    # the first frame alone
    assert rec["advisory"]["U_m_per_s"][0] < rec["advisory"]["at_start"]["U_m_per_s"]


def test_a_window_of_one_frame_reads_that_frame_alone(tmp_path):
    rec = case(tmp_path, 500.0, [sheared(10.0, 1e-3), sheared(10.0, -1e-3),
                                 sheared(10.0, 1e-3)], t_finish=1800.0)
    assert rec["inputs"]["frames"] == [1, 2]
    rec = case(tmp_path, 500.0, [sheared(10.0, 1e-3)] * 3, n_frame0_w=3, t_finish=600.0)
    assert rec["inputs"]["frames"] == [3, 3]
    assert rec["inputs"]["advisory_frame"] == 3


def test_a_restart_reads_the_advisory_at_its_headers_time(tmp_path):
    d = str(tmp_path)
    plant_mesh(d, 500.0)
    # frames not linear in time, so a blend from the wrong frame pair is told apart
    plant_wind(d, [sheared(10.0, 1e-3), sheared(14.0, 1e-3), sheared(30.0, 1e-3)])
    with open(os.path.join(d, "header.000005"), "w") as f:
        f.write("# u_component_order rho_u rho_v rho_w E_t rho\n time  5400.0\n")
    rec = OR.regime_of_dir(d, deck(i_restart=1, nt_restart=5))
    assert rec["inputs"]["advisory_frame"] == pytest.approx(2.5)
    assert rec["inputs"]["frames"] == [2, 3]
    u_mid = rec["advisory"]["at_start"]["U_m_per_s"]
    # halfway between frames 2 and 3: 22 m/s at the ground plus the shear to the row
    # (an extrapolation from frame 2 alone would read 14 + 1.5 * 16 = 38 m/s there)
    assert 22.0 < u_mid < 23.5
    rec = OR.regime_of_dir(d, deck(i_restart=1, nt_restart=6))
    assert "advisory_at_start" in rec["withheld"]
    assert rec["advisory"]["at_start"] is None


HDR3 = {"Ntwind": 3, "dt_wind": 3600.0}


def test_a_fresh_start_at_t_initial_reads_the_clocks_pair_there(tmp_path):
    """A fresh start at t_initial 5400 reads the pair at 5400 as a restart there does
    (background_adjust.f bak_clock(), evaluated at t_initial on a fresh start)."""
    d = str(tmp_path)
    plant_mesh(d, 500.0)
    plant_wind(d, [sheared(10.0, 1e-3), sheared(14.0, 1e-3), sheared(30.0, 1e-3)])
    rec = OR.regime_of_dir(d, deck(t_initial=5400.0))
    assert rec["inputs"]["advisory_frame"] == pytest.approx(2.5)
    assert rec["inputs"]["frames"] == [2, 3]
    assert 22.0 < rec["advisory"]["at_start"]["U_m_per_s"] < 23.5


def test_the_clock_holds_at_n_frame0_w_before_the_onset():
    """Before t_adjust_wind the pair is held at n_frame0_w, fresh or restarted, never at
    an earlier frame of the file."""
    for restart in (0, 1):
        dk = deck(n_frame0_w=2, t_adjust_wind=1800.0, i_restart=restart, t_initial=600.0)
        assert OR._frames(dk, HDR3, 600.0) == (2, 3, (2, 0.0), None)
    assert OR._bak_clock(1800.0, 3, 2, 3600.0, 1800.0) == (2, 0.0)
    assert OR._bak_clock(3600.0, 3, 2, 3600.0, 1800.0) == (2, 0.5)


def test_the_held_clock_is_clamped_at_the_last_frame():
    """n_frame0_w past the file's last frame (admitted): before the onset the clock holds the
    last frame, as bak_clock() clamps it, and the window reads that frame."""
    assert OR._bak_clock(600.0, 3, 5, 3600.0, 1800.0) == (3, 0.0)
    for restart in (0, 1):
        dk = deck(n_frame0_w=5, t_adjust_wind=1800.0, i_restart=restart, t_initial=600.0)
        fa, hi, (fb, b), _ = OR._frames(dk, HDR3, 600.0)
        assert (fa, hi, fb, b) == (3, 3, 3, 0.0)


def test_the_clock_crosses_a_frame_time_under_the_solvers_tolerance():
    """At a frame time, and within bak_cross_tol() below it, the pair is the next one;
    one tolerance further below it is the earlier pair at its end."""
    assert OR._bak_clock(3600.0, 3, 1, 3600.0, 0.0) == (2, 0.0)
    assert OR._bak_clock(3600.0 - 1.0e-12, 3, 1, 3600.0, 0.0) == (2, 0.0)
    fa, b = OR._bak_clock(3600.0 - 1.0e-9, 3, 1, 3600.0, 0.0)
    assert fa == 1 and b == pytest.approx(1.0)
    assert OR._bak_clock(5400.0, 1, 1, 3600.0, 0.0) == (1, 0.0)        # one frame


def test_the_clock_holds_at_the_last_frame_past_it():
    assert OR._bak_clock(9000.0, 3, 1, 3600.0, 0.0) == (3, 0.0)
    assert OR._bak_clock(7200.0, 3, 1, 3600.0, 0.0) == (3, 0.0)
    dk = deck(t_initial=9000.0, t_finish=12000.0)
    assert OR._frames(dk, HDR3, 9000.0) == (3, 3, (3, 0.0), None)


def test_a_sheared_ground_layer_reads_a_richardson_warn(tmp_path):
    rec = case(tmp_path, 500.0, [lambda z: np.minimum(0.04 * z, 30.0 + 1e-3 * z)] * 3)
    assert rec["classes"]["richardson"] == "warn"
    assert rec["richardson"]["min"] < OR.RI_CRIT
    assert rec["richardson"]["z_m"] < 500.0


def test_a_wind_that_grows_with_height_decreases_the_scorer_parameter(tmp_path):
    rec = case(tmp_path, 1000.0, [sheared(5.0, 2e-3)] * 3)
    sc = rec["scorer"]
    assert sc["frames_formed"] == 3 and sc["decreases_in_frames"] == 3
    assert sc["l2_lower_per_m2"][0] > sc["l2_upper_per_m2"][1]


def test_rotation_states_the_rossby_number_and_the_two_dimensional_projection(tmp_path):
    rec = case(tmp_path, 500.0, [sheared(10.0, 1e-3)] * 3, i_coriolis=1,
               omega_earth=7.2921e-5, lat_ref=-45.0)
    f = 2 * 7.2921e-5 * math.sin(math.radians(-45.0))
    assert rec["rossby"]["f_per_s"] == pytest.approx(f, rel=1e-5)
    lo, hi = rec["rossby"]["Ro_crest"]
    assert lo == pytest.approx(rec["continuum"]["U_crest_m_per_s"][0]
                               / (abs(f) * rec["terrain"]["half_width_m"]), rel=1e-4)
    assert rec["source_wind"]["transect_speed_fraction"] == [1.0, 1.0]   # V = 0


def test_the_classes_hold_their_boundaries():
    """N h/U = 1 is the last PASS of the nonlinearity class and Ri = 0.25 the first PASS
    of the Richardson class; the next representable value beyond each reads warn."""
    assert OR.nh_u_class([0.3, 1.0]) == "PASS"
    assert OR.nh_u_class([0.3, math.nextafter(1.0, 2.0)]) == "warn"
    assert OR.nh_u_class([]) is None
    assert OR.RI_CRIT == 0.25
    assert OR.richardson_class(0.25) == "PASS"
    assert OR.richardson_class(math.nextafter(0.25, 0.0)) == "warn"


def test_a_latitude_longitude_file_is_rotated_into_the_domain(tmp_path):
    """u' = u cos(rot) - v sin(rot) at rot_coords 30 on the planted i_grid -1 file."""
    rec = case(tmp_path, 500.0, [lambda z: (10.0 + 1e-3 * z, 5.0)] * 3, rot_coords=30.0)
    zt = rec["terrain"]["zb_top_m"]
    c, s = math.cos(math.radians(30.0)), math.sin(math.radians(30.0))
    want = (10.0 + 1e-3 * zt) * c - 5.0 * s
    assert rec["continuum"]["U_crest_m_per_s"][0] == pytest.approx(want, rel=1e-4)
    assert rec["continuum"]["U_crest_m_per_s"][1] == pytest.approx(want, rel=1e-4)


def test_a_quantity_that_cannot_be_formed_is_withheld_with_its_reason(tmp_path):
    rec = case(tmp_path, 500.0, [sheared(10.0, 1e-3)] * 3, form="column")
    assert "advisory" not in rec
    assert "a column background.neutral" in rec["withheld"]["wind"], rec["withheld"]
    assert rec["terrain"]["h_m"] > 0 and rec["resolution"]["cells_per_half_width"] > 0
    assert rec["classes"] == {"Nh_U": None, "richardson": None}
    os.remove(os.path.join(str(tmp_path), "background.neutral"))
    rec = OR.regime_of_dir(str(tmp_path), deck())
    assert "background.neutral is not staged" in rec["withheld"]["wind"]
    with pytest.raises(OR.RegimeError, match="flat"):
        case(tmp_path, 0.0, [sheared(10.0, 1e-3)] * 3)


def test_compare_holds_the_stated_relative_tolerance():
    rec = {"advisory": {"Nh_U": [2.0, 3.0]}, "inputs": {"grid.dat": "a"}}
    near = copy.deepcopy(rec)
    near["advisory"]["Nh_U"][1] *= 1 + 0.5 * OR.RTOL
    near["inputs"]["grid.dat"] = "b"
    assert OR.compare(near, rec) == []
    far = copy.deepcopy(rec)
    far["advisory"]["Nh_U"][1] *= 1 + 2 * OR.RTOL
    assert [d[0] for d in OR.compare(far, rec)] == ["advisory.Nh_U[1]"]
    assert OR.compare({"advisory": {}}, rec)[0][0] == "advisory.Nh_U"


def test_the_help_states_every_quantity_with_its_convention():
    out = subprocess.run([sys.executable, TOOL, "--help"], stdout=subprocess.PIPE,
                         universal_newlines=True).stdout
    for name in ("advisory", "N_c", "U_crest", "U_layer", "a N/U", "U/(f a)",
                 "u_convention_ratio", "U_b", "transect_speed_fraction", "Ri", "l^2", "reversals", "2 pi U_crest/N_c"):
        assert name in out, name


def test_the_terrain_box_fixtures_reproduce_the_advisory_the_solver_printed(tmp_path):
    """The committed TBoxW3 mesh and lattice: the battery arm that ran them (Nx 64,
    Ny 1, Nz 160, z1_fade 60000; the lattice's tokens and bytes and its composition
    table those of the files it ran on) printed N = 1.6398736756e-2 1/s and
    U = 11.345833443 m/s; its program predates issue #925, whose advisory takes h as
    the relief, so h is read here as zb_top - zb_bot."""
    files = {n: os.path.join(ASSETS, n) for n in ("TBoxW3.grid.dat", "TBoxW3.neutral")}
    if not all(os.path.isfile(p) for p in files.values()):
        pytest.skip("the terrain-box fixtures are absent")
    rec = OR.regime({"grid": files["TBoxW3.grid.dat"], "neutral": files["TBoxW3.neutral"]},
                    OR.deck_values({"Nx": 64, "Ny": 1, "Nz": 160, "i_grid": 2,
                                    "z1_fade": 60000.0}))
    adv = rec["advisory"]["at_start"]
    assert adv["N_per_s"] == pytest.approx(1.6398736756e-2, rel=1e-5)
    assert adv["U_m_per_s"] == pytest.approx(11.345833443, rel=1e-5)
    assert adv["h_m"] == pytest.approx(4206.522380 - 1.932856, rel=1e-6)


def test_the_advisory_statements_the_tool_mirrors_stand_in_the_solver():
    """The tool restates the advisory of get_background.f get_background(); a change of
    any of these statements there must be carried into orographic_regime.py."""
    if not src_tree.present():
        pytest.skip("no solver source tree")
    src = src_tree.path("get_background.f")
    with open(src) as f:
        text = " ".join(f.read().split())
    for stmt in ("if( cnh_g(1,k) .ge. zc_max2 ) then", "u_adv = abs( cnh_g(3,k_adv1) )",
                 "if( cnh_g(1,k) .gt. 3.0*zc_max2 .and. & n_adv .gt. 0 ) exit",
                 "g_adv = 9.81", "cp_adv = ( 1.0 + gam_fac(k) )*R_v_gas(k)/ & gam_fac(k)",
                 "u_adv .gt. 0.1 ) then", "bv_adv = sqrt( bv2_sum/float(n_adv) )",
                 "h_adv = zb_top - zb_bot"):
        assert stmt in text, stmt
    assert OR.G_ADV == 9.81 and OR.U_LEAST == 0.1


# ------------------------------------------------------------------ the specification

LB_TEXT = {"provenance": "defaulted",
           "rationale": "the terrain suites keep the inviscid free-slip wall (issue #945)",
           "wall": {"iubc_z1": 0, "statement": "free-slip wall: no surface stress, no "
                                               "boundary-layer closure"},
           "source_wind": "the background wind of the window's frames at the local "
                          "terrain height",
           "expected_departure": "a stronger source than over a frictional surface",
           "admits": "a frictional surface would lower the source",
           "delivers": "the code applies no surface stress"}


def spec_check(path):
    p = subprocess.run([sys.executable, SPEC_CHECK, str(path)], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    return p.returncode, p.stdout


def terrain_spec(tmp_path, record=None, files=False):
    """The shipped terrain specification, its decisions that name a deck parameter
    (a key that names none is the general rule's finding, which gen_deck.py refuses)
    and its background axis the planted lattice's, resized to the planted mesh, its
    window on the planted frames, with `record` as its lower_boundary (none where None)
    and, with `files`, the planted mesh and lattice beside it."""
    import schema_io
    if not os.path.isfile(TERRAIN_SPEC):
        pytest.skip("the shipped terrain specification is absent")
    with open(TERRAIN_SPEC) as f:
        spec = json.load(f)
    for blk in ("physical_decisions", "mechanical_params"):
        for k in [k for k in spec.get(blk) or {} if k != "provenance"
                  and not schema_io.is_known_label(k)]:
            del spec[blk][k]
    bg = spec.get("background")
    spec["background"] = {"primary": "lattice"}
    if isinstance(bg, dict) and "wind_damping" in bg:
        spec["background"]["wind_damping"] = bg["wind_damping"]
    spec["mechanical_params"].update(Nx=NX, Ny=NY, Nz=NZ, t_finish=7200.0, ranks=12)
    for k, v in (("n_frame0_w", 1), ("z1_fade", 15000.0)):
        if k in spec["physical_decisions"]:
            spec["physical_decisions"][k]["value"] = v
        else:
            spec["mechanical_params"][k] = v
    spec.pop("lower_boundary", None)        # the shipped spec carries its own record
    if record is not None:
        spec["lower_boundary"] = record
    d = tmp_path / "case"
    d.mkdir(exist_ok=True)
    if files:
        plant_mesh(str(d), 2000.0)
        plant_wind(str(d), [sheared(5.0, 1e-3)] * 3)
    p = d / "case-spec.json"
    p.write_text(json.dumps(spec, indent=1))
    return p


def planted_regime(tmp_path, spec_path):
    """The regime of the planted files beside `spec_path`, from its resolved image."""
    sys.path.insert(0, os.path.dirname(SPEC_CHECK))
    import spec_check as SC
    with open(str(spec_path)) as f:
        spec = json.load(f)
    flat = SC.flat_params(spec)
    import model_io
    overlay, _ = model_io.resolve(spec.get("excitation"), spec.get("background"), flat,
                                  packages=spec.get("packages") or [], notes=[])
    flat.update(overlay)
    return OR.regime_of_dir(os.path.dirname(str(spec_path)), OR.deck_values(flat))


def test_a_terrain_spec_without_the_record_is_not_ready(tmp_path):
    rc, out = spec_check(terrain_spec(tmp_path))
    assert rc == 1 and "NOT READY" in out
    assert "no `lower_boundary` record" in out
    assert "unelicited_required_fields = 1" in out


def test_a_defaulted_record_without_its_rationale_is_not_ready(tmp_path):
    p = terrain_spec(tmp_path, files=True)
    rec = dict(LB_TEXT, regime=planted_regime(tmp_path, p))
    rc, out = spec_check(terrain_spec(tmp_path, rec, files=True))
    assert rc == 0 and "READY for user confirm" in out, out
    assert "[PASS] lower_boundary regime re-derived" in out
    assert "[warn] orographic regime N h/U <= 1" in out          # supercritical: advisory
    bad = dict(rec, rationale="  ")
    rc, out = spec_check(terrain_spec(tmp_path, bad, files=True))
    assert rc == 1 and "defaulted with NO rationale" in out
    assert "silent_physical_inventions = 1" in out
    rc, out = spec_check(terrain_spec(tmp_path, dict(rec, provenance="derived"), files=True))
    assert rc == 1 and "the record admits user-stated, or defaulted" in out


def test_a_record_that_departs_from_its_files_fails_and_one_without_them_is_kept(tmp_path):
    p = terrain_spec(tmp_path, files=True)
    reg = planted_regime(tmp_path, p)
    drift = copy.deepcopy(reg)
    drift["advisory"]["at_start"]["Nh_U"] *= 1.01
    rc, out = spec_check(terrain_spec(tmp_path, dict(LB_TEXT, regime=drift), files=True))
    assert rc == 1 and "[FAIL] lower_boundary regime re-derived" in out
    assert "advisory.at_start.Nh_U" in out
    for n in ("grid.dat", "background.neutral"):
        os.remove(str(tmp_path / "case" / n))
    rc, out = spec_check(terrain_spec(tmp_path, dict(LB_TEXT, regime=drift)))
    assert rc == 0, out
    assert "recorded values are kept, not re-derived" in out


def test_the_wall_statement_is_held_to_the_decks_lower_boundary(tmp_path):
    p = terrain_spec(tmp_path, files=True)
    rec = dict(LB_TEXT, regime=planted_regime(tmp_path, p))
    rec["wall"] = {"iubc_z1": 1, "statement": "no-slip wall"}
    rc, out = spec_check(terrain_spec(tmp_path, rec, files=True))
    assert rc == 1 and "[FAIL] lower_boundary wall equals the deck's iubc_z1" in out
    rec = dict(LB_TEXT, regime={"note": "typed by hand"})
    rc, out = spec_check(terrain_spec(tmp_path, rec))
    assert rc == 1 and "is not a record of" in out


def test_a_record_with_its_wind_withheld_is_ready_and_states_why(tmp_path):
    """A record formed without a usable wind (here a column file) carries the terrain and
    resolution parts and no class: spec_check keeps it, reads READY and states each
    withheld class with the record's reason, never as a PASS or a warn."""
    reg = case(tmp_path, 500.0, [sheared(10.0, 1e-3)] * 3, form="column")
    assert reg["classes"] == {"Nh_U": None, "richardson": None}
    rc, out = spec_check(terrain_spec(tmp_path, dict(LB_TEXT, regime=reg)))
    assert rc == 0 and "READY for user confirm" in out, out
    assert "recorded values are kept, not re-derived" in out
    for key in ("Nh_U", "richardson"):
        assert "lower_boundary regime: %s is withheld (" % key in out, out
    assert "wind: " in out and "a column background.neutral" in out, out
    assert "orographic regime N h/U <= 1" not in out, out


def test_a_subcritical_record_reads_pass(tmp_path):
    p = terrain_spec(tmp_path)
    d = os.path.dirname(str(p))
    plant_mesh(d, 100.0)
    plant_wind(d, [sheared(10.0, 1e-3)] * 3)
    rec = dict(LB_TEXT, regime=planted_regime(tmp_path, p))
    with open(str(p)) as f:
        spec = json.load(f)
    spec["lower_boundary"] = rec
    p.write_text(json.dumps(spec))
    rc, out = spec_check(p)
    assert rc == 0, out
    assert "[PASS] orographic regime N h/U <= 1" in out
    assert "[PASS] near-ground gradient Richardson number" in out
