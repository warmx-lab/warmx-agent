#!/usr/bin/env python3
"""run_state.py - the one rule of a WARM-X run's state.

Recurring task: every reader of a run's state (check_outputs.py, run_health.sh,
debug's triage.sh, run's chain_step.sh collect and the report's
report_runinfo.py) takes it from this module, so the rule is written once.

The rule:

  1. The run log: the file --log names; else the run manifest's
     outputs.stdout (relative to the run directory unless absolute) where that
     file exists, the manifest being the one passed, else
     <run_dir>/run.manifest.json; else <run_dir>/run.log; else the chain leg
     log of the highest K in the run directory (run.seg<K>.log, LEG_LOG_RE);
     else the newest scheduler segment log (SEG_LOG_GLOBS, the pbs/moab, slurm
     and lsf names gen_batch.sh gives the segment job) in the run directory,
     then in the manifest's submit_dir, else in the manifest file's directory.
     A leg log and a scheduler log are both a segment's log (source seg.o).  An
     unreadable manifest is read as none.
  2. The engine: the params.out row whose first token is i_amr (>= 1 the patch
     engine, else the slab, which covers the zone engine too); else the
     deck's i_amr line; a deck without it is the slab; with neither file the
     engine is not readable.
  3. The completion line: the solver's own line for the engine,
     `Run time  =` at the end of warmx.f on the slab and the zone engine,
     `AMR run complete.` from amr_driver.f amr_main_loop() on the patch
     engine.  Where the engine is not readable either line counts and the
     engine is taken from the line.  The last such line is the one stated.
  4. A line is solver-fatal when FATAL_CI_RE or FATAL_CS_RE matches it, or
     FATAL_CX_RE matches it and it carries no FATAL_EXCL string.  The log is
     read in binary and decoded line by line as UTF-8 with replacement, so
     the selection does not depend on the locale (the shell fragment
     fatal_tokens.sh selects the same lines; tests/test_fatal_tokens.py).
  5. decide(): no log, no_log; a fatal line, terminated (whatever else the
     log holds); a completion line, complete; written within RECENT_S,
     in_flight (a clock ahead of the writer's counts as 0 s); else stopped,
     a run stopped externally (a wall-clock limit, by hand).  A stopped log
     that holds no non-blank line is worded apart: the solver's output may
     have gone to another file (a debugger wrapper, a redirect), which --log
     names, so the words infer no external stop there.
  6. cpu_time.out is never evidence of completion: an earlier leg's file
     stays in place across legs.  It is an integrity file of a completed slab
     or zone-engine run, which check_outputs.py requires.

Limit: one launch per log, as every reader assumes; a log that appends several
launches is read by its last completion line.

Chains: each segment of a chain (gen_batch.sh seg) writes its solver output to
run.seg<K>.log and records it as the manifest's outputs.stdout before its
launch, so a chain is read through that record, and through the highest K where
the record is not at hand (a manifest kept outside the run directory).  The
newest scheduler segment log is a fallback for a chain that wrote no leg log, and
it reads a completed chain wrongly where a later, pre-queued segment halted
without a launch: that segment's newer job file holds no completion line.

Usage:
  run_state.py state RUN_DIR [--log PATH] [--manifest PATH] [--now EPOCH]
  run_state.py track RUN_DIR

`state` prints key<TAB>value lines in a fixed order (STATE_KEYS), `-` for an
absent value; `log_empty` is 1 where the log holds no non-blank line (rule 5),
else 0; `engine` is the engine the state is read under (the line's
where params.out and the deck do not name it).  Exit 0 complete, 1
terminated, 3 in_flight, stopped or no_log, 2 usage, IO or an internal error
(`state<TAB>unknown` on stdout and one line of reason on stderr).  `track`
prints the OK<TAB>... and CHECK<TAB>... lines of the amr_track.out reading,
nothing when the file is absent; exit 0, or 2 on IO.  A shell reader reads one
key with awk -F'\\t' '$1==k{print $2; exit}', never by eval.

Standard library only; Python 3.6 or later (compute nodes run the OS
interpreter); it imports no repository module.
"""
import collections
import glob
import json
import os
import re
import sys
import time

RECENT_S = 600
STATES = ("complete", "terminated", "in_flight", "stopped", "no_log")
#: (token, pattern, engine): the solver's completion lines, matched from the start
#: of a line.  warmx.f writes ('Run time  = ',f12.3) (two blanks); amr_driver.f
#: writes format(/,'AMR run complete.',/).
COMPLETION_LINES = (("Run time", r"^\s*Run time  =\s*[-+0-9.eEdD]+", "slab"),
                    ("AMR run complete.", r"^\s*AMR run complete\.\s*$", "patch"))
