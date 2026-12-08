#!/usr/bin/env python3
"""deck_check.py - cross-check the authored WARM-X deck against the confirmed case-spec.

Closes the gap the run gate left open: spec_gate.sh validates case-spec.json
(confirmed + audit-clean) but never reads the actual deck. This verifies the deck
on disk (warmx.inp + grid.inp) against the spec.

  HARD-FAIL (exit 1):
    - any remaining <...> placeholder in a deck VALUE (an unfinished deck)
    - a checkable field whose deck value != the confirmed spec value
    - a USER-STATED physical field ABSENT from the deck (the user confirmed it;
      an absent line means the solver silently uses its default)
    - a flag a POSTURE the spec names supplies (case_model.yaml `fixes`, e.g.
      iono_two_way_envelope) whose deck value differs, or which is absent from
      the deck: a posture is a stated decision expressed by NAME, so its flags
      are checked exactly as user-stated ones. Without this, expressing a case
      through a certified posture would remove those flags from the comparison
      and leave the certified envelope the one part of the deck no gate policed.
      A posture's GUARDED flags (`fixes_when`, e.g. layout_invariant's
      i_imp_det_sum under the IMEX Krylov core) are resolved the same way the
      generator resolves them, so a guarded key stays inside this comparison.
    - a checked keyword DUPLICATED in a deck (ambiguous; solver repeat-precedence
      is undocumented)
    - the solver input warmx.inp missing
    - i_grid of warmx.inp differing from grid.inp's (absent there = 1): the two
      decks take one code table (1 Cartesian, 2 terrain-following), so a
      difference is a run on the wrong mesh class, caught here before the
      solver's mesh checks refuse it at start-up
    - a RESTART the run directory cannot serve: `i_restart >= 1` with
      `nt_restart` 0 (an unresolved placeholder -- header.000000 is a pair no
      run writes) or naming a frame whose header.<ext>/vel.<ext> pair is not
      on disk here. The extension comes from the deck's own nt_restart token
      through the solver's grammar (fileop_subs.f ckpt_ext), so the gate
      opens exactly the file the leg would.
  COULD-NOT-CHECK (loud warning; never a pass, never a hard-fail):
    - a field with no deck location (`ranks` = mpirun -np N, not a deck key)
    - a DEFAULTED/DERIVED field absent from the deck (solver default; UNCHECKED)
    - a spec key that is not a recognized warmx keyword (cannot map)
    - content after the section-terminating blank line (the solver IGNORES it;
      on grid.inp only its one data_path line is admitted there), or a keyword indented past column 1 (the solver DOES parse it -- leading
      whitespace is only a separator -- but column 1 is the deck convention)
      -> surfaced so neither is silent

Coverage tiers (reported, for honesty about reach):
  A  = mapping seen in >=1 shipped/run-verified deck
  B  = source-confirmed: keyword is in the solver's input-label table (set_labels.f)
       but exercised by NO shipped example deck. Still hard-checked.

A clean run prints the could-not-check count, so a green report never hides
unverified coverage.

Chain-managed keys (--chain-managed, issue #206): on a MANAGED chain segment the
controller (chain_step.sh decide) owns i_restart / nt_restart / n_steps and rewrites
them in the deck before the gate runs, so comparing them against the confirmed spec
reports a drift on every segment -- including segment 1, whose n_steps is already
derived -- and blocks the launch. With the flag, a mismatch on exactly those three
keys is reported as a could-not-check line carrying both values instead of a
hard-fail; every other key, and every other policy (placeholder / absent /
duplicate / unknown key), is unchanged. The flag is passed only by the generated
chain-segment script; a single (unchained) run stays strict, so a wrong i_restart
is still caught there.

Usage: deck_check.py <run_dir> [--chain-managed]
Exit:  0 = no hard-fail (warnings allowed); 1 = hard-fail; 2 = usage/IO. Stdlib only.
"""
import json, sys, os, re, math

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from spec_check import val  # reuse spec value extraction (single source of truth)
# Parameter STRUCTURE (type / known) comes from EXACTLY ONE place: the
# case-setup schema, via schema_io. No second typed parameter list lives here.
sys.path.insert(0, os.path.join(HERE, "..", "..", "stages", "case-setup", "scripts"))
import schema_io
# The deck VALUE grammar comes from exactly one place too: validate_deck._num, the
# tree's measured reader for param_reader.f's token format -- Fortran d/D
# exponents AND the trailing c/k/m magnitude suffixes (param_reader.f read_params()), which
# a local float() cannot see. Without it every suffixed value ("nt_restart 12k",
# "n_steps 100k") compared as UNPARSEABLE and hard-failed the gate (issue #215).
# chain_step.sh's `fnum` sets the cross-stage-import precedent.
from validate_deck import _num

