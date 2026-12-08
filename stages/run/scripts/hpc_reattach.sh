#!/usr/bin/env bash
# hpc_reattach.sh <manifest.json> - STATELESS cold-start status of a detached
# WARM-X HPC run. Reads ONLY the manifest, then queries the scheduler and disk;
# relies on ZERO session memory. Discrete poll (no tail -f, no waiting).
#
# Reconstructs: scheduler job state, progress (last step/time), the latest
# committed checkpoint FRAME (header.<ext> + vel.<ext>; issue #287), segment
# X / max, caps, stop-file, and what runs next (downstream jobs).
# Read-only: never scancels, deletes, or types credentials.
set -u
SELF=$(cd "$(dirname "$0")" && pwd); MPY="$SELF/manifest.py"   # siblings in run/scripts
. "$SELF/sched.sh"                       # scheduler-dialect abstraction (slurm/moab/pbs/lsf)
mani="${1:?usage: hpc_reattach.sh <manifest.json>}"
g(){ python3 "$MPY" get "$mani" "$1"; }

sched=$(g scheduler); rundir=$(g run_dir)
seg=$(g chain.segment_index); maxseg=$(g chain.max_segments)
cur=$(g jobs.current); collect=$(g jobs.collect)
stop=$(g chain.stop_file); status=$(g status); stage=$(g current_stage)

echo "WARM-X HPC run - cold reattach (stateless; manifest + scheduler + disk only)"
echo "  manifest : $mani"
echo "  scheduler: $sched      run_dir: $rundir"
echo "  segment  : ${seg:-?} / ${maxseg:-?}     stage: ${stage:-?}     status(manifest): ${status:-?}"

# --- scheduler query for the current segment's job (normalized via sched.sh) ---
schedstate="unknown"
if [ -n "$cur" ]; then
  q=$(sched_in_queue "$sched" "$cur")
  schedstate=$(sched_job_state "$sched" "$cur")
  echo "  job $cur : in-queue='${q:-<not in queue>}'   sched-state='${schedstate:-?}'"
fi

# --- checkpoint step-extension grammar (issue #215) --------------------------
# Duplicated from chain_step.sh (the established idiom here) so this reader stays
# a single stateless file. The frame extension is built from the step and the
# deck's nt_scale by the one grammar in the tree (fileop_subs.f ckpt_ext()):
# nt_scale=1 writes i6.6 of nt; 100/1000/1000000 write
# i5.5 of nt/nt_scale followed by 'c'/'k'/'m'. Discovery here must therefore
# decode, not match an anchored-numeric field: before issue #215 a run with
# nt_scale /= 1 reported "latest checkpoint dump step: none" while its frames sat
# on disk, and the TIMEOUT verdict named step '?'. The unsuffixed arm is
# deliberately loose (any all-digit field), so nt_scale=1 behavior is unchanged.
ext_mult(){ # <ext> : the multiplier the extension's suffix encodes; rc 1 if illegal
  local e=$1
  local d
  local s
  case "$e" in ''|*[!0-9ckm]*) return 1 ;; esac
  case "$e" in *c) s=100 ;; *k) s=1000 ;; *m) s=1000000 ;; *) s=1 ;; esac
  if [ "$s" = 1 ]; then d=$e; else d=${e%?}; fi
  case "$d" in ''|*[!0-9]*) return 1 ;; esac
  printf '%s\n' "$s"
}
ext_step(){ # <ext> : the step the extension encodes = digits * multiplier
  local m
  local d
  m=$(ext_mult "$1") || return 1
  d=$1
  [ "$m" = 1 ] || d=${1%?}
  printf '%s\n' "$(( 10#$d * m ))"
}
# At nt_scale > 1 the extension encodes floor(nt/nt_scale)*nt_scale, and neither
# the i_write_vel_end terminal write nor a time-cadence dump is constrained to an
# nt_scale multiple, so the decoded value can sit below the checkpoint's true step
# (vel.00012k written at nt = 12345 decodes to 12000). The header's `nt` row is
# exact; chain_step.sh decide/post key their arithmetic on it, so this reporter
# reads the same row rather than printing a number the two tools disagree on.
ext_suffix(){ case "$1" in *[ckm]) printf '%s\n' "${1#${1%?}}" ;; esac; }
hdr_nt(){ awk '$1=="nt"{v=$2} END{ if (v!="") print v }' "$1" 2>/dev/null; }
exact_step(){ # <header file> <decoded step> <ext> : the header's own nt row on the
              # suffixed family, falling back to the decoded step when the row is
              # absent or non-numeric - never report a step on a guess.
  local h=$1
  local s=$2
  local e=$3
  local v
  [ -n "$(ext_suffix "$e")" ] || { printf '%s\n' "$s"; return; }
  v=$(hdr_nt "$h")
  [ -n "$v" ] && v=$(printf '%.0f' "$v" 2>/dev/null)
  case "${v:-x}" in *[!0-9]*) v="" ;; esac
  printf '%s\n' "${v:-$s}"
}

# --- disk: progress + latest checkpoint frame (authoritative, from the run dir) ---
# Progress is the last RECORD of history.out, the one step-indexed table of
# per-record scalars (issue #291): its first token is the step and its second
# the model time, and the '#' rows are the segment headers naming the columns.
hf=$(g outputs.history); [ -n "$hf" ] || hf=history.out
ts="$rundir/$hf"
if [ -f "$ts" ]; then
  prog=$(grep -vE '^[[:space:]]*#' "$ts" 2>/dev/null | tail -1)
  echo "  progress : ${prog:-(header only - no history record yet)}"
