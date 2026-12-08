"""Blend-seam gate, width sizing and seam-shear reporting (issue #207).

The expectation column is measured behavior: the synthetic arms pin the file
layout and the arithmetic exactly, and the planted-stack arms pin the
measured gates and the builder's chain on a converted 2-D product that the
stage's own writer (convert_assim_data.py) forms at test time from analytic
profiles, each expected value derived from the construction.  No arm reads a
converted product of a download: every input is formed under the test's
temporary directory.
"""
import copy
import io
import json
import math
import os
import shutil
import struct
import sys
import types

import pytest

import planner as P
import build_background as B


# --------------------------------------------------------------- synthetic
def write_source(d, name, ns, h_vary, z_m, fields=("u", "v", "t"),
                 data=None, x=None, y=None, t=None):
    """Write a synthetic converted trio info./grid./background.<name>.

    ns = (n_lon, n_lat, n_h, n_fields, n_time); z_m is the height array in
    metres, shaped (n5, n3, n2, n1) when h_vary else (n3,).  grid.<name> holds
    x(n1), y(n2), t(n5) then the heights with n1 fastest, exactly as
    merge_wind's read_dat expects.

    `x` / `y` / `t` give explicit coordinate axes (degrees, degrees, seconds);
    omitted, each is 0..n-1, which is what the vertical-span arms want.  The
    lattice-gate arms below set them.
    """
    n1, n2, n3, n4, n5 = ns
    with open(os.path.join(d, "info." + name), "w") as f:
        f.write(f"{n1} {n2} {n3} {n4} {n5} {h_vary} False\n")
        f.write("hs (m) = [0.0 1.0\n 2.0]\n")
        f.write("Fields [" + ", ".join(f"'{x_}'" for x_ in fields) + "]\n")
    ax = [x if x is not None else range(n1),
          y if y is not None else range(n2),
          t if t is not None else range(n5)]
    for a, n in zip(ax, (n1, n2, n5)):
        assert len(list(a)) == n, "axis length must match ns"
    vals = [float(v) for a in ax for v in a]
    if h_vary:
        for it in range(n5):
            for k in range(n3):
                for j in range(n2):
                    for i in range(n1):
                        vals.append(float(z_m[it][k][j][i]))
    else:
        vals += [float(v) for v in z_m]
    with open(os.path.join(d, "grid." + name), "wb") as f:
        f.write(struct.pack("<%df" % len(vals), *vals))
    if data is not None:
        flat = []
        for it in range(n5):
            for iv in range(n4):
                for k in range(n3):
                    for j in range(n2):
                        for i in range(n1):
                            flat.append(float(data[it][iv][k][j][i]))
        with open(os.path.join(d, "background." + name), "wb") as f:
            f.write(struct.pack("<%df" % len(flat), *flat))


def test_1_span_uniform_grid(tmp_path):
    """h_vary False: every column and frame carries the same ladder."""
    d = str(tmp_path)
    write_source(d, "flat", (3, 2, 4, 3, 5), False,
                 [1000.0, 2000.0, 3000.0, 4000.0])
    top, bot = P.source_span_km("flat", d)
    assert list(top) == [4.0] * 5
    assert list(bot) == [1.0] * 5


def test_1_span_uniform_grid_descending(tmp_path):
    """A descending ladder is read as stored; the span must not use [0]/[-1]."""
    d = str(tmp_path)
    write_source(d, "down", (1, 1, 4, 3, 2), False,
                 [4000.0, 3000.0, 2000.0, 1000.0])
    top, bot = P.source_span_km("down", d)
    assert list(top) == [4.0, 4.0]
    assert list(bot) == [1.0, 1.0]


def test_1_span_ragged_per_frame_and_column(tmp_path):
    """h_vary True: the worst column of each frame sets that frame's span."""
    d = str(tmp_path)
    n1, n2, n3, n5 = 2, 2, 3, 4
    z = []
    for it in range(n5):
        lev = []
        for k in range(n3):
            row = []
            for j in range(n2):
                col = []
                for i in range(n1):
                    # column top varies with frame AND column; the (1,1)
                    # column of frame 2 stops 5 km low, the (0,0) column of
                    # every frame starts 1 km high.
                    base = 1000.0 * (1 + i + j) + 1000.0 * it
                    col.append(base + 10000.0 * k)
                row.append(col)
            lev.append(row)
        z.append(lev)
    z[2][n3 - 1][1][1] -= 5000.0
    write_source(d, "rag", (n1, n2, n3, 3, n5), True, z)
    top, bot = P.source_span_km("rag", d)
    # frame f: column tops are (1+f+i+j) + 20 km, so the minimum is at i=j=0
    # -- except in frame 2, where the shortened (1,1) column takes over at
    # 25 - 5 = 20 km (23 km without the shortening).
    assert list(top) == [21.0, 22.0, 20.0, 24.0]
    # column bottoms are 1+f+i+j km; the maximum is at i=j=1
    assert list(bot) == [3.0, 4.0, 5.0, 6.0]


def test_1_node_spacing(tmp_path):
    d = str(tmp_path)
    write_source(d, "sp", (1, 1, 4, 3, 1), False,
                 [0.0, 1000.0, 3000.0, 13000.0])
    assert P.source_node_spacing_km("sp", 0.5, d) == (1.0, 1.0)
    assert P.source_node_spacing_km("sp", 2.0, d) == (2.0, 2.0)
    assert P.source_node_spacing_km("sp", 8.0, d) == (10.0, 10.0)
    assert P.source_node_spacing_km("sp", 99.0, d) == (None, None)


def test_1_disagreement(tmp_path):
    """seam_disagreement interpolates each layer on its own ladder."""
    d = str(tmp_path)
    ns = (1, 1, 3, 3, 2)
    z = [0.0, 10000.0, 20000.0]
    lo = [[[[[0.0]], [[10.0]], [[20.0]]],       # u
           [[[0.0]], [[0.0]], [[0.0]]],         # v
           [[[200.0]], [[200.0]], [[200.0]]]],  # t
          [[[[0.0]], [[10.0]], [[20.0]]],
           [[[0.0]], [[0.0]], [[0.0]]],
           [[[200.0]], [[200.0]], [[200.0]]]]]
    hi = copy.deepcopy(lo)
    for it in range(2):
        hi[it][0] = [[[5.0]], [[15.0]], [[25.0]]]     # u shifted by +5
        hi[it][1] = [[[-2.0]], [[-2.0]], [[-2.0]]]    # v shifted by -2
    write_source(d, "lo", ns, False, z, data=lo)
    write_source(d, "hi", ns, False, z, data=hi)
    du, dv, n = P.seam_disagreement("lo", "hi", 5.0, d)
    assert n == 2
    assert du == pytest.approx(5.0)
    assert dv == pytest.approx(2.0)


def test_1_disagreement_descending_grid(tmp_path):
    """A descending ladder is flipped WITH its field data, so the
    interpolation still pairs U with the right height."""
    d = str(tmp_path)
    ns = (1, 1, 3, 3, 1)
    up = [0.0, 10000.0, 20000.0]
    down = list(reversed(up))
    u_up = [[[[[0.0]], [[10.0]], [[20.0]]],
             [[[0.0]], [[0.0]], [[0.0]]],
             [[[200.0]], [[200.0]], [[200.0]]]]]
    u_down = [[[[[20.0]], [[10.0]], [[0.0]]],
               [[[0.0]], [[0.0]], [[0.0]]],
               [[[200.0]], [[200.0]], [[200.0]]]]]
    write_source(d, "asc", ns, False, up, data=u_up)
    write_source(d, "desc", ns, False, down, data=u_down)
    top, bot = P.source_span_km("desc", d)
    assert list(top) == [20.0] and list(bot) == [0.0]
    du, dv, n = P.seam_disagreement("asc", "desc", 5.0, d)
    assert n == 1 and du == pytest.approx(0.0) and dv == pytest.approx(0.0)


def _const_uv(ns, u_of_column, v_of_column):
    """Height-independent U/V body for write_source: field values come from a
    per-column callable f(i, j), so every level of a column carries the same
    value and an interpolation onto any bracketed height returns it exactly."""
    n1, n2, n3, n4, n5 = ns
    return [[[[[u_of_column(i, j) if iv == 0 else
                (v_of_column(i, j) if iv == 1 else 200.0)
                for i in range(n1)] for j in range(n2)]
              for _ in range(n3)] for iv in range(n4)] for _ in range(n5)]


def test_1_disagreement_mismatched_horizontal_grids(tmp_path):
    """The two layers of a seam do not share a horizontal grid on any
    multi-column build (ERA5 0.25 deg against HWM/MSIS 5 deg), so each layer
    is reduced to a per-frame column mean on its OWN grid before the two are
    differenced."""
    d = str(tmp_path)
    z = [0.0, 10000.0, 20000.0]
    lo_ns = (3, 3, 3, 3, 2)                      # 9 columns
    hi_ns = (2, 2, 3, 3, 2)                      # 4 columns, different grid
    write_source(d, "lo3", lo_ns, False, z,
                 data=_const_uv(lo_ns, lambda i, j: 10.0, lambda i, j: 0.0))
    # upper columns 0/20/40/60 -> frame mean 30; V is -3 everywhere
    write_source(d, "hi2", hi_ns, False, z,
                 data=_const_uv(hi_ns, lambda i, j: 20.0 * (2 * j + i),
                                lambda i, j: -3.0))
    du, dv, n = P.seam_disagreement("lo3", "hi2", 5.0, d)
    assert n == 2                                 # frames, not column pairs
    assert du == pytest.approx(20.0)              # |30 - 10|
    assert dv == pytest.approx(3.0)
    # A height no column of either layer brackets is not a crash either.
    assert P.seam_disagreement("lo3", "hi2", 99.0, d) == (None, None, 0)


def test_1_gate_survives_mismatched_horizontal_grids(tmp_path, registry):
    """The whole point of the gate is its located refusal: neither policy may
    reach the seam statistic with the LOWER layer's column indices."""
    d = str(tmp_path)
    z = [0.0, 10000.0, 20000.0]
    lo_ns, hi_ns = (3, 3, 3, 3, 2), (2, 2, 3, 3, 2)
    write_source(d, "lo3", lo_ns, False, z,
                 data=_const_uv(lo_ns, lambda i, j: 10.0, lambda i, j: 0.0))
    write_source(d, "hi2", hi_ns, False, z,
                 data=_const_uv(hi_ns, lambda i, j: 30.0, lambda i, j: 0.0))
    base = {"layers": [{"name": "lo3", "sources": []},
                       {"name": "hi2", "sources": []}],
            "z_blend_km": [19.0], "dz_blend_km": [5.0],
            "zo0_km": 0.0, "zo1_km": 20.0}
    plan = copy.deepcopy(base)
    with pytest.raises(P.PlanError) as ei:                 # clamp
        P.clamp_blends(plan, d, reg=registry, policy="clamp")
    msg = str(ei.value)
    assert "seam 1 (lo3 -> hi2)" in msg
    assert "evaluates lo3 up to 24.000 km" in msg
    # The window keeps the 2 km margin at BOTH ends (issue #363): the floor is
    # hi2's data bottom (0 km) raised by the margin, not the bare node.
    assert "admissible ramp window [2.000, 18.000] km" in msg
    # |dUh| 20 m/s -> 1.25*20/3 = 8.33 km, rounded up onto the 1 km ladder and
    # capped at half the 16 km window.
    assert "--z-blend 10  --dz-blend 8" in msg
    plan = copy.deepcopy(base)
    # The capped 8 km is below the 8.33 km the rule asks for, so the resolve
    # is a shortfall and only builds when the operator accepts it.
    with pytest.raises(P.PlanError) as es:
        P.clamp_blends(copy.deepcopy(base), d, reg=registry, policy="auto")
    assert "BLEND WIDTH SHORTFALL" in str(es.value)
    P.clamp_blends(plan, d, reg=registry, policy="auto",  # auto
                   accept_shortfall=True)
    assert plan["z_blend_km"] == [10.0] and plan["dz_blend_km"] == [8.0]
    assert plan["blend_report"]["source"] == "measured"
    # The horizontal mismatch itself is the LATTICE gate's business (issue
    # #220), not the blend gate's: the two are separate entry points, and
    # this fixture -- hi2 on 2 x nodes against lo3's 3-node lattice -- is
    # refused by check_lattice while clamp_blends still reaches the vertical
    # finding above.  Keeping them independent is what lets the blend arms
    # keep using deliberately mismatched horizontal grids.
    with pytest.raises(P.PlanError) as el:
        P.check_lattice(copy.deepcopy(base), d)
    assert "layer hi2, x axis" in str(el.value)


def test_1_width_rule_arithmetic():
    """The 1.25/dz peak slope of the S=2.5 weight, and the registry floor."""
    assert P.blend_width_km(39.2, 3.0, 5.0) == pytest.approx(16.3333333, abs=1e-6)
    assert P.blend_width_km(44.0, 11.0, 5.0) == pytest.approx(5.0)
    assert P.blend_width_km(1.0, 3.0, 5.0) == 5.0          # floor binds
    assert P.blend_width_km(None, 3.0, 5.0) == 5.0         # no measurement
    assert P.blend_width_km(48.0, 3.0, 5.0) == pytest.approx(20.0)


# ------------------------------------- a planted converted 2-D product stack
# The measured gates read the files convert_assim_data.py writes, so this
# stack is formed by that writer (Data.writeData) from analytic datasets:
# three layers on one collapsed column over six hourly frames, era and jawara
# on a per-frame height field (h_vary, the way a pressure-level source is
# converted) and upper on a fixed ladder from its generation base, 130 km in
# the tree `v2` and 90 km in `v3`.  Every expected value of the tests that
# read it is derived from the constants below.
STACK_NT = 6
STACK_LAT, STACK_LON = -30.0, -70.0
ERA_BOT_KM = (0.075, 0.125, 0.1, 0.05, 0.1, 0.075)       # per-frame bottoms
ERA_TOP_KM = (47.5, 48.0, 48.5, 47.75, 48.25, 48.0)      # per-frame tops
JAW_BELOW_KM = (0.5,) + tuple(5.0 * k for k in range(1, 27))   # 0.5, 5..130
JAW_TOP_KM = (139.5, 141.0, 143.0, 144.5, 146.0, 147.5)  # per-frame top nodes
UPPER_BASE_KM = {"v2": 130.0, "v3": 90.0}                # generation bases
UPPER_TOP_KM, UPPER_DZ_KM = 300.0, 10.0
# The two lower layers drift together, uniform in height, by frame f's
# (LOWER_U[f], LOWER_V[f]), so seam 1 hands over without a jump; the upper
# one carries U = s (U0 + G (z - 60 km)) and V = s V0 with the sign s
# alternating frame by frame.  The per-frame jumps at seam 2 therefore differ
# in magnitude and, for V, in sign beyond s, so pairing frame f of one layer
# with another frame of the other moves the measured disagreement; the width
# the rule asks for grows with the seam's height; and the mean of the signed
# jumps differs from the mean of their magnitudes.
UPPER_U0, UPPER_G, UPPER_V0 = 30.0, 0.25, 18.0
LOWER_U = tuple(2.0 * f - 5.0 for f in range(STACK_NT))   # -5 .. 5 m/s
LOWER_V = tuple(8.0 * f - 6.0 for f in range(STACK_NT))   # -6 .. 34 m/s


def _seam2_jump(z_km):
    """(|dU|, |dV|) [m/s] between jawara and upper at z_km, a height the upper
    layer brackets: the mean over the frames whose jawara top reaches z_km of
    the magnitude of frame f's upper value less frame f's jawara value."""
    fr = [f for f in range(STACK_NT) if JAW_TOP_KM[f] >= z_km]
    s = [1.0 if f % 2 == 0 else -1.0 for f in fr]
    a = UPPER_U0 + UPPER_G * (z_km - 60.0)
    du = sum(abs(sf * a - LOWER_U[f]) for sf, f in zip(s, fr)) / len(fr)
    dv = sum(abs(sf * UPPER_V0 - LOWER_V[f]) for sf, f in zip(s, fr)) / len(fr)
    return du, dv


def _width_at(z_km, target=3.0):
    """The width rule 1.25 |dUh| / target [km] at the stack's seam 2."""
    return 1.25 * math.hypot(*_seam2_jump(z_km)) / target


def _write_converted(ds, name, d):
    """Write the converted trio info./grid./background.<name> of the xarray
    dataset `ds` under `d` with the stage's own writer (it writes into the
    working directory, as convert_assim_data.py's main does)."""
    sys.modules.setdefault("input_convert", types.ModuleType("input_convert"))
    import convert_assim_data as C
    cwd = os.getcwd()
    os.chdir(d)
    try:
        C.Data(ds, geopotential=False).writeData(C.Subset(*([None] * 8)),
                                                 name, True)
    finally:
        os.chdir(cwd)


