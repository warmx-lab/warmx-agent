# Adjudicating a gate difference

Read with [the validate skill](../SKILL.md) when an OLD-vs-NEW comparison reports a
difference that the change was not stated to make, and when several package
branches are merged onto one head before its core set runs.

## Expected residual classes

These differences are expected and are never chased as solver failures; each is
confirmed by the check it names.

- **A parameter addition.** The checkpoint header serializes the static parameter
  table, so restart headers of OLD and NEW differ by exactly the new parameter's one
  line: delete that line and re-compare (the headers must then be byte-equal).
  `cmp_dirs` counts `header*` separately as `hdr=N` for this reason.
- **np/npy pairs.** `filt.dat`'s detector sums (world sums of chi over each record's
  interval) may drift in the last ulp across layouts (issues #93, #903), and the
  `n_pencil_y`/`n_pencil_z` echoes in `header`, `dims.out` and `params.out` differ;
  the payload families must still be byte-identical.
- **Split-restart legs.** The leg deck needs `nt_restart`; `n_steps` counts
  ADDITIONAL steps and every history stream re-anchors its cadence to the restart
  step, so compare history streams on their common-`nt` rows only. Neutral and ion
  volumes and headers (less the restart-bookkeeping rows) are byte-identical on the
  certified postures; the input manual's continuation-identity entry lists the
  excluded classes (pin `w_pencil_ion` on every arm of a continuation gate).
- **Restart pairs: comparator scope.** Compare the frame pair, never the cumulative
  ion text ledgers (the `history.out` edge-export and sink columns `Nexp_x`,
  `Nexp_y`, `Eexp`, `Nsink`, the `ZFLX` meter, the ion status and timing windows),
  which are not bitwise across a restart by construction (issue #178).
- **A digest refusal.** A reader that opens a payload (the solver on restart,
  `vel2slice`) refuses a section that does not match its digest: a gate that sees
  such a refusal has found a damaged file, not a solver defect.
- **Anything else.** A straight-versus-restart divergence that is none of these is
  localized by the debug stage's ladder
  ([debug, Step 3d](../../debug/SKILL.md#step-3d--localizing-a-divergence-or-a-conservation-departure)).

## A difference on a deck that arms the cleanse

Not an expected class: nothing here excuses a departure. The cleanse can amplify the
difference of two runs where its detector acts on a steep, smooth field (issue #930;
manual, *Grid-scale filters*, *What the rule does not establish*). On such a deck the
size of a difference does not measure the size of the change that caused it, and a
floor read on one pair is one realization, whose spread is not read. On NZ2D W3, on
one seeded pair per model, the cleanse amplifies the difference at 20 to 40 km from
about 800 s after the trunk frame, and the band energy of the difference at 60 to
80 km rises fast from about 9 800 s, inside the window of Step 5; without the cleanse
that rise comes 200 to 1 000 s later, so the cleanse is not its only source.

- **Locate it.** A difference amplified by the cleanse grows at the grid scale where
  the control is smooth and steep (on W3 a 1-2-1 smoothing in x and z removed 0.4 to
  0.7 of the difference's variance and 0.001 of the variance of the control's w), and
  that growth stops when each run is restarted from its own frame of one step with
  `i_cleanse 0`.
  The restart separates the filter's part only before the rise at 60 to 80 km.
- **Report it.** State the departure with its time and layer, and the size of the
  change against the floor, both read before the growth. A candidate that changes the
  cleanse, its dose or its count is not read this way: the restart removes the change
  itself.
- The byte-identity instruments are not affected.

## Integrating package branches

When separately built package branches are merged onto one head, the merged head
carries defects no package branch showed. Before the core set runs on the merged head:

1. Run `python3 skill/stages/case-setup/scripts/build_schema.py --check-citations`:
   a package comment can split a citation across a line break, and an edit in one
   branch can remove a fragment of a named block (`check_inputs.f <key> block`,
   `NAMED_BLOCK_RULES` of `citation_rules.py`) that another branch's text cites.
   Keep every citation on one line and restate a failing row's fragments from the
   rule as the merged head reads it.
2. Name every run root of a task from the integrator's own variable: a task
   that sources another campaign's library can have its output root rebound by it.
3. Run the key-consumer census test
   (`skill/stages/case-setup/tests/test_budget_key_census.py`): a new solver statement
   reads a single-reader key through its predicate or is named in the census with its
   reason. Run the battery tools' tests again after every edit of a deck predicate or a
   citation the merge touches.
4. A byte-identical economy change that removes communication rounds fails a row's
   `calls=` record although no word moves: read the frames and the history before calling
   it a move. A verify rung written for a statement that a later branch splits or
   supersedes is restated on the merged statement, with the row's reference lines and
   `gated=` ([AMR battery README](../amr_battery/README.md),
   [verify battery README](../verify_battery/README.md)).
