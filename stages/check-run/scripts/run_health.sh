#!/usr/bin/env bash
#
# run_health.sh - quick run-status view for a WARM-X run directory.
#
# Usage:
#   run_health.sh [run_dir]        Snapshot of run status (default: current dir).
#   run_health.sh -f [run_dir]     Follow history.out (and run.log) live (tail -f).
#   run_health.sh --follow [run_dir]
#   run_health.sh --selftest       Run the built-in fixture checks and exit.
#   run_health.sh -h | --help
#
# Reads only run output (history.out, cpu_time.out, the run log, the VTU
# products, and the checkpoint frames -- header.<ext> + vel.<ext>, the two files
# the checkpoint container writes per frame on every deck class).
# history.out is the one step-indexed table of per-record scalar diagnostics:
# a '#' header row names every column, so every view below addresses its
# columns BY NAME.  The solver does NOT write warmx.out.
# The run's state and the amr_track.out reading are run_state.py's (beside this
# script, the one rule every reader calls: `run_state.py state` and `track`);
# this view prints them and its displays.  Without the library it states the
# run state as not determined, never a state of its own.
# Dependencies: coreutils (tail, ls, grep, wc, find, awk, sed), python3 (the
# standard library, 3.6 or later) for run_state.py, and the sourced fatal-token
# fragment of the same tree.

set -u

TAIL_STEP=20   # history.out records to show in the progress view
TAIL_MAX=8     # history.out records to show in each per-group view

usage() {
  cat <<'EOF'
run_health.sh - quick run-status view for a WARM-X run directory.

Usage:
  run_health.sh [run_dir]            Snapshot (default run_dir: current directory).
  run_health.sh -f|--follow [run_dir]  Follow history.out + run.log live (tail -f). Ctrl-C to stop.
  run_health.sh --selftest           Check the snapshot against built-in fixtures.
  run_health.sh -h|--help            Show this help.

What it shows:
  - Last ~20 records of history.out (per-record progress: nt, time, dt, cfl_x,
    cfl_y, cfl_z, cfl_vis). This is the primary way to watch step advance.
  - cpu_time.out if present (final per-rank "myid / time used").
  - The run state, from run_state.py (the one rule: a solver-fatal line,
    terminated; else the engine's completion line, "Run time  =" on the slab
    and the zone engine or "AMR run complete." on the patch engine, complete;
    else the log's age, in flight within 600 s, stopped beyond; no_log when no
    run log is found), then the run log it reads (the manifest's
    outputs.stdout, run.log, or a scheduler segment log): its last fatal
    lines, its completion line and any error/warn/nan lines (a display,
    never a verdict).
  - On a forest, the regrid table amr_track.out as run_state.py reads it:
    regrid rows, leaves over time, growth over the last fifth, tag totals,
    cap fractions and the zcov<L> zone coverage columns.
  - The maxima columns of history.out (u_max/v_max/w_max/p_max and
    rho_max/T_max/et_max vs time). Steadily growing maxima => divergence.
  - The volume-mean temperatures (T_dom/Tb_dom/T_band/Tb_band) and, on coupled
    decks, the ion history columns with their closure-residual watch columns
    resid and tau_min read off the last record, plus the tracked-companion
    columns (Ti_ref ...) where the deck registers them.
  - Counts of the frame products (slice mosaics slc_<tag>_n*.vtu, the whole-
    domain product slc_vol_n*.vtu, the subvolume boxes sub<NN>_n*.vtu), the
    station probe files (time_ser<n>.out), and the checkpoint frames: COMMITTED
    ones (header.<ext> with vel.<ext>) and any uncommitted payload (vel.<ext>
    with no header -- the header is written last, so that frame was interrupted).
EOF
}

# ---- history.out column readers -------------------------------------------
# The table is a sequence of SEGMENTS: a header row ('#' then the right-aligned
# column names) and its data rows.  A leg whose deck class changes the column
# set (an ionosphere switched on at a restart, say) opens a new segment, so a
# column is addressed by name against the header that governs its own rows and
# never by a fixed position.
# A header row is the '#' row whose first two names are `nt` and `time` (the
# signature hist_table.py reads): every table row carries those two columns, so
# any other '#' row is a plain comment and leaves the governing header in place.
hist_has(){ # hist_has <file> <name>: rc 0 when some header names the column
  awk -v want="$2" '
    /^[ \t]*#/ { line=$0; sub(/^[ \t]*#/, "", line); n=split(line, h, " ")
                 if (n < 2 || h[1] != "nt" || h[2] != "time") next
                 for (i=1; i<=n; i++) if (h[i] == want) { found=1; exit } }
    END { exit found ? 0 : 1 }' "$1" 2>/dev/null
}

hist_pick(){ # hist_pick <file> <ntail> <col,col,...>: the named columns of the
             # last <ntail> rows whose own segment carries every one of them
  awk -v want="$3" -v ntail="$2" '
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
    ok {
      s = ""
      for (k = 1; k <= nw; k++) s = s "  " sprintf("%12s", $cidx[w[k]])
      buf[++nr] = s
    }
    END { i = nr - ntail + 1; if (i < 1) i = 1
          for (; i <= nr; i++) print buf[i] }' "$1" 2>/dev/null
}

hist_last(){ # hist_last <file> <name>: that column's value on the last row
             # carrying it, empty when no row does
  hist_pick "$1" 1 "$2" | awk '{ print $1 }'
}