REL_TOL, ABS_TOL = 1e-6, 1e-12

_PARAMS = schema_io.get_parameters()
# Params compared as exact strings (binary masks; leading zeros significant) -- a
# per-parameter flag carried BY the schema, not a list maintained here.
_STRING_EXACT = {n for n, r in _PARAMS.items() if r.get("compare_as") == "string_exact"}

# Mesh-deck (grid.inp) keys are owned by the GRID stage, not the warmx.inp
# schema. This is a placement map (which deck a cross-file key lives in) -- NOT a
# type/default/required re-declaration. Mesh-only keys default to float compare.
MESH_DECK = "grid.inp"
MESH_ONLY = {"xL", "yL", "z1", "zL", "x0", "x1", "y0", "y1"}  # grid.inp only
CART_ONLY = {"xL", "yL", "z1"}             # live only in grid.inp
BOTH = {"Nx", "Ny", "Nz", "z0", "i_grid"}  # may live in both decks
# i_grid takes the solver's codes in both decks; grid.inp's default is 1.
I_GRID_CODES = {1: "Cartesian", 2: "terrain-following"}
MESH_I_GRID_DEFAULT = 1
NO_DECK = {"ranks"}                        # not a deck field at all -> could-not-check
# Keys the chain controller owns on a managed leg (chain_step.sh decide writes all
# three into the deck before the gate runs). Downgraded from hard-fail to
# could-not-check ONLY under --chain-managed; see the module docstring.
CHAIN_MANAGED = {"i_restart", "nt_restart", "n_steps"}


def is_known(key):
    """A recognized key: a warmx.inp label (schema) or a grid-owned mesh key."""
    return schema_io.is_known_label(key) or key in MESH_ONLY or key in BOTH


def is_int_key(key):
    """Integer compare iff the schema says so; mesh-only keys -> None -> float."""
    return schema_io.type_of(key) == "integer"


_EXAMPLE_KEYS = None


def example_keys():
    """Keys seen in any SHIPPED example deck -> tier A; else tier B (source-confirmed
    in the schema but exercised by no example). Coverage metadata, COMPUTED from the
    decks -- never a hand-maintained parameter list."""
    global _EXAMPLE_KEYS
    if _EXAMPLE_KEYS is not None:
        return _EXAMPLE_KEYS
    keys = set()
    # The example library of this checkout: deck_check imports its siblings from the
    # tree, so it runs inside one wherever the run directory lies.  WARMX_EXAMPLES
    # names another library in its place.
    root = os.environ.get("WARMX_EXAMPLES") or os.path.normpath(
        os.path.join(HERE, "..", "..", "examples"))
    if os.path.isdir(root):
        for d in sorted(os.listdir(root)):
            r = parse_inp(os.path.join(root, d, "warmx.inp"))
            if r:
                keys |= set(r["vals"])
    _EXAMPLE_KEYS = keys
    return keys

def _to_float(x):
    """A deck/spec value as a float, through the solver's own token grammar
    (validate_deck._num: Fortran d/D exponents plus a trailing c/k/m magnitude
    multiplier). Raises ValueError/TypeError on anything non-numeric, which
    compare() reports as UNPARSEABLE."""
    return float(_num(x))


def _to_int(x):
    s = str(x).strip()
    try:
        return int(s)              # exact for a plain integer string (no float collision)
    except ValueError:
        f = _to_float(s)
        if f == int(f):
            return int(f)
        raise ValueError("not an integer deck value: %r" % (x,))


