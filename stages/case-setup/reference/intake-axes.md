# Intake — the per-axis elicitation sheets

What to ask for each option of a case, read during step 4 of the case workflow's
[intake](../../../warmx/SKILL.md#the-6-step-flow) when the
[user-prompt template](user-prompt-template.md) is not enough (a field left blank, or a user who
does not know what WARM-X needs). Each sheet gives the option's ELICIT-REQUIRED fields, the
PROPOSE-AND-CONFIRM knobs with a starting value, and the sanity checks; the tiers themselves and the
cross-cutting decisions (boundary conditions, sponges, resolution, step, domain, run length,
filtering) are in [case-setup](../SKILL.md#the-three-decision-tiers-canonical). The answers go into
the [case spec](case-spec.md), which `gen_deck.py` turns into the deck.

- Run a structured round every time: ask every ELICIT-REQUIRED field outright and put every
  PROPOSE-AND-CONFIRM default to the user; a request that looks complete still does not skip to
  running.
- The schema ([`warmx_inp_schema.yaml`](../warmx_inp_schema.yaml)), the case model
  ([`case_model.yaml`](../case_model.yaml)) and the catalog
  ([`warmx-inp-parameters.md`](../../../warmx/reference/warmx-inp-parameters.md)) are
  authoritative: never invent a flag.
- Anchor on the nearest shipped example and read its validation status in
  [skill/examples/README.md](../../../examples/README.md); never present a path with more
  confidence than that status gives it, and carry a `flags[]` caveat for a path it does not cover
  ([case-spec.md §3.6](case-spec.md#36-flags-and-confirmed)). The run is the first test of such a
  path.

## Contents

- [The case model](#the-case-model)
- [Axis 1 — excitation](#axis-1--excitation): `ic_packet`, `surface`, `terrain`, `none`
- [Axis 2 — background](#axis-2--background): `column`, `lattice`, sub-options
- [Packages — overlay sheet](#packages--overlay-sheet): ionosphere, dycore, AMR, combinations
- [After the sheets](#after-the-sheets)

## The case model

A case is one or more excitations, one background and optional package overlays; neither axis may
be defaulted. Machine source: [`case_model.yaml`](../case_model.yaml) (`scripts/model_io.py`).

| Excitation (multi-select, at least one) | Deck flags | Meaning |
|---|---|---|
| `ic_packet` | `i_wave_source 1` | the gravity-wave source: a packet, or the plane wave with every width zero |
| `surface` | `iubc_z1 11` + `boundary.surface` | prescribed surface forcing (w, dz, p channels) |
| `terrain` | `i_grid 2` | flow over the terrain mesh |
| `none` | `i_wave_source 0` (default) | no explicit wave source |

| Background (one primary) | Deck flags | Meaning |
|---|---|---|
| `column` | none (the file states its form) | a column `background.neutral`: T, u, v over height, static or in `#records` |
| `lattice` | `i_backg_flux 1`, no wave source | a lattice `background.neutral` (the full-background class), built by [assimilation](../../assimilation/SKILL.md) |

Every background is read from `background.neutral`, whose line 1 states its form; both forms carry
the composition table and the gravity law ([background-neutral.md](../../assimilation/reference/background-neutral.md)).
Sub-option of the background, named in the spec's `background` block: `wind_damping`
(`i_damp_wind`: the wind ramp). Packages: [overlay sheet](#packages--overlay-sheet).

**Exclusions**: one wave source (`ic_packet` and `none` share `i_wave_source`), refused by
`gen_deck.py` (`model_io.resolve()`); and the **one illegal cell**, `ic_packet` with
`lattice`, refused by `gen_deck.py` and `spec_check.py`, and in its deck form (`i_wave_source 1`
at a fresh start over a staged lattice) by `validate_deck.py`: excite a lattice background with
`terrain` or a forcing. "Assimilation" is not a case type but the data a background is built from;
the realistic mountain-wave case is `terrain × lattice`.

---

## Axis 1 — excitation

Multi-select; each sheet gives only what the excitation adds to the cross-cutting decisions.

### `ic_packet` — the gravity-wave source (`i_wave_source 1`)

A wave seeded at the fresh start, windowed in each direction whose `packet_width_*` is nonzero: z
alone (1-D), z and x (2-D), all three (3-D); every width zero is the plane wave. Anchor: the shipped `Packet2`; the stratified-jet variant is the worked spec of
[case-spec.md §7](case-spec.md#7-annotated-example--an-ic_packet--column-case) (ShearPacket2d, a
documented spec, not a shipped example directory). Diff from the anchor; never start blank.

- **ELICIT-REQUIRED:** `lambda_x`, the horizontal wavelength and the science scale (exactly one of
  `omega` or `lambda_z` then sets the other); `amplitude`, which decides linear, weakly nonlinear or unbounded growth.
- **PROPOSE-AND-CONFIRM:** the dimensionality by the widths; the packet centre
  `packet_cent_x ≈ xL/2` at the altitude of interest (`packet_cent_z`); widths
  `packet_width_x ≈ 2–3e4`, `packet_width_z ≈ 1–2e4` m; with a background jet, centre the packet
  below it (the worked spec: packet 6 km, jet 12 km); exactly one of `omega` (ground-based
  frequency) and `lambda_z`; widths >= 0, a zero width leaving that direction unwindowed.
- **Sanity:** keep the amplitude linear: about 0.1 (Packet2, weakly nonlinear and clearly visible)
  or 0.01 (strictly linear); too large grows without bound (at run time the maxima columns of
  `history.out` must stay bounded: [check-run](../../check-run/SKILL.md)). The mesh resolves
  `lambda_x` with at least the amplitude cut's points of the filters the deck arms (`lambda_x/(xL/Nx)` at least 16
  with the cleanse armed, the default `i_cleanse 1`, and 8 with it off; checked by `spec_check.py`), and with 24
  where the wave's arrival is a result (the propagation cut, group speed within 5 %; both of
  [convergence.md](../../grid/reference/convergence.md) section 2), the rule for every wave-bearing case.

### `surface` — prescribed surface forcing (`iubc_z1 11`, `boundary.surface`)

The external-source interface for surface-driven hazards (earthquake ground motion, tsunami
sea-surface motion, surface pressure sources): the run directory carries a `boundary.surface` frame
file, built by the assimilation tooling (`warmx_surface.py`, `gen_boundary_surface.py`) or an
external converter, and `iubc_z1 11` imposes it at the lower boundary. The file carries the
waveform in its channels `w` (surface vertical velocity), `dz` (displacement, differentiated by the
solver) and `p` (surface pressure). Hosted on both grid classes, single-zone and zoned. Shipped
decks: `QuakePulse2D`, `LambLine2D`.

- **ELICIT-REQUIRED:** the provenance of `boundary.surface` (which generator or converter, with
  its source parameters); the deck only selects `iubc_z1 11`.
- **PROPOSE-AND-CONFIRM:** `sfc_amp_fac` (default 1.0, scales every channel) for sensitivity
  studies; `itbc_z1` in {0, 1, 6}.
- **Sanity:** the file's nx/ny equal the deck's finest `Nx`/`Ny` (the reader refuses otherwise); no
  bottom sponge (z1 digit 0); no AMR;
  the frame cadence resolves the source (the reader's bookend and monotonicity checks catch a
  truncated file).

### `terrain` — orographic excitation (`i_grid 2`)

Waves excited by flow over real terrain: a `grid_generation` mesh draped on DEM tiles. Composes with any
background; the realistic mountain-wave case is `terrain × lattice`, the only legal way to
excite a lattice background.

- **The mesh is built first, by the [grid](../../grid/SKILL.md) skill** (`gen_mesh.py`;
  one `grid.inp` states the Cartesian box, uniform or stretched within 2 %, and the topography
  under `i_grid 2`). Mesh how-to and the `grid.inp` catalog:
  [grid/terrain.md](../../grid/reference/terrain.md) and
  [mesh-inp-parameters.md](../../../warmx/reference/mesh-inp-parameters.md).
- **ELICIT-REQUIRED:** the reference point `lat_ref`/`lon_ref` (no default: a wrong point is wrong
  terrain). The background (its form and data) is elicited under the background axis.
- **PROPOSE-AND-CONFIRM:** `rot` (domain rotation aligning a feature, positive clockwise; state
  why when 0.0); `i_dat_type` (0 GLOBE, about 1000 km at 500–1000 m; 1 NASADEM, about 200 km at
  50–200 m; 2 custom; -1 SRTM, deprecated); `n_filt_x`/`n_filt_y` DEM smoothing passes
  (recommended for NASADEM; too many erase real terrain); edge damping `width_x`/`width_y`,
  `x_damp0/1`, `y_damp0/1`, `z_edge` (clamps the edges to a constant elevation: required for
  periodic x/y boundaries, optional for an ocean edge, confirm); `z1_fade` in `warmx.inp` (where
  terrain stops distorting the mesh); for `i_dat_type 2`
  `lat_min_dat`/`lon_min_dat`/`delt_lat_dat`/`delt_lon_dat`/`Nx_dat`/`Ny_dat`.
- **PROPOSE-AND-CONFIRM, the modelled lower boundary** (the `lower_boundary` record of
  [case-spec.md §3.2](case-spec.md#lower_boundary--the-modelled-lower-boundary-of-a-terrain-case);
  the model's side: [bak_flux.rst](../../../../doc/source/theory/bak_flux.rst), *The modelled
  lower boundary*). Once the mesh and the lattice `background.neutral` are staged, run
  `skill/stages/case-setup/scripts/orographic_regime.py <run_dir>` and show the user, in one
  question: the wall (at `iubc_z1 0` free slip, no surface stress, no boundary-layer closure); the
  source wind (the background wind at the local terrain height, its range `U_b` over the terrain,
  and where the column's near-ground values come from); the regime (N h/U in the advisory's, the
  crest's and the layer's convention with the ratio of their U, `u_convention_ratio`, which is
  not a bound on the source, a N/U, U/(f a), the near-ground Ri, whether l^2 decreases with
  height, the wind reversals, the cells per half-width and per vertical wavelength, the largest
  slope); and the expected direction of the departure from a
  frictional surface (the free-slip wall carries a stronger source, most of all in trapped lee
  waves). The record states what the case admits apart from what the code delivers. A
  boundary-layer treatment or an effective forcing wind is the user's decision, filed as its own
  design issue; a near-ground wind other than the data's is a change of the wind data, with its
  provenance.
- **Sanity:** the reference point is right; the DEM source fits the domain size; edge damping is
  present where the boundaries are periodic; a `terrain × lattice` case with no wind data
  yet is routed to [assimilation](../../assimilation/SKILL.md) for `background.neutral`; N h/U above 1
  (the nonlinear regime of the setup advisory's warning, the order-one boundary of linear theory:
  a classification, not a prediction of wave breaking or upstream blocking) or a near-ground Ri
  below 0.25 is stated to the user as a property of the case (`warn`), never a refusal.

### `none` — no explicit wave source (`i_wave_source 0`)

The waves must come from another excitation (a forcing, terrain) or from the background (an
instability grown from a shear under the wind ramp and `i_noise`). It is also the only wave source
of a fresh start on a `lattice`.

- **ELICIT-REQUIRED:** nothing of its own, but confirm where the waves come from, so the case is
  not silently sourceless.
- **Sanity:** `none` with no forcing, no terrain and no instability mechanism has no wave source:
  flag it and confirm the intent.

---

## Axis 2 — background

One primary, the form of `background.neutral`, plus the `wind_damping` sub-option. The file is
built by the [assimilation](../../assimilation/SKILL.md) skill, which owns the how; this sheet
records what to ask. The deck anchors the column with `po` at `z0`; `To` and `rho_o` are derived
from the file, and the gas constants and the gravity law are the file's `#composition` and
`#gravity` lines (the default law `GM/(R_grav+z)^2` where it states none).

### `column` — a column `background.neutral`

One column of T, u and v over height, static (`#static`) or in `#records` interpolated to the
model time, with its composition table and gravity law. If a column meets the goal, do not move
the user to a lattice, which adds a data step.

- **ELICIT-REQUIRED:** the source of the column: an MSIS quiet column, an idealized column
  (isothermal or lapse T, uniform or tanh wind, a gravity statement), or a reanalysis column.
- **PROPOSE-AND-CONFIRM:** the column's temperature and winds (an idealized column's lapse is
  `dT/dz`, negative for a cooling atmosphere; a positive one is an inversion: valid syntax, wrong
  physics, and the run completes), its composition rows and its gravity law. A jet only for
  wave–mean flow interaction, with the wave below its centre.
- **PROPOSE-AND-CONFIRM:** the diffusion reference. A column whose temperature is not in
  molecular-conductive balance, such as an NRLMSIS column that reaches the lower thermosphere
  (above about 100 km), states `i_diff_meanT 1`, and `i_diff_meanU 1` where it carries a wind,
  so that conduction and viscosity act on the deviation from the background alone. At the
  default 0 the background itself conducts: a quiet 0–120 km NRLMSIS column at rest holds a
  vertical velocity of about 0.02 m/s at 113 km, against at most 2.2e-10 m/s at
  `i_diff_meanT 1` over 2000 steps (#1119). A deliberate mode-0 posture (the twins IonoTID and
  IonoForest) is confirmed, not changed.
- **Sanity:** `T > 0` and `N^2 > 0` over the domain and a Richardson number `Ri >= 0.25`
  across the column's shear (a deliberately low-`Ri` Kelvin-Helmholtz layer is the exception: a
  `FAIL` may be intended; confirm, do not adjust it). Records that state u and v are refused
  under the wind ramp, and records are booked on the plain-Cartesian single-zone class alone
  (`validate_deck.py` reads both from the staged file). If no real profile is available, say so
  and flag it; never cover a missing-data gap.

### `lattice` (+ `i_backg_flux 1` + no wave source) — a lattice `background.neutral`

A `(x, y, z, t)` mean state on a lattice, the full-background class; a fresh start requires
`i_backg_flux 1` and refuses `i_wave_source 1`. It supplies the mean state, not the waves: a
lattice run still needs an excitation, and the wave source (`ic_packet`) is the
[illegal cell](#the-case-model).

- **Data plan (physical: provenance-tag it, never default it):** the date, region and time window
  (they set the download subset and the lattice block's coordinate ranges; no safe default);
  the vertical extent (whether a deep source must be merged); the sources, chosen by altitude:
  ERA5 (best low, stops near 40 km), JAWARA (surface to 140 km, the recommended upper source),
  MERRA-2 (about 0–76 km), NRLMSIS 2.0 (T) with HWM14 (U, V) for the upper layer. Source table and
  blending: [assimilation](../../assimilation/SKILL.md); intake records the decisions, the skill
  runs the adapters.
- **PROPOSE-AND-CONFIRM:** the frame clock: the frames are interpolated linearly in time; set
  `t_adjust_wind` and `n_frame0_w` deliberately (catalog).
- **Sanity:** the data preparation is a separate, heavy step before the run. The Richardson
  safeguard comes from the data: the `stabilize_wind` step raises `Ri` by local vertical smoothing;
  confirm that the stabilized lattice is the one staged as `background.neutral`. `T > 0` and
  `N^2 > 0` apply; resolution, step, dimensions and ranks are unchanged. If the sources cannot
  cover the date, region or altitude plan, say so and flag it.

### Sub-options (modifiers on any background)

- **`wind_damping` (`i_damp_wind`)**, the wind ramp: 1 brings the background wind in over
  `4*t_force` (tanh) under the near-ground mask, 0 states none. The shipped terrain decks with
  prescribed winds (NZ2D, NZ3D, IonoAMR) set `i_damp_wind 1` with `t_force 1800`. At 1 the
  pair `zc_damp_wind`, `zw_damp_wind` is left unstated (derived from the terrain maximum and
  `z1_fade`, one pair on every vertical mesh) or stated whole; one key alone, or either key at 0, is
  refused.
---

## Packages — overlay sheet

Physics overlays on the two axes, a multi-select `packages: [...]` in the spec. Routing (fixes,
selectors, exclusion groups, routing combinations): `axes.packages` and `packages_excludes` of
[`case_model.yaml`](../case_model.yaml). Deck legality lives in the schema: every combination gate
is a `warmx_inp_schema.yaml` cross-field rule enforced by `validate_deck.py`, and the model rows only
mirror the routing. Certified recipes are postures: their values are in `case_model.yaml` and the
table of [case-spec.md, Package postures](case-spec.md#package-postures--certified-presets-resolved-by-the-generator),
their rationale in the user pages ([user/ionosphere.rst](../../../../doc/source/user/ionosphere.rst),
[user/amr.rst](../../../../doc/source/user/amr.rst),
[theory/imex_dycore.rst](../../../../doc/source/theory/imex_dycore.rst)); name the posture, do not
restate its values.

### Ionosphere

`ionosphere` (`i_ionosphere` 1/2), with the open-face sub-options `iono_open_x`/`iono_open_y`.
Shipped decks: `IonoQuiet` (2-D, the two-leg spin-up recipe), `IonoOpenY` (3-D, open y).

- **ELICIT-REQUIRED:** `i_ionosphere`, 1 one way or 2 two way, a physical decision
  (`spec_check.py` adds it to the audit with this package; the standard recipe spins up at 1 and
  restarts at 2). The MSIS epoch and site set (`iono_date`, `ut0_iono`, `f107`, `f107a`, `lat_ref`,
  `lon_ref`), which must match the generated `background.iono` and `background.neutral` (no safe
  default; a wrong epoch is a wrong column).
- **PROPOSE-AND-CONFIRM:** open lateral faces (`i_iono_bc_x`/`_y`: 0 periodic, 1 open), opening the
  face the plasma should exit (IonoOpenY opens the quasi-field-aligned y faces with the ion sponge
  and Neumann potential caps); the geomagnetic set (`b_unit_*`, `b_mag`); the two-way ramp and
  guard keys (`t_iono_ramp`, `iono_dt_fac`, `tau_open_fac`).
- **Postures:** name `iono_two_way_envelope` (the certified two-way core, chosen instead of
  `imex_krylov`, on the one-way spin-up leg too), `iono_two_way_safeguards` (the ion-side guard,
  core-independent), `iono_band_layout` (the exact ion-band partition) and `layout_invariant` (the
  deterministic-summation instrument) rather than their flags; what each fixes, which ones a deck
  off the envelope names, and the shipped exemplars:
  [case-spec.md](case-spec.md#package-postures--certified-presets-resolved-by-the-generator).
- **Notes:** 3-D is `Ny > 1` alone, a grid choice (`Ny 2` is refused). Two way requires the
  implicit Krylov route (`i_dycore 1`) and `i_iono_floor_lock 1` (schema). The
  run needs `background.iono` beside `background.neutral`, whose gravity law is not the zero law:
  the matched recipe is in the IonoQuiet README.

### Dycore

`explicit` or `imex_krylov`, at most one. A numerics choice
with no ELICIT-REQUIRED physics: `explicit` is the default; go IMEX when the explicit step is held
by the viscous limit (tall thermosphere domains). Theory and settings:
[theory/imex_dycore.rst](../../../../doc/source/theory/imex_dycore.rst).

- One IMEX package: `imex_krylov` (`i_dycore 1`, the matrix-free theta-implicit PCG of the
  diffusion). The RKC kernel and the
  demotion of a step to the whole-step arrangement are run-time machinery of the Krylov solve,
  never deck choices (`rkc_s_max` budgets one RKC pass).
- **`imex_krylov` admits one lateral set on every grid class**: velocity codes
  `iubc_x1/x2/y1/y2` in {0, 5, 8} and temperature codes `itbc_x1/x2/y1/y2` in {0, 1, 5, 8}
  (periodic wrap, mirror with a wall-normal override, frozen characteristic face). Other codes
  (velocity 1, 2, 4, 6, 9; temperature 2, 4, 6, 9) stop at the deck check, which names the sets: such
  a case routes to `explicit` (no implicit diffusion solve), or the code is
  certified through `krylov_verify` tests 1/2 under the verify-only override `kry_lat_verify`.
- **PROPOSE-AND-CONFIRM:** the core; `imex_krylov` needs `theta_imp >= 0.8` (schema; the default
  and the two-way production value is 1.0); the pacing keys `dt_acc`,
  `rkc_s_max`, `vis_cap_nu` from the documented envelopes.
- Shipped decks: `imex_krylov` in IonoQuiet, IonoOpenY and IonoAMR (on the forest, one
  level-coupled solve over every leaf).

### AMR

`amr_static_band` or `amr_dynamic` (+ `amr_subcycle`), at most one. Anchor:
[IonoAMR](../../../examples/IonoAMR/README.md), a static refinement band on the forest under a
one-way ionosphere. Keys and cost: [user/amr.rst](../../../../doc/source/user/amr.rst). A terrain wave deck with a
time-dependent lattice background.neutral and the ionosphere, single-zone or zoned:
[NZ2D/W3_1536](../../../examples/NZ2D/W3_1536/README.md) and
[user/amr_wave_case.rst](../../../../doc/source/user/amr_wave_case.rst).

- **ELICIT-REQUIRED:** for `amr_dynamic`, the indicator `amr_ind` (1 density deviation for
  thermals, 3 curvature for waves, 4 ion-aware), never defaulted; a recipe posture that fixes it
  supplies it.
- **PROPOSE-AND-CONFIRM:** the static band `z_amr_lo`/`z_amr_hi` (where refinement concentrates);
  `amr_bx`, `amr_max_level`, thresholds and cadence; the dynamic wave recipe (posture
  `amr_wave_recipe`, user/amr.rst *Recommended configurations*; a dynamic forest following a
  packet: [IonoTID](../../../examples/IonoTID/README.md)); `amr_subcycle` (`i_amr_subcycle`) where coarse cells
  dominate, which composes with `imex_krylov` (the one level-coupled solve over every leaf runs once
  per coarse step, in the level-0 tail after the descents) as with `explicit`.
- **Envelope**, enforced by `validate_deck.py` through the schema's `i_amr` block (do not
  re-derive it): no statistics or `n_les` 1, 2 or 3; `n_pencil_y` is the
  y block count at `Ny > 1`; a zoned deck under the zoned rules of `amr.rst`, with
  level subcycling, the ion vote, `i_ovmix` (cut at every zone interface, refined leaves included)
  and `amr_bprom` admitted.
- **Thresholds and window** (curvature indicators, `amr_ind` 3 and 4): refining a resolved field
  divides its measure by about four, so a release band needs `amr_alo < amr_ahi/4`; the release
  veto's residual scales as the indicator squared, so `amr_rt_tol 1e-9` withholds every release in
  a developed wave field. The recipe postures are refine-only there; a deck that must release
  states its own release thresholds (the NZ2D/W3_1536 cases state a measured release posture). A
  leaf is admitted when its z extent intersects `[z_amr_lo, z_amr_hi]`; on a time-dependent lattice
  state `z_amr_lo` above the patch row that straddles `z1_fade` (`amr_fade_guard()` stops the run
  otherwise).

### Combining overlays

Each exclusion is a `packages_excludes` row of `case_model.yaml` citing the schema rule behind it;
`gen_deck.py` rejects the combination early and `validate_deck.py` stays the legality oracle:

- Two-way `ionosphere` with AMR requires the forest's one IMEX arrangement (`i_dycore 1`),
  never `explicit`.
- Ionosphere under AMR: shipped decks `IonoAMR` (one way, static band, `imex_krylov`) and
  `IonoForest`.

---

## After the sheets

Assemble the answers into `case-spec.json` with a provenance tag on every physical field
([case-spec.md](case-spec.md)), with a `flags[]` caveat for every path its anchor's status does not
cover. Then `spec_check.py` (exit 0 is READY: both audits 0, no FAIL; it does not check data
availability and leaves every flag standing) and STOP for the user's CONFIRM, the science gate,
distinct from the allocation gate ([case-spec.md §6](case-spec.md#6-the-two-gates-are-separate--do-not-collapse-them)).
No grid or deck is built before the spec is confirmed; then continue with
[grid](../../grid/SKILL.md) and [case-setup](../SKILL.md) in the case workflow's
[order](../../../warmx/SKILL.md#stages-and-ordering).
