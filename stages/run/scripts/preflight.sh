#!/usr/bin/env bash
# preflight.sh - the gated local entry point for a run directory that carries a
# case specification (case-spec.json).
#
# Runs the structural run gate (spec_gate.sh) as its FIRST action and execs
# mpirun ONLY if the gate passes: a run with no confirmed, audit-clean
# case-spec.json in the run dir is refused before any MPI launch.  A bare
# `mpirun` on such a directory skips the gate; developer verification arms,
# which carry no case specification, launch directly.  The rule and its two
# audiences: skill/stages/run/SKILL.md (The launch rule).
#
# Usage (run from the run directory):
#   preflight.sh -np N                  # -> mpirun -np N ./warmx        (default warmx.inp)
#   preflight.sh -np N -- case.inp      # -> mpirun -np N ./warmx case.inp
#   preflight.sh --oversubscribe -np N  # any mpirun flags pass through
#   preflight.sh -np N > run.log 2>&1   # redirect as usual
#
# After the gate it refuses an mpirun of another MPI than the one ./warmx links
# (mpi_check.sh).  Between the gate and the launch it prints the internal-tier keys the deck
# overrides (validate_deck's NOTES channel, information only) and what the deck's
# decomposition rule says about the requested -np (launch_check.py, the same
# authority the generated batch scripts read).  An uneven split is reported and
# the launch proceeds; a layout the solver itself stops on is refused here,
# before MPI starts.
set -u
SKILL_DIR="${SKILL_DIR:-$(cd "$(dirname "$0")/../../.." && pwd)}"

# Split mpirun args from optional trailing warmx args at a literal `--`.
mpi_args=(); cg_args=(); seen_sep=0
for a in "$@"; do
  if [ "$seen_sep" = 0 ] && [ "$a" = "--" ]; then seen_sep=1; continue; fi
  if [ "$seen_sep" = 0 ]; then mpi_args+=("$a"); else cg_args+=("$a"); fi
done

# GATE FIRST: no launch unless the run dir holds a confirmed, audit-clean spec.
bash "$SKILL_DIR/stages/run/scripts/spec_gate.sh" "$PWD" || exit $?

# mpirun must resolve. On spack-managed clusters the openmpi MODULE often does NOT
# put mpirun on PATH (and loading gcc alongside it can wipe PATH) -- see GOTCHAS
# Environment / launch-hpc.md. Fail loudly HERE, not mid-launch.
command -v mpirun >/dev/null 2>&1 || {
  echo "preflight: ERROR - mpirun not on PATH. On spack clusters the openmpi module" >&2
  echo "  often does not export it; set PATH/LD_LIBRARY_PATH from the openmpi install" >&2
  echo "  warmx was built against:  ldd ./warmx | grep libmpi   (see launch-hpc.md)." >&2
  exit 127
}

# The launcher must belong to the MPI installation ./warmx is linked against:
# mpi_check.sh, beside this script, holds the one check (the rule and its
# admitted launchers are in its header); the generated batch scripts run it too.
MPI_CHECK="$(cd "$(dirname "$0")" && pwd)/mpi_check.sh"
# shellcheck source=mpi_check.sh
. "$MPI_CHECK" || { echo "preflight: ERROR - cannot read $MPI_CHECK" >&2; exit 1; }
mpi_check_who=preflight
mpi_check mpirun

# INFORMATIONAL, never a gate: name the internal-tier keys this deck overrides
# (validate_deck's NOTES channel).  A hand-edited deck otherwise reaches the
# queue with no reader of that channel at all -- gen_deck reports it only when
# a case spec names the key.  The verdict above owns the launch decision: this
# hook prints and returns, and every failure of it -- no python3, no schema
# mirror, an unreadable deck -- is silent.
deck=""
for a in ${cg_args[@]+"${cg_args[@]}"}; do
  case "$a" in -*) ;; *) deck="$a"; break ;; esac
done
[ -n "$deck" ] || deck="warmx.inp"
if [ -r "$deck" ] && command -v python3 >/dev/null 2>&1; then
  VD_DIR="$SKILL_DIR/stages/case-setup/scripts" python3 -c '
import os, sys
sys.path.insert(0, os.environ["VD_DIR"])
try:
    import validate_deck as vd
    try:
        form = (vd.background_fields(vd.staged_inputs(sys.argv[1]))[0] or {}).get("bg_form")
    except Exception:
        form = None
    for n in vd.notes_for(vd.parse_deck(sys.argv[1])["present"], form):
        print("preflight: note - %s" % n)
except Exception:
    pass
' "$deck" 2>/dev/null
fi

# What the deck's decomposition rule says about the requested rank count -- the
# same statement the generated batch scripts carry, from the same authority
# (launch_check.py), so the local and HPC launch paths read one rule.  The two
# verdicts are treated the way the solver treats them: an UNEVEN split (exit 4)
# is reported and the run proceeds, because an intentionally imbalanced -np is a
# legitimate local probe, while a layout the solver itself STOPS on (exit 3 --
# nyp/nzp < 1, a pinned product that is not the rank count, the ion y-row floor)
# is refused here too, since every rank would abort at startup anyway.  Every
# other failure of this hook is silent.
np=""; want_np=0
for a in ${mpi_args[@]+"${mpi_args[@]}"}; do
  if [ "$want_np" = 1 ]; then np="$a"; break; fi
  case "$a" in -np|-n|--np|-c|--n) want_np=1 ;; esac
done
case "$np" in
  ""|*[!0-9]*) ;;
  *) msg=$(python3 "$SKILL_DIR/stages/run/scripts/launch_check.py" \
                   "$PWD" "$deck" "$np" 2>/dev/null)
     rc=$?
     if [ "$rc" = 3 ]; then
       echo "preflight: ERROR - $msg" >&2
       exit 1
     elif [ "$rc" = 4 ]; then
       echo "preflight: WARNING - $msg" >&2
     elif [ "$rc" = 0 ] && [ -n "$msg" ]; then
       printf '%s\n' "$msg" | sed 's/^#  */preflight: layout - /'
     fi ;;
esac

exec mpirun "${mpi_args[@]}" ./warmx "${cg_args[@]}"