#: the segment job's stdout names (gen_batch.sh): pbs and moab -j oe, slurm
#: --output=<job>-%j.out, lsf -o <job>.%J.out
SEG_LOG_GLOBS = ("*_seg.o[0-9]*", "*_seg-[0-9]*.out", "*_seg.[0-9]*.out")
LEG_LOG_RE = re.compile(r"^run\.seg([0-9]+)\.log$")   # gen_batch.sh seg's LEGLOG
#: the order of the `state` command's output
STATE_KEYS = ("state", "engine", "log", "log_source", "log_age_s", "log_empty",
              "completion", "completion_line_no", "fatal_count", "fatal_first",
              "words")
#: the exit status of the `state` command per state
STATE_EXIT = {"complete": 0, "terminated": 1, "in_flight": 3, "stopped": 3,
              "no_log": 3}
ENGINE_WORDS = {"slab": "slab and zone engine's", "patch": "patch engine's"}

# The set's reasons (the toolchain's termination text, the line anchors that
# admit a non-alphabetic prefix such as an AddressSanitizer '==<pid>==', the
# case classes and the scoped exclusion of the benign IEEE note) are stated
# row by row in skill/warmx/reference/fatal-tokens.tsv.
# --- BEGIN GENERATED fatal-token set (warmx/reference/fatal-tokens.tsv) ---
# Generated mirror of the shell fragment warmx/scripts/fatal_tokens.sh; rebuild
# BOTH with `python3 skill/warmx/scripts/gen_fatal_tokens.py --write`.  Every
# pattern is written once, in the syntax POSIX ERE and Python re share exactly
# (no groups of any kind -- a capturing group turns findall into tuples and
# reports the non-participating alternatives as '' -- no lookaround, no \d/\s).
# A line is fatal when FATAL_CI_RE (case-insensitive) or FATAL_CS_RE
# (case-sensitive) matches it, or when FATAL_CX_RE matches it and the line does
# NOT also carry a FATAL_EXCL fixed string.  The case-sensitive rows are what
# keeps a lowercase prose "error:" out; the CX exclusion is what keeps
# gfortran's benign exit-time IEEE note out without a lookahead POSIX ERE
# cannot express.
FATAL_SET_SHA1 = "8b8d403a0b4e1fb0744b866e7bce22be51ee0511"
FATAL_CI_RE = re.compile(
    r"forrtl|severe[ \t]*\(|segmentation|sigsegv|MPI_ABORT|BAD TERMINATION|"
    r"killed by signal|Fatal error|exited with non-zero status",
    re.I | re.M)
FATAL_CS_RE = re.compile(
    r"ERROR STOP|Error termination|^[^A-Za-z]*ERROR:|^[^A-Za-z]*Error:|"
    r"\*\*\* ERROR:|^[ \t]*STOP[ \t]+[1-9][0-9]*[ \t]*$",
    re.M)
FATAL_CX_RE = re.compile(
    r"floating[- ]point exception",
    re.I | re.M)
FATAL_EXCL = (
    "floating-point exceptions are signalling",
)
# --- END GENERATED fatal-token set ---
_FATAL_EXCL_LOW = tuple(x.lower() for x in FATAL_EXCL)


def _literal_runs(rx):
    """The longest literal run of each top-level alternative of a generated pattern
    (lowercased; the set has no groups, so every match of an alternative contains
    its run), or None where an alternative has no run of two characters."""
    runs = []
    for alt in re.sub(r"\[[^\]]*\]|\\.", "\0", rx.pattern).split("|"):
        best = ""
        for m in re.finditer(r"[A-Za-z0-9_ :-]+", alt):
            run = m.group(0)
            if alt[m.end():m.end() + 1] in ("?", "*", "{"):
                run = run[:-1]                 # its last character is optional
            run = run.strip()
            if len(run) > len(best):
                best = run
        if len(best) < 2:
            return None
        runs.append(best.lower())
    return runs


def _prefilter():
    runs = [_literal_runs(rx) for rx in (FATAL_CI_RE, FATAL_CS_RE, FATAL_CX_RE)]
    return None if any(r is None for r in runs) else tuple(sorted(set(sum(runs, []))))


#: lowercase substrings one of which every line the fatal set selects contains (a
#: cheap test before the patterns), or None when the set admits no such statement
FATAL_PREFILTER = _prefilter()
_COMPLETION_RES = tuple((tok, re.compile(rx), eng) for tok, rx, eng in COMPLETION_LINES)
_DEXP = re.compile(r"(\d)[dD]([+-]?\d)")
# param_reader.f's c/k/m magnitude grammar: the suffix multiplies the value
_MAG = {"c": 100, "k": 1000, "m": 1000000}
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


# --- deck and parameter record -------------------------------------------------

def _number(tok):
    """A deck or params.out value: a D exponent read as E, a c/k/m magnitude
    suffix applied; ValueError when the token is no number."""
    t = _DEXP.sub(r"\1e\2", tok)
    mult = 1
    if t[-1:].lower() in _MAG and t[:-1].strip():
        mult, t = _MAG[t[-1:].lower()], t[:-1]
    return float(t) * mult


