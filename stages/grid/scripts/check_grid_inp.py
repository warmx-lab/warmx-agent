#!/usr/bin/env python3
"""Validate a grid.inp deck against the mechanical rules of grid_generation (no physics).

grid.inp is the one input of grid_generation: a `key value [comment]` keyword block read
by the solver's parser (param_reader.f read_params()), ended by the first blank line,
then optionally one `data_path <dir>` line.  The checker reads the deck with the same
rules as the program (its text prescan, grid_keys.f gkey_prescan(), then the parser) and
reports the program's refusals that the deck text decides (listed below), the rules that
make the mesh differ from the deck's apparent intent, and the cross-deck rules against
the solver deck -- it does NOT judge physics (resolution, where to refine, the
georeference) and never invents values.

Not mirrored (each needs the built axis or the elevation data, so only the program
decides it): `x_ref` and `y_ref` inside the built box (grid_topography.f gtop_georef()
compares them with the end nodes of the built axes); the outcome of the stretch
solves of a computed count, by rule: a refusal that needs the whole count a
stretched zone's solve computes is the program's -- a zone that no count lets grow
or shrink from its spacing within `sf<a>_max` (grid_cartesian.f seg_rate()), a
zone between two end spacings whose count, rounded from its real count, reverses
its direction (grid_cartesian.f seg_ends()), an `i_fac_<a>` adjustment that
empties a zone or reverses it (grid_cartesian.f outline_s()), and any rule on a
zone whose end spacing the solve of the zone before it sets; the coverage and
reading of the elevation tiles or terrain.dat; `waypoints.inp`.
Not mirrored either, though the program refuses it: an `n_edge_ring` above the ring
bound of a computed count (grid_topography.f gtop_build()); a count of a zone or
region above 999999, the largest count grid.dat stores
(grid_cartesian.f zone_count()), and an axis whose zone counts sum above it or
whose `i_fac_<a>` rounding takes it above (grid_cartesian.f outline_s()); an
integer key whose value truncated toward zero lies outside -2147483648 ..
2147483647 (grid_keys.f gkey_i()); an array sized by a product of counts that
the memory of the host cannot hold (grid_keys.f gkey_alloc_check()); the command
line (the
deck is judged as run with no argument: an unknown argument, and `-o`, `-f`, `-g`
outside an elevation data set or `-g` without `-v`, are the program's to refuse).
A PASS does not cover them.
The value grammar differs from the list-directed read in one form: a repeat count
`r*c` (read as c) is refused here.

The deck (grid_generation.f, grid_cartesian.f, grid_topography.f; key table in
skill/warmx/reference/mesh-inp-parameters.md):
  * Text: the file ends with a newline; no line is longer than 1024 characters; a `#`
    in byte 1 is a comment (a `#` after a blank is a token); the first line that is
    empty or holds only space, tab, comma or CR ends the keyword block; `key = value`
    is refused; after the block only `#` lines, blank lines and at most one
    `data_path <one path>` line are admitted (a path of at most 512 characters with
    its trailing /).  A path holding `$` is a site key that `terrain_data.sh fill`
    resolves in the staged copy: reported PENDING here, refused by the program.
  * Keys: a key of no class of the table is refused (the program's unknown-key
    refusal), as is a first token longer than 18 characters; a matched key with no
    value is refused; a value token outside the Fortran real grammar terminates the
    run (an unguarded list-directed read); the magnitude suffix c/k/m is LOWERCASE;
    a key given twice is a WARN (the program keeps the last record, silently); a
    value other than 0 is of a magnitude within 2**-255 .. 2**255, NaN and Infinity
    outside (grid_keys.f gkey_read()); the program stops there, so the box and
    topography rules are not judged on such a deck, and an axis whose spacing is not
    above 0 is not judged past that refusal.
  * Class (grid_keys.f gkey_check_class()): `i_grid` 1 (Cartesian, default) or 2
    (terrain-following); under `i_grid 2`, `i_topo` 1 (elevation data set, default)
    or 2 (Gaussian); `i_coord` 0 (planar, default) or 1 (the deep spherical shell),
    the shell only with `i_grid 1`, and under it `i_pole` 1, 2 or 3 (default 1)
    (grid_generation.f, the coordinate block).  A key of a class or source the deck
    does not select is an ERROR -- the program refuses it: a topography key under
    `i_grid 1`, a data-set key under `i_topo 2`, a Gaussian key under `i_topo 1`, a
    georeference key (`lat_ref`, `lon_ref`, `x_ref`, `y_ref`, `rot_coords`,
    `R_earth`) under neither the data set nor the shell, `i_pole` under `i_coord
    0`, `pole_colat` and `pole_lon` outside `i_coord 1, i_pole 3`, `data_path`
    outside `i_grid 2, i_topo 1`.
  * Shell (`i_coord 1`; grid_generation.f ggen_shell_frame(), ggen_shell_nodes(),
    the frame rules of coord_geometry.f cg_frame_set()): `lat_ref`, `lon_ref` and
    `R_earth` required (no radius default on the shell), `pole_colat` and
    `pole_lon` at `i_pole 3`; `R_earth` positive; `lat_ref` in [-90, 90];
    `rot_coords` 0 at `i_pole` 1 and 3, `|rot_coords| <= 45` at `i_pole 2`;
    `pole_colat` in [0, 180] and `pole_lon` in [0, 360); the reference point off
    the poles of its frame.  On the stated extents (the end nodes of the built
    axes, which the program tests node by node): the lowest node at a positive
    radius `R_earth + z0`; every y node at a frame latitude of magnitude below 90
    degrees; every x node within the wrap interval, `|x - x_ref| / (R_earth
    cos(phi'_C)) < 180` degrees of frame longitude.  An extent within the rounding
    of one of these bounds is the program's to decide.  The solver refuses a shell
    mesh until the shell kernels of issue #779 land (INFO).
  * Box (the rules of grid_cartesian.f, all three axes alike, issue #195): a count is
    COMPUTED if and only if `N<a>` is absent (grid_cartesian.f count_dispatch block);
    `sf<a>_max` is only the stretch ceiling, default 1.02
    (grid_cartesian.f sf_max block), and above 1
    (grid_cartesian.f gcrt_rate_range()).  Refused: a count with `sf<a>_max`
    (grid_cartesian.f count_or_stretch block), a count or `d<a>0` on a layout other
    than one zone or three (grid_cartesian.f multizone_count block, d0_layout()),
    `sf<a>_max` without `<a>_trans1`
    (grid_cartesian.f stretch_trans block); `i_type_<a>` (0, 1 or 2) is required when
    `<a>_trans1` and `N<a>` are both given (grid_cartesian.f stretch_type block);
    `i_type_<a> 2` with a count requires `d<a>0`, `d<a>1` and both transitions, a start
    region longer than both end spacings, a count that matches its cells and a
    second stretched region of two or more cells only when it is longer than `d<a>0`
    (grid_cartesian.f outline_n_start()); a given count with transitions needs `d<a>0`
    (grid_cartesian.f gcrt_d0()), its stretched regions of nonzero length a cell
    each (grid_cartesian.f outline_n_refusal()), and under `i_type_<a>` 0 or 1 a
    split of its stretched cells in which each region of two or more cells is longer
    than `d<a>0` refit to the uniform zone
    (grid_cartesian.f outline_n_split_refusal()).  The transitions lie in the extent and
    do not decrease (grid_cartesian.f gcrt_trans_order()); a given count lies in
    1 .. 999999, the largest count grid.dat stores
    (grid_cartesian.f gcrt_count_range()); a stated spacing is positive
    (grid_cartesian.f gcrt_spacing_range()).
    The zone count is 1 + the leading run of given `<a>_trans`, one stated at the
    sentinel -9999.0 absent, and a transition given after an absent one is refused
    (grid_cartesian.f zone_count block).  A zone's stretching direction comes from
    its two stated end spacings (a contrary stated `i_sd<a>` is reset, a WARN), else
    as stated, else the 3- and 5-zone default -1, 0, 1, 0, 1, set before any rule
    reads it (grid_cartesian.f gcrt_zones() sd_consistency block).  `d<a>0` spaces
    one zone (a stated `i_sd<a>1` 0) or the core of three (stated directions -1, 0,
    1, where two stated end spacings do not set them; stated `d<a>2`, `d<a>3` equal
    to it), and with a count must fit the extent (grid_cartesian.f gcrt_zones(),
    dx0 block).  A uniform zone takes
    one spacing from either end and needs one, on every layout and from the first
    zone; then the 3- and 5-zone layouts need `d<a>2`, `d<a>3` (and `d<a>4`), which a
    uniform core has from that rule (grid_cartesian.f five_zone block), and the 2-
    and 4-zone layouts a spacing and a direction, stated or from two stated end
    spacings, per zone (grid_cartesian.f zone_spacing block).  A given count builds
    the axis from `d<a>0` and the transitions (`d<a>1` read under `i_type_<a> 2`
    alone), one zone without `d<a>0` as uniform cells, and a single zone with
    `d<a>0` takes it at both ends: a stated end spacing or `i_sd<a>1` that the
    program then does not read is a WARN (grid_cartesian.f gcrt_zones(), gcrt_d0(),
    outline_n()).  On a computed count every zone has a stretching direction once
    those rules have run, a zone of nonzero length is longer than the rounding of
    its coordinates, a spacing with a key (stated, passed on by a uniform zone, or
    a uniform zone's refit of it) exceeds the rounding of the coordinates where its
    cells lie (across a uniform zone, at the end of a stretched zone it spaces), a
    stretched zone has an end spacing, and one with both is longer than both (or its one cell) and its two
    spacings differ (grid_cartesian.f outline_s(), seg_ends()); a zone is named as
    the program names it
    (grid_cartesian.f zone_name()): by the deck's number, the two parts of zone 3
    of the 5-zone layout `zone 3 (up to its midpoint)` and `zone 3 (past its
    midpoint)`.
    The extent is two of `<a>0 <a>1 <a>L`, `<a>L` alone centring the axis on zero;
    `<a>0` or `<a>1` alone is refused; a stated triple must agree to 1e-10 relative
    (grid_cartesian.f x_extent block), and `<a>1` must exceed `<a>0`.
  * Topography: the shared chain (`n_filt_x`, `n_filt_y`, `i_smooth_edge`,
    `n_edge_ring`, `n_edge_pass`, `i_periodic_x`, `i_periodic_y`; an integer key
    is judged on its value truncated toward zero, as grid_keys.f gkey_i() assigns
    it; with `Nx` and `Ny` given, `n_edge_ring` at most min(Nx, Ny,
    max(Nx+1, Ny+2)/2) when the perimeter is smoothed); the elevation data set
    (`lat_ref`, `lon_ref` required; `i_dat_type` -1/0/1/2 with its readers,
    `n_fit` 1..3, `n_fit > 1` on SRTM/NASADEM only with -f
    (grid_topography.f srtm_fit block), `n_arc` 1 or 3 and 1 on NASADEM;
    `|rot_coords| <= 45`; the custom raster's six keys, `Nx_dat` and `Ny_dat` at
    least 2); the Gaussian source (`gauss_height` required, >= 0; widths >= 0 and
    not both 0, a nonzero width at least six times the smallest stated magnitude;
    a strictly 2D mesh takes `gauss_width_y 0`).
  * Against the solver deck (warmx.inp beside grid.inp, or --deck PATH): `i_grid`
    equal in both decks (validate_deck.py and the runners refuse a difference);
    R_earth names one sphere for the drape and the run (issues #295, #299, #314:
    the generation-2 header carries it and the solver refuses a deck that
    disagrees); a wrapped direction needs coinciding boundary node rows (issues
    #379, #384): `i_periodic_x 1` where the deck wraps x, `i_periodic_y 1`
    or, over an elevation data set, `i_y_uniform 1` where it wraps y at Ny > 1.

Placeholder-aware: a value containing '<' (a template '<M: points in x>') counts as
PRESENT but UNFILLED -- structural checks pass, numeric checks are skipped, and the
placeholders are reported.

Report: `== grid.inp check: <path> ==`, then ERROR / WARN / INFO / PENDING lines and
`result: PASS|FAIL (<n> error, <n> warn)`.
Exit status: 0 if no errors (warnings allowed), 1 if any error, 2 on usage error.

Usage:
    python3 check_grid_inp.py grid.inp
    python3 check_grid_inp.py grid.inp --deck ../run/warmx.inp
"""

