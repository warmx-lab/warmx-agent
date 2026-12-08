#!/usr/bin/env python3
"""Read a WARM-X grid.dat and plot the mesh distribution for visual QC.

grid.dat is a pure-binary, double-precision (real8), Fortran-order file written by
``grid_generation`` (i_grid=1 or i_grid=2) after a fixed-length ASCII header
record. This script parses that layout and emits
ONE combined, publication-quality figure (the panels below tiled into a single PNG)
so you can eyeball the grid before committing to a solver run.

Verified binary layout (warmx/src + real binary runs; see GROUND_TRUTH):
  * The header, in one of three GENERATIONS (issues #314, #779), detected by content
    through ``grid_io.probe_header`` and never by file size: generation 1 is the
    historical 159-byte two-line record; generation 2 is that record verbatim plus
    an 80-byte third line carrying R_earth (239 bytes total); generation 3 is
    generation 2 plus a 404-byte fourth line carrying the frame record of a shell
    mesh (643 bytes total), printed as the 'header frame' line. The header carries
    Nx, Ny, Nz (and, for terrain, the georeference -- plus the drape radius on
    generation 2). Then the arrays, at the PROBED offset. ``grid_generation``
    writes generation 2 over an elevation data set, generation 3 for a shell mesh
    and generation 1 (n_fit 0) on every other mesh; a file without the record is
    refused (grid_io).
  * i_grid=1 (Cartesian compact):  x(Nx+1), y(Ny+1), z(Nz+1)            (contiguous)
  * i_grid=2 (Cartesian + terrain): x(Nx+1), y(Ny+1), z(Nz+1), zb(Nx+1, Ny+1)
        zb is Fortran order: i (x) fastest, stride Nx+1 on j (y).
  All values double precision; Nx+1/Ny+1/Nz+1 are VERTEX counts.

The mesh is read as the solver reads it (grid_io.read_mesh()): its dimensions
(Nx,Ny,Nz) are the header record's, and each of --nx/--ny/--nz that is given is checked
against them (a value that differs is refused); a file the reader refuses (no header
record, no readable counts, a size or class of no mesh) is refused with its remedy.

Output (PNG, headless 'Agg' backend -- no display needed). A SINGLE combined figure:
  <prefix>_overview.png   all panels tiled into one publication-quality figure:
      * x-z mesh lines (terrain: + the zb(x) profile at mid-y)
      * terrain elevation zb(x,y)               (i_grid=2 only; at the mesh's own scale,
                                                 a narrow-y mesh drawn y-exaggerated by a
                                                 round factor stated in its y label, the
                                                 colour bar beside the drawn box)
      * vertical spacing dz(k) vs altitude
      * local vertical stretch factor dz(k+1)/dz(k) vs index, 2% line
      * horizontal stretch factor                (only if x is non-uniform)
  Each stretching legend stands in a band above every line of its panel, and a panel
  letter is moved left of its y tick labels and y label where it would overlap them, the
  left margin widened where the moved letter would leave the figure.
  Pass --separate to ALSO write each panel as its own <prefix>_<panel>.png.
  The distance axes read km where they reach 1000 m (plot_style.coord_axis), the
  stretch panels index x by i and z by k, and --preset (a plot_style preset: single,
  double, nature-single, agu-double, ...) sets the figure's width, text sizes and line
  weights in place of this figure's own screen sizes (issue #851).
  The panels are lettered (plot_style.panel_letters); the stretching limits and the unit
  factor are guides in the report's guide ink and weight (plot_style.guide_kw) under the
  data, the value axis padded past the outermost of the data and the limits
  (stretch_limits), and a series of more than MAX_MARKERS samples is drawn as a line
  without beads.  Every ink is the report's figure grammar (figure_style.json through
  plot_style.inks; item 3 of #867): the mesh lines in the grid inks, each zonal interface a
  reference line (ink ref at line_role ref) with the report's interface glyph at both frame
  edges (plot_style.interface_glyphs), its label in the figure ink, the terrain the
  overlays' surface line over their ground, the series in the grammar's first slot, a
  stretching violation a filled square in the figure ink (its shape, not its hue, the
  alarm) and the terrain map the report's oleron on the halves the terrain occupies, sea
  level at the table's centre where the terrain crosses it (plot_style.terrain_map).

Typography: the postprocess stage's shared style (plot_style.setup_style): Arimo text and
mathematics (mathtext.fontset custom, Arimo as rm, it and bf, the stixsans set as the fallback
for the glyphs Arimo lacks) on every host, fonts embedded as TrueType. The legacy Computer Modern
style is kept as an option: --typeface cm (mathtext, no dependency) or --tex (real LaTeX,
needs latex+dvipng on PATH). --no-tex is accepted as an alias of the default.

Examples:
  python3 plot_grid.py grid.dat --i-grid 1
  python3 plot_grid.py grid.dat --i-grid 1 --nx 800 --ny 1 --nz 384
  python3 plot_grid.py grid.dat --i-grid 2 --out-prefix run42/grid

Requires numpy + matplotlib: a python3 that has them (the site file's WARMX_PYTHON).
"""

import argparse
import math
import os
import sys

# The grid.dat binary parser is shared with the postprocess stage (single source).
_PP = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "..", "..", "postprocess", "scripts"))
if _PP not in sys.path:
    sys.path.insert(0, _PP)
