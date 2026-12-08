---
name: build
description: "Use to compile the WARM-X programs (configure, make, make depend), prove that a recompile happened, switch compile postures, snapshot milestone binaries, or check the toolchain on a new machine. Not for how much verification a change needs or for landing it (use develop); not for launching a run (use run)."
---

# build: compile the WARM-X programs

Every build runs in `src/` of the checkout; the commands below run there unless stated.
Everything here is generic. This site's bindings (module names, interpreters, paths) are
in the site profile ([`skill/warmx/reference/site-vega.md`](../../warmx/reference/site-vega.md),
*Toolchain*).

## New machine

Use this section on a machine or account whose toolchain is unknown, or when
`./configure` or `make` stops with `command not found`.

**Requirements.** A unix-like OS (Linux or macOS); `git`; `make`; `python3` 3.6 or newer
(the build tools `configure`, `syncHeader` and `make depend` use the standard library
alone); a Fortran compiler with an MPI library, reached through the wrapper `mpif90` (or
Cray `ftn`), and the launcher `mpirun`. `mpif90 --version` shows the compiler and the
MPI wrapper in one command. The production posture (below) was measured with gfortran and
Open MPI, the free reference toolchain; `configure`'s intel, pgi and cray branches write
optimization sets that were never measured. The skill tools need
more than the build tools (numpy for the postprocess and input tools, PyYAML 5.1 or newer
to regenerate the parameter schema; the list per tool group is in
`doc/source/user/prerequisites.rst`); the site profile names this site's interpreter.
On a new site, copy `skill/warmx/reference/site-template.env` to `site-<name>.env` and fill
it (`WARMX_SITE_HOSTS`, `WARMX_PYTHON`, `WARMX_COMPUTE_HOSTS`; on a workstation without a
login node, its own host name): the tools read their site bindings from it.

**Detect, read-only and without approval:**

- Workstation: `bash skill/stages/build/scripts/detect_env.sh` (from the repository
  root). Exit 0 is SATISFIED with each tool's version and path; exit 1 is NOT SATISFIED
  with, for every missing tool, why it is needed and the proposed install command. It
  installs nothing. What it cannot print (Homebrew as the prerequisite of its commands,
  netCDF, ParaView): [reference/check-local.md](reference/check-local.md).
