#!/usr/bin/env bash
# chain_step.sh - bounded wallclock-chain controller for WARM-X batch segments.
#
# Runs INSIDE each segment's batch job with no human or agent in the loop:
# decides whether the segment PROCEEDs or HALTs (caps, stop-file, failed
# predecessor), selects the restart frame and writes the restart keys, sizes
# managed legs, records each leg and sets the manifest status.  It reads and
# writes the manifest through the sibling manifest.py, edits the deck through
# deck_edit.sh, and never deletes data, cancels a job or types credentials.
#
# Usage:
#   chain_step.sh decide  <manifest> <seg_index> [prev_job_id]
#       exit 0 = PROCEED, 3 = HALT
#   chain_step.sh post    <manifest> <seg_index> [rc] [wall_seconds] [steps_advanced]
#       status from rc: 0 completed, 124 timeout (chaining), else failed
#   chain_step.sh collect <manifest>
#       done when the run state of check-run/scripts/run_state.py is complete,
#       else failed (exit 3); exit 2, status unchanged, when no state is read
#   chain_step.sh --selftest
#       decide/post/collect round-trips on mock run directories and manifests;
#       prints SELFTEST PASS/FAIL
# MOCK_VALIDATE_FAIL=1 forces post and collect to fail (a self-test hook).
#
# The contract this script implements -- the manifest fields, the state
# machine, frame discovery (committed and size-checked frames, the nt_scale
# extension families), managed legs and the model-time horizon -- is stated
# once in skill/stages/run/reference/run-manifest.md.  Change the two together.
set -u
SELF=$(cd "$(dirname "$0")" && pwd); MPY="$SELF/manifest.py"; DECK_EDIT="$SELF/deck_edit.sh"
. "$SELF/sched.sh"                       # scheduler-dialect abstraction (slurm/moab/pbs/lsf)
mget(){ python3 "$MPY" get "$1" "$2"; }
mset(){ python3 "$MPY" set "$1" "$2" "$3"; }
hms(){ echo "${1:-0}" | awk -F: '{s=0; for(i=1;i<=NF;i++) s=s*60+$i; print s+0}'; }

set_inp(){ # set_inp <rundir> <key> <value> : trap-safe replace-or-append in warmx.inp.
  # Routes through the sibling deck_edit.sh so a restart key can never land after
  # a blank-line/EOF trap and be silently dropped (which would break the restart);
  # returns nonzero on a corrupt-deck assertion so the caller can HALT.
  bash "$DECK_EDIT" set "$1/warmx.inp" "$2" "$3" "set by chain_step"
}
# --- checkpoint step-extension grammar (issue #215) --------------------------
# The frame extension is built from the step and the deck's nt_scale by the ONE
# copy of the grammar in the tree (fileop_subs.f ckpt_ext()): nt_scale=1 writes
# i6.6 of nt, and 100/1000/1000000 write i5.5 of nt/nt_scale followed by
# 'c'/'k'/'m'. The reader calls the same routine (init.f restart_ext block) on
# nt_restart + mult_restart, and mult_restart comes ONLY from the magnitude
# suffix on the deck's own nt_restart token (param_reader.f read_params()) - so
# `vel.00012k` is addressed by `nt_restart 12k`, an exact round trip. These
# helpers mirror that one routine.
#
# The controller therefore carries the EXTENSION as its primary key and decodes a
# step from it, never the reverse: with nt_scale > 1 the extension is a floor of
# nt (neither the dump cadence nor the i_write_vel_end terminal write is
# constrained to a multiple of nt_scale), so on that family the exact step is
# taken from the checkpoint header's own `nt` row.
#
# The unsuffixed arm is deliberately loose - ANY all-digit field of any length
# decodes with multiplier 1 - so DISCOVERY reproduces the historical `^[0-9]+$`
# filter exactly. That filter was only HALF of what the pre-#215 controller did:
# it also canonicalized every name it went on to test through `printf '%06d'`, so
# an extension of any other width simply failed every existence test and the leg
# HALTed. That canonicalization is load-bearing and is replaced, not dropped:
# `decide` asserts the reader round trip (ext_reader_form) before it writes the
# deck token, which is what refuses a bare 5-digit extension left behind by a leg
# whose nt_scale had no suffix letter (the grammar's default arm writes '?',
# and check_inputs refuses every other nt_scale). `10#` forces decimal so a
# leading-zero field never reads as octal.
ext_mult(){ # <ext> : the multiplier the extension's suffix encodes (1 = unsuffixed);
            # rc 1 when <ext> is not a legal step extension.
  local e=$1
  local d
  local s
  case "$e" in ''|*[!0-9ckm]*) return 1 ;; esac
  case "$e" in *c) s=100 ;; *k) s=1000 ;; *m) s=1000000 ;; *) s=1 ;; esac
  if [ "$s" = 1 ]; then d=$e; else d=${e%?}; fi
  case "$d" in ''|*[!0-9]*) return 1 ;; esac
  printf '%s\n' "$s"
}
ext_step(){ # <ext> : the step the extension ENCODES = digits * multiplier
  local m
  local d
  m=$(ext_mult "$1") || return 1
  d=$1
  [ "$m" = 1 ] || d=${1%?}
  printf '%s\n' "$(( 10#$d * m ))"
}
ext_token(){ # <ext> : the deck nt_restart token for this extension. On the
             # unsuffixed family this is the plain integer the controller has
             # always written (ext_token 000100 -> 100). It reproduces <ext> only
             # when <ext> is in the reader's canonical width - use ext_reader_form
             # to check that; a token alone cannot express a non-canonical width.
  local m
  local d
  local s=""
  m=$(ext_mult "$1") || return 1
  d=$1
  if [ "$m" != 1 ]; then d=${1%?}; s=${1#$d}; fi
  printf '%d%s\n' "$(( 10#$d ))" "$s"
}
ext_suffix(){ # <ext> : the extension's magnitude letter ('' on the unsuffixed family)
  local m
  m=$(ext_mult "$1") || return 1
  case "$m" in
    100)     printf 'c\n' ;;
    1000)    printf 'k\n' ;;
    1000000) printf 'm\n' ;;
    *)       printf '\n' ;;
  esac
}
ext_reader_form(){ # <ext> : the extension the reader rebuilds when the deck
                   # carries `nt_restart $(ext_token <ext>)` - i6.6 on the unsuffixed
                   # family, i5.5 plus the c/k/m letter on the suffixed one. Equal to
                   # <ext> exactly when the dump is addressable at all; rc 1 when
                   # <ext> is not a legal extension.
  local s
  s=$(ext_suffix "$1") || return 1
  if [ -n "$s" ]; then printf '%05d%s\n' "$(( 10#${1%?} ))" "$s"
  else                 printf '%06d\n'   "$(( 10#$1 ))"; fi
}
scale_suffix(){ # <nt_scale> : the letter the grammar puts on the extension for this
                # nt_scale ('' for 1); rc 1 for a value the grammar cannot encode.
  case "${1:-1}" in
    1)       printf '\n' ;;
    100)     printf 'c\n' ;;
    1000)    printf 'k\n' ;;
    1000000) printf 'm\n' ;;
    *)       return 1 ;;
  esac
}
all_exts(){ # <rundir> : every COMMITTED checkpoint frame's EXTENSION, NEWEST
            # FIRST, ordered by the DECODED step (`ls` is lexical and suffixed
            # extensions are not).  The enumeration is over header.<ext>, the
            # container's commit record (written last), and requires vel.<ext>
            # beside it: a payload with no header is an interrupted write and
            # is never a restart source.  Step 0 is excluded, matching the
            # historical rejection of vel.000000.
  ls "$1"/header.* 2>/dev/null | sed 's#.*/header\.##' |
  while IFS= read -r e; do
    case "$e" in *.tmp) continue ;; esac
    s=$(ext_step "$e") || continue
    [ "$s" -gt 0 ] || continue
    [ -f "$1/vel.$e" ] && printf '%s %s\n' "$s" "$e"
  done | sort -k1,1rn | awk '{ print $2 }'
}
orphan_vels(){ # <rundir> : every vel.<ext> with NO header.<ext> beside it, as
               # EXTENSIONS newest first by decoded step.  These are the
               # interrupted-write class: the payload landed (or partly landed)
               # and the frame was never committed.  Reported, never selected.
  ls "$1"/vel.* 2>/dev/null | sed 's#.*/vel\.##' |
  while IFS= read -r e; do
    s=$(ext_step "$e") || continue
    [ "$s" -gt 0 ] || continue
    [ -f "$1/header.$e" ] || printf '%s %s\n' "$s" "$e"
  done | sort -k1,1rn | awk '{ print $2 }'
}
legacy_zoned(){ # <rundir> : one legacy per-zone checkpoint name if any exists.
                # The container (issue #287) never writes vel_<z>/header_<z>;
                # such files are an ARCHIVED set, read by the program that wrote
                # it.  Detected so the chain names them instead of
                # silently ignoring a rundir the operator believes is restartable.
  ls "$1"/vel_[0-9].* "$1"/header_ion*.* "$1"/header_amr.* 2>/dev/null |
    sed 's#.*/##' | head -1
}
get_inp(){ bash "$DECK_EDIT" get "$1/warmx.inp" "$2" 2>/dev/null; } # get_inp <rundir> <key>: solver-faithful col-2 value ('' if absent), via deck_edit.sh (case-insensitive, comma-aware, blank-line-terminated)

# --- deck / checkpoint-header numeric readers (issue #206) -------------------
VDIR="$SELF/../../case-setup/scripts"    # validate_deck.py: the tree's measured deck-value grammar
fnum(){ # <token> : a deck value as a plain number ('' when it is not numeric).
        # Fortran list-directed values carry D/Q exponents, bare-sign exponents and
        # lowercase c/k/m magnitude suffixes ('t_finish 172.8k' is legal), so a bare
        # `awk $2+0` would silently read 172.8. validate_deck._num is the measured
        # solver grammar; deck_check.py sets the cross-stage-import precedent.
  VDIR="$VDIR" python3 - "$1" <<'PY' 2>/dev/null
import os, sys
sys.path.insert(0, os.environ["VDIR"])
try:
    from validate_deck import _num
    print(float(_num(sys.argv[1])))
except Exception:
    sys.exit(1)
PY
}
hdr_val(){ # <header file> <label> : the value column of one checkpoint-header row
           # (the label rows the parameter parser reads are ' <label> <value>',
           # write_header.f write_header_rows(); the structured rows below them all begin
           # with '#' and so can never collide with a label)
  awk -v k="$2" '$1==k{v=$2} END{ if (v!="") print v }' "$1" 2>/dev/null
}
hdr_end_bytes(){ # <header file> : the payload_bytes field of the container's
                 # `#end <nsec> <payload_bytes>` row - the frame's own statement
                 # of how large vel.<ext> must be.  Empty when the row is absent
                 # (a header that is not a container commit record).
  awk '$1=="#end" && NF>=3 { v=$3 } END{ if (v!="") print v }' "$1" 2>/dev/null
}
hdr_sections(){ # <header file> : the section names of `#sec <isec> <name> ...`,
                # in file order, space separated ('' when there are none)
  awk '$1=="#sec" && NF>=3 { printf "%s%s", (n++ ? " " : ""), $3 }
       END { if (n) printf "\n" }' "$1" 2>/dev/null
}
has_section(){ # <header file> <name> : 0 when the frame declares that section
  awk -v s="$2" '$1=="#sec" && $3==s { f=1 } END{ exit !f }' "$1" 2>/dev/null
}
fsize(){ stat -c %s "$1" 2>/dev/null; }

TF_CACHE=""; TF_READ=0
deck_t_finish(){ # <rundir> : set TF_CACHE to the deck's t_finish as a plain number, or
                 # to '' when the deck has none / it does not parse. Deliberately sets a
                 # global instead of printing: the deck is read (and validate_deck
                 # imported) ONCE per subcommand, which a $(...) reader could not cache.
                 # Callers must invoke it plainly, never inside a command substitution.
  if [ "$TF_READ" = 0 ]; then
    TF_READ=1
    local raw; raw=$(get_inp "$1" t_finish)
    [ -n "$raw" ] && TF_CACHE=$(fnum "$raw")
  fi
}
RATE_MIN_STEPS=10   # a leg shorter than this is not a rate SAMPLE: its wall is dominated
                    # by the job's fixed startup, restart read and final dump, and the
                    # conservative max(measured,seed) adaptation would carry that inflated
                    # number into every later leg (issue #206).
HZ_T=""; HZ_TF=""
horizon_reached(){ # <rundir> <s6> : 0 when the deck carries t_finish AND the
                   # frame's own model time has reached it. Sets HZ_T/HZ_TF for
                   # the caller's diagnostic. Inert (1) without t_finish and whenever
                   # the header's time row is unreadable - never classify on a guess.
                   # awk reads the header's 3-digit-exponent form (1.728...E+005).
  local tf tc h
  deck_t_finish "$1"; tf="$TF_CACHE"; [ -n "$tf" ] || return 1
  h="$1/header.$2"; [ -f "$h" ] || return 1
  tc=$(hdr_val "$h" time); [ -n "$tc" ] || return 1
  HZ_T="$tc"; HZ_TF="$tf"
  awk -v a="$tc" -v b="$tf" 'BEGIN{ exit !(a+0 >= b+0) }'
}

# --- frame completeness verification (issues #206/#287; see the header) -----
SIZE_WHY=""; SIZE_UNCHECKED=0
step_ok(){ # <rundir> <ext> : 0 when this frame is COMPLETE on disk -- header
           # (the commit record) and payload both present, and vel.<ext> exactly
           # the payload_bytes its own `#end` row declares.  A header carrying no
           # `#end` row is ACCEPTED and counted in SIZE_UNCHECKED: the guard never
           # blocks a restart it cannot evaluate.  Sets SIZE_WHY on a refusal.
  local rundir=$1 ext=$2 h exp got
  h="$rundir/header.$ext"
  if [ ! -f "$h" ]; then SIZE_WHY="header.$ext is missing (the frame was never committed)"; return 1; fi
  if [ ! -f "$rundir/vel.$ext" ]; then SIZE_WHY="vel.$ext is missing"; return 1; fi
  exp=$(hdr_end_bytes "$h")
  if [ -n "$exp" ]; then
    got=$(fsize "$rundir/vel.$ext")
    if [ "${got:-0}" != "$exp" ]; then
      SIZE_WHY="vel.$ext is ${got:-unreadable} bytes, expected $exp (the payload_bytes of the '#end' row of header.$ext) - a truncated or stale payload"
      return 1
    fi
  else
    SIZE_UNCHECKED=$((SIZE_UNCHECKED+1))
  fi
  return 0
}

