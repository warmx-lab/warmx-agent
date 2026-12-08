"""Every refusal of grid_generation exits with status 1, prints its message and leaves no
grid.dat (doc/source/user/grid_generation.rst, Refusals).

Recurring task served: any edit of a refusal in grid_generation.f, grid_keys.f,
grid_cartesian.f or grid_topography.f, of the frame rules of a shell deck
(coord_geometry.f cg_frame_set(), which the program applies to a deck at i_coord 1),
or of the order in which the program reaches them.  Each row of REFUSALS below is one input that reaches one refusal: its deck text
(built from a base deck by adding or replacing records), its command-line arguments,
the files beside it and the fixed words of its message as a regular expression.  The
program compiled from the live source (gridgen_case.program) runs it in pytest's
tmp_path beside a stale grid.dat; the test asserts exit status 1, the message, and that
the stale grid.dat is gone (the program deletes it once its command line is accepted,
before it reads grid.inp) and none is written.  Two rows differ by contract: an unknown
command-line argument is refused before the deletion, so the stale file stays as it
was; an unreadable waypoints.inp line stops the program after grid.dat is written, so
the new grid.dat is there.

Not a row: the refusal of a node line that is not finite or not increasing
(grid_generation.f ggen_node_line()) and that of mesh nodes no tile covers
(grid_topography.f interp_SRTM_data()) are nets behind the rules that refuse each input
known to reach them: the box rules refuse a stretched zone or region whose count cannot
follow its direction (the rows ends_*_reverses*, rate_*, i_fac_reverses_zone,
type2_second_region_*), a
spacing with a key that the coordinates where its cells lie do not resolve
(spacing_below_rounding_*), a given count whose stretched region the coordinates do not
resolve (given_count_unresolved), and the two-cell zones that once reached
ggen_node_line() are built (test_gridgen_box.py test_two_cell_zone_from_both_end_spacings
and the given-count regions of one and two cells).  A net is not shown unreachable: it
stands for an input no rule anticipates, and such an input is given a rule and a row
here.  test_an_array_the_memory_cannot_hold_is_refused runs the program under an
address-space limit, which a row does not set.  Without a Fortran compiler the module
skips, naming the reason; under checks.sh on a site whose file names WARMX_MODULES it
fails instead (gridgen_case.program()).
"""
import os
import re
import resource
import subprocess

import numpy as np
import pytest

import gridgen_case as gc

NUM = r" *[-+0-9.Ee]+ *"

CART = """Nx 16
Ny 4
Nz 8
x0 -16000.0
x1 16000.0
y0 -4000.0
y1 4000.0
z0 0.0
z1 8000.0
"""
TERR = CART + "i_grid 2\nlon_ref 170.1\nlat_ref -43.6\n"
GAUSS = CART + "i_grid 2\ni_topo 2\ngauss_height 1000.0\ngauss_width_x 4000.0\n"
# a shell deck (i_coord 1) on the box of CART: the geographic pole, the radius the
# plasma side takes; the pole-3 form names the dipole pole by colatitude and east
# longitude
SHELL = CART + "i_coord 1\nlat_ref -43.6\nlon_ref 170.1\nR_earth 6371000.0\n"
SHELL3 = SHELL + "i_pole 3\npole_colat 9.7\npole_lon 287.2\n"
RASTER = TERR + """i_dat_type 2
lon_min_dat 169.0
lat_min_dat -44.0
delt_lon_dat 2.2
delt_lat_dat 0.8
Nx_dat 220
Ny_dat 80
"""
# the refusal of a zone of nonzero length within the rounding of its coordinates,
# 4 eps (L + max(|b0|, |b1|))
WITHIN = (r"lies within the rounding +8\.8818E-12 of its coordinates; lengthen the "
          r"zone or make its two ends equal$")
# the refusal of a stated value outside the magnitudes grid_generation admits
MAGNITUDE = (r"is neither 0 nor of a magnitude within 1\.7272E-77 \.\. 5\.7896E\+76; "
             r"state a value within them$")
# the refusal of a count above the count limit
ABOVE_LIMIT = (r"takes more than 999999 cells, the largest count grid\.dat stores; "
               r"raise the spacing or shorten the zone")
# one x axis on a 2-D box: the box rows state their x keys after it
BOX = "Ny 1\ny0 -500.0\ny1 500.0\nNz 4\nz0 0.0\nz1 4000.0\n"


def edit(base, add="", drop=(), dp=None):
    """base with the records of the keys in drop removed and the lines add appended;
    dp: the text after the blank line (None: no blank line)."""
    keep = [ln for ln in base.splitlines() if ln.split()[0] not in drop]
    text = "\n".join(keep + [ln for ln in add.splitlines() if ln]) + "\n"
    if dp is not None:
        text += "\n" + dp
    return text


def box(xkeys):
    return xkeys.strip() + "\n" + BOX


SRTM3 = TERR.replace("lon_ref 170.1", "lon_ref 6.5").replace(
    "lat_ref -43.6", "lat_ref 45.5") + "i_dat_type -1\nn_arc 3\n"