import grid_io  # noqa: E402
import plot_style as S  # noqa: E402  (the shared figure style, one copy)

# Axis labels reused everywhere -- all special tokens live inside $...$ math mode so
# they render identically under mathtext (either typeface) and true usetex.  The
# distance axes take km where the axis reaches 1000 m (plot_style.coord_axis; issue #851).
XLABEL = r"$x$ (m)"
YLABEL = r"$y$ (m)"
ZLABEL = r"$z$ (m)"


def _ax(values, name):
    """(divisor, label) of a distance axis: plot_style.coord_axis's km or m."""
    _v, unit, div = S.coord_axis(values)
    return div, S.axis_label(name, unit)


def _die(msg):
    print("ERROR: " + msg, file=sys.stderr)
    sys.exit(1)


# grid.dat header/binary parsing lives in grid_io (shared with postprocess).
geo_from_header = grid_io.geo_from_header

#: the names of the coordinate and pole kinds of a frame record (coord_geometry.f)
_COORD_NAMES = {0: "planar", 1: "shell"}
_POLE_NAMES = {1: "geographic", 2: "rotated", 3: "dipole axis"}


def frame_text(frame):
    """One line stating the frame record of a generation-3 header (grid_io
    .frame_from_header()): the kinds by code and name, then every real at the 17
    significant digits the header carries, so the printed datum is the stored one."""
    bits = ["coord=%d (%s)" % (frame["coord"], _COORD_NAMES.get(frame["coord"], "?")),
            "pole=%d (%s)" % (frame["pole"], _POLE_NAMES.get(frame["pole"], "?"))]
    for key in grid_io.FRAME_KEYS[2:] + grid_io.FRAME_KEYS_POLE3:
        if key in frame:
            bits.append("%s=%.17g" % (key, frame[key]))
    return ", ".join(bits)


def read_mesh(args):
    """The grid.dat of the command line as the solver reads it (grid_io.read_mesh():
    the counts of its header record, its class, its size and node lines), each of
    --nx, --ny, --nz that is given checked against the header's count.  A file the
    reader refuses ends the run with the reader's reason and remedy."""
    try:
        m = grid_io.read_mesh(args.grid_dat, i_grid=args.i_grid, endian=args.endian)
    except grid_io.GridFileError as e:
        _die(str(e))
    for flag, given, count in (("--nx", args.nx, m.nx), ("--ny", args.ny, m.ny),
                               ("--nz", args.nz, m.nz)):
        if given is not None and given != count:
            _die("%s: %s %d, but its header record states %d; the header's counts are "
                 "the mesh's" % (args.grid_dat, flag, given, count))
    return m


def _step(n, max_lines):
    """Thinning step for n items capped at max_lines (>=1; 1 means 'show all')."""
    if max_lines <= 0 or n <= max_lines:
        return 1
    return max(1, int(round(n / float(max_lines))))


def ordinal(n):
    """`n` as an English ordinal: '1st', '2nd', '3rd', '4th', '11th', '12th', '13th', '21st'."""
    n = int(n)
    suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return "%d%s" % (n, suf)


def every_line(stride, axis=None):
    """The lines a mesh panel draws at `stride`, worded by it: 'every line' at stride 1, else
    'every 2nd line', 'every 3rd line', 'every Nth line' (:func:`ordinal`); with `axis` the
    axis's lines, 'every 2nd $x$ line'."""
    a = r"$%s$ " % axis if axis else ""
    return "every %sline" % a if stride <= 1 else "every %s %sline" % (ordinal(stride), a)


def lines_drawn(sx, sz):
    """The uniform mesh panel's statement of its thinning: one stride for both axes,
    '(every line)', '(every 2nd line)', else each axis's, '(every 2nd $x$ line, every 3rd $z$
    line)'."""
    if sx == sz:
        return "(%s)" % every_line(sx)
    return "(%s, %s)" % (every_line(sx, "x"), every_line(sz, "z"))


def _subsample(n, max_lines):
    """Indices 0..n-1 thinned to <= max_lines, always keeping the endpoints."""
    step = _step(n, max_lines)
    if step == 1:
        return range(n)
    idx = list(range(0, n, step))
    if idx[-1] != n - 1:
        idx.append(n - 1)
    return idx


# --------------------------------------------------------------------------- #
# Typography: one consistent, publication-quality style for the whole figure. #
# --------------------------------------------------------------------------- #

# Font sizes form a clear hierarchy: figure suptitle > panel titles > axis
# labels > tick labels, so the figure title reads as clearly the largest.
SZ_SUPTITLE = 23
SZ_META = 13
SZ_TITLE = 15
SZ_LABEL = 13
SZ_TICK = 11
SZ_LEGEND = 10


#: the figure preset in force (plot_style.preset; None = this figure's screen sizes)
PRESET = None