# Token separators, exactly read_params/split_line's set (param_reader.f split_line()):
# space, tab, comma, CR. Leading separators are separators, not a "column 1" rule.
_SEPS = re.compile(r"[ \t,\r]+")

_ARRAY_BASES = None


def array_base(kw):
    """Plural-'s' array shorthand ('k_interfaces' -> ('k_interface', 9)).

    read_params (param_reader.f read_params()) fills <base>1..<base>N from ONE line
    when the keyword's stem names an array base. Returns (canonical_base, size)
    or (None, 0). Sizes come from the case-setup schema -- no list is kept here."""
    global _ARRAY_BASES
    if _ARRAY_BASES is None:
        _ARRAY_BASES = {n.lower(): (n, r["array_size"]) for n, r in _PARAMS.items()
                        if r.get("array_size", 1) > 1}
    low = kw.lower()
    if not low.endswith("s"):
        return (None, 0)
    return _ARRAY_BASES.get(low[:-1], (None, 0))


def parse_inp(path, mesh_deck=False):
    """Parse a .inp deck. Returns dict(vals, ph, ph_keys, dups, warns, nokey) or
    None if missing.  nokey lists the lines whose key is no keyword at all (an
    indented '#' line, a lone token), which main() judges by the deck.

    Honors the solver's input format (param_reader.f): separators are space,
    tab, comma and CR, so a keyword indented past column 1 IS parsed (leading
    whitespace is just a separator); a line yielding no token TERMINATES the
    section (everything after is ignored); '#' opens a comment only at byte 1;
    a plural-'s' keyword fills a whole array from one line. A value token
    starting with '<' is a remaining placeholder. Indented keywords (a
    convention breach, not a silent drop) and post-blank content are surfaced
    as warnings; on a mesh deck (mesh_deck True) the one data_path line
    grid_generation reads after that blank line is not."""
    if not os.path.isfile(path):
        return None
    base = os.path.basename(path)
    vals, ph, ph_keys, dups, warns, nokey = {}, [], set(), [], [], []
    seen_blank = False
    with open(path) as f:
        for i, raw in enumerate(f, 1):
            line = raw.rstrip("\n")
            if _SEPS.sub("", line) == "":   # blank OR separators only -> scan ends
                seen_blank = True
                continue
            if seen_blank:  # solver ignores everything past the terminating line
                s = line.strip()
                if mesh_deck and _SEPS.split(s)[0].lower() == "data_path":
                    continue
                if not s.startswith("#"):
                    warns.append(f"{base}:{i}: content AFTER the section-terminating blank line is IGNORED by the solver: {s[:60]}")
                continue
            if line.startswith("#"):        # '#' is a comment only at byte 1
                continue
            toks = [t for t in _SEPS.split(line) if t]
            if not toks:
                continue
            if toks[0].startswith("#"):
                nokey.append(f"{base}:{i}: '#' opens a comment only in column 1 -> the reader takes this indented line as a keyword: {line.strip()[:60]}")
                continue
            if line[:1].isspace():
                warns.append(f"{base}:{i}: keyword indented past column 1 -> the solver PARSES it (whitespace is a separator), but column 1 is the deck convention: {line.strip()[:60]}")
            if toks[0].startswith("<"):  # placeholder/TODO in the KEYWORD (col-1) position (incl. a bare <...> stub)
                ph.append(f"{base}:{i}: {line.strip()[:70]}"); ph_keys.add(toks[0])
                continue
            if len(toks) < 2:
                if not schema_io.is_known_label(toks[0]) and not array_base(toks[0])[0]:
                    nokey.append(f"{base}:{i}: '{toks[0]}' is a lone token that names no parameter")
                continue
            kw, vraw = toks[0], toks[1]
            if vraw.startswith("<"):  # placeholder in the VALUE position (a trailing-comment <...> is NOT flagged)
                ph.append(f"{base}:{i}: {line.strip()[:70]}"); ph_keys.add(kw)
                continue
            bname, nmax = array_base(kw)
            if bname:
                # one line fills <base>1..<base>N; a token with no digit is
                # skipped by the solver (param_reader.f read_params()), a surplus one warns
                n = 0
                for t in toks[1:]:
                    if not re.search(r"\d", t):
                        continue
                    if n >= nmax:
                        warns.append(f"{base}:{i}: extraneous value '{t}' in list {kw} (array size {nmax}) -> the solver warns and drops it")
                        continue
                    n += 1
                    ek = f"{bname}{n}"
                    if ek in vals:
                        dups.append(ek)
                        continue
                    vals[ek] = t
                continue
            if kw in vals:
                dups.append(kw)
                continue
            vals[kw] = vraw
    return {"vals": vals, "ph": ph, "ph_keys": ph_keys, "dups": dups, "warns": warns,
            "nokey": nokey}


