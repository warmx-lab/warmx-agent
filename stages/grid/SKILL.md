---
name: grid
description: "Use to stage a run directory and author, build and check its mesh: grid.inp and grid_generation, grid.dat, stretching, zonal and patch-forest tiling checks, terrain elevation data, and the grid review that fixes Nx/Ny/Nz and i_grid before the deck is written. Not for the deck (use case-setup); not for the rank count (use run)."
---

# grid: the mesh of a run directory

The grid is the first authoring step of a case: after the spec CONFIRM, before
[case-setup](../case-setup/SKILL.md). A stretched mesh lets `grid_generation` compute its point
counts, so the final `Nx`/`Ny`/`Nz`, `i_grid`, extents and any `k_interface*` are fixed here
and case-setup reads them into `warmx.inp`: one way, with no copy-back. `grid.dat` holds the
double-precision cell-vertex coordinates (`Nx+1`, `Ny+1`, `Nz+1` nodes, Fortran order); it
must exist in the run directory before `warmx` launches and is regenerated whenever a count
or an extent changes.

How-to: [reference/cartesian.md](reference/cartesian.md) (the box, refined zones, the
2 % loop, the grid-choices file), [reference/terrain.md](reference/terrain.md)
(the topography section: DEM data, the Gaussian source, the taper, the periodic lattice),
[reference/convergence.md](reference/convergence.md) (whether a mesh's results are converged at
resolved scales, and the labels a reported result carries), the tool index
[scripts/README.md](scripts/README.md), and the field catalogue
[mesh-inp-parameters.md](../../warmx/reference/mesh-inp-parameters.md). Worked example of
the whole case workflow: [Packet2](../../examples/Packet2/README.md).

## Stage the run directory and write the mesh deck

