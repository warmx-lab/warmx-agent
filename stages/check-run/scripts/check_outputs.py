#!/usr/bin/env python3
"""check_outputs.py - mechanical post-run output checks for a WARM-X run directory.

Converts the deterministic half of the run check into code so the agent runs ONE
command instead of hand-typing a dozen greps (and mis-reading the result).
It does the MECHANICAL checks only -- it does NOT judge physics. The physical-
plausibility items (does the run show the EXPECTED phenomenon its case's README
states, "eyeball the plane sequence") are NOT code-checkable and stay in the
check-run SKILL.md prose.

The run's state (which log, the engine, the completion line, the fatal set,
the log's age) is the one rule of run_state.py beside this script, printed as
`run state: ...` under the header; this checker words it and adds the
integrity checks.  Formats of history.out / dims.out / cpu_time.out /
params.out are read straight from disk.  history.out is the ONE step-indexed
table of per-record scalar
diagnostics (issue #291): a '#' header row names every column, a leg whose deck
class changes the column set opens a new segment with its own header, and every
check below addresses columns BY NAME against the header that governs the row.
The checkpoint frame is the CONTAINER pair
header.<ext> + vel.<ext> that every run class writes -- single zone, zoned,
patch AMR, with or without the ionosphere (checkpoint_io.f) -- in both
extension families, plain digits and 5-digit + c/k/m (issue #215).

  HARD-FAIL (exit 1):
    - a required statistics file (history/cpu_time/dims/params.out) is MISSING
      or zero-length (the run terminated mid-write); cpu_time.out is required only
      of a slab or zone-engine run whose state is complete (the warmx.f epilogue
      writes it), never of the patch engine (i_amr=1), which never writes it
    - NaN / Inf anywhere in history.out (reported per COLUMN, so the naming
      says which diagnostic went invalid -- a neutral maximum, the ion closure,
      a band mass), or a torn record whose token count is not the one its own
      header names
    - a solver-fatal token in the run log (forrtl/segmentation/MPI_ABORT/BAD
      TERMINATION/ERROR STOP/Error termination/a line-anchored "ERROR:"/a bare
      "STOP <n>"/...): the run state terminated
    - an INCOMPLETE checkpoint frame: a vel.<ext> with no header.<ext> (the header
      is written last and is the commit record of the frame), a header.<ext> with
      no vel.<ext>, a header that carries no #ckpt/#end rows (not a container),
      a #ckpt row naming a container version other than 2, a #sec digest column
      that is not a non-negative integer, a #end payload byte count that
      disagrees with the size of vel.<ext>, or a section/record table that does
      not tile that payload
    - an i_ionosphere>=1 run whose history table carries no ion column group
      (the ion history was never written -- did the ion module run?)
    - a product stream is inconsistent (FEWER frame files on disk than ledger rows,
      a ledger-referenced frame missing, a .pvd/ledger desync, nt not strictly
      increasing, or a <tag>.vtu.series that is not a ParaView JSON ledger) -- the
      .vtu block mosaics are the frame output for the slices, the subvolume box
      requests sub01..sub08 and the whole-domain product alike
    - a region STATION stream is inconsistent (a gap in the time_ser1..N probe
      sequence, a header probe index disagreeing with the filename, a units group
      count != the field count, a data row whose token count != 2 + cells*fields
      -- the row width is fixed for the file -- NaN/Inf in a row, or nt not
      strictly increasing over the file)
    - i_amr=1: amr_track.out missing/empty on a regridding forest
    - a frame carrying the forest-resident ion section `ionleaf` without the
      potential section `ionphi` (the restart reader refuses it; issue #460)
  CHECK / advisory (reported, never a hard-fail -- physics or efficiency, not
  output integrity):
    - max cfl_x/y/z per column, worded by the run's stepping class (the step
      rule of the check-run SKILL.md; step_cfl_rate.f step_cfl_rate()):
      the adaptive step of either core holds the per-cell RSS of these
      acoustic-inclusive columns at the Runge-Kutta factor times cfl0, so a
      column above 1 is nominal (Packet2 at cfl0 0.9: cfl_x~1.13, cfl_z~1.07);
      on the IMEX core the caps only lower the step and cfl_vis is outside
      the rule; a fixed step (i_cfl 0) is not held by the solver;
      with no deck and no stepping key in params.out the wording names no
      class and states that the step rule is not read
    - decomposition: on the z slab, cores divides Nz? (a bad split
      load-imbalances SILENTLY -- an efficiency defect, not wrong output);
      on a zoned deck, under the exact ion-band partitioner and on the y-z
      pencil grid, the run stage's launch_check.py statement (no Nz rule)
    - i_amr=1 regridding forest: the amr_track.out reading -- regrid rows,
      leaves over time, growth over the last fifth (above 10%), the patch-cap
      fraction nblk_new/amr_patch_cap (above 0.9) and the level-cap fraction
      frac_cap (above 0.9, read on the last row with cap_hit > 0 where the
      header names cap_hit, issue #887; on a table without it, the program
      before that issue, on the last row with a refinement tag: frac_cap 1 on a
      row with none is amr_driver.f's value where no cell lies above amr_ahi,
      never a binding depth), the regrids at which the leaf count rose
      and fell, a run with no coarsen tag, unreadable rows
    - completion not confirmed (in flight or stopped): the run log carries no
      completion line of the engine -- `Run time  =` on the slab and the zone
      engine, `AMR run complete.` on the patch engine
    - the last record's maxima columns (read the TAIL for late-time divergence
      -- judgment)
    - the grid-scale filters' record, read in its four versions through the
      postprocess reader filt_record.py (the standard library alone): under
      the conservative scrub of issue #970 filt.dat version 4, under the
      conservative form of issue #948 version 3 (each read with its own
      words), per filter its steps, sweeps per step and largest per-cell dose
      and, where the record formed them, the heat the filter returned with
      its negative part and the largest operator net over its gross of the
      conserved words, and where either filter formed books the K0 reading
      of issue #970 (the largest record's net z momentum of either filter,
      in units of 32 u of that record's gross, with its step; above 1 an
      advisory); under
      the cell-wise rule of issue #903 (params.out states i_cleanse)
      filt.dat version 2, per filter its steps, sweeps per step and
      largest per-cell dose; under the form of record that issue retired
      the version-1 controller records (filt.dat, or filt_<z>.dat per
      zone; an empty file EXPECTED where that form's retired cadence
      n_skip_filt is huge); every file a restart kept as
      filt.dat.leg<nt>[.<k>] named; a file that cannot be read (a torn or
      mixed record, a non-finite word) is an advisory, the record being a
      diagnostic that no later leg or stage needs to continue
    - a frame with no ion state section on an i_ionosphere>=1 run -- neither the
      base-grid `ion` nor, with the plasma on the forest leaves (every forest
      ion deck, issues #460, #601), the leaf section `ionleaf` (the ion state
      cannot be restarted from it) -- an `ionleaf` frame on a deck that is not
      a forest deck (i_amr 1; that deck refuses it), a forest ion deck's frame
      carrying the base-grid `ion` section (a frame of the slab or of a program
      before the key's removal: a restart enters the leaves from it, the entry
      and not a continuation), and a zone block count that
      disagrees with the deck's k_interface ladder (expected on an i_restart=2
      leg that ADDS zones)
    - i_amr=1 frames whose #ckpt engine is not the patch engine (the frame was
      carved from a single-block source rather than written by the forest)
    - MORE frame files on disk than ledger rows in a product stream: the
      restart-rewind ORPHAN class -- vtkx_series_append prunes the ledger rows it
      is about to rewrite but never deletes the superseded frame files, so a
      continuation leg shorter than the leg it rewinds into legitimately leaves
      orphans (the reverse direction, fewer files than rows, is a hard-fail)
    - a stream armed by the deck (n_skip_slc/t_skip_slc, n_skip_s/t_skip_s,
      i_slc_vol, or n_skip_t/t_skip_t with a nonzero first i_dir_ts entry --
      written either as i_dir_ts1 or as the plural list i_dir_tss, both of which
      param_reader.f accepts) that wrote no products at all

Run log note: a gated launch (preflight.sh) prepends the spec-gate banner -- which
itself contains the words "warn"/"error"/"audit" -- into run.log. This checker does
NOT do a blanket grep of the log (that false-positives on the banner); it reads only
solver-fatal tokens and reads NaN from the history table. The fatal set covers
the gfortran termination text this toolchain actually emits -- `error stop` (used by
stop_on_error.f on both the zoned and single-zone teardown paths) prints "ERROR STOP"
plus "Error termination. Backtrace:", and a plain `stop 1` prints "STOP 1" -- as well
as the tree's own located refusals, which all open a line with "ERROR:" or
"Error:" (the iono_init envelope refusals and iono_verify's failure token among
them). The "ERROR:"/"Error:" and "STOP <n>" alternatives are LINE-ANCHORED
(re.M) precisely so the spec-gate banner's mid-sentence prose cannot match them,
and the verbatim runtime/solver strings are matched CASE-SENSITIVELY -- a
case-insensitive "ERROR:" matched an advisory whose prose wrapped onto a line
beginning "error: the run is valid at base-resolution coupling fidelity." A
blanket error|warn grep stays refused. The set itself is GENERATED from
skill/warmx/reference/fatal-tokens.tsv into run_state.py, which the shell
consumers (worker.sh, triage.sh, gate_common.sh) read as the same set through
skill/warmx/scripts/fatal_tokens.sh.

  INCOMPLETE (exit 3, no hard-fail): the run state is in_flight, stopped or
  no_log -- no completion line of the run's engine (a run still in flight, or one
  stopped externally: a wall-clock limit, by hand), or no run log found; the
  RESULT line states which (never PASS, and a missing cpu_time.out of such a
  run is no integrity failure).

Usage: check_outputs.py RUN_DIR [--log PATH] [--manifest PATH]
       (--log names the run log, --manifest the run manifest whose
       outputs.stdout names it; run_state.py's rule otherwise)
Exit:  0 = no hard-fail and complete (advisories allowed); 1 = hard-fail;
       2 = usage/IO (run_state.py not importable among them); 3 = incomplete.
Stdlib only (the postprocess reader filt_record.py it imports reads and sums the
filter record with the standard library); Python 3.6 or later.
"""
import os, re, sys, glob
from collections import Counter

