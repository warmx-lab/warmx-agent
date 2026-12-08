#!/usr/bin/env python3
"""Diagnostic plots of a lattice background.neutral.

Reads a lattice `background.neutral` / `background.neutral_stable`, extracts the center-region
column (mean over a small NxN window about the domain center), and for each
variable draws, side by side in one figure:
  * a contourf panel of the variable vs (time, height) — U(t,z), V(t,z), ...
  * a profile panel vs height — each time step (faint) plus the TIME-MEAN (bold)
so you can eyeball whether the reconstruction is physical (tropopause minimum,
cold mesopause ~90 km, thermospheric T rise, monotone P) and how steady it is
in time. P is shown as log10 (it spans ~10^5..10^-6 Pa).

  plot_wind.py background.neutral_stable [--navg 1] [--dt-hours 6] [--out check.png]
               [--typeface arimo|cm] [--tex]

The figure takes the shared figure style of the postprocess stage (plot_style.setup_style,
issue #678): Arimo text and mathematics with the fonts embedded as TrueType on every host,
--typeface cm (mathtext) or --tex (LaTeX, needs latex and dvipng) for the legacy Computer
Modern; the typeface no longer follows what the host has installed.

The file is read by wind_file.py, the stage's one reader of background.neutral
(skill/stages/assimilation/reference/background-neutral.md: the explicit axes and
the float32 body time -> var -> z -> y -> x, x fastest; its blocks are U, V, T
and P), through wind_file.read_lattice: a file that is not a lattice
background.neutral, or that breaks a rule of its form, is refused with the
reader's located message rather than plotted.
"""
import argparse
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
# The figure style is the postprocess stage's shared one, imported as the grid stage's
# plot_grid.py does (issue #678 of the typeface decision #677): Arimo text and
# mathematics with fonts embedded as TrueType on every host; --typeface cm or --tex the
# legacy Computer Modern on request, never chosen by what the host has installed.
_PP = os.path.normpath(os.path.join(HERE, "..", "..", "postprocess", "scripts"))
if _PP not in sys.path:
    sys.path.insert(0, _PP)
import plot_style as S  # noqa: E402
import wind_file  # noqa: E402

#: this figure's size hierarchy, applied over the shared style
SIZES = {"font.size": 12, "axes.titlesize": 13, "axes.labelsize": 13,
         "xtick.labelsize": 11, "ytick.labelsize": 11}
USETEX = False          # set by main() from --tex (the literal-text escape reads it)

# Math-mode axis labels: italic symbol + upright unit (m s^-1 publication style).
XLAB = {"U": r"$U$ (m s$^{-1}$)", "V": r"$V$ (m s$^{-1}$)",
        "T": r"$T$ (K)", "P": r"$\log_{10} P$ (Pa)",
        "R": r"$R$ (J kg$^{-1}$ K$^{-1}$)"}
MAXPANEL = 5                             # U,V,T,P,R


def _tex_escape(s):
    """Escape TeX specials in literal text (filename, case string). Only needed
    under text.usetex (--tex); mathtext leaves non-$ text untouched."""
    return S.tex_escape(s, USETEX)