# id, deck text (None: no grid.inp), args, files, expected message (regular expression)
REFUSALS = [
    ("no_deck", None, (), (),
     r"ERROR: grid_generation: no grid\.inp in the working directory"),
    ("no_newline", CART.rstrip("\n"), (), (),
     r"ERROR: grid\.inp does not end with a newline; its last line would not be read"),
    ("long_line", "#" + "c" * 1100 + "\n" + CART, (), (),
     r"ERROR: grid\.inp line" + NUM + r"is longer than 1024 characters"),
    ("key_eq_value", CART.replace("Nz 8", "Nz = 8"), (), (),
     r'ERROR: grid\.inp line' + NUM + r': write "key value"; the form "key = value" '
     r'is not read'),
    ("token_with_eq", CART.replace("Nz 8", "Nz=8"), (), (),
     r'ERROR: grid\.inp line' + NUM + r': write "key value"'),
    ("dp_in_block", edit(TERR, "data_path ."), (), (),
     r"ERROR: grid\.inp line" + NUM + r": data_path must follow the blank line that "
     r"ends the keyword block"),
    ("after_blank", edit(CART, dp="Nz 16\n"), (), (),
     r"ERROR: grid\.inp line" + NUM + r": \S+ follows the blank line that ends the "
     r"keyword block and is never read"),
    ("second_dp", edit(TERR, dp="data_path .\ndata_path /tmp/\n"), (), (),
     r"ERROR: grid\.inp line" + NUM + r": a second data_path line"),
    ("dp_no_path", edit(TERR, dp="data_path\n"), (), (),
     r"ERROR: grid\.inp line" + NUM + r": data_path takes exactly one path"),
    ("dp_two_paths", edit(TERR, dp="data_path . /tmp/\n"), (), (),
     r"ERROR: grid\.inp line" + NUM + r": data_path takes exactly one path"),
    ("dp_dollar", edit(TERR, dp="data_path ${WARMX_TERRAIN_GLOBE}\n"), (), (),
     r"ERROR: grid\.inp line" + NUM + r": data_path holds an unexpanded site key "
     r"\(.*\); fill the staged copy with terrain_data\.sh fill"),
    ("dp_too_long", edit(TERR, dp="data_path /" + "p" * 520 + "\n"), (), (),
     r"ERROR: grid\.inp line" + NUM + r": data_path is longer than 512 characters "
     r"with its trailing /"),
    ("unknown_key", edit(CART, "foo_key 3"), (), (),
     r"ERROR: grid\.inp line" + NUM + r": the key foo_key names no parameter of "
     r"grid_generation"),
    ("unknown_count", edit(CART, "foo_key 3\nbar_key 4"), (), (),
     r"ERROR:" + NUM + r"key\(s\) of grid\.inp name no parameter of grid_generation: "
     r"correct or delete each line"),
    ("no_value", edit(CART, "Nz"), (), (),
     r"Error in read_params: input keyword .* has no value"),
    ("i_grid", edit(CART, "i_grid 3"), (), (),
     r"ERROR: grid\.inp i_grid =" + NUM + r"is invalid \(1 = Cartesian, 2 = "
     r"terrain-following\)"),
    ("i_topo", edit(TERR, "i_topo 3"), (), (),
     r"ERROR: grid\.inp i_topo =" + NUM + r"is invalid \(1 = elevation data set, "
     r"2 = Gaussian\)"),
    ("topo_key_cart", edit(CART, "n_filt_x 2"), (), (),
     r"ERROR: grid\.inp: the key n_filt_x belongs to the topography \(i_grid 2\), "
     r"which this grid\.inp does not select"),
    ("dataset_key_gauss", edit(GAUSS, "lon_ref 170.1"), (), (),
     r"ERROR: grid\.inp: the key lon_ref belongs to the elevation data set "
     r"\(i_grid 2, i_topo 1\) or the shell coordinate \(i_coord 1\), which this "
     r"grid\.inp does not select"),
    ("dataset_only_key_gauss", edit(GAUSS, "h_scale 0.5"), (), (),
     r"ERROR: grid\.inp: the key h_scale belongs to the elevation data set "
     r"\(i_grid 2, i_topo 1\), which this grid\.inp does not select"),
    ("georef_key_cart", edit(CART, "R_earth 6371000.0"), (), (),
     r"ERROR: grid\.inp: the key R_earth belongs to the elevation data set "
     r"\(i_grid 2, i_topo 1\) or the shell coordinate \(i_coord 1\), which this "
     r"grid\.inp does not select"),
    ("gauss_key_dataset", edit(TERR, "gauss_height 100.0"), (), (),
     r"ERROR: grid\.inp: the key gauss_height belongs to the Gaussian source "
     r"\(i_grid 2, i_topo 2\), which this grid\.inp does not select"),
    ("dp_cart", edit(CART, dp="data_path .\n"), (), (),
     r"ERROR: grid\.inp: data_path belongs to the elevation data set \(i_grid 2, "
     r"i_topo 1\), which this grid\.inp does not select"),
    ("dp_gauss", edit(GAUSS, dp="data_path .\n"), (), (),
     r"ERROR: grid\.inp: data_path belongs to the elevation data set"),
    ("flag_o", CART, ("-o",), (),
     r"ERROR: grid_generation: the flag -o applies to an elevation data set "
     r"\(i_grid 2, i_topo 1\)"),
    ("flag_f", GAUSS, ("-f",), (),
     r"ERROR: grid_generation: the flag -f applies to an elevation data set"),
    ("flag_g", CART, ("-g",), (),
     r"ERROR: grid_generation: the flag -g applies to an elevation data set"),
    ("flag_g_without_v", TERR, ("-g",), (),
     r"ERROR: grid_generation: the flag -g selects tiles for the previews and "
     r"needs -v"),
    ("unknown_arg", CART, ("-x",), (),
     r"ERROR: grid_generation: unknown argument -x; it reads \./grid\.inp "
     r"\(flags: -v, -o, -f, -g\)"),
    ("positional_arg", CART, ("grid.inp",), (),
     r"ERROR: grid_generation: unknown argument grid\.inp; it reads \./grid\.inp"),
    # ---- the box
    ("no_extent", edit(CART, drop=("y0", "y1")), (), (),
     r"Error: you have not specified y0, y1, or yL"),
    ("x1_le_x0", CART.replace("x0 -16000.0", "x0 16000.0").replace(
        "x1 16000.0", "x1 -16000.0"), (), (),
     r"ERROR: grid\.inp: x1 \(" + NUM + r"\) must exceed x0 \(" + NUM + r"\)"),
    ("count_lt_1", CART.replace("Nx 16", "Nx 0"), (), (),
     r"ERROR: grid\.inp Nx = 0 lies outside 1 \.\. 999999, the largest count "
     r"grid\.dat stores; state a count within them"),
    # the count limit plus one: refused before the node line is allocated
    ("count_above_limit", CART.replace("Nx 16", "Nx 1000000"), (), (),
     r"ERROR: grid\.inp Nx = 1000000 lies outside 1 \.\. 999999, the largest count "
     r"grid\.dat stores; state a count within them"),
    # an integer key whose value truncated toward zero is no default integer: a
    # count and a flag, each refused by the key reader before its conversion
    ("count_above_range", CART.replace("Nx 16", "Nx 3.0e9"), (), (),
     r"ERROR: grid\.inp: the integer key Nx = +3\.0000E\+09 lies outside the range "
     r"-2147483648 \.\. 2147483647; state a value within it"),
    ("flag_above_range", box("x0 0.0\nx1 10000.0\ndx1 100.0\ni_sdx1 4294967296"),
     (), (),
     r"ERROR: grid\.inp: the integer key i_sdx1 = +4\.2950E\+09 lies outside the "
     r"range -2147483648 \.\. 2147483647; state a value within it"),
    # a stated value other than 0 outside the magnitudes 2**-255 .. 2**255: NaN and
    # an infinity (the list read takes both), the value above the ceiling, the
    # largest real, and the value below the floor (the floor and the ceiling
    # themselves are admitted: test_gridgen_box.py)
    ("real_nan", box("x0 0.0\nx1 1000.0\ndx1 NaN\ni_sdx1 0"), (), (),
     r"(?m)ERROR: grid\.inp: the key dx1 = +NaN " + MAGNITUDE),
    ("real_inf", box("x0 0.0\nx1 1000.0\ndx1 Inf\ni_sdx1 0"), (), (),
     r"(?m)ERROR: grid\.inp: the key dx1 = +Infinity " + MAGNITUDE),
    ("real_above_ceiling", box("x0 0.0\nx1 5.789604461865811e+76\ndx0 500.0"),
     (), (),
     r"(?m)ERROR: grid\.inp: the key x1 = +5\.7896E\+076 " + MAGNITUDE),
    ("real_largest", box("x0 -1.7976931348623157e308\nx1 0.0\ndx0 500.0"), (), (),
     r"(?m)ERROR: grid\.inp: the key x0 = -1\.7977E\+308 " + MAGNITUDE),
    ("real_below_floor", box("x0 0.0\nx1 1000.0\ndx0 1.7272337110188887e-77"),
     (), (),
     r"(?m)ERROR: grid\.inp: the key dx0 = +1\.7272E-077 " + MAGNITUDE),
    ("gauss_width_below_its_floor", edit(GAUSS, "gauss_width_y 1.0e-76"), (), (),
     r"ERROR: grid\.inp gauss_width_x and gauss_width_y must each be 0 or at least "
     r"1\.0363E-76 \(six times the smallest stated magnitude\); raise the width"),
    ("i_type", box("Nx 16\nx0 0.0\nx1 20000.0\nx_trans1 4000.0\nx_trans2 16000.0\n"
                   "dx0 1000.0\ni_type_x 3"), (), (),
     r"ERROR: grid\.inp i_type_x = *3 * is invalid \(0 = equal stretch rates, "
     r"1 = equal end spacings, 2 = start spacing dx1\)"),
    ("i_type_missing", box("Nx 16\nx0 0.0\nx1 20000.0\nx_trans1 4000.0\n"
                           "x_trans2 16000.0\ndx0 1000.0"), (), (),
     r"Error: Required input i_type_x *is missing"),
    ("i_sd_outside", box("x0 0.0\nx1 8000.0\nx_trans1 4000.0\ndx1 500.0\ndx2 500.0\n"
                         "i_sdx1 0\ni_sdx2 2"), (), (),
     r"ERROR: grid\.inp: zone" + NUM + r"of the x axis has no stretching direction "
     r"\(i_sdx2 =" + NUM + r"; give -1, 0 or 1\)"),
    # the least integer, whose absolute value overflows the default integer
    ("i_sd_least_integer", box("x0 0.0\nx1 12000.0\nx_trans1 3000.0\n"
                               "x_trans2 9000.0\ndx2 400.0\nsfx_max 1.1\n"
                               "i_sdx1 -2147483648"), (), (),
     r"ERROR: grid\.inp: zone 1 of the x axis has no stretching direction "
     r"\(i_sdx1 = -2147483648; give -1, 0 or 1\)"),
    ("dx0_i_sdx1", box("x0 0.0\nx1 8000.0\nx_trans1 2000.0\nx_trans2 6000.0\n"
                       "dx0 500.0\ni_sdx1 0"), (), (),
     r"Error: Bad input for i_sdx1 when dx0 is also input"),
    ("dx0_i_sdx2", box("x0 0.0\nx1 8000.0\nx_trans1 2000.0\nx_trans2 6000.0\n"
                       "dx0 500.0\ni_sdx2 1"), (), (),
     r"Error: Bad input for i_sdx2 when dx0 is also input"),
    ("dx0_i_sdx3", box("x0 0.0\nx1 8000.0\nx_trans1 2000.0\nx_trans2 6000.0\n"
                       "dx0 500.0\ni_sdx3 -1"), (), (),
     r"Error: Bad input for i_sdx3 when dx0 is also input"),
    ("one_zone_dx0_i_sd", box("x0 0.0\nx1 10000.0\ndx0 500.0\ni_sdx1 -1"), (), (),
     r"Error: Bad input for i_sdx1 when dx0 is also input"),
    ("zero_stretched_cells", box("Nx 400\nxL 100000.0\nx_trans1 -40000.0\n"
                                 "x_trans2 40000.0\ndx0 200.0\ni_type_x 1"), (), (),
     r"ERROR: grid\.inp: the x axis has *0 * stretched cell\(s\) for two stretched "
     r"regions; raise Nx or move x_trans1, x_trans2"),
    ("one_stretched_cell", box("Nx 9\nx0 0.0\nx1 10000.0\nx_trans1 1000.0\n"
                               "x_trans2 9000.0\ndx0 1000.0\ni_type_x 1"), (), (),
     r"ERROR: grid\.inp: the x axis has" + NUM + r"stretched cell\(s\) for two "
     r"stretched regions"),
    ("one_flank_no_cell", box("Nx 16\nx0 0.0\nx1 20000.0\nx_trans1 4000.0\n"
                              "x_trans2 20000.0\ndx0 1000.0\ni_type_x 1"), (), (),
     r"ERROR: grid\.inp: the x axis has 0 stretched cell\(s\) for one stretched "
     r"region; raise Nx or move x_trans1, x_trans2"),
    ("count_without_dx0", box("Nx 100\nx0 0.0\nx1 10000.0\nx_trans1 2000.0\n"
                              "x_trans2 8000.0\ndx2 100.0\ni_type_x 1"), (), (),
     r"ERROR: grid\.inp: a given Nx with x_trans1 needs dx0, x_trans1 and x_trans2 "
     r"\(state them, or omit Nx for a computed count\)"),
    ("dx0_zero", box("Nx 16\nx0 0.0\nx1 20000.0\nx_trans1 4000.0\nx_trans2 16000.0\n"
                     "dx0 0.0\ni_type_x 1"), (), (),
     r"ERROR: grid\.inp dx0 =" + NUM + r"must be > 0"),
    ("dx1_zero", box("x0 0.0\nx1 8000.0\ndx1 0.0\ni_sdx1 0"), (), (),
     r"ERROR: grid\.inp dx1 =" + NUM + r"must be > 0"),
    ("i_fac_zone_count", box("x0 -800.0\nx1 338000.0\nx_trans1 0.0\nx_trans2 8000.0\n"
                             "dx0 100.0\nsfx_max 1.1\ni_fac_x 64"), (), (),
     r"ERROR: grid\.inp: i_fac_x =" + NUM + r"leaves zone" + NUM + r"of the x axis "
     r"with" + NUM + r"cell\(s\); lower i_fac_x or state Nx"),
    # two zones, which admit no stated count: zone 1 of 310 m contracting to dx2 100
    # at 1.1 (3 cells) beside 80 uniform cells, 83 rounded by i_fac_x 64 down by 19
    ("i_fac_zone_count_two_zones", box("x0 -310.0\nx_trans1 0.0\nx1 8000.0\n"
                                       "dx2 100.0\ni_sdx1 -1\ni_sdx2 0\n"
                                       "sfx_max 1.1\ni_fac_x 64"), (), (),
     r"(?m)ERROR: grid\.inp: i_fac_x = 64 leaves zone 1 of the x axis with -16 "
     r"cell\(s\); lower i_fac_x$"),
    ("multizone_count", box("Nx 30\nx0 0.0\nx1 20000.0\nx_trans1 3000.0\n"
                            "x_trans2 6000.0\nx_trans3 9000.0\nx_trans4 12000.0\n"
                            "dx0 1000.0"), (), (),
     r"(?m)ERROR: grid\.inp: Nx is stated on 5 x zones; a count is stated on one "
     r"zone or three, and computed from sfx_max on the others: omit Nx$"),
    # a count on two zones, refused by the same layout rule before gcrt_d0()
    # asks for a third zone's transition
    ("count_two_zones", box("Nx 16\nx0 0.0\nx1 8000.0\nx_trans1 4000.0\n"
                            "dx1 500.0\ni_sdx1 0\ni_sdx2 0\ni_type_x 1"), (), (),
     r"(?m)ERROR: grid\.inp: Nx is stated on 2 x zones; a count is stated on one "
     r"zone or three, and computed from sfx_max on the others: omit Nx$"),
    # dx0 on two zones, refused before gcrt_d0() promotes x_trans2
    ("dx0_two_zones", box("x0 0.0\nx1 8000.0\nx_trans1 4000.0\ndx0 500.0"), (), (),
     r"(?m)ERROR: grid\.inp: dx0 is stated on 2 x zones; dx0 spaces one zone or "
     r"the core of three: omit dx0 and state the spacings of the zones, "
     r"dx1 \.\. dx3$"),
    ("dx0_four_zones", box("x0 0.0\nx1 8000.0\nx_trans1 2000.0\nx_trans2 4000.0\n"
                           "x_trans3 6000.0\ndx0 500.0"), (), (),
     r"(?m)ERROR: grid\.inp: dx0 is stated on 4 x zones; .*, dx1 \.\. dx5$"),
    ("dx0_core_differs", box("x0 0.0\nx1 8000.0\nx_trans1 2000.0\n"
                             "x_trans2 6000.0\ndx0 500.0\ndx3 400.0"), (), (),
     r"(?m)ERROR: grid\.inp: dx0 =" + NUM + r"and dx3 =" + NUM + r"both state the "
     r"spacing of the core of the three x zones; state the core's spacing once$"),
    ("trans_after_absent", box("x0 0.0\nx1 8000.0\nx_trans1 2000.0\n"
                               "x_trans3 6000.0\ndx1 500.0\ni_sdx1 0\ni_sdx2 0"),
     (), (),
     r"(?m)ERROR: grid\.inp: x_trans3 is stated without x_trans2 \(the "
     r"transitions of an axis are read in order from x_trans1\); state x_trans2 "
     r"or omit x_trans3$"),
    ("trans_after_two_absent", box("x0 0.0\nx1 8000.0\nx_trans1 -9999.0\n"
                                   "x_trans3 6000.0\ndx1 500.0\ni_sdx1 0"), (), (),
     r"(?m)ERROR: grid\.inp: x_trans3 is stated without x_trans1 \.\. x_trans2 "
     r"\(.*\); state x_trans1 \.\. x_trans2 or omit x_trans3$"),
    ("core_no_spacing", box("x0 0.0\nx1 8000.0\nx_trans1 2000.0\nx_trans2 6000.0"),
     (), (),
     r"(?m)ERROR: grid\.inp: zone 2 of the x axis is uniform and neither dx2 nor "
     r"dx3 is stated; state dx2, dx3 or dx0$"),
    # the same core beside a stated i_sdx1 1, which dx0 contradicts: the remedy
    # names the core's spacings only (dx0 would be refused, "Bad input for i_sdx1")
    ("core_no_spacing_dx0_contradicted", box("x0 0.0\nx1 8000.0\nx_trans1 2000.0\n"
                                             "x_trans2 6000.0\ni_sdx1 1\ndx1 100.0"),
     (), (),
     r"(?m)ERROR: grid\.inp: zone 2 of the x axis is uniform and neither dx2 nor "
     r"dx3 is stated; state dx2 or dx3$"),
    ("core_stretched_no_dx2", box("x0 0.0\nx1 8000.0\nx_trans1 2000.0\n"
                                  "x_trans2 6000.0\ndx3 500.0\ni_sdx2 1"), (), (),
     r"Error: you must specify dx2 for this case"),
    # one stretched zone and no spacing: before this rule it reached the
    # INTERNAL ERROR guard of zone_count() (a NaN count; SIGFPE in debug)
    ("stretched_no_spacing", box("x0 0.0\nx1 8000.0\ni_sdx1 1"), (), (),
     r"(?m)ERROR: grid\.inp: zone 1 of the x axis is stretched \(i_sdx1 = 1\) "
     r"and has no end spacing; state dx1 or dx2$"),
    ("trans_decreasing", box("x0 0.0\nx1 20000.0\nx_trans1 12000.0\nx_trans2 8000.0\n"
                             "dx0 1000.0"), (), (),
     r"ERROR: grid\.inp: x_trans2 \( *8\.000000E\+03\) must lie in +1\.200000E\+04 "
     r"\.\. +2\.000000E\+04 \(the extent, after the transitions before it\)"),
    ("trans_outside", box("x0 0.0\nx1 20000.0\nx_trans1 -2000.0\nx_trans2 10000.0\n"
                          "dx0 500.0"), (), (),
     r"ERROR: grid\.inp: x_trans1 \( *-2\.000000E\+03\) must lie in "
     r"+0\.000000E\+00 \.\. +2\.000000E\+04"),
    ("type2_region_short", box("Nx 40\nx0 0.0\nx1 10000.0\nx_trans1 150.0\n"
                               "x_trans2 5000.0\ndx0 200.0\ndx1 50.0\ni_type_x 2"),
     (), (),
     r"ERROR: grid\.inp: i_type_x 2 needs x_trans1 - x0 \( *1\.500000E\+02\) to "
     r"exceed dx0 \( *[-+0-9.E]+\) and dx1 \( *5\.000000E\+01\)"),
    ("type2_no_second_cell", box("Nx 12\nx0 0.0\nx1 3369.0\nx_trans1 369.0\n"
                                 "x_trans2 1369.0\ndx0 125.0\ndx1 64.0\ni_type_x 2"),
     (), (),
     r"ERROR: grid\.inp: i_type_x 2 gives the start region 4 cell\(s\) and the "
     r"uniform zone 8, which leave the second stretched region no cell; state "
     r"Nx >= 13"),
    # a start spacing dx1 above dx0 by more than the rounding of 1: the start region
    # of 3000 m from dx1 1000 m to dx0 1e-14 m takes nint(1 + ln(1e-17)/ln(2/3)) = 98
    # cells, its logarithm taken of the quotient dx0/dx1 (log_1p())
    ("type2_start_spacing_far_below_dx1", box("Nx 30\nx0 0.0\nx1 12000.0\n"
                                              "x_trans1 3000.0\nx_trans2 3000.0\n"
                                              "dx0 1.0e-14\ndx1 1000.0\ni_type_x 2"),
     (), (),
     r"ERROR: grid\.inp: i_type_x 2 gives the start region 98 cell\(s\) and the "
     r"uniform zone 0, which leave the second stretched region no cell; state "
     r"Nx >= 99"),
    ("type2_count_fixed", "Ny 90\ny0 0.0\ny1 10000.0\ny_trans1 3000.0\n"
     "y_trans2 10000.0\ndy0 100.0\ndy1 400.0\ni_type_y 2\nNx 4\nx0 0.0\nx1 4000.0\n"
     "Nz 4\nz0 0.0\nz1 4000.0\n", (), (),
     r"ERROR: grid\.inp: i_type_y 2 gives the start region 14 cell\(s\) and the "
     r"uniform zone 70, and y_trans2 = y1 leaves no other; state Ny = 84"),
    ("type2_needs_dx1", box("Nx 24\nx0 0.0\nx1 3369.0\nx_trans1 369.0\n"
                            "x_trans2 1369.0\ndx0 125.0\ni_type_x 2"), (), (),
     r"Error: Required input dx1 *is missing"),
    ("ends_between", box("x0 0.0\nx1 300.0\ndx1 100.0\ndx2 400.0"), (), (),
     r"(?m)ERROR: grid\.inp: zone 1 of the x axis \(length +3\.0000E\+02\) cannot hold "
     r"its end spacings +1\.0000E\+02 and +4\.0000E\+02 \(it needs a length above "
     r"both\); lengthen the zone or lower the spacings$"),
    # two equal known spacings, 99.5 passed on by the uniform zone 1 and dx3 99.5, over
    # 50 m: the zone is shorter than its spacing, so not uniform, whatever i_sdx2 states
    ("ends_equal_shorter", box("x0 0.0\nx1 10000.0\nx_trans1 9950.0\ndx1 100.0\n"
                               "dx2 100.0\ndx3 99.5\ni_sdx1 0\ni_sdx2 1"), (), (),
     r"ERROR: grid\.inp: zone 2 of the x axis \(length +5\.0000E\+01\) cannot hold "
     r"its end spacings +9\.9500E\+01 and +9\.9500E\+01"),
    ("ends_short_contracting", box("x0 0.0\nx1 10000.0\nx_trans1 9950.0\ndx1 100.0\n"
                                   "dx2 100.0\ndx3 60.0\ni_sdx1 0\ni_sdx2 -1"), (), (),
     r"ERROR: grid\.inp: zone 2 of the x axis \(length +5\.0000E\+01\) cannot hold "
     r"its end spacings"),
    # 2000 to 250 over 2100 m: s = 100/1850, the real count 1 + ln(1/8)/ln(s) = 1.71
    # rounds down to 1 where the cells shrink, and one cell of 2000 does not reach 2100
    # (the next count, 2 cells, would end on 100, below 250)
    ("ends_shrink_one_cell_reverses",
     box("x0 0.0\nx_trans1 2100.0\nx1 22100.0\ndx1 2000.0\ndx2 250.0\n"
         "i_sdx2 0"), (), (),
     r"(?m)ERROR: grid\.inp: zone 1 of the x axis \(length +2\.1000E\+03\) cannot shrink "
     r"from its end spacing +2\.0000E\+03 to +2\.5000E\+02 in a whole number of cells: "
     r"its count 1 makes the cells grow from the first; make the two spacings differ "
     r"more or change the zone length$"),
    # 1000 to 500 over a length 1e-10 above 1000, beyond its rounding: the real count is
    # just above 1, rounded down to 1 cell, which falls short of the length (the next
    # count would end on a cell of 1e-10)
    ("ends_shrink_reverses_by_rounding",
     box("x0 0.0\nx_trans1 1000.0000000000999\nx1 21000.0000000001\ndx1 1000.0\n"
         "dx2 500.0\ni_sdx2 0"), (), (),
     r"ERROR: grid\.inp: zone 1 of the x axis \(length +1\.0000E\+03\) cannot shrink "
     r"from its end spacing +1\.0000E\+03 to +5\.0000E\+02 in a whole number of cells: "
     r"its count 1 makes the cells grow from the first"),
    # 2650 m from 500 at 1.02: the rate needs ceil(5.09) = 6 cells, 6*500 > 2650
    ("rate_no_count", box("x0 0.0\nx1 10000.0\nx_trans1 2650.0\nx_trans2 7350.0\n"
                          "dx0 500.0\nsfx_max 1.02"), (), (),
     r"ERROR: grid\.inp: zone 1 of the x axis \(length +2\.6500E\+03\) cannot grow "
     r"from its spacing +5\.0000E\+02 at a rate of at most sfx_max = +1\.0200E\+00: no "
     r"whole number of cells both grows from it and stays within that rate; "
     r"lengthen the zone, raise sfx_max or lower the spacing"),
    # one cell of 50 m after a spacing of 99.5: it would shrink from it at any rate
    ("rate_zone_shorter_than_spacing", box("x0 0.0\nx1 10000.0\nx_trans1 9950.0\n"
                                           "dx1 100.0\ndx2 100.0\ni_sdx1 0\n"
                                           "i_sdx2 1"), (), (),
     r"(?m)ERROR: grid\.inp: zone 2 of the x axis \(length +5\.0000E\+01\) cannot grow "
     r"from its spacing +9\.9500E\+01 at a rate of at most sfx_max = +1\.0200E\+00: no "
     r"whole number of cells both grows from it and stays within that rate; "
     r"lengthen the zone or lower the spacing$"),
    # the same zone under a rate of 1e76: the refusal prints the rate in full (a
    # fixed-point field of nine columns would print asterisks)
    ("rate_zone_shorter_at_a_large_rate", box("x0 0.0\nx1 10000.0\nx_trans1 9950.0\n"
                                              "dx1 100.0\ndx2 100.0\ni_sdx1 0\n"
                                              "i_sdx2 1\nsfx_max 1.0e76"), (), (),
     r"(?m)ERROR: grid\.inp: zone 2 of the x axis \(length +5\.0000E\+01\) cannot grow "
     r"from its spacing +9\.9500E\+01 at a rate of at most sfx_max = +1\.0000E\+76: no "
     r"whole number of cells both grows from it and stays within that rate; "
     r"lengthen the zone or lower the spacing$"),
    # zone 3 of 1500 m between two refined zones of 500: its half of 750 needs 2 cells
    ("rate_zone_3_part", box("x0 0.0\nx1 60000.0\nx_trans1 20000.0\nx_trans2 30000.0\n"
                             "x_trans3 31500.0\nx_trans4 41500.0\ndx2 500.0\n"
                             "dx4 500.0\nsfx_max 1.04"), (), (),
     r"ERROR: grid\.inp: zone 3 \(up to its midpoint\) of the x axis \(length "
     r"+7\.5000E\+02\) cannot grow from its spacing +5\.0000E\+02 at a rate of at "
     r"most sfx_max = +1\.0400E\+00"),
    # zone 3 of 1.5*dx2: its half of 375 m is shorter than dx2
    ("rate_zone_3_narrow", box("x0 0.0\nx1 100000.0\nx_trans1 20000.0\n"
                               "x_trans2 30000.0\nx_trans3 30750.0\nx_trans4 40000.0\n"
                               "dx2 500.0\ndx4 500.0\nsfx_max 1.04"), (), (),
     r"(?m)ERROR: grid\.inp: zone 3 \(up to its midpoint\) of the x axis \(length "
     r"+3\.7500E\+02\) cannot grow from its spacing +5\.0000E\+02 at a rate of at "
     r"most sfx_max = +1\.0400E\+00: .*; lengthen the zone or lower the spacing$"),
    # zone 3 of 800 m stated uniform: its first half of 400 m is one cell of 400 (the
    # count of 400/500 rounded up), and the second half, 400 m, is not longer than dx4
    ("ends_zone_3_shorter_than_its_far_spacing",
     box("x0 0.0\nx1 100000.0\nx_trans1 20000.0\nx_trans2 30000.0\n"
         "x_trans3 30800.0\nx_trans4 40000.0\ndx2 500.0\ndx4 500.0\ni_sdx3 0"), (), (),
     r"ERROR: grid\.inp: zone 3 \(past its midpoint\) of the x axis \(length "
     r"+4\.0000E\+02\) cannot hold its end spacings +4\.0000E\+02 and +5\.0000E\+02"),
    # dx2 1e-12 at x_trans1 3000: 4 eps*3000 = 2.6645e-12 is the rounding of the
    # coordinates there, where zone 1 shrinks to dx2 (before the count of the core)
    ("spacing_below_rounding_stretched", box("x0 0.0\nx1 12000.0\nx_trans1 3000.0\n"
                                             "x_trans2 9000.0\ndx2 1.0e-12"), (), (),
     r"(?m)ERROR: grid\.inp: dx2 = +1\.0000E-12 spaces zone 1 of the x axis at or below the "
     r"rounding +2\.6645E-12 of its coordinates where its cells lie; raise dx2$"),
    # a uniform zone of 1e-6 m at 1e6 m in cells of 1e-10: 4 eps*(1e6 + 1e-6) is the
    # rounding of its coordinates, 8.8818e-10, across the zone
    ("spacing_below_rounding_uniform", box("x0 1000000.0\nx1 1000000.000001\n"
                                           "dx1 1.0e-10\ni_sdx1 0"), (), (),
     r"(?m)ERROR: grid\.inp: dx1 = +1\.0000E-10 spaces zone 1 of the x axis at or below the "
     r"rounding +8\.8818E-10 of its coordinates where its cells lie; raise dx1$"),
    # a spacing a uniform zone passes on keeps its key: dx3 1e-11 stated at x_trans2
    # 9000 (4 eps*9000 = 7.9936e-12 there) is passed to x_trans1 3000 by the uniform
    # core; zone 1 shrinks to it at 3000, where 4 eps*3000 = 2.6645e-12, so zone 2
    # (uniform, its cells across 3000 .. 9000) is the first refused, naming dx3
    ("spacing_below_rounding_passed", box("x0 0.0\nx1 12000.0\nx_trans1 3000.0\n"
                                          "x_trans2 9000.0\ndx3 5.0e-12"), (), (),
     r"(?m)ERROR: grid\.inp: dx3 = +5\.0000E-12 spaces zone 2 of the x axis at or below the "
     r"rounding +7\.9936E-12 of its coordinates where its cells lie; raise dx3$"),
    # the refit a uniform zone lays is judged as its key: zone 1, 2.6 dx1 long below 2**20
    # at dx1 = 1.01*2**-30, is 3 cells of 8.149e-10, at or below 4 eps*2**20 = 2**-30 =
    # 9.3132e-10 across it
    ("spacing_below_rounding_refit", box("x0 1048575.9999999976\nx_trans1 1048576.0\n"
                                         "x1 1048586.0\ndx1 9.406358003616333e-10\n"
                                         "i_sdx1 0\ni_sdx2 1\nsfx_max 1.5"), (), (),
     r"(?m)ERROR: grid\.inp: the spacing +8\.1491E-10 that zone 1 refits from dx1 spaces "
     r"zone 1 of the x axis at or below the rounding +9\.3132E-10 of its coordinates where "
     r"its cells lie; raise dx1$"),
    # its mirror image about 0: the last zone, uniform from dx2 above -2**20, refused alike
    ("spacing_below_rounding_refit_last", box("x0 -1048586.0\nx_trans1 -1048576.0\n"
                                              "x1 -1048575.9999999976\n"
                                              "dx2 9.406358003616333e-10\n"
                                              "i_sdx1 -1\ni_sdx2 0\nsfx_max 1.5"), (), (),
     r"(?m)ERROR: grid\.inp: the spacing +8\.1491E-10 that zone 2 refits from dx2 spaces "
     r"zone 2 of the x axis at or below the rounding +9\.3132E-10 of its coordinates where "
     r"its cells lie; raise dx2$"),
    # a refit passed on keeps the key it replaced: zone 1 of 2.0023e-8 below 2**20 is 19.07
    # cells of dx1 1.05e-9, whole to the rounding of its coordinates over the spacing, so 19
    # cells of 1.0539e-9, above 9.3132e-10 there; uniform zone 2 up to 2**21 lies across
    # 4 eps*2**21 = 1.8626e-9
    ("spacing_below_rounding_refit_passed", box("x0 1048575.99999998\nx_trans1 1048576.0\n"
                                                "x1 2097152.0\ndx1 1.05e-9\n"
                                                "i_sdx1 0\ni_sdx2 0"), (), (),
     r"(?m)ERROR: grid\.inp: the spacing +1\.0539E-09 that zone 1 passes on from dx1 spaces "
     r"zone 2 of the x axis at or below the rounding +1\.8626E-09 of its coordinates where "
     r"its cells lie; raise dx1$"),
    # zone 3 of 530 m from 100 at 1.1 (5 cells) raised by i_fac_x 4 to 6: 6*100 > 530
    ("i_fac_reverses_zone", box("x0 0.0\nx1 1530.0\nx_trans1 0.0\nx_trans2 1000.0\n"
                                "dx0 100.0\nsfx_max 1.1\ni_fac_x 4"), (), (),
     r"ERROR: grid\.inp: i_fac_x = 4 gives zone 3 of the x axis 6 cells, which its "
     r"length +5\.3000E\+02 holds only with the cells shrinking away from its end "
     r"spacing +1\.0000E\+02, against its direction; lower i_fac_x or state Nx"),
    # five zones, which admit no stated count: 118 cells raised by i_fac_x 200 to 200,
    # zone 1 of 20 km from dx2 500 at 1.04 (25 cells) given 52: 52*500 > 20000
    ("i_fac_reverses_zone_five_zones", box("x0 0.0\nx1 60000.0\nx_trans1 20000.0\n"
                                           "x_trans2 30000.0\nx_trans3 36000.0\n"
                                           "x_trans4 42000.0\ndx2 500.0\ndx4 250.0\n"
                                           "sfx_max 1.04\ni_fac_x 200"), (), (),
     r"(?m)ERROR: grid\.inp: i_fac_x = 200 gives zone 1 of the x axis 52 cells, which "
     r"its length +2\.0000E\+04 holds only with the cells shrinking away from its end "
     r"spacing +5\.0000E\+02, against its direction; lower i_fac_x$"),
    # i_type 2: 4 + 8 cells, the 2 left for a second region of 100 m < dx0 125
    ("type2_second_region_short", box("Nx 14\nx0 0.0\nx1 1469.0\nx_trans1 369.0\n"
                                      "x_trans2 1369.0\ndx0 125.0\ndx1 64.0\n"
                                      "i_type_x 2"), (), (),
     r"ERROR: grid\.inp: i_type_x 2 gives the start region 4 cell\(s\) and the "
     r"uniform zone 8, which leave the second stretched region 2 cells, and its "
     r"length +1\.0000E\+02 \(not above dx0 +1\.2500E\+02\) holds one; state Nx = 13"),
    # i_type 2: m = 1 + ln 2/ln 1.25 = 4.1 gives 4 cells, 6 uniform of 100, and the 2
    # left for a second region of 100 m = dx0
    ("type2_second_region_at_dx0", box("Nx 12\nx0 0.0\nx1 1000.0\nx_trans1 300.0\n"
                                       "x_trans2 900.0\ndx0 100.0\ndx1 50.0\n"
                                       "i_type_x 2"), (), (),
     r"ERROR: grid\.inp: i_type_x 2 gives the start region 4 cell\(s\) and the "
     r"uniform zone 6, which leave the second stretched region 2 cells, and its "
     r"length +1\.0000E\+02 \(not above dx0 +1\.0000E\+02\) holds one; state Nx = 11"),
    # i_type 2: 4 + 8 cells, the 50 left for a second region of 126 m: a first cell of
    # dx0 125 and 49 cells of a ratio near 0.008, which the coordinates near 1495 do not
    # resolve
    ("given_count_unresolved", box("Nx 62\nx0 0.0\nx1 1495.0\nx_trans1 369.0\n"
                                   "x_trans2 1369.0\ndx0 125.0\ndx1 64.0\ni_type_x 2"),
     (), (),
     r"ERROR: grid\.inp: Nx = 62 puts 50 cells in the stretched region of the x axis "
     r"of length +1\.2600E\+02 next to x_trans2, finer than its coordinates resolve; "
     r"lower Nx"),
    ("rate_not_above_1", box("x0 0.0\nx1 10000.0\nx_trans1 4000.0\nx_trans2 6000.0\n"
                             "dx0 500.0\nsfx_max 1.0"), (), (),
     r"ERROR: grid\.inp sfx_max = +1\.000000E\+00 must be > 1 \(the largest ratio of "
     r"adjacent cells\)"),
    # zone 1 of 250 m shrinking down from dx2 100 at 1.02: the real count
    # ln(1 - 2.5*(1 - 1/1.02))/ln(1/1.02) = 2.54 admits at most 2 cells, and 2*100
    # cannot reach 250; one cell of 250 would grow from 100
    ("rate_shrink_no_count", box("x0 0.0\nx_trans1 250.0\nx1 1250.0\ndx2 100.0\n"
                                 "i_sdx1 1\ni_sdx2 0"), (), (),
     r"(?m)ERROR: grid\.inp: zone 1 of the x axis \(length +2\.5000E\+02\) cannot "
     r"shrink from its spacing +1\.0000E\+02 at a rate of at most sfx_max = "
     r"+1\.0200E\+00: no whole number of cells both shrinks from it and stays within "
     r"that rate; lengthen the zone, raise sfx_max or lower the spacing$"),
    # zone 1 of 90 m below dx2 100: one cell steps by 100/90 = 1.11 > 1.02
    ("rate_shrink_one_cell_beyond_rate", box("x0 0.0\nx_trans1 90.0\nx1 1090.0\n"
                                             "dx2 100.0\ni_sdx1 1\ni_sdx2 0"),
     (), (),
     r"(?m)ERROR: grid\.inp: zone 1 of the x axis \(length +9\.0000E\+01\) cannot "
     r"shrink from its spacing +1\.0000E\+02 at a rate of at most sfx_max = "
     r"+1\.0200E\+00: .*; lengthen the zone, raise sfx_max or lower the spacing$"),
    # zone 2 of 1.8e-12 m, one ulp at 1e4 and within the length rounding
    # 4 eps (1.8e-12 + 1e4) = 8.9e-12: refused whatever its direction, before a
    # count is formed (shrinking from the 100 m zone 1 passes on it would round to
    # no cell, uniform it would be one cell of 1.8e-12 m passed on to the next
    # zone, or, as the last zone, built)
    ("rate_shrink_within_rounding", box("x0 0.0\nx_trans1 10000.0\n"
                                        "x1 10000.000000000002\ndx1 100.0\n"
                                        "i_sdx1 0\ni_sdx2 -1"), (), (),
     r"(?m)ERROR: grid\.inp: zone 2 of the x axis \(length +1\.8190E-12\) " + WITHIN),
    ("rate_grow_within_rounding", box("x0 0.0\nx_trans1 10000.0\n"
                                      "x1 10000.000000000002\ndx1 100.0\n"
                                      "i_sdx1 0\ni_sdx2 1"), (), (),
     r"(?m)ERROR: grid\.inp: zone 2 of the x axis \(length +1\.8190E-12\) " + WITHIN),
    ("uniform_within_rounding", box("x0 0.0\nx_trans1 10000.0\n"
                                    "x_trans2 10000.000000000002\nx1 20000.0\n"
                                    "dx2 100.0\ni_sdx1 0\ni_sdx2 0\ni_sdx3 0"),
     (), (),
     r"(?m)ERROR: grid\.inp: zone 2 of the x axis \(length +1\.8190E-12\) " + WITHIN),
    ("last_zone_within_rounding", box("x0 0.0\nx_trans1 10000.0\n"
                                      "x1 10000.000000000002\ndx1 100.0\n"
                                      "dx2 100.0\ni_sdx1 0\ni_sdx2 0"), (), (),
     r"(?m)ERROR: grid\.inp: zone 2 of the x axis \(length +1\.8190E-12\) " + WITHIN),
    # 1e7 m in cells of 1 mm: 1e10 cells, beyond the count limit
    ("count_beyond_limit", box("x0 0.0\nx1 1.0e7\ndx0 1.0e-3"), (), (),
     r"ERROR: grid\.inp: zone 1 of the x axis " + ABOVE_LIMIT),
    # 1e6 m in cells of 1 m: the count limit plus one
    ("count_limit_plus_one", box("x0 0.0\nx1 1000000.0\ndx0 1.0"), (), (),
     r"ERROR: grid\.inp: zone 1 of the x axis " + ABOVE_LIMIT),
    # the ceiling in cells of the floor (the quotient 2**510): a spacing that 4 eps
    # times the ceiling, the rounding of the coordinates across the zone, does not
    # resolve, refused before its count is formed
    ("count_quotient_of_ceiling_and_floor",
     box("x0 0.0\nx1 5.78960446186581e+76\ndx0 1.727233711018889e-77"), (), (),
     r"(?m)ERROR: grid\.inp: dx0 = +1\.7272E-77 spaces zone 1 of the x axis at or below "
     r"the rounding +5\.1422E\+61 of its coordinates where its cells lie; raise dx0$"),
    # 1e7 m growing from 1 mm at sfx_max 1 + 1e-10: ln(1 + 1e-10*1e10)/1e-10 = 6.9e9
    ("count_beyond_limit_rate", box("x0 0.0\nx_trans1 1.0\nx1 10000001.0\n"
                                    "dx1 0.001\ni_sdx1 0\ni_sdx2 1\n"
                                    "sfx_max 1.0000000001"), (), (),
     r"ERROR: grid\.inp: zone 2 of the x axis " + ABOVE_LIMIT),
    # two uniform zones of 600000 cells of 1 m, each below the count limit: the
    # axis would take 1200000
    ("axis_total_beyond_limit", box("x0 0.0\nx_trans1 600000.0\nx1 1200000.0\n"
                                    "dx1 1.0\ni_sdx1 0\ni_sdx2 0"), (), (),
     r"ERROR: grid\.inp: the x axis takes 1200000 cells up to zone 2, above 999999, "
     r"the largest count grid\.dat stores; raise the spacings or shorten the axis"),
    # two uniform zones of 999600 cells of 1 m in all: mod 1000 is 600, not below
    # 500, so i_fac_x 1000 rounds the axis up by 400 to 1000000; two zones admit no
    # stated count
    ("i_fac_total_beyond_limit", box("x0 0.0\nx_trans1 500000.0\nx1 999600.0\n"
                                     "dx1 1.0\ni_sdx1 0\ni_sdx2 0\ni_fac_x 1000"),
     (), (),
     r"(?m)ERROR: grid\.inp: i_fac_x = 1000 takes the x axis to 1000000 cells, "
     r"above 999999, the largest count grid\.dat stores; lower i_fac_x$"),
    # a given count whose uniform zone of 200 m is 2e14 cells of 1e-12 m
    ("count_beyond_limit_given", box("Nx 10\nx0 0.0\nx1 1000.0\nx_trans1 400.0\n"
                                     "x_trans2 600.0\ndx0 1.0e-12\ni_type_x 1"),
     (), (),
     r"ERROR: grid\.inp: the uniform zone of the x axis " + ABOVE_LIMIT),
    # ---- the elevation data set
    ("i_dat_type", edit(TERR, "i_dat_type 3"), (), (),
     r"ERROR: grid\.inp i_dat_type =" + NUM + r"has no elevation reader \(0 GLOBE, "
     r"-1 SRTM, 1 NASADEM, 2 a custom raster\)"),
    ("srtm_fit2_without_f", edit(TERR, "i_dat_type -1\nn_fit 2"), (), (),
     r"Higher order interpolation for the SRTM"),
    ("nasadem_fit3_without_f", edit(TERR, "i_dat_type 1\nn_fit 3"), (), (),
     r"Higher order interpolation for the SRTM"),
    ("n_fit_4", edit(TERR, "n_fit 4"), (), (),
     r"ERROR: grid\.inp n_fit =" + NUM + r"is invalid \(1 bilinear, 2 quadratic, "
     r"3 cubic spline\)"),
    ("n_fit_0", edit(TERR, "n_fit 0"), (), (),
     r"ERROR: grid\.inp n_fit =" + NUM + r"is invalid"),
    ("n_arc", edit(TERR, "i_dat_type -1\nn_arc 2"), (), (),
     r"ERROR: grid\.inp n_arc =" + NUM + r"is invalid \(1 or 3 arc-seconds\)"),
    ("n_arc_3_nasadem", edit(TERR, "i_dat_type 1\nn_arc 3"), (), (),
     r"ERROR: grid\.inp n_arc =" + NUM + r"is invalid under i_dat_type 1 \(NASADEM "
     r"is a 1 arc-second product; admitted: i_dat_type 1 with n_arc 1, i_dat_type "
     r"-1 with n_arc 1 or 3\)"),
    ("lon_ref_missing", edit(TERR, drop=("lon_ref",)), (), (),
     r"Required input lon_ref *is missing"),
    ("raster_key_missing", edit(RASTER, drop=("Ny_dat",)), (), ("raster",),
     r"Required input Ny_dat *is missing"),
    ("Nx_dat_0", RASTER.replace("Nx_dat 220", "Nx_dat 0"), (), ("raster",),
     r"ERROR: grid\.inp Nx_dat =" + NUM + r"must be >= 2"),
    ("Nx_dat_1", RASTER.replace("Nx_dat 220", "Nx_dat 1"), (), ("raster",),
     r"ERROR: grid\.inp Nx_dat =" + NUM + r"must be >= 2"),
    ("Ny_dat_1", RASTER.replace("Ny_dat 80", "Ny_dat 1"), (), ("raster",),
     r"ERROR: grid\.inp Ny_dat =" + NUM + r"must be >= 2"),
    ("raster_size", RASTER.replace("Nx_dat 220", "Nx_dat 221"), (), ("raster",),
     r"ERROR: grid_generation: terrain\.dat holds 70400 bytes; Nx_dat = 221, "
     r"Ny_dat = 80 real\(4\) samples are 70720 bytes"),
    ("raster_absent", RASTER, (), (),
     r"Error: file terrain\.dat does not exist"),
    ("raster_cover", RASTER.replace("lon_ref 170.1", "lon_ref 170.99607220803622"),
     (), ("raster",), r"Error: The custom data does not cover a large enough area"),
    ("ref_outside_box", edit(RASTER, "x_ref 20000.0"), (), ("raster",),
     r"Error: your values of x0, x_ref, and x1 are not consistent"),
    ("tile_missing", SRTM3, (), (),
     r"Missing SRTM/NASADEM file: +n45_e006_3arc_v2\.bil"),
    ("tile_void", SRTM3, (), ("void_tile",),
     r"ERROR: grid_generation: the elevation tile n45_e006_3arc_v2\.bil holds no "
     r"valid sample"),
    ("n_geo_max", edit(TERR, "n_geo_max 0"), (), (),
     r"ERROR: grid\.inp n_geo_max =" + NUM + r"must be >= 1"),
    ("i_rot_vtk", edit(TERR, "i_rot_vtk 2"), (), (),
     r"ERROR: grid\.inp i_rot_vtk =" + NUM + r"is invalid \(0 or 1\)"),
    ("i_elev_0", edit(TERR, "i_elev_0 2"), (), (),
     r"ERROR: grid\.inp i_elev_0 =" + NUM + r"is invalid \(0 or 1\)"),
    ("i_smooth_edge", edit(TERR, "i_smooth_edge 2"), (), (),
     r"ERROR: grid\.inp i_smooth_edge =" + NUM + r"is invalid \(0 or 1\)"),
    ("i_y_uniform", edit(TERR, "i_y_uniform 2"), (), (),
     r"ERROR: i_y_uniform =" + NUM + r"is invalid"),
    ("i_periodic_x", edit(TERR, "i_periodic_x 2"), (), (),
     r"ERROR: i_periodic_x =" + NUM + r"is invalid"),
    ("i_periodic_y", edit(TERR, "i_periodic_y 2"), (), (),
     r"ERROR: i_periodic_y =" + NUM + r"is invalid"),
    ("n_edge_ring_negative", edit(TERR, "n_edge_ring -1"), (), (),
     r"ERROR: grid\.inp n_edge_ring =" + NUM + r"must be >= 0"),
    ("n_edge_pass", edit(TERR, "n_edge_pass -1"), (), (),
     r"ERROR: grid\.inp n_edge_pass =" + NUM + r"must be >= 0"),
    ("n_filt_x", edit(TERR, "n_filt_x -1"), (), (),
     r"ERROR: grid\.inp n_filt_x =" + NUM + r"must be >= 0"),
    ("n_filt_y", edit(TERR, "n_filt_y -1"), (), (),
     r"ERROR: grid\.inp n_filt_y =" + NUM + r"must be >= 0"),
    ("width_x", edit(TERR, "width_x -1.0"), (), (),
     r"ERROR: grid\.inp width_x =" + NUM + r"must be >= 0"),
    ("width_y", edit(TERR, "width_y -1.0"), (), (),
     r"ERROR: grid\.inp width_y =" + NUM + r"must be >= 0"),
    ("h_scale", edit(TERR, "h_scale 0.0"), (), (),
     r"ERROR: h_scale \(terrain height scale factor\) must be > 0; got"),
    ("rot_coords", edit(TERR, "rot_coords 50.0"), (), (),
     r"Rotation angle outside expected range -45 to 45"),
    ("waypoint_unreadable", RASTER, (), ("raster", "waypoints_bad"),
     r"ERROR: waypoints\.inp line 3: not a name followed by a latitude and a "
     r"longitude \(grid\.dat is written; waypoints\.out stops before this line\)"),
    # ---- the shell coordinate (i_coord 1): the coordinate and the pole, the
    # classes of their keys, the frame (coord_geometry.f cg_frame_set(), whose
    # sentence the program prints after "grid.inp: "; the rows match the key it
    # names) and the node lines inside the frame (ggen_shell_nodes())
    ("i_coord", edit(CART, "i_coord 2"), (), (),
     r"ERROR: grid\.inp i_coord = 2 is invalid \(0 = planar, 1 = shell\)"),
    ("i_coord_negative", edit(CART, "i_coord -1"), (), (),
     r"ERROR: grid\.inp i_coord = -1 is invalid"),
    ("shell_terrain", edit(GAUSS, "i_coord 1\nlat_ref -43.6\nlon_ref 170.1\n"
                                  "R_earth 6371000.0"), (), (),
     r"ERROR: grid\.inp: i_coord 1 \(the shell\) takes the flat lower boundary of "
     r"i_grid 1; i_grid 2 is not carried on the shell \(issue #779\)"),
    ("shell_dataset", edit(TERR, "i_coord 1\nR_earth 6371000.0"), (), (),
     r"ERROR: grid\.inp: i_coord 1 \(the shell\) takes the flat lower boundary"),
    ("i_pole", edit(SHELL, "i_pole 4"), (), (),
     r"ERROR: grid\.inp i_pole = 4 is invalid \(1 = geographic, 2 = rotated "
     r"through the reference, 3 = the dipole axis\)"),
    ("i_pole_0", edit(SHELL, "i_pole 0"), (), (),
     r"ERROR: grid\.inp i_pole = 0 is invalid"),
    ("i_pole_planar", edit(CART, "i_pole 1"), (), (),
     r"ERROR: grid\.inp: the key i_pole belongs to the shell coordinate "
     r"\(i_coord 1\), which this grid\.inp does not select"),
    ("pole_colat_planar", edit(CART, "pole_colat 9.7"), (), (),
     r"ERROR: grid\.inp: the key pole_colat belongs to the dipole-axis pole "
     r"\(i_coord 1, i_pole 3\), which this grid\.inp does not select"),
    ("pole_lon_pole1", edit(SHELL, "pole_lon 287.2"), (), (),
     r"ERROR: grid\.inp: the key pole_lon belongs to the dipole-axis pole "
     r"\(i_coord 1, i_pole 3\), which this grid\.inp does not select"),
    ("pole_colat_pole2_zero", edit(SHELL, "i_pole 2\npole_colat 0.0"), (), (),
     r"ERROR: grid\.inp: the key pole_colat belongs to the dipole-axis pole"),
    ("pole_colat_missing", edit(SHELL3, drop=("pole_colat",)), (), (),
     r"Required input pole_colat *is missing"),
    ("pole_lon_missing", edit(SHELL3, drop=("pole_lon",)), (), (),
     r"Required input pole_lon *is missing"),
    ("shell_R_earth_missing", edit(SHELL, drop=("R_earth",)), (), (),
     r"Required input R_earth *is missing"),
    ("shell_lat_ref_missing", edit(SHELL, drop=("lat_ref",)), (), (),
     r"Required input lat_ref *is missing"),
    ("shell_lon_ref_missing", edit(SHELL, drop=("lon_ref",)), (), (),
     r"Required input lon_ref *is missing"),
    ("shell_R_earth_negative", SHELL.replace("R_earth 6371000.0", "R_earth -1.0"),
     (), (), r"ERROR: grid\.inp: .*\bR_earth\b.*not positive"),
    ("shell_R_earth_zero", SHELL.replace("R_earth 6371000.0", "R_earth 0.0"),
     (), (), r"ERROR: grid\.inp: .*\bR_earth\b.*not positive"),
    ("shell_lat_ref", SHELL.replace("lat_ref -43.6", "lat_ref -90.5"), (), (),
     r"ERROR: grid\.inp: .*\blat_ref\b.*outside \[-90, 90\]"),
    ("shell_reference_at_pole", SHELL.replace("lat_ref -43.6", "lat_ref 90.0"),
     (), (), r"ERROR: grid\.inp: .*\(lat_ref, lon_ref\) lies at a pole of the frame"),
    ("rot_pole1", edit(SHELL, "rot_coords 5.0"), (), (),
     r"ERROR: grid\.inp: .*\brot_coords\b.*pole 1.*rotated pole 2"),
    ("rot_pole3", edit(SHELL3, "rot_coords -1.0"), (), (),
     r"ERROR: grid\.inp: .*\brot_coords\b.*pole 3.*rotated pole 2"),
    ("rot_pole2_above_45", edit(SHELL, "i_pole 2\nrot_coords -46.0"), (), (),
     r"ERROR: grid\.inp: .*\brot_coords\b.*exceeds 45 degrees"),
    ("pole_colat_range", SHELL3.replace("pole_colat 9.7", "pole_colat 180.5"),
     (), (), r"ERROR: grid\.inp: .*\bpole_colat\b.*outside colatitude \[0, 180\]"),
    ("pole_lon_360", SHELL3.replace("pole_lon 287.2", "pole_lon 360.0"), (), (),
     r"ERROR: grid\.inp: .*\bpole_lon\b.*east longitude \[0, 360\)"),
    ("pole_lon_negative", SHELL3.replace("pole_lon 287.2", "pole_lon -1.0"), (), (),
     r"ERROR: grid\.inp: .*\bpole_lon\b.*east longitude \[0, 360\)"),
    # z0 = -R_earth - 1 m, then a lowest node 1 m inside the centre
    ("shell_radius_of_lowest_node", SHELL.replace("z0 0.0", "z0 -6371001.0"),
     (), (), r"ERROR: grid_generation: the lowest z node +-6\.371001E\+06 lies at the "
     r"radius R_earth \+ z = +-1\.000000E\+00 m, which is not positive; raise z0 or "
     r"R_earth"),
    # lat_ref -43.6 deg plus 15000 km of arc on 6371 km: 91.30 deg
    ("shell_y_north_pole", SHELL.replace("y1 4000.0", "y1 15000000.0"), (), (),
     r"ERROR: grid_generation: the y node 5 \(y = +1\.500000E\+07 m\) lies at the "
     r"frame latitude +9\.12982\dE\+01 deg, at or beyond a pole of the frame"),
    # minus 5200 km: -90.36 deg
    ("shell_y_south_pole", SHELL.replace("y0 -4000.0", "y0 -5200000.0"), (), (),
     r"ERROR: grid_generation: the y node 1 \(y = +-5\.200000E\+06 m\) lies at the "
     r"frame latitude +-9\.03647\dE\+01 deg, at or beyond a pole of the frame"),
    # pole 2: the frame latitude of a y node is (y - y_ref)/R_earth
    ("shell_y_pole2", edit(SHELL.replace("y1 4000.0", "y1 10010000.0"), "i_pole 2"),
     (), (), r"ERROR: grid_generation: the y node 5 .* lies at the frame latitude "
     r"+9\.00\d+E\+01 deg"),
    # pole 3: the reference lies at -47.34 deg in the frame of the dipole axis, so a
    # node 4764 km south of it passes the frame's south pole
    ("shell_y_pole3", SHELL3.replace("y0 -4000.0", "y0 -4763989.0"), (), (),
     r"ERROR: grid_generation: the y node 1 .* lies at the frame latitude "
     r"+-9\.0\d+E\+01 deg"),
    # 15000 km of x on 6371 km cos(43.6 deg): 186.3 deg of frame longitude
    ("shell_x_wrap", SHELL.replace("x1 16000.0", "x1 15000000.0"), (), (),
     r"ERROR: grid_generation: the x node 17 \(x = +1\.500000E\+07 m\) lies +"
     r"1\.86279\dE\+02 deg of frame longitude from the reference, outside the "
     r"wrap interval -180 \.\. 180 deg; shorten the x node line or move x_ref"),
    ("shell_x_wrap_west", SHELL.replace("x0 -16000.0", "x0 -15000000.0"), (), (),
     r"ERROR: grid_generation: the x node 1 .* lies +-1\.86\d+E\+02 deg of frame "
     r"longitude"),
    # ---- the Gaussian source
    ("gauss_height", edit(GAUSS, "gauss_height -1.0", drop=("gauss_height",)), (), (),
     r"ERROR: grid\.inp gauss_height =" + NUM + r"must be >= 0 \(the far field is "
     r"z0\)"),
    ("gauss_height_missing", edit(GAUSS, drop=("gauss_height",)), (), (),
     r"Required input gauss_height *is missing"),
    ("gauss_widths_zero", edit(GAUSS, drop=("gauss_width_x",)), (), (),
     r"ERROR: grid\.inp gauss_width_x and gauss_width_y must be >= 0 and not both 0"),
    ("gauss_width_negative", GAUSS.replace("gauss_width_x 4000.0",
                                           "gauss_width_x -4000.0"), (), (),
     r"ERROR: grid\.inp gauss_width_x and gauss_width_y must be >= 0 and not both 0"),
    ("gauss_ny1", edit(GAUSS.replace("Ny 4", "Ny 1"), "gauss_width_y 1000.0"), (), (),
     r"ERROR: grid\.inp: a strictly 2D mesh \(Ny = 1\) takes gauss_width_y 0"),
    ("n_edge_ring_bound", edit(GAUSS.replace("Ny 4", "Ny 1"),
                               "i_smooth_edge 1\nn_edge_ring 2\nn_edge_pass 1"), (), (),
     r"ERROR: grid\.inp n_edge_ring =" + NUM + r"exceeds" + NUM + r", the most "
     r"perimeter rings of this mesh \(min\(Nx, Ny, max\(Nx\+1, Ny\+2\)/2\) with "
     r"Nx =" + NUM + r", Ny =" + NUM + r"\)"),
]

