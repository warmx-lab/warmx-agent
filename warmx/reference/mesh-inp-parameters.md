# `grid.inp` parameter reference

> **Reference only** — [`gen_mesh.py`](../../stages/grid/scripts/gen_mesh.py)
> authors `grid.inp` from a `grid-choices.json`; consult this catalog to read or
> hand-tune a deck, not to write one from scratch.

Parameter catalog of **`grid.inp`**, the one input of the mesh program **`grid_generation`**,
which writes `grid.dat` (and `x_points.out`, `y_points.out`, `z_points.out`, `grid_params.out`;
previews only under `-v`; under an elevation data set with a `waypoints.inp` present,
`waypoints.out`, written after `grid.dat` is closed). One deck states the box and, for a terrain-following mesh, the
topography section and its source. The program reads `./grid.inp` only; it never modifies it.

File format: the solver's deck grammar (`param_reader.f read_params()`): one `keyword value
[comment]` record per line, a `#` in byte 1 is a comment, tokens are separated by space, tab,
comma or CR, the first empty line ends the keyword block, a later record of a key overwrites an
earlier one, and the file ends with a newline. Only the keys below are read; a key the table does
not hold is refused (`the key <k> names no parameter of grid_generation`), and so is a key of a
class or source the deck does not select. Omitted keys take their defaults. A refusal prints its
reason and stops the program with exit status 1 (the messages keep their own wording, so the exit
status, not a prefix, marks a refusal); an internal error stops it with status 2. Check a deck with
`python3 skill/stages/grid/scripts/check_grid_inp.py grid.inp`. See
[executables.md](executables.md) for what the program reads and writes and
[file-flow-and-invariants.md](file-flow-and-invariants.md) for the artifact hand-off chain.

> **Two unrelated meanings of "zone".** Do not confuse them:
> 1. **A refined zone of the box** — a uniform-fine region inside the domain with the mesh stretched toward the boundaries (`x_trans1/x_trans2`, `dx0`, …). Described under *Box*.
> 2. **"Zonal refinement"** — a *solver-side* feature that halves the number of x/y points above given altitudes (`k_interface*`) to reach ~500 km. Described in the last section. It is configured in `warmx.inp`, not in `grid.inp`.

---

## Invariants (state before generating)

