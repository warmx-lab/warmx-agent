#!/usr/bin/env python3
"""orographic_regime.py - the orographic regime of a terrain case, from its own mesh and background.

Recurring task: every terrain case specification records its modelled lower boundary
(case-spec.md section 3.2, `lower_boundary`), and the regime part of that record is formed
here, from the staged run directory's grid.dat and background.neutral (a lattice), over
every frame of the run's window; spec_check.py calls the same
function to re-derive a recorded regime where those files lie beside the specification.  The
manual's statement of the boundary is doc/source/theory/bak_flux.rst, "The modelled lower
boundary".

Usage:
    orographic_regime.py <run_dir> [--deck <warmx.inp>] [--spec <case-spec.json>]
                         [--t-start <s>] [--json]

<run_dir> holds grid.dat and background.neutral.  The deck
keys are read from --spec (its physical_decisions and mechanical_params resolved through the
case model), else from --deck, else from <run_dir>/warmx.inp; an unstated key takes the
schema's default.  Without --json a table is printed; --json prints the regime record, the
object a specification carries as lower_boundary.regime.  Exit: 0 the record was formed
(every class PASS or warn), 1 an input cannot be read or is not a terrain case, 2 a usage
error.

THE FILES, read as the solver reads them: grid.dat by postprocess/scripts/grid_io.py
(read_mesh, the deck's Nx, Ny, Nz), background.neutral by assimilation/scripts/wind_file.py
(read_neutral: the lattice form, one column, as init.f requires on a terrain wall; the
column form is the stated atmosphere the solver evaluates at each cell's height,
atmos_master.f am_cell(), which is not formed here, so it is withheld), its
#composition table giving R and gamma (wind_file.composition_at(): one row exactly, more the
natural cubic splines of spline_subs.f spline() and splint()) at the Cartesian centre
z_bak(k) of each row, as atmos_master.f am_gas() places them.

THE COLUMN.  The lattice's column, the lowest level's missing values filled from level 2
(read_background_wind.f read_background_wind()); U and V rotated into
the domain by rot_coords on a latitude-longitude file, u' = u cos(rot) - v sin(rot), v' = v
cos(rot) + u sin(rot) (rot in degrees).  Between levels every field is linear in z, the
kernel of i_spline 1 (the default); another i_spline is withheld.  The terrain-normal wind
U_n is u on a mesh of one cell in y, v on a mesh of one cell in x, and on a three-
dimensional mesh the speed (u^2 + v^2)^(1/2), as the advisory forms it.

THE FRAMES.  Frame f lies at model time dt_wind (f - n_frame0_w) + t_adjust_wind, and the
frame pair is one function of model time (background_adjust.f bak_clock(): held at
n_frame0_w before t_adjust_wind, held at the file's last frame past it, frame times crossed
under the solver's tolerance); the window runs from the start time (t_initial on a fresh
start; on a restart the `time` row of header.<nt_restart> beside the files, or --t-start)
to t_finish, and its frames are the clock's frame at the start to the first at or after
t_finish, within the file (to the file's last frame where t_finish is not stated).  Every
quantity below is formed on each frame of the window and stated as its range [min, max]
over them; the advisory is also stated at the start, on the column the solver reads there
(the clock's frame at the start time advanced linearly in time toward the next).

THE QUANTITIES (SI units; g = 9.81 m s-2, the advisory's constant; c_p = gamma R/(gamma - 1)):
  h        the relief zb_top - zb_bot [m], the highest less the lowest node of the terrain
           (grid_metrics.f metrics3()), the h of the advisory.
  advisory N h/U as get_background.f get_background() prints it at the start: on the
           corner column zzz(2, 2, k) (grid_mod.f grid_zzz_fill()), U = |U_n| at the first
           cell centre at or above zc_max2 (the highest row-2 centroid), N = (mean of
           (g/T)(dT/dz + g/c_p) over the rows from there to 3 zc_max2)^(1/2), the row
           differences of T over the row heights.  Stated at the start (the value the
           solver prints: the test of this reader) and over the window.
  N_c      the continuum N [s-1]: (thickness-weighted mean of (g/T)(dT/dz + g/c_p) over the
           file's intervals within [zb_top, 3 zb_top])^(1/2), dT/dz each interval's slope.
  U_crest  |U_n| interpolated at the crest height zb_top [m s-1].
  U_layer  |mean of U_n over [zb_bot, zb_top]| [m s-1], the integral of the linear
           interpolant over the layer.  Where U_n changes sign within [zb_bot, zb_top] (the
           record's reversals) the layer mean partly cancels: the layer convention and the
           u_convention_ratio it enters then describe that cancellation, not a forcing wind.
  N h/U    for each convention: advisory (its own N and U), crest and layer (N_c with
           U_crest or U_layer); N_c, the N of [zb_top, 3 zb_top], is used with both
           continuum U, and a bulk convention that averages N over [zb_bot, zb_top] is not
           formed.  A value above 1 is the nonlinear regime of the setup advisory's warning
           (get_background.f get_background(); the order-one boundary of linear theory,
           Teixeira 2014): a classification, not a prediction of wave breaking or upstream
           blocking, whose onsets depend on the shape of the terrain.
  a        the half-width of the relief [m]: half the length of the interval about the crest
           over which the transect through the highest node stands at or above half the
           relief above its lowest node (grid_io.relief_half_width; for h a^2/(x^2 + a^2) it
           is a); the transect lies along x, along y on a mesh of one cell in x, and on a
           three-dimensional mesh along the axis of the larger crest-level wind component.
  a N/U    the non-dimensional mountain width, per convention (N and U as for N h/U); a
           value well above 1 is the hydrostatic regime.
  Ro       U/(f a), f = 2 omega_earth sin(lat_ref) (init.f), per convention, where
           i_coriolis is 1; otherwise its absence is stated.
  u_convention_ratio  the spread of U between the three conventions over the frames: per
           frame the largest over the smallest of the three conventions' U, stated as its
           largest value over the window.  At linear order the source scales with U: the
           hydrostatic wave drag, proportional to rho0 N U h^2 (Teixeira 2014), and the
           vertical-velocity amplitude scale with U at fixed N and h, while the displacement
           and u' do not, so at linear order the ratio is that between the conventions'
           linear drags.  At N h/U of order one or above (every terrain case of record) the
           drag is not linear in U.  The ratio is neither a bound nor an estimate of an
           uncertainty of the source.
  U_b      the source wind: U_n at the heights of the wall nodes zb (wall_ladder.f, the
           master at the terrain height), its range at the first frame and over the window.
  transect_speed_fraction  the transect's fraction of the crest-level wind speed,
           |u|/(u^2 + v^2)^(1/2) at the crest height on a two-dimensional transect (a mesh
           of one cell in y; |v|/(u^2 + v^2)^(1/2) of one cell in x), over the window.  It is
           not the ridge-normal projection: the two agree only where the transect is normal
           to the ridge axis, which grid.dat does not carry, so the projection is a statement
           of the case's geography (on W3 the model's U at the crest is about 66 % of the
           true ridge-normal component, the window README).
  Ri       the gradient Richardson number N^2/((du/dz)^2 + (dv/dz)^2) on each file interval
           within [zb_bot, zb_top]: its smallest value, its height and frame; below 0.25
           the near-ground column admits shear instability (Miles 1961, Howard 1961).
  l^2      the Scorer parameter N^2/U_n^2 - U_n''/U_n [m-2] at the file's levels within
           [zb_top, 3 zb_top] (N^2 the mean of the two adjacent intervals' values, U_n'' the
           three-point second difference on the file's levels), with the thickness-weighted
           means over the lower half [zb_top, 2 zb_top] and the upper half [2 zb_top,
           3 zb_top]; l^2 decreases with height in a frame where the lower mean exceeds the
           upper, a necessary condition for trapped lee waves, not a sufficient one
           (Scorer 1949).  The halves end at 3 zb_top, which can lie below the tropopause.
           A half that holds a level with |U_n| below 0.1 m s-1 (the advisory's least U) is
           withheld for that frame.
  reversals  the heights below the model top zg(Nz+1) at which U_n changes sign in any frame
           of the window (on a three-dimensional mesh, u and v each), grouped where
           crossings of different frames lie within two file intervals of one another.
  resolution  dx at the crest (the node spacing of the transect there) and cells per
           half-width a/dx; dz at the crest height (the spacing of the cell centres of the
           column through the crest, grid_mod.f grid_zzz_fill()) and cells per vertical
           wavelength 2 pi U_crest/N_c; the largest terrain slope (grid_io.max_slope, the
           corner-gradient magnitude of a cell) as a tangent and in degrees, the error of
           the terrain-following coordinate growing with it (Schaer et al. 2002).

THE CLASSES (an advisory, never a refusal): `Nh_U` PASS where N h/U <= 1 in every convention
and frame, else warn; `richardson` PASS where Ri >= 0.25 on every interval and frame, else
warn.  A quantity that cannot be formed is listed under `withheld` with its reason, never as
a number.

  regime(files, deck) -> dict            the record (files: {grid, wind, gas})
  nh_u_class(nh), richardson_class(ri)   the two classes' rules
  regime_of_dir(run_dir, deck) -> dict   the same, files named as the solver names them
  deck_values(present) -> dict           the keys read, with the schema's defaults
  compare(recorded, derived, rtol) -> [path, recorded, derived]   the leaves that differ
"""
import argparse
import hashlib
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STAGES = os.path.normpath(os.path.join(HERE, "..", ".."))
for _p in (HERE, os.path.join(STAGES, "postprocess", "scripts"),
           os.path.join(STAGES, "assimilation", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

#: the advisory's gravity (get_background.f get_background(), g_adv)
G_ADV = 9.81
#: the advisory's least wind [m s-1] (get_background.f get_background(), u_adv > 0.1)
U_LEAST = 0.1
#: the critical gradient Richardson number (Miles 1961, Howard 1961)
RI_CRIT = 0.25
#: the form of the record; a change of a definition above moves it
FORM = 1
#: the relative tolerance of a recorded value against its re-derivation: agreement to
#: three significant figures, the precision at which the advisory is compared
RTOL = 1.0e-3
#: the significant figures a record's numbers carry
SIG = 6

#: the deck keys the record reads
DECK_KEYS = ("Nx", "Ny", "Nz", "i_grid", "z1_fade", "n_frame0_w",
             "t_adjust_wind", "t_initial", "t_finish", "i_restart", "nt_restart",
             "rot_coords", "i_coriolis", "omega_earth", "lat_ref", "i_spline", "iubc_z1")


class RegimeError(ValueError):
    """An input that cannot be read, or a case that is not a terrain case; the message
    names the file and the fault."""


def _sig(v):
    """`v` to SIG significant figures (a float), None and non-finite values as None."""
    if v is None:
        return None
    v = float(v)
    if not math.isfinite(v):
        return None
    if v == 0.0:
        return 0.0
    return float("%.*g" % (SIG, v))


def _rng(vals):
    """[min, max] of the finite values of `vals` at SIG figures, or None."""
    vals = [float(v) for v in vals if v is not None and math.isfinite(float(v))]
    if not vals:
        return None
    return [_sig(min(vals)), _sig(max(vals))]


def _md5(path):
    if not path or not os.path.isfile(path):
        return None
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def deck_values(present):
    """{key: float} of DECK_KEYS from the deck's stated values `present` (canonical names),
    the schema's default where a key is unstated (validate_deck.effective); a key with
    neither is absent."""
    import validate_deck as vd
    eff = vd.effective(dict(present or {}))
    out = {}
    for k in DECK_KEYS:
        v = eff.get(k)
        try:
            out[k] = float(v)
        except (TypeError, ValueError):
            if k == "nt_restart" and v not in (None, ""):
                out[k] = str(v)          # a suffixed frame token ("12k")
    return out


def _deck_from_file(path):
    import validate_deck as vd
    if not os.path.isfile(path):
        raise RegimeError("%s: no such deck" % path)
    return deck_values(vd.parse_deck(path)["present"])


def _deck_from_spec(path):
    """The resolved image of a case specification (spec_check's): physical_decisions and
    mechanical_params flattened, the case model's fixed flags overlaid."""
    import model_io
    with open(path) as f:
        spec = json.load(f)
    flat = {}
    for k, v in (spec.get("physical_decisions") or {}).items():
        flat[k] = v.get("value") if isinstance(v, dict) else v
    for k, v in (spec.get("mechanical_params") or {}).items():
        if k != "provenance":
            flat[k] = v
    try:
        overlay, _ = model_io.resolve(spec.get("excitation"), spec.get("background"), flat,
                                      packages=spec.get("packages") or [], notes=[])
        flat.update(overlay)
    except Exception:
        pass
    return deck_values(flat)


# --------------------------------------------------------------------------- #
# the column                                                                  #
# --------------------------------------------------------------------------- #

def _gas_fn(nf):
    """z [m] -> (R, gamma): the #composition table of background.neutral at the heights
    (wind_file.composition_at())."""
    import wind_file

    def fn(z):
        gam, R = wind_file.composition_at(nf, z)
        return R, gam
    return fn


def start_time(deck, run_dir=None):
    """(t_start [s], note): the model time the run starts from -- t_initial on a fresh
    start; on a restart (i_restart 1) the `time` row of the restart header
    header.<nt_restart> in `run_dir` (get_background.f get_background() reads it there),
    or the deck's `t_start` where the caller states it; None where neither is known."""
    if int(deck.get("i_restart", 0)) == 0:
        return deck.get("t_initial", 0.0), None
    if "t_start" in deck:
        return float(deck["t_start"]), "the restart's time as stated by the caller"
    tok = deck.get("nt_restart")
    names = []
    if tok is not None:
        t = str(tok)
        try:
            names = ["header.%06d" % int(float(t)), "header.%s" % t]
        except ValueError:
            names = ["header.%s" % t]
    for n in names:
        path = os.path.join(run_dir or ".", n)
        if os.path.isfile(path):
            with open(path, errors="replace") as f:
                for line in f:
                    w = line.split()
                    if len(w) >= 2 and w[0] == "time":
                        return float(w[1].replace("d", "e").replace("D", "e")), \
                            "the restart's time, %s" % n
    return None, ("a restart (i_restart 1) whose header.%s is not beside the files"
                  % (tok if tok is not None else "<nt_restart>"))


def _bak_clock(t, nt, f0, dt, ta):
    """(fa, b): background_adjust.f bak_clock() at model time t, frame fa (1-based)
    advanced by the fraction b of a frame interval toward fa + 1 (b = dta/dt_wind).  Held at
    frame 1 on one frame and at n_frame0_w while t - t_adjust_wind <= -bak_cross_tol(
    t_adjust_wind); else fa = bak_frame_idx(t) + n_frame0_w - 1; each clamped at Ntwind (b = 0
    there); tfa = dt_wind (fa - n_frame0_w) + t_adjust_wind, dta = max(t - tfa, 0)."""
    def tol(tf):                    # bak_cross_tol(): max(small, 4 spacing(tf)), small 1e-12
        return max(1.0e-12, 4.0 * math.ulp(tf))
    if nt < 2:
        return 1, 0.0
    if t - ta <= -tol(ta):
        return min(f0, nt), 0.0
    k = max(int((t - ta) / dt) + 1, 1)                          # bak_frame_idx()
    tf = (dt * (k - 1) + ta) + dt
    if t - tf > -tol(tf):
        k += 1
    fa = k + f0 - 1
    if fa >= nt:
        return nt, 0.0
    return fa, max(t - (dt * (fa - f0) + ta), 0.0) / dt


def _frames(deck, hdr, t_start):
    """(f_lo, f_hi, (f_a, b), note): the window's frames (1-based), from the clock's
    frame at the start time (_bak_clock()), and the advisory's column, frame f_a advanced
    by the fraction b of a frame interval toward f_a + 1
    (get_background.f get_background(): the clock at t_initial on a fresh start, at the
    header's time on a restart)."""
    nt = int(hdr["Ntwind"])
    f0 = int(round(deck.get("n_frame0_w", 1.0)))
    if nt < 2:
        return 1, 1, (1, 0.0), "one frame"
    dt = float(hdr["dt_wind"])
    ta = deck.get("t_adjust_wind", 0.0)
    note = None
    if t_start is None:
        t_start = deck.get("t_initial", 0.0)
    fa, b = _bak_clock(t_start, nt, f0, dt, ta)
    t1 = deck.get("t_finish", 0.0)
    if t1 > t_start:
        hi = int(math.ceil(f0 + (t1 - ta) / dt - 1e-9))
    else:
        hi = nt
        note = "t_finish is not stated, so the window runs to the file's last frame"
    hi = max(1, min(hi, nt))
    return fa, max(fa, hi), (fa, b), note


def _components(col, f, deck, hdr):
    """(u, v, T) of frame f (1-based) on the file's levels, rotated into the domain."""
    import numpy as np
    u, v = col["U"][f - 1].copy(), col["V"][f - 1].copy()
    rot = deck.get("rot_coords", 0.0)
    if rot != 0.0 and int(hdr["i_wind_grid"]) < 0:
        c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        u, v = u * c - v * s, v * c + u * s
    return u, v, np.asarray(col["T"][f - 1], dtype=np.float64)


def _layer_mean(z, q, a, b):
    """The mean over [a, b] of the linear interpolant of q on the levels z."""
    import numpy as np
    if b <= a:
        return float(np.interp(a, z, q))
    inner = z[(z > a) & (z < b)]
    zz = np.concatenate([[a], inner, [b]])
    qq = np.interp(zz, z, q)
    return float(np.sum(0.5 * (qq[1:] + qq[:-1]) * np.diff(zz)) / (b - a))


def _interval_n2(z, T, cp):
    """N^2 of each file interval: (g/T_mid)(dT/dz + g/c_p,mid)."""
    import numpy as np
    Tm = 0.5 * (T[1:] + T[:-1])
    cpm = 0.5 * (cp[1:] + cp[:-1])
    return G_ADV / Tm * (np.diff(T) / np.diff(z) + G_ADV / cpm)


def _layer_n2(z, n2i, a, b):
    """The thickness-weighted mean of the interval values n2i over [a, b], or None."""
    import numpy as np
    lo, hi = np.maximum(z[:-1], a), np.minimum(z[1:], b)
    w = np.clip(hi - lo, 0.0, None)
    if not w.sum() > 0:
        return None
    return float(np.sum(w * n2i) / w.sum())


# --------------------------------------------------------------------------- #
# the record                                                                  #
# --------------------------------------------------------------------------- #

def regime_of_dir(run_dir, deck):
    """:func:`regime` of the files a run directory holds under the solver's names."""
    return regime({"grid": os.path.join(run_dir, "grid.dat"),
                   "neutral": os.path.join(run_dir, "background.neutral"),
                   "dir": run_dir}, deck)


def regime(files, deck):
    """The regime record of a terrain case: `files` {grid, neutral[, dir]} (paths; `dir`
    the directory a restart's header is read from), `deck` the values of
    :func:`deck_values`.  Raises RegimeError where grid.dat cannot be read or the mesh is
    not a terrain mesh; a wind quantity that cannot be formed is withheld."""
    import numpy as np
    import grid_io
    withheld = {}
    for k in ("Nx", "Ny", "Nz"):
        if k not in deck:
            raise RegimeError("the deck states no %s" % k)
    nx, ny, nz = (int(deck[k]) for k in ("Nx", "Ny", "Nz"))
    try:
        mesh = grid_io.read_mesh(files["grid"], dims=(nx, ny, nz), i_grid=2)
    except grid_io.GridFileError as exc:
        raise RegimeError(str(exc))
    z1f = deck.get("z1_fade", 0.0)
    tf = grid_io.terrain_facts(mesh, z1f)
    zb_top, zb_bot, h, zc2 = tf["zb_top"], tf["zb_bot"], tf["relief"], tf["zc_max2"]
    if not h > 0.0:
        raise RegimeError("%s: the terrain is flat (zb_top = zb_bot = %g m)"
                          % (files["grid"], zb_top))
    jc, ic = np.unravel_index(int(np.argmax(mesh.zb)), mesh.zb.shape)
    slope = tf["slope"]["cell"][0]
    rec = {"tool": "skill/stages/case-setup/scripts/orographic_regime.py", "form": FORM,
           "inputs": {"grid.dat": _md5(files["grid"]), "background.neutral": None,
                      "frames": None, "advisory_frame": None,
                      "deck": {k: deck[k] for k in DECK_KEYS if k in deck}},
           "terrain": {"zb_bot_m": _sig(zb_bot), "zb_top_m": _sig(zb_top), "h_m": _sig(h),
                       "zc_max2_m": _sig(zc2),
                       "max_slope": _sig(slope),
                       "max_slope_deg": _sig(math.degrees(math.atan(slope)))}}

    # --- the background file ---------------------------------------------------
    col = hdr = nf = None
    path = files.get("neutral")
    if int(deck.get("i_spline", 1)) != 1:
        withheld["wind"] = ("i_spline %d: the file is interpolated by a cubic spline in z, "
                            "and this tool states the linear kernel of i_spline 1 alone"
                            % int(deck["i_spline"]))
    elif not path or not os.path.isfile(path):
        withheld["wind"] = "background.neutral is not staged beside grid.dat"
    else:
        import wind_file
        try:
            nf = wind_file.read_neutral(path)
            if nf.form != "lattice":
                raise ValueError("%s: a column background.neutral, which the solver "
                                 "evaluates at each cell's height; this tool reads the "
                                 "lattice form" % path)
            wf = wind_file.read_lattice(path)
            hdr = wind_file.solver_header(wf)
            if hdr["Nxwind"] != 1 or hdr["Nywind"] != 1:
                raise ValueError("%s: Nxwind, Nywind = %d, %d; a terrain wall reads one "
                                 "column (init.f)" % (path, hdr["Nxwind"], hdr["Nywind"]))
            if abs(int(hdr["i_wind_grid"])) == 2:
                raise ValueError("%s: i_wind_grid %d places the levels above the local "
                                 "terrain, and this tool states absolute levels alone"
                                 % (path, hdr["i_wind_grid"]))
            col = wind_file.column(wf)
            rec["inputs"]["background.neutral"] = _md5(path)
        except (ValueError, OSError) as exc:
            # worded by the solver's file name, so a record re-derives in any directory
            withheld["wind"] = str(exc).replace(path, "background.neutral")
            col = None

    # --- the transect and the half-width ---------------------------------------
    axis = "y" if (nx == 1 and ny > 1) else "x"
    rec["terrain"]["transect"] = axis
    if col is not None:
        gas_fn = _gas_fn(nf)
    t_start, tnote = start_time(deck, files.get("dir") or os.path.dirname(files["grid"]))
    if col is not None and nx > 1 and ny > 1:
        f_lo, _f_hi, _fa, _n = _frames(deck, hdr, t_start)
        u, v, _T = _components(col, f_lo, deck, hdr)
        zl = np.asarray(hdr["z_levels"], dtype=np.float64)
        axis = "x" if abs(np.interp(zb_top, zl, u)) >= abs(np.interp(zb_top, zl, v)) else "y"
        rec["terrain"]["transect"] = axis
    tr = grid_io.terrain_transect(mesh, axis)
    hw = grid_io.relief_half_width(tr["s"], tr["zb"])
    a = None
    if hw is None:
        withheld["half_width"] = "the transect through the crest along %s is flat" % axis
    else:
        a = hw["a"]
        rec["terrain"].update(half_width_m=_sig(a), half_width_segments=hw["segments"],
                              half_width_clipped=hw["clipped"])
        if hw["clipped"]:
            withheld["half_width"] = ("the crest's interval at half the relief reaches an "
                                      "end of the transect, so a is a lower bound")
    ix = int(ic if axis == "x" else jc)
    s = tr["s"]
    ixr = min(ix, len(s) - 2)
    dx_crest = float(s[ixr + 1] - s[ixr])
    res = {"dx_crest_m": _sig(dx_crest)}
    if a is not None:
        res["cells_per_half_width"] = _sig(a / dx_crest)
    ci = min(max(int(ic) + 2, 2), nx + 1)
    cj = min(max(int(jc) + 2, 2), ny + 1)
    zcol = grid_io.column_centres(mesh, z1f, ci, cj)
    dzc = np.diff(zcol)
    dz_crest = float(np.interp(zb_top, 0.5 * (zcol[1:] + zcol[:-1]), dzc))
    res["dz_crest_m"] = _sig(dz_crest)
    rec["resolution"] = res

    if col is None:
        rec["classes"] = {"Nh_U": None, "richardson": None}
        rec["withheld"] = withheld
        return rec

    # --- frames ---------------------------------------------------------------
    f_lo, f_hi, (f_adv, b_adv), fnote = _frames(deck, hdr, t_start)
    rec["inputs"]["frames"] = [f_lo, f_hi]
    rec["inputs"]["advisory_frame"] = _sig(f_adv + b_adv)
    if t_start is not None:
        rec["inputs"]["t_start_s"] = _sig(t_start)
    notes = [n for n in (tnote, fnote) if n]
    if t_start is None:
        withheld["advisory_at_start"] = (tnote + ": the window and the advisory are "
                                         "taken from t_initial")
    if notes:
        rec["inputs"]["frames_note"] = "; ".join(notes)
    zl = np.asarray(hdr["z_levels"], dtype=np.float64)
    R_l, gam_l = gas_fn(zl)
    cp_l = gam_l * R_l / (gam_l - 1.0)
    # the advisory's corner column and its rows' gas at z_bak(k)
    zzz = tf["corner_column"]
    zc_cart = 0.5 * (mesh.z[1:] + mesh.z[:-1])
    R_k, gam_k = gas_fn(zc_cart)
    gf_k = gam_k - 1.0
    cp_k = (1.0 + gf_k) * R_k / gf_k
    z_at = zc_cart if abs(int(hdr["i_wind_grid"])) == 3 else zzz
    model_top = float(mesh.z[-1])

    def normal(u, v):
        if ny == 1:
            return u
        if nx == 1:
            return v
        return np.hypot(u, v)

    per = {k: [] for k in ("adv_N", "adv_U", "adv_NhU", "Nc", "Uc", "Ul", "NhU_c",
                           "NhU_l", "aNU_a", "aNU_c", "aNU_l", "Ro_a", "Ro_c", "Ro_l",
                           "factor", "Ub", "frac", "lz", "l2_lo", "l2_hi")}
    first = {}
    ri_min = None
    scorer_dec = scorer_n = 0
    scorer_withheld = 0
    crossings = []
    rot_on = int(deck.get("i_coriolis", 0)) == 1
    fcor = None
    if rot_on:
        fcor = 2.0 * deck.get("omega_earth", 0.0) * math.sin(math.radians(
            deck.get("lat_ref", 0.0)))
        if fcor == 0.0:
            rot_on = False
            withheld["rossby"] = "i_coriolis 1 with f = 0 (omega_earth or lat_ref is 0)"
    else:
        withheld["rossby"] = "rotation is not armed (i_coriolis 0): no Rossby number"
    def frame_cols(f):
        """(u, v, T) of frame f on the file's levels."""
        return _components(col, f, deck, hdr)

    def adv_of(u, v, T):
        """The advisory (N, U, N h/U) of one column, or None where the solver prints
        none: on the corner column."""
        Tk = np.interp(z_at, zl, T)
        uk, vk = np.interp(z_at, zl, u), np.interp(z_at, zl, v)
        hit = np.nonzero(zzz[:nz - 1] >= zc2)[0]
        if not hit.size:
            return None
        k1 = int(hit[0])
        Ua = float(abs(uk[k1]) if ny == 1 else abs(vk[k1]) if nx == 1
                   else math.hypot(uk[k1], vk[k1]))
        s2, n = 0.0, 0
        for k in range(k1, nz - 1):
            if zzz[k] > 3.0 * zc2 and n > 0:
                break
            dTdz = (Tk[k + 1] - Tk[k]) / (zzz[k + 1] - zzz[k])
            s2 += G_ADV / Tk[k] * (dTdz + G_ADV / cp_k[k])
            n += 1
        if n > 0 and s2 > 0.0 and Ua > U_LEAST:
            Na = math.sqrt(s2 / n)
            return Na, Ua, Na * h / Ua
        return None

    # the advisory the solver prints: the column at the run's start time
    ca = frame_cols(f_adv)
    if b_adv > 0.0 and f_adv < int(hdr["Ntwind"]):
        cb = frame_cols(f_adv + 1)
        ca = tuple((1.0 - b_adv) * p + b_adv * q for p, q in zip(ca, cb))
    if t_start is not None or int(deck.get("i_restart", 0)) == 0:
        first["adv"] = adv_of(*ca)
    for f in range(f_lo, f_hi + 1):
        u, v, T = frame_cols(f)
        Un = normal(u, v)
        adv = adv_of(u, v, T)
        # the continuum forms
        n2i = _interval_n2(zl, T, cp_l)
        n2c = _layer_n2(zl, n2i, zb_top, 3.0 * zb_top)
        Nc = math.sqrt(n2c) if n2c is not None and n2c > 0 else None
        Uc = abs(float(np.interp(zb_top, zl, Un)))
        Ul = abs(_layer_mean(zl, Un, zb_bot, zb_top))
        if adv:
            per["adv_N"].append(adv[0])
            per["adv_U"].append(adv[1])
            per["adv_NhU"].append(adv[2])
        if Nc is not None:
            per["Nc"].append(Nc)
        per["Uc"].append(Uc)
        per["Ul"].append(Ul)
        conv = {}
        if adv:
            conv["a"] = (adv[0], adv[1])
        if Nc is not None and Uc > U_LEAST:
            conv["c"] = (Nc, Uc)
        if Nc is not None and Ul > U_LEAST:
            conv["l"] = (Nc, Ul)
        for key, (N_, U_) in conv.items():
            if key != "a":
                per["NhU_" + key].append(N_ * h / U_)
            if a is not None:
                per["aNU_" + key].append(a * N_ / U_)
                if rot_on:
                    per["Ro_" + key].append(U_ / (abs(fcor) * a))
        us = [U_ for (_N, U_) in conv.values()]
        if len(us) >= 2 and min(us) > 0:
            per["factor"].append(max(us) / min(us))
        # the source wind at the wall nodes' heights
        Ub = np.interp(mesh.zb.ravel(), zl, Un)
        per["Ub"].append((float(Ub.min()), float(Ub.max())))
        if f == f_lo:
            first["Ub"] = [_sig(Ub.min()), _sig(Ub.max())]
        if nx == 1 or ny == 1:
            uu, vv = float(np.interp(zb_top, zl, u)), float(np.interp(zb_top, zl, v))
            sp = math.hypot(uu, vv)
            if sp > 0:
                per["frac"].append(abs(uu if ny == 1 else vv) / sp)
        if Nc is not None and Uc > 0:
            per["lz"].append(2.0 * math.pi * Uc / Nc)
        # the gradient Richardson number near the ground
        dz = np.diff(zl)
        sh2 = (np.diff(u) / dz) ** 2 + (np.diff(v) / dz) ** 2
        inl = (zl[1:] > zb_bot) & (zl[:-1] < zb_top)
        if not inl.any():
            inl = (zl[:-1] <= zb_bot) & (zl[1:] >= zb_bot)
        for k in np.nonzero(inl)[0]:
            ri = n2i[k] / sh2[k] if sh2[k] > 0 else math.inf
            if ri_min is None or ri < ri_min[0]:
                ri_min = (ri, 0.5 * (zl[k] + zl[k + 1]), f)
        # the Scorer parameter
        n2l = np.concatenate([[n2i[0]], 0.5 * (n2i[1:] + n2i[:-1]), [n2i[-1]]])
        d2 = np.full(zl.shape, np.nan)
        h1, h2 = zl[1:-1] - zl[:-2], zl[2:] - zl[1:-1]
        d2[1:-1] = 2.0 * (h1 * Un[2:] - (h1 + h2) * Un[1:-1] + h2 * Un[:-2]) / \
            (h1 * h2 * (h1 + h2))
        halves = []
        for lo_, hi_ in ((zb_top, 2.0 * zb_top), (2.0 * zb_top, 3.0 * zb_top)):
            m = (zl >= lo_) & (zl <= hi_) & np.isfinite(d2)
            if not m.any() or np.any(np.abs(Un[m]) < U_LEAST):
                halves.append(None)
                continue
            l2 = n2l[m] / Un[m] ** 2 - d2[m] / Un[m]
            zm = zl[m]
            halves.append(float(np.mean(l2)) if m.sum() < 2 else
                          float(np.sum(0.5 * (l2[1:] + l2[:-1]) * np.diff(zm))
                                / (zm[-1] - zm[0])))
        if None in halves:
            scorer_withheld += 1
        else:
            scorer_n += 1
            per["l2_lo"].append(halves[0])
            per["l2_hi"].append(halves[1])
            if halves[0] > halves[1]:
                scorer_dec += 1
        # reversals of the terrain-normal wind below the model top
        top = zl <= model_top
        comps = [("U_n", Un)] if (nx == 1 or ny == 1) else [("u", u), ("v", v)]
        for name, q in comps:
            for zz in _zero_levels(zl[top], q[top]):
                if zz >= zb_bot:
                    crossings.append((name, zz, f))

    nfr = f_hi - f_lo + 1
    if not per["adv_NhU"]:
        withheld["advisory"] = ("the corner column holds no row at or above zc_max2, or its "
                                "N^2 or U is degenerate (the solver prints no advisory)")
    rec["advisory"] = {
        "at_start": None if not first.get("adv") else
        {"N_per_s": _sig(first["adv"][0]), "U_m_per_s": _sig(first["adv"][1]),
         "h_m": _sig(h), "Nh_U": _sig(first["adv"][2])},
        "N_per_s": _rng(per["adv_N"]), "U_m_per_s": _rng(per["adv_U"]),
        "Nh_U": _rng(per["adv_NhU"])}
    if not per["Nc"]:
        withheld["N_c"] = "N^2 over [zb_top, 3 zb_top] is not positive in any frame"
    rec["continuum"] = {"N_per_s": _rng(per["Nc"]), "U_crest_m_per_s": _rng(per["Uc"]),
                        "U_layer_m_per_s": _rng(per["Ul"]), "Nh_U_crest": _rng(per["NhU_c"]),
                        "Nh_U_layer": _rng(per["NhU_l"])}
    if a is not None:
        rec["width"] = {"aN_U_advisory": _rng(per["aNU_a"]), "aN_U_crest": _rng(per["aNU_c"]),
                        "aN_U_layer": _rng(per["aNU_l"])}
    if rot_on and a is not None:
        rec["rossby"] = {"f_per_s": _sig(fcor), "Ro_advisory": _rng(per["Ro_a"]),
                         "Ro_crest": _rng(per["Ro_c"]), "Ro_layer": _rng(per["Ro_l"])}
    rec["u_convention_ratio"] = _sig(max(per["factor"])) if per["factor"] else None
    if not per["factor"]:
        withheld["u_convention_ratio"] = "fewer than two conventions' U are formed"
    rec["source_wind"] = {
        "component": "u" if ny == 1 else "v" if nx == 1 else "speed",
        "U_b_first_frame_m_per_s": first.get("Ub"),
        "U_b_window_m_per_s": [_sig(min(p[0] for p in per["Ub"])),
                               _sig(max(p[1] for p in per["Ub"]))]}
    if nx == 1 or ny == 1:
        rec["source_wind"]["transect_speed_fraction"] = _rng(per["frac"])
    else:
        withheld["transect_speed_fraction"] = ("a three-dimensional relief has no single "
                                               "ridge-normal direction")
    if ri_min is None and col is not None:
        withheld["richardson"] = ("no file interval lies within [zb_bot, zb_top]: the "
                                  "file's lowest level lies above the terrain")
    if ri_min is not None:
        rec["richardson"] = {"min": _sig(ri_min[0]) if math.isfinite(ri_min[0]) else None,
                             "z_m": _sig(ri_min[1]), "frame": int(ri_min[2])}
        if not math.isfinite(ri_min[0]):
            withheld["richardson"] = "the column carries no shear between zb_bot and zb_top"
    rec["scorer"] = {"l2_lower_per_m2": _rng(per["l2_lo"]),
                     "l2_upper_per_m2": _rng(per["l2_hi"]),
                     "decreases_in_frames": scorer_dec, "frames_formed": scorer_n}
    if scorer_withheld:
        withheld["scorer"] = ("%d of %d frames hold |U_n| below %g m s-1 in [zb_top, "
                              "3 zb_top]: l^2 is unbounded there" % (scorer_withheld, nfr,
                                                                     U_LEAST))
    dzw = float(np.median(np.diff(zl)))
    rec["reversals"] = _group(crossings, 2.0 * dzw)
    rec["resolution"]["lambda_z_crest_m"] = _rng(per["lz"])
    if per["lz"]:
        rec["resolution"]["cells_per_lambda_z"] = _rng([v / dz_crest for v in per["lz"]])
    nh = [v for k in ("adv_NhU", "NhU_c", "NhU_l") for v in per[k]]
    rec["classes"] = {
        "Nh_U": nh_u_class(nh),
        "richardson": None if ri_min is None or not math.isfinite(ri_min[0]) else
        richardson_class(ri_min[0])}
    rec["withheld"] = withheld
    return rec


def _zero_levels(z, q):
    import background as B
    return B.zero_levels(z, q)


def _group(crossings, gap):
    """[{component, z_lo_m, z_hi_m, frames}]: the crossings grouped per component where
    consecutive heights lie within `gap`."""
    out = []
    for name in sorted({c[0] for c in crossings}):
        pts = sorted((zz, f) for n, zz, f in crossings if n == name)
        grp = [pts[0]]
        for p in pts[1:]:
            if p[0] - grp[-1][0] > gap:
                out.append(_one(name, grp))
                grp = []
            grp.append(p)
        out.append(_one(name, grp))
    return out


def _one(name, grp):
    return {"component": name, "z_lo_m": _sig(grp[0][0]), "z_hi_m": _sig(grp[-1][0]),
            "frames": len({f for _z, f in grp})}


def compare(recorded, derived, rtol=RTOL, path=""):
    """The numeric leaves of `recorded` that differ from `derived` beyond `rtol` (relative to
    the derived value; equal zeros agree), and the leaves present in one record
    only: [(path, recorded, derived)].  The inputs block and the record's own name are not
    compared (digests and the deck are identities, read apart)."""
    out = []
    if isinstance(recorded, dict) and isinstance(derived, dict):
        for k in sorted(set(recorded) | set(derived)):
            if not path and k in ("inputs", "tool"):
                continue
            p = "%s.%s" % (path, k) if path else k
            if k not in recorded or k not in derived:
                out.append((p, recorded.get(k, "absent"), derived.get(k, "absent")))
                continue
            out.extend(compare(recorded[k], derived[k], rtol, p))
        return out
    if isinstance(recorded, list) and isinstance(derived, list):
        if len(recorded) != len(derived):
            return [(path, recorded, derived)]
        for i, (r, d) in enumerate(zip(recorded, derived)):
            out.extend(compare(r, d, rtol, "%s[%d]" % (path, i)))
        return out
    num = (int, float)
    if isinstance(recorded, num) and isinstance(derived, num) and \
            not isinstance(recorded, bool) and not isinstance(derived, bool):
        if abs(recorded - derived) > rtol * abs(derived):
            out.append((path, recorded, derived))
        return out
    if recorded != derived:
        out.append((path, recorded, derived))
    return out


# --------------------------------------------------------------------------- #
# the command line                                                            #
# --------------------------------------------------------------------------- #

def nh_u_class(nh):
    """The class of N h/U over every convention and frame: PASS at or below 1, else warn;
    None where no value is formed."""
    return None if not nh else ("PASS" if max(nh) <= 1.0 else "warn")


def richardson_class(ri):
    """The class of the least near-ground Ri: PASS at or above RI_CRIT, else warn."""
    return "PASS" if ri >= RI_CRIT else "warn"


def _table(rec):
    lines = []

    def put(name, val):
        lines.append("  %-34s %s" % (name, "withheld" if val is None else val))
    t = rec["terrain"]
    put("relief h [m]", t["h_m"])
    put("zb_bot, zb_top, zc_max2 [m]", "%s, %s, %s" % (t["zb_bot_m"], t["zb_top_m"],
                                                       t["zc_max2_m"]))
    put("half-width a [m] (transect %s)" % t["transect"], t.get("half_width_m"))
    put("largest slope (tan, deg)", "%s, %s" % (t["max_slope"], t["max_slope_deg"]))
    inp = rec["inputs"]
    if inp.get("frames"):
        put("frames of the window", "%d to %d (advisory at %s)" % (
            inp["frames"][0], inp["frames"][1], inp["advisory_frame"]))
    adv = rec.get("advisory") or {}
    if adv.get("at_start"):
        ff = adv["at_start"]
        put("advisory Nh/U (at the start)", "%s (N %s 1/s, h %s m, U %s m/s)" % (
            ff["Nh_U"], ff["N_per_s"], ff["h_m"], ff["U_m_per_s"]))
    for k in ("Nh_U",):
        if adv.get(k) is not None:
            put("advisory Nh/U over the window", adv[k])
    for k, v in (rec.get("continuum") or {}).items():
        put("continuum " + k, v)
    for blk in ("width", "rossby", "source_wind", "richardson", "scorer", "resolution"):
        for k, v in (rec.get(blk) or {}).items():
            put("%s %s" % (blk, k), v)
    put("U ratio between the conventions", rec.get("u_convention_ratio"))
    for r in rec.get("reversals") or []:
        put("reversal of %s [m]" % r["component"], "%s to %s in %d frames" % (
            r["z_lo_m"], r["z_hi_m"], r["frames"]))
    for k, v in (rec.get("classes") or {}).items():
        put("class " + k, v)
    for k, v in (rec.get("withheld") or {}).items():
        lines.append("  withheld %s: %s" % (k, v))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="The orographic regime of a terrain case from its grid.dat and "
                    "background.neutral over every frame of the window (the formulas, "
                    "conventions and units are stated in this file's docstring and in "
                    "case-spec.md section 3.4).",
        epilog=__doc__.split("THE QUANTITIES")[1].split("  regime(files")[0]
        if "THE QUANTITIES" in __doc__ else None,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_dir", help="the directory holding grid.dat and background.neutral")
    ap.add_argument("--deck", help="the deck (default <run_dir>/warmx.inp)")
    ap.add_argument("--spec", help="a case specification whose resolved values are the deck")
    ap.add_argument("--t-start", type=float,
                    help="the model time [s] a restart starts from, where its header is "
                         "not beside the files")
    ap.add_argument("--json", action="store_true", help="print the regime record as JSON")
    args = ap.parse_args(argv)
    try:
        if args.spec:
            deck = _deck_from_spec(args.spec)
        else:
            deck = _deck_from_file(args.deck or os.path.join(args.run_dir, "warmx.inp"))
        if args.t_start is not None:
            deck["t_start"] = args.t_start
        rec = regime_of_dir(args.run_dir, deck)
    except RegimeError as exc:
        sys.stderr.write("orographic_regime: %s\n" % exc)
        return 1
    if args.json:
        print(json.dumps(rec, indent=1, sort_keys=False))
    else:
        print("OROGRAPHIC REGIME: %s" % args.run_dir)
        print(_table(rec))
    return 0


if __name__ == "__main__":
    sys.exit(main())
