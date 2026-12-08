"""The grid quality figure of plot_grid.py (VD-S10 of #858).

Recurring task: a mesh is checked by eye before a run, so the figure must read the
stretching factors against their limits.  This suite protects the drawing rules: the
limits and the unit factor drawn as guides in the report's guide ink and weight under the
data (plot_style.guide_kw), the value axis padded past the outermost of the data and the
limits so a factor at the limit stands clear of its guide, beads only on a series of at
most MAX_MARKERS samples, the panels lettered through plot_style.panel_letters, the
title block followed by the panels with no blank band between them, every panel title
inside the figure and clear of its letter at the screen and publication presets, and every
ink of the figure one of the report's figure grammar (item 3 of #867: figure_style.json
through plot_style.inks, each zonal interface a reference line with the report's interface
glyph at both frame edges), the terrain map's colour bar spanning only the halves of
oleron the terrain occupies (plot_style.terrain_map), a narrow-y terrain map drawn
y-exaggerated with the factor in its label and its bar beside the drawn box, each stretching
legend in a band above every line of its panel, and a panel letter moved clear of a top y tick
label and of a y label reaching above a short terrain map, inside the figure.  Every mesh is a
planted grid.dat in pytest's tmp_path.
"""
import os
import re
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import plot_grid as PG  # noqa: E402

mpl = pytest.importorskip("matplotlib")
mpl.use("Agg")


def _stretched(n, d0, r, n_uniform):
    """Node coordinates: n_uniform cells of width d0, then cells growing by r."""
    d = [d0] * n_uniform + [d0 * r ** k for k in range(1, n - n_uniform + 1)]
    return np.concatenate([[0.0], np.cumsum(d)])


def test_stretch_limits_clear_the_data_and_the_guides():
    sf = np.array([1.0, 1.0, 1.0197, 1.0197])
    lo, hi = PG.stretch_limits(sf, 1.02)
    span = 1.02 - 1.0 / 1.02
    assert hi == pytest.approx(1.02 + PG.STRETCH_HEADROOM * span)
    assert lo == pytest.approx(1.0 / 1.02 - PG.STRETCH_HEADROOM * span)
    # a factor beyond the limit widens the axis past it
    lo2, hi2 = PG.stretch_limits(np.array([1.0, 1.05]), 1.02)
    assert hi2 > 1.05


def test_markers_stand_only_on_short_series():
    assert PG._marker(PG.MAX_MARKERS)["marker"] == "o"
    assert PG._marker(PG.MAX_MARKERS + 1)["marker"] is None


def test_stretch_panel_draws_guides_under_the_data():
    import matplotlib.pyplot as plt
    import plot_style as S
    PG.setup_style()
    fig, ax = plt.subplots()
    try:
        x = _stretched(300, 500.0, 1.0197, 200)
        PG.draw_stretch(ax, fig, x, "x", 1.02)
        data = [ln for ln in ax.get_lines() if ln.get_label().startswith(r"$\Delta")][0]
        assert data.get_marker() in (None, "None", "")          # 299 samples: no beads
        gk = S.guide_kw(None)
        guides = [ln for ln in ax.get_lines() if ln is not data]
        assert len(guides) == 3
        for g in guides:
            assert g.get_color() == gk["color"] and g.get_linewidth() == gk["linewidth"]
            assert g.get_zorder() < data.get_zorder()
            assert g.get_linewidth() < data.get_linewidth()
        lo, hi = ax.get_ylim()
        assert hi > 1.02 and lo < 1.0 / 1.02
    finally:
        plt.close(fig)


