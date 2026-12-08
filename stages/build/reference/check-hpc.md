# Toolchain check on a module-managed cluster

The new-machine check ([build SKILL.md](../SKILL.md#new-machine)) on an HPC login node
whose software comes from an environment-module system (Lmod or Tcl
`environment-modules`). On a cluster the compiler and MPI are almost always installed as
modules: you load what the site provides and rarely build anything. This page is the
module-system counterpart of the workstation detector
[detect_env.sh](../scripts/detect_env.sh); its approval loop and guardrails are the
SKILL's.

The generic flow below has been exercised only on the site of the site profile
([`skill/warmx/reference/site-vega.md`](../../../warmx/reference/site-vega.md), whose
*Toolchain* section holds the exact loads, interpreters and prefixes). On any other system
confirm module names, Lmod or Tcl behaviour and the hierarchy order before relying on it.

## Detect (read-only, no approval)

These commands query the module system and load nothing:

```sh
module list                    # already loaded in this session
module avail gcc               # GNU Fortran and C compilers (also: module avail intel)
module avail openmpi           # MPI stacks (also: module avail mpi)
module avail python            # Python modules
command -v make python3 git    # base-system tools, often present without a module
```

`module --version` tells the two systems apart (Lmod prints "Modules based on Lua").
Lmod adds `module spider <name>`, which searches every version and hierarchy, including
modules hidden until a compiler is loaded, and prints the exact load string with any
"load X first" hint. Tcl has no `spider`; use `module avail` and `module whatis`.

## Report, propose, act

SATISFIED when all four are loaded or loadable: a Fortran compiler (`gfortran` from
`gcc`, or `ifort`/`ifx` from `intel`), an MPI stack (`mpif90` and `mpirun`, from
`openmpi` or the site MPI), `make` and `python3`. If satisfied, print the resolved module
names and versions with the `mpif90`, `mpirun` and `gfortran` paths and stop.

Otherwise state, for each gap, what is missing and why the build needs it (the compiler
builds the 8-byte-real `-cpp` solver; `mpif90` is the MPI build wrapper; `mpirun` the
parallel launcher; `make` drives the build; `python3` runs `configure`, `syncHeader` and
`make depend`). Then present the literal `module load` lines and wait for explicit
approval of the batch, never a general offer to fix the environment. Prefer versioned
names (`module load gcc/<version> openmpi/<version>`). Under Lmod load the compiler
first, then run `module avail openmpi` again: the matching MPI may appear only after the
compiler is loaded.

A load lasts for the session. Persisting it (in a job script, a shell profile or a module
collection) is a separate approval. When the site provides no usable compiler or MPI
module, build in user space, never system-wide, each step under its own approval:

```sh
spack install gcc openmpi                                          # HPC-oriented
conda create -n warmx -c conda-forge gfortran openmpi python make  # private environment
# Open MPI from its own source tree, into a $HOME prefix:
./configure --prefix=$HOME/opt/openmpi && make -j && make install
```

## Verify

`mpif90 --version` (compiler and MPI wrapper together) and `mpirun --version`, then
build ([build SKILL.md](../SKILL.md#build)). Solver runs never start on a login node:
submit them through the scheduler ([launch-hpc.md](../../run/reference/launch-hpc.md);
submit and query commands per scheduler:
[Scheduler dialects](../../run/reference/launch-hpc.md#scheduler-dialects); what of the
batch machinery has been exercised on a live queue:
[Validation status](../../run/reference/launch-hpc.md#validation-status)).