# ---- parse args (flag may come before or after run_dir) --------------------
FOLLOW=0
SELFTEST=0
RUN_DIR=""
for arg in "$@"; do
  case "$arg" in
    -f|--follow) FOLLOW=1 ;;
    --selftest)  SELFTEST=1 ;;
    -h|--help)   usage; exit 0 ;;
    -*)          echo "run_health.sh: unknown option: $arg" >&2; usage >&2; exit 2 ;;
    *)
      if [ -n "$RUN_DIR" ]; then
        echo "run_health.sh: too many arguments" >&2; usage >&2; exit 2
      fi
      RUN_DIR="$arg"
      ;;
  esac
done

# ---- selftest (mock run dirs; no solver, no scheduler) ---------------------
# The chain_step.sh convention: build fixtures under ${TMPDIR:-/tmp}, run the
# snapshot against each, and assert the printed lines. The counting fixtures are
# the regression this mode exists for: a family the count could not see reads as
# "nothing written" (a zoned run dir once reported 0 volume dumps because the
# count globbed vel.* only, issue #209).  Fixture 1b pins the class the
# checkpoint container introduces -- an uncommitted payload, which is a
# vel.<ext> the frame count must NOT include.  Fixtures 2/5/6 pin the
# column-addressed reads of the one history table (issue #291): the same file
# carries the core, the means and the ion columns, and each group's view must
# appear only when the deck registered its columns.  Fixture 6 reproduces what
# the snapshot prints on solver-written one-way (i_ionosphere 1) run
# directories.  Fixtures 9-10c pin the state and the regrid reading this view
# prints from run_state.py: a solver-fatal line decides before the completion
# line and the log's age, and the forest's own completion line decides on a
# forest.  tests/test_run_health.py runs this mode, so the suite carries it;
# tests/test_run_state.py holds the state on its full corpus.
health_selftest(){
  local self="${BASH_SOURCE[0]:-$0}" D st_fail=0 out
  D="${TMPDIR:-/tmp}/run_health_selftest.$$"
  mkdir -p "$D" || return 1
  want(){    # want <label> <needle>   (searches $out)
    case "$out" in *"$2"*) ;;
      *) echo "SELFTEST: $1 - expected line missing: $2"; st_fail=1 ;;
    esac
  }
  deny(){    # deny <label> <needle>
    case "$out" in *"$2"*) echo "SELFTEST: $1 - unexpected line: $2"; st_fail=1 ;;
    esac
  }

  # 1. committed frames: header.<ext> beside vel.<ext>
  mkdir -p "$D/flat"
  : > "$D/flat/vel.000100"; : > "$D/flat/header.000100"
  : > "$D/flat/vel.000200"; : > "$D/flat/header.000200"
  out=$(bash "$self" "$D/flat" 2>&1) || { echo "SELFTEST: 1-flat - rc=$?"; st_fail=1; }
  want "1-flat-count"  "checkpoint frames (header+vel)      : 2"
  deny "1-flat-orphan" "uncommitted payloads"
  deny "1-flat-iono"   "--- ion history"
  deny "1-flat-tmean"  "--- volume means"
  want "1-flat-box"    "box frames       (sub<NN>_n*.vtu)   : 0"

  # 1b. an uncommitted payload (vel with no header) is counted separately: the
  #     header is the container's commit record, written last (issue #287)
  mkdir -p "$D/orph"
  : > "$D/orph/vel.000100"; : > "$D/orph/header.000100"; : > "$D/orph/vel.000200"
  out=$(bash "$self" "$D/orph" 2>&1) || { echo "SELFTEST: 1b-orphan - rc=$?"; st_fail=1; }
  want "1b-orphan-count"  "checkpoint frames (header+vel)      : 1"
  want "1b-orphan-note"   "uncommitted payloads (vel, no hdr)  : 1"

  # 1c. the mirror class: a header whose payload is gone is not a committed
  #     frame either (both files of the pair are required)
  mkdir -p "$D/nopay"
  : > "$D/nopay/vel.000100"; : > "$D/nopay/header.000100"; : > "$D/nopay/header.000200"
  out=$(bash "$self" "$D/nopay" 2>&1) || { echo "SELFTEST: 1c-nopayload - rc=$?"; st_fail=1; }
  want "1c-nopayload-count" "checkpoint frames (header+vel)      : 1"
  deny "1c-nopayload-orphan" "uncommitted payloads"

  # 2. the ionosphere / thermodynamic groups of the table on a two-way deck
  mkdir -p "$D/iono"
  { echo '#     nt              time            dt        W_drag         Q_tot         S_ion         resid         D_tot       tau_min      maxF_rho         T_dom        Tb_dom        T_band       Tb_band        Ti_ref        Te_ref'
    echo '     100  1.0000000000E+02  1.000000E-02  1.000000E-04  2.000000E-04  3.000000E-04       9.9e-11  5.000000E-04          1.10  6.000000E-04  2.500000E+02  2.490000E+02  8.000000E+02  7.990000E+02  1.000000E+03  1.200000E+03'
    echo '     200  2.0000000000E+02  1.000000E-02  1.100000E-04  2.100000E-04  3.100000E-04       3.1e-12  5.100000E-04          0.42  6.100000E-04  2.500000E+02  2.490000E+02  8.000000E+02  7.990000E+02  1.000000E+03  1.200000E+03'
  } > "$D/iono/history.out"
  # the run's own parameter record: a TWO-WAY leg, where the closure watch is
  # the live signal (params.out is preferred over the deck: it carries the
  # effective value whatever the deck file was named)
  { echo ' theta_imp            1.0000000000000000              '
    echo ' i_ionosphere         2.0000000000000000              '
  } > "$D/iono/params.out"
  out=$(bash "$self" "$D/iono" 2>&1) || { echo "SELFTEST: 2-iono - rc=$?"; st_fail=1; }
  want "2-iono-block"   "--- ion history"
  want "2-iono-resid"   "last resid=3.1e-12  tau_min=0.42"
  want "2-iono-closure" "A growing resid is a defect of the closure formula (one formula at one state);"
  deny "2-iono-oneway"  "structurally zero"
  want "2-iono-tmean"   "--- volume means"
  want "2-iono-ionoref" "--- tracked companion"
  want "2-iono-prog"    "--- history.out"

  # 3. the VTU product stream: slice mosaics, the whole-domain product, the
  #    indexed box family, and the station probes.  slc_vol_* is counted apart
  #    from the slices even though both begin `slc_` (issue #288), and each box
  #    request renders its own sub<NN> product family (issue #292).
  mkdir -p "$D/region"
  : > "$D/region/slc_xz01_n0000100.vtu"; : > "$D/region/slc_xz01_n0000200.vtu"
  : > "$D/region/slc_vol_n0000200.vtu"
  : > "$D/region/sub01_n0000100.vtu"; : > "$D/region/sub01_n0000200.vtu"
  : > "$D/region/sub02_n0000200.vtu"
  : > "$D/region/time_ser1.out"; : > "$D/region/time_ser2.out"
  out=$(bash "$self" "$D/region" 2>&1) || { echo "SELFTEST: 3-region - rc=$?"; st_fail=1; }
  want "3-region-slice"   "slice frames     (slc_<tag>_n*.vtu) : 2"
  want "3-region-vol"     "volume products  (slc_vol_n*.vtu)   : 1"
  want "3-region-box"     "box frames       (sub<NN>_n*.vtu)   : 3"
  want "3-region-station" "station probes   (time_ser<n>.out)  : 2"

  # 4. empty dir: every optional block silent, the guidance line printed
  mkdir -p "$D/empty"
  out=$(bash "$self" "$D/empty" 2>&1) || { echo "SELFTEST: 4-empty - rc=$?"; st_fail=1; }
  want "4-empty-guidance" "No WARM-X output found"
  want "4-empty-state"    "run state: no_log: no run log found"
  deny "4-empty-iono"     "--- ion history"
  deny "4-empty-ionoref"  "--- tracked companion"

  # 5. a table with ion columns and no data record: named, not silently blank.
  #    No params.out and no deck here, so the closure guidance takes its
  #    mode-unknown wording.
  mkdir -p "$D/hdr"
  echo '#     nt              time            dt        W_drag' > "$D/hdr/history.out"
  out=$(bash "$self" "$D/hdr" 2>&1) || { echo "SELFTEST: 5-hdr - rc=$?"; st_fail=1; }
  want "5-hdr-norow"   "(header only - no ion history record yet)"
  want "5-hdr-unknown" "i_ionosphere not readable here"

  # 6. one-way leg: the budget columns are structural zeros and tau_min holds
  #    its 1.0E+30 sentinel (the record shape a real one-way ALO2D leg writes),
  #    so the closure-residual watch must NOT be offered as a live signal.  The
  #    mode is read from the deck here -- this fixture has no params.out.
  mkdir -p "$D/oneway"
  { echo '#     nt              time        W_drag         Q_tot         S_ion         resid         D_tot       tau_min      maxF_rho'
    echo '     100  8.7385600000E+01   0.00000E+00   0.00000E+00   0.00000E+00   0.00000E+00   0.00000E+00   1.00000E+30   0.00000E+00'
    echo '     200  1.7477100000E+02   0.00000E+00   0.00000E+00   0.00000E+00   0.00000E+00   0.00000E+00   1.00000E+30   0.00000E+00'
  } > "$D/oneway/history.out"
  { echo '# one-way spin-up leg'
    echo 'i_ionosphere     1              # LEG 1: one-way spin-up'
  } > "$D/oneway/warmx.inp"
  out=$(bash "$self" "$D/oneway" 2>&1) || { echo "SELFTEST: 6-oneway - rc=$?"; st_fail=1; }
  want "6-oneway-resid"  "last resid=0.00000E+00  tau_min=1.00000E+30"
  want "6-oneway-mode"   "i_ionosphere=1: no neutral feedback is evaluated"
  want "6-oneway-zero"   "structurally zero and tau_min holds its"
  deny "6-oneway-watch"  "A growing resid means"

  # 7. a leg whose deck class changed the column set: the file carries TWO
  #    segments, and the ion columns of the newer one are read against their
  #    own header rather than by a position the first segment fixed.
  mkdir -p "$D/seg"
  { echo '#     nt              time            dt'
    echo '     100  1.0000000000E+02  1.000000E-02'
    echo '#     nt              time            dt        W_drag         resid       tau_min'
    echo '     200  2.0000000000E+02  1.000000E-02  1.100000E-04       7.7e-13          0.31'
  } > "$D/seg/history.out"
  out=$(bash "$self" "$D/seg" 2>&1) || { echo "SELFTEST: 7-seg - rc=$?"; st_fail=1; }
  want "7-seg-resid" "last resid=7.7e-13  tau_min=0.31"

  # 8. a '#' row that is NOT a header: only the row whose first two names are
  #    `nt time` opens a segment (hist_table.py's signature), so a plain
  #    comment must leave the governing header -- and the columns read against
  #    it -- in place rather than blanking the rest of the table.
  mkdir -p "$D/cmt"
  { echo '# written by warmx'
    echo '#     nt              time            dt        W_drag         resid       tau_min'
    echo '     100  1.0000000000E+02  1.000000E-02  1.100000E-04       7.7e-13          0.31'
    echo '# leg 2 continues below'
    echo '     200  2.0000000000E+02  1.000000E-02  1.200000E-04       5.5e-13          0.27'
  } > "$D/cmt/history.out"
  out=$(bash "$self" "$D/cmt" 2>&1) || { echo "SELFTEST: 8-comment - rc=$?"; st_fail=1; }
  want "8-comment-resid" "last resid=5.5e-13  tau_min=0.27"
  want "8-comment-block" "--- ion history"

  # 9. a completed zoned patch forest: the engine (params.out i_amr 1) ends
  #    with 'AMR run complete.' and writes no Run time line and no
  #    cpu_time.out, so the completion must be read from that line; its
  #    regrid table is read by the header's names (zcov<L> per zone), a
  #    growing leaf count and an unreadable row are stated.
  mkdir -p "$D/forest"
  printf ' i_amr                1.0000000000000000\n amr_patch_cap        1000.0000000000000      DEFAULT\n' \
    > "$D/forest/params.out"
  printf ' step 100\n\nAMR run complete.\n\n Maximum memory 1 GB\n' > "$D/forest/run.log"
  { echo '#   nt  nblk_old nblk_new  ntag_r  ntag_c frac_cap   t_tag     t_adapt   t_xfer     crc   npmax   npmin   nmigr      imb   nionr     cov0  ncreat    nrel    zcov0    zcov1'
    for i in 1 2 3 4 5 6 7 8 9 10 11 12; do
      printf '%7d%9d%9d%8d%8d%9.4f 1.0E-02 1.0E-02 1.0E-02 00000000000000AB%8d%8d%8d%9.4f%8d%9.4f%8d%8d%9.4f%9.4f\n' \
        $((8*i)) $((100+5*(i-1)*(i-1))) $((100+5*i*i)) 2 0 0.25 3 2 0 0.1 0 0.2 5 0 0.5 0.75
    done
    echo '  torn'
  } > "$D/forest/amr_track.out"
  out=$(bash "$self" "$D/forest" 2>&1) || { echo "SELFTEST: 9-forest - rc=$?"; st_fail=1; }
  want "9-forest-done"    "run state: complete: run.log carries the patch engine's completion line 'AMR run complete.' (line 3)"
  want "9-forest-line"    "completion line 3: AMR run complete."
  deny "9-forest-running" "run state: in_flight"
  want "9-forest-rows"    "amr_track.out: 12 regrid row(s) from nt=8 to nt=96, 12 of them changing the leaf set; leaves (nblk_new) 105 -> 820 (100 entering the first regrid)"
  want "9-forest-refine"  "[CHECK] amr_track.out: no coarsen tag on any of the 12 regrid row(s)"
  want "9-forest-growth"  "[CHECK] amr_track.out growth over the last fifth (rows 11-12, nt=88..96): nblk_new 705 -> 820 (+16.3%), above the 10% threshold"
  want "9-forest-cap"     "amr_track.out patch-cap fraction: nblk_new 820 of amr_patch_cap 1000 (0.820)"
  want "9-forest-zcov"    "zone coverage on the last row (zcov<L>, zone L's refined fraction of its host tiling): zcov0=0.5000 zcov1=0.7500"
  want "9-forest-torn"    "[CHECK] amr_track.out: 1 row(s) could not be read"
  want "9-forest-rose"    "the leaf count rose at 12 and fell at 0 of the 12 regrids"
  want "9-forest-fcap"    "on the last row with a refinement tag (nt=96, ntag_r 2): 0.2500"

  # 9b. the same forest stopped before its end: no completion line, a fresh log
  mkdir -p "$D/forest_cut"
  cp "$D/forest/params.out" "$D/forest/amr_track.out" "$D/forest_cut/"
  printf ' step 100\n' > "$D/forest_cut/run.log"
  out=$(bash "$self" "$D/forest_cut" 2>&1) || { echo "SELFTEST: 9b-forest-cut - rc=$?"; st_fail=1; }
  want "9b-forest-cut"  "run state: in_flight: no completion line and no fatal line; run.log was last written"
  want "9b-forest-live" "s ago, within 600 s"
  deny "9b-forest-done" "run state: complete"

  # 9c. stopped hours ago without a completion line (a wall-clock limit): the log's
  #     age states it stopped, never that it may still be in progress
  touch -d '3 hours ago' "$D/forest_cut/run.log"
  out=$(bash "$self" "$D/forest_cut" 2>&1) || { echo "SELFTEST: 9c-forest-stopped - rc=$?"; st_fail=1; }
  want "9c-forest-stopped" "run state: stopped: no completion line and no fatal line; run.log was last written 3 h 0 min ago, beyond 600 s"
  deny "9c-forest-live"    "run state: in_flight"

  # 9d. a forest refined at setup and released at its first regrid, then quiet: the
  #     leaves entering the first regrid and the fall are stated, and frac_cap 1 on
  #     rows with no refinement tag (amr_driver.f's value where no cell lies above
  #     amr_ahi) is never read as a binding depth
  mkdir -p "$D/forest_rel"
  cp "$D/forest/params.out" "$D/forest_rel/"
  printf ' step 100\n\nAMR run complete.\n' > "$D/forest_rel/run.log"
  { echo '#   nt  nblk_old nblk_new  ntag_r  ntag_c frac_cap'
    printf '%7d%9d%9d%8d%8d%9.4f\n' 8 11304 4104 0 9600 1.0
    for i in 2 3 4 5 6 7 8 9 10 11; do
      printf '%7d%9d%9d%8d%8d%9.4f\n' $((8*i)) 4104 4104 0 0 1.0
    done
  } > "$D/forest_rel/amr_track.out"
  out=$(bash "$self" "$D/forest_rel" 2>&1) || { echo "SELFTEST: 9d-forest-release - rc=$?"; st_fail=1; }
  want "9d-forest-entry"   "leaves (nblk_new) 4104 -> 4104 (11304 entering the first regrid)"
  want "9d-forest-fell"    "the leaf count rose at 0 and fell at 1 of the 11 regrids"
  want "9d-forest-sent"    "on a row with no refinement tag"
  deny "9d-forest-binds"   "the refinement depth binds"

  # 9e. a table whose header ends with cap_hit (issue #887): frac_cap is read only
  #     where cap_hit > 0, never by the refinement tags -- a row tagged by the ion
  #     vote alone (ntag_r 16, frac_cap 1, cap_hit 0) is no binding depth, and a row
  #     with no refinement tag and cells above amr_ahi carries the share read
  mkdir -p "$D/forest_cap"
  cp "$D/forest/params.out" "$D/forest_cap/"
  printf ' step 100\n\nAMR run complete.\n' > "$D/forest_cap/run.log"
  { echo '#   nt  nblk_old nblk_new  ntag_r  ntag_c frac_cap     cap_hit'
    printf '%7d%9d%9d%8d%8d%9.4f%12d\n' 8 100 116 16 0 1.0 0
    printf '%7d%9d%9d%8d%8d%9.4f%12d\n' 16 116 116 0 0 0.25 40
    printf '%7d%9d%9d%8d%8d%9.4f%12d\n' 24 116 116 16 0 1.0 0
  } > "$D/forest_cap/amr_track.out"
  out=$(bash "$self" "$D/forest_cap" 2>&1) || { echo "SELFTEST: 9e-forest-cap_hit - rc=$?"; st_fail=1; }
  want "9e-forest-zero"  "frac_cap on the last row (nt=24): 1.0000 with cap_hit 0"
  want "9e-forest-hit"   "on the last row with cap_hit > 0 (nt=16, cap_hit 40): 0.2500"
  deny "9e-forest-binds" "the refinement depth binds"
  { echo '#   nt  nblk_old nblk_new  ntag_r  ntag_c frac_cap     cap_hit'
    printf '%7d%9d%9d%8d%8d%9.4f%12d\n' 8 100 116 16 0 1.0 0
    printf '%7d%9d%9d%8d%8d%9.4f%12d\n' 16 116 116 16 0 1.0 0
  } > "$D/forest_cap/amr_track.out"
  out=$(bash "$self" "$D/forest_cap" 2>&1) || { echo "SELFTEST: 9e-forest-cap_hit0 - rc=$?"; st_fail=1; }
  want "9e-forest-none"  "cap_hit 0 on every row that names it"
  deny "9e-forest-vote"  "the refinement depth binds"

  # 10. a fatal termination written seconds ago (no completion line, a fresh
  #     log): the fatal line decides before the log's age, so the run is
  #     TERMINATED, never in flight
  mkdir -p "$D/fatal"
  printf ' i_amr                0.0000000000000000\n' > "$D/fatal/params.out"
  printf ' step 100\n ERROR: iono_advance: substep fell below 1e-6 s\nERROR STOP\n' \
    > "$D/fatal/run.log"
  out=$(bash "$self" "$D/fatal" 2>&1) || { echo "SELFTEST: 10-fatal - rc=$?"; st_fail=1; }
  want "10-fatal-term"  "run state: terminated: 2 solver-fatal line(s) in run.log, the first at line 2"
  want "10-fatal-line"  "3:ERROR STOP"
  deny "10-fatal-live"  "run state: in_flight"
  deny "10-fatal-both"  "the completion line is present too"

  # 10b. the same log hours old: still TERMINATED, never a run stopped without
  #      its completion line
  touch -d '3 hours ago' "$D/fatal/run.log"
  out=$(bash "$self" "$D/fatal" 2>&1) || { echo "SELFTEST: 10b-fatal-old - rc=$?"; st_fail=1; }
  want "10b-fatal-term"    "run state: terminated: 2 solver-fatal line(s) in run.log"
  deny "10b-fatal-stopped" "run state: stopped"

  # 10c. a forest whose log carries a fatal line after its completion line: the
  #      fatal line takes precedence (check_outputs.py hard-fails such a log)
  mkdir -p "$D/fatal_done"
  cp "$D/forest/params.out" "$D/fatal_done/"
  printf ' step 100\n\nAMR run complete.\nMPI_ABORT was invoked on rank 0 in communicator MPI_COMM_WORLD\n' \
    > "$D/fatal_done/run.log"
  out=$(bash "$self" "$D/fatal_done" 2>&1) || { echo "SELFTEST: 10c-fatal-done - rc=$?"; st_fail=1; }
  want "10c-fatal-term" "run state: terminated: 1 solver-fatal line(s) in run.log, the first at line 4"
  want "10c-fatal-both" "the completion line is present too, and the fatal line decides"
  deny "10c-fatal-done" "run state: complete"

  rm -rf "$D"
  if [ "$st_fail" -eq 0 ]; then echo "SELFTEST PASS"; else echo "SELFTEST FAIL"; fi
  return "$st_fail"
}

