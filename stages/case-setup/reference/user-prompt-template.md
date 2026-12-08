# WARM-X case — user prompt template

The fastest way to start a case: copy the form, fill what you know, hand it to the agent. It
front-loads the high-impact decisions so the agent can go straight to a written, checked
[case spec](case-spec.md). Leave a field blank when you cannot fill it: the agent proposes a default
with its physical consequence, or asks from the [per-axis sheets](intake-axes.md). Free prose or
`key: value` lines are equally accepted; anything omitted becomes a question, not an error. The form
is not a gate: the agent still runs the [intake](../../../warmx/SKILL.md#the-6-step-flow), checks
the spec and waits for your explicit CONFIRM before anything is built or run.

A case is: **excite some waves, send them through a background, in a box, for a while.** The
excitation (`ic_packet`, `surface`, `terrain`, `none`) and the background
(`column`, `lattice`: the two forms of `background.neutral`) are described in
[intake-axes.md](intake-axes.md#the-case-model); `ic_packet` with `lattice` is the one
illegal combination. Which paths are run-verified:
[skill/examples/README.md](../../../examples/README.md). Terms:
[glossary](../../../warmx/reference/glossary.md).

**Units.** WARM-X is SI throughout; a bare number is read in the field's SI unit: lengths in m
(`xL = 2.0e5` is 200 km), winds m/s, temperature K, a lapse rate dT/dz in K/m (negative cools
with height), time s, `n_steps` a count, amplitude a small normalized number (0.1 weakly nonlinear, 0.01
strictly linear; not a length). You may write natural units ("20 km", "5 min"): the agent converts
and shows the result, and a converted value of yours stays user-stated.

## The form

```
SCIENCE GOAL (one sentence):  ___________________________________________

# --- AXIS 1: EXCITATION — how the waves are generated (pick >=1) [REQUIRED] ---
EXCITATION:  [ ] ic_packet   [ ] surface     [ ] terrain      [ ] none
   packet lambda_x (horizontal wavelength, m): ______          [REQUIRED with ic_packet]
   amplitude (small => linear; e.g. 0.1 or 0.01): ______       [REQUIRED with ic_packet]
   terrain only: lat_ref / lon_ref: ______ / ______           [REQUIRED if terrain]

# --- AXIS 2: BACKGROUND — where the mean state comes from (pick ONE) [REQUIRED] ---
BACKGROUND:  ( ) column   ( ) lattice          (the form of background.neutral)
   column: source  ( ) MSIS quiet  ( ) idealized  ( ) reanalysis   [REQUIRED: the SOURCE]
           idealized: temperature  ( ) isothermal  ( ) lapse: ______ K/m  [blank -> agent proposes]
                      wind  ( ) none  ( ) uniform  ( ) tanh shear      [blank -> agent proposes]
   lattice: date / time window (UTC): ______                                  [REQUIRED]
            region (lat/lon box, or a site name e.g. ALO): ______            [REQUIRED]
            data composition (reanalysis sources to blend): ______           [REQUIRED]
            top altitude needed (m): ______  [drives whether upper-atmosphere sources merge]
   (NOTE: an IC excitation + lattice is the one ILLEGAL cell.)

# --- DOMAIN + MESH ---
DOMAIN extent  xL / yL (m): ______ / ______   z0 / z1 (m): ______ / ______  [REQUIRED]
RESOLUTION  Nx / Ny / Nz: ______ / ______ / ______   [leave blank -> agent proposes >=16 pts/wavelength in x (cleanse armed, the default; 8 with it off); 24 where arrival is a result]
MESH TYPE   ( ) uniform   ( ) stretched (fine core + stretched flanks)  [leave blank -> uniform]
   stretched only: fine spacing dx0 / dz0 (m): ______ / ______   core window (x / z range): ______
                   [agent computes Nx/Nz from the core + a <=2% stretch ratio — omit Nx/Nz]
RANKS (MPI processes; a divisor of Nz on the unzoned slab): ______  [leave blank -> agent proposes]

# --- RUN ---
RUN LENGTH  n_steps (or simulated time): ______   [leave blank -> agent proposes + rationale]
OUTPUT      history/plane/volume cadence (every N steps): ______ / ______ / ______
            [leave blank -> agent proposes; the SOLVER default writes NOTHING]
WHERE       ( ) local / workstation   ( ) HPC cluster
```

**Required, never guessed** (the ELICIT-REQUIRED tier of the
[three decision tiers](../SKILL.md#the-three-decision-tiers-canonical)): the excitation and the
background; the domain extent; the phenomenon's defining scales (`lambda_x` and `amplitude` for a
wave, `lat_ref`/`lon_ref` for terrain, the date, region and data composition for
a lattice); the background source (its data, not its values).
**Blank is fine**: resolution, stretching, ranks, an idealized column's lapse rate and wind, sponges, the step,
run length and output cadence; the agent proposes each with its consequence and you accept it
explicitly. **You never set** `i_grid`, the rank count's fit to the mesh or the cadence arithmetic:
the agent sets and verifies them.

## Worked example

A 2-D gravity-wave packet in an isothermal box, the `ic_packet × column` cell (the shipped
`Packet2` runs the same box):

```
SCIENCE GOAL:  reproduce a 2-D gravity-wave packet localized in x and z
EXCITATION:    [x] ic_packet
   lambda_x = 20000        amplitude = 0.1
BACKGROUND:    (x) column
   source = idealized, isothermal 300 K, at rest
DOMAIN:  xL = 2.0e5   yL = 250   z0 = 0   z1 = 9.6e4
RESOLUTION:  Nx = 800   Ny = 1   Nz = 384
RANKS = 8                (8 evenly divides 384)
RUN LENGTH:  n_steps = 5000
WHERE:  (x) local
```

Stratified variant: an idealized column of lapse rate -0.005 K/m; the agent checks `T > 0` and
`N^2 > 0` over `z0..z1` (the worked spec of
[case-spec.md §7](case-spec.md#7-annotated-example--an-ic_packet--column-case); the shipped
anchor: [Packet2](../../../examples/Packet2/README.md)).
