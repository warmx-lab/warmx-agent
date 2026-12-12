<h1 align="center">The WARM-X Skill System</h1>

<p align="center"><strong>Agent-assisted atmospheric-wave simulation and solver development</strong></p>

The WARM-X Skill System gives Claude Code and Codex the procedures, command-line tools, technical references, and example cases they need to work with WARM-X. Start with a plain-language request and work through case specification, approval, HPC execution, and verification. For solver changes, follow a verification workflow that leads to a reviewed commit.

Researchers choose the physics and approve gated stages. Scripts record where physical values came from and check artifacts such as the mesh and input deck before a run launches. Repository rules and agent entry points are documented in [AGENTS.md](../AGENTS.md).

<p align="center">
  <a href="#what-it-does">What it does</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#layout">Layout</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#configuration">Configuration</a> ·
  <a href="#extending-and-maintaining">Extending and maintaining</a> ·
  <a href="#where-to-look">Where to look</a>
</p>

<p align="center">
  <img src="assets/WARM-X-Agent.jpeg" width="95%" alt="Workflow diagram for the WARM-X Skill System">
  <br>
  <em>Figure 1. The WARM-X workflow from a research request through case setup, execution, and verification.</em>
</p>

<p align="center">
  <img src="assets/WARM-X%20New%20Zealand%20Simulation%20Terminal.png" width="95%" alt="Terminal screenshot of the WARM-X Skill System running the New Zealand simulation case">
  <br>
  <em>Figure 2. Running the New Zealand simulation case with the WARM-X Skill System in a terminal.</em>
</p>

## What it does

WARM-X is a compressible atmospheric-wave solver written in Fortran and parallelized with MPI. A simulation runs on an HPC allocation and reads its mesh and **input deck** from a dedicated run directory. The deck, `warmx.inp`, contains interdependent keys that define the case.

| Challenge | How WARM-X addresses it |
|---|---|
| Trace the physical choices behind a run | The **case specification** records the origin of each physical value. A script rejects entries without a stated origin, and the deck is generated from the specification. |
| Review costly steps before committing HPC resources | At **stage gates**, the agent presents a plan, executes the step, reports numerical results, and pauses for approval. A script checks the required approvals before launch. |
| Keep the agent's context focused | The agent loads a short rule file, the procedure for the current task, and relevant reference sections. It runs tools and uses their reported results. |
| Detect unintended changes in solver results | Changed paths determine the **verification tier**. A single review round precedes a standard procedure for landing on `master`. |
| Keep project knowledge current | Each fact has one authoritative source. Structural checks and generators keep the skill system consistent. The issue tracker records decisions and measurements. |

The **user** requests a case and approves its stages. The repository **owner** sets policy and authorizes each push. One person may fill both roles.

### The skills

Each skill is a directory whose `SKILL.md` defines a procedure and points to the tools and references it uses. Start with **warmx** to run a case, **develop** to change the repository, or **papers** to work on a manuscript or research study.

| Skill | Use it to | Main tools |
|---|---|---|
| **Running a case** | | |
| [warmx](warmx/SKILL.md) (entry) | Take a request to a confirmed case specification and route it through the stages | `spec_check.py` |
| [build](stages/build/SKILL.md) | Compile the programs and check the toolchain on a new machine | `detect_env.sh` |
| [grid](stages/grid/SKILL.md) | Stage a run directory and design, build, and review its mesh | `gen_mesh.py`, `parse_stretching.py`, `plot_grid.py` |
| [case-setup](stages/case-setup/SKILL.md) | Generate and validate the deck | `gen_deck.py`, `validate_deck.py` |
| [assimilation](stages/assimilation/SKILL.md) | Build input files from external data or models (winds, gas, surface forcing, ion inputs) | `build_background.py`, `idealized_background.py`, `warmx_surface.py` |
| [run](stages/run/SKILL.md) | Launch, chain across batch jobs, and restart | `preflight.sh`, `launch_check.py`, `gen_batch.sh` |
| [check-run](stages/check-run/SKILL.md) | Assess run progress, completion, output integrity, and plausibility | `run_health.sh`, `check_outputs.py` |
| [debug](stages/debug/SKILL.md) | Find why a run failed and whether the cause is the case or the code | `triage.sh` |
| [postprocess](stages/postprocess/SKILL.md) | Turn output into checked numbers, figures and movies | `warmx_diag.py`, `plot_vtk.py`, `compute_psd.py` |
| [report](stages/report/SKILL.md) | Build and serve the browser report of a run or a comparison | `warmx_report.py` |
| [perf](stages/perf/SKILL.md) | Measure and reduce the cost of a correct run | a procedure and its references |
| **Changing the repository** | | |
| [develop](stages/develop/SKILL.md) (entry) | Scope, implement, verify, and land a repository change | `checks.sh`, `doc_impact.py` |
| [validate](stages/validate/SKILL.md) | Certify a solver change against references and exact properties | `amr_battery/run_battery.sh`, `verify_battery/run_verify.sh` |
| [github](github/SKILL.md) | Find, file, update, and close issues in the project record | the `gh` forms of its reference |
| **Writing** | | |
| [papers](papers/SKILL.md) (entry) | Run a study and tie manuscript claims, numbers, and figures to evidence | `check_manuscript.py`, `ms_triage.py` |

