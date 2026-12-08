# File flow and invariants

Canonical reference for the WARM-X artifact handoff chain and the cross-cutting
rules that every stage must respect. Stage skills link here instead of repeating
these rules. See also [executables.md](executables.md) (binary catalog),
[warmx-inp-parameters.md](warmx-inp-parameters.md) and its rendered twin
[user/parameter_reference.rst](../../../doc/source/user/parameter_reference.rst),
[user/configuring.rst](../../../doc/source/user/configuring.rst) (writing the deck
itself: anatomy, minimal decks, the offline checks), and
[mesh-inp-parameters.md](mesh-inp-parameters.md).

Contents:

- [1. Artifact flow](#1-artifact-flow)
- [2. Key files](#2-key-files): [2.1 The checkpoint container](#21-the-checkpoint-container-headerext--velext), [2.2 ASCII history streams](#22-ascii-history-streams), [2.3 VTK products](#23-vtk-products)
- [3. Invariants (must hold)](#3-invariants-must-hold)
- [4. Column and phase catalogs](#4-column-and-phase-catalogs): [4.1](#41-headerext), [4.2](#42-historyout), [4.3](#43-other-out), [4.4](#44-profout), [4.5](#45-historyout-ion-history-columns), [4.6](#46-historyout-neutral-budget-columns), [4.7](#47-historyout-seam-budget-columns), [4.8](#48-historyout-interface-carry-columns), [4.9](#49-historyout-companion-reference-columns), [4.10](#410-historyout-transport-cfl-argmax-columns), [4.11](#411-historyout-ion-conservation-instrument-columns), [4.12](#412-ipot_capout), [4.13](#413-amr_trackout)

---

## 1. Artifact flow

Each stage consumes what the prior stage produced. Arrows show the handoff.
Items in `[brackets]` are conditional (terrain / data-assimilation paths).

```
build  (new-machine check: mpi compiler + mpirun, make; then compile in src/)
  └─ warmx, grid_generation + post tools
     (vel2slice, convert_filt, merge_wind, stabilize_wind, ...)
       │
       ▼
grid  (stage the run dir from an example/skeleton; run grid_generation)
  └─ grid.inp + grid.dat + grid_params.out + mesh.log
     + x_points.out + y_points.out + z_points.out [+ previews under -v] + symlinked executables
     => the validated, FINAL Nx/Ny/Nz (+ i_grid, extents) — the single source of truth
       │
       ▼
case-setup  (author warmx.inp in that run dir, READING the grid-derived dims)
  └─ warmx.inp  (Nx/Ny/Nz/i_grid/z0/extents read from grid.inp, not re-entered)
     [+ case-spec.json, the intake CONFIRM artifact]
       │
       ▼
[assimilation]  (builds background.neutral unless a shipped one is copied)
  depends on case-setup (the epoch, site and form) + the grid; slots in before run
  └─ background.neutral  (column, or lattice / background.neutral_stable)
       │
       ▼
run  (mpirun -np N warmx > run.log 2>&1)
  ├─ history:  history.out (ONE step-indexed table; every per-record scalar
  │            diagnostic is a NAMED column: nt time dt cfl_* the state maxima,
  │            + the ion / volume-mean / budget groups the deck registers)
  ├─ run time: slab/zone engine: cpu_time.out (per-rank myid/time used) + "Run time" line
  │            in run.log; patch engine: "AMR run complete." in run.log, no cpu_time.out
  ├─ stats:   dims.out, params.out, gw_params.out, filt.dat (version 4, every run)
  ├─ also:    column.out (the column the run built, on a column file)
  ├─ products: slc_<tag>_n<step>.vtu block mosaics per requested slice
  │            [+ sub<NN>_n<step>.vtu boxes, + slc_vol_n<step>.vtu whole domain]
  │            + <tag>.vtu.series (JSON) + <tag>.pvd ledgers per product
  └─ checkpoint frames: vel.<ext> (payload) + header.<ext> (commit record, written LAST)
       ONE pair per frame for EVERY run class — single-zone, zoned, patch AMR,
       with or without the ionosphere (end-only when n_skip_v=n_steps, e.g. just
       vel.005000 + header.005000 — no step-0 frame)
       │
       ├──────────────► check-run    (reads *.out while and after running; checks
       │                              completion, output integrity and plausibility)
       ├──────────────► postprocess  (reads the frame pair + the .vtu products;
       │                              vel2slice, convert_filt)
       └──────────────► report       (reads the ledgers, the .vtu products, history.out
                                      and the side files; writes <run_dir>/report/ only;
                                      warmx_report.py, from the chain's collect job)

restart, a mode of run  (consumes ONE prior run's checkpoint frame, SAME grid)
  inputs:  grid.dat + header.<ext> + vel.<ext>
       │
       └──────────────► back into run (i_restart=1, nt_restart=<step or token>)
  (a frame is continued on its own grid by a program of its frame form)
```

Notes:
- One program, `grid_generation`, builds both classes from `grid.inp`, whose `i_grid` (absent: 1)
  equals the deck's: Cartesian (`i_grid 1`) or terrain-following (`i_grid 2`, with the
  topography keys; `i_topo` 1 an elevation data set, 2 a Gaussian hill).
- The idealized example cases (e.g. `Packet2`) ship `grid.inp`, `warmx.inp`, their
  `background.neutral` and a `README.md`, and are self-contained — no
  assimilation or external data.
- Frame products are **step-indexed** (`slc_<tag>_n<step>.vtu`,
  `sub<NN>_n<step>.vtu`, `slc_vol_n<step>.vtu`, 7-digit global step); the checkpoint frame uses the
  6-character `<ext>` grammar below. The two families cannot be joined by string
  comparison — decode both to integers.
- **Checkpoint extension grammar (`nt_scale`; issues #215/#287).** BOTH members
  of a checkpoint frame — `header.<ext>` and `vel.<ext>` — are named from ONE
  extension built from the step and the deck's `nt_scale` by `ckpt_ext`
  (`fileop_subs.f`), the **single copy of the grammar in the tree**, shared
  by the writer, the restart reader and `vel2slice`. Two
  families: the six-digit step `vel.000200` at the default `nt_scale=1`, and the
  five-digit quotient `nt/nt_scale` plus a magnitude letter (`c`=100, `k`=1000,
  `m`=1000000) otherwise, so step 12000 at `nt_scale 1000` is `vel.00012k`.
  Those four values are the whole supported set; any other is **refused at deck
  check**, because the writer leaves the magnitude byte blank and the trimmed
  name is a bare five-digit field that the reader can never rebuild — such a run
  could not be restarted at all. The reader takes the magnitude from the
  `nt_restart` TOKEN, not from `nt_scale`, so a suffixed frame is addressed with
  the same suffix (`nt_restart 12k`); the step counter and clock come from the
  header. Discovery tooling must therefore match a digit-LEADING extension, not
  an all-digit one — and it discovers frames by **`header.<ext>`**, the commit
  record (§2.1), not by `vel.<ext>`.

---

## 2. Key files

#### Mesh, deck, checkpoint, logs and products

| File | Produced by | Consumed by | Notes |
|---|---|---|---|
| `grid.dat` | `grid_generation` (grid stage) | `warmx` (run) | ONE fixed-length ASCII header record, then the double-precision binary grid. Must exist before `warmx` launches. Layout depends on `i_grid`. The header exists in three GENERATIONS (issues #314, #779): generation 1 is the frozen 159-byte two-line record with `n_fit 0` and no georeference, written for a Cartesian mesh and a Gaussian hill; generation 2 is that record verbatim plus an 80-byte third line carrying `R_earth`, 239 bytes, written for a terrain mesh draped from an elevation data set; generation 3 (643 bytes) is written for a mesh of the shell kind only (`grid.inp` `i_coord 1`), a base-box generation 2 plus a 404-byte fourth line carrying the frame record, and the solver refuses it until the shell kernels of issue #779 land ([grid-dispatch.md](arch-core/grid-dispatch.md)). It is detected by CONTENT, never by file size, through one probe (`grid_hdr.f` `grid_hdr_probe()`, mirrored by `skill/stages/postprocess/scripts/grid_io.py`), and the probed length is the file offset of the node payload everywhere. The solver compares every header field the deck states and ADOPTS every georeference field the deck omits — `rot_coords`, `lon_ref`, `lat_ref`, `x_ref`, `y_ref`, and `R_earth` on generation 2 — inside `input()`, before the parameter checks; a deck that disagrees is refused. `check_grid.f check_grid()` refuses a file with no record, a count that differs from the deck's, and a size that is not the deck class's; `grid_metrics.f metrics1()` refuses a node line that is not finite and strictly increasing. |
| `warmx.inp` | case-setup (authored from example; `Nx/Ny/Nz/i_grid/z0` read from the grid's `grid.inp`) | `warmx` (run) | The run config: `Nx/Ny/Nz`, `i_grid`, `n_steps`, solver flags, output skips. Default name WARM-X reads. |
| `grid.inp` | grid (authored here — the mesh deck; grid precedes case-setup) | `grid_generation` (grid stage) | Mesh-generation config: `i_grid`, `Nx/Ny/Nz`, domain extents, stretching/refinement and, under `i_grid 2`, the topography — the authoritative source case-setup reads dims from. Key table: [mesh-inp-parameters.md](mesh-inp-parameters.md). The program echoes it to `grid_params.out`, never to `params.out`. |
| `vel.<ext>` | `warmx` (run, on the checkpoint cadence `n_skip_v`/`t_skip_v`) | `warmx` on restart; postprocess (`vel2slice`) | The checkpoint frame's binary PAYLOAD: every section of every run class in ONE file (§2.1). Self-describing only through its header — no magic number, no dimensions, no offsets — so it is meaningless without the `header.<ext>` of the same extension. |
| `header.<ext>` | `warmx` (run, written LAST of the pair) | `warmx` on restart; `estimate_mem` (the issue #332 calibration pre-read, on a restart directory); postprocess | The checkpoint frame's ASCII header AND its commit record (§2.1): the parameter label/value rows the deck parser reads, followed by `#`-prefixed structured rows (block tables, section and record directories, per-block parameter overrides, the exact clock bits, the engine rows). Rows are matched by NAME, never by position or count. Catalog: [§4.1](#41-headerext). |
| `history.out` | `warmx` (run, on the history cadence `n_skip_h`/`t_skip_h`) | check-run; postprocess | **The ONE step-indexed table of every per-record scalar diagnostic** (issue #291). A header row — `#` followed by the right-aligned column names — precedes the rows, and **consumers address columns BY NAME, never by position**: which groups a deck writes depends on the deck. Catalog: [§4.2](#42-historyout). |
| `cpu_time.out` | `warmx` (run, at end; the slab and the zone engine) | check-run | Per-rank `myid / time used` — the final CPU/run time. The same total appears as the `Run time = <sec>` line in stdout/`run.log`. The patch engine (`i_amr 1`) writes none and prints `AMR run complete.`, followed by its memory, transport and ion report lines (`amr_driver.f amr_main_loop()`); `check_outputs.py` reads a run without its engine's completion line as `RESULT: INCOMPLETE` (exit 3). |
| `run.log` | the run's redirected stdout (`mpirun ... > run.log 2>&1`) | check-run | mpirun STDOUT: banner, `Info: Using a slab decomposition...`, the final `Run time = <sec>` line (the slab and the zone engine) or `AMR run complete.` (the patch engine), and any warnings/errors. Grep this (not `warmx.out`) for warnings/errors. Under `i_amr=1` the forest driver ends the log with the measured memory high-water line and the transport report of issue #354 (`AMR transport per step:` -- the point-to-point ghost rounds per step with the bytes sent and received per rank as the world mean and maximum, and the cleanse's segmented reductions per step with the bytes received per rank; a third line, issue #376, prints the solve's inner-product folds per step and their bytes received per rank), the traffic figures a payload change is measured on. |
| other `*.out` | `warmx` (run) | check-run | `dims.out`, `params.out` and `gw_params.out`: [§4.3](#43-other-out). (WARM-X does NOT write `warmx.out`.) |
| `prof.out` | `warmx` (run, at end, only when `i_prof 1`) | check-run | Per-phase wall-time profile: [§4.4](#44-profout). Output-inert: solution outputs are byte-identical with the flag on or off. |
| `ION_MEM` line (stdout / `run.log`) | `warmx` (run, `i_ionosphere>=1`, once at end of run) | check-run | End-of-run ionosphere memory audit (issue #176): measured live words against the `mem_size_ion` analytic model, reported as per-quantity maxima over ranks with their difference. A nonzero `|diff|` is expected — it is the sum of the model's documented exclusions (the tilted-conduction cascade workspaces, the `iono_zcond` saved workspaces, the zone-coupling tables and their `zf_*` flux buffers, the `iono_cp*` chemistry scratch, the `i_iono_wprof` profile table, the photoionization host transient, the root-only banded factors, AMR ion hosting), so read it against the deck class. A large `|diff|` on a plain deck carrying none of those means the model has drifted from an allocation site — treat it as a sizing defect, not noise. |
| slice products (`slc_<tag>_n<step>.vtu`, `<tag>` = `slc_xy01`/`slc_xz01`/`slc_yz01`, 7-digit step) + `<tag>.vtu.series` + `<tag>.pvd` | `warmx` (run, on the slice cadence `n_skip_slc`/`t_skip_slc`); `vel2slice` offline | postprocess (ParaView) | 2-D slice diagnostics, rendered as block mosaics by the one product renderer (§2.3) on EVERY mesh class — single-zone, zoned and patch AMR alike. A 2-D run (`Ny=1`, like Packet2) uses only an `slc_xz01` (XZ) slice. Open the `.pvd` (or the `.vtu.series`) in ParaView as a time series. Under `i_amr=1` the ion codes 21-29 are rendered from the leaves, where the ion plasma lives (issue #460: from the leaf families under the ion bracket, taken only for a product that lists one of these codes; the slab's values at level 0 on every cadence frame, while an emergency frame differs in the temperatures of a leaf outside the ion set and, before the first ion step of a restart leg, in the potential of the set leaves; on a refined forest, issue #461, every leaf is drawn at its own resolution -- code 26 piecewise constant per base cell, the potential being solved at base resolution --, a cadence frame written on a regrid step renders codes 24-28 of the newborn and migrated leaves after the frame refill has re-formed them on the transferred state, the payload untouched, and draws `Te` at 100 K on the transferred clamp rows below a window's band row until the next substep's clean; the refill runs only on a regrid step with a frame due, so an EMERGENCY frame written in the step after a regrid that changed the leaves on a step with no frame due draws those leaves' work families at their allocation fill -- codes 26-28 as 0 and codes 24, 25 and 29 as the parallel term alone -- the third emergency-frame difference, the checkpoint unaffected). The `i_e_stats` energy-budget files (`te_stats.out`/`te_flux.out`/`r4_stats.out`) flush on this same cadence. |
| box products (`sub<NN>_n<step>.vtu`) + `sub<NN>.vtu.series` / `sub<NN>.pvd` | `warmx` (run, on the box cadence `n_skip_s`/`t_skip_s`) | postprocess (ParaView) | Registry-hosted 3-D box stream (`region_output.f` resolves the requests, `block_vtk.f` renders them; under `i_amr=1` `amr_vtk.f` renders them from the live forest). **Up to EIGHT box requests per deck** (issue #292), numbered contiguously from 1, each its own product with its own tag `sub01`..`sub08` and its own ledger pair; `<NN>` is the request number. Request `<n>` is given in COORDINATE form only — the pairs `x_beg_sub<n>`/`x_end_sub<n>`, `y_...`, `z_...` (an axis with no pair spans the whole axis; a request exists as soon as any of its six keys is given) — with the per-request strides `i_skip_sub<n>`/`j_skip_sub<n>`/`k_skip_sub<n>` (>= 1, default 1). There is no index form and no un-indexed key. Deck rules: complete axis pairs, contiguous numbering, an armed cadence needs >= 1 request and a request needs an armed cadence. Each product is written as ONE `.vtu` mosaic covering every block the box intersects (§2.3) — zones on a `k_interface` deck, leaf patches under `i_amr=1`. Fields are the shared `sub_field` codes (`0` = the registry default set; code `8` refused) evaluated at `i_sub_scale` by the same `get_plane_fields` engines the slices use, so region and slice values cannot drift; under `i_amr=1` the ion codes 21-29 follow the slice rule -- rendered from the leaf families, where the plasma lives (issue #460). Requests resolve ONCE on the root at init and are broadcast, so the stream is restart-safe. The box and cadence keys are NOT restart-fixed — a continuation leg may change them. |
| whole-domain product (`slc_vol_n<step>.vtu`) + `slc_vol.vtu.series` / `slc_vol.pvd` | `warmx` (run, `i_slc_vol=1`, on the slice cadence) | postprocess (ParaView) | The whole domain at native resolution as one block mosaic, carrying the `slc_field` list, available on every mesh class. Refused above 8 million finest-space cells and refused without a slice cadence (`check_inputs.f`): a production 3-D deck regenerates volumes offline from the checkpoint container with `vel2slice` instead. Default `i_slc_vol=0` writes nothing. |
| `time_ser<n>.out` | `warmx` (run, on the station cadence `n_skip_t`/`t_skip_t`; `n` = probe index 1..9) | check-run; postprocess | Registry-hosted station (time-series) stream (issue #192, `region_output.f`). One root-appended text file per probe: a `#` header block (probe geometry, the resolved index box, its coordinates, and the output-registry column names + units) followed by one row per frame, `nt time <values…>` at `e18.10`. Up to 9 probes (`i_dir_ts<n>` selects the resolved axis from `pos_ts<n>`; the other two axes are index ranges, at most 64 cells per probe). Field content and scaling are the shared `sub_field`/`i_sub_scale` pair. On zoned decks each probe is confined to ONE zone (issue #197): its k range — global, since z is never coarsened — picks the owning zone, `pos_ts` snaps on that zone's centre ladder, the cross-axis i/j ranges are that zone's own interior indices, and the header gains an `# owning zone` line; a probe whose k range crosses an interface is a located refusal at init. Refused under `i_amr=1`. `n_skip_t` and `t_skip_t` are mutually exclusive. Each probe opens through `hist_open` (§2.2): a fresh run replaces the file, a restart leg prunes the rows beyond the restored step and appends, and the `#` header block is written only into an empty file. A leg boundary is therefore a plain continued row sequence with a strictly increasing `nt` and NO marker row (issue #289). The mechanical consumer is [`check_outputs.py`](../../stages/check-run/scripts/check_outputs.py) (issue #209): it hard-fails a gap in the `time_ser1..N` probe sequence (probes are assigned contiguously from 1), a header probe index that disagrees with the filename, a `# units:` group count that differs from the `# fields:` count, a data row whose token count is not `2 + cells*fields`, NaN/Inf in a row, and an `nt` column that does not increase strictly. |

#### Background and boundary input files

| File | Produced by | Consumed by | Notes |
|---|---|---|---|
| `background.neutral` | assimilation (`gen_background_gas.py` and `idealized_background.py` write a column; `merge_wind`/`stabilize_wind`, run by `build_background.py`, a lattice, `stabilize_wind`'s output being `background.neutral_stable`) | `warmx` (run) and every program that builds a background; `probe_wind`, `stabilize_wind` | The one background file, specified in `skill/stages/assimilation/reference/background-neutral.md`: line 1 states the form, a text column (`#composition`, `#static` u v [T], `#records` of T [u v]) or a lattice (preamble, 240-byte block, little-endian binary32 body); `#gravity` states the law and `#provenance` the composition's epoch (checked warn-only against the deck at `i_ionosphere>=1`). The form is the run's class; a malformed file stops every rank naming the line and rule, and an absent one stops a run that builds a background. The run writes no file under its name. |
| `column.neutral` | assimilation (`gen_background_gas.py` for a lattice build) | `merge_wind` (the `column` key of `merge_wind.inp`) | A column-form file whose `#composition`, `#gravity` and `#provenance` the merged lattice carries; never read by the solver. |
| `background.iono` | assimilation (`gen_background_iono.py`, usually via `gen_backgrounds.py`) | `warmx` (run) when `i_ionosphere>=1` | Neutral-composition file for the ion module: ASCII `z nO nN2 nO2 nH nN`, optionally with a seventh column `nNO` (issue #252). The FILE selects the NO source — there is no deck key: the reader sniffs the column count from the first data row, 6 columns = the legacy layout with NO from the in-code Mitra (1968) form, 7 columns = the file supplies NO to every `nn_i` fill site through the same log-spline + bulk-density scaling as the other species. `gen_background_iono.py` writes `nNO` by DEFAULT (NRLMSIS 2.1, the SNOE/ACE-based NO species; the five legacy species stay pinned to NRLMSIS 2.0, so a regenerated product differs only by the appended column) — pass `--no-source none` to reproduce an archived 6-column product byte for byte. An optional `#frames N` + `#t` layer makes it time-dependent (`n_cframes>1` also arms the tracked-reference companion clock), with one column count for the whole file. Provenance line checked warn-only against deck `f107`/`iono_date`/`ut0_iono`; it gains a `nosrc=msis2.1` token when the NO column is written. A root banner names the active NO source at init. |
| `boundary.surface` | assimilation tooling (`warmx_surface.py` writer; `gen_boundary_surface.py` analytic generators; `eta2warmx.py` tsunami converter; external SeisSol/SPECFEM converters per the contracts in [issue #41 evidence](https://github.com/warmx-lab/WARM-X/issues/41#issuecomment-5172519770)) | `warmx` (run) when `iubc_z1=11` | Canonical surface-forcing frame file (issues #41/#47): fixed 1024-byte strict keyword header (`warmx-boundary-surface version 1`, `fields` = an ordered subset of w [m/s] / dz [m, exclusive with w] / p [Pa], dims, `grid cartesian`|`terrain` matching the deck class, `units si`, `t_range`, `endstate quiescent`|`hold`) + float64 `x_c|y_c|t` blocks + Nt frames of the declared blocks on the interior cell centers (finest grid on zoned decks), stream access, O(1) frame seeks. Absolute model-time frame stamps, strictly increasing, non-uniform cadence allowed; first frame identically zero in every block, last frame likewise except a held dz block (clamp = exact quiescence; hold = the permanent offset with zero delivered velocity). Windowed two-frame streaming (root seek + bcast); stateless clock => exact restart semantics with nothing persisted. Strict validation ladder at read (`sfc_frames.f`); certifier `sfc_verify`. Never hand-edit; regenerate with the tooling. |
| `boundary.iono` | assimilation tooling (`gen_boundary_iono.py`) | `warmx` (run) when `i_ipot_bc_file=1` | Per-face prescribed Dirichlet potentials for the ion potential solve: ASCII, every rank parses identically -- `nframes`/`nfaces` counts, per-face `face <x1|x2|y1|y2> n1 n2` + ascending `c1`/`c2` lattices (coord1 = y for x faces / x for y faces, coord2 = z [m]), then per frame `t <s>` + one labeled `phi <face>` block per declared face (label-bound, any order; mislabeled/duplicate blocks refused). Strictly increasing times; single frame = static; clamped linear-time + bilinear-space evaluation onto the face grids. Data enters only the RHS defect-correction fold and the one-sided E-field closures (operator and preconditioner stay homogeneous). Stateless clock => exact restart semantics with nothing persisted. NOTE: an `ipot_verify` run overwrites any boundary.iono in its run directory (tests 10d/10e write their own files with status='replace'). Certified by `ipot_verify` test 10 (10a-10e). Refused on composite (in-band zoned) decks by the `ipot_alloc` backstop — the file evaluators are not audited for zone-varying face rasters, and in-band-ness is not known at deck-check time (issues #72/#256). |
| `e0map.iono` | assimilation tooling (`gen_e0map_iono.py`) | `warmx` (run) when `i_ipot_e0_file=1` | Background-E amplitude maps E0(x,y,z,t) for the ion potential solve (issue #17): ASCII, every rank parses identically -- `nframes`/`lattice n1 n2 n3` counts, ascending `c1/c2/c3` (x,y,z [m]) lattices, then per frame `t <s>` + `e0z` + `e0p` blocks (n1*n2*n3 values each, x fastest) of the two amplitudes [V/m] on the e0_zonal/e0_perp perpendicular basis. Strictly increasing times; single frame = static; clamped linear-time + trilinear-space evaluation onto the cells; additive with the deck scalars; enters only the dynamo RHS and the E-field addend. Stateless clock => exact restart semantics with nothing persisted. Caps: n1,n2,n3 <= 257 and n1*n2*n3*nframes <= 16M values PER FIELD (two fields; replicated on every rank). NOTE: an `ipot_verify` run overwrites any e0map.iono in its run directory (test 10f writes its own manufactured files with status='replace' -- the test-10d boundary.iono precedent) and forces `i_ipot_e0_file` off program-wide. Certified by `ipot_verify` test 10f (exact linear-map pin + bitwise uniform-map equivalence vs the scalars). Refused under `i_amr>=1`. |
| `topbc.iono` | assimilation tooling (`gen_topbc_iono.py`) | `warmx` (run) when `i_ipot_topbc=2` | File-driven top boundary potential phi_top(x,y,t) for the ion potential solve (issue #182): ASCII, every rank parses identically -- `nframes`/`lattice n1 n2` counts, ascending `c1`/`c2` (x,y [m]) lattices, then per frame `t <s>` + one `phi` block (n1*n2 values [V], x fastest). Strictly increasing times; single frame = static; clamped increment-form linear-time + bilinear-space evaluation onto the top-face grid through cached axis maps. Data enters only the RHS defect-correction fold on the grounded-Dirichlet top coefficients and the one-sided top E-field closure (operator and preconditioner stay homogeneous). Stateless clock => exact restart semantics with nothing persisted. Caps: n1,n2 <= 257 and n1*n2*nframes <= 16M values (replicated on every rank). NOTE: an `ipot_verify` run overwrites any topbc.iono in its run directory (test 11 writes its own manufactured files with status='replace') and forces the drive bundle to its homogeneous base mode program-wide. Certified by `ipot_verify` test 11 (11c/11d). Refused on zoned (`k_interface`) decks and under `i_amr>=1`. |
| `fac.iono` | assimilation tooling (`gen_fac_iono.py`) | `warmx` (run) when `i_ipot_fac_file=1` | Prescribed face normal currents for the ion potential solve (issue #182): ASCII, every rank parses identically -- `nframes`/`nfaces` counts, per-face `face <x1|x2|y1|y2|top> n1 n2` + ascending `c1`/`c2` lattices ((y,z) for x faces, (x,z) for y faces, (x,y) for the top, [m]), then per frame `t <s>` + one labeled `fac <face>` block per declared face (label-bound, any order). Values are the OUTWARD normal total current density q = J.n_out [A/m^2, positive = leaving the domain; top: positive = upward]. Every declared face must be a masked Neumann face (top requires `i_ipot_topbc=3`; mismatches refused, not ignored). On a singular (all-Neumann) solve the per-frame discrete balance sum(q*dA)=0 is validated at read time on the replicated global solve mesh (policy `i_ipot_fac_bal`: refuse/project/accept, never silent). Data enters only the RHS surface fold. Stateless clock => exact restart semantics with nothing persisted. Caps: n1,n2 <= 257 and max(n1)*max(n2)*nframes*5 <= 16M values (replicated). NOTE: an `ipot_verify` run overwrites any fac.iono in its run directory (test 11) and forces the drive bundle to its homogeneous base mode program-wide. Certified by `ipot_verify` test 11 (11a/11b/11d). Refused on zoned (`k_interface`) decks and under `i_amr>=1`. |

#### Diagnostic column groups and side streams

| File | Produced by | Consumed by | Notes |
|---|---|---|---|
| `filt.dat` | `warmx` (every run, one file written by the world root on every engine, at the history cadence; `output_setup.f filt_dat_open()`, `solution_filter.f filt_record()`) | postprocess (`convert_filt`, `filt_record.py`), the report stage | The version-4 record of the grid-scale filters (issues #948 and #970): head `'WXFILT04'`, the version, n_var, nlv; per history row the time, the step, per filter the armed flag, the steps run, per level the largest sweep count, the per-cell dose range and the largest V-weighted 1-2-1 dose mean x~, and the books of both filters (the operator's net and gross per quantity Mx My Mz E M Ep, each net a compensated pair per rank folded exactly and each gross with the folded faces' flux gross, the heat Q and its negative part Q-; the forest leaves the cleanse's Q- at 0; the scrub's slot books Mz alone); per pass the shared detector's distribution, and per pass and component the component's own detector with the count of corrected cells (shared weight chi x >= 1e-3) where the shared chi exceeds twice its own. A restart prunes a file of the run's version and counts after the restored step and continues it, and keeps any other file as `filt.dat.leg<nt_start>[.<k>]` with one NOTE. The milestone programs of issue #948 wrote version 3 in this layout (the cleanse's net a plain sum, its gross without the fold term and the running bound, the scrub's slot without books); runs of earlier programs wrote the version-2 record (head `'WXFILT02'`, without x~, the books, the shared detector and the exceed counts) and the version-1 controller record, `filt_<z>.dat` per zone on a zoned deck, which `convert_filt` still reads; a restart keeps a version-2 file as above and leaves a version-1 per-zone file in place. `convert_filt` runs serially at `num_procs=1` and is exempt from the deck check's rank-per-zone rule (issue #209). |
| `history.out` **ion history columns** | `warmx` (run, `i_ionosphere>=1`, history cadence `n_skip_h`) | check-run | `W_drag Q_tot S_ion resid D_tot tau_min maxF_rho Nexp_x Nexp_y Eexp Nsink NmF2 TEC chi_deg w_day`. Catalog: [§4.5](#45-historyout-ion-history-columns). |
| `history.out` **volume-mean columns** | `warmx` (run, every non-AMR deck; `n_skip_h` cadence) | check-run | `T_dom Tb_dom T_band Tb_band` (issue #13, `es18.10`) — means of the recovered T and the background T over the whole domain and over the deck band `z_tmean1`/`z_tmean2` (band disabled: band columns equal the domain columns bitwise). Layout-invariant by construction (the TEC zero-fill one-owner fold: zones partition global k, x never decomposed, y pencils partition each zone's j). Evaluated on the COMPLETED-step state, unlike the beginning-of-step maxima `T_max`/`u_max`/`Ri_min` in the same row — do not difference the two classes. Not registered under `i_amr>=1`. |
| `history.out` **neutral-budget columns** | `warmx` (run, every non-AMR deck; `n_skip_h` cadence) | check-run | Not registered under `i_amr>=1`. Catalog: [§4.6](#46-historyout-neutral-budget-columns). |
| `history.out` **seam-budget columns** | `warmx` (run, `i_seam_budget>=1`, history cadence `n_skip_h`/`t_skip_h`) | validate; the issue #202 decision | Zoned-interface flux-budget group (issue #202, `es18.10`), stored immediately after the neutral-budget fold from the same instant so the seam number and the operator columns it is judged against share one window and one row. Not registered at the default `i_seam_budget=0`, and not under `i_amr>=1`. Catalog: [§4.7](#47-historyout-seam-budget-columns). |
| `history.out` **interface-carry columns** | `warmx` (run, every zoned deck outside `i_amr`, history cadence `n_skip_h`/`t_skip_h`) | check-run; validate (`seam_gate`) | The run-level signal of the single-valued hyperbolic carry (issue #445, `es18.10`), written from `warmx.f` beside the seam-budget fold. Catalog: [§4.8](#48-historyout-interface-carry-columns). |
| `history.out` **interface-census column** | `warmx` (run, every zoned deck with `i_ovmix 1`, on both engines -- the zone engine and the patch forest; history cadence `n_skip_h`/`t_skip_h`) | check-run | `n_unst_if` (integer; issue #559): the cells with N^2 < 0 (the closure's own N^2 of its last coefficient rebuild) in the two rows that share a zone interface, summed over the interfaces and folded over the world as integers, so the same word at every layout.  The closure's unstable run is cut at every interface on both engines and those rows carry no closure, so a nonzero count is an overturn mixed as two layers; the run prints one located `WARNING` per interface the first time its count is nonzero (the interface, the step, the time, the count and the least x and z of such a cell).  Beside it `n_strd_if` (integer; issue #559): the columns of each interface (the deck columns of the zone above it) in which both rows sharing the interface hold a cell with N^2 < 0, summed over the interfaces and folded with the census in the one integer world sum (a forest leaf flags its host column through its depth), so the same word at every layout and, at the zones' host depths, on both engines; one located `WARNING` per interface the first time its count is nonzero (the interface, the step, the time, the count and the least column).  Both absent on an unzoned deck and at `i_ovmix 0`; no frame word or header row. |
| `history.out` **TKE-closure columns** | `warmx` (run, `n_les=3` decks alone, history cadence `n_skip_h`/`t_skip_h`) | check-run | The prognostic turbulent-kinetic-energy closure's group (issue #407; `tke_closure.f tke_hist()`), registered on `n_les=3` decks and on no other: `tke_dom` (the domain integral of `rho*e`), `tke_emax` (the maximum `e`), `tke_nutmax` (the maximum eddy viscosity `nu_t`), the cumulative integrated production, buoyancy and dissipation `tke_prod`/`tke_buoy`/`tke_diss` (folded with the stage weights exactly as the stage update books them, the neutral budget's idiom), the cumulative projection energy `tke_proj` (what the conservative floor and seed moved between the `e` row and the energy row), the cumulative floored and seeded cell counts `tke_nflr`/`tke_nseed`, and the gate-open and engaged cell counts `tke_ngate`/`tke_neng` of the latest coefficient rebuild. Every real column is formed per (global k, zone-local j) row with one owning rank per cell and a fixed root fold, so it is layout-invariant by construction. The same cadence prints one `tke:` line in the run log, and the run end one `NOTE` with the leg's cumulative projection counts. These columns are the magnitude, not the certificate: that the transport kernel, the source and the projection ran in every stage is the in-code invariant `tke_closure.f tke_stage_check()`, which stops a run in which one of them did not, naming the site. Cumulative columns are per-leg. |
| `history.out` **companion-reference columns** | `warmx` (run, every deck that advances the companion: every two-way deck, `i_ionosphere=2`, and every deck that arms the ion sponge; `W_dev Q_dev` two-way only; `n_skip_h` cadence) | check-run | `Ti_ref Te_ref TiF_ref TeF_ref Ti_liv Te_liv TiF_liv TeF_liv W_dev Q_dev` (issue #13-adjacent). Catalog: [§4.9](#49-historyout-companion-reference-columns). |
| `history.out` **transport-CFL argmax columns** | `warmx` (run, `i_ionosphere>=1`, `n_skip_h`) | check-run | Ion transport-CFL argmax record (localized stiffness monitor): `icfl_rate icfl_dt icfl_i icfl_k icfl_isp icfl_dir icfl_snd Te_max v23_max nkry nierr icfl_br`. Catalog: [§4.10](#410-historyout-transport-cfl-argmax-columns). |
| `history.out` **ion conservation instrument columns** | `warmx` (run, `i_iono_budget 1`, which requires `i_amr=1` with `i_ionosphere >= 1`; `n_skip_h`) | check-run | Catalog: [§4.11](#411-historyout-ion-conservation-instrument-columns). |
| `iono_wprof.out` | `warmx` (run, `i_ionosphere=2` with `i_iono_wprof=1`, history cadence `n_skip_h`) | check-run | Per-altitude feedback-budget profile (issue #242), root-appended, one row per in-band global k per history record: `nt time k z_km W Q S D` — the z-resolved drag work, heat exchange, ion-side source and total deposition that the deterministic feedback fold already forms and otherwise discards. **Requires `i_ipot_det_sum=1`** (the plain allreduce path never builds the per-k profile; `check_inputs` refuses the pair); advised as inert at `i_ionosphere<=1`, where nothing is booked and the file is not written. Costs no stepping-path arithmetic and no new collective. Self-check: `sum_k W_k` reproduces the `W_drag` column of `history.out` for the same record to its PRINTED precision (both write 6 significant digits, so the bar is the 1e-5-relative class, not machine rounding). A fresh leg writes one `#`-comment header row; a restart leg appends bare rows (no second header). Fresh runs replace the file, restart legs prune beyond the restored step and append (`hist_open`, §2.2). Not written at the default `i_iono_wprof=0`. |
| `ipot_cap.out` | `warmx` (run, `i_ionosphere>=1`; **lazily created on the first `ipot_itmax` cap exit of the potential solve only**) | debug; check-run | Potential-solve iteration-cap exit record (issue #243), one line per `ierr=1` exit, flushed per record: `nt time eta argmax\|r\| i j k streak <kpt\|rst>` (`(i9, es14.6, 2es12.4, 3i6, i6, 1x, a3)`). Catalog: [§4.12](#412-ipot_capout). |
| `amr_track.out` | `warmx` (run, `i_amr=1` when `amr_regrid_int>0` and `amr_max_level>0`) | check-run | Regrid telemetry, one row per regrid: [§4.13](#413-amr_trackout). A static forest writes none. |
| `report/` | `warmx_report.py` (report stage; the chain's collect job, or by hand) | a browser (`index.html`, `<case>_report.html`); `warmx_report.py check` | The advisory browser run report: `report.json` (the manifest and commit record), WXB1 packs under `data/` and `geom/`, GeoJSON under `geo/`, previews under `thumbs/`; layout in [bundle-format.md](../../stages/report/reference/bundle-format.md). Never an input to any program, never alters the run's outputs or its manifest status. |

### 2.1 The checkpoint container (`header.<ext>` + `vel.<ext>`)

Every run class writes exactly **two files per checkpoint frame** — single-zone,
zoned (`k_interface`), patch AMR, with or without the ionosphere; the solver reads
one format.

**`vel.<ext>` — the payload.** Sections in header order; each section is a
sequence of block records in `gid` order; each record holds the section's fields
over that block's own index window (a k window of interior rows plus the
section's declared ghost ring), `real*8` native byte order, `i` fastest, then
`j`, then `k`, field slowest. No prefix, no markers, no dimensions: every offset
and extent is in the header, so the payload is undecodable on its own.

**`header.<ext>` — the header AND the commit record.** It is written **LAST**:
the payload file is closed, every rank's MPI-IO return code is MAX-reduced across
`mpi_comm_world`, and only a clean verdict lets the root write the header (to a
temporary name, then `rename` into place, after re-parsing it and stopping on any
round-trip mismatch). Consequences to rely on:

- **A frame with a `header.<ext>` is complete.** Discover, stage and restart from
  headers, never from `vel.<ext>`.
- **A `vel.<ext>` without its header is an incomplete frame** — a terminated
  write, not a usable dump. The writer deletes any stale header at that extension
  before it opens the payload, so a torn rewrite cannot be mistaken for a
  complete frame either.

Row grammar: the parameter label/value rows come first, exactly as the deck parser
expects them (17-significant-digit `es24.16`, so the round trip is exact by
construction) — these carry the dynamic run state the solver itself updates, among
them the IMEX Krylov latches `i_kry_stick`
(retry stickiness), `i_kry_lie` (the step-demotion countdown; 0 = per-stage
arrangement), `i_kry_need` (the current recovery distance `n_lie_need`; 0 until the
run's first demotion), `i_kry_ret` (the step index of the last return to the
per-stage arrangement; 0 = none), `i_kry_blk` (issue #367 — the patch forest's
block-preconditioner engagement latch; 0 = the line product alone, 1 = the per-patch
block stage corrects its residual on every leaf at level >= 1, raised once a primary
line-product solve exceeds `pcg_blk_it` and sticky thereafter, so a restart
continues in the same arrangement; a header written before the row existed reads as 0)
and `i_ckpt_stage` (the completed Runge-Kutta stage of an emergency frame written
from inside the substep loop, issue #353; 0 = the frame closes a completed step, and
a restart refuses any other value because the step's tail — scrubs, cleanse, regrid,
writers — has not run on that state; a header written before the row existed reads
as 0) — then `#`-prefixed structured rows the parameter parser skips:

```
#ckpt   <version=2> <engine 1=zones|2=patches> <Nx> <Ny> <Nz> <nt>
#bits   time <16 hex digits: the IEEE binary64 pattern of the clock>
#tbl    <tid> <engine> <nblk> <lmax> <idx1> <idx2> <idx3>
#blk    <tid> <gid> <level> <ncell1..3> <org1..3> <ext1..3> <na> <a1>..<a_na>
#sec    <isec> <name> <tid> <nfld> <g1> <g2> <g3> <xcol> <digest> <off0> <nbytes>
#fld    <isec> <slot> <name>
#rec    <isec> <gid> <state> <kfirst> <klast> <off> <nbytes>
#blkdyn <gid> <label> <value>
#ion    <key> <values>          (the engine rows; ion decks)
#bak    col 1                   (the column authority; continuum-column decks, issue #504)
#amr    <key> <values>          (the patch engine's rows: psync 0, nzb <n>, xbook <13 words>, the regrid book, and fbook <6 words>, the frames book of the stages since the previous record (i_amr_budget 1 on a deck whose background moves after load; issue #576))
#end    <nsec> <payload_bytes>
```

- **Container version.** `#ckpt` carries the format version, currently **2**. A
  reader refuses a version it does not implement rather than misreading it. The
  version states the grammar (the rows and sections a reader parses); what a frame
  means to a program that continues it is the frame form below.
- **`#frame form <p>` — the frame form.** One row, immediately after `#ckpt`, written
  by `checkpoint_io.f ck_end()` from the program's constant `CK_FRAME_FORM` on every
  frame of every engine, never carried from a read frame. A program that steps checks it
  on a restart right after `init()`, before the frame's state is read and before any frame
  or history file is written (`checkpoint_driver.f ckpt_form_check()`): another value, no row, several
  rows or an unreadable value stop every rank with `ERROR: the frame header.<ext> states
  frame form <k> and this program is of frame form <p>: continue the frame with the
  program that wrote it, or start the run afresh`. A reader (`vel2slice`;
  `atmos_verify` on a restart deck, which reads the frame's time and reference scalars
  alone) does not refuse a frame for its form row and states a difference in one NOTE,
  once per process. A stored run is continued and read with the programs and tools of the
  commit that wrote it. The value is
  raised by one in the commit of a change after which a frame of the program before it
  cannot be continued correctly by the program after it (the stored state, a header row
  or an engine row it depends on means something else: a deviation taken from another
  background, a field of another definition, order or unit, a latch or clock of another
  meaning, another background column); a change after which every earlier frame
  continues correctly leaves it, and a grammar change raises `#ckpt` instead (both when
  both).
- **`#blk` attribute vector** (issue #293). The row ends with a COUNT `na`
  followed by that many engine-owned per-block integers (`MB_NATTR = 4` today;
  readers take the length from the row, so the vector length is not part of the
  on-disk contract). The zone engine writes all zeros. The patch engine writes
  `(amr_nquiet streak, 0, amr_cf_ramp countdown, 0)` -- slots 2 and 4 are
  unassigned and written as zero -- so a restart taken inside a ramp window
  continues that window exactly instead of re-arming it. The regrid clock itself needs nothing stored: it is
  `mod(nt, amr_regrid_int)` on the ABSOLUTE step.
- **`#sec` digest** (issue #294). The digest is the sum, in GF(P) with
  `P = 2**61 - 1`, of a position-keyed universal hash of every payload word of the
  section: `term(n,w) = lo(w)*(K1+n) + hi(w)*(K2+3n) mod P` with `n` the word's
  index IN THE FILE and `lo`/`hi` its 32-bit halves (`K1 = 711917186474044353`,
  `K2 = 862129412987465307`). The fold is associative and commutative, so the digest
  is **layout-invariant by construction** — the same value at any rank count and any
  pencil shape — while **any single changed word changes it**. The two halves of a
  word carry DIFFERENT position weights (`K1+n` and `K2+3n`), so an exchanged pair
  of words survives the digest only under one linear relation between the two words'
  half-word differences in GF(P) — `lo1 - lo2 = -3*(hi1 - hi2) mod P` — a
  probability of `2**-61` for unrelated words. The writer folds the words it packs
  and the world reduces the partials at the payload close; **every open of a
  container for reading verifies it** (the solver on restart, `vel2slice`) with a
  partitioned collective re-read (32 MB per rank per chunk) and refuses the frame on
  a mismatch, with a located message naming the section that "does not match the
  digest its header committed". A truncated or corrupted `vel.<ext>` is therefore a
  refusal, not a silently damaged restart. The Python side is `ckpt_container.py` (`Container.section_digest` /
  `check_digests`).

- **Block tables.** `tid 0` is the whole-domain block (one block, `gid 1`); `tid 1`
  is the engine table — the static zones (`gid = zone+1`,
  `level = n_interfaces - zone`, so the FINEST zone carries the highest level;
  per-axis coarsening ratio `ext/ncell`) or the patch forest. `org`/`ext` are the
  block's box in a deck-static FINEST index space (0-based interior cells), so they
  are regrid- and leg-stable. On a zoned patch forest (`k_interface` under
  `i_amr 1`, issue #347) `tid 0` is the host table, one block per zone
  (`gid = zone+1`, `mesh_blocks.f mb_host_tables()`), and a zoned ion deck writes
  `ionleaf` on the patch blocks and its slab sections (`ionphi`, `ema`, `ionref`) on
  its own zone's block there, as the zone engine writes its slab ion sections
  (`ion`, `iondiag`, `ema`) on its `tid 1` zone blocks; each reader looks
  the block up in the table its section names, so a forest leg started from a
  zone-engine frame ENTERS the ion state zone by zone. A refined or dynamic zoned
  forest writes every leaf on `tid 1` at its own depth -- a (2,1) child of a
  coarsened zone with its `x` extent halved and its rows kept, a leaf above the deck
  bisected -- so `ionleaf` carries the plasma of every set leaf at its own
  resolution, while the host table, the slab sections on it and their readers are
  those of the host-depth class. The frames pairs of a time-dependent lattice are
  regenerated from each zone's own frames column at every load and never written; a
  zone's column is held exactly while the replicated forest needs it, a function of
  the forest at every step boundary, so a restart and its straight run hold the same
  columns. Under level subcycling the per-level clock of the frames class (each time
  level's frame, anchor time and held flag, `amr_regen.f frl_sync()`) is transient
  within a coarse step and the slab's at every full refresh, and a frame is written
  only at a coarse step's end, so the frame carries none of it and a restart
  re-forms it at the load (issue #347): a chain across a frame crossing is identical
  in its frames.

#### Sections, records and engine rows

- **Sections and their windows.** `u` (the neutral state: `Lu` fields — momentum
  1-3, energy 4, density 5 and, on an `n_les=3` deck, the prognostic
  turbulent kinetic energy `rho_turbulent_ke` at 6 (issue #407) — with
  the ghost ring, because the lateral and zone-interface ghosts are load-bearing
  restart state; the reader admits the component set by field name, so a frame
  without the TKE restarts an `n_les=3` deck, which initializes `e` to the gated
  local equilibrium `H^2 e_L` debited from the energy row, and a frame with it
  restarts a deck without the closure, which folds `rho*e` into the energy row,
  while any other change of the set is refused); `ion` (the prognostic ion state
  over the band window, below); `iondiag` (five step-computed slice quantities,
  `i_iono_ckpt_diag=1`, diagnostic only — the solver never reads it back); `ema`
  (the `tau_open` running x-mean as a (y,z) profile at full local depth, for ion
  decks and for neutral decks with `i_tau_open_neutral=1`, defined, written and read
  by `planar_mean_relax.f` (`pmr_ckpt_define()`, `pmr_ckpt_write()`, `pmr_ema_read()`),
  called at its position from the ion checkpoint on ion decks and from
  `checkpoint_driver.f ckpt_write_frame()` on the neutral arm; the section is a
  BASE-grid profile on a forest deck too, and every sub-row of a refined base row,
  on every level (issue #463), takes the base row's composite deviation -- the base
  row's rate times the difference between that EMA and the x-mean of the composite
  row, formed per substage from the leaves' own words -- and the EMA follows that
  composite through every change of the leaves: seeded from it on a fresh start once
  the static spin-up has refined the band, shifted by the change of each firing
  row's composite mean at every regrid that refines or releases the row's leaves and
  at the spin-up of a leg carved from a plain frame (a row whose leaves did not
  change receives exactly 0.0), and kept from the section on a native restart -- so
  the forcing is zero at rest on every leaf set and one value per base row; the
  frame is written after the regrid, so its `ema` section carries the shifted EMA
  and a continuation forms the straight run's forcing; the rate's profile is in no
  section: it is the base column's at every time -- the base-grid temperature column
  captured at the leg's first build on a full-background forest, the domain ladder
  re-read at every change of the background write generation on the column class
  (issue #452) -- so the continuation's rate is the straight run's as well); and
  under `i_amr` the patch sections `u`, `visc` and `bak`. With the ion plasma on the
  forest leaves (every `i_amr=1` ion deck, issue #460) the frame carries `ionleaf`
  in place of `ion`: the patch section of the ion families -- `ns`, `vs`,
  `ts` per species, on a two-way deck the frozen source `src01..04`, field names in the grammar of
  `ion` -- whose records are the INTERIOR of every row of every leaf of the ion set
  (`state 0` on every other leaf), beside `ionphi`, the slab potential at full local
  depth on the whole-domain block, and the header row `#ion forest 1` after
  `#ion band`. With `i_iono_ckpt_diag=1` a forest frame carries the per-leaf
  `ionleafdiag` (the operands of the five step-computed codes, read by `vel2slice`)
  and, as its LAST section, the slab's `iondiag` on the host block over the band
  window at both settings of `i_iono_ckpt_band` (every band row lies in the ion set,
  so no stored row is a fill): the five codes on the host's native cells at host
  resolution (on the lattice class, the words the frame render forms; issue #619),
  so one reader reads `sigP`/`sigH` of either engine's frame on the same words;
  neither section is read by any restart path, and every other section of the frame
  keeps its offset and digest. The reader tells the frame classes apart by section
  presence alone (`iono_ck_class`: 0 none, 1 `ion`, 2 `ionleaf`) and restores the
  `#ion` rows (the ramp onset, the pending cadence intervals, the ledger seed) on
  every class before any return. A restart from a class-2 frame continues the leaf
  state record for record (the records are read by field name at the arm of the ion
  group, after the forest is set up, every set leaf required to deliver its record;
  the continuation is byte for byte), and the root prints
  `the forest-resident ion state CONTINUES from section ionleaf of frame <ext> (<n> leaves of the ion set, <m> fields)`;
  a restart from a frame with the base-grid `ion` section (of the slab or of the zone
  engine) is the ENTRY of the restored slab state onto the leaves by containment,
  announced by one root NOTE, never taken for a continuation:
  `NOTE: the ion state ENTERS the leaves from the base-grid ion section of frame <ext> by containment (<N> refined cells injected piecewise-constant; exact on level-0 leaves); this is not the continuation of a forest-resident frame`
  (`0 refined cells` at level 0; on a refined forest the NOTE reads
  `(<N> refined cells prolonged from their host cells by the conservative limited slopes, ...)`,
  with the host cells the positivity scaling reduced and the floored values split
  into those the floor moved and those already at it, the count of the cells above
  their host depth so prolonged by `iono_regrid_xfer.f iono_entry_prolong()`, issue #473).
  A start from a frame with no ion state (class 0: a fresh start, or a restart whose
  frame carries none) delivers the slab's cold state to the leaves by the same
  containment and then, where the ion set holds a leaf above level 0, evaluates the
  slab's cold-start statements at every refined leaf's own cells (issue #481: the
  native initialization, the level-0 leaves keeping the containment copy, which is
  the slab's cold state), announced by
  `NOTE: the ion state of <n> refined cells on <m> leaves is the cold start evaluated at their own cells (native initialization; the level-0 leaves are the slab's cold state)`;
  nothing of it runs on a class-1 or class-2 frame. On a refined forest the leaf
  records of `ionleaf` are those of the leaves of every level of the ion set,
  restored by gid through the load's map, so the continuation of a dynamic refined
  forest is byte for byte as well (the frame at the leg's end byte-identical to the
  straight run's, the history identical on the common rows but the per-leg
  cumulative `icfx_*`, `ibg_*` and `nierr`), under the two-currency layout each leg
  installs at its own arm (a frame written under one layout is read back bitwise
  under another, at the same or another rank count). The frame header's `pcal_` rows
  carry the forest meter's record under the forest digest, from which an unstated
  `w_amr_ion` resolves at the next leg (wall clock: a comparison of two legs'
  headers excludes `pcal_rate_c`/`pcal_rate_b`, and the meter's other four rows too
  unless the weight is stated; a re-resolved weight re-lays the leaves, which
  continues the straight run bitwise under the deterministic-summation keys and at
  round-off otherwise, so a bitwise chain without them states the weight). The
  loader's pass ends with the p/T recovery exactly when the frame's step ended with
  it (issues #462, #503): a filtered step ends with it, an unfiltered step (the
  IonoForest posture, `i_cleanse 0`) ends with the refresh tail of its last
  operator, and so does a filtered step whose regrid changed the leaves (the
  regrid's own consistency pass takes no final recovery), whose frame carries the
  header row `#amr psync 0` because the deck's cleanse switch misreads it; the loader takes the recovery when the cleanse ran on the frame's
  step and the row is absent, so a frame of every kind continues bitwise, at level 2
  as well (an older frame without the row keeps the cadence rule). A band row
  lowered below the frame's `#ion band` row (`z_iono_bot` lowered so far between the
  legs that the lowest row whose centre is at or above it falls below the frame's)
  and a class-2 frame without `ionphi` are refused. An older binary does not
  continue a forest ion frame.
- **`#rec` state.** Every block of a section's table gets a record row. `state 1`
  means the block owns rows of the section; **`state 0` means the block is
  outside the section's scope** (a zone wholly below the ion band, say) — it is
  NOT a cold start. A cold start is signalled only by the absence of the whole
  section, or of the block from the table (an `i_restart=2` added zone).
- **`#blkdyn` — per-block parameter overrides.** The label rows are written once
  (the world root's). Labels whose value legitimately DIFFERS between blocks — a
  zone's own `Nx`, its `i_grid` — are emitted
  as one `#blkdyn` row per block, computed by the writer from a gather of the
  zone roots' value vectors (nothing is hand-maintained). On read, this rank's
  block's overrides are installed into `hdr_override` and applied to the parsed
  values **before** `read_header` compares them with the deck, so each zone
  restores its own dynamic state and the deck comparison sees that zone's values.
- **Exact time.** `#bits time` carries the raw IEEE binary64 pattern of the
  clock, so the restart clock is restored bit-for-bit regardless of the ASCII
  round trip.
- **`#bak col 1` — the column authority** (issue #504). On every deck with a
  column `background.neutral` (the predicate `atmos_master.f am_col_on()`, on
  every mesh) the background pressure and density are the stated atmosphere's
  continuum column, and every frame of such a deck carries this
  engine row, added for both engines by `checkpoint_driver.f ckpt_col_row()` through
  `checkpoint_io.f ck_row_add()` (the zone engine's
  `checkpoint_driver.f ckpt_write_frame()`, the patch engine's
  `amr_checkpoint.f amr_ckpt_frame()`); no other frame carries it. **Invariant: the
  frame's row is present exactly when the deck is of the class.**
  `checkpoint_driver.f ckpt_col_check()`, called in
  `checkpoint_driver.f ckpt_read_header()`, reads the presence of a row whose first two
  tokens are `#bak col` right after the engine rows are replicated and BEFORE the
  parameter comparison, so its located message (`ERROR: ckpt_read_header: frame <ext>
  carries no '#bak col' row: ...`, or `... carries the row '#bak col': ...` on a deck
  outside the class) precedes any `parameter ... differs` line, with the remedy named
  (restart with the keys the frame was written with, or start the deck afresh). Every
  frame class passes through the check: single-zone and zoned zone-engine frames, the
  `i_restart 2` re-carve, the native forest frame, the carve of a plain frame into a
  forest, and the post-processor `vel2slice`, which reads the header
  by the same routine. `ionforest_verify`'s round trips read their own frames by the
  container reader directly. A change of the column's meaning raises the frame form.

#### Restart invariants

- **Same-layout byte identity.** A frame written and re-read at the same
  decomposition restores the state bit-for-bit; a straight run and a
  restart-from-frame leg produce byte-identical payloads — provided the two
  legs run the same pencil layout, which on an `i_pencil_ion 1` deck means
  stating `w_pencil_ion` (next bullet).
- **A calibrated chain may change its own layout at a restart.** On an
  `i_pencil_ion 1` deck that states no `w_pencil_ion`, the restart resolves
  its band weight from the header's calibration record and adopts the
  calibrated layout whenever the layout objective gains more than 2% —
  whatever the deck's determinism posture (issue #332). The re-layout is
  bitwise-inert under the deterministic-summation keys (`i_ipot_det_sum 1`,
  plus `i_imp_det_sum 1` under the Krylov diffusion) and at roundoff level
  otherwise, and the partitioner echo states which of the two the deck is.
  What it can cost without the keys is the equality between the restarted
  chain and the uninterrupted run — the same loss a change of rank count
  already causes — and not the reproducibility of the leg: the decision is a
  deterministic function of the header, the deck, the mesh and the rank
  count, so the same restart from the same frame reproduces the same layout
  and the same bits. **A restart-versus-straight gate, a cross-layout byte
  arm and a reproduction from a checkpoint therefore state `w_pencil_ion`**
  at the effective weight the echo's `reproducing keys:` line printed, which
  freezes the layout.  Under `i_amr >= 1` no record is read: the cut of the
  forest's base slab takes the deck's weight (the stated `w_pencil_ion`, or
  its compiled default, which the deck check's NOTE prints), so a chain keeps
  its cut unless the deck changes `w_pencil_ion`.
- **Cross-layout byte identity.** Ownership is NEVER stored: every record has one
  deterministic home in the file (`gid` order, and inside a record one owner per
  stored row), and offsets are prefix sums over the replicated block table. So a
  frame written at one rank count / pencil shape restarts bit-exactly at another,
  and two arms differing only in layout write byte-identical payloads.
- **The potential's lattice and the companion's dated history** (issues #525 and #523).
  On a deck whose potential is solved on the sheared lattice of a tilted field (a
  periodic ion x with a computational `b_x /= 0`, or a periodic ion y with
  `b_y /= 0` at `Ny > 1`, issue #536) the stored potential -- `phi` of the `ion`
  section and `ionphi` of a forest, and the companion's `refc_phi`/`refc_php` -- is
  the solver's lattice unknown, and the header carries the engine row
  `#ion shear t_x t_y z_ref` (`es24.16`, an exact round trip; `t_y` 0 off the y
  shear), written only while the lattice is active. The ion plasma lives on the same
  lattice (issue #601): the header row `#ion ver 3` marks a lattice-resident ion
  section (`ver 2` stays at `t_x = 0`), the forest's `ionleaf` gains the exchange
  family `xch01`..`xch06` two way, and a frame with an ion state continues bitwise
  only on the lattice it was written on (a continuation remaps nothing): the reader
  compares the frame's row with the deck's lattice and refuses with a located ERROR
  a frame of another lattice, a frame without the row on a sheared deck, or a row on
  an unsheared deck. The companion's solved quiet potential
  is the frame word `refc_phi` of `ion` (and of the forest's `ionref`), with its
  predecessor `refc_php` where the reference's history holds two solutions, their
  dates in the engine row `#ion refdate t_phi t_prev`, written wherever the history
  holds a solution (the seed step's frame, whose history holds one, included); a
  frame without the row restores a history of one dated 0, a frame without
  `refc_phi` solves at its first ion step with one root NOTE. Each continues
  bitwise otherwise: a restart between two solves extrapolates from the restored,
  dated history as the uninterrupted run does. The companion's cap and residual
  records in `ipot_cap.out` and `ipot_resid.out` end in the token ` ref`.
- **The one declared exception — the ion band window.** At the default
  `i_iono_ckpt_band=1` the `ion` section stores interior rows `k >= k_iono_beg-2`
  (the two rows under the band floor are the stencil donors read before the first
  post-restart clean). Rows below that window are a pure function of the module
  constants and the frozen neutral temperature that `iono_clean` re-imposes every
  substep; the restart refills them from the RESTORED neutrals, which is one neutral
  freeze later than the writing leg held. The band rows and the neutral state
  therefore continue bitwise, while the **below-band `ts`/`refc_ts` values and the
  `iondiag` conductances on the first macro step after a restart are a declared
  diagnostic re-baseline**. `i_iono_ckpt_band=0` stores the full zone depth and is
  bitwise everywhere.
- **The header carries measurements, and only the header does.** Of the six
  `pcal_` layout-calibration rows (issue #332), `pcal_rate_c` and `pcal_rate_b`
  are wall-clock measurements: two otherwise identical runs write different
  values there, and on a calibrated chain `pcal_wmil` inherits that
  non-reproducibility one leg back, being derived from the previous header's
  rates. Those three are the rows a header-diffing gate must drop. The other
  three — `pcal_nsamp`, `pcal_np` and `pcal_cfg` — are deterministic functions
  of the deck, the cadence and the rank count and SHOULD be compared, since a
  wrong sampled-step count or a wrong recorded rank count is exactly what a
  calibration regression corrupts; a pinned-weight arm, where `pcal_wmil` is
  deterministic too, may compare that row as well. (The byte gates exclude
  `header.*` from the payload comparison for the older and unrelated reason
  that the parameter table shifts whenever a label is added, `gate_common.sh`;
  a calibration gate diffs the header rows itself, under a drop list.) The
  DECISION taken from the record is
  reproducible: given a header, a deck, a mesh and a rank count the layout is a
  deterministic function of the four, in integer arithmetic, and the payload
  gates are unaffected. The provenance of a resolved weight is asserted from
  the run's own layout echo and its `params.out` `RESOLVED` row, not from a
  header diff.
- **Added zones (`i_restart=2`)** are blocks absent from the table and take the
  deck's initial field: every rank enters `initial_field` before the container
  read (the routine posts world collectives -- the seed's rms profile, the
  `random_seeds.dat` file -- so the added zones' ranks
  alone would wait in it, issue #516), and the read then replaces every zone the
  frame holds, so an added zone holds the fresh start's initial field word for
  word; on an `n_les=3` deck whose frame carries the turbulent kinetic energy
  the added zones take the fresh start's local equilibrium.  The table's zone
  count is cross-checked against the added-zone derivation, and a header
  written by the other engine is a located refusal.  A zero-step add-zones leg
  (`n_steps 0`) writes the frame it resumed from again, now holding every zone,
  as a zero-step plain restart rewrites its own: the source frame is
  overwritten.

### 2.2 ASCII history streams

**Two kinds of stream** (`history_io.f`, module `history_io`).

1. **`history.out` — the ONE step-indexed table** of every per-record scalar
   diagnostic (issue #291). Producers register their columns once
   (`hist_col(name, kind)`), store a value on every record (`hist_put` /
   `hist_puti`), and the driver closes the record with ONE root write
   (`hist_row(nt, time)`). The registry freezes at the first record — a later
   registration is a programming error and stops the run — and a registered column
   left unset on a record is written as zero with one root warning naming it. **Consumers
   address columns BY NAME** from the header row (`#` followed by the right-aligned
   names; first token `nt`, second `time`). Widths follow the print kind (`es14.6` /
   `es18.10` / `es22.14` / `i8`) widened to the name. A header is written into an
   empty file **and** whenever the last header in the file differs from the current
   one, so a leg whose deck class changes the column set starts a new SEGMENT; `nt`
   stays strictly increasing across the whole file. The full column registry is in
   the `history.out` rows of §2 and their catalogs in §4.
2. **The separate streams** that are not one scalar row per record: the event
   logs (`ipot_cap.out`, `amr_track.out`), the per-level profiles
   (`ipot_resid.out`, `iono_wprof.out`), the station streams
   (`time_ser<n>.out`) and the `i_e_stats` statistics keyed by model time
   (`te_stats.out`, `te_flux.out`, `r4_stats.out`).

Every root-written history file — the table and the separate step-keyed streams
alike (one row per record, `#`-prefixed header rows, the row key as the first
token: the step `nt`, or the model time on the time-keyed
`te_stats`/`te_flux`/`r4_stats` streams) — opens through **one** path,
`hist_open` (issue #289):

- a **fresh run** replaces the file;
- a **restart leg** prunes the rows whose step exceeds the restored step through
  an atomic rewrite (temporary name + `rename`), then appends — so a rewound leg
  retires the rows the abandoned future wrote, exactly as the frame ledgers do,
  and a history file never carries a duplicated or non-monotonic `nt`;
- `hist_header` writes a header row when the file is empty and again where the
  file's last run of `#` rows differs from the header it is given (issue #887), so a
  fresh leg always has one, a continued leg of the same column set inserts none, and
  a leg of another column set opens a segment under its own header (`amr_track.out`,
  `ipot_resid.out`) (`history.out` adds the segment rule above on top of this).

`history.out` itself is pruned and opened at **initialization**
(`hist_table_init`, called from `output_setup`), before the first step: a
restart leg's abandoned rows are retired before the run advances, so a live reader
that reads the file mid-leg never sees them. Its header row is written at the
**first record**, when the column registry freezes and the column set is known.

Row formats: the step column is `i8` and the reals `es14.6`. The station stream
writes **no** restart-marker row (§2, `time_ser<n>.out`).

**One history file:** every per-record diagnostic is a named column group of
`history.out` (issues #289, #291); the run writes no other history file.

**Shared reader:** `skill/stages/postprocess/scripts/hist_table.py` — numpy
only, no VTK. `HistoryTable(path)` gives `h["nt"]`, `h.get(name)` (None when no
segment carries the column), `h.last`, `h.columns`, `h.all_columns`,
`h.finite()`; the CLI form is `hist_table.py history.out --cols nt,time,dt
--tail 5`, plus `--names`, `--last`, `--header`.

### 2.3 VTK products

One renderer (`block_vtk.f`) writes **one `.vtu` block mosaic per product per
frame** on every mesh class. A product request is an index box in the engine's
finest index space plus a per-axis stride (`slice_request.f`): a slice is a
box of thickness one, each subvolume request is a box, the whole domain is the
full box.  Each block clips the box to its own cells, so zones and patches
render through the same code path.  The box family is INDEXED (issue #292): up
to eight requests per deck, tags `sub01`..`sub08`, one product and one ledger
pair each.

- **Layout**: `UnstructuredGrid`, `header_type="UInt64"`, little-endian raw
  appended data, quads for 2-D products and hexahedra for 3-D, one piece,
  block-major in `gid` order with cells and points `i` fastest then `j` then `k`.
  Points are the true node coordinates, terrain-exact on `i_grid=2`.
- **CellData**: the requested field arrays (`Float32`, names from the output
  registry), plus `level` (`Int8`: the block's level — `n_interfaces - zone` on the zone
  engine, the refinement level on the patch engine) and `block_id`
  (`Int32`: block gid) on every product. `<CellData Scalars="<first field>">`, so
  ParaView opens the product coloured instead of Solid Color.
- **FieldData**: `TimeValue` (`Float64`, 17 digits), `STEP` (`Int32`), and the
  appended product block table — `product_box` (6), `product_stride` (3),
  `product_orient` (1: 1=yz, 2=xz, 3=xy, 0=3-D), and per contributing block
  `block_gid`, `block_level`, `block_ratio`, `block_ncell`, `block_origin`,
  `block_extent`, `block_cells`, `block_cell0`, `block_point0`, `block_bounds`.
  A reader decodes the mosaic from this table; nothing has to be inferred from
  array contiguity or from a sidecar file.
- **Bytes are decomposition-invariant by construction**: every rank derives the
  whole layout from the replicated block table and writes only its own cells and
  node rows through one collective write. There is no gather and no reduction.
- **Ledgers**: `<tag>.vtu.series` is the authority — ParaView's own JSON series
  format, one object per line with the frame name, its exact time and its step
  (the separating comma leads every row after the first) — and `<tag>.pvd` is
  maintained beside it. A leg touches a ledger once with a full pass (rows at or
  beyond the step being written, and on a restart leg rows beyond the restored
  step, are **pruned**; both files rewritten under a temporary name and renamed
  into place), then appends every later frame in place over the fixed closing
  lines, so a restart leg heals the ledger rather than duplicating or overwriting
  frames at a per-frame cost of one row. The superseded frame
  FILES are never deleted, so more `.vtu` files than ledger rows after a rewind
  is expected.

`vel2slice` regenerates the same products offline from a checkpoint frame through
the same renderer.

---

## 3. Invariants (must hold)

Each invariant lists WHY it matters and HOW to check it.

#### Run-chain invariants

1. **`Nx`/`Ny`/`Nz` must be identical across `grid.inp`, `warmx.inp`, and the generated `grid.dat`.**
   - WHY: `warmx` reads point counts from `warmx.inp` and the coordinates from
     `grid.dat`; a mismatch is a grid-size error or, worse, silently reads the
     wrong run's grid. The docs state the `warmx.inp` point counts "must be
     consistent with the data in the grid file."
   - HOW: the grid stage is the **single source of truth** — it fixes the final
     counts in `grid.inp`/`grid.dat`, and
     [case-setup](../../stages/case-setup/SKILL.md) **reads** them into `warmx.inp`
     (never re-types them). Verify the agreement with `case-setup`'s
     `scripts/check_dims.py` (`grid.inp` is the authoritative argument).
     Because the dims flow grid → case-setup one way, the grid is built first, then
     the deck is derived from it.

2. **`mpirun -np N` must be a layout the solver can place; on the z slab a
   divisor of `Nz` is advised, not required.**
   - WHY: the domain is decomposed in the vertical
     (`set_pencil_dims.f set_pencil_dims()`, `set_proc_ranges.f set_proc_ranges()`). What the solver
     STOPS on (`set_range.f set_range()`, `check_inputs.f`):
     - the unzoned z slab (`Ny = 1` or `i_decomp 1`; the patch forest's base slab
       too) with more z ranks than `Nz` planes: a rank owns no plane ("Failed to
       set range");
     - a zoned deck with fewer ranks than zones (`num_procs >= zones`), or with
       more z ranks in a zone than the zone has rows (the per-zone split cannot
       be placed: "Setting pencil decomposition"; at `Ny = 1` under the greedy
       split, more than `Nz` ranks in all, which `launch_check.py` refuses);
     - `n_pencil_y` x `n_pencil_z` not equal to `N` under the y-z pencils
       (`i_decomp 2`); on a zoned deck at `Ny > 1` an `n_pencil_y` that does not
       divide every zone's `Ny/2**(zone-1)`; on a forest at `Ny > 1` one that
       does not divide `Ny` with two planes per block;
     - `i_pencil_ion 1` when the exact ion-band partition cannot place the z
       pencils: at least `min(n_pencil_zmin, zone levels)` levels each, a pencil in
       one zone, each within `f_pencil_ncap` times the balanced cell count, so a
       deep fine zone needs enough ranks; the verdict needs neither the band weight
       nor `k_iono_beg` (it is armed only with `i_ionosphere >= 1`; `check_inputs.f`
       refuses it on a neutral deck);
     - a zoned deck at `Ny > 1` on which no factorization whose `n_pencil_y`
       divides every zone's y count is placed by its split.
     Every other count RUNS: the remainder of a split goes one plane (or row) per
     rank (`set_proc_ranges.f range()`), so an unzoned slab with a non-divisor
     of `Nz` load-imbalances **silently**; a zoned deck takes the per-zone
     greedy split and `i_pencil_ion 1` places arbitrary cuts, neither with an
     `Nz` rule.
   - HOW: on the unzoned slab pick `N` that divides `Nz` (e.g. `Nz=384` →
     1,2,3,4,6,8,12,16,24,32,48,64,96,128,192,384). The
     [run](../../stages/run/SKILL.md) skill ships `scripts/recommend_ranks.py`,
     and `scripts/launch_check.py` is the one authority: it classifies the
     layout and refuses exactly what the solver stops on (the placements by
     the grid stage's mirror in `check_decomp.py`), warning on an uneven
     slab split (`spec_check.py`, `check_outputs.py`, `triage.sh` and
     `gen_batch.sh` apply it); `check_decomp.py zones` previews a zoned layout.

3. **Run in a COPY of the case directory, never inside the distribution.**
   - WHY: runs emit large output (`vel.*`, `*.vtk`, `*.out`) that would clutter
     and pollute the shipped `warmx/examples` tree. The docs call running in
     place "bad style."
   - HOW: copy the example dir to a separate working location first; confirm the
     run dir is not under the cloned `warmx/` source/examples tree.

4. **`grid.dat` must exist before `warmx` launches.**
   - WHY: `warmx` requires both a grid file and an input file; without `grid.dat`
     it cannot start.
   - HOW: run the grid stage (`grid_generation`) and confirm
     `grid.dat` is present in the run dir before invoking `mpirun ... warmx`.

5. **`warmx.inp` is the run config.**
   - WHY: every program reads `warmx.inp` when no deck is named, and stops when it does
     not exist; a stepping program stops on a deck key that names no parameter.
   - HOW: keep the run config named `warmx.inp`. (A custom name works only when
     passed explicitly: `mpirun -np N warmx case01.inp`.)

6. **A checkpoint frame `header.<ext>` + `vel.<ext>` is BOTH the restart state
   AND the post-processing input, and it is a PAIR.**
   - WHY: the same two files that resume a run are what `vel2slice`
     reads. `vel.<ext>` alone is undecodable — every offset,
     extent and field name lives in the header — and a `vel.<ext>` with no
     `header.<ext>` beside it is an INCOMPLETE frame, not a usable dump
     (§2.1).
   - HOW: never delete either member of the pair whose `<ext>` you still need
     (the restart point, or any frame you still want to visualize); move and
     archive the two together.

7. **Mesh stretching ratio `sf` should stay ≤ ~1.02 (the 2% rule).**
   - WHY: the numerical scheme is sensitive to mesh smoothness; stretching more
     aggressively than ~2% per cell provokes oscillations in the solution.
   - HOW: read the `sf1`/`sf2` values that `grid_generation` prints per direction (and
     in `x_points.out`/`y_points.out`/`z_points.out`); if the larger exceeds
     ~1.02, add mesh points (or lower `sfx_max`/`sfy_max`/`sfz_max`) and
     regenerate. After regenerating, re-check invariant 1.

8. **The lattice `background.neutral` format is exact — never hand-edit it.**
   - WHY: `warmx` reads a text header (`#neutral lattice hdr=`, the preamble,
     the 240-byte block) and a binary body; the reader stops every rank on a
     format violation, naming the line or frame and the rule
     (`skill/stages/assimilation/reference/background-neutral.md`).
   - THE RULES: (i) `hdr` states the byte count of the whole text header, and
     the 240-byte block's three lines are padded with blanks to 240 bytes;
     (ii) block coordinate ranges are km (x-y, z) or degrees (lat-lon x, y);
     an explicit axis in the binary section is in degrees for lat-lon x and y
     and in metres for x-y x and y and for z; (iii) the block's `i_grid` is NOT `warmx.inp`'s
     `i_grid`: it encodes the vertical point distribution (1 absolute altitude,
     2 AGL via terrain, 3 AGL via the Cartesian grid) and its **sign** selects
     the horizontal frame (positive x-y, negative lat-lon); (iv) the header
     time axis is **relative hours** in an `f7.2` field (scaled by 3600 on
     input; 9999.99 h ≈ 416-day cap) — the writers stop on an endpoint the
     field cannot hold, and the reader stops on a time token that is not a
     number.
   - HOW: let the supplied tools write it
     ([assimilation](../../stages/assimilation/SKILL.md) `build_background.py` →
     `merge_wind`/`stabilize_wind`). Every `grid.dat` carries the header record,
     whose counts the run compares with the deck on every mesh; only on a terrain
     mesh draped from an elevation data set (generation 2) does it carry the
     georeference and `R_earth` the run checks the wind grid against and adopts.
     A base-box header (generation 1) carries none, and under a lattice
     `background.neutral` on a longitude-latitude grid (`i_wind_grid < 0`) with
     more than one horizontal node the run warns `WARNING: the grid header carries no
     georeference!` once, on the root, in the pass that compares the header with the
     mesh (`check_grid.f check_grid_header()`), and relies on the deck's `lon_ref`,
     `lat_ref`, `x_ref`, `y_ref`.
   - THE MERGE TRANSCRIPT IS PART OF THE RECORD (issue #216): `merge_wind`
     prints a per-source, per-axis lattice-span report on **stdout** before it
     decides whether to resample — the source's own x/y/t span and node count
     against the source-1 lattice it is evaluated on — plus a `WARNING` for any
     evaluation outside a source's own bounding box or time window, and a
     located refusal for a one-node source axis on an interpolated direction.
     `build_background.py` runs `merge_wind` with inherited stdout, so the
     report lands in whatever log the build was redirected to — that transcript
     is the operational record of the lattice a product was built on. Keep it
     beside the product and read it before trusting a merge.
   - THE `fort.*` SIDE-FILES ARE DIAGNOSTICS, NOT PRODUCTS: `merge_wind` writes
     per-axis before/after column dumps to `fort.210`/`fort.211` (x),
     `fort.310`/`fort.311` (y) and `fort.410`/`fort.411` (t), and `stabilize_wind`
     writes its Ri tables to `fort.201`/`fort.301`. They are debug output only —
     nothing reads them, they are not inputs to any stage, and they need not be
     carried with a product.

9. **Only `grid_generation` and `warmx` are symlinked into the run dir.**
   - WHY: the grid stage links just those two; the check-run/postprocess
     utilities (`convert_filt`, `vel2slice`, …)
     are NOT linked, so bare-name calls from the run dir fail.
   - HOW: `export PATH=<repo>/src:$PATH` (re-export in each fresh shell), or
     invoke the utilities by their full `<repo>/src/...` path.

#### Solver-design invariants

10. **Multi-zone (`k_interface`) decks: the coarse-to-fine exchange of the zone
    interface (issue #200).**
    - WHY: the coarse-to-fine direction of the interface exchange
      (`exchange_i`/`exchange_i_s`) is a mean-preserving, minmod-limited slope form
      — each child is the parent value plus per-direction slopes (the minmod of the
      two one-sided differences of the staged plane, zero where they disagree in
      sign and zero for a parent on the plane's edge) times the centre offsets. It
      preserves the width-weighted child mean exactly, creates no new extrema, is
      exact on a linear deviation field and on any direction not coarsened across
      the interface (ratio 1, e.g. `y` on 2-D decks, which transfers as an exact
      copy), and is identically zero on a balanced state. The fine-to-coarse
      restriction is the exact cell-width-weighted average on the interior stencils
      (plane-edge ghost targets keep the clamped extrapolation).
    - HOW: the exchange never runs on a single-zone deck, and on a balanced
      zoned deck the transferred deviations are exactly zero, so byte
      comparisons of this class are made there.

11. **A zone-interface z face books ONE flux per fine child, on both sides.**
    - WHY: it is what makes every conserved row telescope across the interface
      as it does across an interior face, and it is reached by two different
      mechanisms. The DIFFUSIVE half (issues #425/#428) is single-valued in
      the assembly: `zone_seam.f` exchanges the two roles' values and both
      roles evaluate one closure statement on them, the normal pieces and the
      mixed edge-average pieces alike. The HYPERBOLIC half (issue #443) is
      single-valued by AUTHORITY: `zone_hflux.f zh_carry()` runs right after
      the flux assembly of every RK stage, from
      `step_sequence.f stage_seam_flux()`;
      the fine role sums its captured high-face flux over
      the children of each coarse parent and ships six doubles per parent, and
      the coarse role replaces its own low-face flux in the TENDENCY register
      — rows 1-5 plus the issue #415 `(E+PE)` row, which closes
      `rho*E + rho*Phi`. `zone_hflux.f` is the ONE
      authority for arming and sizing both captures (`amr_reflux.f rfx_cap`,
      `seam_capture.f sd_cap`) and for the child-to-parent map; `seam_budget.f`
      reads them from it.
    - HOW: `krylov_verify` test 17h gates it; `diffusion_verify` carries the coefficient-independence
      line of the capture. What the carry writes is exactly the five conserved rows
      of the coarse role's own interface cell row in the tendency register and
      nothing else — test 17h leg (b) counts the changed words at exactly zero
      outside it. The run-level companion is
      `skill/stages/validate/scripts/seam_gate/`, whose CLOSURE statement is a
      regression instrument rather than a discriminating one
      ([§4.7](#47-historyout-seam-budget-columns)) and whose CARRY statement is
      always evaluated on a zoned leg.
    - **THAT THE CARRY RAN IS ITSELF AN INVARIANT, tested in code** (issue #445),
      because its magnitude cannot certify it: on a balanced state the correction is
      an exact zero, and on a shipped vehicle the seam's share of a domain integral
      sits a decade below that integral's own round-off. `zone_hflux.f zh_apply()`
      latches, per interface a rank holds the coarse role of, that the apply was
      reached in this stage — set BEFORE the control that suppresses the arithmetic
      — and `zone_hflux.f zh_accum()`,
      called from `step_sequence.f stage_update()`, a DIFFERENT call site from
      `stage_seam_flux()`, tests the latch for every owned interface, prints a
      located `ERROR` naming the interface, the stage and the missing site, and
      stops through the file's world-consistent abort, then clears the latches. **A
      build whose stage call site is gone cannot complete a
      single stage on any zoned deck**. Its failable control is a verify-only arm
      that skips the apply WITHOUT latching, under which test 17h leg (h) must
      report at least one violation and none on the production arm. The RUN-level
      reading of the same carry is the `zhfx_*` column group (§2) — always on, no
      deck key — and `seam_close.py` FAILS a zoned leg that carries no such column
      at all, or an interface whose `zhfx_den_n5` is positive while its
      `zhfx_abs_n5` is zero.

12. **On a periodic lateral direction of a terrain mesh the two boundary node
    rows of `zb` in `grid.dat` are ONE row of the node lattice** (`zb(1,:)` and
    `zb(Nx+1,:)` at periodic x, `zb(:,1)` and `zb(:,Ny+1)` at periodic y).
    - WHY: the solver's periodic wrap identifies node `Nx+1` with node 1; the two
      cells that share the wrap face read their corner heights from the two file
      rows, and every terrain factor of the metric, the flux kernels and the
      implicit diffusion operator is formed from them (issue #379). Two rows that
      differ give the one face two geometries: the implicit operator is no longer
      self-adjoint across the wrap and the flow over the seam is driven by a terrain
      step no cell of the DEM carries.
    - HOW: `metrics3` (`grid_metrics.f`) compares the two rows on every
      periodic direction after the broadcast and REFUSES the mesh on any
      difference, printing the largest residual and its location (issue #384):
      the written `grid.dat` is the geometry the run integrates, so the solver
      applies no correction and carries no tolerance.  The lateral ghost planes
      of every terrain master and of the background are then the periodic wrap
      of the partner interior plane (the copy of the neighbouring plane on a
      non-periodic direction), and the forest's windows inherit the same
      lattice.  Generate a periodic-y strip over an elevation data set with
      `grid.inp` `i_y_uniform 1`
      (the terrain profile at the strip centre extruded across y) or, for a
      terrain draped in y, `i_periodic_y 1` (the two boundary node rows set
      to their mean), and a
      periodic-x mesh with `i_periodic_x 1` (the two boundary node columns set
      to their mean at generation); `grid_generation` prints both boundary
      residuals at every build, so the mesh states what each wrap would carry
      before the run reads it.
13. **The background ladder is a REPLICATED global object, bitwise identical on
    every rank over its valid extent `1:nz_bak`.**
    - WHY: `z_bak`, `bak_prof` and `bak_spln` are indexed by the global z row (z is
      never decomposed) and are read by consumers that are not the rank that
      produced them: `solution_bc.f` at the wall rows, `get_f_avg.f`, the `gw.f`
      initial fields, and — the strictest consumer — the AMR patch context builder,
      which copies WHOLE ladder windows into every level-0 patch, the top window
      ending exactly on row `nz_bak` because `amr_bz` divides `Nz`. A migrated
      level-0 patch is rebuilt out of the RECEIVER's own copy, so a row that differs
      between ranks makes a patch's content depend on the decomposition.
      `set_bak_prof.f` fills the tables on the ROOT rank alone and only `bak_prof`
      rides a broadcast, so the slope table is re-fitted on every rank in
      `get_background.f get_background()` (issue #446).
    - HOW: one authority fits the rule everywhere
      (`linear_spline_slopes.f linear_spline_slopes()`: the divided difference on
      rows `1..n-1` and the final slope extended to row `n`), called by every site
      that fits a ladder — the root-rank fit, the all-rank refit, both
      `background_adjust.f` sites, the frame-moved refresh, both `amr_regen.f`
      patch-ladder sites and `gw.f`'s own phase and vertical wavenumber tables. Two
      of those sites consequently write a LAST-ROW VALUE: the frame-moved refresh
      (`background_frames.f`) and the wind-ramp refit (`background_adjust.f`) extend
      `bak_spln(nz_bak,.)` from the moved or ramped column. Neither value is
      consumed — every domain bisection clamps to `nz_bak-1` and the forest reads
      its own patch ladders — and no shipped deck reaches either path (no example
      sets `n_bframes > 1`, and every `i_damp_wind 1` deck is on a lattice and takes
      the 4-D wind path). The lattice class, which has no ladder
      producer, has its ZERO ladder written as one explicit statement of the class's
      semantics in `get_background`, for every `i_amr`; and
      `bak_ladder_check.f bak_ladder_check()` compares the BIT PATTERNS of the three
      arrays over `1:nz_bak` across the world (one `mpi_integer8` MIN and one MAX,
      `nz_bak` itself folded first) at the end of every all-rank ladder BUILD and
      stops with a located `ERROR` naming the array, the row, the column, the rank
      and the two world extremes. It closes BOTH builds —
      `get_background.f get_background()` on either background class and the
      setup-time frame build `background_frames.f bak_frames_setup()` on an
      `n_bframes >= 2` deck — and deliberately does not run on the per-substep frame
      and ramp refits (`bak_frames_advance()`,
      `background_adjust.f adjust_winds()`), which evolve an already certified
      ladder through the same slope authority from rank-uniform inputs, nor on the
      rank-local per-patch ladder of `amr_regen.f`, which must reach no collective
      at all. It is deterministic and needs no allocator posture; no shipped vehicle
      trips it. A definedness FILL of the ladder at allocation is deliberately not
      taken in its place: a fill converts a future missing write from a loud
      intermittent failure into a silent deterministic wrong value and disarms the
      pattern-filled allocation posture
      (`skill/stages/validate/amr_battery/README.md`) for exactly these arrays.

---

## 4. Column and phase catalogs

The catalogs of the section 2 rows that state a column, row or phase registry in full, one statement per line; each row of section 2 keeps its producer, consumers and purpose and links its catalog here.

### 4.1 `header.<ext>`

SIX of the dynamic rows are the run's own layout-calibration record (issue #332): `pcal_rate_c` and `pcal_rate_b`, the seconds per cell per sampled step the leg measured, each on the lowest-numbered rank owning the largest count of its class (cells class, band class); `pcal_nsamp`, the sampled steps behind them; `pcal_wmil`, the band weight that leg's own layout used in milli units; `pcal_np`, the rank count of a leg that ran the exact partition; and `pcal_cfg`, a digest of the configuration the rates were measured under (`i_ionosphere` + 110*`i_dycore` + 1000*`i_amr`), which the next leg compares before it consumes the rates and refuses them, with a root NOTE naming both digests, when they differ.
The meter arms on every `i_ionosphere >= 1`, `i_amr 0` deck WHATEVER `i_pencil_ion` is — a leg that does not partition on the band still records rates for the leg that does — so the zeros are per row: `pcal_wmil` and `pcal_np` are 0 at `i_pencil_ion 0` (no exact partition ran, so there is no previous layout to compare against), all six are 0 on a neutral deck, under `i_amr 1` where the meter is inert, and in a header written before the rows existed, and the rates and `pcal_nsamp` are 0 only until the first window of at least four sampled steps closes (a shorter window pools into the next one rather than being discarded; a frame cadence of 68 steps or more, the 64-step sampling period plus the four-sample floor, always closes on a long enough window).
Only `pcal_rate_c` and `pcal_rate_b` are WALL-CLOCK MEASUREMENTS: two otherwise identical runs write different values there, and `pcal_wmil` inherits that non-reproducibility one leg back on a calibrated chain, since it is derived from the previous header's rates.
`pcal_nsamp`, `pcal_np` and `pcal_cfg` are deterministic.

### 4.2 `history.out`

One row per history record; the first two columns are always `nt` (`i8`) and `time` (`es18.10`), then the columns the deck's producers registered.
Widths follow the print kind (`es14.6` plain real, `es18.10` volume means and the budget operator columns, `es22.14` band masses, the neutral budget's six domain integrals and the forest conservation columns, `i8` integer), widened to the name when the name is longer.
**Segments**: a header is written when the file is empty and whenever the last header in the file differs from the current one, so a leg whose deck class changes the column set — an ionosphere switched on at a restart (`i_ionosphere` 0 -> 1 adds the ion and transport-CFL groups), a zone added by `i_restart 2` on a coupled deck (adds the `zmass` columns), the seam budget armed on a later leg — starts a new segment; `nt` stays strictly increasing across the whole file.
Column groups, in registration order — **core** (every deck): `dt cfl_x cfl_y cfl_z cfl_vis u_max v_max w_max p_max rho_max T_max et_max shear_sq_max N2_max N2_min Ri_min Ri_i Ri_j Ri_k T_min T_i T_j T_k TTb_min TTb_i TTb_j TTb_k n_unst` (the last nine the termination watch of issue #418: the domain minimum temperature and the domain minimum of T/T_bak, each with its argmin cell -- `1 - TTb_min` is the parcel-displacement estimate xi/xi_crit of the coldest relative cell -- and the count of statically unstable cells, N² < 0 in the `Ri_min` column's N²; folded like `Ri_min`, MINLOC-and-broadcast for the minima and an integer sum for the count, so all nine are layout-invariant; a patch forest adds `n_unst_dk`, the count in its zone's base-engine cells, equal to `n_unst` at level 0, issue #887); **ion history** (`i_ionosphere>=1`): `W_drag Q_tot S_ion resid D_tot tau_min maxF_rho Nexp_x Nexp_y Eexp Nsink NmF2 TEC chi_deg w_day`; **companion reference** (registered on a **two-way** deck — `i_ionosphere=2` — under a live background clock, or when a restart frame carries a companion;
zero until the companion is seeded): `Ti_ref Te_ref TiF_ref TeF_ref Ti_liv Te_liv TiF_liv TeF_liv W_dev Q_dev`; **transport-CFL argmax** (`i_ionosphere>=1`): `icfl_rate icfl_dt icfl_i icfl_k icfl_isp icfl_dir icfl_snd Te_max v23_max nkry nierr`; **band masses** (zoned ion decks): `zmass01`..`zmass<nisp>`, per-species band mass at `es22.14`, folded layout-invariantly so a deck carries the same `zmass` values on every layout [+ `zxfer_app zxfer_exp` on zoned in-band decks of the zone engine (a patch forest writes the same measure as `icfx_app icfx_exp` and no `zxfer` column, issue #887): the applied interface-handoff mismatch, zero by construction on every layout, and the own-versus-adopted discretization gap, both normalized by the adopted flux and leg-cumulative; the gap is accumulated per y rank before the reduction, so at `n_pencil_y > 1` the last bits of `zxfer_exp` alone depend on the y decomposition]; **volume means** (every non-AMR deck): `T_dom Tb_dom T_band Tb_band`; **neutral budget** (every non-AMR deck): `<src>_<comp>` for `src` in `chrl chrz spng topn mcls iono`, then `bak` (the background advance's re-base of the state, on a deck whose background moves after load) and `filt` (the grid-scale filters, the cleanse and the full-field scrub, on a deck that runs one) as state changes booked by brackets (issue #576), and `comp` in `Mx My Mz E M Ep` (the sixth the potential energy `rho*Phi_c` on the cell-centre geopotential, issue #414), then `dom_Mx`..`dom_M dom_Ep`; **seam budget** (`i_seam_budget>=1`): `sgap_inst_n<N>_if<M>`, `sgap_int_n<N>_if<M>`, `sden_int_n<N>_if<M>`, `Sfil_n<N>`, `Sbnd_n<N>`, `Sspg_n<N>`, `Stau_n<N>`, `Smcl_n<N>`, `Sion_n<N>`, `M_n<N>`, `Rres_n<N>`; **interface carry** (every zoned deck, NO deck key, issue #445): `zhfx_int_n<N>_if<M>` for `N` = 1..5, `zhfx_abs_n5_if<M>`, `zhfx_den_n5_if<M>` (seven per interface).
Under `i_amr=1` the row carries the core columns and, on a coupled deck, the ion columns; the volume means and the base-solver budgets are not mirrored, and the forest carries its own budget group instead — **forest conservation** (`i_amr_budget=1`, issue #257): `Adom_n<N>` for `N` = 1..5 plus `Adom_pe` (six columns; `es22.14`, the widest kind: the identity below is read as the DIFFERENCE of a domain integral between two records and that integral is many orders larger than its change, so at `es18.10` a 1.95e15 energy integral prints to 1e5 -- already coarser than the residual the implicit solve leaves), the forest domain integral of component `N` (the sum over leaves of the state times the cell volume, evaluated on the COMPLETED step at the history cadence — the same time label as the volume means, not the beginning-of-step maxima) (issue #347: on the explicit core the coarse-fine carry closes the whole stage-tendency face, viscous flux included; on an IMEX forest it closes the hyperbolic face and the diffusive face is single-valued inside the implicit solve, every statement of it -- the increment operator, the complete diffusion tendency, the stage tendency's viscous face at the per-stage default, the viscous work, the fallback pass -- reading one closure of the face, so no gap column exists on either core); `Adom_pe` (issue #414) is the forest domain POTENTIAL energy, the sum over leaves of `rho*Phi_c` times the cell volume on the same cell-centre geopotential the patch's flux assembly reads (`Phi(z) = integral of g dz`, `set_atmos.f bak_geopot()`; `g*z` at uniform gravity), registered after the last `Adom_n<N>` column and evaluated with the other domain integrals.
Sign convention is the neutral budget's: every column is the signed contribution to the domain integral, so on a sink-free closed deck **whose leaf set is fixed over the window** (`amr_regrid_int 0`, or no map event inside it) the change in `Adom_n<N>` closes on the conservation floor on the explicit core and on the conjugate-gradient residual of the implicit solve on the IMEX core.
On a deck WITH gravity the energy row is read on `Adom_n4 + Adom_pe` rather than on `Adom_n4` alone (issue #414): the energy row's gravitational work is the exact cell-local partner of the mass row's potential-energy flux, so `rho*E + rho*Phi` is the conserved total, and the partner sources of the two sides of a coarse-fine face telescope only up to the source-seam remainder — `g*dz*W*A_C/2*[ mean(ghost m3) - m3_C ]`, the consistency of the fine ghosts' weighted vertical momentum with the coarse cell's, first order in the vertical slope of the weighted vertical momentum on a 2:1 z-refined patch face — which the sixth row of the carry and of the step reflux carries (issue #415), so the row-4 identity reads on `Adom_n4 + Adom_pe` (every row closes at the print floor of the domain integrals on both cores).
Under the zero gravity law the partner work is zero and `Adom_pe` is identically zero.
The static-forest condition is load-bearing: the regrid moves the conserved deviations of every family exactly (issue #554), but an event moves `Adom`, evaluated after the regrid of the same step, by the change of the involved cells' BACKGROUND content, which the regrid book `Axb_*` carries under `i_amr_budget 1` on a forest that can regrid (`amr_budget.f abg_xfer_fold()`), so across events the identity reads on `Adom` less the booked `Axb`; the book of the events since the previous record continues across a checkpoint frame in the header row `#amr xbook` (issue #347); on a deck whose background moves after load the record also carries the frames book `Afb_n<N>`, `Afb_pe` (the content the stages' background advances handed the leaves since the previous record, by the exact row sum), carried across a frame in the header row `#amr fbook` (issue #576), and the identity then reads on `Adom` less the booked `Axb` and `Afb`.
Invariant under the rank count by construction (one owning rank per forest block, a gid-ordered final fold), so no det-sum key is needed; across `n_pencil_y` the domain integrals keep their words (the keyed fold), while the frames book and the forest's filter book (`filt_Mx` .. `filt_Ep`), summed per y block, agree to the rounding of those sums (`amr_budget.f afb_fold()`).
Diagnostic-only: solution outputs are byte-identical with it on or off.
Not registered at the default `i_amr_budget=0`, and never on a non-AMR deck.
**Time labels differ by column within one row**: the core maxima and CFL numbers are evaluated at the BEGINNING of step `nt` and paired with the end-of-step `time`, the volume means on the COMPLETED step, and the budget columns are leg-cumulative integrals — never difference two classes as though they shared an instant.
Shared reader: [`hist_table.py`](../../stages/postprocess/scripts/hist_table.py) (`hist_table.py history.out --cols nt,time,T_max --tail 5`, `--names`, `--last`; class `HistoryTable`, numpy only).
Semantics of the individual ion columns are in [§4.5](#45-historyout-ion-history-columns) below.

### 4.3 other `*.out`

`dims.out` (mesh points + decomposition), `params.out` (the effective-parameter echo, issue #301 — written on the root rank TWICE: by `input()` after `check_inputs`/`set_dep_params` (phase 0, the deck echo that survives a run terminating during setup) and by `warmx` immediately before the step loop (phase 1, after every run-time resolution: the mesh metrics and the grid-header georeference adoption, the sponge geometry, `get_background`, the pencil layout, `iono_init`). Both writes take the value column from the LIVE static commons — the image the checkpoint header is filled from — so every phase-1 row equals the same-named `header.<ext>` row EXCEPT the three `param_echo` register keys (`w_sza_wrap`, `vis_cap_nu -1`, and a `w_pencil_ion` the run resolved from its calibration record), where the echo reports the resolved value in force and the header deliberately carries the deck's own request so the restart comparison stays a comparison of decks (any row-by-row check of the two files must carry that exception set);
a run that terminated during setup AFTER `input()` returned leaves the phase-0 file, whose rows carry no `RESOLVED` tag for the stages it did not reach. A refusal INSIDE `input()` itself writes no `params.out` at all, because the phase-0 write is the last statement of that routine: the command-line and deck parse (`read_params`), the grid-header comparison (`grid_hdr_adopt`) and `check_inputs` all return before it, so those terminations are diagnosed from stdout alone. Each line is ` <name>  <float value>  [DEFAULT] [RESOLVED]` with a leading space and FLOAT values, the two tags independent and both scanned by tag-keyed consumers (`deck_edit.sh verify`, `triage.sh`): `DEFAULT` = the deck did not carry the keyword, `RESOLVED` = the value in force differs from the value the parse produced (`amr_bz 16.0 DEFAULT RESOLVED`, `z1_fade 20125.0 RESOLVED`, `nt_restart 0.0 DEFAULT`). `w_sza_wrap`, `vis_cap_nu -1` and a resolved `w_pencil_ion`, whose resolved value lives outside its own common, reach the echo through the `param_echo_set` register; on a zoned deck root echoes zone 0's values, as the header does. See `doc/source/developer/parameters.rst`. The file also carries one trailing ` BUILD_FFLAGS  <flags>` provenance row (issue #245) after the parameter table, recording the effective compile FFLAGS the binary was built with; the same string is announced on stdout as ` Build FFLAGS: <flags>`. It is a trailing row, not a keyword row, so name-keyed consumers are unaffected, and both `params.out` and `run.log` are excluded from the byte gates by construction, so the row is gate-inert), `gw_params.out`.

### 4.4 `prof.out`

Per-phase wall-time profile (issue #129): a header carrying the step count and the run's measured memory high-water mark (`VmHWM` max/min/mean GB across ranks, issue #340 — the same figure both drivers print at the end of the log, and the measured bound the analytic `estimate_mem` notes point at), then on the next header line the mark of the stepping window (` memory high-water mark of the stepping window (VmHWM) GB, max/min/mean =`, issue #642: both drivers call `mem_hwm.f mem_hwm_reset()` at the stepping loop's entry, which records the rank's mark so far and writes 5 to `/proc/self/clear_refs`, so the window figure excludes the load and the entry transient, the whole-run figure is the larger of the mark at the reset and the window's, and a kernel that refuses the write leaves the window figure at -1; the run log prints the same window line after its whole-run line; on a forest at `i_prof >= 1` the run log also carries the measured pool, `AMR_POOL load at nt N: leaves per rank max/min/mean ...; leaf words ...; ion family words ...; host-slab ion words ...` at the loop's entry and an `AMR_POOL regrid` line after every regrid that grows the world maximum of the leaf words, `amr_driver.f amr_pool_census()`), then per-phase count + mean/min/max seconds across ranks + `(max-mean)/mean` imbalance, then the full per-rank per-phase table, then the static points-per-rank decomposition (rank, zone, interior points, local z range izs/ize, first ion-band level owned kb, band cells — the band columns are zero with no ionosphere; under `i_amr>=1` the z range and the band cells are the ion SLAB window the forest hosts the ion module on, registered by `prof_set_slab`, not the patch window the step loop leaves in the live globals).
Phases NEST (`step` contains `rhs`/`filt`/`imexd`/`iono`; `iono` contains `ipot` and the reference-companion `rphot`/`radv`/`rcond`; `ipot` contains `ipdot`; the cascade-conduction sub-phases `yzasm`/`yzfac`/`yzcnd`/`yzbks` — band assembly + merge folds, banded Cholesky factorization, condensation solves + Schur products, back-substitution — sum the live and reference passes, so their reference share nests inside `rcond` and their exchange gaps stay in `bandx`); `zcol`/`ycol` are charged wherever a column transpose runs (the potential solve, the ion stages, the IMEX Krylov line solves) and `pcol` (issue #387) wherever a y-z PLANE transpose of `yz_plane_exchange.f` runs, which is the implicit y-z conduction block alone (issue #394) — so on a deck that drives that block `pcol` is its row and nothing else's, and on one that does not it reads zero; `ccol` (issue #394) is the world gather and scatter of the composite-column exchange, the transpose the potential preconditioner's two transverse stages ride, charged on EVERY ion deck (single-zone and composite alike) and nested inside `ipot` -- twice per stage CALL (one gather, one scatter), so four per preconditioner application since the palindromic composite applies the stage at its first and its last position, plus one gather per STAGE per coefficient refresh, two at `Ny>1` (the plane stage's five channels and the z-line stage's) and one at `Ny=1`, so on any `Ny>1` deck the preconditioner charges `ccol` and does not charge `ycol` or the potential's own share of `zcol`, and on a `Ny=1` deck the z-line stage charges `ccol` instead;
`ipzt` (issue #271) times the seam payload waits of those same two stages, and reads zero wherever a composite column's planes are on one rank (every deck at or below `num_procs = n_cc`, and every single-zone deck), so a nonzero value identifies the split ownership regime and times the intra-group waits; `mlrd` (issue #392) times the coarse-level redistribution of the multilevel potential preconditioner — the two `alltoallv` per V-cycle that carry the level-1 right-hand side and correction between the native z slabs and the coarse levels' own balanced z tiling, plus the per-refresh move of the assembled level-1 stencil, which is one collective per slot chunk (one chunk on every shipped deck but the widest strip, where the word cap splits it in two) — nested inside `ipot`, reading zero wherever no zone is re-tiled: a zone with fewer active rows than `mpi_comm_xz` members, a deck at one rank per zone, a deck whose zones admit no x coarsening (`levels 1`, so the stage is never built), and a zone the ion floor does not cut, whose balanced tiling IS its native one — the transfer is then a local copy; the separate `zcolw` row times the native photoionization column-density sweep of a zoned band (`ionospheric_dynamics.f iono_colv_sweep()`, on the forest from `iono_leaf_host.f ilh_ncolv_slab()`; issue #256) and reads zero on every other class; the transport-attribution slots (issue #138) are `iadv` (the live `iono_advance`, disjoint from `radv`), `isub` (the substep body, both passes — including any attempts the issue #262 transport positivity retry discarded; the redone-substep count is the `iono_step transport positivity retries` stdout line, and per history record on a forest the `iono_uret` column, not a timing row), and `iscan` (the local CFL scan preceding each `icfl` allreduce);
`bakw` (issue #219, both paths, issue #232) brackets the per-substep background advance on EITHER background class — `adjust_winds_4D` on a lattice (including the frame-crossing reload and its balance restore) and `adjust_winds` on the column classes — with the 100-step balance-residual allreduce, called from both, as the one collective inside the row; counts substeps only while an advance is active (frames still advancing, or a forcing ramp still in progress), zero count on a deck that runs neither; `outp` (issue #168) brackets the step-loop output region inside `step` (history records including their collective reductions, products, the region streams, and the checkpoint frame — cadence-gated, so its count equals the step count).
The two OUTPUT rows (issue #286): `ckpt` (`pf_ckpt`) is the whole checkpoint frame write — the section definitions, the payload writes, the return-code reduction and the header commit — bracketed on both engines (`checkpoint_driver.f` for zones, `amr_checkpoint.f` for patches) and therefore nesting inside `outp` on the zone engine; `vtk` (`pf_vtk`) is the product rendering (layout, packing, the collective write, the ledgers).
Do not sum rows.
With `i_prof 1` the final ion stage line on stdout is followed by a min/mean/max-over-ranks distribution block.
Communication phases include synchronization wait, so a large spread there usually reflects imbalance in the preceding compute.
Written under `i_amr=1` too (both drivers; the forest rows: [measurement.md §5](../../stages/perf/reference/measurement.md#5--reading-the-profile)).

#### The patch engine's rows

The AMR loop brackets `step` around its whole step body, the mirror of the plain loop's, so the step count line and the whole-step denominator are present there, and it brackets the same DRIVER-LEVEL phase families the plain step loop does (issue #334): `rhs` (the per-patch RHS loop as a unit, per RK stage — and per level per substep under `i_amr_subcycle=1`), `imexd` (the stage-1 diffusion prep and the diffusion pass, with `dflx` nested inside it), `filt` (one bracket per filtered step, where `warmx.f` opens one per grid-scale operator), `iono` (the base-grid `iono_step` alone; on a forest the leaf ion step `iono_leaf_host.f amr_iono_couple_leaf()` instead -- the drive `idrv` (the window groups and the slab freeze, exospheric temperature and column content), the potential solve `ipot`, the deliveries `iprl`, the drift round and the leaf advance's family rounds `ifam`, the leaf advance `iadv`, the heat conduction on the leaves `icond` (issue #475) with the below-set clamp, the restrictions `irst`, the `tau_open` update and, on a history step, the window part of the ion history record (`iono_hist_win`: the transport-CFL record merged over the leaves and the dt-guard argmin with its one world MINLOC when the guard bound) -- the composite `cmpi`, the history store (`iono_hist`: the record's reductions and its row, in the `step` residual) and the `tau_open` EMA copy staying outside it; the run log's `iono_step timing` stage line -- every 50 ion steps, and its final window at run end, which the `ipot census` lines follow -- belongs to the base slab and is not printed on a forest, whose step the `prof.out` rows attribute;
at run end the forest prints in its place one root line of the leg's ion totals (`iono_step run totals`: the ion transport substeps of the leg, then the Krylov iterations and restart cycles of every potential solve and the count of solves that ended without convergence, the stage line's `it tot`, `cycles tot` and `nonconv`) followed by the same `ipot census` lines, and the `iono_step transport positivity retries` line prints when nonzero in both key states) and `outp` (the same output region, with `ckpt`, `vtk` and the budget's history-cadence fold nested inside it, and the replication digest `amr_driver.f amr_crc_assert()` at every history record booked there, which folds each frames column of a zoned forest as the Fletcher pair formed once at the column's sample -- a zone's column exists only while a leaf of that zone lies finer than the zone's static depth and not above the deck, kept through an adaptation's newborn-state pass and re-sampled at every move of the slab's frame pair -- so a record makes no pass over the columns' words).
Read the AMR rows by their COUNTS — several are not step rows — and never sum them into a step budget.
Eight rows are the hierarchy-native implicit diffusion solve's (issues #357, #358), all of them nested inside `imexd`: `kop` (`pf_kop`) its per-patch operator applications — the kernel loop under `patch_select`, so the count is applications x local patches, not steps; `kfil` (`pf_kfil`) the increment ghost rounds `gt_kfill` (one per operator application) and the per-solve coefficient round `gt_cfill`, which also carries the donors' density inverses and energy conversion factors (issue #371); `tlx`/`tlz` (`pf_tlx`, `pf_tlz`) the two tree-line exchanges of the preconditioner; `krhs` (`pf_krhs`) the right-hand-side evaluation and `krow` (`pf_krow`) the tree-line row staging, both per solve; `kpre` (`pf_kpre`) the preconditioner applications with `tlx`/`tlz` nested inside; and `krfr` (`pf_krfr`) the out-of-loop pass's two whole-forest refreshes.
`rbld` (`pf_rbld`, issue #347) brackets the rebuild a new ownership revision forces on the solve after a regrid or a migration -- the containers, the seam descriptors, the donor roles and the two tree-line plans of `amr_krylov.f fk_prepare()` and the block stage's face roles, ring and donor sets of `amr_tile_stage.f fkb_engage()` -- two brackets per revision the solve meets; it is the profiler's one TRANSPARENT row: an inclusive accumulation that is never pushed on the nesting stack and never folded, so the exclusive time of the `imexd` bracket around it and every calibration sum of the layout and forest meters are what they would be without it, and at `i_prof 0` it makes no clock call.
On a per-stage step of the forest (a stated `i_imp_lie 0` at the global dt, issue #347) the solve runs once per RK stage with no refresh: `imexd` counts three brackets per step, `krhs` three G evaluations, `krow` six row stagings and `krfr` none.
A ninth, `kblk` (`pf_kblk`, issue #367), nests inside `kpre` and times the per-patch two-dimensional block stage of the preconditioner: one bracket per preconditioner application while the run's block latch is raised, and none otherwise, so it reads zero on a level-0 tiling, on any forest whose primary line product never exceeded `pcg_blk_it`, and at `i_pcg_blk 0` — the extra operator application it opens is charged to `kop` and `kfil` nested inside it, so those two roughly double on an engaged forest.
`rflx` (`pf_rflx`, issue #369) is the reflux exchange round, one bracket per reflux pass and OUTSIDE `imexd` (in the step residual on the one-global-dt path, in the level tails under subcycling), and the run-end traffic report's second line prints that round's own bytes as a subset of the first line's totals.
The solve composes nothing, so the former composite row `cmps` is gone.
What remains of the composite is `cmpi` (`pf_cmpi`), charged wherever `amr_compose_domain` runs — the per-patch restriction into the parked domain arrays plus the patch-slab bridge pack/unpack, a permutation and not a reduction — at its three sites: the ionosphere coupling (a direct child of `step` — the coupling's compose runs BEFORE `amr_iono_couple` opens `iono`), the start-up source and `tau_open` assembly (two-way, or one-way with `tau_open_fac /= 0`; one call per run) and the restart preload (one per leg).
Those sites have DIFFERENT PARENTS, so the row is never subtracted from `imexd`, and its count is composites, not steps: on an IMEX ionosphere forest one per step, with the start-up and preload calls outside `step`, and none per step on an explicit neutral one.
Two rows belong to the AMR loop alone: `abgt` (`pf_abgt`, issue #257) brackets the forest conservation instrument's domain integral at the history cadence and reads zero unless `i_amr_budget=1` is armed; `dflx` (`pf_dflx`, issue #347) brackets the state round of the coarse-fine diffusive closure (`amr_krylov.f amr_krylov_sround()`, its exchanges and coefficient round nested inside it as `kfil`), outside `rhs` at a stage head and inside `imexd` for the solve's own rounds, and reads zero on an explicit-core forest and on a forest with no coarse-fine face.
The forest also brackets `dtred` (issue #340; the stage-1 statistics allreduces and the history-cadence Ri reduction; the shared stage sequence folds it as a direct child of `step` on both engines, issue #353) and carries five more rows of its own: `ghost` (every `gt_ghost_fill` round), `zrow` (every `gt_zrows`/`gt_zseams`/`gt_seam_x` refresh, the two inside `amr_cleanse` nesting in `filt`), `ptbc` (each per-patch `recover_pt` or `z_bc` sweep), `regrd` (the whole `amr_regrid` pipeline, one bracket per regrid CHECK including the exits that adapt nothing) and `migr` (`gt_migrate`, nested inside `regrd` at the regrid and standing alone at the static spinup).
`ghost`, `zrow` and `ptbc` count fills, refreshes and sweeps, NOT steps.
`brdg` is the patch-slab bridge wire (`bp_exchange` in `amr_bridge.f`), charged wherever a compose or a scatter runs, so it nests under `cmpi` or sits directly under `step` and is never subtracted from one parent; `gtrep` (issue #354) is the patch cleanse's segmented reductions (the filter-statistics fold, one per pass; the plane-average fold, one per cleanse; the `bak_scale` bitwise-OR fold), nested inside `filt`, a count of folds; the forest's `krydot` row (issue #376) brackets the whole segmented fold of an inner product (its pieces, the gather of the segment subtotals and the fold), not the gather alone; `ifam` (`pf_ifam`, issue #449) is the forest's raw family ghost round (`amr_fam_ghost.f gt_fam_round()`: the donor-side payloads of one field set's two-deep face ghosts, one message per peer, the rank-local replay and the receiver writes), one bracket per round, a communication-class row that reads zero unless the ionosphere is live on the forest (the plasma on the leaves, issue #346), which adds eight forest rows: `idrv` (the plasma drive — the per-window groups: the freeze, the conductivities and dynamo flux, the photo rates, the electrodynamic tail and the closure rows; and the slab part: the slab freeze, the exospheric temperature and the column content; the potential solve is charged to `ipot`), `irst` (the forward restrictions of leaf fields onto the slab — the conductances and cell flux, the state, the two-way source, the budget integrands — whose wire also charges `brdg`), `iprl` (the inverse deliveries onto the leaves: the containment entry, the field, column content and potential), `icond` (the heat conduction on the leaves at their own resolution with the below-set clamp, issue #475;
the face round and the line plans' wire nest inside it), `iclr` (`pf_iclr`, issue #475: the conduction's face round of the raw conductivity, tags 153 and 154), `iclx` and `iclz` (`pf_iclx`, `pf_iclz`, issue #475: the alltoallv wire of the conduction's two segment-tree line plans, slots 3 and 4 of `amr_tree_lines.f`, beside the neutral solve's `tlx`/`tlz`; communication rows, `iclx` zero on an untilted field) and `icfh` (the coarse-fine flux handoff of the ion transport: its rounds and rebuilds, and the meter fold and columns of the history records), the last zero on a level-0 forest; `tomn` (`pf_tomn`) brackets the forest's row means of the `tau_open` relaxation and of the interior mean-state closure (`amr_iono.f amr_tau_open_means()`: the row-mean service's exact sums of the band's base cells, issue #455, one integer MAX and one 64-bit integer SUM reduction of a few words per row per substage, and the two forcings) -- one bracket per call past the routine's run-uniform guards, so it reads nonzero on every ionosphere forest with either operator armed, a level-0 forest included, and zero at `tau_open_fac 0` and `tau_mean_fac 0`; `ibgt` (`pf_ibgt`, issue #460) times the ion conservation instrument of the leaf plasma (`i_iono_budget 1`): its arm, the brackets around the heat conduction on the leaves and the segmented fold of each history record, a communication row, its per-window brackets inside the substep staying in `isub`, zero at `i_iono_budget 0`.

#### The ion halo row and the calibration meter

One row belongs to the ion module's own halo traffic: `ionx` (`pf_ionx`, issue #332) is charged INSIDE `iono_exchange_z`, `iono_exchange_z3` and `iono_exchange_y`, around their `mpi_sendrecv` groups, wherever those routines are called — the transport substeps, the frozen-drift refresh of `iono_electro`, the mixed-source conduction pass — plus the positivity-retry allreduce inside the `isub` span, so the ion halo share is read off its own row.
It is not the difference of any other rows: the row spans callers inside and outside the `isub` span, so `isub` minus `ionx` is not the transport compute.
The same brackets feed the layout-weight calibration meter (issue #332), which classes each phase as cells-work, band-work, or excluded communication/other and folds the exclusive time of the first two on a contiguous block of eight steps in every sixty-four whose position sweeps by one block each period (a one-in-eight duty that samples every residue class of every `mod(nt, N)` cadence dividing 64 equally often (64/N times per 512 steps for a cadence N), so the ion/conduction/reference/filter cadence gates do not alias the sample set); that fold is armed on every `i_ionosphere >= 1`, `i_amr 0` deck whether or not `i_prof` is, and makes no clock call on an unsampled step at `i_prof 0`.
The inclusive `pf_acc` rows this table reports keep their documented semantics.

### 4.5 `history.out` ion history columns

`chi_deg` is the solar zenith angle of the run's photoionization clock (the per-column mapping's x-centre column at `i_iono_sza=1`, the single-site `lat_ref`/`lon_ref` angle otherwise) and `w_day` the photoionization day/night blend weight `0.5*(1 - tanh((chi-90°)/10°))` — the record's diurnal clock (issue #262: a diurnal budget trend is legible from the history alone).
`resid` is the residual of the closure identity `W_drag + Q_tot + S_ion` at one state (no check of the exchange between the fluids, which the `xa_*` columns read at `i_amr 0`; root warns when `>1e-10` of the budget scale; exactly `0` on the one-way `i_ionosphere=1` path, where `W_drag`/`Q_tot`/`S_ion` are zero too).
`Nexp_x`/`Nexp_y`/`Eexp`/`Nsink` are POSITIVE-OUT cumulative open-face export + sponge sink — at `i_ipot_det_sum=1` these four columns are bitwise (n_pencil_y, n_pencil_z) layout-invariant (issue #280; canonical-row ledgers folded in fixed global order), while the default keeps the legacy rank-grouped reduce; `NmF2` is the F2-peak ion density (under `i_amr=1` read on the slab the leaves are restricted onto: on a refined forest the maximum over base cells of the block mean of the leaves' density, exact at level 0 and at or below the leaf-resolution peak where the peak lies inside a refined base cell); `TEC` is the domain-mean vertical total electron content [m^-2] (`/1e16` = TECU), bitwise decomposition-invariant by construction (deterministic zero-fill table fold, no det-sum gate), and exact on a refined forest (the block mean over equal-volume children preserves the integral).
**What `W_drag` books** (issue #242): the RAW ramped exchange `ramp * int F_raw . v_n dV`, NOT the energy the neutrals receive — the applied feedback is the deviation form `ramp*(F_raw - F_ref)`.
The two can differ in sign as well as magnitude, so never read this column as "energy the wave field lost".
Use `iono_wprof.out` to attribute the column by altitude.

### 4.6 `history.out` neutral-budget columns

42 columns (issues #203 and #414; the 36 source columns at `es18.10`, the six domain integrals at `es22.14` since the (E+PE) identity is read as the DIFFERENCE of a domain integral between two records): for each of six sources in the order characteristic LATERAL faces (`chrl`), characteristic z faces (`chrz`), sponges (`spng`), `tau_open` (`topn`), `mean_close` (`mcls`), applied two-way ion feedback (`iono`), the six cumulative SIGNED contributions to the domain integral over the components `Mx My Mz E M Ep` (x/y/z-momentum, total energy, mass, potential energy), then the six current domain integrals `dom_Mx`..`dom_M`, `dom_Ep`; and two state-rewrite sources (issue #576), registered as the deck runs them and written at `es22.14`: `bak_<comp>` (the background advance's re-base of the state, on a deck whose background moves after load: `i_damp_wind 1`, a time-dependent lattice or the background column frames; one bracket around `stage_wind`/`stage_bak_frames` books the interior content each row received) and `filt_<comp>` (the grid-scale filters, the cleanse and the full-field scrub, through the filter bracket, at every `i_seam_budget`), both subtracted by `Rres_n<n>`; where the cleanse runs, `filt_Q` (`es22.14`, J, cumulative over the leg, issue #948) books the kinetic energy the conservative cleanse removed and returned as internal energy, so `filt_M`, `filt_E`, `filt_Mx` and `filt_My` read round-off and `filt_Ep` the potential energy the cleanse moves where the geopotential is not linear over its stencil.
The sixth component (issue #414) is the potential energy `rho*Phi_c`, the geopotential of the gravity law (`set_atmos.f bak_geopot()`; `g*z` at uniform gravity) at the cell-centre height of the grid class -- the same quantity the flux assembly's partner work differences across every face, so the booked potential energy is the one the energy row exchanges against: the energy row's gravitational work is the exact cell-local partner of the mass row's potential-energy flux, so `rho*E + rho*Phi` is the conserved total and every operator that books a mass tendency books `Phi_c` times it into its `Ep` channel.
Three sources carry no mass and so have an identically zero `Ep` column -- `topn`, `mcls` and `iono` -- which doubles as the reading of the channel; `chrl`, `chrz` and `spng` carry it.
The (E+PE) CLOSURE reads `d(dom_E + dom_Ep) = sum over sources of (<src>_E + <src>_Ep)` on a single-zone deck; a ZONED deck reads the same closure (issue #443), because the zone interface transfers a single-valued flux whose `(E+PE)` row telescopes across the face exactly — the energy correction `d(4) + s6 - Phi_c*d(5)` is what makes it — leaving only the recombination round-off of the issue #415 sixth row (`krylov_verify` test 17h leg (d), gated at 1e-13 relative) and the cleanse/scrub sinks of `i_seam_budget 2`, whose potential-energy share is not folded.
Sign convention is the signed contribution to the domain integral -- a sink is negative, a deposition positive -- which is deliberately NOT the positive-out convention of the ion-side export columns; the signed form is what makes the columns additive against the change in the domain integrals.
The cumulative columns are EXACT, not a quadrature: each operator books its volume-integrated tendency into a per-substage register and the register is folded with the same low-storage Runge-Kutta weights the state update applies.
Layout-invariant by construction (the same zero-fill one-owner fold as the volume means), so no det-sum flag is needed.
Recorded gaps: the full-grid `rhs0` path does not book its characteristic faces (those columns stay zero on that class); the accumulators are per-leg and are not persisted through a checkpoint (the ion-side `bflux`/`ssink` precedent), so a restart leg restarts them at zero.
At a characteristic **z** face the momentum columns carry the face pressure force rather than an export (the face normal has n3=1, so the acoustic families add instead of cancelling) and are correspondingly large; that force is balanced by gravity and the ground face, which this instrument does not book, so the `chrz_M*` columns are not a sink and do not close against the domain integrals on their own -- `chrz_M` and `chrz_E` are true exports and read normally.
The `mcls_M` column is identically zero by construction -- the closure does not touch row 5 -- which doubles as its engagement proof.

### 4.7 `history.out` seam-budget columns

Per interface `M` and component `N` (1-3 momentum, 4 total energy, 5 mass -- the `solution.f` order): `sgap_inst_n<N>_if<M>` (the instantaneous extensive seam gap = the fine side's child-summed extensive z-face flux minus the coarse side's own face flux), `sgap_int_n<N>_if<M>` (the same integrated with the RK weights the state update applied) and `sden_int_n<N>_if<M>` (the integrated L1 normalization); then `Sfil_n<N>` (the cleanse and grid-scale scrub sink, booked by this instrument at mode 2 only -- zero at mode 1), and `Sbnd_n<N>`, `Sspg_n<N>`, `Stau_n<N>`, `Smcl_n<N>`, `Sion_n<N>`, `M_n<N>` mirrored from the neutral-budget fold, and `Rres_n<N>`.
Sign convention is the neutral budget's: every column is the SIGNED contribution to the domain integral of its row, so the columns are additive against the change in the domain integrals.
**`Rres` is referenced to the LEG-START domain integral** (latched by `seam_dom0_latch` before the time loop, so before any operator has booked anything -- referencing it to the first history row instead would drop that window's change in the domain integral while keeping the operator columns that produced it, biasing every later residual by one full window), and **it is scoped**: only the MASS row (n=5) closes as an identity -- its tendency is pure flux divergence, the ion feedback carries no mass source, and the implicit diffusion solve owns momentum and energy only; rows 1-4 carry the un-booked gravitational and Coriolis body forces, so their residual is physical rather than an error, and row 4 (issue #443) additionally carries the interface's unbooked potential-energy conversion `SUM_t (Phi_c - Phi_t) F_t(5)` -- the mass crossing the face changing its potential-energy datum between each child's geopotential and the coarse cell's, which is no `sgap` column: the `(E+PE)` pair absorbs it through its `Ep` channel and the row-4 budget does not.
`Rres` books **no seam term** (issue #443) — a single-valued interface is an interior face of the domain integral, so there is no unbooked seam source to book (a leg written by a pre-#443 binary was scored with the term in; `seam_close.py --convention pre` re-adds it for such a file).
The mass row is an identity only outside the background-re-base classes: with `i_damp_wind 1` or `n_bframes>=2` live the conserved state is rewritten every step outside every booked column, and the run-level gate withholds there with the live key named.
Where the mass row IS an identity it closes at the accumulated round-off of the domain integral, which is ABOVE the seam's own contribution: the closure is a regression instrument and not a discriminating certificate of the carry, and the discriminating one is `krylov_verify` test 17h.
Bitwise decomposition-invariant by construction (zero-filled (global k, zone-local j) row-partial table, one owning rank per cell, fixed root fold).
Cumulative columns are **per-leg** like the neutral budget's; the instantaneous columns carry across a leg boundary unchanged.
The seam columns stay zero with no `k_interface` planes.
**What the gap is** (issues #425 and #428): the WHOLE diffusive flux of a `k_interface` z face is one number per fine child on both sides -- the normal stress, the conduction flux, the `-c13*qt` share, the normal-stress work and the mixed edge-average stresses with their work -- so the diffusive share of `sgap_*` is at the round-off of two summation groupings (`krylov_verify` test 17f leg (a) gates it there at 1e-13).
What these columns carry is the HYPERBOLIC gap: the two sides BUILD the advective face from their own rasters, and this is their difference.
The coarse side then ADOPTS the fine side's (issue #443), so the reported gap is exactly the correction applied and not a number that survives into the state — `zone_hflux.f zh_carry()` folds the children in the same order `seam_budget_hist()` does, so the instrument's column and the carry's correction are one number.
The prognostic turbulent kinetic energy of an `n_les=3` deck is not reported here (the instrument's rows are the five conserved components); its seam face is single-valued by the carry's seventh row (issue #407).
**Path coverage is complete** (issue #246): the super-time-stepped RKC pass — the fallback rung of the IMEX core's out-of-loop solve, taken at `i_imp_lie=1` and on a step demoted by a failed stage ladder (issue #325) — carries the RKC increment recurrence on its captured face fluxes; wherever the primary solve converges the diffusive interface coupling rides the implicit increment, which is conservative by construction (`krylov_verify` test 11), so there is no gap there rather than an uncaptured one.
Those RKC face-flux registers are armed on `i_dycore=1`, while the seam group itself stays armed by `i_seam_budget>=1`.
Diagnostic-only: solution outputs are byte-identical with it on or off.

### 4.8 `history.out` interface-carry columns

Per interface `M`: `zhfx_int_n<N>_if<M>` for `N` = 1..5 -- the SIGNED correction `zone_hflux.f zh_apply()` applied to the domain integral of row `N`, leg-cumulative and weighted exactly as the stage update weights the tendency it corrects (row 4 carrying the whole issue #415 combination `d(4) + s6 - Phi_c*d(5)`, which no `sgap` column carries) -- plus `zhfx_abs_n5_if<M>`, the cancellation-immune L1 magnitude of the mass row's correction, and `zhfx_den_n5_if<M>`, the L1 magnitude of the coarse role's own crossing mass flux, folded in `zone_hflux.f zh_accum()` FROM THE CAPTURE REGISTER and not from the correction, so `den > 0` beside `abs = 0` is a consistent reading of a face that carries flux and took no correction.
**There is no deck key and no census column**: the presence of the carry is the in-code invariant of invariant 11 above, and these columns are the magnitude, not the certificate -- a balanced interface reads an exact zero.
Bitwise decomposition-invariant by construction (zero-filled per-(interface, y) table, one owning rank per cell, one `mpi_reduce`, fixed serial root fold), so `i_imp_det_sum` orders nothing in it.
Cross-reads against the seam budget where that instrument is armed: `zhfx_den_n5_if<M>` is `sden_int_n5_if<M>` bit for bit and `zhfx_int_n5_if<M>` is `sgap_int_n5_if<M>` with the opposite sign up to the grouping of the two folds, which `seam_close.py` reports when both groups are present and `krylov_verify` test 17h leg (h) gates against the rung's own independent fold at exactly 0.0.
The prognostic turbulent kinetic energy of an `n_les=3` deck (issue #407) is carried at every interface as a seventh stage row (`zone_hflux.f zh_carry()`, so `rho*(E + e)` telescopes across it) but is reported by no column of this group.
On the patch forest the `_rl<k>` correction columns book the DEVIATION flux the carry moves -- at x faces the background share removed, and at z faces the kernel's flux, whose pressure word carries no background -- while `zhfx_den_n5_rl<k>` is the TOTAL crossing mass flux at every face: the receiver's captured mass row before its background share is subtracted, for the instrument alone (the carried word stays the deviation flux).

### 4.9 `history.out` companion-reference columns

`Ti*/Te*` are ion-band means of the companion-reference and live O+/electron temperatures — plain band means and electron-density-weighted (`*F*`, F-region-peak) means, each trajectory weighted by its OWN n_e; layout-invariant by construction (the TEC zero-fill fold).
`W_dev`/`Q_dev` are the booked-deviation integrals `ramp*(live - reference)` for drag work and heating, carried through the same (det-sum-aware) fold as the ion budget columns.
The discrimination observables for the companion's fidelity experiments (its pass cadence `n_iono_ref_adv`).
The companion's ions carry the quiet drift and parallel field (issues #522 and #523), the live statements on the field of the companion's own SOLVED quiet potential (`iono_drift_formers.f iono_ref_drift()`, `iono_ref_potential.f iono_ref_pot()`; the potential is the frame word `refc_phi`, the drift in no frame word), so on a quiet column under a background wind `W_dev`/`Q_dev` read the round-off of two equal trajectories and, through sunrise, the potential solve's own tolerance noise; a per-column solar geometry, `Nxwind > 1` or terrain below the fade carry a quiet dynamo field that the solved quiet potential carries too; the AMR battery rows `qnullz2t4` and `qnullts8f` gate the ratios on the admitted non-AMR classes (records `qnull=`, `qnull_q0=`) and require a nonzero record and the companion's seed line; a class is a liveness reading until a `qnull_new=refuse` control reads ten times the bar, which no existing word does on these classes (#989).
The quiet state is the background's neutrals, so an evolving column books the live neutrals' response to it, and an open lateral ion face's sponge relaxes the live plasma toward the companion, the reference pass running without it (row `qnullox4` on an open x, gated at the quiet-null bar); on a vehicle with a developing wave field `W_dev` mixes the booked drag on that field with the companion's remainder.
The temperature means are registered on every deck that advances the companion (`iono_refc_adv`: every two-way deck and every deck that arms the ion sponge, one-way included) and `W_dev`/`Q_dev` on every two-way deck (`iono_refc_book`), from the first record and on no other deck class; they read exactly zero on records taken before the companion is seeded.

### 4.10 `history.out` transport-CFL argmax columns

`icfl_rate` = the largest per-cell transport rate, the stability limit of the substep's split operators with the mass update's chemistry (issue #488; `ionospheric_dynamics.f iono_cfl_crow()`: the exact inverse of the sufficient condition on the largest own acoustic and diffusive terms and one electron term summed by density fraction, plus the advective term, with the ion-ion guard, along the field-aligned spacing `1/l = |bx|/dx + |bz|/dz (+|by|/dy)`), evaluated at the record's state; `icfl_dt` = `min(cfl_iono/icfl_rate, dt_iono_max)`, the substep's cap (a neutral step's substeps are the fewest equal parts of at most the cap that cover it, issue #488); `icfl_i`/`icfl_k` the argmax cell; `icfl_isp` the species slot of the binding pairing's own term there (the ion species setting the largest own term on that pairing's branch, `nisp` where no species lies on that branch and the electron term alone binds, the lower slot of the pair for the guard); `icfl_dir` the direction with the largest share of `1/l` (1=x/2=z/3=y); `icfl_snd` the wave term's share of the rate (the advective term carries the rest; 1 for the guard); `icfl_br` (integer, after `nierr` and before any per-level column) the binding pairing of the rule's own and electron terms: 1 both acoustic, 2 own diffusive with electron acoustic, 3 own acoustic with electron diffusive, 4 both diffusive, 5 the ion-ion guard.
GEMINI's per-species, per-direction sound-speed rule is bit 1 of the verify-only mask `iono_step_ref`; `Te_max`/`v23_max` region maxima; `nkry` = Krylov iterations of this step's potential solve; `nierr` = run-total count of potential solves that ended without convergence (`ierr` 1, the `ipot_itmax` cap, or `ierr` 2, a non-finite recurrence), leg-scoped and not persisted across a restart.
The two names replace `pic`/`nierr3`/`nierr12` (issue #386): with the Hall operator inside the one Krylov space there is no outer loop to count and no separate inner-cap class.
A non-finite ion state is reported as a stdout WARNING line, not as a row banner.
Under the forest-resident plasma (`i_amr=1`, issue #459) the record is merged over the leaves of the ion set, the argmax indices name the BASE cell of the limiting leaf cell (a tie of the rate goes to the first window in ascending gid order within a rank, then to the lowest rank by MPI `MAXLOC`, the lowest gid under the contiguous partition; no level component, so the argmax columns are report-class on ties; `icfl_rate`, `Te_max` and `v23_max` are leaf-resolution maxima), and `icfl_rate_l<l>` follow `nierr`, one per level `0..amr_max_level` (the largest rate over that level's leaves, 0.0 at a level with none; `icfl_rate_l0` equals `icfl_rate` bitwise at level 0), then two integer counts per record: `iono_nsub`, the ion transport substeps taken over the ion steps since the previous record (each substep once, however many attempts it took), and `iono_uret`, the substep attempts the transport positivity retry discarded and redid since the previous record (the per-record increment of the run total of the `iono_step transport positivity retries` line); a forest run's header is the slab run's header plus these columns at its tail, so forest/slab comparisons read the COMMON columns.
On a REFINED forest alone (`amr_max_level > 0`, issue #461) two more columns follow `iono_uret`: `icfx_app`, the coarse-fine flux handoff's applied mismatch (the sum of |F_applied - F| over the sum of |F| of every rebuilt coarse end-cell channel, F the fine side's restricted face flux: 0.0 by construction, leaving 0.0 only through a non-finite flux -- the failable checks of the handoff are the conservation rung of `ionforest_verify` and the armed transport gap `ibg_tgap_*`) and `icfx_exp`, the mismatch the handoff removes (the sum of |phi_own - F| over the same denominator: the coarse side's own flux against the fine side's), both leg-cumulative, 0.0 while no coarse-fine face carried a flux, kept per leaf and face (each face's sum in the one donor order of its plan entries), summed over a leaf's faces in a fixed order and folded by the segmented ordered plan of tag 703, so each is the same word at every rank count wherever the two fine donors of every coarse face share a rank (a cut between the two donors of a coarse x face, which both partitions admit because the donors are not gid-adjacent, sums OWN and DEN in the engine's apply order and makes them depend on the layout at round-off; no solution word is affected; issue #466); a level-0 forest header carries neither, and a restart comparison of a refined deck excludes them by name with the `ibg_*` columns and `nierr`.

### 4.11 `history.out` ion conservation instrument columns

The seventeen `ibg_*` columns (issue #460, `iono_budget.f`), after the ion group and the forest-only transport columns, at `es22.14`: `ibg_N ibg_M ibg_E` the integrals at the record over the leaves of the ion set (rows from the band row minus one upward, the ion module's cell measure) of the ion number, the ion momentum along b and the thermal energy of every species, electrons included; the leg-cumulative channels `ibg_exp_N/M/E` (the export through the domain-top face, captured in the z sweep of the top windows), `ibg_tgap_N/M/E` (the transport gap: the sweeps' change plus that export), `ibg_src_N/M/E` (the change from the accepted transport to the substep end alone: the recovery, viscosity, compression, stiff sources, band-floor clamp, floor lock and floors), `ibg_cnd_E` (the thermal-energy change of the heat conduction on the leaves, issue #475, booked by the two idle-mode brackets around it) and `ibg_rgap_N/M/E` (the regrid gap of a refined forest, issue #461: the integrals of the new leaf set after a regrid event less those of the old set before it, booked by a collective pair of brackets around the whole event, exactly zero on an event that changes no leaf and round-off wherever the refinement stays at or above the band row -- a regrid of the leaf that holds the base row below the band row books that row's clamp content, the integral starting one fine row higher above level 0; zero on a level-0 forest);
and `ibg_chg`, the charge telltale (the sum over the leaves of the ion set of each leaf's largest |integral of the electron density less the ion sum| since the previous record, sampled before the transport of every substep attempt -- the state every writer outside the advance left, a restart read and the entry included --, at the arm and, on a refined forest, at both brackets of every regrid event -- the state the regrid finds and each new set leaf's transferred state; nonnegative, zero while every such writer leaves the plasma quasineutral).
INVARIANTS: `ibg_tgap_*` is zero to round-off with the sources on (x periodic, zero velocity at the band-bottom face while the band floor is above the domain bottom; the instrument is refused at the arm where the band reaches it, `k_iono_beg = 2`); a change made outside every bracket is booked into no channel, so the residual of the change of each integral between two records against `-exp + tgap + src (+ cnd) + rgap` is a telltale of a write to the leaves outside the brackets (round-off while there is none; the AMR battery's `IBG-ALERT` above 1e-12 of the integral, a report and never a stop); the tables are rank-local per leaf and reduced ONLY at the records (and, on a refined forest, at both brackets of every regrid event: the first by the old plan, the second after it re-keys the tables to the new ownership and rebuilds the plan) by the segmented ordered plan of tag 702, so every column is the same word at every rank count; arming the instrument leaves every frame and every other column byte-identical (the armed header is the unarmed one plus exactly these columns at its tail); the cumulative columns start at zero on every leg, so a restart comparison excludes them by name.

### 4.12 `ipot_cap.out`

The trailing disposition token (appended, issue #264) records the monotone-safe exit's action: `kpt` = the capped iterate improved on its warm start and was kept; `rst` = the wandered iterate was not strictly better and the warm-start entry iterate was returned to the driver instead.
On an `rst` row the `eta` and `argmax|r|` columns describe the DISCARDED exit iterate (the failure diagnostic); the returned iterate's residual is printed, with the discarded one, in the located stdout line every restored exit emits.
`eta` is the certified backward error of the exit iterate, always evaluated on the TRUE residual of the full operator, and the PERPENDICULAR-SCALED one (issue #526), `|r|/(|s| + |W_perp phi|)` (the exit test's own statement).
A cap exit of the companion reference's solve (issue #523, inside the solver's auxiliary bracket `ion_potential.f ipot_aux_begin()`) appends the token ` ref` after the disposition token; a live record is unchanged, so a parser that splits on blanks reads one more field on a reference record.
Argmax index semantics follow the `icfl_i`/`icfl_k` columns of `history.out`: `i` is global in x but ZONE-local on the owning rank on a zoned deck (the composite solve carries each zone at its own transverse raster, issue #256), `k` is a global z index.
**A run with zero cap exits never creates the file**, so nominal runs stay byte-identical; a fresh leg replaces any stale copy, a restart leg appends.
No deck key arms it.
Gate semantics: `cmp_dirs` counts a file present on only one side as `skipped`, never `bad`, so a sidecar absent from one arm cannot fail a byte gate; when BOTH arms wrote cap records the rows byte-compare like any payload.
The located `WARNING: ipot: the potential solve exited at the ipot_itmax cap ...` stdout note is the rate-limited companion (first 8 exits, then every 50th, always the first of a new streak) and carries an explicit `RESIDUAL NOT FINITE` flag.

### 4.13 `amr_track.out`

Regrid telemetry, one row per regrid: `nt nblk_old nblk_new ntag_r ntag_c frac_cap t_tag t_adapt t_xfer crc npmax npmin nmigr imb nionr cov0 ncreat nrel` (block counts before/after, refine/coarsen tag counts, cap fraction, tag/adapt/transfer wall times, forest CRC, then the issue #339 load block of the INSTALLED partition: max and min patches per rank, the number of patches whose owner changed at this regrid — zero on a check that adapted nothing — and that partition's imbalance; then `nionr`, the refine votes the `amr_ind=4` ion vote alone produced on this check, summed over the world — zero unless the vote is armed; then `cov0`, the refined fraction of the level-0 tiling after this regrid — the base-block area carried by leaves above level 0, each level-l leaf counting 4^-l of a base block, over the nbx0*nbz0 base blocks; the forest banner prints the same number at load, issue #353; on a zoned forest the deck tiling's fraction above the deck, blind to a (2,1) refinement of a coarsened zone by its definition).
The load block is a deterministic function of the deck, the forest and the rank count, so `cmp_amrtrk` compares it like the other structure columns.
Opens through `hist_open` like every other history stream (§2.2), so a restart leg prunes and appends instead of truncating the file.; then the churn columns `ncreat`/`nrel` (issue #360): the patches the adapt created and released on this check after the dilation, the balance and the family veto (created = the family's children per refinement + 1 per coarsening, released = 1 per refinement + the family's children per coarsening, the children counted by the arity of the family's step -- 4 at a bisection, 2 at a (2,1) step of a zoned forest -- under the in-code identity nblk_new - nblk_old = ncreat - nrel), both zero on a check that adapted nothing; with the forest-resident plasma armed (`i_ionosphere >= 1`, issue #462) six more, `nbmax nbmean wmil jobj nvetoi ncapi`: the largest and the mean count of ion-set leaves per rank of the two-currency partition in force, its ion-leaf weight in thousandths and its objective J (the installed values on every row, the early exits included), and this check's world counts of the families the ion release hold kept fine (those still held after the quiet gate: families whose parent's vote on the family's words exceeds `amr_hfac_ion*amr_ion_ahi`, issue #464; the root prints each such check as `AMR ion release-veto: nt=..., held N coarsen-ready families fine (parent ln n_e vote > 0.5000 x amr_ion_ahi = ...)`; 0 on every row under `i_amr_ion_hold 0`) and of the ion-only refine votes the ion level cap refused -- every one deterministic, so a restart leg of a stated weight appends rows byte-identical to the straight run's but for the wall times 7-9; the header, written after the arm, names the columns of the run that wrote it (a restart leg appending to a file whose last header differs writes its own, so the file holds one header per segment, `history_io.f hist_header()`, issue #887);
then the armed groups, in the order the program writes them (`amr_driver.f amr_regrid()`): `itop_tag itop_blk` (the column-top completion's tags and blocked leaves, where the `amr_ind=4` ion vote is armed, `iono_bx` is nonzero and the completion is kept), `cotag_n shd_ion shd_neu` (the co-tag pass, the ion group live on the lattice, issue #601) and `dw_rgx` (two way on the lattice, the re-deposit meter of the exchange work); after them, on a forest with zones (issue #347) one column per zone follows, `zcov<L>` for L = 0..n, zone L's refined fraction of its host tiling (the area of its leaves deeper than its static depth over its area, `amr_forest.f forest_cov0()`); every row ends with `cap_hit` (issue #887), the world count of the leaf cells whose raw indicator exceeds `amr_ahi` at the check (`amr_adapt.f amr_dyn_tags()`, before the window, the sponge veto and the level cap), the denominator of `frac_cap` (which reads 1 both where no cell exceeds `amr_ahi` and where every such cell lies at `amr_max_level`, so it is read only where `cap_hit` > 0; a row with `cap_hit` 0 can still carry refine tags from the smoothed measure, the ion vote, the co-tags and the column-top completion); readers find it by its header name
