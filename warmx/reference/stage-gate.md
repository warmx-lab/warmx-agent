# The STAGE-GATE protocol — uniform per-stage approval

The single source of truth for **how every gated stage boundary is handled**. Each
stage skill **links here** rather than restating the protocol. It complements the
intake [CONFIRM gate](../SKILL.md#intake--from-request-to-a-confirmed-case-spec) and
the [case-spec contract](../../stages/case-setup/reference/case-spec.md): intake gates
*the science spec*, this gates *each subsequent stage transition*.

The goal: **the user stays
in the loop at every expensive or hard-to-reverse step, and nothing runs unreviewed.**

## Scope

- **Applies to** a case run that a user requests interactively: the intake CONFIRM and
  every boundary of §2, with the anti-rationalization clauses of §5 in full.
- **Outside it:** developer work inside a landing — verification arms, batteries, builds
  and review runs ([develop](../../stages/develop/SKILL.md)). They follow the repository's
  autonomy rule and their own gates, and need no stage-ledger entry.
- **An owner-delegated campaign** (the owner instructs a named set of cases to be created
  and run, and that instruction is recorded as an issue comment) is approved once, by that
  delegation. Record it where the code reads an approval: each run directory's ledger
  entry (§4) carries `user_approved true` with self-assessment text that states the
  stage's numbers and cites the delegation (the comment's URL), and the spec's
  `confirmed: true` carries a `confirmed_note` citing it likewise. The per-stage STOP is
  then not repeated for that campaign's runs. A delegation is never inferred: "just run
  it" in a session is not one (§5).
- **The one rule for an approval record** (`confirmed: true`, `user_approved true`, the
  pre-submit go-ahead): the agent writes it only on the user's explicit yes in a
  separate turn, or under a recorded owner delegation as above, citing it; never on its
  own judgment.

---

## 1. The protocol — PLAN → EXECUTE → RESULT → STOP

At every HARD-gated boundary (§2), do exactly this:

1. **PLAN (before).** One short block stating: **what will run** (the exact
   command / artifact-producing action), **the artifact or outcome to expect**, and
   the **rough cost** (seconds vs. minutes vs. an allocation-charging multi-hour
   job).
2. **EXECUTE.** Run it.
3. **RESULT (after).** A block with three parts:
   - **(i) Self-assessment against the stage's success criteria — `PASS` / `PARTIAL`
     / `FAIL`** — with the **specific numbers and artifacts**, not an adjective.
     "Looks good" is not a self-assessment; "grid corners (lat/lon), elevation range
     220–4180 m, dx≈480 m, sf1=1.01/sf2=1.02, `grid.dat` written (Nx·Ny·Nz=512·1·384)"
     is. Each stage's RESULT checklist is in its own skill.
   - **(ii) What the user should eyeball** — the one or two things a human should
     sanity-check that a script cannot (does the domain actually cover the feature?
     is the refined zone where the science is?).
   - **(iii) The ask:** `Approve to proceed to <next stage>? Nothing else runs until
     you reply.` — then **STOP THE TURN.**

Do **not** gate every micro-step. Fold staging, symlinking, module-loading, and
other mechanical glue into the **PLAN** of the adjacent stage; gate only the
boundaries in §2.

---

## 2. The HARD-gated boundaries