# The case model's generated stdlib-JSON mirror: the posture/package `fixes` this
# gate expands `packages` through. Read defensively -- a tree without the mirror
# (or with a reshaped one) simply checks nothing extra, exactly the pre-posture
# behaviour, rather than failing the gate on an infrastructure problem.
_MODEL_JSON = os.path.join(HERE, "..", "..", "stages", "case-setup", "case_model.json")


def posture_fixes(packages, resolved=None, notes=None):
    """{flag: (value, package_name)} for every flag the named packages FIX.

    A `packages` entry stands for a bundle the generator writes into the deck as
    ordinary records (`gen_deck.py`), so the flags are as much a part of the
    confirmed case record as an explicit `physical_decisions` entry -- they are
    simply stated by NAME. Plain fixes resolve in `packages` list order (later
    names win) and every guarded group resolves afterwards, mirroring
    model_io.resolve's two passes exactly -- a guarded fix therefore wins over a
    plain one whatever the list order (validate_model refuses a pair that would
    exercise the difference). A package the model does not know contributes
    nothing here (spec_check is the gate that names it).

    `resolved` is the spec's own flag values, needed for the GUARDED groups
    (`fixes_when`): a group applies only when its `when` clause holds for the
    resolved selection, so it is evaluated in a second pass against the spec
    values updated with the plain fixes -- exactly the order the resolver uses.
    Without this pass a guarded key (i_imp_det_sum under layout_invariant) would
    reach the deck through the generator and then leave the run gate's
    spec-vs-deck comparison, which is a coverage regression relative to a spec
    that states the flag outright.

    `notes` is a list this function APPENDS to when it cannot resolve what it is
    supposed to compare -- an unreadable model mirror, an unimportable model_io,
    a guard that does not evaluate, a package name the mirror does not carry.
    Every one of those narrows the checked set, so each goes to the caller's
    could-not-check channel (loud warning, never a pass, never a hard-fail)
    instead of silently shrinking the gate the docstring above says this
    function exists to widen."""
    out = {}
    if notes is None:
        notes = []
    named = list(packages or [])
    try:
        with open(_MODEL_JSON) as f:
            pk = json.load(f)["axes"]["packages"]
        recs = dict(pk.get("options") or {})
        recs.update(pk.get("sub_options") or {})
    except Exception as e:                # missing / unreadable / reshaped mirror
        if named:
            notes.append(f"posture expansion skipped: case_model.json unreadable "
                         f"({e}) -- {len(named)} package name(s) contributed no "
                         f"checked flags")
        return out
    unknown = [n for n in named if n not in recs]
    if unknown:
        notes.append("package name(s) absent from case_model.json, so their flags "
                     "are unchecked: " + ", ".join(sorted(unknown)))
    for name in named:
        for flag, v in ((recs.get(name) or {}).get("fixes") or {}).items():
            out[flag] = (v, name)
    guarded = [(n, g) for n in named
               for g in ((recs.get(n) or {}).get("fixes_when") or [])]
    try:
        # the resolver's own comparison semantics (default-aware, numeric through
        # the deck grammar) rather than a second implementation here
        import model_io
    except Exception as e:                # a tree without the case-setup scripts
        if guarded:
            keys = sorted(set(f for _n, g in guarded for f in (g.get("fixes") or {})))
            notes.append(f"model_io unavailable ({e}): the guarded posture key(s) "
                         f"{', '.join(keys)} are unchecked")
        return out
    merged = dict((k, v) for k, v in (resolved or {}).items() if v is not None)
    merged.update(dict((f, v) for f, (v, _s) in out.items()))
    for name, grp in guarded:
        cond = grp.get("when") or {}
        try:
            holds = model_io._when_holds(cond, merged)
        except Exception as e:
            keys = sorted(grp.get("fixes") or {})
            notes.append(f"posture '{name}' guard {cond} is not evaluable ({e}): "
                         f"its guarded key(s) {', '.join(keys)} are unchecked")
            continue
        if holds:
            for flag, v in (grp.get("fixes") or {}).items():
                out[flag] = (v, name)
    return out


