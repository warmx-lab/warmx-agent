#!/usr/bin/env python3
"""gen_boundary_surface.py -- analytic boundary.surface generators (issue #41).

Writes canonical v1 surface-forcing files through warmx_surface.py (the
format authority).  Eight source modes:

  gw-monochromatic   w = A * env(x,y) * ramp(t) * sin(k*x + l*y - omega*t)
                     A monochromatic linear-gravity-wave surface trace with
                     an EXPLICIT surface amplitude A [m/s] (nothing is
                     derived from solver internals -- for equivalence gates,
                     extract a measured surface trace from a run's slice
                     stream and feed it to warmx_surface.write_surface).
  gaussian-pulse     w = A * exp(-((t-t0)/tau)^2/2) * env(x,y)
                     Impulsive localized source (ice/calving proxy).
                     NOTE: a single-signed w pulse carries its spectral
                     energy near zero frequency, below the acoustic
                     cutoff, and drives a quasi-static column response
                     rather than a propagating acoustic wave (issue #44
                     measurement); acoustic-class studies use tone-pulse.
  tone-pulse         w = A * exp(-((t-t0)/tau)^2/2) * sin(omega*(t-t0))
                     * env(x,y) -- a zero-mean Gaussian-windowed tone,
                     band-limited around --omega (choose omega well above
                     the acoustic cutoff ~ gamma*g/(2*c_s)); the
                     QuakePulse2D validation source.
  plane-tsunami      eta = A_eta * env_x(x - c*(t-t0)) traveling waveform,
                     w = d(eta)/dt evaluated analytically.
  pressure-pulse     p = A_p * exp(-((t-t0)/tau)^2/2) * env(x,y)
                     [* sin(omega*(t-t0)) when --omega > 0]
                     Surface pressure perturbation [Pa] on the p channel
                     (issue #47; volcano/airburst proxy).  Above the
                     acoustic cutoff the windowed-tone form radiates
                     obliquely at c_s; for Lamb-mode studies see w-tone
                     (a p source does not excite the Lamb mode at
                     linear order -- issue #171).
  pressure-tone      p = A_p * env(x,y) * ramp(t) * sin(omega*(t-t_on))
                     Maintained monochromatic pressure line source on the
                     p channel: raised-cosine onset over --t-ramp, held
                     amplitude, symmetric release before the file's last
                     frame.  Measured caveat (issue #171): on flat rigid
                     ground a surface-PRESSURE source couples to a mode
                     through the mode's surface vertical velocity, and
                     the Lamb mode carries w = 0, so this source does
                     not excite the Lamb mode at linear order -- its
                     evanescent-band ground response is a source-locked
                     halo.  Lamb studies drive w-tone instead.
  w-tone             w = A * env(x,y) * ramp(t) * sin(omega*(t-t_on))
                     The same maintained monochromatic line source on
                     the w channel.  A surface-velocity source couples
                     to a mode through the mode's surface PRESSURE
                     (nonzero for the Lamb mode), so this is the
                     Lamb-speed instrument source (issue #171): driven
                     in the evanescent band N < omega < gamma*g/(2*c_s)
                     of an isothermal deck, where internal acoustic and
                     gravity waves cannot propagate and the far-field
                     ground response is the Lamb mode alone.
  coseismic-dz       dz = A_dz * s(t) * env(x,y),  s = raised-cosine step
                     from 0 to 1 over [t0, t0+tau]; endstate hold (the
                     permanent offset stays), dz channel (issue #47).

env(x,y) is a Gaussian window exp(-((x-x0)/sx)^2/2)*exp(-((y-y0)/sy)^2/2)
(sy ignored when Ny=1).  ramp(t) = 0.5*(1-cos(pi*min(1,(t-t_on)/t_ramp)))
raised-cosine onset (converter-side envelope; the solver has no ramp).

The grid comes from the run dir's grid.dat (never hand-typed):
  gen_boundary_surface.py <mode> --grid grid.dat --nx 400 --ny 1 -o boundary.surface ...
Terrain (i_grid=2) decks add --grid-type terrain (reads the terrain
grid.dat layout and stamps 'grid terrain').

Requires numpy only.
"""

import argparse
import sys

import numpy as np

import warmx_surface as ws


