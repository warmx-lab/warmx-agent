#!/usr/bin/env bash
# spec_gate.sh - structural run gate for WARM-X.
#
# Refuses to let the solver launch unless the run directory holds a case spec
# that is BOTH (1) audit-clean per spec_check.py (provenance + sanity, exit 0)
# AND (2) confirmed:true (the user's explicit science-approval gate, which
# spec_check.py deliberately does NOT enforce). This is the in-code enforcement
# of the intake CONFIRM gate documented in warmx/SKILL.md.
#
# Defense-in-depth, NOT a lock: a caller could bypass it by typing a bare
# `mpirun ./warmx` in a run directory that carries a case spec, or by
# self-writing confirmed:true; both are refused by the launch rule
# (skill/stages/run/SKILL.md) and the intake rule (warmx/SKILL.md).  Durable
# protection = that prose + this gate + the behavioral test together.
#
# Usage:   spec_gate.sh [run_dir] [--chain-managed]   (run_dir defaults to $PWD)
#   --chain-managed  forwarded to deck_check.py in step (3) only: on a MANAGED chain
#                    segment the controller owns i_restart / nt_restart / n_steps and
#                    rewrites them in the deck before this gate runs, so comparing
#                    them against the confirmed spec blocks every segment (issue
#                    #206). The generated chain-segment script passes it; a single
#                    (unchained) run and the preflight stay strict. Steps (1), (2)
#                    and (4) are unaffected.
# Exit:    0 => may launch;  nonzero => BLOCKED (nothing is approved to run).
set -u

# Resolve the skill root from this script's location (stages/run/scripts/ -> ../../..),
# overridable via SKILL_DIR for tests / relocated trees.
SKILL_DIR="${SKILL_DIR:-$(cd "$(dirname "$0")/../../.." && pwd)}"
SPEC_CHECK="$SKILL_DIR/warmx/scripts/spec_check.py"
RUN_DIR=""
CHAIN_MANAGED=""
for arg in "$@"; do
  case "$arg" in
    --chain-managed) CHAIN_MANAGED="--chain-managed" ;;
    -*)              echo "spec_gate.sh: unknown option '$arg'" >&2; exit 2 ;;
    *)               [ -n "$RUN_DIR" ] || RUN_DIR="$arg" ;;
  esac
done
[ -n "$RUN_DIR" ] || RUN_DIR="$PWD"
SPEC="$RUN_DIR/case-spec.json"

block() {
  echo "RUN BLOCKED: $1" >&2
  echo "  No run until intake is complete and the user has explicitly CONFIRMed the" >&2
  echo "  case spec (see the intake section of warmx/SKILL.md). Expected: $SPEC" >&2
  exit 1
}

[ -f "$SPEC_CHECK" ] || block "spec_check.py not found at $SPEC_CHECK (set SKILL_DIR?)."
[ -f "$SPEC" ]       || block "no case-spec.json in $RUN_DIR — no confirmed case spec, so nothing is approved to run."
python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$SPEC" 2>/dev/null \
  || block "case-spec.json is present but not valid JSON."

# (1) Provenance + sanity audit. spec_check.py is the single source of truth:
#     exit 0 = READY (silent_physical_inventions==0 AND no non-warn sanity FAIL).
#     Require ==0; treat ANY nonzero (1 NOT-READY, 2 usage, traceback) as failure.
echo "--- spec_gate: spec_check.py audit ---"
if ! python3 "$SPEC_CHECK" "$SPEC"; then
  block "case spec is NOT READY (spec_check.py reported silent physical inventions and/or sanity FAILs above)."
fi

# (2) The science CONFIRM gate. spec_check.py reads but never enforces it, so the
#     gate asserts it here. Require boolean true (not a truthy string like "false").
python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get("confirmed") is True else 1)' "$SPEC" \
  || block "case spec is audit-clean but confirmed != true — the user has not approved this case to run."

# (3) Deck-vs-spec cross-check. spec_check.py validates the SPEC; this verifies the
#     authored DECK (warmx.inp + grid.inp) matches it, the two decks' i_grid agree —
#     no remaining <...> placeholder, and no physical value drifted from what the
#     user confirmed (Nz=384 spec / Nz=192 deck). Live-parsed at gate-time; nothing
#     cached, so it cannot be spoofed. Hard-fails block; could-not-check warns.
DECK_CHECK="$SKILL_DIR/warmx/scripts/deck_check.py"
if [ -f "$DECK_CHECK" ]; then
  echo "--- spec_gate: deck_check.py (deck vs confirmed spec${CHAIN_MANAGED:+, chain-managed keys exempt}) ---"
  # shellcheck disable=SC2086  # CHAIN_MANAGED is one literal flag or the empty string
  python3 "$DECK_CHECK" "$RUN_DIR" $CHAIN_MANAGED \
    || block "the authored deck does not match the confirmed case-spec (remaining placeholder or value mismatch above)."
fi

# (4) Grid-review gate (code-enforced). The grid is the highest-value pre-run
#     review: domain coverage + resolution + stretching must be approved BEFORE the
#     most expensive transition. Require a recorded, USER-APPROVED `grid` entry in
#     the run-dir stage ledger. The ledger is created when the grid STAGE-GATE records
#     (well before any HPC manifest exists), so it is resolved from RUN_DIR — NEVER
#     SKILL_DIR (the run dir is the run's, not the skill tree's). This is a hard
#     requirement (|| block), NOT the skippable `if [ -f ]` pattern used for the
#     optional deck_check above: a missing/disapproved grid marker BLOCKS.
MANIFEST_PY="$SKILL_DIR/stages/run/scripts/manifest.py"
LEDGER="$RUN_DIR/.stage_ledger.json"
echo "--- spec_gate: grid-review marker (stage ledger) ---"
python3 "$MANIFEST_PY" stage_approved "$LEDGER" grid \
  || block "grid stage not reviewed+approved — no user-approved 'grid' entry in $LEDGER. Run the grid STAGE-GATE (warmx/reference/stage-gate.md) and record approval before launching."

echo "RUN GATE OK: $SPEC is confirmed and audit-clean, the deck matches it, and the grid is reviewed+approved — launch permitted."