# The run state is one rule, in run_state.py beside this script.  The report and
# the collect job run this checker as `python3 -I`, which leaves the script's
# directory off sys.path, so it is put there first.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
try:
    import run_state as RS
    # the generated fatal-token set, re-exported for the readers of this module
    from run_state import (FATAL_SET_SHA1, FATAL_CI_RE, FATAL_CS_RE,   # noqa: F401
                           FATAL_CX_RE, FATAL_EXCL)
except Exception as _e:                          # noqa: BLE001
    sys.stderr.write("check_outputs: cannot import %s (%s)\n"
                     % (os.path.join(_HERE, "run_state.py"), _e))
    sys.exit(2)

REQUIRED_OUT = ["history.out", "cpu_time.out", "dims.out", "params.out"]
# The one per-record scalar table (issue #291).  Every numeric series a run
# writes per history record is a COLUMN of it, so the NaN/Inf scan is one pass
# over one file and reports the column name rather than a file name.
HISTORY_TABLE = "history.out"
# The column groups whose presence says a producer ran.  hist_table.py is the
# shared reader for the postprocess and gate consumers; this checker keeps its
# own segment reader below because it must run under the bare system python3
# that triage.sh and the collect job invoke, where numpy is absent.
HIST_ION_COL = "W_drag"        # the ion history group (i_ionosphere >= 1)
HIST_ICFL_COL = "icfl_rate"    # the transport-CFL argmax group
HIST_ZMASS_COL = "zmass01"     # the in-band zone-mass group (zoned iono decks)
# At most this many DISTINCT fatal tokens are reported (each with its line
# count): under MPI one termination prints the same token once per rank, and an
# un-deduplicated report buried everything else behind 96 identical lines.
FATAL_TOKENS_MAX = 6
NAN_RE = re.compile(r"\b(nan|-?inf|infinity)\b", re.I)
# one row of a <tag>.vtu.series ledger (vtkx_row_write): the quoted frame name
# and the integer step, in that order, on one line
_SERIES_ROW_RE = re.compile(
    r'"name"\s*:\s*"(?P<name>[^"]*)".*?"nt"\s*:\s*(?P<nt>-?\d+)')
_DEXP = re.compile(r"(\d)[dD]([+-]?\d)")

# param_reader.f's c/k/m magnitude grammar (issue #215): the suffix is taken
# case-insensitively from the last character of the value token and multiplies
# the parsed value -- chain_step.sh writes e.g. `nt_restart 12k` on an
# nt_scale/=1 deck, which a plain int() read silently drops.
_MAG = {"c": 100, "k": 1000, "m": 1000000}


def read_inp_scalars(path, keys):
    """Tiny column-1 keyword -> first-token-value reader for the few ints we need.
    (The full deck parser/schema lives in case-setup; this checker stays dependency-free.)"""
    out = {}
    if not os.path.isfile(path):
        return out
    with open(path) as f:
        for raw in f:
            line = raw.rstrip("\n")
            if not line.strip() or line[:1].isspace() or line.startswith("#"):
                continue
            toks = line.split()
            if len(toks) >= 2 and toks[0] in keys and toks[0] not in out:
                try:
                    t = _DEXP.sub(r"\1e\2", toks[1])
                    mult = 1
                    if t[-1:].lower() in _MAG and t[:-1].strip():
                        mult, t = _MAG[t[-1:].lower()], t[:-1]
                    out[toks[0]] = int(float(t) * mult)
                except ValueError:
                    pass
    return out


def read_params_out(run, keys):
    """{key: number} from the run's own parameter record params.out (one
    ` <label> <value> [DEFAULT]` row per deck key, the EFFECTIVE value whatever
    the deck file was named); {} when the file is absent.  Preferred over the
    deck for the keys that decide how the run is read (the forest's regrid
    settings, the stepping class), since a default the deck left unstated is
    stated there."""
    out = {}
    p = os.path.join(run, "params.out")
    if not os.path.isfile(p):
        return out
    with open(p, errors="replace") as f:
        for raw in f:
            toks = raw.split()
            if len(toks) >= 2 and toks[0] in keys and toks[0] not in out:
                try:
                    out[toks[0]] = float(_DEXP.sub(r"\1e\2", toks[1]))
                except ValueError:
                    pass
    return out


# --- decomposition: the run stage's launch_check.py is the one authority ------
_RUN_SCRIPTS = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "run", "scripts"))


# --- the grid-scale filters' record: the postprocess reader filt_record.py ---
_PP_SCRIPTS = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "postprocess", "scripts"))


def _filt_record():
    """The postprocess reader of the filter record (filt_record.py), or None when the
    module is not importable from this tree."""
    try:
        if _PP_SCRIPTS not in sys.path:
            sys.path.append(_PP_SCRIPTS)
        import filt_record
        return filt_record
    except Exception:
        return None


def _filter_words(f, s):
    """One filter of a version-2, -3 or -4 summary in words (versions 3 and 4: the heat
    returned and the largest net over gross where the books were formed)."""
    if not f["armed_records"]:
        return "off"
    if f["sweeps_max"] == 0:
        return "armed, no step counted"
    out = (f"{f['steps']} steps, at most {f['sweeps_max']} sweep(s) per step, largest "
           f"per-cell dose {f['x_max']:.3g}")
    if f["multi_records"]:
        out += (f", more than one sweep in the intervals of {f['multi_records']} of "
                f"{s['records']} records")
    if f.get("formed"):
        out += (f", books formed on {f['formed']} sweep(s): heat returned "
                f"{f['Q']:.4g} J")
        if f["Q_neg_sweeps"]:
            out += f" (negative part {f['Q_neg']:.4g} J)"
        if f["net_over_gross"] is not None:
            out += f", largest net over gross {f['net_over_gross']:.2g}"
    return out


def check_filter_record(run, inp, adv, ok):
    """The grid-scale filters' record of `run` (module docstring), read through
    filt_record.py: one [OK] line per filter file with its version, records and,
    for versions 2 to 4, each filter's steps, sweeps and largest per-cell dose (versions
    3 and 4 with the heat, the net over gross and the K0 reading where formed); a file
    that cannot be read, a program of the rule that left no filt.dat or a filt.dat
    of its head alone are advisories."""
    FR = _filt_record()
    if FR is None:
        adv.append("the filter record is not read: filt_record.py is not importable "
                   f"from {_PP_SCRIPTS}")
        return
    pv = read_params_out(run, {"i_cleanse", "i_scrub"})
    rule = bool(pv)
    files = FR.run_files(run)
    nsf = inp.get("n_skip_filt")
    if not rule and nsf is not None and nsf >= 1_000_000:
        adv.append(f"filtering effectively OFF under the form of record (its cadence "
                   f"n_skip_filt={nsf}, which issue #903 retired); an empty filt.dat / "
                   "filt_<z>.dat and a convert_filt 'getting frame range' error are "
                   "EXPECTED -- skip the filter check")
    if rule and not any(e["name"] == "filt.dat" for e in files):
        adv.append("no filt.dat: a program of the grid-scale filter rule (issue #903) "
                   "writes one at every history row from its first record")
    for e in files:
        what = ("an earlier leg kept by a restart" if e["leg"] is not None else
                "the per-zone record of the form of record, not continued by the rule"
                if rule and e["zone"] is not None else "")
        name = e["name"] + (f" ({what})" if what else "")
        try:
            s = FR.summary(FR.read(e["path"]))
        except (OSError, ValueError) as x:
            adv.append(f"filter record {name} is not readable: {x} (filt_record.py; a run "
                       "stopped while writing it leaves a torn last record)")
            continue
        if s["version"] == 0:
            continue
        if s["version"] == 1:
            ok.append(f"filter record {name}: version 1 (the filter form of record), "
                      f"{s['records']} record(s) -- decode with convert_filt")
            continue
        if not s["records"]:
            adv.append(f"filter record {name}: version {s['version']} with its head and no "
                       "record (the run wrote no history row)")
            continue
        fl = s["filters"]
        form = {3: "version 3 (the conservative form of issue #948)",
                4: "version 4 (the conservative scrub of issue #970)"}.get(
                    s["version"], "version 2 (the grid-scale filter rule)")
        kb = (s.get("k0") or {}).get("both") or {}
        k0, k0nt = kb.get("record_max"), kb.get("nt_max")
        k0w = ""
        if k0 is not None and (fl["scrub"].get("formed") or fl["cleanse"].get("formed")):
            k0w = (f"; K0 {k0:.2g} of 32 u of the record's gross (the largest record's net "
                   f"z momentum of either filter, nt {k0nt})")
            if k0 > 1.0:
                adv.append(f"filter record {name}: K0 reads {k0:.2g} at nt {k0nt}, above "
                           "its bar of 1: the operator's net change of the z momentum in "
                           "that record exceeds 32 u of its gross (filt_record.k0(); issue "
                           "#970)")
        ok.append(f"filter record {name}: {form}, "
                  f"{s['records']} record(s), nt {s['nt'][0]} to {s['nt'][1]}; cleanse: "
                  f"{_filter_words(fl['cleanse'], s)}; full-field scrub: "
                  f"{_filter_words(fl['scrub'], s)}{k0w}")


def _launch_check():
    """The run stage's decomposition rule (launch_check.py), or None when the
    module is not importable from this tree (the reading then degrades to the
    slab statement below and says so)."""
    try:
        if _RUN_SCRIPTS not in sys.path:
            sys.path.insert(0, _RUN_SCRIPTS)
        import launch_check
        return launch_check
    except Exception:
        return None