def envelope(x_c, y_c, x0, sx, y0, sy):
    ex = np.exp(-0.5 * ((x_c - x0) / sx) ** 2) if sx > 0 else np.ones_like(x_c)
    if y_c.size > 1 and sy > 0:
        ey = np.exp(-0.5 * ((y_c - y0) / sy) ** 2)
    else:
        ey = np.ones_like(y_c)
    return ey[:, None] * ex[None, :]


def raised_cosine_ramp(t, t_on, t_ramp):
    s = np.clip((t - t_on) / max(t_ramp, 1e-30), 0.0, 1.0)
    return 0.5 * (1.0 - np.cos(np.pi * s))


def frames_gw(x_c, y_c, t, a):
    env = envelope(x_c, y_c, a.x0, a.sx, a.y0, a.sy)
    k = 2.0 * np.pi / a.lambda_x if a.lambda_x > 0 else 0.0
    ll = 2.0 * np.pi / a.lambda_y if (a.lambda_y > 0 and y_c.size > 1) else 0.0
    w = np.empty((t.size, y_c.size, x_c.size))
    phase_xy = k * x_c[None, :] + ll * y_c[:, None]
    ramp = raised_cosine_ramp(t, a.t_on, a.t_ramp)
    # symmetric raised-cosine release so the file ends quiescent
    ramp = ramp * raised_cosine_ramp(t[-1] - t, 0.0, a.t_ramp)
    for n, tt in enumerate(t):
        w[n] = a.amp * ramp[n] * env * np.sin(phase_xy - a.omega * tt)
    return w


def frames_pulse(x_c, y_c, t, a):
    env = envelope(x_c, y_c, a.x0, a.sx, a.y0, a.sy)
    g = a.amp * np.exp(-0.5 * ((t - a.t0) / a.tau) ** 2)
    return g[:, None, None] * env[None, :, :]


def frames_tone(x_c, y_c, t, a):
    env = envelope(x_c, y_c, a.x0, a.sx, a.y0, a.sy)
    g = a.amp * np.exp(-0.5 * ((t - a.t0) / a.tau) ** 2) \
        * np.sin(a.omega * (t - a.t0))
    return g[:, None, None] * env[None, :, :]


def frames_tsunami(x_c, y_c, t, a):
    # eta(x,t) = A*exp(-((x - x0 - c(t-t0))/sx)^2/2);  w = d(eta)/dt
    w = np.empty((t.size, y_c.size, x_c.size))
    for n, tt in enumerate(t):
        arg = (x_c - a.x0 - a.c * (tt - a.t0)) / a.sx
        deta_dt = a.amp * np.exp(-0.5 * arg ** 2) * arg * a.c / a.sx
        w[n] = deta_dt[None, :]
    # onset/release taper in time so bookends are naturally near zero
    taper = (raised_cosine_ramp(t, t[0], a.t_ramp)
             * raised_cosine_ramp(t[-1] - t, 0.0, a.t_ramp))
    return w * taper[:, None, None]


def frames_ptone(x_c, y_c, t, a):
    env = envelope(x_c, y_c, a.x0, a.sx, a.y0, a.sy)
    ramp = raised_cosine_ramp(t, a.t_on, a.t_ramp)
    # symmetric raised-cosine release so the file ends quiescent
    ramp = ramp * raised_cosine_ramp(t[-1] - t, 0.0, a.t_ramp)
    g = a.amp * ramp * np.sin(a.omega * (t - a.t_on))
    return g[:, None, None] * env[None, :, :]


