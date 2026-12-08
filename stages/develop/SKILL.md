---
name: develop
description: "Use for any change to the repository (solver source, tools, skills, agent instructions, documentation), for a review, an audit or an investigation, and for a campaign of runs the owner has delegated: what to read first, where task files live, verification tiers, the landing sequence, the session close, scripts/checks.sh. Not for a user's case request; use warmx."
---

# develop — changing WARM-X

The developer entry. The rules every task obeys are in [AGENTS.md](../../../AGENTS.md); this
file is the procedure that applies them to a change. Certification mechanics (batteries,
provenance, residual classes) are [validate](../validate/SKILL.md)'s; issue and record
conventions are [github](../../github/SKILL.md)'s.

## Before the work

- Open work first: the bounded recall of [github](../../github/SKILL.md)
  (procedure 1; a bare `gh issue list` shows 30 issues), then read every issue the work may
  change. An issue taken up has its plan comment before the work its criteria judge (github,
  procedure 4).
- Before editing solver source, read the *Rules* block of the subsystem's record
  (AGENTS.md, *Design invariants*); read further topics of the record by heading.
- For a major change (a new capability, a campaign design, a change of method), state the
  expert view first: the success criterion a specialist would use, what the request leaves
  out, the known pitfalls (AGENTS.md, *Decisions*). Routine repairs need no such statement.
- A correction outside the session's area is recorded with its implementation strategy on an
  issue that stays open. A new or changed input parameter follows
  [parameters.rst](../../../doc/source/developer/parameters.rst) end to end.
- The top-level `.ignore` hides generated report fixtures from `rg`: a search for every usage
  of a name passes `--no-ignore`.

## Where work happens

- On a branch or a worktree; never in the main checkout while it holds uncommitted work.
- The campaign rig holds every task-specific file (run trees, task bodies, logs, probes,
  one-off readers): the site profile's rig directory
  ([site-vega.md](../../warmx/reference/site-vega.md)), else the ignored `<repo>/.rig/<campaign>/`.
- Nothing that serves one issue enters the tree (a reader, an asset, a test that restates
  battery rows, a README section of readings); its general lesson is kept in one sentence
  where the next agent will look (the curation rule of AGENTS.md).
- When the landing closes, remove the rig's task files; the issue states what reproduces the
  result (commit, decks, commands, the rig path of other inputs while kept).

## Verification tiers

The changed paths choose the tier; its content is fixed; a change takes every tier its paths
select. Mechanics of the lists, runners and physics gates are
[validate](../validate/SKILL.md)'s.

| Tier | Trigger | Content | Budget |
|---|---|---|---|
| Lint | every change; text needs no other tier, and a script's comments or docstrings take the reading `checks.sh affected` gives them (Tool) | `checks.sh lint`; a Sphinx build on a compute node when a page under `doc/` changed | login node |
| Tool | a script, test, generator or data format under `skill/`, or a changed row of `battery.tsv` or `verify.tsv`; for the quick tests also `src/`, `config/` or `doc/` other than pages (tools read the source and the manual) | while developing, `checks.sh file` and `checks.sh quick <stage>`; on the head that folds, on a compute node, what `checks.sh affected <base> --run` runs, with the readings of *The tool tier* below | 60 s per stage's quick tests; the suites of the stages whose logic changed |
| Programs unchanged | a change to `src/` or `config/` that alters no program (moved or renamed files, comments, build files) | both builds; each program compared with the milestone program on one host (checksum, or `skill/stages/validate/scripts/fn_identity.py` where the link order moved); no runs | minutes |
| Solver | every other change to `src/` or `config/` | the production and debug builds ([build](../build/SKILL.md)); a first execution of new code and new rows on a compute node before the review; the core set whole: the AMR `core.list` against the last milestone snapshot, each arm from its own tree where a deck key is renamed or removed, the verify `core.list` on the candidate; the core rows flagged `d` under the debug build; a shared-core change (below) adds the short restart of the maintained decks. A core row that reads DIFFERS is the stated intent of the landing (next row) or a finding | 30 min of one node; the short restart about 15 more, 45 where a trunk is written, 75 where the frame form is raised |
| Solver, results moved by intent | the solver tier, where the issue's plan states that results move | the solver tier, then steps 1 to 5 below | about 2 node-hours more |
| Extended reading | due (below) | all four lists whole, a one-program reading; the physics gates; the debug build over every row flagged `d`; the pattern-filled allocation passes; the short restart of the maintained decks; a cost reading ([perf](../perf/SKILL.md)) | 6 node-hours |