def check_decomposition(deck, cores, Nz, ok, adv, forest=False):
    """The launched rank count (dims.out) against the deck's layout regime,
    judged by launch_check.py.  The z slab (Ny = 1, the forest's base slab,
    i_decomp 1) keeps the Nz-divisibility statement, an uneven split being an
    efficiency advisory; on a zoned deck, under the exact ion-band partitioner
    and on the y-z pencil grid no Nz rule holds, and launch_check's own
    statement is reported (its warning as an advisory, its note as OK), as
    it is on the patch forest, whose slab rule binds the base slab alone."""
    lc = _launch_check()
    cls = None
    if lc is not None and os.path.isfile(deck):
        try:
            cls = lc.layout_class(lc.parse_inp(deck))
        except Exception:
            cls = None
    if cls is None or (cls == "slab" and not forest):
        if Nz % cores == 0:
            ok.append(f"decomposition balanced: Nz={Nz} divisible by cores={cores}")
        else:
            adv.append(f"decomposition IMBALANCED: cores={cores} does NOT divide Nz={Nz} "
                       f"-- WARM-X load-imbalances SILENTLY; re-run with a divisor of Nz")
        if cls is None:
            adv.append("decomposition read on the z-slab rule alone: the run "
                       "stage's launch_check.py (the one decomposition rule) "
                       "or the deck is not readable here")
        return
    lines, verdict = lc.check(deck, cores)
    if verdict is not None:
        adv.append(f"decomposition ({cls}, launch_check.py): {verdict.text}")
    else:
        text = " ".join(l.lstrip("#").strip() for l in lines)
        ok.append(f"decomposition ({cls}, launch_check.py): {text}")


def steps_present(prefix, run):
    """The step extensions of files named <prefix>.<ext> in run.

    Both families of the one extension grammar (ckpt_ext, fileop_subs.f)
    are accepted (issue #215): the plain digit field (nt_scale=1, i6.6) and
    the 5-digit + c/k/m magnitude-suffix form (nt_scale = 100/1000/1000000)
    -- the previous digits-only match silently skipped the vel/header
    pairing invariant on every suffixed run."""
    out = set()
    for p in glob.glob(os.path.join(run, prefix + ".*")):
        m = re.match(r"^(?:\d+|\d{5}[ckm])$",
                     os.path.basename(p)[len(prefix) + 1:])
        if m:
            out.add(os.path.basename(p)[len(prefix) + 1:])
    return out


def _plural_list(path, key):
    """Values of a deck plural-array line `<key> v1 v2 ...` (param_reader.f's
    plural-'s' branch), [] when the line is absent."""
    out = []
    if not os.path.isfile(path):
        return out
    with open(path) as f:
        for raw in f:
            toks = raw.split()
            if not toks or toks[0].lower() != key:
                continue
            for t in toks[1:]:
                try:
                    out.append(int(float(_DEXP.sub(r"\1e\2", t))))
                except ValueError:
                    break
            break
    return out


def k_interface_count(path):
    """The deck's INTERFACE count -- the leading run of nonzero k_interface
    entries, exactly the solver's own count (check_inputs.f: an entry after a
    zero is ignored by every consumer and is refused outright).  Reads the
    indexed form k_interface1..k_interface9 and the plural-list form
    `k_interfaces v1 v2 ...`.  0 = a non-zoned deck; the zone count is 1+this."""
    got = read_inp_scalars(path, {"k_interface%d" % i for i in range(1, 10)})
    seq = [got.get("k_interface%d" % i, 0) for i in range(1, 10)]
    if not any(seq):
        seq = _plural_list(path, "k_interfaces")
    n = 0
    for v in seq:
        if v == 0:
            break
        n += 1
    return n


def station_dir1(path):
    """The deck's i_dir_ts(1) -- the entry that ARMS the station stream
    (reg_resolve assigns probes contiguously from 1 and stops at the first zero
    i_dir_ts).  Reads the indexed form i_dir_ts1 and, when that is absent or
    zero, the plural-list form `i_dir_tss v1 v2 ...`: param_reader.f accepts
    BOTH spellings for every array label, so a deck written as `i_dir_tss 3 3`
    arms the stream in the solver exactly as `i_dir_ts1 3` does (the same
    both-forms rule k_interface_count applies to k_interface).  0 = unarmed."""
    v = read_inp_scalars(path, {"i_dir_ts1"}).get("i_dir_ts1", 0)
    if v == 0:
        lst = _plural_list(path, "i_dir_tss")
        if lst:
            v = lst[0]
    return v


# --- the checkpoint container (checkpoint_io.f) --------------------------
# One frame = the pair header.<ext> (ASCII) + vel.<ext> (the pure binary
# payload), for EVERY run class: single zone, zoned, patch AMR, with or without
# the ionosphere.  The header is written LAST, after the payload is closed and
# every rank's MPI-IO verdict is clean, so "header.<ext> exists" is the commit
# condition of the frame and a vel.<ext> without its header is an incomplete
# one.  The header carries the parameter label rows first (the parser reads
# them exactly as it reads params.out), then '#'-prefixed structured rows the
# parameter parser skips:
#
#   #ckpt <version> <engine 1=zones 2=patches> <Nx> <Ny> <Nz> <nt>
#   #bits time <16 hex digits of the IEEE binary64 pattern of time>
#   #tbl  <tid> <engine> <nblk> <lmax> <idx1> <idx2> <idx3>
#   #blk  <tid> <gid> <level> <ncell1..3> <org1..3> <ext1..3> <na> <a1..a_na>
#   #sec  <isec> <name> <tid> <nfld> <g1> <g2> <g3> <xcol> <digest> <off0>
#         <nbytes>
#   #fld  <isec> <slot> <name>
#   #rec  <isec> <gid> <state> <kfirst> <klast> <off> <nbytes>
#   #blkdyn <gid> <label> <value>      #<engine rows, e.g. #ion ...>
#   #end  <nsec> <payload_bytes>
#
# Every byte offset of the payload is in the header, so the frame's whole
# integrity check is arithmetic on those rows against ONE stat() of vel.<ext>:
# the writer sizes the payload exactly, the sections tile it in #sec order
# without gap or overlap, and each block record lies inside its section.  A
# record's state 0 means the block is outside the section's scope (a zone wholly
# below the ion band, say) and is NOT a cold start -- a cold start shows as the
# block's or the section's absence.
# The #sec row's off0/nbytes are read as its LAST TWO tokens so a column added
# in the middle of that row cannot silently shift them.
#
# The container format is VERSION 2 and the grammar of the structured rows is
# version-specific, so a #ckpt row naming any other version is refused BY
# VERSION here rather than misread row by row -- the same refusal every reader
# of a container makes (the solver on restart, vel2slice).  A version-1
# container, written before the attribute vector and the digest and never
# released, is regenerated from the run.
#
# The #blk row ends with an attribute VECTOR (issue #293): the count <na>
# followed by that many integers.  The count is read FROM THE ROW and never
# assumed -- it is 4 today (the patch engine's amr_nquiet streak in slot 1 and
# the amr_cf_ramp countdown in slot 3, slots 2 and 4 unassigned; all zero on
# the zone engine), which is what lets a restart inside a ramp window continue
# that window exactly.
#
# The #sec row's <digest> (issue #294) is the section's payload digest: a
# position-keyed fold of its words in GF(2^61-1), layout-invariant by
# construction, so it is a residue and never negative.  Any single changed word
# changes it; an exchanged pair of words survives only under one linear
# relation between the two words' half-word differences (probability 2^-61).
# Recomputing it means
# reading the payload -- which every reader of a container already does, refusing
# a section that "does not match the digest its header committed" -- so this
# header-arithmetic checker validates the COLUMN (a non-negative integer) and
# leaves the fold itself to the readers.

CKPT_VERSION = 2                  # checkpoint_io.f: CK_VERSION


class CkptSection(object):
    """One #sec row with its #fld and #rec rows."""

    def __init__(self, isec, name, tid, nfld, g, xcol, digest, off0, nbytes):
        self.isec, self.name, self.tid, self.nfld = isec, name, tid, nfld
        self.g, self.xcol, self.digest = g, xcol, digest
        self.off0, self.nbytes = off0, nbytes
        self.fields = {}          # slot -> field name
        self.recs = {}            # gid -> (state, kfirst, klast, off, nbytes)