import argparse
import math
import os
import re
import sys

# ------------------------------------------------------------------ key table
# The key table of grid_generation in program order:
#   grid_generation.f ggen_labels(),
#   grid_cartesian.f gcrt_labels(),
#   grid_topography.f gtop_labels(),
# each slot as (label, default, class).  Classes: A every
# class (driver and box), T the topography chain (i_grid 2), D the elevation
# data set (i_grid 2, i_topo 1), G the Gaussian source (i_grid 2, i_topo 2),
# S the shell coordinate (i_coord 1), R the georeference (under D and under S),
# P the dipole-axis pole (i_coord 1, i_pole 3).
# A default of None marks a key required where its class is active.


def _table():
    t = [("i_grid", 1.0, "A"), ("i_coord", 0.0, "A"), ("i_pole", 1.0, "S"),
         ("pole_colat", None, "P"), ("pole_lon", None, "P")]
    for k in ("x0", "x1", "xL", "y0", "y1", "yL", "z0", "z1", "zL"):
        t.append((k, 0.0, "A"))
    for a in "xyz":
        t.append(("d%s0" % a, 0.0, "A"))
        t += [("d%s%d" % (a, n), 0.0, "A") for n in range(1, 8)]
    for a in "xyz":
        t += [("%s_trans%d" % (a, n), -9999.0, "A") for n in range(1, 5)]
    t += [("sf%s_max" % a, 1.02, "A") for a in "xyz"]
    t += [("N%s" % a, 0.0, "A") for a in "xyz"]
    for a in "xyz":
        t += [("i_sd%s%d" % (a, n), -9.0, "A") for n in range(1, 7)]
    t += [("i_type_%s" % a, 1.0, "A") for a in "xyz"]
    t += [("i_fac_%s" % a, 0.0, "A") for a in "xyz"]
    t.append(("i_topo", 1.0, "T"))
    for k in ("n_filt_x", "n_filt_y", "i_smooth_edge", "n_edge_ring",
              "n_edge_pass", "i_periodic_x", "i_periodic_y"):
        t.append((k, 0.0, "T"))
    t += [("lon_ref", None, "R"), ("lat_ref", None, "R"),
          ("width_x", 0.0, "D"), ("width_y", 0.0, "D"),
          ("x_damp0", -1.0e12, "D"), ("x_damp1", 1.0e12, "D"),
          ("y_damp0", -1.0e12, "D"), ("y_damp1", 1.0e12, "D")]
    for k in ("x_ref", "y_ref", "rot_coords"):
        t.append((k, 0.0, "R"))
    for k in ("z_edge", "lon_min_dat", "lat_min_dat", "delt_lon_dat",
              "delt_lat_dat"):
        t.append((k, 0.0, "D"))
    t += [("R_earth", R_EARTH_DEFAULT, "R"), ("h_scale", 1.0, "D"),
          ("n_fit", 1.0, "D"), ("i_dat_type", 0.0, "D"), ("n_arc", 1.0, "D"),
          ("i_rot_vtk", 0.0, "D"), ("Nx_dat", 0.0, "D"), ("Ny_dat", 0.0, "D"),
          ("n_geo_max", 1000.0, "D"), ("i_elev_0", 0.0, "D"),
          ("i_y_uniform", 0.0, "D")]
    t += [("gauss_height", None, "G")]
    t += [(k, 0.0, "G") for k in ("gauss_width_x", "gauss_width_y",
                                  "gauss_cent_x", "gauss_cent_y")]
    return t


# grid_topography.f's own default for R_earth (the value that applies when
# grid.inp omits the key): the WGS84 rectifying-sphere radius, the value every
# WARM-X terrain mesh was draped with before the key existed (issue #299).
# This is a MIRROR of the generator's literal, as is geo.R_EARTH in the
# postprocess projection; stages/grid/tests/test_r_earth_authority.py reads the
# grid_topography.f entry and holds both copies to it, so a change to the
# generator default fails the suite instead of silently making this checker
# name a default that does not apply.
R_EARTH_DEFAULT = 6367449.0

TABLE = _table()
LABELS = [k.lower() for k, _d, _c in TABLE]
CANON = {k.lower(): k for k, _d, _c in TABLE}
CLASS = {k.lower(): c for k, _d, c in TABLE}
DEFAULT = {k.lower(): d for k, d, _c in TABLE}

OWNER = {"T": "the topography (i_grid 2)",
         "D": "the elevation data set (i_grid 2, i_topo 1)",
         "G": "the Gaussian source (i_grid 2, i_topo 2)",
         "S": "the shell coordinate (i_coord 1)",
         "R": "the elevation data set (i_grid 2, i_topo 1) or the shell "
              "coordinate (i_coord 1)",
         "P": "the dipole-axis pole (i_coord 1, i_pole 3)"}

CUSTOM_REQ = ["lat_min_dat", "lon_min_dat", "delt_lon_dat", "delt_lat_dat",
              "Nx_dat", "Ny_dat"]

N_LINE_MAX = 1024        # grid_keys.f gkey_prescan(): the line buffer
N_PATH_MAX = 512         # grid_keys.f: character(512) gkey_data_path
N_LABEL = 18             # param_reader.f read_params(): character(18) labels

# ------------------------------------------------------- the value grammar
# read_params reads a matched value with an UNGUARDED list-directed internal
# read: a token outside the Fortran real grammar terminates the run ("Bad
# real number in item 1 of list input").  The magnitude-suffix select case
# has LOWERCASE arms only ('200K' is a parse abort, not 200000), and the
# Fortran-only forms (2.0d5, 1.0q3, the bare-sign exponent 1.0+3) are read.
# The read also takes NaN and Infinity (any case, signed, NaN(...)); the
# program refuses a stated value other than 0 outside the magnitudes
# _MAG_MIN .. _MAG_MAX, NaN and Infinity among them (grid_keys.f gkey_read():
# the fourth root of the largest real over 16, 2**255, and its reciprocal).
_MULT = {"c": 100.0, "k": 1000.0, "m": 1.0e6}
_FREAL = re.compile(r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+))"
                    r"(?:[EeDdQq]([+-]?\d+)|([+-]\d+))?$")
_MAG_MAX = 2.0 ** 255
_MAG_MIN = 2.0 ** -255
_FNONFINITE = re.compile(r"^[+-]?(?:nan(?:\(\w*\))?|inf(?:inity)?)$", re.I)


def nonfinite(val):
    """Whether read_params reads val as NaN or an infinity."""
    if not val:
        return False
    body = val[:-1] if val[-1:] in _MULT else val
    return bool(_FNONFINITE.match(body))


def outside_magnitudes(val):
    """Whether read_params reads val as NaN, an infinity, or a value other than 0
    whose magnitude lies outside _MAG_MIN .. _MAG_MAX."""
    if nonfinite(val):
        return True
    v = num(val)
    return v is not None and v != 0.0 and not _MAG_MIN <= abs(v) <= _MAG_MAX


def num(val):
    """float(val) exactly as read_params reads it; None if placeholder/unreadable."""
    if val is None or val == "" or "<" in val:
        return None
    mult, body = 1.0, val
    if body[-1:] in _MULT:                      # LOWERCASE c/k/m only
        mult, body = _MULT[body[-1]], body[:-1]
    m = _FREAL.match(body)
    if not m:
        return None
    exp = m.group(2) if m.group(2) is not None else m.group(3)
    return float(m.group(1) + ("e" + exp if exp is not None else "")) * mult


def _tokens(line, seps):
    return [t for t in re.split("[" + re.escape(seps) + "]+", line) if t]


_BLOCK_SEPS = " \t,\r"
_AFTER_SEPS = " \t\r"


def _plural_extent(i):
    """The array extent read_params gives the list label at slot i (the
    consecutive <base><digits> slots from i), or 0 when slot i is not the
    first element of an array (a label ending in '1' after a non-digit)."""
    lab = LABELS[i]
    if len(lab) < 2 or lab[-1] != "1" or lab[-2].isdigit():
        return 0
    base = lab[:-1]
    n = 0
    for k in range(i, len(LABELS)):
        e = LABELS[k]
        if len(e) <= len(base) or not e.startswith(base) \
                or not e[len(base):].isdigit():
            break
        n += 1
    return n


class Deck:
    """grid.inp as grid_generation reads it.

    values   {key_lower: raw value token} of the keyword block (last wins)
    lines    {key_lower: line number}
    repeats  [(key_lower, line)] each record of a key already given (the
             program keeps the last record, silently)
    unknown  [(line, key)] first tokens that name no key (refused)
    text_errors  the prescan and parser refusals, in file order
    data_path    (token, line) or None
    """

    def __init__(self, path):
        self.path = path
        self.values, self.lines, self.unknown, self.repeats = {}, {}, [], []
        self.text_errors, self.data_path = [], None
        raw = open(path, "rb").read()
        if raw and not raw.endswith(b"\n"):
            self.text_errors.append(
                "grid.inp does not end with a newline; its last line would "
                "not be read (the program refuses the deck).")
        text = raw.decode("latin-1").split("\n")
        if raw.endswith(b"\n"):
            text = text[:-1]
        in_block = True
        for n, line in enumerate(text, 1):
            if len(line) > N_LINE_MAX:
                self.text_errors.append(
                    "line %d is longer than %d characters (refused)."
                    % (n, N_LINE_MAX))
                continue
            if line[:1] == "#":
                continue                   # a comment only with '#' in byte 1
            if in_block:
                tok = _tokens(line, _BLOCK_SEPS)
                if not tok:
                    in_block = False       # the blank line ends the block
                    continue
                if "=" in tok[0] or (len(tok) >= 2 and tok[1][:1] == "="):
                    self.text_errors.append(
                        'line %d: write "key value"; the form "key = value" '
                        "is not read (refused)." % n)
                    continue
                if tok[0].lower() == "data_path":
                    self.text_errors.append(
                        "line %d: data_path must follow the blank line that "
                        "ends the keyword block (refused)." % n)
                    continue
                self._record(n, tok)
            else:
                if not _tokens(line, _BLOCK_SEPS):
                    continue
                tok = _tokens(line, _AFTER_SEPS)
                if tok[0].lower() != "data_path":
                    self.text_errors.append(
                        "line %d: %s follows the blank line that ends the "
                        "keyword block and is never read (refused)."
                        % (n, tok[0]))
                    continue
                if self.data_path is not None:
                    self.text_errors.append(
                        "line %d: a second data_path line (refused)." % n)
                    continue
                if len(tok) != 2:
                    self.text_errors.append(
                        "line %d: data_path takes exactly one path (refused)."
                        % n)
                    continue
                p = tok[1]
                if len(p) + (0 if p.endswith("/") else 1) > N_PATH_MAX:
                    self.text_errors.append(
                        "line %d: data_path is longer than %d characters "
                        "with its trailing / (refused)." % (n, N_PATH_MAX))
                self.data_path = (p, n)

    def _record(self, n, tok):
        """One keyword record, matched as param_reader.f read_params() does."""
        key = tok[0]
        if len(key) > N_LABEL:
            self.unknown.append((n, key))
            return
        low = key.lower()
        for i, lab in enumerate(LABELS):
            if lab == low:
                if len(tok) < 2:
                    self.text_errors.append(
                        "line %d: %s carries no value -- read_params refuses "
                        "a matched keyword with no value token." % (n, key))
                    return
                self._store(lab, tok[1], n)
                return
            n_arr = _plural_extent(i)
            if n_arr and low[-1:] == "s" and low[:-1] == lab[:-1]:
                if len(tok) < 2:
                    self.text_errors.append(
                        "line %d: %s carries no value -- read_params refuses "
                        "a matched keyword with no value token." % (n, key))
                    return
                m = 0
                for v in tok[1:]:
                    if not re.search(r"\d", v):
                        continue
                    if m >= n_arr:
                        break
                    self._store(LABELS[i + m], v, n)
                    m += 1
                return
        self.unknown.append((n, key))

    def _store(self, lab, v, n):
        if lab in self.values:
            self.repeats.append((lab, n))
        self.values[lab] = v
        self.lines[lab] = n

    def has(self, k):
        return k.lower() in self.values

    def raw(self, k):
        return self.values.get(k.lower())

    def num(self, k):
        return num(self.values.get(k.lower()))

    def value(self, k):
        """The value the program uses: the stated one, else the default."""
        if self.has(k):
            return self.num(k)
        return DEFAULT.get(k.lower())

    def ivalue(self, k):
        """The value through gkey_i(): truncation, never rounding."""
        v = self.value(k)
        return None if v is None else int(v)