# --- managed legs: flip, leg sizing, binary assertion (issue #165) -----------
# All three are INERT unless the manifest carries the corresponding chain.* keys
# (see the MANAGED LEGS block in the header). Each is called from `decide` and
# refuses through that branch's halt() helper, so a misconfiguration stops the
# chain loudly instead of being guessed around.
mtokens(){ # <manifest> <dotted.key> : print the key's items space-separated.
           # Accepts either a JSON list ["a","b"] (manifest.py prints a
           # container as JSON) or a comma/space-separated string, so an
           # operator can write whichever form reads better in the manifest.
  mget "$1" "$2" | tr "[],'\"" '     '
}
posint(){ # <value> <default> : echo <value> when it is a non-negative integer, else <default>
  case "${1:-}" in ''|*[!0-9]*) echo "$2" ;; *) echo "$1" ;; esac
}

flip_pair_check(){ # <rundir> <spec_path> <spec_key> <deck_key> <cur> <to>
  # When the deck already carries the flipped value, the configured spec
  # entry must carry it too; anything else is a half-applied flip from a
  # run that failed between the two edits (review catch).
  local rundir=$1
  local spath=$2
  local skey=$3
  local dkey=$4
  local cur=$5
  local to=$6
  local sval
  [ "$cur" = "$to" ] || return 0
  [ -n "$spath" ] || return 0
  [ -f "$rundir/$spath" ] || return 0
  sval=$(FLIP_KEY="$skey" python3 - "$rundir/$spath" <<'PYEOF'
import json, os, sys
d = json.load(open(sys.argv[1]))
sec = d.get("physical_decisions") or {}
e = sec.get(os.environ["FLIP_KEY"], {})
print(e.get("value", "") if isinstance(e, dict) else e)
PYEOF
) || sval=""
  [ "$sval" = "$to" ] ||
    halt "chain.flip half-applied: deck $dkey=$to but spec $skey=$sval - repair the pair before continuing" failed
}

leg_flip(){ # <manifest> <rundir> <reached_nt>
  # Apply the configured mid-chain parameter change once the run has REACHED its
  # nt trigger. Keyed to the restart point, never to the segment index: a segment
  # that fell short of its target must not advance the recipe (the issue #165
  # failure mode, in which a one-hour spin-up was flipped to two-way because it
  # happened to be segment 2). Idempotent through the `from`-value guard.
  local mani=$1
  local rundir=$2
  local reached=$3
  local at_nt dkey from to spath skey cur
  at_nt=$(mget "$mani" chain.flip.at_nt)
  [ -n "$at_nt" ] || return 0
  # integer-validate the trigger BEFORE any comparison: a float or text
  # value would make the [ -lt ] test error out, which reads as FALSE
  # and fires the flip immediately (review catch)
  case "$at_nt" in *[!0-9]*)
    halt "chain.flip.at_nt='$at_nt' is not an integer step - refusing (a non-integer trigger would fire the flip immediately)" failed ;;
  esac
  dkey=$(mget "$mani" chain.flip.deck_key)
  from=$(mget "$mani" chain.flip.from)
  to=$(mget "$mani" chain.flip.to)
  spath=$(mget "$mani" chain.flip.spec_path)
  skey=$(mget "$mani" chain.flip.spec_key)
  { [ -n "$dkey" ] && [ -n "$from" ] && [ -n "$to" ]; } ||
    halt "chain.flip sets at_nt=$at_nt but is missing deck_key/from/to - not guessing a physical-parameter edit" failed
  if { [ -n "$spath" ] && [ -z "$skey" ]; } || { [ -z "$spath" ] && [ -n "$skey" ]; }; then
    halt "chain.flip carries only one of spec_path/spec_key - set both (the deck and the confirmed spec must move together) or neither" failed
  fi
  cur=$(get_inp "$rundir" "$dkey")
  [ -n "$cur" ] || halt "chain.flip names deck key '$dkey', which is not reachable in $rundir/warmx.inp" failed
  if [ "$cur" != "$from" ] && [ "$cur" != "$to" ]; then
    halt "chain.flip: deck $dkey=$cur is neither the configured from ($from) nor to ($to) - deck/manifest inconsistency, not editing" failed
  fi
  if [ "$reached" -lt "$at_nt" ]; then
    echo "[flip] $dkey stays $cur: reached nt=$reached is short of the trigger nt=$at_nt"
    flip_pair_check "$rundir" "$spath" "$skey" "$dkey" "$cur" "$to"
    return 0
  fi
  if [ "$cur" != "$from" ]; then
    echo "[flip] $dkey already $to (trigger nt=$at_nt applied by an earlier segment)"
    # half-applied guard (review catch): a prior run may have flipped
    # the deck and failed before the spec edit -- refuse so the
    # operator repairs the pair instead of the gate seeing a
    # deck/spec mismatch mid-chain.
    flip_pair_check "$rundir" "$spath" "$skey" "$dkey" "$cur" "$to"
    return 0
  fi
  set_inp "$rundir" "$dkey" "$to" || halt "could not set $dkey=$to in the deck (deck_edit assertion failed)" failed
  if [ -n "$spath" ] && [ -n "$skey" ]; then
    # The confirmed case-spec is edited TOGETHER with the deck so deck_check.py
    # stays consistent, and only `value`/`sanity` are rewritten so the entry's
    # provenance (which spec_check.py audits) survives untouched.
    [ -f "$rundir/$spath" ] || halt "chain.flip.spec_path '$spath' does not exist in $rundir" failed
    if ! FLIP_KEY="$skey" FLIP_TO="$to" FLIP_ATNT="$at_nt" python3 - "$rundir/$spath" <<'PY'
import json, os, sys
p = sys.argv[1]
d = json.load(open(p))
sec = d.get("physical_decisions") or {}
key = os.environ["FLIP_KEY"]
if key not in sec:
    sys.stderr.write("chain_step: '%s' is absent from physical_decisions in %s\n" % (key, p))
    sys.exit(1)
new = os.environ["FLIP_TO"]
for cast in (int, float):
    try:
        new = cast(new); break
    except ValueError:
        pass
sec[key]["value"] = new
sec[key]["sanity"] = ("set to %s by the chain controller at the recorded restart-step "
                      "trigger nt=%s (chain.flip in run.manifest.json; the edit is "
                      "recorded in the segment log)" % (new, os.environ["FLIP_ATNT"]))
json.dump(d, open(p, "w"), indent=2)
PY
    then
      halt "could not apply the flip to $spath (spec key '$skey' missing or unwritable) - deck and spec would disagree" failed
    fi
  fi
  echo "[flip] $dkey $from -> $to at reached nt=$reached (trigger $at_nt); deck${spath:+ + $spath} updated"
  return 0
}

leg_size(){ # <manifest> <rundir> <reached_nt>
  # Derive this leg's n_steps so the segment exits GRACEFULLY at a target with a
  # complete checkpoint set, instead of riding into the wall-clock termination and
  # discarding everything since the last cadence dump. n_steps on a restart leg is
  # ADDITIONAL steps (warmx.f: do nt = nt_start+1, nt_start+n_steps).
  local mani=$1
  local rundir=$2
  local ntr=$3
  local mode meas seed margin reserve minsteps perS budget rate cap
  local targets t next remaining legs nsteps nskip snapped horizon_only offcad tskip vkey vval
  mode=$(get_inp "$rundir" i_ionosphere); mode=$(posint "$mode" 0)
  meas=$(mget "$mani" "chain.rate.measured.$mode")
  seed=$(mget "$mani" "chain.rate.seed.$mode")
  targets=$(mtokens "$mani" chain.milestones)
  # Armed only by the new keys: no milestones and no rate for this mode leaves the
  # deck's authored n_steps exactly as it is (the pre-#165 behavior).
  [ -z "$targets" ] && [ -z "$meas" ] && [ -z "$seed" ] && return 0
  [ -n "$targets" ] || targets=$(mtokens "$mani" chain.n_steps_total)
  # A t_finish deck has no natural step total: the model-time horizon ends the
  # chain (`decide`/`post` classify against it), so the leg is simply sized to the
  # walltime cap instead of to a step target (issue #206).
  horizon_only=0
  if [ -z "$targets" ]; then
    deck_t_finish "$rundir"
    if [ -n "$TF_CACHE" ]; then
      horizon_only=1
    else
      halt "managed legs are armed but neither chain.milestones nor chain.n_steps_total names a target step, and the deck carries no t_finish horizon to end the chain" failed
    fi
  fi
  { [ -n "$meas" ] || [ -n "$seed" ]; } ||
    halt "managed legs are armed but no s/step rate is available for i_ionosphere=$mode (set chain.rate.seed.$mode)" failed
  margin=$(mget "$mani" chain.rate_margin)
  margin=$(awk -v v="${margin:-}" 'BEGIN{ if (v+0 > 0) printf "%s", v; else printf "1.15" }')
  reserve=$(posint "$(mget "$mani" chain.leg_reserve_seconds)" 3600)
  perS=$(hms "$(mget "$mani" resources.per_segment_walltime)")
  budget=$(( perS - reserve ))
  [ "$budget" -gt 0 ] ||
    halt "the per-segment walltime (${perS}s) does not exceed the leg reserve (${reserve}s)" failed
  rate=$(awk -v m="${meas:-0}" -v s="${seed:-0}" -v g="$margin" \
             'BEGIN{ r = (m+0 > s+0 ? m+0 : s+0); printf "%.6f", r*g }')
  cap=$(awk -v b="$budget" -v r="$rate" 'BEGIN{ if (r+0 <= 0) print 0; else printf "%d", int(b/r) }')
  [ "$cap" -gt 0 ] ||
    halt "the usable walltime budget (${budget}s) buys no step at ${rate}s/step" failed
  next=""; remaining=0; legs=1
  if [ "$horizon_only" = 1 ]; then
    nsteps="$cap"; next=$(( ntr + cap ))
    echo "[leg] no step target configured; the deck's t_finish horizon ends the chain" \
         "- sizing this leg to the walltime cap"
  else
    for t in $targets; do
      case "$t" in ''|*[!0-9]*) halt "leg target '$t' is not an integer step (chain.milestones/chain.n_steps_total)" failed ;; esac
      if [ "$t" -gt "$ntr" ] && { [ -z "$next" ] || [ "$t" -lt "$next" ]; }; then next="$t"; fi
    done
    [ -n "$next" ] ||
      halt "restart point nt=$ntr is at or past the final target - the run has reached its configured step total (chain.milestones/chain.n_steps_total); note this is a STEP target, not the deck's t_finish horizon" completed
    remaining=$(( next - ntr ))
    # Even split, never an overrun: the fewest legs that fit under the cap, each the
    # same length - so the final leg of a milestone is never a runt.
    legs=$(( (remaining + cap - 1) / cap ))
    nsteps=$(( (remaining + legs - 1) / legs ))
  fi
  # Cadence snap: when n_skip_v divides the remainder, shorten the leg to a whole
  # number of checkpoint intervals so the leg's terminal write is a CADENCE write
  # rather than the off-cadence i_write_vel_end write - keeping every leg boundary
  # inside the classes the restart-continuation identity certifies (issues #4/#159).
  # A horizon-sized leg snaps too (review catch): its `remaining` is 0, so the
  # modulo test is trivially satisfied and the snap is the one case that always
  # applies - a t_finish deck with a step cadence is a shipped authoring pattern.
  nskip=$(posint "$(get_inp "$rundir" n_skip_v)" 0)
  if [ "$nskip" -gt 0 ] && [ "$nsteps" -gt "$nskip" ] &&
     [ $(( remaining % nskip )) -eq 0 ]; then
    snapped=$(( nsteps / nskip * nskip ))
    [ "$snapped" -gt 0 ] && nsteps="$snapped"
  fi
  # Off-cadence terminal write. The solver's volume-dump test is
  # mod(nt-nt_start,n_skip_v)==0 (warmx.f vel_cadence block), i.e. it counts from THIS leg's
  # restart point, so the leg's last step writes a cadence checkpoint only when the
  # derived n_steps is a whole multiple of n_skip_v. The advisories below are keyed
  # on that terminal write (review catch), not on the deck's cadence class: they
  # also cover a STEP-cadence leg the snap could not place (the remaining distance
  # is off cadence, or one whole interval does not fit under the walltime cap).
  offcad=0; tskip=""
  if [ "$nskip" -le 0 ]; then
    offcad=1
    # No step cadence to snap to. On a TIME-cadence deck the leg boundary is
    # uncontrollable (the check_inputs.f n_skip_v block refuses both cadences, and dt is
    # adaptive, so no step count can be derived from t_skip_v) -- say so once
    # rather than leaving the operator to infer it from a silent absence.
    tskip=$(get_inp "$rundir" t_skip_v)
    if [ -n "$tskip" ]; then
      echo "[leg] NOTE: this deck writes volume checkpoints on the TIME cadence" \
           "(t_skip_v=$tskip; the check_inputs.f n_skip_v block refuses both cadences), so no step snap is" \
           "possible against an adaptive dt: this leg's terminal checkpoint is the off-cadence" \
           "i_write_vel_end dump unless the final step happens to cross a t_skip_v multiple" \
           "(the dump test of the warmx.f vel_cadence block runs before the loop-bottom exit test of the warmx.f step_loop block)."
    else
      echo "[leg] NOTE: this deck sets neither n_skip_v nor t_skip_v (both default to 1e9," \
           "set_labels.f), so no cadence checkpoint is written at all: this leg's only" \
           "volume dump is the off-cadence i_write_vel_end write at its final step."
    fi
  elif [ $(( nsteps % nskip )) -ne 0 ]; then
    offcad=1
    echo "[leg] NOTE: the derived leg of $nsteps step(s) is not a whole number of n_skip_v=$nskip" \
         "intervals (the distance to the target is off cadence, or one whole interval does not fit" \
         "under the walltime cap), so its terminal checkpoint is the off-cadence i_write_vel_end" \
         "dump (the dump test of the warmx.f vel_cadence block runs before the loop-bottom exit test of the warmx.f step_loop block); a leg shorter" \
         "than one interval writes no cadence dump at all."
  fi
  if [ "$offcad" = 1 ]; then
    # An off-cadence seam leaves the byte-comparable restart class only when one of
    # these three continuation states is armed (the warmx.f final_frame block prints the same note).
    for vkey in i_pcg_warm i_ipot_extrap; do
      vval=$(posint "$(get_inp "$rundir" "$vkey")" 0)
      [ "$vval" -ge 1 ] && echo "WARN [leg] $vkey=$vval is armed: a continuation from an" \
           "off-cadence checkpoint is NOT byte-comparable to a straight run. Chain from a" \
           "cadence checkpoint or accept the declared class."
    done
    # i_ipot_precon defaults to 1 (set_labels.f), so an absent key reads as 1
    # here; only the value 2 is in the off-cadence continuation class.
    vval=$(posint "$(get_inp "$rundir" i_ipot_precon)" 1)
    [ "$vval" = 2 ] && echo "WARN [leg] i_ipot_precon=2 is armed: same off-cadence continuation class."
    [ "$(get_inp "$rundir" i_write_vel_end)" = 0 ] &&
      echo "WARN [leg] i_write_vel_end=0 with an unsnapped leg: the leg's terminal state is NOT" \
           "written, so the next leg re-runs from the last cadence dump (from the leg's own start" \
           "when the deck writes no cadence dump at all) and this leg's tail work is discarded."
  fi
  minsteps=$(posint "$(mget "$mani" chain.min_steps_per_segment)" 0)
  [ "$nsteps" -gt 0 ] ||
    halt "the derived leg length is $nsteps steps - the requested walltime cannot make progress at ${rate}s/step"
  [ "$nsteps" -ge "$minsteps" ] ||
    halt "the derived leg length ($nsteps steps) is below chain.min_steps_per_segment ($minsteps) at ${rate}s/step - request more walltime or lower the floor"
  set_inp "$rundir" n_steps "$nsteps" || halt "could not set n_steps in the deck (deck_edit assertion failed)" failed
  mset "$mani" chain.leg_target "$(( ntr + nsteps ))"
  mset "$mani" chain.leg_rate_used "$rate"
  mset "$mani" chain.leg_mode "$mode"
  if [ "$horizon_only" = 1 ]; then
    echo "[leg] mode i_ionosphere=$mode at ${rate}s/step (margin $margin): budget ${budget}s = $cap steps;" \
         "no step target (t_finish horizon); n_steps=$nsteps (nt $ntr -> $(( ntr + nsteps )))"
  else
    echo "[leg] mode i_ionosphere=$mode at ${rate}s/step (margin $margin): budget ${budget}s = $cap steps;" \
         "target nt=$next in $legs leg(s); n_steps=$nsteps (nt $ntr -> $(( ntr + nsteps )))"
  fi
  return 0
}

