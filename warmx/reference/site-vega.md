# Site profile — ERAU Vega (Moab/Torque), user dongw1

The operational facts of the site this repository runs on, for every agent and host. The values
tools read are data in [`site-vega.env`](site-vega.env); this page explains them, states the
pitfalls, and names keys instead of repeating values. Generic procedure stays in the stage
skills, which link here for the bindings. A new site copies
[`site-template.env`](site-template.env) to `site-<name>.env`, fills it (its `WARMX_SITE_HOSTS`
selects it on that site's hosts) and writes its own `site-<name>.md`.

> **NO CREDENTIALS — ever.** No passwords, tokens, API keys, or private keys in this page or the
> site file ([`check_examples.py`](../scripts/check_examples.py) scans this page). The proxy URL,
> module names, and filesystem paths are not secrets.

Contents: [Site bindings](#site-bindings) · [Identity & filesystem](#identity--filesystem) ·
[Toolchain](#toolchain) · [Login node and compute nodes](#login-node-and-compute-nodes) ·
[GitHub CLI](#github-cli-gh) · [Scheduler](#scheduler) ·
[Worker queue — site bindings](#worker-queue--site-bindings) ·
[Site-specific pitfalls](#site-specific-pitfalls) · [Maintenance](#maintenance)

## Site bindings

[`skill/warmx/scripts/site_env.sh`](../scripts/site_env.sh) reads the site file as data: a
value already in the environment wins, even an empty one; `WARMX_SITE_ENV` names the file
explicitly, else the file whose `WARMX_SITE_HOSTS` matches the host is used (`*.vega.erau.edu`
here, the login and the compute nodes alike). In a tool or a task body:

```bash
. skill/warmx/scripts/site_env.sh
warmx_site_load                  # every key; or only the ones named: warmx_site_load OMPI GCCRT
```

A task body that copies the loader out of the tree sets `WARMX_SITE_ENV` to the absolute path of
the site file. Every tool below loads the keys it reads (the environment first) and assumes no
value of its own: an unbound key stops it naming the variable, or, for site data, skips the rows
that need it by name and fails the battery (validate SKILL.md, *A new site or a fresh clone*).
The report and postprocess suites read their posture keys from the environment alone, and the
site file names no posture root: a task body that runs a posture sets its key to a root it
built, and `check_skillset.py` refuses a site-file value under `WARMX_RIG_ROOT` or `WARMX_WORKER_ROOT`.
The keys, by what reads them (the file's comments say what each one is):

| Keys | Read by |
|---|---|
| `WARMX_PYTHON` | `skill/stages/develop/scripts/checks.sh` (lints and suites) |
| `WARMX_REPORT_PYTHON`, `WARMX_REPORT_COMPUTE_HOSTS`, `WARMX_REPORT_SSH_HOST` | the report stage (below) |
| `WARMX_ASSIM_PYTHON`, `WARMX_SPHINXBUILD`, `WARMX_MODULES`, `WARMX_RIG_ROOT` | commands and task bodies (below) |
| `OMPI`, `GCCRT`; `AMR_OMPI`, `AMR_GCCRT`, `AMR_PY` | `gate_common.sh` and `run_verify.sh`; `run_battery.sh` |
| `PYTHON`; `REFLECT_PY`, `STRIPE_PY`, `SEAM_PY`; `LAPACK_DIR` | `run_verify.sh`; the physics gates; `iono_golden/build_column.sh` (with the first word of `WARMX_MODULES`, as `iono_golden/build.sh`) |
| `WARMX_TERRAIN_GLOBE` | the batteries, the seam gate and `terrain_data.sh fill` (terrain decks) |
| `WARMX_TERRAIN_DATA` | `terrain_data.sh` and `fetch_terrain_tiles.sh` (`skill/stages/grid/scripts/`) |
| `WARMX_COMPUTE_HOSTS`; `WARMX_COMPUTE_UNMOUNTED` | `checks.sh`, the batteries (where they run) and `skill/warmx/scripts/agent_guard.py`, which parses it and `WARMX_SITE_HOSTS` itself; `gen_batch.sh` |
| `WARMX_REPORT_FIXTURES`, `WARMX_REPORT_BUNDLES`, `WARMX_DIAG_RECORDS` | the report suite's postures ([developing.md](../../stages/report/reference/developing.md)) |
| `WARMX_TEXBIN` | the TeX build of a manuscript ([sync.md](../../papers/reference/sync.md) 6); `checks.sh`, which hands it to the papers and postprocess tests of the posture site TeX ([Toolchain](#toolchain)) |
| `WARMX_PAPERS_ROOT` | the manuscript tools of [papers](../../papers/SKILL.md), for a manuscript named by its id |
| `WARMX_SCHED_*`, `WARMX_WORKER_*` | `skill/stages/run/scripts/worker.sh` |
| `WARMX_MAX_NODES`, `WARMX_NODE_CORES`, `WARMX_QUEUE_*` | planning a job (below) |

## Identity & filesystem

- Cluster: **ERAU Vega**, AMD (zen4) compute nodes, Rocky 8 — scheduler is
  **Moab/Torque** (`msub`/`qsub`, `showq`, `checkjob`); not Slurm, so `mpirun`, never
  `srun`.
- **Everything lives under `/scratch/dongw1` (Lustre); `/home1` is a per-node mount.**
  Source, binaries and run dirs live under **`/scratch/dongw1`**. `~/scratch → /scratch/$USER`;
  `/home1/dongw1/dongw1` is a symlink into `/scratch/dongw1`. `/home1` is not mounted on every
  compute node, so a task body tests a `/home1` path (`[ -x <path> ]`) before relying on it
  (`WARMX_ASSIM_PYTHON` is one).
- Layout:
  - `/scratch/dongw1/WARM/WARM-X` — the main checkout (build from `src/`).
  - `/scratch/dongw1/WARM/tests/` — standing test suites (`imex/`, `iono/`, `amr/`
    with per-gate run dirs and staged milestone binaries).
  - `WARMX_RIG_ROOT` — one campaign rig per directory (`<root>/<campaign>/`), and the worker
    bases (`WARMX_WORKER_ROOT`): write roots whose contents are temporary, so a tool reads
    there only what its own campaign wrote, and no tracked row, test or tool takes an input
    from them. A run tree kept inside the checkout needs a committed ignore rule instead.
  - Terrain elevation data: the 16 GLOBE tiles (`a10g` to `p10g`) lie flat in
    `WARMX_TERRAIN_GLOBE`, the directory the batteries, the seam gate and
    `terrain_data.sh fill` write into a staged terrain deck's `data_path`. It is not a store
    in the layout of `terrain_data.sh` (no `globe/` subfolder), so `WARMX_TERRAIN_DATA` is
    empty here: a hand run fills its staged deck with `terrain_data.sh fill`, and does not
    provision or download a second copy for GLOBE.
  - HWM14's data files (`hwm123114.bin`, `dwm07b104i.dat`, `gd2qd.dat`) lie in
    `/scratch/dongw1/hwm14_data`: `export HWM14_DATA=/scratch/dongw1/hwm14_data` before the
    assimilation stage's `hwm_run.py` or `build_background.py`.
  - The measured fixtures of the suites: none is maintained here, so `WARMX_REPORT_FIXTURES`,
    `WARMX_REPORT_BUNDLES` and `WARMX_DIAG_RECORDS` are empty and the tests that need one
    skip by name; a gate sets a posture's key in its own environment to the root it builds
    ([developing.md](../../stages/report/reference/developing.md)).
  - `WARMX_PAPERS_ROOT` is `/scratch/dongw1/WARM`: a manuscript named by its id is the
    `manuscript.yaml` at depth one or two under it (the paper repository
    `/scratch/dongw1/WARM/WARM-X-Paper` is one of its directories); a manuscript elsewhere
    is named by its path. The records a manuscript's numbers and locked figures cite are
    kept in that manuscript's repository, its record store (papers
    [project.md](../../papers/reference/project.md) 2), not at the site.
- Lustre hygiene: WARM-X writes many dumps/VTK frames — keep `n_skip_*` within practical bounds and
  tar/clean finished run dirs to avoid metadata contention. When uncached reads hang,
  `lfs getstripe -i <file>` names the file's OST (`/scratch` has two, index 0 and 1) and
  `lctl get_param osc.*OST000N*.state` its import state (`current_state` FULL, or IDLE on an unused
  connection, when nominal; DISCONN, CONNECTING, RECOVER or EVICTED during a stall). Stripe a new
  rig to an OST that reads FULL with `lfs setstripe -c 1 -i <n> <dir>`, and retry a
  `git worktree add` or a read that failed with SIGBUS once the state reads FULL again.
- Frame output is bounded by the node's egress (about 0.8–0.9 GB/s): plan an output cadence
  around 3–5 s per 4 GB frame per node; two stripes help a 96-rank node slightly and a
  192-rank node not at all (issue #297;
  [measurement.md §8](../../stages/perf/reference/measurement.md#8--checkpoint-frame-write-vs-lustre-stripe-count-issue-297)).

## Toolchain

- The build's modules, compiler **first**, are `WARMX_MODULES` (spack-hashed names). After a
  `module load`, chain with **`;` — never `&&`** (Lmod can return nonzero and silently skip the
  `make`); the rule and the recompile-verification checklist live in
  [build](../../stages/build/SKILL.md):

  ```bash
  . skill/warmx/scripts/site_env.sh; warmx_site_load WARMX_MODULES
  module load $WARMX_MODULES; cd src; ./configure; make
  ```

- Run `configure` **after** the module load: the login node's own gfortran 8.5.0 writes a
  `compiler.spec` without `-fallow-argument-mismatch` that cannot build the tree. The spec is
  per-tree and gitignored; the compile posture it emits, its measured basis, and the
  reconfiguration a tree configured before that posture needs before any comparison are in the
  [build](../../stages/build/SKILL.md) stage and `doc/source/user/build.rst`.
- The MPI and compiler-runtime prefixes the programs are built against are `OMPI` and `GCCRT`
  (recover them any time with `ldd <binary> | grep -E 'libmpi|libgfortran'`); a self-contained
  worker task body hard-codes them ([worker-queue.md](../../stages/run/reference/worker-queue.md)).
- **Multi-node MPI** is possible but not profitable at the production geometry: the nodes carry
  an NDR InfiniBand fabric, but every site Open MPI, MPICH and MVAPICH module is built without a
  fabric transport, so it falls back to TCP across nodes; the one fabric path is
  `intel-oneapi-mpi/2021.4.0` with `I_MPI_OFI_PROVIDER=mlx` (a build against it is
  byte-identical at np192), and the added ranks are consumed by the code's own scaling floors
  (icfl split granularity, z-column transposes).
  Production stays single-node on the Open MPI module; the admin request for a fabric-enabled
  Open MPI is specified on issue #142.
- Python on the login node: `module load anaconda3` (3.11.5 with numpy, jinja2, matplotlib,
  pytest, PyYAML) for the `skill/` tooling, which `WARMX_PYTHON` names by its absolute path so it
  works without a module; `module load python` gives 3.14.0 with no packages (`python/3.11.7`
  must be named). The OS `python3` is 3.6.8: too old for the schema regeneration (PyYAML ≥ 5.1)
  but sufficient for the three build tools `configure`, `syncHeader` and `make depend`. No
  `netcdf` module; restricted internet, so
  `pip3 install --user --proxy http://dbproxy.erau.edu:3128/ <pkg>`.
- Tools that read or write netCDF (the assimilation scripts and `slice_io.py`'s optional
  `to_netcdf` export) run under `WARMX_ASSIM_PYTHON` (a venv with numpy, scipy, matplotlib,
  netCDF4); the postprocess tools read VTK with their own reader (`vtk_io.py`, no pyvista) under
  `anaconda3`.
- **TeX**: TeX Live 2025 in user space, `/scratch/dongw1/WARM/texlive-2025` (`WARMX_TEXBIN` is its
  `bin/x86_64-linux`), installed by `install-tl` (`install-tl-20260301`, its archive's SHA-512 read on
  two mirrors and its GPG signature by the TeX Live key C78B 82D8 C795 12F7 9CC0 D7C8 0D5E 5D91 06BA
  B6BC) from the frozen repository `<CTAN mirror>/historic/systems/texlive/2025/tlnet-final`, whose
  signing key `tlmgr` reports expired. Profile: `selected_scheme scheme-small`,
  `tlpdbopt_install_docfiles 0`, `tlpdbopt_install_srcfiles 0`, `TEXDIR` the directory above,
  `TEXMFLOCAL`, `TEXMFSYSCONFIG`, `TEXMFSYSVAR` its `texmf-local`, `texmf-config`, `texmf-var`, and
  `TEXMFHOME`, `TEXMFVAR`, `TEXMFCONFIG` its `texmf-home`, `texmf-uservar`, `texmf-userconfig`, so a
  build reads nothing under a home directory. Then `tlmgr --repository <the same> install` of the
  packages the manuscripts load beyond the scheme: adjustbox algorithmicx algorithms arydshln changes
  collectbox enumitem fpl ifmtarg import latexmk mathpazo newunicodechar palatino preprint siunitx soul
  subfiles tablefootnote titlesec todonotes truncate wrapfig xifthen xstring (amsfonts amsmath
  babel-english booktabs caption eso-pic etoolbox float geometry hyperref lineno natbib pdflscape
  pdfpages pgf psnfss setspace ulem xcolor xkeyval came with the scheme). Not installed: cm-super, so
  T1 or TS1 Computer Modern glyphs (`\$` under OT1, T1 text without `lmodern`) are METAFONT bitmaps
  `mktexpk` writes into `texmf-uservar` at first use and the PDF holds them as Type 3 fonts; the
  journal classes (AGU, Copernicus). The first LuaLaTeX run builds the font-name cache
  (`texmf-var/luatex-cache`). One build (one core, about a minute) runs on the login node at a time,
  several on a compute node, which mounts the tree.
- Docs: the pinned Sphinx 1.8.5 (`doc/source/developer/build_doc.rst`) is `WARMX_SPHINXBUILD`, a
  dedicated venv; build with `cd doc; make html SPHINXBUILD=$WARMX_SPHINXBUILD` on a compute node
  (the module pythons carry no Sphinx or a newer one — `anaconda3` has 5.0.2 — and versions past
  1.8.5 break the RTD-theme list formatting).

## Login node and compute nodes

- **The login node** runs editing, git, compiling, the structural lints
  (`skill/stages/develop/scripts/checks.sh lint`) and a run of **one** test file or of one
  stage's quick tests (`checks.sh quick <stage>`, within 60 s) on one core. Everything longer
  goes to compute: the stage suites and any batch of test runs, solver and verify programs (the
  one login-node verifier is `tridiag_verify`, [executables.md](executables.md)), report builds
  and browser checks, Sphinx, figure exports and the postprocess kernels — by a batch job, a
  worker task ([worker-queue.md](../../stages/run/reference/worker-queue.md)) or the idle socket
  below.
  `checks.sh suites` and `checks.sh measure` (the stages' test files run alone, side by side,
  from which the slow lists are written) refuse a host outside a batch job whose name does not
  match `WARMX_COMPUTE_HOSTS`.
- **Compute nodes** have no module system (`module load anaconda3` fails: the login node's
  MODULEPATH is absent) and their OS `python3` is 3.6.8 with numpy 1.14 and jinja2 2.10, too old
  for the skill tooling (the report CLI refuses it below its floor, Python 3.9): a job or task
  body names the absolute interpreters of the site file. The report stage holds no site fact in
  its code: a task body that builds a report exports `WARMX_REPORT_PYTHON` (read by
  `report_epilogue.sh`, the collect hook and `warmx_report.py`'s refusal message); a build
  outside a batch job that runs `--jobs` above 1 on a compute node exports
  `WARMX_REPORT_COMPUTE_HOSTS` (a PBS job's `PBS_JOBID` already admits it); the login node's
  tunnel host of `warmx_report.py serve` is `WARMX_REPORT_SSH_HOST`.
- Node (`/usr/bin/node` 22) exists on the login node only. A compute-node task runs a staged
  copy: `/usr/bin/node-22` and the libraries `ldd /usr/bin/node` lists in one directory under the
  rig, on `PATH` with `LD_LIBRARY_PATH` set to that directory (without them the binary stops on
  `libnode.so.127`), and Playwright's browsers copied from `~/.cache/ms-playwright` to `/scratch`
  and named by `PLAYWRIGHT_BROWSERS_PATH`; headless Chromium runs there with WebGL2. Direct HTTPS
  from a compute node is blocked (the proxy `http://dbproxy.erau.edu:3128/` answers), and the
  report build makes no network request. The report's vendored uPlot and fflate files are
  committed under `skill/stages/report/assets/vendor/`; the ignored store
  `skill/report_vendor/` (`provision_vendor.sh`) is the alternative.
- **Node topology and the idle socket**: two-socket AMD EPYC 9654, 2 x 96 physical cores
  (`WARMX_NODE_CORES`), no SMT, eight NUMA nodes of 24 cores (socket 1 is NUMA nodes 4-7, cores
  96-191). `mpirun -np 96 --map-by core --bind-to core` places the ranks on 96 distinct cores
  within 0-95, so socket 1 of a node one's own such job holds is idle and can host auxiliary
  work strictly isolated from the ranks under `numactl --cpunodebind=4-7 --membind=4-7` (cores
  96-191 and socket 1's memory; `nproc` reads 96 inside). A headless Chromium is not confined by
  such a mask: under a mask of N cores the 16 worker threads of its software GL
  (`Thread<00>`..`Thread<15>` of the GPU process) take cores 0..N-1 whatever the mask's members,
  which are the ranks' cores here and slow the job (issue #899). `browser_check.js` returns
  every thread of its browser to its own cores and judges it as the row
  `browser_threads_off_mask`; any other browser started on a held node needs the same return
  (`taskset -pc LIST TID`). Before starting, confirm with `ps -eo psr,pcpu,comm` that no busy
  process sits on cores 96-191 and every rank on 0-95; run one such task per node at a time.
  There is no module system inside: name the absolute interpreters and Node's staged copy.

## GitHub CLI (`gh`)

- Installed per-user at **`~/bin/gh`** (static linux_amd64 release binary). `~/bin`
  is **not** on the default PATH — invoke by full path or add
  `export PATH="$HOME/bin:$PATH"` to `~/.bashrc`. Update: download the latest
  `gh_<ver>_linux_amd64.tar.gz` from the `cli/cli` releases (HTTPS out works from
  the login node) and replace the binary.
- Auth: `gh auth login` — device flow works headless, or a personal access token with
  `repo` scope. Credentials live in `~/.config/gh/`; **never in the repo** (credential
  rule above).
- Workflow (recall, filing, comments, labels, closure, no tracker access): the
  [github skill](../../github/SKILL.md).

## Scheduler

- **Per-user node limit.** Moab enforces a HARD `MAXNODE` limit on this user
  (`WARMX_MAX_NODES`; `checkjob <id>` reads "violates active HARD MAXNODE limit"), so with that
  many whole-node jobs running no further job of the user starts, however small: read
  `checkjob` before waiting on an Idle job, and route a small compute task through a live worker
  inbox instead.
- Queues: `WARMX_QUEUE_LONG` (the long queue; the workers and a production chain segment may
  request its full walltime), `WARMX_QUEUE_PRODUCTION` (production runs) and `WARMX_QUEUE_SHORT`
  (interactive sessions, `msub -I -q shortq -l nodes=1:ppn=192,walltime=02:00:00`, and small
  short-lived jobs), each with its maximum walltime in the `_WALLTIME` key. Every queue gives
  `walltime = 00:10:00` to a job that omits the directive; read a limit before sizing anything
  (`qstat -Qf <queue>`).
- Request forms: an exclusive whole node is a request for every core,
  `-l nodes=1:ppn=192` (`WARMX_NODE_CORES`), with its placement read by `qstat -n1 <id>`; a
  smaller `ppn` is a shared partial node, which gives no timing verdict. A production job pins
  its ranks on an exclusive node (manifest `nodes 1`, `ntasks_per_node 192`,
  `launch_flags "--map-by core --bind-to core"`, `OMPI` exported in `prologue`;
  [launch-hpc.md](../../stages/run/reference/launch-hpc.md)); at 96 ranks socket 1 stays idle
  (above).
- Submit/monitor: `msub`/`qsub`, `showq`, `checkjob`; the chain helpers' dialect is
  `WARMX_SCHED_DIALECT`. Dialect templates and the detached-chain machinery:
  [launch-hpc.md](../../stages/run/reference/launch-hpc.md).

## Worker queue — site bindings

Protocol mechanics (the job, the client, the submit and results contract, task-body rules,
liveness, recovery) are in [worker-queue.md](../../stages/run/reference/worker-queue.md); this
section holds only what is particular to Vega.

- Workers are whole-node: `skill/stages/run/scripts/worker.sh job` writes the next base
  `WARMX_WORKER_ROOT/WARMX_WORKER_PREFIX<n>` with a job of `WARMX_WORKER_NODES` node of
  `WARMX_WORKER_PPN` cores on `WARMX_WORKER_QUEUE` for `WARMX_WORKER_WALLTIME`, exiting after
  `WARMX_WORKER_IDLE_MAX` idle seconds, and prints the `WARMX_SCHED_SUBMIT` command;
  `WARMX_MAX_NODES` such workers take the user's whole node allowance.
- The client reads job states from `WARMX_SCHED_LIST`, Torque's `qstat -u` listing, which shows
  at most 16 characters of a job name: keep a base's name, which is its job's name, within 15.
- A production leg runs in a task body on a worker; two legs share a node only with disjoint
  PRRTE cpu lists of whole NUMA domains (24 cores each: `0-23`, `24-47`, …), since the site's
  Open MPI 5.0.2 ignores a `taskset` mask under core binding (worker-queue.md, issue #641).
- A partial-node worker (`WARMX_WORKER_PPN` below `WARMX_NODE_CORES`) is a shared allocation and
  the scheduler enforces no cpuset, so a co-tenant job overlaps its cores and time-slices them
  (enough to halve its effective core time and time out screening arms): a timing-sensitive
  screening sequence runs on a whole-node worker.
- Restart a worker classified `DEAD` (user-run or explicitly approved) with the command
  `worker.sh status` prints for it, or write a new base with `worker.sh job`.

## Site-specific pitfalls

- `/dev/shm` on the compute nodes is mounted `noexec` (the login node's is not): a test or task
  that executes a script from its temporary directory needs `TMPDIR` on `/scratch`; data files
  there (the launch isolation's backing directory) are unaffected.
- `mpirun` is **not on PATH** from the spack module alone in some shells, and a later
  `module load gcc` can wipe PATH — task bodies hardcode `$OMPI/bin/mpirun`
  ([worker-queue.md](../../stages/run/reference/worker-queue.md)).
- Keep any `MPIRUN`-style shell variable **path-only** with flags inline
  ([launch-hpc.md](../../stages/run/reference/launch-hpc.md)).
- `#PBS` directive lines must carry no inline-comment metacharacters
  ([launch-hpc.md](../../stages/run/reference/launch-hpc.md)).
- NFS/Lustre timestamp staleness can make `make` skip a recompile after scripted
  edits — verify per the [build checklist](../../stages/build/SKILL.md). `/scratch`'s Lustre
  (client 2.15.8) keeps file times in whole seconds (a sub-second `os.utime` step or a rewrite
  within the same second leaves `st_mtime_ns` unchanged), so a test that reads a change by mtime
  sets whole-second times with `os.utime`.
- AMD/Rocky 8: binaries from older systems must be recompiled here.
- **A PBS job holds a hard stack limit of 12 288 KiB** (an ssh session on a compute node has
  none), so inside a job `ulimit -s unlimited` fails with `cannot modify limit: Operation not
  permitted` and returns 1: every rank a worker task or batch script launches runs under 12 MiB,
  and a sourced environment file whose last line is that command returns 1. Record `ulimit -s`
  in a leg's record (a `gen_batch.sh` script writes both limits to the job's log).
- **Two Open MPI launches alive together on one node can share shared-memory segments.** Open
  MPI 5.0.2 names the sm transport's backing files `<dir>/sm_segment.<node>.<uid>.<jobid>.<local
  rank>` (default dir `/dev/shm`), whose job family is a 16-bit hash of the launcher's PMIx
  namespace, so two live launches whose hashes are equal open each other's segments and both
  fail — the first with a SIGSEGV in `mca_btl_sm_poll_handle_frag`, the second hung in its first
  collective. For n launches alive together the probability is about 1 - exp(-n(n-1)/131 072):
  2.7 per cent for a gate's burst of 60. The setting:
  `OMPI_MCA_btl_sm_backing_directory=$(mktemp -d /dev/shm/warmx_sm.XXXXXX)` in each launch's
  environment (it reaches the local ranks without `-x`), removed after the launch — at every
  scripted launch of the validate stage and the campaign rig (the burst rule:
  [validate](../../stages/validate/SKILL.md#launch-isolation-and-the-burst-rule)). A production
  job launched by `run/scripts/preflight.sh` is one launch per allocation and needs no setting
  (issue #574).
- **A program linked on a compute node differs in its file checksum from the same program
  linked on the login node.** The two node classes carry different C start files (`crt1.o` and
  `elf-init.oS`, with their annobin notes), which enter the symbol table and the
  build-attribute notes of the program and no allocated section: the objects and module files
  are byte-equal, and so is `objcopy -O binary` of the two programs. A milestone's `binary_sha1`
  ([build](../../stages/build/SKILL.md#milestone-snapshots)) is therefore compared with a
  program built where milestones are built, the login node; two arms built on one node class
  compare by `sha1sum` directly (issue #1094).
- No ParaView module (Tecplot only) — GUI postprocess is off-cluster
  ([postprocess](../../stages/postprocess/SKILL.md)).

## Maintenance

A confirmed site fact is written here, and a value a tool reads into `site-vega.env`, in the
session that confirms it ([develop](../../stages/develop/SKILL.md), *Session close*).
[`check_examples.py`](../scripts/check_examples.py) lints this page (existence and credential
scan). A second site gets its own `site-<name>.env` and `site-<name>.md`; neither file absorbs
generic procedure.