def main(argv=None):
    ap = argparse.ArgumentParser(description="contourf + profile diagnostics of a lattice "
                                             "background.neutral")
    ap.add_argument("file", help="a lattice background.neutral (or "
                                 "background.neutral_stable)")
    ap.add_argument("--navg", type=int, default=1,
                    help="center half-width (grid pts each side; 0 = single column)")
    ap.add_argument("--dt-hours", type=float, default=None,
                    help="label the time axis in hours (else frame index)")
    ap.add_argument("--out", default=None)
    S.add_typeface_args(ap)     # --tex / --no-tex / --typeface {arimo,cm}
    a = ap.parse_args(argv)
    global USETEX
    use_tex, typeface = S.resolve_typeface(a)
    S.setup_style(use_tex, typeface)
    plt.rcParams.update(SIZES)
    USETEX = use_tex

    try:
        W = wind_file.read_lattice(a.file)
    except ValueError as exc:
        sys.exit("ERROR: %s" % exc)
    H = W.header
    Nx, Ny, Nz, Nt = H["Nx"], H["Ny"], H["Nz"], H["Nt"]
    names = W.names
    nvar = len(names)
    arr = W.body
    coords = W.coords
    nxc, nyc, nzc = (len(coords.get(k, ())) for k in "xyz")
    n_grid = nxc + nyc + nzc
    z = W.z_m / 1000.0 if nzc else np.linspace(H["z_range"][0], H["z_range"][1], Nz)   # km
    if a.dt_hours:
        t = np.arange(Nt) * a.dt_hours
        tlab = r"$t$ (h)"
    else:
        t = np.arange(Nt)
        tlab = r"frame index"

    ic, jc, w = Nx // 2, Ny // 2, a.navg
    i0, i1 = max(0, ic - w), min(Nx, ic + w + 1)
    j0, j1 = max(0, jc - w), min(Ny, jc + w + 1)
    # Center label: the header range midpoint, or the explicit-coordinate
    # midpoint on an axis whose range was replaced by a coordinate array.
    cx = float(coords["x"].mean()) if nxc else 0.5 * sum(H["x_range"])
    cy = float(coords["y"].mean()) if nyc else 0.5 * sum(H["y_range"])

    nv = min(nvar, len(names), MAXPANEL)
    bcols = min(nv, 2)                       # variable-blocks per row
    nrows = int(np.ceil(nv / bcols))
    fig = plt.figure(figsize=(6.6 * bcols, 4.3 * nrows))
    # each block = [contourf | colorbar | profile]
    gs = fig.add_gridspec(nrows, bcols * 3,
                          width_ratios=[4.0, 0.28, 1.5] * bcols,
                          wspace=0.45, hspace=0.45,
                          left=0.06, right=0.97, top=0.88, bottom=0.09)
    ranges = []
    for vi in range(nv):
        r, c = vi // bcols, vi % bcols
        ax = fig.add_subplot(gs[r, 3 * c])
        cax = fig.add_subplot(gs[r, 3 * c + 1])
        axp = fig.add_subplot(gs[r, 3 * c + 2], sharey=ax)
        name = names[vi]
        f2 = arr[:, vi, :, j0:j1, i0:i1].mean(axis=(2, 3))   # (Nt, Nz)
        ranges.append((name, float(np.nanmin(f2)), float(np.nanmax(f2))))

        if name == "P":
            disp = np.log10(np.clip(f2, 1e-12, None))        # (Nt, Nz)
            cf = ax.contourf(t, z, disp.T, levels=20, cmap="viridis")
        elif name in ("U", "V"):
            disp = f2
            vmax = float(np.nanmax(np.abs(f2))) or 1.0
            cf = ax.contourf(t, z, f2.T, levels=np.linspace(-vmax, vmax, 21),
                             cmap="RdBu_r", extend="both")
        else:
            disp = f2
            cf = ax.contourf(t, z, f2.T, levels=20, cmap="viridis")
        xlab = XLAB.get(name, name)

        fig.colorbar(cf, cax=cax)
        ax.set_xlabel(tlab); ax.set_ylabel(r"$z$ (km)")
        ax.set_title(rf"${name}(t,\,z)$")
        if Nt <= 12:
            ax.set_xticks(t)

        # profile panel: each time step faint + time-mean bold
        for it in range(Nt):
            axp.plot(disp[it], z, color="0.6", lw=0.8, alpha=0.6)
        axp.plot(disp.mean(axis=0), z, color="k", lw=2.0, label="time-mean")
        if name in ("U", "V"):
            axp.axvline(0.0, color="0.3", lw=0.8, ls="--")
        axp.set_xlabel(xlab)
        axp.grid(True, alpha=0.3)
        plt.setp(axp.get_yticklabels(), visible=False)

    win = rf"${j1 - j0}\times{i1 - i0}$" if w else r"$1\times1$"
    fname = _tex_escape(os.path.basename(a.file))
    case = _tex_escape(H["case"])
    deg = S.degree_sign()          # U+00B0 in Arimo; ^\circ under cm and usetex
    # Prominent figure title (clearly larger than the axis labels) ...
    fig.suptitle(rf"{fname}  $-$  {case}  at  ({cy:.1f}{deg}, {cx:.1f}{deg})",
                 fontsize=18, y=0.985)
    # ... with the sampling/legend note as a smaller centered subtitle line.
    fig.text(0.5, 0.93,
             rf"[{win} column mean]    profiles: gray = each time step,  "
             rf"black = time-mean", ha="center", va="top", fontsize=11)
    out = a.out or a.file + "_check.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    note = f"  [blocks {','.join(names[:nvar])}]" if nvar > 4 else ""
    if n_grid:
        note += f"  [{n_grid} explicit coordinate values: " \
                f"x{nxc} y{nyc} z{nzc}]"
    print(f"wrote {out}  (dims {Nx}x{Ny}x{Nz}, nvar={nvar}, Nt={Nt}){note}")
    for name, lo, hi in ranges:
        print(f"  {name}: {lo:.2f} .. {hi:.2f}")
    return out


if __name__ == "__main__":
    main()