**The tool tier.** On the head that folds, `checks.sh affected <base> --run` runs, in each
stage's postures, the following. A stage whose logic or data format changed runs its whole
suite (a change of a file other than its test modules, a `conftest.py`, helper or fixture
under `tests/` included) and the changed test modules its slow list names; the others run in
its quick tests. A stage whose Python changed in comments or docstrings alone, which the tool
finds by the syntax tree, runs the targeted reading instead. So does a stage whose change only
removes a retired key, file or option (its rows, branches, readers), declared with
`--removal <stage> --why <text>`. The targeted reading runs the stage's quick tests, its
changed test modules, those that import or name a changed file other than one changed in
comments alone, its text readers where comments or docstrings changed and, declared, its
fixture holders. The plan and the summary print the declaration and each line added outside
`tests/`, as `checks.sh affected <base> --removal ...` without `--run` prints them. The review
reads those lines against the diff; a line the removal does not entail voids the declaration.
Every other stage runs its quick tests; of this tier, a change confined to `src/`, `config/`
or `doc/` other than pages takes those alone. The changed behaviour is read on the inputs it
affects; for the report stage, its fixtures and browser modes,
[developing.md](../report/reference/developing.md) states how. A changed manifest row runs
once on compute, a one-program reading.

A change that moves results by intent:

1. A mechanism statement, written before the runs: the term that changes, the expected sign,
   where it acts, its estimated size.
2. A discriminating certificate where one can exist: the changed form passes it and the form
   it replaces fails it, that form held in the test or verify program, never as a branch or
   word of the solver. Where both pass, the change is a modelling choice, stated to the owner
   as a decision.
3. The moved core rows, listed with the size of each move (the AMR runner's `AMR_REBASE`
   with `AMR_REBASE_WHY`), each inside the directories the change edits or where the mechanism
   statement predicts it; a moved row that neither covers is a finding. The list and its reason go into the commit message summary.
4. The rows of the extended lists whose stratum comment names a directory the change edits
   (twins with bounds, layout pairs, restart chains, conservation rows); they need no
   earlier program. A change to a directory no stratum names (`src/driver/`, `src/grid/`,
   `src/lib/`, `config/`) takes every group of both extended lists; a change to a program of
   `src/verify/` or `src/tools/` takes the rows that run that program (column 3 of
   `verify.tsv`; a program no row runs takes none). A change that removes a deck key or
   option takes, in place of the groups its directories name, the rows whose effective value
   of it changes, the rows that state it, and the rows of the programs it edits; its other
   edits are read OLD against NEW on the core set and the rows that reach each changed
   branch.
5. Where a production path is reached, one bounded window of NZ2D W3, read against the noise
   floor (a twin of the same reading under a change meant to move nothing, a second rank
   layout without the determinism posture) and the registered resolution sensitivity
   ([convergence.md](../grid/reference/convergence.md)). Within the floor: accepted. Above
   it, below the sensitivity and located where the mechanism statement predicts: accepted as
   an explained difference, its size recorded. Otherwise the landing stops for a reference
   test or a registered study. The window bounds the reach of a change; it is never read as
   accuracy and opens no convergence ladder by itself.

**The shared core** is defined by what a change does, not by the files it touches: it changes
the order or layout of `u` or of a common block other than by regeneration from
`set_labels.f`, the message pattern or tags of an existing exchange round, the stage order of
the time loop, how a deck line is parsed, or the meaning of an existing header or frame row.
Not shared core: a key or header row added or removed through `set_labels.f`, a new exchange
round used only by an armed operator (checked by its tags against the roster
`doc/source/developer/exchanges.rst`), a new call in `step_sequence.f`. A shared-core change
takes its tier and, before the fold, the short restart of the maintained decks
([validate](../validate/SKILL.md), *The short restart*): the milestone against the candidate
at two rank counts, read by its `same` (the frames byte for byte). The full NZ2D W3 window of
step 5 runs only where a result moves or another stated reason requires it; where a result
moves by intent, that window decides and the comparison with the milestone is a report.