def test_overview_is_lettered_and_starts_under_its_title(tmp_path, monkeypatch):
    import matplotlib.pyplot as plt
    figs = []
    orig = plt.Figure.savefig

    def _save(self, *a, **k):
        figs.append(self)
        return orig(self, *a, **k)
    monkeypatch.setattr(plt.Figure, "savefig", _save)
    PG.setup_style()
    g = {"x": _stretched(120, 500.0, 1.0197, 80), "y": np.array([0.0, 1.0]),
         "z": _stretched(60, 500.0, 1.013, 30), "zb": None}
    out = PG.build_overview(g, 1, 120, 1, 60, 40, 1.02, None, str(tmp_path / "grid"))
    assert os.path.isfile(out)
    fig = figs[-1]
    axes = [a for a in fig.axes]
    letters = [t.get_text() for a in axes for t in a.texts if t.get_text().startswith("(")]
    assert letters == ["(a)", "(b)", "(c)", "(d)"]
    meta = [t for t in fig.texts if t is not fig._suptitle][0]
    fig.canvas.draw()                          # the extents at the figure's own dpi
    gap = (meta.get_window_extent().y0 - max(a.get_tightbbox().y1 for a in axes)) / fig.dpi
    assert 0.0 < gap < 0.25                    # inches between the title block and panels


def _style_inks():
    """Every hex ink figure_style.json states, upper case without alpha."""
    import json
    path = os.path.normpath(os.path.join(HERE, "..", "..", "report", "assets", "figure_style.json"))
    out = set()

    def walk(o):
        if isinstance(o, str) and o.startswith("#") and len(o) in (7, 9):
            out.add(o[:7].upper())
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    with open(path, encoding="utf-8") as f:
        walk(json.load(f))
    return out


@pytest.mark.parametrize("preset", ["screen", "double"])
def test_every_ink_of_a_zoned_terrain_overview_is_a_grammar_ink(tmp_path, monkeypatch, preset):
    """Item 3 of #867: on a planted zoned terrain mesh (two interfaces, a Gaussian hill),
    every line, text, marker and patch colour of the overview is an ink of
    figure_style.json, the interface a reference line (ink ref at line_role ref times the
    data line) with the report's glyph (report_figure.interface_glyphs) at both frame
    edges, the terrain the overlays' surface line over their ground, a stretching violation
    a filled square in the figure ink, and no 'red' left in the subtitle or the help."""
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_hex
    import plot_style as S
    figs = []
    orig = plt.Figure.savefig

    def _save(self, *a, **k):
        figs.append(self)
        return orig(self, *a, **k)
    monkeypatch.setattr(plt.Figure, "savefig", _save)
    monkeypatch.setattr(PG, "PRESET", None if preset == "screen" else S.preset(preset))
    PG.setup_style()
    x = _stretched(120, 500.0, 1.0197, 80)
    z = _stretched(60, 500.0, 1.03, 30)          # 3 % stretching: violations drawn
    zb = np.tile(800.0 * np.exp(-((x - x.mean()) / 8000.0) ** 2), (2, 1))
    g = {"x": x, "y": np.array([0.0, 1.0]), "z": z, "zb": zb}
    PG.build_overview(g, 2, 120, 1, 60, 40, 1.02, None, str(tmp_path / "grid"), k_interfaces=[30, 45])
    fig = figs[-1]
    allowed, used = _style_inks(), {}

    def note(c, what):
        if c is None or (isinstance(c, str) and c.lower() == "none"):
            return
        rgba = mpl.colors.to_rgba(c)
        if rgba[3] == 0:
            return
        used.setdefault(to_hex(rgba).upper(), []).append(what)
    for a in fig.axes:
        for ln in a.lines:
            note(ln.get_color(), "line")
            if ln.get_marker() not in (None, "None", "", " "):
                note(ln.get_markerfacecolor(), "marker face")
                note(ln.get_markeredgecolor(), "marker edge")
        for t in a.texts:
            note(t.get_color(), "text " + t.get_text()[:30])
        for coll in a.collections:
            for fc in coll.get_facecolors():
                note(fc, "fill " + type(coll).__name__)
        for pt in a.patches:
            note(pt.get_facecolor(), "patch")
    outside = {c: w for c, w in used.items() if c not in allowed}
    assert not outside, outside
    ik = S.inks(PG.PRESET)
    mesh = fig.axes[0]
    # each interface: one reference line and its glyph (halo and fill) at both frame edges
    ref = [ln for ln in mesh.lines if to_hex(ln.get_color()).upper() == ik["ref"].upper()
           and abs(ln.get_linewidth() - ik["ref_lw"]) < 1e-9]
    assert len(ref) == 2
    glyphs = [ln for ln in mesh.lines if ln.get_gid() == "interface-glyph"]
    assert len(glyphs) == 2 * 2 * 2
    assert sorted(set(float(ln.get_xdata()[0]) for ln in glyphs)) == [0.0, 1.0]
    zi = sorted(set(round(float(ln.get_ydata()[0]), 9) for ln in glyphs))
    zd = 1000.0 if z.max() >= 1000.0 else 1.0
    assert zi == sorted(round(z[k - 1] / zd, 9) for k in (30, 45))
    # the terrain: the surface line over the ground
    assert any(to_hex(ln.get_color()).upper() == ik["surface"].upper() and abs(ln.get_linewidth() - ik["surface_lw"]) < 1e-9
               for ln in mesh.lines)
    # the violations: filled squares in the figure ink
    sq = [ln for a in fig.axes for ln in a.lines if ln.get_marker() == "s"]
    assert sq and all(to_hex(ln.get_markerfacecolor()).upper() == ik["fg"].upper() for ln in sq)
    assert not re.search(r"\bred\b", mesh.get_title())