## Quick start

### 1. Configure, once per machine

```bash
bash skill/stages/build/scripts/detect_env.sh      # read-only: reports the compiler, MPI and Python it finds
```

Run the commands in this section from the repository root. WARM-X requires a Fortran compiler with MPI. Follow the [build procedure](stages/build/SKILL.md) to compile it. For a new HPC site, copy and fill out the site template in [Configuration](#configuration).

Deck and run checkers require Python 3.6 or later. Analysis tools also require NumPy. The `checks.sh` script runs the structural checks and test suites with Python 3.9 or later. [Prerequisites](../doc/source/user/prerequisites.rst)

- **Claude Code.** Open the repository root and accept the workspace trust dialog to activate the project hook. Skills appear as `warmx-<name>`. Use `warmx-case` to start a simulation.
- **Codex and other agents.** Open the repository root and follow `AGENTS.md`, which names the first file to read. The written rules govern these sessions without the Claude Code hook.

### 2. Ask

Describe the task in plain language and the agent selects a matching skill. In Claude Code, use a slash command to select a skill directly.

| Request | Skill that takes it |
|---|---|
| "Set up and run a 2-D gravity-wave packet, 20 km horizontal wavelength, in an isothermal column." | `/warmx-case` |
| "Is the run in `<run_dir>` nominal?" | `/warmx-check-run` |
| "The run in `<run_dir>` stopped. Find the cause." | `/warmx-debug` |
| "Build the browser report of `<run_dir>` and compare it with `<baseline>`." | `/warmx-report` |
| "Add a deck key that scales the sponge strength." | `/warmx-develop` |

For a new case, use the [request form](stages/case-setup/reference/user-prompt-template.md) to capture decisions that materially affect the simulation. The agent asks about any fields you leave blank.

### 3. What to expect

The exchange below uses the included `Packet2` example. The notation `ic_packet x column` identifies its excitation and background.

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

The agent pauses for approval before launch, after the first steps, at the run check, and after analysis. These stops apply even when the request is simply to run the case.

### Using the tools directly

Tool headers or `--help` describe usage. Replace `<run_dir>` with the path to a run directory outside the checkout and `<repo>` with the repository path.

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

To run the workflow by hand and see the evidence reported at each gate, follow the [Packet2 worked example](examples/Packet2/README.md#worked-example-the-case-workflow).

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

Each skill directory contains `SKILL.md` and the supporting files the procedure needs.

| Part | Holds | Loaded |
|---|---|---|
| `SKILL.md` | Front matter (`name`, and a `description` of when to use the skill and when not), then the procedure | Description in every session, full procedure when invoked |
| `reference/` | Stable facts and longer procedures, written to be read by section | On demand |
| `scripts/` | The tools that perform or check a step | Run as needed |
| `tests/` | The pytest suite of those tools | By `checks.sh` |
| data files | Schemas, registries and manifests the tools read (`case_model.yaml`, `battery.tsv`, `doc-map.yaml`) | By the tools |

Outside `skill/`, `.claude/skills/` holds the generated pointers Claude Code uses to list the skills, and `.claude/settings.json` defines the project hook. Repository-wide rules and Claude Code instructions live in [AGENTS.md](../AGENTS.md) and [CLAUDE.md](../CLAUDE.md).

## How it works

### Routing and loading

`AGENTS.md` routes each request to an entry skill, which identifies the procedures to use next. Skill descriptions explain when to hand off to another procedure. For example, a failed run goes to the debug skill.

1. **Every session** loads `AGENTS.md`, which has a byte limit, and each skill's one-line description.
2. **Each task** loads the relevant `SKILL.md`, which also has a byte limit.
3. **When needed**, the agent reads a specific reference section. Before editing the solver, it reads the **Rules** block of the subsystem's design record.
4. **At execution**, scripts run and report what they checked without loading their source into the agent's context.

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

During **intake**, the agent orients itself, classifies the case by excitation and background, selects the closest example, asks for missing choices, checks the specification, and requests confirmation. A case has one or more excitations and one background, with optional packages. The user confirms the specification before build or execution. [Intake procedure](warmx/SKILL.md#intake--from-request-to-a-confirmed-case-spec)

The mesh determines the dimensions used by the deck, so the grid stage comes first. Build runs on first use of a machine and after a source change. Assimilation runs when the case needs inputs prepared outside the solver. On failure, the debug skill traces the cause to the case or the code and routes the work to grid, case-setup, run, or develop.

| Stage | Writes | Stops for approval |
|---|---|---|
| intake | `case-spec.json` | Yes, to confirm the scientific choices |
| build | `warmx`, `grid_generation` | Yes |
| grid | `grid.inp`, `grid.dat` | Yes, recorded in `.stage_ledger.json` |
| case-setup | `warmx.inp` | No. The run gate compares the deck with the specification. |
| assimilation | `background.neutral`, `boundary.surface`, the ion input files | When the case needs it |
| run | `history.out` (the table of diagnostics per step), field output, checkpoint frames for a restart | Yes, before launch and after the first steps |
| check-run | a verdict on the run | Yes |
| postprocess | numbers, figures, movies | Yes |
| report | a browser report | No. The report summarizes the existing verdict. |

At each gate, the agent follows the same sequence. In **PLAN**, it states the action, expected output, and cost. It then runs the step (**EXECUTE**) and reports **RESULT** as `PASS`, `PARTIAL`, or `FAIL`, with measurements and items for the user to inspect. At **STOP**, it waits for the user's reply. [Stage-gate protocol](warmx/reference/stage-gate.md)

### The development workflow

1. Review open issues for the affected area. Before editing the solver, read the **Rules** block of the relevant design record.
2. Work on a branch or worktree. Keep runs, logs, and one-off scripts in a temporary campaign directory outside the repository.
3. Select verification by changed path. Run structural checks for text, stage suites for tools, and both builds plus the core verification runs for solver changes. Extend verification where the change intentionally alters results. [Verification tiers](stages/develop/SKILL.md#verification-tiers)
4. Complete one review round, land the change as one commit on `master`, and push after the owner authorizes it. [Landing a change](stages/develop/SKILL.md#landing-a-change)
5. Record results and decisions on the relevant issues, file follow-ups, and document each lesson where the next agent can find it.

### Who decides what

| Decision | Decided by |
|---|---|
| A physical parameter that defines the experiment (domain, defining scales, background) | The user supplies each defining value |
| A physical parameter with a defensible default (resolution, stretching) | The agent proposes a value and explains its effect. The user decides. |
| A mechanical value (dimensions, flags a choice implies, the rank count) | The agent determines the value and a script verifies it |
| Proceeding past a gated stage | The user, in a separate turn, or a recorded delegation by the owner |
| A routine technical question of a change | The agent, recorded on the issue with options and evidence |
| A decision that materially changes scientific behaviour, a policy decision, or a push | The owner |

The first three rows follow the [three decision tiers](stages/case-setup/SKILL.md#the-three-decision-tiers-canonical). The final two follow the **Decisions** and **GitHub Issues** sections of `AGENTS.md`.

### What code checks

The written protocol applies throughout the workflow. The checks below run at specific entry points. A direct `mpirun` bypasses the run gate. The project hook runs in Claude Code and checks the command without inspecting the scripts that command invokes.

| Guard | Refuses |
|---|---|
| `spec_check.py` | A specification with a physical value of no stated origin, or an unasked required field |
| `gen_deck.py`, `validate_deck.py` | A missing high-impact field, an unknown key, an illegal combination, a value out of range |
| `spec_gate.sh` (through `preflight.sh` and the batch scripts) | A launch without a confirmed and clean specification, a deck that matches it and an approved grid |
| `launch_check.py` | A rank count the solver would stop on |
| `agent_guard.py` (the project hook) | Heavy work on a login node, `git checkout --`, `git restore` or `git stash` over uncommitted work, AI attribution in commit messages, and manual edits to generated files |
| `check_skillset.py` (in `checks.sh lint`) | Broken links, malformed front matter, files over their ceilings, stale pointers, inconsistent manifests |

### Where information lives

- **The repository** holds current procedures in `SKILL.md`, technical facts in `reference/`, and design records in `warmx/reference/arch-*.md`.
- **The issue tracker** holds what was decided, measured and found, and the open work.
- **The run directory** holds the specification, approval ledger, chained-run manifest, and output for a case.
- **A campaign directory** holds temporary files for one development task. Tracked files are independent of it.

The knowledge map names the one home of each topic.

## Configuration

Each HPC site has a profile for interpreters, modules, MPI prefixes, queues, and data roots. Tools read these values from the profile. To configure a site, copy the template from the repository root and fill in the site-specific values.

```bash
cd skill/warmx/reference
cp site-template.env site-<name>.env      # fill WARMX_SITE_HOSTS, WARMX_PYTHON, WARMX_COMPUTE_HOSTS, ...
```

- The loader selects the profile whose `WARMX_SITE_HOSTS` matches the host. Set `WARMX_SITE_ENV` to choose a profile explicitly. Existing environment variables take precedence.
- If a key is unset, the tool names the missing key and stops, or reports and skips the rows that depend on it.
- Document site-specific details and pitfalls in `site-<name>.md`. Keep credentials out of both files. [Example site profile](warmx/reference/site-vega.md)

## Extending and maintaining

| To add | Do |
|---|---|
| A lesson (a rule, a trap, a fact) | Use the source assigned to that type of lesson. [Where a lesson goes](warmx/reference/knowledge-map.md#where-a-lesson-goes) |
| A tool | A script under the owning skill's `scripts/`, its header stating the recurring task and usage, with a test under `tests/` |
| A reference | A page under the owning skill's `reference/`, linked from its `SKILL.md`, with a row in the knowledge map |
| A deck parameter | Follow [parameters.rst](../doc/source/developer/parameters.rst) through regeneration of the schema, template, and catalog |
| An example case | Include the essential inputs and a README, keep run output outside the repository, and lint with `skill/warmx/scripts/check_examples.py`. [Curation policy](examples/README.md#curation-policy) |
| A site | A `site-<name>.env` and `site-<name>.md` pair ([Configuration](#configuration)) |
| A skill | Create `skill/<name>/` or `skill/stages/<name>/` with a `SKILL.md`. Match its `name` to the directory and describe its use and scope within the lint's length limit. Run `python3 skill/warmx/scripts/check_skillset.py --write-pointers`. Add rows to the knowledge map and [the skills table](#the-skills). For a case stage, also update the [warmx stage table](warmx/SKILL.md#stages-and-ordering) |

Use these checks before committing a change.

```bash
skill/stages/develop/scripts/checks.sh lint                  # structural checks, under a minute
skill/stages/develop/scripts/checks.sh file <test file>      # one test file
skill/stages/develop/scripts/checks.sh quick <stage>         # one stage's quick tests
skill/stages/develop/scripts/checks.sh affected <base>       # what the change since <base> takes
```

Run the full suites on a compute node. [Checks](stages/develop/SKILL.md#checks)

Keep the skill system concise and current.

- **Curate the working set.** Keep history in Git, findings in issues, and one-off files in the campaign directory. Refine existing files where possible. See **Skill curation** in `AGENTS.md`.
- **Use one authoritative source per fact.** Link other files and indexes to that source. [Knowledge map](warmx/reference/knowledge-map.md)
- **Regenerate derived files.** Use the generators for the parameter schema, the catalog, the pointers under `.claude/skills/`, and every file headed GENERATED.
- **Respect byte limits.** Reserve space in `AGENTS.md`, `CLAUDE.md`, and each `SKILL.md` for guidance that prevents mistakes an agent would struggle to detect at the point of use.
- **Repository writing style.** Neutral scientific language (`AGENTS.md`, **Repository writing style**).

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