def _stack_ds(fields, z_km=None, h_km=None):
    """A one-column dataset over the stack's frames: on pressure levels with
    a height field z [m] when `z_km` (frame, level) is given, else on the
    fixed geometric ladder `h_km`; `fields` maps u/v/t to arrays broadcast to
    (frame, level, 1, 1).  Heights in plain metres carry no datum, so the
    writer converts nothing (geopotential=False)."""
    import numpy as np
    import xarray as xr
    times = np.array(["2001-01-01T%02d" % h for h in range(STACK_NT)],
                     dtype="datetime64[ns]")
    if z_km is not None:
        z = 1000.0 * np.asarray(z_km, dtype="f8")
        lev = ("pressure_level", np.linspace(1000.0, 1.0, z.shape[1]), "hPa")
    else:
        lev = ("height", 1000.0 * np.asarray(h_km, dtype="f8"), "m")
    dims = ("time", lev[0], "latitude", "longitude")
    shape = (STACK_NT, lev[1].size, 1, 1)
    data = {k: (dims, np.broadcast_to(v, shape).copy())
            for k, v in fields.items()}
    if z_km is not None:
        data["z"] = (dims, z.reshape(shape))
    ds = xr.Dataset(data, coords={"time": times, lev[0]: lev[1],
                                  "latitude": [STACK_LAT],
                                  "longitude": [STACK_LON]})
    ds[lev[0]].attrs["units"] = lev[2]
    if z_km is not None:
        ds["z"].attrs["units"] = "m"
    ds["latitude"].attrs["units"] = "degrees_north"
    ds["longitude"].attrs["units"] = "degrees_east"
    return ds


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    """{'v2': dir, 'v3': dir}: the planted stack converted by the writer, the
    upper layer generated from 130 km (v2) and from 90 km (v3)."""
    import numpy as np
    sign = np.array([1.0 if f % 2 == 0 else -1.0
                     for f in range(STACK_NT)])[:, None, None, None]
    drift = {"u": np.asarray(LOWER_U)[:, None, None, None],
             "v": np.asarray(LOWER_V)[:, None, None, None]}
    out = {}
    for tag, base in UPPER_BASE_KM.items():
        d = str(tmp_path_factory.mktemp("stack_" + tag))
        era = [np.linspace(b, t, 20) for b, t in zip(ERA_BOT_KM, ERA_TOP_KM)]
        _write_converted(_stack_ds(dict(drift, t=250.0), z_km=era), "era", d)
        _write_converted(_stack_ds(dict(drift, t=200.0),
                                   z_km=[JAW_BELOW_KM + (t,)
                                         for t in JAW_TOP_KM]), "jawara", d)
        h = np.arange(base, UPPER_TOP_KM + 1e-9, UPPER_DZ_KM)
        _write_converted(
            _stack_ds({"u": sign * (UPPER_U0 + UPPER_G * (h - 60.0))[
                           None, :, None, None],
                       "v": sign * UPPER_V0, "t": 300.0}, h_km=h),
            "upper", d)
        out[tag] = d
    return out


def _stack_plan(registry, z_blend, dz_blend=None):
    """The plan planner.build_plan states for the stack: the default
    composition's era / jawara / upper layers on the stack's column (the
    bbox centre), 0..300 km, the half-widths the registry floor unless
    given."""
    spec = P.IntentSpec(bbox=(STACK_LAT - 2.0, STACK_LAT + 2.0,
                              STACK_LON - 2.0, STACK_LON + 2.0),
                        z_top_km=UPPER_TOP_KM, t_start="2001-01-01",
                        t_end="2001-01-01", form="2d")
    return P.build_plan(spec, registry, z_blend=z_blend, dz_blend=dz_blend)


def _stack_deck(z_blend2, dz_blend2):
    """merge_wind.inp of a stack plan as merge_wind's deck parser reads it:
    the output column, the per-seam keys and the hydrostatic pressure block
    (integrated against the composition column, column.neutral by default,
    so no `column` key)."""
    return ("zo0 0k\nzo1 300k\ndz0 0.5k\nref_lon -70\nref_lat -30\n"
            "ref_itime 0\nn_smooth_x 0\nn_smooth_y 0\nn_smooth_z 1\n"
            "z_blend1 40k\ndz_blend1 5k\n"
            f"z_blend2 {z_blend2:g}k\ndz_blend2 {dz_blend2:g}k\n"
            "i_hydrostatic 1\nref_p 55000\nref_k 15\n"
            "dat_names era jawara upper\ncasename 2001-01-01 00Z\n")


COLUMN_CALLS = []


def fake_column(a, outdir, ref, when):
    """build_background.build_column stubbed: records its reference point and
    epoch, and writes a one-row column.neutral stating the GLATF law at the
    reference latitude, as gen_background_gas.py --site-gravity states it."""
    import runmodel_common as rc
    import wind_file as wf
    COLUMN_CALLS.append((tuple(ref), when))
    g0, reff = rc.glatf_gravity(ref[0])
    path = os.path.join(outdir, "column.neutral")
    wf.write_column(path, [("0.0", "1.4", "287.0")],
                    static=(("z", "u", "v", "T"),
                            [(0.0, 0.0, 0.0, 250.0), (3.0e5, 0.0, 0.0, 250.0)]),
                    gravity={"g0": float(g0), "reff": float(reff)})
    return path


def _stub_converted_chain(monkeypatch, tree, out, product=None):
    """Stub the realistic chain of build_background.main around a copy of a
    planted converted tree: the adapters and the convert step do nothing (the
    trios are in place), and merge_wind / stabilize_wind write `product(path)`
    when one is given."""
    for layer in ("era", "jawara", "upper"):
        for pre in ("info.", "grid.", "background."):
            shutil.copyfile(os.path.join(tree, pre + layer),
                            str(out / (pre + layer)))
    monkeypatch.setattr(B, "run_adapter", lambda *a, **k: None)
    monkeypatch.setattr(B, "convert_layer", lambda *a, **k: None)
    monkeypatch.setattr(B, "find_exe", lambda name: "/bin/" + name)
    monkeypatch.setattr(B, "sh", lambda *a, **k: None)
    monkeypatch.setattr(B, "build_column", fake_column)

    def fake_run(cmd, cwd=None):
        name = os.path.basename(str(cmd[0]))
        if product is not None and name == "merge_wind":
            product(os.path.join(cwd, "background.neutral"))
        elif product is not None and name == "stabilize_wind":
            product(os.path.join(cwd, "background.neutral_stable"))
    monkeypatch.setattr(B, "run", fake_run)


def _stack_argv(out, *extra):
    return ["--form", "2d",
            "--bbox", str(STACK_LAT - 2.0), str(STACK_LAT + 2.0),
            str(STACK_LON - 2.0), str(STACK_LON + 2.0),
            "--z-top", "300", "--start", "2001-01-01", "--end", "2001-01-01",
            "--dz", "0.5", "--dt-hours", "1", "--outdir", str(out)] \
        + [str(v) for v in extra]


def test_merge_inp_names_a_column_other_than_the_default(registry):
    """merge_inp_text states `column <file>` only for a name other than
    merge_wind's default column.neutral, before dat_names."""
    plan = _stack_plan(registry, [40, 121], [5, 16])
    base = P.merge_inp_text(plan, dz_km=0.5, casename="2001-01-01 00Z")
    assert base == P.merge_inp_text(plan, dz_km=0.5, casename="2001-01-01 00Z",
                                    column="column.neutral")
    named = P.merge_inp_text(plan, dz_km=0.5, casename="2001-01-01 00Z",
                             column="msis_quiet.neutral")
    assert named == base.replace("dat_names", "column msis_quiet.neutral\ndat_names")


# ------------------------------------------------------------- real spans


def test_2_spans_of_a_writer_formed_stack(stack):
    """The per-frame span of each layer of a product the stage's writer
    converted: the per-frame tops and bottoms of the two height-field layers
    as planted, and the upper layer's fixed ladder from its generation base."""
    top, bot = P.source_span_km("jawara", stack["v2"])
    assert top.size == STACK_NT
    assert list(top) == list(JAW_TOP_KM)
    assert set(bot) == {JAW_BELOW_KM[0]}
    top, bot = P.source_span_km("era", stack["v2"])
    assert list(top) == list(ERA_TOP_KM) and list(bot) == list(ERA_BOT_KM)
    for tag, base in UPPER_BASE_KM.items():
        top, bot = P.source_span_km("upper", stack[tag])
        assert set(top) == {UPPER_TOP_KM} and set(bot) == {base}


def test_3_node_spacing_of_a_per_frame_ladder(stack):
    """The bracketing interval differs by frame, so its mean and its maximum
    differ: at 140 km only the frames whose top node lies above it bracket
    the height, each with its own top interval; at 135 km every frame does."""
    top_gap = [t - JAW_BELOW_KM[-1] for t in JAW_TOP_KM]
    for z, tree in ((140.0, "v2"), (135.0, "v3")):
        gaps = [g for g, t in zip(top_gap, JAW_TOP_KM) if t > z]
        mean, mx = P.source_node_spacing_km("jawara", z, stack[tree])
        assert mx == pytest.approx(max(gaps))
        assert mean == pytest.approx(sum(gaps) / len(gaps))


# ------------------------------------------------------------------- clamp


def test_4_clamp_refuses_a_ramp_past_the_worst_frame_top(stack, registry):
    """The default policy on the planted v2 tree: the 140 +/- 5 km ramp
    reaches past the lower layer's worst-frame data top, and the refusal
    quotes that top, the frames that stop short of the ramp, the window and
    the keys an auto resolve would emit."""
    plan = _stack_plan(registry, [40, 140])
    with pytest.raises(P.PlanError) as ei:
        P.clamp_blends(plan, stack["v2"], reg=registry, policy="clamp")
    msg = str(ei.value)
    worst = min(JAW_TOP_KM)
    short = sum(t < 145.0 for t in JAW_TOP_KM)
    assert "seam 2 (jawara -> upper)" in msg and "seam 1 (" not in msg
    assert "z_blend 140 +/- 5 km" in msg and "up to 145.000 km" in msg
    assert f"worst-frame data top {worst:.3f} km" in msg
    assert f"{short} of {STACK_NT} frames stop below 145.000 km" in msg
    # The window keeps the 2 km clearance above the upper layer's generated
    # base and below the worst frame's top.
    lo, hi = UPPER_BASE_KM["v2"] + 2.0, worst - 2.0
    assert f"admissible ramp window [{lo:.3f}, {hi:.3f}] km" in msg
    # Laid on the 1 km ladder the window is 132..137 km, narrower than any
    # width the rule asks for, so the suggestion fills it.
    half = 0.5 * (math.floor(hi) - math.ceil(lo))
    assert (f"--z-blend 40 {math.floor(hi) - half:g}  "
            f"--dz-blend 5 {half:g}") in msg
    assert "--blend-policy auto" in msg
    rep = plan["blend_report"]
    assert rep["source"] == "measured" and rep["violations"] == [2]
    assert rep["seams"][1]["frames_top_short"] == short
    assert rep["seams"][0]["verdict"] == "ok"


def test_4_report_policy_records_the_finding_and_its_context(stack,
                                                            registry):
    """policy 'report' on the same plan: the violation is recorded and
    nothing raises or moves, so the deck carries the requested keys; the
    report's text names the node spacing wider than the ramp and the bottom
    reach of the lowest source, both from the worst frame."""
    plan = _stack_plan(registry, [40, 140])
    keys = (list(plan["z_blend_km"]), list(plan["dz_blend_km"]))
    P.clamp_blends(plan, stack["v2"], reg=registry, policy="report")
    assert plan["blend_report"]["violations"] == [2]
    assert (plan["z_blend_km"], plan["dz_blend_km"]) == keys
    assert P.merge_inp_text(plan, dz_km=0.5,
                            casename="2001-01-01 00Z") == _stack_deck(140, 5)
    txt = P.format_blend_report(plan["blend_report"])
    assert "seam 2   jawara -> upper" in txt and "[violation:top]" in txt
    gap = max(t - JAW_BELOW_KM[-1] for t in JAW_TOP_KM if t > 140.0)
    assert f"jawara node spacing at the seam is {gap:.2f} km" in txt
    assert "wider than the 10 km ramp" in txt
    assert f"era splined {1000.0 * max(ERA_BOT_KM):.0f} m past its data" in txt
    assert "[by design, no ramp]" in txt


def test_4_bottom_mirror_on_the_planted_stack(stack, registry):
    """A ramp base under the upper layer's generated base is refused with the
    frames that start above it (every frame, the ladder being fixed).  A ramp
    base ON that base is refused for the clearance alone: every frame reaches
    it, so none is counted as starting above it."""
    plan = _stack_plan(registry, [40, 133], [5, 4])
    with pytest.raises(P.PlanError) as ei:
        P.clamp_blends(plan, stack["v2"], reg=registry, policy="clamp")
    msg = str(ei.value)
    assert "evaluates upper down to 129.000 km" in msg
    assert f"worst-frame data bottom {UPPER_BASE_KM['v2']:.3f} km" in msg
    assert f"{STACK_NT} of {STACK_NT} frames start above 129.000 km" in msg
    assert plan["blend_report"]["seams"][1]["frames_bot_short"] == STACK_NT
    base = UPPER_BASE_KM["v2"]
    plan = _stack_plan(registry, [40, base + 3.0], [5, 3])
    with pytest.raises(P.PlanError) as ei:
        P.clamp_blends(plan, stack["v2"], reg=registry, policy="clamp")
    assert f"evaluates upper down to {base:.3f} km" in str(ei.value)
    assert f"0 of {STACK_NT} frames start above {base:.3f} km" in str(ei.value)
    assert plan["blend_report"]["seams"][1]["frames_bot_short"] == 0


# ----------------------------------------------------------- pure-plan pass


def test_5_a_satisfying_plan_passes_through_to_its_deck(stack, registry):
    """A plan inside every window -- its seam-2 ramp base exactly on the
    stated payload floor -- keeps its key objects under the default policy,
    and the deck renders the keys as stated."""
    plan = _stack_plan(registry, [40, 121], [5, 16])
    ids = [id(v) for v in plan["z_blend_km"] + plan["dz_blend_km"]]
    P.clamp_blends(plan, stack["v3"], reg=registry, policy="clamp",
                   payload_top_km={2: 105.0})
    assert [id(v) for v in plan["z_blend_km"] + plan["dz_blend_km"]] == ids
    rep = plan["blend_report"]
    assert rep["violations"] == []
    assert rep["seams"][1]["z_lo"] == 105.0 == rep["seams"][1]["ramp_lo_km"]
    assert P.merge_inp_text(plan, dz_km=0.5,
                            casename="2001-01-01 00Z") == _stack_deck(121, 16)


# -------------------------------------------------------------------- auto


def test_6_auto_sizes_the_planted_seam_on_its_measured_disagreement(stack,
                                                                    registry):
    """auto on the v3 tree with a payload floor at 105 km: the window
    105..137.5 km cannot host the width the rule asks for, so the ramp fills
    it with its top on the ceiling; the request is the horizontal vector's
    width measured at the landed centre; a second pass reproduces the keys;
    and without --accept-seam-shortfall the same resolve is a refusal that
    names the short seam alone and the floors of its window."""
    hi_r = math.floor(min(JAW_TOP_KM) - 2.0)
    half = 0.5 * (hi_r - 105.0)
    plan = _stack_plan(registry, [40, 140])
    P.clamp_blends(plan, stack["v3"], reg=registry, policy="auto",
                   payload_top_km={2: 105.0}, accept_shortfall=True)
    once = (list(plan["z_blend_km"]), list(plan["dz_blend_km"]))
    assert once == ([40.0, hi_r - half], [5.0, half])
    r = plan["blend_report"]["seams"][1]
    assert r["z_lo"] == 105.0
    assert r["z_hi"] == pytest.approx(min(JAW_TOP_KM) - 2.0)
    assert f"capped at {half:g} km by the window" in r["resolve_note"]
    assert r["want_dz_km"] == pytest.approx(_width_at(hi_r - half))
    assert r["shortfall"] is True
    # The node floor is read where the seam lands too: at 121 km the coarser
    # interval is the upper ladder's (jawara's top interval lies above 130).
    assert r["node_floor_km"] == pytest.approx(0.5 * UPPER_DZ_KM)
    P.clamp_blends(plan, stack["v3"], reg=registry, policy="auto",
                   payload_top_km={2: 105.0}, accept_shortfall=True)
    assert (plan["z_blend_km"], plan["dz_blend_km"]) == once
    with pytest.raises(P.PlanError) as ei:
        P.clamp_blends(_stack_plan(registry, [40, 140]), stack["v3"],
                       reg=registry, policy="auto", payload_top_km={2: 105.0})
    msg = str(ei.value)
    assert "BLEND WIDTH SHORTFALL" in msg
    assert "seam 2 (jawara -> upper)" in msg
    assert "seam 1 (era -> jawara)" not in msg
    assert f"the width rule wants {_width_at(hi_r - half):.2f} km" in msg
    assert (f"floor the upper source's data bottom "
            f"{UPPER_BASE_KM['v3']:.3f} km + margin 2 km, payload floor "
            f"105 km, ceiling the lower source's data top "
            f"{min(JAW_TOP_KM):.3f} km - margin 2 km") in msg
    assert "--accept-seam-shortfall" in msg
    assert "GENERATED base, not a validity limit" in msg