@pytest.mark.parametrize("preset", ["screen", "double"])
def test_the_titles_of_a_zoned_overview_stand_inside_the_figure(tmp_path, monkeypatch, preset):
    """On a zoned terrain mesh of the NZ2D class (Nx 1 544, Nz 432, three interfaces)
    every panel title lies inside the figure and clear of its panel letter, and each
    stretching legend names its own index (i for x, k for z), as the axis label does."""
    import matplotlib.pyplot as plt
    figs = []
    orig = plt.Figure.savefig

    def _save(self, *a, **k):
        figs.append(self)
        return orig(self, *a, **k)
    monkeypatch.setattr(plt.Figure, "savefig", _save)
    for k in ("PRESET", "SZ_SUPTITLE", "SZ_META", "SZ_TITLE", "SZ_LABEL", "SZ_TICK", "SZ_LEGEND"):
        monkeypatch.setattr(PG, k, getattr(PG, k))     # restored after the test
    monkeypatch.setattr(mpl, "rcParams", mpl.rcParams.copy())
    PG.setup_style(preset=preset)                      # the preset's sizes, as main() sets them
    x = _stretched(1544, 500.0, 1.0197, 1200)
    z = _stretched(432, 500.0, 1.013, 240)
    zb = np.tile(800.0 * np.exp(-((x - x.mean()) / 8000.0) ** 2), (2, 1))
    g = {"x": x, "y": np.array([0.0, 1.0]), "z": z, "zb": zb}
    PG.build_overview(g, 2, 1544, 1, 432, 80, 1.02, None, str(tmp_path / "grid"),
                      k_interfaces=[286, 375, 403])
    fig = figs[-1]
    fig.canvas.draw()
    box = fig.bbox
    for a in fig.axes:
        t = a.title
        if not t.get_text():
            continue
        e = t.get_window_extent()
        assert e.x0 >= box.x0 - 0.5 and e.x1 <= box.x1 + 0.5, (t.get_text(), e, box)
        for lt in a.texts:
            if re.fullmatch(r"\(?[a-z]\)?", lt.get_text()):
                assert not lt.get_window_extent().overlaps(e), (lt.get_text(), t.get_text())
    legends = {a.get_xlabel(): [x_.get_text() for x_ in a.get_legend().get_texts()]
               for a in fig.axes if a.get_legend() is not None and "index" in a.get_xlabel()}
    assert legends, legends
    for xlabel, texts in legends.items():
        letter = re.search(r"index \$(\w)\$", xlabel).group(1)
        assert any("(%s{+}1)" % letter in s for s in texts), (xlabel, texts)


def test_the_help_names_no_hue():
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), pytest.raises(SystemExit):
        PG.main(["--help"])
    assert not re.search(r"\bred\b", buf.getvalue()) and "interface glyphs" in buf.getvalue()


