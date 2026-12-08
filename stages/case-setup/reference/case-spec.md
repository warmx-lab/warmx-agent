# Case spec — the intake → case-setup contract (`case-spec.json`)

One JSON file in the run directory, built field by field during the case workflow's
[intake](../../../warmx/SKILL.md#intake--from-request-to-a-confirmed-case-spec) and frozen when the
user confirms it. It records which physical experiment was agreed and where every physical number
came from, so that no `warmx.inp` value is invented on the way to a deck.
`skill/warmx/scripts/spec_check.py` audits it, [case-setup](../SKILL.md)'s `gen_deck.py` writes the
deck from it, and the run gate's `deck_check.py` compares the deck on disk against it.

This file states the shape and the rules of the spec. The decision tiers and the physical checks
are in [case-setup](../SKILL.md#the-three-decision-tiers-canonical), the meaning of each parameter
in [warmx-inp-parameters.md](../../../warmx/reference/warmx-inp-parameters.md), and the question
set for each option in [intake-axes.md](intake-axes.md).

## Contents

1. [Purpose: the DIV-E guardrail](#1-purpose-the-div-e-guardrail)
2. [Lifecycle and location](#2-lifecycle-and-location)
3. [Fields](#3-fields): 3.1 identity and framing (package postures); 3.2 `physical_decisions`
   (with `lower_boundary`);
   3.3 `mechanical_params` (restart and chain-managed keys, `internal_overrides`);
   3.4 `sanity_checks`; 3.5 `provenance_audit`; 3.6 `flags` and `confirmed` (with `confirmed_note`)
4. [Provenance tags](#4-provenance-tags)
5. [How `spec_check.py` validates the spec](#5-how-spec_checkpy-validates-the-spec)
6. [The two gates are separate](#6-the-two-gates-are-separate--do-not-collapse-them)
7. [Annotated example](#7-annotated-example--an-ic_packet--column-case)

---

## 1. Purpose: the DIV-E guardrail

The costly failure of an agent authoring a deck is a physical parameter guessed silently: the deck
is valid, the solver completes, and the science is wrong (a positive lapse rate in an idealized
column builds a temperature inversion the user never asked for). The spec makes that failure impossible to commit silently:

> **The agent may set MECHANICAL fields without asking, but never decides a PHYSICAL parameter
> silently.** Every physical field carries a `provenance` tag (§4). A physical field with no valid
> provenance is a silent invention, and `provenance_audit.silent_physical_inventions` must be
> **0** for the spec to be READY.

A clean spec records decisions and their provenance; it does not certify that the case runs or that
its physics is publishable. The checks are necessary, not sufficient. The validation status of each
case path is stated only in [skill/examples/README.md](../../../examples/README.md); a spec for a
path that status does not cover carries a `flags[]` entry saying so (§3.6).

---

## 2. Lifecycle and location

- **Where:** `<run_dir>/case-spec.json`, beside the deck it produces.
- **When:** written during intake, field by field, as the agent anchors on a shipped example and
  elicits the gaps; finished before the deck is authored, never during it.
- **Who sets `confirmed`:** the agent writes `confirmed: true` only on the user's explicit yes to
  the written spec in a separate turn, or under a recorded owner delegation
  ([stage-gate.md, Scope](../../../warmx/reference/stage-gate.md#scope)) with a `confirmed_note`
  citing it (§3.6); never on its own judgment. An imperative ("just run it") is neither.
  `spec_check.py` never sets it. No deck is authored while it is `false`.
- **After confirmation** the spec is read-only: a change of mind is a new elicitation round, a new
  `spec_check.py` pass and a new confirmation; the deck is then regenerated from it. The one change
  made without a new confirmation is a continuation's restart and horizon keys (§3.3).

---

## 3. Fields

### 3.1 Identity and framing

| Field | Type | Meaning |
|-------|------|---------|
| `schema_version` | string\|int | Format version (currently `"1"`); bump only on a breaking change. |
| `excitation` | string[] (at least one) | How the wave field is generated: any of `ic_packet`, `surface`, `terrain`, `none`, in valid combinations (exclusions: [intake-axes.md](intake-axes.md#the-case-model)). Defined in [`case_model.yaml`](../case_model.yaml). Never defaulted. |
| `background` | object `{primary, ...sub}` | The form of the run's `background.neutral`, from which every mean state is read: `primary` is `column` or `lattice` ([background-neutral.md](../../assimilation/reference/background-neutral.md)); the sub-option is addressed by its `case_model.yaml` name, not by a raw flag: `wind_damping` (`i_damp_wind`). A raw flag in this block is rejected. Never defaulted. |
| `packages` | string[] (optional) | Physics overlays: `ionosphere` (+ `iono_open_x`/`iono_open_y`), one dycore of `explicit`/`imex_krylov`, one AMR of `amr_static_band`/`amr_dynamic` (+ `amr_subcycle`), and the certified postures below; names are the `axes.packages` keys of `case_model.yaml`. Legality of a combination is the schema's (`validate_deck.py`). `spec_check.py` rejects an unknown name and, with `ionosphere`, adds `i_ionosphere` (one way 1, two way 2) to the ELICIT-REQUIRED audit. Elicitation: [intake-axes.md](intake-axes.md#packages--overlay-sheet). |
| `anchor_example` | string | The shipped example of [skill/examples](../../../examples/README.md) the spec is a diff against (`Packet2`, `IonoQuiet`, ...). Anchoring on one avoids a blank-slate deck. |
| `target` | string | The science goal in plain words. `gen_deck.py` writes it as the deck header's `Purpose :` line, whose first sentence titles the run report (whole up to 90 characters, else its first clause): write it in sentence case and state the dimensionality, coupling and refinement as the deck sets them, since the report titles a run by its identifier where the run contradicts its purpose. |
| `case_notes` | object `{family title: string \| string[]}` (optional) | The case-specific lines a deck family banner carries, written by `gen_deck.py` as `#   case note: …` under that banner (`deck_annotate.py` keeps the same lines on a hand-written deck). Keys are the exact family titles of the deck anatomy (`gen_template.FAMILIES`, the `# --- TITLE ---` banners). A title that is not one, a value that is not a non-empty string, or a family the deck emits no record of is refused, because a note the record claims and the deck does not show is worse than none. Use it for what this case chose within the family, never to restate a parameter's meaning. |
| `report` | object `{lead_field, reason, case}` (optional) | Read by the run report only, never a deck key (`gen_deck.py` emits nothing for it); the report build records it once in its manifest as `run.report`. `lead_field` is a field key as the report writes it (`ne`, `u'`, `T'`), the field every field figure, preview and 3-D view opens on; `reason` is an optional one-line why. A named field a product does not carry, or draws without limits (identically zero), is stated with its reason and the report's next lead branch applies. `case` is the run's identifier in the report: components of letters, digits, `.`, `_` and `-` joined by `/`, each beginning with a letter or digit, at most 96 characters (`NZ2D/W3_20250625/TwoWay`); it ranks after the build option `--case` and before the run manifest's case and the directory name; another form is stated as a build note and passed over. Set it where the run directory is named by its posture. |

#### Package postures — certified presets resolved by the generator

A posture is a `packages` name that stands for a fixed bundle of controls following from an intent,
rather than a selector the user values. In [`case_model.yaml`](../case_model.yaml) it is a packages
entry carrying `fixes` and no `selector`; `model_io.resolve()` merges the fixed flags into the
overlay and `gen_deck.py` writes each one into `warmx.inp` as an ordinary record, so the deck stays
a complete record and the solver never sees a posture name. A posture may also carry **guarded
fixes** (`fixes_when`: `{when, fixes}` applied only when `when` holds for the resolved selection),
for a key whose legality depends on another package: `layout_invariant` supplies `i_imp_det_sum`
only under the IMEX Krylov core, which is the only core that admits it. Guarded groups are
evaluated after the whole `packages` list, so list order cannot decide the outcome, and
`deck_check.py` evaluates them the same way.

`case_model.yaml` is the posture registry: the generator reads the values from it, not from this
table or the manuals. Every posture declares `certifying_record: {file, section}`, the measurement
record its values come from (`model_io.validate_model` refuses a posture without one), and
`tests/test_posture_registry.py` compares the registry with that record and with every region of
the tree claimed for a posture by a one-line marker: `.. posture: <kind> <name>` in rst,
`<!-- posture: <kind> <name> -->` in Markdown, closed by `.. posture: end` for the prose kind. The
single colon matters: `.. posture::` would be an unknown Sphinx directive. The claim is opt-in,
because the manuals also state refused and differently scoped values. `tests/test_case_model_postures.py`
pins the registry to the committed NZ2D W3_20250625 TwoWay deck. A re-certification that misses
`case_model.yaml` therefore fails the case-setup suite.

<!-- posture: prose iono_two_way_envelope -->
<!-- posture: prose iono_two_way_safeguards -->
<!-- posture: prose iono_band_layout -->
<!-- posture: prose layout_invariant -->
<!-- posture: prose amr_wave_recipe except amr_ind=4 -->
<!-- posture: prose amr_ion_vote_recipe except amr_ind=3 -->
<!-- posture: prose breaking_wave_closure_2d -->

| Posture | Requires | Fixes | Certifying record |
|---------|----------|-------|-------------------|
| `iono_two_way_envelope` | `ionosphere` **and** `iono_two_way_safeguards` | `i_dycore 1`, `theta_imp 1.0` | the core half of the two-way production envelope in [`doc/source/theory/ionosphere.rst`](../../../../doc/source/theory/ionosphere.rst), *Configuration guidance* |
| `iono_two_way_safeguards` | `ionosphere` | `i_iono_floor_lock 1` | the ion-side half of the same envelope, in [`ionosphere.rst`](../../../../doc/source/theory/ionosphere.rst), *Configuration guidance* |
| `iono_band_layout` | `ionosphere` | `i_pencil_ion 1` | the measured layout classes in [`measured-baselines.md`](../../perf/reference/measured-baselines.md) (issue #276) |
| `layout_invariant` | — | `i_ipot_det_sum 1`; **guarded** `i_imp_det_sum 1` when `i_dycore 1` | the det-sum pairing rule in [`measurement.md`](../../perf/reference/measurement.md), *Comparison design* (issues #79, #280) |
| `amr_wave_recipe` | `amr_dynamic` | `amr_ind 3`, `amr_rho_exp 0.25`, `amr_ahi 0.05`, `amr_alo 1.0e-9`, `amr_rt_tol 1.0e-9`, `amr_cf_ramp 8` | the measured dynamic-wave recipe in [`doc/source/user/amr.rst`](../../../../doc/source/user/amr.rst), *Recommended configurations* |
| `amr_ion_vote_recipe` | `amr_dynamic` **and** `ionosphere` | `amr_ind 4`, `amr_rho_exp 0.25`, `amr_ahi 0.05`, `amr_alo 1.0e-9`, `amr_rt_tol 1.0e-9`, `amr_cf_ramp 8`, `amr_ion_ahi 2.4e-3` | the measured ion-vote recipe in [`doc/source/user/amr.rst`](../../../../doc/source/user/amr.rst), *Recommended configurations*: the wave recipe's records with the ion vote at its selected threshold (issue #483); excluded beside `amr_wave_recipe` (both fix `amr_ind`) |
| `breaking_wave_closure_2d` | — | `n_les 3`, `i_ovmix 1`, `c_ovmix 0.3` | the two-dimensional breaking-wave closure posture in [`doc/source/theory/viscous.rst`](../../../../doc/source/theory/viscous.rst), *Prognostic turbulent-kinetic-energy closure (n_les=3)* (issue #407); the algebraic closure beside the same `i_ovmix` is its control; `i_ovmix` requires the deviation convention and a non-periodic z; on the forest the `n_les` closures (1, 2, 3) are refused and `i_ovmix 1` is admitted, so a forest deck states the overturning closure without `n_les 3` |

<!-- posture: end -->

Composition rules (enforced by `model_io.resolve`, held by
[`test_case_model_postures.py`](../tests/test_case_model_postures.py)):

- **The envelope is the dycore choice.** `iono_two_way_envelope` fixes `i_dycore`, so
  it sits in the `dycore` exclusion group beside `explicit`/`imex_krylov`: name it
  instead of `imex_krylov`, never beside a core package (with `explicit` it is an
  exclusion error: that core does not carry the certified envelope). It carries no `i_ionosphere`
  condition: the two-way recipe is a one-way spin-up leg (`i_ionosphere 1`) restarted at 2, both
  legs on the same core, so the spin-up spec names the posture too (the committed
  [NZ2D W3 OneWay](../../../examples/NZ2D/W3_20250625/OneWay/case-spec.json) does).
- **`only_with` is an OR list, `requires_all` an AND list**, and the two are not interchangeable
  even where a list holds one name: `iono_two_way_safeguards` is `only_with: [ionosphere]`, and
  `iono_two_way_envelope` is
  `requires_all: [ionosphere, iono_two_way_safeguards]`, because the certified envelope is that
  core with those safeguards.
- **The envelope has a core half and an ion-side half.** `i_iono_floor_lock 1` is a property of
  the ion module, not of the neutral core (the potential solve stays on the base grid under patch
  AMR), so it is its own posture, `iono_two_way_safeguards`, with no exclusion group and no core
  condition. An ionosphere deck whose core is not the Krylov envelope names the safeguards on its
  own and states no magnitude: a one-way case on `explicit` (at
  `i_ionosphere 2` the deck check refuses it: two way requires the implicit Krylov diffusion
  route, `i_dycore 1`), or a Krylov-core deck that does not take the remaining
  magnitudes (the one-way [IonoAMR](../../../examples/IonoAMR/case-spec.json) spec is `imex_krylov`
  + `iono_two_way_safeguards`). A zoned in-band ionosphere deck takes no further posture.
- **The W3 ionosphere specs take the envelope.** The specs
  ([NZ2D W3 OneWay](../../../examples/NZ2D/W3_20250625/OneWay/case-spec.json),
  [NZ2D W3 TwoWay](../../../examples/NZ2D/W3_20250625/TwoWay/case-spec.json)) name
  `packages: [ionosphere, iono_two_way_safeguards, iono_two_way_envelope, iono_band_layout,
  layout_invariant]`, restate none of the flags those postures supply and record the substitution
  in `provenance_audit.posture_supplied`; each regenerates a deck key for key identical to the
  committed one. Spelling the envelope the long way (`imex_krylov` with the flags in
  `physical_decisions`) stays valid.
- **A lateral boundary code can decide the core**: the implicit Krylov solve admits one lateral set
  on every grid class ([intake-axes.md, Dycore](intake-axes.md#dycore)),
  so a spec whose boundary codes fall outside it names `explicit`.
- **`iono_band_layout` is advised where it measured a gain.** On the unzoned 2-D class it measured
  neutral (the certifying record), so an advisory `packages_excludes` row (`advise: true`) adds that
  note when the resolved deck is `Ny 1` with no `k_interface`, and the posture stands (the solver
  admits `i_pencil_ion 1` there with a NOTE). The row's `when` comparison is default-aware: an
  omitted key compares as its schema default, the value the run would use. No production-scale
  reading of that class exists: time both layouts' first steps where the cost matters. Under patch
  AMR the posture is admitted: the partition cuts the forest's base slab, which hosts the ion
  module, while the leaves keep their own partition.
- **The z-pencil partition is never authored.** `n_pencil_y` and `n_pencil_z` are resolved by the
  solver from the mesh, the zone table and the rank count on every run (`set_pencil_dims`; rule R2
  of [`parameters.rst`](../../../../doc/source/developer/parameters.rst)), so `iono_band_layout`
  fixes only the intent key and a spec states neither count. The band weight is resolved too: an
  absent `w_pencil_ion` is calibrated per leg from the measurement the restart header carries
  (fallback 10.0), and the calibrated layout is adopted on its own gain test (more than 2 % of the
  layout objective) whatever the determinism posture. A case that must hold one layout across the
  legs of a chain (a restart-versus-straight byte comparison, a reproducibility study) states
  `w_pencil_ion` at the effective weight the run's layout line printed, which freezes it.
- **`layout_invariant` carries no `only_with`.** Bitwise layout invariance is a property of the
  whole solver stack: a neutral Krylov deck may carry both det-sum keys (a nonzero
  `i_ipot_det_sum` at `i_ionosphere 0` draws a solver WARNING and is otherwise inert).
- **A posture never overrules a stated value.** Do not restate a fixed flag: to depart from a
  posture, drop its name and set the flags explicitly, with their own provenance and rationale. A
  fixed flag stated at the same value passes silently; at a different value it is a resolver
  ERROR naming the source, key, spec value and fixed value (`gen_deck.py` stops with exit 3),
  because a silent overwrite would leave the confirmed record and the deck disagreeing.
- **Precedence.** Plain `fixes` resolve in `packages` order (later names win) and every guarded
  group in a second pass, so a guarded fix wins over a plain one. `model_io.validate_model` refuses
  two packages that can be named together and fix one flag to different values, so a real conflict
  is declared as an `exclusion_group` or a `packages_excludes` row, never resolved by pass order.
- **A posture may supply another package's selector**: `amr_wave_recipe` fixes `amr_ind 3` and
  requires `amr_dynamic`, whose selector is `amr_ind`, so a spec naming both states neither. The
  selector check runs on the resolved image. No posture fixes a physical selector (`i_ionosphere`
  is in no fix set), so nothing intake must elicit is weakened.
- **What counts as a posture is what the entry does.** `model_io.postures()` collects every
  `packages` entry (option or sub-option) with `fixes` (or `fixes_when`) and no selector; each must
  name a `certifying_record` whose `section` is a real heading of the declared file. The one
  exemption is `kind: structural`, for a bundle whose flags define its name (`imex_krylov` is
  `i_dycore 1`; `amr_static_band` is the static regrid mode). A calibrated
  magnitude needs a record; a flag that defines the package name does not.
- **The run gate checks a posture's flags like user-stated ones.**
  [`deck_check.py`](../../../warmx/scripts/deck_check.py) expands `packages` through
  `case_model.json` and adds every fixed (flag, value) to its comparison with provenance
  `posture:<name>`: a differing or missing deck value is a hard-fail naming the posture.

### 3.2 `physical_decisions` — the science knobs (provenance-tagged)

A dict keyed by `warmx.inp` parameter name; every entry is a physical choice (the
[physical decisions](../SKILL.md#physical-decisions) of case-setup), never a mechanical field.
Each value is an object:

| Sub-field | Type | Meaning |
|-----------|------|---------|
| `value` | number\|int\|string | The chosen value. |
| `provenance` | enum, §4 | How the value was reached; the field the DIV-E audit polices. Prefer naming a certified posture in `packages` over a `measured` entry when the model carries one: the posture name is the stronger record. |
| `rationale` | string | **Required when `provenance` is `defaulted`**: the one-line justification the user was shown and could veto. Optional otherwise. |
| `sanity` | string | Optional trace of the check at decision time (`"lambda_x/dx = 102 points"`); the machine re-derives the checks (§3.4). |

Typical keys: `po`, `i_wave_source`, `amplitude`, `lambda_x`, `omega` or `lambda_z`, the per-face
`iubc_*`/`itbc_*` flags, `i_sponge` + `w_sponge*`/`t_sponge*`, `cfl0` (or `dt0`), and
`i_cleanse`/`i_scrub` 0 where a case turns a grid-scale filter off; their meanings are in
[warmx-inp-parameters.md](../../../warmx/reference/warmx-inp-parameters.md), not here. The column
itself (temperature, winds, composition, gravity law) is not a deck key: it is the staged
`background.neutral`, built by [assimilation](../../assimilation/SKILL.md), and the deck anchors
it with `po` at `z0`; `To` and `rho_o` are derived from the file.

**`warmx.inp` parameters only.** Mesh-generator keys of `grid.inp` (`lat_ref`/`lon_ref`/`i_dat_type`
of the topography; `dx0`/`x_trans*`/`sf*_max`/`i_type_*` of the box) belong in the grid
skill's `grid-choices.json` ([grid](../../grid/SKILL.md)); `gen_deck.py` rejects them here as unknown
keywords. Only the mechanical grid dimensions `Nx`/`Ny`/`Nz`/`xL`/`yL`/`z0`/`z1`/`i_grid` appear in
the spec, in `mechanical_params` (§3.3).

#### Decision tiers and the ELICIT-REQUIRED audit

The tier of a field (how the decision must be reached:
[case-setup](../SKILL.md#the-three-decision-tiers-canonical)) is independent of its provenance (how
it was reached). The code enforces one tier on the source enums of the chosen packages: with
`ionosphere`, `i_ionosphere` (one way 1, two way 2) must be `user-stated`. The background's source
is the background axis itself (`column` or `lattice`, never defaulted) and the staged file; no deck
key carries it.

A field of that set present with another provenance is an `unelicited_required_field`, a hard-fail
counted apart from `silent_physical_inventions` (§3.5). The check fires only on a present field:
asking for an absent source field, the domain extent and the phenomenon's scales is the intake
round's obligation (the extent lives in `mechanical_params` and is checked against the mesh deck).

#### `lower_boundary` — the modelled lower boundary of a terrain case

A top-level object that every specification whose `excitation` contains `terrain` carries: what
the model represents at the ground, the wind that forces the mountain waves and the regime the case
is in, as one decision audited like a physical one. It is not a deck key (`gen_deck.py` writes
nothing for it). The model's side is stated in the manual,
[bak_flux.rst](../../../../doc/source/theory/bak_flux.rst), *The modelled lower boundary*; the
record states the case's side, elicited on the terrain axis of
[intake-axes.md](intake-axes.md#terrain--orographic-excitation-i_grid-2).

| Sub-field | Type | Meaning |
|-----------|------|---------|
| `provenance` | `user-stated` \| `defaulted` | The owner stated the surface, or the agent proposed it with its rationale (a decision under a recorded delegation is `defaulted`). Not part of the ELICIT-REQUIRED set of §3.2, so a delegated decision can pass. |
| `rationale` | string | Required when `defaulted`: the reason shown, citing the decision. |
| `wall` | object `{iubc_z1, statement}` | The wall the deck sets (`iubc_z1`, equal to the deck's value) and its statement: at `iubc_z1 0` a free-slip wall with no surface stress, no boundary-layer closure, no surface layer and no form drag. |
| `source_wind` | string | The wind that forces the source: the background wind of the window's frames at the local terrain height, and the case's statement of its column (one column imposed over the whole terrain, its data source near the ground). |
| `expected_departure` | string | The expected direction of the departure from a frictional surface, as far as the cited sources carry it, and what is not established. |
| `admits` | string | What the case admits: the physics a frictional surface would add (it would lower the source). |
| `delivers` | string | What the code delivers: no surface stress at this `iubc_z1`; a near-ground wind other than the data's is a change of the case's wind data, never a solver device. |
| `regime` | object | The record printed by `orographic_regime.py --json` (§3.4), unedited; its `inputs` name the staged files it read, `grid.dat` and `background.neutral`, each with its md5 digest. |

```json
"lower_boundary": {
  "provenance": "defaulted",
  "rationale": "The terrain suites keep the inviscid free-slip wall: decision of 20 November 2026 under the owner's delegation, <issue comment URL>",
  "wall": {"iubc_z1": 0, "statement": "free-slip wall: no surface stress, no boundary-layer closure, no surface layer, no form drag"},
  "source_wind": "the background wind of the window's frames at the local terrain height; one column (Nxwind = Nywind = 1) over ocean and ridge alike",
  "expected_departure": "relative to a frictional surface, a stronger source, most of all in trapped lee waves; its size on this profile is not established",
  "admits": "a frictional boundary layer would lower the source",
  "delivers": "the code applies no surface stress (iubc_z1 0)",
  "regime": {"tool": "skill/stages/case-setup/scripts/orographic_regime.py", "form": 1, "...": "..."}
}
```

#### `plasma_mesh` — the plasma mesh of the carried plasma engine

A top-level object holding the generator's choices of the plasma mesh: the tool
`skill/stages/grid/scripts/plasma_mesh.py` writes `plasma_mesh.dat` from it (the neutral mesh's
choices stay in the grid skill's `grid-choices.json`). It is not a deck key, and no production
program reads the plasma mesh before the carried plasma engine is wired into the solver (issue
#1051). Its dipole is the physical decision, stated in one of two forms, each with the
`provenance` and `rationale` sub-fields of §3.2 and counted by the DIV-E audit as a
`physical_decisions` entry is (a section stating both forms, or neither, is refused):

- `field` (`value` `{dip_deg, decl_deg, mag_T, height_km}`), the field the case states at the
  mesh centre (the footprint box's centre, or the frame reference point of its `grid.dat`), at
  `height_km` above the sphere `R_earth_m`: the dip positive downward, so negative in the
  southern magnetic hemisphere (the sign of the deck's `b_dip`), the declination positive east
  of geographic north (`b_decl`), both in the local spherical frame, the magnitude in tesla
  (`b_mag`). The generator fits the centred dipole to it (`plasma_mesh.py fit_dipole()`) and
  writes the pole and the moment into the mesh header; `plasma_mesh.py fit` prints the fit,
  its residuals and its departure from the stated field at the corners of a box. This is the
  owner's rule: the pole and the moment of a case are fitted to the field it states at its
  domain centre. The generator refuses a field of reversed polarity (the fitted northern pole
  at or south of the geographic equator: a dip of the wrong sign, or a declination pointing
  away from the northern magnetic pole) and one whose fitted pole lies within 1e-3 deg of the
  geographic axis (an axial dipole: a chosen tolerance, at which the carried transform's
  worst-case node scatter is 64 m, the generator's docstring), as it refuses a stated pole
  within 1e-3 deg of either end of the axis. A case whose deck states `b_dip`, `b_decl` and `b_mag` states one field: `field`
  restates the deck's numbers over a box centred on (`lat_ref`, `lon_ref`) or a `grid.dat`
  footprint, with provenance `derived` and a rationale naming them, or its rationale says why
  they differ; `spec_check.py` reports a difference as an advisory. The tracked decks' numbers
  are the IGRF-14 field in the geodetic frame, and the fit reads them in the spherical frame:
  at the New Zealand site the two frames' fields differ by 0.31 deg in dip and 0.35 deg in
  declination (the carried plasma mesh record, Limitations).
- `pole` (`value` `{colat_deg, lon_deg}`, the geographic colatitude and east longitude of the
  northern magnetic pole) and `moment_Am2` (`value`, the dipole moment), stated: the form of a
  fixture (the `fa_m` asset's epoch pole) and of a pole carried from a fit (provenance
  `derived`); a case states `field`.

The other fields (`kind`, `footprint`, `d_lateral_km`, `z_bottom_km`, `z_top_km`, `core_km`,
`stretch`, `z_line_km`, `n_lines`, `R_earth_m`, `alt_null_m`, `process_grids`, `generator`)
are the generator's; their meanings and refusals are in its docstring.

### 3.3 `mechanical_params` — the deterministic fields

A **flat** dict of the fields case-setup sets without asking (the
[mechanical fields](../SKILL.md#mechanical-fields)); they are scalars, not objects, and the block
carries one `provenance` tag.

| Sub-field | Type | Meaning |
|-----------|------|---------|
| `Nx`, `Ny`, `Nz` | int | Grid dimensions, equal across `grid.inp`, `warmx.inp` and `grid.dat`. |
| `xL`, `yL`, `z0`, `z1` | number | Domain extents, equal to `grid.inp`'s. |
| `i_grid` | int | The generator topology (`1` Cartesian, `2` terrain-following). |
| `ranks` | int | MPI rank count, judged by `skill/stages/run/scripts/launch_check.py` (the one decomposition rule); a launch property that reaches no deck (`deck_check.py` reports it could-not-check). |
| `n_steps`, `n_skip_*` | int | Run length and output-cadence arithmetic. |
| `t_finish`, `i_restart`, `nt_restart` | number, int, int\|string | The horizon in model time and the origin: a fresh start (0, 0) or the frame a restart continues from (below). |
| `provenance` | const `"derived"` | The block is mechanical by construction, so the audit demands no per-field rationale. |

Keep these flat: `spec_check.py` reads `mechanical_params[key]` as a scalar (`Nz`, `ranks`, `xL`,
`Nx`, `cfl0` fall back here), and a nested `{value, provenance}` object cannot be coerced, so the
decomposition and resolution checks silently do not run. Border case: `cfl0` is a physical
stability choice (in `physical_decisions` with provenance); `Nz` is mechanical. Ask whether a
wrong value would be physically wrong but still run: if yes, it is physical.

**Restart and chain-managed keys.** `i_restart`, `nt_restart`, `n_steps` and `t_finish` are
mechanical keys the run gate compares with the deck on every launch where the spec states them,
the first three excepted on a managed chain segment, so a deck left at `i_restart 1` is caught.
A plain restart sets them here (`i_restart 1`; `nt_restart` the frame's token, a string when
suffixed: `"12k"`; the horizon the continuation changes) and the deck is regenerated, with no new
confirmation ([restart.md](../../run/reference/restart.md#plain-restart-same-grid)). On a chain,
`chain_step.sh decide` owns `i_restart`, `nt_restart` and `n_steps` and rewrites them in the deck
before a segment's gate: on every segment from the second, and on segment 1 too when the manifest
arms managed legs (its `n_steps` then comes from the measured rate). The controller never edits
the spec; the generated segment script passes `spec_gate.sh --chain-managed` on exactly those
segments, and `deck_check.py` then reports a mismatch on those three keys as a could-not-check
line carrying both values. Keep the spec values those of the chain's origin (`i_restart` and
`nt_restart` its first segment's, 0 on a fresh start; `n_steps` its authored length); the chain's
own authority is `chain.n_steps_total`/`chain.milestones` in the run manifest or the deck's
`t_finish` ([run-manifest.md](../../run/reference/run-manifest.md), §2.5 and §7). The one spec
edit the controller makes is the configured `chain.flip` pair (run-manifest.md §6), which rewrites
only `value` and `sanity` so the entry's provenance survives.

#### `internal_overrides` — why this case overrides a certified default

A top-level object `{label: rationale}`, one entry per **internal-tier** key the spec sets (in
`physical_decisions` or `mechanical_params`: the requirement follows the key). An internal-tier key
is an implementation choice, calibrated coefficient, decomposition detail or reproducibility
instrument whose default is the certified value
([parameters.rst, Audience tiers](../../../../doc/source/developer/parameters.rst)), so setting one
departs from a certified default and the record says why. `spec_check.py` audits both directions
(a set internal key with no or a placeholder rationale; an entry naming a key the spec does not set
or that is not internal-tier), `gen_deck.py` refuses the same spec with exit 3, and the generator
writes the rationale as that record's comment:

```json
"internal_overrides": {
  "i_hdr_stamp": "Pinned at the certified default: the TwoWay leg restarts this trunk's frame, so the header must stamp the auxiliary inputs"
}
```

A key a posture supplies is not listed: the posture name is its provenance. A hand-written deck
with no spec carries the reason in the record's own comment, which the case-setup suite requires
to differ from the schema's generic purpose statement.

### 3.4 `sanity_checks` — the grounded checks (results)

An array of recorded results of the checks case-setup walks the user through, re-derived by
`spec_check.py`. Each entry: `name` (string), `result` (`PASS` \| `FAIL` \| `warn`; a `FAIL`
blocks READY, a `warn` does not), `detail` (the evidence).

| Check | Grounded rule |
|-------|---------------|
| Resolution | the target `lambda_x` resolved by at least the amplitude cut of the filters the deck arms: 16 points with the cleanse armed (`i_cleanse` 1, the default, read from the schema when the spec leaves it unstated), 8 with it off; below 24, the propagation cut, a note that its group speed, hence its arrival, is not within 5 % ([convergence.md](../../grid/reference/convergence.md) section 2) |
| Step | `cfl0 <= 0.9`, a `warn` only: a run is judged by the step rule of its stepping class ([check-run, Step rule](../../check-run/SKILL.md#step-rule)) |
| Dims match | `Nx`/`Ny`/`Nz` identical across files ([invariant 1](../../../warmx/reference/file-flow-and-invariants.md#3-invariants-must-hold)) |
| Decomposition | `launch_check.py` on the resolved values: FAIL where the solver stops, `warn` on an uneven split it runs ([invariant 2](../../../warmx/reference/file-flow-and-invariants.md#3-invariants-must-hold)) |
| Lower boundary (terrain) | the `lower_boundary` record (§3.2) is present, `user-stated` or `defaulted` with a rationale, and its `wall.iubc_z1` equals the deck's (FAIL otherwise); its `regime` is re-derived where `grid.dat` and `background.neutral` lie beside the specification, every number agreeing to a relative 1e-3 (FAIL on a departure), and otherwise kept with a note; then `N h/U <= 1` in every convention and frame and the near-ground `Ri >= 0.25` read PASS, else `warn` (a supercritical case is legitimate: an advisory, never a refusal) |

**The regime check** (`skill/stages/case-setup/scripts/orographic_regime.py <run_dir> --json`,
issue #945). It reads the run directory's `grid.dat` and `background.neutral` (the lattice form,
one column, its `#composition` table giving R and gamma) as the solver reads them, the
deck's keys from `warmx.inp` or `--spec`, and forms each quantity on every frame of the run's window
(the start, `t_initial` or a restart header's time, to `t_finish`), stating its range [min, max].
SI units; `g = 9.81 m s-2`; `c_p = gamma R/(gamma - 1)` of the gas at the height; `U_n` the
terrain-normal wind (`u` at `Ny = 1`, `v` at `Nx = 1`, the speed in 3-D), linear in z between the
file's levels (`i_spline 1`).

| Quantity | Definition |
|----------|------------|
| `h` | relief `zb_top - zb_bot` [m] of the terrain nodes |
| advisory N h/U | as `get_background.f get_background()` prints it: on the corner column `zzz(2,2,k)`, `U = |U_n|` at the first cell centre at or above `zc_max2`, `N` the root of the mean of `(g/T)(dT/dz + g/c_p)` over the rows from there to `3 zc_max2`; stated at the start (the solver's printed value, the test of the reader) and over the window |
| `N_c` | root of the thickness-weighted mean of `(g/T)(dT/dz + g/c_p)` over the file's intervals in `[zb_top, 3 zb_top]` [s-1] |
| `U_crest`, `U_layer` | `|U_n|` at `zb_top`; `|mean of U_n over [zb_bot, zb_top]|` [m s-1]; where `U_n` changes sign within `[zb_bot, zb_top]` (the record's `reversals`) the layer mean partly cancels: the layer convention and the `u_convention_ratio` it enters then describe that cancellation, not a forcing wind |
| N h/U (crest, layer) | `N_c h/U_crest`, `N_c h/U_layer`; `N_c`, the N of `[zb_top, 3 zb_top]`, is used with both continuum `U`, and a bulk convention that averages N over `[zb_bot, zb_top]` is not formed; above 1 the nonlinear regime of the setup advisory's warning (`get_background.f get_background()`; the order-one boundary of linear theory, Teixeira 2014): a classification, not a prediction of wave breaking or upstream blocking, whose onsets depend on the shape of the terrain |
| `a`, a N/U | half-width [m] of the relief along the transect through the crest (half the length of the interval at or above half the relief; `a` of `h a^2/(x^2 + a^2)`); `a N/U` per convention, above 1 hydrostatic |
| `Ro = U/(f a)` | `f = 2 omega_earth sin(lat_ref)` where `i_coriolis 1`, per convention; otherwise its absence is stated |
| `u_convention_ratio` | the spread of `U` between the three conventions over the frames: per frame the largest over the smallest of the three conventions' `U`, its largest value over the window. At linear order the source scales with `U`: the hydrostatic wave drag, proportional to `rho0 N U h^2` (Teixeira 2014), and the vertical-velocity amplitude scale with `U` at fixed N and h, while the displacement and `u'` do not, so at linear order the ratio is that between the conventions' linear drags; at N h/U of order one or above (every terrain case of record) the drag is not linear in `U`. The ratio is neither a bound nor an estimate of an uncertainty of the source |
| `U_b` | `U_n` at the wall nodes' heights `zb`, its range at the first frame and over the window [m s-1] |
| `transect_speed_fraction` | the transect's fraction of the crest-level wind speed, `|u|/(u^2 + v^2)^(1/2)` at `zb_top` on a two-dimensional transect, over the window. It is not the ridge-normal projection: the two agree only where the transect is normal to the ridge axis, which `grid.dat` does not carry, so the projection is a statement of the case's geography (on W3 the model's `U` at the crest is about 66 % of the true ridge-normal component, the W3_20250625 README) |
| `Ri` | `N^2/((du/dz)^2 + (dv/dz)^2)` on each file interval in `[zb_bot, zb_top]`: its least value, height and frame; below 0.25 the column admits shear instability |
| `l^2` | Scorer parameter `N^2/U_n^2 - U_n''/U_n` [m-2] at the file's levels in `[zb_top, 3 zb_top]`, its means over `[zb_top, 2 zb_top]` and `[2 zb_top, 3 zb_top]`; it decreases with height in a frame where the lower mean exceeds the upper (a necessary condition for trapped lee waves, not a sufficient one: Scorer 1949's two-layer criterion also requires `l_L^2 - l_U^2 > pi^2/(4 H^2)`, `H` the depth of the lower layer; the halves end at `3 zb_top`, which can lie below the tropopause); a half holding `|U_n| < 0.1 m s-1` is withheld |
| reversals | heights below the model top where `U_n` (in 3-D, `u` and `v`) changes sign in any frame, grouped within two file intervals, with the count of frames |
| resolution | `dx` at the crest and `a/dx`; `dz` at the crest height and `2 pi U_crest/N_c` over it (cells per vertical wavelength); the largest terrain slope as a tangent and in degrees (the terrain-following error grows with slope, Schaer et al. 2002) |

A quantity that cannot be formed (a column `background.neutral`, which the solver evaluates at each
cell's height, or none staged; another `i_spline`; a restart whose header is absent; a near-critical
layer) is listed under
`withheld` with its reason, never as a number. On W3-1536 the tool reproduces the solver's printed
advisory to six significant figures (the record of issue #945).

### 3.5 `provenance_audit` — the DIV-E gate (two counters)

| Field | Meaning |
|-------|---------|
| `provenance_audit.silent_physical_inventions` | Physical fields with an invalid or missing provenance, or `defaulted` with no `rationale`; a `plasma_mesh` section stating its dipole in both forms (§3.2) counts one. **Must be 0.** |
| `unelicited_required_fields` (reported by `spec_check.py`) | The elicitation failures of §5 steps 1 to 3, among them a source enum of §3.2 present with a provenance other than `user-stated` (a source defaulted even with a rationale passes the first counter and fails this one). **Must be 0.** |

### 3.6 `flags` and `confirmed`

| Field | Type | Meaning |
|-------|------|---------|
| `flags` | string[] | Caveats surfaced during intake. A spec for a path the anchor's status in [skill/examples/README.md](../../../examples/README.md) does not cover (no shipped example of the cell and packages, or a qualified status) carries an entry stating it with the word `UNVALIDATED`, which the stage gate's verbosity rule reads ([stage-gate.md §6](../../../warmx/reference/stage-gate.md#6-verbosity-mode--tie-depth-to-validation-status)); never overclaim. |
| `confirmed` | bool | The user's approval gate: starts `false`; the deck is authored only when it is `true` (§2). Separate from the allocation gate (§6). |
| `confirmed_note` | string (optional) | Who approved and how, written with `confirmed: true` when the approval is a recorded owner delegation ([stage-gate.md, Scope](../../../warmx/reference/stage-gate.md#scope)): it cites the delegation (the issue comment's URL). No tool reads it; it is the record that `confirmed` was not set on the agent's own judgment. |

---

## 4. Provenance tags

Every `physical_decisions` entry's `provenance` is exactly one of:

| Tag | Meaning | Audit rule |
|-----|---------|------------|
| `user-stated` | The user gave the value, or a constraint that pins it. | Clean. |
| `defaulted` | The agent proposed a default and showed its rationale; the user did not override it. | Clean only with a non-empty `rationale`. |
| `derived` | Computed from confirmed fields (`omega` from a target period, a sponge width from the domain height); also the block tag of `mechanical_params`. | Clean; the derivation should be traceable. |
| `measured` | Adopted from a measurement record (a gate ledger or an issue closure quoting one), which is the value's authority. | Clean. |
| `corrected` | Replaced after a defect was found in how it had been reached; the `rationale` names the correction. | Clean. |

Any other string, or a missing tag, is a silent physical invention. Mechanical fields are exempt:
they sit in `mechanical_params` under the block tag `"derived"`.

---

## 5. How `spec_check.py` validates the spec

Standard library only:

```bash
python3 skill/warmx/scripts/spec_check.py <run_dir>/case-spec.json
```

1. **Structure.** Both axes stated, not the illegal cell, every package name known; each failure
   counts toward `unelicited_required_fields`. With `ionosphere`, `i_ionosphere` joins the source
   set.
2. **Internal-tier overrides** (§3.3), audited in both directions through
   `gen_deck.internal_override_findings`, the generator's own policy; each finding counts toward
   `unelicited_required_fields`.
3. **DIV-E provenance audit.** Every `physical_decisions` entry with a tag outside §4, or
   `defaulted` with no `rationale`, counts toward `silent_physical_inventions`; a source field of
   §3.2 tagged other than `user-stated` counts toward `unelicited_required_fields`.
4. **Grounded checks** (§3.4), re-derived from the values in `physical_decisions` and the scalars
   of `mechanical_params`, so the recorded `sanity_checks` cannot drift from the numbers. An
   advisory note names the `iono_band_layout` posture on a measured-gain class that does not name
   it.
5. **Lower boundary** of a terrain specification (§3.2, §3.4): an absent record, a provenance other
   than `user-stated` or `defaulted`, or an absent field counts toward
   `unelicited_required_fields`; `defaulted` with no rationale toward
   `silent_physical_inventions`; the wall and the re-derived regime are grounded checks. The
   re-derivation imports the case-setup tool (numpy); where it cannot be imported a note says so.

Exit 0 prints `READY for user confirm`: both counters 0 and no FAIL (a `warn` does not block).
Exit 1 prints `NOT READY` with the issues to resolve. It never sets `confirmed`. Every shipped
example spec is held READY by [`test_spec_tooling_postures.py`](../tests/test_spec_tooling_postures.py).

---

## 6. The two gates are separate — do not collapse them

`confirmed: true` is the **science** gate (this is the experiment the user wants; it guards the
deck). The pre-submit confirmation of a batch chain
([launch-hpc.md](../../run/reference/launch-hpc.md#pre-submit-confirmation-allocation-gate)) is the
**allocation** gate (resources, walltime, the bounded chain; it guards the submission). Confirming
the physics does not authorize spending an allocation, and the reverse; each has its own artifact
(this spec; the run manifest).

---

## 7. Annotated example — an `ic_packet × column` case

The worked case ShearPacket2d: a 2-D gravity-wave packet launched below a background jet in a
stratified atmosphere, naming the shipped `Packet2` as its `anchor_example` (metadata: no tool reads
the anchor deck), checked clean by
`spec_check.py` and awaiting the user's confirmation. Its column (300 K at `z0` cooling at
0.005 K/m to 100 K at 40 km, under `N^2 > 0` since the lapse rate exceeds `-g/c_p`; a Gaussian
jet of 40 m/s at 12 km, 3 km wide, `Ri` about 1.3) is a column `background.neutral` the
assimilation stage's idealized-column writer builds, not a deck key; the spec records its decisions
and the file is staged beside the deck. `// …` comments are annotations, not JSON.

```jsonc
{
  "schema_version": "1",
  "excitation": ["ic_packet"],                 // the wave source: a gravity-wave packet
  "background": { "primary": "column" },       // a column background.neutral, staged beside the deck
  "anchor_example": "Packet2",                 // shipped baseline; the stratified jet is the diff

  "target": "2-D gravity-wave packet launched below a background jet in a stratified atmosphere; goal is to watch the packet interact with the shear layer.",

  "physical_decisions": {                      // every entry is a SCIENCE knob, provenance-tagged (objects)
    "po":   { "value": 100000.0, "provenance": "defaulted",
              "rationale": "the column's anchor pressure at z0; user did not specify" },
    "lambda_z": { "value": 6666.67, "provenance": "defaulted",
                  "rationale": "lambda_x/3 as in the anchor; omega is derived at the packet centre" },
    "packet_cent_z": { "value": 6000.0, "provenance": "user-stated" },  // below the 12 km jet
    "packet_width_x": { "value": 30000.0, "provenance": "defaulted",
                        "rationale": "the anchor's x window; packet_width_y 0 leaves y unwindowed" },
    "packet_width_z": { "value": 10000.0, "provenance": "defaulted",
                        "rationale": "the anchor's z window" },
    "amplitude": { "value": 0.01, "provenance": "defaulted",
                   "rationale": "small => linear/physical packet (user said 'small-amplitude')" },
    "lambda_x": { "value": 20000.0, "provenance": "user-stated" },    // 20 km horizontal wavelength
    "cfl0": { "value": 0.5, "provenance": "defaulted",
              "rationale": "conservative target; the run is judged by the explicit core's step rule" }
  },

  "mechanical_params": {                       // deterministic: FLAT scalars, not science choices
    "Nx": 512, "Ny": 1, "Nz": 384,            //   2-D x-z
    "xL": 100000.0, "yL": 1.0, "z0": 0.0, "z1": 40000.0,  // extents match grid.inp
    "i_grid": 1,                              //   Cartesian path
    "ranks": 8,                               //   judged by launch_check.py
    "n_steps": 5000, "n_skip_v": 5000, "n_skip_slc": 100, "slc_xz_y1": 0.0,
    "provenance": "derived"                   //   one block tag: mechanical by construction
  },

  "sanity_checks": [                           // readable mirror of what spec_check.py re-derives
    { "name": "resolves lambda_x at the amplitude cut (>= 16 pts/wave, cleanse armed)", "result": "PASS",
      "detail": "102 pts/wave (dx=195 m); i_cleanse 1 (the default)" },
    { "name": "decomposition at ranks=8",         "result": "PASS", "detail": "z slab: 8 pencil(s) of 48 plane(s); 8 divides Nz = 384" },
    { "name": "cfl0 <= 0.9",                      "result": "warn", "detail": "cfl0=0.5" }
  ],

  "provenance_audit": {
    "silent_physical_inventions": 0           // DIV-E gate: must be 0
  },

  "flags": [
    "The step is judged at run time by the explicit core's step rule (check-run).",
    "The column's lapse rate and jet are decisions of the background.neutral the assimilation stage builds."
  ],

  "confirmed": false                           // USER GATE: no deck is authored until this is true
}
```

Every physical knob is tagged, the column's decisions are recorded with the file they build,
the mechanical block is flat and consistent with the mesh, the resolution and decomposition checks
pass (`cfl0` is a `warn`), the audit reads 0, and the remaining step is the user's confirmation,
which is the science gate, not permission to submit a batch chain (§6).