if [ "$SELFTEST" -eq 1 ]; then
  if [ -n "$RUN_DIR" ]; then
    echo "run_health.sh: --selftest takes no run_dir" >&2; exit 2
  fi
  health_selftest; exit $?
fi

[ -n "$RUN_DIR" ] || RUN_DIR="."

# ---- validate directory ---------------------------------------------------
if [ ! -d "$RUN_DIR" ]; then
  echo "run_health.sh: not a directory: $RUN_DIR" >&2
  exit 1
fi

HIST="$RUN_DIR/history.out"
CPU="$RUN_DIR/cpu_time.out"
LOG="$RUN_DIR/run.log"
TRK="$RUN_DIR/amr_track.out"

# the run-state library beside this script (the one rule of the run state)
RS_PY="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd)/run_state.py"
rs_get(){ printf '%s\n' "$RS_OUT" | awk -F'\t' -v k="$1" '$1==k{print $2; exit}'; }

# ---- follow mode ----------------------------------------------------------
if [ "$FOLLOW" -eq 1 ]; then
  # the run log the library finds (run.log where it cannot answer)
  RS_OUT=$(python3 "$RS_PY" state "$RUN_DIR" 2>/dev/null)
  FLOG=$(rs_get log)
  case "$FLOG" in ''|-) FLOG="$LOG" ;; esac
  FOLLOW_FILES=""
  [ -f "$HIST" ] && FOLLOW_FILES="$FOLLOW_FILES $HIST"
  [ -f "$FLOG" ] && FOLLOW_FILES="$FOLLOW_FILES $FLOG"
  if [ -z "$FOLLOW_FILES" ]; then
    echo "run_health.sh: no history.out or run log in '$RUN_DIR' yet - nothing to follow."
    echo "  The solver writes history.out (one row per history record) once it"
    echo "  starts; run.log is the mpirun stdout capture (mpirun ... > run.log 2>&1)."
    echo "  Has the run been launched here?"
    exit 1
  fi
  echo "==> Following$FOLLOW_FILES (Ctrl-C to stop) <=="
  # shellcheck disable=SC2086
  exec tail -f $FOLLOW_FILES