def _hypso_entry(z, zmin, zmax):
    """The report's oleron entry of an elevation (wx_geo.js hypsoIndex): 128-255 at and
    above sea level on z / zmax, 0-127 below it on z / zmin."""
    if z >= 0:
        return 128 + min(127, int(round(127 * z / max(zmax, 1e-9))))
    return max(0, 127 - int(round(127 * z / min(zmin, -1e-9))))


def _bar_share_below_sea_level(cmap, norm):
    """The share of a drawn vertical colour bar's length that states z < 0, read through
    the bar's own transform (0 where the bar does not reach below sea level)."""
    import matplotlib.pyplot as plt
    from matplotlib.cm import ScalarMappable
    fig, ax = plt.subplots()
    try:
        cb = fig.colorbar(ScalarMappable(norm=norm, cmap=cmap), ax=ax)
        fig.canvas.draw()
        lo, hi = cb.ax.get_ylim()
        if lo >= 0.0:
            return 0.0
        at = cb.ax.transData.transform((0.5, min(max(0.0, lo), hi)))
        return float(cb.ax.transAxes.inverted().transform(at)[1])
    finally:
        plt.close(fig)


@pytest.mark.parametrize("zmin,zmax,sea_share", [
    (0.0, 2923.0, 0.0),          # all land (the g0 fixture's range): no length below sea level
    (150.0, 2923.0, 0.0),        # all land above sea level
    (-4000.0, -50.0, 1.0),       # all sea: the whole bar below sea level
    (-4000.0, 0.0, 1.0),         # sea up to sea level: the sea half alone
    (-120.0, 2923.0, 0.5),       # across sea level: sea level at the table's centre
])
def test_the_terrain_bar_draws_only_the_half_the_terrain_occupies(zmin, zmax, sea_share):
    """plot_style.terrain_map: a one-signed terrain takes only the occupied half of oleron
    on a linear norm from sea level, so its colour bar gives no length to the side it never
    reaches (an all-land terrain was drawn with half its bar on z in [-1e-9, 0]); a terrain
    across sea level keeps the whole table with sea level at its centre.  Every elevation
    of the range is drawn in the half of the report's hypsometric index (wx_geo.js
    hypsoIndex) and within one entry of it, and the bar's ends are the half's ends."""
    import plot_style as S
    import pp_cli
    cmap, norm = S.terrain_map(zmin, zmax)
    assert _bar_share_below_sea_level(cmap, norm) == pytest.approx(sea_share, abs=1e-3)
    ol = np.asarray(pp_cli.report_module("report_colour").lut_rgb("oleron"),
                    dtype=float).reshape(-1, 3) / 255.0
    for z in np.linspace(zmin, zmax, 41):
        rgb = np.asarray(cmap(norm(z)))[:3]
        k = int(np.argmin(np.abs(ol - rgb).sum(axis=1)))
        assert np.allclose(ol[k], rgb, atol=1e-6), z
        want = _hypso_entry(z, zmin, zmax)
        if zmax <= 0.0 and z == 0.0:
            want = 127               # a sea-only terrain's sea-level cells: the sea half's top
        assert (k >= 128) == (want >= 128) and abs(k - want) <= 1, (z, k, want)
    ends = [int(np.argmin(np.abs(ol - np.asarray(cmap(v))[:3]).sum(axis=1))) for v in (0.0, 1.0)]
    assert ends == ([128, 255] if zmin >= 0.0 else [0, 127] if zmax <= 0.0 else [0, 255])


def _overview(tmp_path, monkeypatch, preset, g, i_grid, dims, k_interfaces=None):
    """The overview figure of `g` built at `preset` (its sizes as main() sets them, restored
    after the test), drawn at its own dpi."""
    import matplotlib.pyplot as plt
    figs = []
    orig = plt.Figure.savefig

    def _save(self, *a, **k):
        figs.append(self)
        return orig(self, *a, **k)
    monkeypatch.setattr(plt.Figure, "savefig", _save)
    for k in ("PRESET", "SZ_SUPTITLE", "SZ_META", "SZ_TITLE", "SZ_LABEL", "SZ_TICK", "SZ_LEGEND"):
        monkeypatch.setattr(PG, k, getattr(PG, k))
    monkeypatch.setattr(mpl, "rcParams", mpl.rcParams.copy())
    PG.setup_style(preset=preset)
    PG.build_overview(g, i_grid, *dims, 80, 1.02, None, str(tmp_path / "grid"),
                      k_interfaces=k_interfaces)
    fig = figs[-1]
    fig.canvas.draw()
    return fig