# --------------------------------------------------------- the solver deck

def deck_value(path, key):
    """The value warmx.inp gives `key`, or None when the deck never sets it.

    Mirrors param_reader.f read_params(): keyword in the first token, value in
    the second, a '#' in byte 1 is a comment, the first blank line ends the
    scan, matching is case-insensitive, a LOWERCASE c/k/m multiplies, and a
    later record overwrites an earlier one.
    """
    found = None
    try:
        lines = open(path).read().splitlines()
    except OSError:
        return None
    for line in lines:
        if line[:1] == "#":
            continue
        tok = _tokens(line, _BLOCK_SEPS)
        if not tok:
            break
        if len(tok) < 2 or tok[0].lower() != key.lower():
            continue
        found = num(tok[1])
    return found


def _wraps(deck, axis):
    return [k for k in ("iubc_%s1" % axis, "iubc_%s2" % axis)
            if deck_value(deck, k) is not None
            and int(deck_value(deck, k)) == 5]


# ----------------------------------------------------------------- the rules

def _extent(d, ax):
    """(<a>0, <a>1) as grid_cartesian.f resolves them, or None."""
    lo, hi, L = d.num(ax + "0"), d.num(ax + "1"), d.num(ax + "L")
    has_lo, has_hi, has_L = d.has(ax + "0"), d.has(ax + "1"), d.has(ax + "L")
    if has_lo and has_hi:
        return None if None in (lo, hi) else (lo, hi)
    if has_lo and has_L:
        return None if None in (lo, L) else (lo, lo + L)
    if has_hi and has_L:
        return None if None in (hi, L) else (hi - L, hi)
    if has_L and L is not None:
        return (-0.5 * L, 0.5 * L)
    return None


#: the default directions of the 3- and 5-zone layouts (grid_cartesian.f
#: gcrt_zones() sd_default): compressed, uniform, expanded, uniform, expanded
SD_DEFAULT = {1: -1, 2: 0, 3: 1, 4: 0, 5: 1}


def _trans_given(d, key):
    """A transition is given when stated at a value other than the sentinel
    -9999.0, which marks it absent (grid_cartesian.f gcrt_axis_init(),
    zone_count block); a placeholder counts as given."""
    return d.has(key) and d.num(key) != -9999.0


def _zone_spacings(d, ax, n_zones):
    """(sd, fd, dv, known) of the axis after grid_cartesian.f gcrt_zones()'s
    sd_consistency block, or None when a placeholder hides a value it reads:
    the stated spacings d<a>1..d<a>7 and each zone's direction: from its two
    end spacings when both are stated, else as stated, else the default of
    the 3- and 5-zone layouts (-1, 0, 1, 0, 1), else unset (-9).  known[n]
    marks a direction stated or set by the two end spacings, which the
    default never replaces."""
    sd, fd, dv, known = {}, {}, {}, {}
    for i in range(1, 7):
        k = "i_sd%s%d" % (ax, i)
        sd[i], known[i] = -9, d.has(k)
        if d.has(k):
            if d.num(k) is None:
                return None
            sd[i] = int(d.num(k))
    for i in range(1, 8):
        k = "d%s%d" % (ax, i)
        fd[i], dv[i] = d.has(k), 0.0
        if fd[i]:
            if d.num(k) is None:
                return None
            dv[i] = d.num(k)
    for n in range(1, n_zones + 1):
        if fd[n] and fd[n + 1]:
            diff = dv[n + 1] - dv[n]
            sd[n] = -1 if diff < 0.0 else (0 if diff == 0.0 else 1)
            known[n] = True
    if n_zones in (3, 5):
        for n in range(1, n_zones + 1):
            if not known[n]:
                sd[n] = SD_DEFAULT[n]
    return sd, fd, dv, known


def _d0_admitted(d, ax, n_zones):
    """Whether the stated directions admit d<a>0 (grid_cartesian.f gcrt_zones(),
    k_d0): no stated i_sd<a>k of the zones d<a>0 spaces (one zone: 0; three:
    -1, 0, 1) differs from its value there, unless the zone's two stated end
    spacings set its direction."""
    for k in range(1, min(3, 2 * n_zones - 1) + 1):
        want = 0 if n_zones == 1 else k - 2
        key = "i_sd%s%d" % (ax, k)
        if d.has(key) and d.num(key) is not None and int(d.num(key)) != want \
                and not (d.has("d%s%d" % (ax, k)) and d.has("d%s%d" % (ax, k + 1))):
            return False
    return True


def _uniform_zones(d, ax, n_zones):
    """(sd, fd, dv, err, known, src) of the axis after the uniform-zone rule
    of grid_cartesian.f gcrt_zones(), or None when a placeholder hides a
    value it reads; err is the refusal of the d<a>0 core or of the rule, or
    None; src[k] names the key that gives the spacing dv[k] (grid_cartesian.f
    gcrt_axis k_d): d<a>k stated, d<a>0, the key of the spacing a uniform
    zone passed on, or None.

    Mirrored in the program's order, on every zone count: the directions of
    _zone_spacings() (the layout's default already set); d<a>0 on a single
    zone makes it uniform with both end spacings d<a>0, and on three zones
    spaces the core: a stated d<a>2 or d<a>3 other than d<a>0 is refused,
    and both take d<a>0; then each zone of direction 0, from the first,
    needs one end spacing and equal ends, and passes its spacing to the
    unstated end.  Every later rule of gcrt_zones() (the next uniform zone,
    the 3- and 5-zone spacings, the zone_spacing block) reads a passed
    spacing as given.  At a refusal the program stops: fd and dv are then
    those of the zones before it."""
    m = _zone_spacings(d, ax, n_zones)
    if m is None:
        return None
    sd, fd, dv, known = m
    d0 = "d%s0" % ax
    src = {k: ("d%s%d" % (ax, k) if fd[k] else None) for k in fd}
    if d.has(d0) and n_zones in (1, 3) and d.num(d0) is None:
        return None
    if d.has(d0) and n_zones == 1:
        dv[1] = dv[2] = d.num(d0)
        fd[1] = fd[2] = True
        src[1] = src[2] = d0
        sd[1] = 0
    if d.has(d0) and n_zones == 3:
        for k in (2, 3):
            if fd[k] and dv[k] != d.num(d0):
                return sd, fd, dv, (
                    "%s = %g and d%s%d = %g both state the spacing of the "
                    "core of the three %s zones -- the program stops "
                    "(\"ERROR: grid.inp: %s = <v> and d%s%d = <v> both "
                    "state the spacing of the core of the three %s zones; "
                    "state the core's spacing once\", grid_cartesian.f "
                    "gcrt_zones())." % (d0, d.num(d0), ax, k, dv[k], ax,
                                        d0, ax, k, ax)), known, src
            if not fd[k]:
                src[k] = d0
            dv[k], fd[k] = d.num(d0), True
    for i in range(1, n_zones + 1):
        if sd[i] != 0:
            continue
        if fd[i] and fd[i + 1] and dv[i] != dv[i + 1]:
            return sd, fd, dv, (
                "zone %d of the %s axis is uniform but d%s%d = %g and "
                "d%s%d = %g -- the program stops (\"d%s values differ at "
                "the ends of a uniform mesh region\", grid_cartesian.f "
                "gcrt_zones())." % (i, ax, ax, i, dv[i], ax, i + 1,
                                    dv[i + 1], ax)), known, src
        if not (fd[i] or fd[i + 1]):
            ends = "d%s%d or d%s%d" % (ax, i, ax, i + 1)
            if (n_zones == 1 or (n_zones == 3 and i == 2)) \
                    and _d0_admitted(d, ax, n_zones):
                ends = "d%s%d, d%s%d or %s" % (ax, i, ax, i + 1, d0)
            return sd, fd, dv, (
                "zone %d of the %s axis is uniform but neither d%s%d nor "
                "d%s%d is given -- the program stops (\"ERROR: grid.inp: "
                "zone %d of the %s axis is uniform and neither d%s%d nor "
                "d%s%d is stated; state %s\", grid_cartesian.f "
                "gcrt_zones())." % (i, ax, ax, i, ax, i + 1, i, ax, ax, i,
                                    ax, i + 1, ends)), known, src
        if fd[i] and not fd[i + 1]:
            dv[i + 1], fd[i + 1], src[i + 1] = dv[i], True, src[i]
        if fd[i + 1] and not fd[i]:
            dv[i], fd[i], src[i] = dv[i + 1], True, src[i + 1]
    return sd, fd, dv, None, known, src


def _nint(q):
    """Fortran nint(): the nearest integer, half away from zero."""
    return int(math.floor(abs(q) + 0.5)) * (1 if q >= 0 else -1)


# grid_cartesian.f whole_count(): the count of a uniform zone b0..b1 of
# spacing d is the nearest whole number to q = (b1 - b0)/d when q lies within
# COUNT_ULP*eps*(q + max(|b0|, |b1|)/d) of it, otherwise the ceiling.  The
# length carries the rounding of the two coordinates, eps*max(|b0|, |b1|)
# absolute, which the division by d carries into q, and the division its
# own, eps*q; 4 covers their sum with a margin and lies far below any
# spacing ratio a deck can state.
COUNT_ULP = 4


def _zone_count(b0, b1, dx):
    """The cells of a uniform zone from b0 to b1 > b0 of spacing dx > 0."""
    q = (b1 - b0) / dx
    k = _nint(q)
    tol = COUNT_ULP * sys.float_info.epsilon * (q + max(abs(b0), abs(b1)) / dx)
    if k >= 1 and abs(q - k) <= tol:
        return k
    return int(math.ceil(q))


# grid_cartesian.f q_tol, the rounding admitted relative to a scale
Q_TOL = COUNT_ULP * sys.float_info.epsilon