def setup_style(use_tex=False, typeface=S.DEFAULT_TYPEFACE, preset=None):
    """Apply the shared figure style (plot_style.setup_style), then this figure's sizes.

    The typeface, mathematics and font embedding come from the postprocess stage's
    plot_style (Arimo text and mathematics with the stixsans fallback by default;
    --typeface cm or --tex for the legacy Computer Modern). Only the size hierarchy and the title pad are local.
    A `preset` other than screen (a plot_style.Preset or its name) takes its absolute
    sizes, line weights and width instead (issue #851)."""
    import matplotlib as mpl
    global PRESET, SZ_SUPTITLE, SZ_META, SZ_TITLE, SZ_LABEL, SZ_TICK, SZ_LEGEND
    S.setup_style(use_tex, typeface)
    p = S.preset(preset) if isinstance(preset, str) else preset
    if p is not None and p.name != "screen":
        PRESET = p
        SZ_SUPTITLE, SZ_META, SZ_TITLE = p.suptitle_pt, p.annot_pt, p.title_pt
        SZ_LABEL, SZ_TICK, SZ_LEGEND = p.label_pt, p.tick_pt, p.legend_pt
        mpl.rcParams.update(S.rc(p, typeface=typeface, use_tex=use_tex))
    mpl.rcParams.update({
        "axes.titlesize": SZ_TITLE,
        "axes.labelsize": SZ_LABEL,
        "xtick.labelsize": SZ_TICK,
        "ytick.labelsize": SZ_TICK,
        "legend.fontsize": SZ_LEGEND,
        "figure.titlesize": SZ_SUPTITLE,
        "axes.titlepad": 8.0,
    })


# --------------------------------------------------------------------------- #
# Panel drawers -- each draws into a supplied Axes (ax) so they can be tiled   #
# into one figure or, with --separate, each saved on its own.                  #
# --------------------------------------------------------------------------- #

def draw_mesh_xz(ax, fig, g, i_grid, max_lines, k_interfaces=None):
    ik = S.inks(PRESET)
    xd, xlab = _ax(g["x"], "x")
    zd, zlab = _ax(g["z"], "z")
    x, z = g["x"] / xd, g["z"] / zd
    x0, x1, z0, z1 = x.min(), x.max(), z.min(), z.max()
    nzv = len(z)
    # Zonal refinement (solver-side, warmx.inp k_interface*): above the m-th interface
    # the x/y point count is halved, so a column's x-line terminates at the interface
    # where it is removed. The base mesh in grid.dat is full-resolution everywhere; we
    # render the EFFECTIVE solver mesh when k-interfaces are supplied.
    # k_interface* is 1-based (matches z_points.out and the warmx.inp deck), so the
    # altitude of interface k is z[k-1] in the 0-based grid array.
    kints = sorted({int(k) for k in (k_interfaces or []) if 0 < int(k) < nzv})
    if kints:
        # Odd base stride so the per-interface 2x halving is visible without parity aliasing.
        s = max(1, int(round(len(x) / float(max_lines))))
        if s % 2 == 0:
            s += 1
        bounds = [z0] + [z[k - 1] for k in kints] + [z1]
        for m in range(len(kints) + 1):           # zone m spans bounds[m]..bounds[m+1]
            zlo, zhi = bounds[m], bounds[m + 1]
            stride = s * (2 ** m)                  # remaining x-lines double spacing each zone
            for i in range(0, len(x), stride):
                ax.plot([x[i], x[i]], [zlo, zhi], color=ik["grid"], lw=0.4)
        for k in _subsample(nzv, max_lines):
            ax.plot([x0, x1], [z[k], z[k]], color=ik["grid_minor"], lw=0.3, zorder=0)
        from matplotlib.transforms import blended_transform_factory
        tr = blended_transform_factory(ax.transAxes, ax.transData)
        reach = S.interface_style(PRESET)["len"] + 2.0          # the label past the glyph, pt
        for m, k in enumerate(kints):
            zi = z[k - 1]
            # a reference line with the report's interface glyph at both frame edges
            ax.axhline(zi, color=ik["ref"], lw=ik["ref_lw"], zorder=4)
            S.interface_glyphs(ax, zi, PRESET)
            ax.annotate(r"$k_{\mathrm{int}%d}{=}%d$ ($z{=}%.4g$ %s)" % (
                            m + 1, k, zi, "km" if zd > 1 else "m"),
                        xy=(0.0, zi), xycoords=tr, xytext=(reach, 1.0), textcoords="offset points",
                        color=ik["fg"], fontsize=SZ_LEGEND, va="bottom", ha="left", zorder=5)
    else:
        for i in _subsample(len(x), max_lines):
            ax.plot([x[i], x[i]], [z0, z1], color=ik["grid"], lw=0.4)
        for k in _subsample(nzv, max_lines):
            ax.plot([x0, x1], [z[k], z[k]], color=ik["grid"], lw=0.4)
    if i_grid == 2 and g["zb"] is not None:
        zb = g["zb"]
        jmid = zb.shape[0] // 2
        # the terrain: the overlays' surface line over their ground
        ax.fill_between(x, zb[jmid, :] / zd, z0, color=ik["ground"], linewidth=0, zorder=3)
        ax.plot(x, zb[jmid, :] / zd, color=ik["surface"], lw=ik["surface_lw"], zorder=3.1,
                label=r"$z_b(x)$ at mid-$y$")
        ax.legend(loc="upper right")
    ax.set_xlabel(xlab)
    ax.set_ylabel(zlab)
    ax.margins(0.0)
    title = r"$x$-$z$ mesh skeleton"
    if kints:
        # two short lines, so the title stands clear of the panel letter at every preset
        title += r", zonal refinement"
        sub = r"$N_x{=}%d,\ N_z{=}%d$;  $\Delta x$ doubles at each $k_{\mathrm{int}}$" % (
            len(x) - 1, nzv - 1)
    else:
        sub = r"$N_x{=}%d,\ N_z{=}%d$ %s" % (
            len(x) - 1, nzv - 1, lines_drawn(_step(len(x), max_lines), _step(len(z), max_lines)))
    ax.set_title(title + "\n" + sub)


