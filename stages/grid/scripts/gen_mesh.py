#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gen_mesh.py  --  generate grid.inp from the grid choices.

The mesh analogue of case-setup's gen_deck.py: it turns a small "grid choices" spec
into a valid grid.inp, **elicits** any missing high-impact choice instead of guessing,
emits a clean deck (keyword in column 1; for a data-set terrain, the keyword block, ONE
blank line, then `data_path` last), and **self-validates** with the bundled checker
(`check_grid_inp.py`) -- refusing to write a deck it rejects. Field names and defaults
are those of grid_generation's key table (skill/warmx/reference/mesh-inp-parameters.md);
the validity rules are exactly those the checker enforces.

Spec (JSON) -- the grid choices:
  {
    "Nx": 512, "Ny": 1, "Nz": 384,            # cell counts (omitted from the deck where grid_generation computes one)
    "xL": 1.0e5, "yL": 250.0,                  # extent: two of x0, x1, xL; y likewise (required even for Ny=1)
    "z0": 0.0, "z1": 4.0e4,                    # vertical extent: two of z0, z1, zL, each written as given
    "i_grid": 1,                               # optional: 1 Cartesian, 2 terrain-following (a "terrain" block makes it 2)
    "z_stretch": {"method": "zone",            # optional stretching per axis; method = uniform|zone|two_zone|general
                  "dz0": 100.0,                #   zone: fine spacing dz0 in [z_trans1, z_trans2]
                                               #   (i_type_z 2 with a count: dz1, the spacing at z0);
                                               #   uniform: optional dz0 (no count: computed);
                                               #   general: one zone from dz1, dz2, i_sdz1 (computed count)
                  "z_trans1": 8.0e3, "z_trans2": 2.0e4, "sfz_max": 1.02},
    "forest": {"amr_bx": 16, "amr_bz": 8,      # optional: the patch forest the mesh must host; its
               "amr_max_level": 1,             #   tiling rules (check_decomp.py forest) refuse a mesh
               "k_interfaces": [288, 376, 400],  # no such forest can tile, naming the nearest
               "tree_lines": 1},               #   admissible Nx and rows
    "terrain": {                               # optional -> i_grid 2 and the topography section of grid.inp
        "i_topo": 1,                           # source of zb: 1 elevation data set (default), 2 Gaussian
        "lat_ref": -44.3765, "lon_ref": 170.0, # REQUIRED for the data set
        "i_dat_type": 0,                       # 0 GLOBE, +-1 SRTM/NASADEM, 2 custom
        "data_path": "${WARMX_TERRAIN_GLOBE}", # tile directory, or the site key that
                                               #   terrain_data.sh fill resolves in the staged
                                               #   deck (written last, after a blank line)
        "R_earth": 6367449.0,                  # optional; the sphere the solver deck's R_earth names (issue #295)
        "periodic_y": true,                    # INTENT: the run wraps y -> i_y_uniform 1
        "periodic_x": true,                    # INTENT: the run wraps x -> i_periodic_x 1
        "width_x": 9.0e4, "width_y": 9.0e4, "rot_coords": 0.0, "n_fit": 1, "z_edge": 0.0 }
  }

Every field of the spec is written into grid.inp or elicited: a stretching field the
selected method does not write, a custom-raster descriptor under an `i_dat_type` other
than 2, a top-level `R_earth` without an elevation data set, and an extent over-determined
by three keys that disagree are reported (exit 3) instead of dropped.  A count `N<a>` on
an axis grid_generation computes is the one exception: it is a record of the computed
count (held to the run deck by test_mesh_deck_regen.py), not written.  Under the
`general` method (one zone from `d<a>1`, `d<a>2`, `i_sd<a>1`) a count is elicited: on
one zone a given count builds uniform cells and reads none of them.

A Gaussian hill (`"i_topo": 2`) takes `gauss_height` (REQUIRED, the peak above z0),
`gauss_width_x`, `gauss_width_y` (standard deviations; 0 = uniform in that axis, not both
0; a strictly 2D mesh at Ny = 1 takes `gauss_width_y 0`) and `gauss_cent_x`,
`gauss_cent_y` (the centre, default 0); the shared chain keys (`n_filt_x`, `n_filt_y`,
`i_smooth_edge`, `n_edge_ring`, `n_edge_pass`, `i_periodic_x`, `i_periodic_y`) apply to
both sources; a data-set field (georeference, taper, `h_scale`, `i_y_uniform`,
`data_path`, ...) under the Gaussian source is refused, as the program refuses the key.