def test_6_auto_is_bounded_by_the_generated_base_and_the_node_floor(stack,
                                                                    registry):
    """auto on the v2 tree: the upper layer generated from 130 km leaves a
    window 5 km wide, and the half-width it can host falls below the floor
    the lower layer's top node interval sets at the landed centre, which the
    note states as that floor and the spacing it comes from."""
    lo, hi_r = UPPER_BASE_KM["v2"] + 2.0, math.floor(min(JAW_TOP_KM) - 2.0)
    half = 0.5 * (hi_r - lo)
    plan = _stack_plan(registry, [40, 140])
    P.clamp_blends(plan, stack["v2"], reg=registry, policy="auto",
                   accept_shortfall=True)
    assert plan["z_blend_km"] == [40.0, hi_r - half]
    assert plan["dz_blend_km"] == [5, half]
    r = plan["blend_report"]["seams"][1]
    assert r["z_lo"] == pytest.approx(lo)
    gap = max(JAW_TOP_KM) - JAW_BELOW_KM[-1]   # every frame's top interval
    assert r["node_floor_km"] == pytest.approx(0.5 * gap)
    assert (f"half-width {half:g} km is below the {0.5 * gap:g} km floor "
            f"set by the {gap:g} km source node spacing at the seam"
            ) in r["resolve_note"]


def test_6_a_moved_seam_is_resolved_against_the_sources(stack, registry):
    """Seam 1 requested at 60 +/- 35 km lands at the top of its own window,
    so seam 2 is placed against the upper layer's measured bottom plus the
    clearance, not against seam 1's requested ramp top (95 km); seam 2's
    ramp top lands on its ceiling with the half-width the disagreement asks
    for AT the landed centre, narrower here than at the requested 140 km; and
    the resolved plan is a fixed point of another auto run."""
    floor_km = float(registry["defaults"]["blend_dz_km"])
    plan = _stack_plan(registry, [60, 140], [35, 5])
    P.clamp_blends(plan, stack["v3"], reg=registry, policy="auto",
                   accept_shortfall=True)
    once = (list(plan["z_blend_km"]), list(plan["dz_blend_km"]))
    assert once[0][0] == math.floor(min(ERA_TOP_KM) - 2.0) - floor_km
    assert once[1][0] == floor_km
    r2 = plan["blend_report"]["seams"][1]
    lo = UPPER_BASE_KM["v3"] + 2.0
    assert r2["z_lo"] == r2["z_lo_data"] == pytest.approx(lo)
    assert r2["prev_ramp_top_km"] == pytest.approx(95.0)
    assert (f"window [{lo:.2f}, {min(JAW_TOP_KM) - 2.0:.2f}] km"
            in P.format_blend_report(plan["blend_report"]))
    z2, dz2 = once[0][1], once[1][1]
    assert z2 + dz2 == math.floor(min(JAW_TOP_KM) - 2.0)
    assert r2["want_dz_km"] == pytest.approx(_width_at(z2))
    assert dz2 == math.ceil(_width_at(z2)) < math.ceil(_width_at(140.0))
    assert r2["shortfall"] is False
    for _ in range(2):
        P.clamp_blends(plan, stack["v3"], reg=registry, policy="auto",
                       accept_shortfall=True)
        assert (plan["z_blend_km"], plan["dz_blend_km"]) == once


def test_6_overlapping_requested_ramps_on_the_planted_stack(stack,
                                                          registry):
    """Seam 1 requested at 60 +/- 78 km reaches 138 km, above the lower
    layer's data top: auto places both seams as it places the moved seam,
    and clamp refuses with the empty window, names its floor as seam 1's
    REQUESTED ramp top rather than the sources' floor, and suggests the keys
    auto emits."""
    moved = _stack_plan(registry, [60, 140], [35, 5])
    P.clamp_blends(moved, stack["v3"], reg=registry, policy="auto",
                   accept_shortfall=True)
    plan = _stack_plan(registry, [60, 140], [78, 5])
    P.clamp_blends(plan, stack["v3"], reg=registry, policy="auto",
                   accept_shortfall=True)
    assert (plan["z_blend_km"], plan["dz_blend_km"]) == \
        (moved["z_blend_km"], moved["dz_blend_km"])
    plan = _stack_plan(registry, [60, 140], [78, 5])
    with pytest.raises(P.PlanError) as ei:
        P.clamp_blends(plan, stack["v3"], reg=registry, policy="clamp")
    msg = str(ei.value)
    assert (f"admissible ramp window [138.000, {min(JAW_TOP_KM) - 2.0:.3f}]"
            " km") in msg
    assert ("the floor is seam 1's REQUESTED ramp top, not the sources' "
            f"{UPPER_BASE_KM['v3'] + 2.0:.3f} km") in msg
    zs, dzs = moved["z_blend_km"], moved["dz_blend_km"]
    assert (f"--z-blend {zs[0]:g} {zs[1]:g}  --dz-blend {dzs[0]:g} "
            f"{dzs[1]:g}") in msg
    assert "--blend-policy auto" in msg


def test_6_auto_refusal_does_not_recommend_itself(tmp_path, registry):
    """An empty window is a refusal under both policies -- but the auto run
    that just failed must not be offered as the remedy."""
    d = str(tmp_path)
    ns = (1, 1, 3, 3, 1)
    write_source(d, "low", ns, False, [0.0, 5000.0, 10000.0],
                 data=_const_uv(ns, lambda i, j: 0.0, lambda i, j: 0.0))
    write_source(d, "high", ns, False, [12000.0, 16000.0, 20000.0],
                 data=_const_uv(ns, lambda i, j: 0.0, lambda i, j: 0.0))
    base = {"layers": [{"name": "low", "sources": []},
                       {"name": "high", "sources": []}],
            "z_blend_km": [10.0], "dz_blend_km": [2.0],
            "zo0_km": 0.0, "zo1_km": 20.0}
    plan = copy.deepcopy(base)
    with pytest.raises(P.PlanError) as ei:
        P.clamp_blends(plan, d, reg=registry, policy="clamp")
    assert "or re-resolve automatically with:  --blend-policy auto" in str(
        ei.value)
    plan = copy.deepcopy(base)
    with pytest.raises(P.PlanError) as ei:
        P.clamp_blends(plan, d, reg=registry, policy="auto")
    msg = str(ei.value)
    assert "or re-resolve automatically with" not in msg
    assert "satisfy with:" not in msg              # nothing to suggest either
    assert "--blend-policy report records the finding" in msg


def test_6_measured_disagreement_on_the_planted_stack(stack):
    """|dU| and |dV| are the mean MAGNITUDES of the per-frame jumps, frame f
    of the upper layer less frame f of the lower (the planted jumps differ by
    frame in magnitude and sign, so a re-paired frame or a mean of the signed
    jumps moves the value), over the frames in which both layers bracket the
    height: at 140 km the frame whose jawara top stops below it does not
    count."""
    du, dv, n = P.seam_disagreement("jawara", "upper", 140.0, stack["v2"])
    assert n == sum(t >= 140.0 for t in JAW_TOP_KM) == STACK_NT - 1
    assert (du, dv) == pytest.approx(_seam2_jump(140.0))
    du, dv, n = P.seam_disagreement("jawara", "upper", 121.0, stack["v3"])
    assert n == STACK_NT
    assert (du, dv) == pytest.approx(_seam2_jump(121.0))
    # The lower layers drift together, so seam 1 hands over without a jump.
    assert P.seam_disagreement("era", "jawara", 40.0, stack["v3"]) == \
        pytest.approx((0.0, 0.0, STACK_NT))


# --------------------------------------------------------- registry mode
def test_7_registry_mode_is_advisory(registry, tmp_path):
    """No converted data -> the plan is untouched and nothing raises."""
    spec = P.IntentSpec(bbox=(-32.25, -28.25, -72.74, -68.74), z_top_km=300.0,
                        t_start="2023-01-21", t_end="2023-01-23")
    plan = P.build_plan(spec, registry)
    before = (list(plan["z_blend_km"]), list(plan["dz_blend_km"]))
    P.clamp_blends(plan, None, reg=registry, policy="clamp")
    assert plan["blend_report"]["source"] == "registry"
    assert (plan["z_blend_km"], plan["dz_blend_km"]) == before
    # An empty directory is registry mode too, not a crash.
    P.clamp_blends(plan, str(tmp_path), reg=registry, policy="clamp")
    assert plan["blend_report"]["source"] == "registry"


def test_7_sharpened_rule_3_warns_on_the_old_jawara_default(registry):
    """The retired jawara_top_km 140 default put the ramp 5 km above the
    declared JAWARA ceiling; the check now sees it."""
    reg = copy.deepcopy(registry)
    reg["defaults"]["jawara_top_km"] = 140
    spec = P.IntentSpec(bbox=(-32.25, -28.25, -72.74, -68.74), z_top_km=300.0,
                        t_start="2023-01-21", t_end="2023-01-23")
    plan = P.build_plan(spec, reg)
    hits = [w for w in plan["warnings"] if "evaluates jawara up to 145 km" in w]
    assert len(hits) == 1 and "declared ceiling 140 km" in hits[0]
    assert not [w for w in plan["warnings"] if "evaluates era" in w]


def test_7_shipped_default_stack_is_clean(registry):
    spec = P.IntentSpec(bbox=(-32.25, -28.25, -72.74, -68.74), z_top_km=300.0,
                        t_start="2023-01-21", t_end="2023-01-23")
    plan = P.build_plan(spec, registry)
    assert plan["z_blend_km"] == [40.0, 125.0]
    assert [w for w in plan["warnings"] if "blend ramp evaluates" in w] == []


def test_7_bottom_mirror_in_registry_mode(registry):
    """A ramp reaching below a source's declared floor is flagged."""
    reg = copy.deepcopy(registry)
    reg["defaults"]["blend_dz_km"] = 12
    spec = P.IntentSpec(bbox=(-32.25, -28.25, -72.74, -68.74), z_top_km=200.0,
                        t_start="2023-01-21", t_end="2023-01-23",
                        composition="default-meteor", form="2d",
                        station="ALO")
    plan = P.build_plan(spec, reg)
    hits = [w for w in plan["warnings"]
            if "evaluates condor down to 68 km" in w]
    assert len(hits) == 1 and "declared floor 70 km" in hits[0]


def test_7_band_top_past_the_ceiling_is_still_a_hard_error(registry):
    """The pre-existing refusal survives the sharpening: HWM stops at 500 km."""
    spec = P.IntentSpec(bbox=(-32.25, -28.25, -72.74, -68.74), z_top_km=650.0,
                        t_start="2023-01-21", t_end="2023-01-23")
    with pytest.raises(P.PlanError) as ei:
        P.build_plan(spec, registry)
    assert "exceeds hwm ceiling 500 km" in str(ei.value)


# ---------------------------------------------------------------- overrides
def test_cli_overrides_and_payload_parsing(registry):
    spec = P.IntentSpec(bbox=(-32.25, -28.25, -72.74, -68.74), z_top_km=300.0,
                        t_start="2023-01-21", t_end="2023-01-23")
    plan = P.build_plan(spec, registry, z_blend=[40, 121], dz_blend=[5, 16])
    assert plan["z_blend_km"] == [40.0, 121.0]
    assert plan["dz_blend_km"] == [5.0, 16.0]
    with pytest.raises(P.PlanError):
        P.build_plan(spec, registry, z_blend=[121])
    assert P.parse_payload_top(["2:105", "1:8.5"]) == {2: 105.0, 1: 8.5}
    with pytest.raises(P.PlanError):
        P.parse_payload_top(["105"])
    with pytest.raises(P.PlanError):
        P.clamp_blends({"layers": [], "z_blend_km": [], "dz_blend_km": [],
                        "zo0_km": 0.0, "zo1_km": 1.0}, None, reg=registry,
                       policy="nonsense")


# ---------------------------------------------------------------- headroom
def test_8_run_model_headroom():
    """Unchanged at the registry default half-width; deepened past it."""
    assert B.run_model_z0(140.0, 5.0, 2.0) == 130.0 == max(140.0 - 10, 0)
    assert B.run_model_z0(125.0, 5.0, 2.0) == 115.0 == max(125.0 - 10, 0)
    assert B.run_model_z0(140.0, 16.0, 2.0) == 122.0
    assert B.run_model_z0(125.0, 16.0, 2.0) == 107.0
    assert B.run_model_z0(5.0, 5.0, 2.0) == 0.0
    for band in (40.0, 80.0, 100.0, 110.0, 125.0, 140.0, 200.0):
        for dz in (0.0, 1.0, 5.0, 8.0):
            assert B.run_model_z0(band, dz, 2.0) == max(band - 10, 0)


# --------------------------------------------- issue #363: the ramp's base
def test_8_run_model_base_follows_the_stated_ramp():
    """(a) The generated base is min(the band-base rule, ramp_lo - margin).

    The band-base rule reads the half-width alone, so it is the ramp base
    only while the seam sits at the band edge.  A seam the plan states lower
    -- the owner's 120 +/- 20 km hand-over, against a 125 km band base --
    puts the ramp base 5 km under what that rule reserves, and the layer
    would be splined below its own lowest node exactly as before.
    """
    # The default placement of every band: ramp_lo = band_lo - dz_below, so
    # the extra term is not binding and the historical base is unchanged.
    for band in (40.0, 80.0, 110.0, 125.0, 140.0, 200.0):
        for dz in (0.0, 1.0, 5.0, 8.0, 16.0, 20.0):
            assert (B.run_model_z0(band, dz, 2.0, band - dz)
                    == B.run_model_z0(band, dz, 2.0))
    # The owner's seam: band base 125 km, ramp 100-140 km.  The band-base
    # rule reserves 125 - (20 + 2) = 103 km; the ramp needs 100 - 2 = 98 km.
    assert B.run_model_z0(125.0, 20.0, 2.0) == 103.0
    assert B.run_model_z0(125.0, 20.0, 2.0, 100.0) == 98.0
    # It is a floor on the base, never a ceiling: a seam ABOVE the default
    # placement leaves the deeper band-base value in force.
    assert B.run_model_z0(125.0, 20.0, 2.0, 130.0) == 103.0
    # ... and it binds even at the registry floor half-width, where the
    # band-base rule returns its historical 10 km of headroom.
    assert B.run_model_z0(125.0, 5.0, 2.0, 100.0) == 98.0
    assert B.run_model_z0(12.0, 5.0, 2.0, 1.0) == 0.0        # clamped at 0


