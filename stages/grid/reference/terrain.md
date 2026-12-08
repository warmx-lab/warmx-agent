# Building a terrain-following grid with `grid_generation`

How to generate `grid.dat` for a terrain-following run (`i_grid 2`). The deck is the one
`grid.inp`: the box of [cartesian.md](cartesian.md), then a topography section that selects
its source (`i_topo 1` an elevation data set, the default; `i_topo 2` a Gaussian hill). Every
key is catalogued once in
[mesh-inp-parameters.md](../../../warmx/reference/mesh-inp-parameters.md#elevation-data-set).
Author the deck with `gen_mesh.py` and a `terrain` block in `grid-choices.json`
([cartesian.md §4](cartesian.md#4-authoring-the-deck-from-grid-choices)). The validation
status of the terrain path is that of its shipped examples (NZ2D, NZ3D) in
[skill/examples/README.md](../../../examples/README.md); the grid review's depth follows it.
`$G` below is `<repo>/skill/stages/grid/scripts`.

Contents: [1. What the topography section does](#1-what-the-topography-section-does) ·
[2. Parameters that trap](#2-parameters-that-trap) ·
[3. Elevation data sources](#3-elevation-data-sources) ·
[4. DEM tiles: the store and the per-case fetch](#4-dem-tiles-the-store-and-the-per-case-fetch) ·
[5. Command-line flags](#5-command-line-flags) · [6. The data_path line](#6-the-data_path-line) ·
[7. Edge damping and the periodic lattice](#7-edge-damping-and-the-periodic-lattice) ·
[8. Determining the domain](#8-determining-the-domain) ·
[9. A Gaussian hill](#9-a-gaussian-hill) ·
[10. End-to-end procedure](#10-end-to-end-procedure)

## 1. What the topography section does

Under `i_grid 2` the program builds the box and then the 2-D terrain elevation map `zb(i,j)` on
its nodes; `warmx` distorts the mesh at run time, setting the bottom layer to the terrain,
damping the distortion with height and returning to Cartesian at `z1_fade` (x and y stay
Cartesian).

- One deck, read in one pass: the box keys, `i_grid 2`, the source selector and its keys, the
  shared chain (filters, perimeter smoothing, periodic means), and for a data set the
  `data_path` line after the blank line. A key of a source the deck does not select is
  refused, as is a topography key under `i_grid 1`.
- `warmx.inp` sets the same `i_grid 2` and `z1_fade`, the altitude where terrain stops
  affecting the mesh.
- `grid.dat` (double precision, Fortran order): `x(1:Nx+1)`, `y(1:Ny+1)`, `z(1:Nz+1)`, then
  `zb(1:Nx+1, 1:Ny+1)`, after the header record (§2).
- `grid_params.out` records every key used (the radius, the resolved taper bounds, the
  `data_path`); the solver's `params.out` is never touched, so the mesh may be built in the
  run directory.
- ParaView previews, only under `-v`: `surface.vtk` (local rotated coordinates, global with
  `i_rot_vtk 1`), `outline.vtk`, and over a data set `geo_surf.vtk` (geo-referenced; complete
  with `-g`) and `geo_lat_lon.vtk`.
- **Waypoints.** Over an elevation data set a `waypoints.inp` beside `grid.inp` (one point per
  line: a name of letters with at most one period, which follows a letter, then its latitude
  and longitude; `#` lines are comments and blank lines are skipped) is mapped into mesh
  coordinates and written to `waypoints.out` (name, latitude, longitude, x and y in km, and the
  rotated x and y) after `grid.dat` is closed, on every build with or without `-v`; outside the
  data set the file is not read. A line that does not read as a name, a latitude and a
  longitude stops the program with status 1 by its line number (`ERROR: waypoints.inp line
  <n>: not a name followed by a latitude and a longitude (grid.dat is written; waypoints.out
  stops before this line)`).

## 2. Parameters that trap

Under an elevation data set only `lat_ref`/`lon_ref` are required; the rest default
(`rot_coords` 0, positive clockwise, within ±45 degrees; `n_fit` 1; `n_filt_x`/`n_filt_y` 0;
`width_x`/`width_y` 0). The box's `x0`/`x1`/`y0`/`y1` and any refinement bounds are model
coordinates relative to the reference point.

- **`R_earth`** (default `6367449.0` m) is the sphere the terrain is draped on, and the mesh
  deck's value is the authority: the run inverts the same map for its wind sampling, solar
  zenith angle, Coriolis factor and Chapman geometry, so the solver deck states the same
  value. `check_grid_inp.py` warns on a difference (against a `warmx.inp` beside `grid.inp`, or
  `--deck`); a generation-2 header carries the radius, and the solver refuses a deck that
  disagrees by more than 1e-6 m and adopts the header's value when the deck omits the key.
- **The header record:** over a data set `grid.dat` carries the generation-2 record (the
  159-byte generation-1 lines, then `# R_earth= ...`, newline at byte 239) with the
  georeference the solver adopts; over the Gaussian source the generation-1 record with
  `n_fit 0`. A reader probes the record by content, never by file size. A program built
  before generation 2 (issue #314) refuses a generation-2 mesh, and in a milestone A/B the
  mesh is arm state
  ([validate](../../validate/SKILL.md#arm-provenance-and-reading-a-difference)).
- **`n_fit`** takes 1, 2 or 3; `n_fit > 1` is refused for NASADEM and SRTM
  (`i_dat_type ±1`, high memory) unless run with `-f`; higher orders serve GLOBE, coarse or
  custom data. `n_fit 2` needs three data samples a side of the box (a narrower data box is
  refused: set `n_fit 1` or `3`, or widen the box).
- **`n_arc`** names the tile product: SRTM `1` or `3` arc-seconds, NASADEM `1` only (another
  value is refused).
- **`n_edge_ring`** under `i_smooth_edge 1` (with `n_edge_pass > 0`) is at most the number of
  perimeter rings the mesh holds, `min(Nx, Ny, max(Nx+1, Ny+2)/2)` (1 at `Ny 1`); a larger
  value is refused.

## 3. Elevation data sources

| `i_dat_type` | Source | Resolution | Coverage | Use for |
|---|---|---|---|---|
| `0` | GLOBE (NOAA) | 30 arc-sec, about 930 m in latitude | whole earth, 16 tiles `a10g`-`p10g` | large (about 1000 km) domains at 500-1000 m spacing |
| `1` | NASADEM | 1 arc-sec (about 31 m) | 60°N to 56°S | smaller (about 200 km) domains at 50-200 m spacing |
| `-1` | SRTM (USGS), superseded by NASADEM | 1 arc-sec (`n_arc 1`) or 3 arc-sec (`n_arc 3`) | 60°N to 56°S | prefer NASADEM |
| `2` | custom `terrain.dat` | user-defined | user-defined | any other product |

- GLOBE is undersampled for fine meshes; higher-order interpolation only smooths it, and on
  meshes coarser than about 1000 m `n_fit 2/3` is close to linear. Its ocean flag `-500`
  reads as 0 m; land below sea level keeps its negative elevation, so state `z0` at or below
  the lowest terrain (the solver refuses a terrain more than half a bottom cell below `z0`).
  Its samples lie half a sample inside the tile edges; the tiles are chosen for the box widened
  by half a sample, and a box beyond the samples of -90 .. 90 N or -180 .. 270 E (the tiles
  west of 90 W read again past 180 E) is refused, naming `lon_ref + 360` (`- 360` east of
  270 E) for grid.inp and warmx.inp, or a move of `lat_ref`.
- NASADEM/SRTM are finely sampled: `n_fit 1` is adequate; smooth grid-scale variation with
  `n_filt_x`/`n_filt_y` passes (each count one `(1 2 1)` pass, the boundary nodes kept).
  Their voids (samples below -30000) are filled linearly along each row as every tile is read,
  each tile alone (a void run across a seam can leave the two tiles different values on their
  shared edge), and a tile with no valid sample is refused. A tile holds its four edges, so a
  node on its north or east edge, or on the last sample of GLOBE or a custom raster, is
  interpolated in the last cell, and a node within 1e-6 of a sample cell of the first or last
  sample lies on it, on 0 E and 0 N as elsewhere (`grid_topography.f gtop_end_cell()`). A
  tile is named by its longitude in -180 .. 179 (east of 180 E `w180`, west of 180 W `e179`),
  so a box across 180 E reads the tiles on both sides. This site holds GLOBE tiles only.
- Custom data is one `terrain.dat` of exactly `Nx_dat*Ny_dat` single-precision values (host
  byte order, no record markers, longitude fastest, the southern row first) with
  `lat_min_dat`, `lon_min_dat`, `delt_lat_dat`, `delt_lon_dat` and `Nx_dat`, `Ny_dat` (each
  at least 2) stated. Sample `(i, j)` lies at `lon_min_dat + (i-1)*delt_lon_dat/Nx_dat`,
  `lat_min_dat + (j-1)*delt_lat_dat/Ny_dat`, so the samples end one spacing short of
  `lon_min_dat + delt_lon_dat`; the box must lie inside the samples' span.

## 4. DEM tiles: the store and the per-case fetch

Tiles are downloaded once into a shared store and reused across cases, one subfolder per data
set (`globe/`, `nasadem/`, `srtm/`, `custom/`). `$G/terrain_data.sh` manages the store:
`status` (read-only readiness), `init`, `path <i_dat_type>` (the `data_path` for a case),
`globe --from DIR | --download` (all 16 tiles cover the earth), `nasadem [tiles]`, `creds`
and `fill` (a staged deck's site key, §6); it resolves the store as `--store DIR`, else
`WARMX_TERRAIN_DATA` (the environment, else the site file), else
`skill/terrain_data` (ignored by git). This site's store is named in the site profile
([site-vega.md](../../../warmx/reference/site-vega.md)). State-changing subcommands (`init`,
`globe`, `nasadem`) run after the user approves them.

Which tiles a case needs is known only once its deck exists. From the staged run directory
(`grid.inp` with `i_grid 2, i_topo 1`, and `grid_generation` present):

```bash
bash $G/fetch_terrain_tiles.sh   # lists the domain's tiles via grid_generation, fetches the missing NASADEM ones
./grid_generation -o             # build; a server-absent (ocean) tile reads as elevation 0
```

The fetch is idempotent (present tiles are skipped), refuses a deck that reads no tiles, and
warns when `data_path` is not the store's subfolder for the deck's `i_dat_type`. NASADEM needs
an Earthdata account: credentials come from `~/.netrc` or `EARTHDATA_*`, which the user sets
up (`terrain_data.sh creds` prints how); an agent never types, stores or prints a credential.
GLOBE and custom data are only reported, and SRTM is fetched by hand from USGS EarthExplorer.

## 5. Command-line flags

| Flag | Effect |
|---|---|
| `-v` | Write the previews (every class). |
| `-o` | Treat a missing tile as ocean (elevation 0, then tapered like any node) instead of halting; a sample a present tile also holds keeps that tile's value, so a node on a present tile's edge takes its edge samples; NASADEM/SRTM carry no ocean tiles. |
| `-f` | Allow `n_fit > 1` for NASADEM and SRTM (otherwise a halt, for memory). |
| `-g` | Read every geo tile, for the complete `geo_surf.vtk`; needs `-v` (refused without it). |

`-o`, `-f` and `-g` apply to an elevation data set and are refused under any other class;
an unknown argument is refused. Without `-o` a missing data file halts the program with an
error.

## 6. The data_path line

The program reads elevation files from the working directory unless the deck names a
`data_path`: the one line admitted after the blank line that ends the keyword block.

```
...                     the box keys
i_grid   2
lat_ref  40.0   Latitude  for reference point in domain
lon_ref -105.0  Longitude for reference point in domain

data_path /your/path/to/elevation/data
```

Any other content after the blank line, a second `data_path`, a `data_path` inside the block
or one with no or several paths is refused (`check_grid_inp.py` reports each offline). The path
is read whole, up to 512 characters with its trailing `/`; a relative path is relative to the
run directory. Point it at the store's subfolder for the deck's `i_dat_type`.

Every shipped terrain deck (the examples' and the validate stage's assets, all GLOBE) names
the site key instead of a directory, `data_path ${WARMX_TERRAIN_GLOBE}`, so no deck carries
the tile directory of one site. In the staged run directory, before the build:

```bash
bash $G/terrain_data.sh fill grid.inp
```

It writes the site's GLOBE tile directory (`WARMX_TERRAIN_GLOBE`: the environment, else the
site file of the [site profile](../../../warmx/reference/site-vega.md)) into that line and
changes no other byte; it refuses an unset key by name, a value the program cannot read, and a
deck that is a symbolic link or a tracked file, and leaves a deck whose `data_path` names a
directory untouched. A deck left unfilled is refused by the program
(`data_path holds an unexpanded site key`). The batteries and the seam gate fill the decks
they stage themselves.

## 7. Edge damping and the periodic lattice

Damp the terrain to a constant elevation at the domain edges, above all on periodic
directions; a domain already flat at its edges (ocean) can skip it. A tanh ramp of width
`width_x`/`width_y` starts at `x_damp0`/`x_damp1`/`y_damp0`/`y_damp1` (default: `width_*`
inward from each edge) and clamps to `z_edge`. The ramp reaches `z_edge` exactly only where
the stated damp position lies at least `2.5*width_*` inside the boundary; the width-only
default leaves a residual of order 1e-3 of the terrain height (metres on a real DEM), and a
skirt of `2*width_*` still leaves a mask of 1.5e-8. The program warns when the mask does not
saturate. Example (NASADEM, Rocky Mountains, rotated −30°): `rot_coords -30`,
`n_filt_x`/`n_filt_y 2`, `i_dat_type 1`, `width_x`/`width_y 5.0e4`,
`x_damp0 -1.0e5`/`x_damp1 1.5e5`, `y_damp0 -1.0e5`/`y_damp1 1.0e5`, `z_edge 1.5e3`, and the
`data_path` line.

**Periodic lattice.** Damping is not periodicity. On a direction the solver deck wraps
(`iubc_*` = 5) the two boundary node rows of `zb` must coincide exactly, because the two cells
sharing the wrap face read one terrain; the solver integrates the mesh as written, with no
correction and no tolerance (`grid_metrics.f metrics3()` refuses any residual, names the
largest with its location and the keys that repair it), and a DEM draped over a y strip gives
each y row its own profile, so its boundary rows differ by the terrain's variation across the
strip. So generate the lattice exactly:

- **y**: a terrain draped in y takes `i_periodic_y 1` (`terrain.i_periodic_y: 1`), which sets
  the two boundary rows to their mean and keeps the interior drape; over a data set
  `i_y_uniform 1` (grid choices `terrain.periodic_y: true`) extrudes the profile of the y node
  row nearest `y_ref` across every row instead. The Gaussian source has no `i_y_uniform` (its
  only extrusion is that of every `Ny 1` mesh): its y intent resolves to `i_periodic_y 1`.
- **x**: `i_periodic_x 1` (`terrain.periodic_x: true`) sets the two boundary node columns to
  their mean. A saturating taper already brings them to `z_edge`, which makes the key a
  bitwise no-op there, not an alternative to it.

`check_grid_inp.py` reports a missing key as an ERROR on every direction a `warmx.inp`
beside `grid.inp` wraps (y at `Ny > 1`), whatever taper the deck states. The program prints
both residuals on every terrain build beside its `z_b_min, z_b_max` line
(`max_i |z_b(i,1) - z_b(i,Ny+1)|` and `max_j |z_b(1,j) - z_b(Nx+1,j)|` with their locations);
read the one of each wrapped direction. For a mesh you did not just build,
`python3 $G/check_grid_lattice.py grid.dat --deck warmx.inp` measures both on the mesh itself
and fails on the one the run would refuse, naming both y keys (issue #863). A nonzero residual
on a wrapped direction is a mesh to regenerate, not a run to launch.

## 8. Determining the domain

1. Pick a reference point (`lat_ref`, `lon_ref`): a landmark, the geometric centre, or the
   centre of a refined region.
2. Optionally rotate the domain (`rot_coords`, positive clockwise) so a feature such as a
   ridge lies along an axis, where a compact refined region resolves it.
3. Distances in the rotated frame become the box's `x0`/`x1`/`y0`/`y1`, the angle
   `rot_coords`, the refinement bounds `x_trans1`/`x_trans2`/...; keep them consistent with
   the reference point.

Source choice, smoothing and damping are physical choices: put them to the user and check
them; a valid deck with wrong terrain is not a success.

## 9. A Gaussian hill

An idealized orography (a mountain-wave or hill-flow test) needs no tiles: `i_topo 2` builds
`zb = z0 + gauss_height*exp(-0.5*(((x-gauss_cent_x)/gauss_width_x)^2 + ((y-gauss_cent_y)/gauss_width_y)^2))`
on the box's nodes, with the widths as standard deviations (`0` = uniform in that axis, not
both 0). In grid choices:

```json
{ "Nx": 256, "Ny": 1, "Nz": 128, "xL": 1.024e5, "yL": 500.0, "z0": 0.0, "z1": 3.2e4,
  "terrain": {"i_topo": 2, "gauss_height": 400.0, "gauss_width_x": 4000.0,
              "periodic_x": true} }
```

which `gen_mesh.py` writes as the box, `i_grid 2`, `i_topo 2`, `gauss_height 400.0`,
`gauss_width_x 4000.0` and `i_periodic_x 1`. A strictly 2D mesh (`Ny 1`) takes
`gauss_width_y 0`; a nonzero width is at least 1.0363E-76, six times the smallest stated
magnitude, so that the exponent stays finite at every node (`grid_topography.f gtop_check()`). The shared chain (`n_filt_*`, `i_smooth_edge`, at `Ny 1` the extrusion of
node row 1, the periodic means) applies;
the georeference, the taper, `h_scale`, `i_y_uniform` and `data_path` belong to the data set
and are refused. The header is generation 1 (`n_fit 0`), so the run takes its geography from
`warmx.inp` alone. The program prints `Gaussian topography: height, sigma_x, sigma_y, centre =`;
check that the hill's tails are negligible at a wrapped boundary, or the periodic mean of
`i_periodic_x 1` absorbs them into the boundary columns.

## 10. End-to-end procedure

1. Stage the run directory outside the checkout and link `grid_generation` and `warmx` into
   it ([grid SKILL.md](../SKILL.md#stage-the-run-directory-and-write-the-mesh-deck)).
2. Write `grid.inp` with `gen_mesh.py` (the box, then the reference point, `i_dat_type`,
   smoothing, damping, periodic keys, `data_path`; or a Gaussian hill, §9), or copy a shipped
   deck; where `data_path` names the site key, `terrain_data.sh fill grid.inp` writes the
   directory (§6). Check a hand-written deck with `check_grid_inp.py grid.inp`.
3. Over a data set, fetch the tiles (§4); `fetch_terrain_tiles.sh` first runs the program to
   list the corners and the required tiles.
4. `./grid_generation` (`-v` for the previews; over a data set `-o` for ocean, `-g` for the
   complete `geo_surf.vtk`, `-f` for higher-order NASADEM/SRTM interpolation) writes `grid.dat`,
   the point listings and `grid_params.out`.
5. Inspect `surface.vtk` / `outline.vtk` (under `-v`), read the residual lines (§7), run
   `plot_grid.py grid.dat --i-grid 2`, and present the grid review (grid SKILL.md, Stage gate).
6. Case-setup states `i_grid 2` and `z1_fade`, with `Nx`/`Ny`/`Nz` equal across `grid.inp`
   (or its `RESOLVED` counts in `grid_params.out`), `warmx.inp` and `grid.dat`; the rank count
   is the run stage's `launch_check.py`.

Shipped terrain decks to start from: `skill/examples/NZ2D/`, `NZ3D/` (with its
`grid-choices.json`); each names the site key (§6).
