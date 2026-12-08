#!/usr/bin/env bash
# detect_env.sh — READ-ONLY WARM-X environment detector (local / macOS-Linux).
#
# Detects the hard + optional build/run prerequisites, resolves each tool's
# version and path, and reports either SATISFIED (prints the resolved
# environment) or NOT SATISFIED (lists what is missing, why it is needed, and
# the EXACT proposed remediation command).
#
# This script ONLY reads (`command -v`, `--version`). It NEVER installs,
# configures, or modifies anything. Remediation is approval-gated and performed
# separately by the agent/user after you approve (see the New machine section
# of skill/stages/build/SKILL.md).
#
# Exit status: 0 if every HARD prerequisite is present; 1 if any HARD
# prerequisite is missing. Missing OPTIONAL prerequisites warn but do not fail.
#
# Usage (from the repository root): bash skill/stages/build/scripts/detect_env.sh
set -u

# tool | what it is used for (build/run step) | proposed macOS/Homebrew remediation
HARD_LIST='gfortran|Fortran compiler — build: FC, flags -fdefault-real-8 -O1 -finline-small-functions -ffp-contract=off -fcray-pointer -cpp -fallow-argument-mismatch|brew install gcc
mpif90|MPI Fortran wrapper — build: MPIFC|brew install open-mpi
mpirun|MPI launcher — run: mpirun -np N ./warmx|brew install open-mpi
make|build driver — make warmx / make grid_generation|brew install make   (installs as gmake)
python3|build tools configure, syncHeader, make depend (config/, stdlib) + helper scripts — recommend_ranks.py, check_dims.py|brew install python
git|clone / update the (private) repo|brew install git'

OPT_LIST='nc-config|netCDF library — only the vel2netcdf.py converter|brew install netcdf   (then: pip3 install --user netCDF4)
pvbatch|ParaView (postprocess visualization) — NOT needed for headless runs|brew install --cask paraview   (GUI; large; separate approval)'

first_ver() { "$1" --version 2>&1 | grep -m1 -E '[0-9]' | sed 's/^[[:space:]]*//'; }
dedup()    { awk 'length && !seen[$0]++'; }   # drop blank + duplicate proposed commands

miss_hard=0
hard_cmds=""
opt_cmds=""

echo "WARM-X environment detection (read-only) — platform: $(uname -s) $(uname -m)"
echo "========================================================================"

echo
echo "HARD prerequisites (the spine needs all of these):"
while IFS='|' read -r tool why remedy; do
  [ -z "$tool" ] && continue
  path=$(command -v "$tool" 2>/dev/null)
  if [ -n "$path" ]; then
    printf "  [ OK ] %-9s %s\n" "$tool" "$path"
    printf "         version : %s\n" "$(first_ver "$tool")"
    printf "         used for: %s\n" "$why"
  else
    printf "  [MISS] %-9s NOT FOUND\n" "$tool"
    printf "         needed for : %s\n" "$why"
    printf "         remediation: %s\n" "$remedy"
    miss_hard=$((miss_hard + 1))
    hard_cmds="${hard_cmds}    ${remedy}
"
  fi
done <<EOF
$HARD_LIST
EOF

echo
echo "OPTIONAL / path-specific prerequisites (only some workflows need these):"
while IFS='|' read -r tool why remedy; do
  [ -z "$tool" ] && continue
  path=$(command -v "$tool" 2>/dev/null)
  if [ -n "$path" ]; then
    printf "  [ OK ] %-9s %s  (%s)\n" "$tool" "$path" "$(first_ver "$tool")"
  else
    printf "  [opt ] %-9s not found — %s\n" "$tool" "$why"
    printf "         remediation: %s\n" "$remedy"
    opt_cmds="${opt_cmds}    ${remedy}
"
  fi
done <<EOF
$OPT_LIST
EOF

echo
echo "------------------------------------------------------------------------"
if [ "$miss_hard" -eq 0 ]; then
  echo "RESULT: SATISFIED — all hard prerequisites are present (resolved above)."
  [ -n "$opt_cmds" ] && { echo "Optional tools not found (install only if you need that path):"; printf "%s" "$opt_cmds" | dedup; }
  exit 0
else
  echo "RESULT: NOT SATISFIED — ${miss_hard} hard prerequisite(s) missing."
  echo
  echo "Proposed remediation (review, then APPROVE before anything is run):"
  printf "%s" "$hard_cmds" | dedup
  [ -n "$opt_cmds" ] && { echo "  (optional, only if needed:)"; printf "%s" "$opt_cmds" | dedup; }
  echo
  echo "NOTE: this detector did NOT run anything. Nothing is installed until you"
  echo "      approve the commands above. Prefer user-space (Homebrew) installs;"
  echo "      any step needing sudo/a password is printed for YOU to run."
  exit 1
fi
