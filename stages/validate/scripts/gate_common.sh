# gate_common.sh - shared preamble of a milestone byte-gate worker task
# (source it; no `set -u`: worker-queue pitfall with helper locals).  One
# copy of the gate functions, so a campaign rig never carries a drifting fork
# (skill/stages/validate/SKILL.md):
#
#   source skill/stages/validate/scripts/gate_common.sh
#   GATE=<campaign rig>/<gate>                    # evidence dir
#   OLD=$SRC/warmx.<milestone-sha>                # milestone snapshot
#   NEW=$SRC/warmx.<candidate>                    # candidate snapshot
#   SUM=$GATE/summary_<task>.txt
#   ...
#   gate_result <TAG> $FAIL; exit $?             # the verdict line and status
#
# $SRC is WARMX_SRC; else the src/ of this checkout when it holds a snapshot
# warmx.<sha>; else the src/ of the main checkout (a landing worktree holds no
# snapshot).  The rule is stated where SRC is set, below.
#
# Site bindings.  Compute nodes carry no module tree, so the toolchain is
# named by its install prefix: OMPI (the Open MPI prefix) and GCCRT (the
# gfortran runtime directory), each from the environment (OMPI, else
# AMR_OMPI; GCCRT, else AMR_GCCRT: the names the verify runner and the AMR
# battery read too), else from the site file through
# skill/warmx/scripts/site_env.sh (OMPI, else AMR_OMPI; the keys:
# skill/warmx/reference/site-template.env).  No prefix is assumed: an
# unbound one stops run_arm with a message naming the variable.
_gc_se="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../warmx/scripts" 2>/dev/null && pwd)/site_env.sh"
# shellcheck source=../../../warmx/scripts/site_env.sh
. "$_gc_se" || { echo "gate_common.sh: cannot source $_gc_se" >&2; exit 1; }
[ -z "$OMPI" ] && [ -n "$AMR_OMPI" ] && OMPI=$AMR_OMPI
[ -z "$GCCRT" ] && [ -n "$AMR_GCCRT" ] && GCCRT=$AMR_GCCRT
warmx_site_load OMPI GCCRT AMR_OMPI AMR_GCCRT \
  || { echo "gate_common.sh: cannot load the site bindings" >&2; exit 1; }
OMPI=${OMPI:-$AMR_OMPI}
GCCRT=${GCCRT:-$AMR_GCCRT}
unset _gc_se
export PATH=$OMPI/bin:$PATH
export LD_LIBRARY_PATH=$OMPI/lib:$GCCRT
MPIRUN=$OMPI/bin/mpirun
ulimit -s unlimited 2>/dev/null

# The source tree that holds the milestone snapshots src/<prog>.<sha>, in this
# order: WARMX_SRC; the src/ of the checkout this file belongs to when it holds
# a snapshot warmx.<sha>; else the src/ of the main checkout (git's common
# directory), since snapshots are untracked files of the main checkout and a
# landing worktree holds none.  A task body whose OLD and NEW lie in different
# trees names each path.
if [ -n "$WARMX_SRC" ]; then
  SRC=$WARMX_SRC
else
  _gc_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)
  SRC=$(cd "$_gc_dir/../../../.." 2>/dev/null && pwd)/src
  if ! ls -1 "$SRC" 2>/dev/null | grep -qE '^warmx\.[0-9a-f]{7,40}$'; then
    _gc_cm=$(git -C "$_gc_dir" rev-parse --path-format=absolute \
               --git-common-dir 2>/dev/null)
    if [ -n "$_gc_cm" ] && [ -d "$(dirname "$_gc_cm")/src" ]; then
      SRC=$(dirname "$_gc_cm")/src
    fi
  fi
  unset _gc_dir _gc_cm
fi

# The solver-fatal token set is maintained in ONE place and sourced, never
# pasted: skill/warmx/reference/fatal-tokens.tsv -> warmx/scripts/fatal_tokens.sh
# (issue #217).  The literal this replaces could not see a SIGSEGV abort
# (gfortran capitalizes "Segmentation fault"), the mpirun launcher exit line, or
# a bare "STOP <n>" -- 66 of 3873 archived run.log files carried a genuine fatal
# this preamble scored fatal=0 error=0.  A failure to source is fatal: with
# warmx_fatal_lines undefined, run_arm would count 0 and PASS every arm.
_WARMX_FTPATH="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../warmx/scripts" 2>/dev/null && pwd)/fatal_tokens.sh"
# shellcheck source=../../../warmx/scripts/fatal_tokens.sh
. "$_WARMX_FTPATH" || { echo "gate_common.sh: cannot source $_WARMX_FTPATH" >&2; exit 1; }