def _first_value(path, key):
    """(found, value) of the first line of `path` whose first token is `key`,
    a line whose first token starts with '#' being a comment; value None where
    the token after the key is no number."""
    if not os.path.isfile(path):
        return False, None
    with open(path, "rb") as f:
        for raw in f:
            toks = raw.decode("utf-8", "replace").split()
            if not toks or toks[0].startswith("#") or toks[0] != key:
                continue
            try:
                return True, _number(toks[1])
            except (IndexError, ValueError):
                return True, None
    return False, None


def engine_of(run_dir, deck="warmx.inp"):
    """'patch' (i_amr >= 1), 'slab' (the slab or the zone engine) or None (no
    params.out row and no deck).  params.out, the value in force, is read
    first; a deck that omits the key is the slab, the default."""
    found, v = _first_value(os.path.join(run_dir, "params.out"), "i_amr")
    if v is None:
        dpath = deck if os.path.isabs(deck) else os.path.join(run_dir, deck)
        found, v = _first_value(dpath, "i_amr")
        if v is None:
            return "slab" if os.path.isfile(dpath) else None
    return "patch" if v >= 1 else "slab"


def patch_cap_of(run_dir, deck="warmx.inp"):
    """amr_patch_cap from params.out, else from the deck; None when neither
    states it."""
    _f, v = _first_value(os.path.join(run_dir, "params.out"), "amr_patch_cap")
    if v is None:
        dpath = deck if os.path.isabs(deck) else os.path.join(run_dir, deck)
        _f, v = _first_value(dpath, "amr_patch_cap")
    return v


# --- the run log -----------------------------------------------------------------

def load_manifest(path):
    """The run manifest at `path` as a dict, or None when it does not read."""
    try:
        with open(path, "rb") as f:
            m = json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    return m if isinstance(m, dict) else None


def _dget(d, dotted):
    cur = d
    for p in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(p)
    return cur


def _newest(paths):
    paths = [p for p in paths if os.path.isfile(p)]
    if not paths:
        return None
    return max(paths, key=lambda p: (os.stat(p).st_mtime_ns, p))


def _segment_log(directory):
    found = []
    for g in SEG_LOG_GLOBS:
        found.extend(glob.glob(os.path.join(directory, g)))
    return _newest(found)


def _leg_log(directory):
    """The chain leg log run.seg<K>.log of the highest K in `directory`, or None."""
    try:
        names = os.listdir(directory)
    except OSError:
        return None
    legs = [(int(m.group(1)), n) for n, m in ((n, LEG_LOG_RE.match(n)) for n in names)
            if m and os.path.isfile(os.path.join(directory, n))]
    return os.path.join(directory, max(legs)[1]) if legs else None


def find_log(run_dir, manifest=None, manifest_path=None, log=None):
    """(path, source) of the run log, the first hit of rule 1 of the module
    docstring; source one of 'argument', 'outputs.stdout', 'run.log', 'seg.o';
    (None, None) when there is none."""
    if log is not None:
        return os.path.abspath(log), "argument"
    if manifest is None:
        if manifest_path is None:
            own = os.path.join(run_dir, "run.manifest.json")
            if os.path.isfile(own):
                manifest_path = own
        if manifest_path is not None:
            manifest = load_manifest(manifest_path)
    out = _dget(manifest, "outputs.stdout") if manifest else None
    if out and isinstance(out, str):
        p = out if os.path.isabs(out) else os.path.join(run_dir, out)
        if os.path.isfile(p):
            return os.path.abspath(p), "outputs.stdout"
    p = os.path.join(run_dir, "run.log")
    if os.path.isfile(p):
        return os.path.abspath(p), "run.log"
    p = _leg_log(run_dir) or _segment_log(run_dir)
    if p:
        return os.path.abspath(p), "seg.o"
    sub = _dget(manifest, "submit_dir") if manifest else None
    if not sub and manifest_path:
        sub = os.path.dirname(os.path.abspath(manifest_path))
    if sub and isinstance(sub, str) and os.path.isdir(sub):
        p = _segment_log(sub)
        if p:
            return os.path.abspath(p), "seg.o"
    return None, None


# --- the lines of a log ---------------------------------------------------------

def is_fatal(line):
    """True when the fatal set selects the line (rule 4)."""
    if FATAL_PREFILTER is not None:
        low = line.lower()
        if not any(r in low for r in FATAL_PREFILTER):
            return False
    if FATAL_CI_RE.search(line) or FATAL_CS_RE.search(line):
        return True
    if FATAL_CX_RE.search(line):
        low = line.lower()
        return not any(x in low for x in _FATAL_EXCL_LOW)
    return False


def fatal_lines(text):
    """[(line_no, line)] the fatal set selects, 1-based, lines split at '\\n'
    alone (as grep numbers them)."""
    return [(n, line) for n, line in enumerate(text.split("\n"), 1) if is_fatal(line)]


