# The WARM-X skill system

`skill/` holds the operating knowledge of WARM-X in a form a coding agent can execute and a person
can read: procedures, checked command-line tools, reference pages and a library of example cases.
With it an agent (Claude Code, Codex) takes a request stated in plain language to a simulation that
was specified, approved, run and checked, and takes a change of the code to a verified commit. The
physical decisions stay with the user; scripts check the mechanical steps at the costly transitions.

This page is the orientation for a new reader. It states each idea once and links to the one file
that holds the detail. An agent does not load it: an agent starts from
AGENTS.md.

[What it does](#what-it-does) · [Quick start](#quick-start) · [Layout](#layout) ·
[How it works](#how-it-works) · [Configuration](#configuration) ·
[Extending and maintaining](#extending-and-maintaining) · [Where to look](#where-to-look)

## What it does

WARM-X is a compressible atmospheric-wave solver (Fortran, MPI). A run reads a mesh and a **deck**
(`warmx.inp`, a text file of many interdependent keys) in a **run directory** and executes on an
HPC allocation. The skill system answers five problems of operating and developing such a code
through an agent:

| Problem | Mechanism |
|---|---|
| A deck can be valid, run to completion and still hold a physical value nobody chose | A **case specification** records every physical value with its origin; a script refuses a value without one, and the deck is generated from the specification |
| A run is costly and hard to reverse | **Stage gates**: plan, execute, report with numbers, stop for the user's approval; a script checks the approvals before a launch |
| An agent's context is limited | **Layered loading**: one short rule file always, one procedure per task, references by section, tools executed instead of read |
| A solver change can move results nobody intended | **Verification tiers** chosen by the changed paths, one review round, one sequence for landing a change on `master` |
| Knowledge degrades into copies and history | **One home per fact**, structural lints, generated files; decisions and measurements go to the issue tracker |

Two people appear below: the **user**, who requests a case and approves its stages, and the
**owner** of the repository, who decides its policies and every push. They may be one person.

### The skills

A skill is a directory with a `SKILL.md`: a procedure for one kind of task, with the tools and
references that task needs. The skills cover three kinds of work; each kind has one entry skill.

| Skill | Use it to | Main tools |
|---|---|---|
| **Running a case** | | |
| [warmx](warmx/SKILL.md) (entry) | Take a request to a confirmed case specification and route it through the stages | `spec_check.py` |
| [build](stages/build/SKILL.md) | Compile the programs; check the toolchain of a new machine | `detect_env.sh` |
| [grid](stages/grid/SKILL.md) | Stage a run directory; author, build and review its mesh | `gen_mesh.py`, `parse_stretching.py`, `plot_grid.py` |
| [case-setup](stages/case-setup/SKILL.md) | Generate and validate the deck | `gen_deck.py`, `validate_deck.py` |
| [assimilation](stages/assimilation/SKILL.md) | Build input files from external data or models (winds, gas, surface forcing, ion inputs) | `build_background.py`, `idealized_background.py`, `warmx_surface.py` |
| [run](stages/run/SKILL.md) | Launch, chain across batch jobs, restart | `preflight.sh`, `launch_check.py`, `gen_batch.sh` |
| [check-run](stages/check-run/SKILL.md) | Decide whether a run progresses, completed, is intact and plausible | `run_health.sh`, `check_outputs.py` |
| [debug](stages/debug/SKILL.md) | Find why a run failed and whether the cause is the case or the code | `triage.sh` |
| [postprocess](stages/postprocess/SKILL.md) | Turn output into checked numbers, figures and movies | `warmx_diag.py`, `plot_vtk.py`, `compute_psd.py` |
| [report](stages/report/SKILL.md) | Build and serve the browser report of a run or a comparison | `warmx_report.py` |
| [perf](stages/perf/SKILL.md) | Measure and reduce the cost of a correct run | a procedure and its references |
| **Changing the repository** | | |
| [develop](stages/develop/SKILL.md) (entry) | Make any change: what to read, where to work, how much to verify, how to land | `checks.sh`, `doc_impact.py` |
| [validate](stages/validate/SKILL.md) | Certify a solver change against references and exact properties | `amr_battery/run_battery.sh`, `verify_battery/run_verify.sh` |
| [github](github/SKILL.md) | Recall, file, update and close issues: the project record | the `gh` forms of its reference |
| **Writing** | | |
| [papers](papers/SKILL.md) (entry) | Keep a manuscript's claims, numbers and figures bound to evidence; run a study | `check_manuscript.py`, `ms_triage.py` |

## Quick start

### 1. Configure, once per machine

```bash
bash skill/stages/build/scripts/detect_env.sh      # read-only: reports the compiler, MPI and Python it finds
```

The solver needs a Fortran compiler with MPI; build it as [build](stages/build/SKILL.md) states.
On a new site, copy the site template and fill it ([Configuration](#configuration)). The deck and
run checkers need only a bare `python3` (3.6 or newer) and the analysis tools numpy
([prerequisites](../doc/source/user/prerequisites.rst)); `checks.sh`, which runs the lints and
test suites, refuses an interpreter older than 3.9.

- **Claude Code**: open the repository root and accept the workspace trust dialog, after which the
  project hook is active. The skills are listed as `warmx-<name>`; the entry skill is `warmx-case`.
- **Codex** and other agents: no setup. They read `AGENTS.md`, which names the file to read first.
  They have no hook: the rules of `AGENTS.md` hold as text.

### 2. Ask

State the task in plain language. The agent selects the skill by its description; in Claude Code a
slash command selects it explicitly.

| Request | Skill that takes it |
|---|---|
| "Set up and run a 2-D gravity-wave packet, 20 km horizontal wavelength, in an isothermal column." | `/warmx-case` |
| "Is the run in `<run_dir>` nominal?" | `/warmx-check-run` |
| "The run in `<run_dir>` stopped. Find the cause." | `/warmx-debug` |
| "Build the browser report of `<run_dir>` and compare it with `<baseline>`." | `/warmx-report` |
| "Add a deck key that scales the sponge strength." | `/warmx-develop` |

For a new case, the [request form](stages/case-setup/reference/user-prompt-template.md) states
the high-impact choices in one message; a field left blank becomes a question.

### 3. What to expect

A case request proceeds as a sequence of stops. An illustrative exchange (`Packet2` is a shipped
example; `ic_packet x column` names its excitation and its background):

```text
You    Set up a 2-D gravity-wave packet: 20 km wavelength, amplitude 0.1, isothermal 300 K column,
       200 km wide, from the ground to 96 km.
Agent  Nearest example: Packet2 (ic_packet x column). Proposed, for you to pick: a resolution of
       250 m (80 points per wavelength), a uniform background wind, the sponge layers. ...
       Case specification written and checked: no value without a stated origin. Confirm?
You    Yes.
Agent  PLAN (grid): run grid_generation, a few seconds. ...
       RESULT: PASS. 800 x 1 x 384, dx = dz = 250 m, no stretching, grid.dat written.
       Please check that the domain covers the packet's path.
       Approve to proceed to case-setup? Nothing else runs until you reply.
```

The same pattern repeats at the launch, after the first steps, at the run check and at the
analysis. "Just run it" does not skip a stop.

### Using the tools directly

Each command-line tool states its usage in its header or under `--help`. A run directory lies
outside the checkout.

```bash
S=skill/stages
python3 $S/case-setup/scripts/validate_deck.py <run_dir>/warmx.inp <run_dir>/grid.inp  # check any deck
python3 $S/run/scripts/launch_check.py <run_dir> warmx.inp 8     # does a rank count fit the deck?
bash    $S/check-run/scripts/run_health.sh <run_dir>             # status of a run in progress
python3 $S/check-run/scripts/check_outputs.py <run_dir>          # completion and output integrity
bash    $S/debug/scripts/triage.sh <run_dir>                     # the evidence bundle of a failed run

# a first hands-on step: stage and audit the Packet2 example, print its gated launch command
bash skill/examples/Packet2/run_example.sh --run-dir <run_dir> --src <repo>/src --no-launch
```

The whole case workflow by hand, command by command with what each gate shows:
[the Packet2 worked example](examples/Packet2/README.md#worked-example-the-case-workflow).

## Layout

```text
skill/
├── warmx/         the entry skill of the case workflow, and what every skill shares
│   ├── SKILL.md       the case model, the routing table, the intake, the stage order
│   ├── reference/     knowledge map, gate protocol, design records, parameter catalogs, site profile
│   └── scripts/       specification check, structural lints, the agent guard, the site loader
├── stages/        one skill per stage
│   ├── build/  grid/  case-setup/  assimilation/  run/  check-run/     a case, in order
│   ├── debug/  postprocess/  report/  perf/                            on failure, after a run, on cost
│   └── develop/  validate/                                             changing and certifying the code
├── github/        the issue tracker as the project record
├── papers/        manuscripts and research studies
└── examples/      curated example cases: inputs only, one per workflow pattern
```

A skill directory holds `SKILL.md` and those of the other parts it needs:

| Part | Holds | Loaded |
|---|---|---|
| `SKILL.md` | Front matter (`name`, and a `description` of when to use the skill and when not), then the procedure | The description in every session; the body when the skill is invoked |
| `reference/` | Stable facts and longer procedures, written to be read by section | On demand |
| `scripts/` | The tools that perform or check a step | Executed, seldom read |
| `tests/` | The pytest suite of those tools | By `checks.sh` |
| data files | Schemas, registries and manifests the tools read (`case_model.yaml`, `battery.tsv`, `doc-map.yaml`) | By the tools |

Four entries outside `skill/` complete the system: [AGENTS.md](../AGENTS.md) (the rules of every
task), [CLAUDE.md](../CLAUDE.md) (Claude Code specifics), `.claude/skills/` (generated pointers
that list each skill in Claude Code) and `.claude/settings.json` (the project hook).

## How it works

### Routing and loading

AGENTS.md sends each request to one of the three entry skills, and an entry skill names the
skills that follow. Each description ends with its boundary (run: "Not for ... a run that failed
(use debug)"), so the choice between neighbouring skills is stated, not inferred. An agent loads
only what the step in hand needs:

1. **Always**: `AGENTS.md`, held under a byte ceiling, and the one-line description of each skill.
2. **Per task**: the `SKILL.md` of the skill in use, also under a ceiling.
3. **On need**: one section of a reference; before a solver edit, the *Rules* block of the
   subsystem's design record.
4. **Never loaded**: the scripts, which are executed and print what they checked.

### The case workflow

```mermaid
flowchart LR
    Q([request]) --> I["intake<br/>case-spec.json"]
    I --> B["build<br/>once per machine"]
    B --> G["grid<br/>grid.dat"]
    G --> C["case-setup<br/>warmx.inp"]
    C --> R[run]
    C -.->|when needed| A[assimilation]
    A -.-> R
    R --> K[check-run]
    K --> P[postprocess]
    P --> W[report]
    R -.->|on failure| D[debug]
    K -.->|on failure| D
```

**Intake** turns the request into a case specification in six steps: orient, place the case on its
two axes (one or more excitations and one background, plus optional packages), anchor on the
nearest example, elicit, check, confirm
([warmx](warmx/SKILL.md#intake--from-request-to-a-confirmed-case-spec)). Nothing is built or run
before the user confirms. **The grid precedes the deck** because the mesh fixes the dimensions the
deck reads. Build runs on the first use of a machine and after a source change; assimilation runs
only when the case reads an input file built outside the solver. On a failure, debug decides
whether the cause is the case or the code and returns to the stage that owns it (grid, case-setup
or run), or to develop.

| Stage | Writes | Stops for approval |
|---|---|---|
| intake | `case-spec.json` | Yes: the confirmation of the science |
| build | `warmx`, `grid_generation` | Yes |
| grid | `grid.inp`, `grid.dat` | Yes; the approval is recorded in `.stage_ledger.json` |
| case-setup | `warmx.inp` | No: the run gate compares the deck with the specification |
| assimilation | `background.neutral`, `boundary.surface`, the ion input files | When the case needs it |
| run | `history.out` (the table of diagnostics per step), field output, checkpoint frames for a restart | Yes: before the launch and after the first steps |
| check-run | a verdict on the run | Yes |
| postprocess | numbers, figures, movies | Yes |
| report | a browser report | No: advisory, it never changes a verdict |

**The gate protocol** is the same at every stop: PLAN (what will run, the expected product, the
cost), EXECUTE, RESULT (`PASS`, `PARTIAL` or `FAIL` with the numbers, and what a person should
look at), STOP until the user replies ([stage-gate.md](warmx/reference/stage-gate.md)).

### The development workflow

1. Recall the open issues of the area; read the *Rules* block of the
   design record before a solver edit.
2. Work on a branch or worktree; task files (runs, logs, one-off scripts) stay in a temporary
   campaign directory outside the repository.
3. Verify at the tier the changed paths select: the lint for text, the stage suites for tools, both
   builds and a fixed core set of verification runs for the solver, more where results move by
   intent ([tiers](stages/develop/SKILL.md#verification-tiers)).
4. One review round, then the landing: the change enters `master` as one commit, and it is pushed
   only on the owner's word ([landing](stages/develop/SKILL.md#landing-a-change)).
5. Close the session: results and decisions on their issues, follow-ups filed, each lesson written
   where the next agent reads.

### Who decides what

| Decision | Decided by |
|---|---|
| A physical parameter that defines the experiment (domain, defining scales, background) | The user: never defaulted |
| A physical parameter with a defensible default (resolution, stretching) | The agent proposes with the consequence; the user picks |
| A mechanical value (dimensions, flags a choice implies, the rank count) | The agent; a script verifies it |
| Proceeding past a gated stage | The user, in a separate turn, or a recorded delegation by the owner |
| A routine technical question of a change | The agent, recorded on the issue with options and evidence |
| A decision that materially changes scientific behaviour or needs an owner policy; a push | The owner |

The first three rows are the [three decision tiers](stages/case-setup/SKILL.md#the-three-decision-tiers-canonical);
the last two are `AGENTS.md`, *Decisions* and *GitHub Issues*.

### What code checks

The protocol is mostly a written obligation of the agent. Code checks the parts below. None is a
lock (a bare `mpirun` skips the run gate; the hook exists in Claude Code alone and does not read
the scripts a command runs), so the written rules bind throughout.

| Guard | Refuses |
|---|---|
| `spec_check.py` | A specification with a physical value of no stated origin, or an unasked required field |
| `gen_deck.py`, `validate_deck.py` | A missing high-impact field, an unknown key, an illegal combination, a value out of range |
| `spec_gate.sh` (through `preflight.sh` and the batch scripts) | A launch without a confirmed and clean specification, a deck that matches it and an approved grid |
| `launch_check.py` | A rank count the solver would stop on |
| `agent_guard.py` (the project hook) | Heavy work on a login node; `git checkout --`, `git restore` or `git stash` over uncommitted work; an AI attribution in a commit message; a hand edit of a generated file |
| `check_skillset.py` (in `checks.sh lint`) | Broken links, malformed front matter, files over their ceilings, stale pointers, inconsistent manifests |

### Where information lives

- **The repository** states what is true now: procedures in `SKILL.md`, facts in `reference/`,
  designs in the records `warmx/reference/arch-*.md`.
- **The issue tracker** holds what was decided, measured and found, and the open work.
- **The run directory** holds the state of a case: the specification, the ledger of approvals, the
  manifest of a chained run, the output.
- **A campaign directory** holds the task files of one piece of development work; nothing tracked
  reads it.

The knowledge map names the one home of each topic.

## Configuration

Site facts (interpreters, modules, MPI prefixes, queues, data roots) are data in one file per
site, never values inside a tool.

```bash
cd skill/warmx/reference
cp site-template.env site-<name>.env      # fill WARMX_SITE_HOSTS, WARMX_PYTHON, WARMX_COMPUTE_HOSTS, ...
```

- The file whose `WARMX_SITE_HOSTS` matches the host is selected; `WARMX_SITE_ENV` names one
  explicitly; a variable already in the environment wins.
- Where a key is unset, the tool that needs it stops with a message naming the key, or skips by
  name the rows that need it.
- A site also writes `site-<name>.md` with its explanations and pitfalls
  ([site-vega.md](warmx/reference/site-vega.md) is a filled example). No credential enters either.

## Extending and maintaining

| To add | Do |
|---|---|
| A lesson (a rule, a trap, a fact) | Write it into the home its kind names: [where a lesson goes](warmx/reference/knowledge-map.md#where-a-lesson-goes) |
| A tool | A script under the owning skill's `scripts/`, its header stating the recurring task and usage, with a test under `tests/` |
| A reference | A page under the owning skill's `reference/`, linked from its `SKILL.md`, with a row in the knowledge map |
| A deck parameter | Follow [parameters.rst](../doc/source/developer/parameters.rst) end to end; the schema, template and catalog are regenerated |
| An example case | Meet the [curation policy](examples/README.md#curation-policy): the essential inputs and a README, never run output; lint with `skill/warmx/scripts/check_examples.py` |
| A site | A `site-<name>.env` and `site-<name>.md` pair ([Configuration](#configuration)) |
| A skill | A directory `skill/<name>/` or `skill/stages/<name>/` with a `SKILL.md` whose `name` is the directory and whose `description` states use and boundary within the lint's length limit; then `python3 skill/warmx/scripts/check_skillset.py --write-pointers`, a row in the knowledge map, a row in [the skills table](#the-skills) of this page and, for a case stage, in the stage table of [warmx](warmx/SKILL.md#stages-and-ordering) |

Check a change before committing it:

```bash
skill/stages/develop/scripts/checks.sh lint                  # structural checks, under a minute
skill/stages/develop/scripts/checks.sh file <test file>      # one test file
skill/stages/develop/scripts/checks.sh quick <stage>         # one stage's quick tests
skill/stages/develop/scripts/checks.sh affected <base>       # what the change since <base> takes
```

The whole suites run on a compute node ([checks](stages/develop/SKILL.md#checks)).

The rules that keep the system small:

- **Curated, not an archive.** History stays in git, readings on issues, one-off files in the
  campaign directory. Prefer refining a file to adding one (`AGENTS.md`, *Skill curation*).
- **One home.** A fact is stated in one file and linked from the others; an index holds no content
  ([knowledge map](warmx/reference/knowledge-map.md)).
- **Generated files are regenerated.** The parameter schema, the catalog, the pointers under
  `.claude/skills/` and every file headed GENERATED come from a generator.
- **Ceilings.** `AGENTS.md`, `CLAUDE.md` and every `SKILL.md` have a byte ceiling: text enters them
  only for an error an agent would not find cheaply at the moment of need.
- **Repository writing style.** Neutral scientific language (`AGENTS.md`, *Repository writing style*).

## Where to look

| For | Read |
|---|---|
| The home of any topic | [knowledge-map.md](warmx/reference/knowledge-map.md) |
| The case model and the routing of a request | [warmx](warmx/SKILL.md#routing-categories) |
| The approval protocol in full | [stage-gate.md](warmx/reference/stage-gate.md) |
| The case specification | [case-spec.md](stages/case-setup/reference/case-spec.md) |
| The example cases and the validation status of each case path | [examples/README.md](examples/README.md) |
| Every deck key | [warmx-inp-parameters.md](warmx/reference/warmx-inp-parameters.md) |
| The programs and their files | [executables.md](warmx/reference/executables.md) · [file-flow-and-invariants.md](warmx/reference/file-flow-and-invariants.md) |
| Terms | [glossary.md](warmx/reference/glossary.md) |
| Compute nodes and the worker queue | [worker-queue.md](stages/run/reference/worker-queue.md) |