def _shown_ticklabels(ax, axis="y"):
    """The tick labels of `ax`'s `axis` drawn inside its view limits."""
    A = ax.yaxis if axis == "y" else ax.xaxis
    lo, hi = sorted(ax.get_ylim() if axis == "y" else ax.get_xlim())
    return [lb for v, lb in zip(A.get_majorticklocs(), A.get_ticklabels())
            if lo <= v <= hi and lb.get_text()]


def test_the_y_exaggeration_of_a_narrow_terrain_map():
    assert PG.y_exaggeration(2.0e6, 1.0e6) == 1.0           # at least Y_RATIO_MIN: to scale
    assert PG.y_exaggeration(2.0e6, 0.5e6) == 1.0
    assert PG.y_exaggeration(2.0e6, 8.0e3) == 100.0         # the g0 fixture: 125 wanted
    assert PG.y_exaggeration(2.0e6, 2.0e5) == 5.0           # 5 wanted
    assert PG.y_exaggeration(1.0e6, 1.5e5) == 2.0           # 3.33 wanted
    for lx, ly in ((2.0e6, 8.0e3), (3.0e5, 4.0e4), (1.0e7, 1.0e3)):
        r = PG.y_exaggeration(lx, ly) * ly / lx
        assert PG.Y_TARGET_RATIO / 5.0 < r <= PG.Y_TARGET_RATIO


@pytest.mark.parametrize("preset", ["screen", "double"])
def test_a_narrow_y_terrain_map_is_drawn_exaggerated_and_clear(tmp_path, monkeypatch, preset):
    """On a narrow-y terrain mesh of the g0 class (Lx 2 000 km, Ly 8 km, Ny 16) the terrain
    map's drawn box is y-exaggerated by y_exaggeration (100), its y label stating it, so the
    box is over 0.4 as tall as wide where equal aspect drew a sliver 0.004 tall; its shown y tick
    labels do not overprint, the panel letter stands clear of them, and the colour bar
    stands beside the drawn box at its height, clear of the last x tick label."""
    x = np.linspace(-1.0e6, 1.0e6, 401)
    y = np.linspace(-4.0e3, 4.0e3, 17)
    zb = 2900.0 * np.exp(-(x[None, :] / 6.0e4) ** 2) * np.ones((y.size, 1))
    g = {"x": x, "y": y, "z": _stretched(60, 500.0, 1.013, 30), "zb": zb}
    fig = _overview(tmp_path, monkeypatch, preset, g, 2, (400, 16, 60))
    ax = [a for a in fig.axes if a.get_title().startswith("Terrain surface")][0]
    box = ax.get_window_extent()
    (x0, x1), (y0, y1) = ax.get_xlim(), ax.get_ylim()          # km both (the cells' extent)
    assert box.height / box.width == pytest.approx(100.0 * (y1 - y0) / (x1 - x0), rel=0.01)
    assert box.height / box.width > 0.4
    assert "exaggerated" in ax.get_ylabel() and r"\times100" in ax.get_ylabel()
    labs = [lb.get_window_extent() for lb in _shown_ticklabels(ax)]
    assert 2 <= len(labs) <= PG.Y_TICKS + 1
    assert not any(a.overlaps(b) for i, a in enumerate(labs) for b in labs[i + 1:])
    letter = [t for t in ax.texts if re.fullmatch(r"\(?[a-z]\)?", t.get_text())][0]
    assert not any(letter.get_window_extent().overlaps(b) for b in labs)
    cax = ax.child_axes[0].get_window_extent()
    assert cax.y0 == pytest.approx(box.y0, abs=1.0) and cax.y1 == pytest.approx(box.y1, abs=1.0)
    xl = [lb.get_window_extent() for lb in _shown_ticklabels(ax, "x")]
    assert xl and max(b.x1 for b in xl) < cax.x0


