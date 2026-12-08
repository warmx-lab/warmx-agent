# The measured gates of a background build

Recurring task: a background build refuses or flags a blend seam or a source lattice, a
seam is to be placed or widened by hand, or a script iterates a build in place. This page
states what the gates read and decide and how a refusal is resolved. The reasoning and the
sizing guidance in full: `doc/source/user/assim.rst`, sections "Choosing the blend seams"
and "The horizontal and time lattice".

Contents: [Where the gates run](#where-the-gates-run) ·
[Blend seams](#blend-seams) · [Seam width](#seam-width) ·
[Generation base of a run-model layer](#generation-base-of-a-run-model-layer) ·
[The regeneration loop under auto](#the-regeneration-loop-under-auto) ·
[The horizontal and time lattice](#the-horizontal-and-time-lattice) ·
[The merge transcript](#the-merge-transcript) · [Seam shear table](#seam-shear-table) ·
[Iterating in place](#iterating-in-place)

## Where the gates run

Both gates read the converted `grid.<layer>` files, the bytes `merge_wind` reads.
`build_background.py` runs them after the convert loop, the first point where those files
exist, lattice first and blend second (a layer that does not cover the lattice is
extrapolated horizontally, so seam numbers quoted against it would describe data the
merge is not reading), then writes the resolved `plan.json` beside `merge_wind.inp`.
`planner.py` runs them only under `--data-dir <converted dir>`; without it its range checks
use the registry's nominal ranges and are advisory. The registry check is applied at the
ramp edges (`z_blend ± dz_blend`), where the merge evaluates each source, so a ramp
reaching past a declared ceiling or floor is flagged even when the band edge fits.

## Blend seams

A seam hands over across the ramp `z_blend ± dz_blend`: the merge evaluates the lower
source up to `z_blend + dz_blend` and the upper source down to `z_blend - dz_blend`, and
past a source's last node its interpolating spline extrapolates the end cubic with no
diagnostic. `--z-blend` and `--dz-blend` (kilometres, one value per seam, ascending;
`--dz-blend` is the half-width) state the seams; omitted, the centres are the layer band
tops and the half-widths the registry's `blend_dz_km` floor. `--payload-top <seam>:<km>`
sets a science floor for a seam's ramp base (seams numbered as the `z_blend<n>` keys).

`merge_wind` itself checks the geometry before it reads a source and refuses, naming the
key: a non-positive `dz_blend<n>`, seams that do not ascend with the source order,
overlapping ramps, a ramp outside the stated `[zo0, zo1]`, and a ramp that begins at or
above the last node of the realized ladder (a uniform ladder ends up to `dz0` below `zo1`,
and the source above such a seam would write no level). A ramp whose top alone passes the
last node is well posed and accepted. The data span is the gates' question:

| `--blend-policy` | behaviour |
|---|---|
| `clamp` (default) | keep the stated seams and refuse one whose ramp reaches past a source's measured per-frame data span (`clamp_blends`); the message names the seam, the evaluated altitude, the worst frame's data top, how many frames fall short and the admissible window |
| `auto` | re-place each seam inside its window and size its half-width from the measured source disagreement (centre and width iterated to a fixed point; each seam floored by the ramp top the seam below resolved to, so rerunning `auto` on a written `plan.json` reproduces its keys); a half-width the window cannot hold is a refusal unless `--accept-seam-shortfall` |
| `report` | record the finding without refusing |

The window keeps the `blend_margin_km` clearance (`--blend-margin`) at both ends, so a
ramp base never lands on the upper source's lowest node, where its natural spline imposes
`y'' = 0`. A source with a time-varying vertical grid has a per-frame data top: the ramp
must clear the worst frame. `--accept-seam-shortfall` accepts a ramp narrower than the
target, never one the sources cannot hold; an empty window is refused whatever the flag.

## Seam width

`blend_dz_km` (5 km) is a floor, not a recommendation. The blend weight's peak slope is
`1.25/dz_blend`, so a source-to-source difference handed over across the ramp induces
`1.25*|dUh|/dz_blend` of shear, sized on the horizontal disagreement vector
`|dUh| = hypot(|dU|,|dV|)`; the width that holds it at `blend_shear_target`
(`--blend-shear-target`, m/s/km) is `1.25*|dUh|/target`. The ramp is also at least the
coarser source's local node spacing at the seam. `auto` enforces both floors.

## Generation base of a run-model layer

HWM14 and NRLMSIS are computed, not downloaded, so the builder chooses the base of their
ladder (`run_model_z0`) before the merge, from the layer's band base and the seam under
it, at `ramp_lo - blend_margin_km` of the stated seam when that is lower. A stated
`--z-blend/--dz-blend` therefore buys a wider ramp by generating the layer under it. After
the gate, under every policy, the layer's converted data bottom is re-checked at or below
the foot of its ramp. A run-model layer's data bottom in the blend report is a generated
base, not a validity limit of the source. `clamp` and `report` generate each layer once.

## The regeneration loop under auto

Under `auto` there is no stated seam to follow, so the base is settled by iteration
(`resolve_run_model_bases`). The gates run with the shortfall refusal deferred; a seam
whose resolved half-width falls short of the width rule, and whose window floor is the
upper layer's own generated data bottom, reads off the base the wanted ramp needs (the
ramp laid inside the window with only the floors the sources own: the registry floor plus
the clearance, a `--payload-top`, the ramp top of the seam below), recorded as
`regen_base_km` (`planner._regen_base_request`). The layer is regenerated from that base
(a local model run, no download), re-converted, and both gates run again.

- The loop stops on its fixed point, the pass on which no base moves;
  `--run-model-regen-max` (default 8) bounds a request that keeps deepening. It iterates
  because the width rule reads the disagreement at the seam, which exists only where both
  layers hold data. Each pass resolves from the plan's request, so the outcome does not
  depend on the number of passes.
- Every pass is printed under `=== RUN-MODEL REGENERATION ===` and recorded in `plan.json`
  as `blend_report['run_model_iterations']` (the passes, the bound and why the loop
  stopped).
- A seam whose window is empty (the generated base plus its clearance above the lower
  source's data top less the clearance) is deferred to the loop the same way, its wanted
  width measured on the raw overlap band of the two sources (`want_dz_source`); the final
  gate still refuses an empty window the regeneration could not open.
- A wanted ramp that does not fit even without the generated base asks for nothing: that
  shortfall is the sources'. A shortfall that survives is imposed by the sources (the
  lower source's data top, a `--payload-top`, the ramp below) or by the iteration bound,
  and the refusal names the passes, how the loop stopped, the base a further pass would
  ask for and the remedies: a larger `--run-model-regen-max`, a stated seam, or
  `--accept-seam-shortfall`.

## The horizontal and time lattice

The seam keys place the vertical hand-over only. `merge_wind` adopts source 1's x, y and
t axes as the product's lattice and splines every other source onto them, extrapolating
past a source's own range horizontally and in time as well. There is no by-design reach
here (source 1 is the target), so every finding is actionable.

| `--lattice-policy` | behaviour |
|---|---|
| `refuse` (default) | reject a plan whose later sources do not cover source 1's measured x/y/t lattice (`check_lattice`); the message names the layer, the axis, both spans and node counts, and how many lattice nodes lie outside and by how much |
| `report` | record the findings as warnings; never stops, not even on an unreadable or non-monotone axis |

- Coverage is the only criterion; node counts may differ (0.25° against 5°, hourly
  against 3-hourly).
- `check_lattice` applies the merge's coordinate semantics: signed date-line unwrap,
  endpoint flip, wind-header branch normalisation, the strict-monotonicity refusal, then
  each later layer's longitude branch anchored to layer 1's by the axis midpoint (a shift
  of 360·k, k ∈ {−1, 0, 1}, a tie keeping k = 0). That is exact when the spans overlap;
  near-global or periodic sources are outside its scope and may draw a spurious finding:
  align their branch at CONVERT.
- The gate is measured-only: the registry records no bbox or time coverage, so without
  converted files it reports that it did not run.
- The lattice is never clamped to the intersection: source 1's lattice is the product's
  grid and header range, and narrowing it would change the product without the plan
  saying so. Widen the under-covering source's domain or window at CONVERT, or narrow the
  request.
- An axis is resampled unless the source already carries the merge lattice on it: equal
  node counts agreeing to 1/1000 of the target axis's local node interval (a tolerance
  scaled to float32 storage). A legacy time axis in absolute epoch seconds stays outside
  that tolerance and is resampled.
- `build_background.py` refuses a `--dt-hours` that does not divide 24, since another
  cadence leaves the reanalysis and run-model layers with different last frames; a hand
  merge has no such gate ([manual-pipeline.md §3](manual-pipeline.md)).

## The merge transcript

Before it decides whether to resample, `merge_wind` prints a span line per source and axis
(the source's span and node count against the lattice), warns on every lattice node
outside a source's bounding box or time window (a t-axis `WARNING` is a misaligned
cadence), refuses a one-node source axis on an interpolated direction, and refuses at load
a source whose x, y or t axis or height column is not strictly ascending. It is the only
check that also covers source 1's own axes and the vertical ladders: read it on every
build, and always on a hand merge.

## Seam shear table

After the build, `seam_shear_table` prints the mean and maximum `|dU/dz|`, `|dV/dz|` and
`|dUh/dz|` across each ramp and its two neighbouring bands and flags (`FLAGGED`) a ramp
whose `|dUh/dz|` stands out against both. `|dUh/dz|` is the magnitude of the horizontal
shear vector, `hypot(|dU/dz|,|dV/dz|)`, not a shear of the vertical velocity. On a
hand-built product: [manual-pipeline.md §5](manual-pipeline.md).

## Iterating in place

The planner caches each converted file it parses under a digest of the bytes each payload
is read from, so a `grid.<layer>` (or `info.`/`background.<layer>`) rewritten in place with
the same size, second and inode is read again, not served from the previous pass.

- A gate identifies each byte range at most once (`planner.span_snapshot`, entered
  automatically; an enclosing `with planner.span_snapshot():` composes). It bounds
  re-reads and is not a filesystem snapshot: a rewrite landing mid-gate between two
  ranges' first reads is picked up by the later one, so one verdict can span it.
- Each range keeps only its current version; `planner.clear_span_cache()` releases a
  finished tree.
- A gate hashes one pass over the files it reads, so its added cost grows linearly with
  the tree.