**Evidence and folds.** A reading is identified by its head and by what it reads: a solver
reading `src/`, `config/`, `skill/examples`, `skill/warmx/reference/fatal-tokens.tsv`, the
generators of `run_verify.sh` `GEN_ALLOW` with the modules they import, and
`skill/stages/validate` apart from its Markdown, its `tests/` and `entries.tsv` (the tool tier
and the lint read those) and what the extended reading alone runs
(`scripts/readings/extended_reading.sh`, the physics gates `scripts/*_gate/`); a tool reading
the stage's directory and each it imports. It stays valid for a later head where `git diff
--quiet <head read> <later head> -- <those paths>` (`':!*.md'` leaves the Markdown out) finds
no difference, and is cited; otherwise its tier runs again on the merged head. The lint always
runs on the head that folds, and the merge is always read (files both sides edit, names the
other side moved, constants both raised). A repair after the reading is read at its own tier.

**The extended reading** is due (a) when a solver landing folds and the local annotated tag
`extended-pass` is absent or its commit is dated more than seven days before the fold, (b) on
the exact commit from which results are published or the published W3 rows are restated (not the
core rows a landing names to `AMR_REBASE`), with one completion-length W3 run added and read as
[check-run](../check-run/SKILL.md) reads a run (its step rule and plausibility list). The session
whose fold makes it due runs it after the fold, records it on that landing's issue and moves the
tag, only to a descendant: `git tag -f -a extended-pass <commit> -m <comment URL>`. A failure is
recorded on the open issue that already holds it, else filed as an issue and located by
bisection from the tag's previous commit; the tag moves all the same, the comment naming each
failure with its issue.
Content and commands: [validate](../validate/SKILL.md).

## Landing a change

1. Work on a branch or worktree and build; the change's tests and documents travel with it.
   A solver edit that renames a routine or rewrites a cited rule fails the citation gate of
   `checks.sh lint` by name: repair the citing text, or the block's fragments in
   `skill/stages/case-setup/scripts/citation_rules.py`.
2. Where documented behaviour changes, run
   `skill/stages/develop/scripts/doc_impact.py <range>` over [doc-map.yaml](doc-map.yaml):
   it lists the manual pages, skill documents and READMEs the change invalidates and the
   changed files no row maps. Update them (a recurring unmapped file earns a row) and build
   Sphinx on a compute node. A landing revises no manuscript.
3. Gate the head that folds at its tier (above), after the review's confirmed findings are
   repaired. The head that folds carries no word or key that restores a form it replaces and
   no code that refuses or converts what a removal leaves; a tool's reader of an earlier file
   format leaves once no committed fixture or open issue reads that format. A change after
   which a frame of the parent cannot be continued correctly (a stored field, header row or
   engine row it reads means something else, or the background it regenerates against the
   stored state differs) raises `CK_FRAME_FORM` of `checkpoint_io.f` by
   one, reads the refusal of the parent's frame in its first execution and says so in the
   message.
4. Fold to master by squash merge, fast-forward only, as one command under `flock` on
   `warmx-fold.lock` of the git common directory (`git rev-parse --git-common-dir`), so that
   two sessions do not fold at once; the message follows AGENTS.md, *Commits*, and cites its
   issues. Before the message carries `Closes #N`, the close-out of
   [github](../../github/SKILL.md) (procedure 5) is written for that issue.
5. For a landing that changes `src/` or `config/`: rebuild the main checkout and confirm that
   its programs match the gated binary.
6. After such a landing, snapshot the milestone programs from `src/`:
   `./snapshot_milestone.sh warmx grid_generation <each verify program of
   verify_battery/core.list>` writes the untracked `src/<prog>.<sha>` with `.spec` and `.prov`
   sidecars, the OLD arm of the next solver landing. It refuses a tree with an uncommitted
   tracked change: build and snapshot in a clean worktree of the commit, and copy the files
   once the programs compare equal.
7. Where the extended reading is due (above), run it after the fold and record it.
8. Push only on the owner's word.
9. Close each issue by the close-out of [github](../../github/SKILL.md) (procedure 5), and
   file every follow-up.

## A delegated campaign

A campaign of runs the owner has delegated (production or verification legs read on an
issue) is development work:

- Approval: one per campaign, citing the delegation (the issue comment), in the form of
  [stage-gate.md](../../warmx/reference/stage-gate.md); the stage gates of a user's case run
  do not apply to developer verification arms and batteries. A study's tranche
  ([papers](../../papers/SKILL.md)) is such a campaign when its approval records cite the
  owner's registration comment (the members) and the charter comment (the release under a cap).
- Compute hygiene: read a node's load before trusting a timing, pin workers to idle nodes,
  measure seconds per step before trusting a walltime, run a snapshot copy of a script a task
  executes (bash reads it by byte offset). Heavy work runs where AGENTS.md and the site
  profile say ([worker-queue.md](../run/reference/worker-queue.md)).