The cross-file invariants (dims match, the rank rule, run-in-copy, `grid.dat`-first) live in
[file-flow-and-invariants.md §3](file-flow-and-invariants.md#3-invariants-must-hold). Mesh-side
notes: `i_grid` of `grid.inp` equals `i_grid` of `warmx.inp` (`validate_deck.py` and the runners refuse a difference);
where the program *computes* `Nx`, `Ny` or `Nz` (a count key absent), read the printed values
back (`grid_params.out` tags them `RESOLVED`) and copy them into `warmx.inp`.

---

## Selectors

| Keyword | Default | Meaning |
|---|---|---|
| `i_grid` | `1` | The class of the mesh, in the solver's codes: `1` Cartesian, flat lower boundary at `z0`; `2` terrain-following, lower boundary `zb(i,j)` from the topography section. Any other value is refused. |
| `i_topo` | `1` | Under `i_grid 2` only: the source of `zb`. `1` an elevation data set (see *Elevation data set*); `2` a Gaussian hill (see *Gaussian*). Refused under `i_grid 1`. |
| `i_coord` | `0` | The coordinate of the node lines: `0` planar; `1` the deep spherical shell (see *Shell coordinate*), with `i_grid 1` only. Any other value is refused. |
| `i_pole` | `1` | Under `i_coord 1` only: the pole of the shell's frame, `1` geographic, `2` rotated through the reference point, `3` the dipole axis. Any other value is refused; refused under `i_coord 0`. |

The `grid.dat` header record precedes the nodes of every mesh. Under `i_grid 2, i_topo 1` it
is **generation 2** (239 bytes: the historical 159-byte two-line record verbatim, then one
80-byte third line `# R_earth= <f16.6>`), carrying the georeference and the drape radius;
under `i_grid 1` and `i_topo 2` it is **generation 1** (159 bytes) with `n_fit 0` and zero
georeference fields, so the solver compares `Nx`, `Ny`, `Nz` and adopts nothing
(`check_grid.f check_grid_header()`). Under `i_coord 1` it is **generation 3** (643 bytes, see
*Shell coordinate*); every planar mesh keeps generation 1 or 2 and its bytes. A reader detects the record by CONTENT, never by file
size: present iff the first 7 bytes are `# i_dat` and byte 159 is a newline; generation 2
additionally requires `# ` at byte 160, a newline at byte 239 and an `R_earth=` key on the
third line (`grid_hdr.f`, mirrored by `grid_io.probe_header`). The first two lines have two
grammars: the historical fixed-width form, written whenever every value fits, and a wide form
used only when a value would overflow a fixed field (`x_ref` or `y_ref` at or above 1e4 m or at
or below -1e3 m, a count of 100000 or more, `i_dat_type=-1`, `rot_coords <= -100` deg). The program prints `grid.dat header: generation 3
(...)`, `generation 2 (...)` or `generation 1 (...)`.

Key classes (the class code of each label block in the sources): the box keys, `i_grid` and
`i_coord` are read in every class (`A`); `i_topo` and the *Shared chain* under `i_grid 2` (`T`);
the *Elevation data set* under `i_grid 2, i_topo 1` (`D`); its georeference keys `lat_ref`,
`lon_ref`, `x_ref`, `y_ref`, `rot_coords`, `R_earth` under the data set and under `i_coord 1`
(`R`); the *Gaussian* keys under `i_grid 2, i_topo 2` (`G`); `i_pole` under `i_coord 1` (`S`);
`pole_colat` and `pole_lon` under `i_coord 1, i_pole 3` (`P`).

Presence: for these keys the program reads whether the deck states them, so stating one at its
default value is a statement (it can select a rule or a refusal): every box key of
*Extent and counts* and of *Refined zones* except `i_type_<a>`, `i_fac_<a>` and the
transitions (read by value: one stated at `-9999.0` is not given); `lon_ref`, `lat_ref`, `width_x`,
`width_y` and the four `*_damp*`; `gauss_height`. Every other key is read by value only.

---

## Box

The box is built the same way in every class: node lines in x, y and z, each from its extent,
count and zone layout. Under `i_grid 2` the box gives the nodes the terrain is draped on; `z0`
is the datum.

### Extent and counts

| Keyword | Default | Meaning |
|---|---|---|
| `Nx` | computed | Cells in x. **Absent = computed** from `sfx_max` and the zone layout (the count dispatch branches on the presence of the key alone, all three axes alike; issue #195). A given count lies in 1 .. 999999 (Limits). |
| `Ny` | computed | Cells in y, as `Nx`. `Ny 1` is a strictly 2D mesh. |
| `Nz` | computed | Cells in z, as `Nx`: z follows the same dispatch as x and y. |
| `x0` | `0.0` | Minimum x coordinate. |
| `x1` | `0.0` | Maximum x coordinate; must exceed `x0` after resolution. |
| `xL` | `0.0` | Box size in x. `xL` alone centres the axis (`x0 = -0.5*xL`). |
| `y0` / `y1` / `yL` | `0.0` | y equivalents of `x0`/`x1`/`xL`. `yL` (or `y0`+`y1`) is required even at `Ny 1`. |
| `z0` | `0.0` | Bottom of the domain: the flat lower boundary under `i_grid 1`, the datum (the far field of the topography) under `i_grid 2`. |
| `z1` / `zL` | `0.0` | Top of the domain, or the box size in z. |

Per axis, give two of `{<a>0, <a>1, <a>L}` (`<a>L` alone centres the axis); a stated triple must
agree to 1e-10 relative. A count and an extent alone make that axis **uniform**.

### Refined zones and stretching

To cluster points where small-scale structure develops, define a uniform-fine zone and let the
mesh stretch toward the boundaries:

| Keyword | Default | Meaning |
|---|---|---|
| `dx0` / `dy0` / `dz0` | `0.0` | Spacing inside the uniform refined zone; a stated value must be > 0 (`ERROR: grid.inp d<a>0 = <v> must be > 0`). Admitted on 1 or 3 zones (*Zone rules* 2). On a single zone without a count it gives a uniform axis of `N<a>` cells of `extent/N<a>`, `N<a>` the quotient `extent/d<a>0` rounded up, or the nearest whole number when the quotient `q = (b1 - b0)/d` lies within `4*epsilon*(q + max(|b0|, |b1|)/d)` of it (the rounding of the coordinates, relative to the larger, and of the division: `2.1/0.3` gives 7, `10000.1 .. 10001.2` at 0.1 gives 11; `grid_cartesian.f whole_count()`; a rounded quotient above the count limit 999999 (Limits) is refused, as is every count the program computes above it: `ERROR: grid.inp: zone <n> of the <a> axis takes more than 999999 cells, the largest count grid.dat stores; raise the spacing or shorten the zone`, the zone of a given count read as `the uniform zone` or `the start region`; and a computed axis whose zone counts sum above it: `ERROR: grid.inp: the <a> axis takes <q> cells up to zone <n>, above 999999, the largest count grid.dat stores; raise the spacings or shorten the axis`, or whose `i_fac_<a>` rounding takes the total above it: `ERROR: grid.inp: i_fac_<a> = <v> takes the <a> axis to <q> cells, above 999999, the largest count grid.dat stores; lower i_fac_<a> or state N<a>`), as every uniform zone of a computed count takes its count. The program prints `dx changed from <old> to <new> in <a> zone 1` when the two spacings differ by more than 0.1% (the line names `dx` on every axis); `i_sd<a>1` is then 0. With a given count, `d<a>0*N<a>` must fit the extent (`d<a>0 is too large`; not tested under `i_type_<a> 2`), a product equal to the extent (to the rounding of the length, as every length comparison) makes the axis uniform, on one zone or on three, and a given count with `<a>_trans1` needs it (`ERROR: grid.inp: a given N<a> with <a>_trans1 needs d<a>0, <a>_trans1 and <a>_trans2 ...`). |
| `x_trans1` / `x_trans2` | `-9999.0` | Start / end of the uniform refined zone in x (the sentinel `-9999.0` marks "not given", stated or not). The transitions lie inside the extent in non-decreasing order, a zone of zero length admitted: it takes no cell and passes its spacing on to the next zone (`ERROR: grid.inp: <a>_trans<k> (<v>) must lie in <lo> .. <hi> (the extent, after the transitions before it)`). |
| `y_trans1` / `y_trans2`, `z_trans1` / `z_trans2` | `-9999.0` | The same in y and z. |
| `x_trans3` / `x_trans4` (y, z alike) | `-9999.0` | Start / end of a **second** refined zone. The zone count is 1 + the leading run of given `<a>_trans` keys; a transition given after one that is not is refused (`ERROR: grid.inp: <a>_trans<k> is stated without <a>_trans<j> (the transitions of an axis are read in order from <a>_trans1); state <a>_trans<j> or omit <a>_trans<k>`). |
| `i_type_x` / `i_type_y` / `i_type_z` | `1` | With a given count and one refined zone, how the stretched cells are shared: `0` match the stretch **rates** of the two stretched regions, `1` match the **spacings** at their ends, `2` a **start spacing** `d<a>1` at `<a>0` growing to the uniform spacing at `<a>_trans1` (needs `d<a>0`, `d<a>1`, `<a>_trans1`, `<a>_trans2`; the first region takes `nint(m)` cells, `m = 1 + ln(d0'/d1)/ln((L1-d1)/(L1-d0'))` with `L1 = <a>_trans1 - <a>0` and `d0'` the refitted uniform spacing; refused when `L1` does not exceed both spacings, when the count leaves the second region no cell, when it leaves the second region two or more cells and that region is not longer than `d0'`, where it holds one (`ERROR: grid.inp: i_type_<a> 2 gives the start region <n1> cell(s) and the uniform zone <nu>, which leave the second stretched region <n2> cells, and its length <L2> (not above d<a>0 <d>) holds one; state N<a> = <nu+n1+1>`), or, with `<a>_trans2 = <a>1`, when the count is not `n_uniform + nint(m)`; `grid_cartesian.f outline_n_start()`); the second region's count is honoured as every given count (*Count rule*), so one of two or more cells only a little longer than `d0'` takes a ratio below 1, its cells shrinking away from `d0'`. Under `0` and `1` the split of the stretched cells follows the *Count rule* below. **Required** when `<a>_trans1` and `N<a>` are both given (`grid_cartesian.f stretch_type block`: the default does not apply there, and the program stops with `Error: Required input i_type_<a> is missing`); without a count it has no effect. Any other value is refused (`ERROR: grid.inp i_type_<a> = <v> is invalid (0 = equal stretch rates, 1 = equal end spacings, 2 = start spacing d<a>1)`). |
| `sfx_max` / `sfy_max` / `sfz_max` | `1.02` | Maximum stretch rate; it must be > 1 (`ERROR: grid.inp sf<a>_max = <v> must be > 1 (the largest ratio of adjacent cells)`). Stated together with a count it is refused (`You can only specify one of sf<a>_max and N<a>`); it needs `<a>_trans1`. With the count absent, the program computes each zone's count from one stated spacing `d` at the limiting ratio `s` (`sf<a>_max` where the cells grow away from `d`, `1/sf<a>_max` where they shrink), whose cells reach the zone length `L` at the real count `N* = ln(1 + (s-1)*L/d)/ln(s)`: a growing zone takes the least whole count `n` at or above `N*`, a shrinking zone the largest at or below it (`N*` within its rounding of a whole number is that number), provided `n*d` keeps the direction (at most `L` growing, at least `L` shrinking, within `4*epsilon*(L + max(abs(b0), abs(b1)))`, the rounding of the zone length); otherwise one cell spanning the zone when its step from `d` (`L/d` growing, `d/L` shrinking) lies within 1 .. `sf<a>_max`, else the zone is refused (`ERROR: grid.inp: zone <n> of the <a> axis (length <L>) cannot grow|shrink from its spacing <d> at a rate of at most sf<a>_max = <s>: no whole number of cells both grows|shrinks from it and stays within that rate; lengthen the zone or lower the spacing` for a growing zone shorter than `d`, else `...; lengthen the zone, raise sf<a>_max or lower the spacing`; `grid_cartesian.f seg_rate()`). Where a shrinking zone is at least `d/(1 - 1/sf<a>_max)` long, the sum of every cell shrinking at that rate, the rate is lowered (`Warning: stretching rate reduced`), each cell `1 - d/(2L)` of the one before it, the count rounded up; just below that length the count grows without bound and the last cell shrinks toward zero (the zone's report line prints its end spacings). |
| `i_fac_x` / `i_fac_y` / `i_fac_z` | `0` | If the count is computed, force it divisible by this (pick a value that suits the MPI decomposition); beside a given count it has no effect. The count is rounded down when `mod(N, i_fac)` is below `i_fac/2` (integer division), otherwise up. The change is shared in equal parts among the stretched zones (the remainder one cell at a time in a fixed order, `grid_cartesian.f outline_s()`, which can give one zone two), each keeping its extent and the spacing it was built from, its ratio refitted; a zone left with no cell is refused (`ERROR: grid.inp: i_fac_<a> = <v> leaves zone <n> of the <a> axis with <m> cell(s); lower i_fac_<a> or state N<a>`), a zone left with one cell is one cell spanning it, and a zone of two or more cells that its length holds only with cells against its direction (its new count times its kept spacing above the length where the cells grow, below it where they shrink, beyond the rounding of the length) is refused (`ERROR: grid.inp: i_fac_<a> = <v> gives zone <n> of the <a> axis <m> cells, which its length <L> holds only with the cells shrinking|growing away from its end spacing <d>, against its direction; lower i_fac_<a> or state N<a>`). These refusals and that of a total above the largest count name the remedy `or state N<a>` only on a 1- or 3-zone axis, where a count may be stated (with `d<a>0`), and end with `lower i_fac_<a>` on the others (`grid_cartesian.f d0_layout()`). On an axis with no stretched zone the largest uniform zone takes the change, its spacing its length over the new count. **Divisibility is all it guarantees** — see *Zonal refinement* below; must be >= 0. |
| `dx1`–`dx7`, `dy1`–`dy7`, `dz1`–`dz7` | `0.0` | Boundary spacings of the zones (rarely set by hand): `d<a>k` and `d<a><k+1>` bound zone `k`; under `i_type_<a> 2` with a count, `d<a>1` is the start spacing at `<a>0`. A stated `d<a>k` with `k` up to the zone count + 1 must be > 0 (`ERROR: grid.inp d<a><k> = <v> must be > 0`); one beyond it is not read. The spacings each layout needs are the *Zone rules* below. A stretched zone of a computed count with both end spacings known (stated, or passed on, as on zone 3 (past its midpoint) of a 5-zone axis) takes its direction and count from them, whatever `i_sd<a>k` states: equal within the rounding of its length, it is uniform; else it must be longer than both or lie at or below the larger within that rounding, one cell (`ERROR: grid.inp: zone <n> of the <a> axis (length <L>) cannot hold its end spacings <dl> and <dr> ...`), and its real count `1 + ln(dr/dl)/ln((L-dl)/(L-dr))` is taken where it is whole to its rounding, else rounded up where the cells grow (`dl < dr`) and down where they shrink, the last cell then at or on the zone's side of `dr` (`ERROR: grid.inp: zone <n> of the <a> axis (length <L>) cannot grow|shrink from its end spacing <dl> to <dr> in a whole number of cells ...` where that count reverses the direction; manual, *Computed counts, two refined zones and general zone layouts*). A zone built from one spacing passes its last cell on, its length when it is one cell. Messages number the zones as `grid.inp` does; on a 5-zone axis the halves of zone 3 read `zone 3 (up to its midpoint)`, `zone 3 (past its midpoint)` (the report lines `zone <n> n_points = ...` keep the six-zone order). On one zone with a given count `grid_cartesian.f outline_n()` reads none of `d<a>1`, `d<a>2`, `i_sd<a>1`, and with a count over three zones only `d<a>0` (and `d<a>1` under `i_type_<a> 2`): `check_grid_inp.py` warns of a stated value the program does not read that differs from the spacing it builds. |
| `i_sdx1`–`i_sdx6` (y, z alike) | `-9` | Per-zone stretching direction: `-1` compress (toward increasing index), `0` uniform, `1` expand; which value a zone takes is the first of the *Zone rules* below. A zone of the computed-count path with any other value is refused, and one of nonzero length within the rounding of its coordinates, `4*epsilon*(L + max(abs(b0), abs(b1)))`, whatever its direction (`ERROR: grid.inp: zone <n> of the <a> axis (length <L>) lies within the rounding <r> of its coordinates; lengthen the zone or make its two ends equal`). |

**Count rule:** a given count admits one zone (no transition, uniform), or one refined zone
(`<a>_trans1`, `<a>_trans2`) with `d<a>0` and `i_type_<a>`. The uniform zone takes
`nint((<a>_trans2 - <a>_trans1)/d<a>0)` cells, its spacing refitted; a stretched region of zero
length takes no cell, and each one of nonzero length needs at least one (`ERROR: grid.inp: the
<a> axis has <n> stretched cell(s) for one|two stretched region(s); raise N<a> or move
<a>_trans1, <a>_trans2`); a region of one cell spans it. A split of the stretched cells is a
candidate only where each region of two or more cells is longer than the refitted uniform spacing
(its first cell), else the count is refused (`ERROR: grid.inp: no split of the <n> stretched
cell(s) of the <a> axis gives each stretched region of two or more cells a length above d<a>0
...`). The given count is honoured: a region given more cells than its length holds at spacings
growing from the refitted uniform spacing takes a ratio below 1, its cells shrinking toward the
boundary; a count that makes two nodes of a region coincide is refused (`ERROR: grid.inp: N<a> =
<N> puts <n> cells in the stretched region of the <a> axis of length <L> next to <a>_trans<k>,
finer than its coordinates resolve; lower N<a>`). Every other layout takes a computed count.

**Zone rules** (`grid_cartesian.f gcrt_build()` multizone_count block, `gcrt_zones()`, in this
order; the manual's *Computed counts, two refined zones and general zone layouts* states them
with every message):

1. A zone's direction is set by its two end spacings where both are stated (a contrary stated
   `i_sd<a>k` is reset with `Warning: incorrect value for i_sd<a> <k>`), else it is the stated
   one, else the layout's default: `-1, 0, 1` on 3 zones, `-1, 0, 1, 0, 1` on 5; 1, 2 and 4 zones
   have none. A direction stated at the value the program takes without it builds the same mesh.