def _separate(tmp_path, monkeypatch, preset, g, i_grid):
    """The figures build_separate saves for `g` at `preset` (sizes restored as _overview's)."""
    import matplotlib.pyplot as plt
    figs = []
    orig = plt.Figure.savefig

    def _save(self, *a, **k):
        figs.append(self)
        return orig(self, *a, **k)
    monkeypatch.setattr(plt.Figure, "savefig", _save)
    for k in ("PRESET", "SZ_SUPTITLE", "SZ_META", "SZ_TITLE", "SZ_LABEL", "SZ_TICK", "SZ_LEGEND"):
        monkeypatch.setattr(PG, k, getattr(PG, k))
    monkeypatch.setattr(mpl, "rcParams", mpl.rcParams.copy())
    PG.setup_style(preset=preset)
    PG.build_separate(g, i_grid, 80, 1.02, None, str(tmp_path / "grid"))
    for f in figs:
        f.canvas.draw()
    return figs


@pytest.mark.parametrize("form", ["overview", "separate"])
def test_a_letter_stands_clear_of_a_y_label_above_a_short_terrain_map(tmp_path, monkeypatch,
                                                                     form):
    """On a terrain mesh of the class of the committed verify mesh TBox128_ny8 (Lx 128 km,
    Ly 16 km drawn exaggerated x2, y-uniform terrain) at the screen preset the terrain map is
    shorter than its y label, whose upper end reaches above the frame into the letter's row
    (a planted precondition): the letter is moved left of the label and its tick labels
    (clear_letters), and on the separate panel, where the label stands at the figure's left
    edge, the left margin is widened so the moved letter stays inside the figure.  Withheld,
    the move leaves the letter on the label (by 2.8 pt on the overview), and the margin
    left the separate panel's letter 12 pt past the edge."""
    x = np.linspace(-6.4e4, 6.4e4, 65)
    y = np.linspace(-8.0e3, 8.0e3, 9)
    zb = 4000.0 * np.exp(-(x[None, :] / 2.5e4) ** 2) * np.ones((y.size, 1))
    g = {"x": x, "y": y, "z": np.linspace(0.0, 6.4e4, 33), "zb": zb}
    if form == "overview":
        figs = [_overview(tmp_path, monkeypatch, "screen", g, 2, (64, 8, 32))]
    else:
        figs = _separate(tmp_path, monkeypatch, "screen", g, 2)
    fig, ax = [(f, a) for f in figs for a in f.axes
               if a.get_title().startswith("Terrain surface")][0]
    assert r"\times2" in ax.get_ylabel()
    lab = ax.yaxis.label.get_window_extent()
    letter = [t for t in ax.texts if re.fullmatch(r"\(?[a-z]\)?", t.get_text())][0]
    bb = letter.get_window_extent()
    assert lab.y1 > ax.get_window_extent().y1 and lab.y1 > bb.y0     # the plant is live
    assert not bb.overlaps(lab)
    assert not any(bb.overlaps(b.get_window_extent()) for b in _shown_ticklabels(ax))
    assert bb.x0 >= 0.0 and bb.y1 <= fig.bbox.height


def test_a_letter_moves_clear_of_a_top_tick_label():
    """A y tick label at the frame's top edge reaches above it into the letter's row (planted:
    a 24 pt tick label, the plant checked live): clear_letters moves the letter left of the
    shown tick labels, inside the figure."""
    import matplotlib.pyplot as plt
    import plot_style as S
    fig, ax = plt.subplots(figsize=(4.0, 3.0))
    try:
        ax.set_ylim(0.0, 100.0)
        ax.set_yticks([0.0, 50.0, 100.0])
        ax.tick_params(axis="y", labelsize=24)
        fig.subplots_adjust(left=0.3)
        letter = S.panel_letters(ax, "screen")[0]
        fig.canvas.draw()
        top = max(_shown_ticklabels(ax), key=lambda lb: lb.get_window_extent().y1)
        assert letter.get_window_extent().overlaps(top.get_window_extent())
        PG.clear_letters(fig, [(ax, letter)])
        fig.canvas.draw()
        bb = letter.get_window_extent()
        assert not any(bb.overlaps(lb.get_window_extent()) for lb in _shown_ticklabels(ax))
        assert bb.x0 >= 0.0
    finally:
        plt.close(fig)


