#!/usr/bin/env python3
"""eta2warmx.py -- thin tsunami converter: sea-surface height -> boundary.surface.

Input: a NumPy .npz archive from any ocean/shallow-water model post-processor:
    eta : (Nt, Ny_src, Nx_src) or (Nt, Nx_src)   sea-surface height [m]
    t   : (Nt,)   times [s] on the MODEL clock (converter owns the single
                  event-time -> model-time offset; apply it before saving)
    x   : (Nx_src,)  source-lattice x [m] in model coordinates
    y   : (Ny_src,)  source-lattice y [m]   (omit or size-1 for 2-D runs)

Pipeline (the converter contract, record #41 §6):
    w = d(eta)/dt  (centered differences; one-sided at the ends)
    -> optional FFT low-pass at --fmax  (record the filter in provenance)
    -> bilinear regrid onto the model interior cell centers from grid.dat
    -> zero bookends + write through warmx_surface.py (round-trip validated)

Usage:
  eta2warmx.py event.npz --grid grid.dat --nx 400 --ny 1 -o boundary.surface \
      [--fmax 0.02] [--dt-frame 60]

Requires numpy only.
"""

import argparse
import sys

import numpy as np

import warmx_surface as ws


def d_dt(eta, t):
    w = np.empty_like(eta)
    w[1:-1] = (eta[2:] - eta[:-2]) / (t[2:] - t[:-2])[:, None, None]
    w[0] = (eta[1] - eta[0]) / (t[1] - t[0])
    w[-1] = (eta[-1] - eta[-2]) / (t[-1] - t[-2])
    return w


def lowpass(w, t, fmax):
    dt = np.diff(t)
    if not np.allclose(dt, dt[0], rtol=1e-6):
        raise SystemExit("FAIL: --fmax needs uniform input cadence "
                         "(resample eta first)")
    freq = np.fft.rfftfreq(t.size, d=float(dt[0]))
    spec = np.fft.rfft(w, axis=0)
    spec[freq > fmax] = 0.0
    return np.fft.irfft(spec, n=t.size, axis=0)


def regrid_bilinear(w, x_src, y_src, x_dst, y_dst):
    if (x_dst.min() < x_src.min() - 1e-9 or x_dst.max() > x_src.max() + 1e-9):
        raise SystemExit("FAIL: model x range [%g, %g] not covered by source "
                         "lattice [%g, %g]" % (x_dst.min(), x_dst.max(),
                                               x_src.min(), x_src.max()))
    out = np.empty((w.shape[0], y_dst.size, x_dst.size))
    for n in range(w.shape[0]):
        # separable linear interpolation: x then y
        wx = np.empty((w.shape[1], x_dst.size))
        for j in range(w.shape[1]):
            wx[j] = np.interp(x_dst, x_src, w[n, j])
        if y_src.size == 1 or y_dst.size == 1:
            out[n] = wx[0][None, :] if y_dst.size == 1 else \
                np.repeat(wx, y_dst.size, axis=0)
        else:
            if (y_dst.min() < y_src.min() - 1e-9
                    or y_dst.max() > y_src.max() + 1e-9):
                raise SystemExit("FAIL: model y range not covered by source")
            for i in range(x_dst.size):
                out[n, :, i] = np.interp(y_dst, y_src, wx[:, i])
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("npz", help="input .npz with eta/t/x[/y]")
    ap.add_argument("--grid", required=True)
    ap.add_argument("--nx", type=int, required=True)
    ap.add_argument("--ny", type=int, required=True)
    ap.add_argument("-o", "--out", default="boundary.surface")
    ap.add_argument("--fmax", type=float, default=0.0,
                    help="low-pass cutoff [Hz]; 0 = off")
    ap.add_argument("--dt-frame", type=float, default=0.0,
                    help="output frame cadence [s]; 0 = keep input cadence")
    a = ap.parse_args(argv)

    src = np.load(a.npz)
    eta, t = np.asarray(src["eta"], float), np.asarray(src["t"], float)
    if eta.ndim == 2:
        eta = eta[:, None, :]
    x_src = np.asarray(src["x"], float)
    y_src = (np.asarray(src["y"], float)
             if "y" in src.files else np.zeros(1))
    if eta.shape != (t.size, y_src.size, x_src.size):
        raise SystemExit("FAIL: eta shape %r vs (Nt=%d, Ny=%d, Nx=%d)"
                         % (eta.shape, t.size, y_src.size, x_src.size))

    w = d_dt(eta, t)
    prov = ["eta2warmx source=%s" % a.npz]
    if a.fmax > 0:
        w = lowpass(w, t, a.fmax)
        prov.append("lowpass fmax=%g Hz" % a.fmax)
    if a.dt_frame > 0:
        n_out = int(np.floor((t[-1] - t[0]) / a.dt_frame)) + 1
        t_out = t[0] + a.dt_frame * np.arange(n_out)
        w = np.stack([np.stack(
            [np.interp(t_out, t, w[:, j, i]) for i in range(w.shape[2])],
            axis=1) for j in range(w.shape[1])], axis=1)
        t = t_out
        prov.append("resampled dt_frame=%g s" % a.dt_frame)

    x_c, y_c = ws.read_grid_centers(a.grid, a.nx, a.ny)
    w = regrid_bilinear(w, x_src, y_src, x_c, y_c)
    ws.write_surface(a.out, x_c, y_c, t, w, provenance=prov, bookend=True)
    print("wrote %s: %d frames, |w|max=%.6g m/s"
          % (a.out, t.size, float(np.max(np.abs(w)))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