form_guard(){ # <manifest> <rundir> <header file> <ext>
  # A chain of legs belongs to one program (issue #903).  A frame's header row
  # filt_form (write_header.f header_values_fill(); set_labels.f) names the
  # grid-scale filter form its leg stepped under: 1 the rule of issue #903, 2 its
  # conservative form of issue #948, a negative value a verify-only record form
  # (solution.f filt_form_of()); a frame written before the row existed
  # carries none (the form of record, of the programs before the issue).  The launch
  # binary of a program of the rule carries the label text filt_form; one of the form
  # of record does not.  Where the two disagree the queued leg would continue the run
  # under the other form (the solver admits it with one NOTE), so the chain halts:
  # continue it on the milestone binary that wrote the frame, or start a new chain
  # from the frame by hand.  Inert where the launch binary is not on disk (the
  # binary assertion below names it when the manifest configures one).
  local mani=$1
  local rundir=$2
  local h=$3
  local ext=$4
  local bin hf
  bin=$(mget "$mani" chain.binary); [ -n "$bin" ] || bin=warmx
  case "$bin" in /*) ;; *) bin="$rundir/$bin" ;; esac
  [ -f "$bin" ] || return 0
  hf=$(hdr_val "$h" filt_form)
  if grep -a -q filt_form "$bin" 2>/dev/null; then
    [ -n "$hf" ] ||
      halt "header.$ext carries no filt_form row (a frame of the filter form of record, written before issue #903) but the launch binary '$bin' is a program of the grid-scale filter rule: a chain does not straddle the two programs - continue the chain on the milestone binary that wrote the frame, or start a new chain from it by hand (the solver states the change of form once)" failed
  else
    [ -z "$hf" ] ||
      halt "header.$ext carries the row filt_form $hf (a frame of a program of the grid-scale filter rule of issue #903) but the launch binary '$bin' is a program of the filter form of record: a chain does not straddle the two programs - launch the chain on the program that wrote the frame" failed
  fi
  return 0
}

leg_binary(){ # <manifest> <rundir>
  # Launch-binary assertion: a stale snapshot that predates a recipe key refuses
  # the deck only when its leg starts, after the queue wait, so the assertion reads
  # the binary before the launch. Generalizes the hand-written
  # `strings ./warmx | grep -q <token>` guard into manifest configuration.
  local mani=$1
  local rundir=$2
  local reqs bin md5want md5got t ok
  reqs=$(mtokens "$mani" chain.binary_requires)
  md5want=$(mget "$mani" chain.binary_md5)
  [ -z "$reqs" ] && [ -z "$md5want" ] && return 0
  bin=$(mget "$mani" chain.binary); [ -n "$bin" ] || bin=warmx
  case "$bin" in /*) ;; *) bin="$rundir/$bin" ;; esac
  [ -f "$bin" ] ||
    halt "a launch-binary assertion is configured but '$bin' does not exist" failed
  for t in $reqs; do
    ok=0
    if command -v strings >/dev/null 2>&1; then
      strings -a "$bin" 2>/dev/null | grep -q -- "$t" && ok=1
    else
      grep -a -q -- "$t" "$bin" 2>/dev/null && ok=1
    fi
    [ "$ok" = 1 ] ||
      halt "the launch binary '$bin' does not carry '$t' (chain.binary_requires) - refresh the snapshot from the current milestone before launching" failed
  done
  if [ -n "$md5want" ]; then
    md5got=$(md5sum "$bin" 2>/dev/null | awk '{print $1}')
    [ "$md5got" = "$md5want" ] ||
      halt "the launch binary '$bin' has md5 ${md5got:-unreadable}, not the pinned chain.binary_md5 $md5want" failed
  fi
  [ -n "$reqs" ] && echo "[binary] $bin carries the required token(s): $reqs"
  return 0
}

# ------------------------------------------------------------ selftest ------
chain_selftest(){ # decide/post round-trips on mock rundir+manifest fixtures
  local D rc st_fail=0 self="${BASH_SOURCE[0]:-$0}" R M
  D="${TMPDIR:-/tmp}/chain_step_selftest.$$"; mkdir -p "$D"
  chk(){ if [ "$2" -ne "$3" ]; then echo "SELFTEST: $1 - rc=$3 (want $2)"; st_fail=1; fi; }
  val(){ if [ "$2" != "$3" ]; then echo "SELFTEST: $1 - got '$3' (want '$2')"; st_fail=1; fi; }
  mkfix(){ # mkfix <name> <i_ionosphere> [deck line ...] : sets R (rundir) + M (manifest)
    R="$D/$1"; M="$D/$1.manifest.json"; mkdir -p "$R"
    { echo "n_steps 100"; echo "i_ionosphere $2"; shift 2
      for l in "$@"; do echo "$l"; done; } > "$R/warmx.inp"
    python3 "$MPY" init "$M" run_dir="$R" scheduler=pbs chain.max_segments=9 \
      resources.per_segment_walltime=01:00:00 >/dev/null
  }
  tt(){ local d=$1 f; shift; for f in "$@"; do : > "$d/$f"; done; }
  # Real (container-shaped) frame fixtures for the completeness arms. tt() stays
  # in use above so the "cannot verify sizes" path keeps its coverage: a
  # zero-length header carries no '#end' row.
  mkext(){ # mkext <step> [nt_scale] : the extension ckpt_ext builds for this
           # (step, nt_scale) pair (fileop_subs.f ckpt_ext()). nt_scale outside
           # {1,100,1000,1000000} writes a '?' magnitude byte, which the Fortran
           # name trim leaves as a bare 5-digit name - the unrestartable class.
    local step=$1
    local scale=${2:-1}
    local sfx
    if [ "$scale" = 1 ]; then printf '%06d\n' "$step"; return 0; fi
    case "$scale" in 100) sfx=c ;; 1000) sfx=k ;; 1000000) sfx=m ;; *) sfx="" ;; esac
    printf '%05d%s\n' "$(( step / scale ))" "$sfx"
  }
  mkck(){ # mkck <step> <time> [Nx Ny Nz nt_scale ion_nf] : one container
          # FRAME - the label rows the parameter parser reads, the '#'-prefixed
          # structured rows, and a vel.<ext> of exactly the '#end' payload_bytes.
          # ion_nf > 0 adds an `ion` section (the ionosphere state, a section of
          # the same payload since issue #287). The optional nt_scale (default 1,
          # so every historical call site is unchanged in meaning) names the frame
          # through the suffixed grammar while the header's `nt` row keeps the
          # TRUE step - the lossy-encode class.
    local step=$1 tm=$2 nx=${3:-8} ny=${4:-1} nzg=${5:-64} sc=${6:-1}
    local nf=${7:-0} ext lu ub ib tot nsec tbits
    ext=$(mkext "$step" "$sc")
    # the exact binary64 pattern of the clock the ` time ` label row prints,
    # as the container's `#bits time` row carries it
    tbits=$(python3 -c 'import struct,sys; print("%016x" % struct.unpack("<Q", struct.pack("<d", float(sys.argv[1])))[0])' "$tm")
    lu=5
    ub=$(( (nx+2)*(ny+2)*(nzg+2)*lu*8 ))
    ib=0; nsec=1
    if [ "$nf" -gt 0 ]; then ib=$(( nx*ny*nzg*nf*8 )); nsec=2; fi
    tot=$(( ub + ib ))
    { echo " Nx        $nx.0000000000000000"
      echo " Ny        $ny.0000000000000000"
      echo " Nz        $nzg.0000000000000000"
      echo " time      $tm"
      echo " nt        $step.0000000000000000"
      echo "#ckpt 2 1 $nx $ny $nzg $step"
      echo "#bits time $tbits"
      echo "#tbl 0 1 1 0 $nx $ny $nzg"
      echo "#blk 0 0 0 $nx $ny $nzg 0 0 0 0 0 0 4 0 0 0 0"
      echo "#tbl 1 1 1 0 $nx $ny $nzg"
      echo "#blk 1 0 0 $nx $ny $nzg 0 0 0 0 0 0 4 0 0 0 0"
      echo "#sec 1 u 1 $lu 1 1 1 0 0 0 $ub"
      [ "$nf" -gt 0 ] && echo "#sec 2 ion 1 $nf 0 0 0 0 0 $ub $ib"
      echo "#end $nsec $tot"; } > "$R/header.$ext"
    head -c "$tot" /dev/zero > "$R/vel.$ext"
  }
  mkorph(){ # mkorph <step> [nt_scale] : a payload with NO header beside it - the
            # interrupted-write class (the container commits with the header).
    local ext; ext=$(mkext "$1" "${2:-1}")
    head -c 4096 /dev/zero > "$R/vel.$ext"
  }
  shrink(){ # shrink <file> : one byte short (the torn-write signature), no truncate(1) dependency
    local s; s=$(stat -c %s "$1"); head -c $(( s - 1 )) "$1" > "$1.short" && mv "$1.short" "$1"
  }

  # 1. a committed frame -> PROCEED; deck + manifest updated
  mkfix f1 0; tt "$R" vel.000100 header.000100
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "1-frame-proceed" 0 $?
  val "1-frame-nt_restart" 100 "$(bash "$DECK_EDIT" get "$R/warmx.inp" nt_restart)"
  val "1-frame-dump_step" 100 "$(python3 "$MPY" get "$M" latest_checkpoint.dump_step)"
  # 2. a NEWER payload with no header is an interrupted write: the frame was
  #    never committed, so discovery takes the newest COMMITTED one and names it
  mkfix f2 0; tt "$R" vel.000100 header.000100; mkorph 200
  bash "$self" decide "$M" 2 >"$D/f2.out" 2>&1; chk "2-orphan-payload" 0 $?
  val "2-orphan-nt" 100 "$(bash "$DECK_EDIT" get "$R/warmx.inp" nt_restart)"
  grep -q "vel.000200 (step 200) has no header.000200 beside it" "$D/f2.out" || {
    echo "SELFTEST: 2-orphan-msg - the uncommitted-payload advisory is missing"; st_fail=1; }
  # an uncommitted payload was never a candidate FRAME, so it is not a step
  # discovery "skipped": chain.skipped_steps records disqualified frames only
  val "2-orphan-not-skipped" "" "$(python3 "$MPY" get "$M" chain.skipped_steps)"
  # 2b. an orphan payload is the ONLY thing on disk -> HALT (nothing committed)
  mkfix f2b 0; mkorph 200
  bash "$self" decide "$M" 2 >"$D/f2b.out" 2>&1; chk "2b-orphan-only" 3 $?
  grep -q "no committed checkpoint frame" "$D/f2b.out" || {
    echo "SELFTEST: 2b-orphan-only-msg - the no-frame refusal is missing"; st_fail=1; }
  # 3. nothing at all -> HALT
  mkfix f3 0
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "3-none" 3 $?
  # 4. i_ionosphere=1 and the frame carries NO `ion` section -> HALT; with the
  #    section -> PROCEED (the ion state is a section of the payload, issue #287)
  mkfix f4 1; mkck 100 10.0
  bash "$self" decide "$M" 2 >"$D/f4.out" 2>&1; chk "4-ion-section-absent" 3 $?
  grep -q "COLD-START" "$D/f4.out" || {
    echo "SELFTEST: 4-ion-msg - the cold-start consequence is not stated"; st_fail=1; }
  mkfix f4b 1; mkck 100 10.0 8 1 64 1 30
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "4-ion-section-present" 0 $?
  # 5. LEGACY per-zone / per-family debris (an archived pre-container set) -> HALT
  #    naming the program that wrote it rather than half-restarting from it
  mkfix f5 0; tt "$R" vel.000100 header.000100 vel_0.000100 header_0.000100
  bash "$self" decide "$M" 2 >"$D/f5.out" 2>&1; chk "5-legacy-set" 3 $?
  grep -q "the program that wrote it" "$D/f5.out" || {
    echo "SELFTEST: 5-legacy-msg - the refusal does not name the writing program"; st_fail=1; }
  # 5b. the same for an archived ion pair and an AMR sidecar
  mkfix f5b 0; tt "$R" vel.000100 header.000100 header_ion.000100 ion.000100
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "5b-legacy-ion" 3 $?
  mkfix f5c 0; tt "$R" vel.000100 header.000100 header_amr.000100 amr.000100
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "5c-legacy-amr" 3 $?
  # 6. a one-byte-short payload at the newest frame is SKIPPED for the newest
  #    complete one, and the skipped step is recorded
  mkfix f6 0; mkck 100 10.0; mkck 200 20.0; shrink "$R/vel.000200"
  bash "$self" decide "$M" 2 >"$D/f6.out" 2>&1; chk "6-torn-payload" 0 $?
  val "6-torn-nt" 100 "$(bash "$DECK_EDIT" get "$R/warmx.inp" nt_restart)"
  grep -q "step 200 SKIPPED as incomplete" "$D/f6.out" || {
    echo "SELFTEST: 6-torn-msg - the skipped-step advisory is missing"; st_fail=1; }
  val "6-torn-skipped" 200 "$(python3 "$MPY" get "$M" chain.skipped_steps)"
  # 7. the only frame on disk is torn -> HALT with the size refusal
  mkfix f7 0; mkck 100 10.0; shrink "$R/vel.000100"
  bash "$self" decide "$M" 2 >"$D/f7.out" 2>&1; chk "7-torn-all" 3 $?
  grep -q "every checkpoint frame on disk is incomplete" "$D/f7.out" || {
    echo "SELFTEST: 7-torn-all-msg - the all-incomplete refusal is missing"; st_fail=1; }
  # 8. an over-long stale payload is the same class (MPI_MODE_CREATE does not
  #    truncate; the frame states its own size)
  mkfix f8 0; mkck 100 10.0; mkck 200 20.0
  head -c 8 /dev/zero >> "$R/vel.000200"
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "8-stale-long" 0 $?
  val "8-stale-long-nt" 100 "$(bash "$DECK_EDIT" get "$R/warmx.inp" nt_restart)"
  # 13. post records the frame, its declared payload size and its section list
  mkfix p13 1; mkck 200 20.0 8 1 64 1 30
  bash "$self" post "$M" 2 124 >/dev/null 2>&1; chk "13-post" 0 $?
  val "13-post-vel"      "vel.000200"    "$(python3 "$MPY" get "$M" latest_checkpoint.vel)"
  val "13-post-header"   "header.000200" "$(python3 "$MPY" get "$M" latest_checkpoint.header)"
  val "13-post-sections" "u,ion"         "$(python3 "$MPY" get "$M" latest_checkpoint.sections)"
  val "13-post-bytes"    "$(stat -c %s "$R/vel.000200")" \
                         "$(python3 "$MPY" get "$M" latest_checkpoint.payload_bytes)"
  val "13-post-status"   timeout         "$(python3 "$MPY" get "$M" status)"
  # 14. a frame whose header carries no structured rows records neither field
  mkfix p14 0; tt "$R" vel.000100 header.000100
  bash "$self" post "$M" 2 124 >/dev/null 2>&1; chk "14-post-unstructured" 0 $?
  val "14-post-vel"      "vel.000100" "$(python3 "$MPY" get "$M" latest_checkpoint.vel)"
  val "14-post-sections" ""           "$(python3 "$MPY" get "$M" latest_checkpoint.sections)"
  val "14-post-bytes"    ""           "$(python3 "$MPY" get "$M" latest_checkpoint.payload_bytes)"

  # 16. missing manifest (issue #105): refuse loudly at segment 1 with the
  #     bootstrap hint, exit 3, and no manifest.py tracebacks in any subcommand
  bash "$self" decide  "$D/absent.manifest.json" 1 >"$D/nm_d.out" 2>&1; chk "16-decide-no-manifest" 3 $?
  bash "$self" post    "$D/absent.manifest.json" 1 >"$D/nm_p.out" 2>&1; chk "16-post-no-manifest" 3 $?
  bash "$self" collect "$D/absent.manifest.json"   >"$D/nm_c.out" 2>&1; chk "16-collect-no-manifest" 3 $?
  if grep -q "Traceback" "$D/nm_d.out" "$D/nm_p.out" "$D/nm_c.out"; then
    echo "SELFTEST: 16-no-tracebacks - manifest.py traceback leaked"; st_fail=1
  fi
  if ! grep -q "init" "$D/nm_d.out"; then
    echo "SELFTEST: 16-bootstrap-hint - missing the manifest.py init hint"; st_fail=1
  fi

  # 17. collect takes the run state of check-run/scripts/run_state.py: the
  #     engine's completion line in the run log is done; a fatal line after it,
  #     no log beside a cpu_time.out, or a log still being written is failed
  mkfix c17s 0; python3 "$MPY" set "$M" status completed >/dev/null
  printf ' step 100\nRun time  =       12.500\n' > "$R/run.log"
  bash "$self" collect "$M" >"$D/c17s.out" 2>&1; chk "17-collect-slab" 0 $?
  val "17-collect-slab-status" done "$(python3 "$MPY" get "$M" status)"
  grep -q "run state: complete" "$D/c17s.out" || {
    echo "SELFTEST: 17-collect-slab-msg - the run state is not stated"; st_fail=1; }
  mkfix c17f 0 "i_amr 1"; python3 "$MPY" set "$M" status completed >/dev/null
  printf 'AMR run complete.\n' > "$R/run.log"
  bash "$self" collect "$M" >/dev/null 2>&1; chk "17-collect-forest" 0 $?
  val "17-collect-forest-status" done "$(python3 "$MPY" get "$M" status)"
  mkfix c17c 0 "i_amr 1"; python3 "$MPY" set "$M" status completed >/dev/null
  printf ' step 40\n' > "$R/run.log"
  bash "$self" collect "$M" >"$D/c17c.out" 2>&1; chk "17-collect-forest-cut" 3 $?
  grep -q "run state: in_flight" "$D/c17c.out" || {
    echo "SELFTEST: 17-collect-forest-cut-msg - the in-flight state is not stated"; st_fail=1; }
  # 17t. a fatal line after the completion line decides: terminated, failed
  mkfix c17t 0; python3 "$MPY" set "$M" status completed >/dev/null
  printf 'Run time  =       12.500\nERROR STOP\n' > "$R/run.log"
  printf '12.5\n' > "$R/cpu_time.out"
  bash "$self" collect "$M" >"$D/c17t.out" 2>&1; chk "17t-collect-fatal-after-done" 3 $?
  val "17t-collect-fatal-status" failed "$(python3 "$MPY" get "$M" status)"
  grep -q "run state: terminated" "$D/c17t.out" || {
    echo "SELFTEST: 17t-collect-fatal-msg - the terminated state is not stated"; st_fail=1; }
  # 17g. a forest chain's segment job writes no run.log: its scheduler log is
  #      read (own subdirectory, so no other fixture's file is listed)
  mkdir -p "$D/g17"; R="$D/g17/run"; M="$D/g17/run.manifest.json"; mkdir -p "$R"
  printf 'n_steps 100\ni_amr 1\n' > "$R/warmx.inp"
  python3 "$MPY" init "$M" run_dir="$R" scheduler=pbs >/dev/null
  python3 "$MPY" set "$M" status completed >/dev/null
  printf 'stack limit (ulimit -s, KiB): soft 8192, hard unlimited\n step 100\n\nAMR run complete.\n\nsegment 2: rc=0\n' > "$R/warmx_seg.o4242"
  bash "$self" collect "$M" >"$D/g17.out" 2>&1; chk "17g-collect-forest-seglog" 0 $?
  val "17g-collect-forest-seglog-status" done "$(python3 "$MPY" get "$M" status)"
  # 17h. the manifest's outputs.stdout names the leg's log; a newer job file of
  #      a later segment that HALTed beside it does not decide
  mkfix c17h 0; python3 "$MPY" set "$M" status completed >/dev/null
  python3 "$MPY" set "$M" outputs.stdout run.seg2.log >/dev/null
  printf 'Run time  =       12.500\n' > "$R/run.seg2.log"
  touch -d '-1 hour' "$R/run.seg2.log"
  printf 'HALT (segment 3): run already finished\n' > "$R/warmx_seg.o4243"
  bash "$self" collect "$M" >/dev/null 2>&1; chk "17h-collect-outputs-stdout" 0 $?
  # 17n. no run log: cpu_time.out is no evidence of completion
  mkfix c17n 0; python3 "$MPY" set "$M" status completed >/dev/null
  printf '12.5\n' > "$R/cpu_time.out"
  bash "$self" collect "$M" >"$D/c17n.out" 2>&1; chk "17n-collect-no-log" 3 $?
  grep -q "run state: no_log" "$D/c17n.out" || {
    echo "SELFTEST: 17n-collect-no-log-msg - the no-log state is not stated"; st_fail=1; }
  # 17u. without the library no state is read: exit 2, status left completed
  mkdir -p "$D/u17/run/scripts"
  cp "$MPY" "$DECK_EDIT" "$SELF/sched.sh" "$D/u17/run/scripts/"
  cp "$self" "$D/u17/run/scripts/chain_step.sh"
  mkfix c17u 0; python3 "$MPY" set "$M" status completed >/dev/null
  printf 'Run time  =       12.500\n' > "$R/run.log"
  bash "$D/u17/run/scripts/chain_step.sh" collect "$M" >"$D/c17u.out" 2>&1
  chk "17u-collect-no-library" 2 $?
  val "17u-collect-no-library-status" completed "$(python3 "$MPY" get "$M" status)"
  grep -q "run state not determined" "$D/c17u.out" || {
    echo "SELFTEST: 17u-collect-no-library-msg - the undetermined state is not stated"; st_fail=1; }

  # --- managed legs (issue #165): rate-derived sizing + nt-keyed flip ---------
  mk(){ python3 "$MPY" set "$M" "$1" "$2" >/dev/null; }   # set one manifest key on the current fixture
  spec_fixture(){ # <path> <value> : a minimal confirmed-spec entry for the flip
    printf '{\n  "physical_decisions": {\n    "i_ionosphere": {"value": %s, "provenance": "user-stated", "sanity": "spin-up at 1 then two-way at 2"}\n  }\n}\n' "$2" > "$1"
  }
  spec_field(){ # <path> <field> : print one field of the spec's i_ionosphere entry
    python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["physical_decisions"]["i_ionosphere"][sys.argv[2]])' "$1" "$2"
  }
  # 17. n_steps derived from a seeded rate and the segment walltime
  #     (36,000 usable s at 10 s/step = 3,600 steps; the milestone needs exactly that)
  mkfix m17 0
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.0 10; mk chain.milestones 3600
  bash "$self" decide "$M" 1 >/dev/null 2>&1; chk "17-rate-sizing" 0 $?
  val "17-rate-n_steps"  3600 "$(bash "$DECK_EDIT" get "$R/warmx.inp" n_steps)"
  val "17-rate-target"   3600 "$(python3 "$MPY" get "$M" chain.leg_target)"
  val "17-rate-mode"     0    "$(python3 "$MPY" get "$M" chain.leg_mode)"
  # 18. even split: a remainder just over one cap gives two EQUAL legs, not a
  #     full leg plus a runt (4,000 steps at a 3,600-step cap -> 2,000 + 2,000)
  mkfix m18 0
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.0 10; mk chain.milestones 4000
  bash "$self" decide "$M" 1 >/dev/null 2>&1; chk "18-even-split" 0 $?
  val "18-even-split-n_steps" 2000 "$(bash "$DECK_EDIT" get "$R/warmx.inp" n_steps)"
  # 19. milestone snap: restarting at 5,400 with milestones 10800,43200 targets
  #     the NEXT milestone exactly, not the far total
  mkfix m19 0; tt "$R" vel.005400 header.005400
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.0 1; mk chain.milestones 10800,43200
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "19-milestone-snap" 0 $?
  val "19-milestone-n_steps" 5400  "$(bash "$DECK_EDIT" get "$R/warmx.inp" n_steps)"
  val "19-milestone-target"  10800 "$(python3 "$MPY" get "$M" chain.leg_target)"
  # 20. cadence snap: with n_skip_v dividing the remainder, the derived leg is
  #     shortened to whole checkpoint intervals (cap 1,500 -> 1,334 -> 1,000)
  mkfix m20 0 "n_skip_v 1000"
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.0 24; mk chain.milestones 4000
  bash "$self" decide "$M" 1 >/dev/null 2>&1; chk "20-cadence-snap" 0 $?
  val "20-cadence-n_steps" 1000 "$(bash "$DECK_EDIT" get "$R/warmx.inp" n_steps)"
  # 21. the flip fires once the RESTART POINT reaches its trigger: deck AND spec
  #     updated together, with the entry's provenance preserved
  mkfix m21 1; mkck 1080 10.0 8 1 64 1 30
  spec_fixture "$R/case-spec.json" 1
  mk chain.flip.at_nt 1080; mk chain.flip.deck_key i_ionosphere
  mk chain.flip.from 1; mk chain.flip.to 2
  mk chain.flip.spec_path case-spec.json; mk chain.flip.spec_key i_ionosphere
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "21-flip-fires" 0 $?
  val "21-flip-deck"       2             "$(bash "$DECK_EDIT" get "$R/warmx.inp" i_ionosphere)"
  val "21-flip-spec"       2             "$(spec_field "$R/case-spec.json" value)"
  val "21-flip-provenance" "user-stated" "$(spec_field "$R/case-spec.json" provenance)"
  # 22. the flip does NOT fire below the trigger (the "segment fell short" arm
  #     issue #165 is about), fires exactly once above it, and is idempotent
  mkfix m22 1; mkck 100 10.0 8 1 64 1 30
  spec_fixture "$R/case-spec.json" 1
  mk chain.flip.at_nt 1080; mk chain.flip.deck_key i_ionosphere
  mk chain.flip.from 1; mk chain.flip.to 2
  mk chain.flip.spec_path case-spec.json; mk chain.flip.spec_key i_ionosphere
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "22-flip-short-proceed" 0 $?
  val "22-flip-short-deck" 1 "$(bash "$DECK_EDIT" get "$R/warmx.inp" i_ionosphere)"
  val "22-flip-short-spec" 1 "$(spec_field "$R/case-spec.json" value)"
  mkck 1080 10.8 8 1 64 1 30
  bash "$self" decide "$M" 3 >/dev/null 2>&1; chk "22-flip-fires-later" 0 $?
  val "22-flip-later-deck" 2 "$(bash "$DECK_EDIT" get "$R/warmx.inp" i_ionosphere)"
  bash "$self" decide "$M" 4 >/dev/null 2>&1; chk "22-flip-idempotent" 0 $?
  val "22-flip-idem-deck"       2             "$(bash "$DECK_EDIT" get "$R/warmx.inp" i_ionosphere)"
  val "22-flip-idem-spec"       2             "$(spec_field "$R/case-spec.json" value)"
  val "22-flip-idem-provenance" "user-stated" "$(spec_field "$R/case-spec.json" provenance)"
  # 23. HALT when the walltime cannot buy the configured minimum leg (1 h at
  #     3,600 s/step buys one step, against a 100-step floor)
  mkfix m23 0
  mk chain.leg_reserve_seconds 0; mk chain.rate_margin 1.0
  mk chain.rate.seed.0 3600; mk chain.milestones 4000; mk chain.min_steps_per_segment 100
  bash "$self" decide "$M" 1 >/dev/null 2>&1; chk "23-min-steps-halt" 3 $?
  # 24. rate feedback: `post` records the measured s/step and the NEXT decide
  #     shortens the leg accordingly (seed 10 -> measured 20 -> half the leg)
  mkfix m24 0
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.0 10; mk chain.milestones 3600,7200
  bash "$self" decide "$M" 1 >/dev/null 2>&1; chk "24-feedback-decide1" 0 $?
  val "24-feedback-leg1" 3600 "$(bash "$DECK_EDIT" get "$R/warmx.inp" n_steps)"
  bash "$self" post "$M" 1 124 72000 3600 >/dev/null 2>&1; chk "24-feedback-post" 0 $?
  val "24-feedback-measured" "20.0" "$(python3 "$MPY" get "$M" chain.rate.measured.0)"   # manifest.py coerces the recorded number
  tt "$R" vel.003600 header.003600
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "24-feedback-decide2" 0 $?
  val "24-feedback-leg2" 1800 "$(bash "$DECK_EDIT" get "$R/warmx.inp" n_steps)"
  # 25. INERTNESS: a manifest with none of the new keys takes the pre-#165 path -
  #     the deck's authored n_steps is untouched, the optional post arguments are
  #     ignored, and no managed-leg field is written into the manifest
  mkfix m25 0; tt "$R" vel.000100 header.000100
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "25-inert-decide" 0 $?
  val "25-inert-n_steps"    100 "$(bash "$DECK_EDIT" get "$R/warmx.inp" n_steps)"
  val "25-inert-nt_restart" 100 "$(bash "$DECK_EDIT" get "$R/warmx.inp" nt_restart)"
  bash "$self" post "$M" 2 124 9999 555 >/dev/null 2>&1; chk "25-inert-post" 0 $?
  val "25-inert-status" timeout "$(python3 "$MPY" get "$M" status)"
  # (42/61. inertness re-assert: the issue #206 and #215 fields must not leak here either)
  if grep -qE '"(leg_target|leg_mode|leg_rate_used|rate|wall_s|steps|s_per_step|solver_rc|finish_reason|finish_time|skipped_steps|dump_ext|nt_restart_token)"' "$M"; then
    echo "SELFTEST: 25/42-inert-manifest - a managed-leg, horizon or suffixed-extension field leaked into an unconfigured manifest"; st_fail=1
  fi
  # 26. the launch-binary assertion HALTs on a snapshot lacking a required token
  mkfix m26 0; tt "$R" vel.000100 header.000100
  printf 'stub launch binary without the recipe token\n' > "$R/warmx"
  mk chain.binary_requires n_iono_ref_adv
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "26-binary-missing-token" 3 $?
  printf 'stub launch binary carrying n_iono_ref_adv\n' > "$R/warmx"
  python3 "$MPY" set "$M" status pending   # a HALT latches status=failed; reset for the retry
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "26-binary-token-present" 0 $?

  # --- time horizon + frame completeness (issue #206) -------------------------
  # 27. the restart point is already AT the deck's t_finish -> decide HALTs the
  #     chain with status=completed instead of queueing one-step legs
  mkfix h27 0 "t_finish 100.0"; mkck 200 120.0
  bash "$self" decide "$M" 2 >"$D/h27.out" 2>&1; chk "27-horizon-decide-halt" 3 $?
  val "27-horizon-status" completed "$(python3 "$MPY" get "$M" status)"
  val "27-horizon-reason" t_finish  "$(python3 "$MPY" get "$M" chain.finish_reason)"
  # 28. short of the horizon -> no false halt, the restart point is set as usual
  mkfix h28 0 "t_finish 100.0"; mkck 200 80.0
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "28-horizon-decide-proceed" 0 $?
  val "28-horizon-nt_restart" 200 "$(bash "$DECK_EDIT" get "$R/warmx.inp" nt_restart)"
  # 29. post on a horizon-reaching leg records COMPLETED (not chaining) even with
  #     chain.n_steps_total still far ahead, and refuses the unrepresentative rate
  #     sample. The step count is REPRESENTATIVE (500 >> RATE_MIN_STEPS), so the
  #     horizon arm is the only thing that can refuse it - and its own message is
  #     asserted (review catch: at steps=1 the min-steps floor masked this arm).
  mkfix h29 0 "t_finish 100.0"; mkck 200 120.0
  mk chain.leg_mode 0; mk chain.n_steps_total 250000
  bash "$self" post "$M" 2 0 3600 500 >"$D/h29.out" 2>&1; chk "29-horizon-post" 0 $?
  val "29-horizon-post-status" completed "$(python3 "$MPY" get "$M" status)"
  val "29-horizon-post-reason" t_finish  "$(python3 "$MPY" get "$M" chain.finish_reason)"
  val "29-horizon-post-norate" ""        "$(python3 "$MPY" get "$M" chain.rate.measured.0)"
  grep -q "ended at the deck's model-time horizon after" "$D/h29.out" || {
    echo "SELFTEST: 29-horizon-post-norate-msg - the horizon rate-refusal message is missing"; st_fail=1; }
  if grep -q "recorded as chaining" "$D/h29.out"; then
    echo "SELFTEST: 29-horizon-post-classification - a horizon leg was recorded as chaining"; st_fail=1
  fi
  # 29b. the separate RATE_MIN_STEPS floor, on a deck WITHOUT t_finish: a leg too
  #      short to be a rate sample is refused by the floor alone, with its own message
  mkfix h29b 0; mkck 200 42.0
  mk chain.leg_mode 0
  bash "$self" post "$M" 2 0 3600 1 >"$D/h29b.out" 2>&1; chk "29b-minsteps-post" 0 $?
  val "29b-minsteps-norate" "" "$(python3 "$MPY" get "$M" chain.rate.measured.0)"
  grep -q "below the 10-step floor" "$D/h29b.out" || {
    echo "SELFTEST: 29b-minsteps-msg - the min-steps rate-refusal message is missing"; st_fail=1; }
  if grep -q "model-time horizon" "$D/h29b.out"; then
    echo "SELFTEST: 29b-minsteps-scope - the horizon refusal fired on a deck without t_finish"; st_fail=1
  fi
  # 30. the corrected-premise gap: managed legs armed on a t_finish deck WITHOUT
  #     chain.n_steps_total - a clean leg short of the horizon must still chain
  mkfix h30 0 "t_finish 100.0"; mkck 200 80.0
  mk chain.leg_mode 0
  bash "$self" post "$M" 2 0 3600 500 >/dev/null 2>&1; chk "30-horizon-post-nototal" 0 $?
  val "30-horizon-post-nototal-status" timeout "$(python3 "$MPY" get "$M" status)"
  # 31. INERT on a deck without t_finish: the pre-#206 chain.n_steps_total remap
  mkfix h31 0; mkck 100 42.0
  mk chain.leg_mode 0; mk chain.n_steps_total 250000
  bash "$self" post "$M" 2 0 3600 500 >"$D/h31.out" 2>&1; chk "31-horizon-inert-post" 0 $?
  val "31-horizon-inert-status" timeout "$(python3 "$MPY" get "$M" status)"
  val "31-horizon-inert-noreason" ""    "$(python3 "$MPY" get "$M" chain.finish_reason)"
  grep -q "of 250000" "$D/h31.out" || {
    echo "SELFTEST: 31-horizon-inert - the step-total classification message is missing"; st_fail=1; }
  # 32. a TIME-cadence deck cannot be snapped: say so once, and only there
  mkfix c32 0 "t_skip_v 600.0"
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.0 10; mk chain.milestones 3600
  bash "$self" decide "$M" 1 >"$D/c32.out" 2>&1; chk "32-tskip-decide" 0 $?
  grep -q "TIME cadence" "$D/c32.out" || {
    echo "SELFTEST: 32-tskip-note - the time-cadence note is missing"; st_fail=1; }
  mkfix c32b 0 "n_skip_v 1000"
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.0 24; mk chain.milestones 4000
  bash "$self" decide "$M" 1 >"$D/c32b.out" 2>&1; chk "32-nskip-decide" 0 $?
  if grep -q "TIME cadence" "$D/c32b.out"; then
    echo "SELFTEST: 32-tskip-note-scope - the time-cadence note fired on an n_skip_v deck"; st_fail=1
  fi
  # 33. the off-cadence seam WARN fires only when a continuation state is armed
  mkfix c33 0 "t_skip_v 600.0" "i_pcg_warm 1"
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.0 10; mk chain.milestones 3600
  bash "$self" decide "$M" 1 >"$D/c33.out" 2>&1; chk "33-pcgwarm-decide" 0 $?
  grep -q "i_pcg_warm=1 is armed" "$D/c33.out" || {
    echo "SELFTEST: 33-tskip-warn-pcgwarm - the off-cadence continuation WARN is missing"; st_fail=1; }
  if grep -q "is armed" "$D/c32.out"; then
    echo "SELFTEST: 33-tskip-warn-scope - the continuation WARN fired with nothing armed"; st_fail=1
  fi
  # 34. i_write_vel_end=0 on an unsnapped leg discards the leg's tail work
  mkfix c34 0 "t_skip_v 600.0" "i_write_vel_end 0"
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.0 10; mk chain.milestones 3600
  bash "$self" decide "$M" 1 >"$D/c34.out" 2>&1; chk "34-velend-decide" 0 $?
  grep -q "i_write_vel_end=0" "$D/c34.out" || {
    echo "SELFTEST: 34-velend-warn - the discarded-tail WARN is missing"; st_fail=1; }
  # 40. a frame whose payload size cannot be evaluated is ACCEPTED with a note
  #     (this is what keeps every zero-length fixture above green)
  mkfix t40 0; tt "$R" vel.000100 header.000100
  bash "$self" decide "$M" 2 >"$D/t40.out" 2>&1; chk "40-size-cannot-check" 0 $?
  grep -q "cannot verify the payload size" "$D/t40.out" || {
    echo "SELFTEST: 40-size-cannot-check-msg - the unverifiable-size note is missing"; st_fail=1; }
  # 41. continuation sections: the neutral-deck tau_open profile `ema` is a
  #     soft fallback (WARN, the running mean cold-seeds)
  mkfix s41b 0 "i_tau_open_neutral 1"; mkck 200 20.0
  bash "$self" decide "$M" 2 >"$D/s41b.out" 2>&1; chk "41b-ema-absent" 0 $?
  grep -q "carries no 'ema' section" "$D/s41b.out" || {
    echo "SELFTEST: 41b-ema-absent-warn - the absent-section WARN is missing"; st_fail=1; }
  # 43. a t_finish deck needs NO step target: the leg is sized to the walltime cap
  #     (36,000 usable s at 10 s/step = 3,600 steps), and the horizon ends the chain
  mkfix h43 1 "t_finish 172800.0" "t_skip_v 600.0"
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.1 10
  bash "$self" decide "$M" 1 >"$D/h43.out" 2>&1; chk "43-horizon-sizing" 0 $?
  val "43-horizon-n_steps" 3600 "$(bash "$DECK_EDIT" get "$R/warmx.inp" n_steps)"
  val "43-horizon-target"  3600 "$(python3 "$MPY" get "$M" chain.leg_target)"
  # 44. a deck carrying BOTH a step total and a t_finish horizon completes on
  #     WHICHEVER is reached (the solver stops on the first): the step total here
  mkfix h44 0 "t_finish 172800.0"; mkck 3600 900.0
  mk chain.leg_mode 0; mk chain.n_steps_total 3600
  bash "$self" post "$M" 2 0 36000 3600 >"$D/h44.out" 2>&1; chk "44-both-targets-post" 0 $?
  val "44-both-targets-status" completed "$(python3 "$MPY" get "$M" status)"
  val "44-both-targets-noreason" ""       "$(python3 "$MPY" get "$M" chain.finish_reason)"
  # 45. without a target AND without t_finish the refusal stands (unchanged)
  mkfix h45 0
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.0 10
  bash "$self" decide "$M" 1 >/dev/null 2>&1; chk "45-no-target-no-horizon" 3 $?
  # 46. HORIZON leg + STEP cadence + no step target (the shipped t_finish authoring
  #     pattern): the leg is snapped to a whole n_skip_v interval (cap 1,500 -> 1,200
  #     at n_skip_v=600), so its terminal write IS a cadence checkpoint - no note,
  #     no WARN, even with a continuation state armed (review catch)
  mkfix h46 0 "t_finish 172800.0" "n_skip_v 600" "i_pcg_warm 1"
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.0 24
  bash "$self" decide "$M" 1 >"$D/h46.out" 2>&1; chk "46-horizon-cadence-snap" 0 $?
  val "46-horizon-snap-n_steps" 1200 "$(bash "$DECK_EDIT" get "$R/warmx.inp" n_steps)"
  val "46-horizon-snap-target"  1200 "$(python3 "$MPY" get "$M" chain.leg_target)"
  if grep -q "off-cadence" "$D/h46.out"; then
    echo "SELFTEST: 46-horizon-snap-quiet - a snapped horizon leg still reported an off-cadence write"; st_fail=1
  fi
  # 47. HORIZON leg the snap CANNOT place (one whole n_skip_v=5,000 interval does not
  #     fit under the 1,500-step cap): the off-cadence note fires and so does the
  #     armed-continuation WARN - the class that was silent before the review
  mkfix h47 0 "t_finish 172800.0" "n_skip_v 5000" "i_pcg_warm 1"
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.0 24
  bash "$self" decide "$M" 1 >"$D/h47.out" 2>&1; chk "47-horizon-unsnappable" 0 $?
  val "47-horizon-unsnappable-n_steps" 1500 "$(bash "$DECK_EDIT" get "$R/warmx.inp" n_steps)"
  grep -q "not a whole number of n_skip_v=5000" "$D/h47.out" || {
    echo "SELFTEST: 47-horizon-unsnappable-note - the off-cadence note is missing"; st_fail=1; }
  grep -q "i_pcg_warm=1 is armed" "$D/h47.out" || {
    echo "SELFTEST: 47-horizon-unsnappable-warn - the off-cadence continuation WARN is missing"; st_fail=1; }
  # 48. the same keying on a STEP-TARGET leg: 3,500 steps at a 1,500-step cap splits
  #     into 3 legs of 1,167, which n_skip_v=1,000 cannot divide, so the note fires
  #     with the i_ipot_precon=2 and i_write_vel_end=0 WARNs
  mkfix c48 0 "n_skip_v 1000" "i_ipot_precon 2" "i_write_vel_end 0"
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.0 24; mk chain.milestones 3500
  bash "$self" decide "$M" 1 >"$D/c48.out" 2>&1; chk "48-target-unsnappable" 0 $?
  val "48-target-unsnappable-n_steps" 1167 "$(bash "$DECK_EDIT" get "$R/warmx.inp" n_steps)"
  grep -q "not a whole number of n_skip_v=1000" "$D/c48.out" || {
    echo "SELFTEST: 48-target-unsnappable-note - the off-cadence note is missing"; st_fail=1; }
  grep -q "i_ipot_precon=2 is armed" "$D/c48.out" || {
    echo "SELFTEST: 48-target-unsnappable-precon - the i_ipot_precon=2 WARN is missing"; st_fail=1; }
  grep -q "i_write_vel_end=0" "$D/c48.out" || {
    echo "SELFTEST: 48-target-unsnappable-velend - the discarded-tail WARN is missing"; st_fail=1; }
  # 48b. the snapped step-target leg stays quiet (arm 20's configuration): the
  #      advisories are keyed on the terminal write, not on the cadence class
  mkfix c48b 0 "n_skip_v 1000" "i_pcg_warm 1"
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.0 24; mk chain.milestones 4000
  bash "$self" decide "$M" 1 >"$D/c48b.out" 2>&1; chk "48b-target-snapped" 0 $?
  val "48b-target-snapped-n_steps" 1000 "$(bash "$DECK_EDIT" get "$R/warmx.inp" n_steps)"
  if grep -qE "off-cadence|is armed" "$D/c48b.out"; then
    echo "SELFTEST: 48b-target-snapped-quiet - a snapped leg reported an off-cadence write"; st_fail=1
  fi

  # --- nt_scale-suffixed checkpoint extensions (issue #215) -------------------
  # 49. the acceptance arm: an nt_scale=1000 rundir writes vel.00012k, which the
  #     pre-#215 anchored-numeric discovery could not see at all ("no checkpoint
  #     dump found"). Discovery finds it and the deck is addressed in the reader's
  #     own grammar (param_reader.f read_params() -> `nt_restart 12k`).
  mkfix x49 0 "nt_scale 1000"; mkck 12000 20.0 8 1 64 1000
  bash "$self" decide "$M" 2 >"$D/x49.out" 2>&1; chk "49-suffixed-decide" 0 $?
  val "49-suffixed-nt_restart" "12k"  "$(bash "$DECK_EDIT" get "$R/warmx.inp" nt_restart)"
  val "49-suffixed-dump_step"  12000  "$(python3 "$MPY" get "$M" latest_checkpoint.dump_step)"
  val "49-suffixed-token"      "12k"  "$(python3 "$MPY" get "$M" next_restart.nt_restart_token)"
  # 50. the torn fallback orders by the DECODED step, not lexically: a one-byte-short
  #     vel.00012k rewinds to vel.00011k and records the decoded step as skipped
  mkfix x50 0 "nt_scale 1000"
  mkck 11000 10.0 8 1 64 1000; mkck 12000 20.0 8 1 64 1000
  shrink "$R/vel.00012k"
  bash "$self" decide "$M" 2 >"$D/x50.out" 2>&1; chk "50-suffixed-torn" 0 $?
  val "50-suffixed-torn-nt" "11k"  "$(bash "$DECK_EDIT" get "$R/warmx.inp" nt_restart)"
  val "50-suffixed-skipped" 12000  "$(python3 "$MPY" get "$M" chain.skipped_steps)"
  grep -q "step 12000 SKIPPED as incomplete" "$D/x50.out" || {
    echo "SELFTEST: 50-suffixed-torn-msg - the skipped-step advisory is missing"; st_fail=1; }
  # 51. post on the suffixed family records the extension beside the step
  mkfix x51 0 "nt_scale 1000"; mkck 12000 20.0 8 1 64 1000
  bash "$self" post "$M" 2 124 >/dev/null 2>&1; chk "51-suffixed-post" 0 $?
  val "51-suffixed-post-vel" "vel.00012k" "$(python3 "$MPY" get "$M" latest_checkpoint.vel)"
  val "51-suffixed-post-ext" "00012k"     "$(python3 "$MPY" get "$M" latest_checkpoint.dump_ext)"
  # 52. the issue #206 horizon machinery follows the extension too: the model time
  #     must be read from header.00012k, not a reconstructed header.012000
  mkfix x52 0 "t_finish 100.0" "nt_scale 1000"; mkck 12000 120.0 8 1 64 1000
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "52-suffixed-horizon" 3 $?
  val "52-suffixed-horizon-status" completed "$(python3 "$MPY" get "$M" status)"
  val "52-suffixed-horizon-reason" t_finish  "$(python3 "$MPY" get "$M" chain.finish_reason)"
  # 53. the ion-section guard follows the extension: a suffixed frame with no ion
  #     section still HALTs an i_ionosphere>=1 leg
  mkfix x53 2 "nt_scale 1000"; mkck 12000 20.0 8 1 64 1000
  bash "$self" decide "$M" 2 >"$D/x53.out" 2>&1; chk "53-suffixed-ion" 3 $?
  grep -q "header.00012k" "$D/x53.out" || {
    echo "SELFTEST: 53-suffixed-ion-msg - the refusal does not name the suffixed header"; st_fail=1; }
  # 55. two encoding families in one rundir (nt_scale changed between legs) is
  #     ambiguous - refuse rather than pick a convention
  mkfix x55 0; tt "$R" vel.000200 header.000200 vel.00012k header.00012k
  bash "$self" decide "$M" 2 >"$D/x55.out" 2>&1; chk "55-mixed-encoding" 3 $?
  grep -q "mixed step-encoding families" "$D/x55.out" || {
    echo "SELFTEST: 55-mixed-encoding-msg - the mixed-encoding refusal is missing"; st_fail=1; }
  # 56. LEGACY debris carrying a SUFFIXED extension is refused the same way (the
  #     detector matches the family, not the step encoding)
  mkfix x56 0 "nt_scale 1000"; mkck 12000 20.0 8 1 64 1000
  tt "$R" vel_0.00012k header_0.00012k
  bash "$self" decide "$M" 2 >"$D/x56.out" 2>&1; chk "56-legacy-suffixed" 3 $?
  grep -q "the program that wrote it" "$D/x56.out" || {
    echo "SELFTEST: 56-legacy-suffixed-msg - the legacy-set refusal is missing"; st_fail=1; }
  # 57. an nt_scale the grammar cannot encode: ckpt_ext writes a '?' magnitude
  #     byte and the trimmed 5-digit name is addressable by NO nt_restart token
  mkfix x57 0 "nt_scale 2"; tt "$R" vel.00006 header.00006
  bash "$self" decide "$M" 2 >"$D/x57.out" 2>&1; chk "57-unsupported-nt_scale" 3 $?
  grep -q "nt_scale=2 writes a bare 5-digit checkpoint extension" "$D/x57.out" || {
    echo "SELFTEST: 57-unsupported-nt_scale-msg - the located refusal is missing"; st_fail=1; }
  grep -q "fileop_subs.f" "$D/x57.out" || {
    echo "SELFTEST: 57-unsupported-nt_scale-cite - the refusal does not name the grammar"; st_fail=1; }
  # 58. the lossy-encode class: the extension is a floor of nt, so an off-multiple
  #     terminal dump (i_write_vel_end) carries a header nt ABOVE the encoded step.
  #     The deck token must name the FILE (12k) while the chain arithmetic uses the
  #     header's exact nt (12345) - here the leg to milestone 20000 is 7,655 steps.
  mkfix x58 0 "nt_scale 1000"; mkck 12345 20.0 8 1 64 1000
  mk resources.per_segment_walltime 10:00:00; mk chain.leg_reserve_seconds 0
  mk chain.rate_margin 1.0; mk chain.rate.seed.0 1; mk chain.milestones 20000
  bash "$self" decide "$M" 2 >"$D/x58.out" 2>&1; chk "58-header-nt" 0 $?
  val "58-header-nt-token"     "12k" "$(bash "$DECK_EDIT" get "$R/warmx.inp" nt_restart)"
  val "58-header-nt-dump_step" 12345 "$(python3 "$MPY" get "$M" latest_checkpoint.dump_step)"
  val "58-header-nt-n_steps"   7655  "$(bash "$DECK_EDIT" get "$R/warmx.inp" n_steps)"
  grep -q "encodes step 12000 but its header records nt=12345" "$D/x58.out" || {
    echo "SELFTEST: 58-header-nt-note - the floor-vs-header NOTE is missing"; st_fail=1; }
  # 59. segment 1 with a legitimately suffixed deck restart point: the flip trigger
  #     is keyed on the deck's own nt_restart, which a plain digit test read as 0
  #     (so the flip never fired). Independent of nt_scale - `nt_restart 12k` is
  #     legal deck grammar on any deck (param_reader.f read_params()).
  mkfix x59 1 "i_restart 1" "nt_restart 12k"
  mk chain.flip.at_nt 12000; mk chain.flip.deck_key i_ionosphere
  mk chain.flip.from 1; mk chain.flip.to 2
  bash "$self" decide "$M" 1 >"$D/x59.out" 2>&1; chk "59-seg1-suffixed-decide" 0 $?
  val "59-seg1-suffixed-flip" 2 "$(bash "$DECK_EDIT" get "$R/warmx.inp" i_ionosphere)"
  grep -q "at reached nt=12000" "$D/x59.out" || {
    echo "SELFTEST: 59-seg1-suffixed-reached - the flip did not read the suffixed restart point"; st_fail=1; }
  # 60. GRAMMAR TABLE: the encode text is the byte-identity certificate for the
  #     nt_scale=1 path - ext_token('000100') must print exactly the '100' the
  #     controller has always written, and ext_step must match `sed 's/0*//'`.
  #     The sixth column is the extension the reader REBUILDS from that token: it
  #     equals the input exactly when the frame is addressable, and the 7-digit row
  #     pins the class that is NOT (the token cannot express a non-canonical width,
  #     which is why decide asserts this round trip before writing the deck).
  gt(){ # gt <label> <ext> <want_mult> <want_step> <want_token> <want_reader_form>
    val "60-mult-$1"   "$3" "$(ext_mult        "$2" || echo REJECT)"
    val "60-step-$1"   "$4" "$(ext_step        "$2" || echo REJECT)"
    val "60-token-$1"  "$5" "$(ext_token       "$2" || echo REJECT)"
    val "60-rdform-$1" "$6" "$(ext_reader_form "$2" || echo REJECT)"
  }
  gt 6digit   000100  1       100      100    000100
  gt k        00012k  1000    12000    12k    00012k
  gt c        00012c  100     1200     12c    00012c
  gt m        00012m  1000000 12000000 12m    00012m
  gt zero     000000  1       0        0      000000
  gt 7digit   0000100 1       100      100    000100
  gt bare5    00006   1       6        6      000006
  gt word     old     REJECT  REJECT   REJECT REJECT
  gt doublek  00012kk REJECT  REJECT   REJECT REJECT
  gt embedded 12c34   REJECT  REJECT   REJECT REJECT
  gt empty    ""      REJECT  REJECT   REJECT REJECT
  # 61. INERTNESS: an nt_scale=1 rundir writes the plain integer nt_restart and
  #     NEITHER suffixed-family manifest field (the additive-schema guarantee)
  mkfix x61 0; mkck 100 10.0
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "61-inert-decide" 0 $?
  val "61-inert-nt_restart" 100 "$(bash "$DECK_EDIT" get "$R/warmx.inp" nt_restart)"
  bash "$self" post "$M" 2 124 >/dev/null 2>&1; chk "61-inert-post" 0 $?
  val "61-inert-vel"      "vel.000100" "$(python3 "$MPY" get "$M" latest_checkpoint.vel)"
  val "61-inert-dump_ext" ""           "$(python3 "$MPY" get "$M" latest_checkpoint.dump_ext)"
  val "61-inert-token"    ""           "$(python3 "$MPY" get "$M" next_restart.nt_restart_token)"
  if grep -qE '"(dump_ext|nt_restart_token)"' "$M"; then
    echo "SELFTEST: 61-inert-manifest - a suffixed-family field leaked into an nt_scale=1 manifest"; st_fail=1
  fi
  # 62. BARE-5-DIGIT DEBRIS (issue #215 review): a pre-landing leg at an
  #     unsupported nt_scale (2, 10, 60 ...) left `vel.00006` behind, and the
  #     operator has since set nt_scale 1 as the new refusal instructs - so the
  #     nt_scale guard no longer fires and the loose all-digit decode accepts the
  #     name. The reader can only rebuild `000006` from any token, so the leg would
  #     terminate looking for a file that is not on disk. The round-trip assertion
  #     is what keeps that refusal.
  mkfix x62 0 "nt_scale 1"; tt "$R" vel.00006 header.00006
  bash "$self" decide "$M" 2 >"$D/x62.out" 2>&1; chk "62-bare5-debris" 3 $?
  grep -q "cannot be addressed by any nt_restart token" "$D/x62.out" || {
    echo "SELFTEST: 62-bare5-debris-msg - the unaddressable-extension refusal is missing"; st_fail=1; }
  val "62-bare5-deck-untouched" "" "$(bash "$DECK_EDIT" get "$R/warmx.inp" nt_restart)"
  # 62b. the 7-digit legacy-fixture width is the same class and refuses the same way
  mkfix x62b 0; tt "$R" vel.0000100 header.0000100
  bash "$self" decide "$M" 2 >"$D/x62b.out" 2>&1; chk "62b-7digit-debris" 3 $?
  grep -q "rebuilds '000100' from 'nt_restart 100'" "$D/x62b.out" || {
    echo "SELFTEST: 62b-7digit-debris-msg - the refusal does not name the rebuilt extension"; st_fail=1; }
  # 63. one program per chain (issue #903): a frame of the form of record (no filt_form
  #     row) before a launch binary of the grid-scale filter rule halts, and so does a
  #     frame of the rule before a binary of the form of record; a frame and a binary of
  #     one form proceed, and no binary on disk leaves the guard inert (case 1 above)
  mkfix x63 0; mkck 100 50.0
  printf 'set_labels filt_form\n' > "$R/warmx"
  bash "$self" decide "$M" 2 >"$D/x63.out" 2>&1; chk "63-record-frame-rule-binary" 3 $?
  grep -q "carries no filt_form row" "$D/x63.out" || {
    echo "SELFTEST: 63-record-frame-rule-binary-msg - the straddle refusal is missing"; st_fail=1; }
  val "63-deck-untouched" "" "$(bash "$DECK_EDIT" get "$R/warmx.inp" nt_restart)"
  mkfix x63b 0; mkck 100 50.0
  echo " filt_form  1.0000000000000000" >> "$R/header.000100"
  printf 'set_labels\n' > "$R/warmx"
  bash "$self" decide "$M" 2 >"$D/x63b.out" 2>&1; chk "63b-rule-frame-record-binary" 3 $?
  grep -q "carries the row filt_form 1.0000000000000000" "$D/x63b.out" || {
    echo "SELFTEST: 63b-rule-frame-record-binary-msg - the straddle refusal is missing"; st_fail=1; }
  mkfix x63c 0; mkck 100 50.0
  echo " filt_form  1.0000000000000000" >> "$R/header.000100"
  printf 'set_labels filt_form\n' > "$R/warmx"
  bash "$self" decide "$M" 2 >/dev/null 2>&1; chk "63c-one-form-proceeds" 0 $?
  val "63c-nt_restart" 100 "$(bash "$DECK_EDIT" get "$R/warmx.inp" nt_restart)"

  rm -rf "$D"
  if [ "$st_fail" -eq 0 ]; then echo "SELFTEST PASS"; else echo "SELFTEST FAIL"; fi
  return "$st_fail"
}