fi

# ---- the one solver-fatal token set ----------------------------------------
# skill/warmx/reference/fatal-tokens.tsv, emitted into the sourceable fragment
# that triage.sh, gate_common.sh and the worker helpers read (run_state.py
# carries its generated Python mirror).  Both steps are guarded: a failed `.`
# does not exit a non-interactive bash, and an undefined warmx_fatal_lines
# would read every log as clean, so an unguarded source fails open.
SKILL_DIR=$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/../../.." 2>/dev/null && pwd)
# shellcheck source=../../../warmx/scripts/fatal_tokens.sh
. "$SKILL_DIR/warmx/scripts/fatal_tokens.sh" \
  || { echo "run_health.sh: cannot source $SKILL_DIR/warmx/scripts/fatal_tokens.sh - run the script from the repository tree" >&2; exit 2; }
type warmx_fatal_lines >/dev/null 2>&1 \
  || { echo "run_health.sh: fatal_tokens.sh did not define warmx_fatal_lines" >&2; exit 2; }

# ---- the run state: one call of the library ---------------------------------
# Without python3 or the library the state is "not determined", never a state
# decided here; the displays below still print.
RS_OUT=""; RS_STATE=""; RS_WHY=""
if ! command -v python3 >/dev/null 2>&1; then
  RS_WHY="python3 not found on PATH"
