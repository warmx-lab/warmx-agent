#!/usr/bin/env bash
# mpi_check.sh - refuse an MPI launcher that belongs to another MPI than the one
# ./warmx is linked against.
#
# Another MPI's launcher (for example MPICH's Hydra in a Python distribution's
# bin, first on PATH) starts N independent single-rank runs that write the same
# files, with no error from either side.  The one implementation of the check,
# used by both gated launch routes:
#   - preflight.sh sources this file and calls `mpi_check mpirun` after its spec
#     gate;
#   - the single and seg scripts gen_batch.sh writes run it from the run
#     directory, after the module block and the manifest's prologue have set the
#     job's environment, on the first word of their launch line where that word
#     names an mpirun or mpiexec (as a command or a path ending in one); an srun
#     or another scheduler's launcher is not checked:
#         bash <repo>/skill/stages/run/scripts/mpi_check.sh <launcher> || exit 1
#
# Usage: mpi_check.sh <launcher>   (from the run directory that holds ./warmx)
# Exit 0: the launch may proceed; 1: refused, with the message on stderr;
# 2: no launcher given.
#
# The linked library is the libmpi that ldd resolves in this environment; its
# install tree is the directory above its lib or lib64.  The launcher is the
# real path of the launcher given: a word with a slash is that path, a bare name
# the one `command -v` resolves.  The launch is refused only when the mismatch
# is certain:
#   - the launcher's tree is another MPI installation: it holds libmpi entries
#     and none of them reads the bytes of the linked one (a symbolic link to the
#     linked library, or a copy of it under any name, does); or
#   - the launcher's --version banner names another implementation than the
#     library's (Open MPI against an MPICH-family Hydra).
# A launcher inside the library's tree, a symbolic link to it, a copy of the same
# build, or a wrapper whose banner names the same implementation proceeds; a
# program with no dynamic libmpi, an unreadable ldd, a launcher that does not
# resolve (the launch line reports it) and an unrecognized banner skip the check.
# The message names the caller: $mpi_check_who (preflight.sh sets it), else
# mpi_check.

mpi_impl_of_banner() {   # stdin: a launcher's --version output
  awk 'BEGIN{r=""} /Open MPI|OpenRTE/{r="Open MPI"; exit}
       /HYDRA|MPICH|Intel\(R\) MPI|MVAPICH/{r="MPICH (Hydra)"; exit} END{print r}'
}
mpi_refuse() {   # launcher as given, its path, its real path, what it is,
                 # library, its tree, its implementation
  local who="${mpi_check_who:-mpi_check}" what="the $1 on PATH"
  case "$1" in */*) what="the launcher $1" ;; esac
  echo "$who: ERROR - $what does not belong to the MPI ./warmx is linked against." >&2
  echo "  launcher: $2 (resolves to $3; $4)" >&2
  echo "  library:  $5 (${7:-MPI} installation $6)" >&2
  case "$1" in
    */*) echo "  Each rank would start as a run of one rank. Launch with the launcher" >&2
         echo "  under $6/bin (or load the MPI module the build used)." >&2 ;;
    *)   echo "  Each rank would start as a run of one rank. Put $6/bin first on PATH" >&2
         echo "  (or load the MPI module the build used) and launch again." >&2 ;;
  esac
  exit 1
}
mpi_check() {    # <launcher>
  local launcher="$1" libs lib real_lib lib_tree lib_impl l_path real_l l_tree other banner l_impl
  libs=$(ldd ./warmx 2>/dev/null) || return 0
  lib=$(printf '%s\n' "$libs" | awk '$1 ~ /^libmpi\.so/ && $3 ~ /^\// {print $3; exit}')
  [ -n "$lib" ] || return 0
  real_lib=$(readlink -f "$lib" 2>/dev/null) || return 0
  lib_tree=$(dirname "$(dirname "$real_lib")")
  lib_impl=""
  case "$(basename "$lib")" in libmpi.so.12*) lib_impl="MPICH (Hydra)" ;; esac
  printf '%s\n' "$libs" | grep -q 'libopen-pal\.so' && lib_impl="Open MPI"
  case "$launcher" in
    */*) l_path="$launcher" ;;
    *)   l_path=$(command -v "$launcher" 2>/dev/null) || return 0 ;;
  esac
  [ -x "$l_path" ] || return 0
  real_l=$(readlink -f "$l_path" 2>/dev/null) || return 0
  l_tree=$(dirname "$(dirname "$real_l")")
  [ "$l_tree" = "$lib_tree" ] && return 0
  for other in "$l_tree"/lib/libmpi.so* "$l_tree"/lib64/libmpi.so*; do
    [ -f "$other" ] || continue
    cmp -s "$other" "$real_lib" && return 0
  done
  for other in "$l_tree"/lib/libmpi.so* "$l_tree"/lib64/libmpi.so*; do
    [ -f "$other" ] && mpi_refuse "$launcher" "$l_path" "$real_l" \
                         "another MPI installation, $l_tree" "$lib" "$lib_tree" "$lib_impl"
  done
  [ -n "$lib_impl" ] || return 0
  banner=$(timeout 20 "$l_path" --version 2>&1 < /dev/null)
  l_impl=$(printf '%s\n' "$banner" | mpi_impl_of_banner)
  if [ -n "$l_impl" ] && [ "$l_impl" != "$lib_impl" ]; then
    mpi_refuse "$launcher" "$l_path" "$real_l" "$l_impl" "$lib" "$lib_tree" "$lib_impl"
  fi
  return 0
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  set -u
  [ $# -ge 1 ] && [ -n "$1" ] || {
    echo "usage: mpi_check.sh <launcher>   (from the run directory that holds ./warmx)" >&2
    exit 2
  }
  mpi_check "$1"
  exit $?
fi