2. `N<a>` and `d<a>0` are stated on 1 or 3 zones only, each refused on another layout
   (`ERROR: grid.inp: N<a> is stated on <n> <a> zones; ...: omit N<a>`, `ERROR: grid.inp: d<a>0 is
   stated on <n> <a> zones; ...: omit d<a>0 and state the spacings of the zones, d<a>1 ..
   d<a><n+1>`). On 3 zones `d<a>0` is the core's one spacing: a stated `d<a>2` or `d<a>3` other
   than it is refused (`... both state the spacing of the core of the three <a> zones; state the
   core's spacing once`), and a stated `i_sd<a>1..3` must be `-1, 0, 1` (on 1 zone `i_sd<a>1` must
   be `0`) where two stated end spacings do not set it (`Error: Bad input for i_sd<a><k> when d<a>0
   is also input`).
3. A uniform zone takes one spacing at its two ends from either of them, stated or passed on by
   a uniform zone before it (none: `ERROR: grid.inp: zone <n> of the <a> axis is uniform and
   neither d<a><n> nor d<a><n+1> is stated; state ...`). On a computed count it passes its
   refit spacing on, replacing a spacing stated at that junction; a uniform zone more than 0.1%
   from the value its key states prints `dx changed from <stated> to <new> in <a> zone <n>`.