#: the terrain map's least drawn y:x ratio at the mesh's own scale: below it (a narrow-y
#: mesh) the y axis is drawn exaggerated by the factor of :func:`y_exaggeration`, stated in
#: its axis label, its ticks thinned to at most Y_TICKS intervals
Y_RATIO_MIN = 0.25
#: the drawn y:x ratio an exaggerated terrain map approaches from below
Y_TARGET_RATIO = 0.5
Y_TICKS = 4
#: the colour bar of the terrain map: its width as a share of the map's drawn width, beside
#: the drawn box at the same height
CBAR_W = 0.035


def y_exaggeration(lx, ly):
    """The y exaggeration of the terrain map of a domain `lx` by `ly` (m): 1 where ly/lx is
    at least Y_RATIO_MIN, else the largest of 1, 2 and 5 times a power of ten at most
    Y_TARGET_RATIO lx/ly, so the drawn box is at least Y_TARGET_RATIO/5 tall per unit width
    and the factor reads as a round number."""
    if not (lx > 0.0 and ly > 0.0) or ly / lx >= Y_RATIO_MIN:
        return 1.0
    want = Y_TARGET_RATIO * lx / ly
    e = 10.0 ** math.floor(math.log10(want))
    return next(m * e for m in (5.0, 2.0, 1.0) if m * e <= want)


def cbar_pad_pt():
    """The gap between the terrain map's drawn box and its colour bar (pt): half of a
    five-character x tick label at the tick size and a third of it again, so the last x tick
    label stands clear of the bar."""
    return 1.5 * SZ_TICK + 4.0


def draw_zb_surface(ax, fig, g, geo=None):
    import numpy as np
    from matplotlib.ticker import MaxNLocator
    from matplotlib.transforms import ScaledTranslation

    xd, xlab = _ax(g["x"], "x")
    yd, ylab = _ax(g["y"], "y")
    x, y, zb = g["x"] / xd, g["y"] / yd, g["zb"]
    ik = S.inks(PRESET)
    if zb.shape[0] <= 2:  # Ny+1 <= 2 -> effectively 2-D, zb is a line vs x
        # the overlays' surface line over their ground
        ax.fill_between(x, zb[0, :], zb.min(), color=ik["ground"], linewidth=0)
        ax.plot(x, zb[0, :], "-", color=ik["surface"], lw=ik["surface_lw"])
        ax.set_xlabel(xlab)
        ax.margins(x=0.0)
        ax.set_ylabel(r"terrain elevation $z_b$ (m)")
        ax.set_title(r"Terrain profile $z_b(x)$" + "\n" + r"(2-D, $N_y{=}1$)")
        return
    cmap, norm = S.terrain_map(zb.min(), zb.max())          # the report's terrain colours
    pcm = ax.pcolormesh(x, y, zb, shading="auto", cmap=cmap, norm=norm)
    # the drawn box at the mesh's own scale (a y unit of yd m against an x unit of xd m), y
    # exaggerated on a narrow-y mesh, the factor stated in the y label
    vex = y_exaggeration(float(np.ptp(g["x"])), float(np.ptp(g["y"])))
    ax.set_aspect(vex * yd / xd, adjustable="box")
    if vex > 1.0:
        ylab = ylab[:-1] + r", exaggerated $\times%g$)" % vex
        ax.yaxis.set_major_locator(MaxNLocator(nbins=Y_TICKS))
    # the bar beside the drawn box at its height, clear of the last x tick label
    cax = ax.inset_axes([1.0, 0.0, CBAR_W, 1.0], transform=ax.transAxes + ScaledTranslation(
        cbar_pad_pt() / 72.0, 0.0, fig.dpi_scale_trans))
    cb = fig.colorbar(pcm, cax=cax)
    cb.set_label(r"elevation $z_b$ (m)", size=SZ_LABEL)
    ax.set_xlabel(xlab)
    ax.set_ylabel(ylab)
    ax.set_title(r"Terrain surface $z_b(x, y)$" + "\n"
                 + r"$z_b \in [%.0f,\ %.0f]\ \mathrm{m}$" % (zb.min(), zb.max()))


#: the most samples a series draws with a marker at each sample; above it the line alone
#: (1 544 beads of 2.5 pt draw a solid bar, VD-S10 of #858)
MAX_MARKERS = 100
#: the headroom of a stretching panel past its outermost line (the data or the limit), as
#: a share of the span between them, so a factor at the limit stands clear of the guide
STRETCH_HEADROOM = 0.12


def _marker(n):
    """The plot keywords of a series of `n` samples: a 2.5 pt bead at each sample up to
    MAX_MARKERS samples, none above."""
    return {"marker": "o", "ms": 2.5} if n <= MAX_MARKERS else {"marker": None}


