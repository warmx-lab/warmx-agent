#!/usr/bin/env bash
# run_example.sh - stage + gate-launch the canonical Packet2 WARM-X example.
#
# Scripted form of the mechanical part of the worked example in README.md
# (section "Worked example: the case workflow", steps 3-5) on the shipped decks.
# A person's replay: an agent authors the deck with gen_deck.py from the confirmed
# spec (README, step 4) and never copies a shipped deck to run it.
# Stages a FRESH run dir (never inside the distribution) with the deck, the mesh
# deck and its background file, links the built binaries, builds the grid, runs the dimension + case-spec audits, sizes the MPI
# ranks, and hands off to the GATED entrypoint stages/run/scripts/preflight.sh
# -- NEVER a bare mpirun.
#
# Usage:
#   run_example.sh --run-dir DIR --src WARMX_SRC_DIR [--ranks N] [--no-launch]
#     --run-dir DIR  fresh run dir OUTSIDE the distribution tree (created if absent)
#     --src DIR      built WARM-X tree holding ./grid_generation and ./warmx
#     --ranks N      force MPI rank count (default: recommend_ranks.py = largest
#                    divisor of Nz that fits the core count)
#     --no-launch    stage + audit, PRINT the exact preflight command, then stop
# Example:
#   run_example.sh --run-dir ~/runs/packet2 --src ~/warmx/src --no-launch
#
# THE RUN GATE: Packet2 ships NO case-spec.json, so preflight.sh -> spec_gate.sh
# refuses to launch until the run dir holds a *confirmed*, audit-clean
# case-spec.json AND a user-approved grid-review marker. BY DESIGN this script
# stops there: author the spec (README worked example, step 2), have the USER
# confirm it ("confirmed": true only after the user's explicit yes), record the
# grid approval (step 3), then re-run preflight. --no-launch prints exactly
# that command.
set -u

HERE="$(cd "$(dirname "$0")" && pwd)"        # .../skill/examples/Packet2
SKILL="$(cd "$HERE/../.." && pwd)"           # .../skill
PREFLIGHT="$SKILL/stages/run/scripts/preflight.sh"
CHECK_DIMS="$SKILL/stages/case-setup/scripts/check_dims.py"
SPEC_CHECK="$SKILL/warmx/scripts/spec_check.py"
RECOMMEND="$SKILL/stages/run/scripts/recommend_ranks.py"

die() { echo "run_example: ERROR - $*" >&2; exit 1; }
usage() {
  cat >&2 <<'EOF'
Usage: run_example.sh --run-dir DIR --src WARMX_SRC_DIR [--ranks N] [--no-launch]
  Stages + gate-launches the canonical Packet2 example (README worked example, steps 3-5).
  --run-dir DIR   fresh run dir OUTSIDE the distribution (created if absent)
  --src DIR       built WARM-X tree holding ./grid_generation and ./warmx
  --ranks N       force MPI rank count (default: recommend_ranks.py)
  --no-launch     stage + audit, print the preflight launch command, and stop
See README.md beside this script (Worked example) for the full recipe.
EOF
  exit "${1:-1}"
}

RUN_DIR=""; SRC=""; RANKS=""; NO_LAUNCH=0
while [ $# -gt 0 ]; do
  case "$1" in
    --run-dir) RUN_DIR="${2:-}"; shift 2 || die "--run-dir needs a value";;
    --src)     SRC="${2:-}";     shift 2 || die "--src needs a value";;
    --ranks)   RANKS="${2:-}";   shift 2 || die "--ranks needs a value";;
    --no-launch) NO_LAUNCH=1; shift;;
    -h|--help) usage 0;;
    *) die "unknown argument: '$1' (see --help)";;
  esac
done

[ -n "$RUN_DIR" ] && [ -n "$SRC" ] || { echo "run_example: --run-dir and --src are required" >&2; usage 1; }
command -v python3 >/dev/null 2>&1 || die "python3 not on PATH (the audits need it)."
[ -d "$SRC" ] || die "--src '$SRC' is not a directory."
SRC="$(cd "$SRC" && pwd)"
RUN_ABS="$(realpath -m "$RUN_DIR")"

# Run-in-a-copy invariant: never run inside the distribution.
for base in "$SKILL" "$SRC"; do
  case "$RUN_ABS/" in
    "$base/"*) die "refusing to run inside the distribution tree ($RUN_ABS is under
  $base) -- the run would clutter it with output. Pick a dir OUTSIDE the WARM-X tree.";;
  esac