@pytest.mark.parametrize("preset", ["screen", "double"])
def test_the_stretching_legends_stand_off_the_data_and_the_limits(tmp_path, monkeypatch, preset):
    """On the zoned terrain mesh of the NZ2D class each stretching panel's legend stands in
    the band above every line it draws (the factors, the 2 % limits and the unit factor):
    no line's drawn path crosses the legend's box (legend_band).  The best placement of
    record put the box on the 2 % limit line of both panels."""
    from matplotlib.path import Path
    x = _stretched(1544, 500.0, 1.0197, 1200)
    z = _stretched(432, 500.0, 1.013, 240)
    zb = np.tile(800.0 * np.exp(-((x - x.mean()) / 8000.0) ** 2), (2, 1))
    g = {"x": x, "y": np.array([0.0, 1.0]), "z": z, "zb": zb}
    fig = _overview(tmp_path, monkeypatch, preset, g, 2, (1544, 1, 432), [286, 375, 403])
    read = 0
    for ax in fig.axes:
        if "index" not in ax.get_xlabel() or ax.get_legend() is None:
            continue
        read += 1
        lb = ax.get_legend().get_window_extent()
        for ln in ax.lines:
            xy = ln.get_transform().transform(np.column_stack([ln.get_xdata(), ln.get_ydata()]))
            assert not Path(xy).intersects_bbox(lb, filled=False), (ax.get_xlabel(), ln.get_label())
    assert read == 2


def test_a_uniform_mesh_subtitle_words_its_stride_by_an_ordinal():
    """The uniform-mesh panel states the lines it draws by the stride (#867): 'every line' at
    stride 1, never 'every 1-th', and an ordinal otherwise ('every 2nd line', 'every 3rd $z$
    line', 'every 11th'), one stride for both axes stated once."""
    import matplotlib.pyplot as plt
    assert [PG.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 101, 111, 112)] == \
        ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "23rd", "101st", "111th", "112th"]
    assert [PG.lines_drawn(1, 1), PG.lines_drawn(2, 2), PG.lines_drawn(2, 3), PG.lines_drawn(1, 11)] == \
        ["(every line)", "(every 2nd line)", "(every 2nd $x$ line, every 3rd $z$ line)",
         "(every $x$ line, every 11th $z$ line)"]
    PG.setup_style()

    def subtitle(nx, nz, max_lines):
        fig, ax = plt.subplots()
        try:
            g = {"x": np.linspace(0.0, 4.0e4, nx + 1), "y": np.array([0.0, 1.0]),
                 "z": np.linspace(0.0, 2.0e4, nz + 1), "zb": None}
            PG.draw_mesh_xz(ax, fig, g, 1, max_lines)
            return ax.get_title().split("\n")[1]
        finally:
            plt.close(fig)
    # every node line drawn: 'every line', the ordinal former's stride 1
    sub = subtitle(20, 10, 40)
    assert sub.endswith(" (every line)") and "-th" not in sub, sub
    # thinned: x by 2 and z by 3 at 40 lines
    sub = subtitle(80, 120, 40)
    assert sub.endswith(" (every 2nd $x$ line, every 3rd $z$ line)"), sub