cmd="${1:?decide|post|collect|--selftest}"
if [ "$cmd" = "--selftest" ]; then chain_selftest; exit $?; fi
mani="${2:?manifest}"

# Missing-manifest guard (issue #105): decide/post/collect read chain policy
# through manifest.py and assume run.manifest.json exists (the run-stage
# launch machinery creates it; an ad-hoc chain initializes one explicitly).
# Without this guard, `decide 1` printed PROCEED through a wall of
# manifest.py tracebacks (and an empty max_segments test error), the segment
# ran, `post` failed to record the checkpoint, and the NEXT decide halted on
# the empty manifest - a confusing two-segment-later failure.  Refuse loudly
# up front with the exact bootstrap one-liner instead.
if [ ! -f "$mani" ]; then
  { echo "ERROR (chain_step $cmd): manifest '$mani' does not exist."
    echo "Initialize a fresh chain first, e.g.:"
    echo "  python3 \"$MPY\" init \"$mani\" run_dir=\"\$PWD\" scheduler=<slurm|moab|pbs|lsf> \\"
    echo "    chain.max_segments=<N> resources.per_segment_walltime=<HH:MM:SS>"
  } >&2
  exit 3
fi

case "$cmd" in
decide)
  seg="${3:?seg_index}"; prev="${4:-}"
  rundir=$(mget "$mani" run_dir); stop=$(mget "$mani" chain.stop_file); sched=$(mget "$mani" scheduler)
  maxseg=$(mget "$mani" chain.max_segments); cap=$(mget "$mani" chain.cumulative_walltime_cap)
  per=$(mget "$mani" resources.per_segment_walltime); status=$(mget "$mani" status)
  halt(){ mset "$mani" status "${2:-halted}"; mset "$mani" current_stage halted
          echo "HALT (segment $seg): $1"; exit 3; }
  [ -n "$stop" ] && [ -e "$stop" ] && halt "stop-file present ($stop)"
  [ "$seg" -gt "$maxseg" ] && halt "max_segments cap ($maxseg) reached"
  capS=$(hms "$cap"); usedS=$(( (seg-1) * $(hms "$per") ))
  [ "$capS" -gt 0 ] && [ "$usedS" -ge "$capS" ] && halt "cumulative-walltime cap reached (${usedS}s >= ${capS}s)"
  # Completion/failure are judged from the MANIFEST (set by each segment's `post`
  # from the solver's own exit code) - scheduler-independent and robust. This is
  # essential on Moab/Torque, where a wall-clock termination is reported as Completed/Removed,
  # indistinguishable from a clean finish (see sched.sh).
  case "$status" in
    completed|done) halt "run already finished (manifest status=$status)" completed ;;
    failed)         halt "run status=failed (prior validate/segment failure)" failed ;;
  esac
  # Scheduler cross-check: catch a predecessor terminated OUTSIDE the solver
  # (canceljob/scancel, node failure) that never ran `post`. Only an unambiguous
  # FAILED/CANCELLED halts; a TIMEOUT-style termination is the normal restart trigger,
  # and a (Moab-ambiguous) COMPLETED is deferred to the manifest check above.
  if [ -n "$prev" ]; then
    case "$(sched_job_state "$sched" "$prev")" in
      FAILED|CANCELLED) halt "previous segment $prev FAILED/CANCELLED at the scheduler - not advancing" failed ;;
    esac
  fi
  if [ "$seg" -gt 1 ]; then
    # Hoisted once: the ion mode drives the post-selection section guards.
    iono=$(get_inp "$rundir" i_ionosphere)
    IONO_ON=0; [ -n "$iono" ] && [ "$iono" -ge 1 ] 2>/dev/null && IONO_ON=1
    # ---- legacy (pre-container) checkpoint sets. The container writes exactly
    # header.<ext> + vel.<ext> on every deck class, so any per-zone, ion-pair or
    # AMR-sidecar family in the rundir is an ARCHIVED set. Refuse rather than
    # restart from the container names beside it.
    lz=$(legacy_zoned "$rundir")
    [ -n "$lz" ] && halt "legacy pre-container checkpoint file '$lz' is present: the checkpoint container (issue #287) writes only header.<ext> + vel.<ext>, on single-zone, zoned and patch-AMR decks alike, so this rundir mixes an archived set with container frames and 'the newest checkpoint' is ambiguous. Continue the archived set with the program that wrote it, or move the legacy family aside." failed
    # ---- checkpoint extension grammar (issue #215): the deck's nt_scale selects
    # how ckpt_ext names every frame, and only the four values below round-trip
    # through the reader. Any other value writes a '?' magnitude byte and the
    # Fortran name trim leaves a bare 5-digit name that no nt_restart token
    # can address - a run that cannot be restarted at all. Refuse here rather than
    # queue a segment that must fail. Unreadable / absent reads as the default 1.
    nsraw=$(get_inp "$rundir" nt_scale); nscale=""
    if [ -n "$nsraw" ]; then
      nscale=$(fnum "$nsraw")
      [ -n "$nscale" ] && nscale=$(printf '%.0f' "$nscale" 2>/dev/null)
      case "$nscale" in *[!0-9]*) nscale="" ;; esac
    fi
    dsfx=$(scale_suffix "${nscale:-1}") ||
      halt "nt_scale=$nsraw writes a bare 5-digit checkpoint extension (the ONE extension grammar in the tree, fileop_subs.f ckpt_ext(), writes a '?' magnitude byte for any value outside 1, 100, 1000, 1000000, and the same routine on the reader side can build only a 6-digit extension or a 5-digit one with a c/k/m suffix) - such a run cannot be restarted by any deck. Set nt_scale to 1, 100, 1000 or 1000000 and re-run the leg." failed
    cands=$(all_exts "$rundir")
    nonemsg="no committed checkpoint frame found to restart from (a frame is header.<ext> plus vel.<ext>; the header is written last and is the commit record)"
    # ---- uncommitted payloads: a vel.<ext> with no header beside it. Advisory,
    # never a refusal on its own - the leg simply restarts from the newest
    # COMMITTED frame - but it is the signal the operator needs to read a
    # terminated leg, so name every one of them once.
    orph=$(orphan_vels "$rundir")
    for cand in $orph; do
      echo "NOTE segment $seg: vel.$cand (step $(ext_step "$cand")) has no header.$cand beside it - that frame was never committed (the header is written LAST, after the payload is closed and every rank's MPI-IO verdict is clean), so it is not a restart source."
    done
    # ---- one encoding family per rundir (issue #215). The deck's nt_scale can be
    # changed between legs (it is restart-changeable), which would leave two
    # extension families side by side and make "the newest checkpoint" a question
    # about two different naming conventions. Refuse instead.
    encs=""
    for ext in $cands; do
      esfx=$(ext_suffix "$ext"); esfx="${esfx:-6-digit}"
      case " $encs " in *" $esfx "*) ;; *) encs="${encs:+$encs }$esfx" ;; esac
    done
    case "$encs" in
      *" "*) halt "mixed step-encoding families: the rundir carries checkpoint extensions of more than one form ($encs) - the deck's nt_scale changed between legs (fileop_subs.f ckpt_ext()), so the newest frame is ambiguous, not restarting" failed ;;
    esac
    # Size-verified discovery (issues #206/#287): walk the candidate extensions
    # newest-first and take the newest COMPLETE frame. Existence alone cannot see
    # a truncated payload - MPI-IO creates the file at open time and fills it
    # afterwards - and the header's own `#end` row states the size it must have.
    sel=""; skipped=""
    for ext in $cands; do
      if step_ok "$rundir" "$ext"; then sel="$ext"; break; fi
      cand=$(ext_step "$ext")
      echo "WARN segment $seg: checkpoint step $cand SKIPPED as incomplete - $SIZE_WHY. Falling back to the newest complete frame. A matching size does not prove the write completed - MPI-IO can extend a file to its top offset before the lower offsets land - it rules out the common truncation class."
      skipped="${skipped:+$skipped }$cand"
    done
    if [ -n "$skipped" ]; then
      allskip=$(mget "$mani" chain.skipped_steps)
      for cand in $skipped; do
        case ",${allskip}," in *",$cand,"*) ;; *) allskip="${allskip:+$allskip,}$cand" ;; esac
      done
      mset "$mani" chain.skipped_steps "$allskip"
    fi
    if [ -z "$sel" ]; then
      [ -n "$skipped" ] &&
        halt "every checkpoint frame on disk is incomplete (inspected: $skipped) - last refusal: $SIZE_WHY" failed
      halt "$nonemsg" failed
    fi
    # The selected EXTENSION is the primary key: the frame's two file names and
    # every manifest name below are `<family>.$s6`, so they follow whatever the
    # solver actually wrote instead of being rebuilt from an integer (issue #215).
    s6="$sel"
    step=$(ext_step "$sel")
    ssfx=$(ext_suffix "$sel")
    if [ -n "$ssfx" ]; then
      # Suffixed family only: the extension encodes floor(nt/nt_scale)*nt_scale, so
      # it can sit up to nt_scale-1 below the true step (an off-multiple cadence or
      # i_write_vel_end terminal dump). The header's own `nt` row is exact and is
      # what the flip trigger, the leg target and the step-total classification
      # must be keyed on. On the unsuffixed family the two agree by construction,
      # so no header read is added to that path.
      hnt=$(hdr_val "$rundir/header.$s6" nt)
      [ -n "$hnt" ] && hnt=$(printf '%.0f' "$hnt" 2>/dev/null)
      case "${hnt:-x}" in *[!0-9]*) hnt="" ;; esac
      if [ -n "$hnt" ]; then
        [ "$hnt" = "$step" ] ||
          echo "NOTE segment $seg: checkpoint extension '$sel' encodes step $step but its header records nt=$hnt - the extension is a floor of nt at nt_scale>1 (fileop_subs.f ckpt_ext()); the chain arithmetic uses the header's exact $hnt and the deck token still names '$sel'"
        step="$hnt"
      fi
    fi
    # Deck/disk encoding disagreement is LEGAL - the writer keys off nt_scale, the
    # reader off the nt_restart token's own suffix - but this leg would then write
    # a second extension family beside the one it restarted from, which the next
    # decide refuses as a mixed rundir. Advisory, never a refusal.
    [ "$dsfx" = "$ssfx" ] ||
      echo "WARN segment $seg: the deck's nt_scale writes '${dsfx:-6-digit}'-form checkpoint extensions but the selected checkpoint carries the '${ssfx:-6-digit}' form - this leg restarts correctly, but its own dumps start a SECOND extension family that the next decide refuses as a mixed rundir. Align nt_scale with the family on disk, or move the older family aside."
    [ "$SIZE_UNCHECKED" -gt 0 ] &&
      echo "NOTE segment $seg: cannot verify the payload size of $SIZE_UNCHECKED frame(s) (the header carries no '#end' row) - those frames are accepted on existence alone"
    hsel="$rundir/header.$s6"
    # ---- the frame's SECTIONS. The ion state and the tau_open profile are
    # sections of the one payload (issue #287), so their presence is a header
    # row, not a sidecar file - but the CONSEQUENCES of an absent section are
    # exactly the historical ones.
    #   ion   : the solver cold-starts the ion state with a loud warning, silently
    #           discarding the spun-up trunk -> the chain refuses instead.
    #   ema   : the neutral-deck tau_open running mean cold-seeds -> WARN.
    if [ "$IONO_ON" = 1 ]; then
      has_section "$hsel" ion ||
        halt "i_ionosphere=$iono but the frame's header ($hsel) declares no 'ion' section: the ion state is a section of vel.$s6 since issue #287, and a frame without it makes the solver COLD-START the ion state with only a warning, silently discarding the spun-up trunk. Restart from a frame written with the ionosphere armed (its header carries a '#sec <n> ion ...' row), or start a fresh chain if a cold ion start is what you intend." failed
    else
      topn=$(posint "$(get_inp "$rundir" i_tau_open_neutral)" 0)
      if [ "$topn" -eq 1 ]; then
        has_section "$hsel" ema ||
          echo "WARN segment $seg: i_tau_open_neutral=1 but header.$s6 carries no 'ema' section - the tau_open running mean cold-seeds with a one-line advisory, so the continued leg's export clock restarts (issue #164)"
      fi
    fi
    # ---- engine: `#ckpt <ver> <engine>` says whether the frame holds the patch
    # forest (2) or the zone/single-block table (1). Starting an i_amr=1 deck from
    # an engine-1 frame is the documented CARVE path, not a defect - say so once.
    if [ "$(get_inp "$rundir" i_amr)" = 1 ]; then
      ceng=$(awk '$1=="#ckpt" && NF>=3 { v=$3 } END{ if (v!="") print v }' "$hsel" 2>/dev/null)
      [ "${ceng:-2}" = 2 ] ||
        echo "NOTE segment $seg: i_amr=1 but header.$s6 records engine ${ceng} (a single-block / zoned frame), so the forest is CARVED from it rather than restored leaf-by-leaf - the documented non-bit-faithful entry path (doc/source/user/amr.rst). A frame written by an AMR leg records engine 2 and restores bit-exactly."
    fi
    # ---- model-time horizon (issue #206): a restart point already at t_finish is
    # the end of the run. Since issue #214 the solver evaluates the horizon once
    # BEFORE the step loop (the l_hzn guard above `do nt=...` in warmx.f), so
    # such a leg takes NO step and writes NO checkpoint frame at all: every
    # pre-queued segment would consume a whole job's allocation for no work.
    # Stop the chain here instead. (The predicate is unchanged - the same header
    # time against the same deck t_finish the solver's own guard reads.)
    if horizon_reached "$rundir" "$s6"; then
      mset "$mani" chain.finish_reason t_finish
      mset "$mani" chain.finish_time "$HZ_T"
      halt "the newest checkpoint frame (step $step) is already at the deck's model-time horizon (header time $HZ_T >= t_finish $HZ_TF) - the run has reached its horizon; a further leg would take no step and write nothing (warmx.f refuses to step past the horizon), spending a whole job allocation for no work" completed
    fi
    # ---- one program per chain (issue #903): the frame's filter form against the
    # launch binary's
    form_guard "$mani" "$rundir" "$hsel" "$s6"
    ntok=$(ext_token "$sel")
    # ---- the token must actually name the file (issue #215 review). The decode's
    # unsuffixed arm accepts an all-digit field of ANY width, but the reader emits
    # exactly one width per family, so a rundir written by a leg whose nt_scale
    # left the suffix byte blank carries extensions no nt_restart value can
    # address. Assert the round trip instead of trusting the loose decode - this is
    # what the pre-#215 %06d canonicalization did implicitly.
    rt=$(ext_reader_form "$sel")
    [ "$rt" = "$sel" ] ||
      halt "checkpoint extension '$sel' cannot be addressed by any nt_restart token: the reader (init.f restart_ext block) rebuilds '$rt' from 'nt_restart $ntok' through the one extension grammar (i6.6 on the unsuffixed family, i5.5 + c/k/m on the suffixed one), so the queued leg would terminate looking for a file that is not on disk. This rundir was written by a leg whose nt_scale had no magnitude letter; rename the frame to the 6-digit form or start a fresh rundir." failed
    set_inp "$rundir" i_restart 1       || halt "could not set i_restart in the deck (corrupt/mis-ordered - deck_edit assertion failed)" failed
    set_inp "$rundir" nt_restart "$ntok" || halt "could not set nt_restart in the deck (corrupt/mis-ordered - deck_edit assertion failed)" failed
    mset "$mani" latest_checkpoint.dump_step "$step"
    mset "$mani" next_restart.i_restart 1; mset "$mani" next_restart.nt_restart "$step"
    # Additive, suffixed family only (issue #215): next_restart.nt_restart stays the
    # numeric step, and the token that actually names the dump is recorded beside
    # it. An nt_scale=1 manifest is byte-identical to the pre-#215 one.
    if [ -n "$ssfx" ]; then
      mset "$mani" next_restart.nt_restart_token "$ntok"
      echo "PROCEED segment $seg: restart from frame step $step (checkpoint extension $sel, deck nt_restart $ntok)"
    else
      # unchanged text on the unsuffixed family: there the extension and the token
      # are both the step, so the extra detail would say the same thing three times
      echo "PROCEED segment $seg: restart from frame step $step"
    fi
  else
    echo "PROCEED segment 1: fresh start"
  fi
  # ---- managed legs (issue #165): flip, then size, then assert the binary ----
  # `reached` is the step this segment will START from - the restart point on disk
  # for seg>1, the deck's own restart point (0 on a fresh start) for segment 1.
  # Everything below is inert unless the manifest configures it (see the header).
  if [ "$seg" -gt 1 ]; then
    reached="$step"
  else
    reached=0
    if [ "$(get_inp "$rundir" i_restart)" = "1" ]; then
      # Through the solver's own value grammar, not a plain digit test: a deck may
      # legitimately carry a magnitude-suffixed restart point (`nt_restart 12k`,
      # param_reader.f read_params()), which posint alone reads as 0 - silently
      # mis-keying the flip trigger and the leg sizing on segment 1 (issue #215).
      reached=$(fnum "$(get_inp "$rundir" nt_restart)")
      reached=$(printf '%.0f' "${reached:-0}" 2>/dev/null)
      reached=$(posint "$reached" 0)
    fi
  fi
  # Flip BEFORE sizing (the mode selects the rate) and before the segment script's
  # spec gate, so the gate validates the deck/spec pair that actually runs.
  leg_flip   "$mani" "$rundir" "$reached"
  leg_size   "$mani" "$rundir" "$reached"
  leg_binary "$mani" "$rundir"
  mset "$mani" chain.segment_index "$seg"; mset "$mani" current_stage running; mset "$mani" status running
  jobid="$(sched_self_jobid)"; [ -n "$jobid" ] && mset "$mani" jobs.current "$jobid"
  exit 0
  ;;