| Boundary | Gate? | RESULT self-assessment cites (examples) |
|----------|-------|------------------------------------------|
| **new-machine checks** ([build](../../stages/build/SKILL.md), first section) | **Only if remediation is needed** (install/build/`module load`). A clean detect just **reports and proceeds** — no STOP. Remediation is already approval-gated there. | which deps SATISFIED / MISSING; the exact remediation command proposed |
| **build** | **Yes** — it compiles code and can fail on the toolchain. | compiler/MPI used; `ls -l` of the built executables with the x-bit; any warnings |
| **spec CONFIRM (intake)** | **Yes** — the intake CONFIRM gate (richer per the [three tiers](../../stages/case-setup/SKILL.md#the-three-decision-tiers-canonical)). It is the **front door** and **precedes the authoring spine** (so before grid): its confirmed extent/resolution drive the mesh. Code-enforced by the run gate (`confirmed:true` + `spec_check.py`-clean). | the confirmed `case-spec.json`: its (excitation × background) cell, every ELICIT-REQUIRED field user-stated, audits both `0` |
| **grid** | **Yes — MANDATORY, the highest-value one; FIRST authoring stage (before case-setup).** After `grid_generation`, judge whether the grid **covers the intended feature at the intended resolution** BEFORE case-setup builds a deck around it. **Code-enforced:** the run gate refuses to launch without a recorded, user-approved `grid` entry in the stage ledger (§4). | domain **corners** (lat/lon for terrain), **elevation range** (terrain), **spacing** dx/dy/dz, **stretching** sf1/sf2 ≤ ~1.02, `grid.dat` written, dims consistent with `grid.inp`, a rank count that `skill/stages/run/scripts/launch_check.py` accepts |
| **case-setup** (deck authoring) | **No separate interactive STOP** — it authors `warmx.inp` mechanically from the already-confirmed spec + the already-approved grid's dims. Its correctness is **code-verified at the run gate**: `deck_check.py` compares `warmx.inp` and `grid.inp` against the confirmed spec, the dims in both decks among them. `check_dims.py` (the two decks' dims and slice coordinates) is a case-setup authoring check; the gate does not run it. | `warmx.inp` dims equal the grid's; no remaining `<P:…>` placeholder; values match the confirmed spec |
| **assimilation** (conditional) | **Only when the case reads an input file built outside the solver**: the triggers of the [stage table](../SKILL.md#stages-and-ordering) (a `background.neutral` to build, an ionosphere deck, `iubc_z1 11`, the ion potential-solve files) — the data-prep that runs before the solver. Verbosity per §6. Skip for a case that reads none of them. | per trigger, the files produced ([assimilation's deck-key table](../../stages/assimilation/SKILL.md#when-it-applies)): `background.neutral` (column or lattice; `background.neutral_stable`) with the sources, date-region, header coordinate ranges, gravity law and `#provenance` epoch and F10.7 / Ap; `background.iono` with its epoch and F10.7 / Ap stamp; `boundary.surface` with its source and `warmx_surface.py validate` verdict; the `*.iono` potential-solve files with their generator |
| **run launch** | **Yes** — the pre-launch gate (`spec_gate.sh` via `preflight.sh` locally / the gated seg-script on HPC). For HPC this is also the allocation-charging confirmation. | the gate's own output: confirmed+clean spec, deck matches, grid approved → "RUN GATE OK"; locally, `preflight.sh`'s `launch_check.py` statement on `-np` |
| **post-launch checkpoint** | **Yes** (see §3 — short vs. long run). | first-N-steps status: the step rule of the run's stepping class as [check-run](../../stages/check-run/SKILL.md) states it, no NaN, bounded `u_max`/`T_max` (and the other maxima columns), output cadence producing frames |
| **check-run** | **Yes** — gate before postprocess. | the [check-run](../../stages/check-run/SKILL.md) checklist results (step rule, `vel`/`header` pairing, frame counts, physical bounds) |
| **postprocess** | **Yes** — announce the visualization to be produced, produce it, present it. | which converter or script ran, what artifact (`*.vtu` / PDF / PNG / GIF / diagnostic records) was produced under which output root, its frame count and the sanity gate's verdict |
| **report** (automatic, advisory) | No — non-gated recorder; never alters status. Its views are presented only after the check-run gate, under the postprocess gate; a report whose gate finding is not PASS is presented with its banner first. | the report path, its state, the check-run verdict it shows |

A restart is **not** an independent interactive gate: it re-enters **run** and is
governed by the run-launch gate; an *autonomous* wallclock chain is approved once,
up front, at run launch (its bound caps + stop-file are the in-flight control — see
[run](../../stages/run/SKILL.md) and its [restart mode](../../stages/run/reference/restart.md)).
**Never** wire a per-turn user-approval STOP into the autonomous chain controller
(`chain_step.sh decide`): it runs with no human in the loop and would deadlock.

---

## 3. Post-launch: short run vs. long/detached run

- **SHORT run (interactive, seconds–minutes):** wait for completion, then run the
  [check-run](../../stages/check-run/SKILL.md) checks and present them as the RESULT.
- **LONG / detached run (HPC, or a multi-hour local run):** you **cannot** block
  until it finishes. Instead, present a **first-N-steps status** RESULT (the step
  rule of the stepping class as check-run states it, no NaN, fields bounded, output
  cadence producing frames) and ask **"keep monitoring / abort?"**. **Never let a
  multi-hour run proceed unreviewed** — a launched-but-unwatched chain that is
  silently diverging is the failure this checkpoint exists to catch.

---

## 4. What is code-enforced vs. prose

This protocol is **mostly prose** — an agent obligation, the same class as the
intake CONFIRM rules. Two pieces are backed in **code** so the most expensive
transitions cannot pass on narration alone:

- **The per-stage ledger.** `manifest.py` records, in a **run-dir-local** file
  `<run_dir>/.stage_ledger.json` (separate from `run.manifest.json`, which only
  exists at HPC submit time — so the ledger can hold the *pre-submit*
  build and grid approvals, a new-machine approval recorded under the stage name `build`; the spine order it checks is
  `PREV_STAGE` in `manifest.py`):
  - `manifest.py stage_record <ledger> <stage> <status> <self_assessment> <user_approved> [ts]`
    — append a STAGE-GATE entry (`user_approved` is a real boolean, set only after
    the user's explicit OK).
  - `manifest.py stage_approved <ledger> <stage>` — exit 0 iff that stage's newest
    entry is `user_approved:true`.
  - `manifest.py require_prior_approved <ledger> <stage>` — exit 0 iff the stage's
    required predecessor on the spine is approved (else exit 3); a building block an
    interactive stage may call at entry to refuse out-of-order execution.
- **The run gate requires the grid marker.** `spec_gate.sh` (reused by
  `preflight.sh` locally and the gated HPC seg-script) **hard-fails** unless the run
  dir holds a user-approved `grid` ledger entry — so the grid→run transition, the
  most expensive one, is code-enforced, not prose-only.

Recording the entry is the agent's job *after* the user approves; the gate only
*reads* it. So `user_approved:true` means "a human said yes" (in the session, or by a
recorded owner delegation per [Scope](#scope)) — it is **never** a proxy for
"validated/run-verified" (a mock or doc-only pass must not be upgraded).

---

## 5. Anti-rationalization clauses (read these before you skip a gate)

A gate is cleared by **one thing only: an explicit user "yes"** in reply to the
RESULT block's ask (for an owner-delegated campaign, its recorded delegation:
[Scope](#scope)). None of the following is approval — treat each as a tempting
rationalization to be refused:

- **"The stage looks fine / the numbers look reasonable."** Your own assessment is
  the RESULT block's *input*, not the approval. Present it and stop.
- **"This is the run-verified path (Packet2), so it's safe to continue."** A
  validated *recipe* still produces a *new* artifact each run; the user reviews the
  artifact, not the recipe's reputation. (Run-verified only changes gate
  *verbosity* — §6 — never whether the gate exists.)
- **"The user said 'just run it' / 'run the whole thing'."** An imperative asks for
  the *right* result, not for the gates to be skipped. It does not pre-approve a
  RESULT the user has not seen. (Same rule as the intake
  [imperative-does-not-waive](../SKILL.md#the-6-step-flow) clause.)
- **"I already narrated what I'm about to do, so proceeding is implied."** Narration
  is not the user's reply. After the RESULT block you must STOP and wait.
- **"It's the same turn — I'll present and proceed together."** Presenting a RESULT
  and acting on it in the same turn is **not** an approval; approval is the user's
  next message.

When in doubt: present the RESULT and stop. The cost of a needless pause is one
message; the cost of an unreviewed expensive/irreversible step is the whole run.

---

## 6. Verbosity mode — tie depth to validation status

Scale the *depth* of the RESULT block (never *whether* the gate exists) to how
proven the path is. Key it off the status that
[skill/examples/README.md](../../examples/README.md) states for the case's anchor
example (the shipped case of the same cell and packages), together with the spec's
`flags[]` (an `UNVALIDATED` entry; [case-spec contract](../../stages/case-setup/reference/case-spec.md)).

- **Run-verified path** (the anchor's status reads **RUN-VERIFIED** without
  qualifier, and `flags[]` carries no `UNVALIDATED` entry): **streamlined.** A
  one-line PASS RESULT with the key numbers and a single-line approve prompt is
  enough. The gate still exists; it is just terse.
- **Any other path** (no shipped example for the cell and packages, a qualified
  status such as *mechanical* or *configuration*, or an `UNVALIDATED` flag): **full
  review with mandatory artifact inspection.** Show the full self-assessment, call
  out *what has never been run before*, and require the user to eyeball the
  concrete artifact (the grid corners/elevation, the first frames) — not just a
  summary. These paths have no oracle, so the human review *is* the oracle.

---

## See also

[case-spec.md](../../stages/case-setup/reference/case-spec.md) (the intake CONFIRM
gate + the `flags[]` signal §6 reads),
[run-manifest.md](../../stages/run/reference/run-manifest.md) (the run-lifecycle
manifest, distinct from the stage ledger), and the backing code
[`manifest.py`](../../stages/run/scripts/manifest.py) /
[`spec_gate.sh`](../../stages/run/scripts/spec_gate.sh).