else
  echo "  progress : (no $hf yet)"
fi
# The checkpoint container (issue #287) writes exactly TWO files per frame on
# every deck class - single zone, zoned (k_interface) and patch AMR alike:
# header.<ext> + vel.<ext>. The header is written LAST, after the payload is
# closed and every rank's MPI-IO verdict is clean, so it is the frame's COMMIT
# RECORD: discovery enumerates headers and requires the payload beside them, and
# a vel.<ext> with no header is an interrupted write, reported but never named as
# the restart point. The header's own `#end <nsec> <payload_bytes>` row states
# how large vel.<ext> must be, so the size check needs no deck arithmetic at all
# (this is chain_step.sh decide's rule, mirrored).
hdr_end(){ awk '$1=="#end" && NF>=3 { v=$3 } END{ if (v!="") print v }' "$1" 2>/dev/null; }
hdr_secs(){ awk '$1=="#sec" && NF>=3 { printf "%s%s", (n++ ? "," : ""), $3 }
                 END { if (n) printf "\n" }' "$1" 2>/dev/null; }
lastext=$(ls "$rundir"/header.* 2>/dev/null | sed 's#.*/header\.##' |
  while IFS= read -r e; do
    case "$e" in *.tmp) continue ;; esac
    s=$(ext_step "$e") || continue
    [ "$s" -gt 0 ] || continue
    [ -f "$rundir/vel.$e" ] && printf '%s %s\n' "$s" "$e"
  done | sort -k1,1n | tail -1 | awk '{ print $2 }')
last=""
if [ -n "$lastext" ]; then
  last=$(exact_step "$rundir/header.$lastext" "$(ext_step "$lastext")" "$lastext")
  secs=$(hdr_secs "$rundir/header.$lastext")
  echo "  latest checkpoint frame: step $last  (header.$lastext + vel.$lastext${secs:+; sections $secs})"
  want=$(hdr_end "$rundir/header.$lastext")
  got=$(stat -c %s "$rundir/vel.$lastext" 2>/dev/null)
  if [ -n "$want" ] && [ "${got:-0}" != "$want" ]; then
    echo "  NOTE: vel.$lastext is ${got:-unreadable} bytes but header.$lastext declares a ${want}-byte payload - a truncated or stale payload; chain_step.sh decide rewinds past this frame"
  fi
else
  echo "  latest checkpoint frame: none committed"
fi
# Uncommitted payloads and archived pre-container families: both are things an
# operator reading a terminated leg needs named, and neither is a restart source.
orph=$(ls "$rundir"/vel.* 2>/dev/null | sed 's#.*/vel\.##' |
  while IFS= read -r e; do
    s=$(ext_step "$e") || continue
    [ "$s" -gt 0 ] || continue
    [ -f "$rundir/header.$e" ] || printf 'vel.%s ' "$e"
  done)
[ -n "$orph" ] &&
  echo "  NOTE: uncommitted payload(s) with no header beside them: $orph- the frame was never committed (the header is written last), so it is not a restart source"
lz=$(ls "$rundir"/vel_[0-9].* "$rundir"/header_ion*.* "$rundir"/header_amr.* 2>/dev/null |
     sed 's#.*/##' | head -1)
[ -n "$lz" ] &&
  echo "  NOTE: legacy pre-container checkpoint file '$lz' is present - the container writes only header.<ext>/vel.<ext>; chain_step.sh decide refuses a rundir that mixes an archived set with container frames (the set is read by the program that wrote it)"
[ -f "$rundir/cpu_time.out" ] && echo "  cpu_time : $(tail -1 "$rundir/cpu_time.out")  (final CPU time written)"

# --- caps / stop-file halt switch / what's next ---
if [ -n "$stop" ] && [ -e "$stop" ]; then echo "  STOP-FILE PRESENT ($stop) -> chain will HALT at the next segment"; fi
echo "  caps     : max_segments=$(g chain.max_segments)  cum_cap=$(g chain.cumulative_walltime_cap)  cum_used=$(g chain.cumulative_walltime_used)"
echo "  next     : collect/validate job=${collect:-none}"

# --- verdict ---
# On Moab/Torque a wall-clock termination is reported as COMPLETED (indistinguishable from a
# clean finish at the scheduler level), so when the scheduler says COMPLETED the
# manifest status (set by the segment's `post` from the solver rc) is authoritative.
vstate="$schedstate"
[ "$schedstate" = COMPLETED ] && case "$status" in
  timeout) vstate=TIMEOUT ;;        # scheduler "done", but the solver hit wallclock -> restart
  failed)  vstate=FAILED  ;;
esac
case "$vstate" in
  RUNNING|PENDING) echo "  >>> VERDICT: job $cur is $vstate; nothing to do - poll again later." ;;
  COMPLETED)       echo "  >>> VERDICT: current segment COMPLETED; check downstream collect/validate (job $collect)." ;;
  TIMEOUT)         echo "  >>> VERDICT: segment hit wallclock; the chain's next segment restarts from frame step ${last:-?} (if caps allow & no stop-file)." ;;
  FAILED|CANCELLED) echo "  >>> VERDICT: segment $vstate; chain HALTS (failure is not auto-advanced). Triage with check-run and debug." ;;
  *)               echo "  >>> VERDICT: scheduler state '${schedstate:-unknown}'; inspect manifest status='$status'." ;;
esac