def _len_tol(b0, b1):
    """grid_cartesian.f len_tol(): the rounding admitted where the length of
    the zone b0..b1 is compared with a length built from its spacings, q_tol
    (COUNT_ULP*eps) on the length plus the larger coordinate."""
    return Q_TOL * ((b1 - b0) + max(abs(b0), abs(b1)))


def _log_1p(u, a, b):
    """grid_cartesian.f log_1p(): ln(1 + u) of the quotient 1 + u = a/b, from
    the quotient itself where 1 + u lies below 1/2."""
    return math.log(a / b) if 1.0 + u < 0.5 else math.log1p(u)


def _outline_n_rules(d, ax, n, dx0, span, tr, type2, errors):
    """The refusals of grid_cartesian.f outline_n() on a given count n: the
    uniform zone tr[0]..tr[1] of n_uniform = nint((tr[1]-tr[0])/dx0) cells
    (dx0 then refit to the zone), the stretched regions span[0]..tr[0] and
    tr[1]..span[1] of the remaining cells: the i_type 2 counts of the two
    regions (outline_n_start(): the second region takes two or more cells
    only when longer than dx0), or a cell for each region of nonzero length
    (outline_n_refusal()) and then, for i_type 0 and 1, a split of those
    cells in which each region of two or more cells is longer than dx0
    (has_ratio(); refused by outline_n_split_refusal() when there is none).
    has_ratio() reads dx0 refit to the uniform zone, up to 1.5 times the
    stated d<a>0 at n_uniform 1."""
    N = "N" + ax
    t1, t2 = ax + "_trans1", ax + "_trans2"
    n_uni = _nint((tr[1] - tr[0]) / dx0)
    if n_uni != 0:
        dx0 = (tr[1] - tr[0]) / float(n_uni)
    L1, L2 = tr[0] - span[0], span[1] - tr[1]
    ns = n - n_uni
    if n_uni > n:
        errors.append("the %s axis: n_uniform = %d exceeds %s = %d (%s..%s "
                      "holds more d%s0 cells than the axis; the program stops)."
                      % (ax, n_uni, N, n, t1, t2, ax))
        return

    def has_ratio(xl, k):
        return k <= 1 or xl > dx0

    if type2:
        dx1 = d.num("d%s1" % ax)
        if dx1 is None:
            return
        if L1 <= max(dx0, dx1):
            errors.append("i_type_%s 2 needs %s - %s0 (%g) to exceed d%s0 (%g) "
                          "and d%s1 (%g) -- the program stops "
                          "(grid_cartesian.f outline_n_start())."
                          % (ax, t1, ax, L1, ax, dx0, ax, dx1))
            return
        if dx1 == dx0:
            rm = L1 / dx0
        else:
            rm = 1.0 + (_log_1p((dx0 - dx1) / dx1, dx0, dx1)
                        / _log_1p((dx0 - dx1) / (L1 - dx0), L1 - dx1, L1 - dx0))
        n1 = _nint(rm)
        n2 = ns - n1
        if L2 > 0.0 and n2 < 1:
            errors.append("i_type_%s 2 gives the start region %d cell(s) and "
                          "the uniform zone %d, which leave the second "
                          "stretched region no cell; state %s >= %d "
                          "(grid_cartesian.f outline_n_start())."
                          % (ax, n1, n_uni, N, n_uni + n1 + 1))
            return
        if L2 == 0.0 and n2 != 0:
            errors.append("i_type_%s 2 gives the start region %d cell(s) and "
                          "the uniform zone %d, and %s = %s1 leaves no other; "
                          "state %s = %d (grid_cartesian.f outline_n_start())."
                          % (ax, n1, n_uni, t2, ax, N, n_uni + n1))
            return
        if n2 >= 2 and L2 <= dx0:
            errors.append("i_type_%s 2 gives the start region %d cell(s) and "
                          "the uniform zone %d, which leave the second "
                          "stretched region %d cells, but its length %g "
                          "(%s1 - %s) holds more than one only above d%s0 "
                          "(%g); state %s = %d (grid_cartesian.f "
                          "outline_n_start())."
                          % (ax, n1, n_uni, n2, L2, ax, t2, ax, dx0, N,
                             n_uni + n1 + 1))
            return
        splits = [(n1, n2)]
    else:
        n_regions = (L1 != 0.0) + (L2 != 0.0)
        if n_uni == n:
            bad = n_regions > 0
        elif L1 == 0.0 or L2 == 0.0:
            bad = False
        else:
            bad = ns // 2 < 1
        if bad:
            errors.append("the %s axis has %d stretched cell(s) for %s "
                          "stretched region%s; raise %s or move %s, %s "
                          "(refused, grid_cartesian.f outline_n_refusal())."
                          % (ax, ns, ("one", "two")[n_regions - 1],
                             "" if n_regions == 1 else "s", N, t1, t2))
            return
        if n_uni == n:
            splits = [(0, 0)]
        elif L1 == 0.0:
            splits = [(0, ns)]
        elif L2 == 0.0:
            splits = [(ns, 0)]
        else:
            splits = ((k, ns - k) for k in range(1, ns))
    if not any(has_ratio(L1, k1) and has_ratio(L2, k2) for k1, k2 in splits):
        errors.append("no split of the %d stretched cell(s) of the %s axis "
                      "gives each stretched region of two or more cells a "
                      "length above d%s0 (the regions %g and %g, d%s0 %g); "
                      "change %s or move %s, %s (refused, grid_cartesian.f "
                      "outline_n_split_refusal())."
                      % (ns, ax, ax, L1, L2, ax, dx0, N, t1, t2))


def _outline_s_zones(d, ax, n_zones, span):
    """The zones grid_cartesian.f outline_s() receives on a computed count:
    (sd, dv, b, n_zones, virt, src) after gcrt_zones() and gcrt_bndry(),
    indexed from 1, with virt the index of the virtual zone (None below 5
    zones) and src the keys of _uniform_zones(), or
    None when a placeholder hides a value they read or gcrt_zones() refuses
    the layout (a rule of box_rules() reports that refusal).

    Mirrored in the program's order: the directions, d<a>0 and the
    uniform-zone rule of _uniform_zones(); the spacings of the 3- and
    5-zone cores (d<a>2, d<a>3 and d<a>4, refused when absent); the virtual
    boundary of the 5-zone layout at the mid-point of the two refined zones,
    the second half of the bridge holding no stated spacing at it (its
    direction is set in _outline_s_rules() once the first half passes it
    one)."""
    u = _uniform_zones(d, ax, n_zones)
    if u is None or u[3] is not None or span is None:
        return None
    sd, fd, dv = u[:3]
    src = u[5]
    b = [None, span[0]]
    for i in range(1, n_zones):
        v = d.num("%s_trans%d" % (ax, i))
        if v is None:
            return None
        b.append(v)
    b.append(span[1])
    b = dict(enumerate(b))
    virt = None
    if n_zones in (3, 5) and not all(fd[k] for k in range(2, min(4, n_zones) + 1)):
        return None
    if n_zones == 5:
        x_virt = 0.5 * (b[3] + b[4])
        for i in (7, 6, 5):
            b[i], dv[i], src[i] = b[i - 1], dv[i - 1], src[i - 1]
            if i <= 6:
                sd[i] = sd[i - 1]
        b[4], dv[4], sd[4], src[4] = x_virt, 0.0, -1, None
        n_zones, virt = 6, 4
    return sd, dv, b, n_zones, virt, src


def _outline_s_rules(d, ax, n_zones, span, errors):
    """The refusals of grid_cartesian.f outline_s() that the deck decides,
    zone by zone in the program's order: a zone with no stretching direction
    (i_sd<a>n outside -1, 0, 1 after gcrt_zones()); a zone of any direction
    whose length lies within the rounding of its coordinates (len_tol()); a
    spacing with a key at or below the rounding of the coordinates where its
    cells lie (across a uniform zone, at the end of a stretched zone it
    spaces: q_tol on the larger coordinate or on that end's); a
    stretched zone with both end spacings that its length cannot hold
    (seg_ends(): one not longer than both, unless its length lies at or
    below the larger spacing within len_tol(), its one cell); a stretched
    zone with neither end spacing.  A stretched zone reached with both end
    spacings known takes its direction from them: finer at its right end,
    contracting; at its left end, expanding; equal (or (L-dl)/(L-dr)
    exactly 1), uniform, unless the zone is shorter than the spacing beyond
    len_tol() (seg_ends() refuses it); the second half of the bridge of a
    5-zone axis is such a zone once the first half has passed it one.
    outline_s() rewrites an end spacing as it goes: a uniform zone refits its
    spacing to its length (the refit of a keyed spacing judged as a keyed
    spacing across the zone) and a zone of zero length, of any direction, passes
    its spacing on to an unstated end (both mirrored here), a stretched zone
    from one end spacing sets the other from its stretch solve (not mirrored:
    the next zone is then judged only on its count).  Zones are named as
    grid_cartesian.f zone_name() names them: by the deck's numbers, the
    two parts of zone 3 of the 5-zone layout, on either side of the
    virtual boundary, as "zone 3 (up to its midpoint)" and "zone 3 (past
    its midpoint)", and zone n of outline_s() past them as zone n-1."""
    z = _outline_s_zones(d, ax, n_zones, span)
    if z is None:
        return
    sd, dv, b, n_zones, virt, src = z
    # passer[k]: the zone whose refit spacing dv[k] is, passed on by a uniform
    # zone or through a zone of zero length (outline_s() i_pass)
    passer = {k: None for k in b}

    def user(i):
        """The deck's index of spacing or zone index i of outline_s()."""
        return i - 1 if virt is not None and i > virt else i

    def zone(n):
        if virt is not None and n == virt - 1:
            return "zone %d (up to its midpoint)" % n
        if n == virt:
            return "zone %d (past its midpoint)" % (n - 1)
        return "zone %d" % user(n)

    def keyed(named, n, res, key):
        """The refusal of a keyed spacing (named) at or below the rounding
        res of the coordinates of zone n, its remedy the key."""
        errors.append("%s spaces %s of the %s axis at or below the rounding "
                      "%g of its coordinates where its cells lie; raise %s -- "
                      "the program stops (grid_cartesian.f outline_s())."
                      % (named, zone(n), ax, res, key))

    for n in range(1, n_zones + 1):
        xl = b[n + 1] - b[n]
        if sd[n] not in (-1, 0, 1):
            errors.append("%s of the %s axis has no stretching direction "
                          "(i_sd%s%d = %d; give -1, 0 or 1) -- the program "
                          "stops (grid_cartesian.f outline_s())."
                          % (zone(n), ax, ax, user(n), sd[n]))
            return
        if sd[n] != 0 and dv[n] and dv[n + 1]:
            # both end spacings known: the direction from them, uniform
            # where equal (or (xl-dl)/(xl-dr) exactly 1) and the zone is
            # not shorter than the spacing beyond len_tol()
            dl, dr = dv[n], dv[n + 1]
            sd[n] = 1 if dl < dr else -1
            eq = dl == dr or (xl > max(dl, dr) and (xl - dl) / (xl - dr) == 1.0)
            if eq and xl >= max(dl, dr) - _len_tol(b[n], b[n + 1]):
                sd[n] = 0
        if xl == 0.0:
            if dv[n + 1] == 0.0:
                dv[n + 1], src[n + 1], passer[n + 1] = dv[n], src[n], passer[n]
            if dv[n] == 0.0:
                dv[n], src[n], passer[n] = dv[n + 1], src[n + 1], passer[n + 1]
            continue
        if xl <= _len_tol(b[n], b[n + 1]):
            errors.append("%s of the %s axis (length %g) lies within the "
                          "rounding %g of its coordinates; lengthen the zone "
                          "or make its two ends equal -- the program stops "
                          "(grid_cartesian.f outline_s())."
                          % (zone(n), ax, xl, _len_tol(b[n], b[n + 1])))
            return
        for k in (n, n + 1):
            # a spacing with a key at or below the rounding of the
            # coordinates where its cells lie: across a uniform zone, at
            # the end of a stretched zone it spaces
            res = Q_TOL * (max(abs(b[n]), abs(b[n + 1])) if sd[n] == 0
                           else abs(b[k]))
            if src[k] is not None and dv[k] is not None and dv[k] <= res:
                # the key with the value it states, or the refit of a
                # uniform zone that replaced it and the zone that passed it on
                named = "%s = %g" % (src[k], dv[k])
                if passer[k] is not None and dv[k] != d.num(src[k]):
                    named = "the spacing %g that %s passes on from %s" % (
                        dv[k], zone(passer[k]), src[k])
                keyed(named, n, res, src[k])
                return
        if sd[n] == 0:
            if dv[n] is not None and dv[n] > 0.0:
                if src[n + 1] is None:
                    src[n + 1] = src[n]
                dv[n] = dv[n + 1] = xl / float(
                    _zone_count(b[n], b[n + 1], dv[n]))
                passer[n + 1] = n
                # the refit the zone lays, with a key: refused as a keyed
                # spacing across the zone, named as that key's refit
                res = Q_TOL * max(abs(b[n]), abs(b[n + 1]))
                if src[n] is not None and dv[n] <= res:
                    keyed("the spacing %g that %s refits from %s" % (
                        dv[n], zone(n), src[n]), n, res, src[n])
                    return
            else:
                dv[n + 1] = None
            continue
        dl, dr = dv[n], dv[n + 1]
        if dl != 0.0 and dr != 0.0:
            # (xl - dl)/(xl - dr) is exactly 1 where the two spacings
            # differ by less than the rounding of xl: no ratio to stretch by
            one_cell = None not in (dl, dr) and dl != dr \
                and xl <= max(dl, dr) \
                and max(dl, dr) - xl <= _len_tol(b[n], b[n + 1])
            if None not in (dl, dr) and xl > 0.0 and not one_cell \
                    and xl <= max(dl, dr):
                errors.append("%s of the %s axis (length %g) cannot hold its "
                              "end spacings %g and %g (it needs a length "
                              "above both); lengthen the zone or lower the "
                              "spacings -- the program stops "
                              "(grid_cartesian.f seg_ends())."
                              % (zone(n), ax, xl, dl, dr))
                return
        elif dl != 0.0:
            dv[n + 1] = None
        elif dr == 0.0:
            errors.append("%s of the %s axis is stretched (i_sd%s%d = %d) "
                          "with neither end spacing -- the program stops "
                          "(\"ERROR: grid.inp: %s of the %s axis is stretched "
                          "(i_sd%s%d = %d) and has no end spacing; state "
                          "d%s%d or d%s%d\", grid_cartesian.f outline_s())."
                          % (zone(n), ax, ax, user(n), sd[n], zone(n), ax, ax,
                             user(n), sd[n], ax, user(n), ax, user(n) + 1))
            return