class CkptHeader(object):
    """A parsed header.<ext>: the label rows as a dict, the structured rows as
    tables, and `errors` -- one LOCATED complaint per row that could not be
    read.  Nothing here raises on a malformed file; the caller reports, because
    a bare traceback out of a mechanical checker is the issue #203 class."""

    def __init__(self, path):
        self.path = path
        self.name = os.path.basename(path)
        self.params, self.rows, self.errors = {}, [], []
        self.version = self.engine = self.nt = self.dims = self.bits = None
        self.tables, self.sections, self.blkdyn, self.end = {}, {}, [], None
        self.version_bad = False
        self._by_isec = {}
        with open(path, errors="replace") as fh:
            for lineno, raw in enumerate(fh, 1):
                self._row(raw, lineno)

    def _row(self, raw, lineno):
        s = raw.strip()
        if not s or self.version_bad:
            return                # a grammar this parser does not implement
        t = s.split()
        if s[0] != "#":
            if len(t) >= 2:
                try:
                    self.params[t[0]] = float(_DEXP.sub(r"\1e\2", t[1]))
                except ValueError:
                    pass
            return
        key = t[0]
        try:
            if key == "#ckpt":
                self.version, self.engine = int(t[1]), int(t[2])
                self.dims = tuple(int(x) for x in t[3:6])
                self.nt = int(t[6])
                self.version_bad = (self.version != CKPT_VERSION)
            elif key == "#bits" and len(t) > 2 and t[1] == "time":
                self.bits = t[2]
            elif key == "#tbl":
                self.tables[int(t[1])] = {
                    "engine": int(t[2]), "nblk": int(t[3]), "lmax": int(t[4]),
                    "idx": tuple(int(x) for x in t[5:8]), "blocks": {}}
            elif key == "#blk":
                v = [int(x) for x in t[2:13]]
                na = int(t[13])                 # the count is read, not assumed
                attr = [int(x) for x in t[14:14 + na]]
                if len(v) != 11 or na < 0 or len(attr) != na:
                    raise ValueError("short #blk row")
                self.tables[int(t[1])]["blocks"][v[0]] = {
                    "gid": v[0], "level": v[1], "ncell": tuple(v[2:5]),
                    "org": tuple(v[5:8]), "ext": tuple(v[8:11]),
                    "attr": tuple(attr)}
            elif key == "#sec":
                digest = int(t[9])
                if digest < 0:          # complain, but keep the row: the
                    self.errors.append(  # payload map is still checkable
                        "%s line %d: #sec row of section '%s' carries the "
                        "digest %d -- the payload digest is a residue in "
                        "GF(2^61-1) and is never negative (a torn or "
                        "hand-edited header row)"
                        % (self.name, lineno, t[2], digest))
                sec = CkptSection(int(t[1]), t[2], int(t[3]), int(t[4]),
                                  tuple(int(x) for x in t[5:8]), int(t[8]),
                                  digest, int(t[-2]), int(t[-1]))
                self._by_isec[sec.isec] = sec
                self.sections[sec.name] = sec
            elif key == "#fld":
                self._by_isec[int(t[1])].fields[int(t[2])] = t[3]
            elif key == "#rec":
                v = [int(x) for x in t[3:8]]
                if len(v) != 5:
                    raise ValueError("short #rec row")
                self._by_isec[int(t[1])].recs[int(t[2])] = tuple(v)
            elif key == "#blkdyn":
                self.blkdyn.append((int(t[1]), t[2], float(t[3])))
            elif key == "#end":
                self.end = (int(t[1]), int(t[2]))
            else:
                self.rows.append(s)
        except (IndexError, ValueError, KeyError):
            self.errors.append("%s line %d: unreadable %s row (%s)"
                               % (self.name, lineno, key, s[:72]))

    def is_container(self):
        """A legacy single-zone header reuses these two FILE NAMES but carries
        no structured rows, so the pair alone never proves a container."""
        return self.end is not None and self.version is not None

    def section_list(self):
        return sorted(self.sections.values(), key=lambda s: s.isec)


def ckpt_layout_errors(h):
    """Located complaints about the payload map of one parsed header: the
    sections must tile [0, payload) in #sec order, each section's records must
    tile the section in gid order, and every block of a section's table must
    have a record."""
    out = []
    payload = h.end[1]
    pos = 0
    for sec in h.section_list():
        if sec.off0 != pos:
            out.append("section '%s' starts at payload byte %d, but the "
                       "sections before it end at %d (the payload is the "
                       "sections in #sec order, without gap or overlap)"
                       % (sec.name, sec.off0, pos))
        tbl = h.tables.get(sec.tid)
        if tbl is None:
            out.append("section '%s' is scoped to block table %d, which has "
                       "no #tbl row" % (sec.name, sec.tid))
        elif set(sec.recs) != set(tbl["blocks"]):
            out.append("section '%s' has %d #rec row(s) against the %d block(s) "
                       "of table %d (every block carries a record; state 0 means "
                       "out of scope, not absent)"
                       % (sec.name, len(sec.recs), len(tbl["blocks"]), sec.tid))
        rpos, tot = sec.off0, 0
        for gid in sorted(sec.recs):
            state, _kf, _kl, off, nb = sec.recs[gid]
            if off != rpos:
                out.append("section '%s' record gid %d starts at payload byte "
                           "%d against the running record offset %d"
                           % (sec.name, gid, off, rpos))
            if nb < 0 or off + nb > payload:
                out.append("section '%s' record gid %d spans payload bytes "
                           "%d..%d, outside the %d-byte payload"
                           % (sec.name, gid, off, off + nb, payload))
            if state == 0 and nb != 0:
                out.append("section '%s' record gid %d is out of scope "
                           "(state 0) but claims %d byte(s)"
                           % (sec.name, gid, nb))
            rpos, tot = off + nb, tot + nb
        if tot != sec.nbytes:
            out.append("section '%s' records total %d byte(s) against the %d "
                       "its #sec row declares" % (sec.name, tot, sec.nbytes))
        pos = sec.off0 + sec.nbytes
    if pos != payload:
        out.append("the sections end at payload byte %d against the %d bytes "
                   "#end declares" % (pos, payload))
    return out


def ckpt_frames(run):
    """[(ext, CkptHeader)] for every header.<ext> on disk, in step order.

    Sorted by the header's own nt when it has one (the c/k/m extension family
    does not sort lexically against the plain one), else by the extension."""
    out = []
    for s in steps_present("header", run):
        out.append((s, CkptHeader(os.path.join(run, "header." + s))))
    return sorted(out, key=lambda p: (p[1].nt if p[1].nt is not None else -1,
                                      p[0]))


# --- history.out (history_io.f, issue #291) ------------------------------
# One step-indexed table of every per-record scalar diagnostic.  The file is a
# sequence of SEGMENTS -- a '#' header row naming the columns, then its data
# rows -- because a restart leg whose registered column set differs from the
# last header already in the file writes a new header.  Any producer a leg
# arms or disarms does it: a zone added by i_restart 2 on a coupled deck (adds
# the zmass columns), the seam budget armed on a later leg (i_seam_budget
# 0 -> 1), the neutral budget armed by i_nbudget.  A column is therefore read
# against the header that governs its own rows and never by a fixed position,
# which is also what keeps this checker correct on a file whose segments
# differ.  A '#' row that does not begin `nt time` is a plain comment, not a
# header -- read_history below applies exactly that signature.


def read_history(path):
    """[(columns, [row_tokens, ...]), ...] for history.out, [] when absent.

    A row whose token count disagrees with its header is kept as read: the
    caller reports the disagreement instead of raising, because a bare
    traceback out of a mechanical checker is the issue #203 class."""
    if not os.path.isfile(path):
        return []
    segs, cols, rows = [], None, []
    with open(path, errors="replace") as f:
        for raw in f:
            s = raw.strip()
            if not s:
                continue
            if s.startswith("#"):
                names = s[1:].split()
                if len(names) >= 2 and names[0] == "nt" and names[1] == "time":
                    if cols is not None:
                        segs.append((cols, rows))
                    cols, rows = names, []
                continue
            if cols is not None:
                rows.append(s.split())
    if cols is not None:
        segs.append((cols, rows))
    return segs


def hist_has(segs, name):
    return any(name in cols for cols, _ in segs)


def hist_values(segs, name):
    """Every value of one column over the whole file, as floats, skipping the
    rows of a segment that does not carry it and any token that is not a
    number (a NaN token is reported by hist_nonfinite, not here)."""
    out = []
    for cols, rows in segs:
        if name not in cols:
            continue
        j = cols.index(name)
        for r in rows:
            if j < len(r):
                try:
                    out.append(float(_DEXP.sub(r"\1e\2", r[j])))
                except ValueError:
                    pass
    return out


def hist_last_row(segs):
    """The final data row as {name: token}, {} when the table has no row."""
    for cols, rows in reversed(segs):
        if rows:
            return dict(zip(cols, rows[-1]))
    return {}


def hist_nonfinite(segs):
    """[(column, nt), ...] for every NaN/Inf value in the table, in file order.

    Named per COLUMN so the verdict says which diagnostic went invalid; a row
    wider or narrower than its header contributes its extra tokens under the
    name '<beyond the header>' rather than being skipped."""
    bad = []
    for cols, rows in segs:
        for r in rows:
            nt = r[0] if r else "?"
            for i, tok in enumerate(r):
                if NAN_RE.search(tok):
                    bad.append((cols[i] if i < len(cols)
                                else "<beyond the header>", nt))
    return bad


def hist_row_width_errors(segs):
    """Located complaints about rows whose token count is not the header's."""
    out = []
    for cols, rows in segs:
        for r in rows:
            if len(r) != len(cols):
                out.append("history.out row at nt=%s has %d token(s) against "
                           "the %d column(s) its header names (a torn row, or "
                           "adjacent values that ran together)"
                           % (r[0] if r else "?", len(r), len(cols)))
                break            # one complaint per segment is enough
    return out


def series_rows(path):
    """[(nt, filename), ...] of a <tag>.vtu.series frame ledger.

    The ledger is ParaView's own JSON series format (vtk_xml.f), one object
    per line:

        { "name" : "slc_xz01_n0000100.vtu", "time" : <17 digits>, "nt" : 100 }

    Read line by line rather than through a JSON parse on purpose: a ledger torn
    by a termination in the middle of its rewrite is not a valid document as a
    whole, and the rows that ARE complete still have to be reported so the
    stream's state is visible instead of being replaced by a parse error."""
    rows = []
    with open(path, errors="replace") as f:
        for raw in f:
            m = _SERIES_ROW_RE.search(raw)
            if m:
                rows.append((int(m.group("nt")), m.group("name")))
    return rows


def _series_is_json_ledger(path):
    """True when the file carries the ParaView series version key.  A ledger
    whose rows parse but whose envelope is gone is a torn document, not an
    empty stream, and the two must not report the same way."""
    with open(path, errors="replace") as f:
        return "file-series-version" in f.read(4096)