def test_the_hwm14_adapter_holds_no_site_default(monkeypatch, tmp_path, capsys):
    """Without --datadir and HWM14_DATA the HWM14 adapter stops naming both (the stage's
    prerequisites), never reading a directory of one site."""
    import importlib
    monkeypatch.delenv("HWM14_DATA", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    import hwm_run
    hwm_run = importlib.reload(hwm_run)
    with pytest.raises(SystemExit) as e:
        hwm_run.main(["--start", "2024-10-01", "--end", "2024-10-01",
                      "--bbox", "-38", "-28", "-75", "-65"])
    err = capsys.readouterr().err
    assert e.value.code == 2 and "--datadir or set HWM14_DATA" in err, err
    assert str(tmp_path) not in err


def test_8_adapter_is_asked_for_the_stated_ramps_base(monkeypatch):
    """(a) end to end at the adapter surface: the --z0 hwm_run.py/msis_run.py
    are invoked with is the base the stated seam needs."""
    seen = []
    monkeypatch.setattr(B, "sh",
                        lambda script, args, cwd=None:
                        seen.append((script, [str(v) for v in args])))
    spec = P.IntentSpec(bbox=(-32.25, -28.25, -72.74, -68.74), z_top_km=650.0,
                        t_start="2023-01-21", t_end="2023-01-23")
    spec.form, spec.station = "2d", "ALO"
    job = {"name": "upper", "sources": ["hwm", "msis"],
           "band_km": [125.0, 650.0]}

    def z0_of(dz_below, ramp_lo, src="hwm"):
        seen.clear()
        B.run_adapter(src, spec, job, "/tmp", 1, (-30.25, -70.74), "ALO",
                      dz_below_km=dz_below, margin_km=2.0,
                      ramp_lo_km=ramp_lo)
        script, args = seen[-1]
        assert script == ("hwm_run.py" if src == "hwm" else "msis_run.py")
        return args[args.index("--z0") + 1]

    assert z0_of(5.0, 120.0) == "115"       # historical default placement
    assert z0_of(20.0, 100.0) == "98"       # the 120 +/- 20 km seam
    assert z0_of(20.0, 100.0, "msis") == "98"
    assert z0_of(5.0, 125.0) == "115"       # ramp_lo above the rule: no change


def test_8_build_rechecks_the_ramp_base_on_the_converted_files(stack,
                                                              monkeypatch,
                                                              tmp_path,
                                                              capsys):
    """(a) The builder's last check, on a planted tree whose upper layer
    stands at 90 km while the stated seam 100 +/- 15 km asked for a base at
    85 - 2 = 83 km (an adapter that did not deliver its base): the build stops
    with rc 2 under the policy that only records, and writes no deck.  The
    check keeps the clearance: a seam 106 +/- 15 km, whose 91 km ramp base
    lies above the 90 km data bottom but within 2 km of it, stops alike."""
    for z2, need in ((100, 83), (106, 89)):
        out = tmp_path / ("bg%d" % z2)
        out.mkdir()
        _stub_converted_chain(monkeypatch, stack["v3"], out)
        rc = B.main(_stack_argv(out, "--blend-policy", "report",
                                "--z-blend", "40", z2,
                                "--dz-blend", "5", "15"))
        err = capsys.readouterr().err
        assert rc == 2
        assert (f"layer upper was generated from {need} km and its converted "
                f"data bottom is {UPPER_BASE_KM['v3']:g} km") in err
        assert (f"ramp base of {z2 - 15} km, which needs a data bottom at or "
                f"below {need} km") in err
        assert not os.path.exists(str(out / "merge_wind.inp"))


# -------------------------------------- issue #363: what sizes the width
def _uniform_layer(d, name, z0_km, z1_km, dz_km, u, v, nt=2):
    """A converted trio on one column with a uniform ladder and constant
    (height-independent) U/V, so a seam statistic at any bracketed height is
    exactly (u, v)."""
    z = [1000.0 * (z0_km + i * dz_km)
         for i in range(int(round((z1_km - z0_km) / dz_km)) + 1)]
    ns = (1, 1, len(z), 3, nt)
    write_source(d, name, ns, False, z,
                 data=_const_uv(ns, lambda i, j: u, lambda i, j: v))


def _two_layer_plan(lo, hi, z_blend, dz_blend, z_top=200.0):
    return {"layers": [{"name": lo, "sources": []},
                       {"name": hi, "sources": []}],
            "z_blend_km": [float(z_blend)], "dz_blend_km": [float(dz_blend)],
            "zo0_km": 0.0, "zo1_km": z_top}


def test_8_auto_width_is_sized_on_the_horizontal_vector(tmp_path, registry):
    """(b) The width rule reads hypot(|dU|, |dV|), the quantity the target and
    the FLAGGED verdict are stated on -- a purely meridional hand-over used to
    size at the registry floor because only |dU| was read."""
    d = str(tmp_path)
    _uniform_layer(d, "lo", 0.0, 200.0, 2.0, 0.0, 0.0)
    _uniform_layer(d, "hi", 0.0, 200.0, 2.0, 0.0, 48.0)
    assert P.seam_disagreement("lo", "hi", 100.0, d)[:2] == (0.0, 48.0)
    assert P.blend_width_km(0.0, 3.0, 5.0) == 5.0          # what |dU| asked
    plan = _two_layer_plan("lo", "hi", 100.0, 5.0)
    P.clamp_blends(plan, d, reg=registry, policy="auto")
    # 1.25 * 48 / 3 = 20 km, and the window (98 km half) can host it.
    assert plan["dz_blend_km"] == [20.0]
    assert plan["z_blend_km"] == [100.0]
    r = plan["blend_report"]["seams"][0]
    assert r["want_dz_km"] == pytest.approx(20.0)
    assert r["shortfall"] is False


def test_8_auto_width_enforces_the_node_spacing_floor(tmp_path, registry):
    """(b) The documented second floor -- the ramp at least as wide as the
    coarser side's local node interval -- is enforced, not only printed."""
    d = str(tmp_path)
    _uniform_layer(d, "lo", 0.0, 200.0, 2.0, 10.0, 0.0)
    _uniform_layer(d, "hi", 0.0, 210.0, 30.0, 10.0, 0.0)   # coarse side
    assert P.seam_disagreement("lo", "hi", 100.0, d)[:2] == (0.0, 0.0)
    assert P.source_node_spacing_km("hi", 100.0, d)[1] == 30.0
    plan = _two_layer_plan("lo", "hi", 100.0, 5.0)
    P.clamp_blends(plan, d, reg=registry, policy="auto")
    # No disagreement at all, so the shear rule asks for nothing; the floor
    # is half the 30 km node interval, not the registry 5 km.
    assert plan["dz_blend_km"] == [15.0]
    r = plan["blend_report"]["seams"][0]
    assert r["node_floor_km"] == pytest.approx(15.0)
    assert r["floor_eff_km"] == pytest.approx(15.0)
    assert r["shortfall"] is False


def test_8_auto_refuses_a_shortfall_and_the_flag_accepts_it(tmp_path,
                                                            registry):
    """(c) A half-width the window cannot grow to is a refusal; the operator
    accepts it explicitly.  (d) The window keeps the margin at its bottom."""
    d = str(tmp_path)
    _uniform_layer(d, "lo", 0.0, 120.0, 2.0, 0.0, 0.0)
    _uniform_layer(d, "hi", 100.0, 200.0, 2.0, 60.0, 0.0)
    plan = _two_layer_plan("lo", "hi", 110.0, 5.0)
    with pytest.raises(P.PlanError) as ei:
        P.clamp_blends(plan, d, reg=registry, policy="auto")
    msg = str(ei.value)
    assert "BLEND WIDTH SHORTFALL" in msg
    assert "seam 1 (lo -> hi)" in msg
    assert "the width rule wants 25.00 km" in msg      # 1.25 * 60 / 3
    assert "--accept-seam-shortfall" in msg
    assert "GENERATED base, not a validity limit" in msg

    plan = _two_layer_plan("lo", "hi", 110.0, 5.0)
    P.clamp_blends(plan, d, reg=registry, policy="auto",
                   accept_shortfall=True)
    assert plan["dz_blend_km"] == [8.0]                # half the 16 km window
    rep = plan["blend_report"]
    assert rep["shortfalls"] == [1] and rep["accept_shortfall"] is True
    r = rep["seams"][0]
    # (d) the same 2 km clearance at both ends: the ramp base does not land
    # on the upper source's lowest node, where its natural spline sets y''=0.
    assert r["bot_km"] == pytest.approx(100.0)
    assert r["z_lo"] == pytest.approx(102.0)
    assert r["z_hi"] == pytest.approx(118.0)
    assert r["ramp_lo_km"] >= r["bot_km"] + r["margin_km"] - 1e-9
    assert "ACCEPTED SHORTFALL" in P.format_blend_report(rep)


def test_8_clamp_keeps_the_margin_below_the_upper_source(tmp_path, registry):
    """(d) A stated ramp whose base sits inside the clearance is refused by
    clamp, the way a ramp top inside the clearance already was."""
    d = str(tmp_path)
    _uniform_layer(d, "lo", 0.0, 120.0, 2.0, 0.0, 0.0)
    _uniform_layer(d, "hi", 100.0, 200.0, 2.0, 0.0, 0.0)
    # ramp base 101 km: above the upper source's lowest node (100 km), but
    # inside the 2 km clearance.
    plan = _two_layer_plan("lo", "hi", 106.0, 5.0)
    with pytest.raises(P.PlanError) as ei:
        P.clamp_blends(plan, d, reg=registry, policy="clamp")
    assert "evaluates hi down to 101.000 km" in str(ei.value)
    assert "admissible ramp window [102.000, 118.000] km" in str(ei.value)
    # one metre of clearance more and the same plan is accepted
    plan = _two_layer_plan("lo", "hi", 107.0, 5.0)
    P.clamp_blends(plan, d, reg=registry, policy="clamp")
    assert plan["blend_report"]["violations"] == []


# ------------------------------------------------------------- shear table
def write_wind(path, nx, ny, nz, nt, u, v, z_km=None, z_range=(0.0, 100.0)):
    """A minimal lattice background.neutral, written by wind_file.py's writer:
    a one-row composition, the 240-byte block with the hourly frame window
    Time[t0:t1] and the when=/f107= tokens the builder has merge_wind stamp,
    an optional explicit z axis (km in, metres stored), then the U,V,T,p
    body (T 200 K, p the isothermal hydrostatic column from 1e5 Pa at z = 0)."""
    import numpy as np
    import wind_file as wf
    blk = wf.lattice_block("synthetic", 1, (0.0, float(nt - 1)),
                           (nx, ny, nz, nt),
                           ((0.0, 1.0), (0.0, 1.0),
                            None if z_km is not None else z_range),
                           when="2001-01-01T00:00", f107=150.0)
    head = wf.lattice_text(blk, [("0.0", "1.4", "287.0")])
    body = np.zeros((nt, 4, nz, ny, nx))
    body[:, 0] = u
    body[:, 1] = v
    body[:, 2] = 200.0
    z_m = 1000.0 * (np.asarray(z_km, dtype=float) if z_km is not None
                    else np.linspace(z_range[0], z_range[1], nz))
    body[:, 3] = 1.0e5 * np.exp(-z_m * 9.80665 / (287.0 * 200.0))[:, None, None]
    axes = [] if z_km is None else [[zz * 1000.0 for zz in z_km]]
    wf.write_lattice(path, head, axes, body)


def test_9_shear_table_synthetic_uniform(tmp_path):
    """A 20 m/s/km ramp imposed over 45-55 km is measured exactly there."""
    import numpy as np
    nz, nt = 201, 2
    z = np.linspace(0.0, 100.0, nz)
    u = np.where(z < 45.0, 0.0, np.where(z > 55.0, 200.0, (z - 45.0) * 20.0))
    p = str(tmp_path / "background.neutral")
    write_wind(p, 1, 1, nz, nt, u[None, :, None, None],
               np.zeros((nz, 1, 1)))
    buf = io.StringIO()
    rows = B.seam_shear_table(p, {"z_blend_km": [50.0], "dz_blend_km": [5.0]},
                              out=buf, target=3.0)
    ramp = [r for r in rows if r["band"] == "ramp"][0]
    assert ramp["lo_km"] == 45.0 and ramp["hi_km"] == 55.0
    assert ramp["du_mean"] == pytest.approx(20.0, abs=1e-3)
    assert ramp["du_max"] == pytest.approx(20.0, abs=1e-3)
    assert ramp["flag"] is True
    for r in rows:
        if r["band"] in ("below", "above"):
            assert r["du_max"] == pytest.approx(0.0, abs=1e-6)
    txt = buf.getvalue()
    assert "FLAGGED" in txt
    # The third column is hypot(|dU/dz|,|dV/dz|) -- the horizontal shear
    # vector the FLAGGED verdict is computed on -- and must not be labelled
    # as a shear of the vertical velocity W.
    assert "|dUh/dz|  20.00/ 20.00" in txt
    assert "|dW/dz|" not in txt


def test_9_shear_table_stretched_z(tmp_path):
    """An explicit (non-uniform) z block is used as the real ladder."""
    import numpy as np
    z = [0.0, 10.0, 20.0, 30.0, 40.0, 45.0, 50.0, 55.0, 60.0, 80.0, 100.0]
    nz = len(z)
    u = np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 100.0, 200.0, 200.0,
                  200.0, 200.0])
    p = str(tmp_path / "background.neutral")
    write_wind(p, 1, 1, nz, 1, u[None, :, None, None],
               np.zeros((nz, 1, 1)), z_km=z)
    buf = io.StringIO()
    rows = B.seam_shear_table(p, {"z_blend_km": [50.0], "dz_blend_km": [5.0]},
                              out=buf, target=3.0)
    ramp = [r for r in rows if r["band"] == "ramp"][0]
    # the two 5-km intervals inside the ramp each carry 100/5 = 20 m/s/km
    assert ramp["n_levels"] == 2
    assert ramp["du_max"] == pytest.approx(20.0, abs=1e-3)
    assert ramp["flag"] is True


def test_9_shear_table_no_flag_inside_a_sheared_layer(tmp_path):
    """A seam placed inside genuinely sheared air is not flagged."""
    import numpy as np
    nz = 201
    z = np.linspace(0.0, 100.0, nz)
    u = 20.0 * z                                   # uniform 20 m/s/km column
    p = str(tmp_path / "background.neutral")
    write_wind(p, 1, 1, nz, 1, u[None, :, None, None],
               np.zeros((nz, 1, 1)))
    rows = B.seam_shear_table(p, {"z_blend_km": [50.0], "dz_blend_km": [5.0]},
                              out=io.StringIO(), target=3.0)
    ramp = [r for r in rows if r["band"] == "ramp"][0]
    assert ramp["du_max"] == pytest.approx(20.0, abs=1e-3)
    assert ramp["flag"] is False


def test_10_shear_table_of_a_three_seam_multi_frame_product(tmp_path):
    """Each seam of the plan gets its three bands, numbered as merge_wind.inp
    numbers the seams, and every frame of both components is reduced: an
    ambient dU/dz of 1 and dV/dz of -0.5 m/s/km in all three frames; in the
    first frame a V step of -8 m/s/km across seam 1's ramp (35-45 km), in the
    second a U step of 10 m/s/km across seam 3's ramp (135-145 km), the last
    frame ambient.  Each step flags its own seam, the V step through the
    horizontal vector alone; seam 2 (85-95 km) carries no step and is not
    flagged; a band's maximum is the maximum over the frames, its mean the
    mean over them, and a shear is a magnitude whatever its sign."""
    import numpy as np
    nz, nt = 401, 3
    z = np.linspace(0.0, 200.0, nz)                    # 0.5 km ladder
    u = np.empty((nt, nz, 1, 1))
    v = np.empty((nt, nz, 1, 1))
    u[:, :, 0, 0] = 1.0 * z
    v[:, :, 0, 0] = -0.5 * z
    v[0, :, 0, 0] -= np.clip(8.0 * (z - 35.0), 0.0, 80.0)
    u[1, :, 0, 0] += np.clip(10.0 * (z - 135.0), 0.0, 100.0)
    p = str(tmp_path / "background.neutral")
    write_wind(p, 1, 1, nz, nt, u, v, z_range=(0.0, 200.0))
    rows = B.seam_shear_table(p, {"z_blend_km": [40.0, 90.0, 140.0],
                                  "dz_blend_km": [5.0, 5.0, 5.0]},
                              out=io.StringIO(), target=3.0)
    by = {(r["seam"], r["band"]): r for r in rows}
    assert sorted(by) == [(0, "column")] + [
        (s, b) for s in (1, 2, 3) for b in ("above", "below", "ramp")]
    amb = math.hypot(1.0, 0.5)

    def stats(r, du_max, du_mean, dv_max, dv_mean, tot_max):
        got = [r[k] for k in ("du_max", "du_mean", "dv_max", "dv_mean",
                              "tot_max")]
        assert got == pytest.approx([du_max, du_mean, dv_max, dv_mean,
                                     tot_max], abs=1e-3)

    v_step = by[(1, "ramp")]                           # frames 8.5, 0.5, 0.5
    assert (v_step["lo_km"], v_step["hi_km"]) == (35.0, 45.0)
    stats(v_step, 1.0, 1.0, 8.5, 9.5 / 3, math.hypot(1.0, 8.5))
    assert v_step["flag"] is True
    u_step = by[(3, "ramp")]                           # frames 1, 11, 1
    assert (u_step["lo_km"], u_step["hi_km"]) == (135.0, 145.0)
    stats(u_step, 11.0, 13.0 / 3, 0.5, 0.5, math.hypot(11.0, 0.5))
    assert u_step["flag"] is True
    stats(by[(2, "ramp")], 1.0, 1.0, 0.5, 0.5, amb)
    assert by[(2, "ramp")]["flag"] is False
    for s in (1, 2, 3):
        for band in ("below", "above"):
            stats(by[(s, band)], 1.0, 1.0, 0.5, 0.5, amb)
    assert by[(0, "column")]["du_max"] == pytest.approx(11.0, abs=1e-3)
    assert by[(0, "column")]["dv_max"] == pytest.approx(8.5, abs=1e-3)


# --------------------------------------------------------- lattice gate #220
# merge_wind evaluates every later source on source 1's x/y/t lattice, so a
# source that does not COVER that lattice is cubic-extrapolated over the
# uncovered nodes.  Node counts may differ freely (the sources are on their
# own grids and cadences); only coverage is the criterion.


def _lat_plan(*names):
    return {"layers": [{"name": n, "sources": []} for n in names]}


def _two(d, lo_kw=None, hi_kw=None):
    """A two-layer lattice fixture: 'base' is the merge lattice, 'up' the
    source measured against it.  Both carry a trivial 2-level ladder."""
    z = [0.0, 10000.0]
    lo_kw = dict(lo_kw or {})
    hi_kw = dict(hi_kw or {})
    lo_ns = lo_kw.pop("ns", (4, 1, 2, 3, 4))
    hi_ns = hi_kw.pop("ns", (4, 1, 2, 3, 4))
    write_source(d, "base", lo_ns, False, z, **lo_kw)
    write_source(d, "up", hi_ns, False, z, **hi_kw)
    return _lat_plan("base", "up")