def stretch_limits(sf, max_sf):
    """(lo, hi) of a stretching panel's value axis: the span of the factors `sf` and the
    two limit guides max_sf and 1/max_sf, widened by STRETCH_HEADROOM of it on each side,
    so neither the data nor a guide lies on the frame."""
    import numpy as np
    lo = min(float(np.min(sf)), 1.0 / max_sf)
    hi = max(float(np.max(sf)), max_sf)
    pad = STRETCH_HEADROOM * (hi - lo)
    return lo - pad, hi + pad


def spacing_ends(d):
    """The spacings `d` at the printed precision (%.4g): one value where the interval's
    ends print equal (a uniform mesh reads 'dz = 2000 m', never [2000, 2000]), else the
    two ends; () for no spacing."""
    import numpy as np
    if np.size(d) == 0:
        return ()
    lo, hi = "%.4g" % float(np.min(d)), "%.4g" % float(np.max(d))
    return (lo,) if lo == hi else (lo, hi)


def spacing_text(d, name, unit=""):
    """'dz = 2000 m' or 'dz: 1000..3000 m' (`unit` appended when given; '' with none)."""
    e, u = spacing_ends(d), (" " + unit if unit else "")
    return "" if not e else "%s = %s%s" % (name, e[0], u) if len(e) == 1 else \
        "%s: %s..%s%s" % (name, e[0], e[1], u)


def draw_dz_profile(ax, fig, g):
    import numpy as np

    z = g["z"]
    zd, zlab = _ax(z, "z")
    dz = np.diff(z)
    zmid = 0.5 * (z[:-1] + z[1:])
    ax.plot(dz, zmid / zd, "-", color=S.inks(PRESET)["series"][0], **_marker(dz.size))
    ax.set_xlabel(r"$\Delta z(k) = z(k{+}1) - z(k)$ (m)")
    ax.set_ylabel(zlab)
    e = spacing_ends(dz)
    ax.set_title(r"Vertical spacing $\Delta z(z)$" + "\n"
                 + (r"$\Delta z = %s\ \mathrm{m}$" % e if len(e) == 1 else
                    r"$\Delta z \in [%s,\ %s]\ \mathrm{m}$" % e))


def stretch_max(coord):
    """Symmetric (>=1) local stretch factor max for a 1-D coordinate vector."""
    import numpy as np

    d = np.diff(coord)
    if d.size < 2:
        return 1.0
    sf = d[1:] / d[:-1]
    return float(np.maximum(sf, 1.0 / sf).max())


def draw_stretch(ax, fig, coord, label, max_sf):
    """Local stretch factor d(k+1)/d(k) vs index, with the 2% line marked.
    Returns the symmetric max factor (>=1)."""
    import numpy as np

    d = np.diff(coord)
    if d.size < 2:
        ax.text(0.5, 0.5, r"uniform (single spacing)", ha="center", va="center",
                transform=ax.transAxes)
        ax.set_title(r"$%s$-direction stretching" % label)
        return 1.0
    sf = d[1:] / d[:-1]
    sf_sym = np.maximum(sf, 1.0 / sf)
    max_factor = float(sf_sym.max())
    idx = np.arange(1, len(d))  # interface index between spacing k and k+1

    ik = S.inks(PRESET)
    ix = {"x": "i", "y": "j"}.get(label, "k")      # the index the axis label names
    ax.plot(idx, sf, "-", color=ik["series"][0], zorder=2.2, **_marker(sf.size),
            label=r"$\Delta %s(%s{+}1)/\Delta %s(%s)$" % (label, ix, label, ix))
    # the limits and the unit factor are guides: the guide ink and weight, under the data
    gk = S.guide_kw(PRESET)
    ax.axhline(max_sf, zorder=1.8, label=r"$2\%%$ limit $(%.3f)$" % max_sf, **gk)
    ax.axhline(1.0 / max_sf, zorder=1.8, **gk)
    ax.axhline(1.0, zorder=1.8, **dict(gk, linestyle=":"))
    ax.set_ylim(*stretch_limits(sf, max_sf))
    viol = np.where(sf_sym > max_sf + 1e-9)[0]
    if viol.size:
        # a violation is a filled square in the figure ink: its shape, not a hue, the alarm
        ax.plot(idx[viol], sf[viol], "s", ms=5, color=ik["fg"],
                label=r"violations ($%d$ pts)" % viol.size)
    verdict = "PASS" if max_factor <= max_sf + 1e-9 else "FAIL"
    ax.set_xlabel(r"$%s$ index $%s$" % (label, ix))
    ax.set_ylabel(r"local stretch factor")
    ax.set_title(r"$%s$-direction stretching" % label + "\n"
                 + r"$\max=%.5f$ $\to$ %s ($2\%%$ rule)" % (max_factor, verdict))
    # the legend in the band above every line (legend_band raises the limit to hold it)
    ax.legend(loc="upper right")
    return max_factor