STALE = b"a stale grid.dat of an earlier build\n"


def _files(d, names):
    for name in names:
        if name == "raster":
            a = np.full((80, 220), 500.0, dtype=np.float32)
            gc.write_raster(os.path.join(d, "terrain.dat"), a)
        elif name == "waypoints_bad":
            with open(os.path.join(d, "waypoints.inp"), "w") as f:
                f.write("# name lat lon\nST.HELENS 46.1912 -122.1944\n"
                        "MT-HOOD 45.3735 -121.6959\n")
        elif name == "void_tile":
            nrow, ncol = gc.tile_shape("srtm3", 45)
            gc.write_tile(d, "srtm3", 45, 6, np.full((nrow, ncol), gc.VOID, np.int16))
        else:
            raise ValueError(name)


@pytest.fixture(scope="module")
def prog(tmp_path_factory):
    return gc.program(tmp_path_factory)


def test_the_rows_are_distinct():
    ids = [row[0] for row in REFUSALS]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("rid,text,args,files,expect", REFUSALS,
                         ids=[row[0] for row in REFUSALS])
def test_refusal(prog, tmp_path, rid, text, args, files, expect):
    d = tmp_path / "run"
    d.mkdir()
    _files(str(d), files)
    (d / "grid.dat").write_bytes(STALE)
    r = gc.run(prog, d, text, args=args)
    assert r.rc == 1, "exit %d:\n%s" % (r.rc, r.out[-3000:])
    assert re.search(expect, r.out), r.out[-3000:]
    gd = d / "grid.dat"
    if rid in ("unknown_arg", "positional_arg"):
        assert gd.read_bytes() == STALE
    elif rid == "waypoint_unreadable":
        m = gc.grid_io.read_mesh(str(gd))
        assert (m.nx, m.ny, m.nz, m.generation) == (16, 4, 8, 2)
        assert (d / "grid_params.out").is_file()
        rows = [ln for ln in (d / "waypoints.out").read_text().splitlines()
                if not ln.startswith("#")]
        assert len(rows) == 1 and rows[0].startswith("ST.HELENS")
    else:
        assert not gd.exists(), "grid.dat left after the refusal"
    if text is not None:
        assert (d / "grid.inp").read_text() == text