A terrain drape and a periodic lateral boundary are one choice (issues #379, #384).
On a periodic direction the two boundary NODE rows of the terrain are one row of the
lattice, and the solver integrates the geometry as written: it applies no correction
and carries no tolerance, so any difference between the two rows is refused at
start-up. A DEM draped over a y strip gives each y node row its own profile, so the
two boundary node rows z_b(:,1) and z_b(:,Ny+1) differ -- on the ALO vehicle at Ny=4
over a 2 km strip by up to 659 m -- and in x an edge taper that does not reach the
edge altitude leaves centimetres (the issue #7 residual). `terrain.periodic_y: true`
and `terrain.periodic_x: true` are the user-facing INTENTS ("this mesh serves a deck
that wraps y / x"); they resolve to the MECHANISMS `i_y_uniform 1`, which extrudes the
profile of the y node row nearest `y_ref` across every row, and `i_periodic_x 1`,
which sets the two boundary node columns to their mean, so the boundary rows coincide
by assignment in either direction. Each mechanism may also be given directly as
`terrain.i_y_uniform` / `terrain.i_periodic_x` (0 or 1) when the author wants the switch
itself; stating both with the intent true and the mechanism 0 is refused rather than
silently resolved.  A terrain draped in y on a periodic y takes the second y mechanism
`terrain.i_periodic_y: 1`, which sets the two boundary node rows to their mean and keeps
the interior rows' drape (a bitwise no-op where a saturating y taper already brings both
rows to `z_edge`); it satisfies `periodic_y: true` without the extrusion, and it is the
y mechanism of the Gaussian source (which has no extrusion). check_grid_inp.py REQUIRES
the matching key when a warmx.inp beside the mesh deck wraps that direction
(`iubc_y1`/`iubc_y2` = 5 at Ny > 1; `iubc_x1`/`iubc_x2` = 5), so a generated deck for
a wrapped deck is not written without it.

The Earth radius is one authority across the mesh and the run (issues #295, #299): the
degree-to-distance map the terrain is draped with and the solver's own plate-carree
sampling, solar zenith angle, Coriolis sphericity factor and Chapman grazing geometry
all read it.  When the case carries a deck `R_earth` -- give it as `terrain.R_earth`
(or as a top-level `R_earth`, which the terrain block overrides) -- it is written into
grid.inp so the two decks name one sphere; with no value given the line is omitted and
the grid_generation default 6367449.0 m applies (the WGS84 rectifying-sphere radius,
the value every WARM-X terrain mesh was draped with before the key existed).
check_grid_inp.py cross-checks the deck against a warmx.inp beside it.

Usage:  gen_mesh.py <spec.json> -o <run_dir>          # writes <run_dir>/grid.inp
        gen_mesh.py <spec.json>                       # prints grid.inp to stdout (no validation)
Exit:   0 = written & valid ; 3 = missing required grid choice (elicit) ; 1 = invalid ; 2 = usage/IO.
"""
import os, sys, json, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
CHECK = os.path.join(HERE, 'check_grid_inp.py')

#: the grid choices at the top level of a spec
TOP_FIELDS = {'Nx', 'Ny', 'Nz', 'xL', 'x0', 'x1', 'yL', 'y0', 'y1', 'zL', 'z0',
              'z1', 'i_grid', 'i_fac_x', 'i_fac_y', 'i_fac_z',
              'R_earth', 'x_stretch', 'y_stretch', 'z_stretch', 'forest',
              'terrain'}
#: the terrain fields of each source (the key table's classes T, D and G)
SHARED_FIELDS = {'i_topo', 'n_filt_x', 'n_filt_y', 'i_smooth_edge',
                 'n_edge_ring', 'n_edge_pass', 'i_periodic_x', 'i_periodic_y',
                 'periodic_x', 'periodic_y'}
DATASET_FIELDS = {'lat_ref', 'lon_ref', 'x_ref', 'y_ref', 'rot_coords', 'R_earth',
                  'n_fit', 'i_dat_type', 'n_arc', 'width_x', 'width_y', 'z_edge',
                  'h_scale', 'i_y_uniform', 'x_damp0', 'x_damp1', 'y_damp0',
                  'y_damp1', 'i_rot_vtk', 'n_geo_max', 'i_elev_0', 'lat_min_dat',
                  'lon_min_dat', 'delt_lon_dat', 'delt_lat_dat', 'Nx_dat',
                  'Ny_dat', 'data_path'}
GAUSS_FIELDS = {'gauss_height', 'gauss_width_x', 'gauss_width_y', 'gauss_cent_x',
                'gauss_cent_y'}
#: the descriptors of the custom raster, written under i_dat_type 2 only
RASTER_FIELDS = ('lat_min_dat', 'lon_min_dat', 'delt_lon_dat', 'delt_lat_dat',
                 'Nx_dat', 'Ny_dat')
#: the fields of an <ax>_stretch block that each method writes
STRETCH_FIELDS = {
    'uniform': lambda ax: {'d%s0' % ax},
    'zone': lambda ax: {'d%s0' % ax, '%s_trans1' % ax, '%s_trans2' % ax,
                        'sf%s_max' % ax, 'i_type_%s' % ax, 'd%s1' % ax},
    'two_zone': lambda ax: {'%s_trans%d' % (ax, i) for i in range(1, 5)}
    | {'d%s2' % ax, 'd%s4' % ax, 'sf%s_max' % ax},
    'general': lambda ax: {'d%s1' % ax, 'd%s2' % ax, 'i_sd%s1' % ax},
}


def count_computed(spec, ax):
    """True when grid_generation computes N<ax> for the spec, so the deck
    omits it: the count dispatch (grid_cartesian.f count_dispatch block)
    branches on the presence of N<ax> alone, and this generator omits it
    where the program forbids a count (sf<ax>_max on a zone, two refined
    zones), where a count would discard the stretching (method general:
    on one zone a given count builds uniform cells,
    grid_cartesian.f gcrt_d0(), outline_n()), and for a uniform axis
    stated by d<ax>0 alone (grid_cartesian.f gcrt_d0())."""
    st = spec.get('%s_stretch' % ax) or {}
    m = st.get('method', 'uniform')
    return (m in ('two_zone', 'general')
            or (m == 'zone' and ('sf%s_max' % ax) in st)
            or (m == 'uniform' and ('d%s0' % ax) in st and 'N' + ax not in spec))


def fmt(v):
    """Render a value as a clean mesh-deck token."""
    if isinstance(v, bool):
        return str(int(v))
    if isinstance(v, float):
        # repr() is the shortest decimal that reads back as the same
        # binary64, so every value survives the round trip through the
        # mesh deck (a '%g' rendering keeps six significant digits and
        # would turn 6367449.0 into 6367450.0).
        return repr(v)
    return str(v)


def _line(kw, v, comment):
    return '%-12s %-12s %s' % (kw, fmt(v), comment)


# ---------------------------------------------------------------------------
# the box (every class)
# ---------------------------------------------------------------------------
def build_box(spec):
    """Return (lines, elicit). elicit = required grid choices that are missing."""
    elicit, lines = [], []
    w = lines.append

    # --- cell counts: Nx/Ny/Nz, OMITTED when grid_generation computes the count
    # (count_computed(); sf*_max is only the stretch ceiling, default 1.02 --
    # issue #195).  A derived-count deck without sf*_max (d{ax}0 +
    # {ax}_trans1/2 alone) is also legal input but is not a form this
    # generator produces. ---
    sts = {ax: (spec.get('%s_stretch' % ax) or {}) for ax in 'xyz'}
    for ax in 'xyz':
        N, st = 'N' + ax, sts[ax]
        if st.get('method') == 'general' and N in spec:
            elicit.append('%s with %s_stretch method=general: on one zone a given '
                          'count builds %s uniform cells and reads none of the '
                          'stated spacings and direction (grid_cartesian.f '
                          'gcrt_d0(), outline_n()); omit %s and grid_generation '
                          'computes it from them' % (N, ax, N, N))
        elif count_computed(spec, ax):
            pass                                       # N omitted -> computed
        elif N in spec:
            w(_line(N, spec[N], 'Number of points in %s' % ax))
        else:
            elicit.append('%s (point count in %s)' % (N, ax))

    # --- divisibility factor for a COMPUTED count ---
    for ax in 'xyz':
        key = 'i_fac_%s' % ax
        if key in spec:
            w(_line(key, spec[key], 'force a COMPUTED N%s divisible by this (MPI-friendly)' % ax))

    # --- extents: two of <a>0, <a>1, <a>L, written as the choices give them
    # (grid_cartesian.f x_extent block: <a>L alone centres the axis on zero, so
    # a stated bound is never dropped); yL is required even for Ny=1 ---
    def extent(ax, comments):
        keys = (ax + '0', ax + '1', ax + 'L')
        given = [k for k in keys if k in spec]
        lo, hi, L = keys
        if not (L in spec or (lo in spec and hi in spec)):
            elicit.append('%s extent (%s, or two of %s, %s, %s)' % (ax, L, lo, hi, L))
            return
        if len(given) == 3:
            try:
                a, b, c = (float(spec[k]) for k in keys)
            except (TypeError, ValueError):
                a, b, c = 0.0, 0.0, 0.0
            if abs(c - (b - a)) > 1.0e-10 * max(abs(c), abs(b - a)):
                elicit.append('%s extent over-determined: %s - %s = %r but %s = %r '
                              '(give two of %s, %s, %s)'
                              % (ax, hi, lo, b - a, L, c, lo, hi, L))
                return
        for k, c in zip(keys, comments):
            if k in spec:
                w(_line(k, spec[k], c))
    extent('x', ('Minimum x coordinate', 'Maximum x coordinate', 'x box size'))
    extent('y', ('Minimum y coordinate', 'Maximum y coordinate', 'y box size'))
    extent('z', ('Altitude for bottom of domain', 'Altitude for top of domain',
                 'Vertical box size'))

    # --- stretching ---
    for ax in 'xyz':
        st = sts[ax]
        m = st.get('method', 'uniform')
        if m in STRETCH_FIELDS:
            for k in sorted(st):
                if k != 'method' and k not in STRETCH_FIELDS[m](ax):
                    elicit.append('%s_stretch.%s is not written for method=%s '
                                  '(drop it, or choose the method that writes it)'
                                  % (ax, k, m))
        if m == 'uniform':
            # d{ax}0: the spacing of the one zone; with N{ax} too, d{ax}0*N{ax}
            # must be the extent (grid_cartesian.f gcrt_d0(), the checker)
            if 'd%s0' % ax in st:
                w(_line('d%s0' % ax, st['d%s0' % ax], 'uniform %s spacing' % ax))
            continue
        sfmax = 'sf%s_max' % ax
        if m == 'zone':                                 # refined zone: fine dN0 over [trans1, trans2]
            need = ['d%s0' % ax, '%s_trans1' % ax, '%s_trans2' % ax]
            miss = [k for k in need if k not in st]
            it2 = st.get('i_type_%s' % ax) == 2
            if it2 and 'd%s1' % ax not in st:
                miss.append('d%s1' % ax)
            if miss:
                elicit.append('%s_stretch needs %s (method=zone)' % (ax, ', '.join(miss)))
            elif 'd%s1' % ax in st and not it2:
                elicit.append('%s_stretch.d%s1 is the start spacing of i_type_%s 2 '
                              '(drop it, or state i_type_%s 2)' % (ax, ax, ax, ax))
            elif it2 and sfmax in st:
                elicit.append('%s_stretch: i_type_%s 2 shapes a given count; with '
                              '%s the count is computed and d%s1 would be the end '
                              'spacing of zone 1 (drop %s, or i_type_%s 2 and d%s1)'
                              % (ax, ax, sfmax, ax, sfmax, ax, ax))
            else:
                # i_type_* is REQUIRED whenever a refined zone and a count are
                # present ("Required input i_type_z is missing").
                w(_line('i_type_%s' % ax, st.get('i_type_%s' % ax, 1),
                        'stretch type (0=match rates, 1=match spacings, '
                        '2=start spacing d%s1)' % ax))
                w(_line('d%s0' % ax, st['d%s0' % ax], 'fine spacing in the refined %s zone' % ax))
                if it2:
                    w(_line('d%s1' % ax, st['d%s1' % ax],
                            'start spacing at %s0 (i_type_%s 2)' % (ax, ax)))
                w(_line('%s_trans1' % ax, st['%s_trans1' % ax], 'refined-zone lower limit'))
                w(_line('%s_trans2' % ax, st['%s_trans2' % ax], 'refined-zone upper limit'))
                # sf*_max => the count is omitted above and the program
                # COMPUTES it (all three axes -- issue #195); never paired
                # with N{ax} ("you can only specify one of sf{ax}_max and N{ax}").
                if sfmax in st:
                    w(_line(sfmax, st[sfmax], 'max stretch ratio (2%% rule); grid_generation computes N%s' % ax))
        elif m == 'two_zone':
            # zero-width end-stretches (z_trans1 == z0 / z_trans4 == z1) build
            # cleanly.  An over-tight i_fac_z/zone layout can still violate the
            # 2% rule, so ALWAYS build + check (parse_stretching.py: sf <= 1.02).
            # A hand-authored 3-zone general deck (uniform->expand->uniform:
            # z_trans1/z_trans2 + dz1..dz4 + i_sdz = 0,1,0) is the alternative
            # for a fine-low/coarse-high axis (method=general emits no z_trans).
            need = ['%s_trans1' % ax, '%s_trans2' % ax, '%s_trans3' % ax, '%s_trans4' % ax,
                    'd%s2' % ax, 'd%s4' % ax]
            miss = [k for k in need if k not in st]
            if miss:
                elicit.append('%s_stretch two_zone needs %s (and N%s omitted)' % (ax, ', '.join(miss), ax))
            else:
                for k in need:
                    w(_line(k, st[k], 'two-zone refinement'))
                w(_line(sfmax, st.get(sfmax, 1.02), 'max stretch ratio (2% rule)'))
        elif m == 'general':
            # one zone of a computed count from its end spacings and its
            # direction (grid_cartesian.f outline_s()), passed through verbatim;
            # no transition is written, so no other zone exists to read a
            # d{ax}3.. or an i_sd{ax}2.., and sf{ax}_max (refused without a
            # transition: grid_cartesian.f stretch_trans block) keeps its
            # default 1.02
            present = [k for k in ('d%s1' % ax, 'd%s2' % ax, 'i_sd%s1' % ax)
                       if k in st]
            if not present:
                elicit.append('%s_stretch method=general needs some of d%s1, '
                              'd%s2, i_sd%s1' % (ax, ax, ax, ax))
            else:
                for k in present:
                    w(_line(k, st[k], 'general-zone %s' % ('spacing' if k[0] == 'd' else 'stretch dir')))
        else:
            elicit.append("%s_stretch.method '%s' unknown (uniform|zone|two_zone|general)" % (ax, m))
    return lines, elicit


# ---------------------------------------------------------------------------
# the topography section (i_grid 2)
# ---------------------------------------------------------------------------
def build_topography(t, ny):
    """Return (lines, tail, elicit): the keyword lines of the topography section
    and the lines after the blank line that ends the keyword block."""
    elicit, lines, tail = [], [], []
    w = lines.append
    try:
        i_topo = int(t.get('i_topo', 1))
    except (TypeError, ValueError):
        i_topo = None
    if i_topo not in (1, 2):
        return [], [], ['terrain.i_topo=%s invalid (1 elevation data set, 2 Gaussian)'
                        % t.get('i_topo')]
    own, other, other_name = ((DATASET_FIELDS, GAUSS_FIELDS, 'the Gaussian source (i_topo 2)')
                              if i_topo == 1 else
                              (GAUSS_FIELDS, DATASET_FIELDS, 'the elevation data set (i_topo 1)'))
    for k in sorted(t):
        if k in other:
            elicit.append('terrain.%s belongs to %s, which this terrain block does not '
                          'select (grid_generation refuses the key)' % (k, other_name))
        elif k not in own and k not in SHARED_FIELDS:
            elicit.append('terrain.%s names no grid choice (see mesh-inp-parameters.md)' % k)

    w(_line('i_grid', 2, 'terrain-following lower boundary zb(i,j) (1 = Cartesian)'))
    if i_topo == 1:
        w('# --- topography (i_grid 2): an elevation data set (i_topo 1, the default) ---')
        _dataset(t, w, elicit)
    else:
        w('# --- topography (i_grid 2): a Gaussian source (i_topo 2) ---')
        w(_line('i_topo', 2, 'source of zb: 2 Gaussian (1 = elevation data set)'))
        _gauss(t, w, elicit, ny)
    _chain(t, w, elicit, i_topo)
    if i_topo == 1:
        _dataset_tail(t, w, elicit)
        # data_path LAST, after ONE blank line, at column 1
        dp = t.get('data_path')
        if dp:
            tail.append('data_path %s' % dp)
    return lines, tail, elicit


def _dataset(t, w, elicit):
    for r in ('lat_ref', 'lon_ref'):
        if r not in t:
            elicit.append('terrain.%s (required)' % r)
    if 'lon_ref' in t:
        w(_line('lon_ref', t['lon_ref'], 'longitude of domain center'))
    if 'lat_ref' in t:
        w(_line('lat_ref', t['lat_ref'], 'latitude of domain center'))
    if 'rot_coords' in t:
        w(_line('rot_coords', t['rot_coords'], 'rotation angle for x-y mesh'))
    for k in ('x_ref', 'y_ref'):
        if k in t:
            w(_line(k, t[k], 'x/y coordinate placed at (lon_ref, lat_ref)'))
    # R_earth (issues #295, #299): the mesh deck and the solver deck name
    # one sphere, so the case's deck value is written here when it carries
    # one.  With nothing given the line is omitted and grid_generation's own
    # default (6367449.0 m) applies -- never a guessed radius.
    if t.get('R_earth') is not None:
        w('%-12s %-12s %s' % ('R_earth', fmt(t['R_earth']),
                              'Earth radius of the degree-to-distance map '
                              '[m]; the sphere the deck R_earth names'))
    idt = int(t.get('i_dat_type', 0))
    nfit = int(t.get('n_fit', 1))
    if nfit > 1 and abs(idt) == 1:
        elicit.append('terrain.n_fit>1 with NASADEM/SRTM (i_dat_type=%d) needs '
                      'grid_generation -f; this generator writes n_fit 1 for tile '
                      'products' % idt)
    w(_line('n_fit', nfit, 'interpolation order 1/2/3'))
    w(_line('i_dat_type', idt, '0 GLOBE, 1 NASADEM, 2 custom'))
    if 'n_arc' in t:
        w(_line('n_arc', t['n_arc'], 'SRTM arc-seconds (1 or 3)'))
    if 'width_x' in t:
        w(_line('width_x', t['width_x'], 'terrain damping width in x'))
    if 'width_y' in t:
        w(_line('width_y', t['width_y'], 'terrain damping width in y'))
    if 'z_edge' in t:
        w(_line('z_edge', t['z_edge'], 'altitude to set terrain at damped edges'))
    # h_scale (issue #418): the draped terrain scaled about z_edge before the
    # smoothing/extrusion/wrap passes -- the forcing-amplitude ladder of a
    # mountain-wave case.  Default 1.0; emitted only when stated.
    if 'h_scale' in t:
        hs = float(t['h_scale'])
        if hs <= 0.0:
            elicit.append('terrain.h_scale=%s invalid (must be > 0)' % t['h_scale'])
        w(_line('h_scale', hs, 'terrain height scale factor about z_edge'))


def _gauss(t, w, elicit, ny):
    if 'gauss_height' not in t:
        elicit.append('terrain.gauss_height (required for i_topo=2: the peak above z0)')
    else:
        if float(t['gauss_height']) < 0.0:
            elicit.append('terrain.gauss_height=%s invalid (must be >= 0)' % t['gauss_height'])
        w(_line('gauss_height', t['gauss_height'], 'peak of the Gaussian above z0'))
    wx, wy = float(t.get('gauss_width_x', 0.0)), float(t.get('gauss_width_y', 0.0))
    if wx < 0.0 or wy < 0.0 or (wx == 0.0 and wy == 0.0):
        elicit.append('terrain.gauss_width_x and terrain.gauss_width_y must be >= 0 and '
                      'not both 0 (0 = uniform in that axis)')
    if ny == 1 and wy != 0.0:
        elicit.append('terrain.gauss_width_y=%s on a strictly 2D mesh (Ny = 1): give 0'
                      % t['gauss_width_y'])
    for k, c in (('gauss_width_x', 'standard deviation in x (0 = uniform in x)'),
                 ('gauss_width_y', 'standard deviation in y (0 = uniform in y)'),
                 ('gauss_cent_x', 'x of the centre'), ('gauss_cent_y', 'y of the centre')):
        if k in t:
            w(_line(k, t[k], c))


def _chain(t, w, elicit, i_topo):
    for k in ('n_filt_x', 'n_filt_y'):
        if k in t:
            w(_line(k, t[k], 'terrain smoothing passes (recommended for NASADEM)'))
    if 'i_smooth_edge' in t:
        w(_line('i_smooth_edge', t['i_smooth_edge'], 'smooth the perimeter rings'))
    for k, c in (('n_edge_ring', 'perimeter rings smoothed'),
                 ('n_edge_pass', 'perimeter smoothing passes')):
        if k in t:
            w(_line(k, t[k], c))
    # Periodic y (issue #379).  INTENT `periodic_y` -> MECHANISM `i_y_uniform`
    # (the data set's extrusion) or `i_periodic_y` (the boundary-row mean, the
    # only y mechanism of the Gaussian source).  Given both, they must agree --
    # a stated `i_y_uniform 0` under `periodic_y: true` is a contradiction the
    # generator refuses instead of resolving.
    y_uni = t.get('i_y_uniform') if i_topo == 1 else None
    y_per = t.get('i_periodic_y')
    if y_per is not None and int(y_per) not in (0, 1):
        elicit.append('terrain.i_periodic_y=%s invalid (0 leave the boundary '
                      'rows as draped, 1 set them to their mean)' % y_per)
    if t.get('periodic_y') and not (y_per is not None and int(y_per) == 1):
        if i_topo == 2:
            if y_per is not None:
                elicit.append('terrain.periodic_y=true contradicts terrain.i_periodic_y=%s '
                              '(a wrapped y needs i_periodic_y 1; drop one)' % y_per)
            y_per = 1
        else:
            if y_uni is not None and int(y_uni) != 1:
                elicit.append('terrain.periodic_y=true contradicts terrain.i_y_uniform=%s '
                              '(a wrapped y needs the extrusion or i_periodic_y 1; drop one)'
                              % y_uni)
            y_uni = 1
    if y_uni is not None:
        if int(y_uni) not in (0, 1):
            elicit.append('terrain.i_y_uniform=%s invalid (0 drape every y row, '
                          '1 extrude the row nearest y_ref)' % y_uni)
        else:
            w(_line('i_y_uniform', int(y_uni),
                    'extrude the y row nearest y_ref (periodic y needs it)'))
    if y_per is not None and int(y_per) in (0, 1):
        w(_line('i_periodic_y', int(y_per),
                'one node row at the y wrap (periodic y, drape kept)'))
    # Periodic x (issues #379, #384).  INTENT `periodic_x` -> MECHANISM
    # `i_periodic_x`: the two boundary node columns are set to their mean at
    # generation, so the written mesh is periodic in x by construction, which
    # is what the solver requires -- it refuses any residual on a wrapped
    # direction.  Given both, they must agree, as for y.
    x_per = t.get('i_periodic_x')
    if t.get('periodic_x'):
        if x_per is not None and int(x_per) != 1:
            elicit.append('terrain.periodic_x=true contradicts terrain.i_periodic_x=%s '
                          '(a wrapped x needs one boundary node column; drop one)' % x_per)
        x_per = 1
    if x_per is not None:
        if int(x_per) not in (0, 1):
            elicit.append('terrain.i_periodic_x=%s invalid (0 leave the boundary '
                          'columns as draped, 1 set them to their mean)' % x_per)
        else:
            w(_line('i_periodic_x', int(x_per),
                    'one node column at the x wrap (periodic x)'))


def _dataset_tail(t, w, elicit):
    for k in ('x_damp0', 'x_damp1', 'y_damp0', 'y_damp1'):
        if k in t:
            w(_line(k, t[k], 'edge-damping start position'))
    if 'i_rot_vtk' in t:
        w(_line('i_rot_vtk', t['i_rot_vtk'], '0 local / 1 global coords for the geo previews (-v)'))
    for k, c in (('n_geo_max', 'geo-preview sub-sampling (-v)'),
                 ('i_elev_0', 'zero-elevation tile handling')):
        if k in t:
            w(_line(k, t[k], c))
    if int(t.get('i_dat_type', 0)) == 2:                # custom data needs the grid descriptors
        for c in RASTER_FIELDS:
            if c not in t:
                elicit.append('terrain.%s (required for i_dat_type=2 custom data)' % c)
            else:
                w(_line(c, t[c], 'custom-data grid descriptor'))
    else:
        for c in RASTER_FIELDS:
            if c in t:
                elicit.append('terrain.%s is a descriptor of the custom raster and is '
                              'written under i_dat_type 2 only (i_dat_type is %s)'
                              % (c, t.get('i_dat_type', 0)))


def build_deck(spec):
    """Return (lines, elicit): the whole grid.inp, or the missing choices."""
    elicit = ['%s names no grid choice (see mesh-inp-parameters.md)' % k
              for k in sorted(spec) if k not in TOP_FIELDS]
    terrain = spec.get('terrain')
    ig = spec.get('i_grid')
    if ig is not None:
        if int(ig) not in (1, 2):
            elicit.append('i_grid=%s invalid (1 Cartesian, 2 terrain-following)' % ig)
        elif int(ig) == 2 and not terrain:
            elicit.append("i_grid=2 needs a 'terrain' block (the source of the lower boundary)")
        elif int(ig) == 1 and terrain:
            elicit.append("i_grid=1 contradicts the 'terrain' block (a terrain makes "
                          "it i_grid 2; drop one)")
    lines = ['# grid.inp -- generated by gen_mesh.py from the grid choices.',
             '# keyword in column 1, value in column 2; "#" comments only at column 1.']
    box, e = build_box(spec)
    lines += box
    elicit += e
    tail = []
    if spec.get('R_earth') is not None and not (
            terrain and terrain.get('i_topo', 1) in (1, '1')):
        elicit.append('R_earth is written for an elevation data set only (a terrain '
                      'block with i_topo 1); this spec selects none')
    if terrain:
        # a top-level R_earth (the case's deck value) reaches the data set
        # too; an explicit terrain.R_earth wins
        if 'R_earth' not in terrain and spec.get('R_earth') is not None \
                and terrain.get('i_topo', 1) in (1, '1'):
            terrain = dict(terrain)
            terrain['R_earth'] = spec['R_earth']
        ny = spec.get('Ny')
        top, tail, e = build_topography(terrain, ny)
        lines += top
        elicit += e
    if tail:
        lines += [''] + tail
    return lines, elicit


def _validate(path):
    # stdout=/stderr= rather than capture_output= -- the cluster's bare
    # python 3.6 predates the 3.7 keyword (this script's contract is
    # pure-stdlib any-python3, scripts/README.md).
    r = subprocess.run(['python3', CHECK, path],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True)
    fails = [ln for ln in r.stdout.splitlines() if 'ERROR' in ln]
    return r.returncode == 0, fails


def _decomp_advisory(spec):
    """Issue #97: a COMPUTED Ny on a zoned deck can land factor-poor.

    i_fac_y only forces divisibility by the factor; if the resulting
    top-zone count Ny/2^n_interfaces is prime/factor-poor, the runtime
    silently strands on n_pencil_y=1 (set_pencil_dims.f). Steer the author
    to the decomposition report BEFORE the count is frozen into warmx.inp.
    """
    if not count_computed(spec, 'y'):
        return
    sys.stderr.write(
        'note: Ny is COMPUTED by grid_generation. If this deck will use zonal\n'
        '      refinement (k_interface) with Ny>1, check the computed count\n'
        '      before freezing it into warmx.inp -- i_fac_y alone cannot\n'
        '      prevent a factor-poor top-zone count that strands the run on\n'
        '      n_pencil_y=1:\n'
        '        python3 check_decomp.py zones --ny <computed Ny> \\\n'
        '            --k-interfaces K1,K2,... --nz <Nz> --np <ranks>\n')


def _forest_check(spec):
    """The patch forest's tiling rules on a mesh meant for a forest: the grid
    choices carry an optional block
        "forest": {"amr_bx": 16, "amr_bz": 8, "amr_max_level": 1,
                   "k_interfaces": [288, 376, 400], "tree_lines": 1}
    (tree_lines 1 when the deck arms i_dycore 1, i_ionosphere >= 1 or
    i_ovmix 1).  Returns the failing rules as messages naming the nearest
    admissible Nx, interface rows or amr_bx (check_decomp.py forest), [] when
    the mesh hosts that forest or no block is given; a computed Nx or Nz is
    named and left to check_decomp.py on the count grid_generation prints."""
    fo = spec.get('forest')
    if not fo:
        return []
    nx, nz = spec.get('Nx'), spec.get('Nz')
    if not isinstance(nx, int) or not isinstance(nz, int):
        sys.stderr.write('note: the forest block names a patch forest, but Nx '
                         'or Nz is computed by grid_generation: check the '
                         'computed counts with check_decomp.py forest before '
                         'freezing them into warmx.inp\n')
        return []
    sys.path.insert(0, HERE)
    import check_decomp
    rows = check_decomp.forest_tiling(
        nx, nz, list(fo.get('k_interfaces') or []), int(fo.get('amr_bx', 16)),
        int(fo.get('amr_bz', 0) or 0), int(fo.get('amr_max_level', 2)),
        bool(fo.get('tree_lines', 0)), int(spec.get('Ny', 1) or 1))
    return ['%s: %s' % (rule, detail) for ok, rule, detail in rows if not ok]


def main():
    out, args, argv = None, [], sys.argv[1:]
    i = 0
    while i < len(argv):
        if argv[i] in ('-o', '--out'):
            out = argv[i + 1] if i + 1 < len(argv) else None
            i += 2
            continue
        args.append(argv[i]); i += 1
    if len(args) != 1:
        sys.stderr.write(__doc__)
        return 2
    try:
        spec = json.load(open(args[0]))
    except (OSError, ValueError) as e:
        sys.stderr.write('gen_mesh: cannot read spec %s: %s\n' % (args[0], e))
        return 2

    lines, elicit = build_deck(spec)
    if elicit:
        sys.stderr.write('STOP: %d grid choice(s) must be supplied (never guessed):\n' % len(elicit))
        for e in elicit:
            sys.stderr.write('  - %s\n' % e)
        return 3

    forest = _forest_check(spec)
    if forest:
        sys.stderr.write('ERROR: this mesh cannot host the patch forest the '
                         'forest block names (check_inputs.f, the i_amr block;'
                         ' not written):\n')
        for f in forest:
            sys.stderr.write('  %s\n' % f)
        return 1

    if not out:
        sys.stdout.write('\n'.join(lines) + '\n')
        _decomp_advisory(spec)
        return 0

    run_dir = out if os.path.isdir(out) else os.path.dirname(os.path.abspath(out)) or '.'
    os.makedirs(run_dir, exist_ok=True)
    path = os.path.join(run_dir, 'grid.inp')
    # validate beside the run deck (the checker reads a warmx.inp there), keep if clean
    tmp = os.path.join(run_dir, '.grid.inp.tmp')
    open(tmp, 'w').write('\n'.join(lines) + '\n')
    ok, fails = _validate(tmp)
    if not ok:
        os.remove(tmp)
        sys.stderr.write('ERROR: generated grid.inp failed validation (not written):\n')
        for f in fails:
            sys.stderr.write('  %s\n' % f.strip())
        return 1
    os.replace(tmp, path)
    sys.stderr.write('wrote %s\n' % path)
    _decomp_advisory(spec)
    return 0


if __name__ == '__main__':
    sys.exit(main())
