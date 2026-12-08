---
name: assimilation
description: "Use when a case needs input files built from external data or models: background.neutral (a lattice from reanalysis, radar or models; a column from NRLMSIS or an analytic profile), background.iono, boundary.surface, the ion potential-solve files. Not for the deck or the keys that read these files (use case-setup); not for the mesh or terrain data (use grid)."
---

# Assimilation: input files built from external data and models

This skill builds the files a deck reads that the solver does not generate. It writes no
deck: the keys that read these files are set in [case-setup](../case-setup/SKILL.md), and
the mesh comes from [grid](../grid/SKILL.md). "Assimilation" names where a case's
background comes from (the case model's `column` and `lattice`); it is not a case type.

## When it applies

A request leads here when it names a real date and region ("the winds of 2024-10-01 over
the Andes", reanalysis, meteor-radar winds), a prescribed wind profile, an ionosphere or
variable-composition case at a new epoch or site, a surface source (earthquake, tsunami,
pressure pulse), or a prescribed ion boundary file. Every run that builds a background
reads `background.neutral`; its line 1 states the form, and the form selects the engine (no
deck key).

| Case | File staged in the run directory | Built by (`scripts/`) |
|---|---|---|
| a background varying in x, y, z and t, or one column in time | `background.neutral`, lattice form: 4-D `[x,y,z,t]` (`--form 4d`) or `[z,t]` (`--form 2d`, `Nxwind=Nywind=1`) | `build_background.py` (writes `background.neutral_stable`) |
| a quiet column of a real epoch and site | `background.neutral`, column form | `gen_backgrounds.py` (or `gen_background_gas.py`) |
| an analytic column (isothermal or lapse T, uniform or tanh wind) | `background.neutral`, column form | `idealized_background.py column` |
| `i_ionosphere >= 1` | `background.iono` | `gen_backgrounds.py` (or `gen_background_iono.py`) |
| `iubc_z1 11` | `boundary.surface` | `gen_boundary_surface.py` (analytic sources), `eta2warmx.py` (tsunami sea-surface height), both through `warmx_surface.py` |
| `i_ipot_bc_file 1`, `i_ipot_e0_file 1`, `i_ipot_topbc 2`, `i_ipot_fac_file 1` | `boundary.iono`, `e0map.iono`, `topbc.iono`, `fac.iono` | `gen_boundary_iono.py`, `gen_e0map_iono.py`, `gen_topbc_iono.py`, `gen_fac_iono.py` |

`background.neutral` (its two forms, the composition table, the gravity law, every
stop): [background-neutral.md](reference/background-neutral.md). The other files' format,
reader, restrictions and refusals:
[file-flow §2](../../warmx/reference/file-flow-and-invariants.md#2-key-files); each
generator's options and physics: its `--help` and module docstring. `warmx_surface.py` is
the format authority of `boundary.surface` (writer, reader, `validate`): a converter from an
external solver writes through it and passes its `validate`. Other programs (`make all`;
[executables.md](../../warmx/reference/executables.md)):
`probe_wind` inspects a `background.neutral` (profiles, N² and Ri tables; `-dump` every
value the reader holds); `wind_file.py check <file>` reads one by the same rules.

## The decisions

- **Form.** `--form 4d` for a field varying in x, y, z and t; `--form 2d` for one column at
  a reference point (`--station` on meteor builds, else the bbox centre), both lattices; a
  column file for a background that varies with height alone (static, or T, u and v in
  `#records` of model time). `--mode idealized` writes an analytic tidal lattice (default
  MW-TIDE) with no download; a multi-column or purpose-built test product (vertical
  coverage `--z0/--z1/--p0`, horizontal temperature structure `--t-struct-*`) and the
  analytic columns come from `idealized_background.py` directly (its docstring). A lattice
  carries U, V, T and p; temperature-only data takes the column form (the solver integrates
  p from the deck's `po` at `z0`) or `merge_wind` (p integrated from `ref_p` at source-1
  level `ref_k`).
- **Source stack** (`--composition`), from the date, region and altitude range (table
  below); `source_registry.yaml` is authoritative for bands, ceilings and date coverage.
- **Epoch and space weather.** `--when`, `--f107`, `--f107a`, `--ap` are the observed values
  of the case's date, equal across the neutral and ion products and the deck's `f107`,
  `f107a`, `iono_date`, `ut0_iono` (`build_background.py --when` stamps the composition).
- **Seams.** Keep `--blend-policy clamp` (the default); move to `auto` or stated
  `--z-blend/--dz-blend` only when clamp refuses
  ([merge-gates.md](reference/merge-gates.md)).
- **Composition and gravity.** The lattice's γ(z), R(z), gravity law and provenance come
  from the composition column `column.neutral` (`merge_wind.inp` key `column`), which the
  builder writes with `gen_background_gas.py` at the reference point, stating `#gravity`
  with the GLATF law of the reference latitude, the law of its geopotential-to-geometric
  height conversion (exact on `--form 2d`; on `--form 4d` each column is converted on its own
  latitude; [manual-pipeline.md §3](reference/manual-pipeline.md)).

## Commands, in order

Work in a campaign rig (the site profile, `skill/warmx/reference/site-vega.md`, names its
root) or another directory outside the checkout, never inside the repository; the products
are copied into the run directory.

0. **Prerequisites.** The interpreter with the stage's packages (numpy, scipy, xarray,
   netCDF4, matplotlib, PyYAML, requests, cdsapi, pymsis, pyhwm2014; the site profile names
   it, section *Toolchain*), written `<py>` below, and `<S>` for
   `<repo>/skill/stages/assimilation/scripts`; `make all` in `<repo>/src` and
   `export WARMX_SRC=<repo>/src`, where the builder finds `merge_wind` and `stabilize_wind`
   (it compiles nothing: rebuild after a change of `src/`);
   `HWM14_DATA` for HWM14's data files (`hwm_run.py`); the credentials below.
1. **Profiles at one epoch** (ionosphere and composition decks):
   `<py> <S>/gen_backgrounds.py --when <date>T<hh:mm> --f107 <F> --f107a <F81> --ap <Ap> --lat <deg> --lon <deg> --outdir <W>`
   writes the quiet column `background.neutral` and `background.iono` with one provenance
   stamp and prints the matched lattice command (`--wind` runs it in place of the quiet
   column; `--frames t0:t1:dt` adds time frames to the ion file only).
2. **Dry plan** (the stage-gate PLAN): `<py> <S>/planner.py` with the event's `--bbox`,
   `--z-top`, `--start`, `--end`, `--composition`, `--form` (or `--nl "<description>"`) and
   `--emit <dir>` writes `merge_wind.inp` and `plan.json` without downloading. Without
   `--data-dir` its source-range checks use the registry's nominal ranges and are advisory;
   date coverage is flagged, not refused.
3. **Build**: `<py> <S>/build_background.py` with the same event arguments and
   `--outdir <W>` runs plan, adapters, convert, the
   lattice and blend gates on the converted files, the composition column
   `column.neutral`, `merge_wind` (`background.neutral`), `stabilize_wind`
   (`background.neutral_stable`), the seam shear table and the check figure
   `*_check.png`. Example:
   `<py> <S>/build_background.py --bbox -38 -28 -75 -65 --z-top 300 --start 2024-10-01 --end 2024-10-03 --composition default --outdir <W>`.
4. **Check** (next section).
5. **Deploy**: copy `<W>/background.neutral_stable` to `<run>/background.neutral`, with
   `background.iono` beside it.

Driving one step by hand (a new source, a custom merge, debugging a step):
[manual-pipeline.md](reference/manual-pipeline.md).

## Checks before the deck is authored

- The build exits 0 with no gate refusal; `merge_wind.inp` (the reproduction artifact) and
  the resolved `plan.json` sit beside the product.
- The 240-byte block (printed by the build) covers the case: `Time[t0:t1]` and `Ntwind` span the
  integration window (`--end` includes its whole day, so `--start 2022-01-16 --end
  2022-01-19 --dt-hours 3` gives 32 frames to 21:00 on the 19th), the x/y ranges bracket
  the deck's georeference and the z range its column; the `when=`/`f107=` tokens equal the
  deck's epoch and flux; `#provenance` and `#gravity` of the preamble are the column's.
- The merge transcript carries no lattice `WARNING`, and the seam shear table flags no
  ramp (`FLAGGED` on `|dUh/dz|`).
- `*_check.png` is physical: a tropopause minimum, a cold mesopause near 90 km, the
  thermospheric rise of T, monotone p.
- Stage gate of a user's case: the PLAN names the sources, date, region and a rough
  download cost; the RESULT reports the files produced and their header
  coordinate ranges, then stops for approval
  ([stage-gate.md](../../warmx/reference/stage-gate.md)).

## Pitfalls that silently produce a wrong background

- **Placeholder space weather.** The generators default to F10.7 = F10.7a = 150, Ap = 4, a
  placeholder, not the observed state of any date; pass the observed values.
- **Products of one case at one epoch.** The solver cross-checks the provenance of
  `background.neutral` (`#provenance`; a lattice's block `when=` against the epoch of frame
  1 through `t_adjust_wind` and `n_frame0_w`) and of `background.iono` against the deck
  (`f107`, `f107a`, date, UT) and the composition values against each other, but only
  warns: rebuild the products together after any change of epoch or flux.
- **The merge reads a composition column.** `merge_wind` integrates the pressure block
  against `column.neutral` (or the file the key `column` names) and copies its
  composition, law and provenance into the lattice; without it the merge stops
  (`rule absent`). A hand merge writes it first (`gen_background_gas.py --site-gravity`).
- **`Ny 1` decks read the V block.** The cross-domain background wind enters the deviation,
  the diffusion reference, the sponges, the characteristic faces and the ion coupling like
  U, and the run prints an `Info: 2-D deck (Ny = 1)` line with its maximum; a case that
  wants no cross-domain wind delivers a zero V block.
- **Extrapolation at a seam is silent.** Past a source's last node the merge's spline
  extrapolates with no diagnostic; a time-varying vertical grid has a per-frame data top,
  and the ramp must clear the worst frame. `--blend-policy report` and a hand merge
  skip the refusal ([merge-gates.md](reference/merge-gates.md)).
- **Source 1 sets the x/y/t lattice.** A later source that does not cover it is
  extrapolated horizontally and in time; the lattice gate refuses that on the driven path,
  a hand merge has only the transcript, and a near-global or periodic source wants its
  longitude branch aligned at CONVERT.
- **Geopotential heights.** CONVERT maps the geopotential heights of ERA5, MERRA-2,
  JAWARA and GFS to geometric altitude; a new geopotential source whose units read a bare
  `m` must be declared ([manual-pipeline.md §2](reference/manual-pipeline.md)).
- **Gravity law.** A file without `#gravity` takes GM/(R_grav + z)² with the deck's
  `R_grav`; a stated law is the file's, whatever the deck. A rebuilt product changes the
  law only through its composition column ([manual-pipeline.md §3](reference/manual-pipeline.md)).
- **Never hand-edit a lattice**: its `hdr` counts the text header, the 240-byte block is
  `f7.2` in hours, degrees or km, explicit axes are in metres, the body little-endian
  float32; write through `wind_file.py` (rules in
  [background-neutral.md](reference/background-neutral.md)).
- **Four merge sources at most** (`merge_wind` `N_MAX 4`). `default-meteor-jt` uses all
  four, so JAWARA covers only 40-70 km there; a fifth band needs a recompiled `N_MAX`
  (not validated). Its CONDOR layer is exactly CONDOR's 70-110 km range, so the default
  ramps evaluate CONDOR at 65 and 115 km: narrow the band or accept the flagged
  extrapolation knowingly.
- **Every mesh carries the header.** `grid_generation` writes the `grid.dat` header; the run
  compares its counts on every mesh, and its georeference and `R_earth` (generation 2, an
  elevation data set only) with the wind grid ([grid](../grid/SKILL.md)).

## Sources and stacks

| Source | Adapter (`scripts/`) | Cadence | Horizontal | Altitude | Fields |
|---|---|---|---|---|---|
| ERA5 | `era5_download.py` (CDS API) | 1 h | 0.25° | 0 to about 48 km | U, V, T |
| MERRA-2 | `merra2_download.py` (OPeNDAP) | 3 h | 0.625° x 0.5° | 0 to about 76 km | U, V, T |
| JAWARA | `jawara_download.py` (login, monthly files) | 1 h | about 2.8° | 0 to about 140 km | U, V, T |
| CONDOR | `condor_download.py` (Zenodo, open) | 1 h | station column | 70-110 km | U, V |
| NRLMSIS 2.0 | `msis_run.py` (model) | any | model | 0-1000 km | T |
| HWM14 | `hwm_run.py` (model) | any | model | 0-500 km | U, V |

- `default`: ERA5 to 40 km, JAWARA 40-125 km (its measured per-frame data top lies below
  the declared 140 km), HWM14 with NRLMSIS above (the U/V and T pair are joined at CONVERT).
- `era-merra-upper` puts MERRA-2 (to 76 km) where JAWARA lacks the date; `era-upper` uses
  ERA5 and the empirical pair alone.
- `default-meteor` (`--form 2d` only): ERA5, JAWARA 40-80 km, CONDOR with NRLMSIS T over
  80-100 km, HWM14 with NRLMSIS above. `default-meteor-jt` (`--form 2d` only): CONDOR U/V with
  JAWARA T over 70-110 km, on bands 40-70, 70-110 and 110 km to the top. CONDOR is the
  Chilean meteor-radar network; a CONDOR layer needs `--station ALO|LCO|SCO` (the column
  is the station's, not the bbox centre's) and is gap-filled to a complete `[t,z]` profile.

**Credentials** are supplied by files in the user's home directory or by environment
variables, never written into the repository, a deck, a spec, a rig file or an issue, and
not passed on a logged command line:

| Service | Supplied by |
|---|---|
| ERA5 (Copernicus CDS) | `~/.cdsapirc` (the CDS URL and a personal access token), with the ERA5 licence accepted once on the CDS site |
| MERRA-2 (NASA Earthdata) | `~/.netrc` entry for `urs.earthdata.nasa.gov` with `~/.dodsrc`, or `EARTHDATA_USERNAME`/`EARTHDATA_PASSWORD`; the account authorizes "NASA GESDISC DATA ARCHIVE" once |
| JAWARA (NIPR) | `~/.jawararc` (user id and password), or `JAWARA_USERID`/`JAWARA_PASSWORD` |
| CONDOR, HWM14, NRLMSIS | none |

## Tools and tests of the stage

- `scripts/wind_file.py` is the one Python reader and writer of `background.neutral`
  (`read_neutral`, `probe_neutral` for the form, law and layout without a body, the column
  and lattice writers) and the reader of `column.out`; `plot_wind.py`, `build_background.py`,
  the deck tools and the report read through it, and a new reader imports it.
- `scripts/planner.py` holds the layering rules as code; the gate semantics, the
  regeneration loop and the plan cache are in [merge-gates.md](reference/merge-gates.md).
- Suites of a landing: `skill/stages/develop/scripts/checks.sh suites assimilation` on a
  compute node, with `WARMX_PYTHON` naming the stage's interpreter; on a login node one test
  file at a time. The measured gates' arms form their converted products at test time
  (`convert_assim_data.py`'s writer, analytic profiles), so none reads a product outside
  the repository; the arms of `probe_wind`, `merge_wind` and `stabilize_wind` skip
  without a built binary, and the one arm of
  `test_wind_file.py` that reads a production run's file skips unless
  `WARMX_REPORT_FIXTURES` names the report stage's fixture root.

## Hand-off

Stage `background.neutral` and set the frame clock (`t_adjust_wind`, `n_frame0_w`,
`n_skip_b`), `iubc_z1 11` or the ion file keys in the deck
through [case-setup](../case-setup/SKILL.md), then [run](../run/SKILL.md).