else
  RS_ALL=$(python3 "$RS_PY" state "$RUN_DIR" 2>&1)
  RS_OUT=$(printf '%s\n' "$RS_ALL" | awk -F'\t' 'NF >= 2')
  RS_STATE=$(rs_get state)
  case "$RS_STATE" in
    complete|terminated|in_flight|stopped|no_log) ;;
    *) RS_STATE=""
       RS_WHY=$(printf '%s\n' "$RS_ALL" | awk -F'\t' 'NF < 2 && NF > 0' | tail -1)
       [ -n "$RS_WHY" ] || RS_WHY="run_state.py printed no state" ;;
  esac
fi
# the run log the state is read from; run.log for the displays where the
# library did not answer
if [ -n "$RS_STATE" ]; then
  LOG=$(rs_get log); [ "$LOG" = "-" ] && LOG=""
else
  [ -f "$LOG" ] || LOG=""
fi

# ---- snapshot mode --------------------------------------------------------
echo "WARM-X run status: $RUN_DIR"
echo "========================================================================"

ANY=0

# history.out: the core progress columns of the last TAIL_STEP records
if [ -f "$HIST" ]; then
  ANY=1
  echo
  echo "--- history.out (last $TAIL_STEP records: nt time dt cfl_x cfl_y cfl_z cfl_vis) ---"
  hist_pick "$HIST" "$TAIL_STEP" nt,time,dt,cfl_x,cfl_y,cfl_z,cfl_vis