post)
  seg="${3:?seg_index}"; rc="${4:-0}"; wall="${5:-}"; steps="${6:-}"
  rundir=$(mget "$mani" run_dir); per=$(mget "$mani" resources.per_segment_walltime)
  # Record the newest COMPLETE frame (issues #206/#287), so the manifest names the
  # step the next `decide` will actually restart from. post stays a recorder, not a
  # guard: when nothing on disk passes, the newest candidate is still recorded, with
  # a warning that names the defect - `decide` is where an incomplete frame refuses
  # or rewinds.
  cands=$(all_exts "$rundir")
  sel=""; step=""
  for ext in $cands; do
    if step_ok "$rundir" "$ext"; then sel="$ext"; break; fi
    echo "WARN [post] segment $seg: checkpoint frame $(ext_step "$ext") is INCOMPLETE - $SIZE_WHY"
  done
  if [ -z "$sel" ] && [ -n "$cands" ]; then
    sel=$(printf '%s\n' "$cands" | head -1)
    echo "WARN [post] segment $seg: no complete checkpoint frame on disk; recording the newest one ($(ext_step "$sel")) as this leg's record - the next decide refuses it or rewinds to an older complete frame"
  fi
  if [ -n "$sel" ]; then
    # The EXTENSION is the recorded name's primary key (issue #215); the step is
    # decoded from it, and on the suffixed family taken exactly from the header's
    # own `nt` row (the extension is a floor of nt there).
    s6="$sel"
    step=$(ext_step "$sel")
    ssfx=$(ext_suffix "$sel")
    if [ -n "$ssfx" ]; then
      hnt=$(hdr_val "$rundir/header.$s6" nt)
      [ -n "$hnt" ] && hnt=$(printf '%.0f' "$hnt" 2>/dev/null)
      case "${hnt:-x}" in *[!0-9]*) hnt="" ;; esac
      [ -n "$hnt" ] && step="$hnt"
      # Additive, suffixed family only: an nt_scale=1 manifest is unchanged.
      mset "$mani" latest_checkpoint.dump_ext "$sel"
    fi
    mset "$mani" latest_checkpoint.dump_step "$step"
    mset "$mani" latest_checkpoint.vel "vel.$s6"
    mset "$mani" latest_checkpoint.header "header.$s6"
    # Additive container facts, recorded only when the header actually declares
    # them (a pre-container or hand-made header simply leaves the fields unset):
    # the section list the frame carries, and the payload size it declares.
    csec=$(hdr_sections "$rundir/header.$s6")
    [ -n "$csec" ] && mset "$mani" latest_checkpoint.sections \
                           "$(printf '%s' "$csec" | tr ' ' ',')"
    cend=$(hdr_end_bytes "$rundir/header.$s6")
    [ -n "$cend" ] && mset "$mani" latest_checkpoint.payload_bytes "$cend"
  fi
  usedS=$(( seg * $(hms "$per") )); mset_used=$(printf '%02d:%02d:%02d' $((usedS/3600)) $(((usedS%3600)/60)) $((usedS%60)))
  mset "$mani" chain.cumulative_walltime_used "$mset_used"
  # ---- managed legs (issue #165) -------------------------------------------
  # Armed only when `decide` sized this leg (chain.leg_mode/leg_target present);
  # otherwise every branch below is skipped and the record is byte-identical to
  # the pre-#165 one, whatever the optional trailing arguments say.
  legmode=$(mget "$mani" chain.leg_mode); legtarget=$(mget "$mani" chain.leg_target)
  ntot=$(mget "$mani" chain.n_steps_total); post_rc="$rc"; meas=""; ws_ok=0
  # integer-validate the operator-authored total: a float/text value
  # would make the [ -lt ] remap test error out, which reads as FALSE
  # and records a mid-run leg as completed (review catch)
  case "$ntot" in *[!0-9]*)
    echo "WARN [post] chain.n_steps_total='$ntot' is not an integer - the chaining remap is disabled for this leg"
    ntot="" ;;
  esac
  if [ -n "$legmode" ]; then
    # Model-time horizon first (issue #206): it decides both the rate-sample policy
    # and the completion classification below. Inert on a deck without t_finish.
    horizon=0
    if [ "$rc" = 0 ] && [ -n "${s6:-}" ] && horizon_reached "$rundir" "$s6"; then horizon=1; fi
    # Rate feedback: the leg's own wall/steps become the next leg's sizing input.
    # The recorded value is the LAST measurement, not a smoothed one - `decide`
    # already adapts conservatively (max(measured, seed) * margin), so a leg
    # inflated by an unrepresentative event shortens the next leg (safe) and a
    # fast leg cannot shorten the safety factor at all. Two samples are REFUSED
    # rather than recorded, because both price a whole job's startup, restart read
    # and final dump over a handful of steps and would shrink every later leg: a
    # horizon leg, and any leg below RATE_MIN_STEPS.
    if [ -n "$wall" ] && [ -n "$steps" ] && [ "${steps:-0}" -gt 0 ] 2>/dev/null && [ "${wall:-0}" -gt 0 ] 2>/dev/null; then
      ws_ok=1
      if [ "$horizon" = 1 ]; then
        echo "[post] segment $seg ended at the deck's model-time horizon after ${steps} step(s) - NOT recording a rate sample (it would price the job's fixed startup over a truncated leg)"
      elif [ "$steps" -lt "$RATE_MIN_STEPS" ]; then
        echo "[post] segment $seg advanced only ${steps} step(s) (below the $RATE_MIN_STEPS-step floor) - NOT recording a rate sample (it would price the job's fixed startup over a truncated leg)"
      else
        meas=$(awk -v w="$wall" -v s="$steps" 'BEGIN{ printf "%.4f", w/s }')
        mset "$mani" "chain.rate.measured.$legmode" "$meas"
        echo "[post] segment $seg measured ${meas} s/step (${wall}s / ${steps} steps) -> chain.rate.measured.$legmode"
      fi
    fi
    if [ "$horizon" = 0 ] && [ -n "$legtarget" ] && [ -n "${step:-}" ] && [ "$step" -lt "$legtarget" ] 2>/dev/null; then
      echo "WARN [post] segment $seg reached step $step, short of its leg target $legtarget - the leg did not exit at its target (wall-clock termination or node failure); the next decide re-sizes from the checkpoint on disk"
    fi
    # A leg that ends cleanly with the run UNFINISHED is CHAINING, not completed:
    # the solver exits 0 at every completed leg and prints its engine's
    # completion line ('Run time  =' on the slab and zone engine, 'AMR run
    # complete.' on the patch engine), which
    # would otherwise mark the whole run finished after segment 1. The run is
    # FINISHED when EITHER configured target is reached - the deck's t_finish
    # horizon (the solver stops on whichever comes first, so a deck carrying both a
    # step total and a horizon must complete on either) - and a t_finish deck needs
    # no chain.n_steps_total at all, the key it has no natural value for. A clean
    # leg that left NO discoverable checkpoint is classified as chaining (it cannot
    # have finished the run), so the next decide refuses on the missing restart
    # source instead of the chain reporting a spurious completion.
    deck_t_finish "$rundir"; tfin="$TF_CACHE"; ntot_done=0
    [ -n "$ntot" ] && [ -n "${step:-}" ] && [ "$step" -ge "$ntot" ] 2>/dev/null && ntot_done=1
    if [ "$horizon" = 1 ]; then
      mset "$mani" chain.finish_reason t_finish
      mset "$mani" chain.finish_time "$HZ_T"
      echo "[post] segment $seg reached the deck's model-time horizon (header time $HZ_T >= t_finish $HZ_TF) at step $step -> recorded as COMPLETED; a further leg would take no step and write nothing (warmx.f refuses to step past the horizon), spending a whole job allocation for no work"
    elif [ "$rc" = 0 ] && [ "$ntot_done" = 0 ] && { [ -n "$tfin" ] || [ -n "$ntot" ]; }; then
      post_rc=124
      echo "[post] segment $seg finished its leg cleanly at step ${step:-none}${ntot:+ of $ntot}${tfin:+, model time ${HZ_T:-unreadable} short of t_finish $tfin} -> recorded as chaining (solver rc 0 classified 124)"
    fi
  fi
  if [ -n "$legmode" ] && [ -n "$meas" ]; then
    python3 "$MPY" append "$mani" segment_history \
      "{\"index\":$seg,\"dump_step\":${step:-0},\"rc\":$post_rc,\"solver_rc\":$rc,\"wall_s\":$wall,\"steps\":$steps,\"s_per_step\":$meas}"
  elif [ -n "$legmode" ] && [ "$ws_ok" = 1 ]; then
    # the leg's wall/steps are still history even when the sample was refused as
    # unrepresentative (issue #206) - only s_per_step is withheld
    python3 "$MPY" append "$mani" segment_history \
      "{\"index\":$seg,\"dump_step\":${step:-0},\"rc\":$post_rc,\"solver_rc\":$rc,\"wall_s\":$wall,\"steps\":$steps}"
  else
    python3 "$MPY" append "$mani" segment_history "{\"index\":$seg,\"dump_step\":${step:-0},\"rc\":$post_rc}"
  fi
  # status from the solver's exit code (0 completed, 124 wallclock TIMEOUT, else FAILED);
  # an optional per-segment validate can veto a clean run.
  if [ "${MOCK_VALIDATE_FAIL:-0}" = "1" ]; then
    mset "$mani" status failed; mset "$mani" current_stage failed
    echo "[post] segment $seg per-segment validate FAILED -> status=failed (chain will halt)"
  elif [ "$post_rc" = 0 ]; then
    mset "$mani" status completed; mset "$mani" current_stage segment_complete
    echo "[post] segment $seg COMPLETED the full run (rc=0)"
  elif [ "$post_rc" = 124 ]; then
    mset "$mani" status timeout; mset "$mani" current_stage chaining
    echo "[post] segment $seg reached frame step ${step:-?}; awaiting next segment"
  else
    mset "$mani" status failed; mset "$mani" current_stage failed
    echo "[post] segment $seg FAILED (rc=$rc) -> chain will halt"
  fi
  ;;