@pytest.mark.parametrize("case", ["zb", "preview"])
def test_an_array_the_memory_cannot_hold_is_refused(prog, tmp_path, case):
    """An array sized by a product of counts that the host's memory cannot hold is
    refused by one message naming the array and its extents, exit status 1, never the
    library's allocation failure (grid_keys.f gkey_alloc_check()).  Under an address
    space of 2 GB: the lower boundary zb of 1000000 x 1000000 nodes (8e12 bytes) of a
    Gaussian hill, before grid.dat is written; and under -v the x-z preview of
    3 x 100000 x 100000 real(4) values (1.2e11 bytes), after grid.dat is written."""
    if case == "zb":
        text = ("Nx 999999\nx0 0.0\nx1 999999.0\nNy 999999\ny0 0.0\ny1 999999.0\n"
                "Nz 4\nz0 0.0\nz1 4000.0\ni_grid 2\ni_topo 2\ngauss_height 500.0\n"
                "gauss_width_x 1000.0\ngauss_width_y 1000.0\n")
        args, words = [], r"zb\(Nx\+1, Ny\+1\) of 1000000 x 1000000 values"
    else:
        text = ("Nx 99999\nx0 0.0\nx1 99999.0\nNy 1\ny0 0.0\ny1 1.0\nNz 99999\n"
                "z0 0.0\nz1 99999.0\n")
        args, words = ["-v"], (r"grid_xz\(3, Nx\+1, Nz\+1\) of 3 x 100000 x 100000 values "
                               r"\(a preview; grid\.dat is written\)")
    d = tmp_path / "run"
    d.mkdir()
    (d / "grid.inp").write_text(text)
    lim = 2000000 * 1024

    def limit():
        resource.setrlimit(resource.RLIMIT_AS, (lim, lim))

    r = subprocess.run([prog] + args, cwd=str(d), capture_output=True, text=True,
                       errors="replace", timeout=120, preexec_fn=limit)
    out = r.stdout + r.stderr
    assert r.returncode == 1, out[-3000:]
    assert re.search(r"(?m)^ERROR: grid_generation: the array " + words + r" cannot be "
                     r"allocated; lower the counts that size it, or run where that "
                     r"memory is available$", out), out[-3000:]
    assert (d / "grid.dat").exists() == (case == "preview")