def legend_band(ax):
    """Raise the upper limit of a panel whose legend stands at its upper right so the legend
    lies in a band above every line drawn (the data, the limits and the unit factor): the
    band's share of the drawn height the legend's own with its border pad above and below,
    at the panel's laid-out size.  A legend taller than 0.6 of the panel is left in place."""
    import numpy as np
    leg = ax.get_legend()
    tops = [np.nanmax(np.asarray(ln.get_ydata(), dtype=float)) for ln in ax.lines
            if len(ln.get_ydata())]
    if leg is None or not tops:
        return
    r = ax.figure.canvas.get_renderer()
    pad = 2.0 * leg.borderaxespad * leg.prop.get_size_in_points() * ax.figure.dpi / 72.0
    f = (leg.get_window_extent(r).height + pad) / ax.get_window_extent(r).height
    if f >= 0.6:
        return
    lo, hi = ax.get_ylim()
    need = (max(tops) - f * lo) / (1.0 - f)
    if need > hi:
        ax.set_ylim(lo, need)


#: the readings clear_letters makes at most: a widened left margin re-shapes the panels
LETTER_PASSES = 3


def clear_letters(fig, pairs, gap_pt=2.0):
    """Move each panel letter of `pairs` [(axes, letter)] left of its axes' y tick labels and
    y label where it would overlap them: a tick label at the top edge reaches above the
    frame, where the letter stands, and so does the y label of a panel shorter than its
    label (the terrain map of the committed verify mesh TBox128_ny8 at the screen preset).
    Where a moved letter would leave the canvas (a y label at the figure's left edge), the
    left margin is widened to hold it with the gap, and the letters are read again."""
    gap = gap_pt * fig.dpi / 72.0
    for _ in range(LETTER_PASSES):
        fig.canvas.draw()
        for ax, t in pairs:
            lo, hi = sorted(ax.get_ylim())
            shown = [lb.get_window_extent() for v, lb in zip(ax.yaxis.get_majorticklocs(),
                                                              ax.get_yticklabels())
                     if lo <= v <= hi and lb.get_visible() and lb.get_text()]
            for boxes in (shown, [ax.yaxis.label.get_window_extent()]
                          if ax.yaxis.label.get_text() else []):
                bb = t.get_window_extent()
                if boxes and any(bb.overlaps(b) for b in boxes):
                    dx = bb.x1 - (min(b.x0 for b in boxes) - gap)
                    t.xyann = (t.xyann[0] - dx * 72.0 / fig.dpi, t.xyann[1])
        x0 = min(t.get_window_extent().x0 for _a, t in pairs)
        if x0 >= 0.0:
            return
        fig.subplots_adjust(left=fig.subplotpars.left + (gap - x0) / fig.bbox.width)


#: the axes kind of each panel (plot_style.house_axes): the mesh skeleton and the terrain
#: surface are drawings of the grid itself and take no background grid; the spacing and
#: stretching profiles are line axes
PANEL_KIND = {"mesh_xz": "field", "zb_surface": "field"}


def build_panels(g, i_grid, max_lines, max_sf, geo, k_interfaces=None):
    """Return an ordered list of (suffix, draw_callable(ax, fig)) for the panels
    that apply to this grid. Terrain -> mesh, zb, dz, stretch_z (four into one);
    a non-uniform x adds a stretch_x panel. k_interfaces (warmx.inp k_interface*)
    renders the solver-side zonal refinement on the x-z skeleton."""
    x, z = g["x"], g["z"]
    panels = [("mesh_xz", lambda ax, fig: draw_mesh_xz(ax, fig, g, i_grid, max_lines,
                                                       k_interfaces))]
    if i_grid == 2 and g["zb"] is not None:
        panels.append(("zb_surface", lambda ax, fig: draw_zb_surface(ax, fig, g, geo)))
    panels.append(("dz_profile", lambda ax, fig: draw_dz_profile(ax, fig, g)))
    panels.append(("stretch_z", lambda ax, fig: draw_stretch(ax, fig, z, "z", max_sf)))
    if stretch_max(x) > 1.0 + 1e-6:  # only worth a panel when x is actually stretched
        panels.append(("stretch_x", lambda ax, fig: draw_stretch(ax, fig, x, "x", max_sf)))
    return panels


def _suptitle_text(i_grid, nx, ny, nz, geo):
    if i_grid == 2:
        kind = r"terrain-following mesh ($i_{\mathrm{grid}}{=}2$)"
    else:
        kind = r"Cartesian mesh ($i_{\mathrm{grid}}{=}1$)"
    meta = kind + ",  " + (r"$N_x{=}%d,\ N_y{=}%d,\ N_z{=}%d$" % (nx, ny, nz))
    if geo and "lon_ref" in geo and "lat_ref" in geo:
        deg = S.degree_sign()          # U+00B0 in Arimo; ^\circ under cm and usetex
        meta += ",  " + (r"ref $(\mathrm{lon},\mathrm{lat}){=}(%.3f%s,\ %.3f%s)$"
                         % (geo["lon_ref"], deg, geo["lat_ref"], deg))
    return r"WARM-X Grid Quality Check", meta