def fatal_token_counts(text):
    """Counter of the distinct fatal tokens of a log text, each with its count of
    matches: one termination prints its token once per rank, so the tokens are
    reported once each.  The CX class is applied line-wise, so a FATAL_EXCL
    string suppresses only the benign note, never a CI or CS alternative on the
    same line.  The key is the matched text with any leading non-alphabetic
    prefix stripped, so the ranks of an AddressSanitizer abort
    ('==<pid>==ERROR:') collapse to one entry 'ERROR:'."""
    matched = FATAL_CI_RE.findall(text) + FATAL_CS_RE.findall(text)
    for line in text.split("\n"):
        low = line.lower()
        if any(x in low for x in _FATAL_EXCL_LOW):
            continue
        matched += FATAL_CX_RE.findall(line)
    hits = collections.Counter()
    for m in matched:
        tok = (m if isinstance(m, str) else m[0]).strip()
        hits[re.sub(r"^[^A-Za-z]*", "", tok) or tok] += 1
    return hits


def read_text(path):
    """A log's text, decoded as UTF-8 with replacement (rule 4)."""
    with open(path, "rb") as f:
        return f.read().decode("utf-8", "replace")


def completion_of(line, engine):
    """(token, engine) of the completion line `line` is, for `engine` ('slab',
    'patch', or None: either line); None when it is no completion line of
    that engine."""
    for tok, rx, eng in _COMPLETION_RES:
        if (engine is None or engine == eng) and rx.match(line):
            return tok, eng
    return None


def scan_log(path, engine):
    """One pass over a log: {completion: (token, line_no, text, engine) of the
    last completion line or None, fatal: [(line_no, text)], tokens: the
    fatal_token_counts() of the log, last: (line_no, text) of the last non-blank
    line or None, mtime}."""
    out = {"completion": None, "fatal": [], "tokens": collections.Counter(),
           "last": None, "mtime": os.path.getmtime(path)}
    with open(path, "rb") as f:
        for n, raw in enumerate(f, 1):
            line = raw.decode("utf-8", "replace")
            if line.endswith("\n"):
                line = line[:-1]
            if is_fatal(line):
                out["fatal"].append((n, line.rstrip("\r")))
                out["tokens"].update(fatal_token_counts(line))
            text = line.rstrip("\r\n")
            if not text.strip():
                continue
            out["last"] = (n, text)
            if "Run time" in text or "AMR run complete" in text:
                c = completion_of(text, engine)
                if c is not None:
                    out["completion"] = (c[0], n, text, c[1])
    return out


# --- the state ------------------------------------------------------------------

def decide(log_found, fatal_count, completion, age_s):
    """The state of rule 5 from its four inputs."""
    if not log_found:
        return "no_log"
    if fatal_count:
        return "terminated"
    if completion:
        return "complete"
    if age_s is not None and max(0.0, age_s) < RECENT_S:
        return "in_flight"
    return "stopped"