# ---------------------------------------------------------------------------
# The restart pair the deck names (issue #336 review).
# ---------------------------------------------------------------------------
# A deck with `i_restart >= 1` opens ONE checkpoint frame, named by its own
# nt_restart token, before it integrates anything: init.f calls
# ckpt_ext(nt_restart, mult_restart, restart_ext), and mult_restart comes only
# from the magnitude letter on that token (param_reader.f), so the frame
# the reader addresses is a pure function of the deck -- this deck's nt_scale
# does not enter it (that key names the frames this leg WRITES).  The grammar
# is the tree's one copy, fileop_subs.f ckpt_ext: i6.6 of the value on the
# unsuffixed family, i5.5 of the digits plus c/k/m on the suffixed one, so
# `nt_restart 8248` addresses header.008248/vel.008248 and `nt_restart 12k`
# addresses header.00012k/vel.00012k.
#
# Two ways a submit-ready directory fails on that read, neither of which any
# gate saw before: nt_restart left at the placeholder 0 (a two-way arm shipped
# before its trunk's first frame index is known -- header.000000 never exists,
# because the fresh-start path writes a slice and no checkpoint), and a frame
# index that is simply not on disk here.  Both are refused at the launch path,
# where the run directory is in hand, rather than one mpirun later.
_NT_TOKEN = re.compile(r"^(\d+)([ckm]?)$")


def restart_ext(token):
    """The checkpoint extension the solver would open for deck token `token`.

    Returns None when the token is not one the reader can address at all (a
    non-numeric token, an unsupported magnitude letter, or a field wider than
    the six characters ckpt_ext writes into).
    """
    m = _NT_TOKEN.match(str(token).strip())
    if not m:
        return None
    digits, suf = m.group(1), m.group(2)
    ext = ("%05d%s" % (int(digits), suf)) if suf else ("%06d" % int(digits))
    return ext if len(ext) == 6 else None


def restart_pair_findings(run, deck):
    """Hard-fail lines for a deck that restarts from a frame this directory
    does not hold. Empty for a fresh-start deck (i_restart 0) and for a deck
    whose named pair is present."""
    if not deck:
        return []
    vals = deck["vals"]
    if "i_restart" not in vals:
        return []
    try:
        i_restart = _to_int(vals["i_restart"])
    except (TypeError, ValueError):
        return []                  # the value comparison reports the bad token
    if i_restart < 1:
        return []
    tok = vals.get("nt_restart")
    if tok is None:
        return ["i_restart %d with NO nt_restart in the deck: the solver "
                "defaults it to 0 and would open header.000000/vel.000000, "
                "which no run ever writes (the fresh-start path writes a "
                "slice and no checkpoint) -- state the trunk frame this leg "
                "branches from" % i_restart]
    try:
        nt = _to_int(tok)
    except (TypeError, ValueError):
        return ["i_restart %d with nt_restart '%s', which is not a step token "
                "the restart reader can address (digits, optionally with a "
                "c/k/m magnitude letter)" % (i_restart, tok)]
    if nt == 0:
        return ["i_restart %d with nt_restart 0: the branch step is an "
                "unresolved PLACEHOLDER, so the leg would open "
                "header.000000/vel.000000 -- a pair no run writes (the "
                "fresh-start path writes a slice and no checkpoint) -- and "
                "abort on the restart read. Resolve nt_restart to the trunk "
                "frame this leg branches from (the newest committed "
                "header.<ext> in the trunk's run directory) and regenerate "
                "the deck before launching" % i_restart]
    ext = restart_ext(tok)
    if ext is None:
        return ["i_restart %d with nt_restart '%s': the restart reader "
                "rebuilds a six-character extension (i6.6, or i5.5 plus a "
                "c/k/m letter, fileop_subs.f ckpt_ext), which this token "
                "does not produce" % (i_restart, tok)]
    missing = [f for f in ("header.%s" % ext, "vel.%s" % ext)
               if not os.path.isfile(os.path.join(run, f))]
    if not missing:
        return []
    have = sorted(f[7:] for f in os.listdir(run)
                  if f.startswith("header.")) if os.path.isdir(run) else []
    have = [e for e in have
            if os.path.isfile(os.path.join(run, "vel.%s" % e))]
    hint = (" -- committed frames here: %s" % ", ".join(have[-6:])) if have \
        else " -- this directory holds no committed checkpoint frame"
    return ["i_restart %d nt_restart %s addresses header.%s/vel.%s, and %s "
            "%s not in %s: the leg would abort on the restart read%s"
            % (i_restart, tok, ext, ext, " and ".join(missing),
               "is" if len(missing) == 1 else "are", run, hint)]