def _unread_spacings(d, ax, n_zones, ext, itype, warns):
    """Stated end spacings and directions the program does not read, as a
    WARN.  A single zone with d<a>0 takes d<a>0 at both ends
    (grid_cartesian.f gcrt_zones()); a given count builds the axis from
    d<a>0 and the transitions, or on one zone without d<a>0 as N<a> cells of
    the extent over N<a> (grid_cartesian.f gcrt_d0(), outline_n()), reading
    d<a>1 only under i_type 2 and no i_sd<a>.  Named: a stated d<a>k at an
    outer end of such an axis, one at the ends of the one uniform zone that
    differs from the uniform spacing by more than the count rule's
    rounding, and a stated i_sd<a>1 other than 0 on the one zone of a
    count.  (The d<a>0 layout fixes the other directions, refused when they
    differ, and the spacings of the core of three zones, refused when they
    differ from d<a>0: gcrt_zones().)"""
    N, d0 = "N" + ax, "d%s0" % ax
    given = d.has(N) and d.num(N) is not None and int(d.num(N)) >= 1
    if n_zones == 1 and d.has(d0):
        built, inner, outer = d.num(d0), (1, 2), ()
        why = "%s sets both end spacings of the one %s zone" % (d0, ax)
        where = "grid_cartesian.f gcrt_zones()"
    elif n_zones == 1 and given and itype != 2 and ext is not None:
        n = int(d.num(N))
        built, inner, outer = ext / float(n), (1, 2), ()
        why = "%s = %d on one %s zone builds %d uniform cells" % (N, n, ax, n)
        where = None
    elif n_zones == 3 and given and d.has(d0):
        built, inner = d.num(d0), ()
        outer = (4,) if itype == 2 else (1, 4)
        why = ("%s = %d builds the %s axis from %s and the transitions"
               % (N, int(d.num(N)), ax, d0))
        where = None
    else:
        return
    if built is None or built <= 0.0:
        return
    unread = []
    for k in sorted(inner + outer):
        key = "d%s%d" % (ax, k)
        v = d.num(key) if d.has(key) else None
        if v is not None and (k in outer or abs(v - built)
                              > COUNT_ULP * sys.float_info.epsilon * built):
            unread.append("%s = %g" % (key, v))
    sd = "i_sd%s1" % ax
    if n_zones == 1 and not d.has(d0) and d.has(sd) \
            and d.num(sd) is not None and int(d.num(sd)) != 0:
        unread.append("%s = %d" % (sd, int(d.num(sd))))
    if not unread:
        return
    if where is None:
        where = ("grid_cartesian.f gcrt_d0(), outline_n(); omit %s for a "
                 "computed count that reads them" % N)
    warns.append("%s, of spacing %g, so the program does not read %s (%s)."
                 % (why, built, ", ".join(unread), where))


