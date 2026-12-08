# Building a Cartesian grid with `grid_generation`

`grid_generation` reads `./grid.inp` and writes `grid.dat`; this page covers the box, which
every mesh has, and the Cartesian class (`i_grid 1`, the default: a flat lower boundary at
`z0`). A terrain-following mesh (`i_grid 2`) adds a topography section to the same deck
([terrain.md](terrain.md)). Every key of `grid.inp` is catalogued once in
[mesh-inp-parameters.md](../../../warmx/reference/mesh-inp-parameters.md); this page is the
operational how-to. Generate the deck from grid choices with `gen_mesh.py` (§4) rather than
annotating one field by field. `$G` below is `<repo>/skill/stages/grid/scripts`.

Contents: [1. Running it](#1-running-it) · [2. The box](#2-the-box) ·
[3. Refined zones and the 2 % rule](#3-refined-zones-and-the-2--rule) ·
[4. Authoring the deck from grid choices](#4-authoring-the-deck-from-grid-choices) ·
[5. Advanced layouts](#5-advanced-layouts) · [6. Worked invocations](#6-worked-invocations)

## 1. Running it

From the run directory (outside the checkout), with `grid_generation` linked there and
`grid.inp` present:

```bash
./grid_generation | tee mesh.log      # grid.dat, x/y/z_points.out, grid_params.out
./grid_generation -v | tee mesh.log   # the same, plus the previews grid_{xz,yz,xy}.vtk
```

It deletes any `grid.dat` first, so a refused build leaves none. It prints the mesh statistics
per direction (point counts, stretch rates, end spacings; read them, §3), the counts
(`Nx = ... Ny = ... Nz = ...`, the record of a computed count) and the header line
(`grid.dat header: generation 1 (159 bytes; no georeference, n_fit 0)` in this class). `grid_params.out` lists every
key of the deck's classes with the value used, tagged `DEFAULT` when the deck omits it and
`RESOLVED` for a computed count. The VTK planes are previews for ParaView, written only under
`-v`, to confirm the refined zone and the stretching before a long run; the solver reads only
`grid.dat`. A refusal prints its reason and exits with status 1 (the messages keep their own
wording; the exit status marks the refusal). `check_grid_inp.py grid.inp` reports offline the
refusals the deck text decides, the given-count split (grid_cartesian.f outline_n()) among
them; a PASS does not cover those decided on the built axes (by rule, a refusal that needs the
whole count a stretched zone's solve computes: a zone whose rounded count reverses its
direction or that no count lets grow within `sf<a>_max`, an `i_fac_<a>` adjustment that
empties or reverses a zone, a zone whose end spacing the zone before it sets; `x_ref`/`y_ref`
inside the box) nor the `n_edge_ring` bound of a computed count, so the build is the last
check.

## 2. The box

One extent per direction is required; the counts (`Nx`, `Ny`, `Nz`) are given, or computed when
absent (§5). Give the extent as a size (`xL`: x spans `-0.5*xL .. +0.5*xL`), a range (`x0`,
`x1`), or both (they must agree). `yL` is required even for a 2-D `Ny 1` case (the program
stops with `you have not specified y0, y1, or yL`). A direction with only a count and an extent
is uniform; a refined zone (§3) clusters points. A uniform direction may instead state its
spacing and no count: `xL 1.0e4` with `dx0 300` builds `Nx = ceiling(1.0e4/300) = 34` cells of
294.12 m (the program prints `dx changed from ... to ... in x zone 1` and `grid_params.out`
tags the count `RESOLVED`); a quotient `q = (b1 - b0)/d` within `4*epsilon*(q + max(|b0|,
|b1|)/d)` of a whole number is that number (`2.1/0.3` gives 7 cells, not 8; `10000.1 ..
10001.2` at 0.1 gives 11). The count of an axis is at most 999999, the largest count the
header of `grid.dat` stores: a given count outside 1 .. 999999 is refused before its node line
is formed (`N<a> = <v> lies outside 1 .. 999999, the largest count grid.dat stores; state a
count within them`), and so is a rounded quotient, or any count the program computes, above it
(`zone <n> of the <a> axis takes more than 999999 cells, the largest count grid.dat stores;
raise the spacing or shorten the zone`), a computed axis whose zone counts sum above it (`the
<a> axis takes <q> cells up to zone <n>, above 999999, the largest count grid.dat stores; raise
the spacings or shorten the axis`) and one whose `i_fac_<a>` rounding takes the total above it
(`i_fac_<a> = <v> takes the <a> axis to <q> cells, above 999999, the largest count grid.dat
stores; lower i_fac_<a> or state N<a>`). Before any of these, a stated value other than 0 whose
magnitude lies outside 2**-255 .. 2**255 (the fourth root of the largest real over 16 and its
reciprocal, so that the square of a length over a spacing, at most 2**511, stays finite; `NaN`
and `Infinity` among them) is refused for every key (`the key <k> = <v> is neither 0 nor of a
magnitude within 1.7272E-77 .. 5.7896E+76; state a value within them`), and an integer key
whose value truncated toward zero lies outside -2147483648 .. 2147483647 (`the integer key
<k> = <v> lies outside the range -2147483648 .. 2147483647; state a value within it`).

**A flat lower boundary above sea level.** Under `i_grid 1` the lower boundary is the plane
`z = z0`, so a Cartesian domain over a plateau or a lake surface states that altitude as
`z0` (and `z1` or `zL` above it):

```
Nx     256
Ny     1
Nz     128
xL     5.12e+4
yL     500.0
z0     1500.0      flat lower boundary at 1500 m
z1     3.15e+4
```

`warmx.inp` states the same `z0` (the deck check compares `Nx`, `Ny`, `Nz`, `z0` and `i_grid`
across the two decks), and the background profiles must cover the column from `z0` up. A
lower boundary that is not flat is a terrain-following mesh ([terrain.md](terrain.md)).

## 3. Refined zones and the 2 % rule

A refined direction has a uniform fine interior of spacing `dx0` (`dy0`, `dz0`) between
`x_trans1` and `x_trans2`, with stretched zones growing the spacing toward both boundaries:
it needs the two transition coordinates and the spacing. With a given count the uniform zone
takes `nint((trans2 - trans1)/d<a>0)` cells (its spacing refitted), and `i_type_<a>` chooses
how the remaining cells are shared between the two stretched zones:

| `i_type_<a>` | Behaviour |
| --- | --- |
| `0` | Match the stretch rates of the two stretched zones (unequal end spacings; place the refined zone to get the asymmetry). |
| `1` | Match the end spacings of the two stretched zones. |
| `2` | Start the lower zone at the stated spacing `d<a>1` at `<a>0`, growing to the uniform spacing at `<a>_trans1` (a fine spacing near the surface); the upper zone takes the rest. It needs `d<a>1` and both transitions; the start zone's count and its refusals are in the manual (`doc/source/user/grid_generation.rst`, *A start spacing at the lower boundary*). The report prints that zone's `sf1` below 1 (the rate counted from `<a>_trans1` downward); read its inverse. |

Any other value is refused; without a count `i_type_<a>` has no effect. A given count together with `<a>_trans1` requires `i_type_<a>`
(`grid_cartesian.f stretch_type block`; the catalogue default 1 does not apply there): a deck
without it stops with `Required input i_type_z is missing`, and `gen_mesh.py` sets it. A count
is stated on one zone or three only (on 2, 4 or 5 zones: `N<a> is stated on <n> <a> zones; ...:
omit N<a>`), on three with `d<a>0` (`a given N<a> with <a>_trans1 needs d<a>0, <a>_trans1 and
<a>_trans2`), and it must leave a stretched cell to each
stretched zone of nonzero extent (`the <a> axis has <n> stretched cell(s) for one|two stretched
region(s)`); a zone of zero extent (a transition on the boundary) takes none. The count is
honoured: a stretched zone given more cells than its length holds at spacings growing from the
refitted `d<a>0` takes a ratio below 1, its cells shrinking toward the boundary; a count that
makes two of its nodes coincide is refused (`N<a> = <N> puts <n> cells in the stretched region
... finer than its coordinates resolve; lower N<a>`). A stated spacing
(`d<a>0`, `d<a>k`) must be positive, and the transitions lie inside the extent in
non-decreasing order.

**The 2 % rule.** Excessive stretching produces spurious oscillations
([file-flow invariant #7](../../../warmx/reference/file-flow-and-invariants.md#3-invariants-must-hold)),
so every stretch rate stays at or below about 1.02. `grid_generation` prints the rates:

```
  z-direction:
   n_stretch1 =   12      n_uniform =   13      n_stretch2 =   29
   sf1 = 1.01443      sf2 = 1.02035
   Delta_end1 =  1.8011E-02      Delta_end2 =  2.7047E-02
```

`sf1`/`sf2` are the ratios of adjacent cell sizes in the first and second stretched zones
(generally unequal), `Delta_end1`/`Delta_end2` the end cell sizes. The loop: build, read the
larger `sf` per direction, and if it exceeds about 1.02 raise that direction's count (or omit
the count and set `sf*_max`, default `1.02`, so the program computes it; §5), then rebuild. A
uniform direction reads `1.00000`. A printed `sf` is the rate within a zone: the ratio where
two zones meet (a stretched zone whose end cell differs from the next zone's spacing) appears
in no `sf` line. `$G/parse_stretching.py mesh.log` applies the check to every ratio of
adjacent cells of the built mesh: column 4 (`str_fact`, a contracting row negative) of
`x_points.out`, `y_points.out` and `z_points.out` beside the log (`--mesh-dir` names another
directory), else the node lines of `grid.dat`; it names the largest with its axis, row and
coordinate, keeps the printed `sf` as a cross-check, and exits 1 when either exceeds the
ceiling (`--mesh-only` reads a staged mesh without a log). `plot_grid.py` marks where it fails. For example, a 2-D box of
100 km by 40 km with a 100 m fine zone over 8-20 km reads `sf1 ≈ 1.035` at `Nz 256` (the
lower stretched zone over the cap) and passes at `Nz 384`: the final count comes from the
loop, not from a guess.

## 4. Authoring the deck from grid choices

`gen_mesh.py` (the mesh counterpart of case-setup's `gen_deck.py`) turns a small
`grid-choices.json` into `grid.inp`, exits 3 naming a missing high-impact choice, and refuses
to write a deck `check_grid_inp.py` rejects (it validates beside a `warmx.inp` already in the
run directory, so the cross-deck rules apply when one is there):

```bash
python3 $G/gen_mesh.py grid-choices.json -o .    # writes grid.inp into the run directory
```

The file carries only the choices; the mechanical fields follow from them:

```json
{
  "Nx": 512, "Ny": 1,
  "xL": 1.0e5, "yL": 250.0, "z0": 0.0, "z1": 4.0e4,
  "z_stretch": {"method": "zone", "dz0": 100.0,
                "z_trans1": 8.0e3, "z_trans2": 2.0e4, "sfz_max": 1.02}
}
```

- `method`: `uniform` (count and extent only), `zone` (fine `d<a>0` in `[trans1, trans2]`;
  with `sf<a>_max` the count is computed and omitted from the deck, so the spec states none),
  `two_zone` / `general` (§5).
- A `terrain` block makes the deck `i_grid 2` and writes its topography section
  ([terrain.md](terrain.md)); an `i_grid` the spec states must agree with it. A `forest` block refuses a mesh the planned patch
  forest cannot tile. A field the generator does not know is elicited, never ignored; the
  docstring of `gen_mesh.py` lists every key.

## 5. Advanced layouts

Field detail: [mesh-inp-parameters.md, the box](../../../warmx/reference/mesh-inp-parameters.md#box).

- **Two refined zones per direction** (`x_trans3`/`x_trans4`) require the max-stretch-rate
  method: omit that direction's count and give one spacing of each refined zone (`dx2` or
  `dx3`, `dx4` or `dx5`; not `dx0`); the program computes the count and stops if the count or
  `dx0` is also given. It sets the directions and gives each uniform zone its spacing at both
  ends (the zone rules: [mesh-inp-parameters.md, the box](../../../warmx/reference/mesh-inp-parameters.md#box)).
  This holds in z as well, including collapsed
  end zones (`z_trans1 = z0`, `z_trans4 = z1`); run `parse_stretching.py` after the build,
  since a tight `i_fac_z` or zone layout can still break the 2 % rule.
- **Max stretch rate:** `sfx_max`/`sfy_max`/`sfz_max` (default `1.02`, above 1, else refused)
  cap the rate and let the program compute the count; set one only for gentler stretching
  than 2 %. A zone whose cells grow from one stated spacing `d` takes the least count within
  the rate, and one whose cells shrink from it the largest, provided `n*d` keeps the direction
  (at most its length `L` growing, at least `L` shrinking, to the rounding of the length);
  else one cell when its step from `d` (`L/d` growing, `d/L` shrinking) lies within 1 ..
  `sf<a>_max`, else the build is refused (`cannot grow|shrink from its spacing <d> at a rate
  of at most sf<a>_max = <s>`; for a growing zone with `L < d` the message ends
  `lengthen the zone or lower the spacing`, otherwise `lengthen the zone, raise sf<a>_max or
  lower the spacing`). At a shrinking length of at least `d/(1 - 1/sf<a>_max)` the rate is lowered
  (each cell `1 - d/(2L)` of the one before, `Warning: stretching rate reduced`), and just
  below that length the count grows without bound and the last cell shrinks toward zero (the
  zone's report line prints its end spacings). A zone of zero length takes no cell; one of
  nonzero length within the rounding of its coordinates is refused, whatever its direction
  (`zone <n> of the <a> axis (length <L>) lies within the rounding <r> of its coordinates;
  lengthen the zone or make its two ends equal`), as is a spacing with a key (a stated
  `d<a>k` or `d<a>0`, or one a uniform zone or a zone of zero length passes on) at or below
  `4*eps` times the coordinates where its cells lie
  (the larger end of a uniform zone; the end of a stretched zone it spaces): `d<a><k> = <v>
  spaces zone <n> of the <a> axis at or below the rounding <r> ...; raise d<a><k>`, the key
  named as `the spacing <v> that zone <m> passes on from d<a><k>` where a uniform zone's
  refit replaced the value it states; a uniform zone's own refit of a keyed spacing is judged
  so across the zone, named `the spacing <v> that zone <n> refits from d<a><k>`.
- **Decomposition factors** `i_fac_x`/`i_fac_y`/`i_fac_z` round a computed count to a
  multiple of the factor (down when `mod(N, i_fac)` is below `i_fac/2`, else up; no effect
  beside a given count) by sharing the change among the stretched zones, each keeping its
  extent and its built-from spacing with its ratio refitted (on an axis with none, the largest
  uniform zone takes it through its spacing); a rounding that would leave a stretched zone
  with no cell is refused (`i_fac_<a> = <v> leaves zone <n> of the <a> axis with <m> cell(s);
  lower i_fac_<a> or state N<a>`), one left with one cell spans it, and one whose length holds
  its new count only with cells against its direction is refused (`i_fac_<a> = <v> gives zone
  <n> of the <a> axis <m> cells, which its length <L> holds only with the cells ...`); the
  remainder goes one cell at a time in a fixed order (`grid_cartesian.f outline_s()`), so one
  zone can take two. These refusals and that of a total above the largest count name the
  remedy `or state N<a>` only on a 1- or 3-zone axis, where a count may be stated (with
  `d<a>0`), and end with `lower i_fac_<a>` on the others (`grid_cartesian.f d0_layout()`).
  Divisibility is all they guarantee: on a zoned `Ny > 1` deck vet
  the computed count with `check_decomp.py zones` (grid [SKILL.md](../SKILL.md#build-and-check)),
  and to pin an exact target set `i_fac_y` to the target itself (the band where that works
  and how a fully uniform axis absorbs the change:
  [mesh-inp-parameters.md, zonal refinement](../../../warmx/reference/mesh-inp-parameters.md#zonal-refinement-solver-side-xy-point-halving)).
- **Header record:** every mesh carries one. A Cartesian header is generation 1 (159 B,
  `n_fit 0`, zero georeference, so the solver checks only `Nx`/`Ny`/`Nz` against it); a
  reader probes the record by content, never by size. A terrain mesh over an elevation data
  set writes generation 2 ([terrain.md §2](terrain.md#2-parameters-that-trap)).
- **General zones:** for a fine-low, coarse-high vertical profile a hand-written general
  deck (`dz1..dz4` with `i_sdz` `0,1,0`) also works; `gen_mesh.py`'s `method: general`
  writes one zone of a computed count from `d<a>1`, `d<a>2`, `i_sd<a>1` and no `z_trans` (it
  elicits a given `N<a>`, which on one zone builds uniform cells and reads none of them, and
  `d<a>3..`, `i_sd<a>2..`, `sf<a>_max`, which one zone does not read). Two stated spacings of a
  zone set its direction (a contrary `i_sd<a>k` is reset with a warning) and its count, and so
  do two known at a stretched zone (one passed on or set by the solve of the zone before,
  whatever `i_sd<a>k` states): equal within the rounding of the length, the zone is uniform.
  The zone must then be longer than both (or lie at or below the larger within `len_tol()`,
  the rounding of its length and coordinates: one cell); its real count
  `1 + ln(dr/dl)/ln((L-dl)/(L-dr))` within its rounding (`len_tol()` carried to it to first
  order) of a whole number is that number, else rounded up where the cells grow and down
  where they shrink (the last cell then lies at or on the zone's side of the far spacing);
  where that count reverses the direction, the build is refused. Messages number the zones
  as the deck does (a 5-zone axis names `zone 3 (up to its midpoint)`, `zone 3 (past its
  midpoint)`; the second half takes its direction from its two end spacings once the first
  half has passed it one). The bridge is built as two halves that meet at its midpoint: a
  half that no whole count growing from the core spacing within `sf<a>_max` spans (a bridge
  of an odd number of cells of the core spacing among them) is refused by the rate rule of
  the first half. The six-zone keys (`dx1`-`dx7`, `i_sdx1`-`i_sdx6`, directions `-1`, `0`,
  `1`) are in the catalogue.

## 6. Worked invocations

Uniform box (Packet2: `Nx 800`, `Ny 1`, `Nz 384`, 200 km wide and 96 km tall, 250 m
spacing):

```json
{ "Nx": 800, "Ny": 1, "Nz": 384, "xL": 2.0e5, "yL": 250.0, "z0": 0.0, "z1": 9.6e4 }
```

```bash
python3 $G/gen_mesh.py grid-choices.json -o .   # grid.inp; every direction uniform
./grid_generation -v | tee mesh.log             # grid.dat + previews
python3 $G/parse_stretching.py mesh.log         # 1.00000 everywhere
```

The case workflow around it, from the spec to the gated launch:
[Packet2 README](../../../examples/Packet2/README.md). Stretched box: the `z_stretch` (or
`x_stretch`) block of §4, then the loop of §3, and `grid_xz.vtk` (under `-v`) in ParaView.

See also: [executables.md](../../../warmx/reference/executables.md) (what `grid_generation`
reads and writes) and
[file-flow-and-invariants.md](../../../warmx/reference/file-flow-and-invariants.md).