else
  echo
  echo "--- history.out: not found --------------------------------------------"
  echo "  No history.out in this directory. The solver writes one table row per"
  echo "  history record (nt, time, dt, cfl..., the maxima, and whatever the"
  echo "  deck's producers register) once it starts. The run has not started"
  echo "  here yet, or you are pointing at the wrong run directory."
  echo "  (run.log is the stdout capture: mpirun ... > run.log 2>&1.)"
fi

# cpu_time.out: final per-rank CPU time
if [ -f "$CPU" ]; then
  ANY=1
  echo
  echo "--- cpu_time.out (final per-rank: myid / time used) -------------------"
  cat "$CPU"
fi

# the run state (run_state.py), then the run log it reads: its last fatal
# lines, its completion line as it stands and the error/warn/nan lines
echo
if [ -n "$LOG" ]; then
  echo "--- run state and run log ($LOG) ---"
else
  echo "--- run state (no run log found) ---------------------------------------"
fi
if [ -n "$RS_STATE" ]; then
  echo "  run state: $(rs_get words)"
else
  echo "  run state: not determined ($RS_WHY)"
fi
case "$RS_STATE" in
  terminated|stopped)
    echo "  run debug/scripts/triage.sh on this directory for the class; a stopped run"
    echo "  restarts from its newest checkpoint frame" ;;