def box_rules(d, errors, warns, infos):
    """The rules of grid_cartesian.f on the three axes (issue #195)."""
    has = d.has
    for ax in ("x", "y", "z"):
        n_err = len(errors)
        N = "N" + ax
        trans = [ax + "_trans%d" % i for i in range(1, 5)]
        t1, t2 = trans[0], trans[1]
        d0 = "d%s0" % ax
        sfmax = "sf%s_max" % ax

        # zone count: 1 + the leading run of given transitions, one at the
        # sentinel -9999.0 absent; a transition given after an absent one
        # is refused (grid_cartesian.f zone_count block)
        def tr_has(t):
            return _trans_given(d, t)

        n_zones = 1
        for t in trans:
            if not tr_has(t):
                break
            n_zones += 1
        for i in range(n_zones + 1, 5):
            if tr_has(trans[i - 1]):
                gap = trans[n_zones - 1]
                if i - 1 > n_zones:
                    gap += " .. " + trans[i - 2]
                errors.append("%s is given without %s -- the program stops "
                              "(\"ERROR: grid.inp: %s is stated without %s "
                              "(the transitions of an axis are read in order "
                              "from %s_trans1); state %s or omit %s\", "
                              "grid_cartesian.f zone_count block)."
                              % (trans[i - 1], gap, trans[i - 1], gap, ax, gap,
                                 trans[i - 1]))
                break

        # extent: two of <a>0, <a>1, <a>L (grid_cartesian.f x_extent block)
        L, lo, hi = ax + "L", ax + "0", ax + "1"
        if not (has(L) or has(lo) or has(hi)):
            errors.append("%s extent under-specified: give %s, or both %s "
                          "and %s (the program stops: \"you have not "
                          "specified %s, %s, or %s\")."
                          % (ax, L, lo, hi, lo, hi, L)
                          + ("  (yL is required even for Ny=1.)"
                             if ax == "y" else ""))
        elif has(lo) and not (has(hi) or has(L)):
            errors.append("%s given without %s or %s -- the program stops "
                          "(\"If you specify %s, then you must also specify "
                          "%s or %s\")." % (lo, hi, L, lo, hi, L))
        elif has(hi) and not (has(lo) or has(L)):
            errors.append("%s given without %s or %s -- the program stops "
                          "(\"If you specify %s, then you must also specify "
                          "%s or %s\")." % (hi, lo, L, hi, lo, L))
        vL, vlo, vhi = d.num(L), d.num(lo), d.num(hi)
        if has(L) and has(lo) and has(hi) and None not in (vL, vlo, vhi):
            if abs(vL - (vhi - vlo)) > 1.0e-10 * max(abs(vL), abs(vhi - vlo)):
                errors.append("%s, %s and %s disagree (%s-%s = %g vs %s = %g) "
                              "-- the program refuses an inconsistent extent "
                              "triple (1e-10 relative, grid_cartesian.f "
                              "x_extent block)."
                              % (lo, hi, L, hi, lo, vhi - vlo, L, vL))
        ext = None
        if has(lo) and has(hi) and None not in (vlo, vhi):
            ext = vhi - vlo
        elif has(L) and vL is not None:
            ext = vL
        # the resolved pair, as grid_cartesian.f gcrt_extent_order() tests it
        # (a stated length can round away against a large coordinate)
        span = _extent(d, ax)
        if span is not None and span[1] <= span[0]:
            errors.append("%s extent %g is not positive: %s1 (%g) must exceed "
                          "%s0 (%g) (refused, grid_cartesian.f "
                          "gcrt_extent_order())." % (ax, span[1] - span[0], ax,
                                                     span[1], ax, span[0]))

        # a given count lies in 1 .. 999999, the largest count grid.dat stores
        # (grid_cartesian.f gcrt_count_range())
        if has(N) and d.num(N) is not None and not 1 <= int(d.num(N)) <= 999999:
            errors.append("%s = %d lies outside 1 .. 999999, the largest count "
                          "grid.dat stores (refused)." % (N, int(d.num(N))))

        # the transitions lie in the extent and do not decrease
        # (grid_cartesian.f gcrt_trans_order(); a zone of zero length is
        # admitted)
        if span is not None:
            prev = span[0]
            for i in range(1, n_zones):
                v = d.num(trans[i - 1])
                if v is None:
                    break
                if v < prev or v > span[1]:
                    errors.append("%s (%g) must lie in %g .. %g (the extent, "
                                  "after the transitions before it) -- the "
                                  "program stops (grid_cartesian.f "
                                  "gcrt_trans_order())."
                                  % (trans[i - 1], v, prev, span[1]))
                    break
                prev = v

        # a stated spacing is positive: d<a>0 and d<a>1..d<a><n_zones+1>
        # (grid_cartesian.f gcrt_spacing_range())
        for k in [d0] + ["d%s%d" % (ax, i) for i in range(1, n_zones + 2)]:
            if has(k) and d.num(k) is not None and d.num(k) <= 0.0:
                errors.append("%s = %g must be > 0 -- the program stops "
                              "(grid_cartesian.f gcrt_spacing_range())."
                              % (k, d.num(k)))

        # a count with sf<a>_max: FATAL
        # (grid_cartesian.f count_or_stretch block); sf<a>_max is otherwise
        # only the ceiling, default 1.02 (grid_cartesian.f sf_max block)
        if has(N) and has(sfmax):
            errors.append("both %s and %s given -- the program stops (\"You "
                          "can only specify one of %s and %s\")."
                          % (N, sfmax, sfmax, N))

        # a count and d<a>0 only on the layouts grid_cartesian.f d0_layout()
        # admits, one zone or three (grid_cartesian.f multizone_count block)
        if has(N) and n_zones not in (1, 3):
            errors.append("%s given on %d %s zones -- the program stops "
                          "(\"ERROR: grid.inp: %s is stated on %d %s zones; a "
                          "count is stated on one zone or three, and computed "
                          "from %s on the others: omit %s\", grid_cartesian.f "
                          "multizone_count block)."
                          % (N, n_zones, ax, N, n_zones, ax, sfmax, N))
        if has(d0) and n_zones not in (1, 3):
            errors.append("%s given on %d %s zones -- the program stops "
                          "(\"ERROR: grid.inp: %s is stated on %d %s zones; "
                          "%s spaces one zone or the core of three: omit %s "
                          "and state the spacings of the zones, d%s1 .. "
                          "d%s%d\", grid_cartesian.f multizone_count block)."
                          % (d0, n_zones, ax, d0, n_zones, ax, d0, d0, ax, ax,
                             n_zones + 1))

        # sf<a>_max is the largest ratio of adjacent cells, above 1
        # (grid_cartesian.f gcrt_rate_range())
        if has(sfmax) and d.num(sfmax) is not None and d.num(sfmax) <= 1.0:
            errors.append("%s = %g must be > 1 (the largest ratio of adjacent "
                          "cells) -- the program stops "
                          "(grid_cartesian.f gcrt_rate_range())."
                          % (sfmax, d.num(sfmax)))

        # sf<a>_max needs a transition: FATAL (grid_cartesian.f stretch_trans block)
        if has(sfmax) and not tr_has(t1):
            errors.append("%s given but no %s -- the program stops (\"you "
                          "specified %s but no %s_trans values\")."
                          % (sfmax, t1, sfmax, ax))

        if has(d0) and n_zones in (1, 3):
            if all(has("d%s%d" % (ax, i)) for i in range(1, n_zones + 2)):
                errors.append("%s given along with every d%s1..d%s%d -- the "
                              "program stops (\"You can not specify dx0 along "
                              "with dx1, dx2, etc.\")."
                              % (d0, ax, ax, n_zones + 1))
            # a stated i_sd<a>1..3 of the 3-zone layout is -1, 0, 1, a
            # stated i_sd<a>1 of a single zone 0, unless two stated end
            # spacings set the zone's direction
            # (grid_cartesian.f gcrt_zones())
            zs = _zone_spacings(d, ax, n_zones)
            for k in range(1, min(3, 2 * n_zones - 1) + 1):
                want = 0 if n_zones == 1 else k - 2
                sd = "i_sd%s%d" % (ax, k)
                if zs is not None and has(sd) and zs[0][k] != want \
                        and not (zs[1][k] and zs[1][k + 1]):
                    errors.append("%s = %d contradicts %s (zone %d of the "
                                  "d%s0 layout stretches %d) -- the program "
                                  "stops (\"Bad input for %s when %s is also "
                                  "input\")." % (sd, zs[0][k], d0, k,
                                                 ax, want, sd, d0))

        # a stated direction the two stated end spacings contradict is reset
        # (grid_cartesian.f gcrt_zones() sd_consistency block), with a
        # warning when the stated value has the wrong sign or is not 0 on a
        # uniform zone; a stated value beyond 1 in the right sense is reset
        # silently
        zs = _zone_spacings(d, ax, n_zones)
        for n in range(1, n_zones + 1):
            sd = "i_sd%s%d" % (ax, n)
            if zs is None or not has(sd):
                continue
            v, w = int(d.num(sd)), zs[0][n]
            if (w == -1 and v >= 0) or (w == 0 and v != 0) or \
                    (w == 1 and v <= 0):
                warns.append("%s = %d contradicts d%s%d, d%s%d -- the program "
                             "resets it to %d (\"incorrect value for %s\", "
                             "grid_cartesian.f gcrt_zones())."
                             % (sd, v, ax, n, ax, n + 1, w, sd))

        # the uniform-zone rule; the later zone rules read a spacing it
        # passed on as given (the stated spacings where a placeholder hides
        # a value it reads)
        uz = _uniform_zones(d, ax, n_zones)
        if uz is not None and uz[3]:
            errors.append(uz[3])

        def given(i):
            return uz[1][i] if uz is not None else has("d%s%d" % (ax, i))

        # i_type_<a> is 0, 1 or 2 (equal stretch rates, equal end spacings,
        # the start spacing d<a>1; grid_cartesian.f gcrt_type_range())
        it = "i_type_%s" % ax
        if has(it) and d.num(it) is not None \
                and int(d.num(it)) not in (0, 1, 2):
            errors.append("%s = %d is invalid (0 = equal stretch rates, 1 = "
                          "equal end spacings, 2 = start spacing d%s1; "
                          "refused)." % (it, int(d.num(it)), ax))
        itype = int(d.num(it)) if has(it) and d.num(it) is not None else 1

        if has(N):
            # --- explicit-count path (grid_cartesian.f gcrt_d0(), outline_n()) ---
            vN, vd0 = d.num(N), d.num(d0) if has(d0) else None
            type2 = itype == 2
            tr = None                  # the transitions outline_n() reads
            if type2:
                # i_type 2 requires the start spacing, the uniform spacing
                # and both transitions (gcrt_d0(): gkey_require)
                d1 = "d%s1" % ax
                for k in (d0, d1, t1, t2):
                    if not (tr_has(k) if k in trans else has(k)):
                        errors.append("%s 2 with %s needs %s, %s, %s and %s: %s "
                                      "is missing -- the program stops "
                                      "(\"Required input %s is missing\", "
                                      "grid_cartesian.f gcrt_d0())."
                                      % (it, N, d0, d1, t1, t2, k, k))
                if has(d0) and has(d1) and tr_has(t1) and tr_has(t2):
                    tr = (d.num(t1), d.num(t2))
            elif has(d0):
                if None not in (vN, vd0) and ext is not None \
                        and span is not None:
                    tol = _len_tol(span[0], span[1])
                    if vd0 * vN - tol > ext:
                        errors.append("%s*%s = %g exceeds the %s extent %g -- "
                                      "the program stops (\"%s is too large\", "
                                      "grid_cartesian.f dx0 block)."
                                      % (d0, N, vd0 * vN, ax, ext, d0))
                    elif abs(ext - vd0 * vN) <= tol:
                        tr = span      # the uniform zone is the whole axis
                    elif not (tr_has(t1) and tr_has(t2)):
                        errors.append("%s with %s covers only part of the %s "
                                      "extent, so the program requires both %s "
                                      "and %s (the required promotion of the "
                                      "grid_cartesian.f dx0 block)."
                                      % (d0, N, ax, t1, t2))
                    else:
                        tr = (d.num(t1), d.num(t2))
            elif n_zones == 1:
                tr = span
                if None not in (vN, ext) and int(vN) >= 1:
                    vd0 = ext / float(int(vN))
            elif n_zones == 3:
                errors.append("a given %s with %s needs %s, %s and %s (state "
                              "them, or omit %s for a computed count) -- the "
                              "program stops (grid_cartesian.f gcrt_d0())."
                              % (N, t1, d0, t1, t2, N))
            if (len(errors) == n_err and tr is not None and span is not None
                    and n_zones in (1, 3) and None not in (vN, vd0) + tuple(tr)
                    and vd0 != 0.0 and int(vN) >= 1):
                _outline_n_rules(d, ax, int(vN), vd0, span, tr, type2, errors)
        else:
            # --- computed-count path (grid_cartesian.f outline_s()) ---
            sd1 = "i_sd%s1" % ax
            if has(d0) and n_zones == 1:
                # one uniform zone of spacing d<a>0, its count computed from
                # the extent (grid_cartesian.f gcrt_d0())
                pass
            elif n_zones in (3, 5) and not (uz is not None and uz[3]):
                # the spacings at the ends of the core, d<a>2, d<a>3 (and
                # d<a>4 at the start of the second core): a uniform core has
                # them from the uniform-zone rule, a stretched one from the
                # deck (grid_cartesian.f five_zone block)
                for k in range(2, min(4, n_zones) + 1):
                    if not given(k):
                        errors.append("computed %s on %d %s zones: zone %d is "
                                      "not uniform and d%s%d is not given -- "
                                      "the program stops (\"you must specify "
                                      "d%s%d for this case\", "
                                      "grid_cartesian.f five_zone block)."
                                      % (N, n_zones, ax, 2 if k < 4 else 4,
                                         ax, k, ax, k))
                        break
            elif n_zones in (2, 4):
                for i in range(1, n_zones + 1):
                    if not (given(i) or given(i + 1)):
                        errors.append("computed %s with %d %s zones: zone %d "
                                      "has no spacing (give d%s%d or d%s%d; "
                                      "grid_cartesian.f zone_spacing block)."
                                      % (N, n_zones, ax, i, ax, i, ax, i + 1))
                    if not (uz[4][i] if uz is not None
                            else has("i_sd%s%d" % (ax, i))):
                        errors.append("computed %s with %d %s zones: i_sd%s%d "
                                      "is required: zone %d has no direction "
                                      "stated or from two stated end spacings "
                                      "(grid_cartesian.f zone_spacing block)."
                                      % (N, n_zones, ax, ax, i, i))
            if len(errors) == n_err:
                _outline_s_rules(d, ax, n_zones, span, errors)
            fac = "i_fac_%s" % ax
            if has(fac) and d.num(fac) is not None and int(d.num(fac)) < 0:
                errors.append("%s = %d is negative -- the program stops (\"%s "
                              "must be >= 0\")." % (fac, int(d.num(fac)), fac))

        if len(errors) == n_err:
            _unread_spacings(d, ax, n_zones, ext, itype, warns)

        # i_type promotion: required exactly when <a>_trans1 AND N<a> are
        # both present (grid_cartesian.f stretch_type block)
        if tr_has(t1) and has(N) and not has(it):
            errors.append("%s and %s both given but %s missing -- the program "
                          "stops (\"Required input %s is missing\")."
                          % (t1, N, it, it))

        if has("i_fac_%s" % ax) and has(N) and d.num(N) is not None:
            infos.append("i_fac_%s only constrains a COMPUTED %s; %s is given "
                         "explicitly here." % (ax, N, N))


def _switch(d, k, errors):
    if d.has(k) and d.num(k) is not None and int(d.num(k)) not in (0, 1):
        errors.append("%s = %d is invalid (0 or 1; refused)."
                      % (k, int(d.num(k))))


def _nonneg(d, k, errors):
    if d.has(k) and d.num(k) is not None and d.num(k) < 0:
        errors.append("%s = %g must be >= 0 (refused)." % (k, d.num(k)))


def _nonneg_i(d, k, errors):
    """An integer key's sign as the program tests it: on the value gkey_i()
    assigns, truncated toward zero (-0.5 reads as 0 and is admitted)."""
    if d.has(k) and d.num(k) is not None and int(d.num(k)) < 0:
        errors.append("%s = %d must be >= 0 (refused)." % (k, int(d.num(k))))