def build_overview(g, i_grid, nx, ny, nz, max_lines, max_sf, geo, prefix, k_interfaces=None):
    """Tile every applicable panel into ONE publication-quality figure."""
    import matplotlib.pyplot as plt

    panels = build_panels(g, i_grid, max_lines, max_sf, geo, k_interfaces)
    n = len(panels)
    ncols = 1 if n == 1 else 2
    nrows = int(math.ceil(n / float(ncols)))

    fig_w = 7.4 * ncols
    fig_h = 5.7 * nrows + 1.0            # +1.0 in reserved at top for the title block
    tsc = max(0.45, SZ_SUPTITLE / 23.0)  # the title block scales with the title size
    if PRESET is not None:               # the preset's width, the same proportions
        f = PRESET.width_mm / 25.4 / fig_w
        fig_w, fig_h = fig_w * f, 5.7 * nrows * f + 1.0 * tsc
    fig = plt.figure(figsize=(fig_w, fig_h))
    gs = fig.add_gridspec(nrows, ncols)

    kinds, bands = [], []
    for idx, (suffix, draw) in enumerate(panels):
        r, c = divmod(idx, ncols)
        ax = fig.add_subplot(gs[r, c])
        draw(ax, fig)
        kinds.append((ax, PANEL_KIND.get(suffix, "line")))
        if suffix.startswith("stretch_"):
            bands.append(ax)
    letters = S.panel_letters([ax for ax, _k in kinds], PRESET or "screen")

    title, meta = _suptitle_text(i_grid, nx, ny, nz, geo)
    fig.suptitle(title, fontsize=SZ_SUPTITLE, fontweight="normal",
                 y=1.0 - 0.3 * tsc / fig_h, va="top")
    mt = fig.text(0.5, 1.0 - 0.75 * tsc / fig_h, meta, ha="center", va="top",
                  fontsize=SZ_META)
    # the panels start a third of a line under the metadata line: its measured lower edge
    # sets the layout's top, so no blank band stands between the title block and the panels
    fig.canvas.draw()
    bottom = mt.get_window_extent().y0 / fig.bbox.height
    rect_top = bottom - 0.33 * SZ_META / 72.0 / fig_h
    fig.tight_layout(rect=(0, 0, 1, rect_top), h_pad=1.6, w_pad=2.2)
    # tight_layout leaves the top row short of its rect by its padding: raise the top
    # by the measured gap, so the panels' titles stand just under the title block
    fig.canvas.draw()
    top = max(ax.get_tightbbox().y1 for ax, _k in kinds) / fig.bbox.height
    if top < rect_top:
        fig.subplots_adjust(top=min(1.0, fig.subplotpars.top + (rect_top - top)))
    for ax in bands:
        legend_band(ax)
    for ax, kind in kinds:
        S.house_axes(ax, PRESET, kind)   # the publication axes (D15 of #858)
    clear_letters(fig, list(zip([ax for ax, _k in kinds], letters)))
    out = prefix + "_overview.png"
    fig.savefig(out, dpi=150 if PRESET is None else PRESET.dpi)
    plt.close(fig)
    return out


def build_separate(g, i_grid, max_lines, max_sf, geo, prefix, k_interfaces=None):
    """Also write each panel as its own PNG (legacy <prefix>_<panel>.png names)."""
    import matplotlib.pyplot as plt

    written = []
    for suffix, draw in build_panels(g, i_grid, max_lines, max_sf, geo, k_interfaces):
        equal = (suffix == "zb_surface" and g["zb"] is not None and g["zb"].shape[0] > 2)
        fig, ax = plt.subplots(figsize=(8, 6) if equal else (9, 6))
        draw(ax, fig)
        letter = S.panel_letters(ax, PRESET or "screen")
        fig.tight_layout()
        if suffix.startswith("stretch_"):
            legend_band(ax)
        S.house_axes(ax, PRESET, PANEL_KIND.get(suffix, "line"))   # D15 of #858
        clear_letters(fig, [(ax, letter[0])])
        out = prefix + "_" + suffix + ".png"
        fig.savefig(out, dpi=150)
        plt.close(fig)
        written.append(out)
    return written