esac
if [ -n "$LOG" ] && [ -f "$LOG" ]; then
  ANY=1
  fatal=$(warmx_fatal_lines "$LOG" | tail -3)
  if [ -n "$fatal" ]; then
    echo "  solver-fatal lines (the last 3, N:line):"
    printf '%s\n' "$fatal" | sed 's/^/    /'
  fi
  rtn=$(rs_get completion_line_no)
  case "$rtn" in
    ''|-|*[!0-9]*) ;;
    *) echo "  completion line $rtn: $(sed -n "${rtn}p" "$LOG" | tr -d '\r')" ;;
  esac
  ew=$(grep -in -E 'error|warn|nan' "$LOG" 2>/dev/null)
  if [ -n "$ew" ]; then
    echo "  error/warn/nan lines (a display, never a verdict):"
    printf '%s\n' "$ew"
  else
    echo "  no error/warn/nan lines in ${LOG##*/}."
  fi
fi

# the maxima groups (divergence indicators)
if [ -f "$HIST" ] && hist_has "$HIST" u_max; then
  echo
  echo "--- history.out maxima (last $TAIL_MAX records: max |u|,|v|,|w|,|p|) ---"
  hist_pick "$HIST" "$TAIL_MAX" nt,time,u_max,v_max,w_max,p_max
fi
if [ -f "$HIST" ] && hist_has "$HIST" T_max; then
  echo
  echo "--- history.out thermodynamic maxima (last $TAIL_MAX: rho,T,et) -------"
  hist_pick "$HIST" "$TAIL_MAX" nt,time,rho_max,T_max,et_max
fi
if [ -f "$HIST" ] && { hist_has "$HIST" u_max || hist_has "$HIST" T_max; }; then
  echo
  echo "  Note: steadily growing maxima signal divergence (likely CFL/stability)."
  echo "  Stable runs keep these bounded."
fi

# the forest's regrid table (amr_track.out, one row per regrid check), read by
# run_state.py track, the reading check_outputs.py states at the end of the
# run: the regrid count, the leaves over time with the regrids at which their
# count rose and fell, the growth over the last fifth (the divergence signal of
# a forest is the leaf count growing without bound), the tag totals, the
# patch-cap and level-cap fractions, the zone coverage columns zcov<L> and the
# rows it cannot read; an advisory carries [CHECK]
if [ -f "$TRK" ]; then
  ANY=1
  echo
  echo "--- amr_track.out (the forest's regrid table) --------------------------"
  if TRK_OUT=$(python3 "$RS_PY" track "$RUN_DIR" 2>&1); then
    printf '%s\n' "$TRK_OUT" | awk -F'\t' '$1 == "OK" { print "  " $2; next }
                                            $1 == "CHECK" { print "  [CHECK] " $2 }'
  else
    echo "  regrid table reading not determined ($(printf '%s\n' "$TRK_OUT" | tail -1))"
  fi
fi

# the volume-mean group: the domain/band mean T (completed-step state, unlike
# the maxima) -- the F-region dT/dt observable on coupled decks.
if [ -f "$HIST" ] && hist_has "$HIST" T_dom; then
  ANY=1
  echo
  echo "--- volume means (last $TAIL_MAX records: mean T, domain + band) ------"
  hist_pick "$HIST" "$TAIL_MAX" nt,time,T_dom,Tb_dom,T_band,Tb_band
fi

# the ion history group (i_ionosphere>=1).  Beyond the tail, pull the two watch
# columns off the LAST record: resid (the closure residual) and tau_min (the
# ion-drag dt guard).
#
# The closure watch is TWO-WAY ONLY.  The columns are registered at
# i_ionosphere >= 1, but on the one-way path no neutral feedback is evaluated,
# so W_drag/Q_tot/S_ion/resid are written as exactly zero and tau_min keeps its
# 1.0E+30 initialization (measured on a one-way ALO2D leg).  The guidance line
# is therefore qualified by the deck's coupling mode, read from params.out (the
# run's own record of the EFFECTIVE value of every key, whatever the deck file
# was called) and, failing that, from warmx.inp.
if [ -f "$HIST" ] && hist_has "$HIST" W_drag; then
  ANY=1
  echo
  echo "--- ion history (last $TAIL_MAX records: the i_ionosphere columns) ----"
  hist_pick "$HIST" "$TAIL_MAX" nt,time,W_drag,Q_tot,S_ion,resid,D_tot,tau_min,maxF_rho
  r=$(hist_last "$HIST" resid); t=$(hist_last "$HIST" tau_min)
  if [ -n "$r" ]; then
    echo "  last resid=$r  tau_min=$t"
  else
    echo "  (header only - no ion history record yet)"
  fi
  imode=""
  for src in "$RUN_DIR/params.out" "$RUN_DIR/warmx.inp"; do
    [ -n "$imode" ] && break
    [ -f "$src" ] || continue
    imode=$(awk '$1 == "i_ionosphere" && NF >= 2 { printf "%d", $2 + 0; exit }' \
            "$src" 2>/dev/null)
  done
  case "$imode" in
    2)
      echo "  A growing resid is a defect of the closure formula (one formula at one state);"
      echo "  the exchange between the fluids is read by the xa_* columns at i_amr 0."
      ;;
    0|1)
      echo "  i_ionosphere=$imode: no neutral feedback is evaluated, so"
      echo "  W_drag/Q_tot/S_ion/resid are structurally zero and tau_min holds its"
      echo "  1.0E+30 sentinel. The closure watch applies to two-way legs only;"
      echo "  the live columns here are NmF2/TEC and the export/sink budget."
      ;;
    *)
      echo "  A growing resid is a defect of the closure formula (one formula at one state) --"
      echo "  on two-way (i_ionosphere 2) legs only: one-way legs write those"
      echo "  columns as structural zeros. (i_ionosphere not readable here: no"
      echo "  params.out or warmx.inp in this directory.)"
      ;;
  esac