def test_19_lattice_under_coverage_x_is_refused(tmp_path):
    """The source's longitude span stops short of the lattice at both ends."""
    d = str(tmp_path)
    plan = _two(d, lo_kw=dict(x=[0.0, 1.0, 2.0, 3.0]),
                hi_kw=dict(ns=(3, 1, 2, 3, 4), x=[1.0, 1.5, 2.0]))
    with pytest.raises(P.PlanError) as ei:
        P.check_lattice(plan, d)
    msg = str(ei.value)
    assert "layer up, x axis (longitude)" in msg
    assert "source span [1, 2] deg on 3 node(s)" in msg
    assert "the base lattice [0, 3] deg on 4 node(s)" in msg
    assert "1 lattice node(s) BELOW the source, by up to 1 deg" in msg
    assert "1 lattice node(s) ABOVE the source, by up to 1 deg" in msg
    assert "coverage tolerance 0.0005 deg" in msg     # 1e-3 * the 0.5 gap
    assert "NOT clamped to the intersection" in msg
    # the report is recorded even on the refusing path
    rep = plan["lattice_report"]
    assert rep["source"] == "measured" and rep["target"] == "base"
    assert rep["violations"] == [("up", "x")]
    assert rep["layers"][0]["axes"]["y"]["verdict"] == "ok"


def test_19_lattice_under_coverage_t_is_refused(tmp_path):
    """A short time window is the same defect on the t axis."""
    d = str(tmp_path)
    plan = _two(d, lo_kw=dict(t=[0.0, 3600.0, 7200.0, 10800.0]),
                hi_kw=dict(ns=(4, 1, 2, 3, 3),
                           t=[0.0, 3600.0, 7200.0]))
    with pytest.raises(P.PlanError) as ei:
        P.check_lattice(plan, d)
    msg = str(ei.value)
    assert "layer up, t axis (time window)" in msg
    assert "1 lattice node(s) ABOVE the source, by up to 3600 s" in msg
    assert "x axis" not in msg and "y axis" not in msg


def test_19_lattice_over_coverage_with_different_counts_is_accepted(tmp_path):
    """Node counts legitimately differ (ERA5 0.25 deg against HWM 5 deg, an
    hourly source against a 3-hourly one): only COVERAGE is the criterion."""
    d = str(tmp_path)
    plan = _two(d, lo_kw=dict(ns=(4, 1, 2, 3, 4), x=[0.0, 1.0, 2.0, 3.0],
                              t=[0.0, 3600.0, 7200.0, 10800.0]),
                hi_kw=dict(ns=(2, 1, 2, 3, 2), x=[-5.0, 8.0],
                           t=[-600.0, 20000.0]))
    P.check_lattice(plan, d)
    rep = plan["lattice_report"]
    assert rep["violations"] == []
    assert [a["verdict"] for a in rep["layers"][0]["axes"].values()] \
        == ["ok", "ok", "ok"]
    assert "every later source covers the merge lattice" in \
        P.format_lattice_report(rep)


def test_19_lattice_collapsed_columns_are_accepted(tmp_path):
    """The 2-D collapsed class: every source is one column at the SAME
    reference point (collapse_to_column relabels x/y bit-identically), so a
    1-node axis against a 1-node lattice is an exact match, not a refusal."""
    import numpy as np
    d = str(tmp_path)
    plan = _two(d, lo_kw=dict(ns=(1, 1, 2, 3, 4), x=[-70.74], y=[-30.25],
                              t=[0.0, 3600.0, 7200.0, 10800.0]),
                hi_kw=dict(ns=(1, 1, 2, 3, 2), x=[-70.74], y=[-30.25],
                           t=[0.0, 10800.0]))
    P.check_lattice(plan, d)
    assert plan["lattice_report"]["violations"] == []
    # Two collapsed columns one float32 unit apart (relative 1.1e-7) are the
    # same column within the one-node tolerance 1e-6 * |x|; a thousandth of
    # a degree apart (1.4e-5) they are not.  One directory per fixture.
    ulp = float(np.nextafter(np.float32(-70.74), np.float32(0.0)))
    for name, x, ok in (("ulp", ulp, True), ("far", -70.739, False)):
        dd = str(tmp_path / name)
        os.makedirs(dd)
        plan = _two(dd, lo_kw=dict(ns=(1, 1, 2, 3, 2), x=[-70.74], y=[0.0]),
                    hi_kw=dict(ns=(1, 1, 2, 3, 2), x=[x], y=[0.0]))
        if ok:
            P.check_lattice(plan, dd)
            assert plan["lattice_report"]["violations"] == []
        else:
            with pytest.raises(P.PlanError) as ei:
                P.check_lattice(plan, dd)
            assert "layer up, x axis" in str(ei.value)
            assert plan["lattice_report"]["violations"] == [("up", "x")]


def test_19_lattice_one_node_source_against_a_lattice_is_refused(tmp_path):
    """A single-column source onto a multi-column lattice: merge_wind's own
    one-node refusal (a one-point spline is undefined), stated at plan time."""
    d = str(tmp_path)
    plan = _two(d, lo_kw=dict(ns=(3, 1, 2, 3, 2), x=[0.0, 1.0, 2.0]),
                hi_kw=dict(ns=(1, 1, 2, 3, 2), x=[1.0]))
    with pytest.raises(P.PlanError) as ei:
        P.check_lattice(plan, d)
    msg = str(ei.value)
    assert "layer up, x axis" in msg
    assert "a one-point spline is undefined" in msg
    assert plan["lattice_report"]["layers"][0]["axes"]["x"]["verdict"] \
        == "one-node"


def test_19_lattice_dateline_branch_is_anchored(tmp_path):
    """Each source is unwrapped independently, so a date-line-crossing source
    can land a whole turn from the lattice.  lattice_spans mirrors
    merge_wind's lon_branch: the axis is shifted rigidly by 360*k, k chosen on
    the midpoints, and the coverage test then sees the real overlap."""
    d = str(tmp_path)
    # lattice -180..-179 (no crossing); source 178.5..181.5 STORED as
    # 178.5, 179.5, -179.5, -178.5 -- it unwraps onto the +180 branch and
    # must be shifted by -360 to be compared with the lattice.
    plan = _two(d, lo_kw=dict(ns=(3, 1, 2, 3, 2),
                              x=[-180.0, -179.5, -179.0]),
                hi_kw=dict(ns=(4, 1, 2, 3, 2),
                           x=[178.5, 179.5, -179.5, -178.5]))
    P.check_lattice(plan, d)
    rep = plan["lattice_report"]
    assert rep["violations"] == []
    up = [s for s in rep["spans"] if s["name"] == "up"][0]
    assert up["x_shift_deg"] == -360.0
    assert up["x"][:2] == [-181.5, -178.5]
    # the lattice keeps its own branch: source 1 is never shifted
    base = [s for s in rep["spans"] if s["name"] == "base"][0]
    assert base["x_shift_deg"] == 0.0 and base["x"][:2] == [-180.0, -179.0]


def test_19_lattice_report_policy_warns_without_refusing(tmp_path, capsys):
    d = str(tmp_path)
    plan = _two(d, lo_kw=dict(x=[0.0, 1.0, 2.0, 3.0]),
                hi_kw=dict(ns=(3, 1, 2, 3, 4), x=[1.0, 1.5, 2.0]))
    P.check_lattice(plan, d, policy="report")
    out = capsys.readouterr().out
    assert "WARNING: LATTICE GATE REJECTED" in out
    assert plan["lattice_report"]["violations"] == [("up", "x")]
    with pytest.raises(P.PlanError):
        P.check_lattice(plan, d, policy="clamp")   # not a lattice policy


def test_19_lattice_descending_dateline_source_1_is_repaired(tmp_path):
    """A DESCENDING date-line-crossing merge lattice: the signed unwrap makes
    it descending-but-continuous, the endpoint flip orders it, and the
    wind-header normalisation (x0 >= -180) puts it back on the accepted
    branch.  Pinned to the exact endpoints, because this axis is copied
    verbatim into the product header."""
    d = str(tmp_path)
    # physical 195..175 deg E, stored in (-180, 180] and descending
    plan = _two(d, lo_kw=dict(ns=(5, 1, 2, 3, 2),
                              x=[-165.0, -170.0, -175.0, 180.0, 175.0]),
                hi_kw=dict(ns=(5, 1, 2, 3, 2),
                           x=[175.0, 180.0, -175.0, -170.0, -165.0]))
    spans = P.lattice_spans(plan, d)
    base = spans[0]["x"]
    assert (base["lo"], base["hi"], base["n"]) == (175.0, 195.0, 5)
    assert list(base["nodes"]) == [175.0, 180.0, 185.0, 190.0, 195.0]
    assert base["shift_deg"] == 0.0          # layer 1 is never anchored
    assert spans[1]["x"]["lo"] == 175.0 and spans[1]["x"]["hi"] == 195.0
    assert base["lo"] >= -180.0 and base["hi"] <= 360.0   # header window
    P.check_lattice(plan, d)
    assert plan["lattice_report"]["violations"] == []


def test_19_lattice_non_monotone_axis_is_a_located_refusal(tmp_path):
    """The plan-time mirror of merge_wind's axis_mono: an interior inversion
    must NOT be quietly sorted here and then refused at the merge."""
    # NOTE: one directory per fixture.  _SPAN_CACHE is keyed by
    # (path, st_mtime_ns, size), and st_mtime_ns does not advance between two
    # same-size rewrites inside one timer tick on this filesystem, so
    # rewriting grid.base in place would be served from the cache.
    d = str(tmp_path / "inv")
    os.makedirs(d)
    plan = _two(d, lo_kw=dict(x=[-75.0, -70.0, -72.0, -65.0]))
    with pytest.raises(P.PlanError) as ei:
        P.check_lattice(plan, d)
    msg = str(ei.value)
    assert "layer base carries a non-monotone x axis in grid.base" in msg
    assert "node 3 value -72 does not exceed node 2 value -70" in msg
    assert "monotone coordinate axis" in msg
    assert "ABSOLUTE epoch seconds" not in msg     # not a repeated node
    # a repeated node carries the float32 / epoch-seconds hint
    d2 = str(tmp_path / "dup")
    os.makedirs(d2)
    plan = _two(d2, lo_kw=dict(ns=(4, 1, 2, 3, 4),
                               t=[0.0, 3600.0, 3600.0, 7200.0]))
    with pytest.raises(P.PlanError) as ei:
        P.check_lattice(plan, d2)
    assert "non-monotone t axis" in str(ei.value)
    assert "ABSOLUTE epoch seconds" in str(ei.value)


def test_19_lattice_report_policy_survives_an_unreadable_axis(tmp_path,
                                                              capsys):
    """policy='report' never raises -- not even on the refusals lattice_spans
    itself makes, which precede the policy branch."""
    d = str(tmp_path / "gone")                 # one directory per fixture
    os.makedirs(d)
    plan = _two(d)
    os.remove(os.path.join(d, "grid.up"))
    P.check_lattice(plan, d, policy="report")
    out = capsys.readouterr().out
    assert "WARNING:" in out and "grid.up: no such file" in out
    rep = plan["lattice_report"]
    assert rep["source"] == "unreadable" and rep["violations"]
    assert "grid.up" in P.format_lattice_report(rep)
    # a non-monotone axis is downgraded the same way
    d2 = str(tmp_path / "inv")
    os.makedirs(d2)
    plan = _two(d2, lo_kw=dict(x=[-75.0, -70.0, -72.0, -65.0]))
    P.check_lattice(plan, d2, policy="report")
    assert plan["lattice_report"]["source"] == "unreadable"
    assert "non-monotone" in capsys.readouterr().out


def test_19_lattice_empty_plan_is_a_clean_report(tmp_path):
    """No layers: nothing to measure, and no IndexError on layers[0]."""
    plan = {"layers": []}
    P.check_lattice(plan, str(tmp_path))
    rep = plan["lattice_report"]
    assert rep["violations"] == [] and rep["target"] is None
    assert "no layers" in rep["notes"][0]


def test_19_lattice_without_converted_files_does_not_run(tmp_path):
    """No --data-dir (or no converted info.<layer>): the registry carries no
    bbox or time coverage, so the gate records that it could not run."""
    plan = _lat_plan("base", "up")
    P.check_lattice(plan, None)
    rep = plan["lattice_report"]
    assert rep["source"] == "unavailable" and rep["violations"] == []
    assert "measured-only" in rep["notes"][0]
    assert "lattice report:" in P.format_lattice_report(rep)
    P.check_lattice(plan, str(tmp_path))           # empty directory
    assert plan["lattice_report"]["source"] == "unavailable"


def test_19_lattice_missing_grid_file_is_a_located_plan_error(tmp_path):
    d = str(tmp_path / "gone")                 # one directory per fixture
    os.makedirs(d)
    plan = _two(d)
    os.remove(os.path.join(d, "grid.up"))
    with pytest.raises(P.PlanError) as ei:
        P.check_lattice(plan, d)
    assert "grid.up: no such file" in str(ei.value)
    # a truncated grid file is located too, not an IndexError
    d2 = str(tmp_path / "short")
    os.makedirs(d2)
    plan = _two(d2)
    with open(os.path.join(d2, "grid.up"), "wb") as f:
        f.write(struct.pack("<2f", 0.0, 1.0))
    with pytest.raises(P.PlanError) as ei:
        P.check_lattice(plan, d2)
    assert "grid.up: 2 float32 values" in str(ei.value)


def test_19_lattice_accepts_a_writer_formed_collapsed_stack(stack):
    """The 2-D collapsed class as the writer converts it: every layer one
    column at the same point and the same relative hourly window, accepted
    on both planted trees."""
    for tree in stack.values():
        plan = _lat_plan("era", "jawara", "upper")
        P.check_lattice(plan, tree)
        rep = plan["lattice_report"]
        assert rep["source"] == "measured" and rep["violations"] == []
        for s in rep["spans"]:
            assert s["x"] == [STACK_LON, STACK_LON, 1]
            assert s["y"] == [STACK_LAT, STACK_LAT, 1]
            assert s["t"] == [0.0, 3600.0 * (STACK_NT - 1), STACK_NT]


def _refusal_counts(tree):
    """(message, per-axis (n_lo, n_hi) of the jawara layer, the report rows by
    layer) of a refused three-layer tree."""
    plan = _lat_plan("era", "jawara", "upper")
    with pytest.raises(P.PlanError) as ei:
        P.check_lattice(plan, tree)
    rows = {r["name"]: r for r in plan["lattice_report"]["layers"]}
    ax = rows["jawara"]["axes"]
    return (str(ei.value),
            {k: (ax[k]["n_lo"], ax[k]["n_hi"]) for k in ("x", "y", "t")},
            rows)


def test_19_lattice_refuses_a_layer_converted_on_its_own_sub_box(tmp_path):
    """The defect the gate exists for, on a planted 4-D stack: the middle
    layer was converted on its own coarse sub-box, so 18 of the 41 lattice
    longitudes and 8 of its 17 latitudes sit outside its data, while the
    window is covered and the layer above covers the lattice exactly.  The
    counts are asserted PER AXIS off the report, not as bare substrings that
    either axis could satisfy, and only the short layer is named."""
    d = str(tmp_path)
    z, t = [0.0, 10000.0], [0.0, 3600.0, 7200.0, 10800.0]
    write_source(d, "era", (41, 17, 2, 3, 4), False, z, t=t,
                 x=[-80.0 + 0.25 * i for i in range(41)],     # -80 .. -70
                 y=[-34.0 + 0.25 * j for j in range(17)])     # -34 .. -30
    write_source(d, "jawara", (12, 5, 2, 3, 4), False, z, t=t,
                 x=[-78.0 + 0.5 * i for i in range(12)],      # -78 .. -72.5
                 y=[-33.5 + 0.5 * j for j in range(5)])       # -33.5 .. -31.5
    write_source(d, "upper", (5, 5, 2, 3, 4), False, z, t=t,
                 x=[-80.0 + 2.5 * i for i in range(5)],
                 y=[-34.0 + 1.0 * j for j in range(5)])
    msg, cnt, rows = _refusal_counts(d)
    assert cnt["x"] == (8, 10)
    assert cnt["y"] == (2, 6)
    assert cnt["t"] == (0, 0)                # the window itself is covered
    assert [rows["upper"]["axes"][k]["verdict"] for k in ("x", "y", "t")] \
        == ["ok", "ok", "ok"]                # covers exactly
    assert "layer jawara, x axis (longitude)" in msg
    assert "layer jawara, y axis (latitude)" in msg
    assert "8 lattice node(s) BELOW the source, by up to 2 deg" in msg
    assert "6 lattice node(s) ABOVE the source, by up to 1.5 deg" in msg
    assert "layer upper" not in msg and "t axis" not in msg


