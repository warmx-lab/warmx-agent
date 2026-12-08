---
name: case-setup
description: "Use to author, check or change a solver deck (warmx.inp): generate it from a confirmed case specification with gen_deck.py, validate it, or annotate a hand-written one. Holds the case-spec contract and the intake sheets. Not for the mesh (use grid), external input files (use assimilation) or the launch and rank count (use run)."
---

# Case setup

This skill owns the solver deck `warmx.inp` and the tools that author and check it. The
[grid](../grid/SKILL.md) skill owns the mesh (`grid.inp`, `grid.dat`) and
the run directory it stages; the case conversation that produces the confirmed specification is
the intake of [warmx](../../warmx/SKILL.md#intake--from-request-to-a-confirmed-case-spec). Order:
spec CONFIRM, then grid (approved), then this skill, then [run](../run/SKILL.md). A change of the
mesh size is a grid edit: rerun grid, then read the dimensions here again.

## Rules

- **Author only from a confirmed specification.** `case-spec.json` must carry `confirmed: true`
  and `skill/warmx/scripts/spec_check.py` must exit 0; the run gate (`spec_gate.sh`) refuses the
  launch otherwise. The agent writes `confirmed: true` only on the user's explicit yes in a
  separate turn, or under a recorded owner delegation
  ([stage-gate.md, Scope](../../warmx/reference/stage-gate.md#scope)) with a `confirmed_note`
  citing it; never on its own judgment. Contract: [reference/case-spec.md](reference/case-spec.md).
- **Generate, never hand-assemble.** The agent writes a deck only with `gen_deck.py`; it never
  copies a deck and runs it. That binds the agent, not the solver or the user: a deck a user wrote
  by hand is a supported input (manual:
  [user/configuring.rst](../../../doc/source/user/configuring.rst)); validate it as it is.
- **Never silently set a physical parameter.** Every decision is classified by the
  [three decision tiers](#the-three-decision-tiers-canonical).
- **Read the dimensions from the grid, never retype them** (`check_dims.py` verifies).
- **Change a deck through its specification** when one is beside it
  ([Changing a deck](#changing-a-deck)).
- **Never hand-edit a generated file** (`warmx_inp_schema.yaml`/`.json`,
  `warmx_inp.template.annotated`, `field_registry.json`, `case_model.json`, the catalog
  `warmx-inp-parameters.md`): regenerate it ([scripts/README.md](scripts/README.md)). Adding or
  changing a deck parameter follows [developer/parameters.rst](../../../doc/source/developer/parameters.rst).

## The case model

A case is one or more excitations (`ic_packet`, `surface`, `terrain`, `none`), one background (`column`, `lattice`: the form of its
`background.neutral`) and optional package
overlays (ionosphere, dycore, AMR, certified postures); neither axis is ever defaulted. The deck
flags each value selects, the exclusions and the one illegal cell (an initial-condition excitation
with `lattice`) are tabled in [intake-axes.md](reference/intake-axes.md#the-case-model);
`gen_deck.py` bakes the flags from [case_model.yaml](case_model.yaml) and refuses an excluded
combination, as do `validate_deck.py` and `spec_check.py`. Deck legality of a package combination
is the schema's cross-field rules (`validate_deck.py`); a certified posture is named, never
restated ([case-spec.md](reference/case-spec.md#package-postures--certified-presets-resolved-by-the-generator)).
Anchor a case on the nearest shipped example; the validation status of each case path is stated
only in [skill/examples/README.md](../../examples/README.md).

## Inputs from the grid

Work in the run directory grid staged and approved; take the dimensions from its deck:

```bash
cd <run_dir>                                   # holds grid.inp and grid.dat
grep -iE '^(Nx|Ny|Nz|i_grid|z0|xL|yL|z1|k_interface)' grid.inp
```

`Nx`/`Ny`/`Nz` (point counts), `z0` (the solver's reference altitude) and the zone interfaces
`k_interface*` flow into `warmx.inp`; `xL`/`yL`/`z1` stay in the mesh deck and serve as the bounds
of altitude- and length-referenced fields. The deck's `i_grid` equals `grid.inp`'s (1 Cartesian, 2
terrain-following; absent = 1). Only `grid_generation` and `warmx` are linked into the run
directory; run other programs from the checkout's `src/` ([file-flow invariant 9](../../warmx/reference/file-flow-and-invariants.md#3-invariants-must-hold)).

## Generate and check

Every parameter's type, default, constraint and unit lives in
[warmx_inp_schema.yaml](warmx_inp_schema.yaml), readable in the generated catalog
[warmx-inp-parameters.md](../../warmx/reference/warmx-inp-parameters.md) (with its *Parser rules*).

```bash
S=skill/stages/case-setup/scripts
python3 $S/gen_deck.py <run_dir>/case-spec.json -o <run_dir>/warmx.inp   # exit 3: a high-impact field is missing
python3 $S/validate_deck.py <run_dir>/warmx.inp <run_dir>/grid.inp       # required logic, enums, ranges, BC pairs, grid class, slice bounds, unknown keys, the staged background.neutral
python3 $S/check_dims.py <run_dir>/grid.inp <run_dir>/warmx.inp          # exit 0: dimensions consumed from the grid
```

- `gen_deck.py` bakes the cell's flags from the case model, resolves the named postures, fills the
  safe defaults, rejects keys that name no parameter and never defaults a high-impact physical parameter: exit 3
  prints exactly what to supply. A stop such as *exactly one of omega and lambda_z* or *required
  field `t_force` missing* is the elicitation gate working: elicit the value, add it to the spec with its
  provenance, rerun; never paste a guess. An invalid deck is neither written (`-o`) nor printed
  (stdout exits 1 with the `[FAIL]` lines on stderr).
- Every record fits the reader's 30-field / 200-character buffer (the deck has no inline comment
  syntax: each word of an annotation is a field), so a record carries a short purpose statement
  and the full prose stays in the catalog. The spec's `target` becomes the deck's `Purpose :` line,
  which titles the run report ([case-spec.md §3.1](reference/case-spec.md#31-identity-and-framing)).
- The required set is the schema's `required_logic`, enforced by `validate_deck.py`; never write
  a parameter list or a required list by hand. The rules keyed on the background (its form, its
  gravity law, its `#records`) read the `background.neutral` staged beside the deck (or named by
  `--neutral`); without one they are *could not check* notes, as the grid-header rules are.
  `To` and `rho_o` are header rows the program derives, never deck keys.
- Run `check_dims.py` after every edit of either deck: `Nx`/`Ny`/`Nz` and `z0` must equal the
  grid's (a mismatch is a mis-consumed grid value and a solver array-size error).
- A hand-written deck: validate it as it is and offer `deck_annotate.py <deck> -o <deck>`
  (idempotent; `--check` reports without writing), which rewrites it into the one deck anatomy
  (family banners, `# expert controls:` and `# internal controls (override only):` blocks) without
  changing a value. A deck with a specification beside it is regenerated, never annotated
  ([scripts/README.md](scripts/README.md#the-deck-anatomy)).
- The wind ramp lives in the deck (`i_damp_wind 1`, `t_force`; the ramp lasts `4*t_force`). The
  `surface` waveform comes from a `boundary.surface` file and every background from
  `background.neutral`, both built by [assimilation](../assimilation/SKILL.md) first.

## Changing a deck

- **With a specification beside it** (every case a user requests): edit `case-spec.json`, then
  regenerate with `gen_deck.py` and run the checks again. A changed physical decision is a new
  elicitation: run `spec_check.py` and get the user's CONFIRM again. Do not edit such a deck
  directly: the run gate's `deck_check.py` refuses a deck value that differs from the confirmed
  spec, and a shipped example deck must equal its regeneration (`tests/test_deck_anatomy.py`).
  A restart takes the same path: its keys (`i_restart`, `nt_restart` and the horizon the
  continuation changes) go into `mechanical_params`, need no new CONFIRM, and the deck is
  regenerated ([restart.md](../run/reference/restart.md#plain-restart-same-grid)). The one
  exemption is a managed chain segment, whose controller rewrites `i_restart`, `nt_restart`
  and `n_steps` in the deck and passes `spec_gate.sh --chain-managed`
  ([run-manifest.md](../run/reference/run-manifest.md#3-the-segment-wrapper-and-its-gate)).
- **Without a specification** (a hand-written deck, a battery or verify deck): edit only with
  `skill/stages/run/scripts/deck_edit.sh set <deck> <key> <value>` (`del <deck> <key>` removes a
  line), never a raw append: a blank line ends the solver's scan (a key after it is never read;
  a misspelled key before it stops the run), so confirm in `params.out`
  (`deck_edit.sh verify params.out <key>`), then run `validate_deck.py`.

## The three decision tiers (canonical)

These authoring tiers say how a decision is reached with the user. They are independent of the
audience tier (user / expert / internal) each deck key carries in the schema (`Nx` is user-audience
and MECHANICAL; `z0` is user-audience and ELICIT-REQUIRED); the audience tiers are defined in
[developer/parameters.rst](../../../doc/source/developer/parameters.rst), and the mesh keys
(`xL`, `yL`, `z1`, ...) carry none ([mesh-inp-parameters.md](../../warmx/reference/mesh-inp-parameters.md)).

| Tier | Rule | Decisions |
|---|---|---|
| **ELICIT-REQUIRED** | Never defaulted; the value must be `user-stated`. Silence here is the highest-impact failure. | The domain extent (`xL`/`yL`/`z0`/`z1`). The phenomenon's defining scales: packet `lambda_x` + `amplitude`; surface: the provenance of `boundary.surface`. The background (the `column` or `lattice` form of `background.neutral`, and the data it is built from), which requires assimilation. |
| **PROPOSE-AND-CONFIRM** | A default is allowed, but it is put to the user as an explicit question showing the value and its physical consequence, and enters the spec only when the user picks it. | Grid resolution. Stretching and where refinement concentrates. The column's stratification and winds, built into the file. Sponges (`i_sponge` + `w_/t_sponge*`). Step target (`cfl0` or `dt0`). Integration length (`n_steps` or model time). Boundary conditions. Filtering (`i_cleanse`, `i_scrub`: off only with a stated reason). |
| **MECHANICAL** | Set without asking, then verified against the grid and the [cross-file invariants](../../warmx/reference/file-flow-and-invariants.md#3-invariants-must-hold). | `i_grid`; `Nx`/`Ny`/`Nz` across `grid.inp`, `warmx.inp` and `grid.dat`; `data_path` placement (terrain); the rank count; the output-cadence arithmetic. |

The domain extent is ELICIT-REQUIRED but recorded as flat scalars in `mechanical_params` and
checked against `grid.inp`, not by the provenance audit. `spec_check.py` enforces the
provenance of every physical field; asking each
question is the agent's obligation.

### Mechanical fields

- `Nx`/`Ny`/`Nz` copied from `grid.inp`, `i_grid` equal to `grid.inp`'s; extents consistent
  with `grid.inp` (the box size itself is ELICIT-REQUIRED).
- `data_path` (terrain) goes at the bottom of `grid.inp` after a blank line
  ([terrain.md](../grid/reference/terrain.md)).
- The rank count is a launch property judged by `skill/stages/run/scripts/launch_check.py`, never
  a deck key. `n_pencil_y`/`n_pencil_z` are resolved by the solver and never authored; layout
  intent is a posture (`iono_band_layout`, `layout_invariant`).
- Output: `n_skip_h`/`p`/`v`/`s`/`t` divide `n_steps` as intended (`n_skip_v = n_steps` gives one
  end-of-run volume dump); slices are `slc_xy_z*`/`slc_xz_y*`/`slc_yz_x*` in physical metres with
  `n_skip_slc` or `t_skip_slc`, bounds-checked by `validate_deck.py`. The solver's defaults write
  no output, so the cadence is always proposed.
- An internal-tier key is set only with a stated reason: an `internal_overrides` entry in the
  spec (`spec_check.py` and `gen_deck.py` refuse a missing or stale one), or the record's own
  comment in a deck without a spec
  ([case-spec.md](reference/case-spec.md#internal_overrides--why-this-case-overrides-a-certified-default)).

### Physical decisions

Propose a value with its consequence, get an explicit pick, check it; walk the user through each
item before declaring the deck ready.

- **Background atmosphere and wind**: the form and the source of `background.neutral` (an MSIS
  quiet column, an idealized column, a reanalysis column or lattice) are ELICIT-REQUIRED; the
  column's temperature, winds, composition and gravity law are PROPOSE-AND-CONFIRM and are built
  into the file by [assimilation](../assimilation/SKILL.md) (`T > 0`, `N^2 > 0` and a
  Richardson number `Ri >= 0.25` over the domain; a sharp jet over weak stratification fails it).
  The deck anchors the column with `po` at `z0`.
- **Wind spin-up** (`i_damp_wind 1`): `t_force` is PROPOSE-AND-CONFIRM, stated by its largest
  rate (the tanh ramp spans `4*t_force` at the rate of a linear ramp of about `1.30*t_force`);
  the wind above `z1_fade` stands at full strength from t = 0; leave the pair unset (derived from
  the highest terrain node and `z1_fade`, one pair on every vertical mesh); at 0 there is no ramp
  and a pair stated there is refused ([input manual, Forcing](../../../doc/source/user/input.rst)).
- **Wave source** (`i_wave_source 1`): its defining scales (`lambda_x`, `amplitude`) are
  ELICIT-REQUIRED; `omega` or `lambda_z`, the packet centre and the widths (a zero width leaves
  that direction unwindowed) are PROPOSE-AND-CONFIRM. Keep the amplitude small
  enough to stay physical, and the wavelength resolved: at least the amplitude cut of the filters the deck arms,
  16 points in x with the cleanse armed (the default), 8 with it off (`spec_check.py`).
- **Boundary conditions**: all twelve `iubc_*`/`itbc_*` flags, each of the six faces set
  deliberately (horizontal inflow and outflow: periodic 5 with sponges; upper z typically
  characteristic 8).
- **Sponges**: `i_sponge` (digit order `x1 x2 y1 y2 z1 z2`) with `w_sponge*`/`t_sponge*`, sized to
  absorb outgoing waves without reflection or wrap-around; the sponge region is not physical.
- **Resolution and step**: spacing against the smallest scale of interest, stretching, `cfl0`
  (or `dt0`). `spec_check.py` only warns on `cfl0`; the run is judged by the step rule of its
  stepping class ([check-run, Step rule](../check-run/SKILL.md#step-rule)).
- **Integration length and filtering**: `n_steps` (and the model time it implies) with a
  rationale; the grid-scale filters `i_cleanse` and `i_scrub` are armed by default, and a case
  that turns one off states why (issue #903).

## Outputs and next

The run directory holds, beside the grid's `grid.inp`/`grid.dat`:
`warmx.inp`, authored here with the grid's dimensions, and the confirmed `case-spec.json`, every
physical field provenance-tagged. Next: [assimilation](../assimilation/SKILL.md) for
`background.neutral` and any `boundary.surface`, then [run](../run/SKILL.md), whose gate checks
the confirmed spec, the deck against it (`deck_check.py`) and the recorded grid approval.

## References

| File | Holds |
|---|---|
| [reference/case-spec.md](reference/case-spec.md) | the `case-spec.json` contract: fields, provenance tags, postures, internal overrides, `spec_check.py`, an annotated example |
| [reference/intake-axes.md](reference/intake-axes.md) | per-option elicitation: what is ELICIT-REQUIRED, what to propose, the sanity checks |
| [reference/user-prompt-template.md](reference/user-prompt-template.md) | the form a user may fill to start a case |
| [scripts/README.md](scripts/README.md) | every script of the stage, the deck anatomy, `deck_annotate.py` guarantees |
| [warmx-inp-parameters.md](../../warmx/reference/warmx-inp-parameters.md) | the generated parameter catalog, parser rules |