def frames_dz_step(x_c, y_c, t, a):
    # raised-cosine step 0 -> 1 over [t0, t0+tau]; held afterwards
    env = envelope(x_c, y_c, a.x0, a.sx, a.y0, a.sy)
    s = raised_cosine_ramp(t, a.t0, max(a.tau, 1e-30))
    return a.amp * s[:, None, None] * env[None, :, :]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["gw-monochromatic", "gaussian-pulse",
                                     "tone-pulse", "plane-tsunami",
                                     "pressure-pulse", "pressure-tone",
                                     "w-tone", "coseismic-dz"])
    ap.add_argument("--grid", required=True, help="run-dir grid.dat")
    ap.add_argument("--nx", type=int, required=True, help="deck Nx")
    ap.add_argument("--ny", type=int, required=True, help="deck Ny")
    ap.add_argument("--grid-type", choices=["cartesian", "terrain"],
                    default="cartesian", dest="grid_type",
                    help="deck grid class (terrain reads the i_grid=2 "
                         "grid.dat layout and stamps 'grid terrain')")
    ap.add_argument("-o", "--out", default="boundary.surface")
    ap.add_argument("--t-beg", type=float, default=0.0)
    ap.add_argument("--t-end", type=float, required=True)
    ap.add_argument("--dt-frame", type=float, required=True)
    ap.add_argument("--amp", type=float, required=True,
                    help="surface amplitude: w [m/s]; eta [m] for "
                         "plane-tsunami; p [Pa] for pressure-pulse; "
                         "offset [m] for coseismic-dz")
    ap.add_argument("--x0", type=float, default=0.0)
    ap.add_argument("--y0", type=float, default=0.0)
    ap.add_argument("--sx", type=float, default=0.0,
                    help="Gaussian x half-width [m]; 0 = no x window")
    ap.add_argument("--sy", type=float, default=0.0)
    ap.add_argument("--lambda-x", type=float, default=0.0, dest="lambda_x")
    ap.add_argument("--lambda-y", type=float, default=0.0, dest="lambda_y")
    ap.add_argument("--omega", type=float, default=0.0)
    ap.add_argument("--t-on", type=float, default=0.0, dest="t_on")
    ap.add_argument("--t-ramp", type=float, default=0.0, dest="t_ramp")
    ap.add_argument("--t0", type=float, default=0.0, help="pulse center / "
                    "tsunami reference time / dz step onset")
    ap.add_argument("--tau", type=float, default=10.0,
                    help="pulse width / dz rise time [s]")
    ap.add_argument("--c", type=float, default=200.0,
                    help="tsunami phase speed [m/s]")
    a = ap.parse_args(argv)

    i_grid = 2 if a.grid_type == "terrain" else 1
    x_c, y_c = ws.read_grid_centers(a.grid, a.nx, a.ny, i_grid=i_grid)
    n_frame = int(round((a.t_end - a.t_beg) / a.dt_frame)) + 1
    if n_frame < 2:
        ap.error("need t_end > t_beg spanning at least one dt_frame")
    t = a.t_beg + a.dt_frame * np.arange(n_frame)

    fields = ("w",)
    endstate = "quiescent"
    if a.mode == "gw-monochromatic":
        if a.omega <= 0 or a.lambda_x <= 0:
            ap.error("gw-monochromatic needs --omega and --lambda-x")
        w = frames_gw(x_c, y_c, t, a)
    elif a.mode == "gaussian-pulse":
        w = frames_pulse(x_c, y_c, t, a)
    elif a.mode == "tone-pulse":
        if a.omega <= 0:
            ap.error("tone-pulse needs --omega (rad/s, above the "
                     "acoustic cutoff)")
        w = frames_tone(x_c, y_c, t, a)
    elif a.mode == "plane-tsunami":
        w = frames_tsunami(x_c, y_c, t, a)
    elif a.mode == "pressure-pulse":
        if a.omega > 0:
            w = frames_tone(x_c, y_c, t, a)
        else:
            w = frames_pulse(x_c, y_c, t, a)
        fields = ("p",)
    elif a.mode == "pressure-tone":
        if a.omega <= 0:
            ap.error("pressure-tone needs --omega (rad/s)")
        w = frames_ptone(x_c, y_c, t, a)
        fields = ("p",)
    elif a.mode == "w-tone":
        if a.omega <= 0:
            ap.error("w-tone needs --omega (rad/s; the Lamb "
                     "instrument drives N < omega < gamma*g/(2*c_s))")
        w = frames_ptone(x_c, y_c, t, a)
    else:
        w = frames_dz_step(x_c, y_c, t, a)
        fields = ("dz",)
        endstate = "hold"

    prov = ["gen_boundary_surface %s amp=%g dt_frame=%g argv=%s"
            % (a.mode, a.amp, a.dt_frame,
               " ".join(argv if argv is not None else sys.argv[1:]))]
    ws.write_surface(a.out, x_c, y_c, t, w, provenance=prov, bookend=True,
                     fields=fields, grid=a.grid_type, endstate=endstate,
                     i_grid=i_grid)
    print("wrote %s: %d+bookend frames, fields=%s, |max|=%.6g"
          % (a.out, n_frame, " ".join(fields), float(np.max(np.abs(w)))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