# -------------------------------------------- content-keyed file cache #227
# The planner caches the parsed converted files.  Keyed on the stat triple
# (path, st_mtime_ns, st_size) it served the PREVIOUS contents of any file
# rewritten in place at the same size inside one timestamp tick -- one full
# second on the Lustre scratch the converted trees live on, and
# convert_assim_data.py is re-run in place from a subprocess of the very
# process that then runs the gates.  Every arm below forces the stat triple to
# be identical across the rewrite with os.utime(ns=...), so the arms measure
# the key and not a race against the clock.


def _same_stat_rewrite(path, write):
    """Run `write()` over `path` and restore its size/mtime signature.

    Asserts the rewrite left the stat triple the old cache key was built from
    bit-identical, so a stale hit is what the arm actually exercises.
    """
    st = os.stat(path)
    write()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    new = os.stat(path)
    assert (new.st_size, new.st_mtime_ns) == (st.st_size, st.st_mtime_ns)


def test_20_same_tick_axis_rewrite_is_not_served_stale(tmp_path):
    """The measured defect: grid.<layer> rewritten at the same size inside one
    timer tick, and the axes read again."""
    d = str(tmp_path)
    ns, z = (4, 1, 2, 3, 4), [0.0, 10000.0]
    write_source(d, "base", ns, False, z, x=[0.0, 1.0, 2.0, 3.0])
    assert list(P._grid_xyt("base", d)[0]) == [0.0, 1.0, 2.0, 3.0]
    _same_stat_rewrite(
        os.path.join(d, "grid.base"),
        lambda: write_source(d, "base", ns, False, z,
                             x=[10.0, 11.0, 12.0, 13.0]))
    assert list(P._grid_xyt("base", d)[0]) == [10.0, 11.0, 12.0, 13.0]


def test_20_same_tick_interior_height_rewrite_is_not_served_stale(tmp_path):
    """A rewrite that changes only the INTERIOR of the height block.

    The axes ahead of it and the last level behind it are untouched, so a key
    built from the file's first and last blocks would alias too: the identity
    has to cover the whole range the payload is parsed from.
    """
    d = str(tmp_path)
    ns = (1, 1, 5, 3, 1)

    def levels(z2):
        return [[[[0.0]], [[1000.0]], [[z2]], [[3000.0]], [[4000.0]]]]

    write_source(d, "base", ns, True, levels(2000.0))
    assert list(P._grid_z_km("base", d)[0, :, 0, 0]) == [0.0, 1.0, 2.0, 3.0,
                                                         4.0]
    _same_stat_rewrite(os.path.join(d, "grid.base"),
                       lambda: write_source(d, "base", ns, True,
                                            levels(2500.0)))
    assert list(P._grid_z_km("base", d)[0, :, 0, 0]) == [0.0, 1.0, 2.5, 3.0,
                                                         4.0]


def test_20_same_tick_field_rewrite_is_not_served_stale(tmp_path):
    """background.<layer> carries the same guarantee: the seam statistics are
    read off it, so a stale field block would size a ramp against data the
    merge no longer holds."""
    d = str(tmp_path)
    ns, z = (1, 1, 2, 3, 1), [0.0, 10000.0]

    def data(u):
        return [[[[[u]], [[u]]], [[[0.0]], [[0.0]]], [[[0.0]], [[0.0]]]]]

    write_source(d, "base", ns, False, z, data=data(10.0))
    assert P._layer_uv("base", d)[0][0, 0, 0, 0] == 10.0
    _same_stat_rewrite(os.path.join(d, "background.base"),
                       lambda: write_source(d, "base", ns, False, z,
                                            data=data(40.0)))
    assert P._layer_uv("base", d)[0][0, 0, 0, 0] == 40.0


def test_20_a_rewritten_info_re_derives_the_grid_payloads(tmp_path):
    """The dependency channel the stat key never covered at all: the ladder
    and the axes are parsed WITH the counts in info.<layer>, so a rewritten
    info must re-derive them even when grid.<layer> is byte-identical."""
    d = str(tmp_path)
    with open(os.path.join(d, "grid.base"), "wb") as f:
        f.write(struct.pack("<6f", 0.0, 1.0, 2.0, 3000.0, 4000.0, 5000.0))

    def info(n1):
        with open(os.path.join(d, "info.base"), "w") as f:
            f.write(f"{n1} 1 2 3 1 False False\n")
            f.write("Fields ['u', 'v', 't']\n")

    info(1)                                   # x(1) y(1) t(1), then z(2)
    assert list(P._grid_z_km("base", d)[0, :, 0, 0]) == [3.0, 4.0]
    assert list(P._grid_xyt("base", d)[0]) == [0.0]
    st = os.stat(os.path.join(d, "grid.base"))
    info(2)                                   # x(2) y(1) t(1), then z(2)
    assert os.stat(os.path.join(d, "grid.base")).st_mtime_ns == st.st_mtime_ns
    assert list(P._grid_z_km("base", d)[0, :, 0, 0]) == [4.0, 5.0]
    assert list(P._grid_xyt("base", d)[0]) == [0.0, 1.0]


def test_20_lattice_gate_sees_a_same_tick_rewrite_between_calls(tmp_path):
    """The gate-level statement, and the pin's own boundary: the per-call
    identity snapshot must not survive the call that opened it."""
    d = str(tmp_path)
    # Same node counts on both sides of the rewrite, so info.<layer> and
    # grid.<layer> keep their sizes and only the longitudes move: the merge
    # lattice [0, 3] ends up outside the rewritten source's span at both ends.
    ok = dict(ns=(4, 1, 2, 3, 4), x=[0.0, 1.0, 2.0, 3.0])
    short = dict(ns=(4, 1, 2, 3, 4), x=[1.0, 1.2, 1.4, 2.0])
    plan = _two(d, lo_kw=ok, hi_kw=dict(ok))
    first = copy.deepcopy(plan)
    P.check_lattice(first, d)                        # identical lattices
    assert first["lattice_report"]["violations"] == []
    st = {n: os.stat(os.path.join(d, n))
          for n in ("grid.base", "info.base", "grid.up", "info.up")}
    _two(d, lo_kw=ok, hi_kw=short)                   # rewrite in place
    for n, s in st.items():
        os.utime(os.path.join(d, n), ns=(s.st_atime_ns, s.st_mtime_ns))
    assert os.stat(os.path.join(d, "grid.base")).st_size == \
        st["grid.base"].st_size                      # source 1 truly unchanged
    with pytest.raises(P.PlanError) as ei:
        P.check_lattice(copy.deepcopy(plan), d)
    assert "layer up, x axis (longitude)" in str(ei.value)


def test_20_one_gate_call_reads_each_byte_range_once(tmp_path):
    """The cheap path stays cheap: the identity snapshot pins each range for
    the duration of a gate, so a whole-file digest is not paid per lookup --
    and the gate reports on one state of the tree rather than two."""
    d = str(tmp_path)
    z = [0.0, 10000.0]
    plane = [[1.0] * 4]                       # (n2, n1)
    frame = [[plane, plane]] * 3              # (n4, n3, n2, n1)
    for n in ("era", "jawara", "upper"):
        write_source(d, n, (4, 1, 2, 3, 4), False, z, x=[0.0, 1.0, 2.0, 3.0],
                     data=[frame] * 4)
    seen = []
    orig = P._read_id

    def spy(path, lo=0, hi=None):
        seen.append((path, lo, hi))
        return orig(path, lo, hi)

    def under_spy(fn):
        P._read_id = spy
        try:
            fn()
        finally:
            P._read_id = orig

    layers = _lat_plan("era", "jawara", "upper")["layers"]
    under_spy(lambda: P.check_lattice({"layers": layers}, d))
    assert len(seen) == len(set(seen)), seen
    seen.clear()
    under_spy(lambda: P.clamp_blends(
        {"layers": layers, "z_blend_km": [3.0, 6.0],
         "dz_blend_km": [1.0, 1.0]}, d,
        reg={"defaults": {}, "sources": {}}, policy="auto",
        accept_shortfall=True))
    assert len(seen) == len(set(seen)), seen
    # ... and the pin does not outlive the call that opened it.
    seen.clear()
    under_spy(lambda: P.check_lattice({"layers": layers}, d))
    assert (os.path.join(d, "info.era"), 0, None) in seen


def test_20_a_truncation_between_open_and_read_is_a_located_refusal(tmp_path):
    """A file that shrinks between the size the open recorded and the bytes
    the read delivered -- the writer is a subprocess, so the window is real.

    The payload has to be sized from the BYTES IN HAND: sized from the stat,
    the axes would come back short with no diagnostic at all and the ladder
    would raise a bare reshape ValueError instead of a located refusal.
    """
    d = str(tmp_path)
    write_source(d, "base", (4, 1, 2, 3, 4), False, [0.0, 10000.0],
                 x=[0.0, 1.0, 2.0, 3.0])
    orig = P._read_id

    def shrunk(path, lo=0, hi=None):          # stat stands, bytes vanish
        fid, raw = orig(path, lo, hi)
        return (fid, raw[:4]) if path.endswith("grid.base") else (fid, raw)

    P.clear_span_cache()
    P._read_id = shrunk
    try:
        with pytest.raises(P.PlanError) as ei:
            P._grid_xyt("base", d)
        assert "grid.base: 1 float32 values" in str(ei.value)
        assert "for the x/y/t axes" in str(ei.value)
        with pytest.raises(P.PlanError) as ei:
            P._grid_z_km("base", d)
        assert "grid.base: 10 float32 values" in str(ei.value)
        assert "h_vary=False" in str(ei.value)
    finally:
        P._read_id = orig
    # nothing was cached from the short read: the intact file reads normally
    assert list(P._grid_xyt("base", d)[0]) == [0.0, 1.0, 2.0, 3.0]


def test_20_an_outer_snapshot_composes_across_gates(tmp_path):
    """A caller that wraps a sequence of gates in one `span_snapshot` gets one
    identification per range for the WHOLE sequence: a gate reuses the active
    pins instead of shadowing them with its own, which would silently reduce
    the outer snapshot to a no-op."""
    d = str(tmp_path)
    plane = [[1.0] * 4]
    frame = [[plane, plane]] * 3
    for n in ("era", "jawara", "upper"):
        write_source(d, n, (4, 1, 2, 3, 4), False, [0.0, 10000.0],
                     x=[0.0, 1.0, 2.0, 3.0], data=[frame] * 4)
    seen = []
    orig = P._read_id

    def spy(path, lo=0, hi=None):
        seen.append((path, lo, hi))
        return orig(path, lo, hi)

    layers = _lat_plan("era", "jawara", "upper")["layers"]
    P.clear_span_cache()
    P._read_id = spy
    try:
        with P.span_snapshot():
            P.check_lattice({"layers": layers}, d)
            n_first = len(seen)
            P.clamp_blends({"layers": layers, "z_blend_km": [3.0, 6.0],
                            "dz_blend_km": [1.0, 1.0]}, d,
                           reg={"defaults": {}, "sources": {}},
                           policy="report")
    finally:
        P._read_id = orig
    assert len(seen) == len(set(seen)), seen
    assert set(seen[:n_first]).isdisjoint(seen[n_first:]), seen
    assert n_first and len(seen) > n_first    # both gates did read something


def test_20_a_rewritten_range_supersedes_its_cached_payload(tmp_path):
    """Bounded growth: a tree iterated in place holds one parsed payload per
    byte range, not one per version.  Each superseded version used to stay
    reachable forever (a full parsed payload per rewrite)."""
    d = str(tmp_path)
    ns, z = (4, 1, 2, 3, 4), [0.0, 10000.0]
    write_source(d, "base", ns, False, z, x=[0.0, 1.0, 2.0, 3.0])
    P.clear_span_cache()
    P._grid_xyt("base", d)
    P._grid_z_km("base", d)
    n_slots = len(P._SPAN_CACHE)
    assert n_slots == 3                       # info, axis prefix, height block
    for k in range(1, 6):
        base = float(k * 10)
        _same_stat_rewrite(
            os.path.join(d, "grid.base"),
            lambda b=base: write_source(d, "base", ns, False, z,
                                        x=[b, b + 1.0, b + 2.0, b + 3.0]))
        assert list(P._grid_xyt("base", d)[0])[0] == base
        P._grid_z_km("base", d)
        assert len(P._SPAN_CACHE) == n_slots


def test_20_clear_span_cache_empties_the_cache(tmp_path):
    """The release helper a long-running driver can call; freshness never
    depends on it."""
    d = str(tmp_path)
    write_source(d, "base", (4, 1, 2, 3, 4), False, [0.0, 10000.0])
    P._grid_xyt("base", d)
    assert P._SPAN_CACHE
    P.clear_span_cache()
    assert not P._SPAN_CACHE
    assert list(P._grid_xyt("base", d)[0]) == [0.0, 1.0, 2.0, 3.0]


# ------------------------------------------------------- end-to-end wiring
def test_17_idealized_mode_never_reaches_the_blend_gate(monkeypatch, tmp_path):
    """--mode idealized keeps its historical path: no plan, no clamp, no
    shear table, so the analytic product is untouched."""
    called = []
    monkeypatch.setattr(P, "clamp_blends",
                        lambda *a, **k: called.append("clamp"))
    monkeypatch.setattr(B, "seam_shear_table",
                        lambda *a, **k: called.append("shear"))
    monkeypatch.setattr(B, "build_idealized_mode",
                        lambda a, outdir: called.append("idealized") or 0)
    rc = B.main(["--mode", "idealized", "--z-top", "200",
                 "--outdir", str(tmp_path)])
    assert rc == 0 and called == ["idealized"]


def test_18_main_writes_the_keys_it_resolves_on_the_planted_stack(
        stack, monkeypatch, tmp_path, capsys):
    """The realistic chain on a copy of the planted v3 tree, adapters and
    Fortran programs stubbed: both gates run on the converted files, lattice
    first, each printing its report; merge_wind.inp and plan.json carry the
    keys auto resolved; and the seam table reads the deployed (stabilized)
    file over the resolved ramp."""
    out = tmp_path / "bg"
    out.mkdir()
    _stub_converted_chain(
        monkeypatch, stack["v3"], out,
        product=lambda p: write_wind(p, 1, 1, 601, 2, 0.0, 0.0,
                                     z_range=(0.0, 300.0)))
    del COLUMN_CALLS[:]
    rc = B.main(_stack_argv(out, "--blend-policy", "auto",
                            "--payload-top", "2:105",
                            "--accept-seam-shortfall"))
    assert rc == 0
    hi_r = math.floor(min(JAW_TOP_KM) - 2.0)
    half = 0.5 * (hi_r - 105.0)
    with open(str(out / "merge_wind.inp")) as f:
        deck = f.read()
    assert f"z_blend2 {hi_r - half:g}k" in deck
    assert f"dz_blend2 {half:g}k" in deck
    # the composition column of the build: at the plan's reference point and
    # the default epoch, read by merge_wind under its default name
    assert COLUMN_CALLS == [((STACK_LAT, STACK_LON), "2001-01-01T00:00")]
    words = [ln.split()[0] for ln in deck.splitlines()]
    assert set(words) == {"zo0", "zo1", "dz0", "ref_lon", "ref_lat", "ref_itime",
                          "n_smooth_x", "n_smooth_y", "n_smooth_z", "z_blend1",
                          "dz_blend1", "z_blend2", "dz_blend2", "i_hydrostatic",
                          "ref_p", "ref_k", "dat_names", "casename", "prov_when",
                          "prov_f107"}
    with open(str(out / "plan.json")) as f:
        rec = json.load(f)
    assert rec["z_blend_km"] == [40.0, hi_r - half]
    assert rec["dz_blend_km"] == [5, half]
    assert rec["blend_report"]["source"] == "measured"
    assert rec["blend_report"]["seams"][1]["verdict"] == "resolved"
    assert rec["lattice_report"]["source"] == "measured"
    assert rec["lattice_report"]["violations"] == []
    assert rec["lattice_report"]["target"] == "era"
    log = capsys.readouterr().out
    assert log.index("=== LATTICE GATE ===") < log.index("=== BLEND GATE ===")
    assert "lattice report (measured axes, policy refuse" in log
    assert "every later source covers the merge lattice" in log
    assert "blend report (measured spans, policy auto" in log
    assert "seam shear table: background.neutral_stable" in log
    assert f"{105.0:.2f}-{hi_r:.2f}" in log