fi

# the tracked wind-clock reference companion, registered only on that class
if [ -f "$HIST" ] && hist_has "$HIST" Ti_ref; then
  ANY=1
  echo
  echo "--- tracked companion (last $TAIL_MAX: reference vs live band means) --"
  hist_pick "$HIST" "$TAIL_MAX" nt,time,Ti_ref,Te_ref
fi

# Output-frame counts
echo
echo "--- output frames -----------------------------------------------------"
# The VTU product stream (issue #288) is the primary frame product: one
# UnstructuredGrid mosaic per product per frame, for zones and patches alike.
# slc_vol_n*.vtu (the whole-domain product, i_slc_vol 1) begins `slc_` too, so
# it is subtracted from the slice count and reported on its own line; each
# subvolume box request renders its own sub<NN> family, NN = 01..08 (issue #292).
# The checkpoint container (issue #287) writes TWO files per frame on every deck
# class: header.<ext> (written LAST -- the commit record) + vel.<ext>. A payload
# with no header beside it is an interrupted write, counted separately.
n_slcall=$(find "$RUN_DIR" -maxdepth 1 -name 'slc_*_n*.vtu' -type f 2>/dev/null | wc -l)
n_vol=$(find "$RUN_DIR" -maxdepth 1 -name 'slc_vol_n*.vtu' -type f 2>/dev/null | wc -l)
n_sub=$(find "$RUN_DIR" -maxdepth 1 -name 'sub[0-9][0-9]_n*.vtu' -type f 2>/dev/null | wc -l)
n_ts=$(find "$RUN_DIR" -maxdepth 1 -name 'time_ser[1-9].out' -type f 2>/dev/null | wc -l)
# Frames: pair header.<ext> with vel.<ext> in one pass (the extension is any
# digit-LEADING field -- 6 digits, or 5 digits plus a c/k/m magnitude letter at
# nt_scale > 1, issue #215).
n_ck=0; n_orph=0
for h in "$RUN_DIR"/header.[0-9]*; do
  [ -e "$h" ] || continue
  ext=${h##*/header.}
  case "$ext" in *.tmp) continue ;; esac
  [ -f "$RUN_DIR/vel.$ext" ] && n_ck=$((n_ck+1))
done
for v in "$RUN_DIR"/vel.[0-9]*; do
  [ -e "$v" ] || continue
  ext=${v##*/vel.}
  [ -f "$RUN_DIR/header.$ext" ] || n_orph=$((n_orph+1))
done
# strip leading whitespace from wc output
n_slcall=$(printf '%d' "$n_slcall" 2>/dev/null || echo 0)
n_vol=$(printf '%d' "$n_vol" 2>/dev/null || echo 0)
n_sub=$(printf '%d' "$n_sub" 2>/dev/null || echo 0)
n_ts=$(printf '%d' "$n_ts" 2>/dev/null || echo 0)
n_slc=$(( n_slcall - n_vol ))
[ "$n_slc" -lt 0 ] && n_slc=0
printf '  slice frames     (slc_<tag>_n*.vtu) : %d\n' "$n_slc"
printf '  volume products  (slc_vol_n*.vtu)   : %d\n' "$n_vol"
printf '  box frames       (sub<NN>_n*.vtu)   : %d\n' "$n_sub"
printf '  station probes   (time_ser<n>.out)  : %d\n' "$n_ts"
printf '  checkpoint frames (header+vel)      : %d\n' "$n_ck"
if [ "$n_orph" -gt 0 ]; then
  printf '  uncommitted payloads (vel, no hdr)  : %d\n' "$n_orph"
  echo "  (the header is the container's commit record and is written LAST, so a"
  echo "   vel.<ext> without it is an interrupted write, not a restart source)"
fi
n_frames=$(( n_slc + n_vol + n_sub + n_ts + n_ck ))
if [ "$n_frames" -eq 0 ]; then
  echo "  (none yet - the VTU product stream is the primary frame product:"
  echo "   slc_<tag>_n*.vtu written every n_skip_slc steps (or every t_skip_slc);"
  echo "   checkpoint frames every n_skip_v (or t_skip_v); the box and station"
  echo "   streams only when n_skip_s/n_skip_t arm them)"
fi

# Overall guidance if nothing WARM-X-like was found
if [ "$ANY" -eq 0 ] && [ "$n_frames" -eq 0 ]; then
  echo
  echo "No WARM-X output found in '$RUN_DIR'."
  echo "  Expected files once a run starts: history.out, cpu_time.out, run.log,"
  echo "  slc_<tag>_n*.vtu, sub<NN>_n*.vtu / time_ser<n>.out (armed region"
  echo "  streams), and the checkpoint frames header.<ext> + vel.<ext> -- check"
  echo "  that this is the run directory and that the run has been launched."
fi

echo
echo "========================================================================"
exit 0