- Module-managed cluster: query the module system only (`module list`,
  `module avail` or Lmod's `module spider`, `command -v make python3 git`); load nothing
  while detecting. The flow: [reference/check-hpc.md](reference/check-hpc.md); this site's
  exact loads: the site profile.

**Remediate only under approval**, in the DETECT, REPORT, APPROVE, ACT, VERIFY form of the
[stage-gate protocol](../../warmx/reference/stage-gate.md): show the literal commands,
wait for explicit approval of each batch, act, then run the detection again. Guardrails:
no `sudo`, passwords or credentials (print a privileged command for the user to run);
user-space installs only (Homebrew, conda, spack, a `$HOME` prefix); no silent edit of a
shell profile or module collection (persisting a load is a separate approval); a
`module load` lasts for the session only. After a compiler or MPI change, rerun
`./configure` and rebuild.

**Gate.** Only a remediation stops for approval. A clean detection reports the resolved
toolchain (version and path of each tool) and proceeds; after a remediation the RESULT
states the gap and how it closed. The stage ledger has no separate stage for this check:
its approval is recorded under the stage name `build` (see *Gate* below).

**The checkout.** An agent normally starts in a clone; cloning the private repository
(HTTPS token or SSH key) is `doc/source/user/install.rst`. The build tools are tracked in
`config/` and linked from `src/`, so a plain clone builds.

**Terrain cases** also need the elevation (DEM) store, provisioned once with
`skill/stages/grid/scripts/terrain_data.sh` (layout and subcommands in its header; the
per-case fetch: [grid/reference/terrain.md](../grid/reference/terrain.md)). Its `status`
is advisory: a missing store never fails the new-machine check. Never type, store or
print an Earthdata credential.

## Build

```bash
cd src
./configure        # once per tree, after the toolchain is loaded
make               # the solver (the default goal is warmx)
make grid_generation  # any program by name; make all_mpi | all_serial | all
```

- On a module-managed machine load the toolchain first and chain with `;`, never `&&`:
  Lmod can return nonzero and an `&&` chain then skips `make` without a message
  (`module load <compiler> <mpi>; cd src; make`).
- Run `make` from `src/`: from the repository root it does nothing.
- `configure` (python3, standard library) finds the compiler through `mpif90` (or `ftn`)
  and writes `compiler.spec` (the profile the `Makefile` includes), `compiler.opt` and
  `compiler.debug`. Run it after the toolchain is loaded, against the compiler that will
  build: it adds `-fallow-argument-mismatch` only when it detects gfortran 10 or newer, so
  a spec written against an older operating-system compiler cannot build the tree with
  the loaded one.
- What each program does and reads: [executables.md](../../warmx/reference/executables.md).

## Compile posture

`configure`'s gnu branch writes the production posture
`-fdefault-real-8 -O1 -finline-small-functions -ffp-contract=off -fcray-pointer -cpp -fallow-argument-mismatch`,
and `make opt` restores it; no edit follows `configure`. Two units keep scoped `-O3`
rules in `src/Makefile` (`ipot_band_kernels.f`, `imex_krylov_diffusion.f`).
`-ffp-contract=off` (production and debug, gnu only) keeps every expression out of
fused multiply-adds under any later ISA flag; with no `-march` it changes no object
beyond the recorded posture string ([measured baselines](../perf/reference/measured-baselines.md)). Byte identity of the planar configuration is certified on the gnu posture only.

- Never change flags in passing. A whole-tree `-O3` build is not byte-compatible with
  `-O1`: the loop vectorizer substitutes glibc libmvec `_ZGV*` transcendentals that round
  1 to 3 ULP differently from scalar libm. Probe a binary with `nm -u <bin> | grep -c _ZGV`
  (0 on the production posture); on an unlinked object use `objdump -dr` or `nm -u`, since
  `objdump -d` hides the calls. Changing the posture (an `-O` level, a scoped rule, an ISA
  flag) is a measured decision taken through [perf](../perf/SKILL.md). Rationale:
  `doc/source/user/build.rst`, *Optimization posture*; the scoped rules' audit: the
  comments of `src/Makefile`.
- `compiler.spec` is ignored by git and belongs to its tree: every clone and worktree has
  its own. A tree configured before the `-O1` posture, or a hand-edited spec, is a
  different arithmetic build; rerun `./configure` (after the toolchain load) and rebuild.
  `src/Makefile` warns at parse time when the spec matches neither `compiler.opt` nor
  `compiler.debug`. Confirm with `grep FFLAGS compiler.spec` before a certified build.
  Before comparing binaries from two trees, prove both postures:
  [validate](../validate/SKILL.md#arm-provenance-and-reading-a-difference).
- After a rerun of `./configure` that changes `compiler.spec`, `make` does not rebuild the
  objects compiled under the old flags: `rm -f *.o *.mod`, `make all`, then
  `find . -maxdepth 1 -name '*.o' ! -newer compiler.spec` must print nothing.

**Debug profile.** `make debug` and `make opt` copy `compiler.debug` or `compiler.opt`
onto `compiler.spec` and run `make clean`, so rebuild afterwards:

```bash
make debug; make warmx     # bounds checks and floating-point traps
make opt; make warmx       # back to the production posture
```

The gnu debug set is `-g -fcheck=all -fbacktrace -ffpe-trap=invalid,zero,overflow`. Do not
add `underflow` or `denormal` to the traps: `exp` of a large negative argument underflows
in libm during the ionosphere's photoionization at initialization, and products of small
deviations underflow in the transport and tree-line kernels, so such a build stops every
ionosphere deck at start-up and every refined forest in its first solve without exposing a
defect. Read a debug binary's trap mask with
`objdump -d warmx | awk '/<main>:/,/ret/' | grep -B1 set_fpe` (`0xd` is the set above,
`0x1f` adds underflow and denormal).

## Source rules the build enforces

- The sources lie in the directories `src/FILES.md` maps, one or two levels below `src/`,
  none at its top; a base name is unique across `src/` in any letter case and is the name
  every build file and citation uses. Objects, module files, programs and `build_flags.h`
  stay at the top, and each compile runs inside the source's directory on its base name, so
  an object does not depend on the directory; the module files reach the top through the
  compiler's module-directory option (`MODDIR` of `src/Makefile`: `-J` for gfortran and Cray,
  `-module` for Intel and PGI). `make` and `make depend` stop, naming the
  file, on a source at the top, a repeated base name and an object or `.mod` inside a source
  directory; the stop also blocks `make clean`, `make debug` and `make opt` until the stray
  file is removed. Placement, naming and merged families: `src/FILES.md`, *Maintenance rules*.
- Every fixed-form line is silently truncated at column 72 (no `-ffixed-line-length`
  flag), so code past column 72 compiles as something other than what is written.
  `config/check_linelen.sh` runs on every build (`make linelen`) and refuses code content
  past column 72; a long trailing comment is tolerated.
- The common blocks of `globals.f` are generated from the label table `set_labels.f` by
  `syncHeader` inside `make` (`globals.f: set_labels.f syncHeader`): a label edit
  regenerates the header and recompiles the module's users in the same `make`, and
  `headercheck` (`syncHeader --check`) refuses a hand-edited header. Never edit those
  blocks by hand.
- A module that another file uses is defined in the file of its own name (or beside an
  existing module of that kind): the dependency rule reads `<users>: <module>.o`, so a
  module placed at the head of a file of another name builds while only that file uses it
  and stops the build (`No rule to make target <module>.o`) the first time another
  program uses it.

## Regenerate the dependency file (`make depend`)

`src/dependencies.make` (tracked, included by the Makefile) holds the two object classes
(a file is an MPI object, compiled with the MPI wrapper, when one of its statements is
`include 'mpif.h'`; the others compile with the plain compiler), every program's link list
(the exact reference closure of its source) and the include and module rules. Regenerate
it after adding, removing or merging any `.f`, adding an `mpif.h` include, or adding a
call, `use` or function reference that reaches a file outside a program's closure, and
commit the result:

```bash
make depend
git diff --stat dependencies.make    # empty when no file set changed
```

- Without it, a source added since the last run is in neither class and stops the build
  with a message; one that gained the include stops at its compile with
  `Cannot open included file 'mpif.h'`.
- The engine is `config/fortran_deps.py` (`get_dependencies`; `call_tree <prog>` is its
  other name and writes `<prog>.call_tree`, each reference with the file it resolved to);
  its header states the reference rules. It runs on the PATH's `python3` in about a second.
- `INFO: file X is not used for any program` and `NOTE: no source defines X` (a name
  outside the tree and its library list; the link step is the authority) are not errors.
  An `ERROR` line, printed last, names a program with no source file, a name defined in
  two files neither of which the closure holds, or an operating-system error; the old
  `dependencies.make` is then left untouched.
- `skill/stages/build/tests/` pins the output byte for byte to the committed file, and
  `configure` and `syncHeader` too, so a clean tree shows no diff. A landing runs the
  suite with `skill/stages/develop/scripts/checks.sh suites build` on a compute node.

## Verify that a recompile happened

After any scripted or out-of-band source edit, `make` can skip the recompile while
looking fresh: on NFS or Lustre a timestamp race can leave the object newer-looking than
the edit, and the link then reuses a stale object; an `&&` chain after `module load` and a
`make` from the repository root skip the build without a message. Prove every such
recompile:

1. The `make` output shows the edited file itself compiling, and `make` returns 0.
2. The object and the binary are newer than the edit:
   `ls -l --time-style=full-iso src/<edited>.o src/warmx`.
3. A literal the edit introduced is in the binary:
   `strings src/warmx | grep '<literal the edit introduced>'`.
4. On any failure: `touch src/<dir>/<edited>.f` (its path:
   `python3 skill/warmx/scripts/src_tree.py path <edited>.f`), run `make` again and check
   again. A dry run `make -n -W <dir>/<edited>.f warmx` takes that path, not the base name.

## Gate (a case workflow)

In a case run a user requests interactively, a build is a gated boundary of the
[stage-gate protocol](../../warmx/reference/stage-gate.md): present a RESULT and stop for
approval before [grid](../grid/SKILL.md). A build inside developer work is outside the
case gates ([develop](../develop/SKILL.md)).

- `warmx` has no `--version` flag; confirm the programs exist and are executable
  (`ls -l warmx grid_generation` and any other program built).
- RESULT, self-assessed PASS, PARTIAL or FAIL: the compiler and MPI `configure` selected
  and the active profile (production or debug); `ls -l` of each program with its `x`
  bit; the warnings or errors `make` printed. A rebuild after a source edit cites the
  recompile evidence above, never only an `ls -l` (a stale binary passes `ls`).
- After the user approves, record it in the run directory's ledger under the stage name
  `build` (a new-machine approval included), once grid has staged that directory:
  `python3 skill/stages/run/scripts/manifest.py stage_record <run_dir>/.stage_ledger.json build PASS "<self-assessment>" true`.

## Milestone snapshots

After a landing that changes `src/` or `config/` folds ([develop](../develop/SKILL.md), *Landing a change*) and before
a fix campaign, snapshot the known-good programs as `src/<prog>.<sha>` (the commit's short
sha): the OLD arm of a byte comparison ([validate](../validate/SKILL.md),
[debug](../debug/SKILL.md)) and of a [perf](../perf/SKILL.md) A/B, and the program that
reproduces results from before a later change. Run the helper from `src/`, in the same shell session as the build (it records the
active compiler):

```bash
./snapshot_milestone.sh warmx                          # or: warmx iono_verify ipot_verify ...
./snapshot_milestone.sh warmx grid_generation         # when an arm may regenerate grid.dat
```

- Snapshot `grid_generation` with the solver whenever a comparison may regenerate a
  `grid.dat`: both arms read one mesh, built from the live `grid.inp` or archived and
  staged for both; an older solver can refuse a newer mesh header, so a mesh for a solver
  older than `grid.inp` is built by the mesh program and decks of that solver's commit.
- For each program it writes `<prog>.<sha>` (removed, then copied, never onto a live
  inode), `<prog>.<sha>.spec` (a byte copy of `compiler.spec`, so `cmp` works) and
  `<prog>.<sha>.prov` (binary sha1, spec md5, effective FFLAGS, compiler version, git
  state with a `-dirty` marker, the undefined-`_ZGV` count and the `.text` size). They are
  ignored build products, survive `make clean_all`, and are the arm-provenance record the
  validate gates read. The helper refuses a dirty tree unless `FORCE=1`.

## After a pull

```bash
git pull
cd src
make
make grid_generation  # plus any other program you use
```

`dependencies.make` is tracked, so a pull that adds or removes sources brings its own;
rerun `./configure` when `make` stops at parse time and asks for it.