def _deck_value(d, key):
    """The token a parsed deck states for `key`, matched case-insensitively
    as read_params matches it, or None."""
    for k, v in d["vals"].items():
        if k.lower() == key.lower():
            return v
    return None


def i_grid_findings(warmx, mesh, warn):
    """Hard-fails for the class of the two decks: warmx.inp's i_grid against
    grid.inp's (absent there = 1), one code table for both.  Nothing is
    compared when either deck is absent or warmx.inp states no i_grid (the
    validator refuses that deck); a code outside the table is named."""
    if warmx is None or mesh is None:
        return []
    w_tok = _deck_value(warmx, "i_grid")
    if w_tok is None:
        warn.append("i_grid: absent from warmx.inp, so its class is not "
                    "compared with grid.inp's")
        return []
    m_tok = _deck_value(mesh, "i_grid")
    try:
        w = _to_int(w_tok)
        m = MESH_I_GRID_DEFAULT if m_tok is None else _to_int(m_tok)
    except (TypeError, ValueError):
        return ["i_grid UNPARSEABLE (warmx.inp %r, %s %r)" % (w_tok, MESH_DECK, m_tok)]
    out = []
    for fn, v in (("warmx.inp", w), (MESH_DECK, m)):
        if v not in I_GRID_CODES:
            out.append("i_grid %d in %s is no class of the code table (%s)"
                       % (v, fn, ", ".join("%d %s" % kv
                                          for kv in sorted(I_GRID_CODES.items()))))
    if not out and w != m:
        out.append("i_grid MISMATCH: warmx.inp states %d (%s) but %s builds %d (%s%s) "
                   "-- the solver would read the mesh as the wrong class"
                   % (w, I_GRID_CODES[w], MESH_DECK, m, I_GRID_CODES[m],
                      "" if m_tok is not None else ", its default"))
    return out


def provenance(spec, key):
    pd = spec.get("physical_decisions", {})
    if key in pd:
        return pd[key].get("provenance")
    if key in spec.get("mechanical_params", {}):
        return "derived"  # the whole mechanical block is derived
    return None


def candidate_files(key):
    if key in CART_ONLY:
        return [MESH_DECK]
    if key in BOTH:
        return ["warmx.inp", MESH_DECK]
    return ["warmx.inp"]


def compare(key, spec_v, deck_v):
    """(ok, detail). Exact for int/enum + string; float-tolerant otherwise.
    Both sides parsed with the same numeric reader (incl. Fortran d/D exponents)."""
    if key in _STRING_EXACT:
        a, b = str(spec_v).strip(), str(deck_v).strip()
        return a == b, f"spec='{a}' deck='{b}'"
    if is_int_key(key):
        try:
            return _to_int(spec_v) == _to_int(deck_v), f"spec={spec_v} deck={deck_v}"
        except (TypeError, ValueError):
            return False, f"UNPARSEABLE int (spec={spec_v!r} deck={deck_v!r})"
    try:
        a, b = _to_float(spec_v), _to_float(deck_v)
    except (TypeError, ValueError):
        return False, f"UNPARSEABLE (spec={spec_v!r} deck={deck_v!r})"
    return math.isclose(a, b, rel_tol=REL_TOL, abs_tol=ABS_TOL), f"spec={spec_v} deck={deck_v}"