4. 3 and 5 zones need `d<a>2`, `d<a>3` (and `d<a>4` on 5), which a uniform core has from either
   end (`Error: you must specify d<a><k> for this case`); 2 and 4 zones need a spacing at one end
   and a direction, stated or set by two end spacings, per zone.
5. On a computed count a stretched zone with no spacing at either end, stated or passed on, is
   refused (`... is stretched (i_sd<a><k> = <v>) and has no end spacing; state d<a><k> or
   d<a><k+1>`).

**Two-refined-zone rule (important):** with **two** refined zones on an axis the count is
**omitted** and computed (a count is refused there). For a 2-zone x layout give `x_trans1`–`x_trans4`
and one spacing of each refined zone (`dx2` or `dx3`, `dx4` or `dx5`); the program fills in the
stretching directions and the end spacings, with `sfx_max` defaulting to `1.02`. A single refined
zone may still use a given count; `z_trans1 = z0` collapses the lower stretched region.

### The 2% stretching rule

**Keep the stretch rate `sf` (ratio of adjacent mesh spacings) below ~1.02 (2%)**
— WHY: [file-flow-and-invariants.md §3 invariant #7](file-flow-and-invariants.md#3-invariants-must-hold).

As it runs, `grid_generation` prints per-direction diagnostics — point counts in each region and
**`sf1`/`sf2`** (the stretch rates in the two stretched regions, generally unequal) plus the end
spacings `Delta_end1`/`Delta_end2`, or the per-zone `sf` of a computed count. Scan **both** `sf1`
and `sf2` (a value below 1, the first region of `i_type 2`, read as its inverse); if the larger
exceeds ~1.02, **increase the point count** for that direction (or lower `sf*_max`) and
regenerate. A printed `sf` is the rate within a region; the ratio where two zones meet is in
none. `python3 skill/stages/grid/scripts/parse_stretching.py mesh.log` reads every adjacent-cell
ratio of the built mesh (column 4 of `x/y/z_points.out` beside the log, else the node lines of
`grid.dat`), names the largest with its axis, row and coordinate, cross-checks the printed `sf`,
and exits 1 when either exceeds the ceiling. Example printed block:

```
x-direction:
 n_stretch1 =   39      n_uniform =   37      n_stretch2 =   32
 sf1 = 1.01622      sf2 = 1.01932
 Delta_end1 =  2.7396E-02      Delta_end2 =  2.6906E-02
```

(A value of `1.0195` means a 1.95% stretch rate.) The manual's figure examples deliberately
violate the 2% rule for visual clarity — do not copy those rates.

### Example: Packet2

The canonical 2-D gravity-wave-packet case (`examples/Packet2`) ships a **uniform** box — no
refined-zone or stretching keywords at all:

```
Nx            800          Number of points in x
Ny            1            Number of points in y
Nz            384          Number of points in z
xL            2.0e+5      Streamwise box size
yL            2.5e+2      Spanwise box size
z0            0.0         Altitude for bottom of domain
z1            9.6e+4      Altitude for top of domain
```

Box size + count only per direction → all three directions uniform (~250 m in x and z; `Ny=1`,
thin y = 2-D x-z), `sf1=sf2=1.0`. Case facts: [Packet2 README](../../examples/Packet2/README.md);
the rank count: `skill/stages/run/scripts/launch_check.py`; matching `warmx.inp` parameters:
[warmx-inp-parameters.md](warmx-inp-parameters.md).

---

## Elevation data set

Under `i_grid 2, i_topo 1` the lower boundary is draped from elevation tiles over the box's
nodes. The box keys give the footprint relative to the reference point (`x0/x1/y0/y1` are model
coordinates; the point `(x_ref, y_ref)` sits at `(lon_ref, lat_ref)`).

### Reference point and orientation (required: `lat_ref`, `lon_ref`)

| Keyword | Default | Meaning |
|---|---|---|
| `lat_ref` | — | Latitude of the domain reference point. **Required.** |
| `lon_ref` | — | Longitude of the domain reference point. **Required.** |
| `x_ref` | `0.0` | x coordinate placed at (`lon_ref`,`lat_ref`); it must lie between the built end nodes of x (refused otherwise). Default puts the grid origin at the reference point. |
| `y_ref` | `0.0` | y coordinate placed at (`lon_ref`,`lat_ref`); it must lie between the built end nodes of y (refused otherwise); also the anchor row of the `i_y_uniform` extrusion. |
| `rot_coords` | `0.0` | Rotation of the x-y mesh relative to lines of constant latitude, in degrees, within -45 to 45 (refused outside). **Positive `rot_coords` rotates the domain clockwise** (align a ridge with an axis to refine it compactly). The solver deck takes the same key under the same name. |
| `R_earth` | `6367449.0` | Earth radius [m] of the degree-to-distance (plate-carrée) map the terrain is draped with (issues #295, #299). The solver deck takes the same key for the run's own geographic mappings (wind sampling, solar zenith angle, Coriolis sphericity, Chapman geometry), and **this deck's value is the authority** — it is the sphere the terrain was cut from, so the solver deck states the same value; `check_grid_inp.py` reports a difference as a WARN naming both values. The default is the WGS84 rectifying-sphere radius (6 367 449.1458 m), the value every WARM-X terrain mesh was draped with before the key existed, so a deck without the key reproduces its mesh; the shipped terrain examples pin it explicitly. `grid_generation` echoes the radius it drapes with beside the corner georeference and records it in `grid_params.out`. It also writes the radius INTO the mesh: a generation-2 `grid.dat` header carries `R_earth` on its third line (issue #314), and the solver compares that value with its deck to 1e-6 m — refusing a deck that disagrees, and **adopting** the header value when the deck omits the key, before the parameter checks run. So the mechanical rule is: state the radius here, and the run either inherits it or must repeat it exactly. |

### Source and interpolation

| Keyword | Default | Meaning |
|---|---|---|
| `i_dat_type` | `0` | `0` = GLOBE (30 arc-sec ~930 m, global; the ocean flag -500 reads as 0 m, every other value, land below sea level included, is kept), `1` = NASADEM (1 arc-sec, 60°N–56°S; tiles `<n\|s>NN<e\|w>EEE.hgt`, 3601×3601 big-endian int16, north row first), `-1` = SRTM (**superseded** by NASADEM; tiles `<n\|s>NN_<e\|w>EEE_1arc_v3.bil` or `_3arc_v2.bil`, little-endian int16, north row first; the 1 arc-sec tiles at and beyond 50° hold 1801 longitude columns), `2` = custom raster. Any other value is refused. NASADEM and SRTM samples below -30000 are voids, filled as each tile is read (*Void fill* below). |
| `n_fit` | `1` | Interpolation order: `1` bilinear, `2` quadratic, `3` cubic spline (higher orders smooth under-sampled coarse data). Any other value is refused. **`n_fit>1` is refused for NASADEM and SRTM (`i_dat_type ±1`)** unless the program runs with `-f`: the fit holds the whole tile set in memory (see *Limits*). `n_fit 2` averages the parabolas through a cell and the sample after or before it, and is refused where the data box holds fewer than three samples a side (`ERROR: grid.inp n_fit = 2 needs three data samples a side of the box; it spans <nx> x <ny>: set n_fit 1 or 3, or widen the box to three samples a side`). |
| `n_arc` | `1` | SRTM/NASADEM tile product in arc-seconds: SRTM `1` (v3) or `3` (v2, 1201×1201 samples), NASADEM `1` only (`ERROR: grid.inp n_arc = <n> is invalid under i_dat_type 1 (NASADEM is a 1 arc-second product; ...)`). |
| `Nx_dat` / `Ny_dat` | `0` | Longitude / latitude samples of the custom raster. **Required for `i_dat_type 2`**, each >= 2. |
| `lon_min_dat` / `lat_min_dat` | `0.0` | Longitude / latitude of the first (SW) sample of the custom raster. **Required for `i_dat_type 2`.** |
| `delt_lon_dat` / `delt_lat_dat` | `0.0` | Longitude / latitude size of the custom raster: the spacing is `delt_lon_dat/Nx_dat` (`delt_lat_dat/Ny_dat`), so the samples span `lon_min_dat .. lon_min_dat + (Nx_dat-1)*delt_lon_dat/Nx_dat`, one spacing short of `lon_min_dat + delt_lon_dat` (latitude alike). **Required for `i_dat_type 2`.** |
| `i_elev_0` | `0` | `1` = read every GLOBE sample as 0 m (the GLOBE reader only); 0 or 1. |

A custom raster is one binary file `terrain.dat` in the `data_path` directory: exactly
`Nx_dat*Ny_dat` single-precision values in the host's byte order, no record markers, longitude
fastest, the southernmost row first (another size is refused: `ERROR: grid_generation:
<path>terrain.dat holds <n> bytes; ...`); the box's geographic footprint must lie in the span of
the samples (`Error: The custom data does not cover a large enough area`).

**Void fill** (NASADEM, SRTM; `grid_topography.f gtop_fill_voids()`): along each row a run of
`n` voids between valid samples `a` and `b` takes `nint(a + (b-a)*k/(n+1))`, `k = 1..n`; a run
at a row's end takes its one valid neighbour; a row void throughout is then filled the same way
along the column. A tile with no valid sample is refused (`ERROR: grid_generation: the elevation
tile <name> holds no valid sample`). Under `-o` a missing tile reads as 0 m and then passes
through the edge taper like any other node. When run,
`grid_generation` prints the domain corner coordinates and lists any missing tiles, so it can be
run before downloading data to discover what is needed (`fetch_terrain_tiles.sh`).

### Edge taper (tanh ramp of the terrain to a constant edge altitude)

Tapering the terrain at the edges avoids numerical error, especially with periodic x/y
boundaries. Domains already at constant edge elevation (e.g. surrounded by ocean) can skip it.

| Keyword | Default | Meaning |
|---|---|---|
| `width_x` | `0.0` | Width of the x ramp (distance from untapered to fully tapered); >= 0. |
| `width_y` | `0.0` | Width of the y ramp; >= 0. |
| `x_damp0` | `-1.0e+12` | Position of the taper at the **left** x boundary; resolved from `width_x` when absent. |
| `x_damp1` | `1.0e+12` | Position of the taper at the **right** x boundary. |
| `y_damp0` | `-1.0e+12` | Position of the taper at the **bottom** y boundary. |
| `y_damp1` | `1.0e+12` | Position of the taper at the **top** y boundary. |
| `z_edge` | `0.0` | Altitude the taper reaches at the edges. |
| `h_scale` | `1.0` | Relief scale about `z_edge`, `z_b = z_edge + h_scale*(z_b - z_edge)`, applied before the shared chain (only when != 1); must be > 0 (issue #418: the forcing-amplitude ladder of a mountain-wave case). |
| `i_y_uniform` | `0` | `1` = extrude the terrain profile of the y node row nearest `y_ref` across **every** y row (a y-uniform terrain); `0` = drape each y row on its own. At `Ny=1` the shared chain extrudes node row 1 for every source, whatever this key states (*Shared chain*). Applied after `smooth_edge`. One of the two y mechanisms of *Periodic-boundary consistency* below. |

For general cases `x_damp*`/`y_damp*` need not be set (the default tapers `width_*` in from
each edge).

### Previews (`-v`)

| Keyword | Default | Meaning |
|---|---|---|
| `i_rot_vtk` | `0` | `0` = write `surface.vtk` in local (rotated) coordinates; `1` = in global coordinates (acts when `rot_coords` is not 0); 0 or 1. It does not act on the `geo_*.vtk` files. |
| `n_geo_max` | `1000` | `geo_surf.vtk` / `geo_lat_lon.vtk` are sub-sampled to about this many points a side (one skip factor for both sides, from the geometric mean of the two side counts of the data); >= 1. |

---

## Gaussian

Under `i_grid 2, i_topo 2` the lower boundary is an analytic hill on the box's nodes:
`zb = z0 + gauss_height*exp(-0.5*(((x-gauss_cent_x)/gauss_width_x)^2 + ((y-gauss_cent_y)/gauss_width_y)^2))`,
the base being the bottom node `zg(1)` (`z0`). The source reads no tiles, carries no
georeference (its header is generation 1, `n_fit 0`) and takes no data-set key: `lat_ref`,
the taper, `h_scale`, `i_y_uniform` and `data_path` are refused under it.

| Keyword | Default | Meaning |
|---|---|---|
| `gauss_height` | — | Peak above `z0` [m]. **Required**, >= 0 (the far field is `z0`). |
| `gauss_width_x` | `0.0` | Standard deviation in x [m]; `0` = uniform in x. |
| `gauss_width_y` | `0.0` | Standard deviation in y [m]; `0` = uniform in y. Not both widths 0; a strictly 2D mesh (`Ny 1`) takes `gauss_width_y 0`. |
| `gauss_cent_x` / `gauss_cent_y` | `0.0` | Centre of the hill [m]. |

The program prints `Gaussian topography: height, sigma_x, sigma_y, centre =` and the five
values. A Gaussian hill on a periodic direction: the tails reach the boundary rows only to the
extent of the widths, so state the periodic key of the wrapped direction (below) as for a data
set.

---

## Shell coordinate

Under `i_coord 1` the node lines are those of a deep spherical shell of radius `a = R_earth`
in the rotated latitude `phi'` and longitude `lam'` of a frame (issue #779): the box keys build
the node lines as in every class, and their values are metres of arc on that sphere,
`x = x_ref + a cos(phi'_C) (lam' - lam'_C)`, `y = y_ref + a (phi' - phi'_C)`, `z = r - a`, with
`(lam'_C, phi'_C)` the frame coordinates of the reference point (`lat_ref`, `lon_ref`). The
lower boundary is flat (`i_grid 1`; terrain on the shell is refused). The frames
(`coord_geometry.f`, conventions in its module header): `i_pole 1` the geographic frame,
`lam' = lon - lon_ref` wrapped into (-180, 180], `phi' = lat`; `i_pole 2` the frame rotated through the reference point
at `rot_coords` (clockwise from geographic east, the sense of the planar decks), whose origin
is the reference point; `i_pole 3` the frame of the dipole axis at `pole_colat`, `pole_lon`
(GEMINI3D `geomagnetic.f90 rotgm2gg()`). Latitudes and longitudes are spherical on the sphere
of the mesh.

| Keyword | Default | Meaning |
|---|---|---|
| `lat_ref`, `lon_ref`, `R_earth` | — | The reference point [deg] and the radius of the shell [m]. **Required**: the drape default of `R_earth` does not apply on the shell (the plasma side takes 6 371 000 m). `lat_ref` within -90 .. 90 and the point off the poles of its frame; `R_earth` positive. |
| `x_ref`, `y_ref` | `0.0` | The node-line values [m] placed at the reference point. |
| `rot_coords` | `0.0` | The rotation of the frame at `i_pole 2` [deg], within -45 to 45; `0` at `i_pole 1` and `3` (a nonzero rotation implies `i_pole 2`). |
| `pole_colat`, `pole_lon` | — | Under `i_pole 3` only: the colatitude (0 .. 180) and the east longitude (0 to below 360) of the dipole pole [deg], **required** there and refused at any other pole or under `i_coord 0`. |

The frame is validated by `coord_geometry.f cg_frame_set()`, the one statement of validity that
the solver's reader of the header applies as well; its sentence is printed after
`ERROR: grid.inp: `. The node lines stay inside the frame
(`grid_generation.f ggen_shell_nodes()`), each refused with the node it names: the lowest z node at a positive
radius `R_earth + z`; every y node at a frame latitude of magnitude below 90 degrees (the poles
of the frame are singular points of the coordinate); every x node within the wrap interval,
`|x - x_ref| / (R_earth cos(phi'_C))` below 180 degrees of frame longitude.

The header is **generation 3** (643 bytes): bytes 1 to 239 the generation-2 record of the base
box (`n_fit 0`, zero georeference on lines 1 and 2, the radius on line 3), then one 404-byte line,
blank-padded, newline at byte 643, `# coord= 1 pole= <p> lat_ref= <r> lon_ref= <r> x_ref= <r>
y_ref= <r> rot_coords= <r> R_earth= <r>` and at `i_pole 3` `pole_colat= <r> pole_lon= <r>`, each
`<r>` in `ES24.16E2` (every value reads back as the binary64 the deck states). On generation 3
the fourth line is the only source of the frame (`grid_hdr.f grid_hdr_write3()`, read by
`grid_hdr.f grid_hdr_read3()` and `grid_io.py`). The node lines follow at byte 644 in the
layout of every mesh. The solver refuses a mesh of the shell kind, naming it, until the shell
kernels of issue #779 land; `check_grid_inp.py` mirrors every rule above on the stated
extents (an extent within the rounding of a bound is the program's to decide) and reports the
solver's refusal as an INFO.

---

## Shared chain

Read under `i_grid 2` for both sources, applied after the source in this order: (data set:
`h_scale`), the x then y `(1 2 1)` filter passes, the perimeter smoothing, the extrusion (at
`Ny=1` node row 1 onto row 2 for every source, printing `strictly 2D mesh (Ny=1): terrain
extruded from y node row 1 at y = ...`; at `Ny>1` under a data set with `i_y_uniform 1` the row
nearest `y_ref`), the periodic means x then y, a round-off snap of `|zb| < 1e-10` to 0, then the
`z_b_min, z_b_max` line and the two wrap-residual lines.

| Keyword | Default | Meaning |
|---|---|---|
| `n_filt_x` | `0` | Passes of the `(1 2 1)` filter in x (recommended to remove grid-scale noise, especially for NASADEM): each count is one pass `(zb(i-1) + 2 zb(i) + zb(i+1))/4` along every x node line, its two boundary nodes kept; >= 0. |
| `n_filt_y` | `0` | Passes in y, alike; >= 0. |
| `i_smooth_edge` | `0` | `1` = smooth the terrain on the perimeter rings (`smooth_edge`); 0 or 1. |
| `n_edge_ring` | `0` | Perimeter rings smoothed under `i_smooth_edge 1`; >= 0. With `i_smooth_edge 1` and `n_edge_pass > 0` it is at most `min(Nx, Ny, max(Nx+1, Ny+2)/2)` (integer division, the built counts; 1 at `Ny=1`), the rings the mesh holds: a larger value is refused (`ERROR: grid.inp n_edge_ring = <v> exceeds <r>, the most perimeter rings of this mesh ...`). |
| `n_edge_pass` | `0` | Smoothing passes over those rings; >= 0. |
| `i_periodic_x` | `0` | `1` = set the two boundary node columns `z_b(1,:)` and `z_b(Nx+1,:)` to their mean, so a periodic-x deck reads one node column at the wrap; the program prints the largest adjustment. REQUIRED by a deck that wraps x (`iubc_x1`/`iubc_x2` = 5): the solver refuses any residual there (issues #379, #384). `gen_mesh.py` writes it from the intent `terrain.periodic_x: true` or from `terrain.i_periodic_x`. |
| `i_periodic_y` | `0` | `1` = set the two boundary node rows `z_b(:,1)` and `z_b(:,Ny+1)` to their mean, after the x wrap (so the four corner nodes take one value), the interior rows keeping their drape: the periodic-y lattice of a terrain draped in y; the program prints the largest adjustment, 0 where a saturating y taper already brings both rows to `z_edge`. A deck that wraps y at `Ny>1` needs this key or `i_y_uniform 1` (the latter under a data set only). |

### Periodic-boundary consistency

A periodic direction needs the two boundary **node** rows of `zb` to coincide: the two cells that
share the wrap face must read one terrain, and any difference between them is a terrain
discontinuity at that face. The mesh as written IS the geometry the run integrates — the solver
applies no correction and carries no tolerance — so `grid_metrics.f metrics3()` refuses any
residual on a direction the deck wraps, naming the largest one with its location (issue #384).
A taper does not by itself deliver that — the tanh mask reaches `z_edge` exactly only where the
stated taper position sits at least `2.5*width_*` inside the boundary (the issue #7 residual,
metres on a real DEM at the width-only default). A DEM draped over a y strip is worse: each y
node row gets its own profile, and on the ALO vehicle at `Ny=4` over a 2 km strip the two y
boundary rows differ by up to 659 m.

`grid_generation` reports both residuals on **every** terrain build, beside the
`z_b_min, z_b_max` line — `max_i |z_b(i,1) - z_b(i,Ny+1)|` with its argmax, and
`max_j |z_b(1,j) - z_b(Nx+1,j)|` with its argmax — stated as what a periodic wrap in that
direction would carry.

- **y**: set `i_periodic_y 1` (the two boundary node rows set to their mean, a terrain draped in
  y) or, under a data set, `i_y_uniform 1` (every row identical by assignment: a y-uniform
  terrain); either way the residual is exactly zero. `check_grid_inp.py` makes the absence of
  both an ERROR when the solver deck has `iubc_y1`/`iubc_y2` = 5 with `Ny>1`.
- **x**: set `i_periodic_x 1`. A taper that saturates leaves the columns at `z_edge` already,
  so the key is then a bitwise no-op rather than an alternative to it: `check_grid_inp.py` makes
  its absence an ERROR when the solver deck has `iubc_x1`/`iubc_x2` = 5, whatever taper the deck
  states. A mesh generated without it does not run: regenerate it rather than expecting the
  solver to repair it. `check_grid_lattice.py grid.dat` reads the residuals of a built mesh.

---

## data_path

The tile directory of an elevation data set (default: the run directory). It is the one line
admitted after the blank line that ends the keyword block (`grid_keys.f gkey_prescan()`):

```
data_path /your/path/to/elevation/data
```

- The line follows the **one blank line that ends the keyword block**; inside the block it is
  refused. After the block only `#` lines, blank lines and this one line are admitted.
- `data_path` (any case, leading blanks admitted) then exactly one path token, taken verbatim; a
  relative path is relative to the run directory; a trailing `/` is appended when absent.
- At most 512 characters with the trailing `/` (see *Limits*); no `$`: an unexpanded site key is
  refused by the program.
- Under any class but `i_grid 2, i_topo 1` the line is refused.

A committed terrain deck names the site key (`data_path ${WARMX_TERRAIN_GLOBE}`), which a staged
copy takes from `bash skill/stages/grid/scripts/terrain_data.sh fill grid.inp`:
[grid/reference/terrain.md](../../stages/grid/reference/terrain.md) section 6.

Minimal terrain `grid.inp`:

```
Nx       64     Number of points in x
Ny       1      Number of points in y
Nz       64     Number of points in z
xL       64000.0
yL       1000.0
z0       0.0
z1       32000.0
i_grid   2      terrain-following lower boundary zb(i,j) (1 = Cartesian)
lat_ref  40.0   Latitude  of reference point
lon_ref -105.0  Longitude of reference point

data_path /your/path/to/elevation/data
```

Command-line flags of an elevation data set: **`-o`** (a missing tile is ocean, elevation 0),
**`-f`** (admit the higher-order fit on NASADEM and SRTM), **`-g`** (read
every geo tile for the previews; refused without `-v`: `ERROR: grid_generation: the flag -g
selects tiles for the previews and needs -v`); the three are refused under any other class.
**`-v`** writes the previews in every class. GLOBE suits large domains
(~1000 km) with 500–1000 m spacing; SRTM/NASADEM (1 arc-sec) suit smaller (~200 km)
high-resolution domains.

---

## Limits

| Bound | Value | Origin |
|---|---|---|
| Line length of `grid.inp` | 1024 characters | the prescan buffer; a longer line is refused |
| Key length | 18 characters | `param_reader.f read_params()` label field; a longer first token names no parameter and is refused |
| `data_path` | 512 characters with its trailing `/` | `character(512)`; never truncated, refused above |
| A stated value | 0 or a magnitude within 2**-255 .. 2**255 (1.7272E-77 .. 5.7896E+76; NaN and Infinity outside); for an integer key, truncated toward zero, -2147483648 .. 2147483647 | `grid_keys.f gkey_read()` (the fourth root of the largest real over 16 and its reciprocal: a length, the difference of two coordinates, over a spacing is at most 2**511, and its square stays finite), `grid_keys.f gkey_i()`; refused otherwise (`the key <k> = <v> is neither 0 nor of a magnitude within 1.7272E-77 .. 5.7896E+76; state a value within them`, `the integer key <k> = <v> lies outside the range -2147483648 .. 2147483647; state a value within it`) |
| Cells of an axis | 1 .. 999999, given or computed (a zone, a sum of zones, an `i_fac_<a>` rounding) | the largest count the header of `grid.dat` stores (`grid_hdr.f grid_hdr_write()`, six-digit fields), named in `grid_cartesian.f gcrt_count_range()` and `grid_cartesian.f zone_count()`; a given count is refused before its node line is formed |
| Gaussian width | 0 or at least 1.0363E-76, six times the smallest stated magnitude | `grid_topography.f gtop_check()`: a node and the centre lie within three times the largest stated magnitude of each other, so each square of the exponent stays at most a quarter of the fourth power of that magnitude, below the largest real |
| A spacing with a key | above `4*eps` times the coordinates where its cells lie (the larger end of a uniform zone; the end of a stretched zone it spaces) | `grid_cartesian.f outline_s()`: the coordinates cannot resolve a smaller cell; refused, naming the key (`d<a><k> = <v> spaces zone <n> of the <a> axis at or below the rounding <r> of its coordinates where its cells lie; raise d<a><k>`; `the spacing <v> that zone <m> passes on from d<a><k>` for `d<a><k> = <v>` where a uniform zone's refit replaced the value the key states; `the spacing <v> that zone <n> refits from d<a><k>` for the refit a uniform zone lays from a keyed spacing, judged across the zone) |
| Arrays sized by counts | no bound on their product: the memory of the host (the solver refuses a deck whose horizontal plane with its ghost layer, `(Nx+2)*(Ny+2)`, exceeds 2147483647, `check_inputs.f horizontal_plane_count block`) | `grid_keys.f gkey_alloc_check()`: an array the memory cannot hold (`zb` of `(Nx+1)*(Ny+1)` nodes, the data samples under the box, a `-v` preview) is refused, naming it and its extents (`the array <name> of <n1> x <n2> values cannot be allocated; lower the counts that size it, or run where that memory is available`) |
| Rotation | `|rot_coords| <= 45` degrees; `0` on the shell at `i_pole 1` and `3` | refused outside |
| Shell node lines | y within -90 .. 90 degrees of frame latitude (exclusive), x within -180 .. 180 degrees of frame longitude from the reference (exclusive), `R_earth + z0 > 0` | the poles of the frame and the longitude wrap (`grid_generation.f ggen_shell_nodes()`); refused outside |
| Higher-order fits | `n_fit 2, 3` over NASADEM or SRTM only with `-f` | the fit holds the tile set in memory: about 18 GB over a 760 km x 128 km box at 1 arc-second; GLOBE and custom rasters are unaffected |
| Zones per axis | 1 + the leading run of given `<a>_trans1`..`<a>_trans4` (at most 5; a 5-zone axis holds its zone 3, between its two refined zones, as `zone 3 (up to its midpoint)` and `zone 3 (past its midpoint)`); the table holds `d<a>1`..`d<a>7` and `i_sd<a>1`..`i_sd<a>6` | the label blocks `x_trans(4)`, `dx(7)`, `i_sdx(6)` (y, z alike) of `grid_cartesian.f gcrt_labels()` |
| SRTM/NASADEM tiles | the readers of `i_dat_type ±1`, `-o`, `-f`, `-g`, `n_arc` | run on synthetic tiles in the products' formats, never on downloaded tiles: the site holds GLOBE tiles only; the tracked tests (`test_gridgen_tiles.py`) write such tiles and run the program on them, and no tracked test or battery reads a downloaded tile |

---

## Zonal refinement (solver-side x/y point halving)

A distinct feature (`doc/source/user/zones.rst`) that **halves the number of x/y points by a factor of 2 above specified `k` indices ("interfaces")**, letting simulations reach altitudes of ~500 km. This is set up for the **solver** in `warmx.inp`, not in `grid.inp`.

| Keyword | Meaning |
|---|---|
| `k_interface1`, `k_interface2`, … (array, up to 9) | k indices at which the x/y resolution is halved. Each must be in `1..Nz`, sit **strictly above** the terrain fade top (`k_interface(1) >= k_fade+1`; an interface exactly at the fade-top row is refused since issue #80 — the fade-top row carries a round-off terrain residual), and leave `Nx` divisible by `2^i` at the i-th interface (`Ny` likewise, unless `Ny=1` — see below). |
| `n_pencil_y` | Set as the processor limit is approached for large cases (boundary extrapolation requires more than 1 point per processor). A single **global** value must exactly divide the y count of **every** zone — see the factor rule below. |

Constraints: interfaces must be **strictly above the fade region** for terrain cases (the solver aborts *"Interface must sit strictly above the fade region: require k_interface(1) >= k_fade+1"* otherwise — the fade level comes from `z1_fade` vs the z-mesh; `check_decomp.py --k-fade` already enforced the strict form, so the solver now matches the validator), the point count must be **divisible by 2 at each successive interface** (x always; y unless `Ny=1`), and there must be **at least one rank per zone** (hard error otherwise).

> **STRICT 2-D (`Ny=1`) uses x-only halving.** With `Ny=1` the solver halves `Nx` only and y stays
> one cell in every zone — verified machine-identical to the equivalent quasi-2D slab at fixed dt,
> and cheaper by the slab's `Ny` factor in the lower zones. `Ny>1` decks still require `Ny`
> divisible by `2^i` at interface `i` (*"ERROR: Ny is not divisable at interface"* otherwise), so a
> **quasi-2D periodic-y slab** needs `Ny` divisible by `2^#interfaces` (e.g. `Ny=4` for two
> interfaces; Ny then halves 4→2→1). For thin slabs and strict 2-D set `n_pencil_y=1`; the
> decomposition is then **z-only**, so the useful rank count is capped at ~`Nz/2` and must divide
> `Nz`. `check_decomp.py zones` validates both forms. Note: a strictly-2-D run's adaptive dt is
> larger than the slab's (no y acoustic-CFL constraint) — expected, not an error.

> **Decomposition-friendly Ny (the hand-choice rule; issue #97).** Divisibility by
> `2^n_interfaces` is necessary but **not sufficient** for parallelism: at runtime a single
> global `n_pencil_y` must exactly divide the y count in **every** zone
> (`set_pencil_dims.f`), which reduces to dividing the **top-zone count**
> `Ny/2^n_interfaces`, and the zoned ionosphere additionally requires
> `Ny/2^n_interfaces >= 2*n_pencil_y` (`check_inputs.f`). So **pick `Ny` so the
> top-zone count has useful small factors.** If the top-zone count is prime or factor-poor
> (e.g. `Ny=872` with 3 interfaces → top zone `109`, prime), every `n_pencil_y>1` is
> silently rejected and the run is limited to z-only parallelism — `i_fac_y` cannot see
> this, because it only rounds the computed count to a multiple of the factor.
> `check_decomp.py zones --ny N --k-interfaces ... --np <ranks>` prints the legal
> `n_pencil_y` menu, flags a factor-poor top-zone count, and suggests friendly neighbors.
>
> **Pinning a computed count to an exact target.** `grid_generation` rounds a computed count to
> the **nearest multiple** of `i_fac`, so setting `i_fac_y` to the desired total `Ny*`
> itself pins the count exactly at `Ny*` — valid while the raw computed count lies in
> `[Ny*/2, Ny* + Ny*/2 − 1]` with `Ny*/2` in integer (floor) division, ≈ ±50%; above
> that band the count rounds to `2*Ny*` (the rounding is `mod(N, i_fac) < i_fac/2`,
> integer division). Below it the rounding would subtract the whole count: on an axis with
> stretched zones that leaves a stretched zone with no cell, which is refused
> (`ERROR: grid.inp: i_fac_<a> = <v> leaves zone <n> of the <a> axis with <m> cell(s);
> lower i_fac_<a> or state N<a>`, the second remedy on a 1- or 3-zone axis; the same refusal
> meets any subtraction, inside the band too, that a short stretched zone cannot absorb), and on a **fully-uniform** axis a shrink
> that would leave `< 1` point grows the axis to `Ny*` itself instead — a below-band raw
> count still lands on target, with the uniform spacing rescaled to `extent/Ny*`
> (run-verified: raw 10 + `i_fac_x=64` → `Nx=64`). Use a friendly `Ny*`
> from the `check_decomp.py` suggestion list.
> Run-verified (2026-07-30): on the IonoAMR x axis (computed count 1616, stretched
> flanks) `i_fac_x=1601` lands `Nx=1601` exactly, the ±nudge absorbed into the flank
> stretch rates (still < 2%).
>
> **How the nudge is absorbed (issue #100, fixed 2026-07-30).** The count adjustment is
> distributed over the axis's **stretched (`sf≠1`) zones**, folding into their stretch
> rates so every zone extent and all uniform spacings are preserved. On a
> **fully-uniform** computed axis (e.g. a refined zone spanning the whole extent, as in
> the IonoOpenY x and y axes) the **largest uniform zone** absorbs the change instead:
> its count moves to the nearest multiple and its **spacing is recomputed over the
> fixed zone extent**, announced loudly (`i_fac_y =  21: fully uniform axis, absorbing
> the count change ... spacing 1.5000E+03 -> 1.7143E+03`). Before the fix this case
> terminated with a silent division-by-zero SIGFPE. If the uniform spacing matters more than
> the count, pick the extent/spacing so `extent/spacing` is already a multiple of the
> factor — the printed message makes the trade visible either way. Zero-extent flank
> zones (a transition point sitting on a domain boundary) never receive any of the
> adjustment.

Each zone writes its data to a **separate file** (`vel_<zone>.NNNNNN`, plane `xz01_<zone>_NNNN.vtk`; load multiple files to view an x-z or y-z plane); zones can be added on restart by editing the first header file ([restart](../../stages/run/reference/restart.md)). Validate the placement + divisibility with `check_decomp.py zones --nx N --ny N [--nz N] --k-interfaces K1,K2,... --k-fade K` (add `--np <ranks>` for the legal `(n_pencil_y, n_pencil_z)` factorizations), then confirm the decomposition with a short real `warmx` run ([run](../../stages/run/SKILL.md) sizes MPI ranks).