def test_18_main_refuses_a_violating_configuration_by_default(
        stack, monkeypatch, tmp_path, capsys):
    """Without --blend-policy the builder gates under clamp: the planted v2
    tree cannot host 140 +/- 5 km, so the chain stops BEFORE merge_wind.inp
    is written, with the located refusal on stderr and rc 2, after the
    lattice gate has run and passed."""
    out = tmp_path / "bg"
    out.mkdir()
    _stub_converted_chain(monkeypatch, stack["v2"], out)
    rc = B.main(_stack_argv(out, "--z-blend", "40", "140",
                            "--dz-blend", "5", "5"))
    cap = capsys.readouterr()
    assert rc == 2
    assert "BLEND CLAMP REJECTED" in cap.err
    assert "seam 2 (jawara -> upper)" in cap.err
    assert not os.path.exists(str(out / "merge_wind.inp"))
    assert cap.out.index("=== LATTICE GATE ===") \
        < cap.out.index("=== BLEND GATE ===")
    assert "every later source covers the merge lattice" in cap.out


# ------------------------------- issue #366: the reach a seam actually has
def test_21_a_seam_below_the_band_top_draws_no_ceiling_warning(registry):
    """The production hand-over: seam 120 +/- 20 km under a 125 km band top
    evaluates JAWARA to 140 km, exactly its declared ceiling, and the band
    edge plus the half-width (145 km) is not where the merge reads it."""
    spec = P.IntentSpec(bbox=(-45.6, -41.6, 168.1, 172.1), z_top_km=300.0,
                        t_start="2025-06-25", t_end="2025-06-26")
    plan = P.build_plan(spec, registry, z_blend=[37, 120], dz_blend=[5, 20])
    assert [w for w in plan["warnings"] if "blend ramp evaluates" in w] == []


def test_21_a_ramp_past_the_ceiling_still_warns(registry):
    """A seam whose ramp really does reach past the declared ceiling is
    flagged, and the warning quotes the seam rather than the band edge."""
    spec = P.IntentSpec(bbox=(-45.6, -41.6, 168.1, 172.1), z_top_km=300.0,
                        t_start="2025-06-25", t_end="2025-06-26")
    plan = P.build_plan(spec, registry, z_blend=[40, 135], dz_blend=[5, 10])
    hits = [w for w in plan["warnings"] if "evaluates jawara up to 145 km" in w]
    assert len(hits) == 1
    assert "(z_blend 135 + dz_blend 10)" in hits[0]
    assert "declared ceiling 140 km" in hits[0]


def test_21_the_no_seam_path_keeps_the_band_edge_form(registry):
    """check_plan with no resolved seam has only the band edges to read, and
    reproduces the historical band-top text."""
    reg = copy.deepcopy(registry)
    reg["defaults"]["jawara_top_km"] = 140
    spec = P.IntentSpec(bbox=(-32.25, -28.25, -72.74, -68.74), z_top_km=300.0,
                        t_start="2023-01-21", t_end="2023-01-23")
    layers = P._layers_for(spec, reg)
    ws = P.check_plan(layers, spec, reg, z_blend=None, dz_blend=[5, 5])
    hits = [w for w in ws if "evaluates jawara up to 145 km" in w]
    assert len(hits) == 1
    assert "(band top 140 + dz_blend 5)" in hits[0]
    # ... and with neither key the reach is the band edge itself, so the
    # 140 km band top sits exactly on the 140 km ceiling and nothing warns.
    assert [w for w in P.check_plan(layers, spec, reg)
            if "blend ramp evaluates" in w] == []


def test_21_the_lower_side_reads_the_seam_too(registry):
    """The floor mirror of the same rule: a seam stated ABOVE the band base
    lifts the reach the check quotes for the layer above it."""
    reg = copy.deepcopy(registry)
    reg["defaults"]["blend_dz_km"] = 12
    spec = P.IntentSpec(bbox=(-32.25, -28.25, -72.74, -68.74), z_top_km=200.0,
                        t_start="2023-01-21", t_end="2023-01-23",
                        composition="default-meteor", form="2d",
                        station="ALO")
    # band base 80 km, half-width 12 km: the band-edge form reads 68 km, two
    # below CONDOR's declared 70 km floor, and the seam stated at 84 km puts
    # the real reach at 72 km.
    plan = P.build_plan(spec, reg, z_blend=[40, 84, 100],
                        dz_blend=[12, 12, 12])
    assert [w for w in plan["warnings"] if "evaluates condor down" in w] == []
    plan = P.build_plan(spec, reg, z_blend=[40, 80, 100],
                        dz_blend=[12, 12, 12])
    hits = [w for w in plan["warnings"]
            if "evaluates condor down to 68 km" in w]
    assert len(hits) == 1 and "(z_blend 80 - dz_blend 12)" in hits[0]


# --------------- issue #365: the auto policy regenerates a run-model layer
def _stub_realistic_chain(monkeypatch, jawara_top_km=145.0, v_upper=60.0,
                          era_top_km=50.0, v_gain=0.0):
    """Stub the realistic chain around a synthetic converted tree.

    The adapters record the base they are asked for (the real
    `run_model_z0` arithmetic), and the convert step writes the trio that
    base implies -- so a regenerated run-model layer really does show up with
    a lower data bottom, the way the pipeline's own adapters would deliver
    it.  `jawara_top_km` sets the window CEILING (the lower source's data
    top) and `v_upper` the source-to-source disagreement the width rule is
    sized on.  `v_gain` makes that disagreement GROW as the layer is
    generated lower (`v_upper + v_gain*(115 - base)`), the regime the loop's
    own docstring names: each pass reads a larger disagreement below the old
    base and asks for a wider ramp, so the request keeps deepening and a
    finite bound is what stops it.  Returns (adapter calls, generated bases).
    """
    calls, bases = [], {}

    def fake_adapter(src, spec, job, outdir, dt_hours, ref, station,
                     dz_below_km=0.0, margin_km=2.0, ramp_lo_km=None):
        calls.append((src, job["name"], ramp_lo_km))
        if src in ("hwm", "msis"):
            bases[job["name"]] = B.run_model_z0(job["band_km"][0],
                                                dz_below_km, margin_km,
                                                ramp_lo_km)

    def fake_convert(job, spec, outdir, ref):
        name = job["name"]
        if name == "era":
            _uniform_layer(outdir, "era", 0.0, era_top_km, 2.0, 0.0, 0.0)
        elif name == "jawara":
            _uniform_layer(outdir, "jawara", 0.0, jawara_top_km, 2.0, 0.0, 0.0)
        else:
            _uniform_layer(outdir, name, bases[name], 300.0, 10.0, 0.0,
                           v_upper + v_gain * (115.0 - bases[name]))

    def fake_run(cmd, cwd=None):
        n = os.path.basename(str(cmd[0]))
        if n == "merge_wind":
            write_wind(os.path.join(cwd, "background.neutral"), 1, 1, 61, 2,
                       0.0, 0.0, z_range=(0.0, 300.0))
        elif n == "stabilize_wind":
            write_wind(os.path.join(cwd, "background.neutral_stable"), 1, 1,
                       61, 2, 0.0, 0.0, z_range=(0.0, 300.0))

    monkeypatch.setattr(B, "build_column", fake_column)
    monkeypatch.setattr(B, "run_adapter", fake_adapter)
    monkeypatch.setattr(B, "convert_layer", fake_convert)
    monkeypatch.setattr(B, "find_exe", lambda name: "/bin/" + name)
    monkeypatch.setattr(B, "sh", lambda *a, **k: None)
    monkeypatch.setattr(B, "run", fake_run)
    return calls, bases


def _build_argv(outdir, *extra):
    return ["--bbox", "-45.6", "-41.6", "168.1", "172.1",
            "--z-top", "300", "--start", "2025-06-25", "--end", "2025-06-26",
            "--dz", "0.5", "--dt-hours", "1", "--outdir", str(outdir)] \
        + [str(v) for v in extra]


def test_22_the_gate_records_the_base_a_shortfall_needs(tmp_path, registry):
    """The gate measures, per shortfall seam, the ramp the width rule asked
    for laid inside the window with the upper layer's GENERATED base removed
    from its floor, and the base that ramp needs."""
    d = str(tmp_path)
    _uniform_layer(d, "lo", 0.0, 150.0, 2.0, 0.0, 0.0)
    _uniform_layer(d, "hi", 115.0, 300.0, 10.0, 0.0, 48.0)   # generated base
    _uniform_layer(d, "hi2", 115.0, 300.0, 10.0, 0.0, 0.0)   # no disagreement

    def mk(upper="hi", sources=("hwm", "msis")):
        # a FRESH plan per arm: the gate re-places the seams of the plan it is
        # given, and a re-placed centre is a different request
        return {"layers": [{"name": "lo", "sources": ["jawara"]},
                           {"name": upper, "sources": list(sources)}],
                "z_blend_km": [125.0], "dz_blend_km": [5.0],
                "zo0_km": 0.0, "zo1_km": 300.0}

    plan = mk()
    P.clamp_blends(plan, d, reg=registry, policy="auto",
                   accept_shortfall=True)
    r = plan["blend_report"]["seams"][0]
    # window [117, 148]: the 20 km the rule wants does not fit around 125
    assert r["shortfall"] is True
    assert r["want_dz_km"] == pytest.approx(20.0)     # 1.25 * 48 / 3
    assert r["dz_blend_km"] == 15.5
    # with the generated base off the floor the requested centre is kept, and
    # the base is one margin under the foot of that ramp
    assert (r["regen_z_blend_km"], r["regen_dz_blend_km"]) == (125.0, 20.0)
    assert r["regen_base_km"] == 103.0                # 125 - 20 - 2
    # a satisfied seam asks for nothing, and neither does a layer whose data
    # bottom is not the builder's to move
    plan2 = mk(upper="hi2")
    P.clamp_blends(plan2, d, reg=registry, policy="auto")
    assert plan2["blend_report"]["seams"][0]["regen_base_km"] is None
    plan3 = mk(sources=("jawara",))                   # a downloaded layer
    P.clamp_blends(plan3, d, reg=registry, policy="auto",
                   accept_shortfall=True)
    r3 = plan3["blend_report"]["seams"][0]
    assert r3["shortfall"] is True and r3["regen_base_km"] is None
    # a stated payload floor is a science limit a lower base does not move:
    # the request keeps it, and a wanted ramp the window cannot host above it
    # asks for nothing at all
    plan4 = mk()
    P.clamp_blends(plan4, d, reg=registry, policy="auto",
                   payload_top_km={1: 105.0}, accept_shortfall=True)
    r4 = plan4["blend_report"]["seams"][0]
    assert r4["payload_top_km"] == 105.0
    assert r4["regen_base_km"] == 103.0               # the ramp still fits
    plan5 = mk()
    P.clamp_blends(plan5, d, reg=registry, policy="auto",
                   payload_top_km={1: 120.0}, accept_shortfall=True)
    assert plan5["blend_report"]["seams"][0]["regen_base_km"] is None
    # the refusal names the base a builder run would ask for
    with pytest.raises(P.PlanError) as ei:
        P.clamp_blends(mk(), d, reg=registry, policy="auto")
    assert "seam 1 would need hi generated from 103 km" in str(ei.value)


def test_22_auto_regenerates_the_run_model_layer_lower(monkeypatch, tmp_path,
                                                       capsys):
    """The measured defect: under `auto` the upper layer is generated from
    115 km before the seam is resolved, and the window floor that base sets
    caps the half-width at 13 km against the 25 km the width rule asks for.
    The loop lowers the base and the resolved ramp reaches the width."""
    out = tmp_path / "bg"
    out.mkdir()
    calls, bases = _stub_realistic_chain(monkeypatch)
    rc = B.main(_build_argv(out, "--blend-policy", "auto"))
    assert rc == 0
    log = capsys.readouterr().out
    with open(str(out / "plan.json")) as f:
        rec = json.load(f)
    r = rec["blend_report"]["seams"][1]
    # 1.25 * 60 / 3 = 25 km, and the resolved half-width now reaches it
    assert r["want_dz_km"] == pytest.approx(25.0)
    assert rec["dz_blend_km"][1] == 25.0
    assert r["shortfall"] is False
    assert rec["blend_report"]["shortfalls"] == []
    # one regeneration, recorded as provenance in plan.json -- with the bound
    # in force and the reason the loop stopped (issue #365 repair)
    rmi = rec["blend_report"]["run_model_iterations"]
    assert rmi["regen_max"] == B.RUN_MODEL_REGEN_MAX
    assert rmi["exit"] == "fixed-point"
    its = rmi["passes"]
    assert len(its) == 1
    assert its[0]["layer"] == "upper"
    assert its[0]["base_before_km"] == 115.0
    assert its[0]["base_after_km"] == 90.0     # min(125, 142-25) - 25 - 2
    assert its[0]["want_dz_km"] == pytest.approx(25.0)
    assert bases["upper"] == 90.0
    assert "=== RUN-MODEL REGENERATION ===" in log
    assert "upper: generation base 115 -> 90 km" in log
    # the adapters of the regenerated layer ran a second time, and nothing
    # else was re-run
    assert [c for c in calls if c[1] == "upper"] == [
        ("hwm", "upper", 120.0), ("msis", "upper", 120.0),
        ("hwm", "upper", 92.0), ("msis", "upper", 92.0)]
    assert len([c for c in calls if c[1] == "era"]) == 1
    assert len([c for c in calls if c[1] == "jawara"]) == 1
    # the emitted deck carries the resolved keys
    with open(str(out / "merge_wind.inp")) as f:
        deck = f.read()
    assert "z_blend2 117k" in deck and "dz_blend2 25k" in deck


def test_22_a_satisfied_auto_plan_regenerates_nothing(monkeypatch, tmp_path,
                                                      capsys):
    """No shortfall -> no iteration, and the layer is generated exactly once:
    the loop is a repair, not a step of every build."""
    out = tmp_path / "bg"
    out.mkdir()
    calls, _ = _stub_realistic_chain(monkeypatch, v_upper=0.0)
    rc = B.main(_build_argv(out, "--blend-policy", "auto"))
    assert rc == 0
    assert "=== RUN-MODEL REGENERATION ===" not in capsys.readouterr().out
    assert len(calls) == 4          # era, jawara, hwm, msis -- once each
    with open(str(out / "plan.json")) as f:
        rec = json.load(f)
    rmi = rec["blend_report"]["run_model_iterations"]
    assert rmi["passes"] == [] and rmi["exit"] == "fixed-point"


@pytest.mark.parametrize("policy", ["clamp", "report"])
def test_22_the_other_policies_generate_each_layer_once(monkeypatch, tmp_path,
                                                        capsys, policy):
    """clamp and report keep the pre-#365 chain exactly: one adapter run per
    source, no regeneration, and the requested keys in the deck."""
    out = tmp_path / "bg"
    out.mkdir()
    calls, bases = _stub_realistic_chain(monkeypatch)
    rc = B.main(_build_argv(out, "--blend-policy", policy))
    assert rc == 0
    assert "=== RUN-MODEL REGENERATION ===" not in capsys.readouterr().out
    assert len(calls) == 4
    assert bases["upper"] == 115.0
    with open(str(out / "merge_wind.inp")) as f:
        deck = f.read()
    assert "z_blend2 125k" in deck and "dz_blend2 5k" in deck
    with open(str(out / "plan.json")) as f:
        rec = json.load(f)
    assert "run_model_iterations" not in rec["blend_report"]


def test_22_a_stated_seam_under_auto_is_still_honoured(monkeypatch, tmp_path):
    """The loop resolves from the plan's REQUEST on every pass, so a stated
    seam keeps its meaning: its centre is the one the resolve is placed
    against, and its own generation base is the #363 one."""
    out = tmp_path / "bg"
    out.mkdir()
    calls, bases = _stub_realistic_chain(monkeypatch)
    rc = B.main(_build_argv(out, "--blend-policy", "auto",
                            "--z-blend", "40", "117",
                            "--dz-blend", "5", "25"))
    assert rc == 0
    assert bases["upper"] == 90.0                # 117 - 25 - 2, no iteration
    assert len(calls) == 4
    with open(str(out / "plan.json")) as f:
        rec = json.load(f)
    assert rec["z_blend_km"] == [40.0, 117.0]
    assert rec["dz_blend_km"] == [5.0, 25.0]
    assert rec["blend_report"]["run_model_iterations"]["passes"] == []


def test_22_a_shortfall_the_sources_impose_regenerates_nothing(monkeypatch,
                                                               tmp_path,
                                                               capsys):
    """A width the SOURCES cannot support asks for no base at all: the wanted
    ramp does not fit the window even with the generated base removed from
    its floor, so the loop regenerates nothing and the refusal stands."""
    out = tmp_path / "bg"
    out.mkdir()
    # a deliberately extreme disagreement (200 m/s): the rule asks for an
    # 84 km half-width inside a window whose ceiling is the lower source's
    # 124 km data top and whose floor is seam 1's own ramp top
    calls, _ = _stub_realistic_chain(monkeypatch, jawara_top_km=125.0,
                                     v_upper=200.0)
    rc = B.main(_build_argv(out, "--blend-policy", "auto"))
    cap = capsys.readouterr()
    assert rc == 2
    assert "BLEND WIDTH SHORTFALL" in cap.err
    assert ("the builder's run-model regeneration moved no generation base "
            "on this build") in cap.err
    assert "plan gate, not a build" not in cap.err
    assert "run-model regeneration: " not in cap.err      # no pass performed
    assert "=== RUN-MODEL REGENERATION ===" not in cap.out
    assert len(calls) == 4
    assert not os.path.exists(str(out / "merge_wind.inp"))
    # ... and the operator can still accept it explicitly
    out2 = tmp_path / "bg2"
    out2.mkdir()
    _stub_realistic_chain(monkeypatch, jawara_top_km=125.0, v_upper=200.0)
    rc = B.main(_build_argv(out2, "--blend-policy", "auto",
                            "--accept-seam-shortfall"))
    assert rc == 0
    with open(str(out2 / "plan.json")) as f:
        rec = json.load(f)
    assert rec["blend_report"]["shortfalls"] == [2]
    assert rec["blend_report"]["run_model_iterations"]["passes"] == []
    r = rec["blend_report"]["seams"][1]
    assert r["shortfall"] is True and r["regen_base_km"] is None