# The first ledger line of every battery records which token set produced its
# fatal= counts, so a recorded summary_*.txt self-identifies against the set of
# its own date (the fatal= NUMERAL is not comparable across a set change).
note(){
  if [ -z "$_WARMX_FATALSET_NOTED" ]; then
    _WARMX_FATALSET_NOTED=1
    echo "FATAL-SET $WARMX_FATAL_SHA1 (skill/warmx/reference/fatal-tokens.tsv)" \
      | tee -a $SUM
  fi
  echo "$*" | tee -a $SUM
}
_WARMX_FATALSET_NOTED=

# ---- the verdict line and the exit status ----------------------------------
# One rule maps a gate's verdict word to its exit status (the worker client and
# every rc-reading wrapper read the status, the two-signal rule reads the word):
#   PASS      every gated statement read and met                exit 0
#   FAIL      a gated statement read and not met                exit 1
#   WITHHELD  the vehicle lies outside the gate's declared      exit 0, the word
#             regime: nothing certified, nothing failed         its own verdict
# A setup or instrument error that stops a gate exits 2.  The worker client
# reports a WITHHELD last line as its own status, never as a PASS, and a body
# that folds several verdicts never folds a WITHHELD into a PASS.
#   gate_result <TAG> <fail> [<reason>]
# prints `<TAG>_RESULT: PASS` and returns 0 when <fail> is 0, prints
# `<TAG>_RESULT: WITHHELD <reason>` and returns 0 when <fail> is the word
# withheld, and prints `<TAG>_RESULT: FAIL` and returns 1 otherwise; a body
# ends `gate_result <TAG> $FAIL; exit $?`.
gate_result(){
  local tag=$1 fail=$2
  shift 2
  case $fail in
    0)        echo "${tag}_RESULT: PASS"; return 0 ;;
    withheld) echo "${tag}_RESULT: WITHHELD${*:+ $*}"; return 0 ;;
    *)        echo "${tag}_RESULT: FAIL"; return 1 ;;
  esac
}

# ---- history.out readers (issue #291) --------------------------------------
# One step-indexed table per run holds every per-record scalar diagnostic.  It
# is a sequence of SEGMENTS -- a '#' header row naming the columns, then its
# rows -- because a leg whose deck class changes the column set writes a new
# header.  A gate therefore addresses columns BY NAME against the header that
# governs the row, never by position.  hist_cols prints the named columns of
# the rows whose own segment carries every one of them; hist_last is its last
# row; hist_max the maximum of one column over the run.
# A header row is the '#' row whose first two names are `nt` and `time` (the
# signature hist_table.py reads): every table row carries those two columns, so
# any other '#' row is a plain comment and leaves the governing header in place.
hist_cols(){ # hist_cols <file> <col[,col...]>
  awk -v want="$2" '
    BEGIN { nw = split(want, w, ",") }
    /^[ \t]*#/ {
      line = $0; sub(/^[ \t]*#/, "", line); nh = split(line, h, " ")
      if (nh < 2 || h[1] != "nt" || h[2] != "time") next
      for (k in cidx) delete cidx[k]
      for (i = 1; i <= nh; i++) cidx[h[i]] = i
      ok = 1
      for (k = 1; k <= nw; k++) if (!(w[k] in cidx)) ok = 0
      next
    }
    NF == 0 { next }
    ok { s = ""
         for (k = 1; k <= nw; k++) s = s (k > 1 ? "  " : "") $cidx[w[k]]
         print s }' "$1" 2>/dev/null
}
hist_last(){ hist_cols "$1" "$2" | tail -1 ; }
hist_max(){  hist_cols "$1" "$2" | awk 'NR==1||$1+0>m{m=$1+0} END{print m+0}' ; }