Work in a directory outside the checkout: the programs write their outputs into the working
directory ([file-flow invariant #3](../../warmx/reference/file-flow-and-invariants.md#3-invariants-must-hold)).
With `<repo>` the checkout:

```bash
mkdir -p <run_dir> ; cd <run_dir>
ln -s <repo>/src/grid_generation . ; ln -s <repo>/src/warmx .
G=<repo>/skill/stages/grid/scripts
python3 $G/gen_mesh.py grid-choices.json -o .               # grid.inp
bash $G/terrain_data.sh fill grid.inp                       # elevation data set: the site's tiles
```

One program, `grid_generation`, reads one deck, `./grid.inp`: the box, and under `i_grid 2`
a topography section with its source (`i_topo 1` an elevation data set, `2` a Gaussian hill).
`gen_mesh.py` turns the grid choices (counts, extents, stretching, an optional `terrain`
block, an optional `forest` block) into `grid.inp`, exits 3 naming a missing high-impact
choice to elicit, and writes no deck its checker rejects; the file format is
[cartesian.md §4](reference/cartesian.md#4-authoring-the-deck-from-grid-choices). A
hand-written deck is checked with `check_grid_inp.py grid.inp` (with `warmx.inp` beside it
the cross-deck rules apply too: `i_grid`, `R_earth`, the periodic keys).
A shipped terrain deck, and one generated from grid choices that state it, names the site
key `data_path ${WARMX_TERRAIN_GLOBE}`: `terrain_data.sh fill` writes the site's GLOBE tile
directory into the staged copy and leaves a deck naming a directory untouched
([terrain.md §6](reference/terrain.md#6-the-data_path-line)).
Extent, resolution, refinement placement and the terrain source are physical choices of the
confirmed spec: surface each one, never guess it; a valid mesh that under-resolves the
feature is not a success. Do not write `warmx.inp` here. The other programs (`convert_filt`,
`vel2slice`, ...) are reached through `PATH` ([run](../run/SKILL.md#where-runs-execute)).

## Topology and build path

`i_grid` takes the solver's codes in both decks and is equal in `grid.inp` and
`warmx.inp` (absent in `grid.inp` = 1); `validate_deck.py` and the runners refuse a difference.

| `i_grid` | Mesh | `grid.inp` |
|---|---|---|
| 1 | Cartesian, flat lower boundary at `z0` | the box |
| 2 | Cartesian with a terrain-following lower boundary `zb(i,j)` | the box and the topography section |

| Path | Use when | How-to |
|---|---|---|
| Uniform Cartesian | the feature fills the domain (Packet2) | [cartesian.md](reference/cartesian.md) |
| Stretched or refined Cartesian | the science lives in a band (a packet altitude, a shear layer) | [cartesian.md §3, §5](reference/cartesian.md#3-refined-zones-and-the-2--rule) |
| Terrain-following | orography at the lower boundary, fading to Cartesian at `z1_fade` | [terrain.md](reference/terrain.md) |
| Zonal refinement (solver side) | tall domains (to about 500 km): x/y counts halve above each `k_interface*` of `warmx.inp` | [mesh-inp-parameters.md](../../warmx/reference/mesh-inp-parameters.md#zonal-refinement-solver-side-xy-point-halving), `doc/source/user/zones.rst` |

Two unrelated features share the word "zone": a refined zone of `grid.inp` (finer
spacing in a band, a mesh feature) and zonal refinement (`k_interface*` in `warmx.inp`, a
solver feature that needs `Nx` divisible by `2^n` at the n-th interface, `Ny` too unless
`Ny = 1`, and on a terrain mesh every interface strictly above the fade top). Confirm which
one the user means before authoring.

## Build and check

```bash
./grid_generation | tee mesh.log               # grid.dat, grid_params.out; -v adds the VTK previews
python3 $G/parse_stretching.py mesh.log        # the 2 % rule; exit 1 on a violation
python3 $G/plot_grid.py grid.dat --i-grid 1    # QC figures (numpy + matplotlib: site profile)
```

A refusal prints its reason and stops with exit status 1, leaving no `grid.dat` (an unreadable
`waypoints.inp` line stops after it is written); the elevation data set takes `-o`, `-f`, `-g`
([terrain.md §5](reference/terrain.md#5-command-line-flags)).

- **2 % rule.** Every ratio of adjacent cells stays at or below about 1.02 in every direction, or
  the scheme produces spurious oscillations
  ([file-flow invariant #7](../../warmx/reference/file-flow-and-invariants.md#3-invariants-must-hold)).
  `parse_stretching.py` reads every ratio of the built mesh (column 4 of `x/y/z_points.out`
  beside the log, else the node lines of `grid.dat`), where two zones meet too, names the
  largest with its axis, row and coordinate, and cross-checks the printed `sf`. On a violation raise that direction's count, or omit it and set `sf*_max`, and rebuild
  ([cartesian.md §3](reference/cartesian.md#3-refined-zones-and-the-2--rule)).
- **Counts.** `Nx`/`Ny`/`Nz` agree across `grid.inp` (or the `RESOLVED` counts of
  `grid_params.out`), `grid.dat` and, next, `warmx.inp` (case-setup's `check_dims.py`). The rank count is not a mesh property:
  `skill/stages/run/scripts/launch_check.py` decides it at launch
  ([run](../run/SKILL.md#the-rank-count)); `check_decomp.py ranks` and `zones --np`
  preview it here.
- **Zonal refinement.** `python3 $G/check_decomp.py zones --nx N --ny N --nz N
  --k-interfaces K1,... [--k-fade K] [--np P]` checks the divisibility through every halving
  and the placement above the fade top. On a zoned `Ny > 1` deck run it with `--np` before
  freezing `Ny`: one `n_pencil_y` must divide the top zone's count `Ny/2^n`, so a prime or
  factor-poor top zone (`Ny 872` with three interfaces leaves 109) restricts the run to
  z-only parallelism, which `i_fac_y` cannot prevent; the tool prints the legal
  `n_pencil_y` menu and nearby friendly counts. An ionosphere deck with `i_pencil_ion 1`
  places non-uniform z pencils by the ion-band partition: preview it with
  `zones ... --i-pencil-ion 1 --k-iono-beg K`, which reproduces the solver's `dims.out`
  (`--help` states how the band weight is resolved; a chain that must keep one layout states
  `w_pencil_ion`: [restart.md](../run/reference/restart.md)).
- **Patch forest.** A mesh that will host a forest (`i_amr 1`) meets the forest's tiling
  rules (`check_inputs.f`, the i_amr block): run `python3 $G/check_decomp.py forest` with
  the planned `--nx --nz --k-interfaces --amr-bx --amr-bz --amr-max-level` (or `--deck`), or
  give `gen_mesh.py` a `forest` block, before building; a failing rule names the nearest
  admissible `Nx`, interface rows and `amr_bx`.
- **Periodic terrain.** On every direction the solver deck wraps (`iubc_*` = 5) the two
  boundary node rows of the terrain `zb` coincide exactly; the solver refuses any residual.
  Generate them so (`i_periodic_y 1`, or over an elevation data set `i_y_uniform 1`, in y;
  `i_periodic_x 1` in x; `check_grid_inp.py` demands the key whatever the taper), read the
  program's two residual lines, and clear a mesh you did not just build with
  `python3 $G/check_grid_lattice.py grid.dat --deck warmx.inp`
  ([terrain.md §7](reference/terrain.md#7-edge-damping-and-the-periodic-lattice)).
- **Resolution studies on terrain.** Meshes of one terrain that differ in `dz` must share the
  spin-up in physical units: keep `z1_fade`, `i_damp_wind` and `t_force`, and leave
  `zc_damp_wind`/`zw_damp_wind` unset, since the load derives them from the highest terrain node
  and `z1_fade`, not from the rows (issue #925); a pair a deck states is compared as stated.

## Outputs

| File | Content |
|---|---|
| `grid.dat` | The mesh `warmx` reads. An ASCII header record precedes the nodes: generation 2 (239 B, carrying the georeference and `R_earth`) over an elevation data set, generation 3 (643 B, the frame record; refused by the solver until the shell kernels of #779) on the shell (`i_coord 1`), generation 1 (159 B, `n_fit 0`) otherwise; the solver refuses a file without it and compares its counts with the deck's. A reader probes the record by content (`grid_io.probe_header`, the mirror of `grid_hdr.f grid_hdr_probe()`) and takes the probed length as the node offset, never an offset from the generator or the file size. |
| `x_points.out`, `y_points.out`, `z_points.out` | Point and stretch-rate listings. |
| `grid_params.out` | Every key of the active classes with its value (`DEFAULT`, `RESOLVED` for a computed count) and the `data_path`; never the solver's `params.out`. |
| `waypoints.out` | Under an elevation data set with a `waypoints.inp` beside `grid.inp`: each named point in mesh coordinates, written after `grid.dat`. |
| `grid_{xz,yz,xy}.vtk`, `surface.vtk`, `outline.vtk`, `geo_*.vtk` | Previews for ParaView, written only under `-v` (`geo_*.vtk` over an elevation data set). |
| `<grid>_*.png` | `plot_grid.py` figures (mesh, dz, stretch rate, terrain surface). |

## Stage gate (mandatory)

A grid that misses or under-resolves the feature wastes the whole run, and case-setup builds
the deck around its counts. Follow the [stage-gate protocol](../../warmx/reference/stage-gate.md)
and STOP for the user's approval before case-setup. The gate is code-enforced: `spec_gate.sh`
refuses a launch without a user-approved `grid` entry in the run directory's ledger.

The RESULT (PASS / PARTIAL / FAIL) states numbers:

- the extent (`xL`/`yL`/`z0`/`z1`; over an elevation data set the corner latitudes and
  longitudes the program prints) and, for terrain, the elevation range of `zb`;
- the spacing dx/dy/dz against the target scale, in points per wavelength against the amplitude cut of the filters
  the deck arms, and against the propagation cut where the wave's arrival is a result
  ([convergence.md](reference/convergence.md) section 2);
- the larger `sf` per direction (a uniform direction reads `1.00000`);
- `grid.dat` written, with counts consistent across the files;
- the planned rank count, previewed with `check_decomp.py ranks --nz N --np P` (unzoned) or
  `zones ... --np P` (for a zoned `Ny > 1` deck, its `n_pencil_y` menu line);
  `launch_check.py` decides it at launch;
- a forest: the `check_decomp.py forest` verdict;
- each wrapped direction of a terrain mesh: its residual line, reading exactly zero.

Then what a script cannot judge, from `plot_grid.py` or the VTK previews: does the domain
cover the feature at the intended resolution, and is the refined zone where the science is?
The depth of the review follows [stage-gate.md §6](../../warmx/reference/stage-gate.md#6-verbosity-mode--tie-depth-to-validation-status).
Only after the user's explicit approval (never `true` before they say yes):

```bash
python3 <repo>/skill/stages/run/scripts/manifest.py stage_record \
  <run_dir>/.stage_ledger.json grid PASS "<one-line self-assessment>" true
```

## Next

[case-setup](../case-setup/SKILL.md) reads `Nx`/`Ny`/`Nz`, `i_grid`, `z0`, the extents and any
`k_interface*`; then [run](../run/SKILL.md) launches through the gate, which checks the
recorded grid approval.