def test_22_an_empty_window_is_deferred_and_regenerated(monkeypatch,
                                                       tmp_path, capsys):
    """The extreme case of the same circularity: the upper layer's generated
    base plus its clearance sits ABOVE the lower source's data top less the
    clearance, so the seam has no admissible window at all and the resolver
    can measure no width.  The loop now reaches that case -- the width is
    measured on the raw overlap band, the layer is regenerated from the base
    it needs, and the build completes with the ramp the rule asked for."""
    out = tmp_path / "bg"
    out.mkdir()
    # JAWARA measured top 118 km against a 115 km generated base: window
    # floor 117 km, ceiling 116 km
    calls, bases = _stub_realistic_chain(monkeypatch, jawara_top_km=118.0)
    rc = B.main(_build_argv(out, "--blend-policy", "auto"))
    log = capsys.readouterr().out
    assert rc == 0
    assert bases["upper"] == 64.0                 # 91 - 25 - 2
    with open(str(out / "plan.json")) as f:
        rec = json.load(f)
    assert (rec["z_blend_km"][1], rec["dz_blend_km"][1]) == (91.0, 25.0)
    r = rec["blend_report"]["seams"][1]
    assert r["want_dz_km"] == pytest.approx(25.0)
    assert r["shortfall"] is False and r["window_empty"] is False
    rmi = rec["blend_report"]["run_model_iterations"]
    assert rmi["exit"] == "fixed-point" and len(rmi["passes"]) == 1
    assert rmi["passes"][0]["base_before_km"] == 115.0
    assert rmi["passes"][0]["base_after_km"] == 64.0
    assert "=== RUN-MODEL REGENERATION ===" in log
    assert "this pass could place no ramp at all" in log
    assert "[117.000, 116.000] km is empty" in log
    with open(str(out / "merge_wind.inp")) as f:
        deck = f.read()
    assert "z_blend2 91k" in deck and "dz_blend2 25k" in deck


@pytest.mark.parametrize("top,base,seam", [(119.5, 66.0, 93.0),
                                           (118.0, 64.0, 91.0),
                                           (116.0, 62.0, 89.0)])
def test_22_the_window_empty_cliff_is_gone(monkeypatch, tmp_path, top, base,
                                           seam):
    """The defect was a cliff on the loop's own success path: 119.5 km of
    JAWARA worked and 118.0 km refused with no regeneration at all.  Both
    sides of it, and one step further in, now resolve the same way."""
    out = tmp_path / "bg"
    out.mkdir()
    calls, bases = _stub_realistic_chain(monkeypatch, jawara_top_km=top)
    assert B.main(_build_argv(out, "--blend-policy", "auto")) == 0
    assert bases["upper"] == base
    with open(str(out / "plan.json")) as f:
        rec = json.load(f)
    assert (rec["z_blend_km"][1], rec["dz_blend_km"][1]) == (seam, 25.0)


def test_22_an_empty_window_the_sources_own_is_still_refused(monkeypatch,
                                                             tmp_path,
                                                             capsys):
    """A window emptied by a floor the sources own -- here a stated payload
    floor above the lower source's data top -- moves no base and is refused,
    with no product written.  --accept-seam-shortfall accepts a NARROW ramp,
    never one the sources cannot host."""
    for extra in ([], ["--accept-seam-shortfall"]):
        out = tmp_path / ("bg" + str(len(extra)))
        out.mkdir()
        calls, bases = _stub_realistic_chain(monkeypatch,
                                             jawara_top_km=118.0)
        rc = B.main(_build_argv(out, "--blend-policy", "auto",
                                "--payload-top", "2:130", *extra))
        cap = capsys.readouterr()
        assert rc == 2
        assert "BLEND CLAMP REJECTED" in cap.err
        assert "admissible ramp window [130.000, 116.000] km" in cap.err
        assert bases["upper"] == 115.0            # nothing was regenerated
        assert "=== RUN-MODEL REGENERATION ===" not in cap.out
        assert not os.path.exists(str(out / "merge_wind.inp"))


def test_22_an_empty_window_records_the_base_it_needs(tmp_path, registry):
    """The gate's own statement of the deferral: with `defer_empty` the
    empty-window row is a shortfall carrying the width measured on the raw
    overlap band and the base that width needs; without it the window is a
    refusal, and a layer whose base is not the builder's to move is a
    refusal either way."""
    d = str(tmp_path)
    _uniform_layer(d, "lo", 0.0, 118.0, 2.0, 0.0, 0.0)
    _uniform_layer(d, "hi", 115.0, 300.0, 10.0, 0.0, 48.0)

    def mk(sources=("hwm", "msis")):
        return {"layers": [{"name": "lo", "sources": ["jawara"]},
                           {"name": "hi", "sources": list(sources)}],
                "z_blend_km": [125.0], "dz_blend_km": [5.0],
                "zo0_km": 0.0, "zo1_km": 300.0}

    plan = mk()
    P.clamp_blends(plan, d, reg=registry, policy="auto",
                   accept_shortfall=True, defer_empty=True)
    r = plan["blend_report"]["seams"][0]
    assert (r["z_lo"], r["z_hi"]) == (117.0, 116.0)      # floor above ceiling
    assert r["window_empty"] is True and r["shortfall"] is True
    assert r["verdict"] == "violation:window-empty"
    # nothing was resolved, so the plan's own keys are untouched
    assert (plan["z_blend_km"], plan["dz_blend_km"]) == ([125.0], [5.0])
    # the width is MEASURED, on the raw overlap band (115..118 km), not
    # invented from the floor: 1.25 * 48 / 3 = 20 km
    assert r["want_dz_source"] == "raw-overlap"
    assert r["want_probe_km"] == 118.0
    assert r["want_dz_km"] == pytest.approx(20.0)
    # the wanted ramp laid against the window ceiling: 116 - 20 = 96 centre
    assert (r["regen_z_blend_km"], r["regen_dz_blend_km"]) == (96.0, 20.0)
    assert r["regen_base_km"] == 74.0                   # 96 - 20 - 2
    assert "window [117.000, 116.000] km is EMPTY" in r["resolve_note"]
    # the refusal states the empty window and the measured width
    with pytest.raises(P.PlanError) as ei:
        P.clamp_blends(mk(), d, reg=registry, policy="auto",
                       defer_empty=True)
    assert "its admissible window is EMPTY" in str(ei.value)
    assert "measured on the raw overlap band at 118 km" in str(ei.value)
    assert "seam 1 would need hi generated from 74 km" in str(ei.value)
    # without the loop's flag the window is refused where it is found ...
    with pytest.raises(P.PlanError) as ei:
        P.clamp_blends(mk(), d, reg=registry, policy="auto",
                       accept_shortfall=True)
    assert "BLEND CLAMP REJECTED" in str(ei.value)
    # ... and so is a layer the builder does not generate, flag or no flag
    with pytest.raises(P.PlanError) as ei:
        P.clamp_blends(mk(sources=("jawara",)), d, reg=registry,
                       policy="auto", accept_shortfall=True,
                       defer_empty=True)
    assert "BLEND CLAMP REJECTED" in str(ei.value)


def test_22_the_width_of_an_unmeasurable_empty_window_is_the_floor(tmp_path,
                                                                   registry):
    """When the two raw bands do not overlap at all there is no altitude to
    measure a disagreement at, so the request states the floor instead and
    the row says which it used -- no disagreement is invented."""
    d = str(tmp_path)
    _uniform_layer(d, "lo", 0.0, 100.0, 2.0, 0.0, 0.0)
    _uniform_layer(d, "hi", 115.0, 300.0, 10.0, 0.0, 48.0)
    plan = {"layers": [{"name": "lo", "sources": ["jawara"]},
                       {"name": "hi", "sources": ["hwm", "msis"]}],
            "z_blend_km": [125.0], "dz_blend_km": [5.0],
            "zo0_km": 0.0, "zo1_km": 300.0}
    P.clamp_blends(plan, d, reg=registry, policy="auto",
                   accept_shortfall=True, defer_empty=True)
    r = plan["blend_report"]["seams"][0]
    assert r["window_empty"] is True
    assert r["want_dz_source"] == "floor" and r["want_probe_km"] is None
    assert r["want_dz_km"] == pytest.approx(5.0)     # registry blend_dz_km
    assert r["regen_base_km"] == 86.0                # 98 - 5 - 2 - 5


def test_22_the_two_shortfall_texts(monkeypatch, tmp_path, capsys, registry):
    """One refusal, two contexts: planner.py's plan gate names `auto` as the
    remedy, the builder's final gate -- where `auto` has just run -- names
    what its loop did, the base a further pass would ask for and the bound
    key, and never says the refusal is a plan gate."""
    out = tmp_path / "bg"
    out.mkdir()
    # a disagreement that grows as the layer is generated lower: each pass
    # asks for a wider ramp, so a bound of one leaves a real pending request
    calls, bases = _stub_realistic_chain(monkeypatch, v_gain=0.6)
    rc = B.main(_build_argv(out, "--blend-policy", "auto",
                            "--run-model-regen-max", "1"))
    err = capsys.readouterr().err
    assert rc == 2 and bases["upper"] == 90.0
    assert "BLEND WIDTH SHORTFALL" in err
    assert "plan gate, not a build" not in err
    assert ("run-model regeneration: 1 iteration(s) -- upper generated from "
            "115 -> 90 km (stopped at the --run-model-regen-max bound of "
            "1 pass(es))") in err
    assert ("a further pass would ask for seam 2: upper from 76 km; the "
            "bound is what stopped it, so a larger --run-model-regen-max "
            "continues the iteration") in err
    # the planner's own plan gate on the SAME rows -- the converted files the
    # refused build left behind -- keeps the sentence that names the builder
    # as the remedy, and never mentions the builder's own bound
    plan = {"layers": [{"name": "era", "sources": ["era5"]},
                       {"name": "jawara", "sources": ["jawara"]},
                       {"name": "upper", "sources": ["hwm", "msis"]}],
            "z_blend_km": [40.0, 125.0], "dz_blend_km": [5.0, 5.0],
            "zo0_km": 0.0, "zo1_km": 300.0}
    P.clamp_blends(plan, str(out), reg=registry, policy="auto",
                   accept_shortfall=True)
    rows = plan["blend_report"]["seams"]
    assert rows[1]["shortfall"] is True
    txt = P._shortfall_text(rows, 3.0)
    assert "plan gate, not a build" in txt
    assert ("seam 2 would need upper generated from "
            f"{rows[1]['regen_base_km']:g} km") in txt
    assert "--run-model-regen-max" not in txt
    # and the builder's context on those same rows says the accurate thing
    txt2 = P._shortfall_text(rows, 3.0, regen={"regen_max": 1,
                                               "exit": "bound",
                                               "passes": []})
    assert "plan gate, not a build" not in txt2
    assert "moved no generation base on this build" in txt2
    assert "a larger --run-model-regen-max continues the iteration" in txt2


def _never_settles(monkeypatch):
    """Make every shortfall seam ask for 10 km more relief than it has, so
    the loop can only stop at its bound."""
    real_gate = P.clamp_blends

    def gate(plan, *args, **kwargs):
        real_gate(plan, *args, **kwargs)
        for r in plan["blend_report"]["seams"]:
            if r.get("shortfall") and r["layer_hi"] == "upper":
                r["regen_base_km"] = float(r["bot_km"]) - 10.0
                r["regen_z_blend_km"] = r["z_blend_km"]
                r["regen_dz_blend_km"] = r["dz_blend_km"]
        return plan
    monkeypatch.setattr(P, "clamp_blends", gate)


def test_22_the_loop_is_bounded(monkeypatch, tmp_path, capsys):
    """A request that never settles stops at the OPERATOR'S bound: the loop
    costs one HWM14 + NRLMSIS run and one convert per pass, the bound is
    `--run-model-regen-max` (default 8, above the 3 the flagship window
    consumes), and the refusal that follows names the iterations, the bound
    and the base a further pass would have asked for."""
    out = tmp_path / "bg"
    out.mkdir()
    calls, _ = _stub_realistic_chain(monkeypatch, jawara_top_km=125.0,
                                     v_upper=200.0)
    _never_settles(monkeypatch)
    rc = B.main(_build_argv(out, "--blend-policy", "auto",
                            "--run-model-regen-max", "3"))
    err = capsys.readouterr().err
    assert rc == 2
    assert B.RUN_MODEL_REGEN_MAX == 8          # the DEFAULT bound
    assert "BLEND WIDTH SHORTFALL" in err
    assert ("run-model regeneration: 3 iteration(s) -- upper generated from "
            "115 -> 105 -> 95 -> 85 km (stopped at the "
            "--run-model-regen-max bound of 3 pass(es))") in err
    assert len([c for c in calls if c[1] == "upper"]) == 8   # 4 generations
    # the build path never invites the operator to run what it just ran, and
    # names the bound as the remedy for a request the bound stopped
    assert "plan gate, not a build" not in err
    assert "the bound is what stopped the loop; a larger " \
        "--run-model-regen-max continues the iteration" in err
    # the chain line is printed once, not twice
    assert err.count("run-model regeneration: 3 iteration(s)") == 1

    # the same arms with the shortfall accepted: the record lands in plan.json
    out2 = tmp_path / "bg2"
    out2.mkdir()
    _stub_realistic_chain(monkeypatch, jawara_top_km=125.0, v_upper=200.0)
    _never_settles(monkeypatch)
    assert B.main(_build_argv(out2, "--blend-policy", "auto",
                              "--run-model-regen-max", "3",
                              "--accept-seam-shortfall")) == 0
    with open(str(out2 / "plan.json")) as f:
        rmi = json.load(f)["blend_report"]["run_model_iterations"]
    assert rmi["regen_max"] == 3 and rmi["exit"] == "bound"
    assert [(r["base_before_km"], r["base_after_km"])
            for r in rmi["passes"]] == [
        (115.0, 105.0), (105.0, 95.0), (95.0, 85.0)]


def test_22_the_operator_can_raise_the_bound(monkeypatch, tmp_path, capsys):
    """The bound is a key, not a constant: the same never-settling request
    performs as many passes as the operator allows, and one pass per bound
    unit is what it costs."""
    for bound, expect in ((1, 1), (5, 5)):
        out = tmp_path / f"bg{bound}"
        out.mkdir()
        calls, _ = _stub_realistic_chain(monkeypatch, jawara_top_km=125.0,
                                         v_upper=200.0)
        _never_settles(monkeypatch)
        assert B.main(_build_argv(out, "--blend-policy", "auto",
                                  "--run-model-regen-max", str(bound),
                                  "--accept-seam-shortfall")) == 0
        with open(str(out / "plan.json")) as f:
            rmi = json.load(f)["blend_report"]["run_model_iterations"]
        assert rmi["regen_max"] == bound and rmi["exit"] == "bound"
        assert len(rmi["passes"]) == expect
        # two adapters per generation: the first one plus one per pass
        assert len([c for c in calls if c[1] == "upper"]) == 2 * (expect + 1)


def test_22_the_loop_stops_on_its_fixed_point_not_on_the_count(monkeypatch,
                                                               tmp_path,
                                                               capsys):
    """A settling request stops the loop where no base moves, well inside a
    bound of 8, and the record says so -- the count is the safety bound, not
    the termination rule."""
    out = tmp_path / "bg"
    out.mkdir()
    calls, bases = _stub_realistic_chain(monkeypatch)
    assert B.main(_build_argv(out, "--blend-policy", "auto")) == 0
    log = capsys.readouterr().out
    with open(str(out / "plan.json")) as f:
        rmi = json.load(f)["blend_report"]["run_model_iterations"]
    assert rmi["regen_max"] == 8            # the bound in force
    assert rmi["exit"] == "fixed-point"     # but not what stopped it
    assert len(rmi["passes"]) == 1
    assert bases["upper"] == 90.0
    # the pass that found the fixed point costs no generation
    assert len([c for c in calls if c[1] == "upper"]) == 4
    assert log.count("upper: generation base") == 1