def _check_series(run, series_path, frame_glob, pvd_path, hard, adv, ok,
                  tag, what):
    """The rules shared by every ledger-backed product stream (the slices, the
    subvolume box and the whole-domain product): the ledger is a JSON series,
    it has data rows, its nt column is strictly increasing, every referenced
    file exists, the on-disk product count agrees with the row count, and the
    .pvd collection has one DataSet per row.

    The product-count rule is DIRECTIONAL.  vtkx_series_append (vtk_xml.f)
    prunes ledger rows with nt >= the appended nt when a continuation leg
    rewinds, but nothing ever deletes the superseded frame FILES -- so a leg
    shorter than the one it rewinds into legitimately leaves orphan frames on
    disk.  MORE files than rows is therefore an advisory naming that class;
    FEWER files than rows means a product the ledger promises is absent and
    stays a hard-fail.

    Returns the parsed [(nt, filename), ...]."""
    base = os.path.basename(series_path)
    if not _series_is_json_ledger(series_path):
        hard.append(f"{what} {tag}: {base} carries no \"file-series-version\" "
                    "key -- it is not a ParaView JSON series ledger (a torn "
                    "rewrite, or a file from a different producer)")
        return []
    rows = series_rows(series_path)
    if not rows:
        hard.append(f"{what} {tag}: {base} has no data rows")
        return []
    nts = [r[0] for r in rows]
    if any(b <= a for a, b in zip(nts, nts[1:])):
        hard.append(f"{what} {tag}: nt not strictly increasing in the ledger ({nts})")
    missing = [fn for _, fn in rows
               if not os.path.isfile(os.path.join(run, fn))]
    if missing:
        hard.append(f"{what} {tag}: ledger references {len(missing)} missing "
                    f"file(s): {', '.join(missing[:4])}{'...' if len(missing) > 4 else ''}")
    on_disk = set(glob.glob(os.path.join(run, frame_glob)))
    n_disk, n_rows = len(on_disk), len(rows)
    if n_disk < n_rows:
        hard.append(f"{what} {tag}: {n_rows} ledger rows but only {n_disk} "
                    f"{frame_glob} file(s) on disk -- a promised frame product "
                    "is absent")
    elif n_disk > n_rows:
        adv.append(f"{what} {tag}: {n_disk} {frame_glob} file(s) on disk against "
                   f"{n_rows} ledger rows -- {n_disk - n_rows} orphan frame(s); "
                   "EXPECTED after a restart rewind (the ledger prunes the rows "
                   "it rewrites, the superseded frame files are never deleted)")
    else:
        ok.append(f"{what} {tag}: {n_rows} frames, ledger/disk counts agree")
    if pvd_path:
        if os.path.isfile(pvd_path):
            n_ds = len(re.findall(r"<DataSet\b", open(pvd_path, errors="replace").read()))
            if n_ds != n_rows:
                hard.append(f"{what} {tag}: {os.path.basename(pvd_path)} has {n_ds} "
                            f"DataSet(s) but the ledger has {n_rows} rows")
            else:
                ok.append(f"{what} {tag}: .pvd DataSet count matches the ledger ({n_ds})")
        else:
            adv.append(f"{what} {tag}: no {os.path.basename(pvd_path)} "
                       "(ParaView collection) written")
    return rows


_BOX_TAG_RE = re.compile(r"^sub[0-9][0-9]$")


def _product_what(tag):
    if _BOX_TAG_RE.match(tag):
        return "region box stream"
    if tag == "slc_vol":
        return "whole-domain product"
    return "slice stream"


def check_product_streams(run, inp, hard, adv, ok):
    """Validate the VTK block-mosaic products (block_vtk.f): one
    <tag>_n<step>.vtu per product per frame, with a <tag>.vtu.series JSON ledger
    and a <tag>.pvd collection rebuilt from it.  Tags are the resolved product
    names -- slc_xy01 / slc_xz01 / slc_yz01 ... for the slices, `sub` for the
    subvolume box, `slc_vol` for the whole-domain product (i_slc_vol 1).  Zones
    and patches render through the same code, so there is one product family for
    every mesh class and nothing here branches on i_amr.

    Text/filename-level only -- NO pyvista (this script is stdlib-only); the
    mosaic's own contents are read by the postprocess stage's reader."""
    tags = []
    for sp in sorted(glob.glob(os.path.join(run, "*.vtu.series"))):
        tag = os.path.basename(sp)[:-len(".vtu.series")]
        tags.append(tag)
        _check_series(run, sp, f"{tag}_n*.vtu",
                      os.path.join(run, f"{tag}.pvd"),
                      hard, adv, ok, tag, _product_what(tag))
    # armed-but-absent: reported per product family, never a failure (the
    # cadence may simply not have fired before the run stopped)
    big = 10 ** 9
    slc_armed = (inp.get("n_skip_slc", big) <= inp.get("n_steps", 0)
                 or inp.get("t_skip_slc", big) < big)
    if slc_armed and not any(t.startswith("slc_") and t != "slc_vol"
                             for t in tags):
        adv.append("the deck arms the slice stream (n_skip_slc/t_skip_slc) but "
                   "no slc_<tag>.vtu.series ledger exists -- no slice frame was "
                   "written (no slc_xy_z/slc_xz_y/slc_yz_x plane requested, the "
                   "cadence never fired, or the run stopped before the first "
                   "frame)")
    if inp.get("i_slc_vol", 0) == 1 and "slc_vol" not in tags:
        adv.append("the deck sets i_slc_vol=1 but no slc_vol.vtu.series ledger "
                   "exists -- the whole-domain product was never written")
    box_armed = (inp.get("n_skip_s", big) <= inp.get("n_steps", 0)
                 or inp.get("t_skip_s", big) < big)
    if box_armed and not any(_BOX_TAG_RE.match(t) for t in tags):
        adv.append("the deck arms the subvolume box stream (n_skip_s/t_skip_s) "
                   "but no sub<NN>.vtu.series ledger exists -- no box frame was "
                   "written (no box request given, the cadence never fired, or "
                   "the run stopped before the first frame)")


# --- region streams (region_output.f, issues #192/#197) ------------------
# Header lines of time_ser<n>.out, written by reg_ts_header/reg_ts_geom.
_TS_PROBE_RE = re.compile(r"^#\s*WARM-X station time series:\s*probe\s*(\d+)")
_TS_BOX_RE = re.compile(r"^#\s*resolved index box \(i j k lo/hi\):\s*"
                        r"(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s*$")
_TS_SCALE_RE = re.compile(r"^#\s*i_sub_scale\s*=\s*(-?\d+)\s+cells per row\s*=\s*(\d+)")
_TS_ZONE_RE = re.compile(r"^#\s*owning zone\s*=\s*(\d+)")
_TS_UNIT_RE = re.compile(r"\[[^\]]*\]")


def _check_station_stream(run, inp, hard, adv, ok):
    """The registry-hosted station stream time_ser<n>.out (n = 1..9): the probe
    sequence, the '#' header block, the per-row token width, and nt
    monotonicity over the file.  Files are streamed line by line -- a long
    probe history is read once, never slurped."""
    paths = {}
    for p in glob.glob(os.path.join(run, "time_ser[1-9].out")):
        m = re.match(r"^time_ser([1-9])\.out$", os.path.basename(p))
        if m:
            paths[int(m.group(1))] = p
    armed = (inp.get("i_dir_ts1", 0) != 0
             and (inp.get("n_skip_t", 10 ** 9) <= inp.get("n_steps", 0)
                  or inp.get("t_skip_t", 10 ** 9) < 10 ** 9))
    if not paths:
        if armed and inp.get("i_amr", 0) == 0:
            adv.append("the deck arms the station stream (i_dir_ts1/i_dir_tss != 0 "
                       "with n_skip_t/t_skip_t) but no time_ser<n>.out exists -- no probe "
                       "row was written (cadence never fired, or the run stopped "
                       "before the first frame)")
        return
    idx = sorted(paths)
    gaps = [n for n in range(1, idx[-1] + 1) if n not in paths]
    if gaps:
        hard.append(f"region station stream: time_ser{idx[-1]}.out exists but probe "
                    f"index(es) {gaps} have no file -- reg_resolve assigns probes "
                    "CONTIGUOUSLY from 1 (it stops at the first zero i_dir_ts), so a "
                    "gap means a probe file was lost")
    for n in idx:
        _check_station_file(paths[n], n, hard, adv, ok)


def _box_cells(m):
    """Cells per row implied by a '# resolved index box (i j k lo/hi)' match:
    the product of the three index extents, exactly region_ts_write's own
    ncel = (i_hi-i_lo+1)*(j_hi-j_lo+1)*(k_hi-k_lo+1)."""
    g = [int(x) for x in m.groups()]
    return ((g[1] - g[0] + 1) * (g[3] - g[2] + 1) * (g[5] - g[4] + 1))


