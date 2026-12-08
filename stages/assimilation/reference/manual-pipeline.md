# Manual (expert) pipeline — convert → merge → stabilize by hand

`build_background.py` runs this whole chain from one command and auto-generates
the per-run config; use this page only when you need to drive a step by hand
(a new source, a custom merge, debugging one stage of the chain).

Work in a directory outside the checkout (a campaign rig). Interpreter: the one the
site profile (`skill/warmx/reference/site-vega.md`, section *Toolchain*) names for the
netCDF tools, with numpy, scipy, xarray, netCDF4, matplotlib, PyYAML, requests, cdsapi,
pymsis and pyhwm2014 (cfgrib with ecCodes only for GRIB input; `ambiance` for the
pressure-to-height fallback); `<py>` below. The Fortran tools `merge_wind` and
`stabilize_wind` are in `<repo>/src` after `make all` and run from the working
directory. The `<py> -c` probes below import the stage's modules: run them with
`PYTHONPATH=<repo>/skill/stages/assimilation/scripts`. The gate semantics this page
refers to: [merge-gates.md](merge-gates.md).

## 1. Download / run each source's adapter

Each adapter (see the [source table](../SKILL.md#sources-and-stacks)) writes a
NetCDF the converter ingests.

## 2. Convert to WARM-X binary — `convert_assim_data.py`

Reads each source's NetCDF and writes `background.<dataset>` + `grid.<dataset>`
+ `info.<dataset>` at the source's native resolution. It imports a per-run
`input_convert.py` from the working directory — `build_background.py` generates
it; a minimal hand-written one needs only `NAME`/`SOURCE`/`FILE_NAME` (subsets
default to `None`). To **union** complementary sources over the same altitudes
(HWM U/V + MSIS T), list both files with `combine = True` so one
`background.<name>` carries U,V,T.

```python
# ./input_convert.py — minimal hand-written config
import numpy as np
NAME = ['era']; SOURCE = ['era']            # output background.<NAME>; adapter token
FILE_NAME = ['era.202410_1-3.nc']; PATH = ['.']
combine = True
date = np.datetime64('2024-10-01')
t0 = t1 = lat0 = lat1 = lon0 = lon1 = z0 = z1 = None
write_data = True; write_prof = False
```

```bash
<py> <repo>/skill/stages/assimilation/scripts/convert_assim_data.py   # reads ./input_convert.py
```

**Height datum (issue #263).** The merge lattice and the solver grid are
**geometric** altitude; ERA5 (`z`, m² s⁻²), MERRA-2 (`H`), JAWARA (`z`) and
GFS (`gh`) report **geopotential** height. Convert maps those with
`z = R·h/(R − h)`, `R` the NRLMSIS GLATF effective radius on each column's own
latitude, before writing the height block of `grid.<dataset>` — +308 m at
40 km, +1.74 km at 100 km (curvature plus the 9.80665/g0(lat)
renormalization). The units `m**2 s**-2` (divided by the WMO
9.80665 first) and `gpm` name the datum outright; a bare `m` does not, so
those sources are recognised by their `SOURCE` token — **a new geopotential
source reporting metres must be added to `GEOPOTENTIAL_SOURCES` in
`convert_assim_data.py`**. NAVGEM, CONDOR, HWM14, NRLMSIS2.0, the derived
`jawara_t` (already regridded onto CONDOR's geometric heights) and the
`ambiance` pressure→height fallback are geometric and pass through unchanged.

## 3. Merge — `merge_wind`

The merge source list is a **runtime** input: `dat_names` (+ `casename`) in
`merge_wind.inp`, read by `merge_wind` — no recompile to change sources
(`planner.py` / `build_background.py` write it). Configure the rest in
`merge_wind.inp` too: the fields of the sources `n_fields` (3: u, v, T; 4: u,
v, T, p; any other value stops), vertical domain `zo0`/`zo1`/`dz0`/
`z_stretch`/`sf_max` (uniform at `dz0` below `z_stretch`, geometrically
stretched above it, terminating exactly on `zo1`; the generator refuses a
non-ascending ladder — issue #260), the pressure anchor `ref_p`/`ref_k`, profile reference
`ref_lat`/`ref_lon`/`ref_itime`, blending bands `z_blend*`/`dz_blend*`,
smoothing passes, and the composition column `column <file>` (default
`column.neutral`).

**The composition column.** `merge_wind` reads the composition table (γ(z),
R(z)), the gravity law and the provenance of the product from a column-form
`background.neutral` ([background-neutral.md](background-neutral.md)) in the
working directory, through the solver's reader (`neutral_file.f nf_read()`),
before any source: a missing or malformed column, or a lattice named as one,
stops the merge with the reader's located message. Every product carries a
pressure block: the sources' p at `n_fields 4` with `i_hydrostatic 0`, otherwise
p integrated hydrostatically from `ref_p` at the height of source-1 level `ref_k`
in every column and frame (both then required inputs, with no default) against
that table and law (the
default law GM/(R_grav + z)², R_grav the shared `r_grav_std` the solver's
`R_grav` defaults to, when the column states no `#gravity`; the stated law;
the zero law), and writes the lattice with the column's `#provenance`,
`#gravity` and `#composition` copied token for token into its preamble, so the
solver integrates against the same gas and law. Write the column at the
reference point, epoch and space weather of the build:

```bash
<py> <repo>/skill/stages/assimilation/scripts/gen_background_gas.py --lat <ref_lat> --lon <ref_lon> --when <date>T<hh:mm> \
    --f107 <F> --f107a <F81> --ap <Ap> --site-gravity --out column.neutral
```

`--site-gravity` states `#gravity` with the GLATF law of the reference
latitude, `g0 (reff/(reff + z))²` with g0 and reff of
`runmodel_common.glatf_gravity()`: the law with which the chain converts the
reanalysis sources' geopotential heights (below), so every newly built
reanalysis lattice states the law its heights were formed with
(`build_background.py` writes the column this way). A `--form 2d` build
converts every source on the reference latitude, so the law is exact; a
`--form 4d` build converts each column on its own latitude, and its edge
columns depart from the stated law by the latitude dependence of the GLATF
relations across the box. A dataset with no height variable (an ERA5 download
without `z`, a file whose vertical coordinate is pressure alone) takes its
heights from the `ambiance` standard-atmosphere translation of its pressure
levels, not from that conversion (convert prints a NOTE naming the layer): a
product holding such a layer states no law (write the column without
`--site-gravity`; the solver then reads it under the default law).
`build_background.py` admits no such source: its downloads always carry the
height variable (`era5_download.py --vars` defaults to `z,u,v,t`, which the
build does not override). Run from the convert directory:

```bash
merge_wind        # -> background.neutral (+ ASCII <source>_<lat>_<lon>_<frame>_prof.out profiles when ref_itime is nonzero)
```

**Blend seams by hand.** `z_blend<n>` / `dz_blend<n>` place the ramp
`z_blend ± dz_blend` at interface *n*; `merge_wind` refuses an ill-posed seam
geometry naming the key, but not a ramp past a source's data, where its spline
extrapolates silently ([merge-gates.md](merge-gates.md#blend-seams)). Before
running the merge by hand, check the ramp against the converted files rather
than against the nominal band edges — a source with a time-varying vertical
grid has a per-frame data top, and the ramp must clear the *worst* frame:

```bash
<py> <repo>/skill/stages/assimilation/scripts/planner.py \
    --bbox … --z-top … --start … --end … \
    --data-dir .  --blend-policy clamp        # refuses a ramp past the data
# or, from the same converted directory:
<py> -c "import planner as P; print(P.source_span_km('jawara', '.')[0].min())"
```

A run-model layer (HWM14/NRLMSIS) is generated by hand here, so its `--z0` is
the one that has to clear the ramp under it: generate it at least
`blend_margin_km` below `z_blend - dz_blend`, or the merge splines it below its
own lowest node and the measured gate refuses the plan. On the driven path
`build_background.py` derives that base from the stated seam and, under
`--blend-policy auto`, settles it by regenerating the layer and re-running the
gates until no base moves, bounded by `--run-model-regen-max` (default 8)
([merge-gates.md](merge-gates.md#the-regeneration-loop-under-auto)).  By hand
there is no iteration: pick the `--z0` the widest ramp you intend to state
needs, since a base too deep only moves the source's spline end condition
further from the ramp.

**The horizontal and time lattice by hand.** `merge_wind` adopts **source 1's**
x, y and t axes as the merge lattice and extrapolates every other source past its
own range ([merge-gates.md](merge-gates.md#the-horizontal-and-time-lattice)).
Check coverage before the merge, with the same `grid.<layer>` files the merge reads:

```bash
<py> -c "import planner as P; \
  p={'layers':[{'name':n} for n in ('era','jawara','upper')]}; \
  P.check_lattice(p, '.'); print(P.format_lattice_report(p['lattice_report']))"
```

`check_lattice` refuses a layer that does not **cover** source 1's lattice
(`policy='report'` records instead and never stops). On the driven path
`build_background.py` runs the same call after conversion and before the blend
gate; by hand it is a separate step, and skipping it leaves only the merge
transcript, which is to be read even when the plan-time gate passed
([merge-gates.md](merge-gates.md#the-merge-transcript)).

> **The manual path has no `--dt-hours` gate.** `build_background.py` refuses a
> `--dt-hours` that does not divide 24, and that refusal — not the collapse to a
> reference column, which relabels the horizontal axes only — is what keeps the
> time axis aligned on the driven path. Driving the adapters by hand, a
> non-divisor cadence silently builds sources whose last frames disagree (at
> `dt = 5` on a one-day window the reanalysis ends the day at 20:00 while the
> run-model adapters' last frame lands at 15:00), so the upper sources are
> temporally extrapolated on every column and frame. The merge transcript
> surfaces that as a **t-axis `WARNING`**; keep the requested windows and
> cadences identical across sources, and check the transcript before using the
> product.

Per-axis before/after debug dumps land in `fort.210`/`fort.211` (x),
`fort.310`/`fort.311` (y) and `fort.410`/`fort.411` (t). They are diagnostics,
not products — nothing reads them (`stabilize_wind`'s own Ri tables are
`fort.201`/`fort.301` in the same directory).

Width: `blend_dz_km` (5 km) in `source_registry.yaml` is a **floor**; the
sizing rule is in [merge-gates.md](merge-gates.md#seam-width), and the full
guidance in [`doc/source/user/assim.rst`](../../../../doc/source/user/assim.rst),
"Choosing the blend seams".

## 4. Stabilize — `stabilize_wind`

Raises the Richardson number by local vertical smoothing:

```bash
stabilize_wind    # background.neutral -> background.neutral_stable
```

It reads the lattice's composition, gravity law and provenance through the
solver's reader, screens N² and Ri and, on a lattice of six or more levels,
re-integrates p hydrostatically from the corrected T against them, anchored on
each column's bottom-level pressure (with five or fewer it keeps p as supplied
and says so); the output keeps the input's preamble and 240-byte block. It stops
on a column file and on a lattice that states the zero law (its limiters divide
by g). Deploy the output as the run's `background.neutral`.

## 5. Inspect — `plot_wind.py` and the seam shear table

Extracts the center-region column of a lattice and writes one figure (contourf
panels of U, V, T, log10 P vs (t, z) + profile panels) so you can confirm the
reconstruction is physical (tropopause minimum, cold mesopause ~90 km,
thermospheric T rise, monotone P). `build_background.py` produces this
automatically as `*_check.png`.

```bash
plot_wind.py background.neutral_stable --navg 1 --dt-hours 6
```

The plot shows no gradients, so a hand-over artifact is easy to miss in it;
call the seam shear reporter ([merge-gates.md](merge-gates.md#seam-shear-table))
directly on a hand-built product:

```bash
<py> -c "import json, build_background as B; \
    B.seam_shear_table('background.neutral_stable', json.load(open('plan.json')))"
```

File-format rules (the text header and its `hdr`, the 240-byte block, the
explicit axes in metres, the lattice `i_grid`, the relative time axis in hours):
[background-neutral.md](background-neutral.md) — write a file through
`wind_file.py`, never by hand.