def test_a_uniform_spacing_reads_one_value():
    """A spacing whose interval's ends print equal at the printed precision (%.4g) reads one
    value, 'dz = 2000 m', in the spacing panel's subtitle and the printed extent lines, even
    where the steps differ in their last bits; a stretched one reads the interval (#867)."""
    import matplotlib.pyplot as plt
    PG.setup_style()

    def subtitle(z):
        fig, ax = plt.subplots()
        try:
            PG.draw_dz_profile(ax, fig, {"x": np.linspace(0.0, 4.0e4, 21), "y": np.array([0.0, 1.0]),
                                         "z": z, "zb": None})
            return ax.get_title().split("\n")[1]
        finally:
            plt.close(fig)
    assert subtitle(np.linspace(0.0, 1.0e5, 51)) == r"$\Delta z = 2000\ \mathrm{m}$"
    z = np.linspace(0.0, 1.0e5, 49)                 # 2083.3 m, the steps an ulp apart
    assert np.ptp(np.diff(z)) > 0.0
    assert subtitle(z) == r"$\Delta z = 2083\ \mathrm{m}$"
    assert subtitle(_stretched(40, 500.0, 1.05, 10)) == r"$\Delta z \in [500,\ 2161]\ \mathrm{m}$"
    assert PG.spacing_text(np.diff(z), "dz") == "dz = 2083"
    assert PG.spacing_text(np.diff(z), "dz", "m") == "dz = 2083 m"
    assert PG.spacing_text(np.array([1000.0, 3000.0]), "dz") == "dz: 1000..3000"
    assert PG.spacing_ends(np.array([])) == () and PG.spacing_text([0.0], "dx") == "dx = 0"


def _mesh_file(path, header=True, nx=4, ny=1, nz=3):
    """A planted Cartesian grid.dat of nx, ny, nz cells: with its header record
    (grid_io.header_record()), without it, or with the record's Nx field unreadable."""
    import grid_io
    x = np.linspace(0.0, 400.0, nx + 1)
    y = np.linspace(0.0, 1.0, ny + 1)
    z = np.linspace(0.0, 300.0, nz + 1)
    rec = grid_io.header_record(nx, ny, nz)
    if header == "no-count":
        rec = rec.replace(b"Nx=%5d" % nx, b"Nx=   ab")
    grid_io.write_mesh(str(path), x, y, z, header=rec if header else b"")
    return str(path)


@pytest.mark.parametrize("header,flags,phrase", [
    (False, ["--nx", "4", "--ny", "1", "--nz", "3"],
     "no header record; every mesh grid_generation writes opens with one: rebuild the "
     "mesh from its grid.inp"),
    (False, [],
     "no header record; every mesh grid_generation writes opens with one: rebuild the "
     "mesh from its grid.inp"),
    ("no-count", ["--nx", "4", "--ny", "1", "--nz", "3"],
     "the header states no readable Nx, Ny, Nz: rebuild the mesh from its grid.inp"),
    (True, ["--nz", "4"], "--nz 4, but its header record states 3"),
], ids=["no-record-counts", "no-record", "no-count", "other-count"])
def test_a_mesh_the_reader_refuses_names_the_rebuild(tmp_path, capsys, header, flags,
                                                     phrase):
    """plot_grid.py reads grid.dat as the solver reads it (grid_io.read_mesh()): a file
    without the header record, or whose record states no readable counts, is refused
    with the rebuild as its remedy, never --nx/--ny/--nz, which the reader does not take
    in place of the header; a stated count that differs from the header's is refused."""
    path = _mesh_file(tmp_path / "grid.dat", header=header)
    with pytest.raises(SystemExit) as e:
        PG.main([path, "--i-grid", "1"] + flags)
    err = capsys.readouterr().err
    assert e.value.code == 1 and phrase in err, err
    assert "pass --nx" not in err, err


def test_a_mesh_with_its_header_is_read_with_or_without_the_counts(tmp_path):
    """The header's counts size the read; --nx/--ny/--nz equal to them are admitted."""
    path = _mesh_file(tmp_path / "grid.dat")
    import argparse
    args = argparse.Namespace(grid_dat=path, i_grid=1, endian="native", nx=4, ny=None,
                              nz=3)
    m = PG.read_mesh(args)
    assert (m.nx, m.ny, m.nz, m.header_len) == (4, 1, 3, 159)
    assert np.array_equal(m.x, np.linspace(0.0, 400.0, 5))