collect)
  rundir=$(mget "$mani" run_dir); status=$(mget "$mani" status)
  mset "$mani" current_stage validating
  if [ "$status" != completed ]; then
    echo "[collect] run did not complete (status=$status) -> NOT validating; chain halted/failed."
    exit 0
  fi
  # The run state is one rule, check-run/scripts/run_state.py (which log, a fatal
  # line first, the engine's completion line, the age; cpu_time.out is no
  # evidence): read here, never decided.  complete -> done; any other state ->
  # failed.  No state read (no library, an IO error) leaves status completed and
  # current_stage validating and exits 2, so collect can be run again.
  RS_PY="$SELF/../../check-run/scripts/run_state.py"
  if [ ! -f "$RS_PY" ]; then
    echo "[collect] run state not determined: $RS_PY not found"; exit 2
  fi
  rs_out=$(python3 "$RS_PY" state "$rundir" --manifest "$mani" 2>&1)
  rs_get(){ printf '%s\n' "$rs_out" | awk -F'\t' -v k="$1" '$1==k{print $2; exit}'; }
  rs_state=$(rs_get state); state=$rs_state   # the state acted on and printed
  case "$state" in
    complete|terminated|in_flight|stopped|no_log) ;;
    *) why=$(printf '%s\n' "$rs_out" | grep -v "$(printf '\t')" | grep -v '^$' | tail -1)
       echo "[collect] run state not determined: ${why:-run_state.py printed no state line}"
       exit 2 ;;
  esac
  words=$(rs_get words)
  echo "[collect] run state: $state: ${words#"$rs_state: "}"
  if [ "${MOCK_VALIDATE_FAIL:-0}" = "1" ] || [ "$state" != complete ]; then
    mset "$mani" status failed; mset "$mani" current_stage failed; echo "[collect] VALIDATE: FAIL"; exit 3
  fi
  mset "$mani" status done; mset "$mani" current_stage done; echo "[collect] VALIDATE: PASS -> done"
  ;;
*) echo "usage: chain_step.sh decide|post|collect <manifest> ..." >&2; exit 2 ;;
esac
