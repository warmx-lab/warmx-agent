# WARM-X Executables

Catalog of the WARM-X binaries and helper programs: what each does, which input
file(s) it reads, and what it writes. Single source of truth for the binary
catalog — stage skills and the glossary link here rather than restate it.

Related references:
- Input parameters: [warmx.inp](warmx-inp-parameters.md), [mesh inputs](mesh-inp-parameters.md)
- Artifact handoff chain + invariants: [file-flow-and-invariants.md](file-flow-and-invariants.md)
- End-to-end example: [Packet2 worked example](../../examples/Packet2/README.md#worked-example-the-case-workflow)

Contents: [Building these](#building-these); [Per-program usage](#per-program-usage); [Solver and grid generation](#solver-and-grid-generation) (notes on `warmx` and `grid_generation`); [Post-processing](#post-processing) ([`convert_filt` options](#convert_filt-options), [`vel2slice` modes](#vel2slice-modes)); [Verification / test programs](#verification--test-programs) ([`iono_verify` per-closure rung coverage](#iono_verify-per-closure-rung-coverage)); [Assimilation tools](#assimilation-tools).

## Building these

All executables are built with `make <name>` from `src/`
(run `configure` first). For example:

```
make warmx
make grid_generation
```

The post-processing converters are **not prebuilt** and are **not** symlinked into a
run dir by the grid stage (only `grid_generation` + `warmx` are) — build them once and add
`src` to `PATH`. They link the solver's modules/objects, and `vel2slice`
is MPI, so build with the project MPI toolchain (gcc 13.2.0 + openmpi 5.0.2):

```
# on a cluster, load the build toolchain first (the site profile names the modules)
cd src ; make vel2slice convert_filt
export PATH=<repo>/src:$PATH        # then run them from a run dir
```

See the [build](../../stages/build/SKILL.md) skill for the full configure + make procedure.

## Per-program usage

There is no `man/` directory in the repository and no program installs a
Unix man page. Each program's own usage text — printed by
`vel2slice`/`convert_filt` when an unrecognized flag is
passed, and by `convert_filt` when run with no arguments — plus the tables
below are the usage reference; the file header comment at the top of each
program's main file `<program>.f` (its directory: `src/FILES.md`, *Programs*)
documents the inputs, outputs and options in full. Do NOT probe usage by
running a program with no arguments: `convert_filt`
drops into an interactive prompt (an EOF error with stdin
closed), `vel2slice` needs a valid deck under `mpirun` before it reports
its frame-selection modes, and `grid_generation` simply executes
and overwrites `grid.dat`.

## Solver and grid generation

| Executable | Type | Reads | Writes | Purpose |
|---|---|---|---|---|
| `warmx` | MPI | `warmx.inp` + `grid.dat` + `background.neutral` (every run that builds a background) [+ `background.iono`] | the history table `history.out` (one step-indexed row per history record; every per-record scalar diagnostic is a NAMED column), `cpu_time.out` (per-rank CPU time; the slab and the zone engine only, the patch engine ending with `AMR run complete.` and writing none), diagnostics `dims.out` / `params.out` / `gw_params.out`, the column it built `column.out` (a column file; one row per ladder row, `z rho p T theta N^2 g R gamma u v`), filter stats `filt.dat`, VTK products `slc_<tag>_n<step>.vtu` [+ `sub<NN>_n<step>.vtu`, `slc_vol_n<step>.vtu`] with `<tag>.vtu.series` / `<tag>.pvd` ledgers (`<tag>`=`slc_xy01`/`slc_xz01`/`slc_yz01`; a 2-D `Ny=1` run uses only `slc_xz01`), and checkpoint frames `vel.<ext>` + `header.<ext>` — one PAIR per frame for every run class, the header written last as the commit record. The "Run time" summary line goes to stdout. | The compressible Navier-Stokes atmospheric solver. Launch with `mpirun -np N warmx`. |
| `grid_generation` | serial | `grid.inp` [+ the elevation tiles under its `data_path`, and `waypoints.inp` when present, under `i_grid 2, i_topo 1`] | `grid.dat`, `x_points.out` / `y_points.out` / `z_points.out`, `grid_params.out` (the parameter echo, never `params.out`), `waypoints.out` from a `waypoints.inp`, after `grid.dat` (+ with `-v` only: `grid_xy.vtk` / `grid_xz.vtk` / `grid_yz.vtk`, under `i_grid 2` `surface.vtk` and `outline.vtk`, under `i_topo 1` `geo_surf.vtk` and `geo_lat_lon.vtk`) | Generate the mesh of one deck. `grid.dat` holds the node vectors `xg(1:Nx+1)`, `yg(1:Ny+1)`, `zg(1:Nz+1)` in double-precision binary; under `i_grid 2` the lower boundary `z_b(Nx+1,Ny+1)` follows, from an elevation data set (`i_topo 1`, the default) or a Gaussian hill (`i_topo 2`). Any `grid.dat` is deleted once the command line is read, so a refused deck leaves none (an unreadable `waypoints.inp` line stops it, status 1, after `grid.dat` is written). Every `grid.dat` opens with its header record, which the solver requires: the 239-byte generation-2 record on a data-set mesh, the 643-byte generation-3 record (the frame record) on a shell mesh (`i_coord 1`), the 159-byte generation-1 record with `n_fit 0` on a box or Gaussian mesh. A generation-2 mesh is REFUSED by every pre-#314 binary at its grid size check (`Grid file is not of correct size`): a milestone A/B against such a binary stages for both arms an archived mesh it reads. Keys: [mesh inputs](mesh-inp-parameters.md); see the grid_generation notes below. |
| `estimate_mem` | serial | `warmx.inp` (via `-i`; a bare positional deck is ignored) + processor count on stdin [+ `background.neutral` when staged (its form selects the estimate; with none it prints the column estimate and the lattice estimate beside it, and a malformed file stops it), `background.iono` when the deck class requires it; `grid.dat` on any `i_ionosphere >= 1` deck — for the ion-band cost model when it is armed (`i_pencil_ion 1` on an ionosphere deck, zoned or unzoned) and for the band bottom the ion memory model needs (issue #176); it is read tolerantly and skipped silently when absent; `header.<ext>` of `nt_restart` on a restart deck that arms the partition without stating `w_pencil_ion`, for the issue #332 calibration record, read tolerantly the same way] | `dims_estimate.out` + the same table on stdout | Pre-run per-core memory estimate for a deck at a given rank count: `echo <np> \| estimate_mem -i warmx.inp`. Reproduces the solver's own layout — the same partitioner (`set_pencil_dims`, including the exact ion-band cost-model partitioner of issues #150/#276), the same per-rank ranges (`set_proc_ranges`) and the same sizing arithmetic (`mem_size`, the routine `allocate_arrays` allocates from) — then scans EVERY rank, reports the peak one with its zone and extents plus a per-zone `nzp`/GB histogram and the partitioner posture, and finally allocates that rank for real, so the printed figure is a production allocation validated against the sizing model (issue #153). It refuses a pinned `n_pencil_y` that does not divide the rank count (`set_range`'s product test). An `i_amr >= 1` deck is sized like every other deck (issue #342) — the same per-rank scan, the same peak slab rank, and the analytic ion block on that slab, because the forest's base arrays and its ion module are allocated on each rank's own pencil slab there too — with an advisory naming what a forest deck still leaves unpriced: the patch pools (the per-patch fields, registers and geometry of the leaves a rank owns), the replicated forest metadata, the ghost and bridge exchange buffers, and the per-patch ion deliveries. Those are a material part of a forest run's footprint, so the printed figure is a FLOOR there, and the note points at the run's own measured `memory high-water mark (VmHWM): max/min/mean GB` line (end of the run log, and the `prof.out` header at `i_prof 1`) as the bound. The band weight of that partitioner is resolved from a run's own calibration record when the deck omits `w_pencil_ion` (issue #332), and this program runs the SOLVER'S OWN pre-read of that record (the step-3b header read of `doc/source/developer/parameters.rst`), so a restart leg is sized on the layout it will actually run and the posture block names the weight source it resolved. On a fresh deck, or where the header carries no usable record, it sizes the fallback layout and says so. The deck-only mirrors — `check_decomp.py zones` and `validate_deck.py` — read no run artifact and therefore always preview the fallback layout; pass them the weight off the run's own layout echo (`--w-pencil-ion`, or `--from-echo`) to preview a calibrated chain's layout. Counts the state/metric/background arrays, the lazily-allocated IMEX registers, the issue #202/#203 budget-instrument registers and the record frames of a column `background.neutral` that states `#records` (`background_frames.f bak_frames_read()`) (accounting-only `m_lazy` terms, issue #279); the lattice estimate printed with no `background.neutral` staged excludes the arrays the file dimensions and says so in a NOTE (issue #33) — stage the file for the full figure (the interp work buffer can dominate). The parity target is the `mem GB` column of `dims.out`, not RSS. The ionosphere is carried as an ANALYTIC block (`mem_size_ion`; issue #176): the ion state, the frozen neutrals, the electrodynamics buffers, the exchange/column/line workspaces and the potential solve are transcribed from their allocation sites rather than measured (`iono_init`/`ipot_alloc` never run in this program), and the report says so in an `ANALYTIC` note; when `grid.dat` cannot be read the band-depth terms are dropped and a second note names that. Still EXCLUDED, to be bounded empirically (max RSS of a short run): the zoned tilted-conduction (`iono_cond_yzt`) cascade workspaces and their odd-even folds, the `iono_zcond` saved workspaces, the zone-coupling tables and their `zf_*` interface flux buffers, the `iono_cp*` chemistry scratch, the `i_iono_wprof` profile table, the photoionization host transient, the root-only banded factor (`i_ipot_precon=2`) and the AMR ion hosting (the forest's own per-patch deliveries, not the slab-hosted ion module the analytic block does price). The model is validated by the solver's own end-of-run `ION_MEM` line, which compares these modelled words against the measured live allocations. **Build it from the same generation as the mesh it reads** (issue #314): a pre-#314 `estimate_mem` does not refuse a generation-2 `grid.dat`, it MISREADS one — its `iono_band_kbeg` pre-read took a literal 159-byte offset and its size test passes on a longer file, so the band bottom it reports is wrong without any diagnostic. The current program probes the record, so it reads both generations. |

### warmx notes
- Inputs (`warmx.inp`, or the deck a `warmx*` program names positionally), the `Nx/Ny/Nz` dims-match,
  `grid.dat`-must-exist-first, and the rank rule (`run/scripts/launch_check.py`: a count above the
  z slab's `Nz` planes, below the zone count or not equal to `n_pencil_y` x
  `n_pencil_z` stops the run; a non-divisor of `Nz` runs load-imbalanced) are
  cross-cutting invariants — see [file-flow-and-invariants.md §3](file-flow-and-invariants.md#3-invariants-must-hold).
- Output cadence is controlled by `n_skip_h` (history), `n_skip_slc` /
  `t_skip_slc` (VTK products), `n_skip_s` / `t_skip_s` (the subvolume boxes),
  and `n_skip_v` / `t_skip_v` (checkpoint frames) in `warmx.inp`.
- `background.neutral` is read by every run that builds a background, its form the
  run's class (specification: `skill/stages/assimilation/reference/background-neutral.md`;
  building one: the [assimilation](../../stages/assimilation/SKILL.md) skill); a run
  that builds one and finds no file stops naming it.

### grid_generation notes

Under `i_grid 2, i_topo 1`, `grid.inp` carries an `R_earth` key (default `6367449.0` m, the
WGS84 rectifying-sphere radius every WARM-X terrain mesh was draped with before the key
existed): the Earth radius of the degree-to-distance (plate-carrée) map the terrain is
draped with. The two decks are one authority and the MESH deck's value is the
authoritative one — it is the sphere the terrain was cut from — so give the solver deck
that same `R_earth`, and the run's own geographic mappings (solar zenith angle, Coriolis
sphericity, wind sampling, and the ionosphere's grazing-incidence geometry) use the same
sphere. The program echoes the radius it drapes with beside the corner georeference,
records it in `grid_params.out`, and writes it INTO the mesh (issue #314): the
**generation-2** header record (the historical 159-byte two-line form verbatim plus one
80-byte third line `# R_earth= <f16.6>`, newline at byte 239). The solver compares that
radius with its deck's to 1e-6 m, refuses a deck that disagrees, and ADOPTS the header
value when the deck omits the key — before the parameter checks run, so the mesh's
georeference also satisfies the `i_coriolis` and `i_iono_sza` presence requirements
(issues #295, #299, #314). The program announces which record it wrote
(`grid.dat header: generation 2 (239 bytes; carries R_earth)` or
`grid.dat header: generation 1 (159 bytes; no georeference, n_fit 0)`).

| Flag | Effect |
|---|---|
| `-v` | Also write the previews: `grid_xy.vtk` / `grid_xz.vtk` / `grid_yz.vtk` showing the grid in each plane (the xy plane at the top-most mesh node `z(Nz)`, one node below the domain top), on a terrain mesh `surface.vtk` and `outline.vtk`, and under `i_topo 1` `geo_surf.vtk` and `geo_lat_lon.vtk`. |
| `-o` | Treat any missing NASADEM or SRTM tile as ocean (elevation 0, then blended by the edge taper like any other node). Only use once you are sure all missing tiles are truly ocean. Elevation data set only. |
| `-f` | Admit higher-order interpolation (`n_fit` 2, 3) for the NASADEM and SRTM data sets (`i_dat_type` 1 and -1). Only needed when the warmx horizontal mesh spacing is finer than the ~30 m sampling; carries significant CPU/memory overhead. Elevation data set only. |
| `-g` | Build a full `geo_surf.vtk` with all tiles in the lat-lon square (otherwise the boundaries are stair-stepped from a minimal tile set). Needs `-v`: refused without it. Elevation data set only. |

## Post-processing

Build these from the run directory (they read `warmx.inp`/`grid.dat` from `.`).
`vel2slice` is an **MPI** program: it must be launched
with `mpirun -np N` at a rank count that satisfies the same decomposition rules
as the solver run (it mirrors the production restart path).
`convert_filt` is **serial**. `vel2slice`, `estimate_mem` and `convert_filt` step nothing
(`input_processing.f prog_steps_none()`, by the prefix of the program's file name, so a copy
keeps its program's name as its prefix: `vel2slice.<sha>`): a deck key that names no parameter
is stated in one NOTE and not read, and a frame of another frame form is read with one NOTE,
what the program forms beside the frame's state (the background among them) being its own;
every other refusal of the header reader applies to them as to the solver.

| Executable | Type | Reads | Writes | Purpose |
|---|---|---|---|---|
| `vel2slice` | MPI | one or more checkpoint FRAMES `header.<ext>` + `vel.<ext>` (+ `grid.dat` / `warmx.inp`) — the ion state, the `iondiag` diagnostic and the patch forest are SECTIONS of the same frame, so nothing else has to be staged beside the pair | the same VTK products the run writes: `slc_<tag>_n<step>.vtu` block mosaics [+ `sub<NN>_n<step>.vtu`, `slc_vol_n<step>.vtu`] + `<tag>.vtu.series` / `<tag>.pvd` ledgers | Offline regeneration of the product stream from checkpoint frames, for every mesh class (single-zone, zoned, patch AMR). Frames convert in ascending step order through the production restart sequence (per frame: `get_background` at that frame's time -> `ckpt_read_header` -> `bak_frames_interp` -> `ckpt_read_u` -> `recover_pt` -> `iono_init` -> `update_vis` -> product render), and the render path is the same `block_vtk` renderer the solver uses, so offline bytes match the online stream. See [vel2slice modes](#vel2slice-modes). |
| `convert_filt` | serial | `filt.dat` (+ `warmx.inp`); a version-2 or version-1 record of an earlier program, the version-1 record `filt.dat` or `filt_<z>.dat` per zone on a zoned (`k_interface`) deck | versions 4 and 3 (the conservative scrub of issue #970 and the conservative cleanse of issue #948, one layout): `filt_v4.out` or `filt_v3.out` (time, step, per filter the armed flag, the steps run and per level the sweep count, the per-cell dose range and x~), `filt_book.out` (time, step, per filter the books: the sweeps formed, the operator's net and gross per quantity Mx My Mz E M Ep, the heat Q, Q- and its sweeps) and `filt_chi_x.out`, `filt_chi_y.out`, `filt_chi_z.out` (the mean shared chi and each component's own mean chi; with `-a` the shares at chi = 1 and each component's exceed share); version 2: `filt_v2.out` (time, step, per filter the armed flag, the steps run and per level the sweep count and per-cell dose range) and `filt_chi_<d>.out` (the cleanse detector's mean chi per component, with `-a` the share at chi = 1); version 1: the controller's statistics as before (`filt_wt`, `filt_ex`, `filt_xs` per direction, one `_<z>`-suffixed set per zone on a zoned deck) | Convert the binary filter record to readable form; refuses a version-2, version-3 or version-4 file holding a record of another length than its head states, naming the record. It runs at `num_procs=1` and never calls `set_range`, so the deck check's rank-per-zone rule does not apply to it: `check_inputs` exempts the `convert_filt` command name (issue #209, the issue #189 prefix-match discipline, so a milestone snapshot `convert_filt.<sha>` keeps the exemption); a deck key that names no parameter draws one NOTE and is not read. |

PDFs and field statistics are computed with the postprocess stage's Python
tools (`vtk_pdf.py`, `vtk_stats.py`), and the configuration-aware diagnostic
families with `warmx_diag.py`, and the frames' spatial, pooled temporal and
wavenumber-frequency spectra with `compute_psd.py --mode spatial|temporal|kw`
(`--pool columns|mean|point`, `--stations`; a frame spectrum needs 24 frames at one
cadence and states its frequencies as apparent) — no Fortran build needed. Mesh
inspection uses the grid stage's `plot_grid.py`.
The browser run report is the report stage's Python tool `warmx_report.py`
(`build <run_dir>`, `check <bundle>`, `serve <bundle|report file>`; the interpreter
`WARMX_REPORT_PYTHON` of the site file): it reads the ledgers, the `.vtu` products, `history.out` and the
side files, writes only `<run_dir>/report/` (or `--out`), the complete report
file `<case>_report.html` among its files, and runs from the
chain's collect job ([report](../../stages/report/SKILL.md)).
See the [postprocess](../../stages/postprocess/SKILL.md) skill for the ParaView workflow.

### convert_filt options

```
convert_filt [-a] [-r n_start n_end] [-s n_skip]
Recommended:  convert_filt -s 10
```

| Flag | Meaning |
|---|---|
| `-a` / `--all` | Output all statistics. |
| `-r n_start n_end` / `--range` | Restrict to a time-step range. |
| `-s n_skip` / `--skip` | Apply a skip factor (in time steps). Generally recommended. |

If no arguments are given, the program prompts.

**Filter diagnostics (reading `filt.dat`).** The world root writes one `filt.dat` per run at the
history cadence, whether or not a filter is armed (the armed flag is a word of each record). A
largest per-cell dose near or above 1 (more than one sweep per step) marks a step long against the
cells' own rates; the census at the end of the run log states the same per run, and a count above
64 stops the run with a located message ([filter.rst](../../../doc/source/user/filter.rst)). A
shared detector whose mean chi stays near 1 in a pass marks grid-scale content the cleanse is
removing at its full rate on every record, not a start-up transient; a component whose exceed share
is large is damped by another component's detector. The books read the cleanse's conservation
(net over gross at round-off for Mx My Mz E M), the potential energy it moves (Ep) and its heat (Q,
Q-). Python tools read every version through
`skill/stages/postprocess/scripts/filt_record.py` (`run_files`, `read`, `summary`, `v1_arrays`,
`v2_arrays`, `v3_arrays`), which lists a run's files in leg order: a restart's kept `filt.dat.leg<nt>[.<k>]`,
an earlier program's `filt_<z>.dat.leg<nt>` and `filt_<z>.dat`, then `filt.dat`.

### vel2slice modes

Regenerate the slice stream offline; the deck is passed with `-i` (like every
non-`warmx` binary a bare positional filename is ignored, falling back to
`./warmx.inp`). Exactly one frame-selection mode:

```
mpirun -np N ./vel2slice -i deck ( -nt N | -ext XXXXXX | -nt0 A -nt1 B [-dnt D] | -all ) [--fresh] [--no-iono]
```

| Flag | Meaning |
|---|---|
| `-nt N` | Convert the single frame at step `N`. |
| `-ext XXXXXX` | Convert the single frame with checkpoint extension string `XXXXXX` (the extension is probed, so a typo is named here instead of failing in the header read). |
| `-nt0 A -nt1 B [-dnt D]` | Convert the frame range `A..B` (optional stride `D`); the frame list is capped at 10000 entries per invocation, with a warning when the range holds more. Each step in the range costs a root-side existence probe, so keep ranges tight (or use `-dnt`). |
| `-all` | Convert every checkpoint FRAME found — the scan lists `header.<ext>`, the frame's commit record, so a torn `vel.<ext>` with no header is skipped by construction. |
| `--fresh` | Delete the product ledgers (`slc_*.vtu.series`, `slc_*.pvd`, `sub<NN>.vtu.series`, `sub<NN>.pvd`, `slc_vol.vtu.series`, `slc_vol.pvd`) first; the prune-on-append heals overlaps anyway. |
| `--no-iono` | Force `i_ionosphere=0` (neutral slices only). |

- **Ionosphere slice fields** (`i_ionosphere>=1`, without `--no-iono`): the ion
  state is loaded per frame from the frame's own `ion` SECTION (§2.1 of
  [file-flow-and-invariants.md](file-flow-and-invariants.md)), so codes **21
  (`ne`), 22 (`Te`), 23 (`Ti`) and 26 (`Phi`) reproduce the online values
  exactly**. Codes **24/25/29 (`vi_x`, `vi_z`, `vi_y`) and 27/28 (`sigP`,
  `sigH`)** are step-computed and come from the frame's `iondiag` section, which
  a writing leg emits only at `i_iono_ckpt_diag=1`: with that section present all
  nine ion codes reproduce the online stream exactly; without it the historical
  partial reconstruction applies — 24/25/29 carry only the field-aligned part the
  ion state holds and 27/28 come out zero (deterministically: the drift slots and
  the conductivity planes are re-zeroed every frame) — and a run-level advisory
  states which codes are exact. A frame with **no `ion` section at all** is
  refused, naming the extension; pass `--no-iono` for neutral fields only. The
  load runs only when the effective field list actually asks for an ion code, so
  a neutral-only `slc_field` list on an ionosphere deck needs no ion section.
- `--no-iono` also **drops codes 21-29 from an explicit `slc_field` list**, with
  a root note; a list left empty falls back to the registry default set. (The
  deck-level refusal of ion codes at `i_ionosphere=0` runs inside `input_p`,
  before the flag is forced, so without this strip the codes stayed in the list
  and were written as zeros — both committed ionosphere examples use an
  explicit list.)
- **Time-varying background**: multi-frame conversion is supported, including
  `Ntwind>1` wind frames and the wind ramp (`i_damp_wind 1`). The background
  is rebuilt at each frame's own model time (`get_background` re-reads
  `header.EXT` for the time), which reproduces the online value through the
  pure-form restart seed (issues #157/#183) — the identity a restart leg
  already relies on; frame 1 keeps the pre-loop build, so single-frame
  conversions are unchanged. Background column frames (`n_bframes>1`) are
  moved to the frame time by `bak_frames_interp` at the online restart
  position.
- **Eddy-coefficient fields** (codes 31/32/33, written whenever a closure
  `n_les/=0`, the background eddy-diffusivity profile `i_kbg/=0` or the
  overturning mixing `i_ovmix/=0` puts an eddy part into the coefficient arrays
  -- `globals.f l_eddy_out`, issues #408 and #418; code 33 is the transported
  subgrid energy e at `n_les=3`, issue #407, and `0.5*qt/rho` at `n_les=2`):
  online these are the coefficients `update_vis` built at the `nrk==1` head of
  the step, offline they are rebuilt from the end-of-step state — a one-step
  coefficient epoch, intrinsic to the online write ordering rather than a tool
  limitation; at `n_les=3` code 33 is the stored state component itself and
  carries no such epoch.  No shipped deck enables any of them, so the class is
  exercised by the issue #405/#407/#408/#418 campaign decks rather than by an
  example.
- **Parity classes inherited from the restart front half** (the list
  `doc/source/user/input.rst` gives for restart continuation applies verbatim):
  `z_bc` is not re-applied offline, so the two physical z ghost rows keep
  `recover_pt`'s ~1 ULP inverse-build residue and the gradient fields read it
  in the boundary rows.
- **AMR decks** (`i_amr=1`): **one frame per invocation** (the forest loader has
  no teardown path), and the frame must be a **native patch frame** — its
  `#ckpt` row must name engine 2, i.e. the forest topology is the frame's own
  block table. A frame written by the zone engine is a located refusal.
  It forces `amr_regrid_int=0`, so the
  run's `amr_track.out` is never touched.  A frame of the forest-resident plasma
  (section `ionleaf`) whose products list an ion code is
  loaded in the run's restart order (the patch records, `recover_pt`,
  `iono_init` with the slab potential `ionphi`, the loader with the arm of the
  ion group), the restored potential is delivered onto the leaves, and the
  per-leaf section `ionleafdiag` of a leg at `i_iono_ckpt_diag=1` is read into
  the families the render reads, so all nine ion codes reproduce the online
  slice (issue #457; the frame's host section `iondiag`, issue #619, is for
  readers of the frame words and is not restored); without that section 24/25/29 carry the field-aligned
  part and 27/28 come out zero, the slab's parity; a forest ion frame
  without `ionleaf` is refused, naming `--no-iono`.  Every step
  ends on the loader's fixpoint, the checkpoint fixpoint bitwise AMR restarts
  rest on (`doc/source/user/amr.rst`, "Restart"), so the products carry the
  online step-end ghost state. Loop over the extensions to convert a series:

  ```
  for e in $(ls header.* | sed 's/header\.//'); do
    mpirun -np N ./vel2slice -i deck -ext $e
  done
  ```

- A frame whose header carries rows of labels the program does not hold converts: the rows are
  stated in one NOTE and not read. A frame of another frame form is read with one NOTE.

## Verification / test programs

Stand-alone certificates of the production kernels: the IMEX dynamical core
(`i_dycore=1`; theory `doc/source/theory/imex_dycore.rst`), the ionosphere
(`i_ionosphere>=1`), patch AMR (`i_amr=1`), the forest-resident ion plasma
(`i_amr=1` with `i_ionosphere>=1`), the prognostic TKE closure (`n_les=3`) and the stated
atmosphere. Build with `make <name>` from `warmx/src`.

Rules that apply to every program:

- **MPI programs run on compute/worker nodes only, never on a login node**
  (the [run](../../stages/run/SKILL.md) gate and the worker queue). The serial
  programs (`tridiag_verify`, `band_verify`, `geom_verify`, `fa_verify`, `tst_amr_keyL`,
  `tst_amr_forest`, `tst_amr_lines`) read no deck and run on a compute or worker node, as
  every program does; `tst_amr_lines` is linked with the MPI wrapper but calls no MPI routine
  outside its `TST_LINES_WIRE` rung.
- **Deck argument**: the MPI programs take the deck with **`-i deck`** (default
  `./warmx.inp`). A bare positional deck is honored only when the binary name
  begins with `warmx` (the solver and its milestone snapshots `warmx.<sha>`,
  issue #189); every other binary ignores it with a warning and silently reads
  `./warmx.inp`. `iono_verify` has its own argument parser (its row).
- **Output**: one verdict line per rung (`PASS`, `FAIL`, and where the program
  states it `SKIP`, `VACUOUS (<reason>)` or `INFO`), failable controls printed
  as `control ... refused` (an `ACCEPTED` control fails its rung), a final
  verdict line, and a nonzero exit status on failure. A `SKIP` or `VACUOUS`
  verdict is the deck class not engaging a rung, never a pass of it: pick the
  vehicle whose class engages the rung you need.
- **Rungs**: each program's file header (`<name>.f`) states its purpose,
  usage, deck constraints and rungs; read it before picking a program or a
  vehicle. Each rung's landing record (statement, measurements, controls) is on
  the issue it cites and in the subsystem record named in the row.
- **Standing rows**: the committed vehicles and the verdict lines each program
  is scored on are the rows of
  [`verify_battery`](../../stages/validate/verify_battery/README.md)
  (`verify.tsv`); the forest byte gates and level-0 twins are in
  [`amr_battery`](../../stages/validate/amr_battery/README.md).
  `z_column_verify` has no battery row: a green `VERIFYBAT_RESULT` is not
  evidence about it.

| Program | Class | Reads | Writes | Deck constraints | Selectors / modes | Rungs |
|---|---|---|---|---|---|---|
| `acoustic_verify` | MPI | `-i deck` | stdout verdict lines; T11, T11w, T11g, T11s, T17 (where a direction arms exactly one sponge; no line elsewhere), T18 (one height of gravity, G1, on the terrain class), T13 (where `AV_FILT=1`), T14 (the conservative cleanse's conservation and nulls, where `AV_FILT=2`) and T16 (the conservative full-field scrub, where `AV_FILT=4`) each on their own verdict line | the `i_grid=1` (rhs1) or terrain/full-background (rhs3) flux path, `i_restart=0`; sponges, the wind ramp (`i_damp_wind 1`) and Boussinesq buoyancy modify `r` and make T8/T9 reported, not gated; the T8/T9 absolute identities gate on a closed deck (periodic laterals, wall z faces) and report otherwise | — | the rungs in the file header (the constant-enthalpy and face-rule identities T8/T9 of the flux assembly, rest on the background column T11/T11w, the caps of the step rule on planted rate statistics T11s (`step_sequence.f stage_stats_dt()`), the time constant of the sponge that holds each row T17, the grid-scale filter rule's closed forms T13, the conservative cleanse T14, the conservative scrub T16, the buoyancy's gravity at the cell's height on terrain T18); record: [arch-core/imex-core.md](arch-core/imex-core.md) |
| `atmos_verify` | MPI (np 1 or more) | `-i deck` + `grid.dat` + `background.*` | stdout verdict line per rung, one `control <name>` line per control, the `avinv:` replication block, a closing verdict with the gated/refused/VACUOUS counts | any deck with a column `background.neutral` (which every rank reads through `nf_read()`), on every mesh; a rung the deck's class does not carry is VACUOUS with its reason; on a restart deck it reads the frame's time alone and states a frame of another frame form in one NOTE; runs in seconds | — | in the file header (ln p of the stated atmosphere `atmos_master.f atmos_master()` against an independent integral, the packet kernel `neutral_ic_formers.f nic_gw_cell()`, the column, table and frames rungs of the continuum-column class, V3.2 every cell, ghost and rank-halo word on terrain and the full grid against `atmos_master.f am_cell()` at its height, V1.6 the statement as a function of the deck, the replication rung); record: [arch-core/state-and-formulation.md](arch-core/state-and-formulation.md) |
| `diffusion_verify` | MPI | `-i deck` | stdout PASS/FAIL + per-component breakdown + timing; on a zoned deck two more gated lines (interface mixed derivatives; interface hyperbolic capture) | `i_restart=0`; sponge and characteristic-BC decks break the identity and are flagged; the committed Cartesian vehicle is `skill/examples/ShearWave3D` | — | (1) `g == rhs(vt,kt,qt) - rhs(0,0,0)` of `diffusion_rhs.f` over the interior to 1e-10 on rhs1 and rhs3; (2) zoned: the interface mixed tangential derivatives, fill against each kernel (`zone_seam.f zs_dcmp()`), exactly 0.0; (3) zoned: rows 5 and 6 of the interface hyperbolic capture bitwise between the coefficient and zero-coefficient calls (VACUOUS on a deck carrying no mass across the seam); (4) DV-lin: the face-normal spacing of `diffusion_rhs3` on a flat stretched mesh (closed forms of a linear, a quadratic and an even field, the cell-width form refused) and U0 on any stretched ladder |
| `krylov_verify` | MPI | `-i deck` | stdout verdict line per gated test, the test-16 remainder/amplification census (reported), the test-18 `gated:` token | `i_grid=1` (rhs1/lm1/le1), or the terrain/full-background class `i_grid=2` with a lattice, single zone; a terrain mesh must be exactly periodic on every periodic direction; shipped vehicles `IonoQuiet`, `IonoZoned3D`, `ShearWave3D` | `KRYV_EXIT=1..4` (test 20, the converged exit, and its controls, alone); `KRYV_FLUSH=1` (test 21 alone); `KRYV_ZFLAG=1..2` (test 25, the z zone-interface flags, and its control, alone); `KRYV_OVDEM=1` (test 26, the overturning closure's source across a demoted step, alone); `KV_TREEDUMP=<dir>` (the zone tree's dump leg alone, for the offline identity against `amrsolve_verify`'s `AMRSOLVE_TREE`/`AMRSOLVE_PLANES`), with `KV_TREEA` (its a_imp), the planes written by the production fill; `KV_IFC_INJECT=1` (test 17 harness control); `KV_MS_MZ` (test 17's z mode, study runs) | tests 1-14, 16, 19, 22, 23, 24, 25, 26 and 27 (U0 and the mirror image of `lm3`/`le3` in x and y on a flat stretched mesh) in the file header; beyond it: 8b (retry converges with no demotion), 15 (operator-level reconstruction of the out-of-loop face flux), 17 (manufactured solution of the zone-interface diffusive closure, legs A, B, D, E), 17c/17p/17s (reported plane and state-fill statements), 17f (assembled interface face of the production flux path), 17h (the interface hyperbolic z face), 18 (the zoned composite z-line tree preconditioner, legs 18a-18g), 20 (converged exit) and 21 (flushing apply); record: [arch-core/imex-core.md](arch-core/imex-core.md) |
| `amrsolve_verify` | MPI | `-i deck` + `grid.dat` | stdout `amrsolve_verify: [N] <id> <name>:` verdict lines, `control [N] ...` lines, `LAYOUT:` checksum lines, final `AMRSOLVE_VERIFY: PASS/FAIL`; under `AMRSOLVE_ZDYN` also `av_zdyn_track.out` | `i_amr=1`, `i_dycore=1` (not required under the selectors that state "any forest deck"), not the full-grid (rhs0) path; `i_restart` 0 or 1; `i_imp_det_sum` raised to 1 with a NOTE | the default run is rungs [1]-[14], [3s]/[7s]/[8s] and the native start [15]-[19]; one selector runs its rung(s) alone: `AMRSOLVE_NATIVE` [15]-[20] (on a deck at the initial hierarchy, `i_amr_spinup 2`, issue #506, rung [15] runs the native start on the rounds' hierarchy, its parent-cell control refused), `AMRSOLVE_ZONED` [21]-[27] (`AMRSOLVE_ZCTL=crc/ring`, `AMRSOLVE_ZPOISON=0`), `AMRSOLVE_CLOSURE` [28] (`AMRSOLVE_RECCTL`), `AMRSOLVE_PLANES=<dir>` [28a], `AMRSOLVE_STRIP` [29], `AMRSOLVE_TREE=<dir>` [30] (`AMRSOLVE_TREEA`), `AMRSOLVE_REST` [31], `AMRSOLVE_CORNER` [32] (`AMRSOLVE_CRNCTL`), `AMRSOLVE_ZDYN` [33]-[38], `AMRSOLVE_FRCOL` [37], `AMRSOLVE_ZREGRID` [39] (beside ZONED/CLOSURE/STRIP/REST/CORNER), `AMRSOLVE_TLEV` [40], `AMRSOLVE_CLASS` [41], `AMRSOLVE_SUBFRM` [42] (with the wind clock's planted stage pairs), `AMRSOLVE_OVK` [43], `AMRSOLVE_ZCOL` [44], `AMRSOLVE_SUBCLK` [45], `AMRSOLVE_SPONGE` [46], `AMRSOLVE_XFER` [47], `AMRSOLVE_LEAFBAK` [48] (the column class; (s) on the frames class too), `AMRSOLVE_FRMBK` [50], `AMRSOLVE_FRULE` [51], `AMRSOLVE_WALLG` [52], `AMRSOLVE_TSYM` [1] with its arms [1x], [8y] and [8r] alone (`c1`, `c2`, `c3` the controls of [1x], `zf` rung [1] at a zone step with its control); `AMRSOLVE_ZCTL=<word>` selects one of a selector's controls (the header names each) | the file header's usage block and rung list and each rung routine's header (`av_r<N>`); record: [arch-forest/patch-amr.md](arch-forest/patch-amr.md) and [arch-forest/zoned.md](arch-forest/zoned.md) |
| `ionforest_verify` | MPI | `-i deck` + `grid.dat` + `background.*` | stdout verdict line per rung (`SKIP` for R2 above its memory bound, `VACUOUS` where no leaf engages a rung), `control <rung> <name>: refused (<n>)` lines, the `gated:` token, `overall: PASS/FAIL`, `LAYOUT:` lines | `i_amr=1`, `i_ionosphere>=1`, fresh start, inside the forest's envelope under the ionosphere (`n_skip_iono=1`; at `Ny>1` a periodic ion y, no horizontal field, `n_pencil_y` the y block count); the refined-forest rungs need a static window inside the ion band (`amr_max_level>=1`); R22 needs `tau_open_fac /= 0`; `i_ipot_det_sum 1` makes the LAYOUT block layout-invariant (NOTE otherwise) | `IFV_ORD` (R8-L alone: one block of the leaves against the continuous operator's block on a column eigenmode, the observed order across the coarse-fine z faces, rows `if_ordz4`/`if_ordz4h`/`if_ordz4q`), `IFV_ITOP` (R58 alone; `c1` and others its controls), `IFV_DEV` (R56 alone; `IFV_DEVCTL=1/2` its stops, `IFV_DEVCTL=3` R56 (t), the certificate of the verify-only truncation-error indicator `iq_vstat_vctl` 3, which replaces the deviation legs at `Ny > 1`), `IFV_ENTRY` (R57 alone; `c8` its stop arm), `IFV_PLAN` (R60 alone; `c1` the census's stop control), `IFV_COTAG` (R61 alone), `IFV_CVS` (R63 alone after one step), `IFV_LCOL=1` (R65 alone after one production ion step, then the program ends: the column content's horizontal term on a refined forest against the leaf-resolved column, the largest relative content difference gated at 1e-2 and the delivered statement's raw rates bit for bit against the production column part, the photoionization rates' relative differences reported beside them, with its planted two-cell control refused on the content; issue #337; row `if_zrcol4`), `IFV_AVC=1` (R66 alone after the load, then the program ends: the artificial viscosity's compression test at both signs of b_z on every window of the ion set, the leg `iono_or_family.f ior_vis_leg()`, its sign-less and b_z-scaled controls refused; issue #1049; row `if_avcn4`), `IFV_PCPCTL=1`/`IFV_SHRCTL=1` (verify-only control words for refusal rows), `IFV_R18_NOSTEP=1` (skips R18's second leg) | R1-R51, R56 and R58 in the file header (its usage block names the deck needs of each rung), the other rungs in their rung routines' own headers.  Record: [arch-forest/ion-plasma.md](arch-forest/ion-plasma.md) and [arch-forest/ion-certificates.md](arch-forest/ion-certificates.md) |
| `sfc_verify` | MPI | `-i deck` + `grid.dat` + `boundary.surface` | stdout PASS/FAIL | `iubc_z1=11`, `i_restart=0`; the file needs a nonzero interior frame (generate with `gen_boundary_surface.py`); flat, zoned and terrain decks | — | T1-T6: per-channel frame-hit bitwise identity against a raw re-read, bracket-midpoint linearity, the dz interval-derivative identity, clamp quiescence outside the frame range, backward-jump window reloads, cross-rank bitwise identity (`sfc_frames.f`) |
| `tke_verify` | MPI | `-i deck` | stdout verdict line per rung, the `gated:` token, the layout-invariant `tkeinv` block | `n_les 3`, `i_amr 0`, not the full-grid flux path | — | (1)-(10) in the file header: frozen kinematics, equilibrium limit, source pair, conservative projection, transport of `rho*e`, step-rule slot, stage map, restart-in energy identity, `tkeinv`, census (`tke_closure.f`), (11) the e row's face-normal spacing on a flat stretched mesh (`rhs_s3`) |
| `z_column_verify` | MPI | `-i deck` | stdout PASS/FAIL, a hex world checksum of the composite-column container | any deck; run at several `n_pencil_y`/`n_pencil_z` (including `nzp=1` and `n_pencil_y=1`) and, for block 4, at rank counts below and above the deck's composite-column count | — | (1) the z-column pair (`z_column_exchange.f`) round trip and floor sweep; (2) on `Ny>1` the y-column pair (`y_column_exchange.f`) with the window certificate of `y_column_exchange.f yc_floor_window()`/`yc_member_window()`; (3) on `Ny>1` the (y,z)-plane pair (`yz_plane_exchange.f gather_yz_planes_f()`); (4) the composite-column pair (`composite_column_exchange.f ccol_gather_f()`/`ccol_scatter_f()`) on every deck |
| `band_verify` | serial | (none) | stdout PASS/FAIL | — | — | the symmetric banded-Cholesky kernels of `ipot_band_kernels.f` (`ipot_band_facw`, `ipot_band_facw_s`, `ipot_band_slvw`, `ipot_band_slvw_mul`) over a grid of n and half-bandwidths: reconstruction, solve residual, bitwise multi-RHS agreement, the status latch; the shared banded `L D L^T` of `band_ldlt.f` against a dense double reference; rung `bv_bld_d`: `bld_solve_d` after `bld_fact_g` with the sentinel -1 on symmetric positive definite bands with positive off-diagonals against a dense solve at 1e-12, the sentinel guard on one indefinite pivot, the single store's `bld_solve` its refused control (verify row `bv_ldlt`) |
| `tridiag_verify` | serial | (none) | stdout PASS/FAIL | — | — | the batched tridiagonal kernels of `tridiag_batch.f` against `tridag`: every variant, the `_l` leading-dimension sub-range rungs (bitwise, NaN-poisoned prefixes), the cached factor + apply pairing, the short cyclic lengths n = 1, 2 |
| `geom_verify` | serial | (none) | stdout verdict line per rung, one `control ...: refused` line per control, `geom_verify: rungs run N, controls run M`, final `geom_verify: PASS` or `FAIL, nfail = n` (exit status 1); writes and removes `geom_verify_g3.tmp` in its working directory | — | — | the coordinate geometry of the shell (`coord_geometry.f`) and the generation-3 mesh header (`grid_hdr.f`), issue #779: G1 frames of the three pole kinds (orthonormality, against the COSMO rotated-pole forms and the expressions of GEMINI3D `rotgm2gg()`, the sense of `rot_coords` against the solver's placement map, the node-line map, the longitude wrap), G2 the closed-form face areas and volumes against Gauss-Legendre quadrature, G3 the header bytes, probe, round trip and refusals and the older readers' size test (file header) |
| `fa_verify` | serial | (none) [+ `./plasma_mesh.dat` when present, rung M15c] | stdout verdict line per rung and mesh, one `control ...: refused` line per control, `fa_verify: rungs run N, controls run M`, final `fa_verify: PASS` or `FAIL, nfail = n` (exit status 1); writes and removes `fa_verify_m15_*.tmp` in its working directory | — | — | the carried plasma mesh (`fa_dipole.f`, `fa_mesh.f`, `fa_mesh_file.f`), issue #1051: the registered geometry bars M G01 to M G05 and M G09 to M G11c against the real128 oracle `fa_oracle.f` on closed, open and sheet meshes at two poles and two moments; M0 the node lines, M12 the positions against `coord_geometry.f cg_frame2geo()`, M13 the Newton refusal, M14 every block against the whole mesh, M15 the mesh file and its refusals (M15c `VACUOUS` without `./plasma_mesh.dat`), M16 the bytes (file header) |
| `iono_verify` | MPI | positional `<golden-dir>` (default `.`) [+ `-i deck` for the grid rungs] | stdout PASS/FAIL per family [+ `-dump <file>` MPI-IO state for the decomposition-invariance comparison] | the golden and kernel rungs need no deck; the grid rungs need `-i` (on a restart deck every mode continues the frame's ion state and refuses a frame of another frame form, as the solver does); `-cw` and `-to` need a uniform periodic gravity-free inviscid deck and `-cp` the same deck with free-slip adiabatic walls at its floor and top (`iubc_z1`, `iubc_z2`, `itbc_z1`, `itbc_z2` 0), since the potential solve refuses a periodic z (`-cw` and `-cp` refuse any other class by name, arm the two-way branch by harness override and fix the step at `dt0`; `-to` steps at the deck's `dt0` and refuses one below dt/tau = 3.9e-3, where its control TO2-exp cannot resolve the stage polynomial); `-fl`/`-sp`/`-ob` need `i_ionosphere>=1`; `-th`, `-tm`, `-xz`, `-gem` (`Ny = 1`), `-lm`, `-zf`, `-ph`, `-vis`, `-xa`, `-or` and `-yd` need `-i` (`-vis` and `-xa` on the slab and the zone engine, `i_amr` 0); see the closure coverage below | **own argument parser**: `iono_verify <golden-dir> [-i deck] [-dump f] [one of -cw -cp -to -fl -sp -ob -dn -th -tm -xz -gem -lm -zf -ph -vis -xa -eo -or -yd -sun]` (one mode per launch: a second mode flag, a repeated one included, is refused at the parse before any mode runs; `-cw` the wiring certificate of the two-way source, one production neutral step through `step_sequence.f step_base_step()` with the rungs CW-hold, CW-mom, CW-mass, CW-ener, CW-work and CW-book and their refused controls; `-cp` the closed-form test of the coupled step, the decay, rotation and heating of a uniform wind slip perpendicular to a vertical b under ion drag through `step_base_step()` and the production `ionospheric_dynamics.f iono_step()` under the verify-only hold word `iono_hold_vctl` (`iono_cp_family.f iono_cp_family()`: CP-prem, CP-map, CP-rate, CP-heat, CP-bias, controls CP-lag, CP-amp and CP-vy, at every Ny; under `IV_CP=hold` the held interval of the drag-time guard, CP-hold with its control of the cap and its control of the decay leg (the per-step map); under `IV_CP=eo` the legs of the output codes 44-53); `-to` tau-open, `-fl` floor lock, `-sp` lateral sponge, `-ob` open boundary, `-dn` decay factor (no deck), `-sun` the family SUN of the solar position (no deck: the production former `ionospheric_dynamics.f iono_sun_position()` and angle `ionospheric_dynamics.f iono_sun_zenith()` against a table of the JPL Horizons system's airless apparent elevation (SUN-eph), one instant formed from two dates (SUN-form) and the angle across UT midnight within the analytic rate bound (SUN-cont), each with its refused control), `-th` the family TH of the thermal block, `-tm` the family TIME of the ion step's time integration, `-xz` the field-line family XZ on the lattice-resident ion state, `-gem` the WARM-X half of the GEMINI column certificate GEM-col, `-lm` the family LM of the coupling, `-zf` the closed top face of the ion system, `-ph` the family PH-x of the sub-column photoionization of the wrap-taper columns, `-vis` the family VIS of the run-time instruments of the coupling, each read on its production routine against a recount or a closed form (`iono_vis_family.f iono_vis_family()`: VIS-pot, VIS-flr, VIS-frb, VIS-lock, VIS-top, VIS-own), `-xa` the family XA of the audit of the exchange between the two fluids on a planted slip and temperature difference, the attributions of the momentum update and of the thermal block on its `th_point()` and line-solve paths against closed forms from the copied operands, the cells the thermal attribution leaves out by cause (the datum row, an identity row and a floored cell, the last two planted) and the slot flag `xa_hon` the feedback reads, the copy against the cache through a twin with no neutrals, the per-row register, the formula identity at the updates' operands against `ionospheric_dynamics.f iono_closure_row()` in sum and per channel, the held source's books of the reference force against the wind's departure (`xa_wxr`) and of the work at the frozen wind (`xa_wfz`), and the window table from the per-row register and the end-state closure at the ion and reference intervals, two passes accumulated into one table (`iono_xa_ops.f xa_fb_row()` and `iono_xa_ops.f xa_fb_close()`) (`iono_xa_family.f iono_xa_family()`: XA-mom, XA-th, XA-ex, XA-part, XA-reg, XA-kern, XA-wxr, XA-wfz, XA-fb; bars counted from their rounding events, each control refused against its unplanted twin), `-eo` the family EO of the solver's output codes 44-53, the cell field, the E x B drift and the applied exchange read through `ionospheric_dynamics.f iono_plane_val()` on planted potentials and a planted exchange against closed forms (`iono_eo_family.f iono_eo_family()`), `-or` the family OR of the field's orientation in the computational frame on the deck's cold start one way, the artificial viscosity's compression test at both signs of b_z on a planted column and the field former `input_processing.f b_field_comp()` over a table of field words holding every shipped ion deck's keys (`iono_or_family.f iono_or_family()`: OR-vis-bzn, OR-vis-bzp, controls OR-vis-c1, OR-vis-c2n, OR-vis-c2p; OR-bf-tab, OR-bf-res, OR-bf-cls, OR-bf-bit, OR-bf-deck, OR-bf-tilt, control OR-bf-c1), `-yd` the family YD of the stored ion y drift in every consumer of the exchange, each read at its output against its shared kernel on operands formed with `vsy_i` (`iono_yd_family.f iono_yd_family()`: YD-fb, YD-ref, YD-en, YD-ch, YD-th, each control the stored drift at 1 + 1e-10)); environment `IV_CP` (`-cp`: the words `hold` and `eo`), `IV_TSUB` (`-tm` ladders), `IV_THCNT` (`-th`: 1 the latch's stop arm), `IV_VIS` (`-vis`: the legs it names), `IV_XZCOST` (`-xz` cost), `IV_TRDIAG` (diagnostic) | families (1)-(14) in the file header (golden cross-check to 1e-12, the golden zenith angles read against the tabulated ephemeris within 0.02 deg, kernel rungs, grid rungs with the COLD, transport-rate, chemistry, thermal, TOP and TOP-lat families, closure rungs, the modes).  In the transport-rate family of issues #488 and #489 the control of the per-direction maximum is VACUOUS on the lattice class at Ny = 1, where the field-aligned spacing has the z direction alone, and on the lattice sheared in x and y (iono_bxi = iono_byi = 0), which the family's planted rate field reaches on every periodic-y deck at Ny > 1; since issue #601 the family's transcriptions of the rule read the substituted words of module `ion_lattice` (the field-aligned rate abs(`iono_bxi`)/dx, the row velocity vs2 - t_x vs3 on the lattice class), and every rung of `iono_verify` that plants a field at run time re-derives those words for it (`iv_relat` of `iono_verify.f`, `isr_relat` of `iono_stepping_rungs.f`), so a rung reads the production statement of the field it plants.  Record: [arch-ionosphere/overview.md](arch-ionosphere/overview.md) |
| `ipot_verify` | MPI | `-i deck` | stdout PASS/FAIL with numbers; final `ipot_verify: PASS (all gated tests)` | 2-D battery: either grid class, `Ny=1`, periodic x, non-periodic z, `i_restart=0`; `Ny>1` runs the test-8 family and tests 9/10/10f/11/12 (test 12 skips on non-periodic y); a zoned deck with a `k_interface` in the active range runs test Z and test 13; set `z_iono_bot` below the domain top | `-sh` (the sheared-lattice family SH alone; at `Ny>1` over a periodic ion y its y legs on the y-z pair and the oblique field, SH2's y leg where the y period holds at least 32 cells; VACUOUS on an open ion x); `-shk` (the family without the closed form SH2, for the multi-seam 3-D decks); `-mx` (leg ML-ex of the multilevel family alone: the coarse x and y line stages as exact principal submatrices of the Galerkin operator, a planted band-floor spike the exact stage factors, the Krylov count and a `LAYOUT: mlex` digest); `-rng` (leg Z8e-r alone, issue #787: the transverse stage's two rungs on the production entry at the deck's own field over test 8c-k's ladder, rung (c) forced by the verify-only `ipl_bnd_vf 1`, gated on both converging and the line composite's summed count at most 1.25 times the plane stage's, the y shear withheld (`il_vctl 4096`) its control, VACUOUS where b_y or b_z is 0; `ipot_verify.f ipv_testrng()`; rows `ip_rng8`, `ip_rngz8`); `-rngr` (leg Z8e-rr alone, issue #801: the two rungs solved from zero at tol 1e-10 on a staged conductance column `ipot_sigma.col` laid on every (i, j) (`ipot_verify.f ipv_sig_col()`, a located stop where an interior row of the deck is missing or the table's z departs from the deck's cell centre by more than 1e-6 relative at the table's printed digits; the row stages the NZ geometry's cold-start column), gated each within 1.25 times the other's Krylov count under the multilevel stage's safeguarded unit step, its control `Z8e-rr-ctl` rung (c)'s solve on the forced line composite, its comparator check `Z8e-rr-cmp` the count predicate on rung (c)'s count doubled refused, VACUOUS with the bound verdict's reason where rung (a)'s refresh ran the line composite; `ipot_verify.f ipv_testrngr()`; row `ip_rngnz24`); `-sz` (the readings of issue #622 alone, reported, nothing gated: test 8c-k's ramp and test 8b2's Hall-free system through the production entry on any periodic `Nyg > 1` deck, on the zoned class beside the multilevel stage withheld and the reference CG, on the single-zone class over the eight arms of the threading latch `ipot_szth_arm`, the corner completion `ipot_c2xy_arm` and the multilevel stage; `ipot_verify.f ipv_szread()`; row `ip_szz8`); `-cif` (the zone-interface half-rows of issue #790 alone, on a zoned deck of the boundary half-rows' class: leg CNR-lin-if, the linear potential with its supplied flux on a field whose zz entry steps across the interface, the interface rows gated at twice the interior residual plus 1e-11 with the masked rows `ipot_cnr_old 2`, the withheld source pieces and the reversed shift `ipot_cif_vctl 1` refused; the adjointness rung (the withheld adjoint `ipot_cif_vctl 2` refused), the Hall antisymmetry rung (the coarse row withheld, `ipot_cif_vctl 8`), the multilevel stencil of the seam rows with a planted one-sided shift latching `ml_err` 8 under the verify-only `ml_vlatch 1`, and the definiteness rung on the span of each interface's two rows at Hall ratios 10, 30 and 100 sigma_P, the cross term on w `ipot_cif_vctl 4` refused, with at `Ny > 1` a y-varying leg on the field (0.58, 0.58, 0.573) normalized (the parent blocks' internal y differences on the fine row against the y-uniform and the alternating coarse rows), gated positive on the magnetized set sigma_0 = sigma_P + sigma_H**2/sigma_P and reported on the Hall-dominated set (the leg VACUOUS at `Ny = 1`), each VACUOUS by its field where the field carries no channel for it; leg 7b-zif, rung 7b's analytic order on the zoned deck with the interface rows' own error, REPORTED and VACUOUS at `Ny > 1`; `ipot_verify.f ipv_cnrif()`, `ipv_cifdef()`, `ipv_7bzif()`; rows `ip_cif4`, `ip_cif8t`); `-sf` (family SF alone, issue #910, on a deck whose zone interfaces all lie below the solve floor: leg SF-c the coarse stage `ion_potential.f ipot_coarse_add()` on a z-constant residual and leg SF-k one production solve `ion_potential.f ipot_krylov()` from zero, each read through every rank's IEEE divide-by-zero, invalid and overflow flags with the halting modes disarmed across the leg by a bracket inline in the routine that calls it, whose control SF-ctl (a planted divide-by-zero the bracket must read) is refused, gated on no flag raised and every result finite, SF-c also on the conducting zone's correction nonzero and at `Ny > 1` on no transverse plane set up on a rank below the floor, VACUOUS on a zoned deck or one with no zone below the floor; `ipot_verify.f ipv_testsf()`; rows `ip_sf4`, `ip_sfy4`) | tests 1-6 and SH in the file header; beyond it: 7, the 3-D test-8 family (8a-8c, 8b2 the symmetric reference), 9, 10/10f (file drivers and the background-E amplitude map), 11 (top-FAC drivers), 12 (two-resolution E core), 13 (zone-interface transfer family PROL-*), Z (native zoned discretization), M (multilevel preconditioner; its leg ML-ex reads the line stages' exact-block identity), family PX (the exit on the perpendicular-scaled backward error, run last); record: [arch-ionosphere/potential-solve.md](arch-ionosphere/potential-solve.md) |
| `tst_amr_keyL` | serial | (none) | stdout PASS/FAIL | — | — | `amr_sfc.f` Morton round trips, `keyL` ordering/containment/budget, sort and search; [8]-[10] the depth data model's path key; [11] the y blocks' slab spans (issue #640) (file header) |
| `tst_amr_forest` | serial | (none) | stdout PASS/FAIL, one verdict line per numbered leg | — | — | the forest engine (`amr_forest.f`, `amr_transfer.f`, `amr_partition.f`): brick, transfer kernels, refine/coarsen round trip, 2:1 balance, partition, fuzz sweep (file header) |
| `tst_amr_lines` | MPI-linked, serial | (none) | stdout PASS/FAIL (`ok   :` lines) | rung [31] alone under `TST_LINES_WIRE=1` with `mpirun` at 2 or more ranks | `TST_LINES_WIRE=1` ([31] the point-to-point transport), `=2`/`=3` its refusal controls, `=4` ([35] the tree lines on the y blocks, one rank) | `amr_tree_lines.f`: the chain identity, the condensed tree solve against a dense solve, [13] the per-block leading dimension, [16]-[19] periodic-line origins, [22]-[30] zoned tree lines and the zone cut `tl_runs()`, [31] the wire, [32] the count kernel, [33] the statistics reduction `amr_ystat.f`, [34] the y halo plan `amr_yhalo.f`, [35] the tree lines on the y blocks (file header) |

Invocation: `mpirun -np P ./<program> -i deck` for the MPI programs (with the
selector variable in front, e.g. `AMRSOLVE_NATIVE=1 mpirun -np 4
./amrsolve_verify -i warmx.inp`); `./<program>` for the serial ones.

### iono_verify per-closure rung coverage

The deck-driven grid rungs of `iono_verify` are scoped on the ion lateral
closure `i_iono_bc_x` / `i_iono_bc_y` (`0` periodic, `1` open with a mandatory
ion sponge). On an open deck the rungs whose invariant holds only under a
periodic closure are **withheld** with a located `SKIP` note (issue #234): a
withheld rung counts neither toward coverage nor toward failure, the root prints
one `OPEN ion lateral closure:` banner and one `M2 closure-dependent rungs
WITHHELD:` line, and the return code is unaffected. For the full rung table use
a periodic vehicle (`skill/examples/IonoQuiet/`); `skill/examples/IonoOpenY/`
withholds the seven rungs below and exits 0.

| Rung | Withheld under open x | Withheld under open y | Why |
|---|---|---|---|
| `G1-freestrm` | yes | yes | the open faces and the ion sponge do not preserve a uniform state |
| `G2-massx` | yes | yes | the band mass integral is not closed under a boundary flux or the sponge sink |
| `G2-massz` | yes | yes | same mass integral; the sponge is a volumetric sink |
| `GY-freestrm` | yes | yes | `G1-freestrm` under the 3-D sweep (`Ny>1`) |
| `GY-massy` | yes | yes | band mass with pure y transport (`Ny>1`) |
| `GY-replicb` | no | yes | an open x closure is y-uniform; only an open y breaks y-translation symmetry |
| `GY-replicc` | no | yes | same, with conduction |

Every other grid rung is closure-independent. `G4-col1d` is VACUOUS with its
reason on an open-y plane. On a periodic ion y the planted fields of
`GY-freestrm`, `GY-replicb` and `GY-replicc` are of the y class (the column at
every j: `GY-replicc` reads 0 there); `GY-obliq` and `GY-obdisc` are SKIPPED with a located note
where the analytic y-z tilt correlation of their pulse falls below 2.0e-2 (issue
#229: a y span above about 750 km), the correlation printed
beside the reading otherwise; `GY-obliq`, `GY-obdisc`, `GY-obint` and
`GY-obint-eng` read the single-zone y-z plane of the open ion y, and the
plane and the zoned tree under the verify-only `il_vctl 4096` where their
planted field is of the y class (a zoned deck at `Ny > 1` requires a
periodic ion y);
`TOP-lat-yz`/`yzt` read the kept plane and tree rows on the deck's field (their
harness); `G4-fixedyz`, `G4-teinfyz` and `G4-col1d` read the column.

## Assimilation tools

These build and inspect the lattice `background.neutral` from reanalysis data and
related assimilation products, reading every file through the solver's reader
(`neutral_file.f nf_read()`). They are named here only; see the
[assimilation](../../stages/assimilation/SKILL.md) skill for inputs, options, and the
full workflow.

| Executable | Purpose (summary) |
|---|---|
| `convert_assim_data.py` | Convert downloaded reanalysis data into the assimilation input format. |
| `merge_wind` | Merge wind data sources into the lattice `background.neutral`; the composition table, the gravity law and their provenance come from the column file the `column` key of `merge_wind.inp` names (default `column.neutral`); the pressure block, always written, is integrated against them from `ref_p` at the height of source-1 level `ref_k` in every column and frame, unless the sources supply it (`n_fields 4` with `i_hydrostatic 0`). Every source is splined onto **source 1's** x/y/t lattice, so before it resamples anything it prints a per-source, per-axis lattice-span report to stdout (the source's own span and node count against the source-1 lattice it is evaluated on) and raises a `WARNING` wherever a source is evaluated outside its own bounding box or time window — spline end-cubic extrapolation, and unlike the vertical seam there is no by-design reach horizontally or temporally, so every such warning is actionable (issue #216). A one-node source axis on an interpolated direction is a **located refusal**: a single node carries no spline. A **non-monotone** x/y/t axis — or height column — on ANY source is a located refusal at load (issue #220), source 1 included, which is never interpolated and would otherwise become the merge lattice unchallenged; the z sweep covers every (column, frame) ladder of an `h_vary` source. Longitudes are unwrapped with a signed date-line rule, an axis left below -180 is normalised by one turn onto the wind-header branch (`x0 >= -180`, `x1 <= 360`), each later source's longitude branch is anchored to source 1's with an `Info` line when it moves, and the profile reference longitude is matched modulo 360. The coordinate-**identity** test that decides whether an axis is resampled at all is tolerance-scaled to the axes' float32 storage (1/1000 of the target axis's local node interval): equal-lattice sources built through different float64 paths skip the resample. The **vertical seam geometry** is validated before any source is read and refused by key (issue #364): a non-positive `dz_blend<n>`, seams that do not ascend with the source order, ramps that overlap each other, a ramp reaching outside the stated `[zo0, zo1]`, and a ramp that begins at or above the last node of the REALIZED ladder (the ladder is generated ahead of the source reads for that test, because the uniform branch sizes it by integer truncation and its last node can sit up to `dz0` below `zo1`, where the source above the seam would write no output level; a ramp whose top alone passes the last node is accepted, since the blend is evaluated at the node heights); whether a ramp sits inside both adjoining sources' **data** stays a per-column, per-frame report here and a refusal in the planner's measured gate. The plan-time twin of the span report is `planner.check_lattice` (`--lattice-policy`, default `refuse`), run by `build_background.py` after conversion and ahead of the blend gate. Per-axis debug dumps go to `fort.210`/`211` (x), `fort.310`/`311` (y), `fort.410`/`411` (t) — diagnostics, not products. |
| `stabilize_wind` | Stabilize / regularize the lattice `background.neutral` of the working directory (N²/Ri limiters on T/U/V), then re-integrate its pressure block hydrostatically from the corrected T (`hydrostat_gen`, on a lattice of more than five levels), writing `background.neutral_stable` with the input's preamble. The screening metric and the re-integration use the file's own composition table and gravity law (`set_atmos.f bak_gravity()`, the selection the solver makes). The N² screen's upper-region floor is capped at half the local isothermal ceiling `g²/(c_p T)` (issue #258), so a variable-gas thermosphere that is statically stable but below the fixed dry-air floor — any product topping above ~600 km — is accepted rather than refused. It stops on a column file and on a lattice that states the zero gravity law. |
| `probe_wind` | Probe / inspect `background.neutral` of either form (N² / Ri metrics on a lattice; writes no product bytes); `-dump <file>` prints every value the reader holds and `-dump <file> -probe` what `nf_probe()` returns to the deck check. Its gravity is the file's law (the default law with the shared `r_grav_std` of `globals.f`, issue #236). |
