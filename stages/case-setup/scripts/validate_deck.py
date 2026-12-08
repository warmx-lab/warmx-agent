#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
validate_deck.py  --  schema-driven validation of a warmx.inp deck.

Every rule is read from warmx_inp_schema.yaml (required_logic, value_checks,
bc_pairings, slice_diagnostic). NOTHING is re-hardcoded here.
Each violation names the rule, the parameter, and the expected value -- a
code-enforced gate, not a prose check.

It enforces:
  * unknown-keyword rejection: a key that names no solver label (a scalar, or
    an array element 1..N without a leading zero, or the plural <base>s of a
    list line), which a stepping program refuses (input_processing.f input())
  * value checks (enum / min / max) from the schema
  * required fields: the unconditional set + conditional promotions, minus the
    conditional demotions -- conditions evaluated against the deck's flag values
  * group rules: n_steps-or-t_finish, the wave source's one-of groups,
    cadence XOR (n_skip_* vs t_skip_*)
  * the rules keyed on the staged background.neutral: the schema's file-derived
    fields (its form, column or lattice; its gravity law, default, stated or
    zero; its #records and whether they state u and v) are filled from line 1
    and the preamble of the background.neutral beside the deck, read through
    skill/stages/assimilation/scripts/wind_file.py; where none is staged a rule
    whose verdict depends on a field is a could-not-check NOTE
    (background_fields(), _file_verdict())
  * BC face-flag pairings (periodic/inflow must match)
  * the grid class: the deck's i_grid (a required key) equal to the class of
    its mesh deck grid.inp (absent there reads 1), which
    check_grid.f check_grid() requires of grid.dat at load (check_grid_class())
  * slice output vs the domain bounds (mesh units / metres), the lower face
    being the solver's lower end too, and, where the mesh deck or the built
    vertex list places the axis, vs its last interior cell centre
    (slice_request.f slc_resolve()); contiguous fill, preferring the
    real-coordinate form
  * the box and station coordinates vs the interior cell-centre range on
    which region_output.f reg_resolve() resolves them (check_region_positions())
  * parse parity with param_reader.f: every value token is checked against
    the Fortran list-directed grammar the solver's unguarded internal read
    accepts, so a token that would abort the run is a violation here (issue #32)
  * the load's refusals that read a staged input (issue #968): the wind
    ramp's mask against the highest terrain node zb_top of grid.dat, the
    terrain wall forcing against the 240-byte block of a lattice
    background.neutral, the #records of a column background.neutral outside
    their class and with u and v under the wind ramp, and a background.neutral
    the reader stops on -- applied with the solver's sentence where the deck's
    directory holds the input or its path is given (staged_findings())

Beside violations and warnings it prints NOTES -- informational only, never
part of the verdict: the internal-tier keys the deck overrides, and the
COULD-NOT-CHECK channel, which carries the georeference a terrain run adopts
from its grid.dat header (issue #314) -- a requirement the mesh may satisfy,
so refusing the deck for it would be an over-refusal -- each load refusal of
issue #968 whose staged input is absent or unreadable, naming the input it
reads (the gas-constant refusal of the wall forcing is named there unless the
staged composition table has one row: it reads a composition ladder this
program does not form), and each rule keyed on background.neutral where no
file is staged.

Usage:  validate_deck.py <warmx.inp> [grid.inp]
                         [--grid grid.dat] [--neutral background.neutral]
        validate_deck.py -h | --help          (prints this block)
The second argument is the mesh deck grid.inp (it defaults to the grid.inp
beside the deck, or up the bounded ancestor walk of _mesh_deck(); the
class and slice rules are skipped when no mesh deck is found, with a note).  It supplies the
class the deck's i_grid must equal, the domain bounds the slice rules are
checked against and, when it selects i_grid 2 and i_topo 1 (an elevation data
set), the georeference a terrain run adopts from its grid.dat header.  The
mesh deck's own key table and refusals belong to
stages/grid/scripts/check_grid_inp.py.  A VALID run prints the record count it
checked and the rule families it applied.
The staged inputs default to the files of the solver's names in the deck's own
directory (a staged run directory); --grid and --neutral name them elsewhere.
No ancestor is searched for them.
Exit:   0 = valid (and for --help) ; 1 = violations ; 2 = usage/IO.
Needs schema_io (PyYAML, or the committed JSON mirror when PyYAML is absent).
"""
import os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_dims
import schema_io

# Fortran d/D double-precision exponent -> python 'e', allowing a mantissa that
# ends in '.' (1.d5), a leading sign, and either case (2.D-3).
_DEXP = re.compile(r'(?<=[\d.])[dD](?=[+-]?\d)')
_MULT = {'c': 100, 'k': 1000, 'm': 1000000}

# --------------------------------------------------------------------------
# The solver's token grammar, mirrored exactly (param_reader.f).
# --------------------------------------------------------------------------
# read_params hands every value token to an UNGUARDED list-directed internal
# read (the scalar and the plural path of param_reader.f read_params() --
# no iostat=, no err=),
# so a token the Fortran list read rejects is a run-time abort ("Bad real number
# in item 1 of list input"), not a warning. The grammar below is the measured
# gfortran acceptance set: optional sign, digits with an optional '.', an
# E/e/D/d/Q/q exponent OR a bare signed-digit exponent (1.0+3 == 1.0e3). The
# repeat form r*value and the '/' terminator are the two list-directed quirks
# the solver inherits. Python-only forms (1_0) are deliberately rejected.
_FREAL = re.compile(r'^([+-]?(?:\d+(?:\.\d*)?|\.\d+))'
                    r'(?:[EeDdQq]([+-]?\d+)|([+-]\d+))?$')
_FREPEAT = re.compile(r'^(\d+)\*(.*)$')
_FNONFIN = re.compile(r'^[+-]?(?:nan|inf(?:inity)?)$', re.I)


def _solver_token(tok, digit_guard=True):
    """Mirror one deck value token as read_params handles it.

    Returns (status, value, note):
      'skip'  - no digit anywhere; the plural branch's digit guard
                (param_reader.f read_params()) drops the token silently.
                Only reachable with digit_guard=True: the SCALAR path has no
                such guard.
      'ok'    - a value the list read accepts (value is the parsed number).
      'quirk' - accepted only through a list-directed quirk that leaves the
                variable at its previous value (r*<null>, a leading '/').
      'abort' - digit-bearing (or scalar-path) and NOT acceptable: the solver's
                list read aborts here.
    The magnitude suffix is stripped when the last character is a LOWERCASE
    c/k/m (the scalar and the plural select case of
    param_reader.f read_params() have lowercase arms only),
    which is what makes 'z=44km' -> 'z=44k' -> abort and '24K' -> abort. One
    token is stripped once; the solver strips field 2 of a plural line twice
    (once in the scalar preprocessing, once per token), so a doubled suffix
    there ('k_interfaces 100kk') is reported as a parse violation although the
    solver would read it as 100000 -- the conservative direction, and no deck
    writes that form.
    """
    note = ''
    if digit_guard and not re.search(r'\d', tok):
        return ('skip', None, '')
    mult, body = 1, tok
    if body[-1:] in _MULT:
        mult, body = _MULT[body[-1]], body[:-1]
    if '/' in body:                       # list-directed value separator
        head = body.split('/', 1)[0]
        if head == '':
            return ('quirk', None,
                    "a leading '/' ends the list read: the parameter keeps "
                    "its previous value")
        note = "characters from '/' on are ignored by the list read"
        body = head
    m = _FREPEAT.match(body)
    if m:
        if m.group(2) == '':
            return ('quirk', None,
                    "the repeat form '%s' supplies a null value: the "
                    "parameter keeps its previous value" % tok)
        note = "list-directed repeat form '%s' supplies one value" % tok
        body = m.group(2)
    mr = _FREAL.match(body)
    if mr:
        # normalize the Fortran exponent forms python's float() does not read:
        # the D/Q exponent letters and the bare-sign exponent (1.0+3 == 1.0e3)
        exp = mr.group(2) if mr.group(2) is not None else mr.group(3)
        f = float(mr.group(1) + ('e' + exp if exp is not None else '')) * mult
        if exp is None and f == int(f) and mr.group(1).lstrip('+-').isdigit():
            return ('ok', int(f), note)
        return ('ok', f, note)
    if _FNONFIN.match(body):
        return ('ok', float(body) * mult,
                'the list read accepts a non-finite value here')
    return ('abort', None, note)


def _num(tok):
    """Parse a deck value token: Fortran d/D exponents and a trailing c/k/m multiplier."""
    s = str(tok).strip()
    mult = 1
    if s and s[-1] in _MULT and not s[-1].isdigit():
        # only strip the suffix if what precedes it is numeric
        body = s[:-1]
        try:
            float(_DEXP.sub('e', body))
            mult, s = _MULT[s[-1]], body
        except ValueError:
            pass
    f = float(_DEXP.sub('e', s)) * mult
    return int(f) if f == int(f) and 'e' not in s.lower() and '.' not in s else f


_CANON = None


def _schema_name(name):
    """The schema's own case of a parameter name (a scalar or an array base),
    or None."""
    global _CANON
    if _CANON is None:
        _CANON = {n.lower(): n for n in schema_io.get_parameters()}
    return _CANON.get(name.lower())


def canon(kw):
    """Map a deck keyword to its schema-canonical case (the solver matches
    case-insensitively and exactly, param_reader.f read_params()).
    Handles array elements (SLC_XY_Z3 -> slc_xy_z3).  A bare array base, an
    element with a leading zero and an element past the array's end name no
    label: they, like every unknown keyword, are returned unchanged (and
    later flagged unknown)."""
    P = schema_io.get_parameters()
    name = _schema_name(kw)
    if name is not None and P[name].get('array_size', 1) <= 1:
        return name
    m = re.match(r'^([a-z_].*?)([1-9]\d*)$', kw.lower())
    if m:
        base = _schema_name(m.group(1))
        if base is not None and \
                1 < P[base].get('array_size', 1) and \
                int(m.group(2)) <= P[base]['array_size']:
            return base + m.group(2)
    return kw


_SEPS = re.compile(r'[ \t,\r]+')       # param_reader.f separators
_DIGIT = re.compile(r'\d')             # the plural fill's digit guard (param_reader.f read_params())


def _clamp_tokens(line):
    """Mirror split_line's record buffers: a new element starts only while
    fewer than 30 elements and fewer than 199 stored characters have been
    taken, and character storage stops at 200 -- the boundary token is
    TRUNCATED, later tokens are scanned but never stored.  Returns
    (stored_tokens, lost) where lost lists (raw, stored_or_None) for every
    token the solver would truncate or drop."""
    stored, lost, i_string = [], [], 0
    for t in [t for t in _SEPS.split(line) if t]:
        if len(stored) >= 30 or i_string >= 199:
            lost.append((t, None))
            continue
        room = 200 - i_string
        keep = t[:room]
        if keep != t:
            lost.append((t, keep))
        stored.append(keep)
        i_string += len(keep)
    return stored, lost


def record_overflow(line):
    """True when split_line (param_reader.f split_line()) would truncate or drop any
    token of this record. The single clamp authority: the deck emitters
    (gen_template.deck_record) call it so an emitted record can never disagree
    with the verdict parse_deck reaches on the same text."""
    return bool(_clamp_tokens(line)[1])


def parse_deck(path, solver_deck=True):
    """Return dict(present={name:value}, dups, placeholders, warns, fails).

    solver_deck is True for a deck the solver reads through its parameter
    table (warmx.inp): a line whose key names no parameter there is refused by
    a stepping program, so an indented '#' line and a lone unknown token are
    failures.  A mesh deck (solver_deck False, grid.inp) is read by
    grid_generation through the same read_params with its own label table,
    which refuses a key that names no parameter and a key with no value
    (grid_keys.f gkey_read()): an indented '#' line and a lone token are
    failures there too.  On a repeated key of the mesh deck the last record
    holds, as read_params stores it, and the key is listed in 'dups'; the
    solver deck keeps its first record (a duplicate there is refused).

    Mirrors read_params/split_line (param_reader.f) as measured:
      * separators are space, tab, COMMA and CR; leading separators are just
        separators, so an INDENTED keyword IS parsed by the solver;
      * a line yielding no token (blank, or separators only) terminates the
        WHOLE scan -- everything after it is invisible to the solver;
      * '#' starts a comment only at byte 1 of the line;
      * a final line with no trailing newline is dropped by the reader;
      * keyword matching is case-insensitive (keys are stored in
        schema-canonical case), with magnitude suffixes and the plural-'s'
        array shorthand handled per token by _solver_token.
    A record that overruns split_line's 30-element / 200-character buffers is
    judged by WHAT is lost (issue #212): a lost digit-bearing field on a plural
    line is a lost array element (the fill skips every non-digit field,
    param_reader.f read_params()) and a truncated keyword/value field is the parsed
    record itself, so both classes are hard failures; trailing annotation is
    never examined by the solver on either path (the scalar path reads field 2
    and moves to the next record, param_reader.f read_params()), so that class is a
    warning even when the overrun sits on a plural line.
    'fails' carries the hard parse violations (tokens the solver's list read
    refuses, valueless keywords); validate() merges them into its violations.
    A token is only judged when its keyword is a real solver label: an
    unmatched keyword's value is never read at all, so it draws the
    unknown-keyword violation rather than a parse violation.
    'records' counts the lines the reader consumes AS records -- every line
    that yields a token before the section-terminating blank -- which is the
    number a summary line reports, and is not len(present): a plural-'s' line
    is one record that fills several array elements, and a duplicate or
    unknown keyword is a record that stores no new entry.
    """
    present, dups, ph, warns, fails = {}, [], [], [], []
    records = 0
    seen_blank = False
    base = os.path.basename(path)
    P = schema_io.get_parameters()
    with open(path, encoding='utf-8', errors='replace') as f:
        raws = f.readlines()
    for i, raw in enumerate(raws, 1):
        line = raw.rstrip('\n')
        if _SEPS.sub('', line) == '':
            seen_blank = True
            continue
        if seen_blank:
            # a mesh deck's one admitted trailer: grid_generation reads the
            # data_path line after the blank line that ends the keyword block
            # (grid_keys.f gkey_prescan())
            trailer = _SEPS.split(line.strip())
            if not solver_deck and trailer[0].lower() == 'data_path':
                continue
            if not line.lstrip().startswith('#'):
                warns.append('%s:%d: content after the section-terminating '
                             'blank line is IGNORED' % (base, i))
            continue
        if line.startswith('#'):           # comment: only at byte 1
            continue
        if not raw.endswith('\n'):
            fails.append("%s:%d: the last line has no trailing newline -- the "
                         "reader drops it (split_line hits end-of-file before "
                         "the record ends), so this keyword never reaches the "
                         "solver" % (base, i))
            continue
        toks, lost = _clamp_tokens(line)
        if not toks:
            continue
        records += 1
        kw = toks[0]
        # plural-'s' array shorthand: name (case-insensitively) ends in 's' and
        # its stem is an array base (param_reader.f read_params()). Derived here,
        # ahead of the clamp verdict, because the verdict depends on whether
        # the dropped fields are array ELEMENTS or trailing annotation.
        mlist = re.match(r'^(.*?)s$', kw, re.I)
        bname = _schema_name(mlist.group(1)) if mlist else None
        nmax = P.get(bname, {}).get('array_size', 1) if bname else 1
        is_plural = bool(bname) and nmax > 1
        ckw = canon(kw)
        if lost:
            raw = [t for t in _SEPS.split(line) if t]
            head_cut = toks[:2] != raw[:2]      # keyword or value truncated
            # The verdict is decided by WHAT was lost, not by the keyword's
            # class: the plural fill reads only the fields that carry a digit
            # (param_reader.f read_params()) and skips the rest, so a plural line loses a
            # VALUE only when a digit-bearing field is truncated or dropped.
            # A plural line whose overflow is trailing prose loses nothing the
            # solver would have stored and takes the annotation warning below.
            lost_val = [t for t, _ in lost if _DIGIT.search(t)]
            if is_plural and lost_val:
                fails.append("%s:%d: record exceeds the reader's 30-element/"
                             "200-character buffers (split_line): %d "
                             "digit-bearing field(s) are truncated or never "
                             "stored; on a plural line every digit-bearing "
                             "field is an array element, so these ARE lost "
                             "values (param_reader.f read_params()) (first: %r)"
                             % (base, i, len(lost_val), lost_val[0]))
            elif head_cut:
                fails.append("%s:%d: record exceeds the reader's 30-element/"
                             "200-character buffers (split_line): the keyword "
                             "or the value field itself is truncated, so the "
                             "value that reaches the solver is not the one "
                             "written (first: %r)" % (base, i, lost[0][0]))
            else:
                why = ("The scalar path consumes field 2 only "
                       "(param_reader.f read_params()), so the VALUE is unaffected")
                if is_plural:
                    why = ("The plural fill stores only digit-bearing fields "
                           "(param_reader.f read_params()) and none of the lost fields "
                           "carries a digit, so every array element still "
                           "reaches the solver")
                warns.append("%s:%d: record exceeds the reader's 30-element/"
                             "200-character buffers (split_line): %d trailing "
                             "annotation field(s) are truncated or never "
                             "stored. %s and only the annotation is discarded "
                             "-- shorten the inline comment (full prose: "
                             "warmx-inp-parameters.md) (first: %r)"
                             % (base, i, len(lost), why, lost[0][0]))
        if kw.startswith('#'):
            # '#' is a comment only at byte 1: an indented '#' line is a record
            # whose key is '#...', which names no parameter
            fails.append("%s:%d: '#' starts a comment only in column 1; "
                         "%s refuses this line: its key names no parameter"
                         % (base, i, 'the solver' if solver_deck
                            else 'grid_generation'))
            continue
        if line[:1].isspace():
            warns.append('%s:%d: keyword indented past column 1 (the solver '
                         'parses it -- leading whitespace is a separator -- '
                         'but column 1 is the deck convention)' % (base, i))
        if kw.startswith('<') or (len(toks) >= 2 and toks[1].startswith('<')):
            ph.append('%s:%d: %s' % (base, i, line.strip()[:70]))
            continue
        if len(toks) < 2:
            if is_plural or schema_io.is_known_label(ckw):
                fails.append("%s:%d: keyword '%s' carries no value -- "
                             "read_params refuses a matched keyword with no "
                             "value token (older binaries silently adopted the "
                             "PREVIOUS line's characters as the value)"
                             % (base, i, kw))
            elif solver_deck:
                fails.append("%s:%d: '%s' is a lone token: the solver refuses "
                             "this line: its key names no parameter"
                             % (base, i, kw))
            else:
                fails.append("%s:%d: '%s' is a lone token: grid_generation "
                             "refuses this line (a key with no value, or a "
                             "key that names no parameter)" % (base, i, kw))
            continue
        if is_plural:
            n = 0
            for t in toks[1:]:
                st, val, note = _solver_token(t)
                if st == 'skip':                     # param_reader.f digit guard
                    continue
                # The surplus test comes BEFORE the token grammar, mirroring
                # read_params' order (digit guard -> surplus warn+cycle ->
                # list read): a surplus token is never handed to the read,
                # so an unreadable surplus token is a warning, not an abort.
                if n >= nmax:
                    warns.append("%s:%d: extraneous value %r in list %s "
                                 "(array_size=%d): the solver warns and drops "
                                 "it" % (base, i, t, kw, nmax))
                    continue
                if st == 'abort':
                    fails.append(
                        "%s:%d: plural array line '%s': token %r is not a "
                        "Fortran real -- the solver's list read aborts here "
                        "(param_reader.f, 'Bad real number in item 1 of "
                        "list input'); use the indexed form %s1/%s2 ... or "
                        "move the text to a column-1 '#' comment line"
                        % (base, i, kw, t, bname, bname))
                    continue
                n += 1
                key = '%s%d' % (bname, n)
                if st == 'quirk':
                    warns.append('%s:%d: %s: %s' % (base, i, key, note))
                    continue                         # element keeps its default
                if note:
                    warns.append('%s:%d: %s: %s' % (base, i, key, note))
                if not solver_deck and _drop_earlier(present, key):
                    dups.append(key)
                elif key in present:
                    dups.append(key)
                    continue
                present[key] = val
            continue
        if not solver_deck and _drop_earlier(present, ckw):
            dups.append(ckw)                 # the mesh deck: the last holds
        elif ckw in present:
            dups.append(ckw)
            continue
        # scalar path: the solver has NO digit guard here -- every matched
        # keyword's token 2 goes straight to the list read (param_reader.f read_params())
        st, val, note = _solver_token(toks[1], digit_guard=False)
        if not schema_io.is_known_label(ckw):
            # an unmatched keyword's value is never read: the unknown-keyword
            # check of validate() is the whole verdict here
            present[ckw] = val if st == 'ok' else toks[1]
            continue
        if st == 'abort':
            fails.append("%s:%d: %s=%r is not a Fortran real -- the solver's "
                         "list read aborts here (param_reader.f read_params(), 'Bad real "
                         "number in item 1 of list input'); note the magnitude "
                         "suffix c/k/m is LOWERCASE only"
                         % (base, i, kw, toks[1]))
            continue
        if st == 'quirk':
            warns.append('%s:%d: %s: %s' % (base, i, ckw, note))
            continue
        if note:
            warns.append('%s:%d: %s: %s' % (base, i, ckw, note))
        present[ckw] = val
    return {'present': present, 'dups': dups, 'placeholders': ph,
            'warns': warns, 'fails': fails, 'records': records}


def _drop_earlier(present, key):
    """Remove the record of `key` that `present` already holds, matched without
    regard to case as read_params matches a label; True when one was held."""
    held = [k for k in present if k.lower() == key.lower()]
    for k in held:
        del present[k]
    return bool(held)


def _safe_num(tok, warns, base, i):
    try:
        return _num(tok)
    except ValueError:
        return tok  # keep raw (e.g. i_sponge mask compared as string); value-checks handle types


def base_name(key):
    """slc_xy_z3 -> slc_xy_z ; cfl0 -> cfl0.  An element maps to its base only
    when it is a label (1..N, no leading zero); any other key is returned
    unchanged."""
    P = schema_io.get_parameters()
    if key in P:
        return key
    m = re.match(r'^([A-Za-z_].*?)([1-9]\d*)$', key)
    if m and m.group(1) in P and \
            1 < P[m.group(1)].get('array_size', 1) and \
            int(m.group(2)) <= P[m.group(1)]['array_size']:
        return m.group(1)
    return key


# --------------------------------------------------------------------------
# condition evaluation against effective (deck-or-default) flag values
# --------------------------------------------------------------------------
_SPONGE_DIGIT = {'x1': 0, 'x2': 1, 'y1': 2, 'y2': 3, 'z1': 4, 'z2': 5}


def _sponge_digit(eff, face):
    """The per-face digit of the i_sponge mask, as an int.

    i_sponge is carried RAW (a string such as '000110') because the mask is
    positional and its leading zeros are significant.  An arithmetic
    expression on it would raise inside _eval_expr and be reported as 'not
    evaluable', which silently SKIPS the rule rather than failing it, so
    cross-field rules address a face through the derived name i_sponge_<face>
    instead.  Digit order matches _SPONGE_DIGIT and the solver's own
    extraction: z2 is the last digit, i.e. mod(i_sponge,10).
    """
    mask = str(eff.get('i_sponge', 0)).strip()
    mask = mask.zfill(6)[-6:]
    ch = mask[_SPONGE_DIGIT[face]]
    return int(ch) if ch.isdigit() else 0


def effective(present):
    """name -> effective numeric value (deck value if present else schema default).

    ARRAY ELEMENTS the deck states (k_interface1, slc_field2, w_spongex1) are
    carried through as well.  They are not schema base names, so the loop over
    the parameter records never places them, and an expression naming one would
    then be evaluated with the unknown-name binding 0 of _eval_expr -- a silent
    wrong answer rather than an unevaluable rule (`k_interface1 > 0` would read
    FALSE on every zoned deck).  Absent elements are deliberately NOT defaulted:
    an unstated element is the base record's own default, which the base name
    already carries, and presence is what the array rules test.
    """
    P = schema_io.get_parameters()
    eff = {}
    for name, rec in P.items():
        if name in present:
            eff[name] = present[name]
            continue
        d = rec.get('default')
        if d in (None, 'NONE'):
            continue
        try:
            eff[name] = _num(d)
        except (ValueError, TypeError):
            pass
    for name, v in present.items():
        if name not in eff and base_name(name) != name:
            eff[name] = v
    return eff


def strip_note(expr):
    """Remove a trailing prose parenthetical ('(sub-volume output active)') but
    keep operator-bearing logical parens ('(i_full == 1 or i_grid == 2)')."""
    m = re.search(r'\s*\(([^)]*)\)\s*$', expr)
    if m and not re.search(r'==|!=|[<>]|\b(?:and|or|not)\b', m.group(1)):
        return expr[:m.start()].strip()
    return expr.strip()


def _eval_expr(expr, eff):
    """Evaluate a Python-ish boolean expr with parameter names bound to eff values.
    Unknown names default to 0 (their flags' zero-default). Returns (bool, ok)."""
    names = set(re.findall(r'[A-Za-z_]\w*', expr))
    ns = {}
    for n in names:
        m = re.match(r'i_sponge_(x1|x2|y1|y2|z1|z2)$', n)
        ns[n] = _sponge_digit(eff, m.group(1)) if m else eff.get(n, 0)
    ns['__builtins__'] = {}
    try:
        return bool(eval(expr, ns)), True            # noqa: S307 - controlled namespace
    except Exception:
        return False, False


def file_field_domains():
    """{field: [values]}: the file-derived fields of the schema (its
    background_file section) and the values each takes, the names a rule's
    expression may read beside the deck keys."""
    bf = schema_io.load_schema().get('background_file') or {}
    return {k: list(v['values']) for k, v in (bf.get('fields') or {}).items()}


def _file_verdict(cond, eff, unknown):
    """The verdict of the boolean expression `cond` over `eff` where the
    file-derived fields in `unknown` ({field: [values]}) are not staged:
    (value, ok), value True or False when every value of the unknown fields
    the expression reads gives that verdict, None when the verdict depends on
    them; ok is False when the expression is not evaluable."""
    names = set(re.findall(r'[A-Za-z_]\w*', cond)) & set(unknown)
    if not names:
        return _eval_expr(cond, eff)
    names = sorted(names)
    seen = set()

    def walk(i, env):
        if i == len(names):
            v, ok = _eval_expr(cond, env)
            if not ok:
                return False
            seen.add(v)
            return True
        for val in unknown[names[i]]:
            e2 = dict(env)
            e2[names[i]] = val
            if not walk(i + 1, e2):
                return False
        return True
    if not walk(0, dict(eff)):
        return False, False
    if len(seen) == 1:
        return seen.pop(), True
    return None, True


def _value_exempt(expr, raw):
    """True when a PRESENT field's value exempts it from a forbidden_when row.

    `expr` is the row's optional 'unless_value' clause, a boolean expression in
    which the token `value` binds to the field's number (e.g. 'value <= 0.0').
    Absent clause, or a token that does not parse as a number, means no
    exemption -- the field stays forbidden."""
    if not expr:
        return False
    try:
        v = _num(raw) if not isinstance(raw, (int, float)) else raw
    except (ValueError, TypeError):
        return False
    try:
        return bool(eval(expr, {'__builtins__': {}}, {'value': v}))   # noqa: S307
    except Exception:
        return False


def eval_when(when, eff, present):
    """Evaluate a required_logic 'when' clause. Returns (holds, evaluable)."""
    w = when.strip()
    low = w.lower()
    # i_sponge per-face bit
    m = re.search(r'i_sponge (\w\d)-bit set', w)
    if m:
        digit = _SPONGE_DIGIT[m.group(1)]
        mask = str(present.get('i_sponge', eff.get('i_sponge', 0)))
        mask = mask.zfill(6)[-6:]
        return (mask[digit] == '1'), True
    # time-series probes are per-probe -> handled by their own check, not the
    # generic bare-name promote
    if 'time-series probe' in low or 'i_dir_ts' in low:
        return False, False          # handled by check_timeseries()
    # generic: strip a trailing parenthetical note, then evaluate
    expr = strip_note(w)
    return _eval_expr(expr, eff)


# --------------------------------------------------------------------------
# checks
# --------------------------------------------------------------------------
def check_value(name, value, vc):
    """Return an error string or None for one value against its value_checks."""
    try:
        v = _num(value) if not isinstance(value, (int, float)) else value
    except (ValueError, TypeError):
        return None  # non-numeric (e.g. i_sponge string) -> not range-checkable here
    if 'enum' in vc and v not in vc['enum']:
        return "%s=%s not in allowed values %s" % (name, value, vc['enum'])
    if 'min' in vc and v < vc['min']:
        return "%s=%s below minimum %s" % (name, value, vc['min'])
    if 'max' in vc and v > vc['max']:
        return "%s=%s above maximum %s" % (name, value, vc['max'])
    if 'min_exclusive' in vc and v <= vc['min_exclusive']:
        return "%s=%s must be > %s" % (name, value, vc['min_exclusive'])
    if 'max_exclusive' in vc and v >= vc['max_exclusive']:
        return "%s=%s must be < %s" % (name, value, vc['max_exclusive'])
    return None


def check_timeseries(present, eff, fail):
    """Per active time-series probe: i_dir_ts<n>/pos_ts<n> required, plus the
    begin/end pair for the two non-probe directions."""
    # a probe is declared by EITHER key (the solver counts on i_dir_ts)
    active = sorted({int(m.group(2))
                     for k in present
                     for m in [re.match(r'(pos_ts|i_dir_ts)(\d+)', k)] if m})
    if not active and eff.get('n_skip_t', 1e9) >= 1e9:
        return
    for n in active:
        for req in ('i_dir_ts%d' % n, 'pos_ts%d' % n):
            if req not in present:
                fail.append("required: %s missing (time-series probe %d is active)" % (req, n))
        d = present.get('i_dir_ts%d' % n, eff.get('i_dir_ts%d' % n, 0))
        pairs = {1: ('j', 'k'), 2: ('i', 'k'), 3: ('i', 'j')}.get(int(d) if str(d).lstrip('-').isdigit() else 0, ('i', 'j', 'k'))
        for axis in pairs:
            for be in ('beg', 'end'):
                req = '%s_%s_ts%d' % (axis, be, n)
                if req not in present:
                    fail.append("required: %s missing (time-series probe %d, i_dir_ts=%s)" % (req, n, d))


def check_interface_contiguity(present, fail):
    """Mirror check_inputs.f's interface-list contiguity refusal
    (issue #197 review): the solver's interface count is the LEADING
    nonzero run of k_interface (input_processing), so a nonzero entry
    after a zero would be silently ignored by every consumer."""
    gap = False
    for m in range(1, 10):
        v = _as_num(present.get('k_interface%d' % m, 0) or 0)
        nz = isinstance(v, (int, float)) and v != 0
        if not nz:
            gap = True
        elif gap:
            fail.append("k_interface%d is nonzero after a zero entry: "
                        "interface entries must be contiguous from "
                        "k_interface1 (entries after a gap are ignored "
                        "by the solver; check_inputs refusal, issue "
                        "#197)" % m)
            break


def check_zone_filter_planes(present, eff, fail):
    """Mirror check_inputs.f's k_interface block refusal of a zone of
    fewer than three z planes when the cleanse (i_cleanse 1) or the
    scrub (i_scrub 1 at Nz > 1) is armed on the zone engine (i_amr 0):
    the filters' five-point z stencil takes three donor planes from the
    zone beside an interface (halo_exchange.f exchange_i_flt()).  The
    planes of a zone follow set_range.f: bottom k_interface1, between
    interfaces k_interface(i) - k_interface(i-1), top Nz - k_interface(n),
    over the leading nonzero run.  Array elements are invisible to the
    schema's cross-field DSL, so the rule is hand-coded here."""
    def num(name, dflt):
        v = _as_num(eff.get(name, dflt))
        return v if isinstance(v, (int, float)) else None
    i_amr, i_cl, i_sc, nz = (num('i_amr', 0), num('i_cleanse', 1),
                             num('i_scrub', 1), num('Nz', None))
    if i_amr != 0 or nz is None:
        return
    if not (i_cl == 1 or (i_sc == 1 and nz > 1)):
        return
    kif = []
    for m in range(1, 10):
        v = _as_num(present.get('k_interface%d' % m, 0) or 0)
        if not isinstance(v, (int, float)) or v <= 0:
            break
        kif.append(int(v))
    if not kif:
        return
    rule = ("with the cleanse (i_cleanse 1) or the scrub (i_scrub 1) "
            "armed on the zone engine (i_amr 0) every zone needs at "
            "least 3 z planes: the filters' five-point z stencil takes "
            "three donor planes from the zone beside an interface "
            "(check_inputs.f k_interface block)")
    lo = 0
    for m, k in enumerate(kif, start=1):
        if k - lo < 3:
            where = ('bottom zone' if m == 1 else
                     'zone between k_interface%d and k_interface%d'
                     % (m - 1, m))
            fail.append("%s holds %d z planes; %s" % (where, k - lo, rule))
        lo = k
    if nz - lo < 3:
        fail.append("top zone (above k_interface%d) holds %d z planes; %s"
                    % (len(kif), int(nz - lo), rule))


def check_full_grid_zoned(present, fail):
    """Mirror check_inputs.f's zoned full-grid refusal (issues
    #219/#226): on a lattice the full-grid balance restore recomputes
    the density from a LATERAL metric divergence, so besides the z
    ghost rows it would need the interface plane's lateral ghost
    columns re-derived against the neighbour zone's metrics, which the
    issue #226 interface ghost fill of the rhs3 classes does not
    cover, and no zoned full-grid class, lattice or column, is
    certified.  The schema's cross-field DSL cannot key on the
    k_interface array, so the rule is hand-coded here beside the other
    zoned mirrors."""
    if _as_num(present.get('i_full', 0) or 0) != 1:
        return
    if _as_num(present.get('k_interface1', 0) or 0) in (0, None, -99999):
        return
    fail.append("i_full=1 on a zoned deck (k_interface) is not "
                "supported: on a lattice the full-grid balance restore "
                "recomputes the density from a lateral metric "
                "divergence, so it would need the interface plane "
                "lateral ghost columns re-derived against the neighbour "
                "zone metrics, which the rhs3 interface ghost fill does "
                "not cover, and no zoned full-grid class is certified "
                "(check_inputs.f i_full block, issues #219/#226)")


def _zoned(present):
    """True when the deck places at least one k_interface plane.

    Array ELEMENTS are invisible to the schema's cross-field DSL, which
    is why every zoned mirror in this file scans them by hand.  The
    solver's own proxy is k_interface(1) /= 0; a deck that lists a
    later slot without the first is malformed and is caught by
    check_interface_contiguity, so scanning all nine here only makes
    the advisory harder to evade."""
    for n in range(1, 10):
        v = _as_num(present.get('k_interface%d' % n, 0) or 0)
        if v not in (0, None, -99999) and v > 0:
            return True
    return False


def check_zoned_streams(present, eff, fail):
    """Mirror check_inputs.f's zoned station rules (issues #192 and
    #197).  A box request needs no zoned rule at all: it is coordinate
    form on every deck, and reg_resolve renders one piece per
    intersected zone at that zone's native resolution inside one
    block-mosaic product.  An armed station probe is confined to ONE
    zone: its k range is global (z is never coarsened) and picks the
    owning zone, and the cross-axis i/j ranges are the owning zone's
    own interior indices.  The deck-checkable classes (i_dir_ts=1/2
    carry their k range in the deck) are mirrored here; i_dir_ts=3
    resolves its k from pos_ts against the mesh, so its zone
    confinement lives in reg_resolve alone.  Armed = either cadence
    form, exactly as warmx triggers."""
    if _as_num(present.get('k_interface1', 0) or 0) in (0, None, -99999):
        return
    n_steps = _as_num(eff.get('n_steps', 0)) or 0
    def armed(nk, tk):
        nv = _as_num(eff.get(nk, 1e9))
        tv = _as_num(eff.get(tk, 1e9))
        return (nv is not None and nv != 0 and nv <= n_steps) or \
               (tv is not None and tv < 1e9)
    if armed('n_skip_t', 't_skip_t'):
        # the LEADING nonzero run, exactly as input_processing derives
        # n_interfaces (a punctuated list is refused by check_inputs)
        kif = []
        for m in range(1, 10):
            v = _as_num(present.get('k_interface%d' % m, 0) or 0)
            if not isinstance(v, (int, float)) or v <= 0:
                break
            kif.append(int(v))
        Nx = _as_num(eff.get('Nx'))
        Ny = _as_num(eff.get('Ny'))
        Nz = _as_num(eff.get('Nz'))
        # probes fill contiguously from slot 1 and the solver stops at
        # the first i_dir_ts gap -- mirror that walk, so no check fires
        # on a probe the solver never evaluates
        for n in range(1, 10):
            d = _as_num(present.get('i_dir_ts%d' % n,
                                    eff.get('i_dir_ts%d' % n, 0)))
            d = int(d) if isinstance(d, (int, float)) else 0
            if d == 0:
                break
            if d == 3:
                continue
            kb = _as_num(present.get('k_beg_ts%d' % n))
            ke = _as_num(present.get('k_end_ts%d' % n))
            if kb is None or ke is None:
                continue        # the required-key check reports these
            L = 0
            for m, kv in enumerate(kif, start=1):
                if kb >= kv + 2:
                    L = m
            if L < len(kif):
                kze = kif[L] + 1
            elif Nz is not None:
                kze = Nz + 1
            else:
                kze = None
            if kze is not None and ke > kze:
                fail.append("station probe %d k range %d..%d crosses the "
                            "zone interface at k=%d (zones %d and %d); a "
                            "probe must resolve inside one zone "
                            "(check_inputs, issue #197)"
                            % (n, kb, ke, kze, L, L + 1))
            if Nx is not None and d == 2:
                nxz = int(Nx) // 2 ** L
                ie = _as_num(present.get('i_end_ts%d' % n))
                if ie is not None and ie > nxz + 1:
                    fail.append("station probe %d i range exceeds zone %d "
                                "interior 2..%d (probe i/j ranges are the "
                                "owning zone's own interior indices, "
                                "issue #197)" % (n, L, nxz + 1))
            if Ny is not None and Ny > 0 and d == 1:
                # y coarsening saturates at one cell:
                # ny_c = min(2**L, Ny) (set_pencil_dims)
                nyz = int(Ny) // min(2 ** L, int(Ny))
                je = _as_num(present.get('j_end_ts%d' % n))
                if je is not None and je > nyz + 1:
                    fail.append("station probe %d j range exceeds zone %d "
                                "interior 2..%d (probe i/j ranges are the "
                                "owning zone's own interior indices, "
                                "issue #197)" % (n, L, nyz + 1))


def check_product_field_lists(present, fail):
    """A product field code may be listed only once.  A repeated code
    would put two cell arrays of the same name into one .vtu, which the
    VTK XML reader cannot load, so check_inputs refuses the duplicate in
    the slice list and in the region list alike."""
    for base in ('slc_field', 'sub_field'):
        seen = {}
        for n in range(1, 33):
            v = _as_num(present.get('%s%d' % (base, n)))
            if v is None or v == 0:
                continue
            if v in seen:
                fail.append("%s code %s is given twice (%s%d and %s%d); "
                            "every product field must be listed once"
                            % (base, int(v), base, seen[v], base, n))
            else:
                seen[v] = n


def _eo_code_refusal(base, v, eff):
    """The deck rules of the solver's electrodynamic outputs 44-53 (issue
    #751), mirrored from check_inputs.f (the slice block and the sub_field
    block), after the ionosphere rule they share with 21-29: written at
    i_amr=0 only; the applied exchange 50-53 needs the two-way coupling
    i_ionosphere=2; on a terrain deck (i_grid=2) the field and drift 44-49
    are refused at z1_fade = 0 alone, the fade over the whole column, the
    one form certain without the mesh: the rule is the mesh rule the solver
    checks at the start of the leg (ionospheric_dynamics.f iono_eo_form():
    the fade top, the first node at or above z1_fade, at or below the bottom
    face of the lowest row of the potential solve), and no deck it admits
    is refused here.  Returns the refusal message, or None."""
    if not isinstance(v, (int, float)) or not 44 <= v <= 53:
        return None
    c = int(v)
    if (_as_num(eff.get('i_amr', 0)) or 0) >= 1:
        return ("%s code %d (the solver's field, drift or applied exchange, "
                "codes 44-53) is written on the slab and the zone engine only "
                "(i_amr = 0); remove it from the list at i_amr >= 1" % (base, c))
    if c >= 50 and (_as_num(eff.get('i_ionosphere', 0)) or 0) != 2:
        return ("%s code %d (the applied exchange, codes 50-53) requires the "
                "two-way coupling i_ionosphere = 2: no exchange is applied to "
                "the neutrals otherwise" % (base, c))
    if c <= 49 and (_as_num(eff.get('i_grid', 1)) or 0) == 2:
        fade = _as_num(eff.get('z1_fade', 0.0))
        if fade is not None and fade == 0.0:
            return ("%s code %d (the electric field or the E x B drift, codes "
                    "44-49) on a terrain deck (i_grid = 2) with z1_fade = 0: "
                    "the terrain fades over the whole column, and the "
                    "potential is solved on the nominal column.  The rule, "
                    "checked on the mesh at the start of the leg: the fade top "
                    "(the first node at or above z1_fade) at or below the "
                    "bottom face of the lowest row of the potential solve.  "
                    "Set z1_fade > 0 at or below that face" % (base, c))
    return None


def check_region_streams(present, eff, fail, warn):
    """Mirror the region-stream deck rules of check_inputs.f (issues
    #192 and #292): per-request completeness of each box axis pair
    (both keys or neither, an absent pair spanning the whole axis),
    contiguous numbering of the requests from 1, per-request strides
    >= 1, an armed box cadence needing at least one request and a
    request needing an armed cadence, the sub_field code acceptance
    (registry codes 1-29 minus 8, 36-40 and 44-53, with the rules of the
    electrodynamic outputs 44-53), the i_sub_scale range, the station
    probe 64-cell cap, and the n_skip_t/t_skip_t exclusion.

    The two cadence families arm differently, exactly as their writers do.
    The box cadence is armed as soon as either key is SET (n_skip_s <
    1000000000 or t_skip_s < 1e9) -- region_output's own l_box_armed
    predicate, which never consults n_steps, so a leg shorter than the step
    cadence still carries the request and writes on a later leg.  The station
    cadence keeps the this-leg form (n_skip_t <= n_steps, or t_skip_t set),
    which is what check_inputs tests for the probe rules.  Returns the pair
    (box cadence armed, station cadence armed) for
    check_region_positions(), which judges the coordinates on the mesh."""
    n_steps = _as_num(eff.get('n_steps', 0)) or 0
    def armed(nk, tk):
        nv = _as_num(eff.get(nk, 1e9))
        tv = _as_num(eff.get(tk, 1e9))
        return (nv is not None and nv != 0 and nv <= n_steps) or \
               (tv is not None and tv < 1e9)
    def key_set(nk, tk):
        nv = _as_num(eff.get(nk, 1e9))
        tv = _as_num(eff.get(tk, 1e9))
        return (nv is not None and nv < 1e9) or \
               (tv is not None and tv < 1e9)
    if 'n_skip_t' in present and 't_skip_t' in present:
        fail.append("n_skip_t and t_skip_t are mutually exclusive "
                    "(check_inputs refusal, issue #192)")
    box_armed = key_set('n_skip_s', 't_skip_s')
    ts_armed = armed('n_skip_t', 't_skip_t') and \
        any(re.match(r'i_dir_ts\d+$', k) for k in present)
    # The box requests (issue #292).  Every rule below is evaluated
    # unconditionally, exactly as check_inputs does: the request table
    # is a property of the deck, not of the cadence, and the two
    # cadence-pairing refusals follow it.  n_sub_chk mirrors the
    # solver's own counter, which advances even on the refusal branch,
    # so a numbering gap is reported once and not on every later slot.
    n_sub_chk = 0
    for n in range(1, 9):
        given = False
        for ax in ('x', 'y', 'z'):
            c1 = ('%s_beg_sub%d' % (ax, n)) in present
            c2 = ('%s_end_sub%d' % (ax, n)) in present
            given = given or c1 or c2
            if c1 != c2:
                fail.append("the %s-axis pair of subvolume request %d is "
                            "incomplete: give both %s_beg_sub%d and "
                            "%s_end_sub%d, or neither for the whole axis "
                            "(issue #292)" % (ax, n, ax, n, ax, n))
        if given:
            if n != n_sub_chk + 1:
                fail.append("subvolume request %d is given but request %d "
                            "is not: number the box requests contiguously "
                            "from 1 (issue #292)" % (n, n_sub_chk + 1))
            n_sub_chk = n
        for k in ('i_skip_sub', 'j_skip_sub', 'k_skip_sub'):
            v = _as_num(present.get('%s%d' % (k, n)))
            if v is not None and v < 1:
                fail.append("%s%d must be >= 1 (issue #292)" % (k, n))
    if box_armed and n_sub_chk == 0:
        fail.append("the subvolume cadence (n_skip_s/t_skip_s) is armed but "
                    "no box request (x/y/z_beg_sub<n> .. _end_sub<n>) is "
                    "given (issue #292)")
    if not box_armed and n_sub_chk > 0:
        fail.append("%d subvolume box request(s) are given but neither "
                    "n_skip_s nor t_skip_s arms the box cadence: the boxes "
                    "would never be written (issue #292)" % n_sub_chk)
    if box_armed or ts_armed:
        for k, val in sorted(present.items()):
            m = re.match(r'sub_field(\d+)$', k)
            if not m:
                continue
            v = _as_num(val)
            if v is None or v == 0:
                continue
            if v == 8:
                fail.append("sub_field code 8 (the plane-normal omega "
                            "component) has no meaning for a region; "
                            "request omega_x/y/z (12/13/14) instead "
                            "(issue #192)")
            elif (21 <= v <= 29 or 44 <= v <= 53) and \
                    (_as_num(eff.get('i_ionosphere', 0)) or 0) == 0:
                fail.append("sub_field ionosphere code %s requires "
                            "i_ionosphere >= 1 (issue #192)" % val)
            elif not (1 <= v <= 29 or 36 <= v <= 40 or 44 <= v <= 53) \
                    or v in (20,):
                fail.append("sub_field value %s is not a slice-registry "
                            "output field code (the requestable codes "
                            "are 1-19 without 8, 21-29, the background "
                            "column 36-40 and the electrodynamic outputs "
                            "44-53; issues #192, #418, #751)" % val)
            elif _eo_code_refusal('sub_field', v, eff):
                fail.append(_eo_code_refusal('sub_field', v, eff))
        v = _as_num(present.get('i_sub_scale'))
        if v is not None and not (-2 <= v <= 1):
            fail.append("i_sub_scale must be -2, -1, 0 or 1 (the "
                        "i_slc_scale semantics; issue #192)")
    if ts_armed:
        axN = {'i': 'Nx', 'j': 'Ny', 'k': 'Nz'}
        for n in range(1, 10):
            if ('i_dir_ts%d' % n) not in present:
                continue
            d = _as_num(present.get('i_dir_ts%d' % n)) or 0
            ncel = 1
            for axis, dd in (('i', 1), ('j', 2), ('k', 3)):
                if d == dd:
                    continue
                b = _as_num(present.get('%s_beg_ts%d' % (axis, n)))
                e = _as_num(present.get('%s_end_ts%d' % (axis, n)))
                N = _as_num(eff.get(axN[axis]))
                if N is not None:
                    for nm, v in (('beg', b), ('end', e)):
                        if v is not None and not (2 <= v <= N + 1):
                            fail.append("%s_%s_ts%d=%d outside the "
                                        "interior 2..%s+1 (issue #192)"
                                        % (axis, nm, n, v, axN[axis]))
                if b is not None and e is not None and e < b:
                    fail.append("station probe %d has %s_end_ts < "
                                "%s_beg_ts (reversed range, issue "
                                "#192)" % (n, axis, axis))
                    continue
                if b is not None and e is not None:
                    ncel *= int(e) - int(b) + 1
            if ncel > 64:
                fail.append("station probe %d spans %d cells (cap 64, "
                            "issue #192); use the subvolume stream for "
                            "larger regions" % (n, ncel))
    return box_armed, ts_armed


def _fmt(x):
    return '%.10g' % x


def centre_ranges(mesh, mesh_dir, eff):
    """{axis: (first, last, tol)} of the interior cell centres of each axis
    the files read here place, to their rounding tol: check_dims.py
    centre_range(), the one implementation, on the mesh deck and the built
    <axis>_points.out beside it, with the deck's count.  These are the centres of the root rank's
    ladders, the finest node lines of grid.dat on a zoned deck too
    (grid_metrics.f metrics()), on which slc_resolve() and reg_resolve()
    resolve a request.  An axis they do not place (a zone key stated and no
    built vertex list, an extent that does not resolve) is absent."""
    out = {}
    if not mesh:
        return out
    vals = {k.lower(): v for k, v in mesh.items()}
    for a, nk in (('x', 'Nx'), ('y', 'Ny'), ('z', 'Nz')):
        n = _num_or_none(eff.get(nk))
        if n is None or n != int(n):
            continue
        r = check_dims.centre_range(vals, mesh_dir, a, int(n))
        if r is not None:
            out[a] = r
    return out


def check_region_positions(present, eff, bounds, centres, armed, fail):
    """The coordinates of the box and station requests against the ladders
    region_output.f reg_resolve() resolves them on, where `centres`
    (centre_ranges()) places the axis.

    A box axis pair (x/y/z_beg_sub<n> with its _end_sub<n>) of each request
    up to the first one not given, at an armed box cadence, snaps on the
    finest ladder of its axis on every deck; a station position pos_ts<n>,
    at an armed station cadence and up to the first i_dir_ts<n> not given,
    on the global z ladder at i_dir_ts 3 and on its owning zone's ladder at
    i_dir_ts 1 or 2.  reg_resolve() refuses a position below the first
    interior centre or above the last, refused here beyond the rounding of
    the files that place the centres; on an x or y axis of one cell it
    refuses one outside the cell's edges, the axis's extent.  The owning
    zone of a station at i_dir_ts 1 or 2 on a zoned deck is the bottom zone
    when k_beg_ts<n> lies at or below k_interface1 + 1, judged here; above,
    its ladder is strided by the zone's ratio and, in y, by the domain
    decomposition, and reg_resolve() alone decides.  `armed` is the pair
    (box, station) of check_region_streams()."""
    count = {'x': 'Nx', 'y': 'Ny', 'z': 'Nz'}

    def judge(key, v, axis):
        v = _as_num(v)
        if not isinstance(v, (int, float)):
            return
        n = _num_or_none(eff.get(count[axis]))
        if axis != 'z' and n == 1:
            lo, hi = bounds.get(axis, (None, None))
            if lo is not None and not (lo <= v <= hi):
                fail.append(
                    "%s=%s lies outside the %s extent [%s, %s] of the axis's "
                    "one cell: region_output.f reg_resolve() refuses it -- "
                    "request a coordinate inside that extent"
                    % (key, _fmt(v), axis, _fmt(lo), _fmt(hi)))
            return
        if axis not in centres:
            return
        first, last, tol = centres[axis]
        if not (first - tol <= v <= last + tol):
            fail.append(
                "%s=%s lies outside the interior %s cell-centre range "
                "[%s, %s]: region_output.f reg_resolve() refuses it -- request "
                "a coordinate inside that range"
                % (key, _fmt(v), axis, _fmt(first), _fmt(last)))

    box_armed, ts_armed = armed
    if box_armed:
        for n in range(1, 9):
            pairs = [(a, '%s_beg_sub%d' % (a, n), '%s_end_sub%d' % (a, n))
                     for a in ('x', 'y', 'z')]
            if not any(b in present for _, b, _ in pairs):
                break
            for a, b, e in pairs:
                if b in present and e in present:
                    judge(b, present[b], a)
                    judge(e, present[e], a)
    if ts_armed:
        k_if = _num_or_none(present.get('k_interface1'))
        for n in range(1, 10):
            d = _num_or_none(present.get('i_dir_ts%d' % n))
            if not d:
                break
            key = 'pos_ts%d' % n
            if key not in present or int(d) not in (1, 2, 3):
                continue
            if int(d) != 3 and _zoned(present):
                kb = _num_or_none(present.get('k_beg_ts%d' % n))
                if kb is None or k_if is None or kb > k_if + 1:
                    continue
            judge(key, present[key], {1: 'x', 2: 'y', 3: 'z'}[int(d)])


def check_slices(present, eff, mesh, centres, fail, warn):
    """Validate slice (slc_*) requests against the mesh, the contiguous-fill
    rule, and the v1 envelope (output-unification; mirrors check_inputs.f).

    slice_request.f slc_resolve() refuses a request below the lower face of
    its axis or above its last interior cell centre, and places one between
    that face and the first centre in the first interior cell.  The extent
    test below is the lower-end rule on every axis.  Where `centres`
    (centre_ranges()) places the axis, a request above its last centre by
    more than the rounding of the files that place it is refused here;
    elsewhere a request is held to the axis's extent alone, and
    one in the last half cell is decided by slc_resolve() at the run
    (check_dims.py reads the same files beside a built mesh)."""
    bounds = {}
    if mesh:
        bounds = {a: _mesh_axis_bounds(mesh, a) for a in ('x', 'y', 'z')}
    zonal_active = _as_num(present.get('k_interface1', 0)) not in (0, None, -99999)

    # --- Slice-diagnostic stream (slc_*): coordinate-only science product.
    slc_specs = [('slc_xy_z', 16, 'z'), ('slc_xz_y', 10, 'y'),
                 ('slc_yz_x', 10, 'x')]
    slc_counts = {}
    for base, nmax, axis in slc_specs:
        act = []
        for n in range(1, nmax + 1):
            v = present.get('%s%d' % (base, n))
            if v is not None and _as_num(v) != -99999:
                act.append(n)
        slc_counts[base] = len(act)
        if act and act != list(range(1, len(act) + 1)):
            fail.append("%s: slices must fill contiguously from slot 1 (got %s)" % (base, act))
        for n in act:
            v = _as_num(present.get('%s%d' % (base, n)))
            # a token the numeric readers could not resolve is reported by
            # the parse-level checks; never let it reach the comparison
            if not isinstance(v, (int, float)):
                continue
            lo, hi = bounds.get(axis, (None, None))
            if lo is not None and not (lo <= v <= hi):
                fail.append("%s%d=%s is outside the domain [%s, %s]" % (base, n, v, lo, hi))
            elif axis in centres and v > centres[axis][1] + centres[axis][2]:
                fail.append(
                    "%s%d=%s lies above the last interior %s cell centre %s: "
                    "slice_request.f slc_resolve() refuses it ('Error: bad "
                    "value for %s') -- request a coordinate at or below that "
                    "centre" % (base, n, v, axis, _fmt(centres[axis][1]), base))
    ion_on = (_as_num(eff.get('i_ionosphere', 0)) or 0) != 0
    for n in range(1, 33):
        v = present.get('slc_field%d' % n)
        if v is not None and _as_num(v) == 8:
            fail.append("slc_field code 8 (direction-dependent omega norm) is not available for slices; request omega_x/y/z (12/13/14)")
        elif v is not None and isinstance(_as_num(v), (int, float)) and \
                (21 <= _as_num(v) <= 29 or 44 <= _as_num(v) <= 53) and \
                not ion_on:
            # the solver's rule (check_inputs.f, the slice-code block): an
            # ionosphere code needs the ionosphere, refused there otherwise
            fail.append("slc_field ionosphere code %s requires i_ionosphere >= 1 (a hard stop in-solver)" % v)
        elif v is not None and _eo_code_refusal('slc_field', _as_num(v), eff):
            fail.append(_eo_code_refusal('slc_field', _as_num(v), eff))
    if sum(slc_counts.values()):
        if present.get('n_skip_slc') is None and present.get('t_skip_slc') is None:
            fail.append("slices requested (slc_*) but no cadence: set n_skip_slc or t_skip_slc (hard stop in-solver)")
        if _as_num(present.get('Ny', 0)) == 1 and (slc_counts['slc_xy_z'] or slc_counts['slc_yz_x']):
            fail.append("XY/YZ slices are undefined at Ny=1 (use slc_xz_y for the single 2-D plane)")
        amr_on = _as_num(present.get('i_amr', 0) or 0) == 1
        # zoned-seam budget instrument vs patch AMR (issue #202): the
        # instrument READS the same rfx_on flux capture the AMR reflux path
        # owns, and the solver refuses the pair
        # [C1 check_inputs.f i_seam_budget block]
        if amr_on and _as_num(present.get('i_seam_budget', 0) or 0) >= 1:
            fail.append("i_seam_budget >= 1 is not supported with i_amr=1: it reads the same flux capture (rfx_on) the patch forest owns (use i_amr_budget, the forest conservation instrument, on an AMR deck)")
        # Under zones the block mosaic carries one block per zone at its own
        # native resolution, so no orientation, no y decomposition and no
        # deviation mode is refused: with the background reference
        # (i_slc_dev 0) the writer's reference is filled per cell from the
        # background array and never steps at an interface (issue #362); the
        # horizontal-mean reference i_slc_dev 1 stays single-zone (below).
        if _as_num(present.get('i_slc_dev', 0) or 0) == 1:
            if _as_num(present.get('i_amr', 0) or 0) == 1:
                fail.append("i_slc_dev=1 (horizontal-mean removal) is not defined on the patch forest in v1")
            if _as_num(present.get('k_interface1', 0) or 0) != 0:
                fail.append("i_slc_dev=1 is single-zone in v1 (per-zone means would step at interfaces)")
            if _as_num(present.get('n_pencil_y', 1) or 1) > 1:
                fail.append("i_slc_dev=1 requires n_pencil_y=1 in v1 (multi-pencil mean reduction not wired)")
    # The whole-domain product rides the slice cadence and the slc_field
    # list, so a deck that asks for it without any slice plane must still set
    # a cadence -- otherwise nothing would ever be written.  The cell-count
    # bar is a schema cross-field rule.
    # [C1 check_inputs.f i_slc_vol cadence rule]
    if _as_num(eff.get('i_slc_vol', 0) or 0) == 1 and not sum(slc_counts.values()):
        nsk = _as_num(eff.get('n_skip_slc', 1.0e9))
        tsk = _as_num(eff.get('t_skip_slc', 1.0e9))
        nst = _as_num(eff.get('n_steps', 1.0e7))
        if all(isinstance(v, (int, float)) for v in (nsk, tsk, nst)) \
                and nsk > nst and tsk >= 1.0e9:
            fail.append("i_slc_vol=1 needs the slice cadence: set n_skip_slc "
                        "or t_skip_slc (the volume product rides the slice "
                        "stream cadence)")


def _as_num(x):
    try:
        return _num(x) if not isinstance(x, (int, float)) else x
    except (ValueError, TypeError):
        return x


def _mesh_value(mesh, key):
    """The value a mesh deck states for `key`, matched case-insensitively as
    read_params matches it, or None when the key is not stated."""
    for k, v in mesh.items():
        if k.lower() == key.lower():
            return v
    return None


def _mesh_axis_bounds(mesh, a):
    """(lo, hi) of axis `a` as grid_generation resolves the extent triple
    <a>0, <a>1, <a>L of grid.inp (grid_cartesian.f x_extent block): <a>0 and
    <a>1 stated give themselves; <a>0 with <a>L gives <a>0 + <a>L; <a>1 with
    <a>L gives <a>1 - <a>L; <a>L alone centres the axis on zero.  (None, None)
    when the stated keys do not resolve the axis (the generator refuses that
    deck) or a value is not a number."""
    v = {}
    for s in ('0', '1', 'L'):
        x = _as_num(_mesh_value(mesh, a + s))
        if x is not None and not isinstance(x, (int, float)):
            return None, None
        v[s] = x
    lo, hi, span = v['0'], v['1'], v['L']
    if lo is not None and hi is not None:
        return lo, hi
    if lo is not None and span is not None:
        return lo, lo + span
    if hi is not None and span is not None:
        return hi - span, hi
    if lo is None and hi is None and span is not None:
        return -0.5 * span, 0.5 * span
    return None, None


# ---------------------------------------------------------------------------
# The mesh as a second source for the georeference (issue #314).
# ---------------------------------------------------------------------------
# A georeferenced grid.dat header is read by the solver BEFORE the parameter
# checks: every georeference field the deck omits is adopted into values() and
# found(), so a promotion that tests presence is satisfied by the mesh.  The
# georeference is read from the MESH DECK grid.inp, which is committed beside
# the run deck (grid.dat is a run artifact, not a committed input; where a run
# directory stages one, staged_findings() reads it for the load's refusals of
# issue #968, not for the georeference) -- and, when even the mesh deck is
# unavailable, the requirement is reported in the could-not-check channel
# rather than refusing a deck the solver runs.  Only an elevation data set
# (i_grid 2, i_topo 1) writes the generation-2 header that carries the
# georeference; every other class or source writes the generation-1 header
# with n_fit 0, which supplies none.
MESH_DECK = 'grid.inp'


# ---------------------------------------------------------------------------
# Where a shared mesh deck may be read from (issue #336 review).
# ---------------------------------------------------------------------------
# A multi-case example nests its cases arbitrarily deep below the ONE mesh deck
# the group shares (examples/NZ2D/W3_1536/<variant>/<direction>/warmx.inp is
# two levels down, examples/NZ2D/<window>/<direction>/<posture>/warmx.inp three),
# and a probe that looked only in the deck's own directory validated every one
# of those decks with NO mesh -- Nx/Ny/Nz, i_grid and the georeference
# cross-checks silently did not run.  The walk that repaired that must not be
# unbounded: a deck in an arbitrary directory that adopted a stranger's mesh
# four levels up would be checked -- and GEOREFERENCED -- against another
# suite's site (an NZ2D deck under <tmp>/a/b/c/d took the ALO2D lat_ref/lon_ref
# from <tmp>/a).  So the walk climbs only inside the example library, where the
# nesting is the library's own convention and every directory on the path
# belongs to the same curated tree; anywhere else the probe keeps the
# historical bound of the deck's own directory and exactly one level up.
_MESH_WALK_LEVELS = 4          # inside the example library
_MESH_WALK_LEVELS_PLAIN = 1    # anywhere else: own directory, then one up
_EXAMPLE_LIBRARY_DIR = 'examples'


def _in_example_library(start_dir):
    """True when some ANCESTOR of `start_dir` is the example library root.

    The library root itself is not "inside" the library: a deck sitting
    directly in examples/ has no group above it to share a mesh with.
    """
    parts = os.path.abspath(start_dir).split(os.sep)
    return _EXAMPLE_LIBRARY_DIR in parts[:-1]


def _mesh_probe_dirs(start_dir):
    """Directories a shared mesh deck may be read from, nearest first.

    Always the deck's own directory, then ancestors: up to
    _MESH_WALK_LEVELS of them inside the example library (stopping AT the
    library root, which is probed but never climbed past), and
    _MESH_WALK_LEVELS_PLAIN outside it.
    """
    d = os.path.abspath(start_dir)
    dirs = [d]
    levels = (_MESH_WALK_LEVELS if _in_example_library(d)
              else _MESH_WALK_LEVELS_PLAIN)
    for _ in range(levels):
        if os.path.basename(d) == _EXAMPLE_LIBRARY_DIR:
            break
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
        dirs.append(d)
    return dirs


def _mesh_deck(deck_path):
    """The grid.inp this deck is checked against: the deck's own directory
    first, then the ancestors _mesh_probe_dirs admits.  The ONE lookup of the
    mesh deck, for the slice bounds and for the georeference alike; None when
    nothing is found within that bound (every mesh-dependent check is then
    reported as not run)."""
    for d in _mesh_probe_dirs(os.path.dirname(os.path.abspath(deck_path))):
        cand = os.path.join(d, MESH_DECK)
        if os.path.isfile(cand):
            return cand
    return None


def _read_mesh_deck(mesh_path):
    """{key: token} of a mesh deck, or None when it is absent or unreadable
    (a mesh deck this program cannot parse is one it cannot claim supplies
    anything)."""
    if not mesh_path or not os.path.isfile(mesh_path):
        return None
    try:
        return parse_deck(mesh_path, solver_deck=False)['present']
    except (OSError, ValueError):
        return None


def _georef_supplied_by_mesh(name, deck_path, mesh_path, eff):
    """Verdict on ONE adoptable georeference key the deck does not state.

    Returns ``(verdict, message)`` with verdict one of:

      * ``'satisfied'`` -- the mesh supplies the value, so the requirement is
        met and the message is a NOTE;
      * ``'unknown'`` -- the validator has nothing to read, so the finding is
        downgraded to the could-not-check channel as a NOTE;
      * ``'violation'`` -- nothing can supply the key here; the message is
        appended to the standard violation text (or is None, leaving the
        standard text to stand on its own).

    The mesh deck is `mesh_path` when the caller names one, else the grid.inp
    _mesh_deck() finds.  The three are reached in the order the solver would:

      * the run is Cartesian (``i_grid`` 1): no mesh georeferences it;
      * a grid.inp is available.  It supplies the georeference only when it
        selects ``i_grid 2`` and ``i_topo 1`` (an elevation data set) and keeps
        a valid ``n_fit`` (default 1); under ``i_grid 1`` or ``i_topo 2`` its
        grid.dat carries the generation-1 header with ``n_fit 0``, which
        supplies nothing -- a violation naming the reason;
      * no grid.inp is available: the answer is not knowable offline.
    """
    if eff.get('i_grid') is not None and _num_or_none(eff.get('i_grid')) != 2:
        return 'violation', None
    path = mesh_path or _mesh_deck(deck_path)
    mesh = _read_mesh_deck(path)
    if mesh is None:
        return 'unknown', (
            "required field '%s' is absent, and no %s was found beside the "
            "deck: on a terrain run the value may be supplied by a "
            "generation-2 grid.dat header, which the solver adopts before the "
            "parameter checks -- confirm the value in force in params.out, or "
            "state the key in the deck" % (name, MESH_DECK))
    base = os.path.basename(path)
    i_grid = _num_or_none(_mesh_value(mesh, 'i_grid'))
    i_topo = _num_or_none(_mesh_value(mesh, 'i_topo'))
    n_fit = _num_or_none(_mesh_value(mesh, 'n_fit'))
    if (1 if i_grid is None else i_grid) != 2:
        return 'violation', (
            "%s selects i_grid %g, not terrain-following (i_grid 2): its "
            "grid.dat header is generation 1 with n_fit 0 and carries no "
            "georeference, so no grid.dat header supplies it"
            % (base, 1 if i_grid is None else i_grid))
    if (1 if i_topo is None else i_topo) != 1:
        return 'violation', (
            "%s selects i_topo %g, not an elevation data set (i_topo 1): its "
            "grid.dat header is generation 1 with n_fit 0 and carries no "
            "georeference, so no grid.dat header supplies it" % (base, i_topo))
    if n_fit is not None and n_fit not in (1, 2, 3):
        return 'violation', (
            "%s states n_fit %g, which grid_generation refuses (1 bilinear, 2 "
            "quadratic, 3 cubic spline), so no grid.dat header supplies it -- "
            "the mesh carries no georeference" % (base, n_fit))
    stated = ' (the mesh deck states %s %s)' % (
        name, _mesh_value(mesh, name)) \
        if _mesh_value(mesh, name) is not None else ''
    return 'satisfied', (
        "required field '%s' is absent from the deck but supplied by the "
        "mesh: %s georeferences it (i_grid 2, i_topo 1, n_fit %s), so the "
        "run adopts the field from the generation-2 grid.dat header before "
        "the parameter checks%s -- confirm the value in force in params.out"
        % (name, base, 'default 1' if n_fit is None else '%g' % n_fit, stated))


# The class names of check_grid.f check_grid() (its cls table).
GRID_CLASS = {1: 'Cartesian', 2: 'terrain-following'}


def check_grid_class(eff, mesh, mesh_path, fail):
    """The deck's grid class against the class of its mesh deck.

    grid_generation builds the class its grid.inp states (`i_grid`, absent
    reads 1), and check_grid.f check_grid() refuses a grid.dat of the other
    class than the deck's `i_grid` when the run loads it.  The two values are
    compared in both directions, each truncated toward zero as both programs
    read an integer key; without a mesh deck there is no comparison, nor
    where the deck does not state `i_grid`, a required key whose absence the
    required-field rule refuses.  A value that is not a number is refused by
    the parse-level checks of its deck."""
    if mesh is None or 'i_grid' not in eff:
        return
    g = _num_or_none(eff['i_grid'])
    m = _mesh_value(mesh, 'i_grid')
    m = 1 if m is None else _num_or_none(m)
    if g is None or m is None or int(g) == int(m):
        return
    g, m = int(g), int(m)
    fail.append(
        "the deck states i_grid %d (%s) and %s builds i_grid %d (%s): "
        "check_grid.f check_grid() refuses the pair when the run loads "
        "grid.dat -- build the deck's class with grid_generation, or state "
        "the mesh's class in the deck"
        % (g, GRID_CLASS.get(g, 'no class'), os.path.basename(mesh_path), m,
           GRID_CLASS.get(m, 'no class')))


def _num_or_none(x):
    if x is None:
        return None
    try:
        return _num(x) if not isinstance(x, (int, float)) else x
    except (ValueError, TypeError):
        return None


def notes_for(present, bg_form=None):
    """Informational notes about a deck, as a list of strings.

    `bg_form` is the form of the staged background.neutral ('column' or
    'lattice'; None where none is staged), which the forest's fade NOTE reads.

    A THIRD channel beside violations and warnings: notes never change the
    verdict or the exit code, and validate() keeps its (fail, warn) contract.
    Four notes are recorded.  The first is the internal-tier keys the deck
    sets explicitly -- implementation choices, calibrated coefficients,
    decomposition details, instruments and restart-assembly mechanics whose
    defaults are the certified values.  Setting one is legitimate; it is
    reported because the generator never authors such a key unless the case
    spec names it, so an unexplained one in a deck is usually a leftover.

    The second mirrors the solver's own i_pencil_ion NOTE for the class where
    the exact ion-band partition is measured on one small vehicle alone
    (notes_pencil_ion()), so a HAND-WRITTEN deck learns of it offline instead
    of at run time (the generated path is covered upstream, by the
    iono_band_layout posture's advisory routing row).  The third mirrors the
    solver's patch-forest deck NOTEs (notes_amr()), the fourth its NOTEs of
    settings it runs as stated: keys the stated intent does not read and the
    packet windows that one cell or a zero width leaves without effect
    (notes_inert_intent()).
    """
    P = schema_io.get_parameters()
    out = []
    got = sorted(set(n for n in present
                     if P.get(base_name(n), {}).get('audience') == 'internal'))
    if got:
        # Deliberately "sets explicitly", not "overrides": an internal-tier
        # DEFAULT is the certified value, so a record that states one is either
        # departing from it or pinning it against a future change.  Both need a
        # stated reason, but calling a restatement an override (i_hdr_stamp 2 IS
        # the default) trains a reader to read the channel as boilerplate.
        out.append('internal-tier keys set explicitly: %s -- each states a '
                   'certified default outright, whether to override it or to '
                   'pin it; keep one only if the case record says why'
                   % ', '.join(got))
    out.extend(notes_pencil_ion(present))
    out.extend(notes_amr(present, bg_form))
    out.extend(notes_inert_intent(present))
    return out


# The keys of the wave source, in the order check_inputs.f tests them for its
# NOTE at i_wave_source 0.
WAVE_SOURCE_KEYS = ('amplitude', 'omega', 'lambda_x', 'lambda_y', 'lambda_z',
                    'packet_cent_x', 'packet_cent_y', 'packet_cent_z',
                    'packet_width_x', 'packet_width_y', 'packet_width_z',
                    'i_gw_xy_dir', 'i_gw_z_dir')


def notes_inert_intent(present):
    """The offline twins of the solver's NOTEs of settings it runs as stated
    (rule R5 of doc/source/developer/parameters.rst, its NOTE branch;
    check_inputs.f value_refusals block): a key of the wave source stated at
    i_wave_source 0, named by the first stated with the count of the others;
    at i_wave_source 1, per direction in the order x, y, z, a nonzero packet
    width along a direction of one cell (the window multiplies the whole
    wave by its value at that cell; in z packet_cent_z is then also the
    reference height) and a stated packet centre whose width
    is 0 (no window is formed and the wave does not depend on it); and
    t_force stated at i_damp_wind 0.  Informational only: the solver runs
    such a deck."""
    eff = effective(present)
    out = []
    i_ws = int(_as_num(eff.get('i_wave_source', 0)) or 0)
    if i_ws == 0:
        got = [k for k in WAVE_SOURCE_KEYS if k in present]
        if got:
            more = (' (and %d more key(s))' % (len(got) - 1)
                    if len(got) > 1 else '')
            out.append('the deck states %s%s of the wave source, which '
                       'i_wave_source 0 does not read: no wave is formed'
                       % (got[0], more))
    elif i_ws == 1:
        for a in 'xyz':
            w = _as_num(eff.get('packet_width_' + a, 0.0))
            n = _as_num(eff.get('N' + a))
            if not isinstance(w, (int, float)):
                continue
            if w != 0.0 and n == 1:
                out.append('packet_width_%s is stated but %s has one cell '
                           '(N%s = 1): the window multiplies the whole wave '
                           'by its value at that cell (1 where the cell '
                           'centre is packet_cent_%s)%s'
                           % (a, a, a, a,
                              ', and packet_cent_z is the reference height '
                              'of the dispersion relation and of the '
                              'envelope' if a == 'z' else ''))
            if 'packet_cent_' + a in present and w == 0.0:
                out.append('packet_cent_%s is stated but packet_width_%s is '
                           '0: no %s window is formed, and the wave does not '
                           'depend on packet_cent_%s' % (a, a, a, a))
    if (int(_as_num(eff.get('i_damp_wind', 0)) or 0) == 0
            and 't_force' in present):
        out.append('the deck states t_force, which i_damp_wind 0 does not '
                   'read: the background wind stands as stated from t = 0')
    return out


def notes_amr(present, bg_form=None):
    """The offline twins of the solver's patch-forest deck NOTEs (issue #887).

    Three, each on the predicate check_inputs.f uses, informational only:

      * a z_tmean band on a forest deck: the forest does not reach
        neutral_tmean.f and writes none of the T_dom, Tb_dom, T_band and
        Tb_band columns, so the band is inert (the solver states it instead
        of announcing the band);
      * the hysteresis band of the curvature indicators: amr_ind 3 and 4 read
        undivided second differences, which a (2,2) bisection divides by four
        on a resolved feature, so with amr_alo >= amr_ahi/4 a feature whose
        level-0 measure lies between amr_ahi and 4*amr_alo is refined and
        released on alternate checks;
      * the fade band of the frames class: a refinement window reaching below
        z1_fade on a terrain deck with a lattice background.neutral (stated
        too where none is staged, `bg_form` None); the exact rule (the patch
        row containing deck row k_fade + 2) needs the mesh and the frame
        count, so the solver checks it at load and prints the smallest
        admissible z_amr_lo.
    (check_inputs.f z_tmean block and i_amr block;
    amr_driver.f amr_fade_admit())"""
    eff = effective(present)
    i_amr = int(_as_num(eff.get('i_amr', 0)) or 0)
    if i_amr < 1:
        return []
    out = []
    z1 = _as_num(eff.get('z_tmean1', 0.0)) or 0.0
    z2 = _as_num(eff.get('z_tmean2', 0.0)) or 0.0
    if (z1 != 0.0 or z2 != 0.0) and z2 > z1:
        out.append('z_tmean1/z_tmean2 on a patch-forest deck (i_amr >= 1): '
                   'the forest does not reach neutral_tmean.f and writes no '
                   'T_dom, Tb_dom, T_band or Tb_band column, so the band is '
                   'inert')
    if i_amr != 1:
        return out
    ind = int(_as_num(eff.get('amr_ind', 1)) or 0)
    ahi = _as_num(eff.get('amr_ahi', 0.0)) or 0.0
    alo = _as_num(eff.get('amr_alo', 0.0)) or 0.0
    nreg = int(_as_num(eff.get('amr_regrid_int', 0)) or 0)
    if nreg > 0 and ind in (3, 4) and ahi > alo and alo >= 0.25 * ahi:
        out.append('amr_alo >= amr_ahi/4 on the curvature indicator '
                   '(amr_ind %d): a resolved feature refined at amr_ahi '
                   'reads about amr_ahi/4 on its children (the undivided '
                   'second difference scales with the spacing squared), so '
                   'a feature whose level-0 measure lies between amr_ahi '
                   'and 4*amr_alo is refined and released on alternate '
                   'checks; state amr_alo < amr_ahi/4 = %g for a hysteresis '
                   'band' % (ind, 0.25 * ahi))
    grid = int(_as_num(eff.get('i_grid', 1)) or 1)
    lmax = int(_as_num(eff.get('amr_max_level', 0)) or 0)
    smap = int(_as_num(eff.get('i_amr_static_map', 0)) or 0)
    fade = _as_num(eff.get('z1_fade', 0.0)) or 0.0
    zlo = _as_num(eff.get('z_amr_lo', 0.0)) or 0.0
    if (grid == 2 and bg_form != 'column' and lmax >= 1 and smap == 0
            and (fade == 0.0 or zlo < fade)):
        out.append('the AMR refinement band starts below the terrain fade '
                   'top z1_fade: with a time-dependent lattice (Ntwind > 1) '
                   'z_amr_lo must lie above the top of the patch row '
                   'containing the deck row two rows above the fade top; '
                   'the solver checks the exact rule at load '
                   '(amr_fade_guard) and prints the smallest admissible '
                   'z_amr_lo')
    return out


def notes_pencil_ion(present):
    """The offline twins of the solver's i_pencil_ion NOTEs.

    The first is the resolution note (issue #332): with the intent armed and
    w_pencil_ion absent, the weight the run uses is resolved from the
    calibration record of its restart header, which is a run artifact this
    validator never sees -- exactly as grid.dat is -- so any layout the
    DECK-ONLY instruments predict (this validator and check_decomp.py) is
    the FALLBACK layout.  estimate_mem is not one of them: it runs the
    solver's own pre-read of that record and sizes the layout the leg will
    actually run.  The second is the
    solver's unzoned-2-D NOTE, on the same predicate the solver uses: the
    exact ion-band partition armed on a slab ionosphere deck (i_amr 0) that
    is neither 3-D nor zoned; the measurement is the slab's layout, so the
    forest does not print it (issue #887).  On that class the shipped
    band-cut selection measured +1.9 % whole step on one small one-way
    vehicle (IonoQuiet np8, a 7-second run -- noise class, issue #276) and
    is not measured at production size, while it measured -4.1 % on the
    zoned 2-D np96 class
    (rank-count-specific: at np48 that selection measured 8.90 % MORE
    expensive per step than the weight-1.2 layout, issue #306), -7.0 %
    unzoned 3-D and -27 % zoned 3-D.  Both are informational only, exactly
    like the solver: nothing is refused, and the verdict does not change.
    Under i_amr >= 1 the resolution note is replaced by the solver's forest
    NOTE: the partition cuts the base slab of the patch forest (the host of
    the ion module) and the layout meter is disarmed there, so an unstated
    weight is the compiled default and the offline prediction is the
    layout.  The default is read from the schema record of w_pencil_ion
    (set_labels.f is its authority), never restated here; the solver's
    NOTE prints the weight in force the same way.
    (check_inputs.f i_pencil_ion block;
    skill/stages/perf/reference/measured-baselines.md)"""
    eff = effective(present)
    if int(_as_num(eff.get('i_pencil_ion', 0)) or 0) != 1:
        return []
    if int(_as_num(eff.get('i_ionosphere', 0)) or 0) < 1:
        return []
    out = []
    w_dflt = str(_num(schema_io.get_parameters()['w_pencil_ion']['default']))
    if int(_as_num(eff.get('i_amr', 0)) or 0) >= 1:
        # The forest host (issue #347): the partition cuts the base slab of
        # the patch forest, the host of the ion module, and the layout meter
        # is disarmed under i_amr, so no calibration record is resolved --
        # the layout predicted offline at the fallback IS the layout of an
        # unstated weight.
        out.append('i_pencil_ion 1 under i_amr >= 1: the exact ion-band '
                   'partition cuts the base slab of the patch forest, which '
                   'hosts the ion module, while the leaves keep their own '
                   'partition; the slab layout meter is disarmed under the '
                   'forest, so a stated w_pencil_ion pins the cut and an '
                   'unstated one takes the compiled default %s (no '
                   'calibration from the restart record)' % w_dflt)
    elif 'w_pencil_ion' not in present:
        out.append('i_pencil_ion 1 with w_pencil_ion absent: the weight in '
                   'force is resolved at run time from the calibration '
                   'record of the restart header (issue #332), which is a '
                   'run artifact this validator never reads, so any layout '
                   'predicted offline -- here, or by '
                   'stages/grid/scripts/check_decomp.py -- is the FALLBACK '
                   'layout at w_pencil_ion %s; state the key to pin the '
                   'weight, or read the weight in force off the run\'s own '
                   'layout echo' % w_dflt)
    if int(_as_num(eff.get('Ny', 1)) or 1) != 1:
        return out
    if _zoned(present):
        return out
    if int(_as_num(eff.get('i_amr', 0)) or 0) >= 1:
        return out
    out.append('i_pencil_ion 1 on an unzoned 2-D ionosphere deck: the exact '
               'ion-band partition measured +1.9% whole step (noise class) '
               'on one small one-way unzoned 2-D vehicle (IonoQuiet np8, '
               'issue #276) and is not measured at production size, where '
               'the run\'s layout calibration line states the measured cell '
               'and band rates; it measured -4.1% zoned 2-D np96 (at np48 '
               'that selection measured 8.90% MORE expensive per step than '
               'the weight-1.2 layout, issue #306), -7.0% unzoned 3-D and '
               '-27% zoned 3-D')
    return out


# ---------------------------------------------------------------------------
# The load's refusals that read the staged run (issue #968).
# ---------------------------------------------------------------------------
# A deck the parameter checks pass can still be refused at the load by a rule
# that reads a staged input: the wind ramp's mask against the highest terrain
# node zb_top of grid.dat (get_background.f get_background()), the terrain wall
# forcing against the 240-byte block of a lattice background.neutral
# (wall_ladder.f wl_load()), the #records of a column background.neutral
# outside the class that books them and with u and v under the wind ramp
# (background_frames.f bak_frames_read()), and a background.neutral the
# reader stops on (neutral_file.f nf_read()).  Where the deck's directory
# holds the input (or its path is given), the rule is applied with the
# solver's sentence and the deck reads INVALID; elsewhere the rule is named in
# the could-not-check channel with the input it needs, and the verdict is the
# deck's alone.  The sentences below are the solver's, held to the source by
# tests/test_staged_refusals.py (a reworded refusal fails that test).
STAGED_MESH = 'grid.dat'
STAGED_NEUTRAL = 'background.neutral'
_RT_MASK = 'get_background.f get_background()'
_RT_WALL = 'wall_ladder.f wl_load()'
_RT_FRAMES = 'background_frames.f bak_frames_read()'
_RT_READ = 'neutral_file.f nf_read()'
_RT_HEADER = 'wind_header.f wind_header()'
_RT_INTERP = 'background_interp.f interp_background()'
_RT_INIT = 'init.f init()'

MASK_PAIR_BELOW = (
    "the wind ramp's mask starts at %s m, below the highest terrain node "
    "zb_top = %s m: the terrain above it would be forced impulsively at "
    "t = 0; omit the pair, or state zc_damp_wind - zw_damp_wind >= zb_top.")
MASK_NO_EXTENT = (
    "the wind ramp's mask has no extent above the terrain (upper edge %s m, "
    "zb_top %s m); state a z1_fade above the terrain or the pair.")
WALL_CLASS = (
    "the terrain wall forcing (wall_ladder.f) evaluates the background's own "
    "column at the wall height; this deck's background class has no such "
    "column: %s.")
WALL_CLASS_REPAIR = (
    "Supply a single-column lattice background.neutral with absolute heights "
    "and i_spline 1, or a column background.neutral.")
# the clauses of the class chain that read the lattice's 240-byte block, in
# the order of the chain (its deck clauses i_full and i_spline are schema rows)
WALL_WHY_GRID = 'i_wind_grid %d'
WALL_WHY_ROT = 'rotated winds on the patch forest'
LATTICE_ISOTHERMAL = (
    "Isothermal boundary conditions do not apply for time varying "
    "background!")
LATTICE_Z0_ABOVE = "z0 lies above the top node of the lattice background.neutral"
LATTICE_LATLON_REARTH = (
    "background.neutral is a lattice on a lat-lon grid with more than one "
    "horizontal node, so R_earth scales the plate-carree sampling of every mesh "
    "column: supply the physical radius in metres.")
LATTICE_STRUCTURED_WALL = (
    "background.neutral is horizontally structured (Nxwind =%s, Nywind =%s) "
    "on the terrain mesh with a wall bottom (iubc_z1 0, 1 or 11): the wall "
    "face of the background-flux register is the wall ladder of one column "
    "(wall_ladder.f), which cannot represent wall face values that differ at "
    "one height.  Supply a single-column lattice (Nxwind = Nywind = 1).")
FRAMES_ENVELOPE = (
    "the #records of background.neutral are supported on the plain-Cartesian "
    "single-zone class only (i_grid=1, no i_full, no zones, no "
    "i_restart=2 re-carve); the patch forest of that class is admitted "
    "(issue #353).")
RAMP_RECORDS = (
    "%s states u and v in its #records block (the layout of T, u and v "
    "records) while the wind ramp is armed (i_damp_wind 1): the onset ramp "
    "writes the background wind column on its own schedule.  Set i_damp_wind "
    "0, or state u and v in #static.")


def _f3(x):
    """A value as the solver writes it here: f24.3, left-adjusted and
    trimmed (the cfm buffers of get_background(), wall_ladder.f wl_fx())."""
    return '%.3f' % x


def staged_inputs(deck_path, grid=None, neutral=None):
    """{'grid': path or None, 'neutral': ...}: the staged inputs the load's
    refusals and the file-derived fields read -- the path given, else the
    file of the solver's name in the deck's own directory (the run directory
    the solver starts in), else None.  No ancestor is searched: a staged
    input belongs to one run directory."""
    d = os.path.dirname(os.path.abspath(deck_path))
    out = {}
    for key, given, name in (('grid', grid, STAGED_MESH),
                             ('neutral', neutral, STAGED_NEUTRAL)):
        p = given if given else os.path.join(d, name)
        out[key] = os.path.abspath(p) if os.path.isfile(p) else None
    return out


def _reader_paths():
    """The stage readers of grid.dat and background.neutral (postprocess
    grid_io.py, assimilation wind_file.py), importable from here."""
    stages = os.path.dirname(os.path.dirname(HERE))
    for sub in ('postprocess', 'assimilation'):
        p = os.path.join(stages, sub, 'scripts')
        if p not in sys.path:
            sys.path.append(p)


def background_fields(staged):
    """Read the staged background.neutral once: (fields, nf, stop).

    `fields` is the schema's file-derived fields ({bg_form, bg_law}) of the
    file, `nf` the reader's record (wind_file.read_neutral()), `stop` the
    reader's message where the file breaks a rule of its specification (the
    solver's reader stops on it before the first step).  (None, None, None)
    where no file is staged.  Where the reader cannot be imported (it needs
    numpy), the file is taken as not staged: staged['neutral'] moves to
    staged['neutral_unread'] = (path, reason), and every rule that reads it
    is a could-not-check note.  The faces rules of the specification, which
    need the mesh, are not read here."""
    path = staged.get('neutral')
    if path is None:
        return None, None, None
    _reader_paths()
    try:
        import wind_file
    except ImportError as e:
        staged['neutral_unread'] = (
            path, "the reader wind_file.py needs numpy (%s); run under "
                  "WARMX_PYTHON" % e)
        staged['neutral'] = None
        return None, None, None
    try:
        nf = wind_file.read_neutral(path)
    except wind_file.NeutralError as e:
        return None, None, str(e)
    fields = {'bg_form': nf.form, 'bg_law': nf.gravity['law']}
    staged.setdefault('applied', []).append(STAGED_NEUTRAL)
    staged['fields'] = fields
    return fields, nf, None


def _unchecked(what, routine, needs, why=None):
    """A could-not-check note for one load refusal."""
    return ("could not check the load's refusal of %s (%s): it reads %s, %s"
            % (what, routine, needs,
               why or "which is not staged beside the deck (stage the run "
                      "directory, or name the file with --grid or --neutral)"))


def staged_findings(present, eff, staged, fail, notes, mesh_deck=None,
                    nf=None):
    """Apply the load's refusals that read a staged input (issue #968).

    `nf` is the staged background.neutral as background_fields() read it
    (None where none is staged or the reader stopped on it).  The refusals
    and their classes, mirrored from the solver:

      * get_background.f get_background(), at i_damp_wind 1 on a terrain
        deck (i_grid 2, where zb_top is the highest node of the terrain
        master, grid_metrics.f metrics3()): a stated pair (both
        zc_damp_wind and zw_damp_wind present) whose lower
        edge zc_damp_wind - zw_damp_wind lies below zb_top; a derived pair
        (the pair not stated) whose upper edge -- the deck's z1_fade, or
        the domain top zg(Nz+1) where z1_fade is 0 -- lies at or below
        zb_top.  Both read grid.dat.  The same two refusals on a mesh
        without terrain (i_grid 1): _flat_mask_findings().
      * background_frames.f bak_frames_read(), on every mesh: the #records
        of a column background.neutral outside the plain-Cartesian
        single-zone class (i_grid 1, no i_full, no zones, no i_restart 2),
        and records that state u and v under the wind ramp
        (i_damp_wind 1).  Both read the #records block.
      * wall_ladder.f wl_load(), on the wall-live class
        (wall_ladder.f wl_live(): i_grid 2, i_backg_flux 1, iubc_z1 0, 1
        or 11): on a lattice background.neutral with i_full 0 and i_spline
        1, the class chain's clauses that read the 240-byte block, first
        hit stated (i_wind_grid of magnitude 2 or 3, a geographic lattice
        on a rotated patch forest).  The
        gas-constant refusal reads the composition ladder the load forms
        from the #composition table over the rows up to zb_top; it is never
        reached on a one-row table (one gas on every row) and is named as
        unchecked elsewhere, the ladder not being formed offline.

      * on every mesh, a lattice background.neutral: of more than one frame
        with an isothermal boundary condition (an itbc_* of 1;
        wind_header.f wind_header()), and a z0 above the top node of its z
        axis (background_interp.f interp_background()): _lattice_findings().

    Every refusal that applies is listed; the load prints the first it meets
    and stops.
    """
    num = lambda k, d=0: (_num_or_none(eff.get(k)) if eff.get(k) is not None
                          else d)
    grid = _num_or_none(eff.get('i_grid'))
    _records_findings(present, eff, staged, fail, notes, nf)
    _lattice_findings(eff, staged, fail, notes, nf)
    if grid == 1:
        _flat_mask_findings(present, eff, staged, mesh_deck, fail, notes)
        return
    if grid != 2:
        return
    # the form: None where no file is staged; a file the reader stops on is
    # the reader's finding alone
    lattice = None if staged.get('neutral') is None else (
        nf is not None and nf.form == 'lattice')
    wall_live = (num('i_backg_flux') == 1 and num('iubc_z1', None) in (0, 1, 11))
    wall_cls = (wall_live and num('i_full') != 1 and num('i_spline', 1) == 1)

    # --- the wind ramp's mask: zb_top of grid.dat
    mask = []
    if num('i_damp_wind') == 1:
        pair = 'zc_damp_wind' in present and 'zw_damp_wind' in present
        mask.append('pair' if pair else 'derived')
    if mask:
        mesh, why = None, None
        if staged.get('grid') is not None:
            try:
                _reader_paths()
                import grid_io
                dims = tuple(num(k, None) for k in ('Nx', 'Ny', 'Nz'))
                dims = None if None in dims else tuple(int(v) for v in dims)
                mesh = grid_io.read_mesh(staged['grid'], dims=dims, i_grid=2)
            except (ImportError, ValueError) as e:
                why = "and the staged %s could not be read (%s)" % (
                    staged['grid'], e)
        what = {'pair': 'a stated wind-ramp mask below the highest terrain '
                        'node zb_top',
                'derived': 'a derived wind-ramp mask with no extent above '
                           'zb_top'}[mask[0]]
        if mesh is None:
            notes.append(_unchecked(what, _RT_MASK, 'zb_top of grid.dat', why))
        else:
            zb_top = grid_io.terrain_extremes(mesh)[0]
            staged.setdefault('applied', []).append(STAGED_MESH)
            src = '%s, zb_top from %s' % (_RT_MASK, staged['grid'])
            if mask[0] == 'pair':
                low = num('zc_damp_wind') - num('zw_damp_wind')
                if low < zb_top:
                    fail.append("load refusal (%s): %s" % (
                        src, MASK_PAIR_BELOW % (_f3(low), _f3(zb_top))))
            else:
                z_hi = num('z1_fade') or 0.0
                if z_hi == 0.0:
                    z_hi = float(mesh.z[-1])
                if z_hi <= zb_top:
                    fail.append("load refusal (%s): %s" % (
                        src, MASK_NO_EXTENT % (_f3(z_hi), _f3(zb_top))))

    # --- the terrain wall forcing: the lattice's 240-byte block
    if wall_cls and lattice is not False:
        if nf is None:
            notes.append(_unchecked(
                "a lattice background.neutral whose 240-byte block "
                "(i_wind_grid) gives the terrain wall forcing no column",
                _RT_WALL, 'the block of a lattice background.neutral'))
        else:
            bt = nf.block_tokens
            src = '%s, block of %s' % (_RT_WALL, staged['neutral'])
            g = 0 if bt['i_grid'] is None else int(bt['i_grid'])
            clause = None
            if abs(g) in (2, 3):
                clause = WALL_WHY_GRID % g
            elif (num('i_amr') == 1 and (num('rot_coords') or 0.0) != 0.0
                  and g < 0):
                clause = WALL_WHY_ROT
            if clause is not None:
                fail.append("load refusal (%s): %s %s" % (
                    src, WALL_CLASS % clause, WALL_CLASS_REPAIR))
    if wall_live and num('i_full') != 1 and not (
            nf is not None and len(nf.composition['rows']) == 1):
        notes.append(_unchecked(
            "gas constants that vary over the terrain's height range",
            _RT_WALL, 'the composition ladder formed from the #composition '
            'table of background.neutral up to zb_top of grid.dat',
            'which this validator does not form'))


ITBC = ('itbc_x1', 'itbc_x2', 'itbc_y1', 'itbc_y2', 'itbc_z1', 'itbc_z2')


def _lattice_findings(eff, staged, fail, notes, nf):
    """The load refusals of a lattice background.neutral that its block
    decides: a lattice of more than one frame (Ntwind > 1) with an
    isothermal boundary condition (an itbc_* of 1;
    wind_header.f wind_header()), a z0 above the top node of the lattice's
    z axis (background_interp.f interp_background()), and the two of
    init.f init(): a lattice on a lat-lon grid (i_wind_grid < 0) with more than one
    horizontal node under a placeholder R_earth (at most 1.0e6 m), and a
    horizontally structured lattice on the terrain mesh (i_grid 2) with the
    background-flux register live (i_backg_flux 1) over a wall bottom whose
    advective flux is masked with no characteristic replacement (iubc_z1 of
    at most 1, or 11; face_bc_kill.f face_bc_kill()).  Without a staged file
    each is named in the could-not-check channel where the deck could meet
    it: an itbc_* of 1, a z0 above 0, a placeholder R_earth, the wall
    bottom of the terrain mesh with the register live."""
    num = lambda k, d=0: (_num_or_none(eff.get(k)) if eff.get(k) is not None
                          else d)
    iso = [k for k in ITBC if num(k) == 1]
    z0 = num('z0') or 0.0
    r_earth = num('R_earth', None)
    placeholder = r_earth is not None and r_earth <= 1.0e6
    ub = num('iubc_z1', None)
    wall = (num('i_grid') == 2 and num('i_backg_flux') == 1 and ub is not None
            and (ub <= 1 or ub == 11))
    if nf is None:
        if staged.get('neutral') is not None:
            return                          # the reader's stop is the finding
        if placeholder:
            notes.append(_unchecked(
                'a lattice on a lat-lon grid with more than one horizontal node '
                'under a placeholder R_earth', _RT_INIT,
                'the grid code and the node counts of a lattice '
                'background.neutral'))
        if wall:
            notes.append(_unchecked(
                'a horizontally structured lattice over the wall bottom of the '
                'terrain mesh', _RT_INIT,
                'the node counts of a lattice background.neutral'))
        if iso:
            notes.append(_unchecked(
                'an isothermal boundary condition (%s 1) on a time-dependent '
                'lattice' % iso[0], _RT_HEADER,
                'the frame count Ntwind of a lattice background.neutral'))
        if z0 > 0.0:
            notes.append(_unchecked(
                'a z0 above the top node of a lattice', _RT_INTERP,
                'the z axis of a lattice background.neutral'))
        return
    if nf.form != 'lattice':
        return
    src = '%s, block of %s' % (_RT_HEADER, staged['neutral'])
    if iso and int(nf.block_tokens['Ntwind']) > 1:
        fail.append("load refusal (%s): %s (%s 1)" % (
            src, LATTICE_ISOTHERMAL, iso[0]))
    bt = nf.block_tokens
    nxw, nyw = int(bt['Nxwind']), int(bt['Nywind'])
    grid = bt.get('i_grid')
    src_i = '%s, block of %s' % (_RT_INIT, staged['neutral'])
    if (placeholder and grid is not None and int(grid) < 0
            and not (nxw == 1 and nyw == 1)):
        fail.append("load refusal (%s): %s (R_earth %s m)" % (
            src_i, LATTICE_LATLON_REARTH, _f3(r_earth)))
    if wall and (nxw > 1 or nyw > 1):
        fail.append("load refusal (%s): %s (iubc_z1 %s)" % (
            src_i, LATTICE_STRUCTURED_WALL % (nxw, nyw), int(ub)))
    z_top = float(nf.coords['z'][-1])
    if z0 > z_top:
        fail.append("load refusal (%s, z axis of %s): %s (z0 %s m, top node "
                    "%s m)" % (_RT_INTERP, staged['neutral'], LATTICE_Z0_ABOVE,
                               _f3(z0), _f3(z_top)))


def _records_findings(present, eff, staged, fail, notes, nf):
    """The two refusals of background_frames.f bak_frames_read(), on every
    mesh: the #records of a column background.neutral outside the
    plain-Cartesian single-zone class, and records that state u and v under
    the wind ramp.  Without a staged file each is named in the
    could-not-check channel where the deck could meet it."""
    num = lambda k, d=0: (_num_or_none(eff.get(k)) if eff.get(k) is not None
                          else d)
    outside = (num('i_grid') != 1 or num('i_full') == 1
               or (num('k_interface1') or 0) != 0
               or num('i_restart') == 2)
    ramp = num('i_damp_wind') == 1
    if nf is None:
        if staged.get('neutral') is not None:
            return                          # the reader's stop is the finding
        if outside:
            notes.append(_unchecked(
                'a #records block of background.neutral outside the '
                'plain-Cartesian single-zone class', _RT_FRAMES,
                'line 1 and the #records block of background.neutral'))
        if ramp:
            notes.append(_unchecked(
                'records that state u and v under the wind ramp (i_damp_wind '
                '1)', _RT_FRAMES, 'the names line of the #records block of '
                'background.neutral'))
        return
    rec = nf.records if nf.form == 'column' else None
    if rec is None:
        return
    src = '%s, #records of %s' % (_RT_FRAMES, staged['neutral'])
    if outside:
        fail.append("load refusal (%s): %s" % (src, FRAMES_ENVELOPE))
    if ramp and 'u' in rec['names']:
        fail.append("load refusal (%s): %s" % (
            src, RAMP_RECORDS % STAGED_NEUTRAL))


def _flat_mask_findings(present, eff, staged, mesh_deck, fail, notes):
    """The two refusals of the wind ramp's mask, at i_damp_wind 1, on a mesh
    without terrain (get_background.f get_background()).

    At i_grid 1 grid_metrics.f metrics1() sets zb_top to the bottom of the
    vertical mesh, x_min(3) = zg(1), and metrics3(), which moves it to the
    highest terrain node, is not called (read_grid_p.f); the refusals are not
    guarded by the class.  A stated pair is refused when its
    lower edge zc_damp_wind - zw_damp_wind lies below zg(1); a derived pair
    when its upper edge, the deck's z1_fade (the top zg(Nz+1) where it is 0),
    lies at or below zg(1).  zg(1) and zg(Nz+1) are read from a staged
    grid.dat (grid_io.read_mesh()), else from the z extent of the mesh deck
    `mesh_deck` = (path, {key: value}) that builds it (z0 and z1, or the
    extent triple, grid_cartesian.f x_extent block); without either, each
    refusal is named in the could-not-check channel."""
    num = lambda k, d=0: (_num_or_none(eff.get(k)) if eff.get(k) is not None
                          else d)
    if num('i_damp_wind') != 1:
        return
    pair = 'zc_damp_wind' in present and 'zw_damp_wind' in present
    kind = 'pair' if pair else 'derived'
    what = {'pair': 'a stated wind-ramp mask below zb_top, the bottom zg(1) '
                    'of a mesh without terrain',
            'derived': 'a derived wind-ramp mask with no extent above zb_top, '
                       'the bottom zg(1) of a mesh without terrain'}[kind]
    needs = 'zg(1) of grid.dat, or the z extent of grid.inp'
    z_bot = z_top = src = why = None
    if staged.get('grid') is not None:
        try:
            _reader_paths()
            import grid_io
            dims = tuple(num(k, None) for k in ('Nx', 'Ny', 'Nz'))
            dims = None if None in dims else tuple(int(v) for v in dims)
            m = grid_io.read_mesh(staged['grid'], dims=dims, i_grid=1)
        except (ImportError, ValueError) as e:
            why = "and the staged %s could not be read (%s)" % (
                staged['grid'], e)
        else:
            z_bot, z_top = float(m.z[0]), float(m.z[-1])
            src = 'zb_top = zg(1) from %s' % staged['grid']
            staged.setdefault('applied', []).append(STAGED_MESH)
    elif mesh_deck is not None:
        path, mesh = mesh_deck
        z_bot, z_top = _mesh_axis_bounds(mesh, 'z')
        if z_bot is None:
            why = ("and the z extent of %s does not resolve (state z0 and z1)"
                   % path)
        else:
            src = 'zb_top = zg(1) = z0 of %s' % path
    if z_bot is None:
        notes.append(_unchecked(what, _RT_MASK, needs, why))
        return
    if kind == 'pair':
        low = num('zc_damp_wind') - num('zw_damp_wind')
        if low < z_bot:
            fail.append("load refusal (%s, %s): %s" % (
                _RT_MASK, src, MASK_PAIR_BELOW % (_f3(low), _f3(z_bot))))
    else:
        z_hi = num('z1_fade') or 0.0
        if z_hi == 0.0:
            z_hi = z_top
        if z_hi <= z_bot:
            fail.append("load refusal (%s, %s): %s" % (
                _RT_MASK, src, MASK_NO_EXTENT % (_f3(z_hi), _f3(z_bot))))


def validate(deck_path, mesh_path=None, notes=None, staged=None):
    """(fail, warn) for one deck.

    `notes` is an optional list the informational channel is appended to; the
    (fail, warn) return is unchanged, so every caller that ignores it keeps
    working and no note can move the verdict.  `staged` is the dict of
    staged_inputs(); None reads the files beside the deck (issue #968).
    The file-derived fields of the schema are filled from the staged
    background.neutral (background_fields()); without one, a rule whose
    verdict depends on them is a could-not-check note.
    """
    P = schema_io.get_parameters()
    S = schema_io.load_schema()
    rl = S['required_logic']
    if notes is None:
        notes = []
    parsed = parse_deck(deck_path)
    present = parsed['present']
    eff = effective(present)
    if staged is None:
        staged = staged_inputs(deck_path)
    fields, nf, stop = background_fields(staged)
    unknown = file_field_domains()
    if fields is not None:
        eff.update(fields)
        unknown = {}
    unread = []                       # rules a missing file leaves unchecked
    mesh = None
    mesh_parsed = None
    if mesh_path and os.path.isfile(mesh_path):
        mesh_parsed = parse_deck(mesh_path, solver_deck=False)
        mesh = {k: _as_num(v) for k, v in mesh_parsed['present'].items()}

    fail, warn = list(parsed['fails']), list(parsed['warns'])
    if mesh_parsed is not None:
        # the mesh deck is read by the SAME read_params, so its parse
        # violations are the run's violations too (messages carry its basename).
        # Structural rules (terminator, trailing newline, indentation) and the
        # keys shared with warmx.inp are judged here; the mesh-only keywords
        # have their own label table -- stages/grid/scripts/check_grid_inp.py
        # owns those, and it applies the same token grammar.
        # A repeated key of the mesh deck is the program's own rule, the last
        # record kept without a message: a warning, as check_grid_inp.py gives.
        fail.extend(mesh_parsed['fails'])
        warn.extend(mesh_parsed['warns'])
        for kw in sorted(set(mesh_parsed['dups'])):
            warn.append("duplicate keyword '%s' in %s: grid_generation keeps "
                        "the last record (param_reader.f read_params())"
                        % (kw, os.path.basename(mesh_path)))
    check_grid_class(eff, mesh, mesh_path, fail)
    if mesh is None:
        notes.append("no mesh deck grid.inp was found beside the deck or up "
                     "its bounded ancestor walk (_mesh_deck()), so the grid "
                     "class and the slice and region requests were not "
                     "checked against the mesh (name it as the second "
                     "argument)")
    for p in parsed['placeholders']:
        fail.append("unfilled placeholder: %s" % p)
    for kw in set(parsed['dups']):
        fail.append("duplicate keyword '%s' (solver repeat-precedence is undocumented)" % kw)

    # unknown keyword rejection (a stepping program refuses the deck)
    for key in present:
        if not schema_io.is_known_label(key):
            fail.append("unknown keyword '%s' (not a warmx.inp parameter)" % key)

    # value checks
    for key, value in present.items():
        bn = base_name(key)
        rec = P.get(bn)
        if rec and 'value_checks' in rec:
            # a numeric value-checked field whose token did not parse as a number
            # (e.g. a Fortran form we don't normalize) escapes range checks -> flag it
            if isinstance(value, str) and rec.get('compare_as') != 'string_exact':
                try:
                    _num(value)
                except (ValueError, TypeError):
                    fail.append("value check: %s=%r is not a parseable number" % (key, value))
                    continue
            err = check_value(key, value, rec['value_checks'])
            if err:
                fail.append("value check: %s" % err)

    # required: unconditional + promotions(when)
    required_now = set(rl['unconditional_required'])
    for pr in rl['promote']:
        holds, ok = eval_when(pr['when'], eff, present)
        if not ok:
            continue                        # time-series etc. handled separately
        if holds:
            required_now |= set(pr['labels'])
    # The labels an 'or_supplied_by: grid_header' row may have satisfied by the
    # mesh instead of by the deck (issue #314): the row names the escape, the
    # schema names the adoptable set, and the intersection is what this
    # validator may excuse.
    adoptable = set(rl.get('grid_header_adoptable', []))
    from_header = set()
    for pr in rl['promote']:
        if pr.get('or_supplied_by') == 'grid_header':
            from_header |= set(pr['labels']) & adoptable
    for name in sorted(required_now):
        if name not in present:
            extra = ''
            if name in from_header:
                verdict, msg = _georef_supplied_by_mesh(name, deck_path,
                                                        mesh_path, eff)
                if verdict in ('satisfied', 'unknown'):
                    notes.append(msg)
                    continue
                if msg:
                    extra = ' -- ' + msg
            cond = P.get(name, {}).get('required_condition')
            why = (' [%s]' % cond) if cond else ''
            fail.append("required field '%s' is missing%s%s"
                        % (name, extra, why))
    check_timeseries(present, eff, fail)
    check_interface_contiguity(present, fail)
    check_zone_filter_planes(present, eff, fail)
    check_full_grid_zoned(present, fail)
    check_zoned_streams(present, eff, fail)
    armed = check_region_streams(present, eff, fail, warn)
    check_product_field_lists(present, fail)

    # cross-field value constraints (guard holds -> assertion must hold); a
    # rule whose verdict depends on an unstaged file-derived field is noted
    for cf in S.get('cross_field_constraints', []):
        # a row may name keys that must be PRESENT for the guard to hold (the
        # solver's found() idiom: an absent key is the required-logic row's
        # finding, not this one's)
        if any(x not in present for x in cf.get('present', [])):
            continue
        # ... and keys that must be ABSENT, the mirror of the same idiom: a
        # rule whose branch the solver selects with .not. found() (the
        # presence rules of the wind ramp's mask pair)
        if any(x in present for x in cf.get('absent', [])):
            continue
        bad, ok = _file_verdict('(%s) and not (%s)' % (
            strip_note(cf['when']), cf['assert']), eff, unknown)
        if ok and bad:
            fail.append("cross-field: %s" % cf['message'])
        elif ok and bad is None:
            unread.append(cf['message'])
    # forbidden-when (guard holds -> these fields must be ABSENT, unless the
    # row carries an 'unless_value' expression the present value satisfies)
    for fw in S.get('forbidden_when', []):
        wh, okw = _file_verdict(strip_note(fw['when']), eff, unknown)
        if okw and wh is None and any(x in present for x in fw['forbid']):
            unread.append(fw['message'])
        if okw and wh:
            uv = fw.get('unless_value')
            bad = [x for x in fw['forbid']
                   if x in present and not _value_exempt(uv, present[x])]
            if bad:
                fail.append("forbidden: %s must NOT be set -- %s" % (', '.join(bad), fw['message']))

    # The wave source's two presence rules (a horizontal wavelength; exactly
    # one of omega and lambda_z) are the schema's at_least_one_of and
    # exactly_one_of groups below, whose messages are the solver's refusals.

    # at-least-one-of (optionally guarded by 'when'; absent 'when' => always applies)
    for g in rl.get('at_least_one_of', []):
        if 'when' in g:
            holds, ok = eval_when(g['when'], eff, present)
            if not (ok and holds):
                continue
        if not any(x in present for x in g['group']):
            if g.get('message'):
                fail.append("%s (none of %s set)" % (g['message'], g['group']))
            else:
                fail.append("at least one of %s must be set (%s)" % (g['group'], g.get('note', '')))
    # exactly-one-of (guarded)
    for g in rl.get('exactly_one_of', []):
        holds, ok = _eval_expr(strip_note(g['when']), eff)
        if ok and holds:
            n = sum(1 for x in g['group'] if x in present)
            if n != 1:
                if g.get('message'):
                    fail.append("%s (%d of %s set)" % (g['message'], n, g['group']))
                else:
                    fail.append("exactly one of %s must be set (%d set); when: %s" % (g['group'], n, g['when']))
    # mutually-exclusive (optionally guarded by 'when'; absent 'when' => always applies)
    for g in rl.get('mutually_exclusive', []):
        if 'when' in g:
            holds, ok = eval_when(g['when'], eff, present)
            if not (ok and holds):
                continue
        grp = g['group']
        setk = [x for x in grp if x in present]
        if len(setk) > 1:
            fail.append("mutually exclusive: only one of %s may be set (%s)" % (grp, g.get('note', '')))

    # output-cadence sanity (WARNING): a skip strictly greater than n_steps means that
    # stream never reaches a write (at most the step-0 frame) -- the "1e9 default = silent
    # no output" trap. Not a fail: a skip == n_steps is the legitimate single-end-dump.
    nsteps = eff.get('n_steps')
    if nsteps:
        for cad in ('n_skip_h', 'n_skip_v'):
            # n_skip_* and t_skip_* are ALTERNATIVES (cadence XOR). If the TIME-based
            # t_skip_* is set to a real (finite) value, output comes from THAT stream, so a
            # large/absent n_skip_* is expected -- not the no-output trap. Skip the warning.
            t_alt = eff.get('t_skip_' + cad.rsplit('_', 1)[-1])   # n_skip_h -> t_skip_h
            if t_alt is not None and t_alt < 1e9:
                continue
            c = eff.get(cad)
            if c is not None and c > nsteps:
                warn.append("%s=%g > n_steps=%g: at most the step-0 frame is written for this stream"
                            % (cad, c, nsteps))

    # restart placeholder (WARNING, issue #336 review): i_restart >= 1 opens ONE
    # checkpoint frame named by nt_restart before the run integrates anything
    # (init.f calls ckpt_ext(nt_restart, mult_restart, restart_ext)), and
    # nt_restart 0 addresses header.000000/vel.000000 -- a pair NO run writes,
    # because the fresh-start path writes a slice and no checkpoint.  It is the
    # shape a branch deck is authored in while its trunk's frame index is still
    # unknown, so it is a placeholder, not a value.  A WARNING and not a
    # refusal here: this validator reads a deck, never a run directory, and
    # cannot tell an unresolved placeholder from a deck whose frame is simply
    # staged elsewhere.  The launch path DOES have the directory in hand and
    # refuses both (warmx/scripts/deck_check.py, run by spec_gate.sh).
    if (_num_or_none(eff.get('i_restart')) or 0) >= 1 and \
            (_num_or_none(eff.get('nt_restart')) or 0) == 0:
        warn.append("i_restart %g with nt_restart 0: the restart step is a "
                    "PLACEHOLDER -- the run would open header.000000/vel.000000, "
                    "a checkpoint pair no run writes, and abort on the restart "
                    "read; resolve it to the frame this leg branches from "
                    "(the launch gate deck_check.py refuses it)"
                    % (_num_or_none(eff.get('i_restart')) or 0))

    # BC face-flag pairings
    for pr in S.get('bc_pairings', []):
        a = eff.get(pr['a']); b = eff.get(pr['b']); v = pr['value']
        if a is None or b is None:
            continue
        if (a == v) != (b == v):
            fail.append("BC pairing: %s and %s must both be %s or neither (%s)" % (pr['a'], pr['b'], v, pr['note']))

    # slices and region requests against the mesh's ladders
    centres = centre_ranges(
        mesh, mesh_path and os.path.dirname(os.path.abspath(mesh_path)), eff)
    check_slices(present, eff, mesh, centres, fail, warn)
    check_region_positions(
        present, eff,
        {a: _mesh_axis_bounds(mesh, a) for a in 'xyz'} if mesh else {},
        centres, armed, fail)

    # the rules keyed on background.neutral, where no file is staged
    if staged.get('neutral_unread'):
        notes.append("the staged %s was not read: %s; the rules and load "
                     "refusals that read it are not checked"
                     % staged['neutral_unread'])
    for msg in unread:
        notes.append("could not check the rule keyed on background.neutral "
                     "'%s': it reads the file's form, gravity law or records, "
                     "and no background.neutral is staged beside the deck "
                     "(stage the run directory, or name the file with "
                     "--neutral)" % msg)
    # the load's refusals that read the staged run (issue #968)
    if stop is not None:
        fail.append("load refusal (%s): %s" % (_RT_READ, stop))
    staged_findings(present, eff, staged, fail, notes,
                    None if mesh is None else (mesh_path, mesh), nf)

    return fail, warn


# The rule families validate() applies, named on the VALID summary line so a
# clean run says what was actually checked rather than only that nothing was
# found.  Keep this list in step with validate().
RULE_FAMILIES = ('unknown keywords, value ranges, required logic, '
                 'BC pairings, grid class, slices, parse parity')


def main():
    if len(sys.argv) < 2:
        sys.stderr.write(__doc__)
        return 2
    # Any leading flag is a request for the usage block, and asking for it is
    # not an error: it prints on stdout and exits 0, so `validate_deck.py -h`
    # in a pipeline or a Makefile recipe does not read as a failed check.
    if sys.argv[1] in ('-h', '--help'):
        sys.stdout.write(__doc__)
        return 0
    # the staged inputs (issue #968): --grid and --neutral, each as
    # '--opt PATH' or '--opt=PATH', anywhere after the deck or before it
    given, pos, args = {}, [], sys.argv[1:]
    while args:
        a = args.pop(0)
        opt = a.split('=', 1)[0]
        if opt in ('--grid', '--neutral'):
            if '=' in a:
                val = a.split('=', 1)[1]
            elif args:
                val = args.pop(0)
            else:
                sys.stderr.write("validate_deck.py: %s needs a path\n" % opt)
                return 2
            if not os.path.isfile(val):
                sys.stderr.write("validate_deck: no such file for %s: %s\n"
                                 % (opt, val))
                return 2
            given[opt[2:]] = val
        elif a.startswith('-'):
            sys.stderr.write("validate_deck.py: unknown option %r\n" % a)
            sys.stderr.write(__doc__)
            return 2
        else:
            pos.append(a)
    if not pos:
        sys.stderr.write(__doc__)
        return 2
    if len(pos) > 2:
        sys.stderr.write("validate_deck.py: too many arguments (deck [mesh])\n")
        return 2
    deck = pos[0]
    if not os.path.isfile(deck):
        sys.stderr.write("validate_deck: no such file: %s\n" % deck)
        return 2
    if len(pos) > 1:
        mesh = pos[1]
        if not os.path.isfile(mesh):
            sys.stderr.write("validate_deck: no such mesh deck: %s\n" % mesh)
            return 2
    else:
        mesh = _mesh_deck(deck)
    notes = []
    staged = staged_inputs(deck, **given)
    fail, warn = validate(deck, mesh, notes, staged=staged)
    # The informational channel is read from the same deck parse the schema
    # rules use; it is printed under its own header AFTER the warnings and
    # never enters the verdict or the exit code.  validate() has already put
    # its own could-not-check findings there (the georeference a mesh may
    # supply).  The same parse carries the record count the VALID summary
    # reports.
    try:
        parsed = parse_deck(deck)
    except (OSError, ValueError):
        parsed = None
    if parsed is not None:
        notes.extend(notes_for(parsed['present'],
                               (staged.get('fields') or {}).get('bg_form')))
    print("VALIDATE DECK: %s" % deck)
    print("  violations=%d  warnings=%d" % (len(fail), len(warn)))
    for f in fail:
        print("  [FAIL] %s" % f)
    for w in warn:
        print("  [warn] %s" % w)
    if notes:
        print("  NOTES")
        for n in notes:
            print("  [note] %s" % n)
    if not fail and parsed is not None:
        # the staged inputs a load refusal was applied on (issue #968) are
        # named where they were read, so the line of a deck read alone is
        # the one it was before
        rules = RULE_FAMILIES
        if staged.get('applied'):
            rules += (', the load refusals that read the staged %s'
                      % ' and '.join(sorted(set(staged['applied']))))
        print("  checked %d records against the schema (rules: %s)"
              % (parsed['records'], rules))
    print("  >>> RESULT:", "INVALID (%d violation(s))" % len(fail) if fail else "VALID")
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