def _check_station_file(path, n, hard, adv, ok):
    """One time_ser<n>.out.  The row width is FIXED FOR THE FILE: each probe
    opens through hist_open, which writes the '#' header block only into an
    empty file and, on a restart leg, prunes the rows beyond the restored step
    and appends -- so a leg boundary is a plain continued row sequence with a
    strictly increasing nt and no marker row of any kind (issue #289).  The
    header's own resolve therefore governs every row of the file: its index box
    and its 'cells per row' line give the width, and a row of a different width
    is a hard failure.  The probe keys are restart-changeable in principle
    (fix=F for pos_ts, i_dir_ts, i_sub_scale), so a leg that re-resolved the
    probe geometry is exactly what that failure names."""
    base = os.path.basename(path)
    n_fields = n_units = n_cells = hdr_cells = box_cells = None
    saw_box = saw_zone = saw_width = False
    nrow = nbad = 0
    last_nt = None

    def set_cells(v):
        nonlocal n_cells, saw_width
        n_cells = v
        if v is not None:
            saw_width = True

    with open(path, errors="replace") as f:
        for lineno, raw in enumerate(f, 1):
            s = raw.rstrip("\n")
            if not s.strip():
                continue
            if s.lstrip().startswith("#"):
                m = _TS_PROBE_RE.match(s)
                if m:
                    if int(m.group(1)) != n:
                        hard.append(f"region station stream: {base} header names probe "
                                    f"{m.group(1)} but the filename is probe {n} "
                                    "(a renamed or mis-staged probe file)")
                    continue
                m = _TS_BOX_RE.match(s)
                if m:
                    if saw_box:
                        continue   # the header block is written once, so its
                    c = _box_cells(m)     # own box governs the whole file
                    box_cells = c         # (cross-checked against the
                    saw_box = True        # 'cells per row' line below)
                    if c <= 0:
                        hard.append(f"region station stream: {base} line {lineno}: "
                                    "'# resolved index box' has a non-positive extent "
                                    f"({' '.join(m.groups())}) -- a torn or "
                                    "hand-edited geometry line")
                    else:
                        set_cells(c)
                    continue
                m = _TS_SCALE_RE.match(s)
                if m:
                    if hdr_cells is not None:
                        continue
                    hdr_cells = int(m.group(2))
                    if box_cells is not None and box_cells != hdr_cells:
                        adv.append(f"region station stream: {base}: the header's index "
                                   f"box implies {box_cells} cell(s) per row but the "
                                   f"'cells per row' line says {hdr_cells} -- the two "
                                   "are the same arithmetic in reg_ts_header, so a "
                                   "mismatch means a torn or hand-edited header (the "
                                   "'cells per row' value is used)")
                    set_cells(hdr_cells); continue
                if _TS_ZONE_RE.match(s):
                    saw_zone = True; continue
                if s.lstrip().startswith("# fields:"):
                    n_fields = len(s.split(":", 1)[1].split()); continue
                if s.lstrip().startswith("# units:"):
                    n_units = len(_TS_UNIT_RE.findall(s.split(":", 1)[1])); continue
                continue
            toks = s.split()
            nrow += 1
            if NAN_RE.search(s):
                hard.append(f"region station stream: NaN/Inf in {base} line {lineno} "
                            "-- the probed state went numerically invalid")
                break
            if n_cells is not None and n_fields is not None:
                want = 2 + n_cells * n_fields
                if len(toks) != want and nbad == 0:
                    nbad = 1
                    hard.append(f"region station stream: {base} line {lineno} has "
                                f"{len(toks)} token(s), expected 2 + cells*fields = "
                                f"2 + {n_cells}*{n_fields} = {want} (a torn row, "
                                "adjacent e18.10 values that ran together, or a "
                                "restart leg that RE-RESOLVED the probe geometry "
                                "-- the probe keys are restart-changeable, but the "
                                "header block is written once, so the row width is "
                                "fixed for the file and a leg of another width is "
                                "unreadable against it)")
            try:
                nt = int(float(_DEXP.sub(r"\1e\2", toks[0])))
            except (IndexError, ValueError):
                continue
            if last_nt is not None and nt <= last_nt:
                hard.append(f"region station stream: {base} line {lineno} has nt={nt} "
                            f"after nt={last_nt} (nt increases strictly over the "
                            "file: a restart leg prunes the rows beyond the "
                            "restored step before it appends, so it continues the "
                            "row sequence rather than repeating it)")
                break
            last_nt = nt
    if n_fields is None or not saw_width:
        hard.append(f"region station stream: {base} is missing the '# fields:' and/or "
                    "'# i_sub_scale = ... cells per row =' header line -- the row "
                    "width cannot be checked (a truncated or hand-edited header)")
        return
    if n_units is not None and n_units != n_fields:
        hard.append(f"region station stream: {base} header lists {n_fields} field(s) "
                    f"but {n_units} unit group(s) -- the two are built from the same "
                    "field arithmetic, so a mismatch means a torn or hand-edited header")
    if not saw_box:
        adv.append(f"region station stream: {base} carries no '# resolved index box' "
                   "line (pre-issue-#192 file, or a truncated header)")
    if nrow == 0:
        adv.append(f"region station stream: {base} has a header but no data row "
                   "(the station cadence never fired)")
    else:
        ok.append(f"region station stream: {base}, {nrow} row(s) of "
                  f"2 + {n_cells}*{n_fields} value(s)"
                  + (", owning-zone line present (zoned deck)" if saw_zone else ""))


def check_region_streams(run, inp, hard, adv, ok):
    """Validate the registry-hosted region STATION stream (time_ser<n>.out,
    region_output.f).  The registry's other product, the subvolume box, is
    a .vtu block mosaic with a ledger like every other product and is checked
    in check_product_streams."""
    _check_station_stream(run, inp, hard, adv, ok)


def _args(argv):
    """(run_dir, log, manifest) of `RUN_DIR [--log PATH] [--manifest PATH]`, or
    None on a usage error."""
    run, log, mani, rest = None, None, None, list(argv)
    while rest:
        a = rest.pop(0)
        if a in ("--log", "--manifest") and rest:
            if a == "--log":
                log = rest.pop(0)
            else:
                mani = rest.pop(0)
        elif a.startswith("-") or run is not None:
            return None
        else:
            run = a
    return None if run is None else (run, log, mani)


#: the RESULT clause of an incomplete run, per state
INCOMPLETE_LABEL = {"in_flight": "in flight", "stopped": "stopped",
                    "no_log": "no run log"}
ENGINE_NAME = {"slab": "slab or zone engine", "patch": "patch engine"}