def age_words(age_s):
    """'45 s', '12 min' or '3 h 12 min' (a negative age reads 0 s)."""
    age = max(0.0, float(age_s))
    if age < 120:
        return "%d s" % int(age)
    if age < 7200:
        return "%d min" % int(age // 60)
    return "%d h %d min" % (int(age // 3600), int(age % 3600 // 60))


def _words(st):
    name = os.path.basename(st["log"]) if st["log"] else None
    s = st["state"]
    if s == "complete":
        return ("complete: %s carries the %s completion line '%s' (line %d)"
                % (name, ENGINE_WORDS[st["engine_used"]], st["completion"],
                   st["completion_line_no"]))
    if s == "terminated":
        w = ("terminated: %d solver-fatal line(s) in %s, the first at line %d"
             % (st["fatal_count"], name, st["fatal_first_no"]))
        if st["completion"]:
            w += "; the completion line is present too, and the fatal line decides"
        return w
    if s == "in_flight":
        return ("in_flight: no completion line and no fatal line; %s was last "
                "written %s ago, within %d s" % (name, age_words(st["log_age_s"]),
                                                 RECENT_S))
    if s == "stopped":
        if st["log_empty"]:
            when = ("was last written %s ago, beyond %d s"
                    % (age_words(st["log_age_s"]), RECENT_S)
                    if st["log_age_s"] is not None else "its age is not readable")
            return ("stopped: no completion line and no fatal line; %s is empty (no "
                    "non-blank line) and %s: the solver's output went to another "
                    "file (name it with --log PATH), or the run stopped before any "
                    "reached %s" % (name, when, name))
        age = ("%s was last written %s ago, beyond %d s"
               % (name, age_words(st["log_age_s"]), RECENT_S)
               if st["log_age_s"] is not None else
               "the age of %s is not readable" % name)
        return ("stopped: no completion line and no fatal line; %s (a wall-clock "
                "limit or a stop by hand)" % age)
    return ("no_log: no run log found (the manifest's outputs.stdout, run.log or a "
            "scheduler segment log); name one with --log PATH")


def run_state(run_dir, now=None, log=None, manifest=None, manifest_path=None):
    """The run state of `run_dir` as a dict: state, engine (as read), engine_used
    (the engine the state is read under), log, log_source, log_age_s, log_empty
    (a log that holds no non-blank line), completion (token), completion_line_no,
    completion_text, fatal_count, fatal_first (the text), fatal_first_no,
    fatal_tokens (fatal_token_counts() of the log, read in the same pass), words.
    OSError where the run directory or a named log is not there."""
    if not os.path.isdir(run_dir):
        raise OSError("not a directory: %s" % run_dir)
    if log is not None and not os.path.isfile(log):
        raise OSError("no such log: %s" % log)
    engine = engine_of(run_dir)
    path, source = find_log(run_dir, manifest, manifest_path, log)
    st = {"state": None, "engine": engine, "engine_used": engine, "log": path,
          "log_source": source, "log_age_s": None, "log_empty": False,
          "completion": None, "completion_line_no": None, "completion_text": None,
          "fatal_count": 0, "fatal_first": None, "fatal_first_no": None,
          "fatal_tokens": collections.Counter()}
    if path is not None:
        scan = scan_log(path, engine)
        now = time.time() if now is None else float(now)
        st["log_age_s"] = now - scan["mtime"]
        st["log_empty"] = scan["last"] is None
        if scan["completion"] is not None:
            tok, n, text, eng = scan["completion"]
            st.update(completion=tok, completion_line_no=n, completion_text=text,
                      engine_used=eng)
        if scan["fatal"]:
            st.update(fatal_count=len(scan["fatal"]), fatal_first_no=scan["fatal"][0][0],
                      fatal_first=scan["fatal"][0][1], fatal_tokens=scan["tokens"])
    st["state"] = decide(path is not None, st["fatal_count"], st["completion"],
                         st["log_age_s"])
    st["words"] = _words(st)
    return st


# --- the forest's regrid table amr_track.out ------------------------------------
# One row per regrid check (amr_driver.f amr_regrid(); columns named by the header
# the leg that opened the file wrote, file-flow-and-invariants.md).  The advisories
# carry stated thresholds; none is a hard fail, the table being telemetry of a run
# whose integrity the frames and the history decide.
TRK_GROWTH_FRAC = 0.10    # nblk_new growth over the last fifth of the rows
TRK_PATCH_CAP_FRAC = 0.90  # nblk_new / amr_patch_cap on the last row
TRK_LEVEL_CAP_FRAC = 0.90  # frac_cap: the share of the cells above amr_ahi that
                           # already sit at amr_max_level
TRK_MIN_ROWS = 10         # rows below which no trend is read
TRK_INT_COLS = ("nt", "nblk_old", "nblk_new", "ntag_r", "ntag_c")


def read_amr_track(path):
    """(rows, header, nmal, nwide) of amr_track.out.

    rows: [{column: token}] keyed by the governing header (the last '#' row
    whose names open `nt nblk_old`), the leading integer columns converted;
    nmal: rows that cannot be read (fewer tokens than the integer columns, a
    non-integer among them, or no header above them); nwide: rows whose token
    count differs from their header's (a restart leg of another column set
    appending under the older header), kept and read by position for the
    columns both share."""
    rows, hdr, nmal, nwide = [], None, 0, 0
    with open(path, errors="replace") as f:
        for raw in f:
            s = raw.strip()
            if not s:
                continue
            if s.startswith("#"):
                names = s.lstrip("#").split()
                if names[:2] == ["nt", "nblk_old"]:
                    hdr = names
                continue
            toks = s.split()
            if hdr is None or len(toks) < len(TRK_INT_COLS):
                nmal += 1
                continue
            try:
                rec = {c: int(toks[i]) for i, c in enumerate(TRK_INT_COLS)}
            except ValueError:
                nmal += 1
                continue
            if len(toks) != len(hdr):
                nwide += 1
            for i, c in enumerate(hdr[:len(toks)]):
                rec.setdefault(c, toks[i])
            rows.append(rec)
    return rows, hdr, nmal, nwide


def _fnum(tok):
    try:
        return float(_DEXP.sub(r"\1e\2", str(tok)))
    except ValueError:
        return None


def level_cap_reading(rows):
    """[(line, advisory)] of the level-cap fraction frac_cap of the regrid rows.
    amr_driver.f amr_regrid() writes frac_cap = cap_fin/cap_hit, with cap_hit the leaf
    cells whose raw indicator exceeds amr_ahi at the check (before the refinement window,
    the sponge veto and the level cap; amr_adapt.f amr_dyn_tags()) and cap_fin those of
    them already at amr_max_level, and 1 by convention where cap_hit is 0.  Where the
    last row's governing header names cap_hit, frac_cap is read only on a row with
    cap_hit > 0, the last such row advised on above TRK_LEVEL_CAP_FRAC, and a last row
    with cap_hit 0 is stated as no cell above amr_ahi; a row's refinement tags do not
    enter, since the smoothed measure, the ion vote, the co-tags and the column-top
    completion tag a row whose cap_hit is 0.  On a table without cap_hit (an older
    program), 1 on a row that places no refinement tag reads either no cell above
    amr_ahi or every such cell already at amr_max_level, which the row does not
    separate, and is never read as a binding depth; there the reading is the last row
    with a refinement tag's, else the last row's."""
    out = []
    last = rows[-1]
    fl = _fnum(last.get("frac_cap"))
    if fl is None:
        return out
    if "cap_hit" in last:
        return _level_cap_by_cap_hit(rows, last, fl)
    flagged = [r for r in rows if r["ntag_r"] > 0 and _fnum(r.get("frac_cap")) is not None]
    if last["ntag_r"] == 0 and fl >= 1.0:
        out.append(("amr_track.out frac_cap on the last row (nt=%s): %.4f "
                    "on a row with no refinement tag -- amr_driver.f writes 1 where no "
                    "cell lies above amr_ahi, and the row cannot separate that from every "
                    "flagged cell sitting at amr_max_level (the table carries no cap_hit "
                    "column, the program before issue #887); not read as a binding depth"
                    % (last["nt"], fl), False))
    if flagged:
        r = flagged[-1]
        fc = _fnum(r.get("frac_cap"))
        msg = ("amr_track.out level-cap fraction (frac_cap, the share of the cells above "
               "amr_ahi already at amr_max_level) on the last row with a refinement tag "
               "(nt=%s, ntag_r %s): %.4f" % (r["nt"], r["ntag_r"], fc))
        if fc > TRK_LEVEL_CAP_FRAC:
            out.append((msg + ", above %s -- the refinement depth binds on the flagged "
                        "feature" % TRK_LEVEL_CAP_FRAC, True))
        else:
            out.append((msg, False))
    elif not (last["ntag_r"] == 0 and fl >= 1.0):
        out.append(("amr_track.out level-cap fraction (frac_cap) on the last row "
                    "(nt=%s): %.4f, no row placing a refinement tag" % (last["nt"], fl),
                    False))
    return out


def _level_cap_by_cap_hit(rows, last, fl):
    """level_cap_reading() on a table whose governing header names cap_hit."""
    out = []
    ch = _fnum(last.get("cap_hit"))
    if ch is not None and ch <= 0:
        out.append(("amr_track.out frac_cap on the last row (nt=%s): %.4f "
                    "with cap_hit 0 -- no leaf cell's raw indicator exceeds amr_ahi, "
                    "and amr_driver.f writes 1 by convention; not read as a binding depth"
                    % (last["nt"], fl), False))
    hit = [r for r in rows if "cap_hit" in r and (_fnum(r.get("cap_hit")) or 0.0) > 0
           and _fnum(r.get("frac_cap")) is not None]
    if hit:
        r = hit[-1]
        fc = _fnum(r.get("frac_cap"))
        msg = ("amr_track.out level-cap fraction (frac_cap, the share of the cap_hit leaf "
               "cells whose raw indicator exceeds amr_ahi that already lie at "
               "amr_max_level) on the last row with cap_hit > 0 (nt=%s, cap_hit "
               "%.0f): %.4f" % (r["nt"], _fnum(r["cap_hit"]), fc))
        if fc > TRK_LEVEL_CAP_FRAC:
            out.append((msg + ", above %s -- the refinement depth binds on the cells "
                        "above amr_ahi" % TRK_LEVEL_CAP_FRAC, True))
        else:
            out.append((msg, False))
    else:
        out.append(("amr_track.out level-cap fraction (frac_cap): cap_hit 0 on every row "
                    "that names it -- no leaf cell's raw indicator exceeded amr_ahi at any "
                    "regrid check, so no row reads a binding depth", False))
    return out


def track_facts(rows, header, patch_cap):
    """The counts of the regrid table: regrids, nt_first, nt_last, nblk_entry (the
    leaves entering the first regrid), nblk_first, nblk_last, nblk_largest and
    nt_largest, adapted (rows changing the leaf set), rose, fell, refine_tags and
    coarsen_tags (sums), refined and coarsen_tagged (rows with a tag), created and
    removed (sums of ncreat and nrel, None where a row lacks the column), growth
    ({k0, nt_from, base, frac} over the last fifth, None below TRK_MIN_ROWS rows),
    patch_cap_frac (None without a cap) and zcov ([(column, token)] of the last
    row).  {} when there is no row."""
    if not rows:
        return {}
    n = len(rows)
    first, last = rows[0], rows[-1]
    big = max(rows, key=lambda r: r["nblk_new"])
    out = {"regrids": n, "nt_first": first["nt"], "nt_last": last["nt"],
           "nblk_entry": first["nblk_old"], "nblk_first": first["nblk_new"],
           "nblk_last": last["nblk_new"], "nblk_largest": big["nblk_new"],
           "nt_largest": big["nt"],
           "adapted": sum(1 for r in rows if r["nblk_new"] != r["nblk_old"]
                          or (_fnum(r.get("ncreat", 0)) or 0) > 0),
           "rose": sum(1 for r in rows if r["nblk_new"] > r["nblk_old"]),
           "fell": sum(1 for r in rows if r["nblk_new"] < r["nblk_old"]),
           "refine_tags": sum(r["ntag_r"] for r in rows),
           "coarsen_tags": sum(r["ntag_c"] for r in rows),
           "refined": sum(1 for r in rows if r["ntag_r"] > 0),
           "coarsen_tagged": sum(1 for r in rows if r["ntag_c"] > 0)}
    for k, c in (("created", "ncreat"), ("removed", "nrel")):
        if all(c in r for r in rows):
            out[k] = sum(int(_fnum(r[c]) or 0) for r in rows)
        else:
            out[k] = None
    if n >= TRK_MIN_ROWS:
        k0 = n - max(2, n // 5)
        base = rows[k0]["nblk_new"]
        out["growth"] = {"k0": k0, "nt_from": rows[k0]["nt"], "base": base,
                         "frac": (last["nblk_new"] - base) / float(base) if base > 0 else 0.0}
    else:
        out["growth"] = None
    out["patch_cap_frac"] = last["nblk_new"] / float(patch_cap) if patch_cap else None
    zc = [c for c in (header or []) if re.match(r"^zcov\d+$", c)]
    out["zcov"] = ([(c, last[c]) for c in zc] if zc and all(c in last for c in zc)
                   else [])
    return out


def track_reading(path, patch_cap):
    """(ok_lines, advisory_lines) of a regridding forest's amr_track.out: the regrid
    count, the leaves over time, the growth over the last fifth, the patch-cap and
    level-cap fractions, the refine and coarsen tag totals, the per-zone coverage
    columns zcov<L> of a zoned forest, and the rows it could not read, each stated
    (the divergence signal of a forest is nblk_new growing without bound)."""
    ok, adv = [], []
    rows, hdr, nmal, nwide = read_amr_track(path)
    if nmal:
        adv.append("amr_track.out: %d row(s) could not be read (fewer tokens than the %d "
                   "leading integer columns, a non-integer among them, or no header above "
                   "them) and are left out of the reading below" % (nmal, len(TRK_INT_COLS)))
    if nwide:
        adv.append("amr_track.out: %d row(s) carry a token count other than their "
                   "header's (a restart leg of another column set appends under the older "
                   "header on the program before issue #887); their shared leading "
                   "columns are read by position" % nwide)
    if not rows:
        adv.append("amr_track.out: no readable regrid row (the forest has not reached "
                   "its first regrid check)")
        return ok, adv
    t = track_facts(rows, hdr, patch_cap)
    n, last = t["regrids"], rows[-1]
    entry = (" (%d entering the first regrid)" % t["nblk_entry"]
             if t["nblk_entry"] != t["nblk_first"] else "")
    ok.append("amr_track.out: %d regrid row(s) from nt=%s to nt=%s, %d of them changing "
              "the leaf set; leaves (nblk_new) %d -> %d%s, largest %d at nt=%s; the leaf "
              "count rose at %d and fell at %d of the %d regrids"
              % (n, t["nt_first"], t["nt_last"], t["adapted"], t["nblk_first"],
                 t["nblk_last"], entry, t["nblk_largest"], t["nt_largest"], t["rose"],
                 t["fell"], n))
    churn = ""
    if "ncreat" in last and "nrel" in last:
        nc = sum(int(_fnum(r.get("ncreat", 0)) or 0) for r in rows)
        nr = sum(int(_fnum(r.get("nrel", 0)) or 0) for r in rows)
        churn = ("; leaves created (ncreat) %d, removed (nrel) %d -- a refinement "
                 "removes its parent, so a removal is a release by coarsening only where "
                 "ntag_c > 0" % (nc, nr))
    ok.append("amr_track.out tags: refine (ntag_r) %d, coarsen (ntag_c) %d over the %d "
              "row(s)%s" % (t["refine_tags"], t["coarsen_tags"], n, churn))
    if t["coarsen_tags"] == 0 and t["refine_tags"] > 0:
        adv.append("amr_track.out: no coarsen tag on any of the %d regrid row(s) -- the "
                   "forest refined and released nothing on the neutral measure "
                   "(refine-only; the amr_wave_recipe and amr_ion_vote_recipe postures "
                   "fix amr_alo 1.0e-9, under which this is the expected reading)" % n)
    g = t["growth"]
    if g is not None:
        msg = ("amr_track.out growth over the last fifth (rows %d-%d, nt=%s..%s): "
               "nblk_new %d -> %d (%+.1f%%)" % (g["k0"] + 1, n, g["nt_from"], last["nt"],
                                               g["base"], last["nblk_new"],
                                               100.0 * g["frac"]))
        if g["frac"] > TRK_GROWTH_FRAC:
            adv.append(msg + ", above the %.0f%% threshold -- the leaf count growing "
                       "without bound is the divergence signal of a forest: read the "
                       "trend against the feature the refinement follows"
                       % (100 * TRK_GROWTH_FRAC))
        else:
            ok.append(msg + " (threshold %.0f%%)" % (100 * TRK_GROWTH_FRAC))
    else:
        ok.append("amr_track.out: %d row(s), below the %d the growth trend is read over"
                  % (n, TRK_MIN_ROWS))
    if t["patch_cap_frac"] is not None:
        msg = ("amr_track.out patch-cap fraction: nblk_new %d of amr_patch_cap %d (%.3f)"
               % (last["nblk_new"], int(patch_cap), t["patch_cap_frac"]))
        if t["patch_cap_frac"] > TRK_PATCH_CAP_FRAC:
            adv.append(msg + ", above %s -- the forest is near the patch cap, beyond "
                       "which a regrid cannot refine" % TRK_PATCH_CAP_FRAC)
        else:
            ok.append(msg)
    for line, is_adv in level_cap_reading(rows):
        (adv if is_adv else ok).append(line)
    if t["zcov"]:
        ok.append("amr_track.out zone coverage on the last row (zcov<L>, zone L's refined "
                  "fraction of its host tiling): "
                  + " ".join("%s=%s" % (c, v) for c, v in t["zcov"]))
    return ok, adv


# --- the command line -------------------------------------------------------------

USAGE = ("usage: run_state.py state RUN_DIR [--log PATH] [--manifest PATH] [--now EPOCH]"
         " | run_state.py track RUN_DIR")


class _Usage(Exception):
    pass


def _emit(stream, text):
    """Write text as UTF-8 whatever the locale (Python 3.6 in a C locale writes
    ASCII, and a log line's replacement character would stop the write)."""
    buf = getattr(stream, "buffer", None)
    if buf is None:
        stream.write(text)
    else:
        stream.flush()
        buf.write(text.encode("utf-8", "replace"))
        buf.flush()


def _clean(v):
    if v is None:
        return "-"
    s = _CTRL.sub(" ", str(v))
    return s if s else "-"


def state_lines(st):
    """The `state` command's key<TAB>value lines of a run_state() dict."""
    vals = {"state": st["state"], "engine": st["engine_used"], "log": st["log"],
            "log_source": st["log_source"],
            "log_age_s": (None if st["log_age_s"] is None
                          else "%d" % max(0, int(st["log_age_s"]))),
            "log_empty": (None if st["log"] is None
                          else "1" if st["log_empty"] else "0"),
            "completion": st["completion"],
            "completion_line_no": st["completion_line_no"],
            "fatal_count": st["fatal_count"],
            "fatal_first": (None if st["fatal_first_no"] is None
                            else "%d:%s" % (st["fatal_first_no"], st["fatal_first"])),
            "words": st["words"]}
    return ["%s\t%s" % (k, _clean(vals[k])) for k in STATE_KEYS]


def _parse(argv):
    if not argv:
        raise _Usage(None)
    cmd, rest = argv[0], list(argv[1:])
    if cmd not in ("state", "track"):
        raise _Usage("unknown command %r" % cmd)
    opts, pos = {}, []
    while rest:
        a = rest.pop(0)
        if cmd == "state" and a in ("--log", "--manifest", "--now"):
            if not rest:
                raise _Usage("%s needs a value" % a)
            opts[a[2:]] = rest.pop(0)
        elif a.startswith("-"):
            raise _Usage("unknown option %r" % a)
        else:
            pos.append(a)
    if len(pos) != 1:
        raise _Usage("%s takes exactly one RUN_DIR" % cmd)
    if "now" in opts:
        try:
            opts["now"] = float(opts["now"])
        except ValueError:
            raise _Usage("--now takes seconds since the epoch, got %r" % opts["now"])
    return cmd, pos[0], opts


def main(argv=None):
    """The command line; never a traceback (exit 2 with one line of reason)."""
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] in ("-h", "--help"):
        _emit(sys.stdout, __doc__)
        return 0
    is_state = bool(argv) and argv[0] == "state"
    try:
        cmd, run_dir, opts = _parse(argv)
        if cmd == "state":
            st = run_state(run_dir, now=opts.get("now"), log=opts.get("log"),
                           manifest_path=opts.get("manifest"))
            _emit(sys.stdout, "\n".join(state_lines(st)) + "\n")
            return STATE_EXIT[st["state"]]
        if not os.path.isdir(run_dir):
            raise OSError("not a directory: %s" % run_dir)
        trk = os.path.join(run_dir, "amr_track.out")
        if os.path.isfile(trk):
            ok, adv = track_reading(trk, patch_cap_of(run_dir))
            lines = ["OK\t%s" % _clean(s) for s in ok] + ["CHECK\t%s" % _clean(s) for s in adv]
            if lines:
                _emit(sys.stdout, "\n".join(lines) + "\n")
        return 0
    except _Usage as e:
        if is_state:
            _emit(sys.stdout, "state\tunknown\n")
        _emit(sys.stderr, "run_state.py: %s (%s)\n" % (e.args[0] or "no command", USAGE))
        return 2
    except Exception as e:                       # noqa: BLE001 -- one line, no traceback
        if is_state:
            _emit(sys.stdout, "state\tunknown\n")
        _emit(sys.stderr, "run_state.py: %s: %s\n"
              % (type(e).__name__, _CTRL.sub(" ", str(e))))
        return 2


if __name__ == "__main__":
    sys.exit(main())