def main():
    # No argparse (stdlib-minimal, and the positional contract predates the flag):
    # scan argv for the one recognized option and require exactly one run dir.
    opts = [a for a in sys.argv[1:] if a.startswith("-")]
    pos = [a for a in sys.argv[1:] if not a.startswith("-")]
    if len(pos) != 1 or set(opts) - {"--chain-managed"}:
        sys.stderr.write(__doc__); return 2
    chain_managed = "--chain-managed" in opts
    run = pos[0]
    specpath = os.path.join(run, "case-spec.json")
    try:
        spec = json.load(open(specpath))
    except Exception as e:
        sys.stderr.write(f"deck_check: cannot read {specpath}: {e}\n"); return 2

    decks = {}
    for fn in ("warmx.inp", MESH_DECK):
        d = parse_inp(os.path.join(run, fn), mesh_deck=(fn == MESH_DECK))
        if d is not None:
            decks[fn] = d

    placeholders, hard, warn, matched = [], [], [], []

    for fn, d in decks.items():
        placeholders += d["ph"]
        warn += d["warns"]

    # warmx.inp is the solver's actual input -> required. grid.inp checked only
    # if present (else its exclusive fields hit the absent-field policy).
    if "warmx.inp" not in decks:
        hard.append("required deck file MISSING: warmx.inp (the solver input)")
    hard += i_grid_findings(decks.get("warmx.inp"), decks.get(MESH_DECK), warn)

    # The restart pair the deck names must be ON DISK here.  This is a check of
    # the deck against the RUN DIRECTORY, not against the spec, so it is not a
    # spec drift and --chain-managed does not relax it: on a managed segment the
    # controller writes the token of a frame it has just verified is committed,
    # so a managed leg passes for the same reason an operator-staged one does.
    hard += restart_pair_findings(run, decks.get("warmx.inp"))

    # UNKNOWN-KEY rejection: a key of warmx.inp that names no solver label stops
    # a stepping program before its first step (input_processing.f input()).
    # grid.inp's keys belong to grid_generation's own table (checked by
    # stages/grid/scripts/check_grid_inp.py); its key-less lines only warn here.
    for fn, d in decks.items():
        if fn == "warmx.inp":
            hard += [f"{x}: a stepping program refuses the deck" for x in d["nokey"]]
            for kw in d["vals"]:
                if not schema_io.is_known_label(kw):
                    hard.append(f"keyword '{kw}' in warmx.inp names no parameter: "
                                f"a stepping program refuses the deck")
        else:
            warn += d["nokey"]

    keys = list(spec.get("physical_decisions", {}).keys())
    keys += [k for k in spec.get("mechanical_params", {}).keys() if k != "provenance"]
    stated_keys = set(keys)

    # POSTURE EXPANSION: a `packages` name that carries `fixes` in the case model
    # states those flags by name. Bring them into the checked set so the deck is
    # policed on exactly the same flags whether the spec spells the envelope out
    # or names the posture -- otherwise the shorter, certified spelling would be
    # the weaker gate. A flag the spec ALSO states is compared against the
    # posture here (the two records must agree; gen_deck refuses the pairing when
    # they do not) and then checked against the deck by its own spec entry.
    posture_notes = []
    fixes = posture_fixes(spec.get("packages"),
                          dict((k, val(spec, k)) for k in stated_keys),
                          notes=posture_notes)
    for n in posture_notes:
        warn.append(n)
    posture_only = {}
    for k in sorted(fixes):
        v, src = fixes[k]
        if k in stated_keys:
            ok, detail = compare(k, v, val(spec, k))
            if not ok:
                hard.append(f"posture '{src}' fixes {k} {v} but the spec also states "
                            f"{val(spec, k)} -- the case record contradicts itself "
                            f"(drop the posture or the explicit value)")
            continue
        posture_only[k] = (v, src)
        keys.append(k)
    spec_keys = set(keys)

    def spec_value(key):
        return posture_only[key][0] if key in posture_only else val(spec, key)

    def spec_prov(key):
        # a posture's flag is a stated decision: absent from the deck is a
        # hard-fail, exactly as for a user-stated field
        return "user-stated" if key in posture_only else provenance(spec, key)

    # duplicate keywords: hard-fail if a CHECKED keyword is repeated; else warn.
    for fn, d in decks.items():
        for kw in set(d["dups"]):
            if kw in spec_keys:
                hard.append(f"duplicate keyword '{kw}' in {fn} (ambiguous; solver repeat-precedence undocumented)")
            else:
                warn.append(f"duplicate keyword '{kw}' in {fn} (not spec-checked, but an authoring smell)")

    for key in keys:
        sv = spec_value(key)
        prov = spec_prov(key)
        tier = ("posture:%s" % posture_only[key][1]) if key in posture_only else (
            "A" if key in example_keys() else "B(src-confirmed)")
        if key in NO_DECK:
            warn.append(f"{key}: no deck location (mpirun -np N, not a deck key)")
            continue
        if not is_known(key):
            warn.append(f"{key}: NOT a recognized warmx keyword (cannot map -> UNCHECKED; spec typo?)")
            continue
        if any(key in decks[fn]["ph_keys"] for fn in decks):  # placeholder value -> already hard-failed
            continue
        cfiles = candidate_files(key)
        found = [fn for fn in cfiles if fn in decks and key in decks[fn]["vals"]]
        if not found:
            if prov == "user-stated":
                # A posture's flag is stated by NAME, so it takes the same policy
                # and the same message, with the supplying posture appended.
                why = (f" -- supplied by the posture '{posture_only[key][1]}' the spec "
                       f"names, so the deck does not run that posture"
                       if key in posture_only else "")
                hard.append(f"user-stated field '{key}' ABSENT from deck "
                            f"({'/'.join(cfiles)}) -> solver would use its default "
                            f"(silent physics change){why}")
            else:
                warn.append(f"{key}: absent from deck ({prov} -> solver default, UNCHECKED)")
            continue
        for fn in found:
            dv = decks[fn]["vals"][key]
            ok, detail = compare(key, sv, dv)
            if ok:
                matched.append(f"{key} [{tier}] in {fn}: {detail}")
            elif chain_managed and key in CHAIN_MANAGED:
                warn.append(f"{key}: CHAIN-MANAGED (spec={sv} deck={dv}) - the chain "
                            f"controller owns this key on a managed leg "
                            f"(chain_step.sh decide); not a spec drift")
            elif key in posture_only:
                hard.append(f"MISMATCH {key} [{tier}] in {fn}: {detail} -- the deck "
                            f"departs from the posture '{posture_only[key][1]}' the spec "
                            f"names (drop the posture and state the flag, or fix the deck)")
            else:
                hard.append(f"MISMATCH {key} [{tier}] in {fn}: {detail}")

    hardfail = bool(placeholders) or bool(hard)
    print(f"DECK CHECK: {run}")
    print(f"  matched={len(matched)}  hard-fail={len(hard)}  "
          f"placeholder={len(placeholders)}  could-not-check={len(warn)}")
    if placeholders:
        print("  REMAINING PLACEHOLDERS (hard-fail):")
        for p in placeholders:
            print(f"    <!> {p}")
    for m in matched:
        print(f"    [OK]        {m}")
    for h in hard:
        print(f"    [HARD-FAIL] {h}")
    if warn:
        print("  COULD NOT CHECK / warnings (not a pass, not a hard-fail):")
        for w in warn:
            print(f"    [CNC] {w}")
    print("  >>> RESULT:",
          "HARD-FAIL (deck does not match the confirmed spec, or names a restart this directory cannot serve)" if hardfail
          else (f"PASS (with {len(warn)} could-not-check field(s))" if warn else "PASS (deck matches spec)"))
    return 1 if hardfail else 0


if __name__ == "__main__":
    sys.exit(main())