def main():
    args = _args(sys.argv[1:])
    if args is None:
        sys.stderr.write(__doc__); return 2
    run, log_arg, mani_arg = args
    if not os.path.isdir(run):
        sys.stderr.write(f"check_outputs: not a directory: {run}\n"); return 2
    if log_arg is not None and not os.path.isfile(log_arg):
        sys.stderr.write(f"check_outputs: no such log: {log_arg}\n"); return 2
    hard, adv, ok = [], [], []
    # the run state, the one rule of run_state.py: the log, the engine, the
    # completion line, the fatal lines and the log's age
    try:
        st = RS.run_state(run, log=log_arg, manifest_path=mani_arg)
    except OSError as e:
        sys.stderr.write(f"check_outputs: the run state is not readable: {e}\n"); return 2
    state, engine = st["state"], st["engine_used"]
    runlog = st["log"]
    logname = os.path.basename(runlog) if runlog else "the run log"

    deck = os.path.join(run, "warmx.inp")
    inp = read_inp_scalars(deck,
                           {"Nx", "Ny", "Nz", "n_steps", "n_skip_v",
                            "amr_patch_cap",
                            # the cadence of the filter form of record, which
                            # issue #903 retired (a deck of a program before it)
                            "n_skip_filt", "i_amr", "i_ionosphere",
                            # the history table's own cadence (history_io.f)
                            "n_skip_h", "t_skip_h",
                            "amr_regrid_int", "amr_max_level",
                            # product streams (block_vtk.f arming predicates)
                            "n_skip_slc", "t_skip_slc", "i_slc_vol",
                            "n_skip_s", "t_skip_s",
                            # region station stream (region_output.f)
                            "n_skip_t", "t_skip_t",
                            "i_dir_ts1", "i_restart", "nt_restart",
                            # the stepping class the step advisory is worded by
                            "i_dycore", "i_cfl", "nrk_max"})
    # i_dir_ts is the one ARRAY label the arming predicates read, so it carries
    # the plural spelling too (`i_dir_tss 3 3`); every other key above is a
    # scalar label, for which param_reader.f has no plural form.
    inp["i_dir_ts1"] = station_dir1(deck)
    Nx, Ny, Nz = inp.get("Nx"), inp.get("Ny"), inp.get("Nz")
    # every engine-dependent integrity rule reads the engine the state is read
    # under: params.out (the value in force), the deck, else the completion line's
    if st["engine"] is None and engine is not None:
        ok.append(f"engine not readable here (no i_amr row in params.out, no deck): "
                  f"read as the {ENGINE_NAME[engine]} from its completion line")
    i_amr = 1 if engine == "patch" else 0
    i_iono = inp.get("i_ionosphere", 0)

    # --- required statistics files present & non-empty ---
    # The patch engine finishes inside amr_setup/amr_main_loop and never reaches
    # the warmx.f epilogue, so it never writes cpu_time.out (by design).  The
    # epilogue writes it on the slab and the zone engine when the run completes,
    # so a stopped or in-flight run lacks it by construction, which is the
    # incomplete verdict below and never an integrity hard-fail.
    i_amr_on = engine == "patch"
    completed = state == "complete"
    # history.out opens at the FIRST record, so a deck whose history cadence
    # never fires inside the run legitimately writes none -- required only when
    # the deck actually arms a record.
    big = 10 ** 9
    hist_armed = (inp.get("n_skip_h", big) <= inp.get("n_steps", 0)
                  or inp.get("t_skip_h", big) < big)
    for fn in REQUIRED_OUT:
        p = os.path.join(run, fn)
        if not os.path.isfile(p):
            if fn == "cpu_time.out" and i_amr_on:
                ok.append("cpu_time.out not written: the patch engine "
                          "(i_amr=1) ends in amr_driver.f amr_main_loop() "
                          "and never reaches the warmx.f epilogue that "
                          "writes it")
                continue
            if fn == "cpu_time.out" and not completed:
                adv.append("cpu_time.out not written: the warmx.f epilogue writes it "
                           "when the run completes, and the run state is "
                           f"{state} (see the RESULT line)")
                continue
            if fn == "history.out" and not hist_armed:
                adv.append("history.out absent and the deck arms no history "
                           "record (n_skip_h > n_steps with no t_skip_h): the "
                           "table opens at the first record, so nothing was "
                           "written")
                continue
            hard.append(f"required output MISSING: {fn} (run terminated before writing it?)")
        elif os.path.getsize(p) == 0:
            hard.append(f"required output EMPTY (0 bytes): {fn} (run terminated mid-write?)")
        else:
            ok.append(f"{fn} present, {os.path.getsize(p)} bytes")

    # --- the run log: the solver-fatal tokens, and an unconfirmed completion ---
    if runlog is not None:
        # One termination prints its token once PER RANK, so the DISTINCT tokens
        # are reported with their line counts (run_state.fatal_token_counts, formed
        # in the state's one pass over the log).
        hits = st["fatal_tokens"]
        for tok, n in hits.most_common(FATAL_TOKENS_MAX):
            hard.append(f"solver-fatal token in {logname}: {tok!r} ({n} line(s))")
        if len(hits) > FATAL_TOKENS_MAX:
            hard.append(f"solver-fatal tokens in {logname}: {len(hits) - FATAL_TOKENS_MAX} "
                        "further distinct token(s) not listed")
        if state == "terminated" and not hits:
            hard.append(f"solver-fatal line in {logname}: {st['fatal_first']!r}")
    if state in ("in_flight", "stopped"):
        want = [tok for tok, _rx, e in RS.COMPLETION_LINES if engine in (None, e)]
        adv.append(f"completion not confirmed: {logname} carries no completion line "
                   + (f"of the {ENGINE_NAME[engine]} ('{want[0]}')" if engine
                      else "('Run time' or 'AMR run complete.'; the engine is not "
                           "readable here)"))

    # --- the one per-record table: rows, widths and NaN/Inf per COLUMN ---
    hist = read_history(os.path.join(run, HISTORY_TABLE))
    nrec = sum(len(rows) for _, rows in hist)
    if hist and nrec == 0:
        adv.append("history.out carries a header but no record (the history "
                   "cadence n_skip_h/t_skip_h never fired)")
    elif nrec:
        cols = len(hist[-1][0])
        seg = (f", {len(hist)} segments (a leg changed the column set)"
               if len(hist) > 1 else "")
        ok.append(f"history.out: {nrec} record(s) over {cols} column(s){seg}")
    for e in hist_row_width_errors(hist):
        hard.append(e)
    bad = hist_nonfinite(hist)
    if bad:
        by_col = Counter(c for c, _ in bad)
        named = ", ".join(f"{c} ({n})" for c, n in by_col.most_common(6))
        hard.append(f"NaN/Inf in history.out: {len(bad)} value(s) over "
                    f"{len(by_col)} column(s) [{named}], first at nt={bad[0][1]} "
                    "-- the run went numerically invalid")

    # --- frame output: the .vtu block-mosaic products (slc_<tag>/sub<NN>/
    #     slc_vol, each with its <tag>.vtu.series ledger and <tag>.pvd) are the frame
    #     output and are checked in check_product_streams below, keyed off the
    #     ledger/disk/pvd cross-counts, no cadence needed. ---

    # --- checkpoint frames: the container pair header.<ext> + vel.<ext> ---
    # The header is the commit record, written after the payload is closed and
    # every rank's MPI-IO verdict is clean, so an unpaired file on either side
    # is an incomplete frame.  Everything else the pair has to satisfy is
    # arithmetic on the header's own #sec/#rec map against the payload size.
    vel_ext, hdr_ext = steps_present("vel", run), steps_present("header", run)
    for s in sorted(vel_ext - hdr_ext):
        hard.append(f"vel.{s} has NO header.{s} -- the header is written LAST "
                    "and is the commit record of a frame, so this payload is an "
                    "INCOMPLETE frame (unusable for restart or vel2slice)")
    for s in sorted(hdr_ext - vel_ext):
        hard.append(f"header.{s} has NO vel.{s} -- the frame's payload is absent")
    frames = []
    for s, h in ckpt_frames(run):
        if s not in vel_ext:
            continue
        for e in h.errors:
            hard.append(f"checkpoint frame {s}: {e}")
        if h.version is not None and h.version != CKPT_VERSION:
            hard.append(f"checkpoint frame {s}: header.{s} declares container "
                        f"version {h.version}, but the container format is "
                        f"version {CKPT_VERSION} -- the structured rows are "
                        "version-specific, so the frame is refused BY VERSION "
                        "rather than misread; every reader of a container (the "
                        "solver on restart, vel2slice) refuses it the same way "
                        "-- regenerate the frame from the run")
            continue
        if not h.is_container():
            hard.append(f"checkpoint frame {s}: header.{s} carries no "
                        "#ckpt/#end row pair, so it is not a checkpoint "
                        "container -- a torn header, or a file written by a "
                        "different producer (a legacy per-zone set is read "
                        "by the program that wrote it)")
            continue
        size = os.path.getsize(os.path.join(run, "vel." + s))
        nsec, payload = h.end
        if payload != size:
            hard.append(f"checkpoint frame {s}: #end promises {payload} payload "
                        f"byte(s) but vel.{s} holds {size} -- a truncated, "
                        "overwritten or foreign payload")
            continue
        if nsec != len(h.sections):
            hard.append(f"checkpoint frame {s}: #end counts {nsec} section(s) "
                        f"against {len(h.sections)} #sec row(s)")
        errs = ckpt_layout_errors(h)
        for e in errs:
            hard.append(f"checkpoint frame {s}: {e}")
        if not errs:
            frames.append((s, h))
    if frames:
        s0, h0 = frames[-1]
        nb0 = h0.tables.get(1, {}).get("nblk", 0)
        # a one-block container on a deck with no zone interface is the slab (the
        # zone engine's container class with one zone), named as such
        eng = {1: "zone engine", 2: "patch engine"}.get(h0.engine, "engine %s" % h0.engine)
        if h0.engine == 1 and nb0 == 1 and k_interface_count(deck) == 0:
            eng = "slab (one block, no zone interface)"
        secs = "/".join("%s(%d fld)" % (sc.name, sc.nfld)
                        for sc in h0.section_list())
        ok.append(f"checkpoint frames: {len(frames)} complete container pair(s) "
                  f"header.<ext>+vel.<ext> at step(s) "
                  f"{', '.join(s for s, _ in frames)}; newest {s0} is the {eng}"
                  f"{'' if eng.startswith('slab') else ' over %d block(s)' % nb0}, "
                  f"sections {secs}, {h0.end[1]} payload byte(s) matching #end")
        # the zone block count against the deck's own k_interface ladder
        n_if = k_interface_count(deck)
        nblk = h0.tables.get(1, {}).get("nblk")
        if h0.engine == 1 and nblk is not None and nblk != n_if + 1:
            adv.append(f"checkpoint frame {s0} carries {nblk} zone block(s) "
                       f"against the deck's {n_if + 1} (k_interface entries + 1) "
                       "-- EXPECTED on an i_restart=2 leg that ADDS zones, a "
                       "staging error otherwise")
    elif not vel_ext and not hdr_ext:
        adv.append("no checkpoint frame (header.<ext> + vel.<ext>) found "
                   "(expected if n_skip_v > n_steps and no end dump, or "
                   "analysis ran before any dump)")

    # --- AMR (i_amr=1): regrid telemetry + the frame engine ---
    if i_amr == 1:
        # amr_track.out is opened inside amr_setup ONLY when the forest actually
        # regrids -- amr_driver.f gates it on amr_regrid_int>0 AND amr_max_level>0
        # (defaults 8 / 2 per set_labels.f); a static forest writes none, so require
        # it only under that same condition (else its absence is expected).  Since
        # issue #462 the stream opens after the arm of the ion group, so a run that
        # stopped at or before that arm has none either.
        po = read_params_out(run, {"amr_regrid_int", "amr_max_level"})
        regrid_int = int(po.get("amr_regrid_int",
                                inp.get("amr_regrid_int", 8)))
        max_level = int(po.get("amr_max_level",
                               inp.get("amr_max_level", 2)))
        trk = os.path.join(run, "amr_track.out")
        if regrid_int > 0 and max_level > 0:
            if not os.path.isfile(trk):
                hard.append("i_amr=1 regridding forest but amr_track.out MISSING "
                            "(regrid telemetry; the run stopped before the stream "
                            "opened: before or inside amr_setup, at or before the "
                            "ion-group arm -- see the log's ERROR line)")
            elif os.path.getsize(trk) == 0:
                hard.append("amr_track.out EMPTY (0 bytes) -- regrid telemetry never written")
            else:
                ok.append(f"amr_track.out present, {os.path.getsize(trk)} bytes "
                          "(regrid telemetry)")
                t_ok, t_adv = RS.track_reading(trk, RS.patch_cap_of(run))
                ok.extend(t_ok)
                adv.extend(t_adv)
        else:
            adv.append(f"amr_track.out not required (static forest: "
                       f"amr_regrid_int={regrid_int}, amr_max_level={max_level})")
        # a forest writes patch-engine frames; a zone-engine frame in an AMR run
        # directory is a staged source the forest would carve from, not its own
        carved = [s for s, h in frames if h.engine != 2]
        if carved:
            adv.append(f"i_amr=1 but {len(carved)} frame(s) carry a non-patch "
                       f"#ckpt engine at step(s) {', '.join(carved[:4])} -- a "
                       "single-block source the forest carves from rather than a "
                       "frame the forest wrote")
        elif frames:
            ok.append(f"i_amr=1: {len(frames)} frame(s) on the patch engine "
                      "(bit-exact native restart)")

    # --- ionosphere (i_ionosphere>=1): the ion section + the ion columns ---
    # The ion state is a SECTION of the frame, not a sidecar file pair: a frame
    # without an ion state section cannot restart the ion state, and a block whose
    # record carries state 0 is outside the section's scope (a zone wholly below
    # the band window) rather than a cold start.  The state rides the base-grid
    # section `ion`, or, with the ion plasma on the forest leaves (every
    # forest ion deck, issues #460, #601), the patch section `ionleaf` (a
    # state-0 record is a leaf outside the ion set) beside the slab potential
    # `ionphi`, without which the restart reader refuses the frame; a deck
    # off the forest refuses an `ionleaf` frame, and a forest deck enters its
    # leaves from a frame's base-grid `ion` section.
    if i_iono >= 1:
        no_ion = [s for s, h in frames
                  if "ion" not in h.sections and "ionleaf" not in h.sections]
        with_ion = [(s, h) for s, h in frames if "ion" in h.sections]
        with_leaf = [(s, h) for s, h in frames
                     if "ion" not in h.sections and "ionleaf" in h.sections]
        if with_ion:
            s1, h1 = with_ion[-1]
            sec = h1.sections["ion"]
            live = sum(1 for r in sec.recs.values() if r[0] == 1)
            ok.append(f"ion state present: {len(with_ion)} frame(s) carry an "
                      f"`ion` section; newest {s1} has {sec.nfld} field(s) over "
                      f"{live} of {len(sec.recs)} block(s) in scope "
                      f"(a state-0 record is a block outside the band window, "
                      "not a cold start)")
        if with_leaf:
            s1, h1 = with_leaf[-1]
            sec = h1.sections["ionleaf"]
            live = sum(1 for r in sec.recs.values() if r[0] == 1)
            ok.append(f"forest-resident ion state present: {len(with_leaf)} "
                      f"frame(s) carry the leaf section `ionleaf`; newest {s1} "
                      f"has {sec.nfld} field(s) over {live} of {len(sec.recs)} "
                      "leaves in the ion set (a state-0 record is a leaf "
                      "outside the ion set, not a cold start)")
            nophi = [s for s, h in with_leaf if "ionphi" not in h.sections]
            if nophi:
                hard.append(f"{len(nophi)} frame(s) carry `ionleaf` without the "
                            "potential section `ionphi` at step(s) "
                            f"{', '.join(nophi[:4])} -- the restart reader "
                            "refuses such a frame")
            if i_amr != 1:
                adv.append(f"{len(with_leaf)} frame(s) carry the forest-resident "
                           "ion plasma (section `ionleaf`) but the deck is not a "
                           "forest deck (i_amr 1) -- a restart of this deck from "
                           "them is refused; restart on the forest")
        if with_ion and i_amr == 1:
            adv.append(f"{len(with_ion)} frame(s) of this forest ion deck carry "
                       "the base-grid `ion` section (a frame of the slab or of a "
                       "program before the forest-resident plasma became the "
                       "forest's one ion path) -- a restart from them enters "
                       "the leaves (the entry, not a continuation)")
        if no_ion:
            adv.append(f"{len(no_ion)} of {len(frames)} checkpoint frame(s) carry "
                       "NO `ion` section -- the ion state cannot be restarted "
                       f"from step(s) {', '.join(no_ion[:4])}")

        # The ion history is a COLUMN GROUP of history.out (issue #291), so
        # its presence is a column test.  The whole table's NaN/Inf scan above
        # already covers these columns and names the offending one.
        if hist and not hist_has(hist, HIST_ION_COL):
            hard.append("i_ionosphere>=1 run but history.out carries no ion "
                        f"column group ({HIST_ION_COL} ...) -- the ion history "
                        "was never written; did the ion module run?")
        elif hist:
            n_ion = len(hist_values(hist, HIST_ION_COL))
            ok.append(f"ion history present: {n_ion} record(s) of the ion column "
                      "group (W_drag Q_tot S_ion resid D_tot tau_min maxF_rho "
                      "Nexp_x Nexp_y Eexp Nsink NmF2 TEC chi_deg w_day)"
                      + (", with the transport-CFL argmax group (icfl_rate ...)"
                         if hist_has(hist, HIST_ICFL_COL) else ""))
        # the zoned in-band conservation instrument, registered on zoned decks
        if hist_has(hist, HIST_ZMASS_COL):
            nzm = sum(1 for c in hist[-1][0] if c.startswith("zmass"))
            ok.append(f"in-band zone mass present: {nzm} band-mass column(s) "
                      "(zmass<isp>), plus the applied/expected transfer columns "
                      "on a zoned in-band deck")

    # --- decomposition: cores divides Nz (advisory: efficiency, not correctness) ---
    dims = os.path.join(run, "dims.out")
    cores = None
    if os.path.isfile(dims):
        lines = [l for l in open(dims) if l.strip()]
        for i, l in enumerate(lines):
            if "Nx" in l and "cores" in l and i + 1 < len(lines):
                t = lines[i + 1].split()
                if len(t) >= 4:
                    try:
                        dNx, dNy, dNz, dcores = (int(t[0]), int(t[1]), int(t[2]), int(t[3]))
                        cores = dcores
                        if Nz and dNz != Nz:
                            hard.append(f"dims.out Nz={dNz} != warmx.inp Nz={Nz}")
                        if Nx and dNx != Nx:
                            adv.append(f"dims.out Nx={dNx} != warmx.inp Nx={Nx}")
                    except ValueError:
                        pass
                break
    if cores and Nz:
        check_decomposition(deck, cores, Nz, ok, adv,
                            forest=(engine == "patch"))

    # --- CFL columns (advisory) ---
    cfl = {}
    for nm in ("cfl_x", "cfl_y", "cfl_z"):
        v = [abs(x) for x in hist_values(hist, nm)]
        if v:
            cfl[nm] = max(v)
    if len(cfl) == 3:
        hi = [n for n, v in cfl.items() if v >= 1.0]
        msg = ("max " + " ".join(f"{n}={cfl[n]:.3g}"
                                 for n in ("cfl_x", "cfl_y", "cfl_z")))
        (adv if hi else ok).append(
            msg + (f" -- {','.join(hi)} >= 1: " + step_rule_words(run, inp, deck)
                   if hi else " (all < 1)"))

    # --- maxima tail (advisory: late-time divergence is a human read) ---
    last = hist_last_row(hist)
    tail = [f"{n}={last[n]}" for n in ("nt", "time", "u_max", "v_max",
                                       "w_max", "p_max") if n in last]
    if len(tail) > 2:
        adv.append("history.out last record (read the TAIL for late-time "
                   "divergence): " + " ".join(tail))

    # --- the grid-scale filters' record (filt.dat, both versions) ---
    check_filter_record(run, inp, adv, ok)

    # --- .vtu block-mosaic products (<tag>.vtu.series / <tag>.pvd / <tag>_n*.vtu) ---
    check_product_streams(run, inp, hard, adv, ok)

    # --- region station stream (time_ser<n>.out) ---
    check_region_streams(run, inp, hard, adv, ok)

    # --- verdict ---
    print(f"OUTPUT CHECK: {run}")
    print(f"  run state: {st['words']}")
    print(f"  ok={len(ok)}  hard-fail={len(hard)}  advisory={len(adv)}")
    for s in ok:
        print(f"    [OK]   {s}")
    for s in hard:
        print(f"    [HARD-FAIL] {s}")
    for s in adv:
        print(f"    [CHECK] {s}")
    hardfail = bool(hard)
    if hardfail:
        print("  >>> RESULT: HARD-FAIL (output integrity broken -- see above)")
        return 1
    if not completed:
        # one verdict on every engine for a run whose state is in_flight, stopped
        # or no_log, its clause the run state's words
        nxt = ("name the run log with --log PATH" if state == "no_log" else
               "read debug/scripts/triage.sh for the class, and restart a stopped "
               "run from its newest checkpoint frame")
        print("  >>> RESULT: INCOMPLETE (%s: %s) -- the outputs written so far pass "
              "the mechanical checks; %s"
              % (INCOMPLETE_LABEL.get(state, state), st["words"].split(": ", 1)[1], nxt))
        return 3
    print("  >>> RESULT: MECHANICAL CHECKS PASS -- now do the PHYSICAL checks in the "
          "check-run SKILL.md (expected phenomenon, late-time maxima, filter record)")
    return 0