def main(argv=None):
    p = argparse.ArgumentParser(
        description="Plot a WARM-X grid.dat (i_grid=1 Cartesian or i_grid=2 terrain) "
                    "as one combined, LaTeX-styled figure.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__)
    p.add_argument("grid_dat", help="path to grid.dat")
    p.add_argument("--i-grid", type=int, required=True, choices=[1, 2],
                   help="grid topology: 1=Cartesian compact, 2=Cartesian+terrain")
    p.add_argument("--nx", type=int, help="Nx (cells), checked against the header's")
    p.add_argument("--ny", type=int, help="Ny (cells), checked against the header's")
    p.add_argument("--nz", type=int, help="Nz (cells), checked against the header's")
    p.add_argument("--out-prefix", help="output path prefix (default: grid.dat sans ext)")
    p.add_argument("--endian", choices=["native", "little", "big"], default="native",
                   help="byte order of the doubles (default native = little on x86)")
    p.add_argument("--max-sf", type=float, default=1.02,
                   help="stretching-rate ceiling to mark (default 1.02 = 2%% rule)")
    p.add_argument("--max-lines", type=int, default=80,
                   help="max mesh lines drawn per direction in the x-z plot")
    p.add_argument("--k-interfaces",
                   help="comma/space-separated z-indices of zonal-refinement interface "
                        "planes (warmx.inp k_interface*). When given, the x-z skeleton "
                        "renders the EFFECTIVE solver mesh: x-lines halve above each "
                        "interface (a reference line with the interface glyphs at the "
                        "frame). e.g. --k-interfaces 287,340")
    p.add_argument("--separate", action="store_true",
                   help="also write each panel as its own PNG (default: combined only)")
    p.add_argument("--preset", default="screen", choices=S.PRESET_NAMES,
                   help="figure preset (default screen: this figure's own sizes)")
    S.add_typeface_args(p)      # --tex / --no-tex / --typeface {arimo,cm}
    args = p.parse_args(argv)

    if not os.path.isfile(args.grid_dat):
        _die("grid file not found: " + args.grid_dat)

    k_interfaces = []
    if args.k_interfaces:
        try:
            k_interfaces = [int(t) for t in args.k_interfaces.replace(",", " ").split()]
        except ValueError:
            _die("--k-interfaces must be integers, e.g. 287,340 (got %r)" % args.k_interfaces)

    try:
        import numpy as np
        import matplotlib
        matplotlib.use("Agg")
    except ImportError as e:
        _die("missing %s: run under a python3 with numpy and matplotlib "
             "(the site file's WARMX_PYTHON)" % e.name)

    # Typography: Arimo on every host unless --tex or --typeface cm asks for the legacy style.
    use_tex, typeface = S.resolve_typeface(args)
    setup_style(use_tex, typeface, preset=args.preset)
    print("typography      : %s" % S.typography_note(use_tex, typeface))

    m = read_mesh(args)
    nx, ny, nz = m.nx, m.ny, m.nz
    header_gen = m.generation
    prefix = args.out_prefix or os.path.splitext(args.grid_dat)[0]
    pdir = os.path.dirname(os.path.abspath(prefix))
    if pdir and not os.path.isdir(pdir):
        os.makedirs(pdir)

    g = {"x": m.x, "y": m.y, "z": m.z, "zb": m.zb}

    # ---- text summary (useful even without opening the PNG) ----
    x, z = g["x"], g["z"]
    geo = geo_from_header(m.header)
    print("grid.dat        : %s" % args.grid_dat)
    print("i_grid          : %d (%s)" % (args.i_grid,
          "Cartesian compact" if args.i_grid == 1 else "Cartesian + terrain"))
    print("header          : %d bytes, generation %d" % (m.header_len, header_gen))
    if geo:
        bits = []
        # the radius is printed at the header's own f16.6 precision -- a %g
        # rendering would show 6367449.0 m as 6.36745e+06 and read as a
        # different sphere
        for key, fmt, unit in (("lon_ref", "%.4f", " deg"),
                               ("lat_ref", "%.4f", " deg"),
                               ("R_earth", "%.6f", " m")):
            if key in geo:
                bits.append(("%s=" + fmt + "%s") % (key, geo[key], unit))
        if "R_earth" not in geo and header_gen == 1 and geo.get("n_fit") != 0:
            # A georeferenced generation-1 mesh predates the radius field, so the
            # deck value (or the compiled default) is the sphere the run uses.
            bits.append("R_earth absent (generation 1)")
        if bits:
            print("header georef   : %s" % ", ".join(bits))
    if m.frame is not None:
        print("header frame    : %s" % frame_text(m.frame))
    print("dims (Nx,Ny,Nz) : (%d, %d, %d)  [from the header record]" % (nx, ny, nz))
    print("x extent        : [%.4g, %.4g]  Lx=%.4g  (%s)"
          % (x.min(), x.max(), x.max() - x.min(),
             spacing_text(np.diff(x) if len(x) > 1 else [0.0], "dx")))
    print("z extent        : [%.4g, %.4g]  Lz=%.4g  (%s)"
          % (z.min(), z.max(), z.max() - z.min(),
             spacing_text(np.diff(z) if len(z) > 1 else [0.0], "dz")))
    if args.i_grid == 2 and g["zb"] is not None:
        print("terrain zb      : min=%.4g m  max=%.4g m" % (g["zb"].min(), g["zb"].max()))
    if k_interfaces:
        zv = g["z"]
        info = ", ".join("k=%d (z=%.0f m)" % (k, zv[k - 1])
                         for k in sorted(k_interfaces) if 0 < k < len(zv))
        print("zonal refinement: interfaces %s  -> x/y halved above each" % info)

    max_z = stretch_max(z)
    max_x = stretch_max(x)

    # Build the single combined figure; fall back to mathtext if forced usetex fails
    # (e.g. --tex on a host without a working latex toolchain).
    def _build():
        out = build_overview(g, args.i_grid, nx, ny, nz, args.max_lines, args.max_sf,
                             geo, prefix, k_interfaces)
        extra = build_separate(g, args.i_grid, args.max_lines, args.max_sf, geo,
                               prefix, k_interfaces) if args.separate else []
        return out, extra

    try:
        overview, extra = _build()
    except RuntimeError as e:
        if use_tex:
            print("WARNING: LaTeX rendering failed (%s); falling back to mathtext."
                  % str(e).splitlines()[0], file=sys.stderr)
            setup_style(False, "cm")       # keep the legacy Computer Modern look
            overview, extra = _build()
        else:
            raise

    print("\nmax vertical   stretch factor : %.5f  -> %s (2%% rule)"
          % (max_z, "PASS" if max_z <= args.max_sf + 1e-9 else "FAIL"))
    print("max horizontal stretch factor : %.5f  -> %s (2%% rule)"
          % (max_x, "PASS" if max_x <= args.max_sf + 1e-9 else "FAIL"))
    print("\nfigure written:")
    print("  " + overview)
    for w in extra:
        print("  " + w + "  (--separate)")


if __name__ == "__main__":
    main()