posture_probe(){ # posture_probe <binary> <tag>: arm provenance for the
  # ledger (issue #58).  compiler.spec is per-tree and gitignored.
  # Since issue #245 configure emits the measured -O1 posture, so a
  # freshly configured tree is production by construction -- but a tree
  # configured BEFORE that change still carries -O3, a hand-edited spec
  # carries anything, and an -O3 measurement arm is deliberately
  # non-production; any of those (libmvec _ZGV substitutions, issue
  # #146) is NOT byte-comparable with the
  # production -O1 milestones.  zgv must be 0 on both arms of any
  # production gate; a nonzero value voids the battery (advisory print
  # only -- the battery author adjudicates).  Static function-level
  # triage of a surviving difference: scripts/fn_identity.py.
  local b=$1 tag=$2
  [ -f "$b" ] || { note "BIN $tag: no file $b (SRC=$SRC, WARMX_SRC)"; return 1; }
  note "BIN $tag: $b"
  note "   sha1=$(sha1sum $b | cut -c1-12) mtime=$(date -r $b +%F_%T) \
text=$(size -A $b | awk '$1==".text"{print $2}') zgv=$(nm -u $b | grep -c _ZGV)"
}

freeze_check(){ # freeze_check <candidate> <source>: refuse a gate whose
  # frozen candidate binary is not byte-identical to its source-tree
  # counterpart (issue #256 review: a gate run against a superseded
  # candidate silently certifies code that is not under review).  Call
  # between refreeze and the first arm; a loud FAIL, never a silent
  # PASS.  Prints both sha1s either way so the summary records the
  # certifying binary.
  local c=$1 s=$2 sc ss
  sc=$(sha1sum $c | cut -c1-12)
  ss=$(sha1sum $s | cut -c1-12)
  note "FREEZE $(basename $c): candidate=$sc source=$ss"
  if [ "$sc" != "$ss" ]; then
    note "FREEZE FAIL: $c is not the source-tree build $s"
    return 1
  fi
  return 0
}