- A registered convergence reading follows
  [convergence.md](../grid/reference/convergence.md), sections 4 and 11.
- A delegated agent that waits for a run is told not to end its turn while the run is in
  flight.

## Review

One review round per landing, after the first execution, scaled to the diff: a few lenses, each
verifying its findings with quoted code (file and routine), then one refuter that reads the
merged list against the tree and drops what it cannot confirm. An audit takes the same form.

- Blocking: a defect the change introduces, or one of wrong-result or stop severity in the
  code it touches. A repair is re-checked by its own test (a code defect by a test that fails
  without the repair); a second round only when a repair changes the design.
- A small related finding is repaired in the landing where it stays inside the landing's tier
  and directories, else the filing threshold of [github](../../github/SKILL.md) decides; a
  cosmetic one needs no record.
- With each extended reading, one subsystem, in the order of the records of AGENTS.md,
  *Design invariants*, is read against its governing equations and its record; its findings
  of wrong-result or stop severity are filed.

A review executes nothing. A program, mode or manifest row that has never run is run once on
compute before its review round, a smoke task of the new rows alone: a first execution finds
what no reader reports (a deck class a routine refuses, a format that does not match its list,
a step at which a control cannot resolve).

## Session close

- Follow-ups filed as issues and resolved issues closed with their evidence
  ([github](../../github/SKILL.md)); nothing unresolved left only in a chat, a
  rig file or a commit message.
- An owner correction or a confirmed trap written, in this session, into the file the next
  agent reads: AGENTS.md for a rule of every task, a stage SKILL.md or a record's *Rules*
  block for a local one, the site profile for a site fact
  ([knowledge-map.md](../../warmx/reference/knowledge-map.md) indexes the homes; a new home
  gets its row). An unconfirmed observation becomes an issue.
- Anything this session added under `skill/` that serves only one issue removed or moved to
  the rig; what the landing made obsolete removed (the curation rule of AGENTS.md).
- An accepted case considered for the example library
  ([skill/examples/README.md](../../examples/README.md)).
- `checks.sh lint` clean.

## Checks

```bash
skill/stages/develop/scripts/checks.sh --list                 # what each tier runs, suites found
skill/stages/develop/scripts/checks.sh lint                   # structural checks; login node admissible
skill/stages/develop/scripts/checks.sh file <test file> [pytest args]  # ONE test file; login node admissible
skill/stages/develop/scripts/checks.sh quick NAME [NAME ...]  # test files minus tests/slow.list; ONE on a login node
skill/stages/develop/scripts/checks.sh affected <base> [--run] [--removal NAME ... --why TEXT]  # what a change since <base> takes
skill/stages/develop/scripts/checks.sh suites [NAME ...]      # stage suites; compute node only
skill/stages/develop/scripts/checks.sh measure [--jobs N] [NAME ...]  # each test file alone; compute node only
```

The interpreter is `$WARMX_PYTHON` (the environment, else the site file, else
`python3`). `suites` runs every `tests/` directory in
parallel plus `report-js` (`node` on `PATH`), logs under `$CHECKS_OUT`;
the report and postprocess suites take their posture from `WARMX_REPORT_FIXTURES`,
`WARMX_REPORT_BUNDLES`, `WARMX_DIAG_RECORDS` (unset: the plain posture). `suites` refuses a
login node and a tree without a commit. `file` runs one test file (`<file>::<test>` selects
inside it) from its stage directory with the suites' options and a private `TMPDIR`, and
refuses a further bare argument pytest would collect. `quick` runs a stage's test files minus
those of its generated `tests/slow.list`: a file's seconds are its wall run alone less the stage's
start-up, and the files taken smallest first up to 45 s with the start-up are quick, the rest
listed (`measure` on a compute node, then `scripts/quick_tests.py write <its output>`; redo on a
stale entry or a run above 60 s). Exit: 0 passed, 1 failed, 2 usage or refusal.

The project hook (`.claude/settings.json`) runs `skill/warmx/scripts/agent_guard.py` before
every shell command, edit and write and refuses, naming the rule: `git checkout --`, `git
restore` or `git stash` over uncommitted work; on a login node a solver or verify run, a test
run of a directory, several files or a whole-suite file, `checks.sh suites`, `quick` of several
stages, `measure`, Sphinx, a battery runner without `--dry-run`, a report build and the browser check; an
AI attribution in a commit message; a hand edit of a generated file. Without hooks, the text of
AGENTS.md holds.