done

echo "[1/8] staging run dir: $RUN_ABS"
mkdir -p "$RUN_ABS" || die "cannot create run dir: $RUN_ABS"
for f in grid.inp warmx.inp background.neutral; do
  [ -f "$HERE/$f" ] || die "missing example input '$HERE/$f' (is this the Packet2 example dir?)"
  cp "$HERE/$f" "$RUN_ABS/" || die "cannot copy $f into $RUN_ABS"
done
if [ -f "$HERE/case-spec.json" ]; then
  cp "$HERE/case-spec.json" "$RUN_ABS/"; echo "      copied case-spec.json (example ships one)"
else
  echo "      Packet2 ships NO case-spec.json -> the run gate stops at spec_gate (see header)."
fi
cd "$RUN_ABS" || die "cannot cd into $RUN_ABS"

echo "[2/8] linking executables from $SRC"
for exe in grid_generation warmx; do
  [ -x "$SRC/$exe" ] || die "no built '$exe' at '$SRC/$exe'.
  Build the binaries first: $SKILL/stages/build/SKILL.md"
  ln -sf "$SRC/$exe" "./$exe"
done

# Build the grid; grid.dat must exist before warmx runs.
echo "[3/8] building grid (./grid_generation > mesh.log)"
./grid_generation > mesh.log 2>&1 || die "grid_generation failed (see $RUN_ABS/mesh.log); check grid.inp."
[ -f grid.dat ] || die "grid_generation ran but grid.dat was not written (see $RUN_ABS/mesh.log)."
echo "      grid.dat present."

echo "[4/8] checking Nx/Ny/Nz match (check_dims.py)"
python3 "$CHECK_DIMS" grid.inp warmx.inp || die "dimension mismatch (above); fix before running."

# Case-spec audit if one is present. REPORT only; never fake confirmed.
echo "[5/8] case-spec audit"
if [ -f case-spec.json ]; then
  if python3 "$SPEC_CHECK" case-spec.json; then
    echo "      spec_check: READY. 'confirmed' is the USER's gate -- do NOT self-set it."
  else
    echo "      spec_check: NOT READY (above) -- resolve before the run gate will pass." >&2
  fi
else
  echo "      no case-spec.json staged -> author + have the USER confirm one (README worked example, step 2) before launch."
fi

echo "[6/8] choosing MPI ranks"
NZ="$(awk 'tolower($1)=="nz"{print $2; exit}' warmx.inp)"
if [ -n "$RANKS" ]; then
  case "$RANKS" in ''|*[!0-9]*) die "--ranks must be a positive integer (got '$RANKS').";; esac
  [ "$RANKS" -ge 1 ] || die "--ranks must be >= 1 (got $RANKS)."
  if [ -n "$NZ" ] && [ $((NZ % RANKS)) -ne 0 ]; then
    echo "      WARNING: --ranks $RANKS does not divide Nz=$NZ -> silent load imbalance; a divisor is strongly preferred." >&2
  fi
  echo "      ranks = $RANKS (from --ranks)"
else
  ranks_out="$(python3 "$RECOMMEND" warmx.inp)" || die "recommend_ranks.py failed (see above)."
  printf '%s\n' "$ranks_out"
  RANKS="$(printf '%s\n' "$ranks_out" | awk -F: '/recommended -np/{gsub(/ /,"",$2); print $2; exit}')"
  [ -n "$RANKS" ] || die "could not parse a recommended rank count from recommend_ranks.py."
  echo "      ranks = $RANKS (recommend_ranks.py)"
fi

# Launch ONLY through the gated preflight entrypoint (never bare mpirun).
echo "[7/8] run gate + launch (preflight.sh -> spec_gate.sh -> mpirun)"
if [ "$NO_LAUNCH" -eq 1 ]; then
  echo "[8/8] --no-launch: staging complete. To launch, run the GATED entrypoint from the run dir:"
  echo
  echo "  cd $RUN_ABS"
  echo "  bash $PREFLIGHT -np $RANKS > run.log 2>&1"
  echo
  echo "  preflight.sh runs spec_gate.sh first and refuses until a confirmed, audit-clean"
  echo "  case-spec.json AND an approved grid-review marker are present in the run dir."
  exit 0
fi
echo "[8/8] launching: bash $PREFLIGHT -np $RANKS"
exec bash "$PREFLIGHT" -np "$RANKS"