def step_rule_words(run, inp, deck):
    """How a cfl_x/y/z column >= 1 reads under the run's stepping class -- the
    wording of the step advisory alone, never its class or the exit status.
    The step rule is step_cfl_rate.f step_cfl_rate(): at i_cfl 1 either core
    holds the per-cell RSS of the acoustic-inclusive rates at the
    Runge-Kutta factor times cfl0 (sqrt(3) at nrk_max 3, 1 at nrk_max 1 and 2);
    the explicit core holds the viscous bound beside it, the IMEX core leaves
    the diffusion to its implicit solve, outside the rule, and its caps
    (dt_acc, the buoyancy cap, the ion-drag cap) only lower the step; at i_cfl 0
    the step is dt0 and nothing holds it.  The keys are read from params.out
    (the value in force), then the deck `deck`, then the defaults, which are
    the solver's own for a key a deck leaves out.  Where
    params.out names none of the keys and there is no deck, no source states
    the class, and the wording names none."""
    keys = ("i_dycore", "i_cfl", "nrk_max")
    pv = read_params_out(run, set(keys))
    if not pv and not os.path.isfile(deck):
        src = ("neither params.out nor %s is in the run directory"
               if not os.path.isfile(os.path.join(run, "params.out")) else
               "params.out names none of i_dycore, i_cfl and nrk_max, and no %s "
               "is in the run directory") % os.path.basename(deck)
        return ("the step rule is not read (%s), so the stepping class is not "
                "known here: read i_dycore, i_cfl and nrk_max in the deck the run "
                "was launched with against the step rule (check-run SKILL.md), "
                "and judge bounded maxima" % src)
    val = {k: int(pv[k]) if k in pv else inp.get(k) for k in keys}
    dyc = val["i_dycore"] if val["i_dycore"] is not None else 0
    icfl = val["i_cfl"] if val["i_cfl"] is not None else 1
    nrk = val["nrk_max"] if val["nrk_max"] is not None else 3
    if icfl == 0:
        return ("the fixed step dt0 (i_cfl 0) is not held by the solver: read the "
                "binding (finest-spacing) direction against the step rule "
                "(check-run SKILL.md) and lower dt0 if it passes the Runge-Kutta "
                "bound or the maxima grow")
    fac = "sqrt(3)*cfl0" if nrk == 3 else "cfl0"
    core = ("IMEX core (i_dycore 1), whose caps only lower the step and whose "
            "cfl_vis is outside the rule" if dyc >= 1 else "explicit core")
    return ("nominal on the %s: the adaptive step holds the per-cell RSS "
            "of these columns at or below %s (nrk_max %d); judge the binding "
            "(finest-spacing) direction with bounded maxima, and lower cfl0 only "
            "if the maxima grow" % (core, fac, nrk))


if __name__ == "__main__":
    sys.exit(main())