run_arm(){ # run_arm <dir> <binary> <np> <tag>; rc + fatal/ERROR grep (the
  # worker-queue two-signal rule: rc alone proves nothing)
  local d=$1 bin=$2 np=$3 tag=$4
  cd $d || { note "RUN $tag: cd FAIL"; return 1; }
  rm -f run.log
  # a missing launcher or program is a broken setup, named before any launch
  local mpr=${MPIRUN%% *}
  if [ -z "$OMPI" ] || ! command -v "$mpr" > /dev/null 2>&1; then
    note "RUN $tag: no launcher $mpr: set OMPI (or AMR_OMPI) to this site's" \
         "Open MPI prefix (the site file, skill/warmx/scripts/site_env.sh)"
    return 1
  fi
  if [ -z "$GCCRT" ] || [ ! -d "$GCCRT" ]; then
    note "RUN $tag: no gfortran runtime directory '${GCCRT}': set GCCRT (or" \
         "AMR_GCCRT) (the site file, skill/warmx/scripts/site_env.sh)"
    return 1
  fi
  case $bin in */*)
    if [ ! -x "$bin" ]; then
      note "RUN $tag: no executable $bin: snapshot or rebuild it (a milestone" \
           "from its commit, skill/stages/validate/SKILL.md); SRC=$SRC (WARMX_SRC)"
      return 1
    fi ;;
  esac
  # LAUNCH ISOLATION (issue #574): a private backing directory of Open MPI's
  # shared-memory transport per launch, removed after the status is taken
  local smd rc
  smd=$(mktemp -d /dev/shm/warmx_sm.XXXXXX) || {
    note "RUN $tag: no private backing directory"; return 1; }
  OMPI_MCA_btl_sm_backing_directory=$smd \
    timeout 7200 $MPIRUN -np $np $bin warmx.inp > run.log 2>&1
  rc=$?
  rm -rf "$smd"
  local nfat; nfat=$(warmx_fatal_lines run.log | wc -l)
  # DECLARED DELTA (issue #217): this bare-ERROR counter is deliberately
  # STRICTER than the shared set and stays as it is.  It is the only consumer
  # that catches an AddressSanitizer abort, it fired without a shared-set match
  # in 3 of 3873 archived run.log files and all 3 were genuine, and folding it
  # into the shared set would LOOSEN a byte gate.  The declaration and its
  # reason live in skill/warmx/scripts/gen_fatal_tokens.py's EXCEPTIONS table.
  local nerr; nerr=$(grep -ac 'ERROR' run.log)
  note "RUN $tag: rc=$rc fatal=$nfat error=$nerr steps=$(hist_last history.out nt)"
  if [ $rc -ne 0 ] || [ $nfat -gt 0 ] || [ $nerr -gt 0 ]; then
    tail -15 run.log | sed "s/^/  $tag| /" | tee -a $SUM
    return 1
  fi
  return 0
}

iono_health(){ # iono_health <dir> <tag>: banners + fallbacks + the ends of
  # the ion history, which is a COLUMN GROUP of history.out (issue #291): the
  # closure watch is resid + tau_min, read by name off the first and last
  # records that carry the group.
  local d=$1 tag=$2 icols
  local seed cap fb
  icols=nt,time,W_drag,Q_tot,S_ion,resid,D_tot,tau_min
  seed=$(grep -ac 'companion reference columns seeded' $d/run.log)
  cap=$(grep -ac 'captured' $d/run.log)
  fb=$(grep -aci 'fallback' $d/run.log)
  note "HEALTH $tag: seed_banner=$seed capture_banner=$cap fallbacks=$fb"
  note "  ion history ($icols)"
  note "    first: $(hist_cols $d/history.out $icols | head -1)"
  note "    last:  $(hist_last $d/history.out $icols)"
}

cmp_amrtrk(){ # cmp_amrtrk <A> <B>: amr_track.out compared BY NAME (issue
  # #887).  A file is a sequence of segments, each a '#' header row whose
  # second word is `nt` naming the columns of the rows after it (a leg of a
  # newer program appending to an older file writes a header of its own);
  # any other '#' row is a comment.  The data rows are paired in order (a
  # differing row count differs), and on each pair the columns BOTH rows'
  # headers name are compared word for word but the wall-clock t_tag,
  # t_adapt and t_xfer.  A column one side names alone (cap_hit on an
  # older program's file against a newer one's) is left out and named in a
  # NOTE line; a field past its header's names is named @<field> (fields
  # 7-9 of a row under no header are the wall clock).
  local r
  if [ ! -s "$1" ] || [ ! -s "$2" ]; then
    cmp -s "$1" "$2"; return
  fi
  r=$(LC_ALL=C awk '
    FNR == 1 { f++ }
    /^#/ { if ($2 == "nt") { h[f]++; hn[f, h[f]] = NF - 1
                             for (i = 2; i <= NF; i++)
                               hw[f, h[f], i - 1] = $i }
           next }
    NF == 0 { next }
    { n[f]++; row[f, n[f]] = $0; rh[f, n[f]] = h[f] }
    function nm(g, s, k) { return (s > 0 && k <= hn[g, s]) ? \
                                   hw[g, s, k] : "@" k }
    END {
      wall["t_tag"] = wall["t_adapt"] = wall["t_xfer"] = 1
      wall["@7"] = wall["@8"] = wall["@9"] = 1   # rows under no header
      if (n[1] != n[2]) { print "DIFF rows " n[1] " against " n[2]; exit }
      for (r = 1; r <= n[1]; r++) {
        na = split(row[1, r], a); nb = split(row[2, r], b)
        delete pb
        for (k = 1; k <= nb; k++) pb[nm(2, rh[2, r], k)] = k
        delete seen
        for (k = 1; k <= na; k++) {
          c = nm(1, rh[1, r], k); seen[c] = 1
          if (c in wall) continue
          if (!(c in pb)) { one[c " (first file only)"] = 1; continue }
          if (a[k] != b[pb[c]]) {
            print "DIFF row " r " (nt " a[1] ") column " c ": " a[k] \
                  " against " b[pb[c]]; exit }
        }
        for (c in pb) if (!(c in seen) && !(c in wall))
          one[c " (second file only)"] = 1
      }
      s = ""; for (c in one) s = s " " c
      if (s != "") print "NOTE" s
      print "SAME"
    }' "$1" "$2")
  local nl last
  nl=$(printf '%s\n' "$r" | sed -n 's/^NOTE //p')
  last=$(printf '%s\n' "$r" | tail -1)
  [ -n "$nl" ] && note "  NOTE amr_track.out: columns named on one side" \
    "only, not compared: $nl"
  [ "$last" = SAME ] && return 0
  note "  amr_track.out: $last"
  return 1
}

cmp_dirs(){ # cmp_dirs <A> <B> <tag>: byte-compare regular output files.
  # Checkpoint headers are EXCLUDED and counted separately (hdr=N): the
  # container header serializes the static parameter table ahead of its
  # structured rows, so a landing that adds a deck parameter shifts
  # OLD-vs-NEW headers by exactly its own line -- adjudicate that class
  # (skill/stages/validate/reference/adjudication.md), never chase it as a
  # payload diff.  The
  # payload half of the frame, vel.<ext>, carries every section (neutral
  # state, ion, iondiag, ema, AMR patch records) and IS compared:
  # one file per frame is the whole checkpoint byte gate.
  # Excluded by construction (never byte-comparable or not outputs):
  # wall-clock artifacts (cpu_time.out, prof.out), the
  # effective-parameter/decomposition echoes (params.out, dims.out),
  # logs and staged inputs (run.log, warmx.inp, grid.inp, mesh.log,
  # grid_params.out).  amr_track.out is compared by column name via
  # cmp_amrtrk (its t_tag/t_adapt/t_xfer columns are wall-clock; every
  # other column both files name must match, one named on one side alone
  # is stated in a NOTE line).  history.out -- the one
  # per-record scalar table (issue #291) -- is an ordinary compared file: it
  # is a deterministic function of the state, so a byte difference there is a
  # real difference, and a generation that ADDS a column is adjudicated the
  # way a new header label row is.
  local A=$1 B=$2 tag=$3 bad=0 n=0 sk=0 nh=0 f
  for f in $(cd $A && ls -p | grep -v / | grep -vE '^(cpu_time\.out|prof\.out|params\.out|dims\.out|run\.log|warmx\.inp|grid\.inp|mesh\.log|grid_params\.out)$'); do
    case $f in header.*) nh=$((nh+1)); continue;; esac
    [ -L $A/$f ] && continue
    if [ ! -f $B/$f ] || [ -L $B/$f ]; then sk=$((sk+1)); continue; fi
    n=$((n+1))
    if [ "$f" = "amr_track.out" ]; then
      cmp_amrtrk $A/$f $B/$f \
        || { bad=1; note "  DIFF $tag: $f (beyond the wall-clock columns)"; }
      continue
    fi
    cmp -s $A/$f $B/$f || { bad=1; note "  DIFF $tag: $f"; }
  done
  for f in $(cd $B && ls -p | grep -v / | grep -vE '^(cpu_time\.out|prof\.out|params\.out|dims\.out|run\.log|warmx\.inp|grid\.inp|mesh\.log|grid_params\.out)$'); do
    [ -L $B/$f ] && continue
    [ -f $A/$f ] || sk=$((sk+1))
  done
  if [ $n -eq 0 ]; then
    # zero-match guard (issue #173 class): an empty compare set must be
    # a loud distinct verdict, never IDENTICAL
    note "CMP $tag: compared=0 skipped=$sk hdr=$nh VACUOUS (no payload)"
    return 1
  fi
  if [ $bad -eq 0 ]; then note "CMP $tag: compared=$n skipped=$sk hdr=$nh IDENTICAL"
  else note "CMP $tag: compared=$n skipped=$sk hdr=$nh HAS-DIFFS"; fi
  return $bad
}

link_restart(){ # link_restart <legdir> <spindir> <nt6>
  # Stage one checkpoint FRAME -- the container pair header.<ext> +
  # vel.<ext> -- plus the filter record.  Every run class stages
  # the same two files: the neutral state, the ion state, the ion
  # diagnostics, the EMA profiles and the AMR patch records are all
  # SECTIONS of vel.<ext>, and the zones or patches are blocks inside it,
  # so there is no per-zone family to loop over and no zone count to know.
  # (The filter record is the one output family the container did not
  # absorb: filt.dat, the version-2 record a restart prunes and continues
  # (issue #903), or a frame of the filter form of record's per-zone
  # filt_<z>.dat, which the glob covers.)
  # NOTE the leg deck must set nt_restart <nt> (i_restart=1 without it is
  # a loud init stop) -- and n_steps on a restart leg counts ADDITIONAL
  # steps, with the history cadence re-anchored to the restart step.
  local leg=$1 spin=$2 nt=$3 f
  cd $leg
  for f in header vel; do
    [ -f $spin/${f}.${nt} ] || { echo "link_restart: no $spin/${f}.${nt}" >&2; return 1; }
    ln -sf $spin/${f}.${nt} .
  done
  grep -q '^#end ' $spin/header.${nt} || {
    echo "link_restart: $spin/header.${nt} has no #end row -- it is not a" \
         "checkpoint container: continue the set with the program that" \
         "wrote it" >&2; return 1; }
  cp -f $spin/filt*.dat . 2>/dev/null
  return 0
}