def topography_rules(d, i_topo, errors, warns, infos):
    """The range rules of grid_topography.f gtop_check() for the active source."""
    for k in ("i_smooth_edge", "i_periodic_x", "i_periodic_y"):
        _switch(d, k, errors)
    for k in ("n_edge_ring", "n_edge_pass", "n_filt_x", "n_filt_y"):
        _nonneg_i(d, k, errors)
    # the rings smooth_edge() walks stay on the mesh
    # (grid_topography.f gtop_build()), decided here when both lateral
    # counts are given
    counts = [d.num(k) if d.has(k) else None for k in ("Nx", "Ny")]
    ring, passes = d.ivalue("n_edge_ring"), d.ivalue("n_edge_pass")
    if None not in counts + [ring, passes] and d.ivalue("i_smooth_edge") == 1 \
            and passes > 0 and min(int(c) for c in counts) >= 1:
        nx, ny = (int(c) for c in counts)
        ring_max = min(nx, ny, max(nx + 1, ny + 2) // 2)
        if ring > ring_max:
            errors.append("n_edge_ring = %d exceeds %d, the most perimeter "
                          "rings of this mesh (min(Nx, Ny, max(Nx+1, Ny+2)/2) "
                          "with Nx = %d, Ny = %d) -- the program stops "
                          "(grid_topography.f gtop_build())."
                          % (ring, ring_max, nx, ny))
    if i_topo == 1:
        for r in ("lat_ref", "lon_ref"):
            if not d.has(r):
                errors.append("%s is required under i_grid 2, i_topo 1 (the "
                              "program stops: \"Required input %s is "
                              "missing\")." % (r, r))
        for k in ("i_rot_vtk", "i_elev_0", "i_y_uniform"):
            _switch(d, k, errors)
        for k in ("width_x", "width_y"):
            _nonneg(d, k, errors)
        idt = d.ivalue("i_dat_type")
        nfit = d.ivalue("n_fit")
        if idt is not None and idt not in (-1, 0, 1, 2):
            errors.append("i_dat_type = %d has no elevation reader (0 "
                          "GLOBE, +-1 SRTM/NASADEM, 2 custom raster; "
                          "refused)." % idt)
        if nfit is not None and nfit not in (1, 2, 3):
            errors.append("n_fit = %d is invalid (1 bilinear, 2 quadratic, 3 "
                          "cubic spline; refused)." % nfit)
        elif nfit is not None and nfit > 1 and idt in (-1, 1):
            errors.append("n_fit = %d with NASADEM/SRTM (i_dat_type = %d): the "
                          "program halts (high memory) for i_dat_type +-1 with "
                          "n_fit > 1 unless run with -f (grid_topography.f "
                          "srtm_fit block)." % (nfit, idt))
        if idt is not None and abs(idt) == 1:
            na = d.ivalue("n_arc")
            if na is not None and na not in (1, 3):
                errors.append("n_arc = %d is invalid (1 or 3 arc-seconds; "
                              "refused)." % na)
            elif na is not None and idt == 1 and na != 1:
                errors.append("n_arc = %d is invalid under i_dat_type 1 "
                              "(NASADEM is a 1 arc-second product; refused)."
                              % na)
        if idt == 2:
            for c in CUSTOM_REQ:
                if not d.has(c):
                    errors.append("custom data (i_dat_type 2) requires %s." % c)
            for c in ("Nx_dat", "Ny_dat"):
                if d.has(c) and d.num(c) is not None and int(d.num(c)) < 2:
                    errors.append("%s = %d must be >= 2: the raster spans two "
                                  "samples a side (refused)."
                                  % (c, int(d.num(c))))
            infos.append("custom data: terrain.dat must be a single-precision "
                         "float binary (Nx_dat x Ny_dat, lon fastest) present "
                         "at run time.")
        if d.has("n_geo_max") and d.num("n_geo_max") is not None \
                and int(d.num("n_geo_max")) < 1:
            errors.append("n_geo_max = %d must be >= 1 (refused)."
                          % int(d.num("n_geo_max")))
        if d.has("h_scale") and d.num("h_scale") is not None \
                and d.num("h_scale") <= 0.0:
            errors.append("h_scale = %g: the terrain height scale factor must "
                          "be > 0 (refused)." % d.num("h_scale"))
        if d.has("rot_coords") and d.num("rot_coords") is not None \
                and abs(d.num("rot_coords")) > 45.0:
            errors.append("rot_coords = %g: the program stops (\"Rotation "
                          "angle outside expected range -45 to 45\")."
                          % d.num("rot_coords"))
        if d.data_path is None:
            infos.append("no data_path line: grid_generation looks for the "
                         "elevation tiles in the working directory.")
    else:
        if not d.has("gauss_height"):
            errors.append("gauss_height is required under i_grid 2, i_topo 2 "
                          "(the program stops: \"Required input gauss_height "
                          "is missing\").")
        elif d.num("gauss_height") is not None and d.num("gauss_height") < 0:
            errors.append("gauss_height = %g must be >= 0 (the far field is "
                          "z0; refused)." % d.num("gauss_height"))
        wx, wy = d.value("gauss_width_x"), d.value("gauss_width_y")
        if None not in (wx, wy) and (wx < 0 or wy < 0 or (wx == 0 and wy == 0)):
            errors.append("gauss_width_x and gauss_width_y must be >= 0 and "
                          "not both 0 (refused).")
        elif None not in (wx, wy) and any(0 < w < 6.0 * _MAG_MIN for w in (wx, wy)):
            errors.append("gauss_width_x and gauss_width_y must each be 0 or at "
                          "least 1.0363E-76, six times the smallest stated "
                          "magnitude (grid_topography.f gtop_check(); refused).")
        ny = d.num("Ny") if d.has("Ny") else None
        if ny is not None and int(ny) == 1 and wy not in (None, 0.0):
            errors.append("a strictly 2D mesh (Ny = 1) takes gauss_width_y 0 "
                          "(refused).")


def _frame_phi_c(i_pole, lat_ref, lon_ref, colat, plon):
    """phi'_C, the frame latitude of the reference point in radians (the frames
    of coord_geometry.f cg_frame_set(), checked plan of issue #779 section 2): pole 1
    the latitude itself, pole 2 zero (the reference is the frame's origin), pole 3
    the latitude in the frame of the dipole axis at colatitude `colat` and east
    longitude `plon`, atan2(Z', hypot(X', Y')) with Z' the component along the
    axis."""
    d2r = math.pi / 180.0
    if i_pole == 1:
        return lat_ref * d2r
    if i_pole == 2:
        return 0.0
    cl, sl = math.cos(lat_ref * d2r), math.sin(lat_ref * d2r)
    v = (cl * math.cos(lon_ref * d2r), cl * math.sin(lon_ref * d2r), sl)
    ct, st = math.cos(colat * d2r), math.sin(colat * d2r)
    cp, sp = math.cos(plon * d2r), math.sin(plon * d2r)
    xp = cp * ct * v[0] + sp * ct * v[1] - st * v[2]
    yp = -sp * v[0] + cp * v[1]
    zp = cp * st * v[0] + sp * st * v[1] + ct * v[2]
    return math.atan2(zp, math.hypot(xp, yp))


def shell_rules(d, i_pole, errors, infos):
    """The rules of a shell deck (i_coord 1):
    grid_generation.f ggen_shell_frame() (the required keys, then
    coord_geometry.f cg_frame_set() in its order) and ggen_shell_nodes() on the
    stated extents."""
    req = ["lat_ref", "lon_ref", "R_earth"]
    if i_pole == 3:
        req += ["pole_colat", "pole_lon"]
    missing = [k for k in req if not d.has(k)]
    for k in missing:
        errors.append("%s is required under i_coord 1%s (the program stops: "
                      "\"Required input %s is missing\")."
                      % (k, ", i_pole 3" if k.startswith("pole_") else "", k))
    vals = {k: d.value(k) for k in ("lat_ref", "lon_ref", "x_ref", "y_ref",
                                    "rot_coords", "R_earth", "pole_colat",
                                    "pole_lon")}
    if i_pole != 3:
        vals["pole_colat"] = vals["pole_lon"] = 0.0
    if missing or None in vals.values():
        return
    a, lat, rot = vals["R_earth"], vals["lat_ref"], vals["rot_coords"]
    colat, plon = vals["pole_colat"], vals["pole_lon"]
    if not a > 0.0:
        errors.append("R_earth = %g: the radius of the shell must be positive "
                      "(coord_geometry.f cg_frame_set(); refused)." % a)
        return
    if not -90.0 <= lat <= 90.0:
        errors.append("lat_ref = %g lies outside [-90, 90] "
                      "(coord_geometry.f cg_frame_set(); refused)." % lat)
        return
    if i_pole != 2 and rot != 0.0:
        errors.append("rot_coords = %g at i_pole %d: a nonzero rotation implies "
                      "the rotated pole 2 (coord_geometry.f cg_frame_set(); "
                      "refused)." % (rot, i_pole))
        return
    if i_pole == 2 and abs(rot) > 45.0:
        errors.append("rot_coords = %g exceeds 45 degrees in magnitude "
                      "(coord_geometry.f cg_frame_set(); refused)." % rot)
        return
    if i_pole == 3 and not (0.0 <= colat <= 180.0 and 0.0 <= plon < 360.0):
        errors.append("the dipole pole (pole_colat = %g, pole_lon = %g) lies "
                      "outside colatitude [0, 180] or east longitude [0, 360) "
                      "(coord_geometry.f cg_frame_set(); refused)."
                      % (colat, plon))
        return
    phi_c = _frame_phi_c(i_pole, lat, vals["lon_ref"], colat, plon)
    if abs(phi_c) >= 0.5 * math.pi:
        errors.append("the reference point (lat_ref, lon_ref) lies at a pole "
                      "of the frame of i_pole %d, where the node-line scale "
                      "R_earth cos(phi'_C) vanishes (coord_geometry.f "
                      "cg_frame_set(); refused)." % i_pole)
        return
    # the node lines inside the frame (grid_generation.f ggen_shell_nodes()),
    # on the end nodes the extents state
    z = _extent(d, "z")
    if z is not None and not a + z[0] > 0.0:
        errors.append("the lowest z node %g lies at the radius R_earth + z = %g "
                      "m, which is not positive (grid_generation.f "
                      "ggen_shell_nodes(); refused)." % (z[0], a + z[0]))
    y = _extent(d, "y")
    if y is not None:
        for yv in y:
            phi = phi_c + (yv - vals["y_ref"]) / a
            if not abs(phi) < 0.5 * math.pi:
                errors.append("the y node y = %g m lies at the frame latitude "
                              "%.6g deg, at or beyond a pole of the frame "
                              "(grid_generation.f ggen_shell_nodes(); refused)."
                              % (yv, math.degrees(phi)))
    x = _extent(d, "x")
    if x is not None:
        for xv in x:
            dlam = (xv - vals["x_ref"]) / (a * math.cos(phi_c))
            if not abs(dlam) < math.pi:
                errors.append("the x node x = %g m lies %.6g deg of frame "
                              "longitude from the reference, outside the wrap "
                              "interval -180 .. 180 deg (grid_generation.f "
                              "ggen_shell_nodes(); refused)."
                              % (xv, math.degrees(dlam)))
    infos.append("a shell mesh (i_coord 1, i_pole %d): its grid.dat header is "
                 "generation 3, and the solver refuses the shell kind until the "
                 "shell kernels of issue #779 land." % i_pole)


def cross_deck_rules(d, deck, i_grid, i_topo, errors, warns, infos):
    """grid.inp against the solver deck (warmx.inp beside it or --deck)."""
    ig = deck_value(deck, "i_grid")
    if ig is not None and int(ig) != i_grid:
        errors.append("%s states i_grid %d but grid.inp builds i_grid %d -- the "
                      "solver deck and the mesh name one lower boundary (the "
                      "runners refuse the difference)." % (deck, int(ig), i_grid))
    if i_grid != 2:
        return

    # R_earth (issues #295, #299): the mesh deck's radius drapes the terrain
    # and is the authority; the solver deck states the same value.  It stays
    # a warning because only the operator can decide which deck moves.
    if i_topo == 1:
        deck_r = deck_value(deck, "R_earth")
        mesh_r = d.num("R_earth") if d.has("R_earth") else None
        if mesh_r is not None and deck_r is not None:
            if mesh_r != deck_r:
                warns.append("R_earth disagrees with the solver deck: grid.inp "
                             "gives %r, %s gives %r. The mesh drape and the "
                             "run's plate-carree / solar-zenith / Coriolis / "
                             "Chapman geometry then sit on different spheres "
                             "(issues #295, #299). The mesh deck's radius is "
                             "the authority -- it is the sphere the terrain "
                             "was cut from -- so give the solver deck that "
                             "same value, or re-drape the mesh on the deck's "
                             "value. The run does not start: the generation-2 "
                             "header carries the radius and the solver REFUSES "
                             "a deck that disagrees with it (issue #314)."
                             % (mesh_r, deck, deck_r))
            else:
                infos.append("R_earth %r matches %s (one sphere for the drape "
                             "and the run)." % (mesh_r, deck))
        elif mesh_r is None:
            msg = ("grid.inp gives no R_earth, so the generator default %r m "
                   "drapes this mesh." % R_EARTH_DEFAULT)
            if deck_r is not None and deck_r != R_EARTH_DEFAULT:
                warns.append(msg + " %s sets R_earth %r: give the same value "
                             "here, or the mesh and the run sit on different "
                             "spheres (issue #295). The run does not start: "
                             "the generation-2 header carries the generator "
                             "default and the solver REFUSES a deck that "
                             "disagrees with it (issue #314)." % (deck, deck_r))
            else:
                infos.append(msg)
        else:
            infos.append("R_earth %r drapes this mesh; %s sets none, so the "
                         "run ADOPTS the mesh's radius from the generation-2 "
                         "header before the parameter checks (issue #314) -- "
                         "one sphere without restating it." % (mesh_r, deck))

    # Periodic y (issues #379, #384): on a wrapped direction the two boundary
    # NODE rows of the terrain are one row of the lattice, and the solver
    # refuses any difference (grid_metrics.f metrics3()); the repair is
    # unambiguous and offline, so this is an ERROR.
    ny = deck_value(deck, "Ny")
    if ny is None and d.has("Ny"):
        ny = d.num("Ny")
    y_wrap = _wraps(deck, "y")
    y_uni = d.ivalue("i_y_uniform") if i_topo == 1 else 0
    y_per = d.ivalue("i_periodic_y")
    if y_wrap and ny is not None and int(ny) > 1:
        if y_per == 1:
            infos.append("i_periodic_y 1 with %s wrapping y (%s = 5): one "
                         "node row at the y wrap by construction, the interior "
                         "rows draped in y (issue #379)."
                         % (deck, "/".join(y_wrap)))
        elif y_uni == 1:
            infos.append("i_y_uniform 1 with %s wrapping y (%s = 5): the "
                         "boundary node rows of the drape coincide by "
                         "assignment (issue #379)." % (deck, "/".join(y_wrap)))
        else:
            fix = ("i_y_uniform 1 extrudes the profile of the y node row "
                   "nearest y_ref across every row (a y-uniform terrain); "
                   "i_periodic_y 1 sets the two boundary rows to their mean "
                   "and keeps the interior drape" if i_topo == 1 else
                   "i_periodic_y 1 sets the two boundary rows to their mean")
            errors.append("%s wraps y (%s = 5) with Ny %d, but grid.inp sets "
                          "%s. Without it the two boundary node rows "
                          "z_b(:,1) and z_b(:,Ny+1) differ, so the two cells "
                          "that share the wrap face read different terrain and "
                          "the solver refuses the mesh (issue #379). %s.  The "
                          "key is required whatever edge taper the deck "
                          "states, because a taper that already reaches "
                          "z_edge on both rows leaves the mean a bitwise no-op "
                          "(issue #384). grid_generation reports the residual "
                          "each wrap would carry."
                          % (deck, "/".join(y_wrap), int(ny),
                             "neither i_y_uniform 1 nor i_periodic_y 1"
                             if i_topo == 1 else "no i_periodic_y 1", fix))

    # Periodic x (issues #379, #384): the same lattice rule in x.
    x_wrap = _wraps(deck, "x")
    x_per = d.ivalue("i_periodic_x")
    if x_wrap and x_per != 1:
        errors.append("%s wraps x (%s = 5) but grid.inp does not set "
                      "i_periodic_x 1: the two boundary node columns z_b(1,:) "
                      "and z_b(Nx+1,:) are then whatever the source and the "
                      "edge taper left, and the solver refuses any residual "
                      "on a wrapped direction -- the written grid.dat is the "
                      "geometry the run integrates and no correction is "
                      "applied (issue #384). i_periodic_x 1 sets the two "
                      "columns to their mean at generation; it is required "
                      "whatever edge taper the deck states, because a taper "
                      "that already reaches z_edge on both columns leaves the "
                      "mean a bitwise no-op. grid_generation reports the "
                      "residual each wrap would carry."
                      % (deck, "/".join(x_wrap)))
    elif x_wrap:
        infos.append("i_periodic_x 1 with %s wrapping x (%s = 5): one node "
                     "column at the x wrap by construction (issue #379)."
                     % (deck, "/".join(x_wrap)))


def check(path, deck=None):
    """(errors, warns, infos, pending) for grid.inp at `path`.

    `deck` is the solver deck for the cross-deck rules; None looks for
    warmx.inp beside grid.inp, and no rule is applied when none is found.
    """
    errors, warns, infos, pending = [], [], [], []
    d = Deck(path)
    errors += d.text_errors
    for n, key in d.unknown:
        errors.append("line %d: the key %s names no parameter of "
                      "grid_generation (the program refuses the deck: "
                      "correct or delete the line)." % (n, key))
    for k in sorted({k for k, _n in d.repeats}, key=lambda k: d.lines[k]):
        warns.append("duplicate keyword '%s' in %s: grid_generation keeps "
                     "the last record, line %d (param_reader.f "
                     "read_params())." % (CANON[k], os.path.basename(path),
                                          d.lines[k]))
    for k in sorted(d.values):
        v = d.values[k]
        if "<" in v:
            pending.append(CANON[k])
            continue
        if outside_magnitudes(v):
            errors.append("%s = %s is neither 0 nor of a magnitude within "
                          "1.7272E-77 .. 5.7896E+76; state a value within them "
                          "(grid_keys.f gkey_read() refuses it)." % (CANON[k], v))
        elif num(v) is None:
            errors.append("%s = %s is not a Fortran real: grid_generation "
                          "reads deck values with an unguarded list-directed "
                          "read, so this token terminates the run (\"Bad real "
                          "number in item 1 of list input\"). The magnitude "
                          "suffix c/k/m is LOWERCASE only." % (CANON[k], v))

    i_grid = d.ivalue("i_grid")         # None for a placeholder: no class rules
    if i_grid is not None and i_grid not in (1, 2):
        errors.append("i_grid = %d is invalid (1 = Cartesian, 2 = "
                      "terrain-following; refused)." % i_grid)
        i_grid = None
    i_topo = d.ivalue("i_topo") if i_grid == 2 else None
    if i_grid == 2 and i_topo is not None and i_topo not in (1, 2):
        errors.append("i_topo = %d is invalid (1 = elevation data set, 2 = "
                      "Gaussian; refused)." % i_topo)
        i_topo = None
    # the coordinate (grid_generation.f): the program stops at each of these
    # before the class rule, so the rules after them are not judged
    i_coord = d.ivalue("i_coord")
    i_pole = None
    if i_coord is not None and i_coord not in (0, 1):
        errors.append("i_coord = %d is invalid (0 = planar, 1 = shell; "
                      "refused)." % i_coord)
        i_coord = None
    elif i_coord == 1 and i_grid == 2:
        errors.append("i_coord 1 (the shell) takes the flat lower boundary of "
                      "i_grid 1; i_grid 2 is not carried on the shell (issue "
                      "#779; refused).")
        i_coord = None
    elif i_coord == 1:
        i_pole = d.ivalue("i_pole")
        if i_pole is not None and i_pole not in (1, 2, 3):
            errors.append("i_pole = %d is invalid (1 = geographic, 2 = rotated "
                          "through the reference, 3 = the dipole axis; "
                          "refused)." % i_pole)
            i_coord = None
        elif i_pole is None:
            i_coord = None
    shell = i_coord == 1

    # class rule (grid_keys.f gkey_check_class()): a key of a class or source
    # the deck does not select is refused
    if i_grid is not None and (i_grid == 1 or i_topo is not None) \
            and i_coord is not None:
        active = {"A"}
        if i_grid == 2:
            active |= {"T", "D" if i_topo == 1 else "G"}
        if shell:
            active |= {"S"} | ({"P"} if i_pole == 3 else set())
        if shell or "D" in active:
            active.add("R")
        for k in sorted(d.values, key=lambda k: d.lines[k]):
            c = CLASS[k]
            if c not in active:
                errors.append("line %d: the key %s belongs to %s, which this "
                              "grid.inp does not select (refused)."
                              % (d.lines[k], CANON[k], OWNER[c]))
        if d.data_path is not None and not (i_grid == 2 and i_topo == 1):
            errors.append("line %d: data_path belongs to the elevation data "
                          "set (i_grid 2, i_topo 1), which this grid.inp does "
                          "not select (refused)." % d.data_path[1])

    if d.data_path is not None and "$" in d.data_path[0]:
        pending.append("data_path %s (a site key: terrain_data.sh fill "
                       "resolves it in the staged copy; the program refuses "
                       "an unexpanded one)" % d.data_path[0])

    # the numeric rules: the program stops at a value outside the magnitudes
    # before any of them (grid_keys.f gkey_read()), so none is judged then
    if not any(outside_magnitudes(v) for v in d.values.values() if "<" not in v):
        box_rules(d, errors, warns, infos)
        if i_grid == 2 and i_topo in (1, 2):
            topography_rules(d, i_topo, errors, warns, infos)
        if shell:
            shell_rules(d, i_pole, errors, infos)

    here = os.path.dirname(os.path.abspath(path))
    sd = deck if deck else os.path.join(here, "warmx.inp")
    if deck and not os.path.isfile(deck):
        errors.append("--deck %s does not exist." % deck)
    elif os.path.isfile(sd) and i_grid is not None \
            and (i_grid == 1 or i_topo in (1, 2)):
        cross_deck_rules(d, sd, i_grid, i_topo, errors, warns, infos)
    return errors, warns, infos, pending


def main(argv=None):
    p = argparse.ArgumentParser(
        description="Validate a grid.inp deck (mechanical rules only).",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("inp", help="path to grid.inp")
    p.add_argument("--deck", default=None,
                   help="solver deck for the cross-deck rules "
                        "(default: warmx.inp beside grid.inp)")
    args = p.parse_args(argv)
    if not os.path.isfile(args.inp):
        p.error("%s does not exist" % args.inp)

    errors, warns, infos, pending = check(args.inp, args.deck)
    print("== grid.inp check: %s ==" % args.inp)
    for e in errors:
        print("  ERROR  : " + e)
    for w in warns:
        print("  WARN   : " + w)
    for i in infos:
        print("  INFO   : " + i)
    if pending:
        print("  PENDING: %d unfilled placeholder(s): %s"
              % (len(pending), ", ".join(pending)))
    if not (errors or warns):
        print("  OK     : no mechanical errors or warnings.")
    print("result: %s (%d error, %d warn)"
          % ("FAIL" if errors else "PASS", len(errors), len(warns)))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
